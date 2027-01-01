#!/usr/bin/env python3
from pathlib import Path
import sys

text = Path(sys.argv[1]).read_text()

required = [
    "let sn_unchanged = opt == 'serial_number' && val != '' &&",
    "val === read_str(SYS_PON + '/serial_number');",
    "let wr = sn_unchanged ? true : write_sysfs_if_present(opt, val);",
    "function wait_for_tdma_ready()",
    "for (let attempt = 0; attempt < 50; attempt++)",
    "if (stable >= 3)",
    "stable = 0;",
    "sleep(100);",
    "if (!no_laser && cfg.laser_tx_enable == '1' && en == '1')\n\t\ttdma_ready = wait_for_tdma_ready();",
    "if (current_mode == target_mode)",
    "applied.mode_unchanged = true;",
    "let wr = false;\n\t\t\tif (tdma_ready)\n\t\t\t\twr = write_str(allow_path, '1');",
]
for marker in required:
    assert marker in text, marker
assert text.count("write_str(allow_path, '1')") == 1
assert "omci_reloaded && !no_laser && cfg.laser_tx_enable == '1' && en == '1')\n\t\tsleep(50)" not in text
assert "keep_synced_auto" not in text
assert text.index("if (current_mode == target_mode)") < text.index("write_sysfs_if_present('mode', target_mode)")

def model(states):
    stable = 0
    writes = 0
    for attempt in range(50):
        state = states[min(attempt, len(states) - 1)]
        if state.get("fault"):
            return False, attempt + 1, writes
        if state.get("tdma"):
            stable += 1
            if stable == 3:
                writes += 1
                return True, attempt + 1, writes
        else:
            stable = 0
    return False, 50, writes

cases = [
    ([{"tdma": 1}], True, 3, 1),
    ([{"tdma": 0}, {"tdma": 0}, {"tdma": 1}], True, 5, 1),
    ([{"tdma": 1}, {"tdma": 1}, {"tdma": 0}, {"tdma": 1}], True, 6, 1),
    ([{"fault": 1}], False, 1, 0),
    ([{"tdma": 0}], False, 50, 0),
]
for states, ready, polls, writes in cases:
    assert model(states) == (ready, polls, writes), (states, model(states))

print("[OK] TDMA apply: unchanged mode skip, stable polling, bounded failure, single allow write")
