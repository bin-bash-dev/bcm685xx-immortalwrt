"""Exercise the real init script with mock UCI; no network or firewall changes."""
import ipaddress
import itertools
import json
from pathlib import Path
import re
import shlex
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent
SERVICE = "files/etc/init.d/tewa-acl"
BOOT = r'''
extra_command() { :; }
config_load() { [ "$1" = tewa_acl ]; }
config_get() {
    local opt=opt_$3
    [ "$2" = main ] || opt="opt_${2}_$3"
    printf -v "$1" "%s" "${!opt:-$4}"
}
config_foreach() {
    [ "$2" = profile ] || return 1
    local sid
    for sid in $profiles; do "$1" "$sid"; done
}
nft() {
    echo "nft $*"
    while IFS= read -r line; do printf "%s\n" "$line"; done
    [ "$1" != -c ] || [ -z "$fail_check" ]
}
opt_TYPE=scope
. files/etc/init.d/tewa-acl
'''


def run(script):
    return subprocess.run(["bash", "-s"], cwd=ROOT, input=BOOT + script + "\n",
                          text=True, capture_output=True)


def selected(batch, src, dst, protocol, port):
    """Interpret the selector predicates and both of its terminal verdicts."""
    family = "ipv6" if ":" in src else "ipv4"
    ip_kind = "ip6" if family == "ipv6" else "ip"
    sets = {}
    for line in batch.splitlines():
        if line.startswith("add element "):
            sets[line.split()[4]] = line.split("{ ")[1].split(" }")[0].split(", ")
        if not line.startswith("add rule "):
            continue
        expr, action = line.split("acl_entry ", 1)[1].rsplit("counter ", 1)
        if action not in ("return", "goto split_policy"):
            raise AssertionError(line)
        expr = expr.strip()
        source = re.fullmatch(r"(ip6?) saddr ([0-9A-Fa-f:./]+) (.+)", expr)
        if source:
            kind, cidr, expr = source.groups()
            if kind != ip_kind or ipaddress.ip_address(src) not in ipaddress.ip_network(cidr, strict=False):
                continue
        if not expr:
            matches = True
        elif expr == "meta l4proto != { tcp, udp }":
            matches = protocol not in ("tcp", "udp")
        elif expr == "meta l4proto { tcp, udp } th dport 53":
            matches = port == 53
        elif expr.startswith("meta "):
            matches = expr in ("meta nfproto " + family, "meta l4proto " + protocol)
        else:
            kind, key, op, ref = expr.split(maxsplit=3)
            if ref.startswith("{") and ref.endswith("}"):
                values = ref[1:-1].strip().split(", ")
            else:
                values = sets[ref[1:]]
            if key == "dport":
                if kind != protocol:
                    continue
                bounds = [v.split("-") for v in values]
                hit = any(int(pair[0]) <= port <= int(pair[-1]) for pair in bounds)
            else:
                if kind != ip_kind:
                    continue
                addr = ipaddress.ip_address({"saddr": src, "daddr": dst}[key])
                hit = any(addr in ipaddress.ip_network(v, strict=False) for v in values)
            matches = {"==": hit, "!=": not hit}[op]
        if matches:
            return action == "goto split_policy"
    raise AssertionError("missing handoff to split_policy")


class Selector(unittest.TestCase):
    def test_all_combinations(self):
        modes = ["all", "whitelist", "blacklist"]
        ports = modes + ["bypass"]
        matrix = list(itertools.product(modes, modes, ports, ports))
        commands = ["opt_src='192.168.10.0/24 fd12::/64'",
                    "opt_dst='203.0.113.8 2001:db8::8'",
                    "opt_tcp='443 8000-8100'", "opt_udp='53 4000-4010'"]
        for s, d, t, u in matrix:
            commands.append(f"opt_src_mode={s}; opt_dst_mode={d}; opt_tcp_mode={t}; opt_udp_mode={u}")
            commands.append("print || exit 1; echo END")
        result = run("\n".join(commands))
        self.assertEqual(result.returncode, 0, result.stderr)
        batches = result.stdout.split("END\n")[:-1]
        self.assertEqual(len(batches), len(matrix))
        def permits(mode, hit):
            return {"all": True, "bypass": False, "whitelist": hit, "blacklist": not hit}[mode]
        for (s, d, t, u), batch in zip(matrix, batches):
            self.assertNotIn("flush table", batch)
            self.assertNotIn("flush chain inet tewa_split split_policy", batch)
            self.assertEqual(batch.count("goto split_policy"), 1)
            for v6, sm, dm, proto, port in itertools.product(
                    (False, True), (False, True), (False, True), ("tcp", "udp"),
                    (1, 53, 80, 443, 4000, 4010, 7999, 8000, 8050, 8100, 8101, 65535)):
                src = ("fd12::a" if sm else "fd13::a") if v6 else ("192.168.10.7" if sm else "192.168.20.7")
                dst = ("2001:db8::" if v6 else "203.0.113.") + ("8" if dm else "9")
                pm = permits(t, port == 443 or 8000 <= port <= 8100) if proto == "tcp" else permits(u, 4000 <= port <= 4010)
                expected = port != 53 and permits(s, sm) and permits(d, dm) and pm
                self.assertEqual(selected(batch, src, dst, proto, port), expected,
                                 (s, d, t, u, src, dst, proto, port))

    def test_protocol_overrides(self):
        modes = ("all", "inherit", "bypass", "whitelist", "blacklist")
        cases = list(itertools.product(modes, repeat=2))
        commands = ["profiles=box", "opt_box_src='192.168.10.10 fd12::10'",
                    "opt_tcp_mode=blacklist; opt_tcp=8080; opt_udp_mode=whitelist; opt_udp=123",
                    "opt_box_tcp='443 7999-8001'; opt_box_udp='1-2 65535'"]
        for tcp, udp in cases:
            commands.append(f"opt_box_tcp_mode={tcp}; opt_box_udp_mode={udp}; print || exit 1; echo END")
        result = run("\n".join(commands))
        self.assertEqual(result.returncode, 0, result.stderr)
        batches = result.stdout.split("END\n")[:-1]
        self.assertEqual(len(batches), len(cases))
        for (tcp, udp), batch in zip(cases, batches):
            for ipv6, match, proto, port in itertools.product(
                    (False, True), (False, True), ("tcp", "udp"),
                    (1, 2, 3, 53, 123, 443, 7998, 7999, 8000, 8001, 8002, 8080, 65535)):
                src = ("fd12::" if ipv6 else "192.168.10.") + ("10" if match else "11")
                dst = "2001:db8::a" if ipv6 else "203.0.113.8"
                mode = (tcp if proto == "tcp" else udp) if match else "inherit"
                default = port != 8080 if proto == "tcp" else port == 123
                hit = port in ((443, 7999, 8000, 8001) if proto == "tcp" else (1, 2, 65535))
                expected = {"all": True, "inherit": default, "bypass": False,
                            "whitelist": hit, "blacklist": not hit}[mode]
                self.assertEqual(selected(batch, src, dst, proto, port), expected and port != 53,
                                 (tcp, udp, src, proto, port))

    def test_nested_networks_and_host(self):
        result = run("""
profiles='home narrow pc disabled'
opt_home_src='192.168.10.0/24 fd12::/48'
opt_home_tcp_mode=bypass; opt_home_udp_mode=whitelist; opt_home_udp=123
opt_narrow_src='192.168.10.0/26 fd12::/64'
opt_narrow_tcp_mode=whitelist; opt_narrow_tcp=443
opt_pc_src='192.168.10.10 fd12::10'
opt_pc_udp_mode=blacklist; opt_pc_udp=123
opt_disabled_enabled=0; opt_disabled_src='192.168.10.20 fd12::20'
opt_disabled_tcp_mode=all; opt_disabled_udp_mode=bypass
print
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        cases = [("192.168.10.10", "fd12::10", (False, True, False, True)),
                 ("192.168.10.20", "fd12::20", (False, True, True, False)),
                 ("192.168.10.75", "fd12:0:0:1::5", (False, False, True, False)),
                 ("192.168.11.10", "fd13::10", (True, True, True, True))]
        for ipv4, ipv6, expected in cases:
            for src, dst in [(ipv4, "203.0.113.8"), (ipv6, "2001:db8::1")]:
                checks = [("tcp", 22), ("tcp", 443), ("udp", 123), ("udp", 443)]
                actual = tuple(selected(result.stdout, src, dst, p, port) for p, port in checks)
                self.assertEqual(expected, actual, src)

    def test_ties_and_removal(self):
        result = run("""
opt_tcp_mode=bypass
opt_first_src='192.168.10.0/24 192.168.10.10'; opt_first_tcp_mode=all
opt_second_src='192.168.10.10/32'; opt_second_tcp_mode=bypass
opt_narrow_src='192.168.10.0/28'; opt_narrow_tcp_mode=bypass
for profiles in 'first second narrow' 'second first narrow' ''; do
    print || exit 1; echo END
done
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        first, second, cleared, _ = result.stdout.split("END\n")
        for batch, expect in ((first, True), (second, False), (cleared, False)):
            self.assertEqual(selected(batch, "192.168.10.10", "203.0.113.9", "tcp", 80), expect)
            self.assertFalse(selected(batch, "192.168.10.11", "203.0.113.9", "tcp", 80))
        self.assertNotIn("192.168.10.", cleared)
        self.assertIn("flush chain inet tewa_split acl_entry", cleared)
        self.assertNotIn("flush chain inet tewa_split split_policy", cleared)

    def test_profiles_cannot_override_ip_or_dns_bypass(self):
        result = run("""
opt_src_mode=blacklist; opt_src=192.168.10.10
opt_dst_mode=whitelist; opt_dst=203.0.113.8
profiles=office; opt_office_src=192.168.10.0/24
opt_office_tcp_mode=all; opt_office_udp_mode=all
print
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        for proto in ("tcp", "udp"):
            self.assertFalse(selected(result.stdout, "192.168.10.10", "203.0.113.8", proto, 443))
            self.assertFalse(selected(result.stdout, "192.168.10.11", "203.0.113.9", proto, 443))
            self.assertFalse(selected(result.stdout, "192.168.10.11", "203.0.113.8", proto, 53))
            self.assertTrue(selected(result.stdout, "192.168.10.11", "203.0.113.8", proto, 443))
        self.assertFalse(selected(result.stdout, "192.168.10.11", "203.0.113.8", "icmp", 0))

    def test_bad_profile_blocks_whole_batch(self):
        base = "profiles='bad good'; opt_bad_src=192.168.10.1; opt_good_src=192.168.10.2; opt_good_udp_mode=all; "
        for broken in ("opt_bad_src=", "opt_bad_src='fd12::/129'", "opt_bad_src=192.168.10.0/33",
                       "opt_bad_src='192.168.10.1;flush'", "opt_bad_tcp_mode=whitelist",
                       "opt_bad_udp_mode=blacklist; opt_bad_udp=6000-2", "opt_bad_tcp_mode=typo"):
            res = run(base + broken + "; reload_service")
            self.assertNotEqual(res.returncode, 0, broken)
            self.assertEqual(res.stdout, "", broken)
        self.assertEqual(run(base + "opt_bad_src=; opt_bad_enabled=0; print").returncode, 0)

    def test_only_one_family(self):
        for addr, other in [("192.168.10.20", "ipv6"), ("fd55::1", "ipv4")]:
            batch = run(f"opt_src={addr}; opt_src_mode=whitelist; print").stdout
            self.assertIn(f"meta nfproto {other} counter return", batch)
            self.assertNotIn("hook ", batch)
            self.assertNotIn(" drop", batch)

    def test_reject_bad_input_before_output(self):
        bad = [("tcp", "0"), ("udp", "65536"), ("tcp", "80-1"), ("tcp", "080"),
               ("tcp", "80-81-82"), ("udp", ""), ("dst", "   "),
               ("src", "192.0.2.3;flush"), ("src", "*"), ("dst", "@set")]
        for key, val in bad:
            res = run(f"opt_{key}_mode=whitelist; opt_{key}={shlex.quote(val)}; start_service")
            self.assertNotEqual(res.returncode, 0, val)
            self.assertEqual(res.stdout, "")
        self.assertNotEqual(run("opt_src_mode=unknown; print").returncode, 0)

    def test_transaction(self):
        cfg = (ROOT / "files/etc/config/tewa_acl").read_text()
        defaults = dict(re.findall(r"option (\w+) '(\w+)'", cfg))
        self.assertEqual(defaults, {k + "_mode": "all" for k in ("src", "dst", "tcp", "udp")})
        batch = run("print").stdout
        self.assertIn("goto split_policy", batch)
        self.assertNotIn("add element", batch)
        self.assertEqual(run("reload_service").stdout, "nft -c -f -\n" + batch + "nft -f -\n" + batch)
        failed = run("fail_check=1; reload_service")
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(failed.stdout, "nft -c -f -\n" + batch)

    def test_luci_access(self):
        menu, = (ROOT / "files/usr/share/luci/menu.d").glob("*.json")
        acl, = (ROOT / "files/usr/share/rpcd/acl.d").glob("*.json")
        permissions = json.loads(acl.read_text(encoding="utf-8"))
        menu = json.loads(menu.read_text(encoding="utf-8"))
        root = "admin/services/tewa-acl"
        name, = menu[root]["depends"]["acl"]
        self.assertEqual(menu[root]["action"]["type"], "firstchild")
        for right, methods in (("read", ["status", "nodes"]), ("write", ["run", "save", "switch"])):
            sources = ["status"] if right == "read" else ["add", "rename", "remove", "activate", "refresh"]
            self.assertEqual(permissions[name][right], {"uci": ["tewa_acl", "tewa_center"],
                                                        "ubus": {"tewa.center": methods, "tewa.sources": sources}})
        for page in ("overview", "settings", "access"):
            path = menu[root + "/" + page]["action"]["path"]
            self.assertTrue((ROOT / "files/www/luci-static/resources/view" / (path + ".js")).is_file())
        page = menu[root + "/access"]
        view = ROOT / "files/www/luci-static/resources/view" / (page["action"]["path"] + ".js")
        js = view.read_text(encoding="utf-8")
        self.assertIn("form.Map('tewa_acl'", js)
        self.assertEqual(re.findall(r"addFilter\('(\w+)'", js), ["src", "dst", "tcp", "udp"])
        self.assertIn("form.GridSection, 'profile'", js)
        self.assertIn("profiles.option(form.DynamicList, 'src'", js)
        self.assertIn("select.value('inherit'", js)


if __name__ == "__main__":
    unittest.main()
