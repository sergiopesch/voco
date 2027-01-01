import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {SHELL_MAJOR} from './version.js';

// A paste sends only these, evdev codes as VOCO's uinput keyboard declares
// them, with VOCO's 12 ms between events.
const KEY_LEFTSHIFT = 42;
const KEY_RIGHTSHIFT = 54;
const KEY_INSERT = 110;
const PASTE_GAP_MS = 12;
// GNOME's keyboard option that makes the left Shift switch layouts: pressed for
// a paste it would do that, and the app would get a plain Insert.
const LEFT_SHIFT_SWITCHES = 'grp:lshift_toggle';
// What a held shortcut leaves pressed: Shift+Insert under it is another chord.
const MODIFIERS = Clutter.ModifierType.SHIFT_MASK | Clutter.ModifierType.CONTROL_MASK |
    Clutter.ModifierType.MOD1_MASK | Clutter.ModifierType.SUPER_MASK |
    Clutter.ModifierType.META_MASK | Clutter.ModifierType.HYPER_MASK |
    Clutter.ModifierType.MOD4_MASK | Clutter.ModifierType.MOD5_MASK;
// The same under a paste's own Shift, which the compositor then reports too.
const MODIFIERS_UNDER_SHIFT = MODIFIERS & ~Clutter.ModifierType.SHIFT_MASK;

// Observes compositor state; never synthesizes releases of the user's keys.
export function modifiersClear(modifiers = MODIFIERS) {
    return (global.get_pointer()[2] & modifiers) === 0;
}

// Whether the keys typed now go to the Shell and not to an app. A Shell actor
// with the key focus takes them, as in an open menu or dialog or a panel used
// from the keyboard; only a text field of the Shell, such as the overview's
// search, takes a paste as an app does. With no actor focused the overview takes
// them, a window being moved, or a drag, whose grab of the stage has the button
// down. That grab alone doesn't tell: an app's own popup has one too, and its
// text field gets the keys.
export function shellHasKeyboard() {
    // With no actor focused GNOME 46 answers with the stage, later ones with null.
    const focus = global.stage.get_key_focus();
    if (focus && focus !== global.stage)
        return !(focus instanceof Clutter.Text && focus.editable);
    return Main.modalCount > 0 || global.display.is_grabbed() ||
        (global.stage.get_grab_actor() !== null &&
            (global.get_pointer()[2] & Clutter.ModifierType.BUTTON1_MASK) !== 0);
}

// Why a paste can't go out now, as PasteRefused tells VOCO, or null.
function refusal(modifiers = MODIFIERS) {
    if (!modifiersClear(modifiers))
        return 'ModifiersHeld';
    return shellHasKeyboard() ? 'ShellHasKeyboard' : null;
}

// Types VOCO's paste through one Clutter virtual keyboard inside the Shell: no
// device to settle, portal dialog or screen-sharing indicator. GNOME disables
// the extension at the lock screen, so it can't type there.
export class Paster {
    // report(method, parameters) sends PasteDone or PasteRefused to VOCO.
    constructor(report) {
        this._report = report;
        this._keyboard = null;
        this._paste = null;
        this._inputSources = new Gio.Settings({schema_id: 'org.gnome.desktop.input-sources'});
    }

    // Shift, Insert and their releases, PASTE_GAP_MS apart, then PasteDone with
    // the Insert press's monotonic time for VOCO's paste-read detection. A
    // refusal sends no Insert and says why: before the gesture no key at all,
    // and under its Shift only that Shift, which comes back up alone. The right
    // Shift is pressed where the left one switches layouts.
    paste(id) {
        if (this._paste) {
            this._report('PasteRefused', new GLib.Variant('(us)', [id, 'Busy']));
            return;
        }
        const refused = refusal();
        if (refused) {
            this._report('PasteRefused', new GLib.Variant('(us)', [id, refused]));
            return;
        }
        // GNOME 48 and later reach the seat through the stage's context; GNOME 51
        // removed Clutter.get_default_backend(), which GNOME 46 still needs.
        const backend = SHELL_MAJOR >= 48 ? global.stage.context.get_backend() : Clutter.get_default_backend();
        this._keyboard ??= backend.get_default_seat().create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        const keyboard = this._keyboard;
        const paste = {id, sourceId: 0, held: new Set(), insertUs: 0};
        this._paste = paste;
        const shift = this._inputSources.get_strv('xkb-options').includes(LEFT_SHIFT_SWITCHES)
            ? KEY_RIGHTSHIFT : KEY_LEFTSHIFT;
        const key = (code, pressed) => {
            keyboard.notify_key(GLib.get_monotonic_time(), code,
                pressed ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED);
            if (pressed)
                paste.held.add(code);
            else
                paste.held.delete(code);
        };
        const steps = [
            () => key(shift, true),
            () => {
                // A modifier that went down under this Shift, as the shortcut's
                // does when it is pressed to stop just as words go out, would
                // make the paste another chord, which types nothing. A menu that
                // opened meanwhile would take the Insert.
                const refusedNow = refusal(MODIFIERS_UNDER_SHIFT);
                if (refusedNow) {
                    key(shift, false);
                    return refusedNow;
                }
                key(KEY_INSERT, true);
                paste.insertUs = GLib.get_monotonic_time();
                return null;
            },
            () => key(KEY_INSERT, false),
            () => key(shift, false),
        ];
        let next = 0;
        const run = () => {
            paste.sourceId = 0;
            const refusedNow = steps[next++]();
            if (refusedNow) {
                this._paste = null;
                this._report('PasteRefused', new GLib.Variant('(us)', [id, refusedNow]));
                return GLib.SOURCE_REMOVE;
            }
            if (next < steps.length) {
                paste.sourceId = GLib.timeout_add(GLib.PRIORITY_HIGH, PASTE_GAP_MS, run);
                return GLib.SOURCE_REMOVE;
            }
            this._paste = null;
            this._report('PasteDone', new GLib.Variant('(ut)', [id, paste.insertUs]));
            return GLib.SOURCE_REMOVE;
        };
        run();
    }

    // Stops a gesture in progress and releases what it holds, so no key stays
    // down. Returns its request ID, which VOCO must hear was cut short, or null.
    cancel() {
        const paste = this._paste;
        if (!paste)
            return null;
        this._paste = null;
        if (paste.sourceId)
            GLib.Source.remove(paste.sourceId);
        for (const code of paste.held)
            this._keyboard.notify_key(GLib.get_monotonic_time(), code, Clutter.KeyState.RELEASED);
        return paste.id;
    }

    destroy() {
        this.cancel();
        this._keyboard = null;
        this._inputSources = null;
    }
}
