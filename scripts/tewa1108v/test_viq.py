#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

xr = Path('target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp')
main = (xr / 'bcm6856_xrdp_main.c').read_text()
hdr = (xr / 'bcm6856_xrdp.h').read_text()
configure = main.split('static int bcm6856_do_pon_configure(', 1)[1].split('\n}', 1)[0]
layout = configure[configure.index('const bool tewa_ep10g'):configure.index('struct bcm6856_xrdp_priv *priv;')]
setup = configure[configure.index('/* 5. Keep one descriptor'):configure.index('/* 6. Populate Core')]
regs = '\n'.join(line for line in hdr.splitlines() if line.startswith('#define BCM6856_DSPTCHR_')
                 and not line.endswith('\\'))
assert configure.count('cohr0 = readl_relaxed(') == 1
assert setup.index('cohr0 = readl_relaxed(') < setup.index('if (tewa_ep10g)')
assert '(excl_viq << 8)' in configure and 'tewa_ep10g ? 0x00000100U' in configure

source = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
#define BIT(n) (1U << (n))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof(*(a)))
#define readl_relaxed(addr) (*(u32 *)(addr))
#define writel_relaxed(val,addr) (*(u32 *)(addr)=(val))
#define wmb() ((void)0)
#define udelay(us) ((void)0)
#define dev_warn(...) ((void)0)
#define of_machine_is_compatible(name) (board && !strcmp(name, "tianyi,tewa-1108v"))
#define BCM6856_XRDP_PON_EPON10G 1
''' + regs + r'''
static u32 words[0x4000 / 4];
#define REG(x) words[BCM6856_DSPTCHR_##x / 4]
static void run(bool board, int mode, bool preallocated)
{
    ''' + layout + r'''
    unsigned char *disp = (unsigned char *)words;
    u32 v, i, cohr0, qdes6, qdes_excl;
    const bool active = board && mode == 1;
    const u32 second = active ? 7 : 13;
    const u32 mask = BIT(6) | BIT(second);
    memset(words, 0, sizeof(words));
    REG(Q_COHRENCY(0)) = 0xbaad5eed;
    REG(Q_LIMITS(6)) = 0x47100120;
    REG(Q_LIMITS(second)) = 0x9c800123;
    REG(MASK_MSK_Q(2)) = BIT(0);
    REG(MASK_DLY_Q) = BIT(2);
    REG(VQ_EN) = BIT(13) | BIT(0);
    REG(FLLDES_HEAD) = 3; REG(FLLDES_TAIL) = 8; REG(FLLDES_BUFAVAIL) = 5;
    REG(BDRAM_NEXT(3)) = 4 << 2; REG(BDRAM_NEXT(4)) = 5 << 2;
    if (preallocated) { REG(QDES_HEAD(6)) = 9; REG(QDES_HEAD(second)) = 10; }
    ''' + setup + r'''
    assert(REG(Q_COHRENCY(6)) == 0xbaad5eed && REG(Q_COHRENCY(second)) == 0xbaad5eed);
    assert(REG(Q_COHRENCY(active ? 13 : 7)) == 0);
    assert(REG(Q_LIMITS(6)) == (active ? 0x471023ffU : 0x43a1U));
    assert(REG(Q_LIMITS(second)) == (active ? 0x9c8043ffU : 0x13a1U));
    assert(REG(MASK_MSK_Q(2)) == (mask | 1) && !REG(MASK_MSK_Q(3)));
    assert(REG(MASK_DLY_Q) == (mask | 4) && !REG(MASK_NON_DLY_Q));
    assert(REG(VQ_EN) == (mask | 1));
    assert(REG(CRDT_CFG(6)) == 0x2002d && REG(CRDT_CFG(second)) == 0x3002d);
    assert(REG(FLLDES_BFOUT) == (preallocated ? 0 : 2));
    assert(REG(QDES_HEAD(second)) == (preallocated ? 10 : 4));
}
int main(void)
{
    for (int i=0; i<8; i++) run(i&1, (i>>1)&1, i&4);
    puts("PASS: VIQ selection, coherency, live grants, masks and FLL allocation (8 combinations)");
}
'''

fd, binary = tempfile.mkstemp(suffix=".exe" if os.name == "nt" else "")
os.close(fd)
try:
    cc = sys.argv[1:] or ['cc']
    subprocess.run(cc + ['-std=gnu11', '-Wall', '-Werror', '-x', 'c', '-', '-o', binary],
                   input=source.encode(), check=True)
    subprocess.run([binary], check=True)
finally:
    Path(binary).unlink(missing_ok=True)
