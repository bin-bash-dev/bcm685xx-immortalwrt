#!/usr/bin/env python3
"""Offline tests for the package, boot gates and private local health snapshots."""
from pathlib import Path
import subprocess
import unittest

import stage_firmware as stage

SPLIT = stage.SRC / "split"
FILES = SPLIT / "files"


def shell(code, input_data=""):
    return subprocess.run(["dash", "-c", code], input=input_data, capture_output=True, text=True, cwd=stage.SRC)


class Integration(unittest.TestCase):
    def test_manifest_and_persistence(self):
        assets = (SPLIT / 'install.sh').read_text(encoding='utf-8').split("paths='\n")[1].split("\n'")[0].splitlines()
        files = {p.relative_to(FILES).as_posix() for p in FILES.rglob("*") if p.is_file()}
        self.assertEqual(sorted(files), assets)
        self.assertFalse(any(p.is_symlink() for p in FILES.rglob("*")))
        self.assertNotIn("usr/libexec/tewa-cores/mihomo", files)
        keep = (FILES / "lib/upgrade/keep.d/tewa-center").read_text().splitlines()
        self.assertEqual(len(keep), len(set(keep)))
        self.assertTrue(all(x.startswith("/etc/tewa-center/") for x in keep))
        self.assertIn("/etc/tewa-center/sources/", keep)
        self.assertNotIn("/etc/tewa-center/rules/", keep)
        self.assertIn("option auto_takeover '0'", (FILES / 'etc/config/tewa_center').read_text())
        self.assertIn("tailscale", stage.DISABLED.split())
        for app in ("adg", "mihomo", "mosdns"):
            self.assertIn("tewa-" + app, stage.DISABLED.split())

    def test_ubi_limits(self):
        for free, cap, result in ((0, 183, None), (1434, 183, None), (17, 400, None),
                                  (19, 400, 200), (1434, 1500, 1500), (1434, 2022, 1615),
                                  (2000, 4000, None), ("bad", 182, None)):
            r = shell(f". ./storage/guard.sh; tewa_target_lebs 183 {free} {cap}")
            self.assertEqual(r.returncode == 0, result is not None, (free, cap, r.stderr))
            if result is not None:
                self.assertEqual(r.stdout.strip(), str(result))
        for name in ("guard.sh", "ids.sh"):
            text = (stage.SRC / "storage" / name).read_text()
            self.assertNotRegex(text, r"ubirmvol|ubiformat|ubiupdatevol|fw_setenv|saveenv|reboot")

    def test_next_upgrade_reserves_original_ids(self):
        rules = (stage.SRC / "storage/ids.sh").read_text()
        before = "CI_KERNPART=owrt; CI_ROOTPART=owrt; kern_ubidev=ubi0; data_ubidev=ubi0; kern_ubivol=ubi0_7; data_ubivol=ubi0_8; "
        code = before + 'choose() {\n' + rules + '\n echo "$tewa_fit_id:$tewa_data_id"; } ; choose'
        self.assertEqual(shell(code).stdout.strip(), "-n 24:-n 25")
        busy = code.replace('[ -e "/sys/class/ubi/${kern_ubidev}_$candidate" ]', '[ "$candidate" -gt 0 ]')
        self.assertNotEqual(shell(busy).returncode, 0)
        self.assertNotEqual(shell(code.replace("data_ubidev=ubi0", "data_ubidev=ubi1")).returncode, 0)

    def test_health(self):
        base = dict(boot="c0ffee", uptime=10, ppp_uptime=6, inpkt=7, nosbpm=7587, nosdma=0,
                    dispcong=0, timeouts=0, oam_rx=1, oam_tx=1, epon_mpcp_gates=12, epon_rx_crc_err=0,
                    crc=12, mpcp_dereg_cnt=2, los=0, tx_fault=0, rogue_latched=0, rogue_alarm=0,
                    rogue_onu=0, critical_alarm=0, safety_trips=0, registered=1, service_ready=1)
        nxt = dict(base, uptime=20, ppp_uptime=16, inpkt=8, oam_rx=4, oam_tx=6, epon_mpcp_gates=18, crc=18)
        def fmt(v):
            return "".join(f"{k}={val}\n" for k, val in v.items())
        for extra, status in (({}, 0), ({"boot":"other"}, 2), ({"rogue_onu":1}, 3),
                              ({"inpkt":7, "nosbpm":7589}, 4), ({"oam_rx":1}, 5),
                              ({"ppp_uptime":8}, 5), ({"nosbpm":7588}, 6), ({"timeouts":1}, 6)):
            r = shell("dash ./split/files/usr/sbin/tewa-health compare", fmt(base) + fmt({**nxt, **extra}))
            self.assertEqual(r.returncode, status, (extra, r.stdout, r.stderr))


if __name__ == "__main__":
    unittest.main()
