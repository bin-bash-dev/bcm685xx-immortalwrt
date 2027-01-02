"""Run entirely offline. No calls to the host firewall or network services."""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent
LIB = ROOT / "files/usr/share/tewa-center"
ENTRY = (ROOT / "files/usr/libexec/tewa-center").read_text(encoding="utf-8")
RPC = (ROOT / "files/usr/libexec/rpcd/tewa.center").read_text(encoding="utf-8")
BOOT = r'''
set -e
LIB=../files/usr/share/tewa-center
. "$LIB/manager.sh"
LIB=../files/usr/share/tewa-center
. "$LIB/rules.sh"
. "$LIB/gateway.sh"
. "$LIB/profiles.sh"
BASE=etc; RDIR=etc/rules; RUN=run; INIT=init; CORES=cores; SYS=sys
WORKER=false
opt() { if [ "$1" = ecs_ip ]; then echo 203.0.113.18; else echo "$2"; fi; }
if ! command -v chmod >/dev/null; then
  chmod() { python -c 'import os,sys; os.chmod(sys.argv[2],int(sys.argv[1],8))' "$@"; }
fi
curl() { echo unexpected-network >&2; return 99; }
nft() { echo "nft $*" >>trace; }
ip() { echo unexpected-ip >&2; return 99; }
pidof() { return 1; }
owned() { return 1; }
uci() { return 1; }
flock() { return "${busy:-0}"; }
''' + ENTRY[ENTRY.index("valid_task() {"):ENTRY.index('case "$1" in\n\tqueue|run')]


class Controller(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="tewa-test-", dir=ROOT))
        for name in ("etc", "run", "init", "cores"):
            (self.work / name).mkdir()

    def tearDown(self):
        # Only explicitly named files in this test instance are eligible.
        files = "trace v4 v6 src.txt mock.gz mock.zip mock.tar.gz mosdns unpacked local.json init/tewa-acl".split()
        files += ["etc/" + n for n in "subscription.url subscription.url.new adg.netrc adg.netrc.new mosdns.yaml mihomo.yaml controller.header mosdns.new mihomo.new nodes.yaml".split()]
        files += ["run/" + n for n in "lock task result finished message message.next attached release.json download core.bin adg.json cn4 cn4.count cn6 cn6.count sets.nft attach.nft detach.nft sync.time adg.time".split()]
        for target, binary in (("mosdns", "mosdns"), ("mihomo", "mihomo"), ("adg", "AdGuardHome")):
            files += ["run/" + target + ".latest", "init/tewa-" + target]
            files += ["cores/" + binary + ext for ext in ("", ".tag", ".old", ".old.tag", ".new", ".tag.new")]
        dirs = ["etc/rules/" + n for n in ("current", "previous", "next", "swapping")] + ["run/incoming"]
        for d in dirs:
            files += [d + "/" + n for n in "direct.txt proxy.txt direct.list proxy.list direct.txt.count proxy.txt.count cn4 cn4.count cn6 cn6.count created".split()]
        dirs += ["etc/rules", "etc", "run", "init", "cores"]
        if any((self.work / n).is_symlink() for n in dirs + files):
            raise RuntimeError("Unexpected link in temporary fixture")
        for name in files:
            (self.work / name).unlink(missing_ok=True)
        for name in dirs:
            if (self.work / name).is_dir(): (self.work / name).rmdir()
        self.work.rmdir()

    def shell(self, body):
        proc = subprocess.run(["bash", "--noprofile", "--norc", "-s"], cwd=self.work,
                              input=BOOT + "\n" + body + "\n", capture_output=True, encoding="utf-8",
                              env=dict(os.environ, PYTHONUTF8="1"), timeout=75)
        self.assertEqual(proc.returncode, 0, proc.stdout[-300:] + proc.stderr[-800:])
        self.assertNotIn("unexpected-", proc.stderr)
        return proc.stdout

    def test_commands_and_credentials(self):
        ipc = RPC[RPC.index("answer() {"):RPC.index("node_action() {")]
        self.shell(ipc + r'''
valid_task mosdns install; valid_task system takeover
! valid_task root shell || exit 31
if valid_task "mihomo;echo" start; then exit 32; fi
if valid_task system "rules;reboot"; then exit 33; fi
if valid_url "http://bad.com/nodes" || valid_url "https://bad.com/a'b"; then exit 34; fi
if valid_ecs 192.168.1.3 || valid_ecs 100.64.0.1 || valid_ecs 2.3.4.999; then exit 35; fi
valid_ecs 203.0.113.17
answer() { [ "$1" = 1 ]; }
value=https://example.org/nodes; store_secret subscription
login=admin; value=demo; store_secret adg
test -s etc/subscription.url; test -s etc/adg.netrc
busy=1; if run_locked run system versions; then exit 36; else test $? = 3; fi
''')
        self.assertNotIn("subscription.url\")", RPC[RPC.index("status_data() {"):RPC.index("answer() {")])

    def test_core_archives_and_digest(self):
        payload = b"#!/bin/sh\necho v1.2.3\n"
        with zipfile.ZipFile(self.work / "mock.zip", "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("mosdns", payload)
            z.writestr("README.md", b"never extract me")
        with tarfile.open(self.work / "mock.tar.gz", "w:gz") as z:
            h = tarfile.TarInfo("AdGuardHome/AdGuardHome")
            h.size = len(payload)
            z.addfile(h, io.BytesIO(payload))
        (self.work / "mock.gz").write_bytes(gzip.compress(payload))
        digest = hashlib.sha256((self.work / "mock.zip").read_bytes()).hexdigest()
        self.shell("DIGEST=" + digest + "\n" + r'''
# MSYS lacks RLIMIT_FSIZE. Simulate the limit call only there, on tiny local fixtures.
case "$OSTYPE" in msys*|cygwin*) ulimit() { [ "$1" = -f ] && [ "$2" -le 147456 ]; } ;; esac
uname() { echo aarch64; }
free_kb() { echo 80000; }
fetch() { cp mock.zip "$2"; }
jsonfilter() { case "$4" in @.tag_name) echo v1.2.3 ;; *digest) echo "sha256:$DIGEST" ;; *) return 99 ;; esac; }
if ! command -v hexdump >/dev/null; then
  hexdump() { python -c 'import struct,sys; data=open(sys.argv[-1],"rb").read(30); print(data[:4].hex() if sys.argv[1]=="-n" else " ".join(map(str,struct.unpack("<12H",data[6:]))))' "$@"; }
fi
if ! command -v gzip >/dev/null; then
  gzip() { python -c 'import sys,gzip;sys.stdout.buffer.write(gzip.decompress(open(sys.argv[1],"rb").read() if len(sys.argv)>1 else sys.stdin.buffer.read()))' "${@:2}"; }
fi
unpack adg mock.tar.gz > unpacked
unpack mihomo mock.gz > local.json
cmp unpacked local.json
printf "#!/bin/sh\necho old\n" > cores/mosdns; chmod 755 cores/mosdns; echo old > cores/mosdns.tag
replace_binary mosdns install
cmp cores/mosdns unpacked
test "$(first_line cores/mosdns.tag)" = v1.2.3
replace_binary mosdns rollback
test "$(first_line cores/mosdns.tag)" = old
DIGEST=0000000000000000000000000000000000000000000000000000000000000000
if replace_binary mosdns install; then exit 11; fi
test "$(first_line cores/mosdns.tag)" = old
test ! -e README.md
''')
        self.assertEqual((self.work / "unpacked").read_bytes(), payload)

    def test_rule_transactions(self):
        self.shell(r'''
ver=1
fetch() {
    case "$1" in
        */direct-list.txt|*/proxy-list.txt) awk -v v="$ver" 'BEGIN { for(i=1;i<600;i++) print "full:node" i ".v" v ".test"; print "domain:example.org" }' > "$2" ;;
        */china.txt) awk 'BEGIN {for(i=1;i<160;i++)print "11.0." i ".0/24"}' > "$2" ;;
        */china6.txt) awk 'BEGIN {for(i=1;i<160;i++)print "2001:db8:" i "::/48"}' > "$2" ;;
        *) return 91 ;;
    esac
}
sync_rules
test "$(first_line etc/rules/current/direct.txt)" = full:node1.v1.test
test "$(first_line etc/rules/current/direct.list)" = node1.v1.test
grep -Fq "+.example.org" etc/rules/current/proxy.list
grep -Fq "flush set inet tewa_split cn6" run/sets.nft
if grep -Eq "flush (table|set inet tewa_split proxy|chain)" run/sets.nft; then exit 21; fi
sync_rules; test ! -d etc/rules/previous
ver=2; sync_rules; test -d etc/rules/previous
publish_rules etc/rules/previous
test "$(first_line etc/rules/current/direct.list)" = node1.v1.test
ver=3; applied=0
nft() { if [ "$1" = -f ]; then applied=$((applied+1)); test "$applied" != 1; fi; }
if sync_rules; then exit 22; fi
test "$applied" = 2
test "$(first_line etc/rules/current/direct.list)" = node1.v1.test
fetch() { printf "<html>blocked</html>\n" > "$2"; }
if sync_rules; then exit 23; fi
test "$(first_line etc/rules/current/direct.list)" = node1.v1.test
printf '1.2.3.4/24;flush ruleset\n' > v4
if ip_file 4 v4 run/cn4; then exit 24; fi
''')

    def test_preflight_does_not_change_routes(self):
        self.shell(r'''
mkdir -p etc/rules/current; echo 1 > etc/rules/current/created
printf "#!/bin/sh\nexit 0\n" > init/tewa-acl; chmod 755 init/tewa-acl
owned() { return 0; }
listening() { return 0; }
ip() { echo "$*" >> trace; case "$*" in *add*|*del*) return 91 ;; esac; return 0; }
nft() {
    case "$*" in
        "-a list chain inet tewa_split split_policy") printf "table inet tewa_split {\n chain split_policy {\n%s\n }\n}\n" "$extra" ;;
        "-c -f run/attach.nft"|"list set inet tewa_split cn"[46]) return 0 ;;
        *) return 92 ;;
    esac
}
gateway_check
extra="counter return"; if gateway_check; then exit 41; fi
extra=""; listening() { return 1; }; if gateway_check; then exit 42; fi
test ! -f run/attached; if grep -Eq "add|del" trace; then exit 43; fi
''')

    def test_binary_only_and_api_controls(self):
        for path in [*LIB.glob("*.sh"), ROOT / "files/usr/libexec/tewa-center", ROOT / "files/usr/libexec/rpcd/tewa.center"]:
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"\b(?:apk|opkg)\b")
        schema = json.loads(next(line for line in RPC.splitlines() if "list:) echo" in line).split("'", 2)[1])
        self.assertEqual(set(schema), {"run", "nodes", "status", "save", "switch"})
        self.shell(r'''
printf secret > etc/controller.header
if update_nodes; then exit 44; fi
if adg_refresh; then exit 45; fi
owned() { return 0; }
curl() { case "$*" in
    *127.0.0.1:19090/providers/proxies/Nodes*) echo 204 ;;
    *127.0.0.1:3000/control/filtering/refresh*) echo 200 ;;
    *) return 1 ;; esac; }
jsonfilter() { echo 3; }
update_nodes; adg_refresh; test -s run/adg.time
if service_action invalid unexpected; then exit 46; fi
''')

    def test_gateway_commit_and_undo(self):
        self.shell(r'''
if make_gateway wan; then exit 50; fi
make_gateway br-lan > run/attach.nft
grep -q "jump acl_entry" run/attach.nft
grep -q "ct mark set ct mark |" run/attach.nft
if grep -E "flush (table|ruleset)" run/attach.nft; then exit 51; fi
gateway_check() { return 0; }
policy_rule() { echo "rule $*" >> trace; }
local_route() { echo "route $*" >> trace; }
nft() { return 1; }
>trace; if gateway_up; then exit 52; fi
test ! -e run/attached; test "$(grep -c del trace)" = 4
nft() { if [ "$1" = -a ]; then echo 'counter goto tc_decide comment "tewa-center-v3" # handle 7'; fi; return 0; }
gateway_up; gateway_active
gateway_down; test ! -f run/attached
grep -Fq "split_policy handle 7" run/detach.nft
if grep -Fq "flush chain inet tewa_split split_policy" run/detach.nft; then exit 53; fi
''')

    def test_profiles(self):
        self.shell(r'''
mkdir -p etc/rules/current; echo 1 > etc/rules/current/created
echo https://example.org/test > etc/subscription.url
printf "#!/bin/sh\nexit 0\n" > cores/mihomo; chmod 755 cores/mihomo
first_line() { if [ "$1" = /proc/sys/kernel/random/uuid ]; then echo testuuid; else IFS= read -r row < "$1"; echo "$row"; fi; }
make_profiles
grep -Fq 203.0.113.18 etc/mosdns.yaml
grep -Fq "path: ./rules/current/direct.list" etc/mihomo.yaml
test "$(grep -c 'exec: nftset' etc/mosdns.yaml)" = 2
echo http://bad.url > etc/subscription.url
if make_profiles; then exit 70; fi
grep -Fq https://example.org/test etc/mihomo.yaml
''')
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML needed only for the additional YAML checks")
        data = yaml.safe_load((self.work / "etc/mosdns.yaml").read_text())
        tags = {p.get("tag"): p for p in data["plugins"]}
        self.assertEqual(tags["ecs_cn"]["args"]["mask4"], 24)
        self.assertNotIn("nftset", str(tags["unknown"]))
        mi = yaml.safe_load((self.work / "etc/mihomo.yaml").read_text())
        self.assertEqual(mi["proxy-providers"]["Nodes"]["url"], "https://example.org/test")
        self.assertEqual(mi["dns"]["enhanced-mode"], "redir-host")
        self.assertEqual(mi["listeners"][0]["proxy"], "Gateway")
        self.assertEqual(mi["rules"][-1], "MATCH,REJECT")


if __name__ == "__main__":
    unittest.main()
