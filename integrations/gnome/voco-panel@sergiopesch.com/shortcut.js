import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import {InjectionManager} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {SHELL_MAJOR} from './version.js';

// The key marked X on a US keyboard, where Mutter looks for X under a layout
// without Latin letters.
const X_KEYCODE = 53;

// Where a press toggles: in windows, full screen included, in the overview and
// with a menu of the Shell's or its screenshot tool open. The words wait then
// until an app has the keyboard. A press that did nothing there left the
// microphone on, or a person talking to one that was off, without a word.
const TOGGLES = Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW | Shell.ActionMode.POPUP;
// In a dialog of the Shell's a press only stops. It may ask for a password, and
// a dictation started there would type into it. Never add the lock screen, the
// unlock dialog or the greeter.
const STOPS = TOGGLES | Shell.ActionMode.SYSTEM_MODAL | Shell.ActionMode.LOOKING_GLASS;

// Holds VOCO's dictation chord, so the focused app never also acts on it, for
// as long as VOCO keeps confirming the reservation.
export class Shortcut {
    // onPressed() runs on each press. reserve(accelerator, done, failed) asks
    // VOCO to keep the reservation: done(accepted) with its answer, failed()
    // when the call fails, after which onLost() runs.
    constructor({onPressed, reserve, onLost}) {
        this._onPressed = onPressed;
        this._reserve = reserve;
        this._onLost = onLost;
        // The grab held now: {accelerator, action, shiftedAction, modes,
        // heartbeatId, reserving}, or null.
        this._grab = null;
        this._activatedId = global.display.connect('accelerator-activated', (_display, action) => {
            if (this._grab && (action === this._grab.action || action === this._grab.shiftedAction))
                this._onPressed();
        });
        // GNOME 46 shows each key to the input method before its own shortcuts,
        // and under a layout without Latin letters IBus types Super with a
        // letter's key into the field: Super+X was a Cyrillic letter there, and
        // nothing toggled. IBus is told of a Latin X instead, which it leaves
        // alone. The press must not skip IBus: it would overtake the Insert of
        // a paste that IBus still holds, and the app would paste nothing.
        if (SHELL_MAJOR < 48) {
            const shortcut = this;
            this._injections = new InjectionManager();
            this._injections.overrideMethod(Object.getPrototypeOf(Main.inputMethod),
                'vfunc_filter_key_event', original => function (event) {
                    const context = this._context;
                    if (!context || !shortcut._isForeignSuperX(event))
                        return original.call(this, event);
                    const ask = context.process_key_event_async;
                    context.process_key_event_async = (_key, ...rest) =>
                        ask.call(context, Clutter.KEY_x, ...rest);
                    try {
                        return original.call(this, event);
                    } finally {
                        delete context.process_key_event_async;
                    }
                });
        }
    }

    _isForeignSuperX(event) {
        return event.type() === Clutter.EventType.KEY_PRESS &&
            event.get_key_code() === X_KEYCODE && event.get_key_symbol() > 0x7f &&
            (event.get_state() & Clutter.ModifierType.MOD4_MASK) !== 0 &&
            !!this._grab?.accelerator.includes('<Super>');
    }

    // Grabs accelerator, or releases the grab for null. While VOCO dictates it
    // is grabbed with Shift too: a press that lands during a paste beside a screen
    // reader, or from VOCO's own keyboard, can find the paste's Shift down, which
    // made it a chord nobody held, so the app got the letter and the microphone
    // stayed on. Only then, so that chord stays
    // the desktop's own the rest of the time. stoppable: a press now stops VOCO.
    hold(accelerator, dictating = false, stoppable = false) {
        const held = this._grab ? this._grab.accelerator : null;
        if (accelerator !== held) {
            this.release();
            this._grabPlain(accelerator);
        }
        this._followShift(dictating);
        this._followModes(stoppable ? STOPS : TOGGLES);
    }

    _followModes(modes) {
        const grab = this._grab;
        if (!grab || grab.modes === modes)
            return;
        grab.modes = modes;
        for (const action of [grab.action, grab.shiftedAction])
            this._allow(action, modes);
    }

    _followShift(dictating) {
        const grab = this._grab;
        if (!grab || grab.accelerator.includes('<Shift>'))
            return;
        if (dictating && grab.shiftedAction === Meta.KeyBindingAction.NONE) {
            grab.shiftedAction = this._take(`<Shift>${grab.accelerator}`);
            this._allow(grab.shiftedAction, grab.modes);
        } else if (!dictating && grab.shiftedAction !== Meta.KeyBindingAction.NONE) {
            this._give(grab.shiftedAction);
            grab.shiftedAction = Meta.KeyBindingAction.NONE;
        }
    }

    // Returns the new grab's action, or NONE when another program holds it.
    _take(accelerator) {
        return global.display.grab_accelerator(accelerator, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT);
    }

    // The Shell drops a press in every other mode.
    _allow(action, modes) {
        if (action !== Meta.KeyBindingAction.NONE)
            Main.wm.allowKeybinding(Meta.external_binding_name_for_action(action), modes);
    }

    _give(action) {
        this._allow(action, Shell.ActionMode.NONE);
        global.display.ungrab_accelerator(action);
    }

    _grabPlain(accelerator) {
        if (!accelerator)
            return;
        const action = this._take(accelerator);
        if (action === Meta.KeyBindingAction.NONE)
            return;
        const grab = {accelerator, action, shiftedAction: Meta.KeyBindingAction.NONE,
            modes: Shell.ActionMode.NONE, heartbeatId: 0, reserving: false};
        this._grab = grab;
        this._renew(grab);
        grab.heartbeatId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1000, () => {
            this._renew(grab);
            return GLib.SOURCE_CONTINUE;
        });
    }

    // VOCO mutes its passive listener only while renewals arrive. One is in
    // flight at a time, so a hung app times out and the grab is released. A
    // reply about a grab that is no longer held never acts on a newer one.
    _renew(grab) {
        if (grab.reserving)
            return;
        grab.reserving = true;
        this._reserve(grab.accelerator, accepted => {
            if (grab !== this._grab)
                return;
            grab.reserving = false;
            if (!accepted)
                this.release();
        }, () => {
            if (grab === this._grab)
                this._onLost();
        });
    }

    release() {
        const grab = this._grab;
        if (!grab)
            return;
        this._grab = null;
        GLib.Source.remove(grab.heartbeatId);
        this._give(grab.action);
        if (grab.shiftedAction !== Meta.KeyBindingAction.NONE)
            this._give(grab.shiftedAction);
    }

    destroy() {
        this.release();
        this._injections?.clear();
        global.display.disconnect(this._activatedId);
    }
}
