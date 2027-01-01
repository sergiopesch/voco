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


# As most sudo do: the command gets a terminal of its own, Ctrl+C included, and
# what started sudo never hears of the press.
SUDO = r'''#!/usr/bin/python3
import os, pty, select, sys, termios, tty
if sys.argv[1] in ('-n', '-v', '--version'):
    sys.exit()
plain = [not os.isatty(fd) for fd in range(3)]
kept = [os.dup(fd) for fd in range(3)]
child, terminal = pty.fork()
if child == 0:
    for fd in range(3):
        if plain[fd]:
            os.dup2(kept[fd], fd)
    os.execvp(sys.argv[1], sys.argv[1:])
before = termios.tcgetattr(0)
tty.setraw(0)
try:
    while True:
        ready = select.select([0, terminal], [], [])[0]
        if 0 in ready:
            os.write(terminal, os.read(0, 1024))
        if terminal in ready:
            os.write(1 if not plain[1] else 2, os.read(terminal, 65536))
except OSError:
    pass
finally:
    termios.tcsetattr(0, termios.TCSADRAIN, before)
sys.exit(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]))
'''


class PackageStepTests(unittest.TestCase):
    """The installer's own install step, with stand-ins for sudo, APT and DNF."""

    def install_step(self, manager, package_manager, press=None, rpm='', before=''):
        source = (ROOT / 'install').read_text()
        step = source[source.index('# ─── Install ──'):source.index('\nrm -rf "$VOCO_DOWNLOAD_DIR"')]
        with tempfile.TemporaryDirectory() as folder:
            tools = {'sudo': SUDO, {'apt': 'apt-get', 'dnf': 'dnf'}[manager]: '#!/bin/bash\n' + package_manager,
                     'dpkg-query': '#!/bin/bash\n[[ -e "$TMPDIR/installed" ]] && printf "install ok installed\\t%s\\tamd64\\n" "$VERSION"\n',
                     'rpm': '#!/bin/bash\n' + rpm + '[[ -e "$TMPDIR/installed" ]] && printf "%s-1\\tx86_64\\n" "$VERSION"\n'}
            for name, text in tools.items():
                (Path(folder) / name).write_text(text)
                (Path(folder) / name).chmod(0o755)
            body = f'''
export VERSION
VOCO_PACKAGE_MANAGER={manager}
VOCO_DOWNLOAD_DIR="$TMPDIR/download" PACKAGE_FILE="$TMPDIR/download/package"
mkdir "$VOCO_DOWNLOAD_DIR"
: > "$PACKAGE_FILE"
VOCO_TERMINAL_COLUMNS=80 VOCO_TERMINAL_ROWS=24
voco_ui_init
{before}
{step}
printf 'SETUP GOES ON\\n'
'''
            (Path(folder) / '.rpm.lock').touch()
            env = fixture.art_env(folder, COLORTERM='', PATH=folder + ':' + os.environ['PATH'])
            code, output = fixture.terminal(['bash', '-c', PREFIX + body], env, reply=press)
            return code, fixture.visible(output.decode(errors='replace'))

    def test_ctrl_c_ends_with_130_and_says_whether_voco_is_installed(self):
        for manager in ('apt', 'dnf'):
            for installed in (False, True):
                with self.subTest(manager=manager, installed=installed):
                    # Stopped by Ctrl+C, APT and DNF end as at any other error.
                    code, output = self.install_step(
                        manager, ('touch "$TMPDIR/installed"\n' if installed else '') +
                        "trap 'exit 1' INT\necho 'INSTALLS NOW' >&2\nsleep 5 & wait\n", (b'INSTALLS NOW', b'\x03'))
                    self.assertEqual(code, 130, output)
                    self.assertNotIn('could not install', output)
                    self.assertNotIn('SETUP GOES ON', output)
                    self.assertIn(f'VOCO {fixture.VERSION} is installed, but' if installed else
                                  f'Stopped before VOCO {fixture.VERSION} was completely installed.', output)


    def test_fedora_says_that_it_waits_for_another_program(self):
        # rpm waits for another program's transaction, without a word and without
        # end, when its stdin is a terminal. Asked any other way it answers.
        rpm = '''if [[ "$*" == "--eval %{_dbpath}" ]]; then echo "$TMPDIR"; exit; fi
[[ "$1" == -q ]] || exit 64
if [[ -t 0 ]]; then echo "RPM WAITS" >&2; exit 1; fi
'''
        for passes in (True, False):
            with self.subTest(passes=passes):
                # Two looks later the other program is done, or two minutes are over.
                locked = ('looks=0\nvoco_dpkg_locked() { [[ "$1" == "$TMPDIR/.rpm.lock" ]] && (( ++looks %s )); }\n'
                          'sleep() { SECONDS=$((SECONDS + 50)); }\n' % ('< 3' if passes else '> 0'))
                code, output = self.install_step('dnf', 'touch "$TMPDIR/installed"\n', rpm=rpm, before=locked)
                self.assertNotIn('RPM WAITS', output)
                self.assertEqual(output.count('Waiting for another program to finish installing software.'), 1, output)
                self.assertEqual(code, 0 if passes else 1, output)
                self.assertIn('SETUP GOES ON' if passes else 'Another program is still installing software.', output)


class EarlierReleaseTests(unittest.TestCase):
    def test_apt_and_dnf_go_back_only_after_saying_so(self):
        source = (ROOT / 'install').read_text()
        start = source.index('\ndim "Desktop dependencies are checked during installation."')
        step = source[start:source.index('# ─── Download', start)]
        for manager, installed, earlier in (
                ('apt', '2026.0.100', '2026.0.100'), ('dnf', '2026.0.100', '2026.0.100'), ('dnf', '2026.0.82', ''),
                ('dnf', '2026.0.9', ''), ('apt', '2026.0.9', ''), ('dnf', '', ''), ('apt', '', ''),
                # A DNF that was stopped at its very end leaves two.
                ('dnf', '2026.0.100\n2026.0.81', '2026.0.100')):
            with self.subTest(manager=manager, installed=installed), tempfile.TemporaryDirectory() as folder:
                for name in ('rpm', 'dpkg-query'):
                    answer = f"printf '%s\\n' '{installed}'" if installed else 'echo "package voco is not installed"; exit 1'
                    (Path(folder) / name).write_text(f'#!/bin/bash\n[[ ! -t 0 && {name} == {"rpm" if manager == "dnf" else "dpkg-query"} ]] || exit 1\n{answer}\n')
                    (Path(folder) / name).chmod(0o755)
                run = subprocess.run(['bash', '-c', PREFIX + f'VOCO_PACKAGE_MANAGER={manager}\nVERSION=2026.0.82\n' + step],
                                     env={**os.environ, 'NO_COLOR': '1', 'PATH': folder + ':' + os.environ['PATH']},
                                     stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
                self.assertEqual(run.returncode, 0, run.stderr)
                said = f'This installer replaces VOCO {earlier} with the earlier 2026.0.82.'
                self.assertEqual(said in run.stdout, bool(earlier), run.stdout)
                self.assertEqual('press Ctrl+C' in run.stdout, bool(earlier), run.stdout)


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
