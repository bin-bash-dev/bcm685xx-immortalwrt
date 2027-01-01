#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

src = Path('feeds/bcm685xx/bcm6856-pon/kmod/bcm6856_pon_epon.c').read_text()

def extract(name):
    begin = re.search(r'^static [^\n]*\b' + name + r'\(', src, re.M).start()
    end = src.index('\n}', begin) + 2
    return src[begin:end]

prefix = r'''
#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int32_t s32;
#define BIT(n) (1U << (n))
#define max_t(t,a,b) ((t)(a)>(t)(b)?(t)(a):(t)(b))
#define min_t(t,a,b) ((t)(a)<(t)(b)?(t)(a):(t)(b))
#define dev_info(d,...) printf(__VA_ARGS__)
#define dev_info_once dev_info
#define dev_warn_ratelimited dev_info
enum { BCM685XX_PON_SOC_6856, BCM685XX_PON_SOC_6858 };
enum { BCM6856_PON_MODE_EPON=1, BCM6856_PON_MODE_EPON_D10G=2 };
enum { PON_STATE_E1=1, PON_STATE_E2=2, BCM6856_MAX_LLIDS=32 };
struct soc { u32 soc_id, epon_rst_xif; };
struct bcm6856_pon_dev {
    u8 *epon_top;
    struct soc *soc;
    struct { bool mac_clocked, serdes_pll_lock; } serdes;
    struct { bool los; } bob;
    struct {
        bool mac_regs_safe, hw_active, us_fec_active, llid_registered[32];
        u32 hw_mode, mpcp_contention_streak, local_mpcp_tq, laser_inhibit_mask;
    } mac;
    bool stopping, laser_tx_allow, o7_emergency_stop, sym;
    u8 epon_disc_llid_idx, state;
    u16 epon_disc_g_len, epon_disc_sync_t;
    u32 tx_mpcp;
};
static u32 mem[0x4000 / 4];
static int sends, writes, result;
static bool is_tewa=true;
#define of_machine_is_compatible(name) is_tewa
#define pon_epon_10g_is_sym(p) ((p)->sym)
#define readl(addr) (*(u32 *)(addr))
#define writel(x,addr) do { writes++; *(u32 *)(addr)=(x); } while(0)
#define get_random_u32() 79U
#define bcm6856_pon_set_state_locked(p,s,r) ((p)->state=(s))
static int epon_send_register_req(struct bcm6856_pon_dev *p, u8 q, u8 flag) {
    assert(q==0 && flag==1); p->tx_mpcp++; sends++; return result;
}
'''
regs = [s for s in src.splitlines() if re.match(r'#define (EPON_|EPN_|LIF_|XIF_)', s) and not s.endswith('\\')]
names = 'epon_rst_xif_bit epon_top_clk_ready epon_regs_safe epon_subblock_ready epon_is_bcm6858 epon_is_10g_sym tewa_asym epn_reg_mid epn_disc_gnt_ovr_hd_off epn_dn_disc_seed_off epn_dn_disc_size_off epn_l2s_que_empty_off epn_l1s_que_empty_off epon_set_idle_overhead epon_queue_discovery_locked'
tests = r'''
#define REG(x) mem[(x)/4]
#define try_send() epon_queue_discovery_locked(&p, 123480U)
#define refuse(c) do { struct bcm6856_pon_dev p = good; c; try_send(); assert(!sends && !writes); } while(0)
int main(void) {
    struct soc soc = { BCM685XX_PON_SOC_6856, BIT(5) };
    struct bcm6856_pon_dev good = { .epon_top=(u8*)mem, .soc=&soc, .serdes={1,1},
        .mac={.mac_regs_safe=1, .hw_active=1, .hw_mode=BCM6856_PON_MODE_EPON_D10G},
        .state=PON_STATE_E1, .laser_tx_allow=1, .epon_disc_g_len=12500, .epon_disc_sync_t=32 };
    struct bcm6856_pon_dev p=good;
    REG(4)=0xa7; REG(0x1278)=1; REG(0x12c0)=1; REG(0x294c)=123456;
    epon_set_idle_overhead(&p, 32, 32, 32, false);
    assert(REG(0x2860)==64 && REG(0x1898)==0x4000a0 && REG(0x189c)==64 && REG(0x18b4)==68);
    assert(REG(0x10fc)==0x440044 && REG(0x111c)==96 && REG(0x1128)==154);
    epon_set_idle_overhead(&p, 32, 32, 32, true);
    assert(REG(0x285c)==64 && REG(0x10e8)==0x600060 && REG(4)==0xa7);
    writes=0; refuse(p.stopping=1); refuse(p.mac.mac_regs_safe=0); refuse(p.mac.hw_active=0);
    refuse(p.bob.los=1); refuse(p.o7_emergency_stop=1); refuse(p.laser_tx_allow=0);
    refuse(p.mac.laser_inhibit_mask=1); refuse(p.mac.llid_registered[0]=1);
    refuse(p.epon_disc_llid_idx=32); refuse(p.epon_disc_g_len=139);
    refuse(p.serdes.mac_clocked=0); refuse(p.serdes.serdes_pll_lock=0);
    refuse(p.mac.mpcp_contention_streak=4);
    refuse(REG(4)=0xa6); refuse(REG(4)=0xa5); refuse(REG(4)=0x87); REG(4)=0xa7;
    refuse(REG(0x1278)=0); REG(0x1278)=1; refuse(REG(0x12c0)=0); REG(0x12c0)=1;
    result=-1; try_send(); assert(sends==1 && p.state==1 && !p.mac.mpcp_contention_streak);
    result=0; try_send(); assert(sends==2 && p.state==2 && p.mac.mpcp_contention_streak==1);
    assert(REG(0x1120)==((79U*140U)&0xfffU) && p.mac.local_mpcp_tq==123456);
    is_tewa=false; assert(!tewa_asym(&good)); is_tewa=true;
    p=good; p.sym=1; REG(0x1898)=0; epon_set_idle_overhead(&p, 32,32,32,false);
    assert(!REG(0x1898) && REG(0x111c)==98);
    p=good; p.mac.hw_mode=BCM6856_PON_MODE_EPON; epon_set_idle_overhead(&p,32,32,32,false);
    assert(!REG(0x1898) && REG(0x111c)==96);
    puts("PASS: stock timings, 18 inhibited cases, failed/successful TX, non-target modes");
}
'''
source = '\n'.join([prefix, *regs, *(extract(n) for n in names.split()), tests])

fd, binary = tempfile.mkstemp(suffix=".exe" if os.name == "nt" else "")
os.close(fd)
try:
    cc = sys.argv[1:] or ['cc']
    subprocess.run(cc + ['-std=gnu11', '-Wall', '-Werror', '-x', 'c', '-', '-o', binary],
                   input=source.encode(), check=True)
    subprocess.run([binary], check=True)
finally:
    Path(binary).unlink(missing_ok=True)
