#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate the receive-only Build-19 delta before starting the kernel build."""

import hashlib
from pathlib import Path
import sys


DRIVER = Path("target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp/bcm6856_xrdp_main.c")
BASE_SHA256 = "0331d05cc95379a8166c94579a43396904833029e635e58bfd84349d8c75bf04"


def require(ok, detail):
    if not ok:
        raise SystemExit(detail)


def one(text, needle):
    require(text.count(needle) == 1, f"expected one {needle!r}")
    return text.index(needle)


def main():
    baseline = Path(sys.argv[1]).read_text(encoding="utf-8")
    require(hashlib.sha256(baseline.encode()).hexdigest() == BASE_SHA256,
            "Build-19 helper or XRDP baseline changed; review the patch first")
    current = DRIVER.read_text(encoding="utf-8")
    start = "int bcm6856_xrdp_pon_configure("
    end = "EXPORT_SYMBOL_GPL(bcm6856_xrdp_pon_configure)"
    left, right = one(current, start), one(current, end)
    require(current[:left] == baseline[:one(baseline, start)], "unexpected change before RX config")
    require(current[right:] == baseline[one(baseline, end):], "unexpected change after RX config")
    code = current[left:right]
    old = baseline[one(baseline, start):one(baseline, end)]
    one(code, 'const bool tewa_ep10g = mode == BCM6856_XRDP_PON_EPON10G &&\n\t\tof_machine_is_compatible("tianyi,tewa-1108v");')
    one(code, "const bool ordered_rx = xgpon || tewa_ep10g;")
    one(code, "if (xgpon && tewa_cfe_viq13_idle(disp))")
    one(code, "xgpon && excl_q == 13U ? 13U : 0U")
    one(code, "u32 excl_q = 7U, wan_mask = BIT(6) | BIT(7);")
    one(code, "writel_relaxed(ordered_rx ? 0x0003002dU")
    require(code.count("if (ordered_rx)") == 5 and code.count("if (!ordered_rx)") == 1,
            "ordered receive stages changed")
    seq = [one(code, f"tewa_rx_sample_read(&samples[{i}]") for i in range(5)]
    require(seq == sorted(seq), "unexpected RX stage order")
    require(seq[1] < one(code, "(8U << 10) | 0x3ffU") < one(code, "(16U << 10) | 0x3ffU") < seq[2],
            "normal/exclusive queue limits out of order")
    require(seq[2] < one(code, "writel_relaxed(0x3U, rxw + BCM6856_BBH_RX_ENABLE)") < seq[3]
            < one(code, "writel((v & ~BIT(7)) | wan_mask") < seq[4], "BBH must start before VIQ")
    def protected(text):
        return [line for line in text.splitlines() if any(k in line for k in ("TX_", "txw +", "LASER", "pon_tx_en"))]
    require(protected(code) == protected(old), "unexpected change in TX code")
    print("TEWA EPON10G RX: board/mode, limits, credit groups, VIQ13 isolation and ordering checked")


if __name__ == "__main__":
    main()
