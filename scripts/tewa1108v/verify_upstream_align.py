#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Verify crysister upstream-native laser/LOS/XRDP safety invariants and the
only two approved local patches (stock NGPON align B1/B2/B3 + TDMA apply).
Run with cwd = openwrt source tree after patches are applied."""

import subprocess
from pathlib import Path


def read(path):
    return Path(path).read_text(encoding='utf-8')


def git_clean(cwd, paths):
    p = subprocess.run(['git', '-C', cwd, 'diff', '--quiet', 'HEAD', '--'] + paths,
                       capture_output=True, text=True)
    assert p.returncode == 0, f'unexpected local modifications in {cwd}: {paths}\n{p.stdout}\n{p.stderr}'


def assert_in_order(text, items, label):
    pos = -1
    for item in items:
        pos = text.find(item, pos + 1)
        assert pos != -1, f'{label}: missing or out-of-order token {item!r}'


def main():
    # 1. DTS keeps factory-verified polarity flags and original flash layout;
    #    DTS, image Makefile, upgrade & preinit scripts are 100% upstream crysister.
    dts_path = 'target/linux/bcmbca/dts/bcm6856-tianyi-tewa-1108v.dts'
    dts = read(dts_path)
    for tok in ('brcm,los-gpio-is-sd;', 'brcm,i2c-rx-los-is-sd;', 'brcm,lbe-active-low;',
                'tx-power-gpios = <&gpio0 12 GPIO_ACTIVE_HIGH>;', 'label = "loader";', 'label = "image";'):
        assert tok in dts, f'DTS missing {tok}'
    git_clean('.', [dts_path, 'target/linux/bcmbca/image/Makefile',
                    'target/linux/bcmbca/base-files/lib/upgrade',
                    'target/linux/bcmbca/base-files/lib/preinit/79_ubi_rootfs_data',
                    'target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp'])

    # 2. XRDP is pure upstream VIQ6/VIQ13 (with upstream-native D1/D2 stock values).
    xrdp = read('target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp/bcm6856_xrdp_main.c')
    assert 'is_epon ? 0x00110100U : 0x00300003U' in xrdp
    assert '0x00002020U, rxw + BCM6856_BBH_RX_SDMACFG' in xrdp

    # 3. Laser gate & BoB paths in feed must be pure upstream (root-cause fix lives there).
    feed = 'feeds/bcm685xx'
    git_clean(feed, [
        'bcm6856-pon/kmod/bcm6856_pon_epon.c',
        'bcm6856-pon/kmod/bcm6856_pon_bob.c',
        'bcm6856-pon/kmod/bcm6856_pon_serdes.c',
        'bcm6856-pon/kmod/bcm6856_pon_main.c',
        'bcm6856-pon/kmod/bcm6856_pon.h',
        'bcm6856-rnr-offload/runner',
    ])

    # Prove ONLY our two approved files differ anywhere in the entire feed repo.
    changed = subprocess.run(['git', '-C', feed, 'diff', '--name-only', 'HEAD'],
                             capture_output=True, text=True, check=True).stdout.split()
    assert sorted(changed) == sorted([
        'bcm6856-pon/kmod/bcm6856_pon_ngpon.c',
        'bcm6856-pon/files/usr/share/ucode/bcm6856/pon.uc',
    ]), f'unexpected changed files in feed: {changed}'

    serdes = read(f'{feed}/bcm6856-pon/kmod/bcm6856_pon_serdes.c')
    i = serdes.index('static inline u32 serdes_force_lbe_off_val(')
    fn = serdes[i:i+320]
    assert 'pon->lbe_active_low ?' in fn and '(WAN_FORCE_LBE_EN | WAN_FORCE_LBE_VAL)' in fn
    assert 'if (pon->lbe_active_low && serdes_misc3_is_gpon_ngpon(v))' in serdes

    epon = read(f'{feed}/bcm6856-pon/kmod/bcm6856_pon_epon.c')
    assert 'rst &= ~epon_rst_xpcstx_bit(pon);' in epon, 'XPCSTX must stay in reset on 10G/1G Asym'
    i = epon.index('static void epon_init_lif(')
    lif_init = epon[i:i+1800]
    assert 'LIF_CTL_RXBITFLIP | LIF_CTL_PPSCLKRBC | LIF_CTL_LASEREN' in lif_init
    assert 'LIF_CTL_TXLASERON |' not in lif_init and '| LIF_CTL_TXLASERON;' not in lif_init

    bob = read(f'{feed}/bcm6856-pon/kmod/bcm6856_pon_bob.c')
    assert 'pon->lbe_active_low = true;' in bob
    assert 'pon->los_gpio_is_sd = true;' in bob and 'pon->i2c_rx_los_is_sd = true;' in bob
    i = bob.index('int bcm6856_pon_bob_set_tx_allow(')
    allow_fn = bob[i:i+5200]
    assert_in_order(allow_fn, [
        'bcm6856_pon_bob_check_interlocks(pon, &reason)',
        'bcm6856_pon_serdes_set_laser_oe(pon, true)',
        'bob_write_runtime_password(pon)',
        'v & ~GN28L97B_P80_ROGUE_INHIBIT',
        'v & ~GN28L97B_STATUS_SOFT_TX_DIS',
        'gpiod_set_value_cansleep(pon->tx_power_gpio, 1)',
        'pon->laser_tx_allow = true;',
        'bcm6856_pon_bob_check_interlocks(pon, &reason)',
    ], 'upstream set_tx_allow safe release order')

    # 4. B1/B2/B3 patch applied inside ngpon_hw_init and enter_o7_locked.
    ng = read(f'{feed}/bcm6856-pon/kmod/bcm6856_pon_ngpon.c')
    assert 'writel(0xda62U, pon->ngpon + NGPON_RX_LAST_FLOW);' in ng
    assert 'writel(0x0000ffffU, pon->ngpon + NGPON_RX_PROP_IDLE_PORTID);' not in ng
    assert 'tewa_pon_pool_guard' not in ng
    h = ng[ng.index('static int ngpon_hw_init('):]
    h = h[:h.index('\n}\n')]
    assert h.count('NGPON_RX_RCVRCFG_TMF_EN') == 2
    assert 'writel(NGPON_RX_PLOAM_FILT_EN, pon->ngpon + NGPON_RX_PLOAM_TRFC(0));' in h
    assert 'writel(NGPON_RX_PLOAM_FILT_EN | 0x3feU, pon->ngpon + NGPON_RX_PLOAM_TRFC(1));' in h
    assert 'writel(0U, pon->ngpon + NGPON_RX_PLP2_BCST(0));' in h
    o = ng[ng.index('void bcm6856_pon_ngpon_enter_o7_locked('):]
    o = o[:o.index('\n}\n')]
    assert 'NGPON_RX_RCVRCFG_TMF_EN' in o
    assert 'writel(NGPON_RX_PLOAM_FILT_EN, pon->ngpon + NGPON_RX_PLOAM_TRFC(0));' in o
    assert 'writel(0U, pon->ngpon + NGPON_RX_PLP2_BCST(0));' in o

    uc = read(f'{feed}/bcm6856-pon/files/usr/share/ucode/bcm6856/pon.uc')
    assert 'keep_synced_auto' not in uc

    print('[OK] Upstream crysister laser/LOS/XRDP native invariants intact; only B1/B2/B3 and tdma-apply patches present')


if __name__ == '__main__':
    main()
