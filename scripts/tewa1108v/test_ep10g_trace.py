#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Host MMIO trace equivalence test: v8 golden EPON config vs self-contained patch."""

from pathlib import Path

DRIVER = Path("target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp/bcm6856_xrdp_main.c")
V8_GOLDEN = 'static bool tewa_cfe_viq13_idle(void __iomem *disp)\n{\n\tu32 i, head;\n\n\tif ((readl(disp + BCM6856_DSPTCHR_VQ_EN) & BIT(13)) ||\n\t    readl(disp + BCM6856_DSPTCHR_CRDT_CFG(13)) != 0x0003002dU ||\n\t    readl(disp + BCM6856_DSPTCHR_CRDT_CFG(7)) != 0x0003001fU ||\n\t    readl(disp + BCM6856_DSPTCHR_Q_LIMITS(13)) != 0x000013a1U ||\n\t    readl(disp + BCM6856_DSPTCHR_Q_COHRENCY(13)) != 0x400U ||\n\t    (readl(disp + BCM6856_DSPTCHR_Q_DEST) & BIT(13)) ||\n\t    !(readl(disp + BCM6856_DSPTCHR_MASK_DLY_Q) & BIT(13)) ||\n\t    (readl(disp + BCM6856_DSPTCHR_MASK_NON_DLY_Q) & BIT(13)))\n\t\treturn false;\n\thead = readl(disp + BCM6856_DSPTCHR_QDES_HEAD(13));\n\tif (head != 13U || readl(disp + BCM6856_DSPTCHR_QDES_TAIL(13)) != head ||\n\t    readl(disp + BCM6856_DSPTCHR_QDES_HEAD(13) + 4) !=\n\t    readl(disp + BCM6856_DSPTCHR_QDES_HEAD(13) + 8))\n\t\treturn false;\n\tfor (i = 0; i < 8; i++)\n\t\tif (readl(disp + BCM6856_DSPTCHR_MASK_MSK_Q(i)) & BIT(13))\n\t\t\treturn false;\n\treturn (readl(disp + BCM6856_DSPTCHR_MASK_MSK_Q(1)) & 0x3fU) == 0x3fU;\n}\n\nstruct tewa_rx_sample {\n\tu32 lim6, lim7, lim13, bbh_credit, rx_en, vq_en;\n};\n\nstatic void tewa_rx_sample_read(struct tewa_rx_sample *s,\n\t\t\t\tvoid __iomem *disp, void __iomem *rxw)\n{\n\ts->rx_en = readl(rxw + BCM6856_BBH_RX_ENABLE);\n\ts->vq_en = readl(disp + BCM6856_DSPTCHR_VQ_EN);\n\ts->lim6 = readl(disp + BCM6856_DSPTCHR_Q_LIMITS(6));\n\ts->lim7 = readl(disp + BCM6856_DSPTCHR_Q_LIMITS(7));\n\ts->lim13 = readl(disp + BCM6856_DSPTCHR_Q_LIMITS(13));\n\ts->bbh_credit = readl(rxw + BCM6856_BBH_RX_DBG_CREDITCNT);\n}\n\nstatic u32 tewa_wan_exclqcfg(bool is_epon, bool tewa_ep10g)\n{\n\tif (!is_epon)\n\t\treturn 0x00300003U;\n\treturn tewa_ep10g ? 0x00000100U : 0x00010100U;\n}\n\nstatic bool tewa_keep_rx_credits(const struct tewa_rx_sample *s,\n\t\t\t\t void __iomem *disp, void __iomem *rxw)\n{\n\tu32 q, head, avail, entered;\n\n\tif (s->rx_en || (s->vq_en & (BIT(6) | BIT(7))) ||\n\t    (s->lim6 & 0x000fffffU) != 0x23ffU || s->lim7 != 0x000043ffU ||\n\t    s->bbh_credit != 16U ||\n\t    readl(rxw + BCM6856_BBH_RX_MACMODE) != 3U ||\n\t    readl(rxw + BCM6856_BBH_RX_DISPVIQ) != 0x0706U ||\n\t    readl(rxw + BCM6856_BBH_RX_EXCLQCFG) != 0x0100U ||\n\t    readl(disp + BCM6856_DSPTCHR_CRDT_CFG(6)) != 0x0002002dU ||\n\t    readl(disp + BCM6856_DSPTCHR_CRDT_CFG(7)) != 0x0003002dU)\n\t\treturn false;\n\n\tavail = readl(disp + BCM6856_DSPTCHR_FLLDES_BUFAVAIL);\n\tif (!avail || avail >= 1024U || readl(disp + 0x4d4) > readl(disp + 0x4d0))\n\t\treturn false;\n\n\tfor (q = 6; q <= 7; q++) {\n\t\thead = readl(disp + BCM6856_DSPTCHR_QDES_HEAD(q));\n\t\tentered = readl(disp + BCM6856_DSPTCHR_QDES_HEAD(q) + 8);\n\t\tif (!head || head != readl(disp + BCM6856_DSPTCHR_QDES_TAIL(q)) ||\n\t\t    entered != readl(disp + BCM6856_DSPTCHR_QDES_HEAD(q) + 4))\n\t\t\treturn false;\n\n\t\t/* LIM6[31:20] counts grants, not the remaining BBH balance.\n\t\t * After 507 frames: 523 granted - 507 consumed = 16 held.\n\t\t */\n\t\tif (q == 6 && (s->lim6 >> 20) !=\n\t\t    ((entered + s->bbh_credit) & 0xfffU))\n\t\t\treturn false;\n\t}\n\treturn readl(rxw + BCM6856_BBH_RX_DBG_CREDITCNT) == s->bbh_credit;\n}\n\nstatic bool tewa_sdma1_wan_in_slot6(u32 src0, u32 src6, u32 wr0, u32 wr6)\n{\n\treturn src0 == 0x2e1fU && src6 == 0x2dU && wr0 == 5U && wr6 == 32U;\n}\n\nint bcm6856_xrdp_pon_configure(enum bcm6856_xrdp_pon_mode mode, bool enable)\n{\n\tconst bool xgpon = mode == BCM6856_XRDP_PON_XGPON;\n\tconst bool tewa_ep10g = mode == BCM6856_XRDP_PON_EPON10G &&\n\t\tof_machine_is_compatible("tianyi,tewa-1108v");\n\tconst bool ordered_rx = xgpon || tewa_ep10g;\n\tu32 excl_q = 7U, wan_mask = BIT(6) | BIT(7);\n\tstruct tewa_rx_sample samples[5] = {};\n\tbool keep_credits = false, keep_slot6 = false;\n\tu32 src0 = 0, src6 = 0, wr0 = 0, wr6 = 0;\n\tstruct bcm6856_xrdp_priv *priv;\n\tstruct bcm6856_port *pon_port;\n\tvoid __iomem *rxw, *txw, *txl, *dma1, *sdma1, *disp;\n\tbool is_epon;\n\tu32 i, v, cohr0, crdt0, qdes6, qdes_excl, macmode_val;\n\n\tif (enable &&\n\t    mode != BCM6856_XRDP_PON_GPON &&\n\t    mode != BCM6856_XRDP_PON_XGPON &&\n\t    mode != BCM6856_XRDP_PON_EPON1G &&\n\t    mode != BCM6856_XRDP_PON_EPON10G)\n\t\treturn -EINVAL;\n\n\tmutex_lock(&bcm6856_offload_lock);\n\tpriv = g_bcm6856_xrdp_priv;\n\tif (!priv || !priv->xrdp || !priv->bbh || READ_ONCE(priv->stopping)) {\n\t\tmutex_unlock(&bcm6856_offload_lock);\n\t\treturn -ENODEV;\n\t}\n\n\trxw = bcm6856_bbh_rx_wan_regs(priv);\n\ttxw = bcm6856_bbh_tx_wan_regs(priv);\n\ttxl = priv->xrdp + BCM6856_XRDP_BBH_TX_LAN;\n\tdma1 = bcm6856_dma1_regs(priv);\n\tsdma1 = bcm6856_sdma1_regs(priv);\n\tdisp = bcm6856_dsptchr_regs(priv);\n\tif (enable && mode == BCM6856_XRDP_PON_XGPON) {\n\t\tdev_info(priv->dev,\n\t\t\t "PON pre-config VQ=%08x DLY=%08x NDL=%08x LIM6=%08x LIM7=%08x LIM13=%08x CRDT7=%08x CRDT13=%08x\\n",\n\t\t\t readl_relaxed(disp + BCM6856_DSPTCHR_VQ_EN),\n\t\t\t readl_relaxed(disp + BCM6856_DSPTCHR_MASK_DLY_Q),\n\t\t\t readl_relaxed(disp + BCM6856_DSPTCHR_MASK_NON_DLY_Q),\n\t\t\t readl_relaxed(disp + BCM6856_DSPTCHR_Q_LIMITS(6)),\n\t\t\t readl_relaxed(disp + BCM6856_DSPTCHR_Q_LIMITS(7)),\n\t\t\t readl_relaxed(disp + BCM6856_DSPTCHR_Q_LIMITS(13)),\n\t\t\t readl_relaxed(disp + BCM6856_DSPTCHR_CRDT_CFG(7)),\n\t\t\t readl_relaxed(disp + BCM6856_DSPTCHR_CRDT_CFG(13)));\n\t}\n\tpon_port = priv->ports[BCM6856_PORT_PON];\n\n\tmutex_lock(&priv->state_lock);\n\tspin_lock_bh(&priv->hw_lock);\n\tspin_lock(&priv->tx_lock);\n\n\tif (priv->pon_configured && priv->pon_mode == BCM6856_XRDP_PON_XGPON &&\n\t    readl(rxw + BCM6856_BBH_RX_DISPVIQ) == 0x0d06U) {\n\t\twritel(0U, rxw + BCM6856_BBH_RX_ENABLE);\n\t\tv = readl(disp + BCM6856_DSPTCHR_VQ_EN);\n\t\twritel(v & ~(BIT(6) | BIT(13)), disp + BCM6856_DSPTCHR_VQ_EN);\n\t\tv = readl(disp + BCM6856_DSPTCHR_MASK_MSK_Q(1));\n\t\twritel(v & ~BIT(13), disp + BCM6856_DSPTCHR_MASK_MSK_Q(1));\n\t}\n\n\tif (!enable || mode == BCM6856_XRDP_PON_NONE) {\n\t\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_ENABLE);\n\t\twmb();\n\n\t\t/* RMW DSPTCHR VQ_EN bits 6 & 7 ONLY (zero touch to LAN VIQ 0..5) */\n\t\tv = readl_relaxed(disp + BCM6856_DSPTCHR_VQ_EN);\n\t\twritel_relaxed(v & ~(BIT(6) | BIT(7)),\n\t\t\t       disp + BCM6856_DSPTCHR_VQ_EN);\n\n\t\tbcm6856_pon_tx_cfg_writeb_locked(priv, 8U, 0U);\n\t\tbcm6856_pon_tx_cfg_writeb_locked(priv, 3U, 0U);\n\t\tbcm6856_pon_tx_cfg_writeb_locked(priv, 7U, 0U);\n\t\twmb();\n\n\t\tWRITE_ONCE(priv->pon_tx_en, false);\n\t\tWRITE_ONCE(priv->pon_mode, BCM6856_XRDP_PON_NONE);\n\t\tWRITE_ONCE(priv->pon_configured, false);\n\t\tif (pon_port) {\n\t\t\tWRITE_ONCE(pon_port->link, 0);\n\t\t\tpon_port->speed = SPEED_UNKNOWN;\n\t\t\tpon_port->duplex = DUPLEX_UNKNOWN;\n\t\t}\n\t\tspin_unlock(&priv->tx_lock);\n\t\tspin_unlock_bh(&priv->hw_lock);\n\n\t\tif (pon_port && pon_port->ndev && netif_carrier_ok(pon_port->ndev))\n\t\t\tnetif_carrier_off(pon_port->ndev);\n\t\tbcm6856_rx_engine_update_locked(priv);\n\t\tmutex_unlock(&priv->state_lock);\n\t\tmutex_unlock(&bcm6856_offload_lock);\n\t\treturn 0;\n\t}\n\n\tis_epon = (mode == BCM6856_XRDP_PON_EPON1G ||\n\t\t   mode == BCM6856_XRDP_PON_EPON10G);\n\n\t/* 1. Disable BBH_RX_WAN and pulse soft resets on WAN blocks ONLY */\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_ENABLE);\n\twmb();\n\tif (ordered_rx) {\n\t\tv = readl(disp + BCM6856_DSPTCHR_VQ_EN);\n\t\tif (v & (BIT(6) | BIT(7)))\n\t\t\twritel(v & ~(BIT(6) | BIT(7)), disp + BCM6856_DSPTCHR_VQ_EN);\n\t\ttewa_rx_sample_read(&samples[0], disp, rxw);\n\t}\n\tif (tewa_ep10g && !priv->pon_tx_en)\n\t\tkeep_credits = tewa_keep_rx_credits(&samples[0], disp, rxw);\n\tif (!keep_credits)\n\t\twritel_relaxed(0x000000ffU, rxw + BCM6856_BBH_RX_RXRSTRST);\n\twritel_relaxed(0x00007fffU, txw + BCM6856_BBH_TX_TXRSTCMD);\n\twritel_relaxed(0x0000ffffU, dma1 + BCM6856_DMA_PTRRST);\n\twritel_relaxed(0x0000ffffU, sdma1 + BCM6856_DMA_PTRRST);\n\twmb();\n\tudelay(10);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_RXRSTRST);\n\twritel_relaxed(0U, txw + BCM6856_BBH_TX_TXRSTCMD);\n\twritel_relaxed(0U, dma1 + BCM6856_DMA_PTRRST);\n\twritel_relaxed(0U, sdma1 + BCM6856_DMA_PTRRST);\n\twmb();\n\tif (ordered_rx)\n\t\ttewa_rx_sample_read(&samples[1], disp, rxw);\n\n\t/* 2. Configure dedicated DDR DMA1 (0x82d99c00) & PSRAM SDMA1 (0x82d9a400) */\n\twritel_relaxed(0U, dma1 + BCM6856_DMA_NUM_OF_WRITES(0));\n\twritel_relaxed(30U, dma1 + BCM6856_DMA_NUM_OF_READS(0));\n\twritel_relaxed((6U << 8) | 8U, dma1 + BCM6856_DMA_U_THRESH(0));\n\twritel_relaxed((8U << 4) | 4U, dma1 + BCM6856_DMA_PRI(0));\n\twritel_relaxed(0x2e00U, dma1 + BCM6856_DMA_PERIPH_SOURCE(0));\n\twritel_relaxed((1U << 8) | 1U, dma1 + BCM6856_DMA_WEIGHT(0));\n\twritel_relaxed(0x10U, dma1 + BCM6856_DMA_MAX_OTF);\n\n\tif (tewa_ep10g) {\n\t\tsrc0 = readl(sdma1 + BCM6856_DMA_PERIPH_SOURCE(0));\n\t\tsrc6 = readl(sdma1 + BCM6856_DMA_PERIPH_SOURCE(6));\n\t\twr0 = readl(sdma1 + BCM6856_DMA_NUM_OF_WRITES(0));\n\t\twr6 = readl(sdma1 + BCM6856_DMA_NUM_OF_WRITES(6));\n\t\tkeep_slot6 = tewa_sdma1_wan_in_slot6(src0, src6, wr0, wr6);\n\t}\n\tif (!keep_slot6)\n\t\twritel_relaxed(32U, sdma1 + BCM6856_DMA_NUM_OF_WRITES(0));\n\twritel_relaxed(30U, sdma1 + BCM6856_DMA_NUM_OF_READS(0));\n\tif (!keep_slot6)\n\t\twritel_relaxed((6U << 8) | 8U, sdma1 + BCM6856_DMA_U_THRESH(0));\n\twritel_relaxed((8U << 4) | 4U, sdma1 + BCM6856_DMA_PRI(0));\n\tif (!keep_slot6)\n\t\twritel_relaxed(0x2e2dU, sdma1 + BCM6856_DMA_PERIPH_SOURCE(0));\n\twritel_relaxed((1U << 8) | 1U, sdma1 + BCM6856_DMA_WEIGHT(0));\n\twritel_relaxed(0x08U, sdma1 + BCM6856_DMA_MAX_OTF);\n\n\t/* 3. Configure BBH_TX_WAN (0x82d92000) */\n\twritel_relaxed((u32)mode, txw + BCM6856_BBH_TX_MACTYPE);\n\twritel_relaxed(0x17301614U, txw + BCM6856_BBH_TX_BBCFG_1);\n\twritel_relaxed(0x00000000U, txw + BCM6856_BBH_TX_BBCFG_2);\n\twritel_relaxed(readl_relaxed(txl + BCM6856_BBH_TX_DDR_CFG),\n\t\t       txw + BCM6856_BBH_TX_DDR_CFG);\n\twritel_relaxed(0x03470346U, txw + BCM6856_BBH_TX_RNRCFG_1(0));\n\twritel_relaxed(0x03470346U, txw + BCM6856_BBH_TX_RNRCFG_1(1));\n\twritel_relaxed(0x000f0340U, txw + BCM6856_BBH_TX_RNRCFG_2(0));\n\twritel_relaxed(0x000f0340U, txw + BCM6856_BBH_TX_RNRCFG_2(1));\n\twritel_relaxed(is_epon ? 0x01100780U : 0x00100780U,\n\t\t       txw + BCM6856_BBH_TX_DMACFG);\n\twritel_relaxed(is_epon ? 0x01080780U : 0x00080780U,\n\t\t       txw + BCM6856_BBH_TX_SDMACFG);\n\twritel_relaxed(readl_relaxed(txl + BCM6856_BBH_TX_SBPMCFG) & ~0x3U,\n\t\t       txw + BCM6856_BBH_TX_SBPMCFG);\n\tif (priv->fpm_phys) {\n\t\twritel_relaxed(lower_32_bits(priv->fpm_phys),\n\t\t\t       txw + BCM6856_BBH_TX_DDRTMBASEL0);\n\t\twritel_relaxed(lower_32_bits(priv->fpm_phys),\n\t\t\t       txw + BCM6856_BBH_TX_DDRTMBASEL1);\n\t\twritel_relaxed(upper_32_bits(priv->fpm_phys),\n\t\t\t       txw + BCM6856_BBH_TX_DDRTMBASEH0);\n\t\twritel_relaxed(upper_32_bits(priv->fpm_phys),\n\t\t\t       txw + BCM6856_BBH_TX_DDRTMBASEH1);\n\t} else {\n\t\twritel_relaxed(readl_relaxed(txl + BCM6856_BBH_TX_DDRTMBASEL0),\n\t\t\t       txw + BCM6856_BBH_TX_DDRTMBASEL0);\n\t\twritel_relaxed(readl_relaxed(txl + BCM6856_BBH_TX_DDRTMBASEL1),\n\t\t\t       txw + BCM6856_BBH_TX_DDRTMBASEL1);\n\t\twritel_relaxed(readl_relaxed(txl + BCM6856_BBH_TX_DDRTMBASEH0),\n\t\t\t       txw + BCM6856_BBH_TX_DDRTMBASEH0);\n\t\twritel_relaxed(readl_relaxed(txl + BCM6856_BBH_TX_DDRTMBASEH1),\n\t\t\t       txw + BCM6856_BBH_TX_DDRTMBASEH1);\n\t}\n\twritel_relaxed(0x12047c5eU, txw + BCM6856_BBH_TX_DFIFOCTRL);\n\twritel_relaxed(0x00000001U, txw + BCM6856_BBH_TX_ARB_CFG);\n\twritel_relaxed(0x00000000U, txw + BCM6856_BBH_TX_BBROUTE);\n\twritel_relaxed(0xffffffffU, txw + BCM6856_BBH_TX_PERQTASK);\n\twritel_relaxed(0x00000000U, txw + BCM6856_BBH_TX_CLK_GATE);\n\n\t/* Program 40 WAN PD FIFOs (20 paired registers, total <= 256 internal PDs) */\n\tfor (i = 0; i < 20U; i++) {\n\t\tu32 q0 = i * 2U;\n\t\tu32 q1 = q0 + 1U;\n\t\tu32 b0 = 0, b1 = 0, s0 = 0, s1 = 0;\n\n\t\tif (mode == BCM6856_XRDP_PON_EPON10G) {\n\t\t\tif (q0 < 16U) {\n\t\t\t\tb0 = q0 * 16U;\n\t\t\t\ts0 = 15U;\n\t\t\t}\n\t\t\tif (q1 < 16U) {\n\t\t\t\tb1 = q1 * 16U;\n\t\t\t\ts1 = 15U;\n\t\t\t}\n\t\t} else if (mode == BCM6856_XRDP_PON_EPON1G) {\n\t\t\tif (q0 < 16U) {\n\t\t\t\tb0 = q0 * 6U;\n\t\t\t\ts0 = 5U;\n\t\t\t}\n\t\t\tif (q1 < 16U) {\n\t\t\t\tb1 = q1 * 6U;\n\t\t\t\ts1 = 5U;\n\t\t\t}\n\t\t} else {\n\t\t\t/* GPON / XG-PON1: 40 T-CONTs x 6 PDs = 240 <= 256 */\n\t\t\tb0 = q0 * 6U;\n\t\t\ts0 = 5U;\n\t\t\tb1 = q1 * 6U;\n\t\t\ts1 = 5U;\n\t\t}\n\t\twritel_relaxed(0U, txw + BCM6856_BBH_TX_Q2RNR(i));\n\t\twritel_relaxed((b1 << 16) | b0,\n\t\t\t       txw + BCM6856_BBH_TX_WAN_PDBASE(i));\n\t\twritel_relaxed((s1 << 16) | s0,\n\t\t\t       txw + BCM6856_BBH_TX_WAN_PDSIZE(i));\n\t\twritel_relaxed(0U, txw + BCM6856_BBH_TX_WAN_PDWKUPH(i));\n\t\twritel_relaxed(0x0fff0fffU,\n\t\t\t       txw + BCM6856_BBH_TX_WAN_PD_BYTE_TH(i));\n\t}\n\twritel_relaxed(0U, txw + BCM6856_BBH_TX_WAN_PD_BYTE_TH_EN);\n\twritel_relaxed(1U, txw + BCM6856_BBH_TX_WAN_PDEMPTY);\n\twritel_relaxed(is_epon ? BIT(3) : 0U, txw + BCM6856_BBH_TX_WAN_EPNCFG);\n\twritel_relaxed(0U, txw + BCM6856_BBH_TX_WAN_TS);\n\twritel_relaxed(BCM6856_PON_MAX_MTU, txw + BCM6856_BBH_TX_WAN_MAXWLEN);\n\n\t/* Seed clean default Ethernet FLOW2PORT table (flows 0..255) */\n\tfor (i = 0; i < BCM6856_PON_MAX_FLOWS; i++)\n\t\twritel_relaxed(BIT(26) | (i << 18) | BIT(16),\n\t\t\t       txw + BCM6856_BBH_TX_WAN_FLOW2PORT);\n\n\t/* 4. Configure BBH_RX_WAN (0x82d95800) */\n\tswitch (mode) {\n\tcase BCM6856_XRDP_PON_GPON:\n\t\tmacmode_val = 0U;\n\t\tbreak;\n\tcase BCM6856_XRDP_PON_XGPON:\n\t\tmacmode_val = 2U;\n\t\tbreak;\n\tcase BCM6856_XRDP_PON_EPON1G:\n\t\tmacmode_val = 1U;\n\t\tbreak;\n\tcase BCM6856_XRDP_PON_EPON10G:\n\t\tmacmode_val = 3U;\n\t\tbreak;\n\tdefault:\n\t\tmacmode_val = 0U;\n\t\tbreak;\n\t}\n\twritel_relaxed(0x00301216U, rxw + BCM6856_BBH_RX_BBCFG);\n\tif (xgpon && tewa_cfe_viq13_idle(disp)) {\n\t\texcl_q = 13U;\n\t\twan_mask = BIT(6) | BIT(13);\n\t}\n\twritel_relaxed((excl_q << 8) | 6U, rxw + BCM6856_BBH_RX_DISPVIQ);\n\twritel_relaxed(is_epon ? 0x88080000U : 0U,\n\t\t       rxw + BCM6856_BBH_RX_PATTERNDATALSB);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_PATTERNDATAMSB);\n\twritel_relaxed(is_epon ? 0xfffe0000U : 0U,\n\t\t       rxw + BCM6856_BBH_RX_PATTERNMASKLSB);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_PATTERNMASKMSB);\n\t/*\n\t * Stock rdpa.ko bbh_rx_cfg(6) sets EXC_EN (BIT(20)) on WAN channel 6\n\t * before data_path_init_fiber enables PLOAM_EN (BIT0),\n\t * USER_PRIORITY3_EN (BIT1) and DISABLE_NORMAL_CHECK (BIT21).\n\t */\n\twritel_relaxed(tewa_wan_exclqcfg(is_epon, tewa_ep10g),\n\t\t       rxw + BCM6856_BBH_RX_EXCLQCFG);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_SDMAADDR);\n\t/* Stock _data_path_init ch6 SDMA entry {0x00,0x20,0x16} -> SDMACFG=0x2020 */\n\twritel_relaxed(0x00002020U, rxw + BCM6856_BBH_RX_SDMACFG);\n\twritel_relaxed(0x60600e40U, rxw + BCM6856_BBH_RX_MINPKT0);\n\twritel_relaxed(0x07bc07d0U, rxw + BCM6856_BBH_RX_MAXPKT0);\n\twritel_relaxed(0x00000000U, rxw + BCM6856_BBH_RX_MAXPKT1);\n\twritel_relaxed(BCM6856_BBH_RX_HDR_OFF, rxw + BCM6856_BBH_RX_SOPOFFSET);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_FLOWCTRL);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_CRCOMITDIS);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_G9991EN);\n\twritel_relaxed(0xffU, rxw + BCM6856_BBH_RX_PERFLOWTH);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_PERFLOWSETS);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_MINPKTSEL0);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_MINPKTSEL1);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_MAXPKTSEL0);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_MAXPKTSEL1);\n\twritel_relaxed(macmode_val, rxw + BCM6856_BBH_RX_MACMODE);\n\twritel_relaxed(0x0fU, rxw + BCM6856_BBH_RX_SBPMCFG);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_NONETH);\n\twritel_relaxed(0U, rxw + BCM6856_BBH_RX_CLK_GATE);\n\n\t/* 5. DSPTCHR (0x82d80000) WAN VIQ delta ONLY (zero touch to VIQ 0..5!) */\n\tcohr0 = readl_relaxed(disp + BCM6856_DSPTCHR_Q_COHRENCY(0));\n\tcrdt0 = readl_relaxed(disp + BCM6856_DSPTCHR_CRDT_CFG(0));\n\tif ((!readl_relaxed(disp + BCM6856_DSPTCHR_QDES_HEAD(6)) &&\n\t     !readl_relaxed(disp + BCM6856_DSPTCHR_QDES_TAIL(6))) ||\n\t    (!readl_relaxed(disp + BCM6856_DSPTCHR_QDES_HEAD(excl_q)) &&\n\t     !readl_relaxed(disp + BCM6856_DSPTCHR_QDES_TAIL(excl_q)))) {\n\t\t/*\n\t\t * Momentarily mask LAN DSPTCHR_VQ_EN bits 0..5 and quiesce\n\t\t * before popping shared FLLDES_HEAD/FLLDES_BFOUT.\n\t\t */\n\t\tu32 saved_vq_en = readl_relaxed(disp + BCM6856_DSPTCHR_VQ_EN);\n\n\t\twritel_relaxed(saved_vq_en & ~0x3fU,\n\t\t\t       disp + BCM6856_DSPTCHR_VQ_EN);\n\t\twmb();\n\t\tudelay(20);\n\n\t\tfor (i = 6U; i <= (excl_q == 7U ? 7U : 6U); i++) {\n\t\t\tu32 qh = readl_relaxed(disp + BCM6856_DSPTCHR_QDES_HEAD(i));\n\t\t\tu32 qt = readl_relaxed(disp + BCM6856_DSPTCHR_QDES_TAIL(i));\n\n\t\t\tif (!qh && !qt) {\n\t\t\t\tu32 avail = readl_relaxed(disp + BCM6856_DSPTCHR_FLLDES_BUFAVAIL);\n\t\t\t\tu32 fhead = readl_relaxed(disp + BCM6856_DSPTCHR_FLLDES_HEAD) & 0x3ffU;\n\t\t\t\tu32 ftail = readl_relaxed(disp + BCM6856_DSPTCHR_FLLDES_TAIL) & 0x3ffU;\n\n\t\t\t\tif (avail >= 4U && fhead != ftail) {\n\t\t\t\t\tu32 next = (readl_relaxed(disp + BCM6856_DSPTCHR_BDRAM_NEXT(fhead)) >> 2) & 0x3ffU;\n\t\t\t\t\tu32 bfout = readl_relaxed(disp + BCM6856_DSPTCHR_FLLDES_BFOUT);\n\n\t\t\t\t\twritel_relaxed(fhead, disp + BCM6856_DSPTCHR_QDES_HEAD(i));\n\t\t\t\t\twritel_relaxed(fhead, disp + BCM6856_DSPTCHR_QDES_TAIL(i));\n\t\t\t\t\twritel_relaxed(next, disp + BCM6856_DSPTCHR_FLLDES_HEAD);\n\t\t\t\t\twritel_relaxed(bfout + 1U, disp + BCM6856_DSPTCHR_FLLDES_BFOUT);\n\t\t\t\t\twmb();\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\n\t\twritel_relaxed(saved_vq_en, disp + BCM6856_DSPTCHR_VQ_EN);\n\t\twmb();\n\t}\n\tqdes6 = readl_relaxed(disp + BCM6856_DSPTCHR_QDES_HEAD(6));\n\tqdes_excl = readl_relaxed(disp + BCM6856_DSPTCHR_QDES_HEAD(excl_q));\n\tif (!qdes6 || !qdes_excl)\n\t\tdev_warn(priv->dev,\n\t\t\t "DSPTCHR WAN VIQ FLL head empty (qdes6=0x%x qdes_excl=0x%x fll_avail=%u)\\n",\n\t\t\t qdes6, qdes_excl,\n\t\t\t readl_relaxed(disp + BCM6856_DSPTCHR_FLLDES_BUFAVAIL));\n\tif (ordered_rx) {\n\t\t/* [31:20] Credit 计数，[19:10] 保障上限，[9:0] 公共上限。 */\n\t\tv = readl(disp + BCM6856_DSPTCHR_Q_LIMITS(6));\n\t\twritel((v & 0xfff00000U) | (8U << 10) | 0x3ffU,\n\t\t       disp + BCM6856_DSPTCHR_Q_LIMITS(6));\n\t\tif (excl_q == 7U) {\n\t\t\tv = readl(disp + BCM6856_DSPTCHR_Q_LIMITS(7));\n\t\t\twritel((v & 0xfff00000U) | (16U << 10) | 0x3ffU,\n\t\t\t       disp + BCM6856_DSPTCHR_Q_LIMITS(7));\n\t\t}\n\t\ttewa_rx_sample_read(&samples[2], disp, rxw);\n\t} else {\n\t\twritel_relaxed((128U << 10) | 16U, disp + BCM6856_DSPTCHR_Q_LIMITS(6));\n\t\twritel_relaxed((32U << 10) | 8U, disp + BCM6856_DSPTCHR_Q_LIMITS(7));\n\t}\n\twritel_relaxed(cohr0, disp + BCM6856_DSPTCHR_Q_COHRENCY(6));\n\tif (excl_q == 7U)\n\t\twritel_relaxed(cohr0, disp + BCM6856_DSPTCHR_Q_COHRENCY(7));\n\twritel_relaxed((crdt0 & 0xffff0000U) | 0x2dU,\n\t\t       disp + BCM6856_DSPTCHR_CRDT_CFG(6));\n\t/* Channel 6: normal credit group 2, exclusive group 3. */\n\tif (excl_q == 7U)\n\t\twritel_relaxed(ordered_rx ? 0x0003002dU : ((crdt0 & 0xffff0000U) | 0x2dU),\n\t\t\t       disp + BCM6856_DSPTCHR_CRDT_CFG(7));\n\tv = readl_relaxed(disp + BCM6856_DSPTCHR_Q_DEST);\n\twritel_relaxed(v & ~wan_mask, disp + BCM6856_DSPTCHR_Q_DEST);\n\tfor (i = 0; i < 8U; i++) {\n\t\tv = readl_relaxed(disp + BCM6856_DSPTCHR_MASK_MSK_Q(i));\n\t\tif (v & 0x3fU)\n\t\t\twritel_relaxed(v | BIT(6) | ((excl_q == 7U || i == 1U) ? BIT(excl_q) : 0U),\n\t\t\t\t       disp + BCM6856_DSPTCHR_MASK_MSK_Q(i));\n\t}\n\tv = readl_relaxed(disp + BCM6856_DSPTCHR_MASK_DLY_Q);\n\tif (v & 0x3fU)\n\t\twritel_relaxed(v | BIT(6) | (excl_q == 7U ? BIT(7) : 0U),\n\t\t\t       disp + BCM6856_DSPTCHR_MASK_DLY_Q);\n\tv = readl_relaxed(disp + BCM6856_DSPTCHR_MASK_NON_DLY_Q);\n\tif (v & 0x3fU)\n\t\twritel_relaxed(v | BIT(6) | (excl_q == 7U ? BIT(7) : 0U),\n\t\t\t       disp + BCM6856_DSPTCHR_MASK_NON_DLY_Q);\n\twmb();\n\tif (!ordered_rx) {\n\t\tv = readl_relaxed(disp + BCM6856_DSPTCHR_VQ_EN);\n\t\twritel_relaxed(v | BIT(6) | BIT(7), disp + BCM6856_DSPTCHR_VQ_EN);\n\t}\n\n\t/* 6. Populate Core 0 RX_FLOW_TABLE[0..255] -> virtual_port=6 (pon0) */\n\tfor (i = 0; i < BCM6856_PON_MAX_FLOWS; i++) {\n\t\twriteb_relaxed((u8)(BCM6856_PORT_PON << 3),\n\t\t\t       priv->bbh + BCM6856_BBH_RX_FLOW_TABLE + i * 2U);\n\t\twriteb_relaxed((u8)i,\n\t\t\t       priv->bbh + BCM6856_BBH_RX_FLOW_TABLE + i * 2U + 1U);\n\t}\n\n\t/* 7. Zero WAN TX sequence/counters & write PON_TX_CFG in Core 0 (and Core 1) */\n\tfor (i = 0; i < 48U; i += 4U) {\n\t\twritel_relaxed(0U, priv->bbh + BCM6856_BBH_WAN_TX_SEQ + i);\n\t\twritel_relaxed(0U, priv->bbh + BCM6856_BBH_WAN_HOST_TX_CNT + i);\n\t\twritel_relaxed(0U, priv->bbh + BCM6856_BBH_WAN_FP_TX_CNT + i);\n\t}\n\tfor (i = 0; i < 16U; i += 4U) {\n\t\twritel_relaxed(0U, priv->bbh + BCM6856_BBH_WAN_WKUP_SCRATCH + i);\n\t\twritel_relaxed(0U, priv->bbh + BCM6856_BBH_PON_TX_CFG + i);\n\t}\n\tfor (i = 0; i < 32U; i += 4U)\n\t\twritel_relaxed(0xffffffffU,\n\t\t\t       priv->bbh + BCM6856_BBH_PON_ENCAP_MAP + i);\n\n\tpriv->pon_mode = mode;\n\tpriv->pon_def_flow = 0U;\n\tpriv->pon_def_tcont = 0U;\n\tpriv->pon_omci_flow = 0xffU;\n\tpriv->pon_omci_tcont = 0U;\n\tpriv->tx_seq[BCM6856_PORT_PON] = 0U;\n\twriteb_relaxed(0U, priv->bbh + BCM6856_BBH_HOST_TX_CNT + BCM6856_PORT_PON);\n\twriteb_relaxed(0U, priv->bbh + BCM6856_BBH_FP_TX_CNT + BCM6856_PORT_PON);\n\tWRITE_ONCE(priv->pon_tx_en, false);\n\tWRITE_ONCE(priv->pon_configured, true);\n\n\twriteb_relaxed(priv->pon_def_flow,\n\t\t       priv->bbh + BCM6856_BBH_PON_TX_CFG + 0U);\n\twriteb_relaxed(priv->pon_def_tcont,\n\t\t       priv->bbh + BCM6856_BBH_PON_TX_CFG + 1U);\n\twriteb_relaxed(priv->pon_omci_flow,\n\t\t       priv->bbh + BCM6856_BBH_PON_TX_CFG + 2U);\n\twriteb_relaxed((u8)mode,\n\t\t       priv->bbh + BCM6856_BBH_PON_TX_CFG + 3U);\n\twriteb_relaxed(xgpon && excl_q == 13U ? 13U : 0U,\n\t\t       priv->bbh + BCM6856_BBH_PON_TX_CFG + 8U);\n\twriteb_relaxed(0U, priv->bbh + BCM6856_BBH_PON_TX_CFG + 7U);\n\n\tif (priv->tx_core1_active && priv->tx_c1_mem) {\n\t\tfor (i = 0; i < 48U; i += 4U) {\n\t\t\twritel_relaxed(0U, priv->tx_c1_mem + BCM6856_C1_WAN_SEQ + i);\n\t\t\twritel_relaxed(0U, priv->tx_c1_mem + BCM6856_C1_WAN_HOST_CNT + i);\n\t\t\twritel_relaxed(0U, priv->tx_c1_mem + BCM6856_C1_WAN_FP_CNT + i);\n\t\t}\n\t\tfor (i = 0; i < 16U; i += 4U)\n\t\t\twritel_relaxed(readl_relaxed(priv->bbh + BCM6856_BBH_PON_TX_CFG + i),\n\t\t\t\t       priv->tx_c1_mem + BCM6856_C1_PON_CFG + i);\n\t}\n\n\t/* 8. Ordered modes enable BBH RX before releasing the WAN queues. */\n\twmb();\n\twritel_relaxed(0x3U, rxw + BCM6856_BBH_RX_ENABLE);\n\twmb();\n\tif (ordered_rx) {\n\t\t/* 回读同一设备，确保写入到达后再向分发器请求使能。 */\n\t\ttewa_rx_sample_read(&samples[3], disp, rxw);\n\t\tv = readl(disp + BCM6856_DSPTCHR_VQ_EN);\n\t\twritel((v & ~BIT(7)) | wan_mask, disp + BCM6856_DSPTCHR_VQ_EN);\n\t\ttewa_rx_sample_read(&samples[4], disp, rxw);\n\t}\n\n\tspin_unlock(&priv->tx_lock);\n\tspin_unlock_bh(&priv->hw_lock);\n\n\tif (tewa_ep10g)\n\t\tdev_info(priv->dev,\n\t\t\t "TEWA EPON10G RX v5: VIQ6, keep idle credits=%u slot6=%u src=%04x/%04x wr=%u/%u\\n",\n\t\t\t keep_credits ? 1U : 0U, keep_slot6 ? 1U : 0U,\n\t\t\t src0, src6, wr0, wr6);\n\tif (ordered_rx) {\n\t\tstatic const char * const phase[] = {\n\t\t\t"pre-reset", "post-reset", "post-limits", "rx-on", "viq-on"\n\t\t};\n\n\t\tfor (i = 0; i < ARRAY_SIZE(samples); i++)\n\t\t\tdev_info(priv->dev, "PON RX %s RX_EN=%08x VQ_EN=%08x "\n\t\t\t\t "LIM6=%08x LIM7=%08x LIM13=%08x BBH_CREDIT=%08x EXCL=%u\\n",\n\t\t\t\t phase[i], samples[i].rx_en, samples[i].vq_en,\n\t\t\t\t samples[i].lim6, samples[i].lim7, samples[i].lim13,\n\t\t\t\t samples[i].bbh_credit, excl_q);\n\t}\n\n\tbcm6856_rx_engine_update_locked(priv);\n\tmutex_unlock(&priv->state_lock);\n\tmutex_unlock(&bcm6856_offload_lock);\n\n\tdev_info(priv->dev,\n\t\t "XRDP PON WAN configured (mode=%u, BBH_RX/TX_WAN + DMA1/SDMA1 + DSPTCHR VIQ6/%u active)\\n",\n\t\t mode, excl_q);\n\treturn 0;\n}\n'
TXCFG_HELPER = 'static inline void bcm6856_pon_tx_cfg_writeb_locked(struct bcm6856_xrdp_priv *priv,\n\t\t\t\t\t\t    u32 off, u8 val)\n{\n\twriteb_relaxed(val, priv->bbh + BCM6856_BBH_PON_TX_CFG + off);\n\tif (priv->tx_core1_active && priv->tx_c1_mem)\n\t\twriteb_relaxed(val, priv->tx_c1_mem + BCM6856_C1_PON_CFG + off);\n}\n'
H_DEFINES = '#define BCM6856_DRV_NAME\t\t"bcm6856_xrdp"\n#define BCM6856_DRV_VERSION\t\t"1.0"\n#define BCM6856_MAX_LAN_PORTS\t\t6\t/* UNIMAC/BBH LAN indices 0..5 */\n#define BCM6856_PORT_PON\t\t6\t/* pon0: PON WAN virtual port */\n#define BCM6856_MAX_PORTS\t\t7\t/* 0..5 LAN + 6 PON WAN */\n#define BCM6856_PON_MAX_TCONTS\t\t40U\n#define BCM6856_PON_MAX_FLOWS\t\t256U\n#define BCM6856_PON_MAX_MTU\t\t2000U\t/* QinQ + PPPoE + OMCI headroom */\n#define BCM6856_ACTIVE_PORT_COUNT\t4\t/* LAN ports 0, 1, 2, 5 */\n#define BCM6856_PORT_WAN_2P5G\t\t5\t/* eth0: SGMIIPLUS2 + 2.5G PHY */\n#define BCM6856_SGMII_MDIO_ADDR\t\t6\t/* internal SGMIIPLUS2 SerDes */\n#define BCM6856_YT8821_MDIO_ADDR\t7\t/* external 2.5G PHY (YT8821C / RTL8221B) */\n#define BCM6856_EXT_PHY_MDIO_ADDR\tBCM6856_YT8821_MDIO_ADDR\n#define BCM6856_YT8821_PHY_ID\t\t0x4f51ea19U\n#define BCM6856_RTL8221B_PHY_ID_BASE\t0x001cc840U\n#define BCM6856_RTL8221B_PHY_ID_MASK\t0xfffffff0U\n#define BCM6856_YT8821_RESET_GPIO\t23U\n#define BCM6856_RNR_NUM_CORES\t\t8\n#define BCM6856_PHYS_SBPM_BUF\t\t0x82600000UL\n#define BCM6856_SIZE_SBPM_BUF\t\t0x00200000UL\n#define BCM6856_PHYS_BBH\t\t0x82c00000UL\n#define BCM6856_SIZE_BBH\t\t0x00080000UL\n#define BCM6856_PHYS_XRDP\t\t0x82d00000UL\n#define BCM6856_SIZE_XRDP\t\t0x00100000UL\n#define BCM6856_PHYS_MDIO5\t\t0xff802060UL\n#define BCM6856_SIZE_MDIO5\t\t0x00000010UL\n#define BCM6856_PHYS_MDIO5_AUX\t\t0xff85a068UL\n#define BCM6856_SIZE_MDIO5_AUX\t\t0x00000004UL\n#define BCM6856_PHYS_BPCM\t\t0xffb20100UL\n#define BCM6856_SIZE_BPCM\t\t0x00000020UL\n#define BCM6856_PHYS_GPIO\t\t0xff800500UL\n#define BCM6856_SIZE_GPIO\t\t0x00000060UL\n#define BCM6856_PHYS_QM\t\t\t0x82100000UL\n#define BCM6856_PHYS_FPM\t\t0x82a00000UL\n#define BCM6856_PHYS_CNPL\t\t0x82e48000UL\n#define BCM6856_PHYS_NATC\t\t0x82e50000UL\n#define BCM6856_DIAG_BLOCK_SIZE\t\t0x00001000UL\n#define BCM6856_BBH_TX_HDR\t\t0x0050U\t/* 32 B BE TX descriptor (legacy) */\n#define BCM6856_BBH_TX_HDR_LEN16\t0x0056U\t/* BE16 length field */\n#define BCM6856_BBH_ENCAP_TBL\t\t0x0080U\t/* 16 x 4B BE: (vlan_id<<16)|pppoe_sid */\n#define BCM6856_BBH_ENCAP_SLOTS\t\t16U\n#define BCM6856_BBH_TX_EGRESS\t\t0x00dcU\t/* BE32: 0x20 + (port << 6) */\n#define BCM6856_BBH_RX_IRQ_ITR_VAL\t0x0100U\t/* 8B-aligned BE32 1 -> UBUS_SLV_ITR BIT(0) */\n#define BCM6856_BBH_FP_DISPATCH_MASK\t0x0104U\t/* bit1=C1, bit3=C3 rx0, bit4=C4, bit5=C5, bit6=C6, bit7=C7 rx1 */\n#define BCM6856_BBH_RX_IRQ_ENABLE\t0x0108U\t/* BE32: 1=assert GIC_SPI 128 on RX */\n#define BCM6856_BBH_TAP_C3_TAIL\t\t0x1084U\n#define BCM6856_BBH_TAP_C4_TAIL\t\t0x1088U\n#define BCM6856_BBH_TAP_C5_TAIL\t\t0x108cU\n#define BCM6856_BBH_TAP_C6_TAIL\t\t0x1090U\n#define BCM6856_BBH_TAP_C7_TAIL\t\t0x1140U\t/* Core 7 RX RSS Q1 producer (0..127) */\n#define BCM6856_BBH_RX_IRQ1_ITR_VAL\t0x1148U\t/* 8B-aligned BE32 2 -> UBUS_SLV_ITR BIT(1) */\n#define BCM6856_BBH_TX_RING_MODE\t0x010cU\t/* BE32: 1=64-slot TX ring @ 0x0c00 */\n#define BCM6856_BBH_TX_RING_CONS\t0x0110U\t/* BE32: Thr 1 TX ring consumer off */\n#define BCM6856_BBH_FP_POLICY_FLAGS\t0x0114U\t/* BE32: bit0=fakeip_bypass, bit1=drop_quic, bit2=ipv6_fp, bit3=tcam_en */\n#define BCM6856_FP_POLICY_FAKEIP_BYPASS\tBIT(0)\n#define BCM6856_FP_POLICY_DROP_QUIC\tBIT(1)\n#define BCM6856_FP_POLICY_IPV6_FP\tBIT(2)\n#define BCM6856_FP_POLICY_TCAM_EN\tBIT(3)\n#define BCM6856_FP_POLICY_DEFAULT\t(BCM6856_FP_POLICY_FAKEIP_BYPASS | BCM6856_FP_POLICY_IPV6_FP)\n#define BCM6856_BBH_FP_TCAM_VERDICT_W2\t0x11e0U\t/* BE32: per-pkt RX W2 TCAM QoS/slot metadata */\n#define BCM6856_BBH_FP_TCAM_DIRECT_FLG\t0x11e4U\t/* BE32: 1=exempt current pkt from proxy guard */\n#define BCM6856_BBH_FP_STAT_TCAM_HITS\t0x11e8U\t/* BE32: Core 0 hardware TCAM hits */\n#define BCM6856_BBH_FP_STAT_TCAM_DROP\t0x11ecU\t/* BE32: Core 0 TCAM wire-speed HW drops */\n#define BCM6856_BBH_FP_STAT_TCAM_BYPASS\t0x11f0U\t/* BE32: Core 0 TCAM proxy/host bypasses */\n#define BCM6856_BBH_FP_STAT_TCAM_DIRECT\t0x11f4U\t/* BE32: Core 0 TCAM forced direct fastpath */\n#define BCM6856_BBH_FP_STAT_TCAM_QOS\t0x11f8U\t/* BE32: Core 0 TCAM QoS classifications */\n#define BCM6856_BBH_FP_TCAM_DSCP_DIRTY\t0x11fcU\t/* BE32: 1=IPv4 DSCP remarked in FP_BLK0_BUF */\n#define BCM6856_BBH_FP_TCAM_RULE_HITS\t0x1200U\t/* 512 x BE32 per-slot hardware hit counters (0x1200..0x19ff) */\n#define BCM6856_TCAM_RULE_HIT_SLOTS\t512U\n#define BCM6856_TCAM_SKB_PRIO_MAGIC\t0x6850U\n#define BCM6856_TCAM_SKB_PRIO_MASK\t0xfffffff8U\n#define BCM6856_TX_C1_NUM_QUEUES\t8U\n#define BCM6856_BBH_FP_STAT_V6_HITS\t0x0118U\t/* BE32: IPv6 NATC tbl1 HW-forwarded */\n#define BCM6856_BBH_FP_STAT_V6_MISS\t0x011cU\t/* BE32: IPv6 NATC tbl1 misses */\n#define BCM6856_BBH_FP_STAT_FAKEIP\t0x0120U\t/* BE32: Fake-IP/DNS proxy bypasses */\n#define BCM6856_BBH_FP_STAT_QUIC_DROP\t0x0124U\t/* BE32: Fake-IP UDP/443 QUIC HW drops */\n#define BCM6856_BBH_FP_STAT_VLAN\t0x0128U\t/* BE32: 802.1Q VLAN HW-forwarded pkts */\n#define BCM6856_BBH_FP_STAT_PPPOE\t0x012cU\t/* BE32: PPPoE HW-forwarded pkts */\n#define BCM6856_BBH_TX_SEQ\t\t0x0180U\t/* per-port HW completion byte */\n#define BCM6856_BBH_HOST_TX_CNT\t\t0x0188U\t/* per-port Linux TX byte */\n#define BCM6856_BBH_FP_TX_CNT\t\t0x0190U\t/* per-port Runner fastpath TX byte */\n#define BCM6856_BBH_FP_INIT_DONE\t0x0198U\t/* BE32: Thr 0 NATC io_cfg done */\n#define BCM6856_BBH_FP_ENABLE\t\t0x019cU\t/* BE32: 1=fastpath, 0=host-bridge */\n#define BCM6856_BBH_FP_STAT_HITS\t0x01a0U\t/* BE32: HW-forwarded packets */\n#define BCM6856_BBH_FP_STAT_MISS\t0x01a4U\t/* BE32: NATC lookup misses */\n#define BCM6856_BBH_FP_STAT_NONIP\t0x01a8U\t/* BE32: non-IPv4/ctrl slowpath */\n#define BCM6856_BBH_FP_STAT_TXFULL\t0x01acU\t/* BE32: BBH_TX full tail-drops */\n#define BCM6856_BBH_FP_FREE_HEAD\t0x01b0U\t/* per-port delayed SBPM-free head [0..6] */\n#define BCM6856_BBH_FP_FREE_TAIL\t0x01b8U\t/* per-port delayed SBPM-free tail [0..6] */\n#define BCM6856_BBH_FP_DRAIN_RR\t\t0x01bfU\t/* round-robin freer index (0..6) */\n#define BCM6856_BBH_PORT_SMAC_TBL\t0x0240U\t/* 8 x 8B BE egress SMAC slots (slot 6 = pon0) */\n#define BCM6856_BBH_SMAC_SLOTS\t\t8U\n#define BCM6856_BBH_FP_STAT_FREED\t0x0310U\t/* BE32: SBPM chains freed by FP */\n#define BCM6856_BBH_FP_FREE_RING\t0x0320U\t/* 7 ports x 8 slots x 4B (0x0320..0x03ff) */\n#define BCM6856_BBH_FP_FREE_SLOTS\t8U\n#define BCM6856_BBH_RX_FLOW_TABLE\t0x0400U\t/* 512 x 2B (0..255 WAN, 256..261 LAN) */\n#define BCM6856_BBH_RX_RING\t\t0x0800U\t/* 64 x 16 B BE entries */\n#define BCM6856_BBH_RX_RING_ENTRIES\t64U\n#define BCM6856_BBH_HOST_TX_RING\t0x0c00U\t/* 64 x 16 B BE host TX ring */\n#define BCM6856_BBH_HOST_TX_ENTRIES\t64U\n#define BCM6856_BBH_WAN_TX_SEQ\t\t0x1a00U\t/* 40B (+8B pad): BBH_TX_WAN HW completion seq [0..39] */\n#define BCM6856_BBH_WAN_WKUP_SCRATCH\t0x1a30U\t/* 8B: BBH_TX_WAN RNRCFG_1 tcontaddr (0x0346) */\n#define BCM6856_BBH_WAN_ABS_SCRATCH\t0x1a38U\t/* 8B: BBH_TX_WAN RNRCFG_1 skbaddr (0x0347) */\n#define BCM6856_BBH_PON_TX_CFG\t\t0x1a40U\t/* 16B: [0]=flow,[1]=tcont,[2]=omci,[3]=mode,[4]=oam_q,[5]=omci_q,[7]=flags */\n#define BCM6856_BBH_PON_ENCAP_MAP\t0x1a50U\t/* 16 x 2B: {tcont_q(u8), wan_flow(u8)} */\n#define BCM6856_BBH_WAN_HOST_TX_CNT\t0x1a80U\t/* 40B (+8B pad): per-T-CONT host TX seq */\n#define BCM6856_BBH_WAN_FP_TX_CNT\t0x1ab0U\t/* 40B (+8B pad): per-T-CONT FP TX seq */\n#define BCM6856_BBH_RX_HDR_OFF\t\t0x0012U\t/* payload offset in 1st blk */\n#define BCM6856_BBH_RX_FIRST_BYTES\t0x006eU\t/* payload bytes in 1st blk */\n#define BCM6856_RX_META_WAN\t\tBIT(31)\t/* 1 = PON WAN frame (lan=0) */\n#define BCM6856_RX_META_PLOAM\t\tBIT(27)\t/* 1 = GPON/XG-PON1 PLOAM message */\n#define BCM6856_RX_META_FLOW_SHIFT\t18U\n#define BCM6856_RX_META_FLOW_MASK\t0xffU\n#define BCM6856_RX_META_EXC\t\tBIT(0)\t/* 1 = RX_FLOW_TABLE exception (OMCI) */\n#define BCM6856_C1_WAN_SEQ\t\t0x0300U\t/* 48B mirror of Core 0 0x1a00 */\n#define BCM6856_C1_PON_CFG\t\t0x0330U\t/* 16B mirror of Core 0 0x1a40 */\n#define BCM6856_C1_WAN_HOST_CNT\t\t0x0340U\t/* 48B per-T-CONT host TX seq */\n#define BCM6856_C1_WAN_FP_CNT\t\t0x0370U\t/* 48B per-T-CONT FP TX seq */\n#define BCM6856_SBPM_BLK_SIZE\t\t0x80U\n#define BCM6856_SBPM_BN_MASK\t\t0x3fffU\n#define BCM6856_SBPM_NULL\t\t0x3fffU\n#define BCM6856_MAX_FRAME\t\t0x7ffU\t/* 2047 B hardware limit */\n#define BCM6856_RX_DMA_MAX_FRAME\t2046U\t/* 2 B align pad + 2046 B == 2048 B DDR slot */\n#define BCM6856_MAX_RX_BLOCKS\t\t32U\n#define BCM6856_XRDP_QM_DOORBELL\t0x000004U\n#define BCM6856_XRDP_RNR_REGS\t\t0x000000U /* Runner Core 0..7 regs (0x82d00000) */\n#define BCM6856_XRDP_RNR_STRIDE\t\t0x001000U\n#define BCM6856_RNR_CFG_GLOBAL_CTRL\t0x0000U\t  /* bit 0 = core enabled */\n#define BCM6856_RNR_CFG_PSRAM_CFG\t0x0044U\t  /* 0x00000826 for PSRAM DMA */\n#define BCM6856_RNR_CFG_PC_STS\t\t0x005cU\n#define BCM6856_RNR_MEM0_FLAG\t\t0x00064U  /* RNR_MEM[0][0x64] = 1 on start */\n#define BCM6856_RNR_INST0_OFF\t\t0x10000U  /* RNR_INST[0] (0x82c10000) */\n#define BCM6856_RNR_INST_WORDS\t\t8192U\t  /* 32 KiB */\n#define BCM6856_RNR_NOP\t\t\t0xfc000000U\n#define BCM6856_RNR_CNTXT0_OFF\t\t0x18000U  /* RNR_CNTXT[0] (0x82c18000) */\n#define BCM6856_RNR_CNTXT_THREADS\t16U\n#define BCM6856_RNR_CNTXT_STRIDE\t0x60U\t  /* 96 B = r8..r31 (24 x BE32) */\n#define BCM6856_XRDP_DSPTCHR\t\t0x080000U /* DSPTCHR (0x82d80000, size 0x1000) */\n#define BCM6856_XRDP_BBH_TX_LAN\t\t0x090000U /* BBH_TX_LAN (0x82d90000) */\n#define BCM6856_XRDP_BBH_TX_WAN\t\t0x092000U /* BBH_TX_WAN (0x82d92000, size 0x2000) */\n#define BCM6856_BBH_TX_MACTYPE\t\t0x0000U\n#define BCM6856_BBH_TX_BBCFG_1\t\t0x0004U\n#define BCM6856_BBH_TX_BBCFG_2\t\t0x0008U\n#define BCM6856_BBH_TX_DDR_CFG\t\t0x000cU\n#define BCM6856_BBH_TX_RNRCFG_1(i)\t(0x0010U + ((i) * 4U))\n#define BCM6856_BBH_TX_RNRCFG_2(i)\t(0x0018U + ((i) * 4U))\n#define BCM6856_BBH_TX_DMACFG\t\t0x0020U\n#define BCM6856_BBH_TX_SDMACFG\t\t0x0024U\n#define BCM6856_BBH_TX_SBPMCFG\t\t0x0028U\n#define BCM6856_BBH_TX_DDRTMBASEL0\t0x002cU\n#define BCM6856_BBH_TX_DDRTMBASEL1\t0x0030U\n#define BCM6856_BBH_TX_DDRTMBASEH0\t0x0034U\n#define BCM6856_BBH_TX_DDRTMBASEH1\t0x0038U\n#define BCM6856_BBH_TX_DFIFOCTRL\t0x003cU\n#define BCM6856_BBH_TX_ARB_CFG\t\t0x0040U\n#define BCM6856_BBH_TX_BBROUTE\t\t0x0044U\n#define BCM6856_BBH_TX_Q2RNR(i)\t\t(0x0048U + ((i) * 4U))\n#define BCM6856_BBH_TX_PERQTASK\t\t0x00a0U\n#define BCM6856_BBH_TX_TXRSTCMD\t\t0x00b0U\n#define BCM6856_BBH_TX_CLK_GATE\t\t0x00b8U\n#define BCM6856_BBH_TX_WAN_PDBASE(i)\t(0x0100U + ((i) * 4U))\n#define BCM6856_BBH_TX_WAN_PDSIZE(i)\t(0x0150U + ((i) * 4U))\n#define BCM6856_BBH_TX_WAN_PDWKUPH(i)\t(0x0200U + ((i) * 4U))\n#define BCM6856_BBH_TX_WAN_PD_BYTE_TH(i) (0x0250U + ((i) * 4U))\n#define BCM6856_BBH_TX_WAN_PD_BYTE_TH_EN 0x0300U\n#define BCM6856_BBH_TX_WAN_PDEMPTY\t0x0304U\n#define BCM6856_BBH_TX_WAN_EPNCFG\t0x0350U\n#define BCM6856_BBH_TX_WAN_FLOW2PORT\t0x0354U\n#define BCM6856_BBH_TX_WAN_TS\t\t0x0358U\n#define BCM6856_BBH_TX_WAN_MAXWLEN\t0x0360U\n#define BCM6856_BBH_TX_WAN_FLUSH\t0x0364U\n#define BCM6856_BBH_TX_DBG_SRAMPD\t0x0a00U\n#define BCM6856_BBH_TX_DBG_DDRPD\t0x0a04U\n#define BCM6856_BBH_TX_DBG_PDDROP\t0x0a08U\n#define BCM6856_BBH_TX_DBG_GETNEXTNULL\t0x0a20U\n#define BCM6856_BBH_TX_DBG_FLUSHPKTS\t0x0a24U\n#define BCM6856_BBH_TX_DBG_LENERR\t0x0a28U\n#define BCM6856_BBH_TX_DBG_SRAMPKT\t0x0a30U\n#define BCM6856_BBH_TX_DBG_DDRPKT\t0x0a34U\n#define BCM6856_BBH_TX_DBG_SRAMBYTE\t0x0a38U\n#define BCM6856_BBH_TX_DBG_DDRBYTE\t0x0a3cU\n#define BCM6856_XRDP_BBH_RX5\t\t0x095400U\n#define BCM6856_XRDP_BBH_RX_WAN\t\t0x095800U /* BBH_RX_WAN [6] (0x82d95800) */\n#define BCM6856_BBH_RX_BBCFG\t\t0x0000U\n#define BCM6856_BBH_RX_DISPVIQ\t\t0x0004U\n#define BCM6856_BBH_RX_PATTERNDATALSB\t0x0008U\n#define BCM6856_BBH_RX_PATTERNDATAMSB\t0x000cU\n#define BCM6856_BBH_RX_PATTERNMASKLSB\t0x0010U\n#define BCM6856_BBH_RX_PATTERNMASKMSB\t0x0014U\n#define BCM6856_BBH_RX_EXCLQCFG\t\t0x0018U\n#define BCM6856_BBH_RX_SDMAADDR\t\t0x001cU\n#define BCM6856_BBH_RX_SDMACFG\t\t0x0020U\n#define BCM6856_BBH_RX_MINPKT0\t\t0x0024U\n#define BCM6856_BBH_RX_MAXPKT0\t\t0x0028U\n#define BCM6856_BBH_RX_MAXPKT1\t\t0x002cU\n#define BCM6856_BBH_RX_SOPOFFSET\t0x0030U\n#define BCM6856_BBH_RX_FLOWCTRL\t\t0x0034U\n#define BCM6856_BBH_RX_CRCOMITDIS\t0x0038U\n#define BCM6856_BBH_RX_ENABLE\t\t0x003cU\n#define BCM6856_BBH_RX_G9991EN\t\t0x0040U\n#define BCM6856_BBH_RX_PERFLOWTH\t0x0044U\n#define BCM6856_BBH_RX_PERFLOWSETS\t0x0048U\n#define BCM6856_BBH_RX_MINPKTSEL0\t0x0050U\n#define BCM6856_BBH_RX_MINPKTSEL1\t0x0054U\n#define BCM6856_BBH_RX_MAXPKTSEL0\t0x0058U\n#define BCM6856_BBH_RX_MAXPKTSEL1\t0x005cU\n#define BCM6856_BBH_RX_MACMODE\t\t0x0060U\n#define BCM6856_BBH_RX_SBPMCFG\t\t0x0064U\n#define BCM6856_BBH_RX_RXRSTRST\t\t0x0068U\n#define BCM6856_BBH_RX_NONETH\t\t0x0074U\n#define BCM6856_BBH_RX_CLK_GATE\t\t0x0078U\n#define BCM6856_BBH_RX_PM_INPKT\t\t0x0100U\n#define BCM6856_BBH_RX_PM_THIRDFLOW\t0x0104U\n#define BCM6856_BBH_RX_PM_SOPASOP\t0x0108U\n#define BCM6856_BBH_RX_PM_TOOSHORT\t0x010cU\n#define BCM6856_BBH_RX_PM_TOOLONG\t0x0110U\n#define BCM6856_BBH_RX_PM_CRCERROR\t0x0114U\n#define BCM6856_BBH_RX_PM_ENCRYPTERROR\t0x0118U\n#define BCM6856_BBH_RX_PM_DISPCONG\t0x011cU\n#define BCM6856_BBH_RX_PM_NOSBPMSBN\t0x0124U\n#define BCM6856_BBH_RX_PM_NOSDMACD\t0x012cU\n#define BCM6856_BBH_RX_PM_INPLOAM\t0x0130U\n#define BCM6856_BBH_RX_PM_CRCERRORPLOAM\t0x0134U\n#define BCM6856_BBH_RX_PM_DISPCONGPLOAM\t0x0138U\n#define BCM6856_BBH_RX_PM_NOSBPMSBNPLOAM 0x013cU\n#define BCM6856_BBH_RX_PM_NOSDMACDPLOAM\t0x0140U\n#define BCM6856_BBH_RX_PM_EPONTYPERROR\t0x0144U\n#define BCM6856_BBH_RX_PM_RUNTERROR\t0x0148U\n#define BCM6856_BBH_RX_DBG_CREDITCNT\t0x0234U\n#define BCM6856_BBH_RX_DBG_SDMACNT\t0x0238U\n#define BCM6856_BBH_RX_DBG_DROPSTATUS\t0x02a4U\n#define BCM6856_DSPTCHR_VQ_EN\t\t0x0004U\n#define BCM6856_DSPTCHR_Q_LIMITS(q)\t(0x0300U + ((q) * 4U))\n#define BCM6856_DSPTCHR_Q_COHRENCY(q)\t(0x0380U + ((q) * 4U))\n#define BCM6856_DSPTCHR_CRDT_CFG(q)\t(0x0400U + ((q) * 4U))\n#define BCM6856_DSPTCHR_Q_DEST\t\t0x04c0U\n#define BCM6856_DSPTCHR_MASK_MSK_Q(rg)\t(0x0600U + ((rg) * 4U))\n#define BCM6856_DSPTCHR_MASK_DLY_Q\t0x0620U\n#define BCM6856_DSPTCHR_MASK_NON_DLY_Q\t0x0624U\n#define BCM6856_DSPTCHR_QDES_HEAD(q)\t(0x2000U + ((q) * 0x20U))\n#define BCM6856_DSPTCHR_QDES_TAIL(q)\t(0x200cU + ((q) * 0x20U))\n#define BCM6856_DSPTCHR_FLLDES_HEAD\t0x2700U\n#define BCM6856_DSPTCHR_FLLDES_BFOUT\t0x2704U\n#define BCM6856_DSPTCHR_FLLDES_BFIN\t0x2708U\n#define BCM6856_DSPTCHR_FLLDES_TAIL\t0x270cU\n#define BCM6856_DSPTCHR_FLLDES_BUFAVAIL\t0x2720U\n#define BCM6856_DSPTCHR_BDRAM_NEXT(i)\t(0x3000U + ((i) * 4U))\n#define BCM6856_XRDP_UBUS_SLV_ISR\t0x098080U\n#define BCM6856_XRDP_UBUS_SLV_ISM\t0x098084U\n#define BCM6856_XRDP_UBUS_SLV_IER\t0x098088U\n#define BCM6856_XRDP_UBUS_SLV_ITR\t0x09808cU\n#define BCM6856_XRDP_SBPM\t\t0x099000U\n#define BCM6856_XRDP_DMA1\t\t0x099c00U /* DDR DMA1 (BBH_TX_WAN) */\n#define BCM6856_XRDP_SDMA1\t\t0x09a400U /* PSRAM SDMA1 (BBH_RX/TX_WAN) */\n#define BCM6856_DMA_NUM_OF_WRITES(p)\t(0x0004U + ((p) * 4U))\n#define BCM6856_DMA_NUM_OF_READS(p)\t(0x0024U + ((p) * 4U))\n#define BCM6856_DMA_U_THRESH(p)\t\t(0x0044U + ((p) * 4U))\n#define BCM6856_DMA_PRI(p)\t\t(0x0064U + ((p) * 4U))\n#define BCM6856_DMA_PERIPH_SOURCE(p)\t(0x0084U + ((p) * 4U))\n#define BCM6856_DMA_WEIGHT(p)\t\t(0x00a4U + ((p) * 4U))\n#define BCM6856_DMA_PTRRST\t\t0x00d0U\n#define BCM6856_DMA_MAX_OTF\t\t0x00d4U\n#define BCM6856_FPM_CTL\t\t\t0x0000U\n#define BCM6856_FPM_CTL_INIT_MEM\tBIT(4)\n#define BCM6856_FPM_CTL_POOL1_EN\tBIT(16)\n#define BCM6856_FPM_INTR_MSK\t\t0x0010U\n#define BCM6856_FPM_INTR_STS\t\t0x0014U\n#define BCM6856_FPM_STAT2\t\t0x0054U\n#define BCM6856_FPM_XON_XOFF\t\t0x00c0U\n#define BCM6856_FPM_ALLOC_POOL2\t\t0x0408U\t/* 2048B (4 x 512B chunks) */\n#define BCM6856_FPM_MIN_POOL_SIZE\t(32U * 1024U * 1024U)\n#define BCM6856_FPM_CHUNK_SIZE\t\t512U\n#define BCM6856_XRDP_UNIMAC_CONF\t0x0a0000U /* stride 0x1000 */\n#define BCM6856_XRDP_UNIMAC_MIB\t\t0x0a8000U /* stride 0x0400 */\n#define BCM6856_XRDP_UNIMAC_TOP\t\t0x0aa000U /* stride 0x0400 */\n#define BCM6856_XRDP_QEGPHY_CTRL\t0x0b2208U\n#define BCM6856_XRDP_SGMII_BASE\t\t0x0b2280U\n#define BCM6856_SBPM_ALLOC\t\t0x004U\n#define BCM6856_SBPM_ALLOC_STAT\t\t0x008U\n#define BCM6856_SBPM_LINK\t\t0x01cU\n#define BCM6856_SBPM_LINK_STAT\t\t0x020U\n#define BCM6856_SBPM_NEXT\t\t0x024U\n#define BCM6856_SBPM_NEXT_STAT\t\t0x028U\n#define BCM6856_SBPM_FREE\t\t0x038U\n#define BCM6856_SBPM_FREE_STAT\t\t0x03cU\n#define BCM6856_SBPM_GL_BAC\t\t0x098U\n#define BCM6856_SBPM_ISR\t\t0x200U\n#define BCM6856_SBPM_ALLOC_CMD\t\t0x00078000U\n#define BCM6856_SBPM_FREE_CMD\t\t0x80048000U\n#define BCM6856_SBPM_LINK_VALID\t\t0x00004000U\n#define BCM6856_SBPM_STAT_RDY\t\tBIT(31)\n#define BCM6856_SBPM_STAT_BUSY\t\tBIT(30)\n#define BCM6856_SBPM_STAT_ACK\t\tBIT(0)\n#define BCM6856_SBPM_NEXT_EOC\t\tBIT(15)\n#define BCM6856_UMAC_HD_BKP_CNTL\t0x004U\n#define BCM6856_UMAC_HD_FC_ENA\t\tBIT(0)\n#define BCM6856_UMAC_IPG_SHIFT\t\t2\n#define BCM6856_UMAC_IPG_MASK\t\tGENMASK(6, 2)\n#define BCM6856_UMAC_IPG_10_100\t\t0x0aU\n#define BCM6856_UMAC_IPG_1G_2P5G\t0x05U\n#define BCM6856_UMAC_CMD\t\t0x008U\n#define BCM6856_UMAC_CMD_TX_ENA\t\tBIT(0)\n#define BCM6856_UMAC_CMD_RX_ENA\t\tBIT(1)\n#define BCM6856_UMAC_CMD_SPEED_SHIFT\t2\n#define BCM6856_UMAC_CMD_SPEED_MASK\tGENMASK(3, 2)\n#define BCM6856_UMAC_CMD_SPEED_10\t0U\n#define BCM6856_UMAC_CMD_SPEED_100\t1U\n#define BCM6856_UMAC_CMD_SPEED_1000\t2U\n#define BCM6856_UMAC_CMD_SPEED_2500\t3U\n#define BCM6856_UMAC_CMD_PROMIS_EN\tBIT(4)\n#define BCM6856_UMAC_CMD_PAD_EN\t\tBIT(5)\n#define BCM6856_UMAC_CMD_RX_PAUSE_IGN\tBIT(8)\n#define BCM6856_UMAC_CMD_HD_ENA\t\tBIT(10)\n#define BCM6856_UMAC_CMD_SW_RESET\tBIT(13)\n#define BCM6856_UMAC_CMD_NO_LGTH_CHK\tBIT(24)\n#define BCM6856_UMAC_CMD_TX_PAUSE_IGN\tBIT(28)\n#define BCM6856_UMAC_CMD_INIT_KEEP\t0xe03f7c00U\n#define BCM6856_UMAC_CMD_INIT_SET\t0x018000d8U\n#define BCM6856_UMAC_MAC0\t\t0x00cU\n#define BCM6856_UMAC_MAC1\t\t0x010U\n#define BCM6856_UMAC_FRM_LEN\t\t0x014U\n#define BCM6856_UMAC_RX_MAX_PKT_SIZE\t0x608U\n#define BCM6856_UMAC_MAX_PKT_VLAN\t0x0600U\t/* 1536 B (MTU 1500 + QinQ) */\n#define BCM6856_UMAC_TOP_CTRL\t\t0x000U\n#define BCM6856_UMAC_TOP_GMII_DIRECT\tBIT(0)\n#define BCM6856_UMAC_TOP_RX_MAX_PKT\t0x004U\n#define BCM6856_MIB_RX_PKT\t\t0x028U\n#define BCM6856_MIB_RX_BYTES\t\t0x02cU\n#define BCM6856_MIB_RX_MCA\t\t0x030U\n#define BCM6856_MIB_RX_BCA\t\t0x034U\n#define BCM6856_MIB_RX_FCS\t\t0x038U\n#define BCM6856_MIB_RX_PF\t\t0x040U\n#define BCM6856_MIB_RX_ALN\t\t0x048U\n#define BCM6856_MIB_RX_FLR\t\t0x04cU\n#define BCM6856_MIB_RX_OVR\t\t0x058U\n#define BCM6856_MIB_RX_JBR\t\t0x05cU\n#define BCM6856_MIB_RX_MTUE\t\t0x060U\n#define BCM6856_MIB_RX_POK\t\t0x064U\n#define BCM6856_MIB_RX_UC\t\t0x068U\n#define BCM6856_MIB_TX_PKTS\t\t0x0a8U\n#define BCM6856_MIB_TX_MCA\t\t0x0acU\n#define BCM6856_MIB_TX_BCA\t\t0x0b0U\n#define BCM6856_MIB_TX_PF\t\t0x0b4U\n#define BCM6856_MIB_TX_FCS\t\t0x0bcU\n#define BCM6856_MIB_TX_OVR\t\t0x0c0U\n#define BCM6856_MIB_TX_JBR\t\t0x0e4U\n#define BCM6856_MIB_TX_BYTES\t\t0x0e8U\n#define BCM6856_MIB_TX_POK\t\t0x0ecU\n#define BCM6856_MIB_TX_UC\t\t0x0f0U\n#define BCM6856_SGMII_CTRL\t\t0x004U\t/* 0x82db2284 */\n#define BCM6856_SGMII_STAT\t\t0x008U\t/* 0x82db2288 */\n#define BCM6856_SGMII_STAT_PLL_LOCK\tBIT(5)\n#define BCM6856_SGMII_CTRL_PRTAD_SHIFT\t8\n#define BCM6856_SGMII_CTRL_PRTAD_MASK\tGENMASK(12, 8)\n#define BCM6856_SGMII_CTRL_RST_MASK\t(BIT(3) | BIT(4) | BIT(5))\n#define BCM6856_SGMII_CTRL_CLR_MASK\t(BIT(0) | BIT(1))\n#define BCM6856_BPCM_CFG\t\t0x00U\t/* 0xffb20100 */\n#define BCM6856_BPCM_CTRL\t\t0x10U\t/* 0xffb20110 */\n#define BCM6856_BPCM_DATA\t\t0x14U\t/* 0xffb20114 */\n#define BCM6856_BPCM_READ_DATA\t\t0x1cU\t/* 0xffb2011c */\n#define BCM6856_BPCM_DEV_RNR_BASE\t0x100bU\t/* xrdp_rc0..xrdp_rc7 = 0x100b..0x1012 */\n#define BCM6856_BPCM_DEV_WAN_SGMII\t0x1013U\n#define BCM6856_BPCM_SGMII_CFG_REG\t0x10U\n#define BCM6856_BPCM_SGMII_Z2_RST_N\tBIT(5)\n#define BCM6856_GPIO_DIR(bank)\t\t(0x00U + 4U * (bank))\n#define BCM6856_GPIO_DATA(bank)\t\t(0x20U + 4U * (bank))\n#define BCM6856_PINMUX_TEST\t\t0x54U\n#define BCM6856_PINMUX_DATA\t\t0x58U\n#define BCM6856_PINMUX_CTRL\t\t0x5cU\n#define BCM6856_PINMUX_LOAD_CMD\t\t0x21U\n#define BCM6856_PINMUX_FUNC_I2C0\t1U\n#define BCM6856_PINMUX_FUNC_MDIO5\t3U\n#define BCM6856_PINMUX_FUNC_GPIO\t4U\n#define BCM6856_PIN_I2C0_SDA\t\t19U\t/* 0x13, func 1 */\n#define BCM6856_PIN_I2C0_SCL\t\t20U\t/* 0x14, func 1 */\n#define BCM6856_PIN_YT8821_RST\t\t23U\t/* 0x17, func 4, active-low */\n#define BCM6856_PIN_MDIO5_MDC\t\t60U\t/* 0x3c, func 3 */\n#define BCM6856_PIN_MDIO5_MDIO\t\t61U\t/* 0x3d, func 3 */\n#define BCM6856_MDIO_CMD\t\t0x00U\n#define BCM6856_MDIO_CFG\t\t0x04U\n#define BCM6856_MDIO_CMD_START_BUSY\tBIT(29)\n#define BCM6856_MDIO_CMD_READ_FAIL\tBIT(28)\n#define BCM6856_MDIO_CMD_OP_SHIFT\t26\n#define BCM6856_MDIO_OP_C45_ADDR\t0U\n#define BCM6856_MDIO_OP_WR\t\t1U\n#define BCM6856_MDIO_OP_RD_C22\t\t2U\n#define BCM6856_MDIO_OP_RD_C45\t\t3U\n#define BCM6856_MDIO_CMD_PMD_SHIFT\t21\n#define BCM6856_MDIO_CMD_REG_SHIFT\t16\n#define BCM6856_MDIO_CFG_C22\t\tBIT(0)\n#define BCM6856_MDIO_CFG_KEEP_MASK\t0xffffd00eU\n#define BCM6856_MDIO_CFG_CLK_SET\t0x000020c0U\n#define BCM6856_POLL_FAST_NS\t\t25000ULL\t/* 25 us active burst */\n#define BCM6856_POLL_MED_NS\t\t100000ULL\t/* 100 us light idle */\n#define BCM6856_POLL_IDLE_NS\t\t500000ULL\t/* 500 us deep idle */\n#define BCM6856_RNR_FW_NAME\t\t"bcm6856/rnr_host_bridge.bin"\n#define BCM6856_RNR_FW_FASTPATH\t\t"bcm6856/rnr_natc_fastpath.bin"\n'
ENUM_TEXT = 'enum bcm6856_xrdp_pon_mode {\n\tBCM6856_XRDP_PON_NONE = 0,\n\tBCM6856_XRDP_PON_GPON = 1,\n\tBCM6856_XRDP_PON_XGPON = 2,\n\tBCM6856_XRDP_PON_EPON1G = 3,\n\tBCM6856_XRDP_PON_EPON10G = 4,\n};\n'

def func_body(text, sig):
    pos = text.index(sig)
    return text[pos:text.index("\n}\n", pos) + 3]

def main():
    text = DRIVER.read_text(encoding="utf-8")
    h_start = text.index("/* Read-only sampling of WAN queue credit/limit state")
    h_end = text.index("EXPORT_SYMBOL_GPL(bcm6856_xrdp_pon_configure)", h_start)
    new_block = text[h_start:h_end].rstrip() + "\n"
    for sig in ("static u32 tewa_wan_exclqcfg(", "static void tewa_rx_sample_read(",
                "static bool tewa_keep_rx_credits(", "static bool tewa_sdma1_wan_in_slot6(",
                "int bcm6856_xrdp_pon_configure("):
        assert new_block.count(sig) == 1, sig
    for banned in ("tewa_cfe_viq13_idle", "tewa_pon_pool_guard", "excl_q"):
        assert banned not in new_block, banned
    emit_c(new_block)

def emit_c(new_block):
    print(r"""#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint32_t u32;
typedef uint8_t u8;
#define __iomem
#define BIT(n) (1u << (n))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, v) ((x) = (v))
#define wmb() ((void)0)
#define udelay(x) ((void)(x))
#define mutex_lock(p) ((void)(p))
#define mutex_unlock(p) ((void)(p))
#define spin_lock(p) ((void)(p))
#define spin_unlock(p) ((void)(p))
#define spin_lock_bh(p) ((void)(p))
#define spin_unlock_bh(p) ((void)(p))
static void mock_log(const char *fmt, ...) { (void)fmt; }
#define dev_info(...) mock_log(__VA_ARGS__)
#define dev_warn(...) mock_log(__VA_ARGS__)
#define lower_32_bits(x) ((u32)(x))
#define upper_32_bits(x) ((u32)((x) >> 32))
#define SPEED_UNKNOWN (-1)
#define DUPLEX_UNKNOWN 0xff
enum bcm6856_xrdp_pon_mode {
    BCM6856_XRDP_PON_NONE = 0,
    BCM6856_XRDP_PON_GPON = 1,
    BCM6856_XRDP_PON_XGPON = 2,
    BCM6856_XRDP_PON_EPON1G = 3,
    BCM6856_XRDP_PON_EPON10G = 4,
};

#define BCM6856_DRV_NAME		"bcm6856_xrdp"
#define BCM6856_DRV_VERSION		"1.0"
#define BCM6856_MAX_LAN_PORTS		6	/* UNIMAC/BBH LAN indices 0..5 */
#define BCM6856_PORT_PON		6	/* pon0: PON WAN virtual port */
#define BCM6856_MAX_PORTS		7	/* 0..5 LAN + 6 PON WAN */
#define BCM6856_PON_MAX_TCONTS		40U
#define BCM6856_PON_MAX_FLOWS		256U
#define BCM6856_PON_MAX_MTU		2000U	/* QinQ + PPPoE + OMCI headroom */
#define BCM6856_ACTIVE_PORT_COUNT	4	/* LAN ports 0, 1, 2, 5 */
#define BCM6856_PORT_WAN_2P5G		5	/* eth0: SGMIIPLUS2 + 2.5G PHY */
#define BCM6856_SGMII_MDIO_ADDR		6	/* internal SGMIIPLUS2 SerDes */
#define BCM6856_YT8821_MDIO_ADDR	7	/* external 2.5G PHY (YT8821C / RTL8221B) */
#define BCM6856_EXT_PHY_MDIO_ADDR	BCM6856_YT8821_MDIO_ADDR
#define BCM6856_YT8821_PHY_ID		0x4f51ea19U
#define BCM6856_RTL8221B_PHY_ID_BASE	0x001cc840U
#define BCM6856_RTL8221B_PHY_ID_MASK	0xfffffff0U
#define BCM6856_YT8821_RESET_GPIO	23U
#define BCM6856_RNR_NUM_CORES		8
#define BCM6856_PHYS_SBPM_BUF		0x82600000UL
#define BCM6856_SIZE_SBPM_BUF		0x00200000UL
#define BCM6856_PHYS_BBH		0x82c00000UL
#define BCM6856_SIZE_BBH		0x00080000UL
#define BCM6856_PHYS_XRDP		0x82d00000UL
#define BCM6856_SIZE_XRDP		0x00100000UL
#define BCM6856_PHYS_MDIO5		0xff802060UL
#define BCM6856_SIZE_MDIO5		0x00000010UL
#define BCM6856_PHYS_MDIO5_AUX		0xff85a068UL
#define BCM6856_SIZE_MDIO5_AUX		0x00000004UL
#define BCM6856_PHYS_BPCM		0xffb20100UL
#define BCM6856_SIZE_BPCM		0x00000020UL
#define BCM6856_PHYS_GPIO		0xff800500UL
#define BCM6856_SIZE_GPIO		0x00000060UL
#define BCM6856_PHYS_QM			0x82100000UL
#define BCM6856_PHYS_FPM		0x82a00000UL
#define BCM6856_PHYS_CNPL		0x82e48000UL
#define BCM6856_PHYS_NATC		0x82e50000UL
#define BCM6856_DIAG_BLOCK_SIZE		0x00001000UL
#define BCM6856_BBH_TX_HDR		0x0050U	/* 32 B BE TX descriptor (legacy) */
#define BCM6856_BBH_TX_HDR_LEN16	0x0056U	/* BE16 length field */
#define BCM6856_BBH_ENCAP_TBL		0x0080U	/* 16 x 4B BE: (vlan_id<<16)|pppoe_sid */
#define BCM6856_BBH_ENCAP_SLOTS		16U
#define BCM6856_BBH_TX_EGRESS		0x00dcU	/* BE32: 0x20 + (port << 6) */
#define BCM6856_BBH_RX_IRQ_ITR_VAL	0x0100U	/* 8B-aligned BE32 1 -> UBUS_SLV_ITR BIT(0) */
#define BCM6856_BBH_FP_DISPATCH_MASK	0x0104U	/* bit1=C1, bit3=C3 rx0, bit4=C4, bit5=C5, bit6=C6, bit7=C7 rx1 */
#define BCM6856_BBH_RX_IRQ_ENABLE	0x0108U	/* BE32: 1=assert GIC_SPI 128 on RX */
#define BCM6856_BBH_TAP_C3_TAIL		0x1084U
#define BCM6856_BBH_TAP_C4_TAIL		0x1088U
#define BCM6856_BBH_TAP_C5_TAIL		0x108cU
#define BCM6856_BBH_TAP_C6_TAIL		0x1090U
#define BCM6856_BBH_TAP_C7_TAIL		0x1140U	/* Core 7 RX RSS Q1 producer (0..127) */
#define BCM6856_BBH_RX_IRQ1_ITR_VAL	0x1148U	/* 8B-aligned BE32 2 -> UBUS_SLV_ITR BIT(1) */
#define BCM6856_BBH_TX_RING_MODE	0x010cU	/* BE32: 1=64-slot TX ring @ 0x0c00 */
#define BCM6856_BBH_TX_RING_CONS	0x0110U	/* BE32: Thr 1 TX ring consumer off */
#define BCM6856_BBH_FP_POLICY_FLAGS	0x0114U	/* BE32: bit0=fakeip_bypass, bit1=drop_quic, bit2=ipv6_fp, bit3=tcam_en */
#define BCM6856_FP_POLICY_FAKEIP_BYPASS	BIT(0)
#define BCM6856_FP_POLICY_DROP_QUIC	BIT(1)
#define BCM6856_FP_POLICY_IPV6_FP	BIT(2)
#define BCM6856_FP_POLICY_TCAM_EN	BIT(3)
#define BCM6856_FP_POLICY_DEFAULT	(BCM6856_FP_POLICY_FAKEIP_BYPASS | BCM6856_FP_POLICY_IPV6_FP)
#define BCM6856_BBH_FP_TCAM_VERDICT_W2	0x11e0U	/* BE32: per-pkt RX W2 TCAM QoS/slot metadata */
#define BCM6856_BBH_FP_TCAM_DIRECT_FLG	0x11e4U	/* BE32: 1=exempt current pkt from proxy guard */
#define BCM6856_BBH_FP_STAT_TCAM_HITS	0x11e8U	/* BE32: Core 0 hardware TCAM hits */
#define BCM6856_BBH_FP_STAT_TCAM_DROP	0x11ecU	/* BE32: Core 0 TCAM wire-speed HW drops */
#define BCM6856_BBH_FP_STAT_TCAM_BYPASS	0x11f0U	/* BE32: Core 0 TCAM proxy/host bypasses */
#define BCM6856_BBH_FP_STAT_TCAM_DIRECT	0x11f4U	/* BE32: Core 0 TCAM forced direct fastpath */
#define BCM6856_BBH_FP_STAT_TCAM_QOS	0x11f8U	/* BE32: Core 0 TCAM QoS classifications */
#define BCM6856_BBH_FP_TCAM_DSCP_DIRTY	0x11fcU	/* BE32: 1=IPv4 DSCP remarked in FP_BLK0_BUF */
#define BCM6856_BBH_FP_TCAM_RULE_HITS	0x1200U	/* 512 x BE32 per-slot hardware hit counters (0x1200..0x19ff) */
#define BCM6856_TCAM_RULE_HIT_SLOTS	512U
#define BCM6856_TCAM_SKB_PRIO_MAGIC	0x6850U
#define BCM6856_TCAM_SKB_PRIO_MASK	0xfffffff8U
#define BCM6856_TX_C1_NUM_QUEUES	8U
#define BCM6856_BBH_FP_STAT_V6_HITS	0x0118U	/* BE32: IPv6 NATC tbl1 HW-forwarded */
#define BCM6856_BBH_FP_STAT_V6_MISS	0x011cU	/* BE32: IPv6 NATC tbl1 misses */
#define BCM6856_BBH_FP_STAT_FAKEIP	0x0120U	/* BE32: Fake-IP/DNS proxy bypasses */
#define BCM6856_BBH_FP_STAT_QUIC_DROP	0x0124U	/* BE32: Fake-IP UDP/443 QUIC HW drops */
#define BCM6856_BBH_FP_STAT_VLAN	0x0128U	/* BE32: 802.1Q VLAN HW-forwarded pkts */
#define BCM6856_BBH_FP_STAT_PPPOE	0x012cU	/* BE32: PPPoE HW-forwarded pkts */
#define BCM6856_BBH_TX_SEQ		0x0180U	/* per-port HW completion byte */
#define BCM6856_BBH_HOST_TX_CNT		0x0188U	/* per-port Linux TX byte */
#define BCM6856_BBH_FP_TX_CNT		0x0190U	/* per-port Runner fastpath TX byte */
#define BCM6856_BBH_FP_INIT_DONE	0x0198U	/* BE32: Thr 0 NATC io_cfg done */
#define BCM6856_BBH_FP_ENABLE		0x019cU	/* BE32: 1=fastpath, 0=host-bridge */
#define BCM6856_BBH_FP_STAT_HITS	0x01a0U	/* BE32: HW-forwarded packets */
#define BCM6856_BBH_FP_STAT_MISS	0x01a4U	/* BE32: NATC lookup misses */
#define BCM6856_BBH_FP_STAT_NONIP	0x01a8U	/* BE32: non-IPv4/ctrl slowpath */
#define BCM6856_BBH_FP_STAT_TXFULL	0x01acU	/* BE32: BBH_TX full tail-drops */
#define BCM6856_BBH_FP_FREE_HEAD	0x01b0U	/* per-port delayed SBPM-free head [0..6] */
#define BCM6856_BBH_FP_FREE_TAIL	0x01b8U	/* per-port delayed SBPM-free tail [0..6] */
#define BCM6856_BBH_FP_DRAIN_RR		0x01bfU	/* round-robin freer index (0..6) */
#define BCM6856_BBH_PORT_SMAC_TBL	0x0240U	/* 8 x 8B BE egress SMAC slots (slot 6 = pon0) */
#define BCM6856_BBH_SMAC_SLOTS		8U
#define BCM6856_BBH_FP_STAT_FREED	0x0310U	/* BE32: SBPM chains freed by FP */
#define BCM6856_BBH_FP_FREE_RING	0x0320U	/* 7 ports x 8 slots x 4B (0x0320..0x03ff) */
#define BCM6856_BBH_FP_FREE_SLOTS	8U
#define BCM6856_BBH_RX_FLOW_TABLE	0x0400U	/* 512 x 2B (0..255 WAN, 256..261 LAN) */
#define BCM6856_BBH_RX_RING		0x0800U	/* 64 x 16 B BE entries */
#define BCM6856_BBH_RX_RING_ENTRIES	64U
#define BCM6856_BBH_HOST_TX_RING	0x0c00U	/* 64 x 16 B BE host TX ring */
#define BCM6856_BBH_HOST_TX_ENTRIES	64U
#define BCM6856_BBH_WAN_TX_SEQ		0x1a00U	/* 40B (+8B pad): BBH_TX_WAN HW completion seq [0..39] */
#define BCM6856_BBH_WAN_WKUP_SCRATCH	0x1a30U	/* 8B: BBH_TX_WAN RNRCFG_1 tcontaddr (0x0346) */
#define BCM6856_BBH_WAN_ABS_SCRATCH	0x1a38U	/* 8B: BBH_TX_WAN RNRCFG_1 skbaddr (0x0347) */
#define BCM6856_BBH_PON_TX_CFG		0x1a40U	/* 16B: [0]=flow,[1]=tcont,[2]=omci,[3]=mode,[4]=oam_q,[5]=omci_q,[7]=flags */
#define BCM6856_BBH_PON_ENCAP_MAP	0x1a50U	/* 16 x 2B: {tcont_q(u8), wan_flow(u8)} */
#define BCM6856_BBH_WAN_HOST_TX_CNT	0x1a80U	/* 40B (+8B pad): per-T-CONT host TX seq */
#define BCM6856_BBH_WAN_FP_TX_CNT	0x1ab0U	/* 40B (+8B pad): per-T-CONT FP TX seq */
#define BCM6856_BBH_RX_HDR_OFF		0x0012U	/* payload offset in 1st blk */
#define BCM6856_BBH_RX_FIRST_BYTES	0x006eU	/* payload bytes in 1st blk */
#define BCM6856_RX_META_WAN		BIT(31)	/* 1 = PON WAN frame (lan=0) */
#define BCM6856_RX_META_PLOAM		BIT(27)	/* 1 = GPON/XG-PON1 PLOAM message */
#define BCM6856_RX_META_FLOW_SHIFT	18U
#define BCM6856_RX_META_FLOW_MASK	0xffU
#define BCM6856_RX_META_EXC		BIT(0)	/* 1 = RX_FLOW_TABLE exception (OMCI) */
#define BCM6856_C1_WAN_SEQ		0x0300U	/* 48B mirror of Core 0 0x1a00 */
#define BCM6856_C1_PON_CFG		0x0330U	/* 16B mirror of Core 0 0x1a40 */
#define BCM6856_C1_WAN_HOST_CNT		0x0340U	/* 48B per-T-CONT host TX seq */
#define BCM6856_C1_WAN_FP_CNT		0x0370U	/* 48B per-T-CONT FP TX seq */
#define BCM6856_SBPM_BLK_SIZE		0x80U
#define BCM6856_SBPM_BN_MASK		0x3fffU
#define BCM6856_SBPM_NULL		0x3fffU
#define BCM6856_MAX_FRAME		0x7ffU	/* 2047 B hardware limit */
#define BCM6856_RX_DMA_MAX_FRAME	2046U	/* 2 B align pad + 2046 B == 2048 B DDR slot */
#define BCM6856_MAX_RX_BLOCKS		32U
#define BCM6856_XRDP_QM_DOORBELL	0x000004U
#define BCM6856_XRDP_RNR_REGS		0x000000U /* Runner Core 0..7 regs (0x82d00000) */
#define BCM6856_XRDP_RNR_STRIDE		0x001000U
#define BCM6856_RNR_CFG_GLOBAL_CTRL	0x0000U	  /* bit 0 = core enabled */
#define BCM6856_RNR_CFG_PSRAM_CFG	0x0044U	  /* 0x00000826 for PSRAM DMA */
#define BCM6856_RNR_CFG_PC_STS		0x005cU
#define BCM6856_RNR_MEM0_FLAG		0x00064U  /* RNR_MEM[0][0x64] = 1 on start */
#define BCM6856_RNR_INST0_OFF		0x10000U  /* RNR_INST[0] (0x82c10000) */
#define BCM6856_RNR_INST_WORDS		8192U	  /* 32 KiB */
#define BCM6856_RNR_NOP			0xfc000000U
#define BCM6856_RNR_CNTXT0_OFF		0x18000U  /* RNR_CNTXT[0] (0x82c18000) */
#define BCM6856_RNR_CNTXT_THREADS	16U
#define BCM6856_RNR_CNTXT_STRIDE	0x60U	  /* 96 B = r8..r31 (24 x BE32) */
#define BCM6856_XRDP_DSPTCHR		0x080000U /* DSPTCHR (0x82d80000, size 0x1000) */
#define BCM6856_XRDP_BBH_TX_LAN		0x090000U /* BBH_TX_LAN (0x82d90000) */
#define BCM6856_XRDP_BBH_TX_WAN		0x092000U /* BBH_TX_WAN (0x82d92000, size 0x2000) */
#define BCM6856_BBH_TX_MACTYPE		0x0000U
#define BCM6856_BBH_TX_BBCFG_1		0x0004U
#define BCM6856_BBH_TX_BBCFG_2		0x0008U
#define BCM6856_BBH_TX_DDR_CFG		0x000cU
#define BCM6856_BBH_TX_RNRCFG_1(i)	(0x0010U + ((i) * 4U))
#define BCM6856_BBH_TX_RNRCFG_2(i)	(0x0018U + ((i) * 4U))
#define BCM6856_BBH_TX_DMACFG		0x0020U
#define BCM6856_BBH_TX_SDMACFG		0x0024U
#define BCM6856_BBH_TX_SBPMCFG		0x0028U
#define BCM6856_BBH_TX_DDRTMBASEL0	0x002cU
#define BCM6856_BBH_TX_DDRTMBASEL1	0x0030U
#define BCM6856_BBH_TX_DDRTMBASEH0	0x0034U
#define BCM6856_BBH_TX_DDRTMBASEH1	0x0038U
#define BCM6856_BBH_TX_DFIFOCTRL	0x003cU
#define BCM6856_BBH_TX_ARB_CFG		0x0040U
#define BCM6856_BBH_TX_BBROUTE		0x0044U
#define BCM6856_BBH_TX_Q2RNR(i)		(0x0048U + ((i) * 4U))
#define BCM6856_BBH_TX_PERQTASK		0x00a0U
#define BCM6856_BBH_TX_TXRSTCMD		0x00b0U
#define BCM6856_BBH_TX_CLK_GATE		0x00b8U
#define BCM6856_BBH_TX_WAN_PDBASE(i)	(0x0100U + ((i) * 4U))
#define BCM6856_BBH_TX_WAN_PDSIZE(i)	(0x0150U + ((i) * 4U))
#define BCM6856_BBH_TX_WAN_PDWKUPH(i)	(0x0200U + ((i) * 4U))
#define BCM6856_BBH_TX_WAN_PD_BYTE_TH(i) (0x0250U + ((i) * 4U))
#define BCM6856_BBH_TX_WAN_PD_BYTE_TH_EN 0x0300U
#define BCM6856_BBH_TX_WAN_PDEMPTY	0x0304U
#define BCM6856_BBH_TX_WAN_EPNCFG	0x0350U
#define BCM6856_BBH_TX_WAN_FLOW2PORT	0x0354U
#define BCM6856_BBH_TX_WAN_TS		0x0358U
#define BCM6856_BBH_TX_WAN_MAXWLEN	0x0360U
#define BCM6856_BBH_TX_WAN_FLUSH	0x0364U
#define BCM6856_BBH_TX_DBG_SRAMPD	0x0a00U
#define BCM6856_BBH_TX_DBG_DDRPD	0x0a04U
#define BCM6856_BBH_TX_DBG_PDDROP	0x0a08U
#define BCM6856_BBH_TX_DBG_GETNEXTNULL	0x0a20U
#define BCM6856_BBH_TX_DBG_FLUSHPKTS	0x0a24U
#define BCM6856_BBH_TX_DBG_LENERR	0x0a28U
#define BCM6856_BBH_TX_DBG_SRAMPKT	0x0a30U
#define BCM6856_BBH_TX_DBG_DDRPKT	0x0a34U
#define BCM6856_BBH_TX_DBG_SRAMBYTE	0x0a38U
#define BCM6856_BBH_TX_DBG_DDRBYTE	0x0a3cU
#define BCM6856_XRDP_BBH_RX5		0x095400U
#define BCM6856_XRDP_BBH_RX_WAN		0x095800U /* BBH_RX_WAN [6] (0x82d95800) */
#define BCM6856_BBH_RX_BBCFG		0x0000U
#define BCM6856_BBH_RX_DISPVIQ		0x0004U
#define BCM6856_BBH_RX_PATTERNDATALSB	0x0008U
#define BCM6856_BBH_RX_PATTERNDATAMSB	0x000cU
#define BCM6856_BBH_RX_PATTERNMASKLSB	0x0010U
#define BCM6856_BBH_RX_PATTERNMASKMSB	0x0014U
#define BCM6856_BBH_RX_EXCLQCFG		0x0018U
#define BCM6856_BBH_RX_SDMAADDR		0x001cU
#define BCM6856_BBH_RX_SDMACFG		0x0020U
#define BCM6856_BBH_RX_MINPKT0		0x0024U
#define BCM6856_BBH_RX_MAXPKT0		0x0028U
#define BCM6856_BBH_RX_MAXPKT1		0x002cU
#define BCM6856_BBH_RX_SOPOFFSET	0x0030U
#define BCM6856_BBH_RX_FLOWCTRL		0x0034U
#define BCM6856_BBH_RX_CRCOMITDIS	0x0038U
#define BCM6856_BBH_RX_ENABLE		0x003cU
#define BCM6856_BBH_RX_G9991EN		0x0040U
#define BCM6856_BBH_RX_PERFLOWTH	0x0044U
#define BCM6856_BBH_RX_PERFLOWSETS	0x0048U
#define BCM6856_BBH_RX_MINPKTSEL0	0x0050U
#define BCM6856_BBH_RX_MINPKTSEL1	0x0054U
#define BCM6856_BBH_RX_MAXPKTSEL0	0x0058U
#define BCM6856_BBH_RX_MAXPKTSEL1	0x005cU
#define BCM6856_BBH_RX_MACMODE		0x0060U
#define BCM6856_BBH_RX_SBPMCFG		0x0064U
#define BCM6856_BBH_RX_RXRSTRST		0x0068U
#define BCM6856_BBH_RX_NONETH		0x0074U
#define BCM6856_BBH_RX_CLK_GATE		0x0078U
#define BCM6856_BBH_RX_PM_INPKT		0x0100U
#define BCM6856_BBH_RX_PM_THIRDFLOW	0x0104U
#define BCM6856_BBH_RX_PM_SOPASOP	0x0108U
#define BCM6856_BBH_RX_PM_TOOSHORT	0x010cU
#define BCM6856_BBH_RX_PM_TOOLONG	0x0110U
#define BCM6856_BBH_RX_PM_CRCERROR	0x0114U
#define BCM6856_BBH_RX_PM_ENCRYPTERROR	0x0118U
#define BCM6856_BBH_RX_PM_DISPCONG	0x011cU
#define BCM6856_BBH_RX_PM_NOSBPMSBN	0x0124U
#define BCM6856_BBH_RX_PM_NOSDMACD	0x012cU
#define BCM6856_BBH_RX_PM_INPLOAM	0x0130U
#define BCM6856_BBH_RX_PM_CRCERRORPLOAM	0x0134U
#define BCM6856_BBH_RX_PM_DISPCONGPLOAM	0x0138U
#define BCM6856_BBH_RX_PM_NOSBPMSBNPLOAM 0x013cU
#define BCM6856_BBH_RX_PM_NOSDMACDPLOAM	0x0140U
#define BCM6856_BBH_RX_PM_EPONTYPERROR	0x0144U
#define BCM6856_BBH_RX_PM_RUNTERROR	0x0148U
#define BCM6856_BBH_RX_DBG_CREDITCNT	0x0234U
#define BCM6856_BBH_RX_DBG_SDMACNT	0x0238U
#define BCM6856_BBH_RX_DBG_DROPSTATUS	0x02a4U
#define BCM6856_DSPTCHR_VQ_EN		0x0004U
#define BCM6856_DSPTCHR_Q_LIMITS(q)	(0x0300U + ((q) * 4U))
#define BCM6856_DSPTCHR_Q_COHRENCY(q)	(0x0380U + ((q) * 4U))
#define BCM6856_DSPTCHR_CRDT_CFG(q)	(0x0400U + ((q) * 4U))
#define BCM6856_DSPTCHR_Q_DEST		0x04c0U
#define BCM6856_DSPTCHR_MASK_MSK_Q(rg)	(0x0600U + ((rg) * 4U))
#define BCM6856_DSPTCHR_MASK_DLY_Q	0x0620U
#define BCM6856_DSPTCHR_MASK_NON_DLY_Q	0x0624U
#define BCM6856_DSPTCHR_QDES_HEAD(q)	(0x2000U + ((q) * 0x20U))
#define BCM6856_DSPTCHR_QDES_TAIL(q)	(0x200cU + ((q) * 0x20U))
#define BCM6856_DSPTCHR_FLLDES_HEAD	0x2700U
#define BCM6856_DSPTCHR_FLLDES_BFOUT	0x2704U
#define BCM6856_DSPTCHR_FLLDES_BFIN	0x2708U
#define BCM6856_DSPTCHR_FLLDES_TAIL	0x270cU
#define BCM6856_DSPTCHR_FLLDES_BUFAVAIL	0x2720U
#define BCM6856_DSPTCHR_BDRAM_NEXT(i)	(0x3000U + ((i) * 4U))
#define BCM6856_XRDP_UBUS_SLV_ISR	0x098080U
#define BCM6856_XRDP_UBUS_SLV_ISM	0x098084U
#define BCM6856_XRDP_UBUS_SLV_IER	0x098088U
#define BCM6856_XRDP_UBUS_SLV_ITR	0x09808cU
#define BCM6856_XRDP_SBPM		0x099000U
#define BCM6856_XRDP_DMA1		0x099c00U /* DDR DMA1 (BBH_TX_WAN) */
#define BCM6856_XRDP_SDMA1		0x09a400U /* PSRAM SDMA1 (BBH_RX/TX_WAN) */
#define BCM6856_DMA_NUM_OF_WRITES(p)	(0x0004U + ((p) * 4U))
#define BCM6856_DMA_NUM_OF_READS(p)	(0x0024U + ((p) * 4U))
#define BCM6856_DMA_U_THRESH(p)		(0x0044U + ((p) * 4U))
#define BCM6856_DMA_PRI(p)		(0x0064U + ((p) * 4U))
#define BCM6856_DMA_PERIPH_SOURCE(p)	(0x0084U + ((p) * 4U))
#define BCM6856_DMA_WEIGHT(p)		(0x00a4U + ((p) * 4U))
#define BCM6856_DMA_PTRRST		0x00d0U
#define BCM6856_DMA_MAX_OTF		0x00d4U
#define BCM6856_FPM_CTL			0x0000U
#define BCM6856_FPM_CTL_INIT_MEM	BIT(4)
#define BCM6856_FPM_CTL_POOL1_EN	BIT(16)
#define BCM6856_FPM_INTR_MSK		0x0010U
#define BCM6856_FPM_INTR_STS		0x0014U
#define BCM6856_FPM_STAT2		0x0054U
#define BCM6856_FPM_XON_XOFF		0x00c0U
#define BCM6856_FPM_ALLOC_POOL2		0x0408U	/* 2048B (4 x 512B chunks) */
#define BCM6856_FPM_MIN_POOL_SIZE	(32U * 1024U * 1024U)
#define BCM6856_FPM_CHUNK_SIZE		512U
#define BCM6856_XRDP_UNIMAC_CONF	0x0a0000U /* stride 0x1000 */
#define BCM6856_XRDP_UNIMAC_MIB		0x0a8000U /* stride 0x0400 */
#define BCM6856_XRDP_UNIMAC_TOP		0x0aa000U /* stride 0x0400 */
#define BCM6856_XRDP_QEGPHY_CTRL	0x0b2208U
#define BCM6856_XRDP_SGMII_BASE		0x0b2280U
#define BCM6856_SBPM_ALLOC		0x004U
#define BCM6856_SBPM_ALLOC_STAT		0x008U
#define BCM6856_SBPM_LINK		0x01cU
#define BCM6856_SBPM_LINK_STAT		0x020U
#define BCM6856_SBPM_NEXT		0x024U
#define BCM6856_SBPM_NEXT_STAT		0x028U
#define BCM6856_SBPM_FREE		0x038U
#define BCM6856_SBPM_FREE_STAT		0x03cU
#define BCM6856_SBPM_GL_BAC		0x098U
#define BCM6856_SBPM_ISR		0x200U
#define BCM6856_SBPM_ALLOC_CMD		0x00078000U
#define BCM6856_SBPM_FREE_CMD		0x80048000U
#define BCM6856_SBPM_LINK_VALID		0x00004000U
#define BCM6856_SBPM_STAT_RDY		BIT(31)
#define BCM6856_SBPM_STAT_BUSY		BIT(30)
#define BCM6856_SBPM_STAT_ACK		BIT(0)
#define BCM6856_SBPM_NEXT_EOC		BIT(15)
#define BCM6856_UMAC_HD_BKP_CNTL	0x004U
#define BCM6856_UMAC_HD_FC_ENA		BIT(0)
#define BCM6856_UMAC_IPG_SHIFT		2
#define BCM6856_UMAC_IPG_MASK		GENMASK(6, 2)
#define BCM6856_UMAC_IPG_10_100		0x0aU
#define BCM6856_UMAC_IPG_1G_2P5G	0x05U
#define BCM6856_UMAC_CMD		0x008U
#define BCM6856_UMAC_CMD_TX_ENA		BIT(0)
#define BCM6856_UMAC_CMD_RX_ENA		BIT(1)
#define BCM6856_UMAC_CMD_SPEED_SHIFT	2
#define BCM6856_UMAC_CMD_SPEED_MASK	GENMASK(3, 2)
#define BCM6856_UMAC_CMD_SPEED_10	0U
#define BCM6856_UMAC_CMD_SPEED_100	1U
#define BCM6856_UMAC_CMD_SPEED_1000	2U
#define BCM6856_UMAC_CMD_SPEED_2500	3U
#define BCM6856_UMAC_CMD_PROMIS_EN	BIT(4)
#define BCM6856_UMAC_CMD_PAD_EN		BIT(5)
#define BCM6856_UMAC_CMD_RX_PAUSE_IGN	BIT(8)
#define BCM6856_UMAC_CMD_HD_ENA		BIT(10)
#define BCM6856_UMAC_CMD_SW_RESET	BIT(13)
#define BCM6856_UMAC_CMD_NO_LGTH_CHK	BIT(24)
#define BCM6856_UMAC_CMD_TX_PAUSE_IGN	BIT(28)
#define BCM6856_UMAC_CMD_INIT_KEEP	0xe03f7c00U
#define BCM6856_UMAC_CMD_INIT_SET	0x018000d8U
#define BCM6856_UMAC_MAC0		0x00cU
#define BCM6856_UMAC_MAC1		0x010U
#define BCM6856_UMAC_FRM_LEN		0x014U
#define BCM6856_UMAC_RX_MAX_PKT_SIZE	0x608U
#define BCM6856_UMAC_MAX_PKT_VLAN	0x0600U	/* 1536 B (MTU 1500 + QinQ) */
#define BCM6856_UMAC_TOP_CTRL		0x000U
#define BCM6856_UMAC_TOP_GMII_DIRECT	BIT(0)
#define BCM6856_UMAC_TOP_RX_MAX_PKT	0x004U
#define BCM6856_MIB_RX_PKT		0x028U
#define BCM6856_MIB_RX_BYTES		0x02cU
#define BCM6856_MIB_RX_MCA		0x030U
#define BCM6856_MIB_RX_BCA		0x034U
#define BCM6856_MIB_RX_FCS		0x038U
#define BCM6856_MIB_RX_PF		0x040U
#define BCM6856_MIB_RX_ALN		0x048U
#define BCM6856_MIB_RX_FLR		0x04cU
#define BCM6856_MIB_RX_OVR		0x058U
#define BCM6856_MIB_RX_JBR		0x05cU
#define BCM6856_MIB_RX_MTUE		0x060U
#define BCM6856_MIB_RX_POK		0x064U
#define BCM6856_MIB_RX_UC		0x068U
#define BCM6856_MIB_TX_PKTS		0x0a8U
#define BCM6856_MIB_TX_MCA		0x0acU
#define BCM6856_MIB_TX_BCA		0x0b0U
#define BCM6856_MIB_TX_PF		0x0b4U
#define BCM6856_MIB_TX_FCS		0x0bcU
#define BCM6856_MIB_TX_OVR		0x0c0U
#define BCM6856_MIB_TX_JBR		0x0e4U
#define BCM6856_MIB_TX_BYTES		0x0e8U
#define BCM6856_MIB_TX_POK		0x0ecU
#define BCM6856_MIB_TX_UC		0x0f0U
#define BCM6856_SGMII_CTRL		0x004U	/* 0x82db2284 */
#define BCM6856_SGMII_STAT		0x008U	/* 0x82db2288 */
#define BCM6856_SGMII_STAT_PLL_LOCK	BIT(5)
#define BCM6856_SGMII_CTRL_PRTAD_SHIFT	8
#define BCM6856_SGMII_CTRL_PRTAD_MASK	GENMASK(12, 8)
#define BCM6856_SGMII_CTRL_RST_MASK	(BIT(3) | BIT(4) | BIT(5))
#define BCM6856_SGMII_CTRL_CLR_MASK	(BIT(0) | BIT(1))
#define BCM6856_BPCM_CFG		0x00U	/* 0xffb20100 */
#define BCM6856_BPCM_CTRL		0x10U	/* 0xffb20110 */
#define BCM6856_BPCM_DATA		0x14U	/* 0xffb20114 */
#define BCM6856_BPCM_READ_DATA		0x1cU	/* 0xffb2011c */
#define BCM6856_BPCM_DEV_RNR_BASE	0x100bU	/* xrdp_rc0..xrdp_rc7 = 0x100b..0x1012 */
#define BCM6856_BPCM_DEV_WAN_SGMII	0x1013U
#define BCM6856_BPCM_SGMII_CFG_REG	0x10U
#define BCM6856_BPCM_SGMII_Z2_RST_N	BIT(5)
#define BCM6856_GPIO_DIR(bank)		(0x00U + 4U * (bank))
#define BCM6856_GPIO_DATA(bank)		(0x20U + 4U * (bank))
#define BCM6856_PINMUX_TEST		0x54U
#define BCM6856_PINMUX_DATA		0x58U
#define BCM6856_PINMUX_CTRL		0x5cU
#define BCM6856_PINMUX_LOAD_CMD		0x21U
#define BCM6856_PINMUX_FUNC_I2C0	1U
#define BCM6856_PINMUX_FUNC_MDIO5	3U
#define BCM6856_PINMUX_FUNC_GPIO	4U
#define BCM6856_PIN_I2C0_SDA		19U	/* 0x13, func 1 */
#define BCM6856_PIN_I2C0_SCL		20U	/* 0x14, func 1 */
#define BCM6856_PIN_YT8821_RST		23U	/* 0x17, func 4, active-low */
#define BCM6856_PIN_MDIO5_MDC		60U	/* 0x3c, func 3 */
#define BCM6856_PIN_MDIO5_MDIO		61U	/* 0x3d, func 3 */
#define BCM6856_MDIO_CMD		0x00U
#define BCM6856_MDIO_CFG		0x04U
#define BCM6856_MDIO_CMD_START_BUSY	BIT(29)
#define BCM6856_MDIO_CMD_READ_FAIL	BIT(28)
#define BCM6856_MDIO_CMD_OP_SHIFT	26
#define BCM6856_MDIO_OP_C45_ADDR	0U
#define BCM6856_MDIO_OP_WR		1U
#define BCM6856_MDIO_OP_RD_C22		2U
#define BCM6856_MDIO_OP_RD_C45		3U
#define BCM6856_MDIO_CMD_PMD_SHIFT	21
#define BCM6856_MDIO_CMD_REG_SHIFT	16
#define BCM6856_MDIO_CFG_C22		BIT(0)
#define BCM6856_MDIO_CFG_KEEP_MASK	0xffffd00eU
#define BCM6856_MDIO_CFG_CLK_SET	0x000020c0U
#define BCM6856_POLL_FAST_NS		25000ULL	/* 25 us active burst */
#define BCM6856_POLL_MED_NS		100000ULL	/* 100 us light idle */
#define BCM6856_POLL_IDLE_NS		500000ULL	/* 500 us deep idle */
#define BCM6856_RNR_FW_NAME		"bcm6856/rnr_host_bridge.bin"
#define BCM6856_RNR_FW_FASTPATH		"bcm6856/rnr_natc_fastpath.bin"


#define OFF_RXW 0x10000
#define OFF_TXW 0x20000
#define OFF_DMA1 0x30000
#define OFF_SDMA1 0x40000
#define OFF_DISP 0x50000
#define OFF_BBH 0x100000
#define OFF_XRDP 0x200000
#define OFF_C1 0x400000
#define MMIO_SIZE 0x800000

static uint8_t mmio[MMIO_SIZE];
static uint8_t snap_mmio[MMIO_SIZE];
static uint8_t final_v8[MMIO_SIZE];
static int g_tewa = 1;
static int bcm6856_offload_lock;
static struct bcm6856_xrdp_priv *g_bcm6856_xrdp_priv;

struct trace_ent { u32 off; u32 width; u32 val; };
static struct trace_ent trace_log[20000];
static int trace_len;
static int nonzero_rxrstrst_writes;
static int sdma_src0_2e2d_writes;

struct bcm6856_port { int link, speed, duplex; void *ndev; };

struct bcm6856_xrdp_priv {
    uint8_t *bbh, *xrdp, *tx_c1_mem;
    void *dev;
    uint64_t fpm_phys;
    int hw_lock, state_lock, tx_lock;
    bool pon_configured, pon_tx_en, stopping, tx_core1_active, rx_running;
    u32 open_ports_mask;
    u32 pon_def_flow, pon_def_tcont, pon_mode, pon_omci_flow, pon_omci_tcont;
    u32 tx_seq[8];
    struct bcm6856_port *ports[8];
};

static bool of_machine_is_compatible(const char *s) {
    assert(strcmp(s, "tianyi,tewa-1108v") == 0);
    return g_tewa != 0;
}
static uint8_t *bcm6856_bbh_rx_wan_regs(struct bcm6856_xrdp_priv *p) { (void)p; return mmio + OFF_RXW; }
static uint8_t *bcm6856_bbh_tx_wan_regs(struct bcm6856_xrdp_priv *p) { (void)p; return mmio + OFF_TXW; }
static uint8_t *bcm6856_dma1_regs(struct bcm6856_xrdp_priv *p) { (void)p; return mmio + OFF_DMA1; }
static uint8_t *bcm6856_sdma1_regs(struct bcm6856_xrdp_priv *p) { (void)p; return mmio + OFF_SDMA1; }
static uint8_t *bcm6856_dsptchr_regs(struct bcm6856_xrdp_priv *p) { (void)p; return mmio + OFF_DISP; }
static int netif_carrier_ok(void *n) { (void)n; return 1; }
static void netif_carrier_off(void *n) { (void)n; }

static u32 readl(const volatile void *ptr) {
    u32 v;
    memcpy(&v, (const void *)ptr, 4);
    return v;
}
static u32 readl_relaxed(const volatile void *ptr) { return readl(ptr); }
static void record_w(const volatile void *ptr, u32 width, u32 v) {
    uintptr_t off = (uintptr_t)ptr - (uintptr_t)mmio;
    assert(off + width <= MMIO_SIZE);
    if (off == (uintptr_t)(OFF_RXW + BCM6856_BBH_RX_RXRSTRST) && width == 4 && v != 0)
        nonzero_rxrstrst_writes++;
    if (off == (uintptr_t)(OFF_SDMA1 + BCM6856_DMA_PERIPH_SOURCE(0)) && v == 0x2e2dU)
        sdma_src0_2e2d_writes++;
    trace_log[trace_len].off = (u32)off;
    trace_log[trace_len].width = width;
    trace_log[trace_len].val = v;
    trace_len++;
}
static void writel(u32 v, volatile void *ptr) {
    memcpy((void *)ptr, &v, 4);
    record_w(ptr, 4, v);
}
static void writel_relaxed(u32 v, volatile void *ptr) { writel(v, ptr); }
static void writeb_relaxed(u8 v, volatile void *ptr) {
    memcpy((void *)ptr, &v, 1);
    record_w(ptr, 1, v);
}
static void bcm6856_rx_engine_update_locked(struct bcm6856_xrdp_priv *priv) {
    priv->rx_running = (priv->pon_configured) || (priv->open_ports_mask != 0U);
}

""")
    print(TXCFG_HELPER)
    print("#define bcm6856_xrdp_pon_configure v8_pon_configure")
    print("#define tewa_cfe_viq13_idle v8_tewa_cfe_viq13_idle")
    print("#define tewa_rx_sample v8_tewa_rx_sample")
    print("#define tewa_rx_sample_read v8_tewa_rx_sample_read")
    print("#define tewa_wan_exclqcfg v8_tewa_wan_exclqcfg")
    print("#define tewa_keep_rx_credits v8_tewa_keep_rx_credits")
    print("#define tewa_sdma1_wan_in_slot6 v8_tewa_sdma1_wan_in_slot6")
    print(V8_GOLDEN)
    print("#undef bcm6856_xrdp_pon_configure")
    print("#undef tewa_cfe_viq13_idle")
    print("#undef tewa_rx_sample")
    print("#undef tewa_rx_sample_read")
    print("#undef tewa_wan_exclqcfg")
    print("#undef tewa_keep_rx_credits")
    print("#undef tewa_sdma1_wan_in_slot6")
    print("#define bcm6856_xrdp_pon_configure new_pon_configure")
    print(new_block)
    print("#undef bcm6856_xrdp_pon_configure")
    print(r"""
static void set32(u32 off, u32 v) { memcpy(mmio + off, &v, 4); }

static void build_snapshot(u32 seed) {
    uint32_t s = seed * 2654435761u + 1u;
    for (u32 i = 0; i < MMIO_SIZE; i++) {
        s = s * 1664525u + 1013904223u;
        mmio[i] = (uint8_t)(s >> 24);
    }
    /* Avoid uncontrolled queue head pops by default; specific cases override. */
    set32(OFF_DISP + BCM6856_DSPTCHR_QDES_HEAD(6), 64);
    set32(OFF_DISP + BCM6856_DSPTCHR_QDES_TAIL(6), 64);
    set32(OFF_DISP + BCM6856_DSPTCHR_QDES_HEAD(7), 65);
    set32(OFF_DISP + BCM6856_DSPTCHR_QDES_TAIL(7), 65);
    set32(OFF_DISP + BCM6856_DSPTCHR_CRDT_CFG(13), 0); /* make tewa_cfe_viq13_idle false for non-VIQ13 tests */
    set32(OFF_SDMA1 + BCM6856_DMA_PERIPH_SOURCE(0), 0x1111U);
    set32(OFF_SDMA1 + BCM6856_DMA_PERIPH_SOURCE(6), 0x2222U);
    set32(OFF_SDMA1 + BCM6856_DMA_NUM_OF_WRITES(0), 7);
    set32(OFF_SDMA1 + BCM6856_DMA_NUM_OF_WRITES(6), 12);
}

""")
    print(r"""
typedef int (*cfg_fn_t)(enum bcm6856_xrdp_pon_mode, bool);

static int exec_once(cfg_fn_t fn, int mode, bool enable, u32 flags, struct trace_ent *tr_out, int *tr_len, u32 stats[2]) {
    struct bcm6856_port port = { .link = 0, .speed = 0, .duplex = 0, .ndev = NULL };
    struct bcm6856_xrdp_priv p;
    memcpy(mmio, snap_mmio, MMIO_SIZE);
    memset(&p, 0, sizeof(p));
    p.xrdp = mmio + OFF_XRDP;
    p.bbh = mmio + OFF_BBH;
    p.tx_c1_mem = (flags & 4U) ? (mmio + OFF_C1) : NULL;
    p.tx_core1_active = (flags & 4U) ? true : false;
    p.ports[BCM6856_PORT_PON] = &port;
    p.pon_tx_en = (flags & 2U) ? true : false;
    p.fpm_phys = 0x100000ULL;
    g_bcm6856_xrdp_priv = &p;
    trace_len = 0;
    nonzero_rxrstrst_writes = 0;
    sdma_src0_2e2d_writes = 0;
    int rc = fn((enum bcm6856_xrdp_pon_mode)mode, enable != 0);
    memcpy(tr_out, trace_log, sizeof(struct trace_ent) * trace_len);
    *tr_len = trace_len;
    stats[0] = (u32)nonzero_rxrstrst_writes;
    stats[1] = (u32)sdma_src0_2e2d_writes;
    return rc;
}

static bool is_f3_mailbox_write(const struct trace_ent *e) {
    if (e->width != 1U)
        return false;
    return e->off == (u32)(OFF_BBH + BCM6856_BBH_PON_TX_CFG + 8U) ||
           e->off == (u32)(OFF_C1 + BCM6856_C1_PON_CFG + 8U);
}

static void compare_case(const char *name, int mode, bool enable, int tewa, u32 seed, u32 flags, int expect_rxrstrst_on, int expect_slot6_keep) {
    g_tewa = tewa;
    build_snapshot(seed);
    if (flags & 1U) {
        /* keep_credits warm-match setup */
        set32(OFF_DISP + BCM6856_DSPTCHR_VQ_EN, 0x3fU);
        set32(OFF_RXW + BCM6856_BBH_RX_ENABLE, 0U);
        set32(OFF_DISP + BCM6856_DSPTCHR_Q_LIMITS(6), (16U << 20) | 0x23ffU);
        set32(OFF_DISP + BCM6856_DSPTCHR_Q_LIMITS(7), 0x000043ffU);
        set32(OFF_RXW + BCM6856_BBH_RX_DBG_CREDITCNT, 16U);
        set32(OFF_RXW + BCM6856_BBH_RX_MACMODE, 3U);
        set32(OFF_RXW + BCM6856_BBH_RX_DISPVIQ, 0x0706U);
        set32(OFF_RXW + BCM6856_BBH_RX_EXCLQCFG, 0x0100U);
        set32(OFF_DISP + BCM6856_DSPTCHR_CRDT_CFG(6), 0x0002002dU);
        set32(OFF_DISP + BCM6856_DSPTCHR_CRDT_CFG(7), 0x0003002dU);
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_HEAD(6), 64);
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_TAIL(6), 64);
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_HEAD(6) + 4, 0);
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_HEAD(6) + 8, 0);
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_HEAD(7), 65);
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_TAIL(7), 65);
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_HEAD(7) + 4, 3);
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_HEAD(7) + 8, 3);
        set32(OFF_DISP + BCM6856_DSPTCHR_FLLDES_BUFAVAIL, 1009);
        set32(OFF_DISP + 0x4d0, 877);
        set32(OFF_DISP + 0x4d4, 877);
    }
    if (flags & 8U) {
        /* keep_slot6 warm-match setup */
        set32(OFF_SDMA1 + BCM6856_DMA_PERIPH_SOURCE(0), 0x2e1fU);
        set32(OFF_SDMA1 + BCM6856_DMA_PERIPH_SOURCE(6), 0x2dU);
        set32(OFF_SDMA1 + BCM6856_DMA_NUM_OF_WRITES(0), 5U);
        set32(OFF_SDMA1 + BCM6856_DMA_NUM_OF_WRITES(6), 32U);
    }
    if (flags & 16U) {
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_HEAD(6), 0);
        set32(OFF_DISP + BCM6856_DSPTCHR_QDES_TAIL(6), 0);
        set32(OFF_DISP + BCM6856_DSPTCHR_FLLDES_BUFAVAIL, 200);
        set32(OFF_DISP + BCM6856_DSPTCHR_FLLDES_HEAD, 10);
        set32(OFF_DISP + BCM6856_DSPTCHR_FLLDES_TAIL, 20);
        set32(OFF_DISP + BCM6856_DSPTCHR_FLLDES_BFOUT, 30);
    }
    memcpy(snap_mmio, mmio, MMIO_SIZE);

    static struct trace_ent tr_v8[20000], tr_new[20000];
    int n_v8 = 0, n_new = 0;
    u32 st_v8[2] = {0, 0}, st_new[2] = {0, 0};
    int rc_v8 = exec_once(v8_pon_configure, mode, enable, flags, tr_v8, &n_v8, st_v8);
    memcpy(final_v8, mmio, MMIO_SIZE);
    int rc_new = exec_once(new_pon_configure, mode, enable, flags, tr_new, &n_new, st_new);

    assert(rc_v8 == rc_new);
    if (expect_rxrstrst_on >= 0) {
        if ((int)(st_new[0] > 0) != expect_rxrstrst_on) {
            fprintf(stderr, "stats mismatch on %s: rc_v8=%d rc_new=%d st_v8=%u st_new=%u expected_on=%d n_new=%d (RXRSTRST off=%u)\n", name, rc_v8, rc_new, st_v8[0], st_new[0], expect_rxrstrst_on, n_new, (u32)(OFF_RXW + BCM6856_BBH_RX_RXRSTRST));
            for (int q = 0; q < 15 && q < n_new; q++) fprintf(stderr, "  #%d off=0x%x w=%u val=0x%x\n", q, tr_new[q].off, tr_new[q].width, tr_new[q].val);
        }
        assert((int)(st_new[0] > 0) == expect_rxrstrst_on);
        assert(st_v8[0] == st_new[0]);
    }
    if (expect_slot6_keep >= 0) {
        assert((st_new[1] == 0) == (expect_slot6_keep != 0));
        assert(st_v8[1] == st_new[1]);
    }

    /* Filter only F3 mailbox byte writes from v8 trace, then require identical sequence. */
    static struct trace_ent filt[20000];
    int nf = 0, removed = 0;
    for (int i = 0; i < n_v8; i++) {
        if (is_f3_mailbox_write(&tr_v8[i])) { removed++; continue; }
        filt[nf++] = tr_v8[i];
    }
    {
        bool is_dis = (!enable || mode == BCM6856_XRDP_PON_NONE);
        int expected_removed = is_dis ? (((flags & 4U) != 0U) ? 2 : 1) : 1;
        if (removed != expected_removed)
            fprintf(stderr, "removed mismatch %s: got %d expected %d\n", name, removed, expected_removed);
        assert(removed == expected_removed);
    }
    if (nf != n_new) {
        fprintf(stderr, "FAIL %s: filtered v8 writes=%d new writes=%d\n", name, nf, n_new);
        assert(nf == n_new);
    }
    for (int i = 0; i < nf; i++) {
        if (filt[i].off != tr_new[i].off || filt[i].width != tr_new[i].width || filt[i].val != tr_new[i].val) {
            fprintf(stderr, "FAIL %s at write #%d: v8 (%u,%u,0x%x) vs new (%u,%u,0x%x)\n",
                    name, i, filt[i].off, filt[i].width, filt[i].val,
                    tr_new[i].off, tr_new[i].width, tr_new[i].val);
            assert(0);
        }
    }
    /* New code must not touch the removed F3 mailbox bytes; v8 differs there only because of F3. */
    {
        bool is_disable = (!enable || mode == BCM6856_XRDP_PON_NONE);
        u32 b8 = (u32)(OFF_BBH + BCM6856_BBH_PON_TX_CFG + 8U);
        u32 c8 = (u32)(OFF_C1 + BCM6856_C1_PON_CFG + 8U);
        assert(final_v8[b8] == 0U);
        assert(mmio[b8] == (is_disable ? snap_mmio[b8] : 0U));
        if (flags & 4U) {
            assert(mmio[c8] == (is_disable ? snap_mmio[c8] : 0U));
        }
    }
    for (u32 k = 0; k < MMIO_SIZE; k++) {
        if (k == (u32)(OFF_BBH + BCM6856_BBH_PON_TX_CFG + 8U))
            continue;
        if (k == (u32)(OFF_C1 + BCM6856_C1_PON_CFG + 8U))
            continue;
        if (final_v8[k] != mmio[k]) {
            fprintf(stderr, "FAIL %s: final mmio differs at 0x%x (%02x vs %02x)\n", name, k, final_v8[k], mmio[k]);
            assert(0);
        }
    }
    printf("  [trace ok] %-28s writes=%4d (removed F3=%d)\n", name, n_new, removed);
}

int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    compare_case("ep10g cold TEWA", BCM6856_XRDP_PON_EPON10G, true, 1, 1, 0, 1, 0);
    compare_case("ep10g warm keep_credits", BCM6856_XRDP_PON_EPON10G, true, 1, 2, 1, 0, 0);
    compare_case("ep10g keep_slot6", BCM6856_XRDP_PON_EPON10G, true, 1, 3, 8, 1, 1);
    compare_case("ep10g both warm + tx_core1", BCM6856_XRDP_PON_EPON10G, true, 1, 4, 1 | 8 | 4, 0, 1);
    compare_case("ep10g QDES empty FLL pop", BCM6856_XRDP_PON_EPON10G, true, 1, 5, 16, 1, 0);
    compare_case("ep10g pon_tx_en already true", BCM6856_XRDP_PON_EPON10G, true, 1, 6, 1 | 2, 1, 0);
    compare_case("ep10g disable", BCM6856_XRDP_PON_EPON10G, false, 1, 7, 0, 0, -1);
    compare_case("ep10g disable tx_core1", BCM6856_XRDP_PON_NONE, false, 1, 8, 4, 0, -1);
    compare_case("ep10g non-TEWA board", BCM6856_XRDP_PON_EPON10G, true, 0, 9, 0, 1, 0);
    compare_case("xgpon non-VIQ13", BCM6856_XRDP_PON_XGPON, true, 1, 10, 0, 1, 0);
    puts("[OK] v8 vs self-contained EPON10G MMIO write trace and final memory state match across 10 scenarios");
    return 0;
}
""")

if __name__ == "__main__":
    main()
