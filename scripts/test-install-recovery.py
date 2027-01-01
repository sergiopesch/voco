#!/usr/bin/env python3
"""The installer when an installation doesn't go to plan; no host install."""
import contextlib
import fcntl
import importlib.util
import os
from pathlib import Path
import pty
import select
import signal
import struct
import subprocess
import tempfile
import termios
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('performance', ROOT / 'scripts/test-install-performance.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
PREFIX = fixture.PREFIX


def at_terminal(command, env, when, then):
    """Run COMMAND in a terminal, and call THEN with it once WHEN is in the output."""
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))

    def own_terminal():
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    process = subprocess.Popen(command, stdin=slave, stdout=slave, stderr=slave, env=env, preexec_fn=own_terminal)
    os.close(slave)
    output = b''
    deadline = time.monotonic() + 15
    try:
        while time.monotonic() < deadline and select.select([master], [], [], deadline - time.monotonic())[0]:
            output += os.read(master, 65536)
            if then and when in output:
                then(master)
                then = None
    except (OSError, ValueError):
        pass  # It ended, or THEN closed the terminal.
    try:
        return process.wait(timeout=10), output
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        with contextlib.suppress(OSError):
            os.close(master)


# As most sudo do: the command gets a terminal of its own, Ctrl+C included, and
# what started sudo never hears of the press.
SUDO = r'''#!/usr/bin/python3
import os, pty, select, sys, termios, tty
if sys.argv[1] in ('-n', '-v', '--version'):
    sys.exit(print(os.environ.get('FIXTURE_SUDO', '')) if sys.argv[1] == '--version' else 0)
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

    def install_step(self, manager, package_manager, press=None, rpm='', before='', **extra):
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
            env = fixture.art_env(folder, COLORTERM='', PATH=folder + ':' + os.environ['PATH'], **extra)
            code, output = fixture.terminal(['bash', '-c', PREFIX + body], env, reply=press)
            return code, fixture.visible(output.decode(errors='replace'))

    def test_ctrl_c_ends_with_130_and_says_whether_voco_is_installed(self):
        # Stopped by Ctrl+C, APT and DNF end as at any other error, or finish their
        # work as if nothing had happened.
        for manager, route, extra in (
                ('apt', 'display', {}), ('dnf', 'its own', {}), ('apt', 'plain', {'VOCO_INSTALL_PLAIN': '1'}),
                # Under sudo-rs APT fails where it can't ask, and runs again.
                ('apt', 'again', {'FIXTURE_SUDO': 'sudo-rs 0.2.13'})):
            for installed, ends in ((False, 1), (True, 1), (True, 0)):
                with self.subTest(manager=manager, route=route, installed=installed, ends=ends):
                    code, output = self.install_step(
                        manager, ('[[ -t 0 ]] || exit 1\n' if route == 'again' else '') +
                        ('touch "$TMPDIR/installed"\n' if installed else '') +
                        f"trap 'exit {ends}' INT\necho 'INSTALLS NOW' >&2\nsleep 5 & wait\n",
                        (b'INSTALLS NOW', b'\x03'), **extra)
                    self.assertEqual(code, 130, output)
                    self.assertNotIn('could not install', output)
                    self.assertNotIn('APT also reported', output)
                    self.assertNotIn('SETUP GOES ON', output)
                    self.assertIn(f'VOCO {fixture.VERSION} is installed, but' if installed else
                                  f'Stopped before VOCO {fixture.VERSION} was completely installed.', output)

    def test_ctrl_c_ends_with_130_where_it_ended_the_reader_of_the_output_too(self):
        # As tee, in: bash voco-install | tee log
        with tempfile.TemporaryDirectory() as folder:
            source = (ROOT / 'install').read_text()
            stopped = source[source.index('voco_stopped() {'):source.index("\ntrap 'voco_stopped 143' TERM")]
            run = subprocess.Popen(['bash', '-c', PREFIX + 'VOCO_VERIFY_PACKAGE=(true)\n' + stopped +
                                    '\nprintf "INSTALLS NOW\\n"\nread -r _\nkill -INT $$\n'],
                                   env=fixture.art_env(folder), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE)
            self.assertEqual(run.stdout.readline(), b'INSTALLS NOW\n')
            run.stdout.close()
            run.stdin.write(b'\n')
            run.stdin.close()
            self.assertEqual(run.wait(timeout=10), 130, run.stderr.read())
            run.stderr.close()

    def test_sudo_asks_for_a_password_only_where_apt_or_dnf_needs_it(self):
        # "sudo -v" asks an account with a rule that lets it in without a password
        # too, where another of its rules, such as its group's, wants one.
        sudo = r'''sudo() {
  case "$*" in
    --version) echo "$IS" ;;
    "-n -v") [[ -n "$ASKED" ]] ;;
    -v) ASKED=yes; echo ASKS ;;
    "-n -l -- "*) [[ "$FREE$ASKED" ]] ;;
    "-n sh "*) [[ "$FREE" == all || -n "$ASKED" ]] ;;
    -n\ *) [[ "$FREE$ASKED" ]] ;;
    sh*) echo NOTES ;;
    *) echo RUNS ;;
  esac
}
ASKED=""
'''
        for free in ('all', 'only APT and DNF', ''):
            for command in ('voco_run_apt 1 /package', 'voco_run_dnf install /package'):
                # Where sudo-rs runs APT for a pipe, only APT may hear Ctrl+C.
                for version in ('Sudo version 1.9.15p5', 'sudo-rs 0.2.13'):
                    with self.subTest(free=free, command=command, sudo=version), tempfile.TemporaryDirectory() as folder:
                        env = fixture.art_env(folder, FREE=free, IS=version, VOCO_INSTALL_PLAIN='1')
                        run = subprocess.run(['bash', '-c', PREFIX + sudo + 'VOCO_DOWNLOAD_DIR="$TMPDIR"\n' + command],
                                             env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
                        self.assertEqual(run.returncode, 0, run.stderr)
                        direct = free == 'only APT and DNF' or version.startswith('sudo-rs')
                        said = [line for line in run.stdout.splitlines() if line in ('ASKS', 'NOTES', 'RUNS')]
                        self.assertEqual(said, ([] if free else ['ASKS']) + ['RUNS' if direct else 'NOTES'], run.stdout)

    def test_fedora_says_that_it_waits_for_another_program(self):
        # rpm waits for another program's transaction, without a word and without
        # end, when its stdin is a terminal. Asked any other way it answers.
        rpm = '''if [[ "$*" == "--eval %{_dbpath}" ]]; then echo "$TMPDIR"; exit; fi
[[ "$1" == -q ]] || exit 64
if [[ -t 0 ]]; then echo "RPM WAITS" >&2; exit 1; fi
'''
        for passes in (True, False):
            with self.subTest(passes=passes):
                # Two looks later the other program is done, or two minutes are over
                # and DNF, which waits without end at a terminal, starts all the same.
                locked = ('voco_lock_holder() { [[ "$1" == "$TMPDIR/.rpm.lock" ]] || return 1\n'
                          'printf . >> "$TMPDIR/looks"; (( $(wc -c < "$TMPDIR/looks") %s )) && printf dnf5; }\n'
                          'sleep() { SECONDS=$((SECONDS + 50)); }\n' % ('< 3' if passes else '> 0'))
                code, output = self.install_step('dnf', 'touch "$TMPDIR/installed"\n', rpm=rpm, before=locked)
                self.assertNotIn('RPM WAITS', output)
                self.assertEqual(output.count('Waiting for another program to finish installing software: dnf5.'), 1, output)
                self.assertEqual(code, 0, output)
                self.assertIn('SETUP GOES ON', output)

    def test_a_lock_of_the_same_number_on_another_file_system_is_not_rpms(self):
        # The kernel lists a lock by its file's inode, and each file system counts
        # its own. /proc/version stands for a file there with the same number.
        with tempfile.TemporaryDirectory() as folder, open(folder + '/lock', 'w') as lock:
            fcntl.lockf(lock, fcntl.LOCK_EX)
            same = f'stat() {{ echo {os.stat(lock.name).st_ino}; }}\n'
            for path, before, locked in ((lock.name, '', True), ('/proc/version', same, False),
                                         # Without findmnt the number has to do.
                                         (lock.name, 'findmnt() { return 127; }\n', True)):
                with self.subTest(path=path, before=before):
                    run = subprocess.run(['bash', '-c', PREFIX + before + 'voco_lock_holder "$1"\n', 'test', path],
                                         env=fixture.art_env(folder), stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
                    self.assertEqual(run.returncode, 0 if locked else 1, run.stderr)


class LateAnswerTests(unittest.TestCase):
    def test_a_terminals_late_answers_never_become_input(self):
        # A busy terminal can answer the probe after it stopped waiting. Left to
        # the next reader, the answers go into a prompt or, after the installer,
        # into the shell, which runs them as commands.
        shell = 'IFS= read -r -t 1 -n 99 typed || true\nprintf "\\nREAD[%q]\\n" "$typed"\n'
        sudo = 'sudo() { [[ "$1" != -n ]] || return 0; ' + shell.replace('\n', '; ', 1) + ' }\n'
        for name, body in (('the shell, at once', 'voco_ui_close\n' + shell), ('the shell', 'sleep .8\nvoco_ui_close\n' + shell),
                           ('APT', sudo + 'sleep .8\nvoco_ui_begin Setup\nVOCO_TERMINAL_MOTION=false\nvoco_run_apt 1 /package\n'),
                           ('DNF', sudo + 'sleep .8\nvoco_ui_begin Setup\nvoco_run_dnf install /package\n')):
            with self.subTest(reader=name), tempfile.TemporaryDirectory() as folder:
                code, output = at_terminal(['bash', '-c', PREFIX + 'VOCO_TERMINAL_COLUMNS=80 VOCO_TERMINAL_ROWS=24\n'
                                            'VOCO_DOWNLOAD_DIR="$TMPDIR"\nvoco_ui_init\n' + body],
                                           fixture.art_env(folder), b'\x1b[c', lambda terminal: threading.Timer(
                                               .3, os.write, (terminal, fixture.GHOSTTY)).start())
                self.assertEqual(code, 0, output)
                self.assertIn(b"READ['']", output)
                self.assertNotIn(b'^[', output)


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


class SilentServerTests(unittest.TestCase):
    def download(self, wget, plain):
        """The installer's own download with a stand-in for wget, one second before it may say so."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'wget').write_text('#!/bin/bash\nwhile [[ "$1" != -O ]]; do shift; done\n' + wget)
            (Path(folder) / 'wget').chmod(0o755)
            env = fixture.art_env(folder, COLORTERM='', PATH=folder + ':' + os.environ['PATH'])
            body = f'''
VOCO_DOWNLOAD_DIR=$(mktemp -d)
VOCO_TERMINAL_COLUMNS=80 VOCO_TERMINAL_ROWS=24
VOCO_UI_NO_ANSWER_S=1
VOCO_INSTALL_PLAIN={plain}
voco_ui_init
voco_download 'The fixture.' "$VOCO_DOWNLOAD_DIR/data" https://example.invalid/data || printf 'GAVE UP\\n'
'''
            return fixture.visible(fixture.terminal(['bash', '-c', PREFIX + body], env)[1].decode(errors='replace'))

    def test_a_download_nobody_answers_says_so_while_it_goes_on(self):
        said = "GitHub hasn't answered yet. Check your connection, or press Ctrl+C to stop."
        for plain in ('0', '1'):
            with self.subTest(plain=plain):
                output = self.download('sleep 2.5; exit 4\n', plain)
                self.assertIn(said, output)
                self.assertLess(output.index(said), output.index('The download stopped.'))
                self.assertIn('GAVE UP', output)
                output = self.download('printf x > "$2"; sleep 2.5\n', plain)
                self.assertNotIn(said, output)
                self.assertIn('received', output)
                self.assertNotIn('GAVE UP', output)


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
                code, _ = at_terminal(['bash', '-c', PREFIX + body], fixture.art_env(folder), b'APT DRAWS', os.close)
                self.assertEqual(code, -signal.SIGHUP)
                self.assertEqual(os.listdir(folder), [])


if __name__ == '__main__':
    unittest.main()
