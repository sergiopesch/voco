"""Fixing the last dictation by voice, whole, on Wayland: real VOCO, the pinned model, a virtual
microphone and fields of real toolkits in a nested GNOME Shell with VOCO's companion, or in Sway.

    VOCO_DELIVERY_PLATFORM=gnome-wayland VOCO_DELIVERY_SUITE=fix VOCO_NATIVE_APP_BINARY=target/debug/voco \\
      scripts/test-application-delivery.sh

VOCO_DELIVERY_PLATFORM=sway runs it in Sway, whose own bindings run `voco --toggle` and `voco --fix`
on the same keys, and where VOCO types with the keyboard it makes inside Sway. test-fix-login.sh
runs it in the login of a throwaway machine, such as Hyprland's, which starts on nothing less.

On GNOME the Shell takes Super+X and Super+Z as pressed on its keyboard, and the companion passes them on
and types VOCO's pastes; the namespace has no /dev/input and a null /dev/uinput, so nothing else
can. `voco --fix` is the other route, a desktop binding's. Each step wants exactly the fixed text
in the field, one notification that names none of its words, and one recording. Synthetic speech
only (tests/fixtures/fix-speech). test-native-full-app.py's `fix` case covers X11, the screen lock
and VOCO's own window.

VOCO_FIX_FIELDS picks the fields, separated by commas: gtk3, gtk4 and webkit; `firefox`, a text area
in the Firefox that VOCO_FIX_FIREFOX names, which shares no text, so VOCO asks it with keys, or,
with VOCO_FIX_CLIPBOARD=0, refuses and names the switch in Settings to try first; and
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
import wave

from gi.repository import Gio, GLib

root = Path(sys.argv[1]); out = root / 'evidence'
repo = Path(__file__).resolve().parent.parent
clips = repo / 'tests/fixtures/fix-speech'
platform = os.environ['VOCO_DELIVERY_PLATFORM']
# A whole login on a throwaway machine (test-fix-login.sh): its own compositor, keys, bars and notifications.
login = platform == 'login'
assert os.environ['HOME'] == str(root / 'home')
assert login or not Path('/dev/input').exists() and os.path.samefile('/dev/uinput', '/dev/null')
scripted = os.environ.get('VOCO_FIX_RECOGNIZER') == 'scripted'
SENTENCES = dict(re.findall(r'^\| `(\w+)\.wav` \| (.+?) \|$', (clips / 'README.md').read_text(), re.M))
# The keys, by their kernel codes, that type the letters VOCO's shortcuts name in the layout under test. A Russian layout types none of them, and its
# keyboards show both alphabets, so there it is the US layout's.
LETTERS = {'de': dict(z=21, x=45, j=36), 'fr': dict(z=17, x=45, j=36), 'us(dvorak)': dict(z=53, x=48, j=46)}.get(
    os.environ.get('VOCO_FIX_LAYOUT', 'us'), dict(z=44, x=45, j=36))
trace_path = root / 'state/voco/hotkey-trace.jsonl'
MEET, SEND = "Let's meet at the %s on Thursday afternoon. ", 'Please send the %s report to Martin. '
# "Fix text with the clipboard" in Settings, off for a new user.
with_clipboard = os.environ.get('VOCO_FIX_CLIPBOARD', '1') != '0'
# How many times as long an emulated machine may take.
SLOWNESS = float(os.environ.get('VOCO_FIX_SLOWNESS', '1'))
steps, processes, notices, kept = [], [], [], []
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
    end = time.monotonic() + timeout * SLOWNESS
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
    """Notes each notification as the person reads it. GNOME 48 and later show them themselves, and a
    monitor on the session bus listens; elsewhere nothing here shows any, so this does."""
    def note(values):
        summary, body = values.unpack()[3:5]
        # Sway's session here has no bar for the tray icon, which VOCO says once.
        if summary != 'VOCO has no icon in the top bar':
            notices.append(dict(t=time.monotonic(), summary=summary, body=body))
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    owned = bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'NameHasOwner',
                          GLib.Variant('(s)', ('org.freedesktop.Notifications',)), None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
    if owned:
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        monitor = Gio.DBusConnection.new_for_address_sync(os.environ['DBUS_SESSION_BUS_ADDRESS'], flags, None, None)
        service = bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'GetNameOwner',
                                GLib.Variant('(s)', ('org.freedesktop.Notifications',)), None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        def heard(connection, message, incoming):
            # GNOME's service hands each one on to the Shell by the same call.
            if incoming and message.get_member() == 'Notify' and message.get_body() and message.get_sender() != service:
                note(message.get_body())
            return None if incoming else message
        monitor.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus.Monitoring', 'BecomeMonitor',
                          GLib.Variant('(asu)', (["member='Notify',interface='org.freedesktop.Notifications'"], 0)), None, Gio.DBusCallFlags.NONE, 3000, None)
        monitor.add_filter(heard)
        kept.append(monitor)
        return
    xml = '<node><interface name="org.freedesktop.Notifications"><method name="Notify">' + ''.join(
        f'<arg type="{kind}" direction="in"/>' for kind in ('s', 'u', 's', 's', 's', 'as', 'a{sv}', 'i')) + '<arg type="u" direction="out"/></method></interface></node>'
    def notify(connection, sender, path, interface, method, values, invocation):
        note(values)
        invocation.return_value(GLib.Variant('(u)', (len(notices) + 1,)))
    bus.register_object('/org/freedesktop/Notifications', Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0], notify, None, None)
    Gio.bus_own_name_on_connection(bus, 'org.freedesktop.Notifications', Gio.BusNameOwnerFlags.REPLACE, None, None)


class Field:
    def __init__(self, kind):
        self.child = launch(kind, ['/usr/bin/python3', str(repo / 'scripts/fixtures/delivery-native.py'), kind],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        wait_for(lambda: self.ask('entry')['focus'] == 'entry', kind + ' to have the keyboard focus')

    def ask(self, command='read'):
        self.child.stdin.write(command.encode() + b'\n')
        assert select.select([self.child.stdout], [], [], 5 * SLOWNESS)[0], 'The field did not answer'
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


class XTest:
    """The private Xvfb's keyboard, which a nested compositor reads as its own."""
    def __init__(self):
        self.env = {**{k: v for k, v in os.environ.items() if k != 'XAUTHORITY'}, 'DISPLAY': os.environ['VOCO_DELIVERY_KEYBOARD_DISPLAY']}

    def typing(self):
        """Whether Shift is down on this X server: VOCO's own, under a paste."""
        import ctypes
        if not hasattr(self, 'x'):
            self.x = ctypes.CDLL('libX11.so.6')
            self.x.XOpenDisplay.restype = ctypes.c_void_p
            self.display = ctypes.c_void_p(self.x.XOpenDisplay(self.env['DISPLAY'].encode()))
            self.x.XDefaultRootWindow.restype = ctypes.c_ulong
            self.root = ctypes.c_ulong(self.x.XDefaultRootWindow(self.display))
        out = [ctypes.c_ulong(), ctypes.c_ulong()] + [ctypes.c_int() for _ in range(4)]
        mask = ctypes.c_uint()
        self.x.XQueryPointer(self.display, self.root, *map(ctypes.byref, out), ctypes.byref(mask))
        self.mask = mask.value
        return bool(mask.value & 1)

    def modifiers(self):
        """Shift, Control, Alt and Super still down on this X server."""
        self.typing()
        return self.mask & 0b1001101

    def chord(self, modifier, letter, gap, hold):
        letter = str(LETTERS[letter] + 8)
        subprocess.run(['xdotool', 'keydown', modifier, 'sleep', str(gap), 'keydown', letter, 'sleep', str(hold), 'keyup', letter, 'keyup', modifier],
                       env=self.env, check=True, timeout=10)


class Mutter:
    """A headless Shell's keyboard, through Mutter's RemoteDesktop as GNOME Remote Desktop's keys go."""
    KEYS = dict(super=125, alt=56, shift=42)

    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.path = self.bus.call_sync('org.gnome.Mutter.RemoteDesktop', '/org/gnome/Mutter/RemoteDesktop', 'org.gnome.Mutter.RemoteDesktop',
                                       'CreateSession', None, GLib.VariantType('(o)'), Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        self.session('Start')
        # Mutter adds the keyboard at its first key: a lone Shift, which nothing binds.
        for pressed in (True, False):
            self.key('shift', pressed)

    def session(self, method, params=None):
        self.bus.call_sync('org.gnome.Mutter.RemoteDesktop', self.path, 'org.gnome.Mutter.RemoteDesktop.Session',
                           method, params, None, Gio.DBusCallFlags.NONE, 3000, None)

    def key(self, name, pressed):
        self.session('NotifyKeyboardKeycode', GLib.Variant('(ub)', ({**self.KEYS, **LETTERS}[name], pressed)))

    def typing(self):
        return bool(self.modifiers() & 1)

    def modifiers(self):
        state = self.bus.call_sync('org.gnome.Shell', '/org/voco/PrivateShellProbe', 'org.voco.PrivateShellProbe', 'GetInputState',
                                   None, None, Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        return json.loads(state)['modifiers'] & 0b1001101

    def chord(self, modifier, letter, gap, hold):
        for name, pressed, wait in ((modifier, True, gap), (letter, True, hold), (letter, False, .002), (modifier, False, 0)):
            self.key(name, pressed)
            time.sleep(wait)


class Kernel:
    """A keyboard of the kernel's own, which a login's compositor takes as it takes a person's."""
    KEYS = dict(super=125, alt=56, shift=42)

    def __init__(self):
        sys.path.insert(0, str(repo / 'scripts'))
        from fix_text_session import KernelKeyboard
        self.device = KernelKeyboard()

    def chord(self, modifier, letter, gap, hold):
        for code, pressed, wait in ((self.KEYS[modifier], True, gap), (LETTERS[letter], True, hold),
                                    (LETTERS[letter], False, .002), (self.KEYS[modifier], False, 0)):
            self.device.key(code, pressed)
            time.sleep(wait)


def press(chord, gap=.05, hold=.02):
    """As a hand does it: the modifier goes down before the letter."""
    keyboard.chord(*chord.split('+'), gap, hold)



def bound():
    subprocess.run([str(root / 'voco'), '--fix'], check=True, timeout=20)


def will_say(clip, sentence=None):
    """What the scripted recognizer hears next; the model hears the clip itself."""
    if scripted:
        sentence = sentence or SENTENCES.get(clip, '')
        # A slow machine types slowly too: the words come in as many fewer pastes.
        pace = '' if SLOWNESS == 1 or sentence.startswith('@') else f'@{.3 * SLOWNESS} '
        (root / 'speech/say.txt').write_text(pace + sentence)


def say(clip):
    """Plays a clip into the virtual microphone; the time it ended."""
    path = clips / f'{clip}.wav'
    if scripted and SLOWNESS > 1:
        # The script needs some sound, not the words, and a machine this slow may fall more than 3 s behind, where VOCO stops.
        with wave.open(str(path)) as whole, wave.open(str(root / 'short.wav'), 'wb') as short:
            short.setparams(whole.getparams())
            whole.setpos(whole.getframerate() // 2)
            short.writeframes(whole.readframes(whole.getframerate()))
        path = root / 'short.wav'
    player = subprocess.Popen(['paplay', '--device=fixture', str(path)])
    wait_for(lambda: player.poll() is not None, 'the clip ' + clip)
    assert player.returncode == 0, 'paplay failed'
    return time.monotonic()


def listening(before, times=1):
    wait_for(lambda: counts()['recording_state_active'] == before['recording_state_active'] + times, 'VOCO to listen', timeout=25)
    pump(.2)


def fix(field, step, start, clip, title, wanted, stop=None):
    before, seen = counts(), len(notices)
    will_say(clip)
    start()
    listening(before)
    ended = say(clip)
    if stop:
        stop()
    answer(field, step, before, seen, title, wanted, ended)


def answer(field, step, before, seen, title, wanted, ended, recordings=1):
    changed = None
    end = time.monotonic() + 20 * SLOWNESS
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
    will_say(clip)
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
        (refuse_in if kind == 'foot' or kind == 'firefox' and not with_clipboard else fix_in)(field)
    finally:
        # A field left open keeps the keyboard focus from the next one.
        field.close()


def fix_in(field):
    evening = MEET.replace('afternoon', 'evening')
    dictate(field, 'dictation', MEET % 'station')
    # No typed word is said here but "the": the sound places the first, and the word named as wrong the second.
    fix(field, 'only the word, after "no"', lambda: press('super+z'), 'stadium', 'Text fixed', MEET % 'stadium')
    fix(field, 'both words named', lambda: press('super+z'), 'change', 'Text fixed', MEET % 'library')
    fix(field, 'Super+Z', lambda: press('super+z'), 'museum', 'Text fixed', MEET % 'museum')
    fix(field, 'Super+Z again', lambda: press('super+z'), 'library', 'Text fixed', MEET % 'library')
    # The dictation's last word, said with the words before it.
    fix(field, 'the last word', lambda: press('super+z'), 'evening', 'Text fixed', evening % 'library')
    fix(field, 'a second fix, opened with "no, I meant" and ended by Super+Z', lambda: press('super+z'), 'meant', 'Text fixed', evening % 'museum', lambda: press('super+z'))
    fix(field, 'voco --fix', bound, 'library', 'Text fixed', evening % 'library')
    fix(field, 'words that belong nowhere', lambda: press('super+z'), 'elsewhere', 'Nothing changed', evening % 'library')
    # Held past the repeat delay, it is one press.
    before, seen = counts(), len(notices)
    will_say('museum')
    press('super+z', hold=1.2)
    listening(before)
    answer(field, 'a held Super+Z', before, seen, 'Text fixed', evening % 'museum', say('museum'))
    # A new dictation right after, which the next fix ends and works on.
    before = counts()
    will_say('dictation2')
    press('super+x')
    listening(before)
    say('dictation2')
    pump(.4)
    seen = len(notices)
    will_say('final')
    press('super+z')
    listening(before, 2)
    answer(field, 'a fix while still dictating', before, seen, 'Text fixed', evening % 'museum' + SEND % 'final', say('final'), recordings=2)


def refuse_in(field):
    dictate(field, 'dictation', MEET % 'station')
    fix(field, 'Super+Z', lambda: press('super+z'), 'library', 'Nothing changed', MEET % 'station')
    fix(field, 'voco --fix', bound, 'library', 'Nothing changed', MEET % 'station')
    # A switch is named only where it would help, never for a terminal; the
    # clipboard's only once the other one is on, which this session leaves off.
    named = ['Turn on Fix text in more apps' in n['body'] for n in notices[-2:]]
    assert named == [field.kind != 'foot'] * 2, notices[-2:]


def resources():
    """What VOCO and its web process hold: files, threads and resident megabytes."""
    pids, total = {app.pid}, dict(files=0, threads=0, mb=0)
    for entry in sorted((int(name) for name in os.listdir('/proc') if name.isdigit())):
        try:
            status = dict(line.split(':', 1) for line in Path(f'/proc/{entry}/status').read_text().splitlines() if ':' in line)
            if entry in pids or int(status['PPid']) in pids:
                pids.add(entry)
                total['files'] += len(os.listdir(f'/proc/{entry}/fd'))
                total['threads'] += int(status['Threads'])
                total['mb'] += int(status.get('VmRSS', '0').split()[0]) // 1024
        except (OSError, KeyError):
            continue
    return dict(total, processes=len(pids))


def idle():
    """Nothing listens, types or fixes any more."""
    wait_for(lambda: counts()['dictation_stop_to_idle'] >= counts()['recording_state_active'], 'VOCO to be idle')
    pump(.3)


def race(field, times):
    """A fast Super+Z at any moment of VOCO's typing, every other time as VOCO's own Shift is down: each must end the dictation and start a fix, and
    no letter of it may reach the field. A tone keeps the scripted recognizer talking."""
    import random
    chance = random.Random(int(os.environ.get('VOCO_FIX_SEED', '1')))
    with wave.open(str(root / 'tone.wav'), 'wb') as tone:
        tone.setparams((1, 2, 16000, 0, 'NONE', None))
        tone.writeframes(b''.join(int(8000 if at // 40 % 2 else -8000).to_bytes(2, 'little', signed=True) for at in range(16000 * 8)))
    lost, typed = [], []
    for trial in range(times):
        before = counts()
        # A dictation long enough to be typing at any moment of the press.
        will_say(None, '@0.08 ' + ' '.join(['alpha', 'bravo', 'delta', 'echo'] * 40))
        keyboard.chord('super', 'x', .05, .02)
        listening(before)
        player = subprocess.Popen(['paplay', '--device=fixture', str(root / 'tone.wav')])
        pump(chance.uniform(1, 2.5))
        gap = chance.choice((.002, .005, .01, .015, .02, .03, .05))
        until = time.monotonic() + (2 if trial % 2 else 0)
        while time.monotonic() < until and not keyboard.typing():
            pass
        press('super+z', gap, chance.choice((.01, .03, .06)))
        end = time.monotonic() + 1.5
        while counts()['fix_event_emitted'] == before['fix_event_emitted'] and time.monotonic() < end:
            pump(.02)
        if counts()['fix_event_emitted'] == before['fix_event_emitted']:
            lost.append([gap, bool(trial % 2)])
            press('super+z')
        player.kill(); player.wait()
        # The fix that now listens hears nothing and is ended.
        try:
            wait_for(lambda: counts()['recording_state_active'] >= before['recording_state_active'] + 2, 'the fix', 12)
            pump(.4)
            press('super+z')
        except AssertionError as error:
            print('race:', trial, error, notices[-1:], flush=True)
        idle()
        text = field.text()
        if re.search('[zx]', text, re.I):
            typed.append(text[-40:])
        field.ask('clear')
    result = dict(step='race', presses=times, lost=lost, letters=typed)
    steps.append(result)
    print(json.dumps(result), flush=True)
    assert not lost and not typed, f'{len(lost)} of {times} presses were lost, {len(typed)} typed a letter'


def soak(field, cycles):
    """One session kept busy: each cycle dictates and then fixes in one of the ways a hand does, some of them wrong. Counts what went other than it should,
    and follows VOCO's files, threads and memory."""
    import random
    chance = random.Random(int(os.environ.get('VOCO_FIX_SEED', '1')))
    def twice(gap):
        press('super+z'); time.sleep(gap); press('super+z')
    def cancelled():
        before, seen = counts(), len(notices)
        will_say('elsewhere')
        press('super+z')
        listening(before)
        press('super+z')
        answer(field, 'cancelled', before, seen, 'Nothing changed', MEET % 'station', None)
    def held():
        before, seen = counts(), len(notices)
        will_say('library')
        press('super+z', hold=1.2)
        listening(before)
        answer(field, 'held', before, seen, 'Text fixed', MEET % 'library', say('library'))
    def dictating():
        before = counts()
        will_say('dictation2')
        press('super+x')
        listening(before)
        say('dictation2')
        seen = len(notices)
        will_say('final')
        press('super+z', chance.choice((.003, .02, .05)))
        listening(before, 2)
        answer(field, 'while dictating', before, seen, 'Text fixed', MEET % 'station' + SEND % 'final', say('final'), recordings=2)
    ways = dict(
        pressed=lambda: fix(field, 'pressed', lambda: press('super+z'), 'library', 'Text fixed', MEET % 'library'),
        fast=lambda: fix(field, 'fast', lambda: press('super+z', .002, .008), 'library', 'Text fixed', MEET % 'library'),
        ended=lambda: fix(field, 'ended', lambda: press('super+z'), 'library', 'Text fixed', MEET % 'library', lambda: press('super+z')),
        twice=lambda: fix(field, 'twice', lambda: twice(.06), 'library', 'Text fixed', MEET % 'library'),
        nowhere=lambda: fix(field, 'nowhere', lambda: press('super+z'), 'elsewhere', 'Nothing changed', MEET % 'station'),
        command=lambda: fix(field, 'command', bound, 'library', 'Text fixed', MEET % 'library'),
        cancelled=cancelled, held=held, dictating=dictating)
    tally, wrong, held_down, used = collections.Counter(), [], 0, [resources()]
    order = [way for _ in range(cycles // len(ways) + 1) for way in chance.sample(list(ways), len(ways))][:cycles]
    for at, way in enumerate(order, 1):
        try:
            field.ask('clear')
            dictate(field, 'dictation', MEET % 'station')
            ways[way]()
            tally[way] += 1
        except AssertionError as error:
            wrong.append([at, way, str(error)[:300]])
            print('soak:', *wrong[-1], flush=True)
            idle()
        held_down += bool(keyboard.modifiers())
        if at % 20 == 0:
            used.append(resources())
            print('soak:', at, dict(tally), used[-1], flush=True)
    result = dict(step='soak', cycles=cycles, right=dict(tally), wrong=wrong, modifiersLeftDown=held_down, resources=used)
    steps.append(result)
    print(json.dumps(result), flush=True)
    assert not wrong and not held_down, f'{len(wrong)} of {cycles} cycles went wrong, {held_down} left a modifier down'


def stalled(field):
    """The app stops answering as VOCO changes its text, and the person goes on in another one: that dictation waits for the change to give up, and loses
    no word. Whatever VOCO then says of the change must be true."""
    import signal
    dictate(field, 'dictation', MEET % 'station')
    before, seen = counts(), len(notices)
    will_say('library')
    press('super+z')
    listening(before)
    say('library')
    wait_for(lambda: counts()['dictation_recording_stopped'] > before['dictation_recording_stopped'], 'the listening to end')
    field.child.send_signal(signal.SIGSTOP)
    try:
        other = Field('gtk3')
        started = time.monotonic()
        before = counts()
        will_say('dictation2')
        press('super+x')
        listening(before)
        say('dictation2')
        press('super+x')
        stopped = time.monotonic()
        wait_for(lambda: counts()['dictation_stop_to_idle'] > before['dictation_stop_to_idle'], 'the dictation to end', timeout=60)
        waited = time.monotonic() - stopped
        wait_for(lambda: other.text() == SEND % 'draft', f'the dictation in the other field, not {other.text()!r}', timeout=5)
        said = [n['summary'] for n in notices[seen:]]
        other.close()
    finally:
        field.child.send_signal(signal.SIGCONT)
    pump(1)
    text = field.text()
    row = dict(step='an app that stops answering', notifications=said, stopToIdle=round(waited, 2), text=text)
    steps.append(row); print(json.dumps(row), flush=True)
    assert text in (MEET % 'station', MEET % 'library') or 'Text fixed' not in said, 'a wrong change was reported as right'
    assert 'Text fixed' not in said or text == MEET % 'library', 'a change that failed was reported as right'


def preset(keys):
    """Chooses a preset in the menu of VOCO's tray icon."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    def call(name, path, interface, method, args=None):
        return bus.call_sync(name, path, interface, method, args, None, Gio.DBusCallFlags.NONE, 3000, None).unpack()
    for name in call('org.freedesktop.DBus', '/', 'org.freedesktop.DBus', 'ListNames')[0]:
        if call('org.freedesktop.DBus', '/', 'org.freedesktop.DBus', 'GetConnectionUnixProcessID', GLib.Variant('(s)', (name,)))[0] != app.pid:
            continue
        ITEMS = '/org/ayatana/NotificationItem'
        for path in re.findall(r'<node name="([^"]+)"/>', call(name, ITEMS, 'org.freedesktop.DBus.Introspectable', 'Introspect')[0]):
            menu = f'{ITEMS}/{path}/Menu'
            items = [call(name, menu, 'com.canonical.dbusmenu', 'GetLayout', GLib.Variant('(iias)', (0, -1, ['label'])))[1]]
            while items:
                number, properties, children = items.pop()
                if properties.get('label', '').endswith(' ' + keys):
                    return call(name, menu, 'com.canonical.dbusmenu', 'Event', GLib.Variant('(isvu)', (number, 'clicked', GLib.Variant('i', 0), 0)))
                items.extend(children)
    raise AssertionError(f'no preset {keys} in the tray menu')


def plasma():
    """What System Settings and other programs do to the keys KWin holds for VOCO."""
    global app
    meta, alt, letter = 0x10000000, 0x08000000, ord
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    def call(method, signature, *values):
        return bus.call_sync('org.kde.kglobalaccel', '/kglobalaccel', 'org.kde.KGlobalAccel', method, GLib.Variant(signature, values), None,
                             Gio.DBusCallFlags.NONE, 3000, None).unpack()
    def holder(key, modifier=meta):
        return call('actionList', '((ai))', ([modifier | letter(key), 0, 0, 0],))[0][:2]
    names = lambda action: ['voco', action, 'VOCO', action]
    config = Path(os.environ['XDG_CONFIG_HOME']) / 'voco/config.json'
    assert holder('X') == ['voco', 'dictation'] and holder('Z') == ['voco', 'fix'], 'KWin holds the shortcuts for something else'
    # The person gives the dictation another key there: VOCO's own settings follow.
    call('setForeignShortcutKeys', '(asa(ai))', names('dictation'), [([meta | letter('J'), 0, 0, 0],)])
    follows = lambda: wait_for(lambda: json.loads(config.read_text())['hotkey'] in ('Super+J', 'Meta+J'), "VOCO's settings to follow System Settings")
    follows()
    before = counts()
    press('super+j')
    listening(before)
    press('super+j')
    idle()
    # Alt+D, chosen in VOCO, is the dictation's also where the person had given it to the fix, which takes Super+Z again.
    call('setForeignShortcutKeys', '(asa(ai))', names('fix'), [([alt | letter('D'), 0, 0, 0],)])
    pump(1)
    preset('Alt+D')
    wait_for(lambda: holder('D', alt) == ['voco', 'dictation'] and holder('Z') == ['voco', 'fix'], 'Alt+D to pass from the fix to the dictation')
    # Cleared there, a shortcut stays off until it is chosen in VOCO, where the same one brings it back.
    preset('Super+X')
    wait_for(lambda: holder('X') == ['voco', 'dictation'], 'Super+X')
    call('setForeignShortcutKeys', '(asa(ai))', names('dictation'), [])
    pump(1)
    assert holder('X') == [], 'the dictation shortcut was not cleared'
    preset('Super+X')
    wait_for(lambda: holder('X') == ['voco', 'dictation'], 'the cleared shortcut to come back')
    call('setForeignShortcutKeys', '(asa(ai))', names('dictation'), [([meta | letter('J'), 0, 0, 0],)])
    follows()
    # VOCO's own setting moved while KWin wasn't there to hear of it, as in an X11 session: that one is the newer.
    app.terminate(); app.wait(timeout=20); app = None
    config.write_text(json.dumps({**json.loads(config.read_text()), 'hotkey': 'Super+K'}))
    app = start_voco()
    assert holder('K') == ['voco', 'dictation'] and json.loads(config.read_text())['hotkey'] == 'Super+K', 'an older key of System Settings came back'
    # One changed there while VOCO was away is newer than VOCO's.
    app.terminate(); app.wait(timeout=20); app = None
    call('setForeignShortcutKeys', '(asa(ai))', names('dictation'), [([meta | letter('J'), 0, 0, 0],)])
    app = start_voco()
    follows()
    # VOCO quits and gives its keys back; another program takes one of them, once VOCO's entry is gone.
    app.terminate()
    assert app.wait(timeout=20) == 128 + 15, 'VOCO ended without cleaning up'
    app = None
    field = Field('gtk3')
    press('super+z')
    wait_for(lambda: field.text() != '', 'Super+Z to reach the app again')
    field.close()
    other = ['other', 'undo', 'Other', 'Undo']
    call('unregister', '(ss)', 'voco', 'fix')
    call('doRegister', '(as)', other)
    call('setShortcutKeys', '(asa(ai)u)', other, [([meta | letter('Z'), 0, 0, 0],)], 6)
    seen = len(notices)
    app = start_voco()
    wait_for(lambda: any(n['summary'] == 'Super+Z is already in use' for n in notices[seen:]), 'VOCO to say that something else has Super+Z')
    assert holder('Z') == ['other', 'undo'] and holder('J') == ['voco', 'dictation'], 'VOCO took keys from another program, or lost its own'
    steps.append(dict(step="System Settings and another program's shortcut", passed=True))
    print(json.dumps(steps[-1]), flush=True)


def start_voco():
    shim = {'LD_PRELOAD': str(root / 'uinput-shim.so')} if platform in ('kwin', 'labwc') else {}
    before = counts()
    started = launch('voco', [str(root / 'voco')], stdout=None, env={**os.environ, **shim, 'RUST_LOG': 'info', 'VOCO_HOTKEY_TRACE': '1'})
    wait_for(lambda: counts()['frontend_hotkey_listener_registered'] > before['frontend_hotkey_listener_registered'], 'VOCO to start', timeout=60)
    pump(8 * SLOWNESS)  # The companion attaches, and the model loads.
    return started



app = None
try:
    keyboard = Kernel() if login else Mutter() if os.environ['VOCO_DELIVERY_KEYBOARD_DISPLAY'] == 'mutter' else XTest()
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
    app = start_voco()
    if os.environ.get('VOCO_FIX_OLD_PANEL'):
        # GNOME still runs the panel from before an update: VOCO says so, once, and its own keys stay the app's.
        pump(25)
        said = [n for n in notices if n['summary'] == 'Sign out once to use Super+Z']
        print(json.dumps(notices), flush=True)
        report.update(passed=len(said) == 1, steps=notices)
        sys.exit(0 if report['passed'] else 1)
    first = Field('gtk3'); first.kind = 'gtk3'
    before, seen = counts(), len(notices)
    press('super+z')
    answer(first, 'nothing dictated yet', before, seen, 'Nothing changed', '', None, recordings=0)
    first.close()
    failures = []
    for kind in filter(None, os.environ.get('VOCO_FIX_FIELDS', 'gtk3,gtk4,webkit').split(',')):
        try:
            if times := int(os.environ.get('VOCO_FIX_RACE', '0')):
                field = Field(kind); field.kind = kind
                race(field, times)
                field.close()
                continue
            if os.environ.get('VOCO_FIX_STALL'):
                field = Field(kind); field.kind = kind
                stalled(field)
                field.close()
                continue
            if cycles := int(os.environ.get('VOCO_FIX_SOAK', '0')):
                field = Field(kind); field.kind = kind
                soak(field, cycles)
                field.close()
                continue
            fixes(kind)
        except (AssertionError, subprocess.SubprocessError) as error:
            failures.append(f'{kind}: {error}; the last notification: {notices[-1:]}')
            print('FAILED', failures[-1], flush=True)
    if platform == 'kwin' and not failures:
        plasma()
    named = {'station', 'evening', 'library', 'museum', 'thursday', 'martin', 'draft', 'kitchen'}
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
