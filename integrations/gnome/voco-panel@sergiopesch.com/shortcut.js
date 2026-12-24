import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

// Pastes of one dictation follow each other within this.
const SHIFTED_MS = 2000;

// Holds VOCO's dictation chord, so the focused app never also acts on it, for
// as long as VOCO keeps confirming the reservation.
export class Shortcut {
    // onPressed() runs on each press. reserve(accelerator, done, failed) asks
    // VOCO to keep the reservation: done(accepted) with its answer, failed()
    // when the call fails, after which onLost() runs. onTaken() runs at each
    // hold() that GNOME refuses, because something else has the accelerator.
    // underOwnShift() says whether a Shift down now, or a moment ago, is the
    // companion's own.
    constructor({onPressed, reserve, onLost, onTaken = () => {}, underOwnShift = () => false}) {
        this._onPressed = onPressed;
        this._reserve = reserve;
        this._onLost = onLost;
        this._onTaken = onTaken;
        this._underOwnShift = underOwnShift;
        // The grab held now: {accelerator, action, heartbeatId, reserving}, or null.
        this._grab = null;
        // The same keys with Shift, held while the companion types: {action, sourceId}.
        this._shifted = null;
        this._activatedId = global.display.connect('accelerator-activated', (_display, action) => {
            if (this._grab && action === this._grab.action ||
                this._shifted && action === this._shifted.action && this._underOwnShift())
                this._onPressed();
        });
    }

    // Grabs accelerator, or releases the grab for null.
    hold(accelerator) {
        const held = this._grab ? this._grab.accelerator : null;
        if (accelerator === held)
            return;
        this.release();
        if (!accelerator)
            return;
        const action = this._take(accelerator);
        if (action === Meta.KeyBindingAction.NONE) {
            this._onTaken();
            return;
        }
        const grab = {accelerator, action, heartbeatId: 0, reserving: false};
        this._grab = grab;
        this._renew(grab);
        grab.heartbeatId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1000, () => {
            this._renew(grab);
            return GLib.SOURCE_CONTINUE;
        });
    }

    // The grab of accelerator, or NONE where something else has it.
    _take(accelerator) {
        const action = global.display.grab_accelerator(accelerator, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT);
        // Ordinary and fullscreen windows and the overview; Shell modals filter it.
        if (action !== Meta.KeyBindingAction.NONE) {
            Main.wm.allowKeybinding(Meta.external_binding_name_for_action(action),
                Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW);
        }
        return action;
    }

    _give(action) {
        Main.wm.allowKeybinding(Meta.external_binding_name_for_action(action), Shell.ActionMode.NONE);
        global.display.ungrab_accelerator(action);
    }

    // The companion is about to type Shift+Insert. GNOME adds its Shift to a
    // chord pressed meanwhile, which then reached the app: hold that one too,
    // until no paste has followed for SHIFTED_MS.
    typing() {
        const accelerator = this._grab?.accelerator;
        if (!accelerator || accelerator.includes('<Shift>'))
            return;
        if (this._shifted) {
            GLib.Source.remove(this._shifted.sourceId);
        } else {
            const action = this._take(`<Shift>${accelerator}`);
            if (action === Meta.KeyBindingAction.NONE)
                return;
            this._shifted = {action, sourceId: 0};
        }
        this._shifted.sourceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, SHIFTED_MS, () => {
            this._shifted.sourceId = 0;
            this._releaseShifted();
            return GLib.SOURCE_REMOVE;
        });
    }

    _releaseShifted() {
        const shifted = this._shifted;
        if (!shifted)
            return;
        this._shifted = null;
        if (shifted.sourceId)
            GLib.Source.remove(shifted.sourceId);
        this._give(shifted.action);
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
        this._releaseShifted();
        const grab = this._grab;
        if (!grab)
            return;
        this._grab = null;
        GLib.Source.remove(grab.heartbeatId);
        this._give(grab.action);
    }

    destroy() {
        this.release();
        global.display.disconnect(this._activatedId);
    }
}
