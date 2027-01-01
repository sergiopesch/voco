import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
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
// The name Orca takes to get its keys from GNOME 48 and later on Wayland.
const SCREEN_READER = 'org.gnome.Orca.KeyboardMonitor';
// How long a paste beside it waits for GNOME to take its first Insert, where
// GNOME took the last paste's: an input method gets each key first.
const FIRST_INSERT_WAIT_MS = 200;
// Added to the delay of Bounce Keys, under which GNOME ignores a key that is
// pressed again sooner.
const BOUNCE_MARGIN_MS = 20;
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

// A press of Insert that nothing acts on, for a paste beside a screen reader.
// Orca keeps Insert as its own key, in one of its two keyboard layouts. GNOME
// then gives it every Insert, and the app only one that is pressed again within
// the keyboard's repeat delay, as Orca's users do. Which layout it has, no
// program can ask for surely, and an app that gets both presses pastes twice. So
// for the first one GNOME holds Shift+Insert as a shortcut: Orca takes it or
// GNOME does, and the paste's own Insert after it goes to the app. Only a window
// that GNOME lets have every shortcut, as a virtual machine's may, gets both in
// Orca's other layout, and from GNOME 51 in either. `taken` says whether GNOME has
// taken it. Returns null where the shortcut is another program's already.
function swallowInsert() {
    const action = global.display.grab_accelerator('<Shift>Insert', Meta.KeyBindingFlags.IGNORE_AUTOREPEAT);
    if (action === Meta.KeyBindingAction.NONE)
        return null;
    const name = Meta.external_binding_name_for_action(action);
    Main.wm.allowKeybinding(name, Shell.ActionMode.ALL);
    const swallow = {taken: false};
    const signal = global.display.connect('accelerator-activated', (_, activated) => (swallow.taken ||= activated === action));
    swallow.end = () => {
        global.display.disconnect(signal);
        Main.wm.allowKeybinding(name, Shell.ActionMode.NONE);
        global.display.ungrab_accelerator(action);
    };
    return swallow;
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
        this._typing = new Gio.Settings({schema_id: 'org.gnome.desktop.a11y.keyboard'});
        this._keys = new Gio.Settings({schema_id: 'org.gnome.desktop.peripherals.keyboard'});
        this._screenReader = false;
        // Whether GNOME took the last paste's first Insert and not the reader.
        this._shellTakesInsert = true;
        this._screenReaderId = Gio.bus_watch_name(Gio.BusType.SESSION, SCREEN_READER, Gio.BusNameWatcherFlags.NONE, () => {
            this._screenReader = true;
            this._shellTakesInsert = true;
        }, () => (this._screenReader = false));
    }

    // Shift, Insert and their releases, PASTE_GAP_MS apart, then PasteDone with
    // the Insert press's monotonic time for VOCO's paste-read detection. A
    // refusal sends no Insert and says why: before the gesture no key at all,
    // and under its Shift only that Shift, which comes back up alone. The right
    // Shift is pressed where the left one switches layouts. Beside a screen
    // reader, a press that nothing acts on goes before the Insert.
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
        const paste = {id, sourceId: 0, held: new Set(), insertUs: 0,
            swallow: this._screenReader ? swallowInsert() : null};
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
        const insert = () => {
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
            return null;
        };
        const pasteInsert = () => {
            const refusedNow = insert();
            paste.insertUs = GLib.get_monotonic_time();
            return refusedNow;
        };
        const steps = [
            () => key(shift, true),
            pasteInsert,
            () => key(KEY_INSERT, false),
            () => key(shift, false),
        ];
        // Runs once the Shell has had every key before it. An input method can still
        // have the first Insert then, and the app would get it. So where GNOME takes
        // that one, or may, this waits until it has, though not past the time in
        // which the reader lets the app have the second.
        let pressed = 0;
        const since = () => (GLib.get_monotonic_time() - pressed) / 1000;
        const letThrough = () => {
            const wait = Math.min(FIRST_INSERT_WAIT_MS, this._keys.get_uint('delay') - 4 * PASTE_GAP_MS);
            if (this._shellTakesInsert && !paste.swallow.taken && since() < wait) {
                next--;
                return null;
            }
            this._shellTakesInsert = paste.swallow.taken;
            paste.swallow.end();
            paste.swallow = null;
            return null;
        };
        if (paste.swallow) {
            steps.splice(1, 0, insert, () => {
                key(KEY_INSERT, false);
                pressed = GLib.get_monotonic_time();
            }, letThrough);
            // Orca answers two Inserts in a row with one it types itself, through
            // the X server, which asks the user's permission for that in a dialog.
            // Another key before the second one's release, and it counts none.
            steps.push(steps.splice(-2, 1)[0]);
        }
        let next = 0;
        const run = () => {
            paste.sourceId = 0;
            const refusedNow = steps[next++]();
            if (refusedNow) {
                paste.swallow?.end();
                this._paste = null;
                this._report('PasteRefused', new GLib.Variant('(us)', [id, refusedNow]));
                return GLib.SOURCE_REMOVE;
            }
            if (next < steps.length) {
                // GNOME handles keys at the default priority, and draws after that.
                const priority = steps[next] === letThrough ? GLib.PRIORITY_DEFAULT + 1 : GLib.PRIORITY_HIGH;
                const again = pressed && steps[next] === pasteInsert && this._typing.get_boolean('bouncekeys-enable');
                const bounce = again ? this._typing.get_int('bouncekeys-delay') + BOUNCE_MARGIN_MS - since() : 0;
                paste.sourceId = GLib.timeout_add(priority, Math.max(PASTE_GAP_MS, Math.ceil(bounce)), run);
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
        paste.swallow?.end();
        return paste.id;
    }

    destroy() {
        this.cancel();
        Gio.bus_unwatch_name(this._screenReaderId);
        this._keyboard = null;
        this._inputSources = this._typing = this._keys = null;
    }
}
