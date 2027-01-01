import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {SHELL_MAJOR} from './version.js';

// A paste sends only these, evdev codes as VOCO's uinput keyboard declares them.
const KEY_LEFTSHIFT = 42;
const KEY_RIGHTSHIFT = 54;
const KEY_INSERT = 110;
// GNOME's keyboard option that makes the left Shift switch layouts: pressed for
// a paste it would do that, and the app would get a plain Insert.
const LEFT_SHIFT_SWITCHES = 'grp:lshift_toggle';
// The name Orca takes to get its keys from GNOME 48 and later on Wayland.
const SCREEN_READER = 'org.gnome.Orca.KeyboardMonitor';
// How long a paste beside it waits for GNOME to take its first Insert, where
// GNOME took the last paste's: an input method gets each key first.
const FIRST_INSERT_WAIT_MS = 200;
// The time GNOME gets for that first Insert at the least.
const FIRST_INSERT_MS = 12;
// Kept of the keyboard's repeat delay, for the second Insert to get there in time.
const REPEAT_MARGIN_MS = 48;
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

// Who takes the keys typed now where no app would: the Shell, or nobody. Named as
// VOCO's methods for it and as PasteRefused's reasons, or null where an app or a
// text field of the Shell, such as the overview's search, takes a paste.
export function keyboardElsewhere() {
    // A Shell actor with the key focus takes them, as in an open menu or dialog or
    // a panel used from the keyboard. With none focused GNOME 46 answers with the
    // stage, later ones with null.
    const focus = global.stage.get_key_focus();
    if (focus && focus !== global.stage)
        return focus instanceof Clutter.Text && focus.editable ? null : 'ShellHasKeyboard';
    // Then the overview takes them, a window being moved, or a drag, whose grab of
    // the stage has the button down. That grab alone doesn't tell: an app's own
    // popup has one too, and its text field gets the keys, even while no window has
    // the focus, as where that follows the mouse. Nor does the Shell's count of its
    // modals alone: it can be stale, as after an extension's dialog.
    const grabbed = global.stage.is_grabbed;
    const dragging = (global.get_pointer()[2] & Clutter.ModifierType.BUTTON1_MASK) !== 0;
    if (global.display.is_grabbed() || (grabbed && (Main.modalCount > 0 || dragging)))
        return 'ShellHasKeyboard';
    // Ubuntu's desktop icons are a window too, focused while no app's is. It has
    // the desktop's type from GNOME 50, and only this mark before. Its box for a
    // file's new name is a text field to GNOME's input method, but before GNOME 51
    // not yet the first time it opens.
    const window = global.display.focus_window;
    if (window?.get_window_type() === Meta.WindowType.DESKTOP || window?.customJS_ding?.keepAtBottom)
        return Main.inputMethod.currentFocus ? null : 'NoWindow';
    return window || grabbed ? null : 'NoWindow';
}

// Why a paste can't go out now, as PasteRefused tells VOCO, or null. The
// modifiers are read last, right before the keys: one would make the paste
// another chord, which types nothing.
function refusal(modifiers = MODIFIERS) {
    return keyboardElsewhere() ?? (modifiersClear(modifiers) ? null : 'ModifiersHeld');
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

    // Shift, Insert and their releases, all in one turn of the Shell's main
    // loop. Mutter's input thread takes keys that wait together before it reads
    // the keyboards again, so no key the person presses gets this Shift: with
    // 12 ms between the keys Super+L became Super+Shift+L, which locks nothing.
    // Then PasteDone with the Insert press's monotonic time for VOCO's paste-read
    // detection, or PasteRefused with the reason. The right Shift is pressed where
    // the left one switches layouts.
    paste(id) {
        if (this._paste) {
            this._refuse(id, 'Busy');
            return;
        }
        // GNOME 48 and later reach the seat through the stage's context; GNOME 51
        // removed Clutter.get_default_backend(), which GNOME 46 still needs.
        const backend = SHELL_MAJOR >= 48 ? global.stage.context.get_backend() : Clutter.get_default_backend();
        this._keyboard ??= backend.get_default_seat().create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        const shift = this._inputSources.get_strv('xkb-options').includes(LEFT_SHIFT_SWITCHES)
            ? KEY_RIGHTSHIFT : KEY_LEFTSHIFT;
        const swallow = this._screenReader ? swallowInsert() : null;
        const refused = refusal();
        if (refused) {
            swallow?.end();
            this._refuse(id, refused);
        } else if (swallow) {
            this._pasteBesideReader(id, shift, swallow);
        } else {
            this._key(shift, true);
            this._insert(id, () => {
                this._key(KEY_INSERT, false);
                this._key(shift, false);
            });
        }
    }

    // The same beside a screen reader, after an Insert that nothing acts on. GNOME
    // must have that one before the second goes out, so Shift stays down for two
    // turns of the main loop here, and a key pressed meanwhile gets it. Up in
    // between, and the reader would keep the second Insert too.
    _pasteBesideReader(id, shift, swallow) {
        const paste = this._paste = {id, shift, swallow, sourceId: 0};
        this._key(shift, true);
        this._key(KEY_INSERT, true);
        this._key(KEY_INSERT, false);
        const pressed = GLib.get_monotonic_time();
        const since = () => (GLib.get_monotonic_time() - pressed) / 1000;
        if (!modifiersClear(MODIFIERS_UNDER_SHIFT)) {
            this._refuse(this.cancel(), 'ModifierWentDown');
            return;
        }
        const later = (priority, ms, step) => (paste.sourceId = GLib.timeout_add(priority, Math.ceil(ms), () => {
            paste.sourceId = 0;
            step();
            return GLib.SOURCE_REMOVE;
        }));
        const pasteNow = () => {
            const refused = refusal(MODIFIERS_UNDER_SHIFT);
            if (refused) {
                this._refuse(this.cancel(), refused);
                return;
            }
            this._paste = null;
            // Orca answers two Inserts in a row with one it types itself, through
            // the X server, which asks the user's permission for that in a dialog.
            // Another key before the second one's release, and it counts none.
            this._insert(id, () => {
                this._key(shift, false);
                this._key(KEY_INSERT, false);
            });
        };
        // An input method can still have the first Insert, and the app would get it.
        // So where GNOME takes that one, or may, this waits until it has, though not
        // past the time in which the reader lets the app have the second.
        const wait = Math.min(FIRST_INSERT_WAIT_MS, this._keys.get_uint('delay') - REPEAT_MARGIN_MS);
        const letThrough = () => {
            if (this._shellTakesInsert && !swallow.taken && since() < wait) {
                later(GLib.PRIORITY_DEFAULT + 1, FIRST_INSERT_MS, letThrough);
                return;
            }
            this._shellTakesInsert = swallow.taken;
            paste.swallow = null;
            swallow.end();
            const bounce = this._typing.get_boolean('bouncekeys-enable')
                ? this._typing.get_int('bouncekeys-delay') + BOUNCE_MARGIN_MS - since() : 0;
            if (bounce > 0)
                later(GLib.PRIORITY_HIGH, bounce, pasteNow);
            else
                pasteNow();
        };
        // GNOME handles keys at the default priority, and draws after that.
        later(GLib.PRIORITY_DEFAULT + 1, FIRST_INSERT_MS, letThrough);
    }

    // The Insert that pastes, under a Shift that is down. A modifier that went
    // down just then may have been ahead of it.
    _insert(id, release) {
        this._key(KEY_INSERT, true);
        const insertUs = GLib.get_monotonic_time();
        release();
        if (modifiersClear(MODIFIERS_UNDER_SHIFT))
            this._report('PasteDone', new GLib.Variant('(ut)', [id, insertUs]));
        else
            this._refuse(id, 'ModifierWentDown');
    }

    _key(code, pressed) {
        this._keyboard.notify_key(GLib.get_monotonic_time(), code,
            pressed ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED);
    }

    _refuse(id, reason) {
        this._report('PasteRefused', new GLib.Variant('(us)', [id, reason]));
    }

    // Stops a paste beside a screen reader between its two Inserts and releases
    // its Shift. Returns its request ID, which VOCO must hear was cut short, or
    // null.
    cancel() {
        const paste = this._paste;
        if (!paste)
            return null;
        this._paste = null;
        if (paste.sourceId)
            GLib.Source.remove(paste.sourceId);
        this._key(paste.shift, false);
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
