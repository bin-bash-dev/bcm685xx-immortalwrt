#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the actual BBH RX clock setup and clear-on-read accounting, without a device."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


xr = Path('target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp')
header = (xr / 'bcm6856_xrdp.h').read_text(encoding='utf-8')
main = (xr / 'bcm6856_xrdp_main.c').read_text(encoding='utf-8')
pon = Path('feeds/bcm685xx/bcm6856-pon/kmod/bcm6856_pon_main.c').read_text(encoding='utf-8')


def function(text, name):
    start = re.search(r'^(?:static|void) .*?\b' + name + r'\(', text, re.M).start()
    return text[start:text.index('\n}', start) + 2] + '\n'


configure = function(main, 'bcm6856_do_pon_configure')
assert ('const bool tewa_ep10g = mode == BCM6856_XRDP_PON_EPON10G && '
        'of_machine_is_compatible("tianyi,tewa-1108v");') in ' '.join(configure.split())
assert configure.index('writel_relaxed(0x0fU, rxw + BCM6856_BBH_RX_SBPMCFG)') < configure.index(
    'bcm6856_pon_rx_clock_init(rxw, tewa_ep10g)') < configure.index(
    'writel_relaxed(0x3U, rxw + BCM6856_BBH_RX_ENABLE)')
assert 'BCM6856_BBH_RX_CLK_GATE' not in configure
assert main.count('rxw + BCM6856_BBH_RX_PM_INPKT)') == 1
status = function(pon, 'mac_status_show')
assert 'pon->bbh_rx_wan + 0x100' not in status
read_in = status[status.index('u32 brx_in'):status.index('n += sysfs_emit_at', status.index('u32 brx_in'))]
defines = '\n'.join(line for line in header.splitlines() if re.match(
    r'#define BCM6856_(XRDP_(SBPM|BBH_[RT]X_WAN)\b|BBH_RX_(PM_|CLK_|ENABLE)|BBH_TX_DBG_|SBPM_(ISR|GL_BAC))', line))
counters = header[header.index('struct bcm6856_pon_bbh_cnts {'):header.index('struct bcm6856_port {')]

source = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
typedef uint64_t u64;
#define __iomem
#define BIT(n) (1U << (n))
#define GENMASK(h,l) ((~0U << (l)) & (~0U >> (31 - (h))))
#define READ_ONCE(x) (x)
#define unlikely(x) (x)
''' + defines + '\n' + counters + r'''
struct bcm6856_xrdp_priv {
    void *xrdp;
    bool tewa_c1_split;
    struct bcm6856_pon_bbh_cnts pon_bbh;
};
static u32 regs[0x100000 / 4];
static struct bcm6856_xrdp_priv device = { .xrdp = regs, .tewa_c1_split = true };
static struct bcm6856_xrdp_priv *g_bcm6856_xrdp_reg_priv = &device;
static unsigned int writes, pm_reads;
static bool locked;
#define spin_lock_irqsave(l, f) do { assert(!locked); (f) = 0; locked = true; } while (0)
#define spin_unlock_irqrestore(l, f) do { assert(locked && !(f)); locked = false; } while (0)
#define RX(off) regs[(0x95800 + (off)) / 4]
#define SB(off) regs[(0x99000 + (off)) / 4]

static u32 readl_relaxed(u32 *p)
{
    u32 value = *p;
    if (p >= &RX(0x100) && p <= &RX(0x148)) {
        assert(locked);
        *p = 0;
        pm_reads += p == &RX(0x124);
    }
    return value;
}

static void writel_relaxed(u32 value, u32 *p)
{
    assert(p == &RX(0x78) && !locked);
    *p = value;
    writes++;
}
'''
for suffix in ('sbpm', 'bbh_rx_wan', 'bbh_tx_wan'):
    source += function(header, 'bcm6856_' + suffix + '_regs')
for suffix in ('pon_rx_clock_init', 'pon_sample_bbh_locked', 'pon_sample_bbh_counters', 'do_pon_get_stats'):
    source += function(main, 'bcm6856_' + suffix)
source += r'''
#define bcm6856_xrdp_pon_get_stats bcm6856_do_pon_get_stats
static u32 status_in(void)
{
    struct { void *bbh_rx_wan; } p = { &RX(0) }, *pon = &p;
''' + read_in + r'''
    return brx_in;
}

static void test_clock(void)
{
    void *rxw = bcm6856_bbh_rx_wan_regs(&device);
    RX(0x78) = 0xffffffffU;
    bcm6856_pon_rx_clock_init(rxw, false);
    assert(writes == 1 && RX(0x78) == 0);
    for (u32 i = 0; i < 1024; ++i) {
        /* Both bypass states, all old timers and keep-alive states. */
        u32 old = (i & 1) | ((i >> 1) << 8) | ((i & 7) << 20) | ((i & 255) << 24);
        RX(0x78) = old;
        bcm6856_pon_rx_clock_init(rxw, true);
        assert(RX(0x78) == ((old & 0xff700000U) | 0x0001c800U));
        assert(writes == i + 2);
    }
}

static void test_counters(void)
{
    struct bcm6856_pon_bbh_cnts c;
    u32 accepted = 0, dropped = 0, in, no, bac, isr, crc, prev_crc = 0;
    unsigned int rows = 0;
    RX(0x3c) = 3;
    RX(0x78) = 0x0001c800U;
    device.tewa_c1_split = false;
    RX(0x124) = 2;
    bcm6856_pon_sample_bbh_counters(&device, &c);
    assert(c.rx_nosbpmsbn == 2 && !c.first_nosbpm);
    device.tewa_c1_split = true;
    device.pon_bbh = (struct bcm6856_pon_bbh_cnts){0};
    RX(0x13c) = 1;
    while (scanf("%u%u%u%u%u", &in, &no, &bac, &isr, &crc) == 5) {
        u32 previous = pm_reads;
        RX(0x100) = in - accepted;
        RX(0x124) = no - dropped;
        RX(0x114) = crc - prev_crc;
        SB(0x98) = bac;
        SB(0x200) = isr;
        /* Either reader can run first; neither steals a clear-on-read delta. */
        if (rows & 1) assert(status_in() == in);
        bcm6856_pon_sample_bbh_counters(&device, &c);
        if (!(rows & 1)) assert(status_in() == in);
        assert(!locked && pm_reads == previous + 2);
        assert(c.rx_inpkt == in && c.rx_nosbpmsbn == no && c.rx_crcerror == crc);
        assert(c.rx_nosbpmsbn_ploam == 1);
        if (!dropped && no) {
            assert(c.first_nosbpm == no && c.first_inpkt == in);
            assert(c.first_bac == bac && c.first_isr == isr);
            assert(c.first_clk == RX(0x78) && c.first_enable == RX(0x3c));
        }
        if (!no) assert(!c.first_nosbpm);
        accepted = in; dropped = no; prev_crc = crc; rows++;
    }
    assert(rows && feof(stdin));
    if (dropped) {
        u32 first = c.first_nosbpm, first_bac = c.first_bac;
        SB(0x98) = 255; RX(0x124) = 7; RX(0x100) = 1;
        assert(status_in() == accepted + 1);
        bcm6856_pon_sample_bbh_counters(&device, &c);
        assert(c.first_nosbpm == first && c.first_bac == first_bac);
        assert(c.rx_nosbpmsbn == dropped + 7);
    }
    assert(writes == 1025 && !locked);
    printf("[OK] WAN RX clock, single-owner PM: %u samples, accepted=%u nosbpm=%u\n",
           rows, accepted, dropped);
}

int main(void)
{
    test_clock();
    test_counters();
    return 0;
}
'''

# Cumulative INPKT, NOSBPM, GL_BAC, ISR and BBH CRC. No device identifiers.
fixtures = [b'14491 0 112 0 1798928\n144973 0 113 0 3813140\n',
            b'75070 573355 96 0 3323203\n75070 573358 96 0 3323203\n75070 573361 96 0 3323203\n']
cc = sys.argv[1:]
if cc[:1] == ['--replay']:
    fixtures.append(sys.stdin.buffer.read())
    cc = cc[1:]
fd, filename = tempfile.mkstemp(suffix='.exe' if os.name == 'nt' else '')
os.close(fd)
try:
    subprocess.run((cc or ['cc']) + ['-std=gnu11', '-Wall', '-Werror', '-x', 'c', '-', '-o', filename],
                   input=source.encode(), check=True)
    for fixture in fixtures:
        subprocess.run([filename], input=fixture, check=True)
finally:
    Path(filename).unlink(missing_ok=True)
