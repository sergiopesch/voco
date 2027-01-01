#!/usr/bin/python3
"""Full native capture/IPC/inference, pasted into the focused GTK field of a private X11 session.

A private PulseAudio fixture feeds the real app. Its source carries a PipeWire serial, as
every source of PipeWire's PulseAudio service does, so VOCO's own recorder captures, as in
an X11 session with PipeWire; in the default-microphone case it carries none, as with
PulseAudio itself, and the window records. The app copies each recognized chunk to
CLIPBOARD and PRIMARY with xclip, then sends xdotool [Space] Shift+Insert to whatever has
keyboard focus. Each appended suffix is pasted as it arrives; Stop pastes only what
remains, into the field focused at that moment.

delivery: A keeps focus and receives the fixture words exactly once; B stays empty.
focus-switch: the fixture plays with A focused; once A's streamed text settles, focus moves
to B and the fixture plays again, all in one recording. A keeps only text pasted while it
had focus; B receives the rest, including whatever Stop flushes.
spelling: settings without a spelling choice, as an earlier setup has, spell British. The
recognizer writes the fixture's "honor" the American way; A must receive "honour".
lock: a fake logind on a private system bus serves this session, locked when VOCO starts,
so its first read must see the lock and the shortcut starts nothing. After unlocking, a
lock stops a running dictation, the fixture then reaches no field, and the shortcut again
starts nothing; a dictation after unlocking delivers as in delivery. A stand-in for
RealtimeKit serves that bus too: VOCO must ask it for a higher priority for each thread of
the speech worker that recognizes, and for no other.
screensaver: a stand-in for xfce4-screensaver, which locks Xfce without telling logind,
takes its name on the session bus after VOCO started, already active: VOCO must ask it
then, and the shortcut starts nothing. Once it is dismissed, its ActiveChanged stops a
running dictation, the fixture then reaches no field, and the shortcut again starts
nothing. It is then killed while active, as a locker that crashed covers the screen no
longer, and a dictation delivers as in delivery.
lockers: three lockers that give VOCO neither a hint nor a name on a bus, with the fake
logind serving the session, unlocked. A program named swaylock, a copy of sleep, starts
during a dictation: VOCO looks for a locker's process once a second while it dictates and
must stop the dictation, the fixture then reaches no field, and the shortcut starts
nothing until that program ends. logind's request to lock, its Lock signal, then stops a
running dictation and refuses nothing afterwards. The session then leaves the foreground,
as when light-locker shows its greeter: that stops a running dictation, the fixture
reaches no field and the shortcut starts nothing until the session is in front again; a
dictation then delivers as in delivery.
web-process: WebKit's web process, which runs the renderer that drives dictation, dies
while a dictation runs, as one did on CI. VOCO must load its window again: a new web
process starts, a second renderer reports ready, the tray returns to Ready and one
notification says the dictation was interrupted. The shortcut pressed just then was meant
to stop it: it must start nothing, and a second notification says so. The web process then
dies again, and the shortcut is pressed while the window loads: that toggle must wait for
the third renderer and start a dictation. That one is stopped and the web process dies
while its last words go out: nothing is left to stop, so the next press must start a
dictation, which delivers as in delivery. At last the web process dies a fourth time,
during a dictation of nothing, while the hidden window has the keyboard, left alone with it
as by a window manager that insists: VOCO must put the window away for good then, which
gives the keyboard back.
modifier-hold: Alt is held from the start of speech until VOCO has requested a paste, then
0.3 s more, as when someone starts the shortcut. That paste must wait for the release:
Shift+Insert sent under a held Alt would turn the shortcut into Alt+Shift+D (#193).
Otherwise it delivers as in delivery.
slow-reader: field A starts each paste 250 ms after its keys, as an app busy with
something else reads the clipboard late. Each paste must still bring its own text: the
next copy, as when Stop's space follows the last words, must wait for that read (#317).
Otherwise it delivers as in delivery.
super-key: the shortcut is Super+X, and a stand-in window
manager (fixtures/x11-modifier-grab.py) keeps the Super key as Mutter does, replaying the
keys pressed under it. A replayed key skips grabs on the root window, so VOCO's shortcut
must also be grabbed on the top-level windows: Super+X must start and stop the dictation,
and no x may reach the field (#334). The VOCO input source is active, and the grab must
stay beside it. The window in front closes while the press that starts
it is down, as VOCO's popover does, which ends the grab on it. The press that stops it comes with Shift down, as when
it lands while VOCO holds Shift for a paste. Otherwise it delivers as in delivery.
default-microphone: the sound server lists a silent microphone before the fixture's, the
fixture's is the system default, no microphone is chosen in VOCO and nothing in VOCO's
environment names a source. No source carries a PipeWire serial, so VOCO must leave the
recording to the window, whose capture must record from the system default, not from the
first microphone WebKit lists (#335). The fixture plays twice. The first time the keyboard is
at VOCO's hidden window, as when the window in front closes: that window must stay mapped
while it records and no paste may go into it, and the words must arrive in A with the second
playback's, each once. In a last dictation, of nothing, the hidden window has the keyboard
until the end and must give it back then. Otherwise it delivers as in delivery.
recognition-failure: the speech worker stops answering once the first words have reached
A, as when a processor can't keep up, and recognition falls three seconds behind. VOCO
must type the rest of what it had recognized, so no word ends cut off, then end the
dictation by itself while the worker still doesn't answer: its recording stream closes,
the tray returns to Ready and one notification says so. The fixture, played again,
reaches no field; nothing is copied or kept for Review. A new dictation then delivers
as in delivery (#353).
held-command: no shortcut is pressed. `voco --toggle` runs as a desktop shortcut runs it
for a key held a second and a half: once, then at GNOME's default repeat, every 30 ms
from 500 ms on. One held key must start one dictation and, after the fixture, another
held key must stop it, with the words delivered as in delivery. Two single runs half a
second apart, where a held key's first repeat would come, must then start and stop a
dictation: a second press is not taken for a repeat (#356). In the next dictation the keyboard
comes to VOCO's hidden window, as when the window in front closes. VOCO's own recorder needs
no window, so it must give the keyboard back while the dictation goes on. The harness, as a
window manager with no other window does, then gives the keyboard to a window of its own off
the screen: the fixture's words must wait and reach A, each once, when A has the keyboard. So
must those of a dictation that starts while that window has it, and of one during which it goes
to a window of the desktop's type, as the one that shows its icons. Last, the microphone goes
away while the words wait: VOCO must have said that they wait, and must copy them.
layout-change: no VOCO input source is active, so VOCO's own X11 grab holds Alt+D. The
keyboard gets Dvorak while VOCO runs, then US with Dvorak as its second layout, switched
to and back, then Dvorak and Russian after it. The shortcut must be the key that types d
in the layout in use, and no other: a grab names a key by its number, and stayed on the key
that typed d when VOCO started. Under Russian, which has no d, it must be the key marked D
on a US keyboard, whichever key it was before. Every top-level window must have the grab on
the same key as the root before the press. Last, a desktop's own shortcut leaves the new key
half a second after the layout changed, and VOCO's must still move there. It dictates nothing.
Every other dictation case fails on IBus preedit or commit, a non-append field change, paste
refusal or failure, a copied remainder, recovery or fallback capture, then checks the real
tray menu and the Ready popover through AT-SPI.
launcher: VOCO starts as GIO launches its desktop entry, naming VOCO.desktop and this
process, and must open the Ready popover by itself once it is ready, with no second launch.
Escape must hide that popover and the hidden window, which stays mapped, must give the
keyboard back. It must do so again each time the keyboard comes back to it, as from Mutter
when the window in front closes, and leave a window manager that insists alone, after one
more look: many windows closed one right after another look the same at first. Mapped
again, it must ask to be left out of the taskbar and the pager: a window manager may clear
the state of a window that is unmapped.
A window manager's answer that carries the hidden window's size, as its answer to VOCO's
move does, must leave the popover telling the X server its own size and no other.
Settings, opened from that popover while such answers carry the popover's size, must keep
its own size, stand in the middle of its workarea, and accept its minimum again a second later.
autostart: the same start with DESKTOP_AUTOSTART_ID, as a login autostart has, must stay in
the tray, and VOCO's window must ask for no keyboard, have no frame and name the one size it
accepts from the first time it is mapped. Neither dictates.
"""
import collections
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import threading
import time
import gi

gi.require_version('Gtk', '3.0')
gi.require_version('GdkX11', '3.0')
gi.require_version('IBus', '1.0')
from gi.repository import Gtk, Gdk, GdkX11, GLib, IBus, Gio

root = Path(os.environ['VOCO_NATIVE_TEST_ROOT'])
repo = Path(__file__).resolve().parent.parent
assert os.environ['XDG_RUNTIME_DIR'] == str(root / 'runtime')
assert os.environ['PULSE_SERVER'] == 'unix:' + str(root / 'runtime/pulse.sock')
assert os.environ['DISPLAY'] == ':0'
case = os.environ.get('VOCO_NATIVE_APP_CASE', 'delivery')
assert case in ['delivery', 'focus-switch', 'spelling', 'lock', 'screensaver', 'lockers', 'web-process', 'modifier-hold', 'slow-reader', 'super-key', 'default-microphone', 'recognition-failure', 'held-command', 'layout-change', 'launcher', 'autostart'], 'Unsupported native application case'
# What the harness presses, for xdotool and for the stop gesture's fixture.
SHORTCUT = dict(keys='super+x', name='Super+X') if case == 'super-key' else dict(keys='alt+d', name='Alt+D')
trace_path = root / 'state/voco/hotkey-trace.jsonl'
model = root / 'speech/models/nemotron-speech-streaming-en-0.6b.q8_0.gguf'
sound = repo / 'tests/fixtures/speech' / ('1673-143396-0000.wav' if case == 'spelling' else '84-121123-0000.wav')
EXPECTED = ['honour'] if case == 'spelling' else ['go', 'do', 'you', 'hear']
# focus-switch speaks the fixture once per field, default-microphone once before A has the keyboard.
expected = EXPECTED * (2 if case in ('focus-switch', 'default-microphone') else 1)
# Every successful paste session traces these. Trace writes are unordered IPC: count, never order.
REQUIRED = ['dictation_desktop_paste_session_started', 'dictation_desktop_stream_started', 'recording_state_active',
            'dictation_desktop_paste_requested', 'dictation_desktop_paste_dispatched', 'dictation_desktop_live_prefix_dispatched',
            'dictation_recording_stopped', 'dictation_desktop_stream_flush_completed', 'dictation_stop_to_final_transcript',
            'dictation_stop_to_idle']
# Automatic paste was refused or stopped, the recognizer revised pasted text, or capture fell back to recovery.
FATAL = {'dictation_desktop_paste_unavailable', 'dictation_desktop_stream_failed', 'dictation_desktop_remainder_copied',
         'dictation_desktop_remainder_kept', 'dictation_desktop_snapshot_revised', 'recording_script_processor_connected',
         'dictation_capture_health_interrupted', 'dictation_recovery_retained'}
# The launch cases start VOCO as a launcher or a login autostart would, and never dictate.
LAUNCH = {'launcher': 'popover-opened-by-a-launcher-start', 'autostart': 'stayed-in-the-tray'}
t0 = time.monotonic()

def pump(duration=.05):
    until = time.monotonic() + duration
    context = GLib.MainContext.default()
    while time.monotonic() < until:
        while context.pending():
            context.iteration(False)
        time.sleep(.005)

def traces():
    if not trace_path.exists():
        return []
    records = []
    for line in trace_path.read_text().splitlines():
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            pass # the writer may be appending the final line
    return records

def counts():
    return collections.Counter(x['event'] for x in traces() if isinstance(x, dict) and x.get('event'))

def words(text):
    return re.findall('[a-z]+', (text or '').lower())

def wait_for(predicate, description, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        if app.poll() is not None:
            raise RuntimeError('VOCO exited before ' + description)
        stopped = sorted(FATAL.intersection(counts()))
        if stopped:
            raise AssertionError('Automatic paste stopped before %s: %s' % (description, ', '.join(stopped)))
        pump(.05)
    raise AssertionError('Timed out waiting for %s; last trace events: %s' % (description, [x.get('event') for x in traces()[-8:]]))

def until(predicate, description, timeout=20):
    """wait_for, through a failure that the case itself causes."""
    deadline = time.monotonic() + timeout
    while not predicate():
        assert app.poll() is None, 'VOCO exited before ' + description
        assert time.monotonic() < deadline, 'Timed out waiting for %s; last trace events: %s' % (description, [x.get('event') for x in traces()[-8:]])
        pump(.05)

def app_ready():
    # The renderer takes shortcuts and the worker is warm; a failed warm-up fails at once.
    output = (root / 'evidence/full-app.log').read_text()
    assert 'Selected speech model startup failed' not in output, 'Speech model startup failed; see full-app.log'
    return 'Bundled Nemotron streaming model ready' in output and counts()['frontend_hotkey_handler_ready'] > 0

def web_processes():
    # The private PID namespace holds only VOCO's.
    found = []
    for entry in Path('/proc').iterdir():
        try:
            if entry.name.isdigit() and Path(os.readlink(entry / 'exe')).name == 'WebKitWebProcess':
                found.append(int(entry.name))
        except OSError:
            pass # gone, or not ours to read
    return found

def play(description):
    player = subprocess.Popen([os.environ['VOCO_NATIVE_PAPLAY'], '--device=fixture', str(sound)])
    wait_for(lambda: player.poll() is not None, description)
    assert player.returncode == 0, 'paplay failed during ' + description

def play_holding_alt(description):
    """Play the fixture with Alt held until 0.3 s after VOCO requests a paste."""
    requested = counts()['dictation_desktop_paste_requested']
    hold = dict(paste_at=None, released=False)
    subprocess.run(['xdotool', 'keydown', 'Alt_L'], check=True)
    try:
        player = subprocess.Popen([os.environ['VOCO_NATIVE_PAPLAY'], '--device=fixture', str(sound)])
        def released_and_played():
            now = time.monotonic()
            if hold['paste_at'] is None and counts()['dictation_desktop_paste_requested'] > requested:
                hold['paste_at'] = now
            if not hold['released'] and hold['paste_at'] is not None and now - hold['paste_at'] >= .3:
                subprocess.run(['xdotool', 'keyup', 'Alt_L'], check=True)
                hold['released'] = True
            return hold['released'] and player.poll() is not None
        wait_for(released_and_played, description)
    finally:
        if not hold['released']:
            subprocess.run(['xdotool', 'keyup', 'Alt_L'], check=False)
    assert player.returncode == 0, 'paplay failed during ' + description

paste_activity = dict(counts=None, t=t0)
def quiet(seconds):
    """No paste requested, in flight or landing: paste counts and fields unchanged for `seconds`."""
    c = counts()
    now = time.monotonic()
    observed = (c['dictation_desktop_paste_requested'], c['dictation_desktop_paste_dispatched'], c['dictation_desktop_paste_deferred'])
    if observed != paste_activity['counts']:
        paste_activity.update(counts=observed, t=now)
    latest = max([paste_activity['t']] + [m['t'] for m in mutations])
    return observed[0] <= observed[1] + observed[2] and now - latest >= seconds

focus_log = []
def note_focus(moment):
    # Diagnostics only: without a window manager, GTK activity flags may lag X focus.
    focused = subprocess.run(['xdotool', 'getwindowfocus'], capture_output=True, text=True).stdout.strip()
    focus_log.append(dict(t=round(time.monotonic() - t0, 3), moment=moment, xFocus=focused, harnessWindow=window_id,
                          harnessActive=window.is_active(), fieldAFocused=field.has_focus(), fieldBFocused=other.has_focus()))

def app_windows(*flags):
    found = []
    for xid in subprocess.run(['xdotool', 'search', *flags, '--pid', str(app.pid)], capture_output=True, text=True).stdout.split():
        shell = subprocess.run(['xdotool', 'getwindowgeometry', '--shell', xid], capture_output=True, text=True).stdout
        values = dict(line.split('=', 1) for line in shell.splitlines() if '=' in line)
        if {'X', 'Y', 'WIDTH', 'HEIGHT'} <= values.keys():
            found.append(dict(window=xid, x=int(values['X']), y=int(values['Y']), width=int(values['WIDTH']), height=int(values['HEIGHT'])))
    return found

def give_hidden_window_keyboard():
    """What a window manager does when the window in front closes and VOCO's hidden one, still mapped, is next."""
    hidden = max(app_windows('--onlyvisible'), key=lambda w: w['width'] * w['height'])['window']
    subprocess.run(['xdotool', 'windowfocus', hidden], check=True)
    return hidden

def has_keyboard(xid):
    return subprocess.run(['xdotool', 'getwindowfocus'], capture_output=True, text=True).stdout.strip() == xid

class XSizeHints(ctypes.Structure):
    _fields_ = [('flags', ctypes.c_long)] + [(name, ctypes.c_int) for name in (
        'x', 'y', 'width', 'height', 'min_width', 'min_height', 'max_width', 'max_height', 'width_inc', 'height_inc',
        'min_aspect_x', 'min_aspect_y', 'max_aspect_x', 'max_aspect_y', 'base_width', 'base_height', 'win_gravity')]

class XConfigureEvent(ctypes.Structure):
    _fields_ = [('type', ctypes.c_int), ('serial', ctypes.c_ulong), ('send_event', ctypes.c_int), ('display', ctypes.c_void_p),
                ('event', ctypes.c_ulong), ('window', ctypes.c_ulong), ('x', ctypes.c_int), ('y', ctypes.c_int),
                ('width', ctypes.c_int), ('height', ctypes.c_int), ('border_width', ctypes.c_int), ('above', ctypes.c_ulong),
                ('override_redirect', ctypes.c_int)]

class XConfigureRequestEvent(ctypes.Structure):
    _fields_ = XConfigureEvent._fields_[:-1] + [('detail', ctypes.c_int), ('value_mask', ctypes.c_ulong)]

class XMapEvent(ctypes.Structure):
    # UnmapNotify's fields start the same.
    _fields_ = [('type', ctypes.c_int), ('serial', ctypes.c_ulong), ('send_event', ctypes.c_int), ('display', ctypes.c_void_p),
                ('event', ctypes.c_ulong), ('window', ctypes.c_ulong)]

class XClientMessageEvent(ctypes.Structure):
    _fields_ = [('type', ctypes.c_int), ('serial', ctypes.c_ulong), ('send_event', ctypes.c_int), ('display', ctypes.c_void_p),
                ('window', ctypes.c_ulong), ('message_type', ctypes.c_ulong), ('format', ctypes.c_int), ('data', ctypes.c_long * 5)]

class XEvent(ctypes.Union):
    _fields_ = [('type', ctypes.c_int), ('configure', XConfigureEvent), ('request', XConfigureRequestEvent), ('map', XMapEvent), ('message', XClientMessageEvent),
                ('pad', ctypes.c_long * 24)]

def with_x_display(call):
    """Run one Xlib call on a connection of the harness's own, never GTK's."""
    xlib = ctypes.CDLL('libX11.so.6')
    xlib.XOpenDisplay.restype = ctypes.c_void_p
    xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    xlib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    xlib.XGetWMNormalHints.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XSizeHints), ctypes.POINTER(ctypes.c_long)]
    xlib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.POINTER(XEvent)]
    display = xlib.XOpenDisplay(None)
    assert display, 'The harness could not open the X display'
    try:
        return call(xlib, display)
    finally:
        xlib.XCloseDisplay(display)

def only_size(xid):
    """The one size a window tells the X server it accepts: its minimum and maximum, when they are the same."""
    hints, supplied = XSizeHints(), ctypes.c_long()
    assert with_x_display(lambda xlib, display: xlib.XGetWMNormalHints(display, int(xid), ctypes.byref(hints), ctypes.byref(supplied))), \
        'VOCO\'s window has no size hints'
    minimum, maximum = (hints.min_width, hints.min_height), (hints.max_width, hints.max_height)
    # PMinSize and PMaxSize.
    return minimum if hints.flags & 16 and hints.flags & 32 and minimum == maximum else None

def size_as_first_mapped(start, timeout=20):
    """Stand in for a window manager while `start` starts VOCO: the one size its window names as it asks to be mapped."""
    def run(xlib, display):
        xlib.XDefaultRootWindow.restype, xlib.XDefaultRootWindow.argtypes = ctypes.c_ulong, [ctypes.c_void_p]
        xlib.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
        xlib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        xlib.XCheckMaskEvent.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.POINTER(XEvent)]
        xlib.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        xlib.XMoveWindow.argtypes = xlib.XResizeWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int]
        # SubstructureRedirectMask: what maps, moves or resizes a window on the root is asked here first.
        root_window, redirect, event = xlib.XDefaultRootWindow(display), 1 << 20, XEvent()
        xlib.XSelectInput(display, root_window, redirect)
        xlib.XSync(display, 0)
        start()
        size, mapped, end = None, False, time.monotonic() + timeout
        while time.monotonic() < end:
            if not xlib.XCheckMaskEvent(display, redirect, ctypes.byref(event)):
                if mapped:
                    break
                pump(.01)
            elif event.type == 20:
                # MapRequest's fields are MapNotify's.
                asking = event.map.window
                if str(asking) in {w['window'] for w in app_windows()}:
                    # Enough seen: the server does by itself what is asked from here on.
                    size, mapped = only_size(asking), True
                    xlib.XSelectInput(display, root_window, 0)
                xlib.XMapWindow(display, asking)
                xlib.XSync(display, 0)
            elif event.type == 23:
                # Only what was asked for: the rest is what the window had then.
                asked = event.request
                if asked.value_mask & 3:
                    xlib.XMoveWindow(display, asked.window, asked.x, asked.y)
                if asked.value_mask & 12:
                    xlib.XResizeWindow(display, asked.window, asked.width, asked.height)
        return size
    return with_x_display(run)

def report_size(target, width, height):
    """Tell a window it has this size where it is, as a window manager's ConfigureNotify does."""
    event = XEvent()
    configure = event.configure
    configure.type, configure.send_event = 22, 1
    configure.event = configure.window = int(target['window'])
    configure.x, configure.y, configure.width, configure.height = target['x'], target['y'], width, height
    # StructureNotifyMask: the window itself is told.
    with_x_display(lambda xlib, display: xlib.XSendEvent(display, int(target['window']), 0, 1 << 17, ctypes.byref(event)))

def least_size(xid):
    """The smallest size a window tells the X server it accepts, and whether that is its only size."""
    hints, supplied = XSizeHints(), ctypes.c_long()
    assert with_x_display(lambda xlib, display: xlib.XGetWMNormalHints(display, int(xid), ctypes.byref(hints), ctypes.byref(supplied))), \
        'VOCO\'s window has no size hints'
    # PMinSize.
    assert hints.flags & 16, 'VOCO\'s window names no smallest size'
    return (hints.min_width, hints.min_height), only_size(xid) is not None

def size_on_screen(xid):
    """The size of the one part of a window its bounding shape leaves on the screen, or None without a shape."""
    def run(xlib, display):
        shaped = [ctypes.c_int() for _ in range(3)] + [ctypes.c_uint() for _ in range(2)]
        clipped = [ctypes.c_int() for _ in range(3)] + [ctypes.c_uint() for _ in range(2)]
        query = ctypes.CDLL('libXext.so.6').XShapeQueryExtents
        query.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.POINTER(type(value)) for value in shaped + clipped]
        assert query(display, int(xid), *(ctypes.byref(value) for value in shaped + clipped)), 'VOCO\'s window is gone'
        return (shaped[3].value, shaped[4].value) if shaped[0].value else None
    return with_x_display(run)

def answer_with_old_size(xid, old, wanted, timeout=8):
    """Wait until a window has the wanted size, then tell it once that it has the old size, as a window
    manager's answer to a move does when the move reached it before the resize. The server is grabbed from the
    check to the answer, so the window has the wanted size when the answer is sent. Returns whether the window
    then told the X server that it accepts nothing smaller, which VOCO does for a second while Settings' resize
    settles (window_size.rs), or None when the window never had that size."""
    def run(xlib, display):
        xlib.XGrabServer.argtypes = xlib.XUngrabServer.argtypes = xlib.XFlush.argtypes = [ctypes.c_void_p]
        xlib.XGetGeometry.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)] + \
            [ctypes.POINTER(ctypes.c_int)] * 2 + [ctypes.POINTER(ctypes.c_uint)] * 4
        parent, x, y = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_int()
        width, height, border, depth = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
        hints, supplied = XSizeHints(), ctypes.c_long()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            xlib.XGrabServer(display)
            try:
                assert xlib.XGetGeometry(display, int(xid), ctypes.byref(parent), ctypes.byref(x), ctypes.byref(y), ctypes.byref(width),
                                         ctypes.byref(height), ctypes.byref(border), ctypes.byref(depth)), 'VOCO\'s window is gone'
                has_hints = xlib.XGetWMNormalHints(display, int(xid), ctypes.byref(hints), ctypes.byref(supplied))
                if (width.value, height.value) == wanted:
                    event = XEvent()
                    configure = event.configure
                    configure.type, configure.send_event = 22, 1
                    configure.event = configure.window = int(xid)
                    configure.x, configure.y, configure.width, configure.height = x.value, y.value, *old
                    # StructureNotifyMask: the window itself is told.
                    xlib.XSendEvent(display, int(xid), 0, 1 << 17, ctypes.byref(event))
                    # PMinSize.
                    return bool(has_hints and hints.flags & 16 and (hints.min_width, hints.min_height) == wanted)
            finally:
                xlib.XUngrabServer(display)
                xlib.XFlush(display)
            time.sleep(.002)
        return None
    return with_x_display(run)

def states_asked_once_mapped_again(xid, act):
    """What a window asks a window manager for after it was unmapped and mapped again while `act` ran: the names in
    its _NET_WM_STATE requests to add. What it wrote on itself before the map doesn't count, since a window manager
    may clear that when it handles the unmap. None when the window wasn't unmapped and mapped again."""
    def run(xlib, display):
        xlib.XDefaultRootWindow.restype, xlib.XDefaultRootWindow.argtypes = ctypes.c_ulong, [ctypes.c_void_p]
        xlib.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
        xlib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        xlib.XPending.argtypes = [ctypes.c_void_p]
        xlib.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(XEvent)]
        xlib.XInternAtom.restype, xlib.XInternAtom.argtypes = ctypes.c_ulong, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        atoms = {xlib.XInternAtom(display, b'_NET_WM_STATE_' + name.encode(), 0): name for name in ('SKIP_TASKBAR', 'SKIP_PAGER')}
        state = xlib.XInternAtom(display, b'_NET_WM_STATE', 0)
        # SubstructureNotifyMask on the root: maps, unmaps and what windows ask of a window manager.
        xlib.XSelectInput(display, xlib.XDefaultRootWindow(display), 1 << 19)
        xlib.XSync(display, 0)
        act()
        pump(.5)
        xlib.XSync(display, 0)
        event, unmapped, asked = XEvent(), False, None
        while xlib.XPending(display):
            xlib.XNextEvent(display, ctypes.byref(event))
            if event.type == 18 and event.map.window == int(xid):
                unmapped, asked = True, None
            elif event.type == 19 and event.map.window == int(xid) and unmapped:
                asked = set()
            elif event.type == 33 and event.message.window == int(xid) and event.message.message_type == state \
                    and event.message.data[0] == 1 and asked is not None:
                asked |= {atoms[atom] for atom in event.message.data[1:3] if atom in atoms}
        return asked
    return with_x_display(run)

def maximized(xid):
    """Say on a window that it is maximized, as a window manager that maximized it does."""
    def run(xlib, display):
        xlib.XInternAtom.restype, xlib.XInternAtom.argtypes = ctypes.c_ulong, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        xlib.XChangeProperty.argtypes = [ctypes.c_void_p] + [ctypes.c_ulong] * 3 + [ctypes.c_int] * 2 + [ctypes.c_void_p, ctypes.c_int]
        xlib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        atom = lambda name: xlib.XInternAtom(display, name, 0)
        states = (ctypes.c_ulong * 2)(atom(b'_NET_WM_STATE_MAXIMIZED_VERT'), atom(b'_NET_WM_STATE_MAXIMIZED_HORZ'))
        # XA_ATOM, 32 bits, PropModeReplace.
        xlib.XChangeProperty(display, int(xid), atom(b'_NET_WM_STATE'), 4, 32, 0, states, 2)
        xlib.XSync(display, 0)
    with_x_display(run)

def ask_to_close(xid):
    """Ask a window to close, as a window manager does for its close button and Alt+F4."""
    def run(xlib, display):
        xlib.XInternAtom.restype, xlib.XInternAtom.argtypes = ctypes.c_ulong, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        event = XEvent()
        event.message.type, event.message.window, event.message.format = 33, int(xid), 32
        event.message.message_type = xlib.XInternAtom(display, b'WM_PROTOCOLS', 0)
        event.message.data[0] = xlib.XInternAtom(display, b'WM_DELETE_WINDOW', 0)
        xlib.XSendEvent(display, int(xid), 0, 0, ctypes.byref(event))
    with_x_display(run)

def is_maximized(xid):
    return '_NET_WM_STATE_MAXIMIZED' in subprocess.run(['xprop', '-id', str(xid), '_NET_WM_STATE'], capture_output=True, text=True).stdout

def keyboard_follows_the_pointer():
    """The X server gives the keyboard to the window under the pointer, as a window manager can."""
    def run(xlib, display):
        xlib.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        # PointerRoot, for now and for when a window with the keyboard goes.
        xlib.XSetInputFocus(display, 1, 1, 0)
        xlib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        xlib.XSync(display, 0)
    with_x_display(run)

def popover_shown():
    # An X11 session keeps the hidden window mapped off-screen, where X11 shows it at
    # least 200 px square; the popover is larger, and inside a workarea.
    return any(w['width'] * w['height'] >= 40000 and inside(w) for w in app_windows('--onlyvisible'))

def user_time(xid):
    """The time a window gives the window manager for the keyboard it asks for: 0 asks for none, None says nothing."""
    def run(xlib, display):
        xlib.XInternAtom.restype, xlib.XInternAtom.argtypes = ctypes.c_ulong, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        xlib.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int,
                                            ctypes.c_ulong] + [ctypes.c_void_p] * 5
        kind, width, items, left = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong()
        value = ctypes.POINTER(ctypes.c_ulong)()
        # As an XA_CARDINAL (6).
        xlib.XGetWindowProperty(display, int(xid), xlib.XInternAtom(display, b'_NET_WM_USER_TIME', 0), 0, 1, 0, 6, ctypes.byref(kind),
                                ctypes.byref(width), ctypes.byref(items), ctypes.byref(left), ctypes.byref(value))
        return int(value[0]) if items.value else None
    return with_x_display(run)

class XRecordInterceptData(ctypes.Structure):
    _fields_ = [('id_base', ctypes.c_ulong), ('server_time', ctypes.c_ulong), ('client_seq', ctypes.c_ulong), ('category', ctypes.c_int),
                ('client_swapped', ctypes.c_int), ('data', ctypes.POINTER(ctypes.c_uint32)), ('data_len', ctypes.c_ulong)]

def record_first_maps():
    """Give a function that says of each window mapped since whether it had refused a frame (_MOTIF_WM_HINTS) when it was
    first mapped. The X server hands over the requests of programs started after this in the order it took them: read
    from the window, a frame refused just after the map looks the same as one refused before it."""
    xlib, xtst = ctypes.CDLL('libX11.so.6'), ctypes.CDLL('libXtst.so.6')
    xlib.XOpenDisplay.restype = ctypes.c_void_p
    xtst.XRecordAllocRange.restype = ctypes.POINTER(ctypes.c_ubyte)
    xtst.XRecordCreateContext.restype = ctypes.c_ulong
    display = ctypes.c_void_p(xlib.XOpenDisplay(None))
    assert display, 'The harness could not open the X display'
    motif, refused, first = xlib.XInternAtom(display, b'_MOTIF_WM_HINTS', 0), {}, {}
    started = threading.Event()
    def request(_closure, intercepted):
        if intercepted[0].category == 4:  # XRecordStartOfData
            started.set()
        elif intercepted[0].category == 1:  # XRecordFromClient
            words = intercepted[0].data
            if words[0] & 0xff == 18 and words[2] == motif:  # ChangeProperty: the value is flags, functions and decorations
                refused[words[1]] = bool(words[6] & 2) and words[8] == 0
            elif words[0] & 0xff == 8:  # MapWindow
                first.setdefault(words[1], refused.get(words[1], False))
        xtst.XRecordFreeData(intercepted)
    handler = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.POINTER(XRecordInterceptData))(request)
    # Core requests 8 to 18, MapWindow to ChangeProperty, of every client yet to come.
    requests, clients = xtst.XRecordAllocRange(), ctypes.c_ulong(2)
    requests[0], requests[1] = 8, 18
    context = xtst.XRecordCreateContext(display, 0, ctypes.byref(clients), 1, ctypes.byref(requests), 1)
    xtst.XRecordEnableContextAsync(display, ctypes.c_ulong(context), handler, None)
    def first_maps(_handler=handler):  # Kept: ctypes frees a callback nobody holds.
        xtst.XRecordProcessReplies(display)
        return first
    for _ in range(200):
        first_maps()
        if started.wait(.01):
            return first_maps
    raise AssertionError('The X server records no requests')

window_history = []
def note_windows():
    """Record each change of VOCO's visible windows, for a launch case's evidence."""
    shown = app_windows('--onlyvisible')
    windows = sorted((w['x'], w['y'], w['width'], w['height']) for w in shown)
    if not window_history or window_history[-1]['windows'] != windows:
        window_history.append(dict(t=round(time.monotonic() - t0, 3), windows=windows, userTimes=[user_time(w['window']) for w in shown]))
    return False

def check_ready_popover(description):
    """The Ready popover inside its workarea, every control usable, no failure or recovery UI."""
    global popup, popover
    wait_for(popover_shown, description, timeout=10)
    pump(1)
    popup = max(app_windows('--onlyvisible'), key=lambda w: w['width'] * w['height'])
    assert inside(popup), 'The popover extends outside its workarea'
    probe = subprocess.Popen(['/usr/bin/python3', str(Path(__file__).with_name('test-native-recovery-controls.py'))], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    wait_for(lambda: probe.poll() is not None, 'the popover accessibility probe', timeout=30)
    output, errors = probe.communicate()
    assert probe.returncode == 0, errors.strip() or 'The popover accessibility probe failed'
    popover = json.loads(output)
    assert popover['ready'], 'The popover is not Ready after ' + description
    assert not popover['forbidden'], 'The popover presents failure, recovery or Copy UI after %s: %s' % (description, ', '.join(popover['forbidden']))
    for name, anchor in popover['anchors'].items():
        assert anchor['enabled'] and anchor['showing'] and inside(anchor), 'Popover control %s is disabled, hidden or outside its workarea' % name
    screenshot('popover.png')

def inside(bounds):
    return any(bounds['x'] >= m['workarea'][0] and bounds['y'] >= m['workarea'][1]
               and bounds['x'] + bounds['width'] <= m['workarea'][0] + m['workarea'][2]
               and bounds['y'] + bounds['height'] <= m['workarea'][1] + m['workarea'][3] for m in monitors)

def call(name, path, interface, method, values=None):
    return tray_bus.call_sync(name, path, interface, method, values, None, Gio.DBusCallFlags.NONE, 2000, None).unpack()

def tray_menus():
    """Label -> item of the app's exported dbusmenu; an absent 'enabled' property means enabled."""
    items = {}
    for name, item_path in tray_items:
        try:
            menu = call(name, item_path, 'org.freedesktop.DBus.Properties', 'Get', GLib.Variant('(ss)', ('org.kde.StatusNotifierItem', 'Menu')))[0]
            pending = [call(name, menu, 'com.canonical.dbusmenu', 'GetLayout', GLib.Variant('(iias)', (0, -1, ['label', 'enabled'])))[1]]
        except GLib.Error as error:
            if str(error) not in diagnostic_errors:
                diagnostic_errors.append(str(error))
            continue
        while pending:
            node_id, props, children = pending.pop()
            if props.get('label'):
                items.setdefault(props['label'], dict(name=name, menu=menu, id=node_id, enabled=props.get('enabled', True)))
            pending.extend(children)
    return items

def tray_click(label):
    item = tray_menus()[label]
    call(item['name'], item['menu'], 'com.canonical.dbusmenu', 'Event', GLib.Variant('(isvu)', (item['id'], 'clicked', GLib.Variant('s', ''), 0)))

def speech_workers():
    found = []
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if any(arg.endswith(b'/stream_worker.py') for arg in (proc / 'cmdline').read_bytes().split(b'\0')):
                found.append(int(proc.name))
        except OSError:
            pass # gone
    return found

def seccomp_state(proc):
    fields = dict(line.split(':', 1) for line in (proc / 'status').read_text().splitlines() if ':' in line)
    return dict(noNewPrivs=fields['NoNewPrivs'].strip(), seccompFilters=int(fields['Seccomp_filters']))


# The variables the worker reads (worker_sandbox.rs), and the only ones it may get.
WORKER_ENVIRONMENT = {'HOME', 'XDG_STATE_HOME', 'LANG', 'LC_ALL', 'LC_CTYPE', 'NEMO_SPEECH_CPU_THREADS',
                      'VOCO_NEMOTRON_CONTEXT', 'VOCO_NEMOTRON_MODEL', 'VOCO_NEMO_BACKEND', 'VOCO_PERFORMANCE_LOG',
                      'VOCO_SILENCE_GATE'}


def environment_names(proc):
    return sorted(entry.split(b'=', 1)[0].decode() for entry in (proc / 'environ').read_bytes().split(b'\0') if entry)


def worker_confinement():
    # The warm speech worker as the kernel reports it: its interpreter flags,
    # one seccomp filter more than the app that started it, and the variables
    # it started with.
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            argv = (proc / 'cmdline').read_bytes().split(b'\0')
            if any(arg.endswith(b'/stream_worker.py') for arg in argv):
                return dict(pid=int(proc.name), flags=[arg.decode() for arg in argv[1:4]], worker=seccomp_state(proc),
                            app=seccomp_state(Path('/proc', str(app.pid))), environment=environment_names(proc))
        except OSError:
            continue
    return None


def core_limit(pid):
    return re.search(r'^Max core file size\s+(\S+)', Path('/proc', str(pid), 'limits').read_text(), re.M)[1]


def screenshot(name):
    Gdk.pixbuf_get_from_window(Gdk.get_default_root_window(), 0, 0, 1280, 900).savev(str(root / 'evidence' / name), 'png', [], [])

IBus.init()
bus = IBus.Bus()
assert bus.is_connected() and bus.preload_engines(['voco'])
pump(.3)
assert case == 'layout-change' or bus.set_global_engine('voco')
window = Gtk.Window(title='VOCO private full application acceptance')
window.set_default_size(1100, 220)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
window.add(box)
field = Gtk.Entry()
field.set_placeholder_text('A: focused for the first utterance' if case == 'focus-switch' else 'A: focused for the dictation')
field.set_input_hints(Gtk.InputHints.SPELLCHECK)
other = Gtk.Entry()
other.set_placeholder_text('B: focused for the second utterance' if case == 'focus-switch' else 'B: must remain empty')
other.set_input_hints(Gtk.InputHints.WORD_COMPLETION)
box.pack_start(field, False, False, 0)
box.pack_start(other, False, False, 0)
if case == 'slow-reader':
    # Shift+Insert asks the entry to paste. Hold each request back, then let it
    # through: the entry reads the clipboard only then.
    late = dict(through=False)
    def paste_late(entry):
        if late['through']:
            return
        entry.stop_emission_by_name('paste-clipboard')
        def paste():
            late['through'] = True
            entry.emit('paste-clipboard')
            late['through'] = False
            return False
        GLib.timeout_add(250, paste)
    field.connect('paste-clipboard', paste_late)
mutations, preedits = [], []
for entry, label in [(field, 'A'), (other, 'B')]:
    entry.connect('changed', lambda widget, label=label: mutations.append(dict(t=time.monotonic(), field=label, text=widget.get_text())))
    entry.connect('preedit-changed', lambda widget, preedit, label=label: preedits.append(dict(t=time.monotonic(), field=label, text=preedit)))
window.show_all()
display = Gdk.Display.get_default()
monitors = []
for index in range(display.get_n_monitors()):
    monitor = display.get_monitor(index)
    rect, work = monitor.get_geometry(), monitor.get_workarea()
    monitors.append(dict(x=rect.x, y=rect.y, width=rect.width, height=rect.height, workarea=[work.x, work.y, work.width, work.height], primary=monitor.is_primary()))
# Supply the standard tray-host discovery service absent from bare Xvfb.
# The app still exports its real menu; no app command or capture API is mocked.
tray_items = []
tray_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
tray_xml = """<node><interface name="org.kde.StatusNotifierWatcher"><method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method><method name="RegisterStatusNotifierHost"><arg type="s" direction="in"/></method><property name="RegisteredStatusNotifierItems" type="as" access="read"/><property name="IsStatusNotifierHostRegistered" type="b" access="read"/><property name="ProtocolVersion" type="i" access="read"/></interface></node>"""
def tray_method(connection, sender, path, interface, method, values, invocation):
    if method == 'RegisterStatusNotifierItem':
        service = values.unpack()[0]
        tray_items.append((sender, service) if service.startswith('/') else (service, '/StatusNotifierItem'))
    invocation.return_value(None)
def tray_property(connection, sender, path, interface, name):
    if name == 'RegisteredStatusNotifierItems':
        return GLib.Variant('as', [name + path for name, path in tray_items])
    if name == 'IsStatusNotifierHostRegistered':
        return GLib.Variant('b', True)
    return GLib.Variant('i', 0)
tray_bus.register_object('/StatusNotifierWatcher', Gio.DBusNodeInfo.new_for_xml(tray_xml).interfaces[0], tray_method, tray_property, None)
Gio.bus_own_name_on_connection(tray_bus, 'org.kde.StatusNotifierWatcher', Gio.BusNameOwnerFlags.NONE, None, None)
pump(.1)
log = (root / 'evidence/full-app.log').open('w')
app_env = {**os.environ, 'RUST_LOG': 'info', 'VOCO_HOTKEY_TRACE': '1'}
if case == 'default-microphone':
    # Only the sound server says which microphone is the default.
    del app_env['PULSE_SOURCE']
system_bus = logind = realtimekit = modifier_grab = screensaver = locker = None
if case == 'super-key':
    modifier_grab = subprocess.Popen(['/usr/bin/python3', str(repo / 'scripts/fixtures/x11-modifier-grab.py'), str(root / 'modifier-grab.ready')],
                                     stdout=log, stderr=subprocess.STDOUT)
    for _ in range(250):
        if (root / 'modifier-grab.ready').exists():
            break
        time.sleep(.02)
    assert (root / 'modifier-grab.ready').exists(), 'The stand-in for a window manager that keeps Super did not start'
if case in ('lock', 'lockers'):
    # A private system bus whose only service is a fake logind; the sandbox has no real one.
    socket_path = root / 'runtime/system_bus_socket'
    (root / 'system-bus.conf').write_text(
        '<busconfig><type>session</type><listen>unix:path=%s</listen><auth>EXTERNAL</auth><apparmor mode="disabled"/>'
        '<policy context="default"><allow user="*"/><allow own="*"/><allow send_destination="*" eavesdrop="true"/>'
        '<allow eavesdrop="true"/></policy></busconfig>\n' % socket_path)
    system_bus = subprocess.Popen(['dbus-daemon', '--nofork', '--config-file=%s' % (root / 'system-bus.conf')],
                                  stdout=log, stderr=subprocess.STDOUT)
    for _ in range(100):
        if socket_path.exists():
            break
        time.sleep(.02)
    assert socket_path.exists(), 'The private system bus did not start'
    app_env['DBUS_SYSTEM_BUS_ADDRESS'] = 'unix:path=%s' % socket_path
    if case == 'lock':
        realtimekit = subprocess.Popen(['/usr/bin/python3', str(repo / 'scripts/fixtures/fake-realtimekit.py'), app_env['DBUS_SYSTEM_BUS_ADDRESS'],
                                        str(root / 'realtimekit.ready'), str(root / 'evidence/priority-requests.jsonl')], stdout=log, stderr=subprocess.STDOUT)
        for _ in range(250):
            if (root / 'realtimekit.ready').exists():
                break
            time.sleep(.02)
        assert (root / 'realtimekit.ready').exists(), 'The fake RealtimeKit did not start'
    # lock: locked before VOCO starts, with no change signal, so only its first read can see it.
    logind = subprocess.Popen(['/usr/bin/python3', str(repo / 'scripts/fixtures/fake-logind.py'), app_env['DBUS_SYSTEM_BUS_ADDRESS'],
                               str(root / 'logind.ready')] + (['--locked'] if case == 'lock' else []), stdout=log, stderr=subprocess.STDOUT)
    for _ in range(250):
        if (root / 'logind.ready').exists():
            break
        time.sleep(.02)
    assert (root / 'logind.ready').exists(), 'The fake logind did not start'
app_hash = hashlib.sha256((root / 'voco').read_bytes()).hexdigest()
command = [str(root / 'voco')]
if case in LAUNCH:
    # As GIO launches a desktop entry: it names the entry and the process it started.
    # The shell's own PID becomes VOCO's through exec, so the two match.
    app_env['GIO_LAUNCHED_DESKTOP_FILE'] = '/usr/share/applications/VOCO.desktop'
    command = ['/bin/sh', '-c', 'export GIO_LAUNCHED_DESKTOP_FILE_PID=$$; exec "$0"', str(root / 'voco')]
    if case == 'autostart':
        # A login autostart's mark, which GTK removes from the environment once it starts.
        app_env['DESKTOP_AUTOSTART_ID'] = 'voco-private-autostart'
else:
    # Most computers draw VOCO's window through OpenGL. On a machine without a graphics card, as a
    # CI runner is, VOCO turns it off (graphics.rs), so the dictation cases keep it on.
    app_env['WEBKIT_DISABLE_COMPOSITING_MODE'] = '0'
first_maps = record_first_maps() if case == 'autostart' else None
def start_app():
    global app
    app = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=app_env)
first_size = size_as_first_mapped(start_app) if case == 'autostart' else start_app()
passed, failure, window_id, before_switch = False, None, None, None
selections, tray_state, popup, popover, diagnostic_errors, confinement = {}, None, None, None, [], None
recognition_failure = None
settings_window = None
stop_gesture = None
try:
    assert shutil.which('xclip') and shutil.which('xdotool'), 'X11 paste needs xclip, and this harness presses keys with xdotool'
    wait_for(lambda: (root / 'runtime/voco.sock').exists(), 'application control socket')
    # The launch cases record VOCO's windows from the start: a launcher start presents early.
    wait_for(lambda: (note_windows() if case in LAUNCH else False) or app_ready(), 'frontend and model readiness', timeout=30)
    if case in LAUNCH:
        # The launch cases leave it to VOCO, and WebKit's process has what VOCO set before GTK started.
        if not list(Path('/sys/class/drm').glob('renderD*')):
            assert 'WEBKIT_DISABLE_COMPOSITING_MODE' in environment_names(Path('/proc', str(web_processes()[0]))), \
                'VOCO kept WebKit\'s OpenGL on a machine without a graphics card'
        requested = [x.get('backend_used') for x in traces() if x.get('event') == 'launcher_activation_requested']
        if case == 'launcher':
            assert requested == ['launch'], 'The launcher start was not taken as a launcher click: %r' % requested
            wait_for(lambda: counts()['launcher_activation_presented'] > 0, 'the launcher start to present VOCO')
            wait_for(lambda: note_windows() or popover_shown(), 'the launcher start to show the popover', timeout=20)
            check_ready_popover('a launcher start')
            # The renderer traces the popover it showed, and what closes one that closes as it opens (#204).
            assert counts()['interactive_surface_shown'], 'The launcher start showed the popover without tracing it'
            # The person clicks in the popover, turns to another window and clicks the launcher again.
            # That click is the only time GTK has for VOCO, and a present that sends it gets no
            # keyboard: the X server ignores a focus request older than the last focus change,
            # whether xfwm4 passes the time on or, as here, no window manager stands between.
            subprocess.run(['xdotool', 'mousemove', str(popup['x'] + 40), str(popup['y'] + 40), 'click', '1'], check=True)
            pump(.5)
            def voco_has_keyboard():
                focused = subprocess.run(['xdotool', 'getwindowfocus'], capture_output=True, text=True).stdout.strip()
                return focused in {w['window'] for w in app_windows()}
            # Escape hides the popover while it has the keyboard. On X11 the hidden window stays
            # mapped, and it kept the keyboard: what the person typed next went nowhere until they
            # clicked in another window (window_focus.rs).
            wait_for(voco_has_keyboard, 'the popover a launcher start opened to have the keyboard', timeout=5)
            hidden_window = popup['window']
            assert size_on_screen(hidden_window) is None, 'Part of the popover is cut off: %r' % (size_on_screen(hidden_window),)
            def leave_popover():
                subprocess.run(['xdotool', 'key', 'Escape'], check=True)
                wait_for(lambda: not popover_shown(), 'Escape to hide the popover', timeout=10)
                wait_for(lambda: not voco_has_keyboard(), 'the hidden window to give the keyboard back', timeout=5)
                # A window manager keeps the hidden window larger than VOCO asks, over a corner of the screen.
                # Without a compositor it was a black box there, and in the frame xfwm4, Openbox and i3 put it
                # in once it is mapped again it took that corner's clicks (pointer_region.rs).
                assert size_on_screen(hidden_window) == (1, 1), 'The hidden window is still on the screen: %r' % (size_on_screen(hidden_window),)
            # GNOME announced and listed the hidden window: Mutter clears a window's state as it is unmapped.
            asked = states_asked_once_mapped_again(hidden_window, leave_popover)
            assert asked == {'SKIP_TASKBAR', 'SKIP_PAGER'}, \
                'Mapped again, the hidden window did not ask to be left out of the taskbar and the pager: %r' % (asked,)
            # Where the keyboard follows the pointer, the popover gets it as it reaches its place under the
            # pointer, before VOCO presents it. Taken for the hidden window still, it was unmapped and mapped
            # again while it opened, and each time it lost the keyboard.
            def open_popover_under_the_pointer():
                before = counts()['interactive_surface_shown']
                keyboard_follows_the_pointer()
                subprocess.run([str(root / 'voco')], stdout=log, stderr=subprocess.STDOUT, env=app_env, timeout=20, check=True)
                wait_for(lambda: popover_shown() and counts()['interactive_surface_shown'] > before, 'a launcher click to show the popover under the pointer', timeout=10)
            assert states_asked_once_mapped_again(hidden_window, open_popover_under_the_pointer) is None, \
                'VOCO unmapped the popover while it opened'
            assert popover_shown(), 'The popover under the pointer did not stay open'
            leave_popover()
            # A window manager gives it the keyboard again when the window in front closes. VOCO gave it back
            # only once for each time it hid, and kept it then.
            def give_hidden_window_the_keyboard():
                subprocess.run(['xdotool', 'windowfocus', hidden_window], check=True)
            for arrival in ('second', 'third'):
                give_hidden_window_the_keyboard()
                wait_for(lambda: not voco_has_keyboard(), 'the hidden window to give the keyboard back the %s time' % arrival, timeout=5)
            # A window manager that focuses every window it maps would go on for ever: VOCO leaves it alone.
            def insist():
                for _ in range(20):
                    give_hidden_window_the_keyboard()
                    pump(.2)
                    if voco_has_keyboard():
                        return
                raise AssertionError('VOCO went on giving the keyboard back to a window manager that insists')
            insist()
            # Nine windows closed one right after another look the same, and nothing more arrives after
            # them: VOCO looks once more, and only once.
            wait_for(lambda: not voco_has_keyboard(), 'the hidden window to give the keyboard back a little later', timeout=6)
            insist()
            pump(3.5)
            assert voco_has_keyboard(), 'VOCO looked for the keyboard again and again under a window manager that insists'
            harness_window = subprocess.check_output(['xdotool', 'search', '--name', '^VOCO private full application acceptance$'], text=True).split()[0]
            subprocess.run(['xdotool', 'windowfocus', '--sync', harness_window], check=True)
            wait_for(lambda: not popover_shown(), 'the popover to close when another window took the keyboard', timeout=10)
            second_click = subprocess.run([str(root / 'voco')], stdout=log, stderr=subprocess.STDOUT, env=app_env, timeout=20)
            assert second_click.returncode == 0, 'A second launcher click failed'
            wait_for(popover_shown, 'a second launcher click to show the popover', timeout=10)
            wait_for(voco_has_keyboard, 'the popover a second launcher click opened to get the keyboard', timeout=5)
            # VOCO moves the popover right after it resizes it, and a window manager answers the move
            # with the size the window still has. GTK takes that for the answer to its resize, and a
            # window that isn't resizable then told the window manager to keep that size: the popover
            # appeared squeezed into the hidden window's 200 px square (window_size.rs). No window
            # manager runs here, so the harness sends that answer itself.
            popover_size = (popup['width'], popup['height'])
            def second_popover():
                # The move can show before the resize: wait for the size the first popover had.
                visible = app_windows('--onlyvisible')
                largest = max(visible, key=lambda w: w['width'] * w['height']) if visible else None
                settled = largest and (largest['width'], largest['height']) == popover_size and only_size(largest['window']) == popover_size
                return largest if settled else None
            wait_for(second_popover, 'the second popover to have the first one\'s size and to tell the X server so', timeout=5)
            shown = second_popover()
            report_size(shown, 200, 200)
            pump(.5)
            kept = only_size(shown['window'])
            # The window has the popover's size, so VOCO is told so again before the case ends.
            report_size(shown, *popover_size)
            pump(.3)
            assert kept == popover_size, 'An answer that carried the hidden window\'s size became the size the popover asks for: %r' % (kept,)
            # Settings, opened while the popover shows. VOCO resizes the window and then moves it, and a window
            # manager's answer to that move can carry the popover's size. GTK took it for the window's size and,
            # Settings' minimum being larger, asked for that minimum after its request for Settings' own size:
            # Settings opened large and shrank (window_size.rs). It was also placed from the size the window
            # still had, right of the middle. The harness sends that answer here too, once Settings has its
            # size.
            settings_item = tray_menus()['Settings']
            call(settings_item['name'], settings_item['menu'], 'com.canonical.dbusmenu', 'Event',
                 GLib.Variant('(isvu)', (settings_item['id'], 'clicked', GLib.Variant('s', ''), 0)))
            area = next((m for m in monitors if m['primary']), monitors[0])['workarea']
            settings_size = (max(760, min(1040, area[2])), max(560, min(760, area[3])))
            held = answer_with_old_size(shown['window'], popover_size, settings_size)
            pump(.5)
            panel = next(w for w in app_windows('--onlyvisible') if w['window'] == shown['window'])
            # A window manager's answer to the resize itself follows: the window is told the size it has.
            report_size(panel, panel['width'], panel['height'])
            # Past the second for which VOCO holds Settings at its size.
            pump(1.5)
            smallest, fixed = least_size(panel['window'])
            settled = next(w for w in app_windows('--onlyvisible') if w['window'] == shown['window'])
            settings_window = dict(settled, heldItsSize=held, afterTheOldAnswer=[panel['width'], panel['height']], smallestSize=smallest, workarea=area)
            assert held is not None, 'Settings never had its size: %r' % (settings_window,)
            assert (panel['width'], panel['height']) == settings_size and (settled['width'], settled['height']) == settings_size, \
                'An answer that carried the popover\'s size made Settings ask for another size: %r' % (settings_window,)
            assert held, 'Settings didn\'t hold its size while its resize settled: %r' % (settings_window,)
            assert (settled['x'], settled['y']) == (area[0] + (area[2] - settings_size[0]) // 2, area[1] + (area[3] - settings_size[1]) // 2), \
                'Settings isn\'t in the middle of its workarea: %r' % (settings_window,)
            assert smallest == (760, 560) and not fixed, \
                'Settings can\'t be made smaller again a second after it opened: %r' % (settings_window,)
            # Settings maximized, and hidden so. Mapped again to give the keyboard back, the window said that it
            # was maximized still, and under Marco the next popover covered the whole screen (window_size.rs).
            maximized(panel['window'])
            pump(.5)
            ask_to_close(panel['window'])
            wait_for(lambda: not popover_shown(), 'the maximized Settings to hide', timeout=10)
            pump(.5)
            assert not is_maximized(panel['window']), 'The hidden window is still maximized'
        else:
            # Well past the frontend's readiness, when a launcher start has already opened.
            for _ in range(30):
                note_windows()
                pump(.1)
            assert not requested and not counts()['launcher_activation_presented'], 'A login autostart was taken as a launcher click'
            assert not popover_shown(), 'A login autostart opened the popover'
            assert not counts()['interactive_surface_shown'], 'A login autostart showed a window'
            # The window stays mapped, off-screen. Until it asked for no keyboard before its first map, every start
            # took the person's keyboard for up to half a second under every window manager (window_focus.rs).
            asked = [value for change in window_history for value in change['userTimes']]
            assert asked and not any(value != 0 for value in asked), 'VOCO\'s window asked for the keyboard as it started: %r' % (window_history,)
            # Created mapped, it had a frame for a moment, and MATE's window manager could crash when such a window closed.
            refused = [first_maps().get(int(w['window'])) for w in app_windows('--onlyvisible')]
            assert refused and all(refused), 'VOCO\'s window was first mapped with a frame: %r' % (refused,)
            # A window manager decides what a window is as it is first mapped. i3 tiled one that names no size of its
            # own, and the person's windows had half of the screen left until VOCO was first used.
            assert first_size, 'VOCO\'s window said that it can be resized as it was first mapped'
            resting = max(app_windows(), key=lambda w: w['width'] * w['height'])
            assert size_on_screen(resting['window']) == (1, 1), 'A login autostart left VOCO\'s window on the screen: %r' % (resting,)
            wait_for(lambda: any(label.startswith('VOCO — Ready') for label in tray_menus()), 'the tray to report Ready', timeout=5)
            tray_state = dict(status=[label for label in tray_menus() if label.startswith('VOCO — ')])
        # No idle recording: opening VOCO, or starting it in the tray, never captures.
        c = counts()
        started = {event: c[event] for event in ('recording_state_active', 'recording_worklet_connected',
                                                  'recording_script_processor_connected', 'dictation_desktop_paste_session_started') if c[event]}
        assert not started, 'A launch case started recording: %r' % started
        passed = True
        # Neither launch case dictates; finally still records the evidence and stops VOCO.
        raise SystemExit(0)
    confinement = worker_confinement()
    assert confinement and confinement['flags'] == ['-E', '-s', '-B'] and confinement['worker']['noNewPrivs'] == '1' \
        and confinement['worker']['seccompFilters'] == confinement['app']['seccompFilters'] + 1, 'The speech worker is not confined: %r' % (confinement,)
    # The app has this session's bus, display and runtime directory; the worker gets none of them.
    assert {'DBUS_SESSION_BUS_ADDRESS', 'DISPLAY', 'XDG_RUNTIME_DIR', 'VOCO_NEMOTRON_MODEL'} <= set(environment_names(Path('/proc', str(app.pid))))
    assert set(confinement['environment']) <= WORKER_ENVIRONMENT and 'VOCO_NEMOTRON_MODEL' in confinement['environment'], \
        'The speech worker got other variables: %r' % sorted(set(confinement['environment']) - WORKER_ENVIRONMENT)
    # A core dump of any of them would hold dictated words (core_dumps.rs).
    core_limits = {pid: core_limit(pid) for pid in (app.pid, confinement['pid'], *web_processes())}
    assert len(core_limits) >= 3 and set(core_limits.values()) == {'1'}, 'A crash could leave a core dump: %r' % core_limits
    window.present()
    window_id = subprocess.check_output(['xdotool', 'search', '--name', '^VOCO private full application acceptance$'], text=True).strip().splitlines()[0]
    subprocess.run(['xdotool', 'windowfocus', '--sync', window_id], check=True)
    if case == 'super-key':
        # Under a compositing window manager the pointer always rests over some
        # top-level window. Over the bare root, as here without one, the X server
        # delivers a replayed key without looking at any passive grab.
        subprocess.run(['xdotool', 'mousemove', '--window', window_id, '20', '20'], check=True)
    pump(.2)
    other.grab_focus()
    pump(.5)
    field.grab_focus()
    field.set_position(-1)
    pump(1)
    assert not mutations and field.get_text() == other.get_text() == '', 'A GTK field changed before dictation'
    if case == 'recognition-failure':
        def recording_streams():
            # VOCO's own: the fixture's remapped source holds one of its own throughout.
            outputs = subprocess.check_output([os.environ['VOCO_NATIVE_PACTL'], 'list', 'source-outputs'], text=True)
            return [block for block in outputs.split('Source Output #') if 'application.name = "VOCO"' in block or 'WebKitWebProcess' in block]
        def ready():
            return any(label.startswith('VOCO — Ready') for label in tray_menus())
        def selection(name):
            return subprocess.run(['xclip', '-o', '-selection', name], capture_output=True, text=True, timeout=3).stdout
        notifications = lambda: sum(n for event, n in counts().items() if event.startswith('desktop_notification_'))
        notified = notifications()
        final = 'Go do you hear?'
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        wait_for(lambda: counts()['recording_state_active'] > 0, 'capture before the failure')
        assert recording_streams(), 'VOCO opened no recording stream'
        player = subprocess.Popen([os.environ['VOCO_NATIVE_PAPLAY'], '--device=fixture', str(sound)])
        wait_for(lambda: field.get_text() != '', 'the first words to reach field A', timeout=30)
        workers = speech_workers()
        assert len(workers) == 1, 'VOCO should run one speech worker: %r' % workers
        os.kill(workers[0], signal.SIGSTOP)
        paused = time.monotonic()
        # A paste dispatched just before the pause still lands.
        pump(.3)
        held = field.get_text()
        try:
            # A live paste ends inside the words: its last letter waits for the next ones.
            assert final.startswith(held) and held != final, 'Field A did not hold a live paste of the fixture: %r' % held
            until(lambda: counts()['dictation_desktop_stream_failed'] > 0, 'recognition to fall three seconds behind', timeout=10)
            failed_after = time.monotonic() - paused
            # VOCO ends the dictation itself, while the worker still doesn't answer.
            until(lambda: counts()['dictation_interrupted'] > 0 and ready(), 'VOCO to end the dictation by itself', timeout=10)
            ended_after = time.monotonic() - paused
            until(lambda: not recording_streams(), 'VOCO to close its recording stream', timeout=5)
            until(lambda: notifications() > notified, 'VOCO to say the dictation was interrupted', timeout=5)
        finally:
            try:
                os.kill(workers[0], signal.SIGCONT)
            except ProcessLookupError:
                pass # VOCO gave up on a worker that never answered
        assert player.wait(timeout=10) == 0, 'paplay failed'
        pump(1)
        typed = field.get_text()
        assert typed.startswith(held) and len(typed) > len(held) and final.startswith(typed), \
            'VOCO did not type the rest of what it had recognized: %r, then %r' % (held, typed)
        c = counts()
        assert c['dictation_recording_stopped'] == 1 and not c['dictation_stop_to_idle'], 'The failed dictation did not end as an interruption'
        assert not c['dictation_desktop_remainder_copied'] and not c['dictation_desktop_remainder_kept'], 'VOCO copied or kept words it had typed'
        assert selection('clipboard') == selection('primary') == typed[len(held):], 'The selections do not hold the last paste'
        assert notifications() == notified + 1, 'VOCO notified more than once for one failure'
        assert not list((root / 'state/voco/crash-recovery').glob('*')), 'The interrupted dictation left a checkpoint or a Review entry'
        # What is said after the failure reaches no field: VOCO no longer listens.
        play_again = subprocess.Popen([os.environ['VOCO_NATIVE_PAPLAY'], '--device=fixture', str(sound)])
        assert play_again.wait(timeout=10) == 0, 'paplay failed'
        pump(2)
        assert field.get_text() == typed and other.get_text() == '', 'Text reached a field after the dictation had ended'
        assert not recording_streams() and counts()['recording_state_active'] == 1, 'VOCO recorded again by itself'
        recognition_failure = dict(heldAtPause=held, typedAfterFailure=typed, failedAfterSeconds=round(failed_after, 2),
                                   endedAfterSeconds=round(ended_after, 2), notifications=notifications() - notified)
        # The next dictation works: the same worker, awake again, takes a new session.
        field.set_text('')
        pump(.3)
        mutations.clear()
        before = counts()
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        until(lambda: counts()['recording_state_active'] > before['recording_state_active'], 'capture after the failure')
        again = subprocess.Popen([os.environ['VOCO_NATIVE_PAPLAY'], '--device=fixture', str(sound)])
        assert again.wait(timeout=10) == 0, 'paplay failed'
        pump(.6)
        subprocess.check_output(['/usr/bin/python3', str(repo / 'scripts/fixtures/x11-shortcut.py')], env={**os.environ, 'VOCO_NATIVE_SHORTCUT': SHORTCUT['name']})
        until(lambda: counts()['dictation_stop_to_idle'] > before['dictation_stop_to_idle'], 'the next dictation to return to idle', timeout=35)
        pump(1)
        c = counts()
        assert c['dictation_desktop_stream_failed'] == before['dictation_desktop_stream_failed'], 'The next dictation failed too'
        assert words(field.get_text()) == expected and other.get_text() == '', 'The next dictation did not deliver exactly once: %r' % field.get_text()
        history = [''] + [m['text'] for m in mutations if m['field'] == 'A']
        assert all(after.startswith(earlier) and len(after) > len(earlier) for earlier, after in zip(history, history[1:])), 'Field A changed other than by appended paste'
        assert speech_workers() == workers, 'The next dictation did not reuse the speech worker'
        until(ready, 'the tray to report Ready', timeout=5)
        tray_state = dict(status=[label for label in tray_menus() if label.startswith('VOCO — ')])
        passed = True
        raise SystemExit(0)
    if case == 'held-command':
        def command():
            return subprocess.Popen([str(root / 'voco'), '--toggle'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        def hold(delay_ms=500, interval_ms=30, held_ms=1500):
            """`voco --toggle` for one press and each repeat of a key held this long."""
            calls = []
            def run():
                started = time.monotonic()
                calls.append(command())
                due = delay_ms
                while due <= held_ms:
                    while (time.monotonic() - started) * 1000 < due:
                        time.sleep(.001)
                    calls.append(command())
                    due += interval_ms
            # On its own thread: the fields are this process's, and a paste that
            # lands while the key is held needs them to keep reading.
            holding = threading.Thread(target=run)
            holding.start()
            while holding.is_alive():
                pump(.02)
            assert all(call.wait(timeout=5) == 0 for call in calls), 'voco --toggle could not reach VOCO'
            return len(calls)
        def toggles():
            c = counts()
            return dict(received=c['socket_toggle_received'], ignored=c['socket_toggle_repeat_ignored'], emitted=c['toggle_event_emitted'],
                        started=c['recording_state_active'], stopped=c['dictation_recording_stopped'], idle=c['dictation_stop_to_idle'])
        def since(before):
            now = toggles()
            return {name: now[name] - before[name] for name in now}
        before = toggles()
        calls = hold()
        wait_for(lambda: counts()['recording_state_active'] > 0, 'the held key to start a dictation')
        pump(1.5)
        seen = since(before)
        assert seen['received'] == calls, 'VOCO missed some of the %d runs: %r' % (calls, seen)
        assert (seen['emitted'], seen['started'], seen['stopped']) == (1, 1, 0), 'One held key did not toggle once: %r' % seen
        play('fixture playback')
        pump(.6)
        before = toggles()
        calls = hold()
        wait_for(lambda: counts()['dictation_stop_to_idle'] > 0, 'the held key to stop the dictation', timeout=35)
        wait_for(lambda: quiet(.5), 'the last paste to land', timeout=5)
        pump(1.5)
        seen = since(before)
        assert seen['received'] == calls, 'VOCO missed some of the %d runs: %r' % (calls, seen)
        assert (seen['emitted'], seen['started'], seen['stopped'], seen['idle']) == (1, 0, 1, 1), 'One held key did not toggle once: %r' % seen
        assert words(field.get_text()) == expected and other.get_text() == '', 'The dictation did not deliver exactly once: %r' % field.get_text()
        # Two presses half a second apart are two presses, not a press and its repeat.
        pump(2.5)
        before = toggles()
        assert command().wait(timeout=5) == 0
        time.sleep(.5)
        assert command().wait(timeout=5) == 0
        wait_for(lambda: since(before)['idle'] == 1, 'the second press to stop what the first started', timeout=35)
        seen = since(before)
        assert (seen['received'], seen['emitted'], seen['started'], seen['stopped']) == (2, 2, 1, 1), 'Two presses did not toggle twice: %r' % seen
        # The keyboard comes to the hidden window during a dictation. VOCO gave it back only once the
        # dictation had ended, and until then every paste went into VOCO (window_focus.rs).
        pump(2.5)
        before = toggles()
        assert command().wait(timeout=5) == 0
        wait_for(lambda: since(before)['started'] == 1, 'the last dictation to start')
        voco_window = give_hidden_window_keyboard()
        wait_for(lambda: not has_keyboard(voco_window), 'the hidden window to give the keyboard back during a dictation', timeout=5)
        pump(2.5)
        seen = since(before)
        assert (seen['stopped'], seen['idle']) == (0, 0), 'The dictation ended as the keyboard went back: %r' % seen
        # Pasted where no app has the keyboard, the words were lost and counted as typed.
        def give_keyboard(xid):
            subprocess.run(['xdotool', 'windowfocus', '--sync', str(xid)], check=True)
        def words_wait_then_arrive(times, where):
            pasted = counts()
            play('fixture playback with the keyboard at ' + where)
            wait_for(lambda: quiet(.5) and counts()['dictation_desktop_paste_requested'] > pasted['dictation_desktop_paste_requested'],
                     'the words to be ready', timeout=15)
            assert counts()['dictation_desktop_paste_dispatched'] == pasted['dictation_desktop_paste_dispatched'], 'VOCO pasted at ' + where
            give_keyboard(window_id)
            assert command().wait(timeout=5) == 0
            wait_for(lambda: since(before)['idle'] == 1, 'the dictation to end', timeout=35)
            wait_for(lambda: quiet(.5), 'the last paste to land', timeout=5)
            assert words(field.get_text()) == expected * times, 'The words that waited did not arrive exactly once: %r' % field.get_text()
            pump(2.5)
        # The window that closed was the only one, and the window manager keeps the keyboard itself.
        no_window = Gtk.Window(type=Gtk.WindowType.POPUP)
        no_window.set_default_size(1, 1)
        no_window.move(-100, -100)
        no_window.show()
        pump(.3)
        no_window_id = GdkX11.X11Window.get_xid(no_window.get_window())
        give_keyboard(no_window_id)
        words_wait_then_arrive(2, "a window manager's own window")
        # It has it before the dictation starts, and VOCO's window never had it to give back.
        give_keyboard(no_window_id)
        before = toggles()
        assert command().wait(timeout=5) == 0
        wait_for(lambda: since(before)['started'] == 1, 'a dictation to start with no window open')
        words_wait_then_arrive(3, "a window manager's own window from the start")
        # A desktop with icons has a window for them, and that gets the keyboard once no other is left. GTK keeps it in
        # a child, which has no type.
        desktop = Gtk.Window(title='Desktop icons')
        desktop.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        desktop.set_default_size(200, 200)
        icons = Gtk.EventBox()
        desktop.add(icons)
        desktop.show_all()
        assert icons.get_window().ensure_native(), 'The desktop has no child window'
        pump(.3)
        before = toggles()
        assert command().wait(timeout=5) == 0
        wait_for(lambda: since(before)['started'] == 1, 'the last dictation to start')
        give_keyboard(GdkX11.X11Window.get_xid(icons.get_window()))
        words_wait_then_arrive(4, "the desktop's icons")
        # A start menu opened over no window takes the keyboard without the focus, and its search field the words.
        give_keyboard(no_window_id)
        menu = Gtk.Window(type=Gtk.WindowType.POPUP, type_hint=Gdk.WindowTypeHint.POPUP_MENU)
        search = Gtk.Entry()
        menu.add(search)
        menu.show_all()
        search.grab_focus()
        pump(.3)
        seat = menu.get_display().get_default_seat()
        assert seat.grab(menu.get_window(), Gdk.SeatCapabilities.KEYBOARD, True) == Gdk.GrabStatus.SUCCESS
        before = toggles()
        assert command().wait(timeout=5) == 0
        wait_for(lambda: since(before)['started'] == 1, 'a dictation into a start menu to start')
        play('fixture playback into a start menu')
        wait_for(lambda: quiet(.5) and words(search.get_text()), 'the words in the search field', timeout=15)
        assert command().wait(timeout=5) == 0
        wait_for(lambda: since(before)['idle'] == 1, 'the dictation into a start menu to end', timeout=35)
        wait_for(lambda: quiet(.5), 'the last paste to land', timeout=5)
        assert words(search.get_text()) == expected, 'The search field got %r' % search.get_text()
        seat.ungrab()
        menu.destroy()
        pump(2.5)
        # The microphone goes away while the words wait. VOCO said that they wait and that a Stop copies
        # them. Nobody stops this dictation, and the words must be copied all the same.
        notified = lambda: sum(n for event, n in counts().items() if event.startswith('desktop_notification_'))
        give_keyboard(no_window_id)
        said, before = notified(), toggles()
        assert command().wait(timeout=5) == 0
        wait_for(lambda: since(before)['started'] == 1, 'the dictation that loses its microphone to start')
        play('fixture playback before the microphone goes away')
        wait_for(lambda: notified() > said, 'VOCO to say that the words wait', timeout=15)
        pump(2)
        subprocess.run([os.environ['VOCO_NATIVE_PACTL'], 'unload-module', 'module-remap-source'], check=True)
        until(lambda: counts()['dictation_interrupted'] > 0, 'VOCO to end the dictation without a microphone', timeout=10)
        until(lambda: counts()['dictation_desktop_remainder_copied'] > 0, 'the words to be copied', timeout=10)
        copied = ''.join(words(subprocess.run(['xclip', '-o', '-selection', 'clipboard'], capture_output=True, text=True, timeout=3).stdout))
        # All of it, with the last word's end: the recognizer finishes what it got, as at a Stop.
        assert copied == ''.join(expected), 'The words that waited as the microphone went away were not copied: %r' % copied
        give_keyboard(window_id)
        pump(1)
        assert words(field.get_text()) == expected * 4, 'Words arrived after the dictation had ended: %r' % field.get_text()
        until(lambda: any(label.startswith('VOCO — Ready') for label in tray_menus()), 'the tray to report Ready', timeout=5)
        tray_state = dict(status=[label for label in tray_menus() if label.startswith('VOCO — ')])
        passed = True
        raise SystemExit(0)
    if case == 'layout-change':
        # The keyboard gets another layout, and switches between two, while VOCO holds the
        # shortcut with its own X11 grab. The shortcut is the key that types d in the layout
        # in use; where no layout has a d, the key marked D on a US keyboard.
        results = []
        def keyboard(*args):
            said = subprocess.run(['/usr/bin/python3', str(repo / 'scripts/fixtures/x11-keyboard-layout.py'), *args],
                                  check=True, capture_output=True, text=True).stdout.strip()
            pump(.5)
            return said
        def press(key, layout, toggles):
            before = counts()
            free = keyboard('free', str(key), '8') if toggles else ''
            # 64 is the left Alt. xdotool would switch to the first layout around each key.
            keyboard('press', '64', str(key))
            deadline = time.monotonic() + (3 if toggles else 1.5)
            while time.monotonic() < deadline and counts()['toggle_event_emitted'] == before['toggle_event_emitted']:
                pump(.05)
            toggled = counts()['toggle_event_emitted'] > before['toggle_event_emitted']
            results.append(dict(layout=layout, key=key, toggled=toggled, wanted=toggles, windows_without_it=free.split()))
            if toggled:
                wait_for(lambda: counts()['recording_state_active'] > before['recording_state_active'], 'capture under ' + layout)
                pump(.8)
                subprocess.run([str(root / 'voco'), '--toggle'], check=True)
                wait_for(lambda: counts()['dictation_stop_to_idle'] > before['dictation_stop_to_idle'], 'the dictation under %s to return to idle' % layout, timeout=35)
                # Past the two seconds in which a command's next call could be a held key's repeat.
                pump(2.5)
        # Keys by their number: 40 is the key marked D, and 43 the key marked H, where Dvorak has d.
        press(40, 'US', True)
        keyboard('set', 'us', 'dvorak')
        press(43, 'Dvorak, set while VOCO runs', True)
        press(40, 'Dvorak, set while VOCO runs', False)
        keyboard('set', 'us,us', ',dvorak')
        press(40, 'US with Dvorak second, US in use', True)
        press(43, 'US with Dvorak second, US in use', False)
        keyboard('use', '1')
        press(43, 'US with Dvorak second, Dvorak in use', True)
        press(40, 'US with Dvorak second, Dvorak in use', False)
        keyboard('use', '0')
        press(40, 'US with Dvorak second, US in use again', True)
        keyboard('set', 'us', 'dvorak')
        keyboard('set', 'ru')
        press(40, 'Russian after Dvorak, which has no d', True)
        press(43, 'Russian after Dvorak, which has no d', False)
        keyboard('set', 'us')
        # The desktop has a shortcut of its own on the key that types d in the next layout,
        # and moves it there half a second after the layout changed.
        desktop = subprocess.Popen(['/usr/bin/python3', str(repo / 'scripts/fixtures/x11-keyboard-layout.py'), 'hold', '43', '8'],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        assert desktop.stdout.readline().strip() == 'held'
        keyboard('set', 'us', 'dvorak')
        desktop.communicate('')
        pump(1.5)
        press(43, 'Dvorak, on a key the desktop held a moment longer', True)
        press(40, 'Dvorak, on a key the desktop held a moment longer', False)
        keyboard('set', 'us')
        (root / 'evidence/layout-change.json').write_text(json.dumps(results, indent=2) + '\n')
        wrong = [r for r in results if r['toggled'] != r['wanted']]
        assert not wrong, 'The shortcut did not follow the keyboard layout: %r' % wrong
        # GNOME delivers it through the grabs on the windows alone (super-key).
        lagging = [r for r in results if r['windows_without_it']]
        assert not lagging, 'The shortcut did not follow the keyboard layout on every window: %r' % lagging
        assert field.get_text() == other.get_text() == '', 'A key of the shortcut reached a field: %r' % field.get_text()
        wait_for(lambda: any(label.startswith('VOCO — Ready') for label in tray_menus()), 'the tray to report Ready', timeout=5)
        tray_state = dict(status=[label for label in tray_menus() if label.startswith('VOCO — ')])
        passed = True
        raise SystemExit(0)
    def refused_while_locked(attempt):
        started = counts()['recording_state_active']
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        wait_for(lambda: counts()['eval_toggle_suppressed_locked'] >= attempt, 'the shortcut to be refused while locked')
        pump(1)
        assert counts()['recording_state_active'] == started, 'The shortcut started a dictation while the screen was locked'
    if case == 'lock':
        # The worker's own threads, each with the time it has run: a pool's threads recognize, the rest only wait.
        def recognizing(process):
            threads = Path('/proc/%d/task' % process)
            ticks = {int(thread.name): sum(map(int, (thread / 'stat').read_text().rsplit(')', 1)[1].split()[11:13])) for thread in threads.iterdir()}
            return sorted(thread for thread, ran in ticks.items() if ran)
        requests = root / 'evidence/priority-requests.jsonl'
        wait_for(requests.exists, 'VOCO to ask for a priority for the speech worker')
        pump(1)
        asked = [json.loads(line) for line in requests.read_text().splitlines()]
        worker = asked[-1][0]
        assert b'stream_worker.py' in Path('/proc/%d/cmdline' % worker).read_bytes(), 'Priority asked for another process: %r' % asked
        assert {nice for _, _, nice in asked} == {-11}, 'Not the priority sound programs get: %r' % asked
        assert sorted(thread for process, thread, _ in asked if process == worker) == recognizing(worker), 'Priority asked for %r, but %r recognize' % (asked, recognizing(worker))
        # VOCO started locked: its first read of LockedHint must have seen it.
        pump(2)
        refused_while_locked(1)
        logind.send_signal(signal.SIGUSR2)
        pump(.5)
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        wait_for(lambda: counts()['recording_state_active'] > 0, 'capture after unlocking')
        # The lock VOCO started under was traced too: wait for this one's record.
        stopped = counts()['session_locked_stop']
        logind.send_signal(signal.SIGUSR1)
        wait_for(lambda: counts()['session_locked_stop'] > stopped, 'the lock to stop the dictation')
        wait_for(lambda: counts()['dictation_stop_to_idle'] > 0, 'the stopped dictation to return to idle', timeout=15)
        play('fixture playback while locked')
        pump(1)
        assert field.get_text() == other.get_text() == '', 'Text reached a field while the screen was locked'
        refused_while_locked(2)
        logind.send_signal(signal.SIGUSR2)
        pump(.5)
        mutations.clear()
        # The rest is a delivery case.
    if case == 'screensaver':
        # VOCO was running first. The screensaver starts active and sends no change:
        # only asking it when its name appears can see that.
        screensaver = subprocess.Popen(['/usr/bin/python3', str(repo / 'scripts/fixtures/fake-screensaver.py'),
                                        str(root / 'screensaver.ready'), '--active'], stdout=log, stderr=subprocess.STDOUT)
        wait_for(lambda: (root / 'screensaver.ready').exists(), 'the stand-in screensaver to take its name', timeout=5)
        pump(1)
        refused_while_locked(1)
        screensaver.send_signal(signal.SIGUSR2)
        pump(.5)
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        wait_for(lambda: counts()['recording_state_active'] > 0, 'capture once the screensaver was dismissed')
        # The screensaver found active when its name appeared was traced once
        # already: wait for this change's record, then count both.
        stopped = counts()['session_locked_stop']
        assert stopped == 1, 'The screensaver that started active was not traced once: %d' % stopped
        screensaver.send_signal(signal.SIGUSR1)
        wait_for(lambda: counts()['session_locked_stop'] > stopped, 'the screensaver to stop the dictation')
        wait_for(lambda: counts()['dictation_stop_to_idle'] > 0, 'the stopped dictation to return to idle', timeout=15)
        stops = [x.get('backend_used') for x in traces() if x.get('event') == 'session_locked_stop']
        assert stops == ['xfce-screensaver'] * 2, 'The stops were not traced as the Xfce screensaver\'s, one for each lock: %r' % stops
        play('fixture playback under the screensaver')
        pump(1)
        assert field.get_text() == other.get_text() == '', 'Text reached a field under the screensaver'
        refused_while_locked(2)
        # A locker that dies covers the screen no longer: its name leaving the bus unlocks.
        screensaver.kill()
        screensaver.wait(timeout=5)
        screensaver = None
        pump(.5)
        mutations.clear()
        # The rest is a delivery case.
    if case == 'lockers':
        def dictating(description):
            pump(.5)
            before = counts()
            subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
            wait_for(lambda: counts()['recording_state_active'] > before['recording_state_active'], 'capture ' + description)
            return before
        def stopped(before, description):
            wait_for(lambda: counts()['session_locked_stop'] > before['session_locked_stop'], description + ' to stop the dictation', timeout=5)
            wait_for(lambda: counts()['dictation_stop_to_idle'] > before['dictation_stop_to_idle'], 'the dictation stopped by ' + description + ' to return to idle', timeout=15)
        def unheard(description):
            play('fixture playback ' + description)
            pump(1)
            assert field.get_text() == other.get_text() == '', 'Text reached a field ' + description
        # VOCO binds its login and reads it before the first press.
        pump(1.5)
        # A locker VOCO knows only by its process: the kernel names a process after its file.
        before = dictating('before the locker starts')
        shutil.copyfile('/usr/bin/sleep', root / 'swaylock')
        (root / 'swaylock').chmod(0o755)
        locker = subprocess.Popen([str(root / 'swaylock'), '600'], stdout=log, stderr=subprocess.STDOUT)
        stopped(before, "the locker's process")
        unheard('while the locker runs')
        refused_while_locked(1)
        locker.kill()
        locker.wait(timeout=5)
        locker = None
        # logind asks the session to lock and no locker sets a hint: the dictation stops...
        before = dictating('once the locker has ended')
        logind.send_signal(signal.SIGHUP)
        stopped(before, "logind's request to lock")
        # ...and nothing is refused afterwards: this press starts the next dictation.
        before = dictating('after a request to lock')
        # The session leaves the foreground with no lock hint, as behind light-locker's greeter.
        logind.send_signal(signal.SIGWINCH)
        stopped(before, 'the session leaving the foreground')
        unheard('behind another session')
        refused_while_locked(2)
        logind.send_signal(signal.SIGINT)
        pump(.5)
        stops = [x.get('backend_used') for x in traces() if x.get('event') == 'session_locked_stop']
        assert stops == ['locker-process', 'logind-lock', 'session-inactive'], 'The three stops were not traced once each, by what said so: %r' % stops
        mutations.clear()
        # The rest is a delivery case.
    if case == 'web-process':
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        wait_for(lambda: counts()['recording_state_active'] > 0, 'capture before the crash')
        # Earlier, VOCO doesn't know yet that the window listened, and the person neither.
        wait_for(lambda: 'VOCO — Listening' in tray_menus(), 'the tray to say that VOCO listens', timeout=5)
        crashed = web_processes()
        assert len(crashed) == 1, 'VOCO should run one web process: %r' % crashed
        # Sent or refused, each notification is traced; the harness runs no notification service.
        notifications = lambda: sum(n for event, n in counts().items() if event.startswith('desktop_notification_'))
        notified = notifications()
        pump(.2) # VOCO drops a press within 120 ms of the last, and the next follows the crash at once
        # Not SIGABRT: an aborting process lives on while its core is dumped, which
        # took 20 s here, and WebKit sees it gone only then. It reports both as a crash.
        os.kill(crashed[0], signal.SIGKILL)
        wait_for(lambda: counts()['web_process_reloaded'] == 1, 'VOCO to load its window again after the crash', timeout=30)
        # The person can't have seen that VOCO stopped. Kept for the next renderer, their Stop started a dictation.
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        wait_for(lambda: counts()['late_stop_taken'] == 1, 'the press just after the crash to be taken as the stop', timeout=5)
        wait_for(lambda: counts()['frontend_hotkey_handler_ready'] > 1, 'a new renderer after the crash', timeout=30)
        assert counts()['web_process_reloaded'] == 1, 'VOCO did not load its window again exactly once'
        assert web_processes() and crashed[0] not in web_processes(), 'WebKit started no new web process'
        wait_for(lambda: any(label.startswith('VOCO — Ready') for label in tray_menus()), 'the tray to report Ready after the crash', timeout=15)
        wait_for(lambda: notifications() > notified + 1, 'VOCO to say the dictation was interrupted and had already stopped', timeout=5)
        assert notifications() == notified + 2, 'VOCO sent more than one notification each for the crash and the press'
        assert counts()['recording_state_active'] == 1, 'A press meant to stop the crashed dictation started another'
        assert field.get_text() == other.get_text() == '', 'Text reached a field from the crashed dictation'
        mutations.clear()
        # A press while the window loads again waits for the next renderer. VOCO
        # closed its channel to the IBus engine when it saw the crash, and its own
        # grab must take the chord: with that grab away, the press reached only
        # the focused field (#318).
        note_focus('before-start')
        before = counts()
        crashed = web_processes()
        assert len(crashed) == 1, 'VOCO should run one web process again: %r' % crashed
        os.kill(crashed[0], signal.SIGKILL)
        wait_for(lambda: counts()['web_process_reloaded'] == 2, 'VOCO to load its window again after a second crash', timeout=30)
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        # Provably while it loaded: no third renderer was ready once the keys had gone.
        pressed_while_loading = counts()['frontend_hotkey_handler_ready'] == 2
        wait_for(lambda: counts()['frontend_hotkey_handler_ready'] > 2, 'a new renderer after the second crash', timeout=30)
        wait_for(lambda: counts()['recording_state_active'] > before['recording_state_active'], 'the press during the reload to start a dictation')
        c = counts()
        if pressed_while_loading:
            assert c['toggle_event_buffered'] == c['pending_toggle_replayed'] == 1, 'The press during the reload did not wait for the new renderer'
        assert notifications() == notified + 2, 'VOCO notified for a crash that interrupted no dictation'
        # The person's own Stop leaves nothing to stop: when the window dies while the last words go out, the
        # press after it asks for the next dictation. The worker stands still, or they could be out too soon.
        workers, crashed = speech_workers(), web_processes()
        assert workers and len(crashed) == 1, 'VOCO should run a speech worker and one web process: %r, %r' % (workers, crashed)
        for worker in workers:
            os.kill(worker, signal.SIGSTOP)
        pump(.2) # VOCO drops a press within 120 ms of the last
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        wait_for(lambda: 'VOCO — Transcribing' in tray_menus(), 'VOCO to wait for the last words', timeout=5)
        os.kill(crashed[0], signal.SIGKILL)
        wait_for(lambda: counts()['web_process_reloaded'] == 3, 'VOCO to load its window again after a third crash', timeout=30)
        pump(.2)
        subprocess.run(['xdotool', 'key', '--clearmodifiers', 'alt+d'], check=True)
        for worker in workers:
            os.kill(worker, signal.SIGCONT)
        wait_for(lambda: counts()['recording_state_active'] > c['recording_state_active'], 'the press after a stopped dictation to start the next', timeout=30)
        assert field.get_text() == other.get_text() == '', 'Text reached a field from the reloads'
        mutations.clear()
        # The rest is a delivery case, its dictation already started.
    else:
        note_focus('before-start')
        # The lock case already ran one recording: wait for this one's events.
        before = counts()
        if case == 'super-key':
            # The window in front closes while the keys are down, as VOCO's own popover does: the X
            # server ends the grab on it, and nobody hears the shortcut's release.
            closing = Gtk.Window(title='VOCO window that closes')
            closing.set_default_size(320, 200)
            closing.show()
            pump(.3)
            subprocess.run(['xdotool', 'windowfocus', '--sync', str(closing.get_window().get_xid())], check=True)
            subprocess.run(['xdotool', 'keydown', 'super', 'keydown', 'x'], check=True)
            closing.destroy()
            pump(.3)
            subprocess.run(['xdotool', 'windowfocus', '--sync', window_id], check=True)
            subprocess.run(['xdotool', 'keyup', 'x', 'keyup', 'super'], check=True)
            pump(.3)
            field.grab_focus()
        else:
            subprocess.run(['xdotool', 'key', '--clearmodifiers', SHORTCUT['keys']], check=True)
        wait_for(lambda: counts()['recording_state_active'] > before['recording_state_active'], 'actual capture')
    note_focus('recording')
    if case == 'default-microphone':
        # WebKit names its microphones only once one has been opened, so this first start also opened the one
        # WebKit chooses. VOCO stops no stream at the moment it starts, which can hang WebKit for good, so that
        # one stays open until it is 250 ms old (audioInput.ts) and then goes: one stream is left.
        wait_for(lambda: sum('WebKitWebProcess' in block for block in subprocess.check_output(
            [os.environ['VOCO_NATIVE_PACTL'], 'list', 'source-outputs'], text=True).split('Source Output #')) == 1,
            'the stream VOCO opened for the microphones\' names to close', timeout=5)
    pulse_outputs = subprocess.check_output([os.environ['VOCO_NATIVE_PACTL'], 'list', 'source-outputs'], text=True)
    observable_fields = ('Source Output #', 'Driver:', 'Source:', 'Sample Specification:', 'Corked:', 'Mute:', 'application.name =', 'application.process.binary =')
    if case == 'default-microphone':
        # The window's stream is on the system default, the fixture's source, and
        # VOCO found it by its label instead of leaving the choice to WebKit.
        indexes = dict(line.split('\t')[1::-1] for line in subprocess.check_output(
            [os.environ['VOCO_NATIVE_PACTL'], 'list', 'short', 'sources'], text=True).splitlines())
        streams = [block for block in pulse_outputs.split('Source Output #') if 'WebKitWebProcess' in block]
        assert len(streams) == 1, 'Expected one WebKit recording stream: %r' % pulse_outputs
        assert re.search(r'^\s*Source: (\d+)$', streams[0], re.M).group(1) == indexes['voco_fixture'], 'VOCO did not record from the system default microphone'
        opened = [x for x in traces() if x.get('event') == 'recording_get_user_media_done']
        assert opened and opened[-1].get('system_default_resolved') is True, 'VOCO did not open the system default microphone by its label: %r' % opened[-1:]
    (root / 'evidence/pulse-source-outputs.txt').write_text('\n'.join(line for line in pulse_outputs.splitlines() if line.strip().startswith(observable_fields)) + '\n')
    pump(.5)
    if case == 'default-microphone':
        # The window in front closed, and the window manager gave the keyboard to VOCO's hidden window. While
        # that records it can't be unmapped to pass the keyboard on, and every paste went into it.
        voco_window = give_hidden_window_keyboard()
        play('fixture playback with the keyboard at the hidden window')
        wait_for(lambda: quiet(.5) and counts()['dictation_desktop_paste_requested'] > before['dictation_desktop_paste_requested'],
                 'the first words to be ready', timeout=15)
        assert has_keyboard(voco_window), 'VOCO unmapped its window while it recorded'
        assert counts()['dictation_desktop_paste_dispatched'] == before['dictation_desktop_paste_dispatched'], 'VOCO pasted into its own hidden window'
        subprocess.run(['xdotool', 'windowfocus', '--sync', window_id], check=True)
        note_focus('after-the-hidden-window')
    if case == 'modifier-hold':
        play_holding_alt('fixture playback with Alt held')
    else:
        play('fixture playback')
    if case == 'focus-switch':
        # Streaming pastes A's text before Stop. Switch only after it settles, with no
        # paste requested, in flight or landing, so each chunk has one recipient; the
        # second utterance cannot be recognized before the switch, so B must get text.
        wait_for(lambda: quiet(.5) and bool(field.get_text()), 'streamed text to settle in field A', timeout=15)
        before_switch = field.get_text()
        mutations.append(dict(t=time.monotonic(), field='switch', text=None))
        other.grab_focus()
        other.set_position(-1)
        note_focus('after-switch')
        pump(.3)
        play('second fixture playback after the focus switch')
    pump(.6)
    note_focus('before-stop')
    stop_gesture = json.loads(subprocess.check_output([
        '/usr/bin/python3', str(repo / 'scripts/fixtures/x11-shortcut.py')
    ], text=True, env={**os.environ, 'VOCO_NATIVE_SHORTCUT': SHORTCUT['name'] + (' under Shift' if case == 'super-key' else '')}))
    wait_for(lambda: counts()['dictation_stop_to_idle'] > before['dictation_stop_to_idle'], 'successful recording returned to idle', timeout=35)
    wait_for(lambda: quiet(.5), 'the last paste to land', timeout=5)
    note_focus('delivered')
    screenshot('delivered.png')
    c = counts()
    text, other_text = field.get_text(), other.get_text()
    missing = [event for event in REQUIRED if not c[event]]
    assert not missing, 'Paste session trace lacks ' + ', '.join(missing)
    assert not FATAL.intersection(c), 'Automatic paste stopped: ' + ', '.join(sorted(FATAL.intersection(c)))
    assert not any(p['text'] for p in preedits), 'A GTK field showed IBus preedit text'
    changes = [m for m in mutations if m['field'] in ('A', 'B')]
    for label in ('A', 'B'):
        history = [''] + [m['text'] for m in changes if m['field'] == label]
        assert all(after.startswith(before) and len(after) > len(before) for before, after in zip(history, history[1:])), 'Field %s changed other than by appended paste' % label
    # xdotool sends one Shift+Insert per dispatched chunk, every space inside one,
    # and one more for the space Stop leaves after a finished sentence.
    assert len(changes) <= c['dictation_desktop_paste_dispatched'] + c['dictation_desktop_stop_space_dispatched'], 'Fields changed more often than VOCO dispatched pastes'
    if case == 'super-key':
        assert c['hotkey_event_received_global_shortcut'] >= 2, 'Super+X did not start and stop the dictation through VOCO\'s X11 grab'
    if case in ('delivery', 'lock', 'screensaver', 'lockers', 'web-process', 'modifier-hold', 'slow-reader', 'super-key', 'default-microphone'):
        assert other_text == '' and not any(m['field'] == 'B' for m in changes), 'Unfocused field B received text'
        assert words(text) == expected, 'Focused field A did not receive the dictation exactly once: %r' % text
    elif case == 'spelling':
        assert other_text == '' and not any(m['field'] == 'B' for m in changes), 'Unfocused field B received text'
        assert 'honour' in words(text) and 'honor' not in words(text), 'British spelling did not reach field A: %r' % text
        assert len(words(text)) >= 20, 'Field A did not receive the whole fixture: %r' % text
    else:
        switch = next(index for index, m in enumerate(mutations) if m['field'] == 'switch')
        assert text == before_switch and all(index < switch for index, m in enumerate(mutations) if m['field'] == 'A'), 'Field A changed after focus moved to B'
        assert all(index > switch for index, m in enumerate(mutations) if m['field'] == 'B'), 'Field B changed before it had focus'
        assert other_text, 'Nothing was pasted into B after focus moved to it'
        # Concatenate unseparated: a chunk boundary may fall inside a word.
        assert words(text + other_text) == expected, 'Fields A+B did not receive both utterances exactly once: %r + %r' % (text, other_text)
    if case == 'modifier-hold':
        waits = [x.get('duration_ms') for x in traces() if x.get('event') == 'dictation_desktop_modifier_wait_completed']
        assert any(isinstance(ms, (int, float)) and ms >= 250 for ms in waits), \
            'No paste waited for the held Alt; modifier waits (ms): %r' % waits
    last = changes[-1]
    history = [''] + [m['text'] for m in changes if m['field'] == last['field']]
    selections = dict(lastPaste=last['text'][len(history[-2]):], clipboard=Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text(),
                      primary=Gtk.Clipboard.get(Gdk.SELECTION_PRIMARY).wait_for_text())
    assert selections['clipboard'] == selections['lastPaste'], 'CLIPBOARD does not hold the last pasted chunk'
    assert selections['primary'] == selections['lastPaste'], 'PRIMARY does not hold the last pasted chunk'
    # Success leaves nothing to copy or review: the tray and popover return to Ready.
    wait_for(lambda: any(label.startswith('VOCO — Ready') for label in tray_menus()), 'the tray to report Ready', timeout=5)
    menus = tray_menus()
    tray_state = dict(status=[label for label in menus if label.startswith('VOCO — ')], openEnabled=menus.get('Open VOCO', {}).get('enabled'))
    assert tray_state['openEnabled'], 'The tray has no enabled Open VOCO item after dictation'
    tray_click('Open VOCO')
    check_ready_popover('a pasted dictation')
    if case == 'default-microphone':
        # No event says so again at the dictation's end, and the hidden window kept the keyboard then. After
        # the look at the popover, which then says that the microphone sent only silence.
        before = counts()
        subprocess.run([str(root / 'voco'), '--toggle'], check=True)
        wait_for(lambda: counts()['recording_state_active'] > before['recording_state_active'], 'a dictation of nothing to start')
        # On X11 the start closes the popover that is still open.
        wait_for(lambda: not popover_shown(), 'the popover to close as the dictation starts', timeout=5)
        give_hidden_window_keyboard()
        pump(2.5)
        assert has_keyboard(voco_window), 'VOCO unmapped its window while it recorded'
        subprocess.run([str(root / 'voco'), '--toggle'], check=True)
        wait_for(lambda: counts()['dictation_stop_to_idle'] > before['dictation_stop_to_idle'], 'the dictation of nothing to end', timeout=35)
        wait_for(lambda: not has_keyboard(voco_window), 'the hidden window to give back the keyboard it got while it recorded', timeout=5)
    if case == 'web-process':
        # The third reload in five minutes was the last. No renderer hides the window after the next crash, and
        # it kept the keyboard it had then (put_window_away in lib.rs).
        before = counts()
        subprocess.run([str(root / 'voco'), '--toggle'], check=True, timeout=5)
        wait_for(lambda: counts()['recording_state_active'] > before['recording_state_active'], 'a dictation of nothing to start')
        # On X11 the start closes the popover that is still open.
        wait_for(lambda: not popover_shown(), 'the popover to close as the dictation starts', timeout=5)
        # VOCO's own recorder needs no window, so the window gives the keyboard back during a dictation too,
        # until VOCO takes the window manager for one that insists.
        for _ in range(20):
            hidden_window = give_hidden_window_keyboard()
            pump(.2)
            if has_keyboard(hidden_window):
                break
        else:
            raise AssertionError('VOCO went on giving the keyboard back to a window manager that insists')
        os.kill(web_processes()[0], signal.SIGKILL)
        wait_for(lambda: any(label.startswith('VOCO — Stopped working') for label in tray_menus()), 'VOCO to leave its window closed', timeout=15)
        wait_for(lambda: not has_keyboard(hidden_window), 'the closed window to give back the keyboard it had at the crash', timeout=2)
        # No page is left to hide it: shown, its last picture would stay on the screen. Nor may it come back
        # with the one look for the keyboard that VOCO takes after it left the window alone.
        pump(3)
        assert hidden_window not in [window['window'] for window in app_windows('--onlyvisible')], 'The closed window is still on the screen'
        assert counts()['web_process_reloaded'] == 3, 'VOCO loaded its window again after three reloads in five minutes'
    passed = True
except Exception as error:
    failure = '%s: %s' % (type(error).__name__, error)
    raise
finally:
    # Show the app's state in the final screenshot when the gate stopped earlier.
    try:
        # An autostart that stayed in the tray already shows its true state.
        if case != 'autostart' and popover is None and app.poll() is None and not popover_shown() \
                and tray_menus().get('Open VOCO', {}).get('enabled'):
            tray_click('Open VOCO')
            pump(1)
    except Exception as error:
        diagnostic_errors.append('tray: %s' % error)
    for name, evidence in [('private-bus-names.json', lambda: call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'ListNames')[0]),
                           ('window-geometry.json', lambda: dict(monitors=monitors, hasPrimaryMonitor=display.get_primary_monitor() is not None, windows=app_windows()))]:
        try:
            (root / 'evidence' / name).write_text(json.dumps(evidence(), indent=2) + '\n')
        except Exception as error:
            diagnostic_errors.append('%s: %s' % (name, error))
    c = counts()
    capture = 'webkit-audio-worklet' if c['recording_worklet_connected'] else 'webkit-script-processor' if c['recording_script_processor_connected'] else 'native' if c['recording_state_active'] else None
    if case not in LAUNCH:
        # The recorder follows the sound server: VOCO's own where the fixture's source carries a PipeWire serial.
        recorder = 'webkit-audio-worklet' if case == 'default-microphone' else 'native'
        assert capture == recorder, 'Expected %s capture, found %r' % (recorder, capture)
    if case in LAUNCH:
        boundary = ["the release binary started with GIO's launch variables for VOCO.desktop"
                    + (' and DESKTOP_AUTOSTART_ID' if case == 'autostart' else ''), 'the real renderer and its launch check',
                    'the Ready popover through AT-SPI' if case == 'launcher' else 'the tray menu through a private StatusNotifierWatcher',
                    'no dictation', 'private X11 without a window manager']
    else:
        boundary = [{'webkit-audio-worklet': 'real WebKit capture', 'native': 'real native capture'}.get(capture, 'capture not established'),
                    'private PulseAudio fixture', 'Tauri binary IPC', 'pinned Nemotron in a seccomp-filtered worker', 'xclip CLIPBOARD+PRIMARY',
                    "VOCO's XTEST Shift+Insert into the focused GTK entry", 'one atomic private-X11 %s Stop gesture' % SHORTCUT['name'],
                    'no IBus text mutation', 'private X11 without a window manager']
        if case == 'web-process':
            boundary.insert(1, 'a WebKit web process killed mid-dictation, again while idle and again after a Stop, loaded again each time, with the shortcut pressed during the second load, then once more, when VOCO left its window closed')
    report = dict(passed=passed, failure=failure, expectedOutcome=LAUNCH.get(case, 'pasted-into-focused-field'), case=case,
                  buildRole=os.environ.get('VOCO_NATIVE_BUILD_ROLE', 'preflight'),
                  callbackTraceInstrumented=os.environ.get('VOCO_NATIVE_TRACE') == '1', expectedWords=[] if case in LAUNCH else expected,
                  text=field.get_text(), otherText=other.get_text(), textBeforeSwitch=before_switch,
                  mutations=[dict(m, t=round(m['t'] - t0, 3)) for m in mutations], preedits=[dict(p, t=round(p['t'] - t0, 3)) for p in preedits],
                  selections=selections, traceCounts=dict(sorted(c.items())), captureRoute=capture, focus=focus_log, harnessWindow=window_id,
                  tray=tray_state, popoverWindow=popup, popover=popover, settingsWindow=settings_window, helpers={name: bool(shutil.which(name)) for name in ['xclip', 'xdotool']},
                  diagnosticErrors=diagnostic_errors, workerConfinement=confinement, windowHistory=window_history,
                  stopGesture=stop_gesture, recognitionFailure=recognition_failure,
                  engineSourceHashes={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob('voco_ibus_*.py')},
                  fixtureSha256=None if case in LAUNCH else hashlib.sha256(sound.read_bytes()).hexdigest(),
                  appSha256=app_hash,
                  modelSha256=hashlib.sha256(model.read_bytes()).hexdigest(),
                  boundary=' / '.join(boundary))
    (root / 'evidence/full-app.json').write_text(json.dumps(report, indent=2) + '\n')
    if trace_path.exists():
        shutil.copyfile(trace_path, root / 'evidence/full-app-trace.jsonl')
    try:
        screenshot('full-app.png')
    except Exception as error:
        print('Final screenshot failed: %s' % error)
    app.terminate()
    try:
        app.wait(timeout=5)
    except subprocess.TimeoutExpired:
        app.kill()
        app.wait()
    for helper in (logind, realtimekit, system_bus, modifier_grab, screensaver, locker):
        if helper is not None:
            helper.terminate()
            helper.wait(timeout=5)
    performance = root / 'state/voco/performance'
    if performance.exists():
        shutil.copytree(performance, root / 'evidence/performance', dirs_exist_ok=True)
    log.close()
    print(json.dumps(report, indent=2))

assert passed, 'Native application paste acceptance failed; inspect the retained evidence'
