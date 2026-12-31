#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the patched GN28L97B driver against memory-only test doubles."""

import hashlib
from pathlib import Path


KMOD = Path("feeds/bcm685xx/bcm6856-pon/kmod")


def checked(name, digest):
    text = (KMOD / name).read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != digest:
        raise SystemExit(f"unexpected Build-19 optical driver: {name}")
    return text


def between(text, start, end):
    pos = text.index(start)
    return text[pos:text.index(end, pos)]


header = checked("bcm6856_pon.h",
                 "f7dab676c3543ef4d922d26a11c4de9fd18557827feef3d2e499c1b3265219c3")
bob = checked("bcm6856_pon_bob.c",
              "204b4e70db0fecb09cfc7e754dcc1888d00aecbe5f72e962d6822a6839210903")
main = checked("bcm6856_pon_main.c",
               "313e02af4992f733aa3b883b636546fbf74b3221e4e0a0a04c75b34a441195fe")

print(r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int16_t s16;
typedef int32_t s32;
#define BIT(n) (1U << (n))
''')
print(between(header, "#define PON_LASER_INH_USER_DIS", "#define BCM6856_POWER_MDBM_DARK"))
print(between(header, "enum bcm6856_pon_mode {", "struct bcm6856_serdes_state {"))
print(r'''
struct bcm6856_pon_dev {
    struct bcm6856_bob_state bob;
    struct { u32 laser_inhibit_mask; bool loopback_active; } mac;
    struct { bool dig_lpbk; } serdes;
    enum bcm6856_pon_mode mode, active_mode;
    enum bcm6856_pon_state state;
    bool laser_tx_allow, tdma_ready, enabled, stopping, o7_emergency_stop;
    char laser_interlock_reason[32];
    int *los_gpio, *tx_power_gpio;
};

static struct bcm6856_pon_dev dev, *g_pon_dev = &dev;
static int rail, los, starts, reads, error_at, settle_ms;
static bool oe, lost_page, stuck, no_ddm, settled, persistent;
static u8 status, control, fault, p80_fault, off_power;

#define gpiod_get_value_cansleep(pin) (*(pin))
#define gpiod_set_value_cansleep(pin, v) do { *(pin) = (v); starts += (v); } while (0)
#define bcm6856_pon_serdes_set_laser_oe(p, v) (oe = (v))
#define bcm6856_pon_serdes_get_laser_oe(p) (oe)
#define msleep(v) do { settle_ms += (v); settled = true; } while (0)
#define bcm6856_pon_uw01_to_mdbm(n) (0)
#define bcm6856_pon_mode_supported_by_bob(p, mode) (true)
#define bcm6856_pon_log_event(...) ((void)0)
#define dev_warn(...) ((void)0)
#define strscpy(d, s, n) snprintf(d, n, "%s", s)
#define jiffies 0U
#define bob_write_runtime_password(p) (0)

static int bob_i2c_read(struct bcm6856_pon_dev *p, u8 reg, u8 *out, size_t len)
{
    memset(out, 0, len);
    if (reg == GN28L97B_REG_DDM_START) {
        if (++reads == error_at && no_ddm) return -EIO;
        out[2] = 0x80; /* plausible supply voltage */
        out[7] = off_power;
        out[9] = 55;
        out[GN28L97B_REG_STATUS - reg] = status |
            ((reads == error_at && (!settled || persistent)) ? fault : 0);
    } else {
        assert(reg == 0x80);
        if (reads == error_at && lost_page) return -EIO;
        out[GN28L97B_P80_REG_CTRL - reg] = control;
        if (reads >= error_at) out[GN28L97B_P80_REG_STATUS - reg] = p80_fault;
    }
    return 0;
}

static int bob_i2c_write_u8(struct bcm6856_pon_dev *p, u8 reg, u8 value)
{
    if (reg == GN28L97B_REG_STATUS) status = value;
    if (reg == GN28L97B_P80_REG_CTRL && !stuck) control = value;
    return 0;
}

static int bob_i2c_read_u8(struct bcm6856_pon_dev *p, u8 reg, u8 *value)
{
    *value = reg == GN28L97B_REG_STATUS ? status :
             reg == GN28L97B_P80_REG_CTRL ? control : 0;
    return 0;
}
''')
print(between(bob, "void bcm6856_pon_bob_force_laser_off(", "\n/* -----"))
print(r'''
struct kobject; struct kobj_attribute;
#define mutex_lock(lock) ((void)0)
#define mutex_unlock(lock) ((void)0)
#define time_after_eq(a,b) (false)
#define sysfs_emit(buf, ...) snprintf(buf, 4096, __VA_ARGS__)
#define sysfs_emit_at(buf, n, ...) snprintf(buf+n, 4096-n, __VA_ARGS__)
''')
print(between(main, "static ssize_t optical_show(", "static struct kobj_attribute attr_optical")
      .replace("ssize_t", "int"))
print(r'''
static void reset_fixture(void)
{
    memset(&dev, 0, sizeof(dev));
    dev.enabled = dev.tdma_ready = dev.bob.calibrated = dev.bob.cal.valid = true;
    dev.bob.adap = (void *)&dev;
    dev.tx_power_gpio = &rail;
    dev.los_gpio = &los;
    dev.mode = dev.active_mode = BCM6856_PON_MODE_EPON_D10G;
    rail = los = starts = reads = settle_ms = 0;
    oe = lost_page = stuck = no_ddm = settled = persistent = false;
    error_at = 2;
    status = GN28L97B_STATUS_SOFT_TX_DIS;
    control = GN28L97B_P80_ROGUE_INHIBIT;
    fault = p80_fault = off_power = 0;
}

static void rejected(const char *reason, int expected_starts)
{
    assert(bcm6856_pon_bob_set_tx_allow(&dev, true) == -EPERM);
    assert(!dev.laser_tx_allow && !dev.bob.laser_tx_enabled);
    assert(!oe && !rail && (status & GN28L97B_STATUS_SOFT_TX_DIS));
    assert(starts == expected_starts && dev.mac.laser_inhibit_mask);
    assert(!strcmp(dev.laser_interlock_reason, reason));
}

int main(void)
{
    char buf[4096];
    struct tewa_tx_sample *first = &dev.bob.first_tx;
    const char *reason;

    reset_fixture();
    fault = GN28L97B_STATUS_TX_FAULT;
    persistent = true;
    rejected("tx_fault", 1);
    assert(settle_ms == 300 && dev.bob.rogue_latched && !dev.bob.tx_monitor_latched);
    assert(!first->allowed && first->gpio && !first->oe && first->p80_valid);
    assert(!first->p80_ctrl && first->status == fault);
    assert(!bcm6856_pon_bob_poll_ddm(&dev) && !dev.bob.tx_fault);
    assert(bcm6856_pon_bob_check_interlocks(&dev, &reason) == -EPERM);
    assert(!strcmp(reason, "rogue_onu"));
    int size = optical_show(NULL, NULL, buf);
    assert(size > 0 && size < 4096 && size == (int)strlen(buf));
    assert(strstr(buf, "tx_fault=0\n") && strstr(buf, "rogue_latched=1\n"));
    assert(strstr(buf, "first_tx_phase=settle\n"));
    assert(strstr(buf, "first_tx_source=tx_fault\n") && strstr(buf, "first_tx_a2=0x04\n"));
    off_power = 101;
    assert(!bcm6856_pon_bob_poll_ddm(&dev));
    assert(!strcmp(first->source, "tx_fault") && !first->power_0p1uw);

    reset_fixture();
    error_at = 1; fault = GN28L97B_STATUS_TX_FAULT;
    rejected("tx_fault", 0);
    assert(!first->allowed && !strcmp(first->phase, "precheck"));

    reset_fixture();
    p80_fault = GN28L97B_P80_ROGUE_LATCH_BIT;
    rejected("rogue_onu", 1);
    assert(first->p80_status == p80_fault && !strcmp(first->source, "p80_fault"));

    reset_fixture();
    off_power = 101;
    rejected("rogue_onu", 0);
    assert(!strcmp(first->source, "unarmed_ddm"));

    for (int check = 1; check <= 3; check++) {
        reset_fixture();
        error_at = check; lost_page = true;
        rejected("tx_monitor_unverified", check > 1);
        assert(!first->p80_valid && !first->p80_ctrl && !first->p80_status);
        assert(first->ddm_valid && !strcmp(first->source, "p80_unavailable"));
        assert(!dev.bob.rogue_latched && dev.bob.tx_monitor_latched == (check == 3));
        if (check == 3) {
            assert(!bcm6856_pon_bob_poll_ddm(&dev) && dev.bob.p80_valid);
            assert(bcm6856_pon_bob_check_interlocks(&dev, &reason) == -EPERM);
            assert(dev.bob.critical_alarm && !strcmp(reason, "tx_monitor_unverified"));
        }

        reset_fixture();
        error_at = check; no_ddm = true;
        rejected("bob_not_present", check > 1);
        assert(!first->ddm_valid && !first->p80_valid && !first->status);
        assert(!strcmp(first->source, "ddm_unavailable"));
    }

    reset_fixture();
    stuck = true;
    rejected("tx_monitor_unverified", 1);
    assert(!strcmp(first->source, "monitor_inhibited") && dev.bob.tx_monitor_latched);

    reset_fixture();
    dev.tdma_ready = false;
    rejected("tdma_not_ready", 0);
    assert(!first->source);
    reset_fixture();
    dev.o7_emergency_stop = true;
    rejected("o7_emergency_stop", 0);
    reset_fixture();
    dev.bob.cal.valid = false;
    rejected("bob_not_calibrated", 0);

    reset_fixture();
    assert(!bcm6856_pon_bob_set_tx_allow(&dev, true));
    assert(starts == 1 && reads == 3 && settle_ms == 300 && oe && rail && !first->source);
    error_at = 4; lost_page = true;
    assert(!bcm6856_pon_bob_poll_ddm(&dev));
    assert(dev.bob.tx_monitor_latched && !strcmp(first->phase, "poll"));
    assert(dev.mac.laser_inhibit_mask && !dev.bob.laser_tx_enabled);
    assert(!bcm6856_pon_bob_set_tx_allow(&dev, false) && !oe && !rail);
    assert(!strcmp(first->source, "p80_unavailable"));

    reset_fixture();
    fault = GN28L97B_STATUS_TX_FAULT;
    assert(!bcm6856_pon_bob_set_tx_allow(&dev, true));
    assert(settle_ms == 300 && reads == 3 && oe && rail);
    assert(!first->source && !dev.bob.rogue_latched && !dev.bob.tx_monitor_latched);
    puts("[OK] TEWA TX guard: transient A2 / settle / P80 / missing readback / monitor latch / off / original interlocks");
    return 0;
}
''')
