"""The desktop's typing aids, turned on in its accessibility settings as the people who need them do, people who may
well dictate: Sticky Keys (the shortcut tapped one key after the other; a Shift latched when words arrive), Slow Keys
and Bounce Keys. Each is first proved to be on by typing. Dictation must start and stop, every word must arrive with
no escape sequence, and the aid must still be on afterwards."""
import time, traceback
import vmlib as L
import scenarios.layouts_lib as K

GNOME = {"sticky": "stickykeys-enable", "slow": "slowkeys-enable", "bounce": "bouncekeys-enable"}
XFCE = {"sticky": "/StickyKeys", "slow": "/SlowKeys", "bounce": "/BounceKeys"}
KDE = {"sticky": "StickyKeys", "slow": "SlowKeys", "bounce": "BounceKeys"}


def aid(which, on, delay=300):
    """Turns one typing aid on or off the way this desktop's accessibility settings do. Returns what the settings say."""
    v = "true" if on else "false"
    if L.DE == "gnome":
        cmd = f"gsettings set org.gnome.desktop.a11y.keyboard {GNOME[which]} {v}; sleep 1.2; gsettings list-recursively org.gnome.desktop.a11y.keyboard | grep -E 'sticky|slow|bounce' | sort | tr '\\n' ';'"
    elif L.DE == "xfce":
        d = f"xfconf-query -c accessibility -p {XFCE[which]}/Delay -n -t int -s {delay}; " if which != "sticky" else ""
        cmd = f"{d}xfconf-query -c accessibility -p {XFCE[which]} -n -t bool -s {v}; sleep 1.2; xfconf-query -c accessibility -lv | tr '\\n' ';'"
    elif L.DE == "kde":
        cmd = f"kwriteconfig6 --file kaccessrc --group Keyboard --key {KDE[which]} --type bool --notify {v}; sleep 1.2; tr '\\n' ';' < ~/.config/kaccessrc"
    else: return f"the lab can't set typing aids on {L.DE}"
    out = L.me(cmd)[1]; L.log(which, "keys", v, "->", out[-500:]); return out


def setting(which):
    if L.DE == "gnome": return L.me(f"gsettings get org.gnome.desktop.a11y.keyboard {GNOME[which]}")[1].strip()
    if L.DE == "xfce": return L.me(f"xfconf-query -c accessibility -p {XFCE[which]}")[1].strip()
    if L.DE == "kde": return L.me(f"kreadconfig6 --file kaccessrc --group Keyboard --key {KDE[which]}")[1].strip()
    return "?"


def works(which):
    """Whether the aid acts on typing right now."""
    if which == "sticky": got = K.typed("shift a", wait=.6); return got == "A", got
    if which == "slow":
        quick = K.typed("a", wait=.6, hold=.07); held = K.typed("a", wait=.5, hold=.65); return quick == "" and held.startswith("a"), (quick, held)
    before = L.terminal_text(); K.tap("a", .04, .07); K.tap("a", .04, .07); time.sleep(.6); got = L.terminal_text()[len(before):]; return got == "a", got


def report(name, r, clip, t, also=""):
    bad = K.problems(r["got"], clip)
    L.check(f"{name}: the words arrive as recognised", not bad, f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {r['got']!r} {also}")
    if bad: K.explain(); L.q.shot("a11y-" + name.split(":")[0].replace(" ", "-"))
    return bad


def tapped(keys):
    """The shortcut as a Sticky Keys user presses it: one key after the other, never two at once."""
    def go(_chord=None, _hold=None):
        for k in keys: K.tap(k, .09, .25)
    return go


def sticky(P):
    aid("sticky", True); K.refocus(); on, got = works("sticky")
    L.check("Sticky Keys: on (Shift, then A, types a capital)", True if on else None, repr(got))
    if not on: return
    # The shortcut one key after the other. On GNOME a tap of Super alone opens the overview, so say what happened.
    before = L.terminal_text(); t = K.tally(); tapped(["meta_l", "x"])(); live = K.mic(); L.q.shot("sticky-taps")
    if not live:
        L.q.chord("esc"); time.sleep(.6); L.q.chord("esc"); time.sleep(.6); K.refocus()
    L.check("Sticky Keys: Super then X, tapped one after the other, starts dictation", True if live else None, "no microphone opened" if not live else "")
    if live:
        L.say(K.MID); time.sleep(.7); tapped(["meta_l", "x"])(); stopped = K.mic(False, 3)
        if not stopped:
            L.q.shot("sticky-taps-stop"); L.q.chord("esc"); time.sleep(.5); K.refocus(); L.cli_toggle(); K.mic(False, 4)
        after = L.settle(L.terminal_text, before); r = {"got": after[len(before):]}
        L.check("Sticky Keys: Super then X, tapped one after the other, stops dictation", stopped, "")
        report("Sticky Keys, shortcut tapped", r, K.MID, t)
    # The same dictation however it starts: the paste keys themselves under Sticky Keys.
    t = K.tally(); r = K.dictation(L.terminal_text, K.APOS, command=True); report("Sticky Keys, started by the command", r, K.APOS, t)
    still, got = works("sticky")
    L.check("Sticky Keys: still on after dictating", still and setting("sticky") == "true", f"Shift then A typed {got!r}; the setting says {setting('sticky')}")
    # A Shift latched when the words arrive, as after a tap of Shift before speaking.
    aid("sticky", True); K.refocus(); before = L.terminal_text(); t = K.tally()
    L.cli_toggle(); live = K.mic(); time.sleep(.4); K.tap("shift", .09); L.say(K.MID); time.sleep(3)
    during = L.terminal_text()[len(before):]; L.cli_toggle(); K.mic(False, 4); after = L.settle(L.terminal_text, before)[len(before):]
    clip = K.clipboard(); nxt = K.typed("a")
    kept = not K.problems(after, K.MID) or L.wer(L.reference(K.MID), clip) <= .5
    L.check("Sticky Keys, Shift latched while dictating: no word is lost (typed, or copied for the person to paste)", kept and live,
            f"typed while speaking {during!r}; typed in the end {after!r}; clipboard {clip!r}; the next A typed {nxt!r}; pastes {K.since(t)}")
    if not kept: K.explain()
    aid("sticky", False)


def slow(P):
    aid("slow", True); K.refocus(); on, got = works("slow")
    L.check("Slow Keys: on (a quick tap types nothing, a held key types)", True if on else None, repr(got))
    if not on: return
    t = K.tally(); r = K.dictation(L.terminal_text, K.MID, hold=.7)
    L.check("Slow Keys: the shortcut, held as Slow Keys asks, starts and stops dictation", (r["start"] == "the shortcut" and r["stop"] == "the shortcut") if L.OWN_KEY else None, f"started by {r['start']}, stopped by {r['stop']}")
    report("Slow Keys", r, K.MID, t)
    t = K.tally(); r = K.dictation(L.terminal_text, K.APOS, command=True); report("Slow Keys, started by the command", r, K.APOS, t)
    still, got = works("slow"); L.check("Slow Keys: still on after dictating", still and setting("slow") == "true", f"{got!r}; the setting says {setting('slow')}")
    aid("slow", False)


def bounce(P):
    aid("bounce", True); K.refocus(); on, got = works("bounce")
    L.check("Bounce Keys: on (A tapped twice quickly types one a)", True if on else None, repr(got))
    if not on: return
    for n, clip in enumerate((K.APOS, K.SHORT, K.MID, K.SHORT)):
        t = K.tally(); r = K.dictation(L.terminal_text, clip); report(f"Bounce Keys, dictation {n + 1}", r, clip, t)
        if n == 0: L.check("Bounce Keys: the shortcut starts and stops dictation", (r["start"] == "the shortcut" and r["stop"] == "the shortcut") if L.OWN_KEY else None, f"started by {r['start']}, stopped by {r['stop']}")
        time.sleep(1)
    still, got = works("bounce"); L.check("Bounce Keys: still on after dictating", still and setting("bounce") == "true", f"{got!r}; the setting says {setting('bounce')}")
    aid("bounce", False)


def run(P):
    try:
        for part in (sticky, slow, bounce):
            if P.get("parts") and part.__name__ not in P["parts"]: continue
            if not L.open_terminal(): return
            try: part(P)
            except Exception as e: traceback.print_exc(); L.check(f"typing aids, {part.__name__}: ran to its end", False, repr(e)); L.q.shot(f"a11y-{part.__name__}")
            for w in ("sticky", "slow", "bounce"): aid(w, False)
            time.sleep(.5); K.refocus(); clean = K.typed("a a", wait=.6)
            L.check(f"typing is as before once {part.__name__} keys are off", True if clean == "aa" else None, repr(clean))
            L.close_terminal()
    finally:
        for w in ("sticky", "slow", "bounce"): aid(w, False)
        L.close_targets()
