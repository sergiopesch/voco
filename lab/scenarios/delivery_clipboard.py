"""The person's clipboard. What they copied before a dictation, and what is there after it; then the same
dictations with a clipboard manager running (CopyQ everywhere, xfce4-clipman on Xfce, Klipper on KDE, GPaste on
GNOME when asked): does every word still arrive once and in order while the manager reads each copy, and how
many of VOCO's pieces end up in the manager's history?

Params: parts (before, copying, managers), managers (default by desktop), words, copies."""
import json, re, shlex, time
import vmlib as L
from scenarios import delivery_common as C

def qt(): return "QT_QPA_PLATFORM=xcb " if L.SESSION == "wayland" and L.DE == "gnome" else ""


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
        s.unit = C.unit("copyq"); L.app("copyq", s.unit, env="-E QT_QPA_PLATFORM=xcb" if qt() else "")
        ok = L.wait("CopyQ", lambda: L.me(f"{qt()}copyq eval 'count()'", 15)[0] == 0, 40, 1); time.sleep(2)
        L.me(f"{qt()}copyq --version | head -1; {qt()}copyq eval 'config(\"check_clipboard\")+\" \"+config(\"check_selection\")+\" \"+config(\"copy_clipboard\")+\" \"+config(\"copy_selection\")'", quiet=False)
        return bool(ok)
    def history(s):
        js = "var a=[];for(var i=0;i<size();++i)a.push(str(read(i)));print(JSON.stringify(a))"
        out = L.me(f"{qt()}copyq eval -- {shlex.quote(js)}", 30)[1]
        try: return json.loads(out[out.index("["):])
        except ValueError: L.log("copyq said", out[:300]); return None
    def stop(s): L.me(f"{qt()}copyq exit 2>/dev/null; systemctl --user stop {s.unit} 2>/dev/null; true"); time.sleep(1)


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


class Cliphist(Manager):
    """What people use on Sway and Hyprland: a wl-paste that watches each selection and stores every copy."""
    name = "cliphist"
    def start(s):
        if not C.install("cliphist", "cliphist"): return False
        L.me("rm -rf ~/.cache/cliphist"); s.units = [C.unit("cliphist"), C.unit("cliphist-primary")]
        L.app("wl-paste --watch cliphist store", s.units[0]); L.app("wl-paste --primary --watch cliphist store", s.units[1]); time.sleep(2)
        return C.running("wl-paste --watch cliphist")
    def history(s): return [l.split("\t", 1)[-1] for l in L.me("cliphist list | head -300", 20)[1].splitlines()]
    def stop(s): L.me(f"systemctl --user stop {' '.join(s.units)} 2>/dev/null; true") if hasattr(s, "units") else None


MANAGERS = {"cliphist": Cliphist, "copyq": CopyQ, "clipman": Clipman, "klipper": Klipper, "gpaste": GPaste}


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
                    waits = [e.get("settle_ms", 0) for e in C.native(facts["perf"])]; held = sum(e.get("outcome") != "dispatched" for e in C.native(facts["perf"]))
                    L.check(f"{m.name} running, {target.name}: VOCO doesn't wait for an app that the manager got in front of", (max(waits) < 3000 and held <= 1) if waits else None, f"longest wait between two pastes {max(waits, default=0):.0f} ms, {held} pastes put off")
                    if not C.exact(f"{m.name} running, {target.name}: {'numbered words as fast as VOCO pastes' if plan['every'] == 1 else 'a sentence with a pause'}, exactly", got, C.expected(words), facts):
                        L.q.shot(f"manager-{m.name}")
                # An app that hangs beside a manager: the guide says that words can be lost there, since the manager reads the copies too.
                words = C.many(50); pids = " ".join(C.terminal_pids()) if isinstance(target, C.RawTerm) else target.pid(); said.append(words)
                def during(t0, seconds, pids=pids):
                    time.sleep(2.0)
                    for s in (1.0, 1.0): L.me(f"kill -STOP {pids}; sleep {s}; kill -CONT {pids}"); time.sleep(2.0)
                got, facts = C.dictate(words, target, every=2, during=during, tail=4.0); miss, extra = C.losses(got, C.expected(words))
                L.note(f"{m.name} running, {target.name} hangs twice for a second: words lost", f"{miss} of 50 missing, {extra} extra | {facts['summary']}")
            finally: target.close()
        clip, primary = C.get_clip(), C.get_clip(True); items = m.history()
        if items is None: L.note(f"{m.name}: its history", "couldn't be read")
        else:
            mine = [i for i in items if i.strip() and any(i.strip() in w for w in said)]
            L.note(f"{m.name}: VOCO's pieces in its history", f"{len(mine)} of its {len(items)} entries are pieces of the dictations (the guide: clipboard managers may keep copies); the newest: {[i[:40] for i in items[:4]]}")
        L.note(f"{m.name}: the selections afterwards", f"clipboard {clip[:60]!r} primary {primary[:60]!r}")
    finally: m.stop()


MINE = r"\[MINE\d+\]"
def judge(target, how, got, words, facts, allowed=0):
    """The person's own copies must not land in the app, and VOCO's words must all be there."""
    theirs = re.findall(MINE, got); mine = re.sub(MINE, "", got); miss, extra = C.losses(mine, C.expected(words))
    # VOCO looks once more just before Insert. A program that copies in the moments after that still gets in, now and then.
    L.check(f"{target.name}: {how} while VOCO types: {f'at most {allowed} of it lands' if allowed else 'none of it lands'} in the app", len(theirs) <= allowed, f"{len(theirs)} landed: {theirs[:12]}")
    C.exact(f"{target.name}: {how} while VOCO types: every word once, in order", mine, C.expected(words), facts, fail=not theirs); L.log(f"{how}: {miss} of {len(words.split())} words missing, {extra} extra")


def copying(P):
    """The person copies other things while VOCO types, as with Ctrl+C or a selection made with the mouse. What they
    copied must never land in the app, and none of VOCO's words may be lost to it."""
    times = P.get("copies", 40)
    for target, primary in ((C.GtkLogger("k"), False), (C.RawTerm("k"), True)):
        if not C.opened(target): continue
        try:
            words = C.many(P.get("copy_words", 90))
            tool = (f"xclip -selection {'primary' if primary else 'clipboard'} -in >/dev/null 2>&1") if C.xclip() else f"wl-copy {'-p' if primary else ''} >/dev/null 2>&1"
            def storm(t0, seconds):
                time.sleep(1.0); gap = max(.05, (seconds - 2) / times)
                # Uneven gaps, so that the copies don't fall into step with the pastes.
                L.me(f"for i in $(seq {times}); do printf '[MINE%s]' $i | {tool}; sleep $(python3 -c 'import random; print(random.uniform({gap * .4}, {gap * 1.6}))'); done", timeout=int(seconds) + 60)
            got, facts = C.dictate(words, target, every=2, during=storm, tail=4.0)
            judge(target, f"{times} things {'selected with the mouse' if primary else 'copied'} at random moments", got, words, facts, allowed=max(1, times // 10))
            if primary: continue
            # Ctrl+C in the app itself. VOCO waits for Ctrl's release with its own text already copied.
            for lead in (.03, .15):       # how long Ctrl is down before the C, as fingers do it
                count = [0]
                def by_key(t0, seconds):
                    while time.monotonic() - t0 < seconds - 1.5:
                        time.sleep(.9); L.q.key("ctrl", True)
                        try: time.sleep(lead); L.q.chord("c", hold=.06)
                        finally: L.q.key("ctrl", False); count[0] += 1
                made = len([e for e in target.events() if "copied" in e]); got, facts = C.dictate(words, target, every=2, during=by_key, tail=4.0)
                L.log("Ctrl+C pressed", count[0], "times, copies made", len([e for e in target.events() if "copied" in e]) - made)
                judge(target, f"Ctrl+C pressed {count[0]} times, Ctrl down {lead} s before the C,", got, words, facts)
        finally: L.q.key("ctrl", False); target.close()


def run(P):
    if not C.scripted_voco(): C.real_voco(); return
    try:
        parts = P.get("parts", ["before", "copying", "managers"])
        try:
            if "before" in parts: before_after(P)
            if "copying" in parts: copying(P)
        except Exception as e:
            import traceback; traceback.print_exc(); L.check("the clipboard before, during and after: ran to its end", False, repr(e))
        default = ["cliphist"] if C.tiling() else ["copyq"] + (["clipman"] if L.DE == "xfce" else []) + (["klipper"] if L.DE == "kde" else [])
        for name in P.get("managers", default) if "managers" in parts else []:
            try: with_manager(P, MANAGERS[name]())
            except Exception as e:
                import traceback; traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e)); L.q.shot(f"clipboard-{name}-exception")
            L.close_targets()
    finally: C.real_voco()
