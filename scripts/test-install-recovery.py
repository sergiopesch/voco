#!/usr/bin/env python3
"""The installer when an installation doesn't go to plan; no host install."""
import fcntl
import importlib.util
import os
from pathlib import Path
import pty
import signal
import subprocess
import tempfile
import termios
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('performance', ROOT / 'scripts/test-install-performance.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
PREFIX = fixture.PREFIX


def close_terminal(command, env, when):
    """Run COMMAND in a terminal that is closed once the output WHEN appears."""
    master, slave = pty.openpty()

    def own_terminal():
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    process = subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave, env=env, preexec_fn=own_terminal)
    os.close(slave)
    output = b''
    while when not in output:
        output += os.read(master, 65536)
    os.close(master)
    try:
        return process.wait(timeout=10)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


class ClosedTerminalTests(unittest.TestCase):
    def test_a_terminal_closed_during_apt_leaves_no_download_behind(self):
        # A closed terminal hangs up and refuses every write. A second hangup,
        # when its first program ends, can come while the download is removed.
        for again in ('', 'rm() { kill -HUP "$BASHPID"; command rm "$@"; }\n'):
            with self.subTest(again=bool(again)), tempfile.TemporaryDirectory() as folder:
                body = again + r'''
VOCO_DOWNLOAD_DIR="$TMPDIR/download" VOCO_INSTALL_LOG="$TMPDIR/install.log"
mkdir "$VOCO_DOWNLOAD_DIR"
printf payload > "$VOCO_DOWNLOAD_DIR/voco.deb"
printf diagnostic > "$VOCO_INSTALL_LOG"
VOCO_UI_APT_DRAWING=true
# Closed just as bash starts this program, bash would clean up when it ends.
bash -c 'sleep .3; echo "APT DRAWS"; sleep 20'
'''
                code = close_terminal(['bash', '-c', PREFIX + body], fixture.art_env(folder), b'APT DRAWS')
                self.assertEqual(code, -signal.SIGHUP)
                self.assertEqual(os.listdir(folder), [])


if __name__ == '__main__':
    unittest.main()
