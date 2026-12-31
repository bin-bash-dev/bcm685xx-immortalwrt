#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Emit a host test using the real patched functions and synthetic register reads."""

import hashlib
from pathlib import Path


DRIVER = Path("target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp")


def checked(name, expected):
    source = (DRIVER / name).read_text(encoding="utf-8")
    if hashlib.sha256(source.encode()).hexdigest() != expected:
        raise SystemExit(f"unexpected Build-19 v2 delta: {name}")
    return source


def function(text, signature):
    if text.count(signature) != 1:
        raise SystemExit(f"expected one {signature}")
    pos = text.index(signature)
    return text[pos:text.index("\n}", pos) + 2]


main = checked("bcm6856_xrdp_main.c",
               "407f9af76fd0534b46d43e40604e67c0ead352993d77e800ca89f106f962d204")
debug = checked("bcm6856_debug.c",
                "132ad8010878e86a0e9d47e7555407aea9d3518100b91e8d394f23f7b001152e")
if main.count("writel_relaxed(tewa_wan_exclqcfg(is_epon, tewa_ep10g),") != 1:
    raise SystemExit("missing EPON selector")

print(r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
typedef uint32_t u32;
enum bcm6856_xrdp_pon_mode { BCM6856_XRDP_PON_XGPON, BCM6856_XRDP_PON_EPON10G, OTHER };
struct kobject;
struct kobj_attribute;
struct bcm6856_xrdp_priv {
    bool pon_configured, pon_tx_en, attached_running, fw_loaded, stopping;
    int pon_mode, hw_lock, tx_lock;
    u32 rnr_offload_enabled;
    uint8_t *xrdp;
};
static struct bcm6856_xrdp_priv *bcm6856_sysfs_priv;
static bool tewa;
static unsigned reloads, stops, reads;
static u32 avail, limit, size, viq, rx, running;
static uint8_t regs[0x2800];
#define __iomem
#define BCM6856_BBH_RX_DISPVIQ 0x04
#define BCM6856_BBH_RX_ENABLE 0x3c
#define BCM6856_DSPTCHR_FLLDES_BUFAVAIL 0x2720
#define BCM6856_XRDP_RNR_REGS 0
#define BCM6856_RNR_CFG_GLOBAL_CTRL 8
#define BIT(n) (1u << (n))
#define READ_ONCE(x) (x)
#define spin_lock(p) assert((*(p))++ == 0)
#define spin_unlock(p) assert(--(*(p)) == 0)
#define spin_lock_bh spin_lock
#define spin_unlock_bh spin_unlock
#define dev_err_ratelimited(...) ((void)0)
#define bcm6856_dsptchr_regs(p) ((void *)(regs + 4))
#define bcm6856_bbh_rx_wan_regs(p) ((void *)regs)
static bool of_machine_is_compatible(const char *id) {
    assert(!strcmp(id, "tianyi,tewa-1108v")); return tewa;
}
static u32 readl(const void *p) {
    uintptr_t a = (uintptr_t)p - (uintptr_t)regs;
    switch (a) {
    case BCM6856_BBH_RX_DISPVIQ: return viq;
    case BCM6856_BBH_RX_ENABLE: return rx;
    case 4 + BCM6856_DSPTCHR_FLLDES_BUFAVAIL: ++reads; return avail;
    case 4 + 0x4d0: return limit;
    case 4 + 0x4d4: return size;
    case 8: return running;
    default: abort();
    }
}
static void writel(u32 v, void *p) {
    assert(p == (void *)(regs + BCM6856_BBH_RX_ENABLE) && v == 0 && reads == 2);
    ++stops; rx = 0;
}
static int kstrtou32(const char *s, int base, u32 *v) {
    if (!strcmp(s, "invalid")) return -EINVAL;
    *v = strtoul(s, NULL, base); return 0;
}
static int bcm6856_xrdp_set_fastpath(bool enable) {
    ++reloads; return enable ? -EBUSY : 0;
}
""")
for signature in ("static u32 tewa_wan_exclqcfg(", "static bool tewa_guard_layout(",
                  "static void tewa_pon_pool_guard("):
    print(function(main, signature))
print(function(debug, "static ssize_t offload_enabled_store("))
print(r"""
int main(void) {
    struct bcm6856_xrdp_priv p = { .xrdp = regs, .pon_configured = true,
        .pon_mode = BCM6856_XRDP_PON_EPON10G, .fw_loaded = true };
    assert(tewa_wan_exclqcfg(false, false) == 0x00300003);
    assert(tewa_wan_exclqcfg(true, false) == 0x00010100);
    assert((tewa_wan_exclqcfg(true, true) ^ 0x00010100) == BIT(16));
    assert(tewa_guard_layout(BCM6856_XRDP_PON_XGPON, 0x0d06, false));
    assert(!tewa_guard_layout(BCM6856_XRDP_PON_XGPON, 0x0706, true));
    assert(!tewa_guard_layout(OTHER, 0x0706, true));
    viq = 0x0706; rx = 3; avail = 1116; limit = 877; size = 984;
    tewa_pon_pool_guard(&p); assert(rx == 3 && !stops);
    tewa = true; p.pon_tx_en = true;
    tewa_pon_pool_guard(&p); assert(rx == 3 && !stops);
    p.pon_tx_en = false; avail = 1009; size = 877;
    tewa_pon_pool_guard(&p); assert(rx == 3 && !stops);
    avail = 1116; size = 885;
    tewa_pon_pool_guard(&p); assert(rx == 3 && !stops);
    size = 984; reads = 0;
    tewa_pon_pool_guard(&p); tewa_pon_pool_guard(&p);
    assert(rx == 0 && stops == 1 && !p.hw_lock && !p.tx_lock);
    bcm6856_sysfs_priv = &p; running = 1;
#define apply(s) offload_enabled_store(NULL, NULL, s, 1)
    assert(apply("invalid") == -EINVAL && !reloads);
    assert(apply("0") == 1 && !reloads);
    assert(apply("1") == -EBUSY && reloads == 1);
    p.rnr_offload_enabled = 1;
    assert(apply("1") == 1 && reloads == 1);
    assert(apply("0") == 1 && reloads == 2);
    p.attached_running = true;
    assert(apply("1") == -EBUSY && reloads == 3);
    p.attached_running = false; running = 0;
    assert(apply("1") == -EBUSY && reloads == 4);
    running = 1; tewa = false;
    assert(apply("1") == -EBUSY && reloads == 5 && !p.hw_lock);
    puts("[OK] TEWA RX v2: pattern / pool guard / Runner idempotence");
    return 0;
}
""")
