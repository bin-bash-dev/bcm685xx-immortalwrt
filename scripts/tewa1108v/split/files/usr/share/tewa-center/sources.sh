#!/bin/sh
# Private multi-subscription storage. URLs are only read from or written to 0600 files.

if [ "${TEWA_SOURCES_LOADED:-0}" != 1 ]; then
TEWA_SOURCES_LOADED=1

src_dir() { printf '%s/sources' "$BASE"; }

src_first_line() {
	if command -v first_line >/dev/null 2>&1; then first_line "$1"; return; fi
	local v=
	if [ -r "$1" ]; then IFS= read -r v < "$1" || :; fi
	printf '%s' "$v"
}

src_attached() {
	if command -v gateway_active >/dev/null 2>&1; then gateway_active; else [ -f "$RUN/attached" ]; fi
}

# Caller holds the shared center lock (fd 9) after the first successful call.
# Fail closed when flock is missing; never fall back to unlocked writes.
src_lock() {
	[ "${SRC_LOCKED:-0}" = 1 ] && return 0
	SRC_LOCK_ERR=
	if ! command -v flock >/dev/null 2>&1; then SRC_LOCK_ERR=no_flock; return 1; fi
	mkdir -p "$RUN" 2>/dev/null || { SRC_LOCK_ERR=busy; return 1; }
	if [ -L "$RUN/lock" ] || ! ( : >> "$RUN/lock" ) 2>/dev/null; then SRC_LOCK_ERR=busy; return 1; fi
	exec 9>"$RUN/lock"
	flock -n 9 || { exec 9>&-; SRC_LOCK_ERR=busy; return 1; }
	SRC_LOCKED=1
	return 0
}

valid_source_id() {
	local id="$1" n
	[ "${#id}" -le 14 ] || return 1
	case "$id" in s?*) n="${id#s}" ;; *) return 1 ;; esac
	case "$n" in ''|0*|*[!0-9]*) return 1 ;; esac
	return 0
}

valid_source_label() {
	local l="$1"
	[ -n "$l" ] && [ "${#l}" -le 64 ] || return 1
	case "$l" in *[[:cntrl:]]*|*\\*|*\"*|*"'"*) return 1 ;; esac
	case "$l" in [[:space:]]*|*[[:space:]]) return 1 ;; esac
	return 0
}

source_valid_url() {
	if command -v valid_url >/dev/null 2>&1; then valid_url "$1"; return; fi
	[ "${#1}" -le 4096 ] || return 1
	case "$1" in *[[:space:][:cntrl:]]*|*"'"*|*\\*|*\"*) return 1 ;; esac
	printf '%s\n' "$1" | grep -Eq '^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/.+'
}

src_exists() {
	local id="$1" d i l tab
	valid_source_id "$id" || return 1
	d="$(src_dir)"
	[ -s "$d/$id.url" ] && [ -f "$d/index" ] || return 1
	tab=$(printf '\t')
	while IFS="$tab" read -r i l || [ -n "$i" ]; do
		if [ "$i" = "$id" ] && [ -n "$l" ]; then return 0; fi
	done < "$d/index"
	return 1
}

src_url() {
	local id="$1"
	valid_source_id "$id" || return 1
	[ -f "$(src_dir)/$id.url" ] || return 1
	src_first_line "$(src_dir)/$id.url"
}

src_current_id() {
	local id d
	d="$(src_dir)"
	id="$(src_first_line "$d/current")"
	if valid_source_id "$id" && src_exists "$id"; then printf '%s' "$id"; fi
	return 0
}

# Selected source URL only when consistent with the active subscription file.
src_active_url() {
	local id u legacy
	id="$(src_current_id)"
	[ -n "$id" ] || return 0
	u="$(src_url "$id")"
	[ -n "$u" ] || return 0
	if [ -f "$BASE/subscription.url" ]; then
		legacy="$(src_first_line "$BASE/subscription.url")"
		[ "$legacy" = "$u" ] || return 0
	fi
	printf '%s' "$u"
}

src_count() {
	local d n=0 i l tab
	d="$(src_dir)"
	[ -f "$d/index" ] || { printf '0'; return 0; }
	tab=$(printf '\t')
	while IFS="$tab" read -r i l || [ -n "$i" ]; do
		if valid_source_id "$i" && [ -n "$l" ] && [ -s "$d/$i.url" ]; then n=$((n + 1)); fi
	done < "$d/index"
	printf '%s' "$n"
}

# Write a private single-line file via rename in the same directory.
src_write_private() {
	local target="$1" content="$2"
	printf '%s\n' "$content" > "$target.new" || { rm -f "$target.new"; return 1; }
	chmod 600 "$target.new" || { rm -f "$target.new"; return 1; }
	mv -f "$target.new" "$target" || { rm -f "$target.new"; return 1; }
}

src_prepare_dir() {
	local d
	d="$(src_dir)"
	mkdir -p "$d" || return 1
	chmod 700 "$d" || return 1
}

# Read-only preview of the next monotonic id; never creates directories or files.
src_peek_next_id() {
	local d s seq=0 max=0 n tab iid il
	d="$(src_dir)"
	s="$(src_first_line "$d/seq")"
	case "$s" in ''|*[!0-9]*|0*) seq=0 ;; *) [ "${#s}" -le 8 ] && seq="$s" ;; esac
	max="$seq"
	if [ -f "$d/index" ]; then
		tab=$(printf '\t')
		while IFS="$tab" read -r iid il || [ -n "$iid" ]; do
			case "$iid" in s[1-9]*) n="${iid#s}" ;; *) continue ;; esac
			case "$n" in *[!0-9]*) continue ;; esac
			if [ "${#n}" -le 8 ] && [ "$n" -gt "$max" ]; then max="$n"; fi
		done < "$d/index"
	fi
	printf 's%s' "$((max + 1))"
}

# Monotonic numeric suffix: deleted ids are never reissued to stale clients.
src_next_id_locked() {
	local d id
	d="$(src_dir)"
	src_prepare_dir || return 1
	id="$(src_peek_next_id)" || return 1
	valid_source_id "$id" || return 1
	printf '%s\n' "${id#s}" > "$d/seq.new" && chmod 600 "$d/seq.new" && mv -f "$d/seq.new" "$d/seq" || {
		rm -f "$d/seq.new"; return 1
	}
	printf '%s' "$id"
}

src_commit_index_locked() {
	local d
	d="$(src_dir)"
	chmod 600 "$d/index.new" && mv -f "$d/index.new" "$d/index"
}

# Convert a pre-existing single subscription into the first source entry.
# Caller must hold the write lock; called only from authorized write paths.
sources_migrate_locked() {
	local d u id
	[ ! -f "$(src_dir)/index" ] || return 0
	u="$(src_first_line "$BASE/subscription.url")"
	[ -n "$u" ] || return 0
	source_valid_url "$u" || return 0
	d="$(src_dir)"
	src_prepare_dir || return 1
	id="$(src_next_id_locked)" || return 1
	valid_source_id "$id" || return 1
	src_write_private "$d/$id.url" "$u" || { rm -f "$d/$id.url"; return 1; }
	if printf '%s\t%s\n' "$id" '默认订阅' > "$d/index.new" && src_commit_index_locked; then
		if src_write_private "$d/current" "$id"; then return 0; fi
	fi
	rm -f "$d/index.new" "$d/$id.url" "$d/index"
	return 1
}

# Emit only id<TAB>label pairs; never emit URLs.
sources_list_tsv() {
	local d i l tab
	d="$(src_dir)"
	[ -f "$d/index" ] || return 0
	tab=$(printf '\t')
	while IFS="$tab" read -r i l || [ -n "$i" ]; do
		if valid_source_id "$i" && valid_source_label "$l" && [ -s "$d/$i.url" ]; then
			printf '%s\t%s\n' "$i" "$l"
		fi
	done < "$d/index"
}

src_mark_stale_locked() {
	mkdir -p "$BASE" || return 1
	src_write_private "$BASE/profile.stale" 1
}

src_clear_stale() {
	rm -f "$BASE/profile.stale"
}

sources_add_locked() {
	local label="$1" url="$2" d id existing i l tab
	SRC_LAST_ID=
	if ! valid_source_label "$label"; then SRC_MSG="名称需为 1-64 个字符，且不含首尾空白、引号、反斜杠或控制字符"; return 1; fi
	if ! source_valid_url "$url"; then SRC_MSG="请提供可信的 HTTPS 订阅地址"; return 1; fi
	if src_attached; then SRC_MSG="先撤销接管再添加订阅来源"; return 1; fi
	if [ "$(src_count)" -ge 32 ]; then SRC_MSG="订阅来源数量已达上限（32）"; return 1; fi
	src_prepare_dir || { SRC_MSG="存储目录创建失败"; return 1; }
	d="$(src_dir)"
	tab=$(printf '\t')
	if [ -f "$d/index" ]; then
		while IFS="$tab" read -r i l || [ -n "$i" ]; do
			if valid_source_id "$i" && [ -s "$d/$i.url" ]; then
				existing="$(src_url "$i")"
				if [ "$existing" = "$url" ]; then SRC_MSG="相同订阅地址已存在"; return 1; fi
			fi
		done < "$d/index"
	fi
	id="$(src_next_id_locked)"
	if ! valid_source_id "$id"; then SRC_MSG="来源编号分配失败"; return 1; fi
	if ! src_write_private "$d/$id.url" "$url"; then SRC_MSG="保存来源失败，原状态未变"; return 1; fi
	if [ -f "$d/index" ]; then
		while IFS="$tab" read -r i l || [ -n "$i" ]; do
			if valid_source_id "$i" && [ -n "$l" ] && [ -s "$d/$i.url" ] && [ "$i" != "$id" ]; then
				printf '%s\t%s\n' "$i" "$l"
			fi
		done < "$d/index" > "$d/index.new" || {
			rm -f "$d/index.new" "$d/$id.url"; SRC_MSG="写入来源索引失败，原状态未变"; return 1;
		}
	fi
	if ! printf '%s\t%s\n' "$id" "$label" >> "$d/index.new"; then
		rm -f "$d/index.new" "$d/$id.url"; SRC_MSG="写入来源索引失败，原状态未变"; return 1
	fi
	if ! src_commit_index_locked; then
		rm -f "$d/index.new" "$d/$id.url"
		SRC_MSG="提交来源索引失败，原状态未变"; return 1
	fi
	SRC_LAST_ID="$id"
	SRC_MSG="已添加订阅来源（编号 $id），切换并重新生成配置后生效"
	return 0
}
sources_rename_locked() {
	local id="$1" label="$2" d i l tab found=0
	if ! src_exists "$id"; then SRC_MSG="订阅来源不存在或已删除"; return 1; fi
	if ! valid_source_label "$label"; then SRC_MSG="名称需为 1-64 个字符，且不含首尾空白、引号、反斜杠或控制字符"; return 1; fi
	if src_attached; then SRC_MSG="先撤销接管再重命名订阅来源"; return 1; fi
	d="$(src_dir)"
	tab=$(printf '\t')
	while IFS="$tab" read -r i l || [ -n "$i" ]; do
		if valid_source_id "$i" && [ -n "$l" ] && [ -s "$d/$i.url" ]; then
			if [ "$i" = "$id" ]; then printf '%s\t%s\n' "$i" "$label"; found=1
			else printf '%s\t%s\n' "$i" "$l"; fi
		fi
	done < "$d/index" > "$d/index.new" || { rm -f "$d/index.new"; SRC_MSG="重命名失败，原状态未变"; return 1; }
	if [ "$found" != 1 ] || ! src_commit_index_locked; then
		rm -f "$d/index.new"; SRC_MSG="重命名失败，原状态未变"; return 1
	fi
	SRC_MSG="已重命名订阅来源"
	return 0
}

sources_remove_locked() {
	local id="$1" d i l cur tab
	if ! src_exists "$id"; then SRC_MSG="订阅来源不存在或已删除"; return 1; fi
	if src_attached; then SRC_MSG="先撤销接管再删除订阅来源"; return 1; fi
	cur="$(src_current_id)"
	if [ "$id" = "$cur" ]; then SRC_MSG="当前使用的来源不可删除，请先切换到其他来源"; return 1; fi
	d="$(src_dir)"
	tab=$(printf '\t')
	while IFS="$tab" read -r i l || [ -n "$i" ]; do
		if [ "$i" != "$id" ] && valid_source_id "$i" && [ -n "$l" ] && [ -s "$d/$i.url" ]; then
			printf '%s\t%s\n' "$i" "$l"
		fi
	done < "$d/index" > "$d/index.new" || { rm -f "$d/index.new"; SRC_MSG="删除失败，原状态未变"; return 1; }
	if ! src_commit_index_locked; then rm -f "$d/index.new"; SRC_MSG="删除失败，原状态未变"; return 1; fi
	rm -f "$d/$id.url"
	SRC_MSG="已删除订阅来源"
	return 0
}

sources_activate_locked() {
	local id="$1" d u had_old=0 restored=1
	SRC_MSG=
	if ! src_exists "$id"; then SRC_MSG="订阅来源不存在或已删除"; return 1; fi
	if src_attached; then SRC_MSG="正在接管中，请先撤销接管后再切换订阅来源"; return 1; fi
	u="$(src_url "$id")"
	if ! source_valid_url "$u"; then SRC_MSG="来源地址无效，未做任何更改"; return 1; fi
	d="$(src_dir)"
	# Stage everything (plus rollback copy) before publishing; stale flag goes live first.
	had_old=0
	if [ -f "$BASE/subscription.url" ]; then
		had_old=1
		if ! cp "$BASE/subscription.url" "$BASE/subscription.url.prev" 2>/dev/null || ! chmod 600 "$BASE/subscription.url.prev"; then
			rm -f "$BASE/subscription.url.prev"; SRC_MSG="切换失败，原订阅未改动"; return 1
		fi
	fi
	if ! printf '%s\n' "$u" > "$BASE/subscription.url.new" || ! chmod 600 "$BASE/subscription.url.new" || \
	   ! printf '%s\n' 1 > "$BASE/profile.stale.new" || ! chmod 600 "$BASE/profile.stale.new" || \
	   ! printf '%s\n' "$id" > "$d/current.new" || ! chmod 600 "$d/current.new"; then
		rm -f "$BASE/subscription.url.new" "$BASE/profile.stale.new" "$d/current.new" "$BASE/subscription.url.prev"
		SRC_MSG="切换失败，原订阅未改动"; return 1
	fi
	if ! mv -f "$BASE/profile.stale.new" "$BASE/profile.stale"; then
		rm -f "$BASE/subscription.url.new" "$BASE/profile.stale.new" "$d/current.new" "$BASE/subscription.url.prev"
		SRC_MSG="切换失败，无法标记配置待更新，原订阅未改动"; return 1
	fi
	if ! mv -f "$BASE/subscription.url.new" "$BASE/subscription.url"; then
		rm -f "$BASE/subscription.url.new" "$d/current.new" "$BASE/subscription.url.prev"
		SRC_MSG="切换失败，无法更新订阅地址"; return 1
	fi
	if ! mv -f "$d/current.new" "$d/current"; then
		restored=1
		if [ "$had_old" = 1 ]; then
			mv -f "$BASE/subscription.url.prev" "$BASE/subscription.url" || restored=0
		else
			rm -f "$BASE/subscription.url" || restored=0
		fi
		rm -f "$d/current.new" "$BASE/subscription.url.prev"
		if [ "$restored" = 1 ]; then SRC_MSG="切换失败，已恢复原订阅与当前来源"
		else SRC_MSG="切换失败且回滚异常，配置已标记待更新并拒绝生成不一致配置"; fi
		return 1
	fi
	rm -f "$BASE/subscription.url.prev"
	SRC_MSG="已切换订阅来源，已标记配置待重新生成；重新生成并启动 Mihomo 后生效"
	return 0
}

# Legacy save(kind=subscription) keeps working; never creates a source dir here.
# Caller holds the lock and marks stale before publishing a replacement URL.
# $2 is retained for compatibility and ignored here.
sources_legacy_saved_locked() {
	local url="$1" d i l existing tab
	d="$(src_dir)"
	[ -d "$d" ] || return 0
	[ -f "$d/index" ] || return 0
	tab=$(printf '\t')
	while IFS="$tab" read -r i l || [ -n "$i" ]; do
		if valid_source_id "$i" && [ -s "$d/$i.url" ]; then
			existing="$(src_url "$i")"
			if [ "$existing" = "$url" ]; then
				if src_write_private "$d/current" "$i"; then return 0; fi
				rm -f "$d/current"
				return 1
			fi
		fi
	done < "$d/index"
	rm -f "$d/current" || return 1
	return 0
}
src_config_uses_url() {
	local u="$1" line
	[ -f "$BASE/mihomo.yaml" ] || return 1
	while IFS= read -r line || [ -n "$line" ]; do
		if [ "$line" = "    url: '$u'" ]; then return 0; fi
	done < "$BASE/mihomo.yaml"
	return 1
}

src_local_note() {
	local awker="${LIB:-/usr/share/tewa-center}/provider.awk"
	if [ -s "$BASE/nodes.yaml" ] && [ -f "$awker" ]; then
		if awk -f "$awker" "$BASE/nodes.yaml" >/dev/null 2>&1; then
			printf '本地节点缓存校验通过'
		else
			printf '本地节点缓存格式异常'
		fi
	elif [ -s "$BASE/nodes.yaml" ]; then
		printf '本地存在节点文件但未做格式校验'
	else
		printf '本地暂无缓存节点文件'
	fi
}

# ok=1 only when the active source's provider was actually refreshed online.
sources_refresh_locked() {
	local id="$1" u cur reason
	SRC_MSG=
	if ! src_exists "$id"; then SRC_MSG="订阅来源不存在或已删除"; return 1; fi
	u="$(src_url "$id")"
	if ! source_valid_url "$u"; then SRC_MSG="来源地址格式无效，无法刷新"; return 1; fi
	cur="$(src_current_id)"
	if [ "$id" != "$cur" ] || [ "$(src_first_line "$BASE/subscription.url")" != "$u" ]; then
		reason="该来源不是当前生效订阅，请先在未接管时切换来源"
	elif [ -e "$BASE/profile.stale" ] || ! src_config_uses_url "$u"; then
		reason="当前 Mihomo 配置未对应该来源，请先撤销接管并重新生成配置"
	elif [ ! -s "$BASE/controller.header" ]; then
		reason="缺少本机控制器凭据，请先生成配置"
	else
		component mihomo
		if owned; then
			# Redirect curl stderr: TLS/host errors may embed the subscription hostname.
			if update_nodes >/dev/null 2>&1; then
				mkdir -p "$RUN" && date +%s > "$RUN/source.refresh.new" && mv -f "$RUN/source.refresh.new" "$RUN/source.refresh" || :
				SRC_MSG="已在线刷新当前来源的 Mihomo 节点（只影响新连接）"
				return 0
			fi
			SRC_MSG="节点在线刷新失败，旧配置与旧节点未改动"
			return 1
		fi
		reason="Mihomo 未在本中心托管运行"
	fi
	SRC_MSG="仅完成本地校验，尚未联网刷新节点（$reason；$(src_local_note)）"
	return 1
}

fi
