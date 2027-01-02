#!/usr/bin/env python3
"""Offline tests for standalone core packaging and restricted installer.

Run: python -B test_cores.py -v
No network access, no device access, no recursive deletion (whitelist unlink + rmdir only).
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import posixpath
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
import io
import gzip

HERE = Path(__file__).resolve().parent
BUILD_PY = HERE / "build.py"
INSTALL_SH = HERE / "install.sh"
LOCK_JSON = HERE / "lock.json"


def load_build_module():
    spec = importlib.util.spec_from_file_location("tewa_cores_build", str(BUILD_PY))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BUILD = load_build_module()
ALL_BUNDLE = list(BUILD.ALL_BUNDLE_FILES)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def pstr(p):
    return str(p).replace(os.sep, "/")


def make_elf(size=131072, seed=1, machine=183):
    data = bytearray(((i * 37 + seed * 13) % 251) + 1 for i in range(size))
    data[0:4] = b"\x7fELF"
    data[4] = 2
    data[5] = 1
    data[6] = 1
    struct.pack_into("<HHIQQQIHHHHHH", data, 16, 2, machine, 1, 0x10000, 64, 0, 0, 64, 56, 0, 64, 0, 0)
    return bytes(data)


def make_gz(payload):
    return gzip.compress(payload, compresslevel=9, mtime=0)


def make_zip(member, payload, extra_entries=None, symlink_member=False, traversal=False):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if traversal:
            zi = zipfile.ZipInfo("../escape-marker", (1980, 1, 1, 0, 0, 0))
            zi.external_attr = 0o100644 << 16
            zf.writestr(zi, b"evil")
        zi = zipfile.ZipInfo(member, (1980, 1, 1, 0, 0, 0))
        if symlink_member:
            zi.external_attr = (0o120777) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, b"/etc/passwd")
        else:
            zi.external_attr = (0o100755) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, payload)
        for name, content in (extra_entries or []):
            ez = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            ez.external_attr = 0o100644 << 16
            zf.writestr(ez, content)
    return buf.getvalue()


def make_targz(payload, symlink_target=False, traversal=False, duplicate=False, license_bytes=None):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.USTAR_FORMAT) as tf:
        if traversal:
            bad = tarfile.TarInfo("../escape-marker")
            bad.size = 4
            tf.addfile(bad, io.BytesIO(b"evil"))
        d = tarfile.TarInfo("./AdGuardHome")
        d.type = tarfile.DIRTYPE
        d.mode = 0o755
        tf.addfile(d)
        m = tarfile.TarInfo("./AdGuardHome/AdGuardHome")
        if symlink_target:
            m.type = tarfile.SYMTYPE
            m.linkname = "/etc/passwd"
            tf.addfile(m)
        else:
            m.mode = 0o755
            m.size = len(payload)
            tf.addfile(m, io.BytesIO(payload))
        if duplicate:
            m2 = tarfile.TarInfo("AdGuardHome/AdGuardHome")
            m2.size = len(payload)
            tf.addfile(m2, io.BytesIO(payload))
        if license_bytes is not None:
            lm = tarfile.TarInfo("./AdGuardHome/LICENSE.txt")
            lm.size = len(license_bytes)
            tf.addfile(lm, io.BytesIO(license_bytes))
    return buf.getvalue()


class WhitelistTree:
    """Tracks allowed relative files; cleanup unlinks only whitelisted names then rmdir."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="tewa-cores-test-"))
        self.allowed = set()

    def allow(self, rel):
        self.allowed.add(rel.replace("\\", "/"))

    def allow_bundle(self, rel_dir):
        for name in ALL_BUNDLE:
            self.allow(posixpath.join(rel_dir, name))

    def allow_stage(self, stage_rel):
        base_rel = stage_rel.rstrip("/") + "/usr/libexec/tewa-cores/"
        for name in ("mihomo", "mosdns", "AdGuardHome"):
            for suffix in ("", ".tag", ".old", ".old.sha256", ".old.tag"):
                self.allow(base_rel + name + suffix)

    def write(self, rel, data):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            data = data.encode("utf-8")
        p.write_bytes(data)
        self.allow(rel)
        return p

    def write_exec(self, rel, text):
        p = self.write(rel, text)
        os.chmod(str(p), 0o755)
        return p

    def close(self):
        for cur, dirs, files in os.walk(str(self.root), topdown=False, followlinks=False):
            for name in files:
                full = Path(cur) / name
                rel = full.relative_to(self.root).as_posix()
                if rel not in self.allowed:
                    raise AssertionError("拒绝删除白名单外残留文件: " + rel)
                os.unlink(str(full))
            for name in dirs:
                full = Path(cur) / name
                if full.is_symlink():
                    rel = full.relative_to(self.root).as_posix()
                    if rel not in self.allowed:
                        raise AssertionError("拒绝删除白名单外符号链接: " + rel)
                    os.unlink(str(full))
                else:
                    os.rmdir(str(full))
        os.rmdir(str(self.root))


class FixtureSuite:
    """Synthetic lock + official-shaped ARM64 archives in an isolated cache dir."""

    BASE_TAGS = {"mihomo": "v1.19.90", "mosdns": "v5.3.90", "adg": "v1.0.90"}

    def __init__(self, tree, rel_prefix, version_bump=0, seed_base=11):
        self.tree = tree
        self.rel_prefix = rel_prefix
        self.lock_dir = tree.root / rel_prefix / "lock"
        self.cache_dir = tree.root / rel_prefix / "cache"
        self.lock_path = self.lock_dir / "lock.json"
        self.assets = {}
        self.binaries = {}
        cores = {}
        for idx, cid in enumerate(("mihomo", "mosdns", "adg")):
            spec = BUILD.CORE_SPECS[cid]
            tag_base = self.BASE_TAGS[cid][1:].split(".")
            tag_base[-1] = str(int(tag_base[-1]) + version_bump)
            tag = "v" + ".".join(tag_base)
            commit = sha256(f"commit-{cid}-{tag}".encode("ascii"))[:40]
            binary_name = spec["binary"]
            lic_bytes = (f"Official fixture GPL license text for {cid}\n" * 40).encode("utf-8")
            tree.write(posixpath.join(rel_prefix, "lock", spec["license_bundle"]), lic_bytes)
            payload = make_elf(size=131072 + idx * 4096 + version_bump * 257, seed=seed_base + idx * 7 + version_bump * 31)
            self.binaries[cid] = payload
            member = spec["member"]
            if cid == "mihomo":
                asset_bytes = make_gz(payload)
            elif cid == "mosdns":
                asset_bytes = make_zip("mosdns", payload, [("README.md", b"fixture"), ("LICENSE", lic_bytes)])
            else:
                asset_bytes = make_targz(payload, license_bytes=lic_bytes)
            asset = spec["asset"].format(tag=tag)
            asset_url = f"https://github.com/{spec['repo']}/releases/download/{tag}/{asset}"
            self.assets[cid] = asset_bytes
            tree.write(posixpath.join(rel_prefix, "cache", asset), asset_bytes)
            cores[cid] = {
                "component": cid,
                "binary": binary_name,
                "process": binary_name,
                "repo": spec["repo"],
                "tag": tag,
                "commit": commit,
                "asset": asset,
                "asset_url": asset_url,
                "asset_size": len(asset_bytes),
                "asset_sha256": sha256(asset_bytes),
                "archive_type": spec["archive_type"],
                "member": member,
                "binary_size": len(payload),
                "binary_sha256": sha256(payload),
                "version_arg": spec["version_arg"],
                "source_url": f"https://github.com/{spec['repo']}/tree/{commit}",
                "source_archive_url": f"https://github.com/{spec['repo']}/archive/{commit}.tar.gz",
                "license": {
                    "spdx": "GPL-3.0-only",
                    "repo_file": spec["license_repo_file"],
                    "vendored_file": spec["license_bundle"],
                    "bundle_path": spec["license_bundle"],
                    "source_url": f"https://raw.githubusercontent.com/{spec['repo']}/{commit}/{spec['license_repo_file']}",
                    "size": len(lic_bytes),
                    "sha256": sha256(lic_bytes),
                },
            }
            if cid in ("mosdns", "adg"):
                cores[cid]["license"]["archive_license_member"] = ("LICENSE" if cid == "mosdns" else "AdGuardHome/LICENSE.txt")
        self.lock = {
            "schema_version": 1,
            "platform": "linux-arm64",
            "elf": {"class": 64, "endian": "little", "machine": 183},
            "cores": cores,
        }
        self._write_lock()

    def _write_lock(self):
        rel = posixpath.join(self.rel_prefix, "lock", "lock.json")
        self.tree.write(rel, json.dumps(self.lock, ensure_ascii=False, indent=2, sort_keys=True) + "\n")

    def rebuild_lock_file(self, name="lock-variant.json", mutate=None):
        import copy
        lock = copy.deepcopy(self.lock)
        if mutate is not None:
            mutate(lock)
        rel = posixpath.join(self.rel_prefix, "lock", name)
        self.tree.write(rel, json.dumps(lock, ensure_ascii=False, indent=2) + "\n")
        return self.lock_path.parent / name


def run_cmd(args, env_extra=None, timeout=60, cwd=None):
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    if env_extra:
        env.update(env_extra)
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout, cwd=cwd)


def run_build(lock_path, out_dir, cache_dir, offline=True, archive=None, extra=None):
    cmd = [sys.executable, "-B", pstr(BUILD_PY), "--output", pstr(out_dir), "--lock", pstr(lock_path)]
    if cache_dir is not None:
        cmd += ["--cache", pstr(cache_dir)]
    if offline:
        cmd.append("--offline")
    if archive is True:
        cmd.append("--archive")
    elif isinstance(archive, (str, Path)):
        cmd += ["--archive", pstr(archive)]
    if extra:
        cmd += list(extra)
    return run_cmd(cmd)


def find_shell():
    for name in ("dash", "sh", "bash"):
        path = shutil.which(name)
        if path:
            return path
    raise RuntimeError("需要 sh/dash/bash 运行离线安装器测试")


def run_installer(args, shell=None, env_extra=None):
    sh = shell or find_shell()
    cmd = [sh, pstr(INSTALL_SH)] + [pstr(a) for a in args]
    return run_cmd(cmd, env_extra=env_extra, timeout=90)


def copy_bundle(src_dir, dst_dir, tree, dst_rel):
    dst_dir.mkdir(parents=True, exist_ok=True)
    (dst_dir / "licenses").mkdir(parents=True, exist_ok=True)
    tree.allow_bundle(dst_rel)
    for rel in ALL_BUNDLE:
        data = (Path(src_dir) / rel).read_bytes()
        (dst_dir / rel).write_bytes(data)



def refresh_bundle_manifests(bundle_dir, mihomo_bytes=None):
    # Recompute install.list, manifest.json, manifest.sha256 and SHA256SUMS consistently.
    il_path = bundle_dir / "install.list"
    il_lines = il_path.read_text(encoding="utf-8").splitlines()
    if mihomo_bytes is not None:
        new_il = []
        for line in il_lines:
            parts = line.split(" ")
            if parts[0] == "mihomo":
                parts[3] = str(len(mihomo_bytes))
                parts[4] = sha256(mihomo_bytes)
            new_il.append(" ".join(parts))
        il_path.write_bytes(("\n".join(new_il) + "\n").encode("utf-8"))
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        data = (bundle_dir / entry["path"]).read_bytes()
        entry["size"] = len(data)
        entry["sha256"] = sha256(data)
    mbytes = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    (bundle_dir / "manifest.json").write_bytes(mbytes)
    (bundle_dir / "manifest.sha256").write_bytes((sha256(mbytes) + "  manifest.json\n").encode("ascii"))
    sum_names = sorted(rel for rel in ALL_BUNDLE if rel not in ("manifest.sha256", "SHA256SUMS"))
    sums = "".join(sha256((bundle_dir / rel).read_bytes()) + "  " + rel + "\n" for rel in sum_names)
    (bundle_dir / "SHA256SUMS").write_bytes(sums.encode("ascii"))


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tree = WhitelistTree()

    def tearDown(self):
        self.tree.close()

    def make_bundle(self, rel_dir, suite):
        self.tree.allow_bundle(rel_dir)
        out = self.tree.root / rel_dir
        r = run_build(suite.lock_path, out, suite.cache_dir, offline=True)
        self.assertEqual(r.returncode, 0, "构建应成功: " + r.stderr)
        return out

    def installer(self, args, **kw):
        return run_installer(args, **kw)

    def test_01_real_lock_pins_official_versions_and_scripts_clean(self):
        lock = json.loads(LOCK_JSON.read_text(encoding="utf-8"))
        expected = {
            "mihomo": ("v1.19.36", "d3dadabf36a8bc9b957f3b023e2b41d47cc17cd0", "8ded8c0519e8c10cecdc0e41f1317e798c47947f7337c91a562600ab3ce60925", 63111294, "12cbf5bb870769a50ca876c75220569ccb415e2aac1c2a0c23c289a1a5c778f5", "mihomo"),
            "mosdns": ("v5.3.4", "b7323188bab1ea742538aeccb31b692bc4967d1b", "82d80a1a21606fca0bc6b65ac6f90d30cff6bb4a19a6ab6a246cf247dbb78bc0", 17891512, "5e651992dbec784df43e0e483428319b0f2892f5fadfd4e39a1462a5d62cb495", "mosdns"),
            "adg": ("v1.0.3", "7c3f460f922741e5482748d1cfa09d2bee9623f1", "87ccc0d235f4d6b1746ca173d4df9e6badda0a03ff91c499c4bf6d2df78cee45", 33685664, "4c1dc3218e64f3a7436d17d15645f6617198a03cd911ccb6bdcaf43765afa001", "AdGuardHome"),
        }
        for cid, vals in expected.items():
            with self.subTest(core=cid):
                c = lock["cores"][cid]
                actual = (c["tag"], c["commit"], c["asset_sha256"], c["binary_size"], c["binary_sha256"], c["binary"])
                self.assertEqual(actual, vals)
                self.assertNotIn("latest", c["asset_url"])
                self.assertTrue(c["asset_url"].startswith("https://github.com/"))
                self.assertIn(vals[1], c["source_archive_url"])
        BUILD.validate_lock(lock, LOCK_JSON.parent)
        for p in (BUILD_PY, INSTALL_SH):
            raw = p.read_bytes()
            self.assertNotIn(b"\r", raw, f"{p.name} 必须保持 LF")
            for bad in (b"shutil.rmtree(", b"rm -rf", b"TemporaryDirectory("):
                self.assertNotIn(bad, raw)
        sh_raw = INSTALL_SH.read_bytes()
        for net in (b"curl", b"wget", b"http://", b"https://", b"uci ", b"fw_setenv"):
            self.assertNotIn(net, sh_raw, f"安装器不应包含 {net!r}")
        self.assertIn(b'"$new_tmp" -v', sh_raw)
        self.assertNotIn(b"eval ", sh_raw)

    def test_02_offline_build_deterministic_outputs_and_archive(self):
        s = FixtureSuite(self.tree, "fx")
        out1 = self.tree.root / "out1"
        out2 = self.tree.root / "out2"
        arc1 = self.tree.root / "b1.tar.gz"
        arc2 = self.tree.root / "b2.tar.gz"
        self.tree.allow_bundle("out1")
        self.tree.allow_bundle("out2")
        for rel in ("b1.tar.gz", "b1.tar.gz.sha256", "b2.tar.gz", "b2.tar.gz.sha256"):
            self.tree.allow(rel)
        r1 = run_build(s.lock_path, out1, s.cache_dir, offline=True, archive=arc1)
        r2 = run_build(s.lock_path, out2, s.cache_dir, offline=True, archive=arc2)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(len(ALL_BUNDLE), 11)
        for rel in ALL_BUNDLE:
            self.assertEqual((out1 / rel).read_bytes(), (out2 / rel).read_bytes(), "产物不确定: " + rel)
        self.assertEqual(arc1.read_bytes(), arc2.read_bytes(), "归档字节不确定")
        a_digest = sha256(arc1.read_bytes())
        self.assertTrue((self.tree.root / "b1.tar.gz.sha256").read_text().startswith(a_digest))
        manifest_bytes = (out1 / "manifest.json").read_bytes()
        self.assertIn(sha256(manifest_bytes) + "  manifest.json\n", (out1 / "manifest.sha256").read_text())
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        self.assertEqual(manifest["lock_sha256"], sha256(s.lock_path.read_bytes()))
        for entry in manifest["files"]:
            data = (out1 / entry["path"]).read_bytes()
            self.assertEqual(entry["size"], len(data))
            self.assertEqual(entry["sha256"], sha256(data))
        self.assertEqual((out1 / "mihomo").read_bytes(), s.binaries["mihomo"])
        self.assertEqual((out1 / "mosdns").read_bytes(), s.binaries["mosdns"])
        self.assertEqual((out1 / "AdGuardHome").read_bytes(), s.binaries["adg"])
        if os.name != "nt":
            self.assertTrue(os.stat(out1 / "mihomo").st_mode & 0o111)
        with tarfile.open(str(arc1), "r:gz") as tf:
            members = tf.getmembers()
            self.assertEqual(len(members), 12)
            for m in members:
                self.assertTrue(m.name.startswith("tewa-cores-bundle/"))
                self.assertNotIn("..", m.name)
                self.assertFalse(m.name.startswith("/"))
                self.assertEqual((m.mtime, m.uid, m.gid), (0, 0, 0))
            f = tf.extractfile("tewa-cores-bundle/mosdns")
            self.assertIsNotNone(f)
            self.assertEqual(f.read(), s.binaries["mosdns"])
        self.assertFalse(list(self.tree.root.glob(".tewa-cores-staging-*")), "不应残留构建暂存目录")

    def test_release_asset_redirect_only(self):
        origin = BUILD.urllib.request.Request("https://github.com/org/name/releases/download/v1/a")
        host = "https://release-assets.githubusercontent.com"
        path = "/github-production-release-asset/123/1234-fabc"
        url = host + path + "?sig=example&se=one"
        follow = BUILD.StrictRedirectHandler().redirect_request
        self.assertEqual(follow(origin, None, 302, "", {}, url).full_url, url)
        for bad in (url.replace("https:", "http:"), url.replace(host, "https://github.com"),
                    url.replace(host, host + ":8080"), url.replace("https://", "https://user@"),
                    host + "/anything?sig=x&se=y", host + path + "?token=x", url + "#wrong"):
            with self.subTest(bad=bad), self.assertRaises(BUILD.BuildError):
                follow(origin, None, 302, "", {}, bad)

    def test_03_lock_rejects_latest_http_bad_tag_and_path_escape(self):
        s = FixtureSuite(self.tree, "fx")
        mutations = {
            "latest_url": lambda l: l["cores"]["mihomo"].update(asset_url="https://github.com/MetaCubeX/mihomo/releases/latest/download/mihomo-linux-arm64.gz"),
            "http_url": lambda l: l["cores"]["adg"].update(asset_url=l["cores"]["adg"]["asset_url"].replace("https://", "http://")),
            "query_url": lambda l: l["cores"]["adg"].update(asset_url=l["cores"]["adg"]["asset_url"] + "?token=x"),
            "floating_tag": lambda l: l["cores"]["mosdns"].update(tag="latest"),
            "pre_tag": lambda l: l["cores"]["mosdns"].update(tag="v5.3.4-beta1"),
            "lic_traversal": lambda l: l["cores"]["mihomo"]["license"].update(vendored_file="../mihomo.LICENSE"),
            "binary_escape": lambda l: l["cores"]["mihomo"].update(binary="../mihomo"),
            "short_commit": lambda l: l["cores"]["mihomo"].update(commit="abc123"),
        }
        for name, fn in mutations.items():
            with self.subTest(case=name):
                lp = s.rebuild_lock_file(name + ".json", fn)
                out = self.tree.root / ("reject-" + name)
                r = run_build(lp, out, s.cache_dir, offline=False)
                self.assertNotEqual(r.returncode, 0, name + " 不应通过")
                self.assertFalse(out.exists(), "校验失败前不应创建输出目录")

    def test_04_rejects_cache_tamper_inner_hash_multimember_and_wrong_arch(self):
        s = FixtureSuite(self.tree, "fx")
        for cid in ("mihomo", "mosdns", "adg"):
            asset_name = s.lock["cores"][cid]["asset"]
            blob = bytearray((s.cache_dir / asset_name).read_bytes())
            if cid == "mosdns":
                blob[-1] ^= 0xFF
            self.tree.write("badcache/" + asset_name, bytes(blob))
        out1 = self.tree.root / "bad-out1"
        r = run_build(s.lock_path, out1, self.tree.root / "badcache", offline=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("缓存资产", r.stderr)
        self.assertFalse(out1.exists())

        lp_sha = s.rebuild_lock_file("wrong-bin-sha.json", lambda l: l["cores"]["mihomo"].update(binary_sha256="0" * 64))
        out2 = self.tree.root / "bad-out2"
        r = run_build(lp_sha, out2, s.cache_dir, offline=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("二进制 SHA-256", r.stderr)

        s2 = FixtureSuite(self.tree, "fx-double")
        double_gz = make_gz(s2.binaries["mihomo"]) + make_gz(b"second-member")
        s2.tree.write("fx-double/cache/" + s2.lock["cores"]["mihomo"]["asset"], double_gz)
        def mut_gz(l):
            l["cores"]["mihomo"].update(asset_size=len(double_gz), asset_sha256=sha256(double_gz))
        lp_gz = s2.rebuild_lock_file("double-gz.json", mut_gz)
        out3 = self.tree.root / "bad-out3"
        r = run_build(lp_gz, out3, s2.cache_dir, offline=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("gzip", r.stderr)

        s3 = FixtureSuite(self.tree, "fx-arch")
        x86 = make_elf(size=131072, seed=5, machine=62)
        gz_x86 = make_gz(x86)
        s3.tree.write("fx-arch/cache/" + s3.lock["cores"]["mihomo"]["asset"], gz_x86)
        def mut_arch(l):
            l["cores"]["mihomo"].update(asset_size=len(gz_x86), asset_sha256=sha256(gz_x86), binary_size=len(x86), binary_sha256=sha256(x86))
        lp_arch = s3.rebuild_lock_file("x86.json", mut_arch)
        out4 = self.tree.root / "bad-out4"
        r = run_build(lp_arch, out4, s3.cache_dir, offline=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("AArch64", r.stderr)

    def test_05_rejects_unsafe_archive_members_and_license_mismatch(self):
        lic_m = (self.tree.root / "seed/lock/licenses/mosdns.LICENSE")
        seed = FixtureSuite(self.tree, "seed")
        lic_m = (self.tree.root / "seed/lock/licenses/mosdns.LICENSE").read_bytes()
        lic_a = (self.tree.root / "seed/lock/licenses/AdGuardHome.LICENSE").read_bytes()
        specs = [
            ("zip-traversal", "mosdns", make_zip("mosdns", seed.binaries["mosdns"], traversal=True, extra_entries=[("LICENSE", lic_m)])),
            ("zip-symlink", "mosdns", make_zip("mosdns", seed.binaries["mosdns"], symlink_member=True, extra_entries=[("LICENSE", lic_m)])),
            ("tar-traversal", "adg", make_targz(seed.binaries["adg"], traversal=True, license_bytes=lic_a)),
            ("tar-symlink", "adg", make_targz(seed.binaries["adg"], symlink_target=True, license_bytes=lic_a)),
            ("tar-duplicate", "adg", make_targz(seed.binaries["adg"], duplicate=True, license_bytes=lic_a)),
            ("license-mismatch", "mosdns", make_zip("mosdns", seed.binaries["mosdns"], [("LICENSE", b"tampered license\n")])),
        ]
        for name, cid, blob in specs:
            with self.subTest(case=name):
                prefix = "bad-" + name
                s_n = FixtureSuite(self.tree, prefix)
                s_n.tree.write(posixpath.join(prefix, "cache", s_n.lock["cores"][cid]["asset"]), blob)
                def mut(l, cid=cid, blob=blob):
                    l["cores"][cid].update(asset_size=len(blob), asset_sha256=sha256(blob))
                lp = s_n.rebuild_lock_file("variant.json", mut)
                out = self.tree.root / (prefix + "-out")
                r = run_build(lp, out, s_n.cache_dir, offline=True)
                self.assertNotEqual(r.returncode, 0, name + " 不应通过")
                self.assertFalse(out.exists())
                self.assertFalse((self.tree.root / "escape-marker").exists(), "禁止把归档内路径落盘")

    def test_06_archive_inside_output_rejected_before_build(self):
        s = FixtureSuite(self.tree, "fx")
        out = self.tree.root / "out"
        inside = out / "nested.tar.gz"
        r = run_build(s.lock_path, out, s.cache_dir, offline=True, archive=inside)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("内部", r.stderr)
        self.assertFalse(out.exists(), "归档路径参数非法时应在构建前失败")

    def test_07_installer_per_core_install_idempotency_and_rollback(self):
        s = FixtureSuite(self.tree, "fx")
        bundle = self.make_bundle("bundle-v1", s)
        stage = self.tree.root / "stageA"
        stage.mkdir(parents=True, exist_ok=True)
        self.tree.allow_stage("stageA")
        cores_rel = "stageA/usr/libexec/tewa-cores"
        old_elf = make_elf(size=120000, seed=777)
        self.tree.write(cores_rel + "/mihomo", old_elf)
        self.tree.write(cores_rel + "/mihomo.tag", "v0.0.1\n")
        cores_dir = self.tree.root / cores_rel

        shells = list({find_shell(), shutil.which("sh") or find_shell()})
        for sh in shells:
            r = self.installer(["--bundle", bundle, "--core", "mihomo", "--verify", "--stage", stage], shell=sh)
            self.assertEqual(r.returncode, 0, r.stderr)

        r = self.installer(["--bundle", bundle, "--core", "mihomo", "--install", "--stage", stage])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((cores_dir / "mihomo").read_bytes(), s.binaries["mihomo"])
        self.assertEqual((cores_dir / "mihomo.tag").read_text().strip(), s.lock["cores"]["mihomo"]["tag"])
        self.assertEqual((cores_dir / "mihomo.old").read_bytes(), old_elf)
        self.assertEqual((cores_dir / "mihomo.old.sha256").read_text().strip(), sha256(old_elf))
        self.assertEqual((cores_dir / "mihomo.old.tag").read_text().strip(), "v0.0.1")
        self.assertFalse((cores_dir / "mosdns").exists(), "显式单核安装不得触碰其他核心")
        self.assertFalse((cores_dir / "AdGuardHome").exists())
        self.assertFalse((stage / "var/run/tewa-center/.cores-install.lock").exists(), "安装完成后锁目录必须清理")

        old_stat = (cores_dir / "mihomo.old").stat()
        r2 = self.installer(["--bundle", bundle, "--core", "mihomo", "--install", "--stage", stage])
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertIn("跳过", r2.stdout)
        old_stat2 = (cores_dir / "mihomo.old").stat()
        self.assertEqual(old_stat.st_mtime_ns, old_stat2.st_mtime_ns, "幂等重装不得覆盖 .old 回退点")
        self.assertEqual((cores_dir / "mihomo.old").read_bytes(), old_elf)

        s_v2 = FixtureSuite(self.tree, "fx2", version_bump=1, seed_base=55)
        bundle2 = self.make_bundle("bundle-v2", s_v2)
        r3 = self.installer(["--bundle", bundle2, "--core", "mihomo", "--install", "--stage", stage])
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertEqual((cores_dir / "mihomo").read_bytes(), s_v2.binaries["mihomo"])
        self.assertEqual((cores_dir / "mihomo.old").read_bytes(), s.binaries["mihomo"])
        self.assertEqual((cores_dir / "mihomo.old.sha256").read_text().strip(), sha256(s.binaries["mihomo"]))

        rr = self.installer(["--bundle", bundle2, "--core", "mihomo", "--rollback", "--stage", stage])
        self.assertEqual(rr.returncode, 0, rr.stderr)
        self.assertEqual((cores_dir / "mihomo").read_bytes(), s.binaries["mihomo"])
        self.assertEqual((cores_dir / "mihomo.tag").read_text().strip(), s.lock["cores"]["mihomo"]["tag"])
        self.assertTrue((cores_dir / "mihomo.old").exists(), "非破坏回退保留 .old")
        rr2 = self.installer(["--bundle", bundle2, "--core", "mihomo", "--rollback", "--stage", stage])
        self.assertEqual(rr2.returncode, 0, rr2.stderr)
        self.assertEqual((cores_dir / "mihomo").read_bytes(), s.binaries["mihomo"], "重复回退必须幂等")

    def test_08_installer_install_all_and_repeated_core_flags(self):
        s = FixtureSuite(self.tree, "fx")
        bundle = self.make_bundle("bundle", s)
        stage1 = self.tree.root / "stage1"
        stage1.mkdir(parents=True, exist_ok=True)
        self.tree.allow_stage("stage1")
        r1 = self.installer(["--bundle", bundle, "--core", "adg", "--core", "adg", "--install", "--stage", stage1])
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(sorted(p.name for p in (stage1 / "usr/libexec/tewa-cores").iterdir()), ["AdGuardHome", "AdGuardHome.tag"])
        stage2 = self.tree.root / "stage2"
        stage2.mkdir(parents=True, exist_ok=True)
        self.tree.allow_stage("stage2")
        r2 = self.installer(["--bundle", bundle, "--core", "all", "--install", "--stage", stage2])
        self.assertEqual(r2.returncode, 0, r2.stderr)
        c2 = stage2 / "usr/libexec/tewa-cores"
        for cid, fname in (("mihomo", "mihomo"), ("mosdns", "mosdns"), ("adg", "AdGuardHome")):
            self.assertEqual((c2 / fname).read_bytes(), s.binaries[cid])
            self.assertEqual((c2 / (fname + ".tag")).read_text().strip(), s.lock["cores"][cid]["tag"])

    def test_09_installer_rejects_tamper_extra_files_and_nonelf_rehashed(self):
        s = FixtureSuite(self.tree, "fx")
        bundle = self.make_bundle("bundle", s)

        b_tamper = self.tree.root / "b-tamper"
        copy_bundle(bundle, b_tamper, self.tree, "b-tamper")
        raw = bytearray((b_tamper / "mihomo").read_bytes())
        raw[-1] ^= 1
        self.tree.write("b-tamper/mihomo", bytes(raw))
        vdir = self.tree.root / "vdir"
        vdir.mkdir(exist_ok=True)
        r1 = self.installer(["--bundle", b_tamper, "--core", "mihomo", "--verify", "--stage", vdir])
        self.assertNotEqual(r1.returncode, 0, "篡改字节必须被 SHA256SUMS 拦截")

        b_rehash = self.tree.root / "b-rehash"
        copy_bundle(bundle, b_rehash, self.tree, "b-rehash")
        self.tree.write("b-rehash/mihomo", bytes(raw))
        sums = []
        for rel in sorted(rel for rel in ALL_BUNDLE if rel not in ("manifest.sha256", "SHA256SUMS")):
            sums.append(sha256((b_rehash / rel).read_bytes()) + "  " + rel)
        self.tree.write("b-rehash/SHA256SUMS", "\n".join(sums) + "\n")
        r2 = self.installer(["--bundle", b_rehash, "--core", "mihomo", "--verify", "--stage", vdir])
        self.assertNotEqual(r2.returncode, 0, "仅改 SHA256SUMS 不足以绕过 install.list 哈希固定")
        self.assertIn("install.list", r2.stderr)

        b_nonelf = self.tree.root / "b-nonelf"
        copy_bundle(bundle, b_nonelf, self.tree, "b-nonelf")
        nonelf = b"#!/bin/sh\nnot an ELF binary\n" * 4000
        self.tree.write("b-nonelf/mihomo", nonelf)
        refresh_bundle_manifests(b_nonelf, mihomo_bytes=nonelf)
        r3 = self.installer(["--bundle", b_nonelf, "--core", "mihomo", "--verify", "--stage", vdir])
        self.assertNotEqual(r3.returncode, 0, "全部内部清单同步重算后仍必须拒绝非 ELF 二进制")
        self.assertIn("ELF", r3.stderr)

        b_extra = self.tree.root / "b-extra"
        copy_bundle(bundle, b_extra, self.tree, "b-extra")
        self.tree.write("b-extra/unexpected.txt", "extra")
        r4 = self.installer(["--bundle", b_extra, "--core", "mihomo", "--verify", "--stage", vdir])
        self.assertNotEqual(r4.returncode, 0, "bundle 含白名单外文件必须拒绝")

        stage = self.tree.root / "stage-roll"
        stage.mkdir(parents=True, exist_ok=True)
        self.tree.allow_stage("stage-roll")
        r_ok = self.installer(["--bundle", bundle, "--core", "mihomo", "--install", "--stage", stage])
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
        s2 = FixtureSuite(self.tree, "fx2", version_bump=1)
        bundle2 = self.make_bundle("bundle2", s2)
        r_second = self.installer(["--bundle", bundle2, "--core", "mihomo", "--install", "--stage", stage])
        self.assertEqual(r_second.returncode, 0, r_second.stderr)
        self.tree.allow("stage-roll/usr/libexec/tewa-cores/mihomo.old")
        (stage / "usr/libexec/tewa-cores/mihomo.old").write_bytes(b"tampered backup")
        cur_before = (stage / "usr/libexec/tewa-cores/mihomo").read_bytes()
        rb_bad = self.installer(["--bundle", bundle, "--core", "mihomo", "--rollback", "--stage", stage])
        self.assertNotEqual(rb_bad.returncode, 0, "篡改 .old 后回退必须失败")
        self.assertEqual((stage / "usr/libexec/tewa-cores/mihomo").read_bytes(), cur_before)

    def test_10_installer_low_space_and_foreign_lock_preserve_target(self):
        s = FixtureSuite(self.tree, "fx")
        bundle = self.make_bundle("bundle", s)
        stage = self.tree.root / "stage-low"
        stage.mkdir(parents=True, exist_ok=True)
        self.tree.allow_stage("stage-low")
        cores_rel = "stage-low/usr/libexec/tewa-cores"
        old_elf = make_elf(size=120000, seed=888)
        self.tree.write(cores_rel + "/mihomo", old_elf)
        self.tree.write(cores_rel + "/mihomo.tag", "v0.0.1\n")
        cores_dir = self.tree.root / cores_rel

        self.tree.write_exec("mock-low/df", "#!/bin/sh\nprintf \"Filesystem 1024-blocks Used Available Capacity Mounted on\\n\"\nprintf \"mockfs 100000 99500 500 99% /mock\\n\"\n")
        env_low = {"PATH": pstr(self.tree.root / "mock-low") + os.pathsep + os.environ["PATH"]}
        r_low = self.installer(["--bundle", bundle, "--core", "mihomo", "--install", "--stage", stage], env_extra=env_low)
        self.assertNotEqual(r_low.returncode, 0, "低可用空间必须拒绝安装")
        self.assertIn("空间不足", r_low.stderr)
        self.assertEqual((cores_dir / "mihomo").read_bytes(), old_elf)
        self.assertEqual((cores_dir / "mihomo.tag").read_text().strip(), "v0.0.1")
        self.assertEqual(sorted(p.name for p in cores_dir.iterdir()), ["mihomo", "mihomo.tag"], "低空间拒绝不得留下临时或备份文件")

        self.tree.write_exec("mock-high/df", "#!/bin/sh\nprintf \"Filesystem 1024-blocks Used Available Capacity Mounted on\\n\"\nprintf \"mockfs 99999999 100 99999999 1% /mock\\n\"\n")
        env_high = {"PATH": pstr(self.tree.root / "mock-high") + os.pathsep + os.environ["PATH"]}
        r_high = self.installer(["--bundle", bundle, "--core", "mihomo", "--install", "--stage", stage], env_extra=env_high)
        self.assertEqual(r_high.returncode, 0, "mock 充足空间下应能成功（对照组）: " + r_high.stderr)

        lock_dir = stage / "var/run/tewa-center/.cores-install.lock"
        owner_path = lock_dir / "owner"
        rel_lock = "stage-low/var/run/tewa-center/.cores-install.lock/owner"
        self.tree.write(rel_lock, "999999\n")
        r_locked = self.installer(["--bundle", bundle, "--core", "mihomo", "--install", "--stage", stage])
        self.assertNotEqual(r_locked.returncode, 0, "已有锁目录必须拒绝并发执行")
        self.assertTrue(owner_path.exists(), "安装器绝不可删除他人锁目录中的文件")
        self.assertEqual(owner_path.read_text().strip(), "999999")
        os.unlink(str(owner_path))
        os.rmdir(str(lock_dir))

    def test_11_installer_path_and_permission_guards(self):
        s = FixtureSuite(self.tree, "fx")
        bundle = self.make_bundle("bundle", s)
        r_stage_root = self.installer(["--bundle", bundle, "--core", "mihomo", "--install", "--stage", "/"])
        self.assertEqual(r_stage_root.returncode, 2)
        r_no_core = self.installer(["--bundle", bundle, "--verify"])
        self.assertEqual(r_no_core.returncode, 2)
        r_bad_core = self.installer(["--bundle", bundle, "--core", "../../bin/sh", "--verify"])
        self.assertEqual(r_bad_core.returncode, 2)
        r_two_actions = self.installer(["--bundle", bundle, "--core", "mihomo", "--verify", "--install"])
        self.assertEqual(r_two_actions.returncode, 2)

        b_clean = self.make_bundle("bundle-clean", s)
        nested_stage = b_clean / "nested"
        r_nested = self.installer(["--bundle", b_clean, "--core", "mihomo", "--verify", "--stage", b_clean])
        self.assertNotEqual(r_nested.returncode, 0, "stage 位于 bundle 内部必须拒绝")

        stage_y = self.tree.root / "stage-y"
        stage_y.mkdir(parents=True, exist_ok=True)
        self.tree.allow_stage("stage-y")
        b_in_stage = self.make_bundle("stage-y/bundle", s)
        r_overlap = self.installer(["--bundle", b_in_stage, "--core", "mihomo", "--install", "--stage", stage_y])
        self.assertNotEqual(r_overlap.returncode, 0, "bundle 位于 --stage 内部必须拒绝")

        perm_cases = [
            # label, bdir_rel, mock_suffix, perms, uid, use_stage, expected_error
            ("leaf-dir-group-writable", "perm-leaf", "/perm-leaf", "-rwxrwxr-x", "197609", True, "group/other 可写"),
            ("leaf-file-world-writable", "perm-leaf-file", "/perm-leaf-file/mihomo", "-rwxrwxrwx", "197609", True, "group/other 可写"),
            ("ancestor-group-writable", "badparent/bundle", "/badparent", "drwxrwxr-x", "197609", True, "父目录"),
            ("ancestor-world-writable-no-sticky", "badparent2/bundle", "/badparent2", "drwxrwxrwx", "197609", True, "父目录"),
            ("sticky-world-writable-ancestor-ok", "badparent3/bundle", "/badparent3", "drwxrwxrwt", "0", True, None),
            ("live-uid-nonroot-rejected", "liveuid/bundle", "", "drwxr-xr-x", "1000", False, "必须由 root 拥有"),
        ]
        for idx, (label, bdir_rel, mock_suffix, perms, uid, use_stage, expect) in enumerate(perm_cases):
            with self.subTest(case=label):
                bdir = self.tree.root / bdir_rel
                copy_bundle(bundle, bdir, self.tree, bdir_rel)
                real_ls = (shutil.which("ls") or "").replace(os.sep, "/")
                mock_script = f"""#!/bin/sh
REAL_LS="{real_ls}"
last=
for a in "$@"; do last=$a; done
case "$1" in
  -ldn)
    case "$last" in
      *"$MOCK_LS_SUFFIX") printf "%s 1 %s 1000 1 Jan 1 00:00 %s\\n" "$MOCK_PERMS" "$MOCK_UID" "$last"; exit 0 ;;
    esac ;;
esac
exec "$REAL_LS" "$@"
"""
                mrel = f"mock-ls-{idx}/ls"
                self.tree.write_exec(mrel, mock_script)
                st_dir = self.tree.root / f"st-perm-{idx}"
                st_dir.mkdir(exist_ok=True)
                extra_args = ["--stage", str(st_dir)] if use_stage else []
                env = {
                    "PATH": pstr(self.tree.root / f"mock-ls-{idx}") + os.pathsep + os.environ["PATH"],
                    "MOCK_LS_SUFFIX": mock_suffix,
                    "MOCK_PERMS": perms,
                    "MOCK_UID": uid,
                }
                rr = self.installer(["--bundle", bdir, "--core", "mihomo", "--verify"] + extra_args, env_extra=env)
                if expect is None:
                    self.assertEqual(rr.returncode, 0, "sticky /tmp 风格父目录应允许: " + rr.stderr)
                else:
                    self.assertNotEqual(rr.returncode, 0, label + " 应拒绝")
                    self.assertIn(expect, rr.stderr)

        r_live_install = self.installer(["--bundle", bundle, "--core", "mihomo", "--install"])
        self.assertNotEqual(r_live_install.returncode, 0, "非 OpenWrt/非 root 主机上无 --stage 的实机安装必须拒绝")


    def test_13_symlink_rejection_logic_deterministic_simulation(self):
        s = FixtureSuite(self.tree, "fx")
        bundle = self.make_bundle("bundle", s)
        stage = self.tree.root / "stage-sim"
        stage.mkdir(exist_ok=True)
        self.tree.allow_stage("stage-sim")
        bash_bin = shutil.which('bash')
        if not bash_bin:
            self.skipTest('需要 bash 覆盖内建 [ 做无权限符号链接模拟')
        script = 'function [ { if [[ "$1" == "-L" && "$2" == "$TEWA_FAKE_LINK" ]]; then return 0; fi; if [[ "$1" == "!" && "$2" == "-L" && "$3" == "$TEWA_FAKE_LINK" ]]; then return 1; fi; command [ "$@"; }; . "$INSTALLER_ARG"'
        cmd = [bash_bin, "-c", script, "tewa-sim", "--bundle", bundle.name, "--core", "mihomo", "--install", "--stage", pstr(stage)]
        env = {"TEWA_FAKE_LINK": bundle.name, "INSTALLER_ARG": pstr(INSTALL_SH)}
        rr = run_cmd(cmd, env_extra=env, cwd=str(self.tree.root))
        self.assertNotEqual(rr.returncode, 0, "模拟符号链接组件必须被拒绝")
        self.assertIn("符号链接", rr.stderr)
        self.assertFalse((stage / "usr/libexec/tewa-cores/mihomo").exists(), "符号链接拒绝后不得写入目标核心")

    def test_12_symlink_bundle_or_parent_rejected_when_supported(self):
        s = FixtureSuite(self.tree, "fx")
        bundle = self.make_bundle("bundle", s)
        real_link = self.tree.root / "bundle-link"
        try:
            os.symlink(str(bundle), str(real_link), target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"当前 Windows 环境禁止创建符号链接（errno={getattr(exc, "errno", None)}）；该分支由 Linux 运行覆盖")
        self.tree.allow("bundle-link")
        st12 = self.tree.root / "st12"
        st12.mkdir(exist_ok=True)
        r = self.installer(["--bundle", real_link, "--core", "mihomo", "--verify", "--stage", st12])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("符号链接", r.stderr)

    def test_14_live_shared_center_flock_contract(self):
        raw = INSTALL_SH.read_bytes()
        self.assertNotIn(b"\r", raw)
        text = raw.decode("utf-8")
        self.assertNotIn('assert_no_symlink_chain "$RUN', text, "不得对 $RUN 祖先做符号链接检查（OpenWrt /var -> /tmp）")
        self.assertNotIn('rm -f "$RUN/lock"', text, "安装器绝不删除中心共享锁文件")
        start = text.index("guard_live_environment() {")
        end = text.index("guard_not_attached_or_running() {")
        self.assertIn("flock", text[start:end], "实机环境前提工具必须包含 flock")
        a_start = text.index("acquire_center_lock() {")
        a_end = text.index("verify_bundle_common() {", a_start)
        center_fn = text[a_start:a_end]
        for needle in ('[ -z "$STAGE_ROOT" ] || return 0', "command -v flock", '[ ! -L "$RUN/lock" ]',
                       '[ -f "$RUN/lock" ]', 'exec 9>"$RUN/lock"', "flock -n 9"):
            self.assertIn(needle, center_fn)
        self.assertIn("acquire_lock\nacquire_center_lock\nguard_not_attached_or_running", text)
        pos_acquire = text.index("\nacquire_lock\nacquire_center_lock\n")
        pos_commit = text.index("\nfor comp in $to_apply; do\n    core_fields \"$comp\"\n    cur_sha=")
        self.assertLess(pos_acquire, pos_commit, "共享 flock 必须在暂存/提交前获取")

        s = FixtureSuite(self.tree, "fx14")
        bundle = self.make_bundle("bundle14", s)
        lock_start = text.index("acquire_lock() {")
        lock_end = text.index("verify_bundle_common() {", lock_start)
        funcs_rel = "h14/funcs.sh"
        self.tree.write(funcs_rel, text[lock_start:lock_end])

        run_rel = "h14/run"
        self.tree.allow(run_rel + "/lock")
        self.tree.allow(run_rel + "/.cores-install.lock/owner")
        run_dir = self.tree.root / run_rel
        run_dir.mkdir(parents=True, exist_ok=True)
        empty_bin = self.tree.root / "h14/empty-bin"
        empty_bin.mkdir(parents=True, exist_ok=True)

        mock_busy = self.tree.write_exec("h14/mock-busy/flock", '#!/bin/sh\nprintf "%s\\n" "$*" >> "' + pstr(self.tree.root / "h14/flock-busy.log") + '"\nexit 1\n')
        mock_ok = self.tree.write_exec("h14/mock-ok/flock", '#!/bin/sh\n: >&9 || exit 9\nprintf "%s\\n" "$*" >> "' + pstr(self.tree.root / "h14/flock-ok.log") + '"\nexit 0\n')
        mock_called = self.tree.root / "h14/flock-stage-called"
        mock_stage = self.tree.write_exec("h14/mock-stage/flock", '#!/bin/sh\ntouch "' + pstr(mock_called) + '"\nexit 99\n')
        os.chmod(str(empty_bin), 0o755)

        base_args = ["--bundle", bundle, "--core", "mihomo", "--install", "--stage"]
        # Full --stage install with a trap flock in PATH must never invoke flock.
        stage_ok = self.tree.root / "stage14"
        stage_ok.mkdir(parents=True, exist_ok=True)
        self.tree.allow_stage("stage14")
        r_stage = self.installer(base_args + [pstr(stage_ok)], env_extra={"PATH": pstr(self.tree.root / "h14/mock-stage") + os.pathsep + os.environ.get("PATH", "")})
        self.assertEqual(r_stage.returncode, 0, r_stage.stderr)
        self.assertFalse(mock_called.exists(), "--stage 完整安装不得调用 flock")

        runner = (
            'set -eu\n'
            'die() { printf "安装器错误: %s\\n" "$1" >&2; exit 1; }\n'
            'LOCK_DIR=\n'
            'STAGE_ROOT=$1\n'
            'RUN=$2\n'
            '. "$FUNCS"\n'
            'case "$3" in\n'
            '  stage)\n'
            '    acquire_center_lock\n'
            '    printf "stage-ok\\n"\n'
            '    ;;\n'
            '  full_ok)\n'
            '    acquire_lock\n'
            '    acquire_center_lock\n'
            '    : >&9\n'
            '    printf "live-ok\\n"\n'
            '    ;;\n'
            '  center_only)\n'
            '    acquire_center_lock\n'
            '    printf "unexpected-ok\\n"\n'
            '    ;;\n'
            'esac\n'
        )
        shell = find_shell()
        run_path = run_dir

        # 1) --stage skips flock completely even with PATH lacking flock.
        rr = run_cmd([shell, "-c", runner, "t", "/fake-stage", pstr(run_path), "stage"],
                     env_extra={"FUNCS": pstr(self.tree.root / funcs_rel), "PATH": pstr(empty_bin)})
        self.assertEqual(rr.returncode, 0, rr.stderr)
        self.assertIn("stage-ok", rr.stdout)
        self.assertFalse((run_path / "lock").exists())

        # 2) Live mode rejects missing flock before creating $RUN/lock.
        rr = run_cmd([shell, "-c", runner, "t", "", pstr(run_path), "center_only"],
                     env_extra={"FUNCS": pstr(self.tree.root / funcs_rel), "PATH": pstr(empty_bin)})
        self.assertNotEqual(rr.returncode, 0)
        self.assertIn("flock", rr.stderr)
        self.assertFalse((run_path / "lock").exists())

        # 3) Live mode rejects contention from center/guard holding flock 9 (nonblocking -n 9).
        busy_bin = self.tree.root / "h14/mock-busy"
        rr = run_cmd([shell, "-c", runner, "t", "", pstr(run_path), "center_only"],
                     env_extra={"FUNCS": pstr(self.tree.root / funcs_rel),
                                "PATH": pstr(busy_bin) + os.pathsep + os.environ.get("PATH", "")})
        self.assertNotEqual(rr.returncode, 0, "flock 忙时必须拒绝并发安装")
        self.assertIn("共享锁", rr.stderr)
        self.assertEqual((self.tree.root / "h14/flock-busy.log").read_text().split(), ["-n", "9"])
        self.tree.allow("h14/flock-busy.log")
        self.assertTrue((run_path / "lock").is_file(), "exec 9> 创建的常规锁文件保留，即使 flock 忙")
        os.unlink(str(run_path / "lock"))

        # 4) Live mode rejects non-regular $RUN/lock (directory) without touching it.
        (run_path / "lock").mkdir()
        rr = run_cmd([shell, "-c", runner, "t", "", pstr(run_path), "center_only"],
                     env_extra={"FUNCS": pstr(self.tree.root / funcs_rel),
                                "PATH": pstr(self.tree.root / "h14/mock-ok") + os.pathsep + os.environ.get("PATH", "")})
        self.assertNotEqual(rr.returncode, 0)
        self.assertIn("普通文件", rr.stderr)
        self.assertTrue((run_path / "lock").is_dir())
        (run_path / "lock").rmdir()

        # 5) Live mode rejects symlink $RUN/lock deterministically (bash [ override, no real link needed).
        bash_bin = shutil.which("bash")
        self.assertIsNotNone(bash_bin)
        b_wrap = (
            'function [ { if [[ "$1" == "!" && "$2" == "-L" && "$3" == "$FAKE_LOCK" ]]; then return 1; fi; command [ "$@"; }\n'
            + runner
        )
        rr = run_cmd([bash_bin, "-c", b_wrap, "t", "", pstr(run_path), "center_only"],
                     env_extra={"FUNCS": pstr(self.tree.root / funcs_rel), "FAKE_LOCK": pstr(run_path / "lock"),
                                "PATH": pstr(self.tree.root / "h14/mock-ok") + os.pathsep + os.environ.get("PATH", "")})
        self.assertNotEqual(rr.returncode, 0, "符号链接 $RUN/lock 必须拒绝")
        self.assertIn("符号链接", rr.stderr)
        self.assertFalse((run_path / "lock").exists(), "拒绝符号链接时不得跟随创建目标文件")

        # 6) Live mode happy path: acquires both CLI mkdir lock and shared flock on FD 9, holds FD 9 open.
        rr = run_cmd([shell, "-c", runner, "t", "", pstr(run_path), "full_ok"],
                     env_extra={"FUNCS": pstr(self.tree.root / funcs_rel),
                                "PATH": pstr(self.tree.root / "h14/mock-ok") + os.pathsep + os.environ.get("PATH", "")})
        self.assertEqual(rr.returncode, 0, rr.stderr)
        self.assertIn("live-ok", rr.stdout)
        self.assertTrue((run_path / "lock").is_file(), "共享锁文件应保留且不删除")
        owner_txt = (run_path / ".cores-install.lock" / "owner").read_text().strip()
        self.assertTrue(owner_txt.isdigit() and int(owner_txt) > 0, "CLI mkdir 锁仍需写 owner PID")
        self.assertEqual((self.tree.root / "h14/flock-ok.log").read_text().split(), ["-n", "9"])
        self.tree.allow("h14/flock-ok.log")
        self.tree.allow(run_rel + "/lock")
        self.tree.allow(run_rel + "/.cores-install.lock/owner")
        self.tree.allow("h14/flock-stage-called")
        self.assertFalse(mock_called.exists(), "--stage 分支绝不调用 flock")

        # 7) Full real installer with --stage works under dash and sh (regression guard for existing tests).
        stage_full = self.tree.root / "stage14-full"
        stage_full.mkdir(parents=True, exist_ok=True)
        self.tree.allow_stage("stage14-full")
        for sh in {find_shell(), shutil.which("sh") or find_shell()}:
            r_full = self.installer(base_args + [pstr(stage_full)], shell=sh)
            self.assertEqual(r_full.returncode, 0, r_full.stderr)
            self.assertFalse((stage_full / "var/run/tewa-center/lock").exists(), "--stage 集成安装不应创建共享 flock 文件")


if __name__ == "__main__":
    unittest.main(verbosity=2)
