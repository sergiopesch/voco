"""IBus with a real engine in use (Anthy, Mozc, libpinyin, Hangul, m17n, Typing Booster), chosen as an input source
the way GNOME's settings choose it, or with `ibus engine` on other desktops: each engine is first proved to be the
one typing, then dictation must start and stop by the shortcut and every word must arrive, into a terminal and a
text editor, also with a composition left open. Last, VOCO's own input source from the package, added and used."""
import re, time, traceback
import vmlib as L
import scenarios.layouts_lib as K

AFTER = True
PACKAGES = {"fedora": "ibus-anthy ibus-libpinyin ibus-hangul ibus-m17n ibus-typing-booster ibus-mozc",
            "ubuntu": "ibus-anthy ibus-libpinyin ibus-hangul ibus-m17n ibus-typing-booster ibus-mozc",
            "debian": "ibus-anthy ibus-libpinyin ibus-hangul ibus-m17n ibus-typing-booster ibus-mozc"}
WANTED = [("Anthy (Japanese)", r"^anthy$"), ("Mozc (Japanese)", r"^mozc"), ("libpinyin (Chinese)", r"^libpinyin$"), ("Hangul (Korean)", r"^hangul$"),
          ("m17n (Hindi itrans)", r"^m17n:hi:itrans$"), ("Typing Booster", r"^typing-booster$")]
GNOME = L.DE == "gnome"
IM_ENV = "-E GTK_IM_MODULE=ibus -E QT_IM_MODULE=ibus -E XMODIFIERS=@im=ibus"


def install():
    pm = "dnf -y install" if L.FAMILY == "fedora" else "DEBIAN_FRONTEND=noninteractive apt-get install -y"
    for p in PACKAGES[L.FAMILY].split():
        rc, out = L.sh(f"{pm} {p} 2>&1 | tail -2", timeout=600); L.log("install", p, "->", rc, out[-160:].replace("\n", " | "))
    L.restart(); L.ready(90); time.sleep(8)
    if not GNOME:   # elsewhere nothing starts IBus for the session: the person's own start line
        L.app("ibus-daemon -rx", "lab-ibus"); time.sleep(5)


def engines():
    out = L.me("ibus list-engine 2>&1")[1]; names = re.findall(r"^\s+(\S+) - ", out, re.M)
    L.log("IBus engines:", " ".join(names)[:1500] or out[-400:])
    return [(label, next((n for n in names if re.match(rx, n)), None)) for label, rx in WANTED], "voco" in names


def use(engine):
    """Makes an engine the one in use, and says which engine IBus then reports."""
    if GNOME: K.gnome_sources([("ibus", engine)] if engine else [("xkb", "us")])
    else: L.me(f"ibus engine {engine or 'xkb:us::eng'}; sleep 1")
    time.sleep(2); return L.me("ibus engine 2>&1 | tail -1")[1].strip()


def open_terminal():
    """The lab's terminal, started with the variables an IBus session gives its apps where the desktop gives none."""
    if GNOME: return L.open_terminal()
    L.me("rm -f /tmp/lab-term.jsonl"); t, run = L.terminal_command("python3 /home/tester/guest/term.py")
    L.app(run, "lab-term", IM_ENV); L.wait("terminal", lambda: L.me("pgrep -f guest/term.py")[0] == 0, 30); time.sleep(3); K.refocus(); return t


def one(label, engine, P):
    use(None)   # the lab proves the terminal has the keyboard with a plain z, which an engine would hold in a composition
    if not open_terminal(): return
    now = use(engine); K.refocus()
    typed = K.typed("n i h a o spc ret", wait=1.5)
    L.check(f"{label}: the engine is the one typing", True if now == engine else None, f"IBus reports {now!r}; the keys N I H A O Space Enter typed {typed!r} (a US keyboard alone types 'nihao \\r')")
    t = K.tally(); r = K.dictation(L.terminal_text, K.APOS); bad = K.problems(r["got"], K.APOS)
    L.check(f"{label}: the shortcut starts and stops dictation", (r["start"] == "the shortcut" and r["stop"] == "the shortcut") if L.OWN_KEY else None, f"started by {r['start']}, stopped by {r['stop']}")
    L.check(f"{label}: the words arrive as recognised (terminal)", not bad, f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {r['got']!r}")
    if bad: K.explain(); L.q.shot(f"ime-{engine}-terminal")
    if any(o in label for o in P.get("long", ["Anthy", "libpinyin", "Booster"])):
        t = K.tally(); r = K.dictation(L.terminal_text, L.LONG); bad = K.problems(r["got"], L.LONG)
        L.check(f"{label}: a minute of dictation arrives as recognised (terminal)", not bad, f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {r['got'][:300]!r}")
        if bad: K.explain(); L.q.shot(f"ime-{engine}-long")
    # A composition left open when the words arrive.
    # What was open may be committed before the words or be dropped: that is the engine's own choice, so it is taken off.
    K.press("n i"); time.sleep(.5); K.told(); t = K.tally(); r = K.dictation(L.terminal_text, K.MID)
    got = re.sub(r"^\s*(ni|n i|に|니|你|नि|ñi)\s?", "", r["got"]); bad = [b for b in K.problems(got, K.MID) if not b.startswith("characters no recogniser") or "x1b" in b]; K.press("esc"); time.sleep(.3)
    L.check(f"{label}: with a composition open, the words arrive whole (terminal)", not bad, f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {r['got']!r} | the person was told {K.told()}")
    if bad: K.explain(); L.q.shot(f"ime-{engine}-open")
    L.close_terminal()
    if GNOME and L.open_editor():
        K.press("h i spc ret"); time.sleep(.5); t = K.tally(); r = K.dictation(L.editor_text, K.APOS); bad = K.problems(r["got"], K.APOS)
        L.check(f"{label}: the words arrive as recognised (text editor)", not bad, f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {r['got']!r}")
        if bad: K.explain(); L.q.shot(f"ime-{engine}-editor")
    L.close_editor()


def own(P):
    """VOCO Dictation, the package's own input source: added, chosen, and dictated with."""
    now = use("voco"); ok = now == "voco"
    L.check("VOCO Dictation: IBus lists it and it can be chosen", ok, f"IBus reports {now!r}")
    if not ok: return
    time.sleep(3)
    for target, opener, read, close in (("text editor", L.open_editor, L.editor_text, L.close_editor), ("terminal", open_terminal, L.terminal_text, L.close_terminal)):
        if target == "text editor" and not GNOME: continue
        if not opener(): close(); continue
        typed = K.typed("h i spc", read=read); bad_all, routes, t = [], [], K.tally()
        for clip in (K.SHORT, K.APOS, K.SHORT, K.MID):
            r = K.dictation(read, clip); p = K.problems(r["got"], clip); routes.append((r["start"], r["stop"]))
            if p: bad_all.append(f"{'; '.join(p)}: {r['got']!r}")
            if re.search(r"(^|\s)x(\s|$)", r["got"].lower()): bad_all.append(f"the shortcut's letter was typed: {r['got']!r}")
        L.check(f"VOCO Dictation chosen: typing still works ({target})", typed == "hi ", repr(typed))
        L.check(f"VOCO Dictation chosen: the shortcut starts and stops four dictations ({target})", all(a == "the shortcut" and b == "the shortcut" for a, b in routes) if L.OWN_KEY else None, repr(routes))
        L.check(f"VOCO Dictation chosen: the words arrive as recognised ({target})", not bad_all, f"{bad_all or 'exact'} | pastes {K.since(t)}")
        if bad_all: K.explain()
        L.log("route:", L.perf_events("hotkey_event_received|shortcut_route|ibus", 6)); close()


def run(P):
    try:
        if P.get("install", True): install()
        K.listen(); found, voco = engines()
        L.check("VOCO's input source is installed with the package", voco if not L.SNAP else None, "")
        for label, engine in found:
            if P.get("only") and not any(o in label for o in P["only"]): continue
            if not engine: L.note(f"{label}: not installed here, so not tried"); continue
            try: one(label, engine, P)
            except Exception as e: traceback.print_exc(); L.check(f"{label}: ran to its end", False, repr(e)); L.q.shot("ime-exception")
            L.close_targets()
        if voco and P.get("own", True):
            try: own(P)
            except Exception as e: traceback.print_exc(); L.check("VOCO Dictation: ran to its end", False, repr(e))
    finally:
        L.close_targets(); use(None); K.set_layout(["us"])
