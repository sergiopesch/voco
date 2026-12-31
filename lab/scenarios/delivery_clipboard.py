"""The person's clipboard. What they copied before a dictation, and what is there after it; then the same
dictations with a clipboard manager running (CopyQ everywhere, xfce4-clipman on Xfce, Klipper on KDE, GPaste on
GNOME when asked): does every word still arrive once and in order while the manager reads each copy, and how
many of VOCO's pieces end up in the manager's history?

Params: managers (default by desktop), words."""
import json, shlex, time
import vmlib as L
from scenarios import delivery_common as C

QT = "QT_QPA_PLATFORM=xcb " if L.SESSION == "wayland" and L.DE == "gnome" else ""


def before_after(P):
    t = C.RawTerm("c")
    if not C.opened(t): return
    try:
        C.set_clip("PERSON-CLIPBOARD-1234"); C.set_clip("PERSON-PRIMARY-5678", primary=True); time.sleep(.6)
        c0, p0 = C.get_clip(), C.get_clip(True)
        L.check("the lab can set and read both selections as another program would", c0 == "PERSON-CLIPBOARD-1234" and p0 == "PERSON-PRIMARY-5678", f"clipboard {c0!r} primary {p0!r}")
        t.focus(); got, facts = C.dictate(C.PLAIN, t, every=2, pauses={8: 14}); time.sleep(.5); c1, p1 = C.get_clip(), C.get_clip(True)
        C.exact("with the person's own text on the clipboard, the dictation arrives exactly", got, C.expected(C.PLAIN), facts)
        last = c1 != "" and (C.expected(C.PLAIN).endswith(c1) or c1 == " ")
        L.check("after a dictation the clipboard holds the last piece VOCO pasted, as the guide says, not what the person copied", last, f"clipboard {c1!r}, primary {p1!r} (before: {c0!r}, {p0!r})")
        L.note("the person's earlier clipboard and primary selection", "both replaced by the dictation and not put back: the guide says 'Dictation replaces what you copied last'" if c1 != c0 and p1 != p0 else f"clipboard {c1!r} primary {p1!r}")
        # A fragment leaves no space after it: the clipboard then holds its last words.
        got, facts = C.dictate(C.FRAGMENT, t, every=2); c2 = C.get_clip()
        L.note("after a dictation that ends no sentence, the clipboard holds", repr(c2))
    finally: t.close()


class Manager:
    name = "manager"; history_note = ""
    def start(s): return False
    def history(s): return None
    def stop(s): pass


class CopyQ(Manager):
    name = "CopyQ"
    def start(s):
        if not C.install("copyq", "copyq"): return False
        s.unit = C.unit("copyq"); L.app("copyq", s.unit, env="-E QT_QPA_PLATFORM=xcb" if QT else "")
        ok = L.wait("CopyQ", lambda: L.me(f"{QT}copyq eval 'count()'", 15)[0] == 0, 40, 1); time.sleep(2)
        L.me(f"{QT}copyq --version | head -1; {QT}copyq eval 'config(\"check_clipboard\")+\" \"+config(\"check_selection\")+\" \"+config(\"copy_clipboard\")+\" \"+config(\"copy_selection\")'", quiet=False)
        return bool(ok)
    def history(s):
        js = "var a=[];for(var i=0;i<size();++i)a.push(str(read(i)));print(JSON.stringify(a))"
        out = L.me(f"{QT}copyq eval -- {shlex.quote(js)}", 30)[1]
        try: return json.loads(out[out.index("["):])
        except ValueError: L.log("copyq said", out[:300]); return None
    def stop(s): L.me(f"{QT}copyq exit 2>/dev/null; systemctl --user stop {s.unit} 2>/dev/null; true"); time.sleep(1)


class Clipman(Manager):
    name = "xfce4-clipman"
    def start(s):
        if not C.install("xfce4-clipman", "xfce4-clipman"): return False
        L.me("rm -rf ~/.cache/xfce4/clipman"); s.unit = C.unit("clipman"); L.app("xfce4-clipman", s.unit); time.sleep(4)
        return L.me("pgrep -x xfce4-clipman")[0] == 0
    def history(s):
        L.me("pkill -TERM -x xfce4-clipman"); time.sleep(2)   # it writes its history as it ends
        out = L.me("cat ~/.cache/xfce4/clipman/textsrc 2>/dev/null | head -c 20000")[1]
        return [x for x in out.replace("texts=", "").split(";") if x.strip()] if out else None
    def stop(s): L.me(f"pkill -x xfce4-clipman; systemctl --user stop {s.unit} 2>/dev/null; true")


class Klipper(Manager):
    name = "Klipper"
    CALL = "gdbus call --session --dest org.kde.klipper --object-path /klipper --method org.kde.klipper.klipper."
    def start(s): return L.me(s.CALL + "clearClipboardHistory")[0] == 0
    def history(s):
        rc, out = L.me(s.CALL + "getClipboardHistoryMenu", 20)
        return None if rc else [x for x in out.strip("()[],\n ").split("', '")]


class GPaste(Manager):
    name = "GPaste"
    def start(s):
        if not C.install("gpaste-client", "gpaste-2 gnome-shell-extension-gpaste", "gpaste gnome-shell-extension-gpaste"): return False
        L.me("gpaste-client start; sleep 2; gpaste-client empty 2>/dev/null; gpaste-client --version; gnome-extensions list | grep -i paste", quiet=False); time.sleep(2)
        return L.me("gpaste-client daemon-version")[0] == 0
    def history(s):
        rc, out = L.me("gpaste-client history --oneline 2>/dev/null | head -300", 20)
        return None if rc else [l.split(": ", 1)[-1] for l in out.splitlines()]
    def stop(s): L.me("gpaste-client stop 2>/dev/null; true")


MANAGERS = {"copyq": CopyQ, "clipman": Clipman, "klipper": Klipper, "gpaste": GPaste}


def with_manager(P, m):
    if not m.start():
        L.note(f"{m.name}: not started", "it isn't here or didn't start, so nothing was tried"); m.stop(); return
    try:
        said = []
        for target in (C.RawTerm("m"), C.GtkLogger("m")):
            if not C.opened(target): continue
            try:
                for words, plan in ((C.many(P.get("words", 80)), {"every": 1}), (C.PLAIN, {"every": 2, "pauses": {8: 14}})):
                    got, facts = C.dictate(words, target, **plan); said.append(words)
                    if not C.exact(f"{m.name} running, {target.name}: {'numbered words as fast as VOCO pastes' if plan['every'] == 1 else 'a sentence with a pause'}, exactly", got, C.expected(words), facts):
                        L.q.shot(f"manager-{m.name}")
            finally: target.close()
        clip, primary = C.get_clip(), C.get_clip(True); items = m.history()
        if items is None: L.note(f"{m.name}: its history", "couldn't be read")
        else:
            mine = [i for i in items if i.strip() and any(i.strip() in w for w in said)]
            L.note(f"{m.name}: VOCO's pieces in its history", f"{len(mine)} of its {len(items)} entries are pieces of the dictations (the guide: clipboard managers may keep copies); the newest: {[i[:40] for i in items[:4]]}")
        L.note(f"{m.name}: the selections afterwards", f"clipboard {clip[:60]!r} primary {primary[:60]!r}")
    finally: m.stop()


def run(P):
    if not C.scripted_voco(): C.real_voco(); return
    try:
        try: before_after(P)
        except Exception as e:
            import traceback; traceback.print_exc(); L.check("clipboard before and after: ran to its end", False, repr(e))
        default = ["copyq"] + (["clipman"] if L.DE == "xfce" else []) + (["klipper"] if L.DE == "kde" else [])
        for name in P.get("managers", default):
            try: with_manager(P, MANAGERS[name]())
            except Exception as e:
                import traceback; traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e)); L.q.shot(f"clipboard-{name}-exception")
            L.close_targets()
    finally: C.real_voco()
