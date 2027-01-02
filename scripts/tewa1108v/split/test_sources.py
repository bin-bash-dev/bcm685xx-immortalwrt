"""Offline tests for tewa.sources, source-aware profiles and tewa.center compatibility.

Run: python -B test_sources.py -v
Cleanup only unlinks whitelisted file paths and rmdir()s known empty directories.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
LIB = ROOT / "files/usr/share/tewa-center"
RPC_DIR = ROOT / "files/usr/libexec/rpcd"
ACL_PATH = ROOT / "files/usr/share/rpcd/acl.d/luci-app-tewa-acl.json"

JSHN_MOCK = r'''
J_US=$(printf '\037')
json_init() { J_OPS=""; }
json_add_string() { J_OPS="${J_OPS}str${J_US}$1${J_US}$2
"; }
json_add_int() { local v="$2"; case "$v" in ''|*[!0-9-]*) v=0 ;; esac; J_OPS="${J_OPS}int${J_US}$1${J_US}$v
"; }
json_add_object() { J_OPS="${J_OPS}obj${J_US}$1
"; }
json_close_object() { J_OPS="${J_OPS}endobj
"; }
json_add_array() { J_OPS="${J_OPS}arr${J_US}$1
"; }
json_close_array() { J_OPS="${J_OPS}endarr
"; }
json_dump() { printf '%s' "$J_OPS" | python -B "{W}/mock_jshn_dump.py"; }
# Forbid argv-based jshn payload parsing: private URLs/passwords must never enter jshn -r argv.
json_load() { printf 'forbidden json_load\n' >> "{W}/run/jsonload.trace"; return 99; }
json_load_file() { printf 'unexpected json_load_file\n' >> "{W}/run/jsonload.trace"; return 99; }
json_cleanup() { :; }
'''

JSHN_DUMP_PY = r'''
import json, sys
us = chr(31)
root = {}
stack = [(root, "")]
def put(name, val):
    cur, _ = stack[-1]
    if isinstance(cur, list):
        cur.append(val)
    else:
        cur[name] = val
for raw in sys.stdin.read().split('\n'):
    if not raw:
        continue
    parts = raw.split(us)
    op = parts[0]
    if op == 'str':
        put(parts[1], parts[2])
    elif op == 'int':
        put(parts[1], int(parts[2]))
    elif op == 'obj':
        stack.append(({}, parts[1]))
    elif op == 'arr':
        stack.append(([], parts[1]))
    elif op in ('endobj', 'endarr'):
        obj, name = stack.pop()
        put(name, obj)
sys.stdout.write(json.dumps(root, ensure_ascii=False))
'''

JSONFILTER_MOCK_PY = r'''

import json, re, sys
from pathlib import Path

trace = Path(r"{W}") / "run" / "jsonfilter.argv"
with trace.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:], ensure_ascii=False) + "\n")
for a in sys.argv[1:]:
    if "SECRET" in a or "TOKEN" in a or a.startswith("https://"):
        sys.exit(97)

args = sys.argv[1:]
src = None
exprs = []
i = 0
while i < len(args):
    a = args[i]
    if a == "-s":
        src = args[i + 1]; i += 2
    elif a == "-i":
        src = Path(args[i + 1]).read_text(encoding="utf-8"); i += 2
    elif a == "-e":
        exprs.append(args[i + 1]); i += 2
    else:
        i += 1
if src is None:
    src = sys.stdin.read()
try:
    d = json.loads(src)
except Exception:
    sys.exit(1)

def emit_expr(e):
    if e == "@":
        return json.dumps(d, ensure_ascii=False)
    if e == "@.now":
        return str(d.get("now", ""))
    if e == "@.all[*]":
        return "\n".join(str(x) for x in d.get("all", []))
    m = re.fullmatch(r"@\.([A-Za-z_][A-Za-z0-9_]*)", e)
    if m:
        k = m.group(1)
        if k not in d:
            return None
        v = d[k]
        if v is None: return ""
        if isinstance(v, bool): return "1" if v else "0"
        if isinstance(v, (int, float)): return str(v)
        if isinstance(v, str): return v
        return json.dumps(v, ensure_ascii=False)
    return None

out = []
for e in exprs or ["@"]:
    v = emit_expr(e)
    if v is None:
        sys.exit(1)
    out.append(v)
sys.stdout.write("\n".join(out))
'''

MOCKS_BODY = r'''
LIB="{W}/lib"
. "$LIB/manager.sh"
LIB="{W}/lib"
. "$LIB/gateway.sh"
. "$LIB/profiles.sh"
. "$LIB/sources.sh"
BASE="{W}/etc"; RDIR="$BASE/rules"; RUN="{W}/run"; CORES="{W}/cores"
INIT="{W}/init"; SYS="{W}/sys"; WORKER="{W}/mock-worker.sh"
LIB="{W}/lib"
mkdir -p "$RUN"
REAL_CHMOD=$(command -v chmod 2>/dev/null || true)
command() {
    if [ "${NO_FLOCK:-0}" = 1 ] && [ "${1:-}" = "-v" ] && [ "${2:-}" = "flock" ]; then return 1; fi
    builtin command "$@"
}
chmod() {
    printf '%s\n' "chmod $*" >> "$RUN/chmod.trace"
    if [ -n "$REAL_CHMOD" ]; then "$REAL_CHMOD" "$@"; else python -B -c 'import os,sys; os.chmod(sys.argv[2], int(sys.argv[1], 8))' "$@"; fi
}
flock() {
    if [ -n "${ATTACH_ON_LOCK:-}" ]; then : > "$RUN/attached"; fi
    [ "${FAKE_LOCK_BUSY:-0}" != 1 ]
}
mv() {
    local last= a
    for a do last="$a"; done
    if [ "${FAIL_STALE_MV:-0}" = 1 ]; then
        case "$*" in *profile.stale.new*) return 1 ;; esac
    fi
    if [ "${FAIL_MV_CURRENT:-0}" = 1 ]; then
        case "$last" in */sources/current) case "$*" in *current.new*) return 1 ;; esac ;; esac
    fi
    if [ "${FAIL_ROLLBACK_URL:-0}" = 1 ]; then
        case "$*" in *subscription.url.prev*) return 1 ;; esac
    fi
    command mv "$@"
}
first_line() {
    local row=
    if [ "$1" = /proc/sys/kernel/random/uuid ]; then printf '00000000-1111-2222-3333-444444444444'; return 0; fi
    if [ -r "$1" ]; then IFS= read -r row < "$1" || :; fi
    printf '%s' "$row"
}
uci() {
    [ "${1:-}" = "-q" ] && shift
    [ "${1:-}" = "get" ] || return 1
    if [ -f "{W}/uci/$2" ]; then IFS= read -r _u < "{W}/uci/$2" || :; printf '%s' "${_u:-}"; return 0; fi
    return 1
}
nft() { return 1; }
ubus() { return 1; }
ip() { return 1; }
pidof() { return 1; }
free_kb() { echo 65536; }
owned() { [ "${MIHOMO_OWNED:-0}" = 1 ]; }
jsonfilter() {
    python -B "{W}/mock_jsonfilter.py" "$@"
}
curl() {
    printf '%s\n' "curl $*" >> "$RUN/curl.trace"
    case " $* " in *" --data-binary @-"*) cat > "$RUN/curl.body" ;; esac
    if [ "${CURL_FAIL_STDERR:-0}" = 1 ]; then
        echo "curl: (6) Could not resolve host: sub-a.example.com token=SECRETA" >&2
        return 6
    fi
    case " $* " in
        *"%{http_code}"*) printf '%s' "${CURL_HTTP_CODE:-204}" ;;
        *"/proxies/Gateway"*)
            case " $* " in *"--data-binary"*) ;; *) printf '%s' "${CURL_NODE_JSON}" ;; esac
            ;;
    esac
    return 0
}
'''
LIB_FILES = [
    "manager.sh", "profiles.sh", "rules.sh", "gateway.sh", "sources.sh",
    "mosdns.template", "mihomo.template", "provider.awk",
]


class SourcesTest(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="tewa-sources-test-", dir=ROOT))
        for d in ("etc", "etc/rules", "etc/rules/current", "run", "cores", "lib", "init", "sys", "uci"):
            (self.work / d).mkdir()
        for name in LIB_FILES:
            shutil.copyfile(LIB / name, self.work / "lib" / name)
        (self.work / "etc/rules/current/created").write_text("1\n", encoding="utf-8", newline="\n")
        (self.work / "uci/tewa_center.main.ecs_ip").write_text("203.0.113.18\n", encoding="utf-8", newline="\n")
        (self.work / "jshn.sh").write_text(JSHN_MOCK.replace("{W}", self.work.as_posix()) + "\n", encoding="utf-8", newline="\n")
        (self.work / "mock_jshn_dump.py").write_text(JSHN_DUMP_PY, encoding="utf-8", newline="\n")
        (self.work / "mock_jsonfilter.py").write_text(JSONFILTER_MOCK_PY.replace("{W}", self.work.as_posix()), encoding="utf-8", newline="\n")
        mocks = MOCKS_BODY.replace("{W}", self.work.as_posix())
        (self.work / "mock-worker.sh").write_text(
            "#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"" + self.work.as_posix() + "/run/worker.trace\"\nexit \"${WORKER_RC:-0}\"\n",
            encoding="utf-8", newline="\n")
        os.chmod(self.work / "mock-worker.sh", 0o755)

        sources_rpc = (RPC_DIR / "tewa.sources").read_text(encoding="utf-8")
        center_rpc = (RPC_DIR / "tewa.center").read_text(encoding="utf-8")
        prefix = "#!/bin/bash\n. '" + self.work.as_posix() + "/jshn.sh'\n" + mocks + "\n"
        s_runner = prefix + sources_rpc[sources_rpc.index("answer() {"):]
        c_runner = prefix + center_rpc[center_rpc.index("status_data() {"):]
        (self.work / "runner-sources").write_text(s_runner, encoding="utf-8", newline="\n")
        (self.work / "runner-center").write_text(c_runner, encoding="utf-8", newline="\n")
        self.boot = mocks
        self.curl_default = "{\"now\":\"n1\",\"all\":[\"n1\",\"n2\"]}"

    def tearDown(self):
        files = [
            "jshn.sh", "mock-worker.sh", "runner-sources", "runner-center", "mock_jshn_dump.py", "mock_jsonfilter.py",
            "run/jsonfilter.argv", "run/jsonload.trace",
            "etc/subscription.url", "etc/subscription.url.new", "etc/subscription.url.prev", "etc/adg.netrc", "etc/adg.netrc.new",
            "etc/mihomo.yaml", "etc/mihomo.new", "etc/mosdns.yaml", "etc/mosdns.new",
            "etc/controller.header", "etc/nodes.yaml", "etc/profile.stale", "etc/profile.stale.new", "etc/restore.armed",
            "etc/rules/current/created",
            "run/lock", "run/message", "run/message.next", "run/attached", "run/task", "run/result",
            "run/finished", "run/source.refresh", "run/source.refresh.new", "run/curl.trace",
            "run/curl.body", "run/worker.trace", "run/chmod.trace", "run/detach.nft",
            "cores/mihomo",
            "uci/tewa_center.main.ecs_ip", "uci/tewa_center.main.auto_takeover",
        ]
        for name in LIB_FILES + ["management.sh"]:
            files.append("lib/" + name)
        for fixed in ("index", "index.new", "seq", "seq.new", "current", "current.new"):
            files.append("etc/sources/" + fixed)
        for n in range(1, 50):
            files.append("etc/sources/s%d.url" % n)
            files.append("etc/sources/s%d.url.new" % n)
        dirs = [
            "etc/rules/current", "etc/rules", "etc/sources", "run", "cores", "lib", "init", "sys", "uci", "etc",
        ]
        for p in dirs:
            self.assertFalse((self.work / p).is_symlink(), "unexpected symlink dir " + p)
        for name in files:
            p = self.work / name
            self.assertFalse(p.is_symlink(), "unexpected symlink " + name)
            p.unlink(missing_ok=True)
        for d in dirs:
            p = self.work / d
            if p.is_dir():
                p.rmdir()
        self.work.rmdir()
        self.assertFalse(self.work.exists())

    def rpc(self, target, method, payload=None, env=None, check_rc=True):
        runner = self.work / ("runner-sources" if target == "sources" else "runner-center")
        args = ["bash", str(runner), "list"] if method == "list" else ["bash", str(runner), "call", method]
        e = dict(os.environ, PYTHONUTF8="1")
        e.setdefault("CURL_NODE_JSON", self.curl_default)
        if env:
            e.update(env)
        proc = subprocess.run(args, input=json.dumps(payload, ensure_ascii=False) if payload is not None else "",
                              capture_output=True, text=True, encoding="utf-8", env=e, cwd=self.work, timeout=60)
        if check_rc:
            self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        self.assertNotIn("unexpected-", proc.stderr)
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
        return data, proc

    def shell(self, body):
        raw = (self.boot + "\n" + body + "\n").encode("utf-8")
        proc = subprocess.run(["bash", "-s"], input=raw,
                              capture_output=True, cwd=self.work,
                              env=dict(os.environ, PYTHONUTF8="1"), timeout=60)
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr).decode("utf-8", "replace")[-1000:])
        out = proc.stdout.decode("utf-8")
        self.assertNotIn("unexpected-", proc.stderr.decode("utf-8", "replace"))
        return out

    def add(self, label, url):
        res, proc = self.rpc("sources", "add", {"label": label, "value": url})
        if url:
            self.assertNotIn(url, proc.stdout + proc.stderr)
        return res

    def setup_two_sources(self):
        url_a = "https://sub-a.example.com/nodes?token=SECRETA"
        url_b = "https://sub-b.example.net/feed?token=SECRETB"
        self.assertEqual(self.add("来源 A", url_a)["ok"], 1)
        self.assertEqual(self.add("来源 B", url_b)["ok"], 1)
        return url_a, url_b

    def make_mock_mihomo(self, rc=0):
        b = self.work / "cores/mihomo"
        b.write_text("#!/bin/sh\nexit %d\n" % rc, encoding="utf-8", newline="\n")
        os.chmod(b, 0o755)

    def test_schema_and_acl_least_privilege(self):
        schema, _ = self.rpc("sources", "list")
        self.assertEqual(set(schema), {"status", "add", "rename", "remove", "activate", "refresh"})
        self.assertEqual(schema["add"], {"label": "", "value": ""})
        self.assertEqual(schema["rename"], {"id": "", "label": ""})
        for m in ("remove", "activate", "refresh"):
            self.assertEqual(schema[m], {"id": ""})
        cschema, _ = self.rpc("center", "list")
        self.assertEqual(set(cschema), {"run", "nodes", "status", "save", "switch"})

        acl = json.loads(ACL_PATH.read_text(encoding="utf-8"))["luci-app-tewa-acl"]
        self.assertIn("tewa_acl", acl["read"]["uci"])
        self.assertIn("tewa_acl", acl["write"]["uci"])
        self.assertEqual(acl["read"]["ubus"]["tewa.sources"], ["status"])
        self.assertEqual(set(acl["write"]["ubus"]["tewa.sources"]), {"add", "rename", "remove", "activate", "refresh"})
        for methods in acl["read"]["ubus"].values():
            for m in ("add", "rename", "remove", "activate", "refresh"):
                self.assertNotIn(m, methods)
            self.assertNotIn("*", methods)
        self.assertEqual(acl["read"]["ubus"]["tewa.center"], ["status", "nodes"])
        self.assertEqual(set(acl["write"]["ubus"]["tewa.center"]), {"run", "save", "switch"})

    def test_legacy_migration_and_existing_center_rpcs(self):
        legacy = "https://legacy.example.net/sub/LEGACYTOKEN"
        (self.work / "etc/subscription.url").write_text(legacy + "\n", encoding="utf-8", newline="\n")
        st, proc = self.rpc("sources", "status")
        self.assertEqual(len(st["items"]), 1)
        self.assertEqual(set(st["items"][0]), {"id", "label"})
        self.assertEqual(st["items"][0]["label"], "默认订阅")
        self.assertEqual(st["current"], st["items"][0]["id"])
        self.assertFalse((self.work / "etc/sources").exists(), "status must not persistently migrate legacy URL")
        self.assertFalse((self.work / "run/lock").exists(), "status must not create lock files")
        self.assertNotIn("LEGACYTOKEN", proc.stdout + proc.stderr)
        self.assertNotIn("legacy.example.net", proc.stdout + proc.stderr)
        st2, _ = self.rpc("sources", "status")
        self.assertEqual(st, st2, "synthesized legacy view must be idempotent")
        self.assertFalse((self.work / "etc/sources").exists())

        new_url = "https://new-legacy.example.org/n/NEWTOKEN"
        saved, saved_proc = self.rpc("center", "save", {"kind": "subscription", "login": "", "value": new_url})
        self.assertEqual(saved["ok"], 1)
        self.assertNotIn("NEWTOKEN", saved_proc.stdout + saved_proc.stderr)
        self.assertTrue((self.work / "etc/profile.stale").is_file())
        st3, _ = self.rpc("sources", "status")
        self.assertEqual(len(st3["items"]), 1)
        self.assertEqual(st3["current"], st3["items"][0]["id"])

        self.make_mock_mihomo(0)
        self.shell("make_profiles >/dev/null 2>&1")
        conf = (self.work / "etc/mihomo.yaml").read_text(encoding="utf-8")
        self.assertIn("url: '" + new_url + "'", conf)
        self.assertFalse((self.work / "etc/profile.stale").exists())

        adg, _ = self.rpc("center", "save", {"kind": "adg", "login": "admin", "value": "pw123"})
        self.assertEqual(adg["ok"], 1)
        self.assertIn("login admin password pw123", (self.work / "etc/adg.netrc").read_text(encoding="utf-8"))
        bad, _ = self.rpc("center", "save", {"kind": "other", "login": "", "value": "x"})
        self.assertEqual(bad["ok"], 0)

        run_ok, _ = self.rpc("center", "run", {"target": "system", "action": "nodes"})
        self.assertEqual(run_ok["ok"], 1)
        self.assertIn("queue system nodes", (self.work / "run/worker.trace").read_text(encoding="utf-8"))
        run_busy, _ = self.rpc("center", "run", {"target": "system", "action": "rules"}, env={"WORKER_RC": "3"})
        self.assertEqual(run_busy["ok"], 0)

        nodes_off, _ = self.rpc("center", "nodes")
        self.assertEqual(nodes_off["ok"], 0)
        (self.work / "etc/controller.header").write_text("Authorization: Bearer x\n", encoding="utf-8", newline="\n")
        os.chmod(self.work / "etc/controller.header", 0o600)
        nodes, _ = self.rpc("center", "nodes", env={"MIHOMO_OWNED": "1"})
        self.assertEqual(nodes, {"now": "n1", "all": ["n1", "n2"]})
        sw, _ = self.rpc("center", "switch", {"node": "n2"}, env={"MIHOMO_OWNED": "1"})
        self.assertEqual(sw["ok"], 1)
        body_txt = (self.work / "run/curl.body").read_text(encoding="utf-8")
        self.assertEqual(json.loads(body_txt), {"name": "n2"})

    def test_add_rename_remove_and_validation(self):
        st, _ = self.rpc("sources", "status")
        self.assertEqual(st, {"items": [], "current": ""})
        url_a, url_b = self.setup_two_sources()
        st, proc = self.rpc("sources", "status")
        self.assertEqual([x["label"] for x in st["items"]], ["来源 A", "来源 B"])
        self.assertEqual(st["current"], "")
        for x in st["items"]:
            self.assertEqual(set(x), {"id", "label"})
        self.assertNotIn("SECRETA", proc.stdout)
        self.assertNotIn("sub-a.example.com", proc.stdout)

        for label, url in [
            ("dup", url_a), ("bad http", "http://sub.example.com/a"), ("bad ftp", "ftp://a.b/c"),
            ("space url", "https://a b.example.com/x"), ("quote", "https://ex.example.com/a'b"),
            ("empty", ""), ("long", "https://ex.example.com/" + "a" * 4200),
        ]:
            r = self.add(label, url)
            self.assertEqual(r["ok"], 0, (label, url))
        for bad_label in ("", " lead", "trail ", "a'b", 'a"b', "a\\b", "a\nb", "x" * 65):
            r = self.add(bad_label, "https://valid.example.com/" + str(len(bad_label)))
            self.assertEqual(r["ok"], 0, repr(bad_label))
        st_after, _ = self.rpc("sources", "status")
        self.assertEqual(len(st_after["items"]), 2)

        r1, r2 = st_after["items"][0]["id"], st_after["items"][1]["id"]
        rn, _ = self.rpc("sources", "rename", {"id": r1, "label": "改名 甲"})
        self.assertEqual(rn["ok"], 1)
        for bad_id in ("s999", "s0", "s01", "../decoy", "s1;echo", "../../etc/passwd", ""):
            for method, payload in [
                ("rename", {"id": bad_id, "label": "x"}),
                ("remove", {"id": bad_id}),
                ("activate", {"id": bad_id}),
                ("refresh", {"id": bad_id}),
            ]:
                res, _ = self.rpc("sources", method, payload)
                self.assertEqual(res["ok"], 0, (method, bad_id))

        rm, _ = self.rpc("sources", "remove", {"id": r2})
        self.assertEqual(rm["ok"], 1)
        self.assertFalse((self.work / ("etc/sources/" + r2 + ".url")).exists())
        again, _ = self.rpc("sources", "remove", {"id": r2})
        self.assertEqual(again["ok"], 0)
        self.assertEqual(self.add("新源 C", "https://c.example.com/n")["ok"], 1)
        st_new, _ = self.rpc("sources", "status")
        ids = [x["id"] for x in st_new["items"]]
        self.assertNotIn(r2, ids)
        stale_rename, _ = self.rpc("sources", "rename", {"id": r2, "label": "劫持"})
        self.assertEqual(stale_rename["ok"], 0)
        self.assertIn("新源 C", [x["label"] for x in st_new["items"]])

        none_res, _ = self.rpc("sources", "add", None, check_rc=False)
        self.assertIsNone(none_res)
        proc2 = subprocess.run(["bash", str(self.work / "runner-sources"), "call", "add"],
                               input="{broken", capture_output=True, text=True, cwd=self.work)
        self.assertNotEqual(proc2.returncode, 0)
        self.assertEqual(len(self.rpc("sources", "status")[0]["items"]), 2)

    def test_switching_profile_stale_and_attached_guards(self):
        url_a, url_b = self.setup_two_sources()
        st, _ = self.rpc("sources", "status")
        s1, s2 = st["items"][0]["id"], st["items"][1]["id"]

        act1, _ = self.rpc("sources", "activate", {"id": s1})
        self.assertEqual(act1["ok"], 1)
        self.assertTrue((self.work / "etc/profile.stale").is_file())
        self.assertEqual((self.work / "etc/subscription.url").read_text(encoding="utf-8").strip(), url_a)
        st_center, _ = self.rpc("center", "status")
        self.assertEqual(st_center["profile_stale"], 1)
        self.assertEqual(st_center["has_subscription"], 1)

        self.make_mock_mihomo(1)
        self.shell("if make_profiles >/dev/null 2>&1; then exit 9; fi\nprintf OK")
        self.assertTrue((self.work / "etc/profile.stale").exists())

        self.make_mock_mihomo(0)
        self.shell("make_profiles >/dev/null 2>&1")
        conf = (self.work / "etc/mihomo.yaml").read_text(encoding="utf-8")
        self.assertIn("url: '" + url_a + "'", conf)
        self.assertFalse((self.work / "etc/profile.stale").exists())

        act2, _ = self.rpc("sources", "activate", {"id": s2})
        self.assertEqual(act2["ok"], 1)
        self.assertTrue((self.work / "etc/profile.stale").exists())
        self.shell("make_profiles >/dev/null 2>&1")
        conf2 = (self.work / "etc/mihomo.yaml").read_text(encoding="utf-8")
        self.assertIn("url: '" + url_b + "'", conf2)
        self.assertNotIn(url_a, conf2)

        del_cur, _ = self.rpc("sources", "remove", {"id": s2})
        self.assertEqual(del_cur["ok"], 0)

        (self.work / "run/attached").write_text("br-lan\n", encoding="utf-8", newline="\n")
        before_url = (self.work / "etc/subscription.url").read_bytes()
        for method, payload in [
            ("activate", {"id": s1}), ("add", {"label": "Z", "value": "https://z.example.com/z"}),
            ("rename", {"id": s1, "label": "Z"}), ("remove", {"id": s1}),
        ]:
            res, _ = self.rpc("sources", method, payload)
            self.assertEqual(res["ok"], 0, (method, res))
        self.assertEqual((self.work / "etc/subscription.url").read_bytes(), before_url)
        self.assertEqual(self.rpc("sources", "status")[0]["current"], s2)

        (self.work / "run/attached").unlink()
        self.assertEqual(self.rpc("sources", "remove", {"id": s1})[0]["ok"], 1)

    def test_refresh_online_local_and_secret_redaction(self):
        url_a, url_b = self.setup_two_sources()
        st, _ = self.rpc("sources", "status")
        s1, s2 = st["items"][0]["id"], st["items"][1]["id"]
        self.assertEqual(self.rpc("sources", "activate", {"id": s1})[0]["ok"], 1)
        self.make_mock_mihomo(0)
        self.shell("make_profiles >/dev/null 2>&1")

        r_local, proc_local = self.rpc("sources", "refresh", {"id": s1}, env={"MIHOMO_OWNED": "0"})
        self.assertEqual(r_local["ok"], 0)
        self.assertIn("仅完成本地校验", r_local["message"])
        self.assertIn("尚未联网刷新", r_local["message"])
        self.assertNotIn(url_a, proc_local.stdout + proc_local.stderr)
        self.assertFalse((self.work / "run/source.refresh").exists())
        trace = self.work / "run/curl.trace"
        self.assertFalse(trace.exists(), "local-only refresh must not call curl")

        (self.work / "etc/nodes.yaml").write_text("proxies:\n  - name: node1\n", encoding="utf-8", newline="\n")
        r_yaml, _ = self.rpc("sources", "refresh", {"id": s1}, env={"MIHOMO_OWNED": "0"})
        self.assertIn("本地节点缓存校验通过", r_yaml["message"])
        (self.work / "etc/nodes.yaml").write_text("<html>blocked</html>\n", encoding="utf-8", newline="\n")
        r_html, _ = self.rpc("sources", "refresh", {"id": s1}, env={"MIHOMO_OWNED": "0"})
        self.assertIn("本地节点缓存格式异常", r_html["message"])

        r_ok, _ = self.rpc("sources", "refresh", {"id": s1}, env={"MIHOMO_OWNED": "1", "CURL_HTTP_CODE": "204"})
        self.assertEqual(r_ok["ok"], 1)
        self.assertTrue((self.work / "run/source.refresh").is_file())
        self.assertIn("127.0.0.1:19090/providers/proxies/Nodes", trace.read_text(encoding="utf-8"))

        (self.work / "run/source.refresh").unlink()
        r_fail, _ = self.rpc("sources", "refresh", {"id": s1}, env={"MIHOMO_OWNED": "1", "CURL_HTTP_CODE": "500"})
        self.assertEqual(r_fail["ok"], 0)
        self.assertFalse((self.work / "run/source.refresh").exists())

        r_tls, proc_tls = self.rpc("sources", "refresh", {"id": s1}, env={"MIHOMO_OWNED": "1", "CURL_FAIL_STDERR": "1"})
        self.assertEqual(r_tls["ok"], 0)
        combined = json.dumps(r_tls, ensure_ascii=False) + proc_tls.stdout + proc_tls.stderr
        for secret in ("SECRETA", "sub-a.example.com", "token=", url_a):
            self.assertNotIn(secret, combined)

        self.assertEqual(self.rpc("sources", "activate", {"id": s2})[0]["ok"], 1)
        r_stale_b, _ = self.rpc("sources", "refresh", {"id": s2}, env={"MIHOMO_OWNED": "1"})
        self.assertEqual(r_stale_b["ok"], 0)
        self.assertIn("仅完成本地校验", r_stale_b["message"])
        r_stale_a, _ = self.rpc("sources", "refresh", {"id": s1}, env={"MIHOMO_OWNED": "1"})
        self.assertEqual(r_stale_a["ok"], 0)

    def test_lock_busy_atomic_failure_and_dash_posix(self):
        self.setup_two_sources()
        self.assertEqual(self.rpc("sources", "activate", {"id": "s1"})[0]["ok"], 1)
        d = self.work / "etc/sources"
        before = {name: (d / name).read_bytes() for name in ("index", "s1.url", "s2.url", "current")}
        before_url = (self.work / "etc/subscription.url").read_bytes()
        for method, payload in [
            ("add", {"label": "N", "value": "https://n.example.com/n"}),
            ("rename", {"id": "s1", "label": "X"}),
            ("activate", {"id": "s2"}), ("remove", {"id": "s2"}), ("refresh", {"id": "s1"}),
        ]:
            r, _ = self.rpc("sources", method, payload, env={"FAKE_LOCK_BUSY": "1"})
            self.assertEqual(r["ok"], 0)
            self.assertIn("有任务运行中", r["message"])
        after = {name: (d / name).read_bytes() for name in before}
        self.assertEqual(before, after)
        self.assertEqual((self.work / "etc/subscription.url").read_bytes(), before_url)
        self.assertFalse((d / "index.new").exists())
        self.assertFalse((d / "s3.url").exists(), "lock-busy add must not allocate files")

        self.shell('''
mv() {
    if [ "$3" = "$(src_dir)/index" ]; then return 1; fi
    command mv "$@"
}
if sources_add_locked failmv https://fail.example.com/x; then exit 7; fi
[ ! -e "$(src_dir)/s3.url" ]
[ ! -e "$(src_dir)/index.new" ]
grep -q "来源 A" "$(src_dir)/index"
''')

        shell_exe = shutil.which("dash") or shutil.which("sh")
        chmod_py = "python -B -c 'import os,sys; os.chmod(sys.argv[2], int(sys.argv[1], 8))' \"$@\""
        preamble = "\n".join([
            "LIB=\"" + self.work.as_posix() + "/lib\"",
            "BASE=\"" + self.work.as_posix() + "/etc\"",
            "RUN=\"" + self.work.as_posix() + "/run\"",
            "TEWA_SOURCES_LOADED=0",
            ". \"$LIB/sources.sh\"",
            "gateway_active() { [ -f \"$RUN/attached\" ]; }",
            "flock() { return 0; }",
            "chmod() { " + chmod_py + "; }",
        ]) + "\n"
        dash_script = preamble + '\n'.join([
            "sources_add_locked posix1 https://p1.example.com/a || exit 11",
            "id1=$SRC_LAST_ID",
            "sources_add_locked posix2 https://p2.example.com/b || exit 12",
            "id2=$SRC_LAST_ID",
            "sources_rename_locked \"$id1\" posix-one || exit 13",
            "sources_activate_locked \"$id2\" || exit 14",
            "[ -f \"$BASE/profile.stale\" ] || exit 15",
            "[ \"$(src_current_id)\" = \"$id2\" ] || exit 16",
            "sources_remove_locked \"$id1\" || exit 17",
            "if sources_remove_locked \"$id2\"; then exit 18; fi",
            "[ -s \"$BASE/subscription.url\" ] || exit 19",
            "printf 'posix-ok\\n'",
        ]) + "\n"
        proc = subprocess.run([shell_exe, "-s"], input=dash_script.encode("utf-8"), capture_output=True,
                              cwd=self.work, env=dict(os.environ, PYTHONUTF8="1"), timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("posix-ok", proc.stdout.decode("utf-8"))

    def test_center_status_fields_and_partner_path_status(self):
        keys_expected = {
            "arm64", "nft_version", "arch", "kernel", "free", "memory", "hardware", "natc", "attached",
            "task", "message", "finished", "result", "sync", "filters", "adg_port", "lan_ip", "rules",
            "previous", "direct", "proxy", "cn4", "cn6", "loaded", "busy", "auto", "interval", "ecs",
            "has_subscription", "has_nodes", "has_mosdns", "has_mihomo", "has_adg", "mosdns", "adg", "mihomo",
        }
        st, _ = self.rpc("center", "status")
        self.assertTrue(keys_expected.issubset(set(st)), keys_expected - set(st))
        self.assertIs(type(st["auto_takeover"]), int)
        self.assertEqual(st["auto_takeover"], 0)
        for k in ("armed", "dns_hits", "proxy_hits"):
            self.assertIs(type(st[k]), int)
        self.assertIs(type(st["path_state"]), str)
        self.assertIs(type(st["path_reason"]), str)

        (self.work / "uci/tewa_center.main.auto_takeover").write_text("1\n", encoding="utf-8", newline="\n")
        st2, _ = self.rpc("center", "status")
        self.assertEqual(st2["auto_takeover"], 1)

        (self.work / "lib/management.sh").write_text(
            "path_status() {\n"
            "\tjson_add_int auto_takeover 1\n"
            "\tjson_add_int armed 1\n"
            "\tjson_add_string path_state restore-ready\n"
            "\tjson_add_int dns_hits 12\n"
            "\tjson_add_int proxy_hits 34\n"
            "\tjson_add_string path_reason partner-sanitized\n"
            "}\n", encoding="utf-8", newline="\n")
        st3, proc = self.rpc("center", "status")
        self.assertEqual(st3["armed"], 1)
        self.assertEqual(st3["path_state"], "restore-ready")
        self.assertEqual(st3["dns_hits"], 12)
        self.assertEqual(st3["proxy_hits"], 34)
        self.assertEqual(st3["path_reason"], "partner-sanitized")
        for k in ("auto_takeover", "armed", "path_state", "dns_hits", "proxy_hits", "path_reason"):
            self.assertEqual(len(re.findall('"' + k + '":', proc.stdout)), 1, k)


    def test_real_management_sh_offline_integration(self):
        src = LIB / "management.sh"
        if not src.is_file():
            self.skipTest("partner management.sh not present in tree")
        shutil.copyfile(src, self.work / "lib/management.sh")
        (self.work / "etc/restore.armed").write_text("1\n", encoding="utf-8", newline="\n")
        (self.work / "uci/tewa_center.main.auto_takeover").write_text("1\n", encoding="utf-8", newline="\n")
        st, proc = self.rpc("center", "status")
        self.assertIs(type(st["auto_takeover"]), int)
        self.assertIs(type(st["armed"]), int)
        self.assertIs(type(st["path_state"]), str) and st["path_state"]
        self.assertIs(type(st["dns_hits"]), int)
        self.assertIs(type(st["proxy_hits"]), int)
        self.assertIs(type(st["path_reason"]), str)
        for k in ("auto_takeover", "armed", "path_state", "dns_hits", "proxy_hits", "path_reason"):
            self.assertEqual(len(re.findall(chr(34) + k + chr(34) + ":", proc.stdout)), 1, k)
        self.assertNotIn("subscription.url", proc.stdout)

    def test_status_pure_read_migration_on_write_and_no_ghost(self):
        legacy = "https://legacy.example.com/p/LEGACYSECRET"
        (self.work / "etc/subscription.url").write_text(legacy + "\n", encoding="utf-8", newline="\n")
        st, proc = self.rpc("sources", "status")
        self.assertEqual(len(st["items"]), 1)
        sid = st["items"][0]["id"]
        self.assertEqual(st["current"], sid)
        self.assertFalse((self.work / "etc/sources").exists())
        self.assertFalse((self.work / "run/lock").exists())
        self.assertNotIn("LEGACYSECRET", proc.stdout + proc.stderr)

        # Next authorized write migrates inside the lock, then executes the operation.
        rn, _ = self.rpc("sources", "rename", {"id": sid, "label": "主线路"})
        self.assertEqual(rn["ok"], 1)
        self.assertTrue((self.work / "etc/sources/index").is_file())
        self.assertIn("主线路", (self.work / "etc/sources/index").read_text(encoding="utf-8"))
        self.assertEqual((self.work / ("etc/sources/" + sid + ".url")).read_text(encoding="utf-8").strip(), legacy)
        self.assertEqual(self.rpc("sources", "status")[0]["current"], sid)

        # Legacy save with a URL outside the index clears current (legacy fallback).
        new_url = "https://other.example.org/sub/TOK2"
        self.assertEqual(self.rpc("center", "save", {"kind": "subscription", "login": "", "value": new_url})[0]["ok"], 1)
        self.assertEqual(self.rpc("sources", "status")[0]["current"], "")
        for item in list(self.rpc("sources", "status")[0]["items"]):
            self.assertEqual(self.rpc("sources", "remove", {"id": item["id"]})[0]["ok"], 1)

        # Index exists (empty): leftover legacy subscription.url must NOT resurrect a ghost entry.
        self.assertTrue((self.work / "etc/sources/index").is_file())
        after, proc_after = self.rpc("sources", "status")
        self.assertEqual(after, {"items": [], "current": ""})
        self.assertNotIn("TOK2", proc_after.stdout)

    def test_missing_flock_fails_closed(self):
        url_a, _ = self.setup_two_sources()
        self.assertEqual(self.rpc("sources", "activate", {"id": "s1"})[0]["ok"], 1)
        sub_path = self.work / "etc/subscription.url"
        idx_path = self.work / "etc/sources/index"
        stale_path = self.work / "etc/profile.stale"
        before_sub = sub_path.read_bytes()
        before_idx = idx_path.read_bytes()
        stale_ino = stale_path.stat().st_ino if stale_path.exists() else None
        env = {"NO_FLOCK": "1"}
        for method, payload in [
            ("add", {"label": "N", "value": "https://n.example.com/x"}),
            ("rename", {"id": "s1", "label": "X"}),
            ("remove", {"id": "s2"}),
            ("activate", {"id": "s2"}),
            ("refresh", {"id": "s1"}),
        ]:
            r, _ = self.rpc("sources", method, payload, env=env)
            self.assertEqual(r["ok"], 0, method)
            self.assertIn("flock", r["message"])
        s, _ = self.rpc("center", "save", {"kind": "subscription", "login": "", "value": "https://replace.example.com/new"}, env=env)
        self.assertEqual(s["ok"], 0)
        self.assertIn("flock", s["message"])
        self.assertEqual(sub_path.read_bytes(), before_sub)
        self.assertEqual(idx_path.read_bytes(), before_idx)
        self.assertEqual(stale_path.stat().st_ino if stale_path.exists() else None, stale_ino)
        self.assertFalse((self.work / "etc/subscription.url.new").exists())
        # Unopenable lock path (directory) must return ok:0 JSON rather than dying in exec.
        lock_p = self.work / "run/lock"
        lock_p.unlink()
        lock_p.mkdir()
        try:
            r, _ = self.rpc("sources", "activate", {"id": "s2"})
            self.assertEqual(r["ok"], 0)
            s2, _ = self.rpc("center", "save", {"kind": "subscription", "login": "", "value": "https://replace.example.com/new"})
            self.assertEqual(s2["ok"], 0)
            self.assertEqual(sub_path.read_bytes(), before_sub)
        finally:
            lock_p.rmdir()

    def test_legacy_save_stale_order_and_attached_under_lock(self):
        url_a, _ = self.setup_two_sources()
        self.assertEqual(self.rpc("sources", "activate", {"id": "s1"})[0]["ok"], 1)
        self.make_mock_mihomo(0)
        self.shell("make_profiles >/dev/null 2>&1")
        self.assertFalse((self.work / "etc/profile.stale").exists())
        new_url = "https://replace.example.net/feed/NEWT0KEN"

        # Failure to publish profile.stale must prevent publishing replacement URL.
        r1, p1 = self.rpc("center", "save", {"kind": "subscription", "login": "", "value": new_url}, env={"FAIL_STALE_MV": "1"})
        self.assertEqual(r1["ok"], 0)
        self.assertNotIn("NEWT0KEN", p1.stdout + p1.stderr)
        self.assertEqual((self.work / "etc/subscription.url").read_text(encoding="utf-8").strip(), url_a)
        self.assertFalse((self.work / "etc/profile.stale").exists())

        # Attached appears only when flock is acquired (after the pre-lock check): still rejected under lock.
        r2, _ = self.rpc("center", "save", {"kind": "subscription", "login": "", "value": new_url}, env={"ATTACH_ON_LOCK": "1"})
        self.assertEqual(r2["ok"], 0)
        self.assertTrue((self.work / "run/attached").is_file())
        self.assertEqual((self.work / "etc/subscription.url").read_text(encoding="utf-8").strip(), url_a)
        (self.work / "run/attached").unlink()

        # Normal replacement succeeds and marks stale.
        r3, _ = self.rpc("center", "save", {"kind": "subscription", "login": "", "value": new_url})
        self.assertEqual(r3["ok"], 1)
        self.assertTrue((self.work / "etc/profile.stale").is_file())

    def test_activate_mv_current_failure_rollback_and_fail_closed_profile(self):
        url_a, url_b = self.setup_two_sources()
        self.assertEqual(self.rpc("sources", "activate", {"id": "s1"})[0]["ok"], 1)
        self.make_mock_mihomo(0)
        self.shell("make_profiles >/dev/null 2>&1")
        conf_path = self.work / "etc/mihomo.yaml"
        self.assertIn(url_a, conf_path.read_text(encoding="utf-8"))

        # mv current fails after subscription.url changed: previous URL is restored.
        r, _ = self.rpc("sources", "activate", {"id": "s2"}, env={"FAIL_MV_CURRENT": "1"})
        self.assertEqual(r["ok"], 0)
        self.assertEqual((self.work / "etc/subscription.url").read_text(encoding="utf-8").strip(), url_a)
        self.assertEqual(self.rpc("sources", "status")[0]["current"], "s1")
        for suffix in ("etc/subscription.url.new", "etc/subscription.url.prev", "etc/profile.stale.new", "etc/sources/current.new"):
            self.assertFalse((self.work / suffix).exists(), suffix)
        self.shell("make_profiles >/dev/null 2>&1")
        self.assertIn(url_a, conf_path.read_text(encoding="utf-8"))
        self.assertNotIn(url_b, conf_path.read_text(encoding="utf-8"))

        # Double fault: rollback of subscription.url also fails. make_profiles must fail closed,
        # never generating a mismatched config, and leave previous mihomo.yaml untouched.
        before_conf = conf_path.read_bytes()
        r2, _ = self.rpc("sources", "activate", {"id": "s2"}, env={"FAIL_MV_CURRENT": "1", "FAIL_ROLLBACK_URL": "1"})
        self.assertEqual(r2["ok"], 0)
        self.assertEqual((self.work / "etc/subscription.url").read_text(encoding="utf-8").strip(), url_b)
        self.assertEqual(self.rpc("sources", "status")[0]["current"], "s1")
        self.shell("if make_profiles >/dev/null 2>&1; then exit 7; fi\n[ -f etc/profile.stale ]")
        self.assertEqual(conf_path.read_bytes(), before_conf)

    def test_no_secret_in_external_argv_or_json_load(self):
        url_a, _ = self.setup_two_sources()
        self.assertEqual(self.rpc("sources", "activate", {"id": "s1"})[0]["ok"], 1)
        self.rpc("sources", "rename", {"id": "s1", "label": "甲"})
        self.rpc("sources", "refresh", {"id": "s1"})
        sub_secret_url = "https://sub-save.example.com/s?token=SECRETSUB"
        self.assertEqual(self.rpc("center", "save", {"kind": "subscription", "login": "", "value": sub_secret_url})[0]["ok"], 1)
        adg, adg_proc = self.rpc("center", "save", {"kind": "adg", "login": "admin", "value": "SECRETPW"})
        self.assertEqual(adg["ok"], 1)
        self.assertNotIn("SECRETPW", adg_proc.stdout + adg_proc.stderr)
        self.assertFalse((self.work / "run/jsonload.trace").exists(), "argv-based json_load must never be used")
        argv_log = self.work / "run/jsonfilter.argv"
        logged = argv_log.read_text(encoding="utf-8") if argv_log.exists() else ""
        for needle in ("SECRETA", "SECRETSUB", "SECRETPW", "sub-a.example.com", "sub-save.example.com", url_a, sub_secret_url):
            self.assertNotIn(needle, logged)


if __name__ == "__main__":
    unittest.main()
