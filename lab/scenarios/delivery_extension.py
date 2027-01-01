"""VOCO Exact Field, the package's Chromium extension: Alt+Shift+V in a tab where it is turned on writes each phrase straight
into the field. The extension is loaded as its guide says and turned on with its toolbar button. Then exact text in a text
area and a line of text; a page whose script is busy; the caret moved to another field and the person typing in the same one,
which must end the writing with the rest on the clipboard; and a password field, which must start nothing. The words in the
field and on the clipboard together must be every word once.

Params: parts (exact, busy, leave, typing, password), folder and host (where a dry run keeps the package's two)."""
import time
import vmlib as L
from scenarios import audio_common as A, delivery_common as C

ID, HOST = "dohnphckdenppjhdafmhefhomomodgcc", "voco-browser-host"
def press(): L.q.chord("alt+shift+v")
def connected(): return L.me(f"pgrep -x {HOST[:15]}")[0] == 0     # a program's name is cut to fifteen letters


def turn_on():
    """A click on the extension's button. A policy pins it, so it is somewhere right of the address; which place is tried out."""
    at = L.click_words("127.0.0.1:8766", 6, find=True) or L.click_words("127.0.0.1", 6, find=True)
    if not at:       # the tab's title is above the address
        tab = L.click_words("lab fields", 8, find=True); at = tab and (tab[0], tab[1] + 43)
    if not at: L.q.shot("extension-no-address"); return False
    for x in range(1240, 940, -14):
        L.q.click(x, at[1]); time.sleep(.5)
        if L.wait("the extension's host", connected, 1.2, .3): L.log("the extension's button is at", x, at[1]); time.sleep(1.5); L.q.shot("extension-on"); return True
        L.q.chord("esc")
    L.q.shot("extension-not-on"); return False


def fresh(t, field="textarea"):
    """The caret in an empty field."""
    t.focus(field); L.q.chord("ctrl+a"); L.q.chord("delete"); time.sleep(.6)


def dictated(t, words, **more):
    since = len(A.notes()); C.set_clip("PERSON-COPIED-THIS"); got, facts = C.dictate(words, t, key=press, every=2, tail=4.0, **more); clip = C.get_clip()
    return got, "" if clip == "PERSON-COPIED-THIS" else clip, [s for s, _ in A.said(since)], facts


def exact(t):
    for field in ("textarea", "input"):
        t.focus(field)
        if not L.focused(t.read, f"the extension's {field}"): continue
        for text in (C.PLAIN, C.UNICODE):
            got, clip, said, facts = dictated(t, text)
            C.exact(f"Exact Field, {field}: {'a sentence' if text is C.PLAIN else 'accented names right after it'}, exactly", got.strip(" "), text)
            L.log(f"Exact Field, {field}: live={facts['live']} ends {got[-6:]!r}, clipboard {clip[:80]!r}, VOCO said {said}")


def whole(name, got, clip, words, said, person=""):
    mine = got.replace(person, "") if person else got
    L.check(f"Exact Field, {name}: every word is in the field or on the clipboard, none twice", (mine + clip).split() == words.split(), f"{len(mine)} of {len(words)} characters in the field, clipboard {clip[:160]!r} | {C.explain(' '.join((mine + clip).split()), words)[:400]} | VOCO said {said}")


def busy(t):
    fresh(t)
    for ms in (400, 1200, 2500):
        L.me(f"echo '{ms} 3500' > /tmp/lab-dweb.busy"); time.sleep(3); words = C.many(50); got, clip, said, facts = dictated(t, words); L.me("rm -f /tmp/lab-dweb.busy"); time.sleep(4)
        whole(f"a page whose script is busy {ms} ms in every 3.5 s", got, clip, words, said)


def leave(t):
    fresh(t); words = C.many(45)
    def during(t0, total): time.sleep(3); L.me("echo input > /tmp/lab-dweb.focus")
    got, clip, said, facts = dictated(t, words, during=during); L.me("echo textarea > /tmp/lab-dweb.focus"); time.sleep(1); whole("the caret moved to another field mid-dictation", got, clip, words, said)


def typing(t):
    fresh(t); words = C.many(45)
    def during(t0, total): time.sleep(3); L.q.chord("minus", hold=.03)
    got, clip, said, facts = dictated(t, words, during=during); whole("the person types a sign in the same field mid-dictation", got, clip, words, said, person="-")


def password(t):
    t.focus("password"); time.sleep(1); L.me(f": > {C.WLOG}"); C.write_plan("this must not be written", every=2); press(); opened = L.wait("a microphone that must not open", L.recording, 4, .3)
    L.check("Exact Field, a password field: the shortcut starts nothing", not opened, f"recording={bool(opened)}")
    if opened: L.cli_toggle(); time.sleep(3)


PARTS = {"exact": exact, "busy": busy, "leave": leave, "typing": typing, "password": password}
def run(P):
    if not C.scripted_voco(): C.real_voco(); return
    folder, host = P.get("folder", "/usr/share/voco/chromium"), P.get("host", f"/usr/libexec/{HOST}"); t = C.Web("chromium", f"--start-maximized --load-extension={folder}")
    try:
        A.watch()
        if L.me(f"test -e {folder}/manifest.json && test -x {host}")[0]: L.note("Exact Field", "this package has no Chromium extension"); return
        L.sh("mkdir -p /etc/chromium/policies/managed; cat > /etc/chromium/policies/managed/lab.json", stdin='{"ExtensionSettings": {"%s": {"toolbar_pin": "force_pinned"}}}' % ID)
        if not C.opened(t): return
        if not turn_on(): L.note("Exact Field", "its button wasn't found, so nothing was tried"); return
        L.check("Exact Field: a click on its button connects it to VOCO", True, L.me(f"pgrep -x {HOST[:15]} -a | cut -c1-200")[1])
        t.focus("textarea"); before = t.read(); C.write_plan("ready to go", every=2); started = C.start_dictation(press); C.said_all(8); time.sleep(1.5); C.stop_dictation(press) if started else None; time.sleep(1.5)
        got = t.read()[len(before):]; L.check("Exact Field: Alt+Shift+V starts a dictation that writes into the field", started and got.strip() == "ready to go", repr(got))
        if not started: L.q.shot("extension-no-start"); return
        for part in P.get("parts", list(PARTS)):
            L.log("part", part)
            try: PARTS[part](t)
            except Exception as e:
                import traceback; traceback.print_exc(); L.check(f"Exact Field, {part}: ran to its end", False, repr(e)); L.q.shot(f"extension-{part}-exception")
            if L.recording(): L.cli_toggle(); time.sleep(3)
    finally:
        L.sh("rm -f /etc/chromium/policies/managed/lab.json"); t.close() if hasattr(t, "unit") else None; C.real_voco()
