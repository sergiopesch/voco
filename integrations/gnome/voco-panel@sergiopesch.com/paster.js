import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {SHELL_MAJOR} from './version.js';

// A paste sends only these, evdev codes as VOCO's uinput keyboard declares them.
const KEY_SHIFT = 42;
const KEY_INSERT = 110;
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

// Types VOCO's paste through one Clutter virtual keyboard inside the Shell: no
// device to settle, portal dialog or screen-sharing indicator. GNOME disables
// the extension at the lock screen, so it can't type there.
export class Paster {
    // report(method, parameters) sends PasteDone or PasteRefused to VOCO.
    constructor(report) {
        this._report = report;
        this._keyboard = null;
    }

    // Shift, Insert and their releases, all in one turn of the Shell's main
    // loop. Mutter's input thread takes keys that wait together before it reads
    // the keyboards again, so no key the person presses gets this Shift: with
    // 12 ms between the keys Super+L became Super+Shift+L, which locks nothing.
    // Then PasteDone with the Insert press's monotonic time for VOCO's
    // paste-read detection, or PasteRefused with the reason.
    paste(id) {
        const refuse = reason => this._report('PasteRefused', new GLib.Variant('(us)', [id, reason]));
        // GNOME 48 and later reach the seat through the stage's context; GNOME 51
        // removed Clutter.get_default_backend(), which GNOME 46 still needs.
        const backend = SHELL_MAJOR >= 48 ? global.stage.context.get_backend() : Clutter.get_default_backend();
        this._keyboard ??= backend.get_default_seat().create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        const key = (code, state) => this._keyboard.notify_key(GLib.get_monotonic_time(), code, state);
        if (shellHasKeyboard()) {
            refuse('ShellHasKeyboard');
            return;
        }
        // The last thing before the keys: a modifier would make the paste another
        // chord, which types nothing.
        if (!modifiersClear()) {
            refuse('ModifiersHeld');
            return;
        }
        key(KEY_SHIFT, Clutter.KeyState.PRESSED);
        key(KEY_INSERT, Clutter.KeyState.PRESSED);
        const insertUs = GLib.get_monotonic_time();
        key(KEY_INSERT, Clutter.KeyState.RELEASED);
        key(KEY_SHIFT, Clutter.KeyState.RELEASED);
        // One that went down since may have been ahead of them.
        if (modifiersClear(MODIFIERS_UNDER_SHIFT))
            this._report('PasteDone', new GLib.Variant('(ut)', [id, insertUs]));
        else
            refuse('ModifierWentDown');
    }

    destroy() {
        this._keyboard = null;
    }
}
