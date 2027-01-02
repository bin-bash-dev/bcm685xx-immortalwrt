#!/bin/sh
# Keep versioned rule data separate from v2 ACLs and the live MosDNS sets.
domain_files() {
	local input="$1" dest="$2" min="$3"
	awk -v mos="$dest.txt" -v mi="$dest.list" -v min="$min" '
	{
		sub(/\r$/, ""); sub(/[ \t]+#.*/, ""); if (!NF || /^#/) next
		if (/^(regexp:|keyword:|include:)/) next
		exact = sub(/^full:/, ""); sub(/^domain:/, ""); sub(/^\+\./, "")
		name = tolower($0)
		if (length(name)>253 || name !~ /^[a-z0-9_][a-z0-9_.-]*$/ || name ~ /\.\.|\.$/) { bad++; next }
		print (exact ? "full:" : "domain:") name > mos
		print (exact ? "" : "+.") name > mi
		n++
	}
	END { if (n < min || bad > n/100) exit 1; print n > (mos ".count") }' "$input"
}

ip_file() {
	local family="$1" input="$2" dest="$3"
	awk -v family="$family" '
	{
		sub(/\r$/, ""); if (!NF || /^#/) next
		if (split($0,p,"/")!=2 || p[2]!~/^[0-9]+$/ || p[2]<1) exit 1
		if (family==4) {
			if (p[2]>32 || split(p[1],a,"[.]")!=4) exit 1
			for(i=1;i<=4;i++) if (a[i]!~/^[0-9]+$/ || a[i]>255) exit 1
		} else if (p[2]>128 || p[1]!~/^[0-9a-fA-F:]+$/ || !index(p[1],":")) exit 1
		print; n++
	}
	END { if (n<100) exit 1 }' "$input" > "$dest" || return 1
	awk 'END {print NR}' "$dest" > "$dest.count"
}

render_sets() {
	local dir="$1" f kind set
	echo "add table inet tewa_split"
	for f in 4 6; do
		kind="ipv${f}_addr"
		for set in direct proxy; do
			echo "add set inet tewa_split ${set}$f { type $kind; flags timeout; timeout 20m; size 65536; }"
		done
		echo "add set inet tewa_split cn$f { type $kind; flags interval; auto-merge; }"
		echo "flush set inet tewa_split cn$f"
		awk -v set="cn$f" '
		NR%128==1 {printf "add element inet tewa_split %s { ",set}
		{printf "%s%s", NR%128==1?"":", ", $0}
		NR%128==0 {print " }"}
		END {if (!NR) exit 1; if (NR%128) print " }"}' "$dir/cn$f" || return 1
	done
}

stage_sets() {
	local f
	for f in cn4 cn6; do
		[ -s "$1/$f" ] && ip_file "${f#cn}" "$1/$f" "$RUN/$f" || return 1
	done
	render_sets "$RUN" > "$RUN/sets.nft" && nft -c -f "$RUN/sets.nft"
}

load_sets() {
	stage_sets "$1" && nft -f "$RUN/sets.nft"
}

forget_generation() {
	local f dir="$1"
	[ -d "$dir" ] || return 0
	[ ! -L "$dir" ] || return 1
	for f in direct.txt direct.list proxy.txt proxy.list cn4 cn6 created; do
		rm -f "$dir/$f" "$dir/$f.count" || return 1
	done
	rmdir "$dir"
}

fetch_rules() {
	local dest="$1" f src old new
	local raw=https://raw.githubusercontent.com
	local domains="$raw/Loyalsoldier/v2ray-rules-dat/release"
	local ips="$raw/gaoyifan/china-operator-ip/ip-lists"
	for f in direct proxy; do
		note "下载并转换 $f 域名表…"
		fetch "$domains/$f-list.txt" "$RUN/download" 16777216 && domain_files "$RUN/download" "$dest/$f" 500 || return 1
	done
	for f in 4 6; do
		src=china.txt; [ "$f" != 6 ] || src=china6.txt
		note "下载并校验大陆 IPv$f 路由表…"
		fetch "$ips/$src" "$RUN/download" 4194304 && ip_file "$f" "$RUN/download" "$dest/cn$f" || return 1
	done
	for f in direct.txt proxy.txt cn4 cn6; do
		old="$(first_line "$RDIR/current/$f.count")"; new="$(first_line "$dest/$f.count")"
		if [ -n "$old" ] && [ "$new" -lt "$((old / 2))" ]; then error "$f 条目降幅超过一半，拒绝更新。"; return 1; fi
	done
	date +%s > "$dest/created"
}

# Switch only after both address families and both domain lists have passed.
reload_readers() {
	local c
	for c in $1; do
		component "$c" || return 1
		"$driver" restart || return 1
	done
	[ -z "$1" ] || sleep 2
	for c in $1; do component "$c" && owned || return 1; done
	return 0
}

publish_rules() {
	local next="$1" c readers= failed=0 current="$RDIR/current" old="$RDIR/previous"
	for c in direct.txt proxy.txt direct.list proxy.list; do [ -s "$next/$c" ] || return 1; done
	stage_sets "$next" || { error "nft 校验未通过，仍使用现有规则。"; return 1; }
	for c in mihomo mosdns; do
		component "$c"; if owned; then readers="$readers $c"; fi
	done
	[ ! -e "$RDIR/swapping" ] || { error "检测到未完成切换，请先检查规则目录。"; return 1; }
	if [ -d "$current" ]; then mv "$current" "$RDIR/swapping" || return 1; fi
	if ! mv "$next" "$current"; then
		[ ! -d "$RDIR/swapping" ] || mv "$RDIR/swapping" "$current"
		return 1
	fi
	if ! nft -f "$RUN/sets.nft" || ! reload_readers "$readers"; then
		mv "$current" "$next" || return 1
		if [ -d "$RDIR/swapping" ]; then
			mv "$RDIR/swapping" "$current" && load_sets "$current" && reload_readers "$readers" || failed=1
		fi
		if [ "$failed" = 1 ]; then error "发布失败且恢复异常，请检查核心与集合。"; else error "未通过发布检查，已撤销新文件。"; fi
		return 1
	fi
	if [ -d "$RDIR/swapping" ]; then
		forget_generation "$old" && mv "$RDIR/swapping" "$old" || return 1
	fi
	note "已发布 MosDNS、Mihomo 和 nft 双栈规则。"
}

sync_rules() {
	local next="$RUN/incoming" f unchanged=1
	mkdir -p "$RDIR" && forget_generation "$next" && mkdir "$next" || return 1
	if ! fetch_rules "$next"; then forget_generation "$next"; error "规则下载、格式或条数校验失败，旧版未动。"; return 1; fi
	for f in cn4 cn6 direct.txt proxy.txt direct.list proxy.list; do
		cmp -s "$next/$f" "$RDIR/current/$f" || unchanged=0
	done
	if [ "$unchanged" = 1 ]; then
		forget_generation "$next" || return 1
		nft list set inet tewa_split cn4 >/dev/null 2>&1 && nft list set inet tewa_split cn6 >/dev/null 2>&1 || load_sets "$RDIR/current" || return 1
		note "上游内容未变，未重启核心。"
	else
		forget_generation "$RDIR/next" && mkdir "$RDIR/next" || return 1
		for f in cn4 cn6 direct.txt proxy.txt direct.list proxy.list cn4.count cn6.count direct.txt.count proxy.txt.count created; do
			cp "$next/$f" "$RDIR/next/$f" || return 1
		done
		forget_generation "$next" || return 1
		publish_rules "$RDIR/next" || return 1
	fi
	date +%s > "$RUN/sync.time"
}
