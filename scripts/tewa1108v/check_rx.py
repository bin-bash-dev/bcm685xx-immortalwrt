#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate our self-contained EPON RX/BBH delta on crysister Build-19 baseline."""

import hashlib
from pathlib import Path
import sys


DRIVER = Path("target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp/bcm6856_xrdp_main.c")
BASE_SHA256 = "9fb26268986ca452e25a2c4bf562f9349cf06d16a2eb9d9d2b16c1ac6f48efd1"


def require(ok, detail):
    if not ok:
        raise SystemExit(detail)


def one(text, needle):
    require(text.count(needle) == 1, f"expected one {needle!r}, got {text.count(needle)}")
    return text.index(needle)


def main():
    baseline = Path(sys.argv[1]).read_text(encoding="utf-8")
    require(hashlib.sha256(baseline.encode()).hexdigest() == BASE_SHA256,
            "XRDP baseline is not clean crysister 730fca72; do not apply QinShuaii scripts here")
    current = DRIVER.read_text(encoding="utf-8")

    helper_anchor = "/* Read-only sampling of WAN queue credit/limit state"
    fn_start = "int bcm6856_xrdp_pon_configure("
    fn_end = "EXPORT_SYMBOL_GPL(bcm6856_xrdp_pon_configure)"
    h_cur, e_cur = one(current, helper_anchor), one(current, fn_end)
    f_base, e_base = one(baseline, fn_start), one(baseline, fn_end)
    require(current[:h_cur] == baseline[:f_base], "unexpected change before EPON helpers")
    require(current[e_cur:] == baseline[e_base:], "unexpected change after RX config function")

    code = current[h_cur:e_cur]
    old = baseline[f_base:e_base]
    for needle in (
        "const bool ordered_rx = xgpon || tewa_ep10g;",
        "writel_relaxed(ordered_rx ? 0x0003002dU",
        "writel_relaxed(tewa_wan_exclqcfg(is_epon, tewa_ep10g),",
        "writel_relaxed(0x00002020U, rxw + BCM6856_BBH_RX_SDMACFG);",
        "writel_relaxed(0x60600e40U, rxw + BCM6856_BBH_RX_MINPKT0);",
        "writel_relaxed(0x00000000U, rxw + BCM6856_BBH_RX_MAXPKT1);",
    ):
        one(code, needle)
    one(code, 'of_machine_is_compatible("tianyi,tewa-1108v")')

    for banned in ("tewa_cfe_viq13_idle", "excl_q", "tewa_pon_pool_guard", "tewa_guard_layout",
                   "keep_synced_auto", "PON_TX_CFG + 8U", "PON_TX_CFG + 12U"):
        require(banned not in code, f"banned leftover {banned}")

    lim6 = one(code, "(8U << 10) | 0x3ffU")
    lim7 = one(code, "(16U << 10) | 0x3ffU")
    crdt7 = one(code, "writel_relaxed(ordered_rx ? 0x0003002dU")
    bbh_on = one(code, "writel_relaxed(0x3U, rxw + BCM6856_BBH_RX_ENABLE);")
    viq_on = one(code, "writel((v & ~BIT(7)) | (BIT(6) | BIT(7)),")
    rx_eng = code.rindex("bcm6856_rx_engine_update_locked(priv);")
    require(lim6 < lim7 < crdt7 < bbh_on < viq_on < rx_eng, "EPON RX enable order changed")

    def tx_writes(text):
        return [l.strip() for l in text.splitlines()
                if any(k in l for k in ("txw +", "LASER", "bcm6856_pon_tx_cfg_writeb_locked"))]
    require(tx_writes(code) == tx_writes(old), "unexpected change in TX register writes")
    print("TEWA EPON10G RX: clean crysister base, stock BBH values, no VIQ13/pool-guard, ordering and TX invariance checked")


if __name__ == "__main__":
    main()
