import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import {SHELL_MAJOR} from './version.js';

// A paste sends only these, evdev codes as VOCO's uinput keyboard declares
// them, with VOCO's 12 ms between events.
const KEY_SHIFT = 42;
const KEY_INSERT = 110;
const PASTE_GAP_MS = 12;
const SHIFT_ECHO_MS = 100;
// What a fix by keys may ask for, and nothing else (chord_keys.rs): its name,
// with the times to press it after a star, its modifiers and its key.
const KEY_CONTROL = 29;
const CHORDS = {
    up: [[KEY_SHIFT], 104],
    down: [[KEY_SHIFT], 109],
    home: [[KEY_SHIFT], 102],
    copy: [[KEY_CONTROL], KEY_INSERT],
    right: [[], 106],
    words: [[KEY_CONTROL, KEY_SHIFT], 105],
    back: [[KEY_SHIFT], 105],
    forth: [[KEY_SHIFT], 106],
};
const MOST_TIMES = 200;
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

// The chords a request names, or null when it names anything else.
export function chordsOf(names) {
    const chords = names.split(' ').map(name => {
        const [, chord, times] = /^([a-z]+)(?:\*([1-9]\d{0,2}))?$/.exec(name) ?? [];
        const known = Object.hasOwn(CHORDS, chord ?? '') && Number(times ?? 1) <= MOST_TIMES;
        return known ? [...CHORDS[chord], Number(times ?? 1)] : null;
    });
    return chords.includes(null) ? null : chords;
}

// Types VOCO's paste through one Clutter virtual keyboard inside the Shell: no
// device to settle, portal dialog or screen-sharing indicator. GNOME disables
// the extension at the lock screen, so it can't type there.
export class Paster {
    // report(method, parameters) sends PasteDone or PasteRefused to VOCO;
    // onTyping() runs just before the first key of a paste.
    constructor(report, onTyping = () => {}) {
        this._report = report;
        this._onTyping = onTyping;
        this._shiftUpUs = 0;
        this._keyboard = null;
        this._paste = null;
    }

    // Whether this keyboard's Shift is down, or was so lately that a key pressed
    // under it may only be arriving now.
    holdsShift() {
        return Boolean(this._paste?.held.has(KEY_SHIFT)) ||
            GLib.get_monotonic_time() - this._shiftUpUs < SHIFT_ECHO_MS * 1000;
    }

    _virtualKeyboard() {
        // GNOME 48 and later reach the seat through the stage's context; GNOME 51
        // removed Clutter.get_default_backend(), which GNOME 46 still needs.
        const backend = SHELL_MAJOR >= 48 ? global.stage.context.get_backend() : Clutter.get_default_backend();
        this._keyboard ??= backend.get_default_seat().create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        return this._keyboard;
    }

    // The chords of a fix by keys, all at once: some select a page, which a key
    // of the person's in between would replace. Then ChordsDone.
    chords(id, names) {
        const chords = chordsOf(names);
        const refusal = !chords ? 'Unknown' : this._paste ? 'Busy' : !modifiersClear() ? 'ModifiersHeld' : null;
        if (refusal) {
            this._report('PasteRefused', new GLib.Variant('(us)', [id, refusal]));
            return;
        }
        const keyboard = this._virtualKeyboard();
        const key = (code, state) => keyboard.notify_key(GLib.get_monotonic_time(), code, state);
        this._onTyping();
        for (const [modifiers, code, times] of chords) {
            modifiers.forEach(modifier => key(modifier, Clutter.KeyState.PRESSED));
            for (let time = 0; time < times; time++) {
                key(code, Clutter.KeyState.PRESSED);
                key(code, Clutter.KeyState.RELEASED);
            }
            [...modifiers].reverse().forEach(modifier => key(modifier, Clutter.KeyState.RELEASED));
        }
        this._shiftUpUs = GLib.get_monotonic_time();
        this._report('ChordsDone', new GLib.Variant('(u)', [id]));
    }

    // Shift, Insert and their releases, PASTE_GAP_MS apart, then PasteDone with
    // the Insert press's monotonic time for VOCO's paste-read detection. A
    // refusal sends no Insert and says why: before the gesture no key at all,
    // and under its Shift only that Shift, which comes back up alone.
    paste(id) {
        if (this._paste) {
            this._report('PasteRefused', new GLib.Variant('(us)', [id, 'Busy']));
            return;
        }
        if (!modifiersClear()) {
            this._report('PasteRefused', new GLib.Variant('(us)', [id, 'ModifiersHeld']));
            return;
        }
        const keyboard = this._virtualKeyboard();
        const paste = {id, sourceId: 0, held: new Set(), insertUs: 0};
        this._paste = paste;
        const key = (code, pressed) => {
            keyboard.notify_key(GLib.get_monotonic_time(), code,
                pressed ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED);
            if (pressed)
                paste.held.add(code);
            else
                paste.held.delete(code);
            if (code === KEY_SHIFT)
                this._shiftUpUs = GLib.get_monotonic_time();
        };
        const steps = [
            () => key(KEY_SHIFT, true),
            () => {
                // A modifier that went down under this Shift, as the shortcut's
                // does when it is pressed to stop just as words go out, would
                // make the paste another chord, which types nothing.
                if (!modifiersClear(MODIFIERS_UNDER_SHIFT)) {
                    key(KEY_SHIFT, false);
                    return 'ModifiersHeld';
                }
                key(KEY_INSERT, true);
                paste.insertUs = GLib.get_monotonic_time();
                return null;
            },
            () => key(KEY_INSERT, false),
            () => key(KEY_SHIFT, false),
        ];
        this._onTyping();
        let next = 0;
        const run = () => {
            paste.sourceId = 0;
            const refusal = steps[next++]();
            if (refusal) {
                this._paste = null;
                this._report('PasteRefused', new GLib.Variant('(us)', [id, refusal]));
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
    }
}
