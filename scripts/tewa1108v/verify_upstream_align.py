#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Verify pure-crysister upstream drivers/DTS/microcode and only approved patches."""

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
                    'target/linux/bcmbca/base-files/lib/preinit/79_ubi_rootfs_data'])

    # TEWA VIQ6/7, Core 1 control isolation and WAN admission.
    xr_dir = 'target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp'
    changed_xr = subprocess.run(['git', 'diff', '--name-only', 'HEAD', '--', xr_dir],
                                capture_output=True, text=True, check=True).stdout.split()
    expected_xr = [f'{xr_dir}/{name}' for name in (
        'bcm6856_debug.c', 'bcm6856_xrdp.h', 'bcm6856_xrdp_main.c')]
    assert sorted(changed_xr) == expected_xr, f'unexpected XRDP changes: {changed_xr}'
    xrdp = read(f'{xr_dir}/bcm6856_xrdp_main.c')
    assert xrdp.count('u8 q = bcm6856_c1_skb_queue(port, skb);') == 2
    assert 'WRITE_ONCE(priv->tewa_c1_split, tewa_ep10g);' in xrdp
    assert 'tewa_pon_backpressure(port, wan_tcont)' in xrdp
    assert 'tewa_tx_progress(priv, c.tx_ddrpkt + c.tx_srampkt)' in xrdp
    assert 'align = tewa_align_frame(port, skb);' in xrdp and 'skb_put_padto(skb, skb->len + 1U)' in xrdp
    assert xrdp.count('bcm6856_pon_rx_clock_init(rxw, tewa_ep10g);') == 1
    assert xrdp.count('rxw + BCM6856_BBH_RX_PM_NOSBPMSBN)') == 1
    assert 'bcm6856_c1_tx_show' in read(f'{xr_dir}/bcm6856_debug.c')
    assert 'TEWA EPON10G XRDP: VIQ6/7 v3 queue+mask config active; upstream 5713092 TX fix' in xrdp
    assert 'BCM6856_BBH_TX_WAN_STSRNRCFG_1(i)' in read(f'{xr_dir}/bcm6856_xrdp.h')
    assert 'BCM6856_BBH_TX_WAN_STSRNRCFG_1(i)' in xrdp
    assert '(v & 0xfff00000U) | (8U << 10) | 0x3ffU' in xrdp
    assert 'BCM6856_DSPTCHR_MASK_MSK_Q(i)' in xrdp

    # Only the exact patch targets may differ from the pinned feed.
    feed = 'feeds/bcm685xx'
    git_clean(feed, [
        'bcm6856-pon/src',
        ':(exclude)bcm6856-pon/src/bcm6856_oam.c',
        'bcm6856-pon/Makefile',
        'bcm6856-rnr-offload',
    ])
    changed = subprocess.run(['git', '-C', feed, 'diff', '--name-only', 'HEAD'],
                             capture_output=True, text=True, check=True).stdout.split()
    expected_changed = sorted([
        'bcm6856-pon/files/usr/share/ucode/bcm6856/pon.uc',
        'bcm6856-pon/kmod/bcm6856_pon_epon.c',
        'bcm6856-pon/kmod/bcm6856_pon.h',
        'bcm6856-pon/kmod/bcm6856_pon_main.c',
        'bcm6856-pon/src/bcm6856_oam.c',
    ])
    assert sorted(changed) == expected_changed, f'unexpected feed changes: {changed}'

    main_c = read(f'{feed}/bcm6856-pon/kmod/bcm6856_pon_main.c')
    assert 'if (soc->soc_id == BCM685XX_PON_SOC_6856)' in main_c
    assert 'readl(pon->bbh_rx_wan + 0x100U)' not in main_c
    assert 'bcm6856_xrdp_pon_get_stats(&brx_in, NULL, NULL, NULL)' in main_c
    assert 'if (soc->soc_id == BCM685XX_PON_SOC_6858)' in main_c
    assert 'lbe_active_low=' in main_c and 'los_gpio_is_sd=' in main_c and 'i2c_rx_los_is_sd=' in main_c

    epon = read(f'{feed}/bcm6856-pon/kmod/bcm6856_pon_epon.c')
    levels = epon.split('int bcm6856_pon_epon_queue_show(', 1)[1].split('\n}', 1)[0]
    assert 'bcm6856_pon_epon_queue_show(pon, buf, n)' in main_c
    assert 'epon_subblock_ready(pon, EPON_RST_EPN_N)' in levels and 'PON_STATE_E3' in levels
    assert levels.count('readl(') == 6 and 'writel' not in levels and 'read_stat' not in levels
    assert 'tewa_l1_empty=' in levels and 'tewa_l2_empty=' in levels
    assert 'rst &= ~epon_rst_xpcstx_bit(pon);' in epon
    assert 'TEWA EPON10G ASYM discovery: immediate REGISTER_REQ, live MPCP timestamp, full-window slot offset' in epon
    assert 'slot_tq = 42U + sync_t + 66U;' in epon
    assert 'gate_off = ((get_random_u32() % slots) * slot_tq) & 0x0fffU;' in epon
    body = epon.split('static void epon_queue_discovery_locked(', 1)[1].split('\n}', 1)[0]
    calls = ' '.join(epon.split())
    assert calls.count('epon_send_register_req(pon,') == 2
    assert calls.count('epon_send_register_req(pon, llid_idx, 1U)') == 1
    assert calls.count('epon_send_register_req(pon, llid_idx, MPCP_REG_FLAG_DEREG)') == 1
    assert 'epon_queue_discovery_locked(pon, get_unaligned_be32(data + 21));' in epon
    assert 'epon_queue_discovery_locked(pon, 0);' in epon
    assert 'len < 29U || g_len < 108U + sync_t' in epon
    seed = body.index('writel(gate_off,')
    for condition in ('pon->stopping', '!epon_regs_safe(pon)', '!pon->mac.hw_active',
                      'pon->bob.los', 'pon->o7_emergency_stop', '!pon->laser_tx_allow',
                      'pon->mac.laser_inhibit_mask', 'pon->mac.llid_registered[llid_idx]',
                      '!epon_subblock_ready(pon, EPON_RST_EPN_N)',
                      '!(l2e & BIT(llid_idx)) || !(l1s & BIT(llid_idx))',
                      '!slots || !epon_subblock_ready(pon, epon_rst_xif_bit(pon) | EPON_RST_LIF_N)'):
        assert 'return;' in body[body.index(condition):seed], condition
    assert seed < body.index('epon_send_register_req(pon,')
    assert 'TEWA EPON egress: epn=' in epon and 'TEWA EPON discovery busy:' in epon
    assert 'if (tewa_asym(pon) && epon_subblock_ready(pon, EPON_RST_LIF_N))' in epon
    assert 'pon->mac.local_mpcp_tq = readl(pon->epon_top + XIF_MPCP_TIME);' in epon
    assert '#define LIF_FEC_INIT_IDLE\t\t(LIF_OFF + 0x09cU)' in epon
    assert 'writel((on_total << 16) | (off_tq | 0x80U),' in epon
    assert 'writel(on_total, pon->epon_top + LIF_FEC_INIT_IDLE);' in epon
    assert 'writel(on_total + 4U, pon->epon_top + LIF_SEC_UP_MPCP_OFF);' in epon
    assert 'TEWA EPON LIF idle timing: burst_on=%u off_idle=0x%08x mpcp_off=%u' in epon

    oam = read(f'{feed}/bcm6856-pon/src/bcm6856_oam.c')
    for marker in ('tewa_1108v()', 'st->ctc_version == 0x30u',
                   'body[0] == 0x02u', 'body[2] == 16u',
                   'reply_slot = ctc_request ? (body[1] ^ 1u) : body[1]',
                   'st->last_churn_key_idx = reply_slot & 0x01u;',
                   'pdu[pos++] = reply_slot;', 'ctc30=%u bytes=%u',
                   'kidx != tx[23] || mode != 3u || klen != 9u',
                   'mode != 1u || klen != 16u || memcmp(&tx[24], key, 16u)'):
        assert marker in oam, marker

    rnr_dir = f'{feed}/bcm6856-rnr-offload/runner'
    for asm_name, markers in (
            ('rnr_host_bridge.S', ('tx_ring_send_epon_ghost',)),
            ('rnr_natc_fastpath.S', ('tx_ring_send_epon_ghost',)),
            ('rnr_worker.S', ('fp_c1_wan_epon_ghost', 'txq_wan_epon_ghost'))):
        asm = read(f'{rnr_dir}/{asm_name}')
        for marker in markers:
            assert marker in asm, f'{asm_name} missing upstream EPON Ghost Report path {marker}'
        assert 'cmd=0x04' in asm and '0x80000000' in asm, f'{asm_name} missing Ghost Report command/valid bit'

    uc = read(f'{feed}/bcm6856-pon/files/usr/share/ucode/bcm6856/pon.uc')
    assert 'keep_synced_auto' not in uc and '--boot-sync' not in uc

    print('[OK] Upstream RNR Ghost-Report microcode pure; approved patches only: XRDP VIQ6/7 v3 and C1 LAN split/WAN admission, WAN RX clock and shared PM counters, TQ tail and passive EPN levels, TDMA apply safety, 10G/1G asym discovery timing, TEWA CTC wire format')


if __name__ == '__main__':
    main()
