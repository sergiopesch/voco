"""Explicit GNOME panel setup. Checking never changes desktop preferences."""
import json
from pathlib import Path
import sys
import time

UUID = 'voco-panel@sergiopesch.com'
# The companion's UUID until 2026.0.63. extensions.gnome.org publishes it under a
# namespace the maintainer owns, so setup moves an enabled earlier copy to UUID.
OLD_UUID = 'voco-panel@voco.local'
# The companion's version-name, which extensions.gnome.org keeps; it replaces
# version with its own upload number. Bump both with behavior changes that
# require reloading the running Shell companion.
COMPANION_VERSION = 27
PACKAGE = Path('/usr/share/gnome-shell/extensions') / UUID
# Every runtime file of the companion, as packaged; scripts/test-panel-setup.py
# compares it with the source directory and the Debian file map.
FILES = ('companion.js', 'extension.js', 'indicator.js', 'metadata.json', 'model.js', 'paster.js',
         'shortcut.js', 'stylesheet.css', 'version.js', 'voco-symbol.png')


def result(status, detail, can_enable=False):
    return dict(status=status, detail=detail, canEnable=can_enable)


# Tested Shell majors; keep in step with the companion's metadata.json.
SUPPORTED_SHELLS = ('46', '48', '50', '51')


def other_user_copy(data_dir):
    """A per-user copy of the companion that isn't this version, or None.

    GNOME Shell loads a UUID from the user's data folder in preference to the
    system's, so such a copy, from extensions.gnome.org or installed by hand,
    takes the package's place at every login."""
    folder = Path(data_dir) / 'gnome-shell' / 'extensions' / UUID
    if not folder.is_dir():
        return None
    try:
        metadata = json.loads((folder / 'metadata.json').read_text())
    except (OSError, ValueError):
        return folder
    if isinstance(metadata, dict) and metadata.get('version-name') == str(COMPANION_VERSION):
        return None
    return folder


def shown(folder):
    try:
        return '~/' + str(Path(folder).relative_to(Path.home()))
    except ValueError:
        return str(folder)


# GNOME turns off every extension the person added when its Shell crashes within
# a minute after sign-in (org.gnome.Shell-disable-extensions.service). Those of
# its session mode stay on, such as Ubuntu's dock. The command comes with GNOME;
# the Extensions app doesn't come with Ubuntu. Either loads the panel at once.
EXTENSIONS_OFF = ("The GNOME extensions you added are turned off, VOCO's panel too. GNOME does that by itself "
                  'when it crashes soon after you sign in. Turn them on in the Extensions app, or with this '
                  'command in a terminal: gsettings set org.gnome.shell disable-user-extensions false')


def classify(version, installed, info, enabled, globally_disabled, user_copy=None):
    if version.split('.')[0] not in SUPPORTED_SHELLS:
        return result('unsupported', 'The VOCO panel supports GNOME 46, 48, 50 and 51. Dictation still works, but without the panel the focused app also receives the shortcut. To avoid that, choose another shortcut in VOCO and configure it in your desktop to run voco --toggle.')
    if not installed:
        return result('missing', 'The VOCO panel files are missing. Reinstall the complete VOCO package.')
    if globally_disabled:
        return result('blocked', EXTENSIONS_OFF)
    # Never removed here: the folder is the user's, and only they know where it came from.
    if user_copy is not None:
        return result('blocked', f"Another copy of the VOCO panel, in {shown(user_copy)}, takes the place of the one VOCO installed, and it isn't the version this VOCO needs. Remove that folder, then save your work and sign out and back in.")
    if info.get('state') == 1:
        if info.get('version-name') != str(COMPANION_VERSION):
            return result('restart', 'Panel update installed. Save your work, then sign out and back in to load the current panel and shortcut.')
        return result('active', 'Live panel bars and Stop are active.')
    if info.get('state') == 3:
        return result('error', 'GNOME could not load the VOCO panel. Sign out and back in, then check Extensions.')
    # Out of date: Shell read an older companion's metadata at login, before this
    # one replaced it (after a distribution upgrade, for example). The supported
    # majors match the installed metadata, so the next login loads this one.
    if info.get('state') == 4 and enabled:
        return result('restart', 'Panel update installed. Save your work, then sign out and back in to load the current panel and shortcut.')
    if enabled:
        return result('restart', 'Panel enabled. Sign out and back in to load it; saving your work first is recommended.')
    return result('disabled', 'Enable live microphone bars and the VOCO menu in your top panel.', True)


def enabled_with_companion(enabled):
    """The enabled extensions with this companion and without its earlier UUID."""
    kept = [uuid for uuid in enabled if uuid != OLD_UUID]
    return kept if UUID in kept else [*kept, UUID]


def disabled_without_companion(disabled):
    """GNOME's disabled extensions without this companion: every other entry, in its order."""
    return [uuid for uuid in disabled if uuid != UUID]


# A policy that locks GNOME's disabled list with the companion on it. Shell's
# EnableExtension, which the Extensions app's switch calls too, answers true
# there and changes nothing, so no setup loads the panel.
KEPT_OFF = ('Your desktop policy keeps the VOCO panel turned off, so neither VOCO nor the '
            'Extensions app can turn it on. Contact your administrator.')


def check(enable=False):
    # Query the running shell, not a potentially different installed shell version.
    import gi
    gi.require_version('Gio', '2.0')
    from gi.repository import Gio, GLib
    # VOCO answers other-desktop itself before starting this helper.
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

    def call(interface, method, parameters):
        return bus.call_sync('org.gnome.Shell', '/org/gnome/Shell', interface, method,
                             parameters, None, Gio.DBusCallFlags.NO_AUTO_START, 700, None).unpack()[0]

    version = call('org.freedesktop.DBus.Properties', 'Get',
                   GLib.Variant('(ss)', ('org.gnome.Shell.Extensions', 'ShellVersion')))
    if isinstance(version, GLib.Variant):
        version = version.unpack()
    info = call('org.gnome.Shell.Extensions', 'GetExtensionInfo', GLib.Variant('(s)', (UUID,)))
    info = {key: value.unpack() if isinstance(value, GLib.Variant) else value for key, value in info.items()}
    settings = Gio.Settings.new('org.gnome.shell')
    enabled = list(settings.get_strv('enabled-extensions'))
    # Shell loads no UUID on this list, whatever the enabled one says, and
    # `gnome-extensions disable` and the Extensions app's switch put it there.
    # Reported as enabled, a companion on it would await a sign-in forever.
    disabled = list(settings.get_strv('disabled-extensions'))
    installed = all((PACKAGE / name).is_file() for name in FILES)
    status = classify(version, installed, info, UUID in enabled and UUID not in disabled,
                      settings.get_boolean('disable-user-extensions'),
                      other_user_copy(GLib.get_user_data_dir()))
    if enable and status['canEnable']:
        if not settings.is_writable('enabled-extensions'):
            return result('blocked', 'Your desktop policy prevents enabling extensions. Contact your administrator.')
        if UUID in disabled and not settings.is_writable('disabled-extensions'):
            return result('blocked', KEPT_OFF)
        if info:
            if not call('org.gnome.Shell.Extensions', 'EnableExtension', GLib.Variant('(s)', (UUID,))):
                return result('error', 'GNOME could not enable the panel. Check VOCO in Extensions.')
            if OLD_UUID in enabled:
                settings.set_strv('enabled-extensions', enabled_with_companion(settings.get_strv('enabled-extensions')))
                Gio.Settings.sync()
            for _ in range(5):
                time.sleep(.1)
                context = GLib.MainContext.default()
                for _ in range(64):
                    if not context.pending():
                        break
                    context.iteration(False)
                current = check(False)
                if current['status'] in ('active', 'error', 'blocked', 'restart'):
                    return current
            return result('pending', 'Panel activation requested. Check again in a moment.')
        # Only this extension is added, and only it leaves the disabled list,
        # which Shell's EnableExtension clears for a UUID it has found and
        # refuses for one it hasn't. A newly installed system extension is
        # discovered at next login; never restart Shell or change the global switch.
        if UUID in disabled and not settings.set_strv('disabled-extensions', disabled_without_companion(disabled)):
            return result('error', 'GNOME could not save panel activation. Check again in Extensions.')
        if not settings.set_strv('enabled-extensions', enabled_with_companion(enabled)):
            return result('error', 'GNOME could not save panel activation. Check again in Extensions.')
        Gio.Settings.sync()
        return check(False)
    return status


def main():
    try:
        status = check('--enable' in sys.argv[1:])
    except Exception:
        status = result('unavailable', 'Panel status is unavailable. Open Extensions to check VOCO. The shortcut that starts a dictation also stops it, and VOCO opens from the app menu.')
    print(json.dumps(status))


if __name__ == '__main__':
    main()
