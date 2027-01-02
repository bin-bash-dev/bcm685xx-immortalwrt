#!/bin/sh
# Explicit LAN takeover of one LAN with fail-open health checks and opt-in restore.
# Keep fw4, local DNS service, ACL chains and foreign policy routes untouched.
gateway_active() { [ -f "$RUN/attached" ]; }

listening() {
	local p
	p="$(printf ':%04X' "$2")"
	awk -v p="$p" -v t="$1" '$2 ~ (p "$") && (t=="udp" || $4=="0A") {f=1} END {exit !f}' \
		"/proc/net/$1" "/proc/net/${1}6"
}

make_gateway() {
	local lan="$1"
	case "$lan" in br-lan|br-lan.*|br-lan-*) ;; *) return 1 ;; esac
	case "$lan" in *[!a-zA-Z0-9_.-]*) return 1 ;; esac
	[ "${#lan}" -le 15 ] || return 1
	# Named counters must precede the rules referencing them; policy return = direct forwarding.
	printf '%s\n' \
		'add counter inet tewa_split dns_hits' \
		'add counter inet tewa_split proxy_hits' \
		'create chain inet tewa_split tc_proxy' \
		'create chain inet tewa_split tc_decide' \
		'create chain inet tewa_split tc_lan { type filter hook prerouting priority -151; policy accept; }' \
		'create chain inet tewa_split tc_dns { type nat hook prerouting priority -105; policy accept; }' \
		'add rule inet tewa_split tc_proxy meta l4proto { tcp, udp } tproxy to :17893 meta mark set meta mark | 0x40000000 ct mark set ct mark | 0x40000000 counter name proxy_hits accept' \
		'add rule inet tewa_split tc_proxy counter drop' \
		'add rule inet tewa_split tc_decide ip daddr @proxy4 counter goto tc_proxy' \
		'add rule inet tewa_split tc_decide ip6 daddr @proxy6 counter goto tc_proxy' \
		'add rule inet tewa_split tc_decide ip daddr @cn4 counter return' \
		'add rule inet tewa_split tc_decide ip6 daddr @cn6 counter return' \
		'add rule inet tewa_split tc_decide counter goto tc_proxy' \
		'add rule inet tewa_split split_policy counter goto tc_decide comment "tewa-center-v3"' \
		"add rule inet tewa_split tc_lan iifname != \"$lan\" return" \
		'add rule inet tewa_split tc_lan ct direction reply return' \
		'add rule inet tewa_split tc_lan meta l4proto udp udp dport { 67, 68, 546, 547 } return' \
		'add rule inet tewa_split tc_lan meta l4proto != { tcp, udp } return' \
		'add rule inet tewa_split tc_lan meta l4proto { tcp, udp } th dport 53 return' \
		'add rule inet tewa_split tc_lan fib daddr type { local, broadcast, multicast } return' \
		'add rule inet tewa_split tc_lan ip daddr { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/4, 240.0.0.0/4 } return' \
		'add rule inet tewa_split tc_lan ip6 daddr { ::/128, ::1/128, fc00::/7, fe80::/10, ff00::/8 } return' \
		'add rule inet tewa_split tc_lan meta mark & 0x80000 != 0 return' \
		'add rule inet tewa_split tc_lan ct mark & 0x40000000 != 0 goto tc_proxy' \
		'add rule inet tewa_split tc_lan ct mark & 0x20000000 != 0 return' \
		'add rule inet tewa_split tc_lan ct state != new return' \
		'add rule inet tewa_split tc_lan jump acl_entry' \
		'add rule inet tewa_split tc_lan ct mark set ct mark | 0x20000000 counter return' \
		"add rule inet tewa_split tc_dns iifname \"$lan\" meta l4proto { tcp, udp } th dport 53 counter name dns_hits redirect to :6053"
}

gateway_check() {
	local c f proto port occupied lan adg_port
	if gateway_active; then error "已接管，请先撤销再检查。"; return 1; fi
	if [ -e "$BASE/profile.stale" ]; then error "订阅或节点来源已变更，请先重新生成配置并重启核心服务再接管。"; return 1; fi
	lan="$(opt lan br-lan)"
	make_gateway "$lan" > "$RUN/attach.nft" && ip link show dev "$lan" >/dev/null || { error "需要有效的 br-lan 或其子接口。"; return 1; }
	adg_port="$(opt adg_port 3000)"
	if ! number "$adg_port" 1 65535 || [ "$adg_port" = 53 ] || [ "$adg_port" = 6053 ] || [ "$adg_port" = 5335 ] || [ "$adg_port" = 17891 ] || [ "$adg_port" = 17893 ]; then
		error "ADG 管理端口无效或与 DNS/代理端口冲突。"; return 1
	fi
	for c in mihomo mosdns adg; do
		component "$c" && owned || { error "$c 托管进程未运行。"; return 1; }
	done
	for proto in tcp udp; do
		for port in 6053 5335 17893; do
			listening "$proto" "$port" || { error "缺少 $proto/$port 监听。请完成 ADG 向导并核对端口。"; return 1; }
		done
	done
	listening tcp 17891 || { error "DNS 专用 SOCKS 未监听。"; return 1; }
	for c in openclash passwall passwall2 homeproxy nikki; do
		if [ -x "$INIT/$c" ] && "$INIT/$c" running >/dev/null 2>&1; then error "$c 正在运行，拒绝重复接管。"; return 1; fi
	done
	for f in -4 -6; do
		ip "$f" rule show >/dev/null || return 1
		if ip "$f" rule show | grep -Eq '^10830:|lookup 10830|0x40000000' || [ -n "$(ip "$f" route show table 10830 2>/dev/null)" ]; then
			error "检测到策略路由表或标记冲突（$f）。"; return 1
		fi
	done
	[ -s "$RDIR/current/created" ] && nft list set inet tewa_split cn4 >/dev/null && nft list set inet tewa_split cn6 >/dev/null || { error "请先加载规则快照。"; return 1; }
	"$INIT/tewa-acl" check || { error "名单预检失败。"; return 1; }
	occupied="$(nft -a list chain inet tewa_split split_policy)" || { error "请先加载本地规则。"; return 1; }
	if printf '%s\n' "$occupied" | grep -Fq 'comment "tewa-center-v3"'; then
		error "检测到本中心残留捕获跳转，请先执行撤销接管清理。"; return 1
	fi
	if [ "$(printf '%s\n' "$occupied" | awk 'NF {n++} END {print n+0}')" != 4 ]; then
		error "split_policy 已有规则，拒绝覆盖。"; return 1
	fi
	for c in tc_lan tc_dns tc_decide tc_proxy; do
		if nft list chain inet tewa_split "$c" >/dev/null 2>&1; then
			error "同名链 $c 已存在且非本次创建，拒绝覆盖或占用。"; return 1
		fi
	done
	for c in dns_hits proxy_hits; do
		if nft list counter inet tewa_split "$c" >/dev/null 2>&1; then
			error "同名计数器 $c 已存在，拒绝覆盖或删除。"; return 1
		fi
	done
	nft -c -f "$RUN/attach.nft" || { error "nft 预检失败，请确认 ACL、地址集和固件的 TProxy 支持。"; return 1; }
}

policy_rule() { ip "$1" rule "$2" pref 10830 fwmark 0x40000000/0x40000000 lookup 10830; }
local_route() { ip "$1" route "$2" local default dev lo table 10830; }

# Ownership manifest lives in $RUN (tmpfs) and shares the lifetime of kernel nft/route state.
gateway_owned_chains() {
	local kind name
	[ -f "$RUN/nft.owned" ] && [ ! -L "$RUN/nft.owned" ] || return 0
	while read -r kind name; do
		[ "$kind" = chain ] || continue
		case "$name" in tc_lan|tc_dns|tc_decide|tc_proxy) printf '%s\n' "$name" ;; esac
	done < "$RUN/nft.owned"
}

gateway_owned_counters() {
	local kind name
	[ -f "$RUN/nft.owned" ] && [ ! -L "$RUN/nft.owned" ] || return 0
	while read -r kind name; do
		[ "$kind" = counter ] || continue
		case "$name" in dns_hits|proxy_hits) printf '%s\n' "$name" ;; esac
	done < "$RUN/nft.owned"
}

gateway_write_owner() {
	local c
	{
		for c in tc_lan tc_dns tc_decide tc_proxy; do printf 'chain %s\n' "$c"; done
		printf 'counter dns_hits\ncounter proxy_hits\n'
	} > "$RUN/nft.owned.tmp" && mv -f "$RUN/nft.owned.tmp" "$RUN/nft.owned"
}

gateway_jump_handles() {
	nft -a list chain inet tewa_split split_policy 2>/dev/null | awk '
		/comment "tewa-center-v3"/ { for (i=1; i<NF; i++) if ($i=="handle" && $(i+1) ~ /^[0-9]+$/) { print $(i+1); break } }'
}

# Persist restore marker only on change so guard ticks never rewrite flash.
gateway_arm_restore() {
	if [ -f "$BASE/restore.armed" ] && [ ! -L "$BASE/restore.armed" ] && [ "$(first_line "$BASE/restore.armed")" = 1 ]; then
		return 0
	fi
	( umask 077; printf '1\n' > "$BASE/restore.armed.tmp" ) && mv -f "$BASE/restore.armed.tmp" "$BASE/restore.armed" || {
		rm -f "$BASE/restore.armed.tmp"
		return 1
	}
}

# Remove only our commented jump rules and chains/counters recorded in nft.owned.
gateway_clean_nft() {
	local handles h c wrote=0 rc=0 chains=""
	if [ -f "$RUN/nft.owned" ] && [ ! -L "$RUN/nft.owned" ]; then
		for c in $(gateway_owned_chains); do
			if nft list chain inet tewa_split "$c" >/dev/null 2>&1; then chains="$chains $c"; fi
		done
	fi
	handles="$(gateway_jump_handles)"
	{
		for h in $handles; do
			printf 'delete rule inet tewa_split split_policy handle %s\n' "$h"
			wrote=1
		done
		for c in $chains; do
			printf 'flush chain inet tewa_split %s\ndelete chain inet tewa_split %s\n' "$c" "$c"
			wrote=1
		done
		for c in $(gateway_owned_counters); do
			if nft list counter inet tewa_split "$c" >/dev/null 2>&1; then
				printf 'delete counter inet tewa_split %s\n' "$c"
				wrote=1
			fi
		done
	} > "$RUN/detach.nft" || return 1
	if [ "$wrote" != 1 ]; then return 0; fi
	if nft -c -f "$RUN/detach.nft" >/dev/null 2>&1 && nft -f "$RUN/detach.nft" >/dev/null 2>&1; then
		return 0
	fi
	for h in $handles; do
		nft delete rule inet tewa_split split_policy handle "$h" >/dev/null 2>&1 || rc=1
	done
	for c in $chains; do
		nft flush chain inet tewa_split "$c" >/dev/null 2>&1 || rc=1
		nft delete chain inet tewa_split "$c" >/dev/null 2>&1 || rc=1
	done
	for c in $(gateway_owned_counters); do
		nft delete counter inet tewa_split "$c" >/dev/null 2>&1 || :
	done
	return "$rc"
}

gateway_stop_routes() {
	local f rc=0
	for f in ${1:-}; do
		case "$f" in -4|-6) ;; *) continue ;; esac
		if ! policy_rule "$f" del; then
			ip "$f" rule show 2>/dev/null | grep -Eq '^10830:.*0x40000000' && rc=1
		fi
		if ! local_route "$f" del; then
			[ -z "$(ip "$f" route show table 10830 2>/dev/null)" ] || rc=1
		fi
	done
	return "$rc"
}

# Stop capture using only recorded families/manifest. Never defaults to -4 -6.
gateway_stop_capture() {
	local fams rc=0
	fams="$(first_line "$RUN/routes")"
	gateway_clean_nft || rc=1
	gateway_stop_routes "$fams" || rc=1
	if [ "$rc" = 0 ]; then
		rm -f "$RUN/attached" "$RUN/routes" "$RUN/nft.owned" "$RUN/nft.owned.tmp" "$RUN/cleanup.retry" || return 1
	fi
	return "$rc"
}

# Explicit user release: cancel restore authorization even if cleanup needs a retry.
gateway_down() {
	local rc=0
	gateway_stop_capture || rc=1
	rm -f "$BASE/restore.armed" "$RUN/restore.cooldown"
	if [ "$rc" != 0 ]; then
		error "撤销接管未完全生效：部分自有 nft 规则或路由未能清理，已保留接管状态以便重试；恢复授权已取消。"
		return 1
	fi
	note "已撤销本中心的接管并清除恢复授权，未清空其他规则。"
	return 0
}

gateway_up() {
	local added="" f nft_ok=0 arm_ok=1 rc=0
	gateway_check || return 1
	for f in -4 -6; do
		local_route "$f" add || break
		if ! policy_rule "$f" add; then local_route "$f" del; break; fi
		added="$added $f"
	done
	if [ -n "$added" ]; then printf '%s\n' "${added# }" > "$RUN/routes" 2>/dev/null || :; fi
	if [ "$added" = " -4 -6" ] && nft -f "$RUN/attach.nft"; then nft_ok=1; fi
	if [ "$nft_ok" = 1 ] && gateway_write_owner && opt lan br-lan > "$RUN/attached"; then
		if [ "$(opt auto_takeover 0)" = 1 ]; then
			gateway_arm_restore || arm_ok=0
		else
			rm -f "$BASE/restore.armed"
		fi
		rm -f "$RUN/restore.cooldown" "$RUN/cleanup.retry"
		if [ "$arm_ok" = 1 ]; then
			note "已启用 LAN 双栈接管与 DNS 保护，未改动其他防火墙规则。"
		else
			note "已启用 LAN 双栈接管；恢复授权写入闪存失败，本次重启后不会自动恢复。"
		fi
		return 0
	fi
	# A failed atomic batch may leave a concurrently created foreign chain of the same name.
	# Clean nft objects only when our commented jump rule proves our batch committed.
	if nft -a list chain inet tewa_split split_policy 2>/dev/null | grep -Fq 'comment "tewa-center-v3"'; then
		gateway_write_owner || :
		gateway_clean_nft || rc=1
	fi
	for f in $added; do
		policy_rule "$f" del || rc=1
		local_route "$f" del || rc=1
	done
	rm -f "$RUN/attached" "$RUN/nft.owned.tmp"
	if [ "$rc" = 0 ]; then rm -f "$RUN/routes" "$RUN/nft.owned"; fi
	error "接管失败，已撤销本次新建路由；未触碰非本中心的同名链或规则。"
}

# Health of an active capture. Returns 1 on failure so caller fails open to direct.
gateway_health() {
	local c f proto port
	[ ! -e "$BASE/profile.stale" ] || return 1
	for c in mihomo mosdns adg; do
		component "$c" && owned || return 1
	done
	for proto in tcp udp; do
		for port in 6053 5335 17893; do
			listening "$proto" "$port" || return 1
		done
	done
	listening tcp 17891 || return 1
	nft list chain inet tewa_split tc_lan >/dev/null 2>&1 || return 1
	nft list chain inet tewa_split tc_dns >/dev/null 2>&1 || return 1
	nft -a list chain inet tewa_split split_policy 2>/dev/null | grep -Fq 'comment "tewa-center-v3"' || return 1
	for f in -4 -6; do
		ip "$f" rule show 2>/dev/null | grep -Eq '^10830:.*0x40000000' || return 1
	done
	return 0
}

# Health failure fail-open: stop capture immediately, keep restore marker for opt-in recovery.
gateway_fail_open() {
	local reason="${1:-核心或监听异常}" rc=0
	date +%s > "$RUN/restore.cooldown" 2>/dev/null || :
	gateway_stop_capture || rc=1
	if [ "$rc" = 0 ]; then
		note "检测到${reason}，已自动回退直连并停止本中心捕获。"
		return 0
	fi
	error "检测到${reason}，自动回退未完全生效，部分自有状态已保留，请手动执行撤销接管。"
	return 1
}

# Opt-in auto restore: requires auto_takeover=1, valid manual restore marker and cooldown elapsed.
# Never starts cores or overrides invalid config; relies on gateway_check via gateway_up.
gateway_auto_restore() {
	[ ! -e "$BASE/profile.stale" ] || return 0
	[ "$(opt auto_takeover 0)" = 1 ] || return 0
	[ -f "$BASE/restore.armed" ] && [ ! -L "$BASE/restore.armed" ] || return 0
	[ "$(first_line "$BASE/restore.armed")" = 1 ] || return 0
	[ ! -f "$RUN/nft.owned" ] && [ ! -f "$RUN/routes" ] || return 0
	local now last cooldown="${restore_cooldown_seconds:-45}"
	case "$cooldown" in ''|*[!0-9]*) cooldown=45 ;; esac
	now="$(date +%s)"
	case "$now" in ''|*[!0-9]*) now=0 ;; esac
	last="$(first_line "$RUN/restore.cooldown")"
	case "$last" in ''|*[!0-9]*) last=0 ;; esac
	if [ "$last" -gt 0 ] && [ "$now" -ge "$last" ] && [ $((now - last)) -lt "$cooldown" ]; then
		return 0
	fi
	date +%s > "$RUN/restore.cooldown" 2>/dev/null || :
	if gateway_up; then
		note "已按恢复授权在健康检查后自动恢复 LAN 接管。"
		return 0
	fi
	note "自动恢复预检未通过，保持直连并在冷却后重试。"
	return 0
}

# Single guard tick. No-op health checks never write task/result/message or flash.
gateway_guard_tick() {
	local now last
	if [ "$(opt auto_takeover 0)" != 1 ]; then
		if [ -e "$BASE/restore.armed" ] || [ -L "$BASE/restore.armed" ]; then
			rm -f "$BASE/restore.armed" || return 1
		fi
		rm -f "$RUN/restore.cooldown" "$RUN/cleanup.retry"
	fi
	if [ -f "$RUN/attached" ]; then
		if gateway_health; then return 0; fi
		gateway_fail_open "核心进程、DNS/TProxy 端口、配置或捕获链异常"
		return $?
	fi
	if [ -f "$RUN/nft.owned" ] || [ -f "$RUN/routes" ]; then
		now="$(date +%s)"; case "$now" in ''|*[!0-9]*) now=0 ;; esac
		last="$(first_line "$RUN/cleanup.retry")"; case "$last" in ''|*[!0-9]*) last=0 ;; esac
		if [ "$last" -eq 0 ] || [ "$now" -lt "$last" ] || [ $((now - last)) -ge 60 ]; then
			if gateway_stop_capture; then
				rm -f "$RUN/cleanup.retry"
			else
				date +%s > "$RUN/cleanup.retry" 2>/dev/null || :
				error "本中心残留接管状态清理未完成，已退避重试；也可手动执行撤销接管。"
				return 1
			fi
		else
			return 0
		fi
	fi
	gateway_auto_restore
	return 0
}
