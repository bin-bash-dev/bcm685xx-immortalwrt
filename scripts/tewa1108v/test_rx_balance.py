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
               "6adaec72261460757dad029044653bfb27e69a8673fe83a9b7832ce0b54383fb")
debug = checked("bcm6856_debug.c",
                "132ad8010878e86a0e9d47e7555407aea9d3518100b91e8d394f23f7b001152e")
if main.count("writel_relaxed(tewa_wan_exclqcfg(is_epon, tewa_ep10g),") != 1:
    raise SystemExit("missing EPON selector")
if main.count("if (!keep_slot6)") != 3 or main.count("keep_slot6 = tewa_sdma1_wan_in_slot6(") != 1:
    raise SystemExit("unexpected TEWA SDMA1 write guards")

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
static u32 bbh_credit, excl, tail6, in6, out6, out7;
#define BCM6856_BBH_RX_MACMODE 0x60
#define BCM6856_BBH_RX_EXCLQCFG 0x18
#define BCM6856_BBH_RX_DBG_CREDITCNT 0x234
#define BCM6856_DSPTCHR_CRDT_CFG(q) (0x0400 + (q) * 4)
#define BCM6856_DSPTCHR_QDES_HEAD(q) (0x2000 + (q) * 0x20)
#define BCM6856_DSPTCHR_QDES_TAIL(q) (0x200c + (q) * 0x20)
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
    case BCM6856_BBH_RX_MACMODE: return 3;
    case BCM6856_BBH_RX_EXCLQCFG: return excl;
    case BCM6856_BBH_RX_DBG_CREDITCNT: return bbh_credit;
    case 4 + BCM6856_DSPTCHR_CRDT_CFG(6): return 0x2002d;
    case 4 + BCM6856_DSPTCHR_CRDT_CFG(7): return 0x3002d;
    case 4 + BCM6856_DSPTCHR_QDES_HEAD(6): return 6;
    case 4 + BCM6856_DSPTCHR_QDES_TAIL(6): return tail6;
    case 4 + BCM6856_DSPTCHR_QDES_HEAD(7):
    case 4 + BCM6856_DSPTCHR_QDES_TAIL(7): return 7;
    case 4 + BCM6856_DSPTCHR_QDES_HEAD(6) + 4: return out6;
    case 4 + BCM6856_DSPTCHR_QDES_HEAD(6) + 8: return in6;
    case 4 + BCM6856_DSPTCHR_QDES_HEAD(7) + 8: return 0;
    case 4 + BCM6856_DSPTCHR_QDES_HEAD(7) + 4: return out7;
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
print(function(main, "struct tewa_rx_sample {") + ";")
print(function(main, "static bool tewa_keep_rx_credits("))
print(function(main, "static bool tewa_sdma1_wan_in_slot6("))
print(function(debug, "static ssize_t offload_enabled_store("))
print(r"""
static void warm_test(void) {
    struct tewa_rx_sample s = { .lim6 = 0x010023ff, .lim7 = 0x43ff,
                                .bbh_credit = 16, .vq_en = 0x5f3f };
#define keep() tewa_keep_rx_credits(&s, regs + 4, regs)
    avail = 1009; size = limit = 877; viq = 0x0706; excl = 0x0100;
    bbh_credit = 16; tail6 = 6;
    assert(keep());
    s.rx_en = 3; assert(!keep()); s.rx_en = 0;
    s.vq_en |= BIT(6); assert(!keep()); s.vq_en &= ~BIT(6);
    s.bbh_credit = 0; assert(!keep()); s.bbh_credit = 16;
    s.lim6 = 0x23ff; assert(!keep()); s.lim6 |= 16 << 20;
    viq = 0x0d06; assert(!keep()); viq = 0x0706;
    excl = 0x10100; assert(!keep()); excl = 0x0100;
    avail = 1116; assert(!keep()); avail = 1009;
    size = 984; assert(!keep()); size = limit;
    tail6 = 7; assert(!keep()); tail6 = 6;
    out7 = 1; assert(!keep()); out7 = 0;
    bbh_credit = 15; assert(!keep()); bbh_credit = 16;
    assert(keep());
    in6 = out6 = 507; s.lim6 = 0x20b023ff; assert(keep());
    out6 = 506; assert(!keep()); out6 = 507;
    s.lim6 = 0x20a023ff; assert(!keep());
    s.lim6 = 0x20b023fe; assert(!keep());
    in6 = out6 = 4090; s.lim6 = 0x00a023ff; assert(keep());
    in6 = out6 = 4096; s.lim6 = 0x010023ff; assert(keep());
    in6 = out6 = 0;
#undef keep
}
int main(void) {
    warm_test();
    assert(tewa_sdma1_wan_in_slot6(0x2e1f, 0x2d, 5, 32));
    assert(!tewa_sdma1_wan_in_slot6(0x2e2d, 0x2d, 5, 32));
    assert(!tewa_sdma1_wan_in_slot6(0x2e1f, 0, 5, 32));
    assert(!tewa_sdma1_wan_in_slot6(0x2e1f, 0x2d, 32, 32));
    assert(!tewa_sdma1_wan_in_slot6(0x2e1f, 0x2d, 5, 0));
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
    puts("[OK] TEWA RX v5: pattern / pool guard / Runner idempotence / warm credit retention / SDMA1 slot6 / cumulative grants");
    return 0;
}
""")
