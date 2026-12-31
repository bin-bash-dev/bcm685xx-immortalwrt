#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Prepare restored staging/toolchain stamps on fresh CI runners.

OpenWrt's tools/ and toolchain/ compile stamps use scripts/timestamp.pl to check
whether files in tools/ or toolchain/ are newer than the stamp. On a brand-new
runner checkout, every source file has a fresh mtime. Touching ONLY the aggregate
tools_compile and toolchain_compile stamps (and their immediate prerequisites)
skips rebuilding cmake/binutils/gcc/musl when staging_dir came from actions/cache,
without skipping package or target compilation (their aggregate stamps are left
untouched and bcm6856-pon is cleaned with make so it always rebuilds).
"""

import glob
from pathlib import Path
import os


def mtime_now_later(path):
    os.utime(path, None)


def main():
    tc_stamps = [p for p in glob.glob("staging_dir/toolchain-*/stamp/*") if Path(p).is_file()]
    compile_stamps = [p for p in tc_stamps if ".toolchain_compile" in Path(p).name]
    host_stamps = [p for p in glob.glob("staging_dir/host/stamp/.tools_compile*") if Path(p).is_file()]

    if not compile_stamps or not host_stamps:
        print("No restored toolchain/host compile stamps found; normal full build expected.")
        return

    # Touch non-aggregate prerequisite stamps first, then aggregate compile stamps last.
    for p in sorted(tc_stamps):
        if p not in compile_stamps:
            mtime_now_later(p)
    for extra in glob.glob("staging_dir/toolchain-*/info.mk") + glob.glob("staging_dir/.prepared") + glob.glob("staging_dir/host/.prepared"):
        if Path(extra).exists():
            mtime_now_later(extra)
    for p in sorted(host_stamps + compile_stamps):
        mtime_now_later(p)

    print(f"Restored toolchain cache stamps updated: {len(compile_stamps)} toolchain, {len(host_stamps)} host.")


if __name__ == "__main__":
    main()
