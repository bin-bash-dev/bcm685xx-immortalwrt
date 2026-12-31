#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Verify pure-crysister upstream drivers/DTS/XRDP/microcode are unmodified and
the ONLY feed change is our single ucode TDMA-apply patch."""

import subprocess
from pathlib import Path


def read(path):
    return Path(path).read_text(encoding='utf-8')


def git_clean(cwd, paths):
    p = subprocess.run(['git', '-C', cwd, 'diff', '--quiet', 'HEAD', '--'] + paths,
                       capture_output=True, text=True)
    assert p.returncode == 0, f'unexpected local modifications in {cwd}: {paths}\n{p.stdout}\n{p.stderr}'


def main():
    dts_path = 'target/linux/bcmbca/dts/bcm6856-tianyi-tewa-1108v.dts'
    dts = read(dts_path)
    for tok in ('brcm,los-gpio-is-sd;', 'brcm,i2c-rx-los-is-sd;', 'brcm,lbe-active-low;',
                'tx-power-gpios = <&gpio0 12 GPIO_ACTIVE_HIGH>;', 'label = "loader";', 'label = "image";'):
        assert tok in dts, f'DTS missing {tok}'
    git_clean('.', [dts_path, 'target/linux/bcmbca/image/Makefile',
                    'target/linux/bcmbca/base-files/lib/upgrade',
                    'target/linux/bcmbca/base-files/lib/preinit/79_ubi_rootfs_data',
                    'target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp'])

    feed = 'feeds/bcm685xx'
    git_clean(feed, [
        'bcm6856-pon/kmod',
        'bcm6856-pon/src',
        'bcm6856-pon/Makefile',
        'bcm6856-rnr-offload',
    ])

    # Across the ENTIRE feed repo, the ONLY tracked modification must be pon.uc.
    changed = subprocess.run(['git', '-C', feed, 'diff', '--name-only', 'HEAD'],
                             capture_output=True, text=True, check=True).stdout.split()
    assert changed == ['bcm6856-pon/files/usr/share/ucode/bcm6856/pon.uc'], \
        f'expected only pon.uc modified in feed, got: {changed}'

    main_c = read(f'{feed}/bcm6856-pon/kmod/bcm6856_pon_main.c')
    # Guard for BCM68580-only 0x80170000 MMIO (fixes sync external abort on BCM68560).
    assert 'pon->soc->soc_id == BCM685XX_PON_SOC_6858' in main_c
    assert 'pon->soc->soc_id != BCM685XX_PON_SOC_6858' in main_c
    assert 'lbe_active_low=' in main_c and 'los_gpio_is_sd=' in main_c and 'i2c_rx_los_is_sd=' in main_c

    epon = read(f'{feed}/bcm6856-pon/kmod/bcm6856_pon_epon.c')
    assert 'rst &= ~epon_rst_xpcstx_bit(pon);' in epon

    uc = read(f'{feed}/bcm6856-pon/files/usr/share/ucode/bcm6856/pon.uc')
    assert 'keep_synced_auto' not in uc and '--boot-sync' not in uc

    print('[OK] 100% pure crysister kernel drivers, XRDP, DTS & microcode; only ucode TDMA patch applied')


if __name__ == '__main__':
    main()
