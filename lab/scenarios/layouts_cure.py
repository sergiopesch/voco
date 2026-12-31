"""Experiments for the people who fix what layouts_a11y and layouts_options found: under each typing aid and layout
option, the lab's own paste keys with VOCO's timing and with others (guest/layouts_keys.py: longer holds, the two
Shift keys in turn, Shift let go before Insert), ten numbered words each. Then, on GNOME Wayland, whole dictations with
a copy of VOCO's companion that can do the same and can reset the input method (guest/layouts_paster.js)."""
import json, re, shlex, time, traceback
import vmlib as L
import scenarios.layouts_lib as K
import scenarios.layouts_a11y as A

VOCOS = {"pause": 150}
LONG = {"gap": 330, "hold": 330, "pause": 60}
PASTER = "/usr/share/gnome-shell/extensions/voco-panel@sergiopesch.com/paster.js"


def gestures(what, tries, after=None):
    for label, p in tries:
        p = {"n": 10, "copy": "wl" if L.DE == "kde" and not K.X11 else "xclip", **p}; K.refocus(); before = L.terminal_text()
        rc, out = L.me(f"python3 /home/tester/guest/layouts_keys.py {'x11' if K.X11 else 'uinput'} {shlex.quote(json.dumps(p))}", 60); time.sleep(1)
        got = L.terminal_text()[len(before):]; came = [w for w in re.findall(r"w(\d+)", got)]; want = [str(i) for i in range(p["n"])]
        L.note(f"experiment, {what}: {label}", f"{len(set(came) & set(want))} of {p['n']} words arrived{'' if came == want else ' (' + repr(got[:160]) + ')'}{'; exit ' + str(rc) + ' ' + out[-200:] if rc else ''}{'; ' + after() if after else ''}")


def keys(P):
    """The lab's own paste keys, no dictation."""
    if not L.open_terminal(): return
    K.set_layout(["us"]); gestures("no aid", [("as VOCO's", VOCOS)])
    A.aid("slow", True); K.refocus(); on = A.works("slow")
    gestures(f"Slow Keys, 300 ms (on: {on[0]})", [("as VOCO's, 12 ms", VOCOS), ("Shift and Insert each held 330 ms", LONG), ("each held 310 ms", {**LONG, "gap": 310, "hold": 310}), ("Shift 12 ms, Insert 330 ms", {**LONG, "gap": 12})]); A.aid("slow", False)
    A.aid("bounce", True); K.refocus(); on = A.works("bounce"); time.sleep(.5)
    gestures(f"Bounce Keys, 300 ms (on: {on[0]})", [("as VOCO's, the next paste 150 ms later", VOCOS), ("as VOCO's, 330 ms later", {"pause": 330}), ("the left and the right Shift in turn, 150 ms later", {"shifts": "LR", "pause": 150}), ("in turn, 20 ms later", {"shifts": "LR", "pause": 20})]); A.aid("bounce", False)
    for w in ("slow", "bounce"): A.aid(w, True)
    K.refocus(); gestures("Slow and Bounce Keys", [("330 ms and in turn", {**LONG, "shifts": "LR"})]); A.aid("slow", False); A.aid("bounce", False)
    A.aid("sticky", True); A.two_keys(True); K.refocus(); on = A.works("sticky")
    def still(): r = f"Sticky Keys afterwards: {A.works('sticky')[0]}, the setting {A.setting('sticky')}"; A.aid("sticky", False); A.aid("sticky", True); return r
    gestures(f"Sticky Keys that end when two keys are pressed together (on: {on[0]})", [("as VOCO's", VOCOS), ("Shift let go before Insert", {"tap": True, "pause": 150})], still); A.aid("sticky", False)
    for opts, ids, caps in ((["grp:lshift_toggle"], ["us", "ru"], False), (["shift:both_capslock_cancel"], ["us"], True), (["shift:breaks_caps"], ["us"], True), (["caps:shiftlock"], ["us"], True), (["shift:both_capslock"], ["us"], True), (["grp:shifts_toggle"], ["us", "ru"], False)):
        for label, p in (("the left Shift", VOCOS), ("the right Shift", {"shifts": "R", "pause": 150})):
            K.set_layout(ids, opts); K.refocus()
            if caps: K.tap("caps_lock"); time.sleep(.4)
            before = K.typed("a"); gestures(f"{opts[0]}{', Caps Lock on' if caps else ''}", [(label, p)], lambda: f"A typed {before!r} before and {K.typed('a')!r} after")
            for _ in range(3):
                now = K.typed("a", wait=.4)
                if now == "a": break
                if now == "A": K.tap("caps_lock")
                else: K.set_layout(["us"], [])
                time.sleep(.4)
    K.set_layout(["us"]); L.close_terminal()


def choose(**o):
    L.me("cat > /tmp/lab-paster.json", stdin=json.dumps(o)); L.log("the lab's companion:", o)
def companion(P):
    """VOCO itself, with the lab's copy of its companion in place of its own."""
    if L.DE != "gnome" or K.X11: return
    L.sh(f"cp -n {PASTER} /root/paster.js"); L.put(L.REPO / "lab/guest/layouts_paster.js", "/root/lab-paster.js", "root"); L.sh(f"cat /root/lab-paster.js > {PASTER}")
    choose(); L.restart(); L.ready(90); time.sleep(8)
    try:
        if not L.open_terminal(): return
        def one(name, clip, read=L.terminal_text, before=None, **o):
            choose(**o); K.told(); before and before(); t = K.tally(); r = K.dictation(read, clip, command=True); bad = K.problems(r["got"], clip)
            L.note(f"experiment, the companion: {name}", f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {r['got']!r}"); return r
        K.listen(); one("as VOCO's own", K.MID)
        said = L.me("journalctl --user -b --no-pager -o cat | grep LABPASTE | tail -3; journalctl --user -b --no-pager -o cat | grep -c LABPASTE")[1]; L.note("the lab's copy of the companion is the one typing", said)
        A.aid("slow", True); K.refocus(); one("Slow Keys, as VOCO's own", K.MID); one("Slow Keys, Shift and Insert each held 330 ms", K.MID, gaps=[330, 330, 12]); one("Slow Keys, each held 330 ms, a longer dictation", K.APOS, gaps=[330, 330, 12]); A.aid("slow", False)
        for delay in P.get("bounce", (500, 900)):
            A.aid("bounce", True, delay); K.refocus(); one(f"Bounce Keys, {delay} ms, as VOCO's own", K.APOS); one(f"Bounce Keys, {delay} ms, the Shift keys in turn", K.APOS, shifts=[42, 54]); A.aid("bounce", False)
        for ids, opts, pend in ((["us+intl"], [], "shift+apostrophe"), (["us"], ["compose:ralt"], "alt_r")):
            what = "a dead key pending" if opts == [] else "a Compose sequence pending"; K.set_layout(ids, opts); K.refocus()
            def press(): K.press("h i spc"); time.sleep(.3); K.press(pend); time.sleep(.3)
            for how in ("", "vfunc", "context"):
                r = one(f"{what}, {'the input method reset first (' + how + ')' if how else 'as VOCO own'}", K.MID, before=press, reset=how); L.log("then A types", repr(K.typed("a")))
            L.close_terminal()
            if L.open_editor():
                one(f"{what}, the input method reset first (vfunc), in the editor", K.MID, L.editor_text, press, reset="vfunc"); L.log("then A types", repr(K.typed("a", read=L.editor_text)))
            L.close_editor(); L.open_terminal()
        for ids, opts, caps in ((["us", "ru"], ["grp:lshift_toggle"], False), (["us"], ["shift:both_capslock_cancel"], True), (["us"], ["shift:breaks_caps"], True)):
            K.set_layout(ids, opts); K.refocus()
            if caps: K.tap("caps_lock"); time.sleep(.4)
            one(f"{opts[0]}{', Caps Lock on' if caps else ''}, with the right Shift", K.MID, shifts=[54]); now = K.typed("a"); L.log("then A types", repr(now))
            if now == "A": K.tap("caps_lock")
        L.log("what the lab's companion saw\n" + L.me("journalctl --user -b --no-pager -o cat | grep LABPASTE | sort | uniq -c | sort -rn | head -40")[1])
    finally:
        L.close_targets(); K.set_layout(["us"]); [A.aid(w, False) for w in ("sticky", "slow", "bounce")]
        L.sh(f"cat /root/paster.js > {PASTER}"); L.me("rm -f /tmp/lab-paster.json")
        if P.get("restart", True): L.restart(); L.ready(90); time.sleep(8)


def run(P):
    for part in (keys, companion):
        if P.get("parts") and part.__name__ not in P["parts"]: continue
        try: part(P)
        except Exception as e: traceback.print_exc(); L.check(f"experiments, {part.__name__}: ran to its end", False, repr(e)); L.q.shot(f"cure-{part.__name__}")
        L.close_targets()
    for w in ("sticky", "slow", "bounce"): A.aid(w, False)
    K.set_layout(["us"])
