"""VOCO's paste into real Linux applications on the private desktop.

Every case pastes with the one production chord through fixtures/focused-paste.py
and reads the result back from the application itself. On x11 with
VOCO_FIXTURE_PASTE_BINARY the keys are VOCO's own, through XTEST on the private
Xvfb, and more cases press keys as VOCO pastes, take the keyboard for a
moment, as a window manager does, copy as VOCO types, make xclip late to take a
selection, stop the application, end VOCO during a paste, change the Xvfb's
keyboard layout, turn on its Slow Keys and Bounce Keys and read each copy as
GNOME's and Cinnamon's window managers do. On gnome-wayland the
applications are clients of a nested GNOME Shell, whose private probe reports
their windows. Never run this on the owner desktop.
"""
import contextlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess
import sys
import time

root = Path(sys.argv[1]); home = root/'home'; out = root/'evidence'
platform = os.environ['VOCO_DELIVERY_PLATFORM']; wayland = platform == 'gnome-wayland'
# Test keys and screenshots use the private Xvfb, which has no authority file.
keyboard = {name: value for name, value in os.environ.items() if name != 'XAUTHORITY'}
keyboard['DISPLAY'] = os.environ['VOCO_DELIVERY_KEYBOARD_DISPLAY']
assert keyboard['DISPLAY'] == ':0' and os.environ['HOME'] == str(home)
if wayland:
    assert os.environ['WAYLAND_DISPLAY'] == 'voco-delivery'
else:
    assert os.environ['DISPLAY'] == ':0'
assert not any(Path(path).exists() for path in ('/dev/input', '/dev/snd'))
# Only production paste on Wayland types, through VOCO's real virtual keyboard
# or, with VOCO_FIXTURE_PANEL, the session's GNOME companion, where the null
# device stands in for /dev/uinput.
companion = bool(os.environ.get('VOCO_FIXTURE_PANEL'))
assert Path('/dev/uinput').is_char_device() == (wayland and bool(os.environ.get('VOCO_FIXTURE_PASTE_BINARY')))
assert not companion or os.path.samefile('/dev/uinput', '/dev/null')
fixtures = Path(__file__).with_name('fixtures')
results = []; processes = []; windows = []
HELD_BACK_TEST = 'a_modifier_that_goes_down_before_the_keys_gets_none_from_a_real_server'
UNREAD_TEST = 'what_a_real_server_tells_unasked_does_not_pile_up'
TYPED_TEST = 'what_the_person_types_during_a_paste_stays_as_typed_on_a_real_server'
WAKE_TEST = 'a_paste_wakes_the_apps_after_its_keys_on_a_real_server'
XWAYLAND_WAKE_TEST = 'an_app_is_woken_without_a_paste_through_a_real_server'
ENDING_TEST = 'a_voco_that_ends_in_a_paste_leaves_no_key_down_on_a_real_server'
KEY_FILTERS_TEST = 'a_whole_paste_outwaits_bounce_keys_and_names_slow_keys_on_a_real_server'
DISPLAY_TEST = 'a_program_on_voco_s_display_is_told_by_a_real_server'
ENDING_AMONG_PASTES_TEST = 'a_voco_that_ends_among_pastes_repeats_none_on_a_real_server'
NO_SHIFT_TEST = 'an_insert_without_shift_never_counts_as_typed_on_a_real_server'
SCREEN_TEST = 'only_a_window_under_the_pointer_gets_the_screens_keys_from_a_real_server'
LATE_COPY_TEST = 'a_late_clipboard_helper_holds_the_keys_back_on_a_real_server'
SHELL_MENU_TEST = 'panel::tests::a_menu_the_shell_opens_after_the_copy_gets_no_words_on_a_real_server'
LAYOUT_TESTS = ('the_shortcut_is_the_key_that_types_it_on_a_real_server',
                'the_shortcut_follows_a_change_of_layout_on_a_real_server',
                'a_shortcut_given_up_in_another_layout_leaves_no_key_held_on_a_real_server',
                'the_shortcut_keeps_its_key_until_it_gets_the_new_one_on_a_real_server',
                'the_shortcut_is_heard_while_another_program_has_the_keyboard_of_a_real_server',
                'the_shortcut_stays_where_the_person_types_it_as_words_go_out_on_a_real_server',
                'a_paste_is_shift_insert_whatever_a_shift_key_does_on_a_real_server',
                'an_option_on_the_persons_keyboard_alone_leaves_the_paste_on_a_real_server')
# Library tests that paste into a focused field, and what it must then hold.
LANDS_ONCE = {
    'Another program has the keyboard': (
        'x11_keyboard::tests::a_paste_waits_while_another_program_has_the_keyboard_of_a_real_server',
        'Typed after the switch.'),
    'A copy made while Control is down': (
        'x11_keyboard::tests::a_copy_under_a_held_control_never_lands_from_a_real_server',
        'Typed after the copy.'),
    'An app that hangs': (
        'insertion::tests::the_words_after_a_busy_apps_wait_until_it_takes_the_last_ones',
        'Typed while the app hung.'),
    'An app that hangs until Stop, and a copy meanwhile': (
        'insertion::tests::stop_copies_the_words_a_busy_app_never_took_whatever_was_copied_since',
        'No word is lost.'),
    'An app that hangs through a whole dictation, and a copy': (
        'insertion::tests::stop_puts_the_last_words_back_where_no_app_took_them',
        'All in one phrase.'),
}
TRAY_TEST = 'tests::on_x11_without_a_host_the_tray_is_there_while_something_shows_x11_icons'
SCREENSHOT = """import sys
import gi
gi.require_version('Gdk', '3.0')
from gi.repository import Gdk
Gdk.pixbuf_get_from_window(Gdk.get_default_root_window(), 0, 0, 1280, 900).savev(sys.argv[1], 'png', [], [])
"""
# A start menu with a search field, as Brisk Menu is: it keeps the keyboard and
# calls itself a menu, but it takes words. Prints them when it goes. It is busy
# for the time given when Insert reaches it.
SEARCH_MENU = """import signal, sys, time
import gi
gi.require_version('Gdk', '3.0')
gi.require_version('Gtk', '3.0')
from gi.repository import Gdk, GLib, Gtk
menu = Gtk.Window(type=Gtk.WindowType.POPUP, type_hint=Gdk.WindowTypeHint.POPUP_MENU)
search = Gtk.Entry(); menu.add(search); menu.show_all(); search.grab_focus()
search.connect('key-press-event', lambda _, event: event.keyval == Gdk.KEY_Insert and time.sleep(float(sys.argv[1])))
def grab(*_):
    taken = menu.get_display().get_default_seat().grab(menu.get_window(), Gdk.SeatCapabilities.ALL, True, None, None, None)
    return taken != Gdk.GrabStatus.SUCCESS
GLib.timeout_add(50, grab)
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)
Gtk.main(); print(search.get_text())
"""
# Reports as an xclip of later source without -debug does, which never says that
# it waits for request 1: VOCO can't tell a read from a question for the formats.
LATER_XCLIP = """#!/bin/sh
exec 3>&2
xclip "$@" 2>&1 >/dev/null 3>&- | sed -u '/selection request number 1$/d' >&3 3>&-
"""


def paste(text):
    subprocess.run(['/usr/bin/python3', str(fixtures/'focused-paste.py'), text], check=True, timeout=40)


def key(*keys):
    """Test-only keys that read the result back; delivery never sends these."""
    subprocess.run(['xdotool', 'key', '--clearmodifiers', *keys], env=keyboard, check=True, timeout=5)


def wait_for(read, expected, what, timeout=10):
    deadline = time.monotonic() + timeout
    while (value := read()) != expected:
        if time.monotonic() > deadline:
            raise AssertionError(f'{what}: expected {expected!r}, found {value!r}')
        time.sleep(.05)


def file_text(path):
    return path.read_text().rstrip('\n') if path.exists() else None


def saved(document):
    key('ctrl+s'); time.sleep(.1)
    return file_text(document)


def launch(name, args, stdout=None, env=None):
    log = (out/f'{name}.log').open('w')
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=stdout or log, stderr=log, bufsize=0, env=env)
    processes.append(process)
    return process


def shell_windows():
    reply = subprocess.run(['dbus-send', '--session', '--print-reply=literal', '--dest=org.gnome.Shell',
                            '/org/voco/PrivateShellProbe', 'org.voco.PrivateShellProbe.GetWindows'],
                           capture_output=True, text=True, check=True, timeout=5)
    return json.loads(reply.stdout)


def visible_windows():
    if wayland:
        return [window for window in shell_windows() if window['visible']]
    ids = subprocess.run(['xdotool', 'search', '--onlyvisible', '--name', '.*'], capture_output=True, text=True, timeout=5).stdout.split()
    return [window_title(id) for id in ids]


def window_title(window):
    if wayland:
        return next((item['title'] for item in shell_windows() if item['generation'] == window['generation']), None)
    return subprocess.run(['xdotool', 'getwindowname', window], capture_output=True, text=True, timeout=5).stdout.strip()


def focused_window(process, title):
    """The application's window once it has keyboard focus, or None."""
    if wayland:
        # GNOME Shell focuses each new window itself.
        matches = [window for window in visible_windows()
                   if (re.search(title, window['title'] or '') if title else window['pid'] == process.pid)]
        return matches[-1] if matches and matches[-1]['focused'] else None
    search = ['xdotool', 'search', '--onlyvisible', *(['--name', title] if title else ['--pid', str(process.pid)])]
    ids = subprocess.run(search, capture_output=True, text=True, timeout=5).stdout.split()
    if ids:
        # No window manager runs here, so focus the window directly.
        subprocess.run(['xdotool', 'windowfocus', '--sync', ids[-1]], check=True, timeout=5)
        return ids[-1]
    return None


def focus_window(process, title=None, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if window := focused_window(process, title):
            windows.append(window)
            return window
        time.sleep(.05)
    if process.poll() is not None:
        raise AssertionError(f'Application window unavailable: the application exited with status {process.returncode}')
    raise AssertionError(f'Application window unavailable; visible windows: {visible_windows()}')


def close_windows(first_window):
    if not wayland:
        for window in windows[first_window:]:
            subprocess.run(['xdotool', 'windowclose', window], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        return
    # The probe cannot close windows, so end every client that still shows one.
    # A new window takes focus only when no other window holds it.
    deadline = time.monotonic() + 5
    while (remaining := shell_windows()) and time.monotonic() < deadline:
        for pid in {window['pid'] for window in remaining if window['pid'] > 1}:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)
        time.sleep(.2)


def toolkit(kind):
    fixture = launch(kind, ['/usr/bin/python3', str(fixtures/'delivery-native.py'), kind], stdout=subprocess.PIPE)
    def ask(command='read'):
        fixture.stdin.write(command.encode() + b'\n')
        assert select.select([fixture.stdout], [], [], 5)[0], 'Fixture did not answer'
        return json.loads(fixture.stdout.readline())
    focus_window(fixture)
    wait_for(ask, {'focus': 'entry', 'entry': '', 'document': ''}, 'Entry focus')
    paste('Hello')
    wait_for(ask, {'focus': 'entry', 'entry': 'Hello', 'document': ''}, 'First chunk')
    paste(' Linux.')
    wait_for(ask, {'focus': 'entry', 'entry': 'Hello Linux.', 'document': ''}, 'Joined chunk')
    # The next chunk follows keyboard focus; a line break arrives as a space.
    wait_for(lambda: ask('document'), {'focus': 'document', 'entry': 'Hello Linux.', 'document': ''}, 'Document focus')
    paste('Another\nfield.')
    wait_for(ask, {'focus': 'document', 'entry': 'Hello Linux.', 'document': 'Another field.'}, 'Second field')


def real_server(test, **env):
    """Runs one of the library's real-server tests on the private Xvfb."""
    ran = subprocess.run([os.environ['VOCO_FIXTURE_PASTE_BINARY'], '--ignored', '--exact', test],
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30, env={**os.environ, **env})
    # libtest also exits 0 when its filter matches nothing.
    assert ran.returncode == 0 and 'test result: ok. 1 passed' in ran.stdout, ran.stdout + ran.stderr


def x11_test(name, module='x11_keyboard'):
    """One of VOCO's ignored tests, by default of x11_keyboard.rs."""
    real_server(f'{module}::tests::{name}')


def keyboard_layouts():
    """VOCO's X11 shortcut and paste keys in the layouts a person can choose. No field needs the focus."""
    try:
        for name in LAYOUT_TESTS:
            x11_test(name)
    finally:
        subprocess.run(['setxkbmap', '-option', '', '-layout', 'us'], env=keyboard, check=True, timeout=5)


def lands_once(test, words, manager=None):
    """The library's test pastes into a GTK field, which must end up with exactly `words`."""
    if manager:
        reader = launch('window-manager', ['/usr/bin/python3', str(fixtures/'x11-window-manager.py'), manager],
                        stdout=subprocess.PIPE)
        assert reader.stdout.readline() == b'ready\n', 'The window manager did not start'
    fixture = launch('gtk3', ['/usr/bin/python3', str(fixtures/'delivery-native.py'), 'gtk3'], stdout=subprocess.PIPE)
    def ask():
        fixture.stdin.write(b'read\n')
        assert select.select([fixture.stdout], [], [], 5)[0], 'Fixture did not answer'
        return json.loads(fixture.stdout.readline())
    focus_window(fixture)
    wait_for(ask, {'focus': 'entry', 'entry': '', 'document': ''}, 'Entry focus')
    real_server(test, VOCO_FIXTURE_BUSY_APP=str(fixture.pid))
    landed = {'focus': 'entry', 'entry': words, 'document': ''}
    wait_for(ask, landed, 'The words')
    time.sleep(.3)
    assert ask() == landed, 'Something landed after the words'


def modifier_before_keys():
    """A modifier that goes down just before VOCO's keys holds them back, and the words land once it is up."""
    fixture = launch('gtk3', ['/usr/bin/python3', str(fixtures/'delivery-native.py'), 'gtk3'], stdout=subprocess.PIPE)
    def ask(command='read'):
        fixture.stdin.write(command.encode() + b'\n')
        assert select.select([fixture.stdout], [], [], 5)[0], 'Fixture did not answer'
        return json.loads(fixture.stdout.readline())
    focus_window(fixture)
    empty = {'focus': 'entry', 'entry': '', 'document': ''}
    wait_for(ask, empty, 'Entry focus')
    # Something to paste, so an Insert that went out would show in the field.
    for selection in ('clipboard', 'primary'):
        subprocess.run(['xclip', '-selection', selection, '-in'], input=b'never typed', stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=5)
    x11_test(HELD_BACK_TEST)
    x11_test(UNREAD_TEST)
    x11_test(SCREEN_TEST)
    time.sleep(.3)
    assert ask() == empty, 'A key reached the field though VOCO held its paste back'
    paste('Typed once.')
    wait_for(ask, {'focus': 'entry', 'entry': 'Typed once.', 'document': ''}, 'The words after the modifier came up')


def menu_open(shortcut, held_back, look):
    """While a menu has the keyboard, VOCO types nothing. It types the words once the menu closes, or gives up."""
    fixture = launch('gtk3', ['/usr/bin/python3', str(fixtures/'delivery-native.py'), 'gtk3'], stdout=subprocess.PIPE)
    def ask():
        fixture.stdin.write(b'read\n')
        assert select.select([fixture.stdout], [], [], 5)[0], 'Fixture did not answer'
        return json.loads(fixture.stdout.readline())['entry']
    focus_window(fixture)
    wait_for(ask, '', 'Entry')
    def menu():
        key(shortcut); time.sleep(.5)
    def start(text):
        return subprocess.Popen(['/usr/bin/python3', str(fixtures/'focused-paste.py'), text], stderr=subprocess.PIPE, text=True)
    menu(); pasting = start('Typed after the menu.'); time.sleep(look)
    assert ask() == '' and pasting.poll() is None, 'A paste must wait while the menu is open'
    key('Escape')
    assert pasting.wait(timeout=20) == 0, pasting.stderr.read()
    wait_for(ask, 'Typed after the menu.', 'The words after the menu closed')
    menu(); _, error = start('Never typed.').communicate(timeout=20)
    key('Escape'); time.sleep(.5)
    assert f'held_back: Some({held_back})' in error, f'The paste must say that it waits: {error}'
    assert ask() == 'Typed after the menu.', 'A paste that was held back must type nothing'


def app_menu_open():
    """An app's own menu, with a clipboard manager that reads each copy and so looks like an app that took it."""
    launch('clipboard-manager', ['/usr/bin/python3', str(fixtures/'clipboard-manager.py')])
    menu_open('shift+F10', 'Menu', 1)
    for busy in ('0', '.7'):
        menu = launch('search-menu', ['/usr/bin/python3', '-c', SEARCH_MENU, busy], stdout=subprocess.PIPE); time.sleep(1)
        paste('Typed in the menu.')
        menu.terminate()
        typed = menu.communicate(timeout=5)[0].decode()
        assert typed == 'Typed in the menu.\n', f'A search field that is busy for {busy} s holds {typed!r}'


def with_later_xclip(run):
    helpers = home/'later-xclip'; helpers.mkdir()
    (helpers/'xclip').write_text(LATER_XCLIP.replace('xclip "', f'{shutil.which("xclip")} "')); (helpers/'xclip').chmod(0o755)
    path = os.environ['PATH']; os.environ['PATH'] = f'{helpers}:{path}'
    try:
        run()
    finally:
        os.environ['PATH'] = path


def text_editor():
    document = home/'text-editor.txt'; document.write_text('')
    editor = launch('text-editor', ['gnome-text-editor', '--standalone', str(document)])
    focus_window(editor)
    time.sleep(1)  # GNOME Text Editor has no readiness signal for its opened document.
    for text, expected in (('Hello', 'Hello'), (' Linux.', 'Hello Linux.')):
        paste(text)
        wait_for(lambda: saved(document), expected, 'Saved document')


def bash(name, terminal):
    # Bash records each prompt and, on test-only Ctrl+T, its unsubmitted line.
    work = home/name; work.mkdir()
    prompts = work/'prompts'; line = work/'line'
    prompt_count = lambda: prompts.read_text().count('\n') if prompts.exists() else 0
    (work/'bashrc').write_text(f"""PS1='$ '
PROMPT_COMMAND='echo >> {prompts}'
bind -x '"\\C-t": printf %s "$READLINE_LINE" > {line}'
""")
    shell = launch(name, [*terminal, '/bin/bash', '--noprofile', '--rcfile', str(work/'bashrc')])
    focus_window(shell, title=name)
    wait_for(prompt_count, 1, 'Bash prompt')
    def typed():
        key('ctrl+t'); time.sleep(.1)
        return file_text(line)
    # Bash can print its prompt before the terminal window takes keys.
    wait_for(typed, '', 'Terminal keyboard input')
    # Ghostty applies its key bindings about a second after its window takes
    # keys; until then Shift+Insert reaches Bash as an unbound escape sequence.
    time.sleep(1)
    for text, expected in (('hello', 'hello'), (' linux', 'hello linux')):
        paste(text)
        wait_for(typed, expected, 'Bash command line')
    assert prompt_count() == 1, 'The paste submitted a command'


def nano(name, terminal):
    document = home/'nano.txt'; document.write_text('')
    editor = launch(name, [*terminal, '/usr/bin/nano', '--ignorerc', '--locking', str(document)])
    focus_window(editor, title=name)
    # nano writes its lock file after it takes over terminal input.
    wait_for(home.joinpath('.nano.txt.swp').exists, True, 'nano startup')
    for text, expected in (('hello', 'hello'), (' linux', 'hello linux')):
        paste(text)
        wait_for(lambda: saved(document), expected, 'Saved nano buffer')


def gnome_terminal(name):
    return ['gnome-terminal', '--wait', f'--title={name}', '--']


def firefox():
    profile = home/'firefox'; profile.mkdir()
    (profile/'user.js').write_text('user_pref("browser.shell.checkDefaultBrowser", false);\n'
                                   'user_pref("browser.startup.homepage_override.mstone", "ignore");\n'
                                   'user_pref("browser.aboutwelcome.enabled", false);\n'
                                   'user_pref("toolkit.telemetry.reportingpolicy.firstRun", false);\n'
                                   'user_pref("datareporting.policy.dataSubmissionEnabled", false);\n'
                                   'user_pref("datareporting.policy.firstRunURL", "");\n')
    # The page mirrors its field into the window title for readback. Firefox
    # blocks top-level data: URLs, so it loads a local file.
    page = home/'firefox.html'
    page.write_text('<title>[]</title><textarea autofocus oninput="document.title=\'[\'+this.value+\']\'"></textarea>')
    browser = launch('firefox', [os.environ['VOCO_FIREFOX_BINARY'], '--no-remote', '--profile', str(profile), page.as_uri()],
                     env={**os.environ, 'MOZ_CRASHREPORTER_DISABLE': '1', **({'MOZ_ENABLE_WAYLAND': '1'} if wayland else {})})
    # A fresh hosted runner reads its preinstalled Firefox from a cold disk; the
    # first start there took up to 26 seconds to show the page.
    window = focus_window(browser, title=r'^\[\]', timeout=60)
    def title():
        match = re.match(r'\[(.*)\]', window_title(window) or '')
        return match and match.group(1)
    for text, expected in (('Hello', 'Hello'), (' Firefox.', 'Hello Firefox.')):
        paste(text)
        wait_for(title, expected, 'Firefox field')


def vscode():
    profile = home/'vscode'; (profile/'User').mkdir(parents=True)
    (profile/'User/settings.json').write_text(json.dumps({'workbench.startupEditor': 'none', 'update.mode': 'none',
                                                         'security.workspace.trust.enabled': False,
                                                         'chat.disableAIFeatures': True}))
    # Sign-in and welcome pages must not open a browser window over the editor.
    stubs = home/'vscode-bin'; stubs.mkdir()
    (stubs/'xdg-open').write_text('#!/bin/sh\nexit 0\n'); (stubs/'xdg-open').chmod(0o755)
    document = home/'vscode.txt'; document.write_text('')
    editor = launch('vscode', [os.environ['VOCO_VSCODE_BINARY'], '--no-sandbox', '--disable-gpu', '--password-store=basic',
                               *(['--ozone-platform=wayland'] if wayland else []),
                               f'--user-data-dir={profile}', f'--extensions-dir={profile/"extensions"}', '--new-window', str(document)],
                    env={**os.environ, 'PATH': f'{stubs}:{os.environ["PATH"]}'})
    focus_window(editor, title=r'vscode\.txt')
    time.sleep(2)  # The window title appears before the editor accepts input.
    for text, expected in (('Hello', 'Hello'), (' Linux.', 'Hello Linux.')):
        paste(text)
        wait_for(lambda: saved(document), expected, 'Saved editor')


def trial(name, run, requires=None):
    if os.environ.get('VOCO_APP_CASE') and os.environ['VOCO_APP_CASE'] not in name:
        return
    item = {'name': name, 'status': 'unavailable'}
    results.append(item)
    if requires and not os.environ.get(requires):
        item['detail'] = f'Set {requires} to run this case.'
        print(json.dumps(item), flush=True)
        return
    first_window = len(windows); first_process = len(processes)
    try:
        run()
        item['status'] = 'passed'
    except Exception as error:
        item.update(status='failed', error=str(error))
        # The Xvfb root also shows the nested Shell on gnome-wayland.
        png = out/(re.sub(r'\W+', '-', name).strip('-').lower() + '.png')
        with contextlib.suppress(subprocess.SubprocessError):
            subprocess.run(['/usr/bin/python3', '-c', SCREENSHOT, str(png)], env={**keyboard, 'GDK_BACKEND': 'x11'}, timeout=20)
    finally:
        close_windows(first_window)
        for process in processes[first_process:]:
            if process.poll() is None: process.terminate()
    print(json.dumps(item), flush=True)


try:
    for kind in ('gtk3', 'gtk4', 'webkit'):
        trial(f'{kind} native fields', lambda kind=kind: toolkit(kind))
    if not wayland:
        trial("A modifier pressed just before VOCO's keys", modifier_before_keys, 'VOCO_FIXTURE_PASTE_BINARY')
        trial('Keys typed during pastes', lambda: x11_test(TYPED_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
        trial('What the server sends after the keys', lambda: x11_test(WAKE_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
        trial("What wakes XWayland's apps", lambda: x11_test(XWAYLAND_WAKE_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
        trial('VOCO ends during a paste', lambda: x11_test(ENDING_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
        trial('VOCO ends among pastes', lambda: x11_test(ENDING_AMONG_PASTES_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
        trial('A Shift that another program left down', lambda: x11_test(NO_SHIFT_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
        trial('An xclip late to take a selection', lambda: x11_test(LATE_COPY_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
        trial('Keyboard layouts', keyboard_layouts, 'VOCO_FIXTURE_PASTE_BINARY')
        trial('Slow Keys and Bounce Keys', lambda: x11_test(KEY_FILTERS_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
        for name, (test, words) in LANDS_ONCE.items():
            trial(name, lambda test=test, words=words: lands_once(test, words), 'VOCO_FIXTURE_PASTE_BINARY')
        # These window managers read each copy, and that is no app's read.
        for manager in ('GNOME Shell', 'Mutter (Muffin)'):
            test, words = LANDS_ONCE['An app that hangs']
            trial(f'An app that hangs under {manager}',
                  lambda test=test, words=words, manager=manager: lands_once(test, words, manager),
                  'VOCO_FIXTURE_PASTE_BINARY')
        trial("A program on VOCO's display", lambda: x11_test(DISPLAY_TEST, 'locker_processes'), 'VOCO_FIXTURE_PASTE_BINARY')
        trial('A tray of X11 icons', lambda: real_server(TRAY_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
        trial("An app's menu is open", app_menu_open, 'VOCO_FIXTURE_PASTE_BINARY')
        trial("An app's menu is open, with a later xclip", lambda: with_later_xclip(app_menu_open), 'VOCO_FIXTURE_PASTE_BINARY')
        trial("GNOME opens a menu after the copy", lambda: real_server(SHELL_MENU_TEST), 'VOCO_FIXTURE_PASTE_BINARY')
    if companion:
        # The calendar and notifications, as the clock opens them.
        trial("GNOME's own menu is open", lambda: menu_open('super+v', 'Shell', 1.5))
    trial('GNOME Text Editor', text_editor)
    trial('GNOME Terminal / Bash', lambda: bash('VOCO-bash-fixture', gnome_terminal('VOCO-bash-fixture')))
    trial('GNOME Terminal / nano', lambda: nano('VOCO-nano-fixture', gnome_terminal('VOCO-nano-fixture')))
    trial('Ghostty / Bash', lambda: bash('VOCO-ghostty-fixture', [
        os.environ['VOCO_GHOSTTY_BINARY'], '--gtk-single-instance=false', '--shell-integration=none',
        '--title=VOCO-ghostty-fixture', '-e']), 'VOCO_GHOSTTY_BINARY')
    trial('Firefox page field', firefox, 'VOCO_FIREFOX_BINARY')
    trial('VS Code editor', vscode, 'VOCO_VSCODE_BINARY')
finally:
    paste_mode = 'production' if os.environ.get('VOCO_FIXTURE_PASTE_BINARY') else 'replica'
    (out/'results.json').write_text(json.dumps({'platform': platform, 'paste': paste_mode,
        'keys': 'companion' if companion else 'xdotool' if paste_mode == 'replica' else 'uinput' if wayland else 'xtest',
        'results': results}, indent=2) + '\n')
    for process in processes:
        if process.poll() is None: process.terminate()
statuses = [item['status'] for item in results]
sys.exit(0 if 'passed' in statuses and 'failed' not in statuses else 1)
