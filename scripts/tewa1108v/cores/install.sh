#!/bin/sh
# Offline per-core installer for a root-controlled, hash-verified local bundle. Never downloads or starts services.
set -eu
set -f

CORES=/usr/libexec/tewa-cores
RUN=/var/run/tewa-center
BUNDLE=
STAGE_ROOT=
STAGE_INPUT=
ACTION=
LOCK_DIR=
want_mihomo=0
want_mosdns=0
want_adg=0

usage() {
    printf '%s\n' '用法: sh install.sh --bundle DIR (--core mihomo|mosdns|adg|all) [--core ...] (--verify | --install | --rollback) [--stage DIR]' >&2
    exit 2
}

die() {
    printf '安装器错误: %s\n' "$1" >&2
    exit 1
}

cleanup() {
    for base in mihomo mosdns AdGuardHome; do
        for suffix in new old.tmp oldsha.tmp oldtag.tmp tag.new rb.tmp rbtag.tmp; do
            rm -f "$CORES/.$base.$suffix.$$" 2>/dev/null || true
        done
    done
    if [ -n "$LOCK_DIR" ] && [ -f "$LOCK_DIR/owner" ]; then
        owner_pid=
        IFS= read -r owner_pid < "$LOCK_DIR/owner" || true
        if [ "$owner_pid" = "$$" ]; then
            rm -f "$LOCK_DIR/owner" 2>/dev/null || true
        fi
    fi
    if [ -n "$LOCK_DIR" ]; then
        rmdir "$LOCK_DIR" 2>/dev/null || true
    fi
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --bundle)
            [ "$#" -ge 2 ] || usage
            [ -z "$BUNDLE" ] || usage
            BUNDLE=$2; shift 2 ;;
        --core)
            [ "$#" -ge 2 ] || usage
            case "$2" in
                mihomo) want_mihomo=1 ;;
                mosdns) want_mosdns=1 ;;
                adg) want_adg=1 ;;
                all) want_mihomo=1; want_mosdns=1; want_adg=1 ;;
                *) usage ;;
            esac
            shift 2 ;;
        --verify|--install|--rollback)
            [ -z "$ACTION" ] || usage
            ACTION=${1#--}; shift ;;
        --stage)
            [ "$#" -ge 2 ] || usage
            [ -z "$STAGE_INPUT" ] || usage
            [ "$2" != "/" ] || usage
            STAGE_INPUT=$2; shift 2 ;;
        *) usage ;;
    esac
done

[ -n "$BUNDLE" ] && [ -n "$ACTION" ] || usage
if [ "$want_mihomo" = 0 ] && [ "$want_mosdns" = 0 ] && [ "$want_adg" = 0 ]; then
    printf '必须显式指定 --core。\n' >&2
    exit 2
fi

assert_no_symlink_chain() {
    raw=$1
    case "$raw" in ""|-*|*[[:cntrl:]]*) die "路径含非法字符" ;; esac
    abs=0
    case "$raw" in /*) abs=1 ;; esac
    prefix=
    old_ifs=$IFS
    IFS=/
    set -- $raw
    IFS=$old_ifs
    for seg in "$@"; do
        if [ -n "$seg" ] && [ "$seg" != "." ]; then
            if [ "$abs" = 1 ]; then prefix="/$seg"; abs=0; elif [ -z "$prefix" ]; then prefix=$seg; else prefix="$prefix/$seg"; fi
            [ ! -L "$prefix" ] || die "路径包含符号链接: $prefix"
        fi
    done
}

check_meta() {
    mp=$1
    kind=$2
    line=$(ls -ldn "$mp" 2>/dev/null) || die "无法读取权限/属主信息: $mp"
    set -- $line
    perms=${1:-}
    uid=${3:-}
    [ "${#perms}" = 10 ] || die "权限格式异常: $mp"
    case "$kind" in
        bundle)
            case "$perms" in ?????w????|????????w?) die "bundle 文件或目录 group/other 可写，拒绝使用: $mp" ;; esac
            if [ -z "$STAGE_ROOT" ] && [ "$uid" != "0" ]; then die "bundle 必须由 root 拥有: $mp"; fi
            ;;
        ancestor)
            case "$perms" in
                ????????wt) ;;
                ?????w????) die "父目录 group 可写，路径不可信: $mp" ;;
                ????????w?) die "父目录 other 可写且无 sticky 位，路径不可信: $mp" ;;
            esac
            if [ -z "$STAGE_ROOT" ] && [ "$uid" != "0" ]; then die "父目录必须由 root 拥有: $mp"; fi
            ;;
        target)
            case "$perms" in ?????w????|????????w?) die "目标核心目录权限不安全: $mp" ;; esac
            ;;
    esac
}

check_regular_file() {
    [ -f "$1" ] && [ ! -L "$1" ] || die "应为普通文件且非符号链接: $1"
    check_meta "$1" bundle
}

check_ancestors() {
    parent=${1%/*}
    if [ -z "$parent" ]; then parent=/; fi
    [ "$parent" != "$1" ] || return 0
    [ -d "$parent" ] && [ ! -L "$parent" ] || die "父目录不是普通目录或为符号链接: $parent"
    check_meta "$parent" ancestor
    target=$parent
    old_ifs=$IFS
    IFS=/
    set -- $target
    IFS=$old_ifs
    prefix=/
    for seg in "$@"; do
        if [ -n "$seg" ]; then
            prefix="${prefix%/}/$seg"
            [ -d "$prefix" ] && [ ! -L "$prefix" ] || die "父目录不是普通目录或为符号链接: $prefix"
            check_meta "$prefix" ancestor
        fi
    done
}

check_target_slot() {
    tp=$1
    if [ -e "$tp" ] || [ -L "$tp" ]; then
        [ -f "$tp" ] && [ ! -L "$tp" ] || die "目标位置不是普通文件或含符号链接: $tp"
        line=$(ls -ldn "$tp" 2>/dev/null) || die "无法读取目标权限: $tp"
        set -- $line
        perms=${1:-}
        case "$perms" in ?????w????|????????w?) die "目标文件 group/other 可写，拒绝覆盖: $tp" ;; esac
    fi
}

elf_aarch64() {
    if command -v od >/dev/null 2>&1; then
        hex=$(dd if="$1" bs=20 count=1 2>/dev/null | od -An -tx1 2>/dev/null | tr -d ' \n')
    else
        hex=$(dd if="$1" bs=20 count=1 2>/dev/null | hexdump -n 20 -v -e '20/1 "%02x"' 2>/dev/null | tr -d ' \n')
    fi
    [ "${#hex}" = 40 ] || return 1
    awk -v h="$hex" 'BEGIN { t=substr(h,33,4); m=substr(h,37,4); exit !((t=="0200" || t=="0300") && m=="b700") }'
}

sha_of() {
    sha_out=$(sha256sum "$1") || return 1
    printf '%s' "${sha_out%% *}"
}

size_of() {
    size_out=$(wc -c < "$1") || return 1
    printf '%s' "$size_out" | tr -d ' \t\n'
}

free_kb() {
    df -Pk "$1" 2>/dev/null | awk 'END { print $4 }'
}

file_kb() {
    awk -v s="$1" 'BEGIN { printf "%d", int((s + 1023) / 1024) }'
}

core_fields() {
    case "$1" in
        mihomo) c_bin=$mihomo_bin; c_tag=$mihomo_tag; c_size=$mihomo_size; c_sha=$mihomo_sha; process_name=mihomo ;;
        mosdns) c_bin=$mosdns_bin; c_tag=$mosdns_tag; c_size=$mosdns_size; c_sha=$mosdns_sha; process_name=mosdns ;;
        adg) c_bin=$adg_bin; c_tag=$adg_tag; c_size=$adg_size; c_sha=$adg_sha; process_name=AdGuardHome ;;
        *) die "未知组件 $1" ;;
    esac
    bin_path="$CORES/$c_bin"
}

valid_tag() {
    vt=$1
    case "$vt" in v*.*.*) ;; *) return 1 ;; esac
    [ "${#vt}" -le 32 ] || return 1
    rest=${vt#v}
    case "$rest" in ""|*[!0-9.]*|.*|*.|*..*) return 1 ;; esac
    return 0
}

guard_live_environment() {
    [ -z "$STAGE_ROOT" ] || return 0
    for tool in id uname sha256sum awk df wc dd tr mkdir rmdir rm cp mv chmod ls pidof flock; do
        command -v "$tool" >/dev/null 2>&1 || die "缺少前提工具: $tool"
    done
    [ "$(id -u 2>/dev/null)" = "0" ] || die "实机安装/回退必须以 root 运行"
    case "$(uname -m)" in aarch64|arm64) ;; *) die "仅支持 ARM64 (aarch64) OpenWrt" ;; esac
    [ -f /etc/openwrt_release ] || die "未检测到 OpenWrt（缺少 /etc/openwrt_release）"
}

guard_not_attached_or_running() {
    [ -z "$STAGE_ROOT" ] || return 0
    if [ -e "$RUN/attached" ] || [ -L "$RUN/attached" ]; then
        printf '安装器错误: 接管仍处于 attached 状态，请先用控制中心撤销接管\n' >&2
        return 1
    fi
    for comp in $selected; do
        core_fields "$comp"
        if pidof "$process_name" >/dev/null 2>&1; then
            printf '安装器错误: 核心进程仍在运行（%s），请先显式停止对应服务\n' "$process_name" >&2
            return 1
        fi
        if [ -x "/etc/init.d/tewa-$comp" ] && "/etc/init.d/tewa-$comp" running >/dev/null 2>&1; then
            printf '安装器错误: 服务 tewa-%s 仍在运行，请先显式停止对应服务\n' "$comp" >&2
            return 1
        fi
    done
    return 0
}

acquire_lock() {
    mkdir -p "$RUN" 2>/dev/null || die "无法创建运行锁父目录"
    [ -d "$RUN" ] && [ ! -L "$RUN" ] || die "运行锁目录异常"
    candidate="$RUN/.cores-install.lock"
    if ! mkdir "$candidate" 2>/dev/null; then
        die "已有核心安装/回退任务持锁，或存在残留锁目录"
    fi
    LOCK_DIR=$candidate
    printf '%s\n' "$$" > "$LOCK_DIR/owner" || die "无法写入锁属主记录"
}

acquire_center_lock() {
    [ -z "$STAGE_ROOT" ] || return 0
    command -v flock >/dev/null 2>&1 || die "实机安装/回退缺少前提工具: flock"
    [ ! -L "$RUN/lock" ] || die "共享锁文件为符号链接，拒绝使用: $RUN/lock"
    if [ -e "$RUN/lock" ]; then
        [ -f "$RUN/lock" ] || die "共享锁路径不是普通文件: $RUN/lock"
    fi
    exec 9>"$RUN/lock" || die "无法打开共享锁文件: $RUN/lock"
    flock -n 9 || die "控制中心或 guard 正持有共享锁（$RUN/lock），拒绝并发安装/回退"
}

verify_bundle_common() {
    assert_no_symlink_chain "$BUNDLE"
    BUNDLE=$(CDPATH= cd "$BUNDLE" 2>/dev/null && pwd -P) || die "bundle 目录不可访问"
    [ -d "$BUNDLE" ] || die "bundle 不是目录"
    check_meta "$BUNDLE" bundle
    check_ancestors "$BUNDLE"
    root_count=$(ls -1A "$BUNDLE" 2>/dev/null | wc -l | tr -d ' \n')
    [ "$root_count" = "9" ] || die "bundle 根目录条目数量异常（只允许 9 个固定条目，不得有多余文件）"
    for rel in AdGuardHome README.txt install.list manifest.json manifest.sha256 SHA256SUMS mihomo mosdns licenses; do
        [ -e "$BUNDLE/$rel" ] && [ ! -L "$BUNDLE/$rel" ] || die "bundle 缺少固定条目或为符号链接: $rel"
    done
    [ -d "$BUNDLE/licenses" ] || die "licenses 不是普通目录"
    lic_count=$(ls -1A "$BUNDLE/licenses" 2>/dev/null | wc -l | tr -d ' \n')
    [ "$lic_count" = "3" ] || die "licenses 目录条目数量异常"
    for rel in licenses/AdGuardHome.LICENSE licenses/mihomo.LICENSE licenses/mosdns.LICENSE README.txt install.list manifest.json manifest.sha256 SHA256SUMS AdGuardHome mihomo mosdns; do
        check_regular_file "$BUNDLE/$rel"
    done
    awk '{ if (NR != 1 || length($0) != (66 + length("manifest.json")) || length($1) != 64 || $1 ~ /[^0-9a-f]/ || substr($0,65,2) != "  " || substr($0,67) != "manifest.json") bad=1 } END { exit (bad || NR != 1) }' "$BUNDLE/manifest.sha256" || die "manifest.sha256 格式不合法"
    awk '{
        if (NF != 2 || length($1) != 64 || $1 ~ /[^0-9a-f]/) { bad=1; exit }
        p = $2
        if (substr($0,65,2) != "  " || length($0) != 66 + length(p)) { bad=1; exit }
        ok = (p == "AdGuardHome" || p == "README.txt" || p == "install.list" ||
              p == "licenses/AdGuardHome.LICENSE" || p == "licenses/mihomo.LICENSE" || p == "licenses/mosdns.LICENSE" ||
              p == "manifest.json" || p == "mihomo" || p == "mosdns")
        if (!ok || (p in seen)) { bad=1; exit }
        seen[p] = 1; n++
    } END { exit (bad || n != 9) }' "$BUNDLE/SHA256SUMS" || die "SHA256SUMS 含非法哈希、路径、重复或行数错误"
    (CDPATH= cd "$BUNDLE" && sha256sum -c manifest.sha256 >/dev/null && sha256sum -c SHA256SUMS >/dev/null) || die "bundle SHA256SUMS 校验失败（文件被篡改或不完整）"
}

load_install_list() {
    awk '
    {
        if (NF != 5 || ($1 " " $2 " " $3 " " $4 " " $5) != $0) { bad=1; exit }
        c=$1; b=$2; t=$3; sz=$4; h=$5
        if (c=="mihomo") { eb="mihomo" } else if (c=="mosdns") { eb="mosdns" } else if (c=="adg") { eb="AdGuardHome" } else { bad=1; exit }
        if (b != eb || sz ~ /[^0-9]/ || sz == "" || length(h) != 64 || h ~ /[^0-9a-f]/ || length(t) > 32) { bad=1; exit }
        if (substr(t,1,1) != "v" || t ~ /[^v0-9.]/ || t ~ /\.\./) { bad=1; exit }
        if (seen[c]++) { bad=1; exit }
        n++
    } END { exit (bad || n != 3) }' "$BUNDLE/install.list" || die "install.list 格式或字段白名单不合法"
    mihomo_bin=; mihomo_tag=; mihomo_size=; mihomo_sha=
    mosdns_bin=; mosdns_tag=; mosdns_size=; mosdns_sha=
    adg_bin=; adg_tag=; adg_size=; adg_sha=
    while IFS=' ' read -r l_comp l_bin l_tag l_size l_sha; do
        valid_tag "$l_tag" || die "install.list 版本号格式不合法"
        case "$l_comp" in
            mihomo) mihomo_bin=$l_bin; mihomo_tag=$l_tag; mihomo_size=$l_size; mihomo_sha=$l_sha ;;
            mosdns) mosdns_bin=$l_bin; mosdns_tag=$l_tag; mosdns_size=$l_size; mosdns_sha=$l_sha ;;
            adg) adg_bin=$l_bin; adg_tag=$l_tag; adg_size=$l_size; adg_sha=$l_sha ;;
        esac
    done < "$BUNDLE/install.list"
    [ -n "$mihomo_sha" ] && [ -n "$mosdns_sha" ] && [ -n "$adg_sha" ] || die "install.list 缺少组件"
}

verify_bundle_core() {
    core_fields "$1"
    src="$BUNDLE/$c_bin"
    [ "$(size_of "$src")" = "$c_size" ] || die "核心大小与 install.list 不符: $c_bin"
    [ "$(sha_of "$src")" = "$c_sha" ] || die "核心 SHA-256 与 install.list 不符: $c_bin"
    elf_aarch64 "$src" || die "核心不是 ARM64 ELF 可执行文件: $c_bin"
}

trap cleanup EXIT
trap 'exit 1' HUP INT TERM

if [ -n "$STAGE_INPUT" ]; then
    assert_no_symlink_chain "$STAGE_INPUT"
    STAGE_ROOT=$(CDPATH= cd "$STAGE_INPUT" 2>/dev/null && pwd -P) || die "--stage 目录不可访问"
    [ -d "$STAGE_ROOT" ] && [ "$STAGE_ROOT" != "/" ] || die "--stage 不能是根目录"
    CORES="$STAGE_ROOT/usr/libexec/tewa-cores"
    RUN="$STAGE_ROOT/var/run/tewa-center"
fi
assert_no_symlink_chain "$BUNDLE"
BUNDLE=$(CDPATH= cd "$BUNDLE" 2>/dev/null && pwd -P) || die "bundle 目录不可访问"
if [ -n "$STAGE_ROOT" ]; then
    case "$BUNDLE" in "$STAGE_ROOT"|"$STAGE_ROOT"/*) die "bundle 不能位于 --stage 内部" ;; esac
    case "$STAGE_ROOT" in "$BUNDLE"|"$BUNDLE"/*) die "--stage 不能位于 bundle 内部" ;; esac
fi

verify_bundle_common
load_install_list
selected=
[ "$want_mihomo" = 1 ] && selected="$selected mihomo"
[ "$want_mosdns" = 1 ] && selected="$selected mosdns"
[ "$want_adg" = 1 ] && selected="$selected adg"


if [ "$ACTION" = verify ]; then
    for comp in $selected; do
        verify_bundle_core "$comp"
        core_fields "$comp"
        printf 'bundle 校验通过: %s %s (%s)\n' "$comp" "$c_tag" "$c_sha"
    done
    exit 0
fi

guard_live_environment
if [ ! -d "$CORES" ]; then
    [ "$ACTION" = install ] || die "目标核心目录不存在，无可回退内容"
    assert_no_symlink_chain "$CORES"
    mkdir -p "$CORES" || die "无法创建目标核心目录"
fi
[ -d "$CORES" ] && [ ! -L "$CORES" ] || die "目标核心目录异常"
assert_no_symlink_chain "$CORES"
check_meta "$CORES" target
acquire_lock
acquire_center_lock
guard_not_attached_or_running

for comp in $selected; do
    core_fields "$comp"
    for slot in "$bin_path" "$bin_path.tag" "$bin_path.old" "$bin_path.old.sha256" "$bin_path.old.tag"; do
        check_target_slot "$slot"
    done
done

if [ "$ACTION" = rollback ]; then
    for comp in $selected; do
        core_fields "$comp"
        [ -f "$bin_path.old" ] && [ ! -L "$bin_path.old" ] || die "没有可回退的已备份二进制: $comp"
        if [ -f "$bin_path.old.sha256" ]; then
            want_old=$(l1=; IFS= read -r l1 < "$bin_path.old.sha256" || true; printf '%s' "$l1")
            [ "${#want_old}" = 64 ] && [ "$(sha_of "$bin_path.old")" = "$want_old" ] || die "回退备份 SHA-256 与记录不符（可能被篡改）: $comp"
        else
            [ -f "$bin_path.old.tag" ] || die "回退备份缺少完整性记录: $comp"
        fi
        elf_aarch64 "$bin_path.old" || die "回退备份不是有效 ARM64 ELF: $comp"
    done
    rb_need=1024
    for comp in $selected; do
        core_fields "$comp"
        rb_need=$((rb_need + $(file_kb "$(size_of "$bin_path.old")")))
    done
    rb_avail=$(free_kb "$CORES")
    case "$rb_avail" in ""|*[!0-9]*) die "无法读取目标文件系统可用空间" ;; esac
    [ "$rb_avail" -ge "$rb_need" ] || die "回退所需目标空间不足（可用 $rb_avail KiB，需要 $rb_need KiB）"
    guard_not_attached_or_running
    for comp in $selected; do
        core_fields "$comp"
        rb_tmp="$CORES/.$c_bin.rb.tmp.$$"
        cp "$bin_path.old" "$rb_tmp" || die "复制回退备份失败"
        chmod 755 "$rb_tmp" 2>/dev/null || [ -n "$STAGE_ROOT" ] || die "无法设置回退二进制权限"
        [ "$(sha_of "$rb_tmp")" = "$(sha_of "$bin_path.old")" ] || die "回退临时副本哈希不一致"
        mv -f "$rb_tmp" "$bin_path" || die "替换回退二进制失败"
        rbtag_tmp="$CORES/.$c_bin.rbtag.tmp.$$"
        if [ -f "$bin_path.old.tag" ]; then
            old_tag_line=$(l1=; IFS= read -r l1 < "$bin_path.old.tag" || true; printf '%s' "$l1")
            case "$old_tag_line" in ""|*[!A-Za-z0-9._-]*) old_tag_line=unmanaged ;; esac
            printf '%s\n' "$old_tag_line" > "$rbtag_tmp"
        else
            printf 'unmanaged\n' > "$rbtag_tmp"
        fi
        mv -f "$rbtag_tmp" "$bin_path.tag" || die "恢复回退版本标记失败"
        printf '已回退 %s（未启动服务，备份保留可重复回退）\n' "$comp"
    done
    exit 0
fi

check_space_line() {
    [ -n "$1" ] && [ "$1" != "0" ] || die "可用空间读数无效"
}

to_apply=
need_kb=1024
for comp in $selected; do
    core_fields "$comp"
    verify_bundle_core "$comp"
    if [ -f "$bin_path" ]; then
        cur_sha=$(sha_of "$bin_path")
        cur_tag=
        if [ -f "$bin_path.tag" ]; then IFS= read -r cur_tag < "$bin_path.tag" || true; fi
        if [ "$cur_sha" = "$c_sha" ] && [ "$cur_tag" = "$c_tag" ]; then
            printf '已是相同版本，跳过: %s %s\n' "$comp" "$c_tag"
            continue
        fi
    fi
    to_apply="$to_apply $comp"
    n_kb=$(file_kb "$c_size")
    need_kb=$((need_kb + n_kb))
    if [ -f "$bin_path" ]; then
        old_kb=$(file_kb "$(size_of "$bin_path")")
        need_kb=$((need_kb + old_kb))
    fi
done

if [ -z "$to_apply" ]; then
    exit 0
fi
avail_kb=$(free_kb "$CORES")
case "$avail_kb" in ""|*[!0-9]*) die "无法读取目标文件系统可用空间（df）" ;; esac
[ "$avail_kb" -ge "$need_kb" ] || die "目标存储空间不足：可用 $avail_kb KiB，需要 $need_kb KiB，保留现有核心不变"

for comp in $to_apply; do
    core_fields "$comp"
    new_tmp="$CORES/.$c_bin.new.$$"
    cp "$BUNDLE/$c_bin" "$new_tmp" || die "暂存核心失败（空间或权限）"
    chmod 755 "$new_tmp" 2>/dev/null || [ -n "$STAGE_ROOT" ] || die "无法设置暂存核心可执行权限"
    [ "$(sha_of "$new_tmp")" = "$c_sha" ] && [ "$(size_of "$new_tmp")" = "$c_size" ] || die "暂存副本哈希或大小校验失败"
    elf_aarch64 "$new_tmp" || die "暂存副本 ELF 架构校验失败"
    if [ -z "$STAGE_ROOT" ]; then
        if out=$(ulimit -t 20 2>/dev/null; case "$comp" in mihomo) "$new_tmp" -v 2>&1 ;; mosdns) "$new_tmp" version 2>&1 ;; adg) "$new_tmp" --version 2>&1 ;; esac); then
            :
        else
            die "二进制版本自检执行失败: $comp"
        fi
        case "$out" in *"${c_tag#v}"*) ;; *) die "二进制自检版本与清单不符: $comp" ;; esac
    fi
    if [ -f "$bin_path" ]; then
        old_tmp="$CORES/.$c_bin.old.tmp.$$"
        cp "$bin_path" "$old_tmp" || die "暂存旧二进制备份失败"
        chmod 755 "$old_tmp" 2>/dev/null || true
        old_sha=$(sha_of "$bin_path")
        [ "$(sha_of "$old_tmp")" = "$old_sha" ] || die "旧二进制备份副本哈希不一致"
        printf '%s\n' "$old_sha" > "$CORES/.$c_bin.oldsha.tmp.$$"
        old_tag_line=unmanaged
        if [ -f "$bin_path.tag" ]; then
            raw_old_tag=$(l1=; IFS= read -r l1 < "$bin_path.tag" || true; printf '%s' "$l1")
            case "$raw_old_tag" in ""|*[!A-Za-z0-9._-]*) old_tag_line=unmanaged ;; *) old_tag_line=$raw_old_tag ;; esac
        fi
        printf '%s\n' "$old_tag_line" > "$CORES/.$c_bin.oldtag.tmp.$$"
    fi
    printf '%s\n' "$c_tag" > "$CORES/.$c_bin.tag.new.$$"
done

tag_only=
restore_done=
restore_fresh=
commit_failed=0
for comp in $to_apply; do
    core_fields "$comp"
    cur_sha=
    if [ -f "$bin_path" ]; then cur_sha=$(sha_of "$bin_path"); fi
    guard_not_attached_or_running || { commit_failed=1; break; }
    if [ "$cur_sha" = "$c_sha" ]; then
        if mv -f "$CORES/.$c_bin.tag.new.$$" "$bin_path.tag"; then
            tag_only="$tag_only $comp"
            continue
        fi
        commit_failed=1
        break
    fi
    if [ -f "$bin_path" ]; then
        if mv -f "$CORES/.$c_bin.old.tmp.$$" "$bin_path.old" && \
           mv -f "$CORES/.$c_bin.oldsha.tmp.$$" "$bin_path.old.sha256" && \
           mv -f "$CORES/.$c_bin.oldtag.tmp.$$" "$bin_path.old.tag"; then
            :
        else
            commit_failed=1
            break
        fi
    else
        rm -f "$bin_path.old" "$bin_path.old.sha256" "$bin_path.old.tag"
    fi
    had_old=0
    if [ -f "$bin_path.old.sha256" ]; then had_old=1; fi
    if mv -f "$CORES/.$c_bin.new.$$" "$bin_path"; then
        if [ "$had_old" = 1 ]; then
            restore_done="$restore_done $comp"
        else
            restore_fresh="$restore_fresh $comp"
        fi
        if mv -f "$CORES/.$c_bin.tag.new.$$" "$bin_path.tag"; then
            continue
        fi
    fi
    commit_failed=1
    break
done

if [ "$commit_failed" = 1 ]; then
    for comp in $restore_fresh; do
        core_fields "$comp"
        rm -f "$bin_path" "$bin_path.tag"
    done
    for comp in $restore_done; do
        core_fields "$comp"
        if [ -f "$bin_path.old" ]; then
            cp "$bin_path.old" "$CORES/.$c_bin.rb.tmp.$$" && mv -f "$CORES/.$c_bin.rb.tmp.$$" "$bin_path" || true
            if [ -f "$bin_path.old.tag" ]; then cp "$bin_path.old.tag" "$CORES/.$c_bin.rbtag.tmp.$$" && mv -f "$CORES/.$c_bin.rbtag.tmp.$$" "$bin_path.tag" || true; fi
        fi
    done
    die "提交安装过程中断，已尝试恢复本次已替换二进制文件的核心"
fi

for comp in $to_apply; do
    core_fields "$comp"
    printf '已安装 %s %s -> %s（未启动服务）\n' "$comp" "$c_tag" "$bin_path"
done
exit 0
