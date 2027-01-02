"""Offline tests for gateway takeover protection, fail-open, opt-in restore and path_status.

Run from scripts/tewa1108v/split with: python -B test_gateway.py
Uses Git Bash + mocks only: never touches real nft, routes, network, dnsmasq or /etc.
Cleans up strictly by whitelisted file names (unlink) followed by rmdir of empty dirs.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
FILES = ROOT / "files"
GATEWAY = (FILES / "usr/share/tewa-center/gateway.sh").read_text(encoding="utf-8")
MGMT = (FILES / "usr/share/tewa-center/management.sh").read_text(encoding="utf-8")
WORKER = (FILES / "usr/libexec/tewa-center").read_text(encoding="utf-8")
ENTRY_SPAN = WORKER[WORKER.index("valid_task() {"):WORKER.index('case "$1" in\n\tqueue|run')]

BOOT = r'''
set -e
LIB=../files/usr/share/tewa-center
. "$LIB/manager.sh"
LIB=../files/usr/share/tewa-center
. "$LIB/rules.sh"
LIB=../files/usr/share/tewa-center
. "$LIB/gateway.sh"
LIB=../files/usr/share/tewa-center
. "$LIB/management.sh"
BASE=etc
RDIR=etc/rules
RUN=run
INIT=init
CORES=cores
SYS=sys
WORKER=./mock/fake-worker
mkdir -p mock etc/rules/current run init cores

cfg_auto=0
cfg_lan="br-lan"
cfg_port="3000"
cores_ok=1
ports_ok=1
sets_ok=0
nft_check_rc=0
nft_apply_rc=0
link_ok=0
ip_rule_fail6=0
ip_route_fail6=0
nft_delete_fail=0
concurrent_chain=0
ip_rule_del_fail=0
ip_route_del_fail=0

opt() {
    case "$1" in
        auto_takeover) printf '%s' "$cfg_auto" ;;
        lan) printf '%s' "$cfg_lan" ;;
        adg_port) printf '%s' "$cfg_port" ;;
        *) printf '%s' "$2" ;;
    esac
}
owned() { [ "$cores_ok" = 1 ]; }
pidof() { return 1; }
listening() { [ "$ports_ok" = 1 ]; }
service_action() { echo "service_action $*" >> mock/service.log; return 0; }
service_startup() { echo "service_startup $*" >> mock/service.log; return 0; }
service_shutdown() { echo "service_shutdown $*" >> mock/service.log; return 0; }
curl() { echo "curl $*" >> mock/violations.log; return 99; }
wget() { echo "wget $*" >> mock/violations.log; return 99; }
logger() { echo "logger $*" >> mock/logger.log; }
flock() { return 0; }
if ! command -v chmod >/dev/null; then
  chmod() { python -c 'import os,sys; os.chmod(sys.argv[2],int(sys.argv[1],8))' "$@"; }
fi
uci() {
    if [ "$1" = "-q" ] && [ "$2" = "get" ]; then
        case "$3" in
            tewa_center.main.auto_takeover) [ "$cfg_auto" != "" ] && { echo "$cfg_auto"; return 0; } || return 1 ;;
            tewa_center.main.auto_rules) echo "${mock_auto_rules:-0}"; return 0 ;;
            tewa_center.main.adg_port) echo "$cfg_port"; return 0 ;;
        esac
    fi
    return 1
}

printf 'split_policy\nacl_entry\n' > mock/chains
: > mock/split_policy
: > mock/rule4
: > mock/rule6
: > mock/route4
: > mock/route6

nft() {
    echo "nft $*" >> mock/nft.log
    case "$1" in
        -c) return "$nft_check_rc" ;;
        -f)
            [ -f "$2" ] || return 1
            if grep -Eq '^(delete|flush) ' "$2"; then
                [ "$nft_delete_fail" = 0 ] || return 1
            elif [ "$nft_apply_rc" != 0 ]; then
                if [ "$concurrent_chain" = 1 ]; then echo tc_lan >> mock/chains; fi
                return "$nft_apply_rc"
            fi
            while IFS= read -r line; do
                case "$line" in
                    "create chain inet tewa_split "*)
                        name="${line#create chain inet tewa_split }"
                        name="${name%% *}"
                        grep -Fxq "$name" mock/chains 2>/dev/null || echo "$name" >> mock/chains ;;
                    "add counter inet tewa_split "*)
                        cname="${line#add counter inet tewa_split }"
                        grep -Fxq "$cname" mock/counters_list 2>/dev/null || echo "$cname" >> mock/counters_list ;;
                    "add rule inet tewa_split split_policy "*)
                        echo "$line # handle 7" >> mock/split_policy ;;
                    "delete rule inet tewa_split split_policy handle "*)
                        h="${line##* }"
                        awk -v h="$h" '!($NF==h && $(NF-1)=="handle")' mock/split_policy > mock/sp.new
                        mv mock/sp.new mock/split_policy ;;
                    "delete counter inet tewa_split "*)
                        cname="${line#delete counter inet tewa_split }"
                        if [ -f mock/counters_list ]; then
                            grep -Fxv "$cname" mock/counters_list > mock/cl.new || :
                            mv mock/cl.new mock/counters_list
                        fi ;;
                    "flush chain inet tewa_split split_policy") return 97 ;;
                    "flush chain inet tewa_split "*)
                        cname="${line#flush chain inet tewa_split }"
                        grep -Fxq "$cname" mock/chains 2>/dev/null || return 1 ;;
                    "delete chain inet tewa_split "*)
                        cname="${line#delete chain inet tewa_split }"
                        grep -Fxv "$cname" mock/chains > mock/chains.new 2>/dev/null || :
                        mv mock/chains.new mock/chains ;;
                esac
            done < "$2"
            return 0 ;;
        list)
            if [ "$2" = chain ]; then
                grep -Fxq "$5" mock/chains 2>/dev/null; return $?
            elif [ "$2" = set ]; then
                return "$sets_ok"
            elif [ "$2" = counter ]; then
                grep -Fxq "$5" mock/counters_list 2>/dev/null; return $?
            elif [ "$2" = counters ]; then
                [ -f mock/counters ] || return 1
                cat mock/counters; return $?
            else return 0; fi ;;
        flush)
            [ "$nft_delete_fail" = 0 ] || return 1 ;;
        -a)
            if [ "$2" = list ] && [ "$3" = chain ]; then
                echo "table inet tewa_split {"
                echo " chain split_policy {"
                [ ! -f mock/split_policy ] || cat mock/split_policy
                echo " }"
                echo "}"
            fi ;;
        delete)
            [ "$nft_delete_fail" = 0 ] || return 1
            if [ "$2" = rule ]; then
                for last do :; done
                awk -v h="$last" '!($NF==h && $(NF-1)=="handle")' mock/split_policy > mock/sp.new
                mv mock/sp.new mock/split_policy
            elif [ "$2" = counter ]; then
                cname="$5"
                if [ -f mock/counters_list ]; then
                    grep -Fxv "$cname" mock/counters_list > mock/cl.new || :
                    mv mock/cl.new mock/counters_list
                fi
            fi ;;
    esac
    return 0
}

ip() {
    echo "ip $*" >> mock/ip.log
    fam="$1"; kind="$2"; act="$3"
    rf=mock/rule4; [ "$fam" != "-6" ] || rf=mock/rule6
    tf=mock/route4; [ "$fam" != "-6" ] || tf=mock/route6
    if [ "$kind" = "link" ]; then return "$link_ok"; fi
    if [ "$kind" = "rule" ]; then
        case "$act" in
            show) [ ! -f "$rf" ] || cat "$rf"; return 0 ;;
            add)
                if [ "$fam" = "-6" ] && [ "$ip_rule_fail6" = 1 ]; then return 1; fi
                echo "10830: from all fwmark 0x40000000/0x40000000 lookup 10830" >> "$rf"; return 0 ;;
            del)
                [ "$ip_rule_del_fail" = 0 ] || return 1
                if grep -q 'lookup 10830' "$rf" 2>/dev/null; then
                    awk '!($1=="10830:" && index($0,"0x40000000")>0)' "$rf" > mock/r.new
                    mv mock/r.new "$rf"; return 0
                fi
                return 1 ;;
        esac
    fi
    if [ "$kind" = "route" ]; then
        case "$act" in
            add)
                if [ "$fam" = "-6" ] && [ "$ip_route_fail6" = 1 ]; then return 1; fi
                echo "local default dev lo" > "$tf"; return 0 ;;
            del)
                [ "$ip_route_del_fail" = 0 ] || return 1
                if [ -s "$tf" ]; then : > "$tf"; return 0; fi
                return 1 ;;
            show) [ ! -s "$tf" ] || cat "$tf"; return 0 ;;
        esac
    fi
    return 0
}
'''

JSHN_MOCK = r'''
: > mock/jshn.log
json_init() { echo init >> mock/jshn.log; }
json_dump() { echo dump >> mock/jshn.log; }
json_close_object() { echo close >> mock/jshn.log; }
json_cleanup() { echo cleanup >> mock/jshn.log; }
json_add_int() { printf 'int|%s|%s\n' "$1" "$2" >> mock/jshn.log; }
json_add_string() { printf 'str|%s|%s\n' "$1" "$2" >> mock/jshn.log; }
'''


class GatewayCase(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="tewa-gw-test-", dir=ROOT))
        for name in ("etc", "run", "init", "cores", "mock", "etc/rules/current"):
            (self.work / name).mkdir(parents=True, exist_ok=True)
        (self.work / "etc/rules/current/created").write_text("1700000000\n", encoding="utf-8")
        acl = self.work / "init/tewa-acl"
        acl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        acl.chmod(0o755)

    def tearDown(self):
        files = set()
        files.update(("mock/" + n) for n in (
            "chains chains.new counters_list counters split_policy sp.new rule4 rule6 route4 route6 "
            "nft.log ip.log procd.log service.log worker.log logger.log violations.log fake-worker "
            "fake-init-worker prelock lock.log cl.new r.new jshn.log readlink.out"
        ).split())
        files.update(("run/" + n) for n in (
            "attached routes attach.nft detach.nft message message.next result finished task lock restore.cooldown prelock "
            "nft.owned nft.owned.tmp cleanup.retry"
        ).split())
        files.update(("etc/" + n) for n in ("profile.stale restore.armed restore.armed.tmp").split())
        files.add("etc/rules/current/created")
        files.update(("init/" + n) for n in ("tewa-acl openclash").split())
        files.update(("cores/" + n) for n in ("mihomo mosdns AdGuardHome").split())
        files.add("etc/mihomo.yaml")
        files.add("etc/mosdns.yaml")
        files.add("etc/adg/AdGuardHome.yaml")
        for name in sorted(files):
            p = self.work / name
            if p.is_symlink() or p.is_file():
                p.unlink()
        dirs = [
            "etc/rules/current", "etc/rules", "etc/adg", "mock", "etc", "run", "init", "cores",
        ]
        leftovers = []
        for d in dirs:
            p = self.work / d
            if p.is_dir():
                extra = [x for x in p.iterdir() if not x.is_dir()]
                leftovers.extend(str(x.relative_to(self.work)) for x in extra)
        self.assertFalse(leftovers, "Unexpected non-whitelisted leftovers: " + ", ".join(leftovers))
        import os as _os
        for cur, dnames, fnames in _os.walk(self.work):
            for name in list(dnames):
                rel = str((Path(cur) / name).relative_to(self.work)).replace('\\', '/')
                if rel not in dirs:
                    leftovers.append(rel + '/')
        self.assertFalse(leftovers, 'Unexpected leftover dirs: ' + ', '.join(leftovers))
        for d in sorted(dirs, key=lambda x: x.count('/'), reverse=True):
            p = self.work / d
            if p.is_dir():
                p.rmdir()
        self.work.rmdir()
        self.assertFalse(self.work.exists(), "Work directory still exists")

    def shell(self, body, extra_boot=""):
        script = BOOT + "\ntrap 'echo ERR_LINE:$LINENO:$BASH_COMMAND >&2' ERR\n" + extra_boot + "\n" + body + "\n"
        proc = subprocess.run(
            ["bash", "--noprofile", "--norc", "-s"],
            cwd=self.work, input=script, capture_output=True, text=True,
            encoding="utf-8", timeout=60,
            env=dict(os.environ, PYTHONUTF8="1", LC_ALL="C.UTF-8"),
        )
        self.assertFalse((self.work / "mock/violations.log").exists(), "network/fd violation in offline test")
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + "\nSTDERR:\n" + proc.stderr[-2500:])
        return proc.stdout

    def read_json_log(self):
        rows = []
        for line in (self.work / "mock/jshn.log").read_text(encoding="utf-8").splitlines():
            kind, rest = line.split("|", 1)
            if kind in ("int", "str"):
                key, val = rest.split("|", 1)
                rows.append((kind, key, int(val) if kind == "int" else val))
            else:
                rows.append((kind, "", ""))
        return rows


class PathStatusTests(GatewayCase):
    def test_self_contained_current_object_and_types(self):
        out = self.shell(
            JSHN_MOCK
            + r'''
unset -f opt
echo br-lan > run/attached
echo 1 > etc/restore.armed
cfg_json='
table inet tewa_split {
	counter dns_hits {
		packets 123 bytes 4567
	}
	counter proxy_hits {
		packets 45 bytes 890
	}
	counter foreign {
		packets 999 bytes 1
	}
}
'
nft() { if [ "$1" = "list" ] && [ "$2" = "counters" ]; then printf '%s\n' "$cfg_json"; return 0; fi; if [ "$1" = "list" ] && [ "$2" = "chain" ]; then return 0; fi; return 1; }
uci() { return 1; }
json_add_string pre_keep hello
path_status
json_add_string post_keep world
'''
        )
        self.assertEqual(out, "")
        rows = self.read_json_log()
        self.assertEqual(rows[0], ("str", "pre_keep", "hello"))
        self.assertEqual(rows[-1], ("str", "post_keep", "world"))
        middle = rows[1:-1]
        self.assertFalse(any(r[0] in ("init", "dump", "close", "cleanup") for r in middle), rows)
        keys = [r[1] for r in middle]
        self.assertEqual(sorted(keys), sorted([
            "auto_takeover", "armed", "path_state", "dns_hits", "proxy_hits", "path_reason"
        ]))
        d = {r[1]: r[2] for r in middle}
        for k in ("auto_takeover", "armed", "dns_hits", "proxy_hits"):
            self.assertIs(type(d[k]), int)
        self.assertEqual(d["dns_hits"], 123)
        self.assertEqual(d["proxy_hits"], 45)
        self.assertEqual(d["auto_takeover"], 0)
        self.assertEqual(d["armed"], 1)
        self.assertEqual(d["path_state"], "takeover")
        self.assertIsInstance(d["path_reason"], str)
        json.dumps(d, ensure_ascii=False)

    def test_counter_fallback_and_marker_validation_and_enums(self):
        self.shell(
            JSHN_MOCK
            + r'''
nft() { return 1; }
path_status
printf 'bad\n' > etc/restore.armed
path_status
printf '1\n' > etc/restore.armed
cfg_auto=1
path_status
echo stale > etc/profile.stale
path_status
rm -f etc/profile.stale etc/restore.armed
cfg_auto=0
echo tc_lan >> mock/chains
nft() { if [ "$2" = chain ] && [ "$5" = tc_lan ]; then return 0; fi; return 1; }
path_status
echo br-lan > run/attached
nft() { return 1; }
path_status
'''
        )
        rows = [r for r in self.read_json_log() if r[0] in ("int", "str")]
        groups = [rows[i:i + 6] for i in range(0, len(rows), 6)]
        self.assertEqual(len(groups), 6)
        states = []
        for g in groups:
            d = {r[1]: r[2] for r in g}
            self.assertEqual(set(d), {"auto_takeover", "armed", "path_state", "dns_hits", "proxy_hits", "path_reason"})
            self.assertEqual((d["dns_hits"], d["proxy_hits"]), (0, 0))
            self.assertNotIn("\n", d["path_reason"])
            self.assertNotIn("\r", d["path_reason"])
            states.append((d["path_state"], d["armed"], d["auto_takeover"]))
        self.assertEqual(states, [
            ("direct", 0, 0),
            ("direct", 0, 0),
            ("direct", 1, 1),
            ("direct", 1, 1),
            ("orphan", 0, 0),
            ("degraded", 0, 0),
        ])

    def test_sanitizer_and_source_side_effects(self):
        out = self.shell(
            r'''
before="$(ls mock | wc -l)"
. ../files/usr/share/tewa-center/management.sh
after="$(ls mock | wc -l)"
[ "$before" = "$after" ]
mg_clean_text "$(printf 'line1\nline2\t\001tail')" > run/message
echo sourced-ok
'''
        )
        self.assertIn("sourced-ok", out)
        cleaned = (self.work / "run/message").read_text(encoding="utf-8")
        self.assertNotIn("\n", cleaned)
        self.assertNotIn("\t", cleaned)
        self.assertIn("line1", cleaned)
        self.assertIn("line2tail", cleaned)


class GatewayLifecycleTests(GatewayCase):
    def test_manual_takeover_arms_and_release_clears_and_foreign_untouched(self):
        self.shell(
            JSHN_MOCK + r'''
echo 'counter return # handle 42' > mock/split_policy
if gateway_up; then exit 21; fi
: > mock/split_policy
sets_ok=0
# Case A: auto_takeover=0 manual success revokes stale marker and never arms
echo 1 > etc/restore.armed
gateway_up
test -f run/attached
test ! -e etc/restore.armed
path_status
# Lead sequence: disabled -> manual success -> enable setting alone -> NO auto takeover
gateway_down
cfg_auto=1
rm -f run/restore.cooldown
gateway_guard_tick
test ! -f run/attached
# Case B: auto_takeover=1 manual success arms restore marker
cfg_auto=1
cfg_auto=1
gateway_up
test -f run/attached
test "$(cat etc/restore.armed)" = 1
grep -q '^tc_lan$' mock/chains
grep -q '^tc_dns$' mock/chains
grep -q 'lookup 10830' mock/rule4
grep -q 'lookup 10830' mock/rule6
path_status
echo 'counter return # handle 42' >> mock/split_policy
gateway_down
test ! -f run/attached
test ! -e etc/restore.armed
! grep -q '^tc_lan$' mock/chains
! grep -q '^tc_dns$' mock/chains
! grep -q '10830:' mock/rule4
! grep -q '10830:' mock/rule6
grep -q '# handle 42' mock/split_policy
grep -qx 'acl_entry' mock/chains
grep -qx 'split_policy' mock/chains
if grep -Eq 'flush table|flush ruleset|delete table|delete chain inet tewa_split (split_policy|acl_entry)' mock/nft.log; then exit 22; fi
echo 1 > etc/restore.armed
gateway_down
test ! -e etc/restore.armed
'''
        )
        rows = self.read_json_log()
        groups = [rows[i:i + 6] for i in range(0, len(rows), 6)]
        d1 = {r[1]: r[2] for r in groups[0]}
        d2 = {r[1]: r[2] for r in groups[1]}
        self.assertEqual((d1["path_state"], d1["armed"], d1["auto_takeover"]), ("takeover", 0, 0))
        self.assertEqual((d2["path_state"], d2["armed"], d2["auto_takeover"]), ("takeover", 1, 1))
        self.shell('cfg_auto=1; sets_ok=0; restore_cooldown_seconds=0\ngateway_up\ncores_ok=0\ngateway_guard_tick\ntest ! -f run/attached\ntest -e etc/restore.armed\ncores_ok=1\ngateway_guard_tick\ntest -f run/attached\n')

    def test_guards_present_and_dual_stack_dns_dhcp_nd_management_tailscale(self):
        self.shell(r'''
make_gateway br-lan > run/attach.nft
grep -Fq 'add counter inet tewa_split dns_hits' run/attach.nft
grep -Fq 'add counter inet tewa_split proxy_hits' run/attach.nft
grep -Fq 'counter name dns_hits redirect to :6053' run/attach.nft
grep -Fq 'th dport 53 return' run/attach.nft
grep -Fq 'udp dport { 67, 68, 546, 547 } return' run/attach.nft
grep -Fq 'meta l4proto != { tcp, udp } return' run/attach.nft
grep -Fq 'fib daddr type { local, broadcast, multicast } return' run/attach.nft
grep -Fq '100.64.0.0/10' run/attach.nft
grep -Fq 'fc00::/7' run/attach.nft
grep -Fq 'fe80::/10' run/attach.nft
grep -Fq 'meta mark & 0x80000 != 0 return' run/attach.nft
grep -Fq 'ip6 daddr @proxy6 counter goto tc_proxy' run/attach.nft
grep -Fq 'ip6 daddr @cn6 counter return' run/attach.nft
! make_gateway wan
! make_gateway 'br-lan;reboot'
''')
        for bad in ("flush table", "flush ruleset", "flow offload", "dnsmasq", "opkg", "apk"):
            self.assertNotIn(bad, GATEWAY)


class FailOpenAndRestoreTests(GatewayCase):
    def test_health_failure_fail_open_and_opt_in_restore_matrix(self):
        self.shell(r'''
cfg_auto=1
restore_cooldown_seconds=120
sets_ok=0
gateway_up
test -f run/attached
cores_ok=0
gateway_guard_tick
test ! -f run/attached
grep -q '已自动回退直连' run/message
! grep -q '^tc_lan$' mock/chains
! grep -q '^tc_dns$' mock/chains
test ! -s mock/route4
test -f etc/restore.armed
test -f run/restore.cooldown
cores_ok=1
# Disabling auto_takeover clears the persistent marker; 0->1 alone cannot re-take over.
cfg_auto=0
rm -f run/restore.cooldown
gateway_guard_tick
test ! -f run/attached
test ! -e etc/restore.armed
cfg_auto=1
restore_cooldown_seconds=0
gateway_guard_tick
test ! -f run/attached
# A fresh manual opt-in re-arms; cooldown still gates recovery after a later fail-open.
gateway_up
test -f run/attached
test -e etc/restore.armed
cores_ok=0
gateway_guard_tick
test ! -f run/attached
cores_ok=1
restore_cooldown_seconds=120
date +%s > run/restore.cooldown
gateway_guard_tick
test ! -f run/attached
echo 1 > run/restore.cooldown
gateway_guard_tick
test -f run/attached
grep -q '^tc_lan$' mock/chains
ports_ok=0
gateway_guard_tick
test ! -f run/attached
! grep -q '^tc_lan$' mock/chains
ports_ok=1
gateway_down
test ! -e etc/restore.armed
rm -f run/restore.cooldown
gateway_guard_tick
test ! -f run/attached
test ! -e mock/service.log
''')

    def test_restore_refuses_missing_cores_stale_profile_and_invalid_marker(self):
        self.shell(r'''
cfg_auto=1
restore_cooldown_seconds=0
printf '1\n' > etc/restore.armed
cores_ok=0
gateway_guard_tick
test ! -f run/attached
test ! -e mock/service.log
cores_ok=1
sets_ok=0
echo changed > etc/profile.stale
gateway_guard_tick
test ! -f run/attached
if gateway_check 2>/dev/null; then exit 41; fi
grep -q '重新生成' run/message
test ! -e mock/service.log
rm -f etc/profile.stale
gateway_guard_tick
test -f run/attached
gateway_stop_capture
printf '0\n' > etc/restore.armed
rm -f run/restore.cooldown
gateway_guard_tick
test ! -f run/attached
printf '1\n' > etc/restore.armed
gateway_up
test -f run/attached
echo changed > etc/profile.stale
gateway_guard_tick
test ! -f run/attached
test -e etc/restore.armed
test ! -e mock/service.log
''')

    def test_orphan_and_foreign_conflict_safety(self):
        self.shell(r'''
sets_ok=0
echo 'local foreign target dev eth0' > mock/route4
if gateway_up; then exit 51; fi
grep -q 'foreign target' mock/route4
test ! -f run/attached
: > mock/route4
printf '#!/bin/sh\nexit 0\n' > init/openclash
chmod 755 init/openclash
if gateway_up; then exit 52; fi
test ! -f run/attached
rm -f init/openclash
ip_rule_fail6=1
if gateway_up; then exit 53; fi
test ! -f run/attached
test ! -e run/routes
! grep -q '10830:' mock/rule4
! grep -q '10830:' mock/rule6
test ! -s mock/route4
ip_rule_fail6=0
nft_apply_rc=1
if gateway_up; then exit 54; fi
nft_apply_rc=0
test ! -f run/attached
test ! -e etc/restore.armed
test ! -s mock/route4
! grep -q '10830:' mock/rule4
gateway_up
rm -f run/attached
echo 'counter return # handle 42' >> mock/split_policy
if gateway_check 2>/dev/null; then exit 55; fi
gateway_guard_tick
! grep -q '^tc_lan$' mock/chains
test ! -s mock/route4
! grep -q '10830:' mock/rule4
grep -q '# handle 42' mock/split_policy
grep -qx 'acl_entry' mock/chains
'''
        )


class ReviewRegressionTests(GatewayCase):
    def test_foreign_same_name_nft_and_routes_untouched_without_ownership(self):
        self.shell(r'''
echo tc_lan >> mock/chains
echo tc_dns >> mock/chains
echo dns_hits > mock/counters_list
echo proxy_hits >> mock/counters_list
echo '10830: from all lookup 10830' > mock/rule4
echo 'local default dev lo' > mock/route4
gateway_stop_capture
gateway_down
gateway_guard_tick
grep -q '^tc_lan$' mock/chains
grep -q '^tc_dns$' mock/chains
grep -q '^dns_hits$' mock/counters_list
grep -q '^proxy_hits$' mock/counters_list
grep -q '^10830:' mock/rule4
grep -q 'local default dev lo' mock/route4
if grep -Eq 'delete chain inet tewa_split tc_|delete counter inet tewa_split (dns_hits|proxy_hits)|delete rule inet tewa_split split_policy' mock/nft.log; then exit 91; fi
if [ -f mock/ip.log ] && grep -Eq '^ip -[46] (rule|route) del' mock/ip.log; then exit 92; fi
if gateway_up; then exit 93; fi
test ! -f run/attached
test ! -f run/routes
test ! -f run/nft.owned
if grep -q '^nft -f ' mock/nft.log; then exit 94; fi
: > mock/rule4
: > mock/route4
if gateway_check 2>/dev/null; then exit 95; fi
grep -q '同名链' run/message
awk '$0 != "tc_lan" && $0 != "tc_dns"' mock/chains > mock/chains.new && mv mock/chains.new mock/chains
if gateway_check 2>/dev/null; then exit 96; fi
grep -q '同名计数器' run/message
''')

    def test_atomic_concurrent_chain_failure_keeps_foreign_chain_and_rolls_back_routes(self):
        self.shell(r'''
sets_ok=0
nft_apply_rc=1
concurrent_chain=1
if gateway_up; then exit 81; fi
grep -q '^tc_lan$' mock/chains
! grep -q '^tc_dns$' mock/chains
! grep -Eq 'flush chain inet tewa_split tc_lan|delete chain inet tewa_split tc_lan' mock/nft.log
test ! -s mock/route4
test ! -s mock/route6
! grep -q '10830:' mock/rule4
! grep -q '10830:' mock/rule6
test ! -f run/attached
test ! -f run/nft.owned
''')

    def test_manifest_only_cleans_recorded_chains(self):
        self.shell(r'''
sets_ok=0
gateway_up
printf 'chain tc_dns\ncounter dns_hits\n' > run/nft.owned
gateway_stop_capture
! grep -q '^tc_dns$' mock/chains
grep -q '^tc_lan$' mock/chains
''')

    def test_cleanup_failure_keeps_state_and_message_and_release_retryable(self):
        self.shell(r'''
sets_ok=0
cfg_auto=1
gateway_up
nft_delete_fail=1
if gateway_down; then exit 81; fi
test -f run/attached
test -f run/routes
test -f run/nft.owned
test ! -e etc/restore.armed
grep -q '撤销接管未完全生效' run/message
grep -q '^tc_lan$' mock/chains
nft_delete_fail=0
gateway_down
gateway_down
test ! -f run/attached
test ! -e run/nft.owned
! grep -q '^tc_lan$' mock/chains
gateway_up
cores_ok=0
nft_delete_fail=1
if gateway_fail_open "核心异常"; then exit 82; fi
test -f run/attached
grep -q '自动回退未完全生效' run/message
nft_delete_fail=0
cores_ok=1
gateway_down
''')

    def test_auto_takeover_disable_clears_marker_and_skips_flash_rewrite(self):
        self.shell(r'''
sets_ok=0
cfg_auto=1
restore_cooldown_seconds=0
gateway_up
test -f run/attached
test "$(cat etc/restore.armed)" = 1
mv_calls=0
mv() { mv_calls=$((mv_calls+1)); command mv "$@"; }
gateway_arm_restore
gateway_arm_restore
test "$mv_calls" = 0
unset -f mv
cfg_auto=0
gateway_guard_tick
test ! -e etc/restore.armed
test -f run/attached
gateway_down
gateway_down
test ! -f run/attached
cfg_auto=1
gateway_guard_tick
test ! -f run/attached
gateway_up
test -f run/attached
test -e etc/restore.armed
''')

    def test_queue_guard_only_rejected_and_noop_health_keeps_user_result(self):
        body = r'''
sets_ok=0
cfg_auto=1
run_locked run system takeover
test -f run/attached
printf 'mihomo/restart\n' > run/task
printf '1\n' > run/result
printf '1700000123\n' > run/finished
printf '用户任务失败：外部实例冲突\n' > run/message
t0="$(cat run/task)"; r0="$(cat run/result)"; f0="$(cat run/finished)"; m0="$(cat run/message)"
run_locked run system health
test "$t0" = "$(cat run/task)"
test "$r0" = "$(cat run/result)"
test "$f0" = "$(cat run/finished)"
test "$m0" = "$(cat run/message)"
if run_locked queue system health; then exit 62; else test $? = 2; fi
if run_locked queue system detach; then exit 63; else test $? = 2; fi
test "$t0" = "$(cat run/task)"
test "$r0" = "$(cat run/result)"
cores_ok=0
run_locked run system health
test ! -f run/attached
grep -q '已自动回退直连' run/message
test "$t0" = "$(cat run/task)"
test "$r0" = "$(cat run/result)"
'''
        self.shell(ENTRY_SPAN + body)


class WorkerAndLockTests(GatewayCase):
    def test_worker_actions_valid_and_health_runs_under_lock_span(self):
        body = r'''
valid_task system health
valid_task system detach
valid_task system takeover
valid_task system release
! valid_task system 'takeover;reboot'
! valid_task root health
sets_ok=0
cfg_auto=1
perform system takeover
test -f run/attached
test -e etc/restore.armed
perform system health
test -f run/attached
cores_ok=0
perform system health
test ! -f run/attached
test -e etc/restore.armed
cores_ok=1
perform system detach
test -e etc/restore.armed
perform system release
test ! -e etc/restore.armed
busy=1
flock() { return "$busy"; }
if run_locked run system release; then exit 61; else test $? = 3; fi
'''
        self.shell(ENTRY_SPAN + body)

    def test_guard_loop_closes_fd9_skips_idle_and_handles_term(self):
        fw = self.work / "mock/fake-worker"
        fw.write_text(
            "#!/bin/sh\n"
            "echo \"$*\" >> mock/worker.log\n"
            "if [ -e /proc/self/fd/9 ]; then echo 'fd9-open' >> mock/violations.log; fi\n"
            "exit 0\n",
            encoding="utf-8",
        )
        fw.chmod(0o755)
        self.shell(
            r'''
guard_interval=0.05
( exec 9>run/prelock; guard ) &
gpid=$!
sleep 0.3
kill -TERM "$gpid"
wait "$gpid"
test ! -e mock/worker.log
echo 1 > etc/restore.armed
( exec 9>run/prelock; guard ) &
gpid=$!
sleep 0.4
kill -TERM "$gpid"
wait "$gpid"
test -f mock/worker.log
grep -q '^run system health$' mock/worker.log
test ! -e mock/violations.log
test ! -e run/lock
'''
            , extra_boot=ENTRY_SPAN
        )


class InitScriptsTests(GatewayCase):
    def run_init(self, script_text, body):
        txt = (script_text
               .replace("/usr/libexec/tewa-center", (self.work / "mock/fake-init-worker").as_posix())
               .replace("/usr/libexec/tewa-cores", (self.work / "cores").as_posix())
               .replace("/etc/tewa-center", (self.work / "etc").as_posix())
               .replace("/var/run/tewa-center", (self.work / "run").as_posix()))
        procd_mock = r'''
extra_command() { :; }
rc_procd() { echo "service $1" >> mock/procd.log; "$@"; }
procd_open_instance() { echo "open $1" >> mock/procd.log; }
procd_set_param() { echo "param $*" >> mock/procd.log; }
procd_append_param() { echo "append $*" >> mock/procd.log; }
procd_close_instance() { echo "close" >> mock/procd.log; }
procd_add_reload_trigger() { echo "trigger $*" >> mock/procd.log; }
logger() { echo "log $*" >> mock/logger.log; }
'''
        proc = subprocess.run(
            ["bash", "--noprofile", "--norc", "-s"], cwd=self.work,
            input=procd_mock + "\n" + txt + "\n" + body + "\n",
            capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_center_init_no_blind_takeover_and_preserves_marker_on_stop(self):
        fw = self.work / "mock/fake-init-worker"
        fw.write_text(
            '#!/bin/sh\necho "$*" >> mock/worker.log\nfor a do last="$a"; done\nif [ "$last" = detach ]; then rm -f run/attached; fi\nexit 0\n',
            encoding="utf-8",
        )
        fw.chmod(0o755)
        init = (FILES / "etc/init.d/tewa-center").read_text(encoding="utf-8")
        self.run_init(init, r'''
set -e
auto_takeover_val=1
uci() {
    if [ "$3" = tewa_center.main.auto_takeover ]; then echo "$auto_takeover_val"; return 0; fi
    if [ "$3" = tewa_center.main.auto_rules ]; then echo "${mock_auto_rules:-0}"; return 0; fi
    return 1
}
: > mock/procd.log
: > mock/worker.log
mock_auto_rules=0
start_service
grep -q 'run system restore' mock/worker.log
! grep -Eq 'takeover|run system start' mock/worker.log
! grep -Eq 'command .* schedule' mock/procd.log
grep -q 'command .* guard' mock/procd.log
echo br-lan > run/attached
echo 1 > etc/restore.armed
: > mock/worker.log
reload_service
grep -q 'run system restore' mock/worker.log
! grep -Eq 'release|detach' mock/worker.log
stop_service
grep -q 'run system detach' mock/worker.log
test ! -f run/attached
test -f etc/restore.armed
echo br-lan > run/attached
echo 1 > etc/restore.armed
auto_takeover_val=0
stop_service
test ! -f run/attached
test ! -e etc/restore.armed
''')

    def test_reload_reconciles_auto_rules_without_takeover_and_disarms_on_off(self):
        fw = self.work / "mock/fake-init-worker"
        fw.write_text(
            '#!/bin/sh\necho "$*" >> mock/worker.log\nexit 0\n',
            encoding="utf-8",
        )
        fw.chmod(0o755)
        init = (FILES / "etc/init.d/tewa-center").read_text(encoding="utf-8")
        self.run_init(init, r'''
set -e
auto_takeover_val=1
mock_auto_rules=0
uci() {
    if [ "$3" = tewa_center.main.auto_takeover ]; then echo "$auto_takeover_val"; return 0; fi
    if [ "$3" = tewa_center.main.auto_rules ]; then echo "$mock_auto_rules"; return 0; fi
    return 1
}
echo br-lan > run/attached
echo 1 > etc/restore.armed
reload_service
test -f run/attached
test -f etc/restore.armed
! grep -Eq 'param command .* schedule' mock/procd.log
grep -q 'param command .* guard' mock/procd.log
: > mock/procd.log
: > mock/worker.log
mock_auto_rules=1
reload_service
grep -q '^service register_instances$' mock/procd.log
grep -Eq 'param command .* schedule' mock/procd.log
grep -q 'param command .* guard' mock/procd.log
! grep -Eq 'takeover|release|detach' mock/worker.log
grep -q '^run system restore$' mock/worker.log
test -f run/attached
: > mock/procd.log
mock_auto_rules=0
reload_service
! grep -Eq 'param command .* schedule' mock/procd.log
grep -q 'param command .* guard' mock/procd.log
auto_takeover_val=0
reload_service
test ! -e etc/restore.armed
test -f run/attached
''')

    def test_core_init_foreign_conflict_and_port_guard(self):
        for binary, cfg in (("mihomo", "mihomo.yaml"), ("mosdns", "mosdns.yaml")):
            name = "tewa-mihomo" if binary == "mihomo" else "tewa-mosdns"
            b = self.work / "cores" / binary
            b.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            b.chmod(0o755)
            (self.work / "etc" / cfg).write_text("ok\n", encoding="utf-8")
            own_bin = (self.work / "cores" / binary).as_posix()
            init = (FILES / f"etc/init.d/{name}").read_text(encoding="utf-8")
            body = (
                'TEST_BIN="' + own_bin + '"\n'
                + r'''
pidof() { return 1; }
start_service
grep -q 'command .*cores/' mock/procd.log
: > mock/procd.log
pidof() { echo 4242; }
readlink() { cat mock/readlink.out; }
echo /usr/sbin/foreign-core > mock/readlink.out
if start_service; then exit 71; fi
test ! -s mock/procd.log
echo "$TEST_BIN" > mock/readlink.out
start_service
test ! -s mock/procd.log
'''
            )
            self.run_init(init, body)
        adg_bin = self.work / "cores/AdGuardHome"
        adg_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        adg_bin.chmod(0o755)
        adg_dir = self.work / "etc/adg"
        adg_dir.mkdir(exist_ok=True)
        (adg_dir / "AdGuardHome.yaml").write_text("ok\n", encoding="utf-8")
        adg_init = (FILES / "etc/init.d/tewa-adg").read_text(encoding="utf-8")
        self.run_init(adg_init, r'''
pidof() { return 1; }
port_val=53
uci() { if [ "$3" = tewa_center.main.adg_port ]; then echo "$port_val"; return 0; fi; return 1; }
if start_service; then exit 72; fi
test ! -s mock/procd.log
port_val=3000
start_service
grep -q 'command .*AdGuardHome' mock/procd.log
''')


class StaticHygieneTests(unittest.TestCase):
    def test_lf_posix_and_no_forbidden_patterns(self):
        rels = [
            "usr/libexec/tewa-center",
            "usr/share/tewa-center/gateway.sh",
            "usr/share/tewa-center/management.sh",
            "etc/init.d/tewa-center",
            "etc/init.d/tewa-adg",
            "etc/init.d/tewa-mosdns",
            "etc/init.d/tewa-mihomo",
            "etc/config/tewa_center",
        ]
        for rel in rels:
            raw = (FILES / rel).read_bytes()
            self.assertNotIn(b"\r\n", raw, rel)
            text = raw.decode("utf-8")
            for pat in (r"\brm\s+-rf\b", r"\bopkg\b", r"\bapk\b", r"flow\s+offload", r"uci\s+set\s+dhcp"):
                self.assertNotRegex(text, pat, rel)
            for cmd in ("bash", "dash"):
                subprocess.run([cmd, "-n", str(FILES / rel)], check=True)
        self.assertIn('case "$1" in\n\tqueue|run)', WORKER)
        self.assertIn("valid_task() {", WORKER)
        body = MGMT[MGMT.index("path_status() {"):]
        for forbidden in ("json_init", "json_dump", "json_close_object", "json_cleanup"):
            self.assertNotIn(forbidden, body)
        acl_cfg = (FILES / "etc/config/tewa_acl").read_text(encoding="utf-8")
        self.assertIn("config scope 'main'", acl_cfg)
        self.assertIn("option src_mode 'all'", acl_cfg)
        tc_cfg = (FILES / "etc/config/tewa_center").read_text(encoding="utf-8")
        self.assertIn("option auto_takeover '0'", tc_cfg)


if __name__ == "__main__":
    unittest.main()
