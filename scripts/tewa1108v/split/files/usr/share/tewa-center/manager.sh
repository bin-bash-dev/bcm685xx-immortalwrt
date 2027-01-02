#!/bin/sh
# Called by the local CLI, procd and the narrow rpcd bridge. No command text comes from LuCI.
BASE=/etc/tewa-center
RUN=/var/run/tewa-center
INIT=/etc/init.d
SYS=/sys/kernel
CORES=/usr/libexec/tewa-cores
WORKER=/usr/libexec/tewa-center
LIB=/usr/share/tewa-center
RDIR=$BASE/rules
umask 077

opt() {
	local v
	v="$(uci -q get "tewa_center.main.$1")" || v=
	printf '%s' "${v:-$2}"
}

number() {
	case "$1" in ''|*[!0-9]*|0*|??????*) return 1 ;; esac
	[ "$1" -ge "$2" ] && [ "$1" -le "$3" ]
}

first_line() {
	local value=
	if [ -r "$1" ]; then IFS= read -r value < "$1" || :; fi
	printf '%s' "$value"
}

note() {
	printf '%s\n' "$1" > "$RUN/message.next" && mv -f "$RUN/message.next" "$RUN/message"
	printf '%s\n' "$1" >&2
}

error() { note "$1"; return 1; }

# These names are constants. Only the private binaries below can be upgraded.
component() {
	case "$1" in
		mosdns) process=mosdns; repo=IrineSistiana/mosdns; reserve=24576 ;;
		adg) process=AdGuardHome; repo=AdguardTeam/AdGuardHome; reserve=40960 ;;
		mihomo) process=mihomo; repo=MetaCubeX/mihomo; reserve=65536 ;;
		*) return 1 ;;
	esac
	bin="$CORES/$process"
	driver="$INIT/tewa-$1"
}

available_module() {
	local m="$1" p
	[ -d "/sys/module/$m" ] && return 0
	for p in /lib/modules/"$(uname -r)"/"$m".ko*; do [ ! -f "$p" ] || return 0; done
	return 1
}

free_kb() { df -Pk "$1" 2>/dev/null | awk 'END{print $4+0}'; }

owned() {
	local p
	for p in $(pidof "$process" 2>/dev/null); do
		[ "$(readlink "/proc/$p/exe")" != "$bin" ] || return 0
	done
	return 1
}

service_action() {
	local action="$1" target="$2"
	component "$target" || return 1
	[ -x "$driver" ] || { error "缺少中心服务脚本。"; return 1; }
	case "$action" in
		stop|restart|disable) if gateway_active; then error "请先撤销接管再操作服务。"; return 1; fi ;;
	esac
	case "$action" in
		start|restart|enable)
			[ -x "$bin" ] || { error "请先下载二进制。"; return 1; }
			if pidof "$process" >/dev/null 2>&1 && ! owned; then error "检测到外部实例，请先检查冲突。"; return 1; fi
			if [ "$target" != adg ] && [ ! -s "$BASE/$target.yaml" ]; then error "请先同步规则、保存节点并生成配置。"; return 1; fi ;;
	esac
	"$driver" "$action" || { error "服务操作失败，请检查端口和日志。"; return 1; }
	case "$action" in
		enable|disable)
			local boot=0
			[ "$action" != enable ] || boot=1
			uci -q set "tewa_center.main.boot_$target=$boot" && uci -q commit tewa_center || { error "无法保存自启选择"; return 1; } ;;
	esac
	note "已提交 $target $action，请核对实际状态。"
}

service_startup() {
	local op="$1" c
	for c in mihomo mosdns adg; do service_action "$op" "$c" || return 1; done
}

service_shutdown() {
	local c
	for c in adg mosdns mihomo; do service_action stop "$c" || return 1; done
}

service_version() {
	case "$1" in
		mosdns) "$2" version ;;
		adg) "$2" --version ;;
		mihomo) "$2" -v ;;
	esac
}

release_info() {
	local component_id="$1" rel="$RUN/release.json"
	component "$component_id" || return 1
	fetch "https://api.github.com/repos/$repo/releases/latest" "$rel" 2097152 || return 1
	tag="$(jsonfilter -i "$rel" -e '@.tag_name')" || return 1
	case "$tag" in *[!v0-9.]*) return 1 ;; esac
	printf '%s\n' "$tag" | grep -Eq '^v[0-9]+[.][0-9]+[.][0-9]+$' || return 1
	case "$component_id" in
		mosdns) asset=mosdns-linux-arm64.zip ;;
		adg) asset=AdGuardHome_linux_arm64.tar.gz ;;
		mihomo) asset="mihomo-linux-arm64-$tag.gz" ;;
	esac
	expected="$(jsonfilter -i "$rel" -e "@.assets[@.name='$asset'].digest")" || return 1
	[ "${#expected}" = 71 ] && [ "${expected#sha256:}" != "$expected" ] || return 1
	case "${expected#sha256:}" in *[!a-f0-9]*) return 1 ;; esac
	printf '%s\n' "$tag" > "$RUN/$component_id.latest"
}

# Stock BusyBox may omit unzip. The official ZIP starts with a single deflated
# mosdns member. Wrap only its payload/CRC/length in gzip; never extract paths.
unpack_mosdns() {
	local file="$1" sizes length extra offset
	if command -v unzip >/dev/null; then unzip -p "$file" mosdns; return; fi
	[ "$(hexdump -n 4 -v -e '1/1 "%02x"' "$file")" = 504b0304 ] || return 1
	sizes="$(hexdump -s 6 -n 24 -v -e '12/2 "%u "' "$file")" || return 1
	set -- $sizes
	[ "$#" = 12 ] && [ "$1" = 0 ] && [ "$2" = 8 ] && [ "${11}" = 6 ] || return 1
	[ "$(dd if="$file" bs=1 skip=30 count=6 2>/dev/null)" = mosdns ] || return 1
	length=$(($7 + $8 * 65536)); extra=${12}; offset=$((37 + extra))
	[ "$length" -gt 0 ] && [ "$length" -lt 41943040 ] || return 1
	{
		printf '\037\213\010\000\000\000\000\000\000\003'
		tail -c "+$offset" "$file" | head -c "$length"
		dd if="$file" bs=1 skip=14 count=4 2>/dev/null
		dd if="$file" bs=1 skip=22 count=4 2>/dev/null
	} | gzip -dc
}

unpack() {
	case "$1" in
		mosdns) unpack_mosdns "$2" ;;
		adg)
			local member
			member="$(tar -tzf "$2" | awk '$0=="AdGuardHome/AdGuardHome" || $0=="./AdGuardHome/AdGuardHome"{n++;file=$0} END{if(n==1)print file}')"
			[ -n "$member" ] && tar -xzOf "$2" "$member" ;;
		mihomo) gzip -dc "$2" ;;
	esac
}

replace_binary() {
	local target="$1" op="$2" actual out
	component "$target" || return 1
	case "$(uname -m)" in aarch64|arm64) ;; *) error "仅支持 ARM64 系统。"; return 1 ;; esac
	if pidof "$process" >/dev/null 2>&1 || gateway_active || "$driver" running >/dev/null 2>&1; then error "先撤销接管，停止对应核心再更换。"; return 1; fi
	mkdir -p "$CORES" || return 1
	if [ "$op" = rollback ]; then
		[ -x "$bin.old" ] && [ -f "$bin.old.tag" ] || { error "没有可回退版本。"; return 1; }
		mv -f "$bin.old" "$bin" && mv -f "$bin.old.tag" "$bin.tag" || return 1
		note "$target 已回退，请确认配置兼容后再启动。"; return 0
	fi
	note "读取 $process 官方 ARM64 稳定版及 SHA-256…"
	release_info "$target" || { error "发布清单、版本或 SHA-256 不可用，拒绝安装。"; return 1; }
	if [ -x "$bin" ] && [ "$(first_line "$bin.tag")" = "$tag" ]; then note "$process 已是 $tag。"; return 0; fi
	[ "$(free_kb "$CORES")" -ge "$reserve" ] && [ "$(free_kb "$RUN")" -ge 32768 ] || { error "存储或临时空间不足，保留现状。"; return 1; }
	note "下载并校验 $asset…"
	fetch "https://github.com/$repo/releases/download/$tag/$asset" "$RUN/core.bin" 41943040 || return 1
	actual="$(sha256sum "$RUN/core.bin")" || return 1
	[ "sha256:${actual%% *}" = "$expected" ] || { error "SHA-256 不符，拒绝安装。"; return 1; }
	(ulimit -f 147456 && unpack "$target" "$RUN/core.bin" > "$bin.new") || { error "解压失败，请检查 BusyBox 与存储空间。"; return 1; }
	chmod 755 "$bin.new" || return 1
	out="$(service_version "$target" "$bin.new" 2>&1)" || return 1
	case "$out" in *"${tag#v}"*) ;; *) error "二进制版本校验失败。"; return 1 ;; esac
	[ -x "$bin" ] && [ ! -f "$bin.tag" ] && { error "缺少已安装版本记录，拒绝覆盖。"; return 1; }
	if [ -x "$bin" ]; then
		ln -f "$bin" "$bin.old" && cp -f "$bin.tag" "$bin.old.tag" || return 1
	fi
	printf '%s\n' "$tag" > "$bin.tag.new" && mv -f "$bin.new" "$bin" && mv -f "$bin.tag.new" "$bin.tag" || return 1
	note "已安装 $process $tag，未自动启动服务。"
}

check_releases() {
	local c
	for c in mosdns adg mihomo; do release_info "$c" || { error "$c 发布清单无法验证。"; return 1; }; done
	note "已刷新三个核心的可用版本。"
}

fetch() {
	# Static HTTPS sources only. Do not inherit an HTTP proxy or a curlrc.
	curl -q --noproxy '*' --proto '=https' --proto-redir '=https' -fsSL --max-redirs 5 \
		--connect-timeout 12 --max-time 150 --retry 1 --max-filesize "$3" -o "$2" "$1"
}

adg_refresh() {
	local port code
	port="$(opt adg_port 3000)"
	number "$port" 1 65535 || { error "ADG 端口不合法。"; return 1; }
	set --
	if [ -f "$BASE/adg.netrc" ]; then set -- --netrc-file "$BASE/adg.netrc"; fi
	component adg; owned || { error "ADG 不在本中心运行。"; return 1; }
	note "正在请求 AdGuard Home 更新已启用的拦截列表…"
	code="$(curl -q --noproxy '*' --max-time 120 --connect-timeout 5 -sS "$@" \
		-H 'Content-Type: application/json' --data '{"whitelist":false}' -w '%{http_code}' -o "$RUN/adg.json" \
		"http://127.0.0.1:$port/control/filtering/refresh")" || return 1
	[ "$code" = 200 ] || { error "ADG 刷新失败（HTTP $code），检查管理端口和 adg.netrc 授权。"; return 1; }
	local count
	count="$(jsonfilter -i "$RUN/adg.json" -e '@.updated')" || return 1
	case "$count" in ''|*[!0-9]*) error "ADG 未返回有效刷新计数。"; return 1 ;; esac
	date +%s > "$RUN/adg.time"
	note "ADG 刷新完成：更新 $count 个列表。"
}
