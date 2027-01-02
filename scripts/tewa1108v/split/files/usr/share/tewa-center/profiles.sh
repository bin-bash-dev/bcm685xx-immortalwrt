#!/bin/sh
valid_ecs() {
	case "$1" in *[!0-9.]*|'') return 1 ;; esac
	printf '%s\n' "$1" | awk -F '[.]' '
	NF != 4 {exit 1}
	{for(i=1;i<=4;i++) if($i=="" || $i>255 || $i~/^0[0-9]/) exit 1}
	$1==0 || $1==10 || $1==127 || $1>=224 || ($1==100 && $2>=64 && $2<128) ||
	($1==169 && $2==254) || ($1==172 && $2>=16 && $2<32) || ($1==192 && $2==168) {exit 1}'
}

valid_url() {
	[ "${#1}" -le 4096 ] || return 1
	case "$1" in *[[:space:][:cntrl:]]*|*"'"*|*\\*|*\"*) return 1 ;; esac
	printf '%s\n' "$1" | grep -Eq '^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/.+'
}

make_profiles() {
	local ecs url uuid
	if gateway_active; then error "请先撤销接管。"; return 1; fi
	for c in mihomo mosdns; do component "$c"; if owned; then error "请先停止 Mihomo 和 MosDNS。"; return 1; fi; done
	[ -s "$RDIR/current/created" ] || { error "请先同步规则。"; return 1; }
	ecs="$(opt ecs_ip)"
	valid_ecs "$ecs" || { error "请在设置中填写有效的国内公网 IPv4，使用 /24 发送。"; return 1; }
	local scur
	url=
	if command -v src_active_url >/dev/null 2>&1; then url="$(src_active_url)"; fi
	if [ -s "$BASE/sources/current" ]; then
		if ! command -v src_current_id >/dev/null 2>&1; then
			error "订阅来源模块未就绪，请重新切换订阅来源。"; return 1
		fi
		scur="$(src_current_id)"
		if [ -z "$scur" ] || [ -z "$url" ] || [ "$url" != "$(first_line "$BASE/subscription.url")" ]; then
			error "当前订阅来源与订阅地址不一致，请重新切换订阅来源。"; return 1
		fi
	fi
	if [ -z "$url" ]; then url="$(first_line "$BASE/subscription.url")"; fi
	if [ -n "$url" ]; then
		valid_url "$url" || { error "订阅必须是 HTTPS 地址。"; return 1; }
	elif [ ! -s "$BASE/nodes.yaml" ]; then error "请保存节点订阅或提供 nodes.yaml。"; return 1; fi
	uuid="$(first_line /proc/sys/kernel/random/uuid)"
	[ -n "$uuid" ] || return 1
	component mihomo; [ -x "$bin" ] || { error "请先安装 Mihomo。"; return 1; }
	sed "s/ECS_PRESET/$ecs/" "$LIB/mosdns.template" > "$BASE/mosdns.new" || return 1
	cp "$LIB/mihomo.template" "$BASE/mihomo.new" || return 1
	if [ -n "$url" ]; then
		printf "\n    type: http\n    url: '%s'\n    interval: 86400\n" "$url" >> "$BASE/mihomo.new" || return 1
	else printf "\n    type: file\n" >> "$BASE/mihomo.new" || return 1; fi
	printf "external-controller: 127.0.0.1:19090\nsecret: '%s'\n" "$uuid" >> "$BASE/mihomo.new" || return 1
	"$bin" -t -d "$BASE" -f "$BASE/mihomo.new" >/dev/null 2>&1 || { error "Mihomo 校验失败，原配置未动。请检查节点及规则。"; return 1; }
	printf 'Authorization: Bearer %s\n' "$uuid" > "$BASE/controller.header" &&
		mv -f "$BASE/mihomo.new" "$BASE/mihomo.yaml" && mv -f "$BASE/mosdns.new" "$BASE/mosdns.yaml" || return 1
	rm -f "$BASE/profile.stale"
	note "已生成独立配置。ADG 请用向导设置 DNS 6053、上游 127.0.0.1:5335。"
}

update_nodes() {
	local code
	component mihomo; owned || { error "Mihomo 未运行。"; return 1; }
	[ -s "$BASE/controller.header" ] || { error "请先生成托管配置。"; return 1; }
	code="$(curl -q --noproxy '*' -sS --max-time 90 -o /dev/null -w '%{http_code}' -X PUT \
		-H "@$BASE/controller.header" http://127.0.0.1:19090/providers/proxies/Nodes)" || return 1
	case "$code" in 200|204) note "Mihomo 节点提供器已刷新。" ;; *) error "节点刷新失败（HTTP $code）。"; return 1 ;; esac
}
if [ "${TEWA_SOURCES_LOADED:-0}" != 1 ]; then
	if [ -f "$LIB/sources.sh" ]; then . "$LIB/sources.sh"
	elif [ -f /usr/share/tewa-center/sources.sh ]; then . /usr/share/tewa-center/sources.sh; fi
fi
