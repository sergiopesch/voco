#!/usr/bin/env python3
"""Render the real installer journey in a PTY with disposable package/desktop fixtures."""
import importlib.util
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SIGNED_MANIFEST = ROOT / 'tests/fixtures/installer/voco.2026.0.54_checksums.txt'
SIGNED_SIGNATURE = ROOT / 'tests/fixtures/installer/voco.2026.0.54_checksums.txt.asc'
spec = importlib.util.spec_from_file_location('performance', ROOT / 'scripts/test-install-performance.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
spec = importlib.util.spec_from_file_location('panel_setup', ROOT / 'apps/desktop/src-tauri/resources/voco_gnome_panel.py')
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)
# An installed VOCO that no release of this source is newer than.
NEWER = '2999.0.1'
# The installer matches the two results after which `voco --setup-panel` asks for a
# sign-out: setup just enabled the panel, or an upgrade left GNOME running an older one.
PANEL_RESTARTS = {
    'enabled': panel.classify('46.0', True, {}, True, False),
    'updated': panel.classify('46.0', True, {'state': 1, 'version': panel.COMPANION_VERSION - 1}, True, False),
}


def visible_terminal(data, width=80, images=None):
    """Small VT screen reader for the sequences emitted by this installer.

    Keep scrollback: a stale frame is a failure even above the visible viewport.
    This does not discard earlier output when a later progress frame appears.
    IMAGES, when given, receives the kitty image placements left at the end:
    (image, placement) -> (row, column, columns, rows).
    """
    rows = [[]]
    row = column = 0
    saved = (0, 0)
    placements = {}
    tokens = re.split(r'(\x1b\[[0-9;?]*[A-Za-z]|\x1b_[^\x1b]*\x1b\\|\x1b[78\\])', data.decode('utf-8', 'replace'))
    for token in tokens:
        if token.startswith('\x1b_G'):
            keys, _, _ = token[3:-2].partition(';')
            keys = dict(item.split('=', 1) for item in keys.split(',') if '=' in item)
            if keys.get('a') == 'p':
                placements[keys['i'], keys.get('p')] = (row, column, int(keys['c']), int(keys['r']))
            elif keys.get('a') == 'd':
                for key in [key for key in placements if key[0] == keys.get('i') and
                            (keys.get('d') == 'I' or keys.get('p') in (None, key[1]))]:
                    del placements[key]
            continue
        if token in ('\x1b7', '\x1b8', '\x1b\\'):
            if token == '\x1b7':
                saved = (row, column)
            elif token == '\x1b8':
                row, column = saved
            continue
        if token.startswith('\x1b['):
            command, amount = token[-1], token[2:-1]
            if command in 'mtc':
                # Colours, and the probe's questions to the terminal.
                continue
            if command == 'A':
                row = max(0, row - int(amount or '1'))
            elif command == 'B':
                row += int(amount or '1')
                while len(rows) <= row:
                    rows.append([])
            elif command == 'G':
                column = int(amount or '1') - 1
            elif command == 'K':
                if amount == '2':
                    rows[row] = []
                else:
                    rows[row] = rows[row][:column]
            else:
                raise AssertionError(f'Unsupported terminal operation: {token!r}')
            continue
        for char in token:
            if char == '\r':
                column = 0
            elif char == '\n':
                row += 1
                if row == len(rows):
                    rows.append([])
            elif char >= ' ':
                if column >= width:
                    row += 1
                    column = 0
                    if row == len(rows):
                        rows.append([])
                while len(rows[row]) <= column:
                    rows[row].append(' ')
                rows[row][column] = char
                column += 1
    if images is not None:
        images.update(placements)
    return '\n'.join(''.join(line).rstrip() for line in rows)


class InstallerJourneyTests(unittest.TestCase):
    def test_stopping_sweep_during_logo_output_preserves_one_canvas(self):
        prefix = (ROOT / 'install').read_text().split('# ─── Header', 1)[0]
        body = r"""
VOCO_DOWNLOAD_DIR=$(mktemp -d)
VOCO_TERMINAL_COLUMNS=80
VOCO_TERMINAL_ROWS=24
voco_ui_init
# Frames show the card at rest, so a whole card is easy to count.
voco_ui_settle
printf 'PRESERVED BEFORE CANVAS\n'
voco_ui_begin 'First stage' 'Initial frame'
(
  trap - EXIT
  trap 'exit 0' TERM
  printf() {
    builtin printf "$@"
    # Interrupt immediately after the first write containing the card.
    # A per-row renderer would leave a partial canvas here.
    if [[ "$1" != -v && "$*" == *'▀'* ]]; then kill -TERM "$BASHPID"; fi
  }
  voco_ui_frame 'Sweep stage' 'Interrupted frame' '—'
) &
VOCO_UI_PID=$!
wait "$VOCO_UI_PID" || true
VOCO_UI_PID=''
voco_ui_frame 'Final stage' 'Ready' '✓'
voco_ui_close
"""
        with tempfile.TemporaryDirectory() as folder:
            env = fixture.art_env(folder, VOCO_INSTALL_ART='quadrant')
            env.pop('VOCO_INSTALL_NO_MOTION')
            code, output = fixture.terminal(['bash', '-c', prefix + body], env)
            self.assertEqual(code, 0, output)
            screen = visible_terminal(output)
            self.assertIn('PRESERVED BEFORE CANVAS', screen)
            self.assertEqual(screen.count(fixture.TOP_EDGE), 1, screen)
            self.assertIn('Final stage', screen)
            self.assertNotIn('Interrupted frame', screen)

    def run_journey(self, mode, signature_case='valid', install_case='ready', launch_case='started',
                    manager='apt', settings=None, platform_case='supported', panel_result='enabled',
                    compositor=None, installed='', earlier=False):
        source = (ROOT / 'install').read_text()
        prefix, body = source.split('# ─── Header', 1)
        # The signed .54 manifest includes KEYS. Use that small real release asset
        # as the synthetic package to exercise the production signature and hash gate.
        package_assignment = 'PACKAGE_FILE="${VOCO_DOWNLOAD_DIR}/${PACKAGE_NAME}"'
        self.assertIn(package_assignment, body)
        body = body.replace(package_assignment, 'PACKAGE_FILE="${VOCO_DOWNLOAD_DIR}/KEYS"', 1)
        # The platform check reads a fixture processor, never the host's.
        floors = 'voco_check_platform_floors ||'
        self.assertIn(floors, body)
        body = body.replace(floors, 'voco_check_platform_floors "$FIXTURE_CPUINFO" ||', 1)
        # Nor does the snap check read the host's snaps.
        snap = 'voco_check_snap ||'
        self.assertIn(snap, body)
        body = body.replace(snap, 'voco_check_snap "$FIXTURE_ROOT" ||', 1)
        with tempfile.TemporaryDirectory(prefix='voco-journey-') as folder:
            root = Path(folder)
            (root / 'sudo').write_text('#!/bin/bash\n[[ "$1" == -v || "$1" == -n ]] && exit 0\nexec "$@"\n')
            if platform_case == 'no-sudo-rights':
                (root / 'sudo').write_text('#!/bin/bash\necho "Sorry, user fixture may not run sudo on fixture." >&2\nexit 1\n')
            if platform_case == 'snap':
                (root / 'snap/voco/current').mkdir(parents=True)
            (root / 'getconf').write_text('#!/bin/bash\nprintf "glibc %s\\n" "$FIXTURE_GLIBC"\n')
            flags = 'fpu sse2 avx fma f16c' if platform_case == 'no-avx2' else 'fpu sse2 avx avx2 fma f16c'
            (root / 'cpuinfo').write_text(f'processor\t: 0\nflags\t\t: {flags}\n')
            if manager == 'dnf':
                # Fedora has no dpkg; nothing on the DNF path may need it.
                (root / 'dpkg').write_text('#!/bin/bash\nprintf called > "$FIXTURE_DPKG_CALL"\nexit 127\n')
            # Fedora's DNF keeps its own output; the fixture records what it was asked.
            (root / 'dnf').write_text('#!/bin/bash\nprintf "%s\\n" "$*" > "$FIXTURE_DNF_CALL"\nfor argument; do [[ "$argument" != -- ]] || exit 2; done\n[[ "$FIXTURE_INSTALL_CASE" == package-failure ]] && exit 1\nprintf "Installing voco (fixture) ...\\n"\n')
            (root / 'rpm').write_text('#!/bin/bash\nexit 0\n')
            # The VOCO installed before, never the host's own.
            (root / 'dpkg-query').write_text('#!/bin/bash\n[[ -n "$FIXTURE_INSTALLED" ]] || exit 1\n[[ "$*" != *Status* ]] || printf "install ok installed\\t"\nprintf "%s" "$FIXTURE_INSTALLED"\n')
            (root / 'apt-get').write_text('#!/bin/bash\nprintf called > "$FIXTURE_APT_CALL"\n[[ "$FIXTURE_INSTALL_CASE" == package-failure ]] && exit 42\nif [[ "$FIXTURE_INSTALLED" == 2999.* && " $* " != *" --allow-downgrades "* ]]; then echo "E: Packages were downgraded and -y was used without --allow-downgrades." >&2; exit 100; fi\nprintf "pmstatus:voco:80:Setting up\\n" >&3\nprintf "Setting up voco (fixture) ...\\n"\nsleep .15\n')
            if mode == 'password':
                (root / 'sudo').write_text('#!/bin/bash\nif [[ "$1" == -n && ! -e "$0.permitted" ]]; then exit 1; fi\nif [[ "$1" == -v ]]; then printf "Fixture password: "; read -r answer; [[ "$answer" == fixture ]] && : > "$0.permitted"; exit $?; fi\n[[ "$1" == -n ]] && exit 0\nexec "$@"\n')
            if mode == 'prompt':
                with (root / 'apt-get').open('a') as script:
                    script.write('printf "Fixture choice [y/N]: "\nread -r answer\n[[ "$answer" == yes ]] || exit 55\nprintf "\\nChoice accepted\\n"\n')
            for path in root.iterdir():
                path.chmod(0o755)
            # VOCO's own settings, or a legacy Voice config it copies at first launch.
            saved = root / 'config' / (settings or 'voco') / 'config.json'
            saved_text = '{"hotkey":"Super+F12"}\n'
            if set_up := settings == 'set-up':
                # VOCO's own form, from someone who has been through setup.
                saved = root / 'config/voco/config.json'
                saved_text = '{\n  "hotkey": "Super+F12",\n  "onboardingCompleted": true\n}\n'
            if settings:
                saved.parent.mkdir(parents=True)
                saved.write_text(saved_text)
            # Another process, and VOCO as it stays open while its program is replaced.
            for process, name, program in ((41, 'bash', '/usr/bin/bash'),
                                           (42, 'voco', '/usr/bin/voco' + (' (deleted)' if earlier else ''))):
                (root / f'proc/{process}').mkdir(parents=True)
                (root / f'proc/{process}/comm').write_text(name + '\n')
                (root / f'proc/{process}/exe').symlink_to(program)
            stubs = r'''
            if [[ "$FIXTURE_SIGNATURE_CASE" == wrong-fingerprint ]]; then
              VOCO_RELEASE_KEY_FINGERPRINT=0000000000000000000000000000000000000000
            fi
            wget() {
              local target url
              while (( $# )); do
                if [[ "$1" == -O ]]; then target="$2"; shift; else url="$1"; fi
                shift
              done
              case "$target" in
                *checksums.txt.asc)
                  case "$FIXTURE_SIGNATURE_CASE" in
                    missing) return 8 ;;
                    invalid) printf invalid > "$target" ;;
                    *) cp "$FIXTURE_SIGNATURE" "$target" ;;
                  esac
                  ;;
                *checksums.txt)
                  if [[ "$FIXTURE_SIGNATURE_CASE" == swapped ]]; then
                    printf replacement | sha256sum | sed 's/  -/  KEYS/' > "$target"
                  else
                    cp "$FIXTURE_MANIFEST" "$target"
                  fi
                  ;;
                *)
                  printf '%s\n' "$url" > "$FIXTURE_PACKAGE_URL"
                  if [[ "$FIXTURE_SIGNATURE_CASE" == swapped || "$FIXTURE_SIGNATURE_CASE" == checksum-mismatch ]]; then
                    printf replacement > "$target"
                  else
                    cp "$FIXTURE_PACKAGE" "$target"
                  fi
                  ;;
              esac
            }
            voco_detect_package_manager() { VOCO_PACKAGE_MANAGER="$FIXTURE_MANAGER"; }
            voco_verify_installed_package() { return 0; }
            voco_verify_installed_rpm() { [[ -e "$FIXTURE_DNF_CALL" ]]; }
            voco_in_desktop_session() { [[ "$FIXTURE_INSTALL_CASE" != no-desktop ]]; }
            # Like the real check, always set the error the installer prints.
            voco_verify_desktop_input() {
              VOCO_INPUT_ERROR="VOCO can't open /dev/uinput, so it can't send the paste keys."
              [[ "$FIXTURE_INSTALL_CASE" == ready || "$FIXTURE_INSTALL_CASE" == package-failure ]]
            }
            fixture_panel() { printf '%s\n' "$FIXTURE_PANEL_DETAIL"; return 1; }
            voco_launch_installed_app() {
              printf 'launch\n' >> "$FIXTURE_LAUNCH_CALL"
              case "$FIXTURE_LAUNCH_CASE" in
                skipped) printf 'Open VOCO from your desktop session.\n'; return 2 ;;
                failed) printf 'VOCO did not open automatically. Run /usr/bin/voco from your desktop.\n'; return 1 ;;
              esac
            }
            '''
            # Package, input, panel and app activation terminate at synthetic seams.
            body = body.replace('/usr/bin/voco --setup-panel', 'fixture_panel')
            body = body.replace('voco_earlier_still_runs;', 'voco_earlier_still_runs "$FIXTURE_PROC";')
            # Nothing tells the installer which terminal this is, unless the mode does.
            env = {key: value for key, value in os.environ.items() if key not in fixture.TERMINAL_HINTS}
            env.update({'TERM': 'xterm-256color', 'PATH': folder + ':' + os.environ['PATH'],
                   'TMPDIR': folder, 'HOME': str(root / 'home'), 'XDG_CONFIG_HOME': str(root / 'config'),
                   'XDG_SESSION_TYPE': 'wayland', 'XDG_CURRENT_DESKTOP': '',
                   'VOCO_INSTALL_NO_MOTION': '0' if mode in ('animated', 'kitty', 'probe') else '1',
                   'FIXTURE_SIGNATURE_CASE': signature_case, 'FIXTURE_SIGNATURE': str(SIGNED_SIGNATURE),
                   'FIXTURE_INSTALL_CASE': install_case, 'FIXTURE_LAUNCH_CASE': launch_case,
                   'FIXTURE_MANIFEST': str(SIGNED_MANIFEST), 'FIXTURE_PACKAGE': str(ROOT / 'KEYS'),
                   'FIXTURE_APT_CALL': str(root / 'apt-called'), 'FIXTURE_LAUNCH_CALL': str(root / 'launch-called'),
                   'FIXTURE_MANAGER': manager, 'FIXTURE_DNF_CALL': str(root / 'dnf-called'),
                   'FIXTURE_PACKAGE_URL': str(root / 'package-url'), 'FIXTURE_CPUINFO': str(root / 'cpuinfo'),
                   'FIXTURE_ROOT': str(root),
                   'FIXTURE_GLIBC': '2.36' if platform_case == 'old-glibc' else '2.39',
                   'FIXTURE_DPKG_CALL': str(root / 'dpkg-called'), 'FIXTURE_INSTALLED': installed,
                   'FIXTURE_PROC': str(root / 'proc'),
                   'FIXTURE_PANEL_DETAIL': PANEL_RESTARTS.get(panel_result, {'detail': 'Panel status is unavailable.'})['detail'],
                   # Without 24-bit colour the compact canvas stands in for the card.
                   'COLORTERM': '' if mode == 'compact' else 'truecolor'})
            # Only the journey's own compositor counts, never the one these tests run in.
            for name in ('SWAYSOCK', 'HYPRLAND_INSTANCE_SIGNATURE'):
                env.pop(name, None)
            if compositor:
                env[{'sway': 'SWAYSOCK', 'hyprland': 'HYPRLAND_INSTANCE_SIGNATURE'}[compositor]] = 'fixture'
            if mode == 'plain':
                env['VOCO_INSTALL_PLAIN'] = '1'
            if mode == 'kitty':
                env['VOCO_INSTALL_ART'] = 'kitty'
            # The probe journey's terminal answers it as Ghostty does; the others stay silent.
            reply = {'prompt': (b'Fixture choice [y/N]: ', b'yes\n'), 'password': (b'Fixture password: ', b'fixture\n'),
                     'probe': (b'\x1b[c', fixture.GHOSTTY)}.get(mode)
            code, raw = fixture.terminal(['bash', '-c', prefix + stubs + '# ─── Header' + body], env, columns=40 if mode == 'narrow' else 80, rows=8 if mode == 'short' else 24, reply=reply)
            refused = platform_case != 'supported' or signature_case != 'valid' or install_case == 'package-failure'
            expected_code = 1 if refused else 2 if install_case == 'readiness-failure' else 0
            self.assertEqual(code, expected_code, raw.decode(errors='replace'))
            # A newer VOCO is replaced only after saying so, before the download.
            replaces = f'This installer replaces VOCO {installed} with the earlier '
            said, _, rest = raw.decode(errors='replace').partition(replaces)
            self.assertEqual(bool(rest), installed == NEWER, raw.decode(errors='replace'))
            if rest:
                self.assertNotIn('Bringing VOCO to your desktop.', said)
            # VOCO writes its settings at first launch; the installer never does.
            if settings:
                self.assertEqual(saved.read_text(), saved_text)
            else:
                self.assertFalse(saved.parent.exists())
            self.assertFalse((root / 'dpkg-called').exists())
            if platform_case != 'supported':
                # An unsupported system stops before any download.
                self.assertIn({'old-glibc': 'glibc 2.39 or later', 'no-avx2': 'lacks AVX2',
                               'no-sudo-rights': 'usermod -aG',
                               'snap': 'sudo snap remove voco'}[platform_case], raw.decode(errors='replace'))
                for call in ('package-url', 'apt-called', 'dnf-called', 'launch-called'):
                    self.assertFalse((root / call).exists(), call)
                return
            installer = 'dnf-called' if manager == 'dnf' else 'apt-called'
            self.assertEqual((root / installer).exists(), signature_case == 'valid')
            self.assertFalse((root / ('apt-called' if manager == 'dnf' else 'dnf-called')).exists())
            # Each package manager downloads its own package from this release.
            version = json.loads((ROOT / 'package.json').read_text())['version']
            expected_package = (f'voco-{version}-1.x86_64.rpm' if manager == 'dnf'
                                else f'voco_{version}_amd64.deb')
            self.assertEqual((root / 'package-url').read_text().strip(),
                             f'https://github.com/sergiopesch/voco/releases/download/voco.{version}/{expected_package}')
            if manager == 'dnf' and signature_case == 'valid':
                call = (root / 'dnf-called').read_text().strip()
                self.assertTrue(call.startswith('install -y /') and call.endswith('/KEYS'), call)
            launched = root / 'launch-called'
            self.assertEqual(launched.read_text() if launched.exists() else '',
                             'launch\n' if expected_code == 0 and install_case != 'no-desktop' and not earlier else '')
            if signature_case != 'valid':
                self.assertIn('nothing was installed', raw.decode(errors='replace').lower())
                return
            if install_case != 'ready':
                self.assertNotIn('Opening VOCO', raw.decode(errors='replace'))
                if install_case != 'package-failure':
                    # A terminal cuts a long line anywhere, so compare without its spaces.
                    said = ''.join(visible_terminal(raw).split())
                    quit_first = {'no-desktop': 'At your desktop, choose Quit VOCO, run voco --setup-panel, then open VOCO again.',
                                  'readiness-failure': 'Quit it in its menu or with pkill -x voco, then open VOCO again.'}[install_case]
                    self.assertEqual('ThepreviousVOCOstillruns' in said, earlier, said)
                    self.assertEqual(quit_first.replace(' ', '') in said, earlier, said)
                if install_case == 'no-desktop':
                    screen = visible_terminal(raw)
                    self.assertIn('VOCO is installed.', screen)
                    self.assertIn('voco--setup-panel', said)
                    self.assertNotIn('one more step', screen)
                    self.assertNotIn('Panel: sign out', screen)
                if install_case == 'readiness-failure':
                    self.assertIn("can't open /dev/uinput", raw.decode(errors='replace'))
                if install_case == 'package-failure':
                    self.assertIn('DNF could not install' if manager == 'dnf' else 'APT could not install',
                                  raw.decode(errors='replace'))
                return
            images = {}
            screen = visible_terminal(raw, width=40 if mode == 'narrow' else 80, images=images)
            if directory := os.environ.get('VOCO_JOURNEY_EVIDENCE_DIR'):
                directory = str(Path(directory) / mode)
                Path(directory).mkdir(parents=True, exist_ok=True)
                (Path(directory) / 'journey.ansi').write_bytes(raw)
                (Path(directory) / 'journey.txt').write_text(screen)
            if mode in ('plain', 'narrow', 'short'):
                self.assertEqual(screen.count('VOCO · v'), 1, screen)
                self.assertNotIn('▀', screen)
            elif mode == 'compact':
                self.assertEqual(screen.count('V O C O'), 1, screen)
                self.assertNotIn('▀', screen)
                self.assertEqual(screen.count('The voice layer for Linux.'), 1, screen)
            else:
                self.assertEqual(screen.count(fixture.TOP_EDGE), 1, screen)
                self.assertEqual(screen.count('The voice layer for Linux.'), 1, screen)
                self.assertEqual(screen.count('Today: private dictation.'), 1, screen)
                self.assertEqual(screen.count(f'v{version}'), 1, screen)
            text = raw.decode(errors='replace')
            if mode in ('kitty', 'probe'):
                # The image is sent once and ends up over the final card's
                # microphone cells, and only there.
                self.assertEqual(text.count('\x1b_Ga=t,'), 1)
                card = screen.splitlines().index(next(line for line in screen.splitlines() if fixture.TOP_EDGE in line))
                self.assertEqual(images, {('8626', '1'): (card + 1, 4, 14, 11)}, screen)
                # Every canvas release takes the image away first.
                releases = [match.start() for match in re.finditer(r'\x1b\[21A(?:\r\x1b\[K\r\n){21}', text)]
                self.assertTrue(releases)
                for start in releases:
                    self.assertTrue(text[:start].endswith('\x1b_Ga=d,d=i,i=8626,p=1,q=2\x1b\\'), text[start - 60:start])
                # The terminal's answers never reach the screen.
                self.assertNotIn('62;22c', screen)
                self.assertNotIn('^[', screen)
            elif mode not in ('plain', 'narrow', 'short', 'compact'):
                self.assertEqual(images, {})
                self.assertNotIn('\x1b_Ga=t,', text)
            if mode == 'password':
                self.assertIn('Fixture password: fixture', screen)
            if mode == 'prompt':
                self.assertIn('Fixture choice [y/N]: yes', screen)
                self.assertIn('Choice accepted', screen)
            self.assertNotIn('Created symlink', screen)
            self.assertNotIn('80%', screen)
            self.assertNotIn('[1/3]', screen)
            self.assertIn(f'VOCO {version} is installed.' if set_up else "Installed. Let's try your voice.", screen)
            self.assertEqual('Starttest' in ''.join(screen.split()), not set_up and not earlier)
            if panel_result in PANEL_RESTARTS:
                self.assertIn('sign out', screen.lower())
                # The installer's own note, not the generic warning for other setup results.
                self.assertIn('Panel: sign out', screen)
                self.assertNotIn('check again', screen)
            else:
                # GNOME on Debian 13 and Fedora 44 shows no tray icons.
                self.assertIn("You can check again in VOCO's setup or Help", screen)
                self.assertNotIn('tray', screen)
            if compositor and not settings:
                # No shortcut of VOCO's exists there: a key is a line of configuration.
                name, files = {'sway': ('Sway', "Sway's configuration"),
                               'hyprland': ('Hyprland', 'hyprland.conf or hyprland.lua')}[compositor]
                # Plain output has room for the sentence; the canvas for a few words.
                # A terminal cuts a long line anywhere, so compare without its spaces.
                said = (f"For a shortcut, bind a key to voco --toggle in {files}. VOCO's setup shows what to add."
                        if mode == 'plain' else f"Shortcut: a key you bind in {name}'s configuration.")
                self.assertIn(said.replace(' ', ''), ''.join(screen.split()))
                self.assertNotIn('Super+X', screen)
                self.assertNotIn('Your shortcut is', screen)
            elif settings:
                self.assertIn('unchanged', screen)
                self.assertNotIn('Super+X', screen)
            else:
                self.assertIn('Super+X', screen)
            if earlier:
                self.assertNotIn('Opening VOCO', screen)
                self.assertIn('The previous VOCO still runs. Quit it in its menu or with pkill -x voco, then open VOCO again.',
                              ' '.join(screen.split()))
            elif launch_case == 'started':
                self.assertIn('Opening VOCO', screen)
                self.assertNotIn('Open VOCO →', screen)
            else:
                self.assertNotIn('Opening VOCO', screen)
                self.assertIn('desktop', screen)

    def test_package_and_readiness_failures_never_launch(self):
        for case in ('package-failure', 'readiness-failure'):
            with self.subTest(case=case):
                self.run_journey('plain', install_case=case)

    def test_outside_the_desktop_session_the_installation_is_all_there_is(self):
        for manager in ('apt', 'dnf'):
            for mode in ('no-motion', 'plain'):
                with self.subTest(manager=manager, mode=mode):
                    self.run_journey(mode, install_case='no-desktop', manager=manager)

    def test_skipped_or_failed_launch_keeps_successful_installation(self):
        for mode in ('animated', 'plain'):
            for case in ('skipped', 'failed'):
                with self.subTest(mode=mode, case=case):
                    self.run_journey(mode, launch_case=case)

    @unittest.skipUnless(shutil.which('dash'), "needs dash, Debian's and Ubuntu's sh")
    def test_run_by_sh_it_continues_in_bash_or_says_how(self):
        with tempfile.TemporaryDirectory(prefix='voco-journey-') as folder:
            uname = Path(folder) / 'uname'
            uname.write_text('#!/bin/sh\necho Fixture\n')
            uname.chmod(0o755)
            env = {**os.environ, 'PATH': folder + ':' + os.environ['PATH'], 'TERM': 'dumb', 'TMPDIR': folder}
            env.pop('BASH_VERSION', None)
            # `sh voco-install`: the installer's own first check stops it, in bash.
            run = subprocess.run(['dash', str(ROOT / 'install')], env=env, cwd=folder, capture_output=True,
                                 text=True, timeout=15)
            self.assertIn('VOCO only supports Linux. Detected: Fixture', run.stdout, run.stderr)
            self.assertEqual(run.returncode, 1)
            # `wget -qO- … | sh`: there is no file to hand to bash.
            run = subprocess.run(['dash'], env=env, cwd=folder, capture_output=True, text=True, timeout=15,
                                 input=(ROOT / 'install').read_text())
            self.assertIn('bash voco-install', run.stderr)
            self.assertEqual(run.returncode, 1)

    def test_the_install_page_explains_every_exit_status(self):
        # Shell only: the embedded Python ends with sys.exit or SystemExit.
        ends = set(re.findall(r'(?<![.\w])exit ([1-9]\d*)', (ROOT / 'install').read_text()))
        self.assertLessEqual({'1', '2', '130', '143'}, ends)
        page = (ROOT / 'docs/install.md').read_text()
        table = page.split('| Exit status | Meaning |\n| --- | --- |\n', 1)[1].split('\n\n', 1)[0]
        explained = {status for row in table.splitlines() for status in re.findall(r'\d+', row.split('|')[1])}
        self.assertEqual(ends | {'0'}, explained)

    def test_unsupported_system_account_or_snap_stops_before_downloading(self):
        for manager in ('apt', 'dnf'):
            for platform_case in ('old-glibc', 'no-avx2', 'no-sudo-rights', 'snap'):
                with self.subTest(manager=manager, platform_case=platform_case):
                    self.run_journey('plain', manager=manager, platform_case=platform_case)

    def test_saved_settings_are_left_to_voco(self):
        for settings in ('voco', 'voice'):
            for mode in ('animated', 'plain'):
                with self.subTest(settings=settings, mode=mode):
                    self.run_journey(mode, settings=settings)

    def test_an_upgrade_names_the_voco_that_still_runs_and_skips_setups_words(self):
        for mode in ('animated', 'plain'):
            for earlier in (True, False):
                with self.subTest(mode=mode, earlier=earlier):
                    self.run_journey(mode, settings='set-up', earlier=earlier)
        with self.subTest(launch_case='skipped'):
            self.run_journey('plain', settings='set-up', launch_case='skipped')
        # Over SSH, as root, or with desktop input not ready, it still runs.
        for install_case in ('no-desktop', 'readiness-failure'):
            for mode in ('no-motion', 'plain'):
                with self.subTest(install_case=install_case, mode=mode):
                    self.run_journey(mode, install_case=install_case, settings='set-up', earlier=True)

    def test_pinned_key_verifies_published_release_manifest(self):
        source = (ROOT / 'install').read_text()
        encoded = re.search(r"^VOCO_RELEASE_KEY_BASE64='([^']+)'$", source, re.M)
        self.assertIsNotNone(encoded)
        key = base64.b64decode(encoded.group(1), validate=True)
        self.assertEqual(hashlib.sha256(SIGNED_MANIFEST.read_bytes()).hexdigest(),
                         'e83a9179db79e31c596fa5d29bbcf53e10ad97925a7ddd65f5d8b96f578b189a')
        self.assertEqual(hashlib.sha256(SIGNED_SIGNATURE.read_bytes()).hexdigest(),
                         '3cdeafa1bee0278d32ac20c9e20490793282a7f5075dbc6a72aefe55d0a2470a')
        self.assertEqual(hashlib.sha256((ROOT / 'KEYS').read_bytes()).hexdigest(),
                         '07508ad865b366b25577b1ba3be3741017ec12f1c5e6e0a26455c777956a28a9')
        dearmored = subprocess.run(['gpg', '--dearmor'], input=(ROOT / 'KEYS').read_bytes(),
                                   capture_output=True, check=True).stdout
        self.assertEqual(key, dearmored)
        with tempfile.TemporaryDirectory(prefix='voco-release-key-test-') as folder:
            keyring = Path(folder) / 'release-keyring.gpg'
            keyring.write_bytes(key)
            result = subprocess.run(['gpgv', '--keyring', str(keyring), str(SIGNED_SIGNATURE), str(SIGNED_MANIFEST)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('B33C7C6AAEC8C20433A7A837540796453D8E3865', result.stderr)

    def test_invalid_release_metadata_never_reaches_apt(self):
        for signature_case in ('swapped', 'missing', 'invalid', 'wrong-fingerprint', 'checksum-mismatch'):
            with self.subTest(signature_case=signature_case):
                self.run_journey('plain', signature_case)

    def test_fedora_journey_installs_the_rpm_with_dnf(self):
        for mode in ('animated', 'plain', 'narrow'):
            with self.subTest(mode=mode):
                self.run_journey(mode, manager='dnf')
        for case in ('package-failure', 'readiness-failure'):
            with self.subTest(case=case):
                self.run_journey('plain', install_case=case, manager='dnf')
        for signature_case in ('swapped', 'wrong-fingerprint', 'checksum-mismatch'):
            with self.subTest(signature_case=signature_case):
                self.run_journey('plain', signature_case, manager='dnf')

    def test_sway_and_hyprland_get_a_line_of_configuration_not_a_shortcut(self):
        for compositor in ('sway', 'hyprland'):
            for mode in ('no-motion', 'plain'):
                with self.subTest(compositor=compositor, mode=mode):
                    self.run_journey(mode, compositor=compositor)
            # An upgrade keeps the key the person bound, and says nothing of a line.
            with self.subTest(compositor=compositor, upgrade=True):
                self.run_journey('plain', compositor=compositor, settings='voco')

    def test_complete_journey_has_one_final_canvas(self):
        for mode in ('animated', 'no-motion', 'password', 'prompt', 'compact', 'plain', 'narrow', 'short', 'kitty', 'probe'):
            with self.subTest(mode=mode):
                self.run_journey(mode)

    def test_going_back_to_an_earlier_release_says_so_and_installs(self):
        for mode in ('no-motion', 'plain'):
            for installed in (NEWER, '2024.0.1'):
                with self.subTest(mode=mode, installed=installed):
                    self.run_journey(mode, installed=installed)
        # The one that stays open is the newer release here.
        self.run_journey('plain', installed=NEWER, earlier=True)

    def test_upgrade_that_needs_a_sign_out_gets_the_same_note(self):
        self.assertEqual({result['status'] for result in PANEL_RESTARTS.values()}, {'restart'})
        for mode in ('animated', 'plain'):
            with self.subTest(mode=mode):
                self.run_journey(mode, panel_result='updated')

    def test_a_panel_check_that_fails_names_no_tray_menu(self):
        for mode in ('animated', 'plain'):
            with self.subTest(mode=mode):
                self.run_journey(mode, panel_result='failed')


if __name__ == '__main__':
    unittest.main()
