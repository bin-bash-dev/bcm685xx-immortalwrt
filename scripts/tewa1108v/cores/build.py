#!/usr/bin/env python3
"""Deterministic, lock-pinned ARM64 core bundle builder (Python stdlib only)."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import ssl
import stat
import struct
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib

CORE_SPECS = {
    "mihomo": {
        "binary": "mihomo", "repo": "MetaCubeX/mihomo", "asset": "mihomo-linux-arm64-{tag}.gz",
        "archive_type": "gz", "member": "mihomo", "version_arg": "-v",
        "license_bundle": "licenses/mihomo.LICENSE", "license_repo_file": "LICENSE",
    },
    "mosdns": {
        "binary": "mosdns", "repo": "IrineSistiana/mosdns", "asset": "mosdns-linux-arm64.zip",
        "archive_type": "zip", "member": "mosdns", "version_arg": "version",
        "license_bundle": "licenses/mosdns.LICENSE", "license_repo_file": "LICENSE",
    },
    "adg": {
        "binary": "AdGuardHome", "repo": "AdguardTeam/AdGuardHome", "asset": "AdGuardHome_linux_arm64.tar.gz",
        "archive_type": "tar.gz", "member": "AdGuardHome/AdGuardHome", "version_arg": "--version",
        "license_bundle": "licenses/AdGuardHome.LICENSE", "license_repo_file": "LICENSE.txt",
    },
}
CORE_ORDER = ("mihomo", "mosdns", "adg")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
TAG_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
SAFE_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
}
MAX_ASSET_BYTES = 200 * 1024 * 1024
MAX_BINARY_BYTES = 512 * 1024 * 1024
MAX_LICENSE_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 10000
BUNDLE_SUM_FILES = (
    "AdGuardHome", "README.txt", "install.list",
    "licenses/AdGuardHome.LICENSE", "licenses/mihomo.LICENSE", "licenses/mosdns.LICENSE",
    "manifest.json", "mihomo", "mosdns",
)
ALL_BUNDLE_FILES = tuple(sorted(set(BUNDLE_SUM_FILES) | {"manifest.sha256", "SHA256SUMS"}))


class BuildError(Exception):
    pass


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def check_hex64(value, label):
    if not isinstance(value, str) or not HEX64.match(value):
        raise BuildError(label + " 不是有效的 64 位小写 SHA-256")


def check_positive_int(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < low or value > high:
        raise BuildError(label + " 大小超出允许范围")


def normalize_member_name(name):
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name:
        raise BuildError("压缩包包含非法成员名")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise BuildError("压缩包包含绝对路径成员")
    if ".." in name.split("/"):
        raise BuildError("压缩包包含 .. 路径成员")
    norm = str(PurePosixPath(name))
    if norm == ".." or norm.startswith("../") or norm.startswith("/") or norm == ".":
        raise BuildError("压缩包成员路径逃逸")
    return norm


def safe_relative_path(value, label):
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise BuildError(label + " 相对路径非法")
    p = PurePosixPath(value)
    if p.is_absolute() or ".." in p.parts or any(part in ("", ".") for part in p.parts):
        raise BuildError(label + " 必须是规范相对路径")
    if str(p) != value:
        raise BuildError(label + " 不是规范化路径")
    return value


def check_elf_aarch64(data):
    if len(data) < 64 or data[:4] != b"\x7fELF":
        raise BuildError("二进制不是 ELF 文件")
    if data[4] != 2 or data[5] != 1:
        raise BuildError("二进制不是 64 位小端 ELF")
    e_type, e_machine = struct.unpack_from("<HH", data, 16)
    if e_type not in (2, 3) or e_machine != 183:
        raise BuildError("ELF 架构不是 AArch64 (EM_AARCH64=183)")


def read_stream_exact(stream, expected_size, label):
    chunks = []
    total = 0
    while True:
        block = stream.read(min(1024 * 1024, expected_size - total + 1))
        if not block:
            break
        total += len(block)
        if total > expected_size:
            raise BuildError(label + " 解压后超出预期大小")
        chunks.append(block)
    data = b"".join(chunks)
    if len(data) != expected_size:
        raise BuildError(label + " 解压后大小不符")
    return data


def extract_gz(data, expected_size):
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    chunks = []
    total = 0
    pos = 0
    while pos < len(data):
        pending = data[pos:pos + 1024 * 1024]
        pos += len(pending)
        while pending:
            out = dec.decompress(pending, expected_size - total + 1)
            total += len(out)
            if total > expected_size:
                raise BuildError("gzip 解压超过预期大小")
            chunks.append(out)
            pending = dec.unconsumed_tail
            if not pending and dec.unused_data:
                raise BuildError("gzip 包含多余尾随数据或额外成员")
        if dec.eof and pos < len(data):
            raise BuildError("gzip 包含拼接的额外成员")
    if not dec.eof or dec.unused_data or dec.unconsumed_tail:
        raise BuildError("gzip 流不完整或含尾随数据")
    payload = b"".join(chunks)
    if len(payload) != expected_size:
        raise BuildError("gzip 解压大小不符")
    return payload


def extract_single(data, core):
    archive_type = core["archive_type"]
    expected_size = core["binary_size"]
    member = core["member"]
    lic_member = core.get("_license_member")
    if archive_type == "gz":
        return extract_gz(data, expected_size), {}
    if archive_type == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if not infos or len(infos) > MAX_ARCHIVE_ENTRIES:
                raise BuildError("ZIP 条目数量异常")
            seen = set()
            matches = []
            lic_infos = []
            for info in infos:
                norm = normalize_member_name(info.filename)
                if norm in seen:
                    raise BuildError("ZIP 含重复规范化成员路径")
                seen.add(norm)
                if info.flag_bits & 0x1:
                    raise BuildError("ZIP 含加密成员")
                mode = (info.external_attr >> 16) & 0xFFFF
                if mode and stat.S_ISLNK(mode):
                    raise BuildError("ZIP 含符号链接成员")
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise BuildError("ZIP 使用不支持的压缩方法")
                if norm == member:
                    if info.is_dir() or (mode and not stat.S_ISREG(mode)):
                        raise BuildError("ZIP 目标成员不是普通文件")
                    if info.file_size != expected_size:
                        raise BuildError("ZIP 目标成员大小不符")
                    matches.append(info)
                if lic_member and norm == lic_member and not info.is_dir():
                    if info.file_size > MAX_LICENSE_BYTES:
                        raise BuildError("ZIP 内许可证过大")
                    lic_infos.append(info)
            if len(matches) != 1:
                raise BuildError("ZIP 目标成员数量不唯一")
            payload = read_stream_exact(zf.open(matches[0], "r"), expected_size, "ZIP 目标")
            extras = {}
            if len(lic_infos) == 1:
                extras["license"] = read_stream_exact(zf.open(lic_infos[0], "r"), lic_infos[0].file_size, "ZIP 许可证")
            return payload, extras
    if archive_type == "tar.gz":
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            count = 0
            seen = set()
            targets = []
            lic_targets = []
            for m in tf:
                count += 1
                if count > MAX_ARCHIVE_ENTRIES:
                    raise BuildError("tar 条目过多")
                norm = normalize_member_name(m.name)
                if norm in seen:
                    raise BuildError("tar 含重复规范化成员路径")
                seen.add(norm)
                if not (m.isdir() or m.isfile()):
                    raise BuildError("tar 含非普通文件成员（符号链接/硬链接/设备等）")
                if norm == member:
                    if not m.isfile() or m.size != expected_size:
                        raise BuildError("tar 目标成员类型或大小不符")
                    targets.append(m)
                if lic_member and norm == lic_member and m.isfile():
                    lic_targets.append(m)
            if len(targets) != 1:
                raise BuildError("tar 目标成员不存在或不唯一")
            src = tf.extractfile(targets[0])
            if src is None:
                raise BuildError("无法读取 tar 目标成员")
            payload = read_stream_exact(src, expected_size, "tar 目标")
            extras = {}
            if lic_targets:
                if len(lic_targets) != 1 or lic_targets[0].size > MAX_LICENSE_BYTES:
                    raise BuildError("tar 许可证成员异常")
                lsrc = tf.extractfile(lic_targets[0])
                if lsrc is None:
                    raise BuildError("无法读取 tar 许可证")
                extras["license"] = read_stream_exact(lsrc, lic_targets[0].size, "tar 许可证")
            return payload, extras
    raise BuildError("不支持的压缩格式")


class StrictRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urllib.parse.urlsplit(newurl)
        if parts.scheme != "https" or (parts.hostname or "").lower() not in ALLOWED_DOWNLOAD_HOSTS:
            raise BuildError("拒绝非白名单 HTTPS 重定向")
        if parts.username is not None or parts.password is not None or parts.fragment or parts.port not in (443, None):
            raise BuildError("重定向地址含凭据、非标准端口或片段")
        if parts.query:
            # GitHub issues a short-lived asset URL; never store or log the query.
            if (parts.hostname != "release-assets.githubusercontent.com"
                    or not re.fullmatch(r"/github-production-release-asset/[0-9]+/[0-9a-fA-F-]+", parts.path)
                    or not {"sig", "se"}.issubset(urllib.parse.parse_qs(parts.query))):
                raise BuildError("仅接受 GitHub 附件 CDN 的临时签名参数")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_https(url, expected_size, label):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or (parts.hostname or "").lower() not in ALLOWED_DOWNLOAD_HOSTS:
        raise BuildError(label + " URL 不是允许的官方 HTTPS 地址")
    if parts.username or parts.password or parts.query or parts.fragment or "latest" in parts.path:
        raise BuildError(label + " URL 含凭据、参数、片段或 latest")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        StrictRedirectHandler(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    )
    req = urllib.request.Request(url, headers={"User-Agent": "tewa-cores-offline-builder/1"})
    try:
        with opener.open(req, timeout=90) as resp:
            if urllib.parse.urlsplit(resp.geturl()).scheme != "https":
                raise BuildError(label + " 下载被降级为非 HTTPS")
            clen = resp.headers.get("Content-Length")
            if clen is not None and (not clen.isdigit() or int(clen) != expected_size):
                raise BuildError(label + " Content-Length 与固定大小不符")
            chunks = []
            total = 0
            while True:
                block = resp.read(min(1024 * 1024, expected_size - total + 1))
                if not block:
                    break
                total += len(block)
                if total > expected_size:
                    raise BuildError(label + " 下载超过固定大小")
                chunks.append(block)
    except BuildError:
        raise
    except (urllib.error.URLError, OSError, TimeoutError):
        raise BuildError(label + " HTTPS 下载失败") from None
    data = b"".join(chunks)
    if len(data) != expected_size:
        raise BuildError(label + " 下载大小与固定值不符")
    return data


def validate_lock(lock, lock_dir):
    if not isinstance(lock, dict) or lock.get("schema_version") != 1 or lock.get("platform") != "linux-arm64":
        raise BuildError("lock schema_version/platform 不支持")
    cores = lock.get("cores")
    if not isinstance(cores, dict) or set(cores) != set(CORE_SPECS):
        raise BuildError("lock 必须且只能包含 mihomo、mosdns、adg 三项")
    for cid in CORE_ORDER:
        c = cores[cid]
        spec = CORE_SPECS[cid]
        label = "lock." + cid
        if not isinstance(c, dict):
            raise BuildError(label + " 不是对象")
        if c.get("component") != cid or c.get("binary") != spec["binary"] or c.get("process") != spec["binary"]:
            raise BuildError(label + " 组件或二进制名称不符合固定契约")
        if c.get("repo") != spec["repo"] or c.get("version_arg") != spec["version_arg"]:
            raise BuildError(label + " 官方仓库或版本参数被改动")
        tag = c.get("tag", "")
        if not isinstance(tag, str) or not TAG_RE.match(tag):
            raise BuildError(label + " tag 必须是稳定语义版本 vX.Y.Z")
        commit = c.get("commit", "")
        if not isinstance(commit, str) or not HEX40.match(commit):
            raise BuildError(label + " commit 必须是 40 位完整提交哈希")
        if c.get("asset") != spec["asset"].format(tag=tag) or not SAFE_FILE_RE.match(c.get("asset", "")):
            raise BuildError(label + " 资产文件名不符合官方命名规则")
        expected_url = f"https://github.com/{spec['repo']}/releases/download/{tag}/{c['asset']}"
        if c.get("asset_url") != expected_url:
            raise BuildError(label + " asset_url 不是精确的官方固定 HTTPS URL")
        if c.get("archive_type") != spec["archive_type"] or c.get("member") != spec["member"]:
            raise BuildError(label + " 压缩格式或成员路径不符合官方布局")
        check_positive_int(c.get("asset_size"), 64, MAX_ASSET_BYTES, label + ".asset_size")
        check_hex64(c.get("asset_sha256"), label + ".asset_sha256")
        check_positive_int(c.get("binary_size"), 1024, MAX_BINARY_BYTES, label + ".binary_size")
        check_hex64(c.get("binary_sha256"), label + ".binary_sha256")
        if c.get("source_url") != f"https://github.com/{spec['repo']}/tree/{commit}":
            raise BuildError(label + ".source_url 未固定到 commit")
        if c.get("source_archive_url") != f"https://github.com/{spec['repo']}/archive/{commit}.tar.gz":
            raise BuildError(label + ".source_archive_url 未固定到 commit")
        lic = c.get("license") or {}
        if not isinstance(lic, dict) or lic.get("repo_file") != spec["license_repo_file"] or lic.get("spdx") != "GPL-3.0-only":
            raise BuildError(label + " 许可证元数据不符")
        if lic.get("vendored_file") != spec["license_bundle"] or lic.get("bundle_path") != spec["license_bundle"]:
            raise BuildError(label + " 许可证路径不在固定白名单内")
        safe_relative_path(lic.get("vendored_file", ""), label + " vendored_file")
        expected_lic_url = f"https://raw.githubusercontent.com/{spec['repo']}/{commit}/{spec['license_repo_file']}"
        if lic.get("source_url") != expected_lic_url:
            raise BuildError(label + " 许可证 source_url 未固定到 commit")
        check_positive_int(lic.get("size"), 16, MAX_LICENSE_BYTES, label + ".license.size")
        check_hex64(lic.get("sha256"), label + ".license.sha256")
        lic_path = lock_dir / PurePosixPath(lic["vendored_file"])
        if lic_path.is_symlink() or not lic_path.is_file():
            raise BuildError(label + " 随附许可证文件缺失或为符号链接")
        real_lic = lic_path.resolve(strict=True)
        if lock_dir.resolve() not in real_lic.parents:
            raise BuildError(label + " 许可证路径越界")
        lic_bytes = real_lic.read_bytes()
        if len(lic_bytes) != lic["size"] or sha256_bytes(lic_bytes) != lic["sha256"]:
            raise BuildError(label + " 随附许可证 SHA-256 或大小不符")
        c["_license_bytes"] = lic_bytes
        c["_license_member"] = lic.get("archive_license_member")
        if c["_license_member"] is not None:
            normalize_member_name(c["_license_member"])


def get_asset_bytes(core, cache_dir, offline):
    name = core["asset"]
    expected_size = core["asset_size"]
    expected_sha = core["asset_sha256"]
    target = None
    tmp = None
    if cache_dir is not None:
        target = cache_dir / name
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise BuildError("缓存路径是符号链接或非普通文件: " + name)
        if target.exists():
            data = target.read_bytes()
            if len(data) == expected_size and sha256_bytes(data) == expected_sha:
                return data
            if offline:
                raise BuildError("缓存资产哈希或大小不符（离线模式拒绝网络）: " + name)
    if offline:
        raise BuildError("离线模式下缺少已校验缓存资产: " + name)
    data = fetch_https(core["asset_url"], expected_size, name)
    if sha256_bytes(data) != expected_sha:
        raise BuildError("资产 SHA-256 与 lock 不符: " + name)
    if target is not None:
        tmp = target.with_name(target.name + ".part-" + str(os.getpid()))
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, target)
        finally:
            if tmp.exists() and not tmp.is_symlink():
                os.unlink(tmp)
    return data


def build_readme(cores):
    out = [
        "1108V 控制中心 · 官方 ARM64 三核心离线包（独立产物，不在 FIT 内）",
        "",
        "本包只含三个官方固定稳定版 Linux arm64 可执行文件、许可证、哈希与清单，",
        "不含订阅、节点、个人配置、凭据或 LuCI 控制文件。",
        "",
        "版本与来源（压缩包与解压二进制均已按 lock.json 做 SHA-256 固定）：",
    ]
    for cid in CORE_ORDER:
        c = cores[cid]
        out.extend([
            f"- {cid} ({c['binary']}): {c['tag']}",
            f"  官方资产: {c['asset_url']}",
            f"  资产 SHA-256: {c['asset_sha256']}",
            f"  二进制 SHA-256: {c['binary_sha256']}  大小: {c['binary_size']} 字节",
            f"  源码 commit: {c['commit']}",
            f"  源码浏览: {c['source_url']}",
            f"  源码归档: {c['source_archive_url']}",
            f"  许可证: GPL-3.0-only ({c['license']['bundle_path']})  {c['license']['source_url']}",
        ])
    out.extend([
        "",
        "目标路由器上的使用步骤（只接受 root 控制的本地 bundle 目录）：",
        "1. 在可信机器核对归档 .sha256 后解压，将整个 tewa-cores-bundle 目录拷入路由器 root 私有目录（如 /root/cores-bundle）。",
        "   路径各层不得为符号链接，bundle 及内部文件不得 group/other 可写；不要在生产安装时使用不可信 U 盘自动挂载目录。",
        "2. 先撤销接管并停止要更换的核心（接管存在或进程在跑时安装器拒绝执行）。",
        "3. 校验 bundle（不写目标目录）：",
        "   sh install.sh --bundle /root/cores-bundle --core all --verify",
        "4. 显式按核心安装（--core mihomo|mosdns|adg 可重复，或 --core all）：",
        "   sh install.sh --bundle /root/cores-bundle --core mihomo --install",
        "5. 回退指定核心到安装前的版本：",
        "   sh install.sh --bundle /root/cores-bundle --core mihomo --rollback",
        "",
        "边界：安装器不联网、不下载、不解压归档、不改 UCI/配置、不启动/停止/重启服务、不接管流量。",
        "安装器沿用中心 .tag/.old/.old.tag 约定，并为离线替换记录 .old.sha256 以防篡改回退文件。",
        "回退二进制不会回退 ADG 已迁移的数据格式；ADG 大版本回退前请另行备份 /etc/tewa-center/adg。",
    ])
    return ("\n".join(out) + "\n").encode("utf-8")


def build_install_list(cores):
    lines = []
    for cid in CORE_ORDER:
        c = cores[cid]
        lines.append(f"{cid} {c['binary']} {c['tag']} {c['binary_size']} {c['binary_sha256']}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def write_deterministic_archive(archive_path, bundle_dir):
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    if archive_path.is_symlink():
        raise BuildError("归档输出路径不能是符号链接")
    top = "tewa-cores-bundle"
    tmp = archive_path.with_name(archive_path.name + ".part-" + str(os.getpid()))
    digest = None
    try:
        with open(tmp, "wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as gz:
                with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tf:
                    dir_info = tarfile.TarInfo(top + "/licenses/")
                    dir_info.type = tarfile.DIRTYPE
                    dir_info.mode = 0o755
                    dir_info.mtime = 0
                    dir_info.uid = dir_info.gid = 0
                    dir_info.uname = dir_info.gname = ""
                    tf.addfile(dir_info)
                    top_files = [rel for rel in ALL_BUNDLE_FILES if "/" not in rel]
                    lic_files = [rel for rel in ALL_BUNDLE_FILES if "/" in rel]
                    for rel in sorted(top_files) + sorted(lic_files):
                        blob = (bundle_dir / PurePosixPath(rel)).read_bytes()
                        info = tarfile.TarInfo(top + "/" + rel)
                        info.size = len(blob)
                        info.mode = 0o755 if rel in ("mihomo", "mosdns", "AdGuardHome") else 0o644
                        info.mtime = 0
                        info.uid = info.gid = 0
                        info.uname = info.gname = ""
                        tf.addfile(info, io.BytesIO(blob))
        digest = sha256_bytes(tmp.read_bytes())
        os.replace(tmp, archive_path)
    finally:
        if tmp.exists() and not tmp.is_symlink():
            os.unlink(tmp)
    sum_file = archive_path.with_name(archive_path.name + ".sha256")
    if sum_file.is_symlink():
        raise BuildError("归档 .sha256 路径不能是符号链接")
    sum_tmp = sum_file.with_name(sum_file.name + ".part-" + str(os.getpid()))
    try:
        sum_tmp.write_bytes((digest + "  " + archive_path.name + "\n").encode("ascii"))
        os.replace(sum_tmp, sum_file)
    finally:
        if sum_tmp.exists() and not sum_tmp.is_symlink():
            os.unlink(sum_tmp)


def main(argv=None):
    parser = argparse.ArgumentParser(description="构建 1108V 官方 ARM64 三核心确定性离线 bundle（纯标准库）")
    parser.add_argument("--output", required=True, help="bundle 输出目录")
    parser.add_argument("--lock", default=None, help="lock.json 路径（默认脚本同目录 lock.json）")
    parser.add_argument("--cache", default=None, help="可选压缩资产缓存目录（命中仍校验大小与 SHA-256）")
    parser.add_argument("--offline", action="store_true", help="离线模式：只使用 --cache，绝不发起网络请求")
    parser.add_argument("--archive", nargs="?", const="", default=None, metavar="ARCHIVE_PATH", help="额外生成确定性 tar.gz 及 .sha256；不带路径时写到 OUTPUT.tar.gz")
    args = parser.parse_args(argv)

    script_dir = Path(__file__).resolve().parent
    lock_path = Path(args.lock).resolve() if args.lock else (script_dir / "lock.json")
    if not lock_path.is_file():
        raise BuildError("lock.json 不存在")
    raw_lock = lock_path.read_bytes()
    lock = json.loads(raw_lock.decode("utf-8"))
    lock_dir = lock_path.parent
    validate_lock(lock, lock_dir)

    out_arg = Path(args.output)
    if out_arg.is_symlink():
        raise BuildError("--output 不能是符号链接目录")
    out_dir = Path(os.path.abspath(str(out_arg)))
    if out_dir == out_dir.parent:
        raise BuildError("--output 不能是文件系统根目录")
    archive_path = None
    if args.archive is not None:
        archive_path = Path(args.archive) if args.archive else Path(str(out_dir) + ".tar.gz")
        archive_path = Path(os.path.abspath(str(archive_path)))
        if archive_path == out_dir or out_dir in archive_path.parents:
            raise BuildError("归档文件不能放在 bundle 输出目录内部")
        if archive_path.is_symlink():
            raise BuildError("归档输出路径不能是符号链接")
    cache_dir = None
    if args.cache:
        cache_arg = Path(args.cache)
        if cache_arg.is_symlink():
            raise BuildError("--cache 不能是符号链接")
        cache_dir = Path(os.path.abspath(str(cache_arg)))
        if cache_dir.exists() and not cache_dir.is_dir():
            raise BuildError("--cache 必须是目录")
        if cache_dir == cache_dir.parent:
            raise BuildError("--cache 不能是文件系统根目录")
        cache_dir.mkdir(parents=True, exist_ok=True)

    staging = out_dir.parent / (".tewa-cores-staging-" + str(os.getpid()) + "-" + out_dir.name)
    created_files = []
    created_dirs = []
    try:
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        if staging.exists() or staging.is_symlink():
            raise BuildError("临时构建目录已存在，拒绝覆盖")
        staging.mkdir(mode=0o755)
        created_dirs.append(staging)
        (staging / "licenses").mkdir(mode=0o755)
        created_dirs.append(staging / "licenses")

        for cid in CORE_ORDER:
            c = lock["cores"][cid]
            asset_bytes = get_asset_bytes(c, cache_dir, args.offline)
            if len(asset_bytes) != c["asset_size"] or sha256_bytes(asset_bytes) != c["asset_sha256"]:
                raise BuildError(cid + " 官方压缩包大小或 SHA-256 校验失败")
            binary, extras = extract_single(asset_bytes, c)
            del asset_bytes
            check_elf_aarch64(binary)
            if len(binary) != c["binary_size"] or sha256_bytes(binary) != c["binary_sha256"]:
                raise BuildError(cid + " 解压后二进制 SHA-256 或大小与 lock 不符")
            embedded = extras.get("license")
            if embedded is not None and embedded != c["_license_bytes"]:
                raise BuildError(cid + " 压缩包内许可证与锁定许可证不一致")
            target = staging / c["binary"]
            with open(target, "wb") as f:
                f.write(binary)
            created_files.append(target)
            lic_target = staging / PurePosixPath(c["license"]["bundle_path"])
            os.chmod(target, 0o755)
            lic_target.write_bytes(c["_license_bytes"])
            os.chmod(lic_target, 0o644)
            created_files.append(lic_target)

        for name, blob in (("README.txt", build_readme(lock["cores"])), ("install.list", build_install_list(lock["cores"]))):
            p = staging / name
            p.write_bytes(blob)
            os.chmod(p, 0o644)
            created_files.append(p)

        manifest_entries = []
        for rel in sorted(set(ALL_BUNDLE_FILES) - {"manifest.json", "manifest.sha256", "SHA256SUMS"}):
            blob = (staging / PurePosixPath(rel)).read_bytes()
            role = "binary" if "/" not in rel else ("license" if rel.startswith("licenses/") else "metadata")
            manifest_entries.append({
                "path": rel, "role": role,
                "mode": "0755" if role == "binary" else "0644",
                "size": len(blob), "sha256": sha256_bytes(blob),
            })
        manifest = {
            "schema_version": 1,
            "format": "tewa-cores-offline-bundle",
            "platform": "linux-arm64",
            "elf_machine": 183,
            "lock_sha256": sha256_bytes(raw_lock),
            "files": manifest_entries,
        }
        manifest_bytes = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        (staging / "manifest.json").write_bytes(manifest_bytes)
        created_files.append(staging / "manifest.json")
        (staging / "manifest.sha256").write_bytes((sha256_bytes(manifest_bytes) + "  manifest.json\n").encode("ascii"))
        created_files.append(staging / "manifest.sha256")
        sum_lines = [sha256_bytes((staging / PurePosixPath(rel)).read_bytes()) + "  " + rel for rel in sorted(BUNDLE_SUM_FILES)]
        (staging / "SHA256SUMS").write_bytes(("\n".join(sum_lines) + "\n").encode("ascii"))
        created_files.append(staging / "SHA256SUMS")

        if out_dir.exists():
            if out_dir.is_symlink() or not out_dir.is_dir():
                raise BuildError("--output 已存在但不是普通目录")
        else:
            out_dir.mkdir(mode=0o755)
        for rel in ALL_BUNDLE_FILES:
            src = staging / PurePosixPath(rel)
            dst = out_dir / PurePosixPath(rel)
            if dst.parent != out_dir:
                if dst.parent.is_symlink():
                    raise BuildError("输出子目录是符号链接")
                dst.parent.mkdir(mode=0o755, exist_ok=True)
            if dst.is_symlink() or dst.is_dir():
                raise BuildError("输出目标为符号链接或目录，拒绝覆盖: " + rel)
            os.replace(str(src), str(dst))
            os.chmod(dst, 0o755 if rel in ("mihomo", "mosdns", "AdGuardHome") else 0o644)
        for p in created_files:
            if p.exists():
                os.unlink(p)
        for d in sorted(created_dirs, key=lambda p: len(p.parts), reverse=True):
            if d.exists():
                os.rmdir(d)
        created_files = []
        created_dirs = []

        if archive_path is not None:
            write_deterministic_archive(archive_path, out_dir)

        for cid in CORE_ORDER:
            c = lock["cores"][cid]
            print(f"已构建 {cid} {c['tag']} ({c['binary']}) sha256={c['binary_sha256']}")
        print("bundle 目录: " + str(out_dir))
        if archive_path is not None:
            print("确定性归档: " + str(archive_path))
    finally:
        for p in created_files:
            if p.exists() and not p.is_dir():
                os.unlink(p)
        for d in sorted(created_dirs, key=lambda p: len(p.parts), reverse=True):
            if d.exists():
                os.rmdir(d)


if __name__ == "__main__":
    try:
        main()
    except BuildError as exc:
        print("构建失败: " + str(exc), file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        print("构建失败: " + type(exc).__name__ + ": " + str(exc), file=sys.stderr)
        sys.exit(1)
