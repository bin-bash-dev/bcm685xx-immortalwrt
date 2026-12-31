#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Host C test for 10G EPON XPCSTX/LIF laser gate init and OE coupling."""
import re
from pathlib import Path

KMOD = Path("feeds/bcm685xx/bcm6856-pon/kmod")

def fn_body(text, sig):
    i = text.index(sig)
    return text[i:text.index("\n}\n", i) + 3]

WANT = tuple(
    'LIF_OFF XPCSTX_OFF XPCSTX_TX_ LIF_CTL_STOCK_10G EPON_TOP_OFF EPON_TOP_RESET EPON_RST_ LIF_PON_CONTROL '
    'LIF_CTL_RXEN LIF_CTL_TXEN LIF_CTL_RXRSTN_PRE LIF_CTL_TXRSTN_PRE LIF_CTL_LASER_ACTHI LIF_CTL_TXLASERON LIF_CTL_LASEREN '
    'LIF_CTL_TX2RX_LPBK LIF_CTL_PPSCLKRBC LIF_CTL_RXBITFLIP LIF_INTER_OP_CTL LIF_FEC_CONTROL LIF_FEC_TX_EN '
    'LIF_FEC_TX_PER_LLID LIF_FEC_RX_EN LIF_SEC_CONTROL LIF_SEC_ LIF_INT_STATUS LIF_LASER_ON_DELTA LIF_LASER_OFF_IDLE '
    'LIF_SEC_UP_MPCP_OFF LIF_FEC_PER_LLID BCM6856_MAX_LLIDS EPON_LLID_VALID_BIT EPON_LLID_DISC_10G EPON_LLID_DISC_1G '
    'WAN_TOP_MISC_3 WAN_TOP_FORCE_LBE_CTRL WAN_MISC_3_LASER_INVERT WAN_MISC_3_LASER_OE WAN_FORCE_LBE_EN WAN_FORCE_LBE_VAL'.split()
)

MOCK_PROLOGUE = '''#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
typedef uint8_t u8;
#define BIT(n) (1u << (n))
#define __iomem
#define ETIMEDOUT 110
'''

MOCK_BODIES = '''static uint8_t epon_mmio[0x10000], wan_mmio[0x1000];
static bool sim_xpcstx_ready_bit3 = true;
struct wrec { int region; u32 off; u32 val; };
static struct wrec wlog[4096];
static int wlen;
static int region_of(const volatile void *p, u32 *off) {
    uintptr_t a = (uintptr_t)p;
    if (a >= (uintptr_t)epon_mmio && a < (uintptr_t)epon_mmio + sizeof(epon_mmio)) { *off = (u32)(a - (uintptr_t)epon_mmio); return 0; }
    if (a >= (uintptr_t)wan_mmio && a < (uintptr_t)wan_mmio + sizeof(wan_mmio)) { *off = (u32)(a - (uintptr_t)wan_mmio); return 1; }
    assert(0); return -1;
}
static u32 readl(const volatile void *p) {
    u32 v, off; region_of(p, &off);
    memcpy(&v, (const void *)p, 4);
    return v;
}
__attribute__((unused)) static u32 readl_relaxed(const volatile void *p) { return readl(p); }
static void writel(u32 v, volatile void *p) { u32 off; int reg = region_of(p, &off); memcpy((void *)p, &v, 4); wlog[wlen++] = (struct wrec){ reg, off, v }; }
__attribute__((unused)) static void writel_relaxed(u32 v, volatile void *p) { writel(v, p); }
static void msleep(unsigned int m) { (void)m; }
__attribute__((unused)) static void mutex_lock(void *l) { (void)l; }
__attribute__((unused)) static void mutex_unlock(void *l) { (void)l; }
static void dev_warn(void *d, const char *f, ...) { (void)d; (void)f; }
#define readl_poll_timeout(addr, val, cond, sleep_us, timeout_us) ({ int __rc = -ETIMEDOUT; for (int __i = 0; __i < 128; __i++) { val = readl(addr); u32 __o; if (sim_xpcstx_ready_bit3 && region_of((addr), &__o) == 0 && __o == (u32)XPCSTX_TX_CONTROL) val |= XPCSTX_TX_CTL_READY; if (cond) { __rc = 0; break; } } __rc; })
static inline bool epon_regs_safe(const struct bcm6856_pon_dev *pon) { return pon && pon->mac.mac_regs_safe && pon->epon_top; }
static u32 serdes_force_lbe_off_val(struct bcm6856_pon_dev *pon) { return (pon->lbe_active_low ? WAN_FORCE_LBE_EN | WAN_FORCE_LBE_VAL : WAN_FORCE_LBE_EN); }
'''

STRUCT_DEF = '''struct bcm6856_pon_dev {
    uint8_t *epon_top, *wan_top; void *dev;
    bool lbe_active_low, tdma_ready, o7_emergency_stop, stopping;
    struct { int hw_mode; bool mac_regs_safe, loopback_active; u32 laser_inhibit_mask; } mac;
    struct { bool dig_lpbk; u32 misc_3; } serdes;
    struct { bool laser_oe; } bob;
};'''

C_MAIN = r'''
static u32 last_epon_reg(u32 off, bool *found) {
    u32 v = 0; *found = false;
    for (int i = 0; i < wlen; i++)
        if (wlog[i].region == 0 && wlog[i].off == off) { v = wlog[i].val; *found = true; }
    return v;
}
static int first_w_idx(int reg, u32 off, u32 val) {
    for (int i = 0; i < wlen; i++)
        if (wlog[i].region == reg && wlog[i].off == off && (val == 0xffffffffU || wlog[i].val == val)) return i;
    return -1;
}

int main(void) {
    struct bcm6856_pon_dev pon;
    memset(&pon, 0, sizeof(pon));
    pon.epon_top = epon_mmio;
    pon.wan_top = wan_mmio;
    pon.lbe_active_low = false;
    pon.tdma_ready = true;
    pon.mac.hw_mode = BCM6856_PON_MODE_EPON_D10G;
    pon.mac.mac_regs_safe = true;

    /* 1. 10G LIF init must match stock LifInit value 0x10111a and keep laser gates off */
    wlen = 0; memset(epon_mmio, 0, sizeof(epon_mmio));
    epon_init_lif(&pon, true);
    bool f = false;
    u32 lif0 = last_epon_reg(LIF_PON_CONTROL, &f);
    assert(f && lif0 == 0x10111aU);
    assert(!(lif0 & (LIF_CTL_LASEREN | LIF_CTL_TXLASERON)));
    printf("[ok] 10G LIF init PON_CONTROL=0x%x (LASEREN=0, TXLASERON=0)\n", lif0);

    /* 2. XPCSTX init with hardware ready bit3=1: exactly 2 writes 0x2 then 0x4263 */
    wlen = 0;
    epon_init_xpcstx_10g(&pon);
    int n_xp_ctl = 0;
    for (int i = 0; i < wlen; i++)
        if (wlog[i].region == 0 && wlog[i].off == XPCSTX_TX_CONTROL) {
            if (n_xp_ctl == 0) assert(wlog[i].val == 0x2U);
            if (n_xp_ctl == 1) assert(wlog[i].val == 0x4263U);
            n_xp_ctl++;
        }
    assert(n_xp_ctl == 2);
    assert(last_epon_reg(XPCSTX_TX_MAC_MODE, &f) == 2U && f);
    assert(last_epon_reg(XPCSTX_TX_LASER_TIME, &f) == 0x190000U && f);
    u32 top_rst = readl(epon_mmio + EPON_TOP_RESET);
    assert(top_rst & EPON_RST_XPCSTX_N);
    printf("[ok] XPCSTX init sequence 0x2 -> 0x4263, MAC_MODE=2, LASER_TIME=0x190000, reset released\n");

    /* 3. Open SoC OE: XPCSTX/LIF gates must be written BEFORE FORCE_LBE=0 and MISC_3 LASER_OE=1 */
    wlen = 0;
    serdes_set_laser_oe_locked(&pon, true);
    assert(pon.bob.laser_oe == true);
    u32 xp_on = last_epon_reg(XPCSTX_TX_CONTROL, &f);
    assert(f && xp_on == 0x4263U);
    lif0 = last_epon_reg(LIF_PON_CONTROL, &f);
    assert(f && lif0 == 0x10117aU);
    int idx_xp = -1, idx_lif = -1;
    for (int i = 0; i < wlen; i++) {
        if (wlog[i].region == 0 && wlog[i].off == XPCSTX_TX_CONTROL && idx_xp < 0) idx_xp = i;
        if (wlog[i].region == 0 && wlog[i].off == LIF_PON_CONTROL && idx_lif < 0) idx_lif = i;
    }
    int idx_force = first_w_idx(1, WAN_TOP_FORCE_LBE_CTRL, 0U);
    int idx_oe_on = -1;
    for (int i = 0; i < wlen; i++)
        if (wlog[i].region == 1 && wlog[i].off == WAN_TOP_MISC_3 && (wlog[i].val & WAN_MISC_3_LASER_OE)) { idx_oe_on = i; break; }
    assert(idx_xp >= 0 && idx_lif >= 0 && idx_force >= 0 && idx_oe_on >= 0);
    assert(idx_xp < idx_force && idx_lif < idx_force);
    assert(idx_xp < idx_oe_on && idx_lif < idx_oe_on);
    printf("[ok] TX enable arms XPCSTX=0x%x LIF=0x%x BEFORE FORCE_LBE/OE\n", xp_on, lif0);

    /* 4. Close SoC OE: LIF LASEREN off + XPCSTX bit14 off BEFORE MISC_3 LASER_OE off */
    wlen = 0;
    serdes_set_laser_oe_locked(&pon, false);
    assert(pon.bob.laser_oe == false);
    lif0 = last_epon_reg(LIF_PON_CONTROL, &f);
    assert(f && lif0 == 0x10113aU);
    xp_on = last_epon_reg(XPCSTX_TX_CONTROL, &f);
    assert(f && xp_on == 0x263U);
    int idx_lif_off = -1, idx_xp_off = -1, idx_oe_off = -1;
    for (int i = 0; i < wlen; i++) {
        if (wlog[i].region == 0 && wlog[i].off == LIF_PON_CONTROL && idx_lif_off < 0) idx_lif_off = i;
        if (wlog[i].region == 0 && wlog[i].off == XPCSTX_TX_CONTROL && idx_xp_off < 0) idx_xp_off = i;
        if (wlog[i].region == 1 && wlog[i].off == WAN_TOP_MISC_3 && !(wlog[i].val & WAN_MISC_3_LASER_OE)) idx_oe_off = i;
    }
    assert(idx_lif_off >= 0 && idx_xp_off >= 0 && idx_oe_off >= 0);
    assert(idx_lif_off < idx_oe_off && idx_xp_off < idx_oe_off);
    printf("[ok] TX disable disarms LIF=0x%x XPCSTX=0x%x BEFORE MISC_3 OE off\n", lif0, xp_on);

    /* 5. Non-10G-EPON modes must not touch EPON registers at all */
    pon.mac.hw_mode = BCM6856_PON_MODE_XGPON;
    wlen = 0;
    serdes_set_laser_oe_locked(&pon, true);
    serdes_set_laser_oe_locked(&pon, false);
    for (int i = 0; i < wlen; i++) assert(wlog[i].region != 0);
    pon.mac.hw_mode = BCM6856_PON_MODE_EPON;
    wlen = 0;
    serdes_set_laser_oe_locked(&pon, true);
    serdes_set_laser_oe_locked(&pon, false);
    for (int i = 0; i < wlen; i++) assert(wlog[i].region != 0);
    printf("[ok] XG-PON and 1G-EPON modes leave all XPCSTX/LIF registers untouched\n");

    /* 6. XPCSTX timeout case: still completes full register sequence without retry storms */
    sim_xpcstx_ready_bit3 = false;
    wlen = 0;
    epon_init_xpcstx_10g(&pon);
    assert(last_epon_reg(XPCSTX_TX_LASER_TIME, &f) == 0x190000U && f);
    printf("[ok] XPCSTX poll timeout bounded and non-fatal\n");

    puts("[OK] 10G EPON laser gate init and OE coupling match stock 10G register values and order");
    return 0;
}
'''

def main():
    E_SRC = (KMOD / 'bcm6856_pon_epon.c').read_text(encoding='utf-8')
    S_SRC = (KMOD / 'bcm6856_pon_serdes.c').read_text(encoding='utf-8')
    H_SRC = (KMOD / 'bcm6856_pon.h').read_text(encoding='utf-8')
    print(MOCK_PROLOGUE)
    m = re.search(r'enum\s+bcm6856_pon_mode\s*\{[^}]*\}', H_SRC)
    assert m
    print(m.group(0) + ';')
    print(STRUCT_DEF)
    for line in (E_SRC + '\n' + H_SRC).splitlines():
        if line.startswith('#define ') and any(line.startswith('#define ' + w) for w in WANT):
            print(line.rstrip())
    print(MOCK_BODIES)
    i = E_SRC.index('lif_llid_reg_off(')
    s0 = E_SRC.rfind('\n\n', 0, i) + 2
    print(E_SRC[s0:E_SRC.index('\n}\n', s0) + 3])
    for sig, src in (
        ('static inline bool epon_subblock_ready(', E_SRC),
        ('static void epon_init_lif(', E_SRC),
        ('static void epon_init_xpcstx_10g(', E_SRC),
        ('void bcm6856_pon_epon_set_laser_gate(', E_SRC),
        ('static void serdes_set_laser_oe_locked(', S_SRC),
    ):
        print(fn_body(src, sig))
    print(C_MAIN)

if __name__ == "__main__":
    main()
