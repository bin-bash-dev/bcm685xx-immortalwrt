#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Assemble only the 1108V profile. The offline OEM conversion is never in the image."""
from pathlib import Path
import hashlib
import shutil
import sys

SRC = Path(__file__).resolve().parent
PRE = "lib/preinit/79_ubi_rootfs_data"
NAND = "lib/upgrade/nand.sh"
EXPECTED = {PRE: "3d0e94ad949dd614ac32d2832237019487a2a50b4bacdf289418cb93dfc3ae56", NAND: "cdc9c11b4077710b0e5636417041ff2d47f380162911d1cbc00c01f54be71adf"}
DISABLED = "tailscale tewa-mihomo tewa-mosdns tewa-adg"

def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Upstream anchor changed: " + old)
    return text.replace(old, new)

def generate(root):
    parts = {}
    for prefix, name in (("target/linux/bcmbca/base-files", PRE), ("package/base-files/files", NAND)):
        data = (root / prefix / name).read_text(encoding="utf-8").rstrip() + "\n"
        if hashlib.sha256(data.encode()).hexdigest() != EXPECTED[name]:
            raise ValueError("review upstream storage logic before rebuilding: " + name)
        parts[name] = data
    s = parts[PRE]
    anchor = "do_ensure_ubi_rootfs_data() {"
    guard = (SRC / "storage" / "guard.sh").read_text(encoding="utf-8")
    s = replace_once(s, anchor, guard + "\n" + anchor + '\n\t[ "${INITRAMFS:-0}" != 1 ] || return 0\n\tgrep -q "tianyi,tewa-1108v" /proc/device-tree/compatible 2>/dev/null || return 0')
    s = replace_once(s, 'apps|rootfs1|rootfs2|felix1|felix2)', 'apps|rootfs1|rootfs2|frwk1|frwk2|felix1|felix2|tewa_staging)')
    anchor = '\t[ "$has_owrt" = "1" ] || return 0'
    s = replace_once(s, anchor, anchor + '\n\t[ "$mtd_name" = image ] && [ "$has_stock_os" = 0 ] || return 0')
    s = replace_once(s, '\t\ttarget_ebs=$((cur_ebs + avail - 2))',
                     '\t\tlocal maximum\n\t\tmaximum="$(tewa_data_limit "$data_sys" "$cur_ebs")" || return 0\n'
                     '\t\ttarget_ebs="$(tewa_target_lebs "$cur_ebs" "$avail" "$maximum")" || return 0')
    parts[PRE] = s
    n = parts[NAND]
    anchor = "\t# remove ubiblocks"
    n = replace_once(n, anchor, (SRC / "storage" / "ids.sh").read_text(encoding="utf-8") + "\n" + anchor)
    n = replace_once(n, 'ubimkvol /dev/$kern_ubidev -N "$CI_KERNPART"', 'ubimkvol /dev/$kern_ubidev $tewa_fit_id -N "$CI_KERNPART"')
    target = 'ubimkvol /dev/$data_ubidev -N rootfs_data'
    if n.count(target) != 2:
        raise ValueError("unexpected data allocation")
    parts[NAND] = n.replace(target, 'ubimkvol /dev/$data_ubidev $tewa_data_id -N rootfs_data')
    return parts

def stage(root):
    parts = generate(root)
    for name, source in parts.items():
        out = root / "files" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("x", encoding="utf-8", newline="\n") as f:
            f.write(source)
    target = root / "package" / "tewa1108v-center"
    target.mkdir()
    for entry in ("Makefile", "install.sh"):
        shutil.copyfile(SRC / "split" / entry, target / entry)
    shutil.copytree(SRC / "split/files", target / "files")
    # The stock rootfs recipe auto-enables every rc.common service, including unconfigured cores.
    old = "$(call prepare_rootfs,$(TARGET_DIR),$(TOPDIR)/files)"
    for filename in ("package/Makefile", "include/image.mk"):
        make = root / filename
        val = make.read_text(encoding="utf-8")
        hook = old if filename.startswith("package") else old.replace("$(TARGET_DIR)", "$(mkfs_cur_target_dir)")
        if hook not in val:
            raise ValueError("check init enable policy: " + filename)
        make.write_text(val.replace(hook, hook[:-1] + "," + DISABLED + ")"), encoding="utf-8", newline="\n")

if __name__ == "__main__":
    stage(Path(sys.argv[1]).resolve())
