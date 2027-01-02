#!/bin/sh
# Read-only path diagnostics for status_data(). Sourcing this file has no side effects.

mg_first() {
	local v=
	if [ -f "$1" ] && [ -r "$1" ]; then IFS= read -r v < "$1" || :; fi
	printf '%s' "$v"
}

mg_opt() {
	if command -v opt >/dev/null 2>&1; then opt "$1" "$2"; return; fi
	local v=
	v="$(uci -q get "tewa_center.main.$1" 2>/dev/null)" || v=
	printf '%s' "${v:-$2}"
}

# Strip control characters without touching UTF-8 bytes; bound to <=96 bytes.
mg_clean_text() {
	printf '%s' "$1" | tr -d '\000-\011\013-\037\177' | tr '\n' ' ' | awk '{ if (length($0) > 96) $0 = substr($0, 1, 96); printf "%s", $0 }'
}

# Read named nft counters dns_hits / proxy_hits (text output only; no jsonfilter/libjansson).
mg_named_counters() {
	local out= d p
	if command -v nft >/dev/null 2>&1; then
		out="$(nft list counters inet tewa_split 2>/dev/null | awk '
			/counter[ 	]+(dns_hits|proxy_hits)/ { n=$2; next }
			/^[ 	]*packets[ 	]+[0-9]+[ 	]+bytes/ && n != "" { if (n=="dns_hits") d=$2; else if (n=="proxy_hits") p=$2; n="" }
			END { printf "%d %d", d+0, p+0 }' 2>/dev/null)"
	fi
	set -- $out
	d="${1:-0}"; p="${2:-0}"
	case "$d" in ''|*[!0-9]*) d=0 ;; esac
	case "$p" in ''|*[!0-9]*) p=0 ;; esac
	printf '%s %s\n' "$d" "$p"
}

# Add auto_takeover/armed/path_state/dns_hits/proxy_hits/path_reason to the current jshn object.
# Never calls json_init/json_dump/json_close_object and never mutates files/routes/UCI.
path_status() {
	command -v json_add_int >/dev/null 2>&1 && command -v json_add_string >/dev/null 2>&1 || return 0
	local base="${BASE:-/etc/tewa-center}" run="${RUN:-/var/run/tewa-center}"
	local at=0 armed=0 tc_ok=0 state reason counters d p
	[ "$(mg_opt auto_takeover 0)" = 1 ] && at=1
	if [ -f "$base/restore.armed" ] && [ ! -L "$base/restore.armed" ] && [ "$(mg_first "$base/restore.armed")" = 1 ]; then armed=1; fi
	if command -v nft >/dev/null 2>&1 && nft list chain inet tewa_split tc_lan >/dev/null 2>&1; then tc_ok=1; fi
	if [ -f "$run/attached" ]; then
		if [ "$tc_ok" = 1 ]; then
			state=takeover; reason="LAN 双栈接管与 DNS 保护生效"
		else
			state=degraded; reason="接管链缺失，健康检查将回退直连"
		fi
	elif [ "$tc_ok" = 1 ]; then
		state=orphan; reason="发现本中心残留捕获链，可撤销清理"
	else
		state=direct
		if [ "$armed" = 1 ] && [ "$at" = 1 ]; then
			if [ -e "$base/profile.stale" ]; then
				reason="配置已变更待重生成，暂不自动恢复"
			else
				reason="未接管，满足健康与冷却条件时按授权恢复"
			fi
		elif [ "$armed" = 1 ]; then
			reason="恢复授权保留但未开启自动接管"
		else
			reason="未接管，LAN 直连并使用本地 DNS"
		fi
	fi
	counters="$(mg_named_counters)"
	d="${counters%% *}"; p="${counters#* }"
	case "$d" in ''|*[!0-9]*) d=0 ;; esac
	case "$p" in ''|*[!0-9]*) p=0 ;; esac
	json_add_int auto_takeover "$at"
	json_add_int armed "$armed"
	json_add_string path_state "$state"
	json_add_int dns_hits "$d"
	json_add_int proxy_hits "$p"
	json_add_string path_reason "$(mg_clean_text "$reason")"
	return 0
}
