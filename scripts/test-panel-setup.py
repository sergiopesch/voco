"""Panel setup must distinguish installation, activation and session restart."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('panel_setup', ROOT / 'apps/desktop/src-tauri/resources/voco_gnome_panel.py')
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)


class Shell:
    """What setup reaches of a GNOME session: org.gnome.shell's two lists and
    the Shell's Extensions interface, as GNOME's extensionSystem.js keeps them.
    Stands in for GI, so the suite needs neither PyGObject nor a session."""

    def __init__(self, enabled=(), disabled=(), known=None, locked=(), version='46.0'):
        self.keys = {'enabled-extensions': list(enabled), 'disabled-extensions': list(disabled)}
        # GetExtensionInfo's answer for the companion; None while Shell hasn't found it.
        self.known = known
        self.locked = set(locked)
        self.version = version
        self.asked = []
        self.saved = []

    def loads(self, uuid):
        # _getEnabledExtensions: the disabled list takes precedence.
        return uuid in self.keys['enabled-extensions'] and uuid not in self.keys['disabled-extensions']

    def enable(self, uuid):
        # enableExtension: false for a UUID Shell hasn't found; otherwise both
        # lists are set, and true is returned whether or not a write was allowed.
        if self.known is None or uuid != panel.UUID:
            return False
        if 'disabled-extensions' not in self.locked:
            self.keys['disabled-extensions'] = [item for item in self.keys['disabled-extensions'] if item != uuid]
        if 'enabled-extensions' not in self.locked and uuid not in self.keys['enabled-extensions']:
            self.keys['enabled-extensions'].append(uuid)
        if self.loads(uuid) and self.known['state'] in (2, 6):
            self.known['state'] = 1
        return True

    def call_sync(self, name, path, interface, method, parameters, *rest):
        self.asked.append(method)
        if method == 'Get':
            return Variant('(v)', (self.version,))
        if method == 'GetExtensionInfo':
            return Variant('(a{sv})', (dict(self.known or {}),))
        assert method == 'EnableExtension', method
        return Variant('(b)', (self.enable(parameters.unpack()[0]),))

    # Gio.Settings
    def get_strv(self, key):
        return list(self.keys[key])

    def set_strv(self, key, value):
        if key in self.locked:
            return False
        self.saved.append((key, list(value)))
        self.keys[key] = list(value)
        return True

    def get_boolean(self, key):
        assert key == 'disable-user-extensions', key
        return False

    def is_writable(self, key):
        return key not in self.locked


class Variant:
    def __init__(self, signature, value):
        self.value = value

    def unpack(self):
        return self.value


@contextlib.contextmanager
def session(shell):
    """Run panel.check against SHELL, with the companion's files in place."""
    settings = types.SimpleNamespace(new=lambda schema: shell, sync=lambda: None)
    gio = types.SimpleNamespace(bus_get_sync=lambda *args: shell, Settings=settings,
                                BusType=types.SimpleNamespace(SESSION=1),
                                DBusCallFlags=types.SimpleNamespace(NO_AUTO_START=1))
    idle = types.SimpleNamespace(pending=lambda: False, iteration=lambda block: False)
    with tempfile.TemporaryDirectory() as data:
        glib = types.SimpleNamespace(Variant=Variant, get_user_data_dir=lambda: data,
                                     MainContext=types.SimpleNamespace(default=lambda: idle))
        gi = types.ModuleType('gi')
        gi.require_version = lambda name, version: None
        gi.repository = types.ModuleType('gi.repository')
        gi.repository.Gio, gi.repository.GLib = gio, glib
        with mock.patch.dict(sys.modules, {'gi': gi, 'gi.repository': gi.repository}), \
                mock.patch.object(panel, 'PACKAGE', ROOT / 'integrations/gnome' / panel.UUID), \
                mock.patch.object(panel.time, 'sleep', lambda seconds: None):
            yield


class PanelSetupTests(unittest.TestCase):
    def test_supported_fresh_install_can_be_enabled(self):
        for version in ['46.0', '48.7', '50.1', '50.5']:
            self.assertEqual(panel.classify(version, True, {}, False, False)['canEnable'], True, version)

    def test_enabling_moves_an_earlier_uuid_to_this_one(self):
        old, new = panel.OLD_UUID, panel.UUID
        self.assertEqual(panel.enabled_with_companion(['other@example.com', old]), ['other@example.com', new])
        self.assertEqual(panel.enabled_with_companion([new, old]), [new])
        self.assertEqual(panel.enabled_with_companion([]), [new])

    def test_supported_majors_match_the_companion_metadata(self):
        import json
        metadata = json.loads((ROOT / 'integrations/gnome' / panel.UUID / 'metadata.json').read_text())
        self.assertEqual(tuple(metadata['shell-version']), panel.SUPPORTED_SHELLS)

    def test_saved_activation_is_not_claimed_as_active_until_shell_loads_it(self):
        self.assertEqual(panel.classify('46.0', True, {}, True, False)['status'], 'restart')
        current = {'state': 1, 'version-name': str(panel.COMPANION_VERSION)}
        self.assertEqual(panel.classify('46.0', True, current, True, False)['status'], 'active')

    def test_a_copy_from_extensions_gnome_org_is_current_under_its_upload_number(self):
        # The site replaces version with its own upload number and keeps version-name.
        uploaded = {'state': 1, 'version': 3.0, 'version-name': str(panel.COMPANION_VERSION)}
        self.assertEqual(panel.classify('50.1', True, uploaded, True, False)['status'], 'active')

    def test_loaded_old_or_unknown_companion_requires_session_restart(self):
        # Copies before 2026.0.64 have only version, which GNOME reports as a double.
        for info in [{}, {'version': float(panel.COMPANION_VERSION)}, {'version': panel.COMPANION_VERSION},
                     {'version-name': str(panel.COMPANION_VERSION - 1)},
                     {'version-name': str(panel.COMPANION_VERSION + 1)},
                     {'version-name': panel.COMPANION_VERSION}]:
            status = panel.classify('46.0', True, {'state': 1, **info}, True, False)
            self.assertEqual(status['status'], 'restart', info)
            self.assertFalse(status['canEnable'])
        import json
        metadata = json.loads((ROOT / 'integrations/gnome' / panel.UUID / 'metadata.json').read_text())
        self.assertEqual(metadata['version-name'], str(panel.COMPANION_VERSION))
        self.assertNotIn('version', metadata, 'extensions.gnome.org sets version itself')

    def test_missing_package_and_shell_errors_do_not_offer_false_activation(self):
        for installed, state, expected in [(False, 1, 'missing'), (True, 3, 'error')]:
            result = panel.classify('46.0', installed, {'state': state}, False, False)
            self.assertEqual(result['status'], expected)
            self.assertFalse(result['canEnable'])

    def test_out_of_date_companion_from_before_an_upgrade_is_replaced_at_next_login(self):
        old = {'state': 4, 'version': panel.COMPANION_VERSION - 3}
        disabled = panel.classify('50.1', True, old, False, False)
        self.assertEqual(disabled['status'], 'disabled')
        self.assertTrue(disabled['canEnable'])
        enabled = panel.classify('50.1', True, old, True, False)
        self.assertEqual(enabled['status'], 'restart')
        self.assertFalse(enabled['canEnable'])
        self.assertIn('sign out and back in', enabled['detail'])
        self.assertEqual(panel.classify('50.1', False, old, True, False)['status'], 'missing')

    def test_global_policy_and_unsupported_shell_are_preserved(self):
        # Setup never changes the switch for the person's extensions. It names a remedy that
        # works without the Extensions app, which Ubuntu doesn't install, and doesn't call
        # all extensions off: Ubuntu's own stay on.
        turned_off = panel.classify('46.0', True, {'state': 1}, True, True)
        self.assertEqual((turned_off['status'], turned_off['canEnable']), ('blocked', False))
        self.assertTrue(turned_off['detail'].startswith('The GNOME extensions you added are turned off'), turned_off['detail'])
        self.assertTrue(turned_off['detail'].endswith(': gsettings set org.gnome.shell disable-user-extensions false'), turned_off['detail'])
        for version in ['45.9', '47.0', '49.2', '52.0']:
            status = panel.classify(version, True, {}, False, False)
            self.assertEqual(status['status'], 'unsupported')
            self.assertFalse(status['canEnable'])
            self.assertIn('Dictation still works', status['detail'])
            self.assertIn('configure it in your desktop to run voco --toggle', status['detail'])
        for major in panel.SUPPORTED_SHELLS:
            self.assertTrue(panel.classify(major + '.0', True, {}, False, False)['canEnable'], major)

    def test_a_per_user_copy_of_another_version_is_named_and_kept(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as data:
            folder = Path(data) / 'gnome-shell/extensions' / panel.UUID
            self.assertIsNone(panel.other_user_copy(data))
            folder.mkdir(parents=True)
            self.assertEqual(panel.other_user_copy(data), folder, 'a copy without metadata')
            for name, expected in [(str(panel.COMPANION_VERSION - 1), folder), (str(panel.COMPANION_VERSION + 1), folder),
                                   (panel.COMPANION_VERSION, folder), (str(panel.COMPANION_VERSION), None)]:
                (folder / 'metadata.json').write_text(json.dumps({'uuid': panel.UUID, 'version-name': name}))
                self.assertEqual(panel.other_user_copy(data), expected, name)
            (folder / 'metadata.json').write_text('[')
            self.assertEqual(panel.other_user_copy(data), folder)
            self.assertTrue(folder.is_dir(), 'setup never removes it')
        # GNOME may still report the current version loaded: the next login loads the other copy.
        current = {'state': 1, 'version-name': str(panel.COMPANION_VERSION)}
        for info, enabled in [(current, True), ({'state': 1, 'version-name': '18'}, True), ({}, False)]:
            status = panel.classify('50.1', True, info, enabled, False, Path.home() / '.local/share/gnome-shell/extensions' / panel.UUID)
            self.assertEqual(status['status'], 'blocked', info)
            self.assertFalse(status['canEnable'], 'enabling would load the other copy')
            self.assertIn(f'~/.local/share/gnome-shell/extensions/{panel.UUID}', status['detail'])
            self.assertIn('Remove that folder', status['detail'])
        self.assertIn('/srv/data/', panel.classify('50.1', True, {}, True, False, Path('/srv/data/x'))['detail'])
        self.assertEqual(panel.classify('50.1', False, {}, True, False, Path('/x'))['status'], 'missing')

    def test_every_state_reads_as_before_while_gnome_keeps_the_companion_on(self):
        current, old = str(panel.COMPANION_VERSION), str(panel.COMPANION_VERSION - 1)
        matrix = [({}, False, 'disabled'), ({}, True, 'restart'),
                  ({'state': 1, 'version-name': current}, True, 'active'),
                  ({'state': 1, 'version-name': old}, True, 'restart'),
                  ({'state': 2}, False, 'disabled'), ({'state': 2}, True, 'restart'),
                  ({'state': 3}, False, 'error'), ({'state': 3}, True, 'error'),
                  ({'state': 4}, False, 'disabled'), ({'state': 4}, True, 'restart'),
                  ({'state': 6}, False, 'disabled'), ({'state': 6}, True, 'restart')]
        for info, enabled, expected in matrix:
            status = panel.classify('46.0', True, info, enabled, False)
            self.assertEqual((status['status'], status['canEnable']), (expected, expected == 'disabled'), info)
            # Another extension on GNOME's disabled list says nothing of the companion.
            for disabled in ([], ['other@example.com']):
                shell = Shell(['first@example.com', panel.UUID] if enabled else ['first@example.com'], disabled,
                              dict(info) if info else None)
                with session(shell):
                    self.assertEqual(panel.check(False), status, (info, enabled, disabled))
                self.assertEqual(shell.saved, [], 'a check changes nothing')
                self.assertNotIn('EnableExtension', shell.asked)

    def test_enabling_a_companion_gnome_never_turned_off_leaves_the_disabled_list_alone(self):
        shell = Shell(['first@example.com'], ['other@example.com'])
        with session(shell):
            self.assertEqual(panel.check(True)['status'], 'restart')
        self.assertEqual(shell.saved, [('enabled-extensions', ['first@example.com', panel.UUID])])

    def test_setup_takes_the_companion_and_only_it_off_gnomes_disabled_list(self):
        # `gnome-extensions disable`, which removal's steps name, and the Extensions
        # app leave the UUID on the disabled list, which Shell reads first. With
        # VOCO removed and installed again, Shell hasn't found the companion yet,
        # so setup writes the lists itself.
        others = ['first@example.com', 'last@example.com']
        for enabled in (['other@example.com'], ['other@example.com', panel.UUID]):
            shell = Shell(enabled, ['first@example.com', panel.UUID, 'last@example.com'])
            with session(shell):
                checked = panel.check(False)
                # Never `restart`: no sign-in loads a companion GNOME keeps off.
                self.assertEqual((checked['status'], checked['canEnable']), ('disabled', True), enabled)
                self.assertEqual(shell.saved, [], 'a check changes nothing')
                setup = panel.check(True)
            self.assertEqual((setup['status'], setup['canEnable']), ('restart', False), enabled)
            self.assertIn('Sign out and back in', setup['detail'])
            self.assertEqual(shell.keys, {'enabled-extensions': ['other@example.com', panel.UUID],
                                          'disabled-extensions': others}, enabled)
            self.assertNotIn('EnableExtension', shell.asked, 'Shell refuses a UUID it has not found')
            self.assertTrue(shell.loads(panel.UUID), 'the next sign-in loads it')
        self.assertEqual(panel.disabled_without_companion([panel.OLD_UUID, panel.UUID, 'a@b', panel.UUID]),
                         [panel.OLD_UUID, 'a@b'])
        self.assertEqual(panel.disabled_without_companion([]), [])

    def test_a_companion_shell_found_and_keeps_off_is_enabled_through_shell(self):
        # INITIALIZED (6) after a sign-in with the UUID on the disabled list,
        # INACTIVE (2) once it was turned off while loaded.
        for state in (6, 2):
            for enabled in ([], [panel.UUID]):
                shell = Shell(enabled, [panel.UUID, 'other@example.com'],
                              {'state': state, 'version-name': str(panel.COMPANION_VERSION)})
                with session(shell):
                    checked = panel.check(False)
                    self.assertEqual((checked['status'], checked['canEnable']), ('disabled', True), (state, enabled))
                    self.assertNotIn('EnableExtension', shell.asked)
                    self.assertEqual(panel.check(True)['status'], 'active', (state, enabled))
                self.assertEqual(shell.asked.count('EnableExtension'), 1)
                # Shell's own EnableExtension clears its list; setup writes nothing beside it.
                self.assertEqual(shell.saved, [])
                self.assertEqual(shell.keys, {'enabled-extensions': [panel.UUID],
                                              'disabled-extensions': ['other@example.com']})
        # A copy Shell marked out of date at login is enabled the same way, and awaits that login.
        shell = Shell([panel.UUID], [panel.UUID], {'state': 4, 'version-name': str(panel.COMPANION_VERSION - 3)})
        with session(shell):
            self.assertEqual(panel.check(False)['status'], 'disabled')
            setup = panel.check(True)
        self.assertEqual(setup['status'], 'restart')
        self.assertIn('Panel update installed', setup['detail'])
        self.assertEqual((shell.asked.count('EnableExtension'), shell.keys['disabled-extensions']), (1, []))

    def test_a_locked_disabled_list_names_the_policy_and_the_extensions_app(self):
        # A policy's lock: Shell's EnableExtension, which the Extensions app's
        # switch calls too, answers true there and leaves the companion off.
        for known in (None, {'state': 6, 'version-name': str(panel.COMPANION_VERSION)}):
            for enabled in (['other@example.com'], ['other@example.com', panel.UUID]):
                before = {'enabled-extensions': enabled, 'disabled-extensions': [panel.UUID]}
                shell = Shell(enabled, [panel.UUID], known and dict(known), locked=['disabled-extensions'])
                with session(shell):
                    setup = panel.check(True)
                    self.assertEqual((setup['status'], setup['canEnable']), ('blocked', False), (known, enabled))
                    self.assertIn('policy keeps the VOCO panel turned off', setup['detail'])
                    self.assertIn('Extensions app', setup['detail'])
                    self.assertIn('Contact your administrator', setup['detail'])
                    # Never as awaiting a sign-in, at setup or at a later check.
                    self.assertNotEqual(panel.check(False)['status'], 'restart')
                # Enabled beside an entry that keeps it off, it would promise a panel no sign-in loads.
                self.assertEqual((shell.saved, shell.keys), ([], before))
                self.assertNotIn('EnableExtension', shell.asked)
        # The lock matters only while the companion is on the list.
        shell = Shell([], ['other@example.com'], locked=['disabled-extensions'])
        with session(shell):
            self.assertEqual(panel.check(True)['status'], 'restart')
        self.assertEqual(shell.keys, {'enabled-extensions': [panel.UUID], 'disabled-extensions': ['other@example.com']})
        # A policy on the enabled list keeps its own message.
        shell = Shell([], [panel.UUID], locked=['enabled-extensions'])
        with session(shell):
            self.assertIn('Your desktop policy prevents enabling extensions', panel.check(True)['detail'])
        self.assertEqual(shell.saved, [])

    def test_a_check_that_fails_names_no_tray_menu(self):
        # GNOME on Debian 13 and Fedora 44 shows no tray icons.
        import json
        printed = io.StringIO()
        with mock.patch.object(panel, 'check', side_effect=RuntimeError('no session bus')), \
                contextlib.redirect_stdout(printed):
            panel.main()
        status = json.loads(printed.getvalue())
        self.assertEqual(status['status'], 'unavailable')
        self.assertNotIn('tray', status['detail'])
        self.assertIn('The shortcut that starts a dictation also stops it', status['detail'])

    def test_debian_maps_every_runtime_extension_file(self):
        import json
        import subprocess
        source = f'integrations/gnome/{panel.UUID}/'
        tracked = subprocess.check_output(['git', 'ls-files', '-z', '--', source], cwd=ROOT).decode()
        self.assertEqual(sorted(name.removeprefix(source) for name in tracked.split('\0') if name), sorted(panel.FILES))
        config = json.loads((ROOT / 'apps/desktop/src-tauri/tauri.conf.json').read_text())
        files = config['bundle']['linux']['deb']['files']
        installed = f'/usr/share/gnome-shell/extensions/{panel.UUID}/'
        self.assertEqual(sorted(target.removeprefix(installed) for target in files if target.startswith(installed)),
                         sorted(panel.FILES))
        for name in panel.FILES:
            self.assertEqual((ROOT / 'apps/desktop/src-tauri' / files[installed + name]).resolve(),
                             ROOT / 'integrations/gnome' / panel.UUID / name)


if __name__ == '__main__':
    unittest.main()
