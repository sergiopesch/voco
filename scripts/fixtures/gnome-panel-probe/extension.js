// Test-only, installed exclusively in a disposable desktop namespace.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {ModalDialog} from 'resource:///org/gnome/shell/ui/modalDialog.js';
const xml = '<node><interface name="org.voco.PanelProbe"><method name="Inspect"><arg type="s" direction="out"/></method><method name="Stop"/><method name="Menu"/><method name="MenuAction"><arg type="s" direction="in"/></method><method name="Overview"/><method name="DesktopIcons"><arg type="b" direction="in"/></method><method name="Unfocus"/><method name="StrayModal"><arg type="b" direction="in"/></method><method name="NativeState"><arg type="s" direction="out"/></method><method name="Crowd"><arg type="b" direction="in"/></method><method name="SlowDown"><arg type="d" direction="in"/></method><method name="Focus"><arg type="b" direction="in"/></method><method name="Pointer"><arg type="ad" direction="out"/></method><method name="Screenshot"><arg type="s" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="i" direction="in"/></method><method name="PushSessionMode"><arg type="s" direction="in"/></method><method name="PopSessionMode"><arg type="s" direction="in"/></method><method name="CompanionState"><arg type="i" direction="out"/></method><method name="Modifiers"><arg type="u" direction="out"/></method><method name="DisableCompanionAfter"><arg type="u" direction="in"/></method><method name="MenuAfter"><arg type="u" direction="in"/></method><method name="Places"><arg type="s" direction="out"/></method><method name="Dialog"><arg type="b" direction="in"/></method><method name="ScreenshotTool"><arg type="b" direction="in"/></method><method name="ActivateWindow"><arg type="s" direction="in"/><arg type="b" direction="out"/></method><method name="FocusedWindow"><arg type="s" direction="out"/></method><method name="BusyDrawing"><arg type="u" direction="in"/></method><method name="SlowInputMethod"><arg type="u" direction="in"/><arg type="u" direction="out"/></method></interface></node>';
function bounds(actor) {
    const [x, y] = actor.get_transformed_position();
    const [width, height] = actor.get_transformed_size();
    return {x, y, width, height, visible: actor.visible};
}
function children(actor) { return [actor, ...actor.get_children().flatMap(children)]; }
function iconPath(actor) {
    let icon = actor.gicon;
    while (icon instanceof Gio.EmblemedIcon) icon = icon.get_icon();
    return icon instanceof Gio.FileIcon ? icon.get_file().get_path() : null;
}
export default class Probe extends Extension {
    enable() {
        this.object = Gio.DBusExportedObject.wrapJSObject(xml, this);
        this.object.export(Gio.DBus.session, '/org/voco/PanelProbe');
    }
    Inspect() {
        const indicator = Main.panel.statusArea['voco-panel@sergiopesch.com'];
        const actors = indicator ? children(indicator) : [];
        // The companion eases its meter through an adjustment, not an actor property.
        const reveal = indicator?._reveal;
        return JSON.stringify({animations: St.Settings.get().enable_animations, panel: bounds(Main.panel), indicator: indicator ? bounds(indicator) : null,
            indicatorFocus: indicator ? indicator.has_style_pseudo_class('focus') : null,
            // The actor that takes the Shell's keys in place of the focused window, if any.
            keyFocus: (focus => focus && focus !== global.stage
                ? focus.label?.text ?? focus.accessible_name ?? focus.constructor.name : null)(global.stage.key_focus),
            revealing: Boolean(reveal?.get_transition('value')),
            statusIcons: Object.entries(Main.panel.statusArea).filter(([key, value]) => key.startsWith('appindicator-') && value)
                .map(([key, value]) => ({key, ...bounds(value), mapped: value.mapped,
                    actors: children(value).map(actor => ({...bounds(actor), mapped: actor.mapped,
                        opacity: actor.opacity, hasIcon: Boolean(actor.gicon), icon: iconPath(actor), text: actor.text ?? null}))})),
            windows: global.get_window_actors().length,
            menu: indicator ? {open: indicator.menu.isOpen, ...bounds(indicator.menu.actor),
                items: indicator.menu._getMenuItems().map(item => ({text: item.label?.text,
                    sensitive: item.sensitive, ...bounds(item)}))} : null,
            windowMenuOpen: children(global.stage).some(actor => actor.mapped && actor.text === 'Take Screenshot'),
            rightBox: Main.panel._rightBox.get_children().map(child => ({...bounds(child), voco: child === indicator?.container})),
            actors: actors.map(actor => ({...bounds(actor), name: actor.accessible_name,
                text: actor.text ?? null, scale: actor.scale_y, opacity: actor.opacity,
                style: actor.style_class}))});
    }
    Stop() {
        const indicator = Main.panel.statusArea['voco-panel@sergiopesch.com'];
        children(indicator).find(actor => actor.accessible_name?.endsWith('Stop dictation')).emit('clicked', 1);
    }
    Menu() {
        Main.panel.statusArea['voco-panel@sergiopesch.com'].menu.toggle();
    }
    MenuAction(label) {
        const item = Main.panel.statusArea['voco-panel@sergiopesch.com'].menu._getMenuItems()
            .find(item => item.label?.text === label);
        if (item?.sensitive && item.visible) item.activate(null);
    }
    Crowd(enabled) {
        this.spacer?.destroy(); this.spacer = null;
        if (enabled) {
            this.spacer = new St.Widget({width: 250});
            Main.panel._rightBox.add_child(this.spacer);
        }
    }
    Focus(enabled) {
        const indicator = Main.panel.statusArea['voco-panel@sergiopesch.com'];
        if (enabled) children(indicator).find(actor => actor instanceof St.Button).grab_key_focus();
        else global.stage.set_key_focus(null);
    }
    // Stretches every Shell animation so a poll can sample many of its frames.
    SlowDown(factor) { St.Settings.get().slow_down_factor = factor; }
    // Where the compositor has put the pointer, so a test moving it by relative
    // motion can confirm each position before it clicks.
    Pointer() { return global.get_pointer().slice(0, 2); }
    // A headless Shell has no host window to capture, so render the stage area
    // with GNOME's own screenshot path.
    ScreenshotAsync([path, x, y, width, height], invocation) {
        const stream = Gio.File.new_for_path(path).replace(null, false, Gio.FileCreateFlags.NONE, null);
        new Shell.Screenshot().screenshot_area(x, y, width, height, stream, (shooter, result) => {
            try {
                shooter.screenshot_area_finish(result);
                stream.close(null);
                invocation.return_value(null);
            } catch (error) {
                invocation.return_error_literal(Gio.IOErrorEnum, Gio.IOErrorEnum.FAILED, `${error}`);
            }
        });
    }
    NativeState() {
        return Gio.DBus.session.call_sync('com.sergiopesch.voco.Panel', '/com/sergiopesch/voco/Panel', 'com.sergiopesch.voco.Panel1',
            'GetState', null, null, Gio.DBusCallFlags.NO_AUTO_START, 1500, null).deep_unpack()[0];
    }
    Overview() { Main.overview.hide(); }
    // Makes the focused window what Ubuntu's desktop icons are to the Shell: of
    // the desktop's type where an extension can set one, else marked at the bottom.
    DesktopIcons(enabled) {
        const window = global.display.focus_window;
        if (window.set_type) window.set_type(enabled ? Meta.WindowType.DESKTOP : Meta.WindowType.NORMAL);
        else window.customJS_ding = enabled ? {keepAtBottom: true} : null;
    }
    // No window has the focus, as where it follows the mouse and the pointer left.
    Unfocus() { global.display.unset_input_focus(global.get_current_time()); }
    // A dialog whose extension let go of the grab and never told the Shell,
    // which then counts a modal although every window gets its keys.
    StrayModal(enabled) {
        if (!enabled) { Main.popModal(this.stray); this.strayActor.destroy(); return; }
        this.strayActor = new St.Widget();
        Main.uiGroup.add_child(this.strayActor);
        this.stray = Main.pushModal(this.strayActor);
        this.stray.dismiss();
        global.stage.set_key_focus(null);
    }
    // What ScreenShield.activate() and its deactivation do to the session mode,
    // without a display manager; this probe's metadata keeps it through both.
    PushSessionMode(mode) { Main.sessionMode.pushMode(mode); }
    PopSessionMode(mode) { Main.sessionMode.popMode(mode); }
    CompanionState() { return Main.extensionManager.lookup('voco-panel@sergiopesch.com')?.state ?? -1; }
    Modifiers() { return global.get_pointer()[2]; }
    ActivateWindow(title) {
        const window = global.get_window_actors().map(actor => actor.meta_window).find(w => w.get_title() === title);
        window?.activate(global.get_current_time());
        return Boolean(window);
    }
    FocusedWindow() { return global.display.focus_window?.get_title() ?? ''; }
    // Disables the companion from a Shell timer, so the cut lands inside a
    // paste gesture started just after this call returns.
    DisableCompanionAfter(ms) {
        GLib.timeout_add(GLib.PRIORITY_HIGH, ms, () => {
            Main.extensionManager.disableExtension('voco-panel@sergiopesch.com');
            return GLib.SOURCE_REMOVE;
        });
    }
    // Opens the companion's menu from a Shell timer, as above.
    MenuAfter(ms) {
        GLib.timeout_add(GLib.PRIORITY_HIGH, ms, () => {
            Main.panel.statusArea['voco-panel@sergiopesch.com'].menu.open();
            return GLib.SOURCE_REMOVE;
        });
    }
    // Where to click what takes the keyboard, and the text in the Shell's own
    // focused text field, if any.
    Places() {
        const {activities, dateMenu, quickSettings} = Main.panel.statusArea;
        const frame = global.display.focus_window?.get_frame_rect();
        return JSON.stringify({overview: bounds(activities), calendar: bounds(dateMenu), quickSettings: bounds(quickSettings),
            search: bounds(Main.overview.searchEntry), window: frame ? {x: frame.x, y: frame.y, width: frame.width, height: frame.height} : null,
            text: global.stage.key_focus?.text ?? null});
    }
    // A dialog of the Shell's with one button, as its questions have.
    Dialog(open) {
        this.dialog?.close(); this.dialog = null;
        if (!open) return;
        this.dialog = new ModalDialog({destroyOnClose: true});
        this.dialog.addButton({label: 'Cancel', action: () => this.Dialog(false)});
        this.dialog.open();
    }
    ScreenshotTool(open) { if (open) Main.screenshotUI.open(); else Main.screenshotUI.close(true); }
    // Has each frame take this much of the Shell's time, with one always due, as a
    // fade does on a slow computer. 0 ends it.
    BusyDrawing(ms) {
        if (this.fading) {
            global.stage.disconnect(this.painting);
            this.fading.destroy(); this.fading = null;
        }
        if (!ms) return;
        this.fading = new St.Widget({width: 40, height: 40, style: 'background-color: red;'});
        Main.layoutManager.uiGroup.add_child(this.fading);
        this.fading.add_transition('fade', new Clutter.PropertyTransition({property_name: 'opacity', duration: 500, repeat_count: -1,
            auto_reverse: true, interval: new Clutter.Interval({value_type: GObject.TYPE_UINT, initial: 50, final: 255})}));
        this.painting = global.stage.connect('before-paint', () => {
            const end = GLib.get_monotonic_time() + ms * 1000;
            while (GLib.get_monotonic_time() < end);
        });
    }
    // Puts a stand-in for IBus into the Shell, which answers each key this late,
    // that it has no use for it. 0 ends it. Returns how many keys it got.
    SlowInputMethod(ms) {
        const method = Main.inputMethod, keys = this.methodKeys ?? 0;
        this.methodKeys = 0;
        if (!ms) {
            [method._context, method._currentSource] = this.method ?? [method._context, method._currentSource];
            this.method = null;
            return keys;
        }
        this.method ??= [method._context, method._currentSource];
        method._currentSource ??= {};
        method._context = new Proxy({
            process_key_event_async: (...args) => {
                this.methodKeys++;
                GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => { args.at(-1)(method._context, null); return GLib.SOURCE_REMOVE; });
            },
            process_key_event_async_finish: () => false,
        }, {get: (calls, name) => calls[name] ?? (() => {})});
        return keys;
    }
    disable() { this.BusyDrawing(0); this.SlowInputMethod(0); this.SlowDown(1); this.spacer?.destroy(); this.object?.unexport(); this.object = null; }
}
