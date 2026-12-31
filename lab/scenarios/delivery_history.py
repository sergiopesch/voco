"""GNOME with a clipboard history inside the Shell, as Clipboard Indicator and GPaste have one: it reads every new
clipboard text the moment it changes, beside Mutter's own clipboard manager. VOCO on GNOME takes the first read
after its Insert press for the app's and copies the next words at once. So does every word still arrive when
another program reads too, also in an app that is a moment late? The computer restarts once, to load the extensions.

Params: none."""
import json, time
import vmlib as L
from scenarios import delivery_common as C, delivery_clipboard, delivery_focus

ID, GPASTE = "lab-clip@lab", "GPaste@gnome-shell-extensions.gnome.org"
CODE = """import St from 'gi://St'; import Meta from 'gi://Meta'; import GLib from 'gi://GLib';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
export default class LabClip extends Extension {
    enable() {
        this._reads = 0; this._selection = global.display.get_selection();
        this._id = this._selection.connect('owner-changed', (selection, type) => {
            if (type !== Meta.SelectionType.SELECTION_CLIPBOARD) return;
            St.Clipboard.get_default().get_text(St.ClipboardType.CLIPBOARD, () => {
                this._reads++; GLib.file_set_contents('/tmp/lab-clip-reads', `${this._reads}`);
            });
        });
    }
    disable() { this._selection.disconnect(this._id); this._selection = null; }
}
"""
def reads(): return int(L.me("cat /tmp/lab-clip-reads 2>/dev/null")[1].strip() or 0)


def run(P):
    if L.DE != "gnome": L.note("delivery_history", "only for GNOME"); return
    major = L.me("gnome-shell --version")[1].split()[-1].split(".")[0]; folder = f"~/.local/share/gnome-shell/extensions/{ID}"
    L.me(f"mkdir -p {folder}; cat > {folder}/extension.js", stdin=CODE)
    L.me(f"cat > {folder}/metadata.json", stdin=json.dumps({"uuid": ID, "name": "Lab clipboard reader", "description": "Reads each new clipboard text", "shell-version": [major], "url": ""}))
    gpaste = C.install("gpaste-client", "gpaste-2 gnome-shell-extension-gpaste", "gpaste gnome-shell-extension-gpaste")
    L.py(f"""
import ast, subprocess
get = lambda: subprocess.run(['gsettings', 'get', 'org.gnome.shell', 'enabled-extensions'], capture_output=True, text=True).stdout.strip().replace('@as ', '')
now = ast.literal_eval(get() or '[]'); now += [x for x in {[ID, GPASTE] if gpaste else [ID]!r} if x not in now]
subprocess.run(['gsettings', 'set', 'org.gnome.shell', 'enabled-extensions', str(now)]); print(get())""")
    L.restart()
    states = L.me(f"gnome-extensions info {ID} | grep -i state; gnome-extensions info {GPASTE} 2>/dev/null | grep -iE 'state|version'; gpaste-client daemon-version 2>/dev/null")[1]; L.log("extensions\n" + states)
    if not C.scripted_voco(): C.real_voco(); return
    try:
        C.set_clip("a first copy"); time.sleep(1); n = reads()
        L.check("the clipboard history in the Shell reads each copy (the lab's own check)", True if n else None, f"{n} reads after one copy")
        for target in (C.RawTerm("y"), C.GtkLogger("y")):
            if not C.opened(target): continue
            try:
                for label, words, plan in (("200 numbered words as fast as VOCO pastes", C.many(200), {"every": 1, "burst": 2}), ("a sentence with a pause", C.PLAIN, {"every": 2, "pauses": {8: 14}})):
                    before = reads(); got, facts = C.dictate(words, target, **plan)
                    C.exact(f"a clipboard history in the Shell, {target.name}: {label}, exactly", got, C.expected(words), facts); L.log("the history read", reads() - before, "copies")
            finally: target.close()
        delivery_focus.stalls({"stalls": {"0.1": 3, "0.2": 4}})
        if gpaste:
            m = delivery_clipboard.GPaste(); items = m.history()
            L.note("GPaste: its history afterwards", f"{len(items or [])} entries, the newest {[i[:40] for i in (items or [])[:5]]}")
    finally:
        L.me(f"gnome-extensions disable {ID}; gnome-extensions disable {GPASTE} 2>/dev/null; true"); L.close_targets(); C.real_voco()
