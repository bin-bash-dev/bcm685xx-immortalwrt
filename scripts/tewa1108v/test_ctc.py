#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

src = Path('feeds/bcm685xx/bcm6856-pon/src')
# Exercise the existing wire-format selftest without reading a host board name.
oam = (src / 'bcm6856_oam.c').read_text()
assert oam.count('"/tmp/sysinfo/board_name"') == 1
oam = oam.replace('"/tmp/sysinfo/board_name"', 'board_path')
source = 'static const char *board_path;\n' + oam + r'''
void omci_config_defaults(struct pon_daemon_config *cfg) { memset(cfg,0,sizeof(*cfg)); }
void omci_encode_serial(const char *vendor,const char *serial,uint8_t out[8]) { abort(); }
void omci_effective_vendor(const struct pon_daemon_config *cfg,char out[5]) { abort(); }
int main(int argc, char **argv)
{
    if (argc != 3) return 2;
    board_path = argv[1];
    if (tewa_1108v() != (argv[2][0] == '1')) return 2;
    if (!oam_selftest_10g_churning()) return 1;
    puts("PASS: native OAM wire-format selftest");
    return 0;
}
'''

fd, binary = tempfile.mkstemp(suffix=".exe" if os.name == "nt" else "")
os.close(fd)
try:
    cc = (sys.argv[1:] or ['cc']) + ['-I', str(src), str(src / 'bcm6856_pon_crypto.c')]
    if os.name == 'nt':
        cc.append('-DO_CLOEXEC=_O_NOINHERIT')
    subprocess.run(cc + ['-std=gnu11', '-Wall', '-Werror', '-x', 'c', '-', '-o', binary],
                   input=source.encode(), check=True)
    for name, expected in [('other', '0'), ('tianyi,tewa-1108v', '1')]:
        with tempfile.NamedTemporaryFile(mode='w', delete=False) as board:
            board.write(name + '\n')
        try:
            subprocess.run([binary, board.name, expected], check=True)
        finally:
            Path(board.name).unlink()
finally:
    Path(binary).unlink(missing_ok=True)
