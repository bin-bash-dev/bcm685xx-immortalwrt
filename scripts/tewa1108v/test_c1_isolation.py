#!/usr/bin/env python3
"""Run the patched XRDP classifier and C1 snapshot against synthetic inputs."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

xr = Path('target/linux/bcmbca/files-6.18/drivers/net/ethernet/broadcom/bcm6856_xrdp/bcm6856_xrdp_main.c').parent
main = (xr / 'bcm6856_xrdp_main.c').read_text()
header = (xr / 'bcm6856_xrdp.h').read_text()
debug = (xr / 'bcm6856_debug.c').read_text()
worker = Path('feeds/bcm685xx/bcm6856-rnr-offload/runner/rnr_worker.S').read_text()

assert main.count('u8 q = bcm6856_c1_skb_queue(port, skb);') == 2
raw = main.split('static int bcm6856_do_pon_xmit_raw(', 1)[1].split('\n}', 1)[0]
assert 'const u8 q = 7U;' in raw and 'priv->tx_c1_prod[q]' in raw
assert 'WRITE_ONCE(priv->tewa_c1_split, tewa_ep10g);' in main and 'WRITE_ONCE(priv->tewa_c1_split, false);' in main
assert main.count('priv->tewa_posts++;') == 2 and 'tewa_pon_backpressure' not in raw
assert main.index('if (tewa_pon_backpressure(port, wan_tcont))') < main.index('u32 raw_tok = readl_relaxed')
assert 'port->is_pon && READ_ONCE(port->priv->tewa_c1_split)' in main
assert 'hrtimer_cancel(&port->tewa_retry)' in main
assert 'of_machine_is_compatible("tianyi,tewa-1108v")' in main
assert re.search(r'\.equ TX_Q_CONS,\s+0x00a0\b', worker)
assert re.search(r'\.equ TX_Q0_BASE,\s+0x0800\b', worker)
assert re.search(r'txq_wan_chk_room:\s+cmpi\s+r9, 5\s+blo[.]0\s+txq_wan_emit\s+cbz[.]0\s+r25, txq_defer_queue', worker)
defer = worker.split('txq_defer_queue:', 1)[1].split('txq_resync_cnt:', 1)[0]
assert 'txq_queue_done' in defer and 'txq_slot_advance' not in defer and '[r20' not in defer
assert re.search(r'txq_step_down:\s+subi\s+r18, r18, 1', worker)

def function(source, name):
    start = source.index(name + '(')
    return source[source.rindex('\n', 0, start):source.index('\n}', start)+2] + '\n'

defines = '\n'.join(line for line in header.splitlines() if re.match(
    r'#define BCM6856_(TCAM_SKB_PRIO_(MASK|MAGIC)|TX_C1_NUM_QUEUES|PON_MAX_TCONTS|PON_MAX_MTU|C1_WAN_(HOST|FP)_CNT|BBH_WAN_TX_SEQ)\b', line))
functions = function(main, 'bcm6856_classify_tx_queue') + function(main, 'bcm6856_c1_skb_queue')
for name in ('tewa_pon_busy','tewa_pon_retry','tewa_pon_backpressure'):
    functions += function(main, name)
functions += function(main,'tewa_stalled')
functions += function(main,'tewa_align_frame')
watch = header[header.index('struct tewa_tx_watch {'):]
watch = watch[:watch.index('};')+2]
recovery = function(main,'tewa_tx_progress')
assert 'flush' not in recovery and 'write' not in recovery and 's->timeouts++' in recovery
tx = function(main,'bcm6856_ndo_start_xmit')
assert tx.rindex('return NETDEV_TX_BUSY') < tx.index('align = tewa_align_frame(port, skb)')
assert tx.index('skb_put_padto(skb, skb->len + 1U)') < tx.index('u32 raw_tok = readl_relaxed')
assert tx.count('priv->tewa_watch.aligned += align;') == 2
assert 'align_frame' not in raw and 'skb_put_padto' not in raw and 'odd_raw += len & 1U' in raw
assert 'bcm6856_xrdp_pon_flush_tcont' not in recovery
assert main.count('txw + BCM6856_BBH_TX_WAN_FLUSH);') == 2
snapshot = function(debug, 'bcm6856_c1_tx_show')
assert not re.search(r'write[bwl]|BBH_(?:TX_DBG|RX_PM)', snapshot)
source = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32;
typedef unsigned long long u64;
''' + watch + r'''
struct hrtimer { int state; };
enum hrtimer_restart { INACTIVE };
#define ETH_HLEN 14
#define ETH_ZLEN 60U
#define ETH_P_8021Q 0x8100
#define ETH_P_8021AD 0x88a8
#define ETH_P_IP 0x0800
#define ETH_P_IPV6 0x86dd
#define ETH_P_ARP 0x0806
#define ETH_P_PAE 0x888e
#define ETH_P_PPP_DISC 0x8863
#define ETH_P_PPP_SES 0x8864
#define IPPROTO_ICMP 1
#define IPPROTO_TCP 6
#define IPPROTO_UDP 17
#define IPPROTO_ICMPV6 58
#define unlikely(x) (x)
#define min_t(t,x,y) ((t)(x)<(t)(y)?(t)(x):(t)(y))
''' + defines + r'''
struct sk_buff { u8 *data; u32 len, headlen, mark, priority; };
struct bcm6856_xrdp_priv {
    bool tewa_c1_split, tx_core1_active, pon_configured, stopping;
    u32 tewa_data_slot; u64 tewa_waits, tewa_posts; bool tx_pktgen_quiesced;
    struct tewa_tx_watch tewa_watch;
    u8 *tx_c1_mem, *bbh; u32 tx_c1_prod[8], pon_def_tcont;
};
struct bcm6856_port { struct bcm6856_xrdp_priv *priv; bool is_pon, opened;
    u8 tewa_retries; void *ndev; struct hrtimer tewa_retry; };
static u32 skb_headlen(const struct sk_buff *s) { return s->headlen; }
static int skb_copy_bits(const struct sk_buff *s, u32 off, u8 *d, u32 n) {
    assert(off+n <= s->len); memcpy(d,s->data+off,n); return 0;
}
static u16 get_unaligned_be16(const u8 *p) { return (p[0]<<8)|p[1]; }
static u8 mem[0x1800], bbh[0x2000];
static u32 bcm6856_be32_read(const u8 *p) {
    assert(p>=mem && p<=mem+sizeof(mem)-4);
    return ((u32)get_unaligned_be16(p)<<16)|get_unaligned_be16(p+2);
}
static char logbuf[1024];
struct seq_file { void *private; };
#define __iomem
#define READ_ONCE(x) (x)
#define readb_relaxed(p) (*(u8 *)(p))
#define spin_lock_bh(p) ((void)0)
#define spin_unlock_bh(p) ((void)0)
#define seq_printf(s, ...) snprintf(logbuf+strlen(logbuf),sizeof(logbuf)-strlen(logbuf),__VA_ARGS__)
#define seq_puts(s,v) seq_printf(s,"%s",v)
#define rmb() ((void)0)
#define HRTIMER_NORESTART 0
#define HRTIMER_MODE_REL_SOFT 1
#define NSEC_PER_USEC 1000
#define ns_to_ktime(v) (v)
#define container_of(ptr,t,f) ((t*)((u8*)(ptr)-__builtin_offsetof(t,f)))
static int running, stopped, wait_ns;
static int netif_running(void *p) { return running; }
static void netif_wake_queue(void *p) { stopped=0; }
static void netif_stop_queue(void *p) { stopped=1; }
static void bcm6856_tx_flush_doorbell_locked(void *p) {}
static void hrtimer_start(struct hrtimer *timer, int ns, int mode) { wait_ns=ns; }
''' + functions + snapshot + r'''
int main(void) {
    struct bcm6856_xrdp_priv p = { .tx_c1_mem=mem, .bbh=bbh };
    struct bcm6856_port lan={&p,false}, pon={&p,true};
    u8 data[128]={0};
    struct sk_buff skb = { .data=data, .len=128, .headlen=128 };
    struct seq_file s={&p};
    for (u32 q=0; q<8; q++) {
        skb.mark=0x08000000U | (q<<24);
        p.tewa_c1_split=false;
        assert(bcm6856_c1_skb_queue(&lan,&skb)==q);
        assert(bcm6856_c1_skb_queue(&pon,&skb)==(q<7?q:6));
        p.tewa_c1_split=true;
        assert(bcm6856_c1_skb_queue(&lan,&skb)==(q<7?q:6));
        assert(bcm6856_c1_skb_queue(&pon,&skb)==(q<6?q:5));
    }
    skb.mark=0;
    for (u32 i=0; i<5; i++) {
        memset(data,0,sizeof(data)); data[12]=8; data[14]=0x45;
        if (i==0) data[13]=6; /* ARP */
        if (i==1) data[23]=1; /* ICMP */
        if (i==2) { data[23]=6; data[35]=22; }
        if (i==3) { data[12]=0x86; data[13]=0xdd; data[14]=0x60; data[20]=58; }
        if (i==4) { data[12]=0x81; data[16]=8; data[17]=6; skb.headlen=8; }
        p.tewa_c1_split=false;
        assert(bcm6856_c1_skb_queue(&lan,&skb)==7);
        p.tewa_c1_split=true;
        assert(bcm6856_c1_skb_queue(&lan,&skb)==6);
    }
    assert(!bcm6856_c1_tx_show(&s,NULL) && strstr(logbuf,"active=0"));
    p.tx_core1_active=p.pon_configured=true;
    /* Exercise actual eligibility, including the PPP peer controls (66/67B). */
    u8 pkt[2048]={0}; struct sk_buff z={.data=pkt,.len=67,.headlen=4};
    for (u32 q=0;q<=2;q++) {
        u32 off=14+q*4; memset(pkt,0,sizeof(pkt));
        if (q) { pkt[12]=0x81; pkt[13]=0; }
        if (q==2) {pkt[16]=0x88; pkt[17]=0xa8;}
        pkt[off-2]=0x88; pkt[off-1]=0x64; pkt[off]=0x11;
        for (u32 n=60;n<=2047;n++) {
            z.len=n; u32 plen=n-off-6;
            pkt[off+4]=plen>>8; pkt[off+5]=plen;
            assert(tewa_align_frame(&pon,&z)==(n%2 && n<BCM6856_PON_MAX_MTU));
            assert(!tewa_align_frame(&lan,&z));
        }
        z.len=67; pkt[off+4]=0; pkt[off+5]=z.len-off-6;
        pkt[off-1]=0x63; assert(tewa_align_frame(&pon,&z));
        pkt[off+5]--; assert(!tewa_align_frame(&pon,&z)); /* trailer */
        pkt[off-1]=0x09; assert(!tewa_align_frame(&pon,&z)); /* slow protocols */
        pkt[off-2]=8; pkt[off-1]=0; pkt[off]=0x45; pkt[off+3]=z.len-off;
        assert(tewa_align_frame(&pon,&z));
        pkt[off-2]=0x86; pkt[off-1]=0xdd; pkt[off]=0x60; pkt[off+5]=z.len-off-40;
        assert(tewa_align_frame(&pon,&z));
        p.tewa_c1_split=false; assert(!tewa_align_frame(&pon,&z)); p.tewa_c1_split=true;
        p.tx_core1_active=false; assert(!tewa_align_frame(&pon,&z)); p.tx_core1_active=true;
    }
    puts("PASS: TQ tail eligibility, 60..2047B, PPPoE/IP, 0..2 VLAN, LAN/raw exclusions");
    mem[0xbc+2]=0x17; mem[0xbc+3]=0xf0; /* Q7 slot 31 */
    mem[0x17f0]=0x80; mem[0x17f7]=0x2e;
    mem[0xb8]=0xff; /* bad Q6 offset must not be followed */
    mem[BCM6856_C1_WAN_HOST_CNT]=2; bbh[BCM6856_BBH_WAN_TX_SEQ]=253;
    logbuf[0]=0; assert(!bcm6856_c1_tx_show(&s,NULL));
    assert(strstr(logbuf,"inflight=5\n"));
    assert(strstr(logbuf,"q7 prod=0 cons=31 valid=1 dest=46 stable=1"));
    assert(strstr(logbuf,"q6 prod=0 cons=0 valid=0 dest=0 stable=0"));
    /* Ownership hand-off, FIFO wrap, transient hardware lead and retry. */
    memset(mem,0,sizeof(mem)); memset(bbh,0,sizeof(bbh));
    p.tewa_data_slot=0x1200; mem[0x1200]=0x80; mem[0x1207]=0x2e;
    assert(tewa_pon_busy(&p,0));
    mem[0x1207]=0x20; assert(!tewa_pon_busy(&p,0) && !p.tewa_data_slot);
    p.tx_c1_prod[7]=0; mem[0x17f0]=0x80; assert(tewa_pon_busy(&p,0));
    mem[0x17f0]=0;
    for (u32 d=0; d<256; ++d) {
        mem[BCM6856_C1_WAN_HOST_CNT]=253; mem[BCM6856_C1_WAN_FP_CNT]=9;
        bbh[BCM6856_BBH_WAN_TX_SEQ]=(u8)(262-d);
        assert(tewa_pon_busy(&p,0)==(d>=5 && d<128));
    }
    bbh[BCM6856_BBH_WAN_TX_SEQ]=1; p.tewa_c1_split=false;
    assert(!tewa_pon_busy(&p,0)); p.tewa_c1_split=true;
    p.tx_core1_active=false; assert(!tewa_pon_busy(&p,0)); p.tx_core1_active=true;
    assert(!tewa_pon_busy(&p,BCM6856_PON_MAX_TCONTS));
    pon.opened=true; running=1;
    for (int n=0;n<10;n++) {
        assert(tewa_pon_backpressure(&pon,0) && stopped && p.tewa_waits==n+1U);
        assert(wait_ns==(n<8?100000:1000000));
        tewa_pon_retry(&pon.tewa_retry); assert(!stopped);
    }
    stopped=1; pon.opened=false; tewa_pon_retry(&pon.tewa_retry); assert(stopped);
    pon.opened=true; p.stopping=true; tewa_pon_retry(&pon.tewa_retry); assert(stopped);
    p.stopping=false; bbh[BCM6856_BBH_WAN_TX_SEQ]=6;
    assert(!tewa_pon_backpressure(&pon,0) && !pon.tewa_retries);
    /* At 1..4 the old all-zero predicate starved the qdisc. */
    for (int n=1;n<=4;n++) {
        bbh[BCM6856_BBH_WAN_TX_SEQ]=6-n;
        assert(!tewa_pon_backpressure(&pon,0));
    }
    struct tewa_tx_watch *w=&p.tewa_watch;
    assert(!tewa_stalled(w,4306,1,210,0,205));
    assert(!tewa_stalled(w,4306,1,210,0,205)); /* no waiter */
    assert(tewa_stalled(w,4306,2,210,0,205));
    assert(!tewa_stalled(w,4306,3,210,0,205));
    assert(!tewa_stalled(w,4311,4,215,0,210)); /* just returned 5 */
    assert(!tewa_stalled(w,4313,5,217,0,216));
    assert(!w->fired);
    assert(!tewa_stalled(w,4317,6,221,0,216));
    assert(!tewa_stalled(w,4573,7,221,0,216)); /* 8-bit wrap, full counter changed */
    assert(!tewa_stalled(w,4573,8,222,0,217));
    assert(tewa_stalled(w,4573,9,222,0,217));
    memset(w,0,sizeof(*w));
    for (u32 n=0;n<256;n++) {
        assert(!tewa_stalled(w,4558,n,121,85,201)); /* ungoverned fast path */
        if(n!=5) {
            assert(!tewa_stalled(w,4558,2*n,121,0,(u8)(121-n)));
            assert(!tewa_stalled(w,4558,2*n+1,121,0,(u8)(121-n)));
        }
    }
    puts("PASS: nonzero progress, exact 5 with pressure, wrap, rearm and diagnostic-only lockout");
    puts("PASS: pre-allocation hold and timer, all 256 credit deltas, C1 owner, LAN reuse, shutdown");
    puts("PASS: C1 FPM/SBPM call sites; all 8 classes, ARP/ICMP/SSH/IPv6/VLAN, Q7 raw, cursor bounds and sequence wrap");
    return 0;
}
'''

fd, filename = tempfile.mkstemp(suffix='.exe' if os.name == 'nt' else '')
os.close(fd)
try:
    cc = sys.argv[1:] or ['cc']
    subprocess.run(cc + ['-std=gnu11','-Wall','-Werror','-x','c','-','-o',filename],
                   input=source.encode(), check=True)
    subprocess.run([filename], check=True)
finally:
    Path(filename).unlink(missing_ok=True)
