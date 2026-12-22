"""Fixing the last dictation by voice, whole, on Wayland: real VOCO, the pinned model, a virtual
microphone and fields of real toolkits in a nested GNOME Shell with VOCO's companion, or in Sway.

    VOCO_DELIVERY_PLATFORM=gnome-wayland VOCO_DELIVERY_SUITE=fix VOCO_NATIVE_APP_BINARY=target/debug/voco \\
      scripts/test-application-delivery.sh

VOCO_DELIVERY_PLATFORM=sway runs it in Sway, whose own bindings run `voco --toggle` and `voco --fix`
on the same keys, and where VOCO types with the keyboard it makes inside Sway.

On GNOME the Shell takes Super+X and Super+Z as pressed on its keyboard, and the companion passes them on
and types VOCO's pastes; the namespace has no /dev/input and a null /dev/uinput, so nothing else
can. `voco --fix` is the other route, a desktop binding's. Each step wants exactly the fixed text
in the field, one notification that names none of its words, and one recording. Synthetic speech
only (tests/fixtures/fix-speech). test-native-full-app.py's `fix` case covers X11, the screen lock
and VOCO's own window.

VOCO_FIX_FIELDS picks the fields, separated by commas: gtk3, gtk4 and webkit; `firefox`, a text area
in the Firefox that VOCO_FIX_FIREFOX names, which shares no text, so VOCO asks it with keys; and
`foot`, a terminal whose program writes down every byte it gets, where every fix must refuse.
"""
import collections
import http.server
import json
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import threading
import time

from gi.repository import Gio, GLib

root = Path(sys.argv[1]); out = root / 'evidence'
repo = Path(__file__).resolve().parent.parent
clips = repo / 'tests/fixtures/fix-speech'
assert (os.environ['WAYLAND_DISPLAY'] == 'voco-delivery' or 'SWAYSOCK' in os.environ) and os.environ['HOME'] == str(root / 'home')
assert not Path('/dev/input').exists() and os.path.samefile('/dev/uinput', '/dev/null')
keyboard = {**{k: v for k, v in os.environ.items() if k != 'XAUTHORITY'}, 'DISPLAY': os.environ['VOCO_DELIVERY_KEYBOARD_DISPLAY']}
trace_path = root / 'state/voco/hotkey-trace.jsonl'
MEET, SEND = "Let's meet at the %s on Thursday afternoon. ", 'Please send the %s report to Martin. '
steps, processes, notices = [], [], []
report = {'steps': steps, 'passed': False}


def launch(name, command, **options):
    with (out / f'{name}.log').open('w') as log:
        process = subprocess.Popen(command, stderr=log, **{'stdout': log, **options})
    processes.append(process)
    return process


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while GLib.MainContext.default().iteration(False):
            pass
        time.sleep(.005)


def wait_for(done, what, timeout=20):
    end = time.monotonic() + timeout
    while not done():
        assert time.monotonic() < end, 'Timed out waiting for ' + what
        assert app is None or app.poll() is None, 'VOCO exited'
        pump(.01)


def counts():
    counted = collections.Counter()
    for line in trace_path.read_text().splitlines() if trace_path.exists() else []:
        try:
            counted[json.loads(line)['event']] += 1
        except ValueError:
            pass  # The line still being written.
    return counted


def words(text):
    return re.findall(r'[a-z]+', text.lower())


def show_notifications():
    """The nested Shell runs no notification service, so this is what the person reads."""
    xml = '<node><interface name="org.freedesktop.Notifications"><method name="Notify">' + ''.join(
        f'<arg type="{kind}" direction="in"/>' for kind in ('s', 'u', 's', 's', 's', 'as', 'a{sv}', 'i')) + '<arg type="u" direction="out"/></method></interface></node>'
    def notify(connection, sender, path, interface, method, values, invocation):
        summary, body = values.unpack()[3:5]
        # Sway's session here has no bar for the tray icon, which VOCO says once.
        if summary != 'VOCO has no icon in the top bar':
            notices.append(dict(t=time.monotonic(), summary=summary, body=body))
        invocation.return_value(GLib.Variant('(u)', (len(notices),)))
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    bus.register_object('/org/freedesktop/Notifications', Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0], notify, None, None)
    Gio.bus_own_name_on_connection(bus, 'org.freedesktop.Notifications', Gio.BusNameOwnerFlags.REPLACE, None, None)


class Field:
    def __init__(self, kind):
        self.child = launch(kind, ['/usr/bin/python3', str(repo / 'scripts/fixtures/delivery-native.py'), kind],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        wait_for(lambda: self.ask('entry')['focus'] == 'entry', kind + ' to have the keyboard focus')

    def ask(self, command='read'):
        self.child.stdin.write(command.encode() + b'\n')
        assert select.select([self.child.stdout], [], [], 5)[0], 'The field did not answer'
        return {'focus': None, 'entry': None, **json.loads(self.child.stdout.readline())}

    def text(self):
        return self.ask()['entry']

    def close(self):
        self.child.terminate()
        self.child.wait(timeout=5)


class Firefox(Field):
    """The page says what it holds, so nothing asks Firefox for it."""
    PAGE = """<!doctype html><title>field</title><textarea id=f style="width:90%;height:200px"></textarea><script>
        setInterval(() => fetch('/', {method: 'POST', body: JSON.stringify({text: f.value, focused:
            document.hasFocus() && document.activeElement === f, collapsed: f.selectionStart === f.selectionEnd,
            caret: f.selectionStart})}), 40); f.focus();</script>"""

    def __init__(self, kind):
        self.state = {}
        field = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self, body=b''):
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.answer(Firefox.PAGE.encode())

            def do_POST(self):
                field.state = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                self.answer()

            def log_message(self, *_args):
                pass
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        profile = root / 'firefox'
        profile.mkdir()
        (profile / 'user.js').write_text(''.join(f'user_pref("{name}", {value});\n' for name, value in {
            'browser.aboutwelcome.enabled': 'false', 'browser.shell.checkDefaultBrowser': 'false',
            'datareporting.policy.dataSubmissionEnabled': 'false', 'browser.sessionstore.resume_from_crash': 'false',
            'toolkit.telemetry.reportingpolicy.firstRun': 'false', 'app.update.enabled': 'false'}.items()))
        self.child = launch(kind, [os.environ['VOCO_FIX_FIREFOX'], '--no-remote', '--profile', str(profile),
                                   f'http://127.0.0.1:{self.server.server_port}/'],
                            env={**os.environ, 'MOZ_ENABLE_WAYLAND': '1'})
        wait_for(lambda: self.state.get('focused'), 'Firefox to have the keyboard focus', timeout=60)

    def text(self):
        return self.state.get('text')


class Terminal(Field):
    RAW = "import os, sys, tty; tty.setraw(0)\nwhile True: open(sys.argv[1], 'ab').write(os.read(0, 1024))"

    def __init__(self, kind):
        self.bytes = out / f'{kind}.bytes'
        self.bytes.write_bytes(b'')
        self.child = launch(kind, ['foot', sys.executable, '-c', self.RAW, str(self.bytes)])
        pump(4)

    def text(self):
        return self.bytes.read_bytes().decode(errors='replace')


def press(chord):
    """As a hand does it: the modifier goes down before the letter, not 12 ms before it as
    xdotool's own chords. VOCO's paste may hold Shift for up to 24 ms more, which would make
    a faster chord another one."""
    modifier, letter = chord.split('+')
    subprocess.run(['xdotool', 'keydown', modifier, 'sleep', '.05', 'key', letter, 'keyup', modifier],
                   env=keyboard, check=True, timeout=5)


def bound():
    subprocess.run([str(root / 'voco'), '--fix'], check=True, timeout=20)


def say(clip):
    """Plays a clip into the virtual microphone; the time it ended."""
    player = subprocess.Popen(['paplay', '--device=fixture', str(clips / f'{clip}.wav')])
    wait_for(lambda: player.poll() is not None, 'the clip ' + clip)
    assert player.returncode == 0, 'paplay failed'
    return time.monotonic()


def listening(before, times=1):
    wait_for(lambda: counts()['recording_state_active'] == before['recording_state_active'] + times, 'VOCO to listen', timeout=25)
    pump(.2)


def fix(field, step, start, clip, title, wanted, stop=None):
    before, seen = counts(), len(notices)
    start()
    listening(before)
    ended = say(clip)
    if stop:
        stop()
    answer(field, step, before, seen, title, wanted, ended)


def answer(field, step, before, seen, title, wanted, ended, recordings=1):
    changed = None
    end = time.monotonic() + 20
    while time.monotonic() < end and len(notices) == seen:
        if title == 'Text fixed' and changed is None and field.text() == wanted:
            changed = time.monotonic()
        pump(.01)
    pump(.7)
    got = notices[seen:]
    row = dict(field=field.kind, step=step, notifications=[dict(summary=n['summary'], body=n['body']) for n in got], text=field.text(),
               secondsToField=round(changed - ended, 2) if changed and ended else None)
    steps.append(row)
    print(json.dumps(row), flush=True)
    assert [n['summary'] for n in got] == [title], f'{step}: {got}'
    spoken = set(words(wanted)) - {'the', 'at', 'on', 'to', 'it', 's', 'let'}
    assert not spoken & set(words(' '.join(n['summary'] + ' ' + n['body'] for n in got))), f'{step} named the words'
    assert row['text'] == wanted, f"{step} left {row['text']!r}"
    assert counts()['recording_state_active'] == before['recording_state_active'] + recordings, f'{step} recorded another number of times'


def dictate(field, clip, wanted):
    before = counts()
    press('super+x')
    listening(before)
    say(clip)
    pump(.5)
    press('super+x')
    wait_for(lambda: counts()['dictation_stop_to_idle'] > before['dictation_stop_to_idle'], 'the dictation to end')
    wait_for(lambda: field.text() == wanted, f'the dictation in the field, not {field.text()!r}', timeout=5)


def fixes(kind):
    field = {'firefox': Firefox, 'foot': Terminal}.get(kind, Field)(kind); field.kind = kind
    try:
        (refuse_in if kind == 'foot' else fix_in)(field)
    finally:
        # A field left open keeps the keyboard focus from the next one.
        field.close()


def fix_in(field):
    dictate(field, 'dictation', MEET % 'station')
    fix(field, 'Super+Z', lambda: press('super+z'), 'library', 'Text fixed', MEET % 'library')
    fix(field, 'a second fix, ended by Super+Z', lambda: press('super+z'), 'museum', 'Text fixed', MEET % 'museum', lambda: press('super+z'))
    fix(field, 'voco --fix', bound, 'library', 'Text fixed', MEET % 'library')
    fix(field, 'words that belong nowhere', lambda: press('super+z'), 'elsewhere', 'Nothing changed', MEET % 'library')
    # Held past the repeat delay, it is one press.
    before, seen = counts(), len(notices)
    subprocess.run(['xdotool', 'keydown', 'super', 'keydown', 'z', 'sleep', '1.2', 'keyup', 'z', 'keyup', 'super'], env=keyboard, check=True, timeout=10)
    listening(before)
    answer(field, 'a held Super+Z', before, seen, 'Text fixed', MEET % 'museum', say('museum'))
    # A new dictation right after, which the next fix ends and works on.
    before = counts()
    press('super+x')
    listening(before)
    say('dictation2')
    pump(.4)
    seen = len(notices)
    press('super+z')
    listening(before, 2)
    answer(field, 'a fix while still dictating', before, seen, 'Text fixed', MEET % 'museum' + SEND % 'final', say('final'), recordings=2)


def refuse_in(field):
    dictate(field, 'dictation', MEET % 'station')
    fix(field, 'Super+Z', lambda: press('super+z'), 'library', 'Nothing changed', MEET % 'station')
    fix(field, 'voco --fix', bound, 'library', 'Nothing changed', MEET % 'station')


app = None
try:
    show_notifications()
    runtime = Path(os.environ['XDG_RUNTIME_DIR'])
    per_user = Path(f'/run/user/{os.getuid()}/pulse')
    per_user.mkdir(parents=True, exist_ok=True)
    os.environ.update(PULSE_SERVER=f'unix:{runtime}/pulse.sock', PULSE_SOURCE='voco_fixture', PULSE_SINK='fixture')
    # As in test-native-desktop.sh: the serial makes VOCO's own recorder capture.
    launch('pulse', ['pulseaudio', '--daemonize=no', '--use-pid-file=no', '--exit-idle-time=-1', '--disable-shm=true', '-n',
                     '-L', f'module-native-protocol-unix socket={runtime}/pulse.sock auth-anonymous=1',
                     '-L', f'module-native-protocol-unix socket={per_user}/native auth-anonymous=1',
                     '-L', 'module-null-sink sink_name=fixture rate=48000',
                     '-L', 'module-remap-source master=fixture.monitor source_name=voco_fixture '
                           'source_properties="device.description=Fixture-microphone object.serial=1"'])
    wait_for((runtime / 'pulse.sock').exists, 'PulseAudio')
    subprocess.run(['pactl', 'set-default-source', 'voco_fixture'], check=True)
    app = launch('voco', [str(root / 'voco')], stdout=None, env={**os.environ, 'RUST_LOG': 'info', 'VOCO_HOTKEY_TRACE': '1'})
    wait_for(lambda: counts()['frontend_hotkey_listener_registered'], 'VOCO to start', timeout=60)
    pump(8)  # The companion attaches, and the model loads.
    first = Field('gtk3'); first.kind = 'gtk3'
    before, seen = counts(), len(notices)
    press('super+z')
    answer(first, 'nothing dictated yet', before, seen, 'Nothing changed', '', None, recordings=0)
    first.close()
    failures = []
    for kind in os.environ.get('VOCO_FIX_FIELDS', 'gtk3,gtk4,webkit').split(','):
        try:
            fixes(kind)
        except (AssertionError, subprocess.SubprocessError) as error:
            failures.append(f'{kind}: {error}; the last notification: {notices[-1:]}')
            print('FAILED', failures[-1], flush=True)
    named = {'station', 'library', 'museum', 'thursday', 'martin', 'draft', 'kitchen'}
    for path in (out / 'voco.log', trace_path):
        assert not named & set(words(path.read_text())), f'{path.name} names dictated words'
    report.update(passed=not failures, failures=failures)
finally:
    if trace_path.exists():
        (out / 'trace.jsonl').write_bytes(trace_path.read_bytes())
    (out / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    for process in reversed(processes):
        if process.poll() is None:
            process.terminate()
sys.exit(0 if report['passed'] else 1)
