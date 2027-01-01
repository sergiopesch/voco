#!/usr/bin/python3
"""Real GNOME actors with a synthetic, transcript-free panel protocol fixture."""
import json
import os
from pathlib import Path
import re
import subprocess
import shutil
import statistics
import sys
import threading
import time
import gi
gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib
root = Path(sys.argv[1]); evidence = root / 'evidence'
# bridge skips the synthetic cases and checks only the app's tray bridge.
suite = os.environ['VOCO_PANEL_SUITE']; assert suite in ('full', 'bridge'), suite
shell_version = subprocess.check_output(['gnome-shell', '--version'], text=True).split()[-1]
report = {'passed': False, 'suite': suite, 'scope': f'GNOME {shell_version.split(".")[0]} headless Wayland, ' +
          ('synthetic app service' if suite == 'full' else "the app's tray bridge, without the synthetic cases"),
          'shellVersion': shell_version, 'states': {}}
state = dict(version=1, token='1:1', stopSession='1:1', status='idle', description='Ready', canStop=False, canOpen=True, level=0)
actions = []; attached = []; detached = []; fail_next = []; stalled = []; stall_state = []
# The companion's pending NextRequest calls, and what it reports back (AGENTS.md, Delivery).
requests = []; reports = []; queued = []; unknown = []
reservations = []; held = []; hold_reservation = []; fail_reservation = []
# The calls of a VOCO that stands still, as on a busy computer, until it goes on.
standing_still = []; waiting = []
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
# The synthetic service serves the app's own interface, so it can't drift from panel.rs.
panel_rs = (Path(__file__).resolve().parents[1] / 'apps/desktop/src-tauri/src/panel.rs').read_text()
xml = re.search(r'const XML: &str = r#"(.*?)"#;', panel_rs, re.S).group(1)
SUPPORTED = ('<Super>x', '<Alt>d', '<Alt><Shift>d')
def snapshot():
    return json.dumps(state)
def give(kind, request_id=0):
    # As panel.rs: the newest pending NextRequest, the current attachment's,
    # takes the work, or the next call does; changes coalesce.
    if requests:
        invocation = requests.pop()
        while requests: requests.pop().return_value(GLib.Variant('(su)', ('idle', 0)))
        invocation.return_value(GLib.Variant('(su)', (kind, request_id)))
    elif kind not in queued: queued.append(kind)
def changed():
    # VOCO tells the companion of a change through its pending call (AGENTS.md).
    give('changed')
def go_on():
    standing_still.clear()
    while waiting: method(*waiting.pop(0))
def method(connection, sender, path, interface, name, params, invocation):
    if standing_still:
        waiting.append((connection, sender, path, interface, name, params, invocation))
    elif name == 'Attach':
        attached.append(sender); invocation.return_value(GLib.Variant('(b)', (True,)))
    elif name == 'GetState':
        if stall_state:
            stalled.append(invocation); return
        if fail_next:
            fail_next.pop(); invocation.return_dbus_error('org.voco.TestUnavailable', 'Synthetic transient failure')
        else: invocation.return_value(GLib.Variant('(s)', (snapshot(),)))
    elif name == 'ReserveShortcut':
        if hold_reservation:
            held.append(invocation); return
        if fail_reservation:
            fail_reservation.pop(); invocation.return_dbus_error('org.voco.TestUnavailable', 'Synthetic transient failure'); return
        accelerator = params.unpack()[0]
        accepted = accelerator in SUPPORTED and accelerator == state.get('shortcutAccelerator')
        reservations.append((time.monotonic(), accelerator, accepted))
        invocation.return_value(GLib.Variant('(b)', (accepted,)))
    elif name == 'Action':
        action, token = params.unpack()
        # A consumed chord is the plain toggle; the native app decides Start or Stop.
        accepted = (action == 'shortcut' and token == '') or (action == 'stop' and state['canStop'] and token == state['stopSession']) or (action in ('open','settings','review') and state['canOpen'] and token == state['token']) or (action == 'quit' and state.get('canQuit') and token == state['token'])
        if accepted: actions.append((action, token))
        invocation.return_value(GLib.Variant('(b)', (accepted,)))
    elif name == 'Detach':
        detached.append(sender); invocation.return_value(None)
    elif name == 'NextRequest':
        if queued: invocation.return_value(GLib.Variant('(su)', (queued.pop(0), 0)))
        else: requests.append(invocation)
    elif name in ('ShellHasKeyboard', 'NoWindow') and unknown:
        # As from a VOCO without this method.
        invocation.return_dbus_error('org.freedesktop.DBus.Error.UnknownMethod', 'No such method')
    elif name in ('PasteDone', 'PasteRefused', 'ModifiersState', 'ShellHasKeyboard', 'NoWindow'):
        reports.append((name, params.unpack())); invocation.return_value(None)
registration = bus.register_object('/com/sergiopesch/voco/Panel', Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0], method, None, None)
owner = Gio.bus_own_name_on_connection(bus, 'com.sergiopesch.voco.Panel', Gio.BusNameOwnerFlags.NONE, None, None)
def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while GLib.MainContext.default().pending(): GLib.MainContext.default().iteration(False)
        time.sleep(.005)
def call(method, params=None):
    return bus.call_sync('org.gnome.Shell', '/org/voco/PanelProbe', 'org.voco.PanelProbe', method, params, None, Gio.DBusCallFlags.NONE, 1500, None)
def inspect(): return json.loads(call('Inspect').unpack()[0])
def screenshot(name):
    # No host window to capture; the probe renders the same stage areas.
    for prefix, height in (('', 600), ('panel-', 32)):
        bus.call_sync('org.gnome.Shell', '/org/voco/PanelProbe', 'org.voco.PanelProbe', 'Screenshot',
            GLib.Variant('(siiii)', (str(evidence / (prefix+name+'.png')), 0, 0, 800, height)),
            None, Gio.DBusCallFlags.NONE, 5000, None)
def start_shell():
    global shell
    # With XWayland, which the Paste checks type under. It must run from the
    # Shell's start: after a Shell restart, no key reached an XWayland client.
    Path('/tmp/.X11-unix').mkdir(mode=0o1777, exist_ok=True); os.chmod('/tmp/.X11-unix', 0o1777)
    # Headless, the Shell reads keys and pointer as in a real session, input
    # method included. The checks' geometry is the virtual monitor's 800x600.
    shell = subprocess.Popen(['gnome-shell','--headless','--virtual-monitor','800x600','--wayland','--force-animations','--wayland-display=voco-panel-test'], stdout=log,stderr=subprocess.STDOUT)
    # A busy runner has taken 16 seconds to start the Shell, so the checks'
    # own time starts once the probe answers.
    deadline = time.monotonic() + 60
    while True:
        pump(.1)
        try: inspect(); return
        except GLib.Error: pass
        assert shell.poll() is None, 'The Shell exited while starting'
        assert time.monotonic() < deadline, 'The Shell did not start'
class RemoteInput:
    """Real compositor input through Mutter's RemoteDesktop API, the path GNOME Remote Desktop uses."""
    # Evdev key and button codes.
    KEYS = {'alt': 56, 'Alt_L': 56, 'Alt_R': 100, 'shift': 42, 'Shift_L': 42, 'Shift_R': 54,
            'Control_L': 29, 'Control_R': 97, 'Super_L': 125, 'Super_R': 126, 'super': 125, 'd': 32, 'x': 45, 'space': 57,
            'Menu': 127, 'F10': 68, 'F2': 60, 'F7': 65, 'Escape': 1}
    BUTTONS = {1: 0x110, 2: 0x112, 3: 0x111}
    def __init__(self):
        self.path = bus.call_sync('org.gnome.Mutter.RemoteDesktop', '/org/gnome/Mutter/RemoteDesktop',
            'org.gnome.Mutter.RemoteDesktop', 'CreateSession', None, GLib.VariantType('(o)'),
            Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        # While the session runs, GNOME shows its screen-sharing indicator to the
        # right of the companion, as it would for any remote desktop client.
        self.session('Start')
        # Mutter adds the session's keyboard at its first key press, which a
        # Wayland client focused before then never receives. A lone Shift tap,
        # which nothing binds, gives the seat its keyboard before any client.
        self.keys('key', 'Shift_L')
        # Absolute motion needs a ScreenCast stream, and a stream needs PipeWire.
        # Relative motion stops at the monitor's edges, so the bottom-right
        # corner, where no pointer barrier sits, is an exact origin.
        self.position = None
        self.move(799, 599, (1e5, 1e5))
    def session(self, method, params=None):
        bus.call_sync('org.gnome.Mutter.RemoteDesktop', self.path, 'org.gnome.Mutter.RemoteDesktop.Session',
            method, params, None, Gio.DBusCallFlags.NONE, 1500, None)
    def move(self, x, y, delta=None):
        delta = delta or (x - self.position[0], y - self.position[1])
        self.session('NotifyPointerMotionRelative', GLib.Variant('(dd)', delta))
        deadline = time.monotonic() + 1
        while (reached := call('Pointer').unpack()[0]) != [x, y] and time.monotonic() < deadline: time.sleep(.005)
        assert reached == [x, y], {'pointer': reached, 'target': (x, y)}
        self.position = (x, y)
    def click(self, button, states=(True, False)):
        for pressed in states:
            self.session('NotifyPointerButton', GLib.Variant('(ib)', (self.BUTTONS[button], pressed)))
    def keys(self, *args):
        # The subset of xdotool's key, keydown and keyup syntax the checks use.
        for arg in args:
            if arg in ('key', 'keydown', 'keyup'):
                command = arg; continue
            codes = [self.KEYS[name] for name in arg.split('+')]
            if command != 'keyup':
                for code in codes: self.session('NotifyKeyboardKeycode', GLib.Variant('(ub)', (code, True)))
            if command != 'keydown':
                for code in reversed(codes): self.session('NotifyKeyboardKeycode', GLib.Variant('(ub)', (code, False)))
shell = None; system = None; app = None
try:
    system_address = 'unix:path=' + str(root / 'runtime/system-test-bus')
    system = subprocess.Popen(['dbus-daemon','--session','--nofork','--address='+system_address], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.environ['DBUS_SYSTEM_BUS_ADDRESS'] = system_address
    installed_mode = (root / 'panel-payload').exists()
    enabled = ['ubuntu-appindicators@ubuntu.com', 'voco-panel-probe@test.invalid']
    if not installed_mode: enabled.append('voco-panel@sergiopesch.com')
    settings = [('org.gnome.shell','enabled-extensions',str(enabled)),('org.gnome.shell','disable-user-extensions','false'),('org.gnome.desktop.interface','enable-animations','true')]
    # Some distributions, Fedora among them, open GNOME's first-login tour as a
    # modal dialog over the panel.
    settings.append(('org.gnome.shell','welcome-dialog-last-shown-version',shell_version))
    # A headless Shell starts its pointer on the hot corner, where relative
    # motion presses the corner's barriers and could open the overview.
    settings.append(('org.gnome.desktop.interface','enable-hot-corners','false'))
    for schema,key,value in settings:
        subprocess.run(['gsettings','set',schema,key,value],check=True)
    log = (evidence / 'shell.log').open('w')
    start_shell()
    if installed_mode:
        missing = subprocess.run([str(root/'voco'), '--check-panel'], capture_output=True, text=True, timeout=6)
        assert missing.returncode == 2 and 'missing' in missing.stdout, missing
        before = subprocess.check_output(['gsettings','get','org.gnome.shell','enabled-extensions'],text=True)
        shutil.copytree(root/'panel-payload', Path('/usr/share/gnome-shell/extensions/voco-panel@sergiopesch.com'))
        checked = subprocess.run([str(root/'voco'), '--check-panel'], capture_output=True, text=True, timeout=6)
        assert checked.returncode == 2 and 'Enable' in checked.stdout, checked
        assert subprocess.check_output(['gsettings','get','org.gnome.shell','enabled-extensions'],text=True) == before
        setup = subprocess.run([str(root/'voco'), '--setup-panel'], capture_output=True, text=True, timeout=6)
        report['freshPanelSetup'] = {'missing':missing.stdout, 'check':checked.stdout, 'setup':setup.stdout, 'code':setup.returncode}
        assert setup.returncode == 2 and 'Sign out' in setup.stdout, setup
        enabled_after = subprocess.check_output(['gsettings','get','org.gnome.shell','enabled-extensions'],text=True)
        assert all(uuid in enabled_after for uuid in [*enabled, 'voco-panel@sergiopesch.com'])
        # Load the previous metadata version, then replace files as an in-place
        # package upgrade would. GetExtensionInfo must describe loaded code.
        metadata_path = Path('/usr/share/gnome-shell/extensions/voco-panel@sergiopesch.com/metadata.json')
        current_metadata = json.loads(metadata_path.read_text())
        previous_metadata = {**current_metadata, 'version-name': str(int(current_metadata['version-name']) - 1)}
        metadata_path.write_text(json.dumps(previous_metadata))
        shell.terminate(); shell.wait(timeout=10); pump(.5)
        start_shell()
        for _ in range(150):
            pump(.1)
            try:
                if inspect()['indicator']['visible']: break
            except (GLib.Error, TypeError): pass
        else: raise AssertionError('Previous-version companion did not load')
        metadata_path.write_text(json.dumps(current_metadata))
        upgraded = subprocess.run([str(root/'voco'), '--check-panel'], capture_output=True, text=True, timeout=6)
        assert upgraded.returncode == 2 and 'sign out' in upgraded.stdout.lower(), upgraded
        report['freshPanelSetup']['loadedOldVersionAfterUpgrade'] = upgraded.stdout
        # Recreate the isolated shell session only, as the installer instructs.
        shell.terminate(); shell.wait(timeout=10); pump(.5)
        start_shell()
    for _ in range(150):
        pump(.1)
        try:
            data=inspect()
            if data['indicator'] and data['indicator']['visible']: break
        except GLib.Error: pass
    else: raise AssertionError('Panel did not attach')
    pump(5); call('Overview'); pump(1)
    if installed_mode:
        checked = subprocess.run([str(root/'voco'), '--check-panel'], capture_output=True, text=True, timeout=6)
        assert checked.returncode == 0 and 'active' in checked.stdout, checked
        report['freshPanelSetup']['afterSessionRestart'] = checked.stdout
    def native_bridge():
        # The real app takes over com.sergiopesch.voco.Panel from the synthetic service.
        global owner, app
        Gio.bus_unown_name(owner); owner=None; pump(.3)
        assert not inspect()['indicator']['visible'], 'The synthetic service stayed attached'
        # Startup clears the icons an earlier VOCO left; a second launch never touches them.
        stale = root / 'runtime/voco/tray-1-0'
        stale.parent.mkdir(mode=0o700, exist_ok=True); stale.mkdir(mode=0o700)
        (stale / 'ready.png').write_bytes(b'')
        app_log = (evidence / 'app.log').open('w')
        app_env = {**os.environ, 'WAYLAND_DISPLAY':'voco-panel-test', 'GDK_BACKEND':'wayland',
            'WEBKIT_DISABLE_COMPOSITING_MODE':'1', 'VOCO_HOTKEY_TRACE':'1'}
        app = subprocess.Popen([str(root / 'voco')], env=app_env, stdout=app_log, stderr=subprocess.STDOUT)
        for _ in range(150):
            pump(.1)
            assert app.poll() is None, 'Application exited during bridge startup'
            if inspect()['indicator']['visible']: break
        else: raise AssertionError('Native application bridge did not attach')
        assert not stale.exists(), 'Startup kept the icons an earlier VOCO left behind'
        report['staleTrayIconsRemoved'] = True
        native = json.loads(call('NativeState').unpack()[0])
        assert native['version'] == 1 and not native['canStop'], native
        # Only a companion from before v17 read the Stop-only fields. A new
        # setup's shortcut is Super+X.
        assert native.get('shortcutAccelerator') == '<Super>x', native
        assert 'stopAccelerator' not in native and 'stopShortcutToken' not in native, native
        report['nativeBridgeState'] = native
        try:
            bus.call_sync('com.sergiopesch.voco.Panel','/com/sergiopesch/voco/Panel','com.sergiopesch.voco.Panel1','GetState',None,None,Gio.DBusCallFlags.NONE,1500,None)
            raise AssertionError('Unattached client read native panel state')
        except GLib.Error as error:
            assert 'NotAttached' in str(error), error
        report['unattachedClientRejected'] = True
        for name, params in (('ReserveShortcut', GLib.Variant('(s)', ('<Alt>d',))),
                             ('Action', GLib.Variant('(ss)', ('shortcut', '')))):
            try:
                bus.call_sync('com.sergiopesch.voco.Panel','/com/sergiopesch/voco/Panel','com.sergiopesch.voco.Panel1',name,params,None,Gio.DBusCallFlags.NONE,1500,None)
                raise AssertionError(f'Unattached client called {name}')
            except GLib.Error as error:
                assert 'NotAttached' in str(error), error
        report['unattachedShortcutReservationRejected'] = True
        attach = bus.call_sync('com.sergiopesch.voco.Panel','/com/sergiopesch/voco/Panel','com.sergiopesch.voco.Panel1','Attach',None,None,Gio.DBusCallFlags.NONE,1500,None).unpack()[0]
        assert attach is False
        report['nonShellAttachRejected'] = True
        screenshot('native-bridge')
        # The Shell keeps its grab while VOCO's window loads again, and renews the
        # reservation only once a second. A press as soon as the page takes
        # toggles must reach VOCO all the same.
        trace = root / 'state/voco/hotkey-trace.jsonl'
        def traced(event, seen):
            events = [json.loads(line) for line in trace.read_text().splitlines()[seen:]]
            return [entry['backend_used'] for entry in events if entry['event'] == event]
        presses = []
        for _ in range(3):
            seen = len(trace.read_text().splitlines())
            subprocess.run(['pkill', '-KILL', '-x', 'WebKitWebProces'], check=True)
            for _ in range(500):
                pump(.02)
                if traced('frontend_hotkey_handler_ready', seen): break
            else: raise AssertionError('The window did not load again')
            keys('key', 'super+x'); pump(1.5)
            presses.append(traced('eval_toggle_entered', seen))
        assert presses == [['gnome_panel']] * 3, presses
        report['shortcutHeldAcrossReloads'] = True
        values = bus.call_sync('org.kde.StatusNotifierWatcher','/StatusNotifierWatcher',
            'org.freedesktop.DBus.Properties','Get',GLib.Variant('(ss)',
            ('org.kde.StatusNotifierWatcher','RegisteredStatusNotifierItems')),None,Gio.DBusCallFlags.NONE,1500,None).unpack()[0]
        assert len(values) == 1, values
        identifier = values[0]
        if '@/' in identifier: service, item_path = identifier.split('@',1)
        elif '/' in identifier:
            service, item_path = identifier.split('/',1); item_path = '/' + item_path
        else: service, item_path = identifier, '/StatusNotifierItem'
        def tray_status():
            return bus.call_sync(service,item_path,'org.freedesktop.DBus.Properties','Get',
                GLib.Variant('(ss)',('org.kde.StatusNotifierItem','Status')),None,Gio.DBusCallFlags.NONE,1500,None).unpack()[0]
        assert tray_status() == 'Passive', tray_status()
        subprocess.run(['gnome-extensions','disable','voco-panel@sergiopesch.com'],check=True)
        pump(.4)
        assert tray_status() == 'Active', tray_status()
        report['nativeTrayRestoredOnDisable'] = True
        def tray_property(name):
            return bus.call_sync(service,item_path,'org.freedesktop.DBus.Properties','Get',
                GLib.Variant('(ss)',('org.kde.StatusNotifierItem',name)),None,Gio.DBusCallFlags.NONE,1500,None).unpack()[0]
        report['fallbackLabel'] = tray_property('XAyatanaLabel')
        # Only startup and setup problems carry a label; Ready and dictating share the bare icon.
        assert report['fallbackLabel'] in ['', 'Starting VOCO', 'Check setup']
        # The icon is exported by name in its own folder, which swaybar needs.
        icon_name = tray_property('IconName')
        assert icon_name and '/' not in icon_name and not icon_name.endswith('.png'), icon_name
        old_icon = Path(tray_property('IconThemePath')) / (icon_name + '.png')
        assert old_icon.exists(), old_icon
        pump(2)
        assert old_icon.exists(), 'Advertised icon deleted while delayed reader still needs it'
        icon_files = list(old_icon.parent.glob('*.png'))
        assert len(icon_files) == 68, icon_files  # three states, 64 meter frames, library initial image
        gi.require_version('GdkPixbuf','2.0')
        from gi.repository import GdkPixbuf
        for icon in icon_files: GdkPixbuf.Pixbuf.new_from_file(str(icon))
        report['retainedIconFiles'] = len(icon_files)
        second = subprocess.run([str(root/'voco')], env=app_env, capture_output=True, text=True, timeout=5)
        assert second.returncode == 0, second.stderr
        assert old_icon.exists(), 'A second launch removed the running icons'
        report['secondLaunchAccepted'] = True
    report['compositorAnimationsInitially'] = inspect()['animations']
    report['forceAnimationsForSoftwareRenderer'] = True
    assert inspect()['animations']
    remote = RemoteInput()
    report['remoteDesktopInput'] = True
    mousemove, click, keys = remote.move, remote.click, remote.keys
    if suite == 'bridge':
        native_bridge(); report['passed'] = True
        sys.exit()  # finally still writes the results and stops the Shell
    def styled(data, name):
        return [actor for actor in data['actors'] if name in (actor.get('style') or '').split()]
    def anchors(data):
        # The microphone and every right-box item on its right, in panel pixels.
        row = data['rightBox']; own = next(index for index, child in enumerate(row) if child['voco'])
        return [actor['x'] for actor in styled(data, 'voco-panel-icon')] + \
            [child['x'] for child in row[own + 1:] if child['visible']]
    def bar_contrast(name):
        """The least contrast of a listening bar with the pill beside it, in a screenshot of the top bar."""
        gi.require_version('GdkPixbuf','2.0')
        from gi.repository import GdkPixbuf
        image = GdkPixbuf.Pixbuf.new_from_file(str(evidence / f'panel-{name}.png'))
        pixels, stride, channels = image.get_pixels(), image.get_rowstride(), image.get_n_channels()
        def luminance(x, y):
            offset = int(y) * stride + int(x) * channels
            linear = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
                      for value in (byte / 255 for byte in pixels[offset:offset + 3])]
            return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2] + .05
        bars = styled(inspect(), 'voco-panel-bar'); assert len(bars) == 7, bars
        found = []
        for bar in bars:
            middle = bar['y'] + bar['height'] / 2
            drawn, beside = luminance(bar['x'], middle), luminance(bar['x'] - 1, middle)
            found.append(max(drawn, beside) / min(drawn, beside))
        return round(min(found), 2)
    frames = []
    sequence = ['idle','starting','recording','processing','recovery','idle','attention']
    for i,status in enumerate(sequence):
        # Stretch the meter opening and closing so the probe samples many frames.
        animated = {1: 'expanding', 4: 'collapsing'}.get(i)
        if animated: call('SlowDown', GLib.Variant('(d)', (8.0,)))
        state.update(token=f'1:{i+1}',status=status,description=status,canStop=status in ('starting','recording'),canOpen=status not in ('starting','recording','processing'),canQuit=status not in ('starting','recording','processing'),level=.8 if status=='recording' else 0)
        if attached:
            changed()
        if animated:
            settled = report['states'][f'{i-1}-{sequence[i-1]}']['indicator']['width']
            for _ in range(400):
                pump(.01)
                frame = inspect(); frames.append((animated, anchors(frame)))
                moving = frame['revealing']
                if animated not in report and moving and abs(frame['indicator']['width'] - settled) > 2:
                    report[animated] = frame
                    screenshot(animated)
                elif animated in report and not moving: break
            call('SlowDown', GLib.Variant('(d)', (1.0,)))
            assert animated in report, f'No {animated} width animation observed'
        pump(.4)
        data=inspect(); p=data['panel']; a=data['indicator']
        assert a['y'] >= p['y'] and a['y']+a['height'] <= p['y']+p['height']+.1, data
        assert a['x'] >= p['x'] and a['x']+a['width'] <= p['x']+p['width']+.1, data
        frames.append((f'{i}-{status}', anchors(data)))
        # The pill is the theme's highlight area, 3px inside the indicator, so
        # VOCO's tint and GNOME's hover, focus and menu fills draw as one shape.
        pill = styled(data, 'voco-panel-button')[0]; mic = styled(data, 'voco-panel-icon')[0]
        inset = (pill['x'] - a['x'], pill['y'] - a['y'], a['width'] - pill['width'], a['height'] - pill['height'])
        assert all(abs(value - expected) < .5 for value, expected in zip(inset, (3, 3, 6, 6))), {'pill': pill, 'indicator': a}
        assert ('voco-panel-active' in pill['style'].split()) == (status != 'idle'), pill
        if status not in ('idle','recovery'):
            content = [actor for actor in styled(data, 'voco-panel-status') + styled(data, 'voco-panel-wave')
                       if actor['visible']]
            # The meter opens on the microphone's left. Its content keeps the
            # glyph's margin from the pill edge, 11px padding plus the glyph's
            # 4px transparent side, and sits 4px from the icon.
            insets = (min(actor['x'] for actor in content) - pill['x'],
                      mic['x'] - max(actor['x'] + actor['width'] for actor in content),
                      pill['x'] + pill['width'] - mic['x'] - mic['width'])
            assert all(abs(value - expected) < .5 for value, expected in zip(insets, (15, 4, 11))), f'Meter insets are {insets}px'
            data['meterInsets'] = insets
        assert data['windows'] == 0, data
        if status == 'attention':
            # Content is measured as styled, so a later idle poll never resizes it.
            pump(1.7)
            assert abs(inspect()['indicator']['width'] - a['width']) < .5, 'The label resized after opening'
        report['states'][f'{i}-{status}']=data
        screenshot(f'{i}-{status}')
        if status in ('starting', 'recording', 'processing'):
            assert not any(actor['visible'] and actor.get('text') for actor in data['actors']), data
            assert not any(actor.get('style') == 'voco-panel-stop' for actor in data['actors']), data
        mousemove(400, 300)
        pump(.1)
        mousemove(round(mic['x'] + mic['width'] / 2), round(mic['y'] + mic['height'] / 2))
        pump(.1)
        click(3)
        pump(.3)
        menu = inspect()['menu']
        assert menu['open'], {'menu': menu, 'actions': actions, 'state': status}
        items = {item['text']: item for item in menu['items']}
        assert items['Settings']['sensitive'] == state['canOpen'], items
        assert items['Review']['sensitive'] == state['canOpen'], items
        assert items['Stop dictation']['visible'] == state['canStop'], items
        assert items['Quit VOCO']['visible'] and items['Quit VOCO']['sensitive'] == state['canQuit'], items
        assert menu['x'] >= 0 and menu['x'] + menu['width'] <= 800, menu
        if status == 'idle':
            screenshot('idle-menu')
            for label, action in [('Settings', 'settings'), ('Review', 'review'), ('Quit VOCO', 'quit')]:
                call('MenuAction', GLib.Variant('(s)', (label,))); pump(.2)
                assert actions[-1] == (action, state['token']), actions
                call('Menu'); pump(.1)
            # A VOCO that sends no canQuit can't quit from the menu, which then offers no Quit.
            quit_flag = state.pop('canQuit'); state['token'] += 'q'
            changed(); pump(.3)
            older = {item['text']: item for item in inspect()['menu']['items']}
            assert not older['Quit VOCO']['visible'], older
            state['canQuit'] = quit_flag; state['token'] = state['token'][:-1]
            changed(); pump(.3)
        elif status == 'recording':
            screenshot('recording-menu')
            call('MenuAction', GLib.Variant('(s)', ('Stop dictation',))); pump(.2)
            assert actions[-1] == ('stop', state['stopSession']), actions
            call('Menu'); pump(.1)
        call('Menu'); pump(.2)
        if status == 'idle':
            # A primary click on an idle pill opens Settings; the middle button
            # opens the menu like the secondary one.
            before = len(actions)
            click(1); pump(.3)
            assert actions[before:] == [('open', state['token'])] and not inspect()['menu']['open'], actions[before:]
            click(2); pump(.3)
            assert inspect()['menu']['open'] and actions[before + 1:] == [], actions[before:]
            call('Menu'); pump(.2)
            report['idleClickRouting'] = {'primaryOpens': True, 'middleOpensMenu': True}
        if status=='recording':
            state['level'] = 0; pump(.2)
            quiet = inspect()
            state['level'] = .8; pump(.2)
            loud = inspect()
            bars = lambda data: [a['scale'] for a in data['actors'] if a.get('style') == 'voco-panel-bar']
            assert max(bars(quiet)) < max(bars(loud))
            report['meterResponds'] = True
            call('Stop'); pump(.2)
            assert actions[-1] == ('stop', state['stopSession']), actions
            # A primary click anywhere on the pill stops, the meter included.
            wave = styled(data, 'voco-panel-wave')[0]; before = len(actions)
            mousemove(round(wave['x'] + wave['width'] / 2), round(wave['y'] + wave['height'] / 2))
            pump(.1)
            click(1)
            pump(.3)
            assert actions[before:] == [('stop', state['stopSession'])] and not inspect()['menu']['open'], actions[before:]
            report['meterClickStops'] = True
    # Keyboard focus shows GNOME's own focus fill on the indicator.
    mousemove(400, 300)
    call('Focus', GLib.Variant('(b)', (True,))); pump(.4)
    assert inspect()['indicatorFocus'], 'Keyboard focus did not reach the indicator'
    screenshot('focus')
    # The Menu key and Shift+F10 open the menu from the focused pill.
    for combo in ('Menu', 'shift+F10'):
        before = len(actions)
        keys('key', combo); pump(.3)
        assert inspect()['menu']['open'] and actions[before:] == [], {'key': combo, 'actions': actions[before:]}
        call('Menu'); pump(.2)
        call('Focus', GLib.Variant('(b)', (True,))); pump(.2)
    report['keyboardMenu'] = ['Menu', 'Shift+F10']
    call('Focus', GLib.Variant('(b)', (False,))); pump(.3)
    assert not inspect()['indicatorFocus'], 'The indicator kept focus styling'
    report['focusVisible'] = True
    assert report['states']['2-recording']['indicator']['width'] > report['states']['0-idle']['indicator']['width'] + 20
    assert abs(report['states']['5-idle']['indicator']['width'] - report['states']['0-idle']['indicator']['width']) < 2
    subprocess.run(['gsettings','set','org.gnome.desktop.interface','enable-animations','false'],check=True)
    state.update(status='recording',canStop=True,canOpen=False,level=.4); pump(1.8)
    report['reducedMotion']=inspect(); screenshot('reduced-motion')
    assert not report['reducedMotion']['revealing']
    frames.append(('reduced-motion', anchors(report['reducedMotion'])))
    call('Crowd', GLib.Variant('(b)', (True,))); pump(.3)
    report['crowded'] = inspect(); screenshot('crowded')
    assert report['crowded']['indicator']['width'] <= report['states']['0-idle']['indicator']['width'] + 2
    call('Crowd', GLib.Variant('(b)', (False,))); pump(.3)
    uncrowded = inspect()
    assert uncrowded['indicator']['width'] > report['crowded']['indicator']['width'] + 20, uncrowded['indicator']
    frames.append(('uncrowded', anchors(uncrowded)))
    # Opening and closing the meter never moves the microphone or its neighbours.
    reference = frames[0][1]
    moved = [frame for frame in frames if len(frame[1]) != len(reference) or
             any(abs(value - fixed) > .5 for value, fixed in zip(frame[1], reference))]
    assert not moved, {'reference': reference, 'moved': moved[:5]}
    report['fixedMicrophone'] = {'frames': len(frames), 'anchors': reference}
    # The bars show on a dark top bar and on a light one, as GNOME Classic's is.
    for scheme in ('default', 'prefer-light'):
        subprocess.run(['gsettings','set','org.gnome.desktop.interface','color-scheme',scheme],check=True)
        pump(.5); screenshot('color-scheme-'+scheme)
        report.setdefault('barContrast', {})[scheme] = bar_contrast('color-scheme-'+scheme)
    assert min(report['barContrast'].values()) >= 3, report['barContrast']
    subprocess.run(['gsettings','reset','org.gnome.desktop.interface','color-scheme'],check=True); pump(.5)
    subprocess.run(['gsettings','set','org.gnome.desktop.interface','gtk-theme','HighContrast'],check=True)
    pump(.5); screenshot('high-contrast')
    before_attach = len(attached)
    fail_next.append(True)
    changed()
    pump(.5)
    assert len(attached) == before_attach + 1 and inspect()['indicator']['visible']
    report['transientFailureRecovered'] = True
    Gio.bus_unown_name(owner); owner=None; pump(.3)
    assert not inspect()['indicator']['visible']
    report['disconnectHidden']=True
    owner = Gio.bus_own_name_on_connection(bus, 'com.sergiopesch.voco.Panel', Gio.BusNameOwnerFlags.NONE, None, None)
    pump(.5)
    assert inspect()['indicator']['visible']
    report['reconnectVisible'] = True
    subprocess.run(['gnome-extensions','disable','voco-panel@sergiopesch.com'],check=True)
    pump(.3)
    assert inspect()['indicator'] is None
    subprocess.run(['gnome-extensions','enable','voco-panel@sergiopesch.com'],check=True)
    pump(.5)
    assert inspect()['indicator']['visible']
    assert inspect()['indicator']['width'] > report['states']['0-idle']['indicator']['width'] + 20
    report['reenableVisible'] = True
    detaches = len(detached)
    # Real compositor key delivery to a disposable GTK input. No host devices.
    gi.require_version('Gtk', '3.0'); gi.require_version('Gdk', '3.0')
    os.environ.update(WAYLAND_DISPLAY='voco-panel-test', GDK_BACKEND='wayland')
    from gi.repository import Gtk, Gdk
    Gtk.init([])
    window=Gtk.Window(title='VOCO shortcut fixture'); entry=Gtk.Entry(); window.add(entry)
    leaked=[]
    def on_key(_widget, event):
        super_held = event.state & (Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.MOD4_MASK)
        if (event.keyval in (Gdk.KEY_d, Gdk.KEY_D) and event.state & Gdk.ModifierType.MOD1_MASK) or \
                (event.keyval in (Gdk.KEY_x, Gdk.KEY_X) and super_held):
            leaked.append(True); entry.select_region(0, -1)
        return False
    entry.connect('key-press-event', on_key)
    window.show_all(); entry.grab_focus(); window.present(); pump(.6)
    def wait_for(predicate, seconds):
        end = time.monotonic() + seconds
        while not predicate() and time.monotonic() < end: pump(.01)
        return predicate()
    request_ids = iter(range(1, 1_000_000))
    def take_request():
        # Work goes to the newest call, the current attachment's, as VOCO answers
        # it; earlier ones belong to attachments that are gone.
        assert wait_for(lambda: requests, 2), 'the companion must ask for work'
        invocation = requests.pop()
        while requests: requests.pop().return_value(GLib.Variant('(su)', ('idle', 0)))
        return invocation
    def hand_out(kind):
        request_id = next(request_ids)
        invocation = take_request(); started = time.monotonic()
        invocation.return_value(GLib.Variant('(su)', (kind, request_id)))
        return request_id, started
    def report_on(request_id, timeout=2):
        found = lambda: [r for r in reports if r[1][0] == request_id]
        return found()[0] if wait_for(found, timeout) else None
    def modifiers_clear():
        # VOCO's check before a paste: a 'modifiers' request through the pending call.
        request_id, _ = hand_out('modifiers'); reported = report_on(request_id)
        assert reported and reported[0] == 'ModifiersState', reported
        return reported[1][1]
    # The companion keeps no interface for a VOCO from before NextRequest,
    # which owned only org.voco.Panel and can't attach to this copy.
    try:
        bus.call_sync('org.gnome.Shell', '/org/voco/PanelInput', 'org.voco.PanelInput1',
            'ModifiersClear', None, None, Gio.DBusCallFlags.NO_AUTO_START, 1500, None)
        raise AssertionError('The companion still answers ModifiersClear')
    except GLib.Error as error:
        assert Gio.DBusError.get_remote_error(error) in ('org.freedesktop.DBus.Error.UnknownMethod',
            'org.freedesktop.DBus.Error.UnknownObject', 'org.freedesktop.DBus.Error.UnknownInterface'), error
    report['legacyModifiersClearGone'] = True
    # This fixture answers the companion only while it pumps. Loading GTK can
    # outlast the companion's 1.5-second call timeout; the companion then
    # detaches and attaches again, as it would from a stalled app.
    # A call from an attachment that is gone takes the work and reports nothing.
    deadline = time.monotonic() + 5
    while True:
        ready = None
        if wait_for(lambda: requests, 1):
            request_id, _ = hand_out('modifiers'); ready = report_on(request_id, 1)
        if ready or time.monotonic() > deadline: break
    report['reattachedAfterFixtureStall'] = len(detached) > detaches
    assert ready and ready[0] == 'ModifiersState' and ready[1][1] is True, ready
    def shortcut_state(status, accelerator='<Alt>d'):
        state.update(token='2:'+str(time.monotonic_ns()),status=status,canStop=status in ('starting','recording'),
                     stopSession='2:1',canOpen=status=='idle',
                     shortcutAccelerator=accelerator)
        changed();pump(.3)
    def press(combo):
        # (reached the focused field, panel actions sent) for one tapped chord.
        leaked.clear();entry.select_region(-1,-1);before=len(actions)
        keys('key',combo);pump(.2)
        return bool(leaked), actions[before:]
    consumed = (False, [('shortcut', '')]); released = (True, [])
    shortcut_state('idle', None); entry.set_text('Keep my dictated words');entry.set_position(-1)
    assert press('alt+d') == released and entry.get_selection_bounds(), 'fixture must reproduce browser-style select-all'
    # Attached at idle: Shell grabs and reserves immediately, before any capture exists.
    shortcut_state('idle')
    assert reservations and reservations[-1][1:] == ('<Alt>d', True), reservations
    assert press('alt+d') == consumed, 'idle chord must be consumed as exactly one toggle'
    # Held past the autorepeat delay: one toggle on press, never a delayed one.
    leaked.clear();entry.select_region(-1,-1);before=len(actions)
    keys('keydown','Alt_L','keydown','d');pump(.9)
    assert not leaked and actions[before:] == [('shortcut', '')], actions[before:]
    assert not modifiers_clear(), 'a held chord must block final paste until release'
    assert not inspect()['windowMenuOpen'], 'held chord opened a window menu without paste'
    keys('keyup','d','keyup','Alt_L');pump(.2)
    assert modifiers_clear(), 'released chord must permit delivery'
    assert not inspect()['windowMenuOpen'], 'a released chord must not leave the GNOME window menu open'
    assert entry.get_text() == 'Keep my dictated words', entry.get_text()
    assert actions[before:] == [('shortcut', '')], 'release must not send another action'
    # Presentation revisions and every status keep the same grab and toggle.
    for status in ('starting', 'recording', 'processing', 'attention', 'idle'):
        shortcut_state(status)
        assert press('alt+d') == consumed, status
        # Under a paste's Shift, so only while VOCO dictates; otherwise that
        # chord is the application's.
        dictating = status in ('starting', 'recording', 'processing')
        assert press('alt+shift+d') == (consumed if dictating else released), (status, 'with Shift')
    # Renewal is a heartbeat, independent of state polling and 'changed' work.
    mark=len(reservations);pump(2.5)
    renewals=reservations[mark:]
    renewal_gaps=[round(later[0]-earlier[0],3) for earlier,later in zip(renewals,renewals[1:])]
    assert len(renewals) >= 2 and all(item[1:] == ('<Alt>d', True) for item in renewals), renewals
    assert all(.7 < gap < 1.5 for gap in renewal_gaps), renewal_gaps
    shortcut_state('idle','<Alt><Shift>d')
    assert press('alt+shift+d') == consumed, 'a changed chord must be regrabbed'
    assert press('alt+d') == released, 'the previous chord must return to the application'
    shortcut_state('idle','<Super>x')
    assert press('super+x') == consumed, 'the default Super+X must be grabbed like the Alt chords'
    # The focused field still takes the Alt chord, so Super+X opened no overview.
    assert press('alt+shift+d') == released, 'Super+X must return the Alt chord to the application'
    # GNOME 46 shows each key to the input method before its own shortcuts, and
    # IBus typed Super+X into the field under a layout without Latin letters.
    def layout(name):
        subprocess.run(['gsettings','set','org.gnome.desktop.input-sources','sources',"[('xkb','%s')]" % name],check=True)
        pump(1.5)
    layout('ru'); before=len(actions)
    keys('key','super+x'); pump(.5)
    assert actions[before:] == [('shortcut', '')], ('Super+X under Russian must toggle once', actions[before:], entry.get_text())
    shortcut_state('recording','<Super>x'); before=len(actions)
    keys('key','shift+super+x'); pump(.5)
    assert actions[before:] == [('shortcut', '')], ('with Shift during a dictation too', actions[before:], entry.get_text())
    shortcut_state('idle'); before=len(actions)
    keys('key','alt+d'); pump(.5)
    assert actions[before:] == [('shortcut', '')], ('Alt+D under Russian must toggle once', actions[before:], entry.get_text())
    assert entry.get_text() == 'Keep my dictated words', entry.get_text()
    shortcut_state('idle','<Super>x')
    layout('us')
    assert press('super+x') == consumed, 'the shortcut must follow the layout back'
    report['shortcutUnderRussian'] = True
    # Late replies about a replaced grab, false or failed, must not release or
    # detach the newer one.
    for accelerator, combo, settle in [
            ('<Alt>d', 'alt+d', lambda pending: pending.return_value(GLib.Variant('(b)', (False,)))),
            ('<Alt><Shift>d', 'alt+shift+d', lambda pending: pending.return_dbus_error('org.voco.TestExpired', 'Old grab expired'))]:
        hold_reservation.append(True)
        assert wait_for(lambda: held, 1.3), 'fixture must hold a renewal'
        hold_reservation.clear();shortcut_state('idle',accelerator);before_detach=len(detached)
        for pending in held: settle(pending)
        held.clear();pump(.1)
        assert press(combo) == consumed and len(detached) == before_detach, f'a late reply revoked the {accelerator} grab'
    # Freeze the next state read so this proves immediate rejection cleanup,
    # rather than a later poll.
    hold_reservation.append(True)
    assert wait_for(lambda: held, 1.3), 'fixture must hold a renewal'
    stall_state.append(True)
    changed()
    assert wait_for(lambda: stalled, .5), 'fixture must hold a state read'
    for pending in held: pending.return_value(GLib.Variant('(b)', (False,)))
    held.clear();hold_reservation.clear();pump(.03)
    assert press('alt+shift+d') == released, 'a rejected renewal must release the shortcut immediately'
    stall_state.clear()
    for pending in stalled: pending.return_value(GLib.Variant('(s)', (snapshot(),)))
    stalled.clear();pump(.3)
    assert press('alt+shift+d') == consumed, 'the next state read must regrab'
    # A hung app times out its single in-flight renewal; Shell detaches and releases
    # within one heartbeat plus the call timeout. One call then waits for the app,
    # which has its shortcut again the moment it goes on.
    standing_still.append(True);started=time.monotonic()
    assert wait_for(lambda: any(call[4] == 'Detach' for call in waiting), 3.2), 'an unresponsive app kept the shortcut swallowed'
    unresponsive_released=round(time.monotonic()-started,3)
    assert unresponsive_released < 3.0, unresponsive_released
    assert press('alt+shift+d') == released, 'an unresponsive app must not leave the shortcut swallowed'
    pump(1)
    assert [call[4] for call in waiting].count('Attach') == 1, [call[4] for call in waiting]
    go_on();pump(.1)
    assert press('alt+shift+d') == consumed, 'an app that goes on must have its shortcut at once'
    fail_reservation.append(True);before_detach=len(detached);before_attach=len(attached)
    assert wait_for(lambda: len(detached) > before_detach and len(attached) > before_attach, 1.5), 'a failed renewal must detach and attach again'
    pump(.1)
    assert press('alt+shift+d') == consumed, 'an attached companion must regrab'
    Gio.bus_unown_name(owner);owner=None;pump(.2)
    assert press('alt+shift+d') == released, 'disconnect must release the compositor shortcut'
    owner=Gio.bus_own_name_on_connection(bus,'com.sergiopesch.voco.Panel',Gio.BusNameOwnerFlags.NONE,None,None);pump(.5)
    assert press('alt+shift+d') == consumed, 'reconnect must regrab'
    before_detach=len(detached)
    subprocess.run(['gnome-extensions','disable','voco-panel@sergiopesch.com'],check=True);pump(.3)
    assert len(detached) > before_detach, 'disable must detach'
    assert press('alt+shift+d') == released, 'disable must release the compositor shortcut'
    subprocess.run(['gnome-extensions','enable','voco-panel@sergiopesch.com'],check=True);pump(.6)
    assert press('alt+shift+d') == consumed, 'enable must regrab'
    shortcut_state('idle', None)
    assert press('alt+shift+d') == released and press('alt+d') == released, 'no supported chord must release the grab'
    assert entry.get_text() == 'Keep my dictated words', entry.get_text()
    # Paste: VOCO's keys typed from inside the Shell (AGENTS.md, Delivery). A field
    # in its own process times each Insert press as the compositor delivers it,
    # whatever this process is doing.
    class PasteField:
        def __init__(self, env):
            self.records = []; self.lock = threading.Lock()
            self.process = subprocess.Popen(['/usr/bin/python3', str(Path(__file__).resolve().parent / 'fixtures/paste-field.py')],
                env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
            threading.Thread(target=self.read, daemon=True).start()
            assert wait_for(lambda: self.seen('ready'), 20), 'the paste field did not start'
            self.focus()
        def focus(self):
            # A new window may not take focus by itself; a paste needs it focused.
            def focused():
                if call('FocusedWindow').unpack()[0] == 'VOCO paste fixture': return True
                call('ActivateWindow', GLib.Variant('(s)', ('VOCO paste fixture',))); return False
            assert wait_for(focused, 10), 'the paste field did not take focus'
            pump(.3)
        def read(self):
            for line in self.process.stdout:
                with self.lock: self.records.append(json.loads(line))
        def seen(self, what, since=0.0):
            with self.lock: return [r for r in self.records if r['what'] == what and r['t'] >= since]
        def command(self, line, reply):
            mark = time.monotonic(); self.process.stdin.write(line + '\n'); self.process.stdin.flush()
            assert wait_for(lambda: self.seen(reply, mark), 3), line
        def text(self):
            texts = self.seen('text'); return texts[-1]['text'] if texts else ''
        def close(self):
            self.process.terminate(); self.process.wait(timeout=5); pump(.3)
    SHIFT_KEY, INSERT_KEY = 42, 110
    class MutterKeys:
        """Mutter's RemoteDesktop API, which GNOME Remote Desktop and the portal use:
        the baseline Paste must keep up with."""
        def __init__(self):
            self.path = bus.call_sync('org.gnome.Mutter.RemoteDesktop', '/org/gnome/Mutter/RemoteDesktop',
                'org.gnome.Mutter.RemoteDesktop', 'CreateSession', None, GLib.VariantType('(o)'),
                Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
            self.session('Start')
            # Mutter adds the session's keyboard at its first key, as RemoteInput notes.
            self.key(SHIFT_KEY, True); self.key(SHIFT_KEY, False); pump(.3)
        def session(self, method, params=None):
            bus.call_sync('org.gnome.Mutter.RemoteDesktop', self.path, 'org.gnome.Mutter.RemoteDesktop.Session',
                method, params, None, Gio.DBusCallFlags.NONE, 1500, None)
        def key(self, code, pressed): self.session('NotifyKeyboardKeycode', GLib.Variant('(ub)', (code, pressed)))
    mutter_keys = MutterKeys()
    def via_mutter():
        # VOCO's uinput gesture, through Mutter's API: each event on its own, 12 ms apart.
        started = time.monotonic()
        mutter_keys.key(SHIFT_KEY, True); time.sleep(.012)
        mutter_keys.key(INSERT_KEY, True); time.sleep(.012)
        mutter_keys.key(INSERT_KEY, False); time.sleep(.012)
        mutter_keys.key(SHIFT_KEY, False)
        return started
    # A paste's report marks the end of its gesture. The next paste waits for it,
    # as one waits for VOCO's call to return.
    unsettled = []
    def via_companion():
        request_id, started = hand_out('paste')
        unsettled.append(request_id)
        return started
    def measure(field, via, text):
        field.command('clear', 'cleared'); field.command('copy ' + text, 'copied')
        started = via()
        landed = wait_for(lambda: field.text() == text, 3)
        inserts = field.seen('insert', started)
        while unsettled: report_on(unsettled.pop(), 2)
        return {'landed': landed, 'inserts': len(inserts), 'shift': bool(inserts) and inserts[0]['shift'],
                'ms': round((inserts[0]['t'] - started) * 1000, 2) if inserts else None}
    def quantile(values, q):
        values = sorted(values); return values[min(len(values) - 1, round(q * (len(values) - 1)))]
    field = PasteField({**os.environ, 'GDK_BACKEND': 'wayland'})
    # The bound is on each side's slowest pastes, three of 200, and a hosted
    # runner now and then stretches those on one side only: the medians agree
    # while one p99 runs 2 to 5 ms long, and the same commit passes when run
    # again (#294). So the comparison is measured up to three times, every
    # paste of every run must land, and one run within the bound passes.
    attempts = []
    for attempt in range(3):
        paste_runs = {'mutter': [], 'companion': []}
        for round_number in range(200):
            for name in (('mutter', 'companion') if round_number % 2 else ('companion', 'mutter')):
                paste_runs[name].append(measure(field, via_mutter if name == 'mutter' else via_companion,
                                                f'paste{attempt}x{round_number}{name}'))
        wrong = {name: [r for r in runs if not (r['landed'] and r['inserts'] == 1 and r['shift'])] for name, runs in paste_runs.items()}
        assert not any(wrong.values()), {name: runs[:3] for name, runs in wrong.items()}
        paste_ms = {name: [r['ms'] for r in runs] for name, runs in paste_runs.items()}
        paste_median = {name: round(statistics.median(values), 2) for name, values in paste_ms.items()}
        paste_p99 = {name: quantile(values, .99) for name, values in paste_ms.items()}
        within = paste_median['companion'] <= paste_median['mutter'] + 1 and paste_p99['companion'] <= paste_p99['mutter'] + 2
        attempts.append({'rounds': 200, 'requestToInsertMedianMs': paste_median, 'requestToInsertP99Ms': paste_p99, 'withinBound': within})
        if within: break
        print('paste latency outside the bound, measuring again:', attempts[-1], file=sys.stderr, flush=True)
    report['paste'] = {'wayland': {**attempts[-1], 'measurements': attempts}}
    assert attempts[-1]['withinBound'], report['paste']
    # Each report follows its gesture.
    pasted = lambda: [r for r in reports if r[0] == 'PasteDone']
    assert wait_for(lambda: len(pasted()) >= 200, 2) and all(r[1][1] > 0 for r in pasted()), \
        f'each paste reports its Insert time: {len(pasted())} reports'
    # A refusal types nothing and says why: a held modifier.
    def silent_since(started): pump(.3); return not field.seen('insert', started)
    keys('keydown', 'Alt_L'); pump(.05)
    request_id, started = hand_out('modifiers')
    assert report_on(request_id) == ('ModifiersState', (request_id, False)), reports[-3:]
    request_id, started = hand_out('paste')
    assert report_on(request_id) == ('PasteRefused', (request_id, 'ModifiersHeld')) and silent_since(started), reports[-3:]
    keys('keyup', 'Alt_L'); pump(.05)
    request_id, started = hand_out('modifiers')
    assert report_on(request_id) == ('ModifiersState', (request_id, True)), reports[-3:]
    # What the person types as words go out never gets the companion's Shift.
    # Its keys came 12 ms apart, and Super+L pressed under them was another chord,
    # which locks no screen and types an L. Here the L goes down at a spread of
    # moments after VOCO's answer.
    ALT_KEY, SUPER_KEY, X_KEY, L_KEY = 56, 125, 45, 38
    typed = []
    for number in range(40):
        field.command('clear', 'cleared'); field.command('copy meanwhilex', 'copied')
        request_id, started = hand_out('paste')
        while time.monotonic() < started + number / 1000: pass
        mutter_keys.key(L_KEY, True); mutter_keys.key(L_KEY, False)
        assert report_on(request_id)[0] == 'PasteDone', reports[-3:]
        assert wait_for(lambda: sorted(field.text().lower()) == sorted('meanwhilexl'), 2), field.text()
        typed.append(field.text())
    shifted = [text for text in typed if 'L' in text]
    assert not shifted, f'{len(shifted)} of 40 letters typed during a paste got its Shift: {shifted[0]!r}'
    # A modifier that goes down as the keys do: Insert under it would be another
    # chord, which types nothing while VOCO counted the words as typed (#354).
    # Alt goes down at a spread of moments after VOCO's answer. Wherever it
    # lands, a paste reported done has typed its text, and a refused one sent no
    # key, so VOCO keeps the words.
    def pressed_during_paste(keys_down, text, after):
        # Whether the companion reported the paste done.
        field.command('clear', 'cleared'); field.command('copy ' + text, 'copied')
        request_id, started = hand_out('paste')
        press_at = started + after / 1000
        while time.monotonic() < press_at: pass
        for key in keys_down: mutter_keys.key(key, True)
        outcome = report_on(request_id)
        try:
            assert outcome, 'the companion must report every paste'
            if outcome[0] == 'PasteDone': return True, wait_for(lambda: field.text() == text, 1) and len(field.seen('insert', started)) == 1
            # Met by its keys: the app may have got another chord, and VOCO stops.
            if outcome == ('PasteRefused', (request_id, 'ModifierWentDown')): return False, None
            assert outcome == ('PasteRefused', (request_id, 'ModifiersHeld')), outcome
            assert silent_since(started) and field.text() == '', 'a refused paste typed'
            assert not field.seen('shift', started), 'a refused paste sent its Shift'
            return False, False
        finally:
            for key in reversed(keys_down): mutter_keys.key(key, False)
            pump(.05)
    for number in range(40):
        done, seen = pressed_during_paste([ALT_KEY], f'underx{number}', number % 10 / 4)
        if done: assert seen, f'a paste reported done typed nothing with Alt down {number % 10 / 4} ms after the answer'
    # The shortcut's own keys just after Insert, as when someone stops as the
    # last words go out: they must stay behind Insert on their way through
    # IBus. A key that goes down within some tenth of a millisecond of Insert
    # can still get ahead of it, whatever the companion does.
    kept_state = dict(state); before = len(actions)
    shortcut_state('recording', '<Super>x')
    stops = [pressed_during_paste([SUPER_KEY, X_KEY], f'stopx{number}', number % 16 / 2) for number in range(32)]
    lost_to_stop = stops.count((True, False)); pump(.3)
    assert lost_to_stop <= 2, f'{lost_to_stop} of 32 pastes reported done typed nothing with the shortcut pressed just after Insert'
    assert len(actions) - before == 32, f'{len(actions) - before} of 32 stop presses during a paste toggled'
    report['pastesLostToAStopPress'] = lost_to_stop
    state.clear(); state.update(kept_state); changed(); pump(.3)
    assert measure(field, via_companion, 'afterheldx')['landed'], 'Paste must work again after a refusal'
    # GNOME disables the companion at the lock screen; ScreenShield.activate()
    # pushes this session mode.
    before_attach = len(attached)
    call('PushSessionMode', GLib.Variant('(s)', ('unlock-dialog',)))
    assert wait_for(lambda: call('CompanionState').unpack()[0] != 1, 5), 'the lock screen must disable the companion'
    request_id, started = hand_out('paste')
    assert silent_since(started) and not report_on(request_id, .3), 'the lock screen must send no key'
    call('PopSessionMode', GLib.Variant('(s)', ('unlock-dialog',)))
    assert wait_for(lambda: len(attached) > before_attach, 5), 'the companion must attach again after the lock screen'
    pump(.4)
    assert measure(field, via_companion, 'unlockedx')['landed'], 'Paste must work again after the lock screen'
    # Disabled around a paste: it is whole or not at all, and no key stays held.
    field.command('clear', 'cleared'); field.command('copy midwayx', 'copied')
    before_attach = len(attached)
    call('DisableCompanionAfter', GLib.Variant('(u)', (8,)))
    request_id, _ = hand_out('paste')
    outcome = report_on(request_id)
    assert wait_for(lambda: field.text() == ('midwayx' if outcome else ''), 2), (outcome, field.text())
    assert wait_for(lambda: call('CompanionState').unpack()[0] != 1, 2), 'the companion must be disabled'
    assert not call('Modifiers').unpack()[0] & 1, 'a disabled companion must leave no Shift down'
    request_id, started = hand_out('paste')
    assert silent_since(started) and not report_on(request_id, .3), 'a disabled companion must send no key'
    subprocess.run(['gnome-extensions','enable','voco-panel@sergiopesch.com'],check=True)
    assert wait_for(lambda: len(attached) > before_attach, 5), 'the companion must attach again once enabled'
    pump(.4)
    assert measure(field, via_companion, 'enabledx')['landed'], 'Paste must work again once enabled'
    # The menu, used and closed, leaves the keyboard with the focused app when
    # VOCO's state next changes (#344). From GNOME 49 an item the pointer was
    # over as the menu closed turns active again at its next change of
    # sensitivity, and GNOME's menu passes the Shell's key focus on between its
    # hidden items: no key reaches the app then, the paste's included.
    shortcut_state('idle', None)
    pill = inspect()['indicator']
    mousemove(round(pill['x'] + pill['width'] / 2), round(pill['y'] + pill['height'] / 2)); pump(.1)
    click(3); pump(.4)
    opened = inspect()['menu']
    assert opened['open'], 'a secondary click must open the menu'
    chosen = next(item for item in opened['items'] if item['text'] == 'Settings')
    mousemove(round(chosen['x'] + chosen['width'] / 2), round(chosen['y'] + chosen['height'] / 2)); pump(.2)
    before = len(actions); click(1); pump(.5)
    assert actions[before:] == [('settings', state['token'])] and not inspect()['menu']['open'], actions[before:]
    assert wait_for(lambda: call('FocusedWindow').unpack()[0] == 'VOCO paste fixture', 2), 'the closed menu must hand the focus back'
    for status in ('recording', 'idle'):
        shortcut_state(status, None)
        kept = inspect()['keyFocus']
        assert kept is None, f'{status}: the Shell kept its key focus on {kept!r} with the menu closed'
        assert measure(field, via_companion, f'aftermenu{status}x')['landed'], f'{status}: a paste after the menu was used must land'
    report['paste']['afterMenu'] = {'statuses': ['recording', 'idle'], 'keyFocusLeftWithApp': True}
    # GNOME's option that makes the left Shift switch layouts: pressed for a
    # paste it would do that, and the field would get a plain Insert, so the
    # companion presses the right one.
    def left_shift():
        mutter_keys.key(SHIFT_KEY, True); pump(.05)
        down = bool(call('Modifiers').unpack()[0] & 1)
        mutter_keys.key(SHIFT_KEY, False); pump(.05)
        return down
    def layout_options(options):
        subprocess.run(['gsettings','set','org.gnome.desktop.input-sources','xkb-options',options],check=True)
        # GNOME 50 takes a new option only when the layouts change as well: its
        # reapply() in keyboardManager.js looks the current layout up by itself.
        for name in ('gb', 'us'): layout(name)
    assert left_shift(), 'the left Shift must be one before the option'
    layout_options("['grp:lshift_toggle']")
    assert wait_for(lambda: not left_shift(), 5), 'GNOME did not take the layout option'
    switches = [measure(field, via_companion, f'leftswitches{number}x') for number in range(5)]
    assert all(r['landed'] and r['inserts'] == 1 and r['shift'] for r in switches), switches
    layout_options('[]')
    assert wait_for(left_shift, 5), 'GNOME kept the layout option'
    report['paste']['leftShiftSwitchesLayouts'] = {'pastes': len(switches), 'leftShiftGone': True}
    def escape(): keys('key', 'Escape'); pump(.6)
    # Orca keeps Insert for itself through GNOME 48's keyboard monitor, as here,
    # and then no single Insert reaches an app, VOCO's or anybody's. With its
    # laptop keys it keeps Caps Lock instead, and a second Insert would paste
    # twice. Each paste lands once in both, however soon after the last one.
    if int(shell_version.split('.')[0]) >= 48:
        reader = Gio.bus_own_name_on_connection(bus, 'org.gnome.Orca.KeyboardMonitor', Gio.BusNameOwnerFlags.NONE, None, None)
        def monitor(method, arguments=None):
            try: bus.call_sync('org.freedesktop.a11y.Manager', '/org/freedesktop/a11y/Manager', 'org.freedesktop.a11y.KeyboardMonitor',
                method, arguments, None, Gio.DBusCallFlags.NONE, 1500, None); return True
            except GLib.Error: return False
        def reader_keeps(*keys):
            # Mutter learns of the name's owner in its own time.
            assert wait_for(lambda: monitor('SetKeyGrabs', GLib.Variant('(aua(uu))', (keys, []))), 5), 'GNOME did not take the screen reader\'s keys'
            pump(.1)
        reader_keys = []
        heard = bus.signal_subscribe(None, 'org.freedesktop.a11y.KeyboardMonitor', 'KeyEvent', '/org/freedesktop/a11y/Manager', None,
            Gio.DBusSignalFlags.NONE, lambda *args: reader_keys.append((time.monotonic(), args[5][0], args[5][2])))
        def answered_presses():
            # As Orca counts: a second Insert right after the first, whose release
            # comes before any other key, has Orca type an Insert of its own.
            answered, before, count = 0, None, 1
            for at, released, key in reader_keys:
                same = before is not None and before[0] == key and at - before[2] <= .5
                count = 1 if not same or (not released and before[1] and count == 2) else count + (not released and before[1])
                answered += released and count == 2 and key == INSERT
                before = (key, released, at)
            reader_keys.clear()
            return answered
        INSERT, KP_INSERT, CAPS_LOCK = 0xff63, 0xff9e, 0xffe5
        assert wait_for(lambda: monitor('WatchKeyboard'), 5), 'GNOME does not let a screen reader hear the keys'
        beside_reader = {}
        for name, kept in (('desktop', (INSERT, KP_INSERT)), ('laptop', (CAPS_LOCK,))):
            reader_keeps(*kept)
            single = measure(field, via_mutter, f'single{name}'); reader_keys.clear()
            assert single['landed'] == (name == 'laptop'), f'{name}: a single Insert is the control: {single}'
            runs = []
            for number in range(24):
                pump((0, .04, .1, .2, .35, .6)[number % 6])
                runs.append(measure(field, via_companion, f'reader{name}{number}x')); pump(.1)
                runs[-1]['text'] = field.text()
            wrong = [run for number, run in enumerate(runs) if not run['landed'] or run['inserts'] != 1 or not run['shift'] or run['text'] != f'reader{name}{number}x']
            assert not wrong, f'{name}: {len(wrong)} of {len(runs)} pastes beside a screen reader went wrong: {wrong[:3]}'
            if name == 'desktop':
                assert wait_for(lambda: len(reader_keys) >= 6 * len(runs), 3), f'the screen reader heard {len(reader_keys)} keys'
                answered = answered_presses()
                assert not answered, f'the screen reader answers {answered} of {len(runs)} pastes with an Insert of its own'
            # What once lost such a paste or doubled it: Bounce Keys, for which VOCO
            # waits before each paste's keys, a Shell that is busy drawing, and an
            # input method that is slow to hand a key back.
            def bounce_keys(on):
                subprocess.run(['gsettings','set','org.gnome.desktop.a11y.keyboard','bouncekeys-enable',str(on).lower()],check=True); pump(.5)
            def busy_drawing(on): call('BusyDrawing', GLib.Variant('(u)', (on * 20,))); pump(.3)
            def slow_input_method(on):
                got = call('SlowInputMethod', GLib.Variant('(u)', (on * 40,))).unpack()[0]; pump(.3)
                assert on or got, 'the input method got no key'
            hard = {}
            for case, switch in (('bounce', bounce_keys), ('drawing', busy_drawing), ('method', slow_input_method)):
                switch(True)
                try:
                    hard[case] = []
                    for number in range(5):
                        pump(.35); hard[case].append(measure(field, via_companion, f'{name}{case}{number}x')); pump(.3)
                        hard[case][-1]['text'] = field.text()
                finally: switch(False)
                wrong = [run for number, run in enumerate(hard[case]) if run['text'] != f'{name}{case}{number}x' or run['inserts'] != 1]
                assert not wrong, f'{name}, {case}: {len(wrong)} of {len(hard[case])} pastes beside a screen reader went wrong: {wrong[:3]}'
            beside_reader[name] = {'pastes': len(runs), 'requestToInsertMedianMs': round(statistics.median(run['ms'] for run in runs), 2),
                **{case: max(run['ms'] for run in runs) for case, runs in hard.items()}}
        # Only here do a paste's keys take two turns of the Shell's main loop, and
        # Bounce Keys keep them over 300 ms apart. What comes between them cuts the
        # paste short: it says why, types nothing and lets its Shift up.
        reader_keeps(INSERT, KP_INSERT); bounce_keys(True)
        def cut_short(text, by, reason, undo):
            pump(.35); field.command('clear', 'cleared'); field.command('copy ' + text, 'copied')
            request_id, started = hand_out('paste')
            assert wait_for(lambda: field.seen('shift', started), 2), f'{reason}: the paste sent no Shift'
            by(); outcome = report_on(request_id)
            undo(); pump(.1)
            assert outcome == ('PasteRefused', (request_id, reason)), (reason, outcome)
            assert not call('Modifiers').unpack()[0] & 1, f'{reason}: a paste cut short must release its Shift'
            assert silent_since(started) and field.text() == '', f'{reason}: a paste cut short typed {field.text()!r}'
        def enable_again():
            subprocess.run(['gnome-extensions','enable','voco-panel@sergiopesch.com'],check=True)
            assert wait_for(lambda: len(attached) > before_attach, 5), 'the companion must attach again once enabled'
        before_attach = len(attached)
        cut_short('underaltx', lambda: mutter_keys.key(ALT_KEY, True), 'ModifiersHeld', lambda: mutter_keys.key(ALT_KEY, False))
        cut_short('undermenux', lambda: call('MenuAfter', GLib.Variant('(u)', (0,))), 'ShellHasKeyboard', escape)
        cut_short('disabledx', lambda: call('DisableCompanionAfter', GLib.Variant('(u)', (0,))), 'Disabled', enable_again)
        pump(.5); field.command('clear', 'cleared'); field.command('copy busyx', 'copied')
        first, started = hand_out('paste')
        second, _ = hand_out('paste')
        assert report_on(second) == ('PasteRefused', (second, 'Busy')), reports[-3:]
        assert report_on(first)[0] == 'PasteDone' and wait_for(lambda: field.text() == 'busyx', 2), (reports[-3:], field.text())
        bounce_keys(False)
        reader_keeps(); monitor('UnwatchKeyboard'); bus.signal_unsubscribe(heard); Gio.bus_unown_name(reader); pump(.3)
        assert measure(field, via_companion, 'afterreaderx')['inserts'] == 1, 'a paste after the screen reader must land once'
        report['paste']['besideScreenReader'] = beside_reader
    # Where the Shell has the keyboard itself, as for an open menu, a dialog with
    # buttons or the overview, no app would get a paste's keys and the words were
    # lost. The companion sends none there and says why, when VOCO asks before
    # its copy and when it pastes, and a paste lands once an app has the keyboard
    # again. Each is opened as a person does it.
    places = lambda: json.loads(call('Places').unpack()[0])
    def click_on(place, button=1):
        mousemove(round(place['x'] + place['width'] / 2), round(place['y'] + place['height'] / 2)); pump(.1)
        click(button); pump(.7)
    def mouse_button(pressed):
        remote.click(1, (pressed,))
    def drag_text():
        # The app's own drag, of its selected text. It takes the keys until it ends.
        field.command('copy draggedx', 'copied'); via_companion(); report_on(unsettled.pop())
        frame = places()['window']; x, y = frame['x'] + 30, frame['y'] + frame['height'] - 40
        mousemove(x, y); click(1); click(1); pump(.6)  # A press sooner would be a triple click's.
        mouse_button(True)
        for step in range(1, 9): mousemove(x + 6 * step, y + step); pump(.03)
        pump(.4)
    shell_has_it = {
        "VOCO's menu": (lambda: click_on(inspect()['indicator'], 3), escape),
        'the calendar': (lambda: click_on(places()['calendar']), escape),
        'quick settings': (lambda: click_on(places()['quickSettings']), escape),
        'the overview': (lambda: click_on(places()['overview']), lambda: (call('Overview'), pump(1))),
        'the top bar, from the keyboard': (lambda: (call('Focus', GLib.Variant('(b)', (True,))), pump(.3)),
                                           lambda: (call('Focus', GLib.Variant('(b)', (False,))), pump(.3))),
        "a drag of the app's text": (drag_text, lambda: (mouse_button(False), pump(.6))),
        # Mutter puts the pointer on a window that is moved like that.
        'a window moved from the keyboard': (lambda: (keys('key', 'alt+F7'), pump(.3)),
                                             lambda: (escape(), mousemove(799, 599, (1e5, 1e5)))),
    }
    shortcut_state('recording', None)
    for what, (begin, end) in shell_has_it.items():
        begin()
        field.command('copy lostx', 'copied')
        request_id, _ = hand_out('modifiers')
        assert report_on(request_id) == ('ShellHasKeyboard', (request_id,)), (what, reports[-3:])
        # A VOCO without that report waits as for a held modifier.
        unknown.append(True); request_id, _ = hand_out('modifiers')
        assert report_on(request_id) == ('ModifiersState', (request_id, False)), (what, reports[-3:])
        unknown.clear(); request_id, started = hand_out('paste')
        assert report_on(request_id) == ('PasteRefused', (request_id, 'ShellHasKeyboard')) and silent_since(started), (what, reports[-3:])
        end()
        request_id, _ = hand_out('modifiers')
        assert report_on(request_id) == ('ModifiersState', (request_id, True)), (what, reports[-3:])
        assert measure(field, via_companion, 'givenbackx')['landed'], f'{what}: a paste must land once it is over'
    # One that opens just after VOCO's answer, when the paste was once between its
    # Shift and its Insert, finds it typed.
    field.command('clear', 'cleared'); field.command('copy undermenux', 'copied')
    call('MenuAfter', GLib.Variant('(u)', (8,)))
    request_id, started = hand_out('paste')
    outcome = report_on(request_id)
    assert wait_for(lambda: field.text() == ('undermenux' if outcome[0] == 'PasteDone' else ''), 2), (outcome, field.text())
    assert outcome[0] == 'PasteDone' or not field.seen('shift', started), 'a refused paste sent its Shift'
    pump(.3); assert inspect()['menu']['open'], 'the menu must have opened'
    escape()
    assert measure(field, via_companion, 'afterundermenux')['landed'], 'Paste must work again after that menu'
    # A text field of the Shell's own takes a paste, and the keys still go to an
    # app whose own menu is open.
    for into, begin, end in (
            ('the search', lambda: (click_on(places()['overview']), click_on(places()['search'])), lambda: (call('Overview'), pump(1))),
            ('Alt+F2', lambda: (keys('key', 'alt+F2'), pump(.7)), escape)):
        field.command('copy spokenx', 'copied'); begin()
        assert places()['text'] == '', f'{into} must have the keyboard'
        request_id, started = hand_out('paste')
        assert report_on(request_id)[0] == 'PasteDone' and wait_for(lambda: places()['text'] == 'spokenx', 2), (into, reports[-3:], places()['text'])
        assert silent_since(started), into
        end()
    frame = places()['window']
    mousemove(frame['x'] + 30, frame['y'] + frame['height'] - 40); pump(.1); click(3); pump(.5)
    request_id, _ = hand_out('paste')
    assert report_on(request_id)[0] == 'PasteDone', reports[-3:]
    escape()
    assert measure(field, via_companion, 'afterownmenux')['landed'], "Paste must work again after the app's own menu"
    # A press of the shortcut toggles with a menu of the Shell's open too, and in
    # a dialog, which may ask for a password, it stops a dictation and starts
    # none. It did nothing in either, so the microphone stayed on without a word.
    def press_while(status, begin, end):
        shortcut_state(status, '<Super>x'); begin(); before = len(actions)
        keys('key', 'super+x'); pump(.3); sent = actions[before:]
        end(); return sent
    toggled = [('shortcut', '')]
    with_a_menu = {what: shell_has_it[what] for what in ("VOCO's menu", 'the calendar', 'quick settings', 'the overview')}
    with_a_menu['the screenshot tool'] = tuple(lambda opened=opened: (call('ScreenshotTool', GLib.Variant('(b)', (opened,))), pump(1.5)) for opened in (True, False))
    for what, opens in with_a_menu.items():
        for status in ('recording', 'processing', 'idle'):
            sent = press_while(status, *opens)
            assert sent == toggled, (what, status, sent)
    in_a_dialog = {'a dialog': tuple(lambda opened=opened: (call('Dialog', GLib.Variant('(b)', (opened,))), pump(1)) for opened in (True, False)),
                   'Alt+F2': (lambda: (keys('key', 'alt+F2'), pump(.7)), escape)}
    for what, opens in in_a_dialog.items():
        for status in ('starting', 'recording', 'processing', 'idle'):
            sent = press_while(status, *opens)
            assert sent == (toggled if status in ('starting', 'recording') else []), (what, status, sent)
    # Nor does one on the lock screen, whose top bar has menus too.
    before_attach = len(attached)
    locked = press_while('recording', lambda: (call('PushSessionMode', GLib.Variant('(s)', ('unlock-dialog',))), pump(1), click_on(places()['quickSettings'])),
                         lambda: (escape(), call('PopSessionMode', GLib.Variant('(s)', ('unlock-dialog',)))))
    assert locked == [], locked
    assert wait_for(lambda: len(attached) > before_attach, 5), 'the companion must attach again after the lock screen'
    # A click on the pill stops VOCO with a menu open as well: with VOCO's own,
    # and with another's, in whose place the pointer opens VOCO's on its way.
    for what in ("VOCO's menu", 'the calendar'):
        shortcut_state('recording', '<Super>x'); shell_has_it[what][0](); before = len(actions)
        click_on(inspect()['indicator'])
        assert actions[before:] == [('stop', state['stopSession'])] and not inspect()['menu']['open'], (what, actions[before:])
    report['shortcutWhileShellHasKeyboard'] = {'toggles': list(with_a_menu), 'onlyStops': list(in_a_dialog), 'lockScreen': False, 'pillClickStops': True}
    report['paste']['shellHasKeyboard'] = {'refused': [*shell_has_it], 'landsAfterwards': True,
                                          'olderVocoSeesModifier': True, 'taken': ['overview search', 'Alt+F2', "the app's own menu"]}
    shortcut_state('idle', None)
    field.close()
    report['paste'].update(refusals=['held modifier', 'Shell has the keyboard', 'unlock-dialog', 'disabled'], modifierRequests=True,
                           lettersTypedMeanwhile=len(typed))
    # Where nobody would get the keys, the words would be lost: the companion
    # says so before VOCO's copy and refuses the paste, and VOCO keeps them.
    def no_one_to_type_into(where):
        request_id, _ = hand_out('modifiers')
        assert report_on(request_id) == ('NoWindow', (request_id,)), (where, reports[-3:])
        # A VOCO without that report waits as for a held modifier.
        unknown.append(True); request_id, _ = hand_out('modifiers')
        assert report_on(request_id) == ('ModifiersState', (request_id, False)), (where, reports[-3:])
        unknown.clear(); request_id, started = hand_out('paste')
        while time.monotonic() < started + .1:
            assert not call('Modifiers').unpack()[0] & 1, f'{where}: a refused paste pressed Shift'
        assert report_on(request_id) == ('PasteRefused', (request_id, 'NoWindow')), (where, reports[-3:])
        report['paste']['refusals'].append(where)
    def lands(text): assert measure(field, via_companion, text)['landed'], f'{text}: the next paste must land'
    # The same, under XWayland: X11 apps get the paste too.
    displays = re.findall(r'Using public X11 display (:\d+)', (evidence / 'shell.log').read_text())
    authorities = sorted(Path(os.environ['XDG_RUNTIME_DIR']).glob('.mutter-Xwaylandauth.*'), key=lambda path: path.stat().st_mtime)
    assert displays and authorities, 'the Shell offers no XWayland'
    field = PasteField({**os.environ, 'GDK_BACKEND': 'x11', 'DISPLAY': displays[-1], 'XAUTHORITY': str(authorities[-1])})
    x11_runs = [measure(field, via_companion, f'xwayland{number}') for number in range(20)]
    # Ubuntu's desktop icons are a window in which GNOME's input method knows no
    # text field, as it knows none under XWayland. Mutter can pass the focus on
    # when a window's type changes, so the field takes it back.
    call('DesktopIcons', GLib.Variant('(b)', (True,))); pump(.3); field.focus(); no_one_to_type_into('desktop icons')
    call('DesktopIcons', GLib.Variant('(b)', (False,))); pump(.3); field.focus(); lands('anappinstead')
    field.close()
    assert all(r['landed'] and r['inserts'] == 1 and r['shift'] for r in x11_runs), x11_runs[:3]
    report['paste']['xwayland'] = {'pastes': len(x11_runs), 'requestToInsertMedianMs': round(statistics.median(r['ms'] for r in x11_runs), 2)}
    # Super may open the overview; test it only after all focused-field checks.
    for modifier in ('Alt_L', 'Alt_R', 'Control_L', 'Control_R', 'Shift_L', 'Shift_R', 'Super_L', 'Super_R'):
        keys('keydown', modifier);pump(.03)
        assert not modifiers_clear(), f'{modifier} must block streaming paste'
        keys('keyup', modifier);pump(.03)
        # A lone Super opens the overview, which then has the keyboard itself.
        if modifier.startswith('Super'): pump(.5);call('Overview');pump(1)
        assert modifiers_clear(), f'{modifier} release must restore paste readiness'
    Gio.bus_unown_name(owner);owner=None;call('Overview');pump(.4)
    window.destroy();pump(.2)
    owner=Gio.bus_own_name_on_connection(bus,'com.sergiopesch.voco.Panel',Gio.BusNameOwnerFlags.NONE,None,None)
    state.pop('shortcutAccelerator',None);pump(.4)
    # No window at all, as after the last one closes.
    assert wait_for(lambda: not call('FocusedWindow').unpack()[0], 3), 'a window still has the keyboard'
    no_one_to_type_into('no window')
    field = PasteField({**os.environ, 'GDK_BACKEND': 'wayland'})
    lands('windowopened')
    # Never where an app would take it: with a dialog that is gone and that the
    # Shell still counts, and under an app's popup, which has the keyboard even
    # while no window has the focus. Mutter lets one grab only for a key still down.
    call('StrayModal', GLib.Variant('(b)', (True,))); pump(.3); lands('straymodal')
    call('StrayModal', GLib.Variant('(b)', (False,))); pump(.3)
    F5_KEY = 63
    opened = time.monotonic(); mutter_keys.key(F5_KEY, True)
    assert wait_for(lambda: field.seen('menu', opened), 2), 'the menu did not open'
    mutter_keys.key(F5_KEY, False); pump(.3); call('Unfocus')
    assert wait_for(lambda: not call('FocusedWindow').unpack()[0], 2), 'a window still has the focus'
    request_id, started = hand_out('paste')
    assert report_on(request_id)[0] == 'PasteDone' and wait_for(lambda: field.seen('insert', started), 2), (reports[-3:], "an app's popup must take a paste")
    escape(); field.focus(); lands('popupclosed')
    field.close()
    report['shortcutProtection']={'realCompositorKeys':True,'idleConsumed':True,'heldChordTogglesOnce':True,'heldModifierWait':True,
        'everyStatusConsumed':True,'renewalGaps':renewal_gaps,'changedChordRegrabbed':True,'staleRepliesIsolated':True,
        'rejectedRenewalReleased':True,'unresponsiveAppReleasedAfter':unresponsive_released,'failedRenewalReattached':True,
        'disconnectReleased':True,'disableReleased':True,'unsupportedChordReleased':True,'noLegacyStopReservation':True,
        'alternateHotkey':True,'textPreserved':True}
    report['actions']=actions
    report['modifierGuard'] = {'callerAuthenticated': True, 'allEightModifiers': True,
        'heldStreamingSeparatorBlocked': True, 'releasePreservedText': True}
    if (root / 'voco').exists(): native_bridge()
    report['passed']=True
finally:
    (evidence/'results.json').write_text(json.dumps(report,indent=2))
    if app: app.terminate(); app.wait(timeout=10)
    if shell: shell.terminate(); shell.wait(timeout=10)
    if system:
        # GTK can hold GIO's shared system-bus connection, which by default
        # raises SIGTERM in this process once that bus goes away.
        try: Gio.bus_get_sync(Gio.BusType.SYSTEM, None).set_exit_on_close(False)
        except GLib.Error: pass
        system.terminate(); system.wait(timeout=5)
