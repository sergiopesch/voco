"""The snap on a Wayland desktop that isn't GNOME, where it can't type (docs/install.md: "it can't type, and setup
says so. Use the Debian package or the RPM"). Setup must say so in words a person sees, voco --check-desktop-input
must say the same, and a VOCO whose setup was finished elsewhere must refuse to start a dictation, with the reason,
and open no microphone."""
import time
import vmlib as L
from scenarios import snap_lib as S

AFTER = False   # no dictation is possible here
WORDS = ("types only on gnome", ".deb or rpm")


def says(text): return all(w in " ".join(text.lower().split()) for w in WORDS)


def run(P):
    if not L.SNAP or L.SESSION != "wayland" or L.DE == "gnome": return L.note("snap_elsewhere", "for the snap on a Wayland desktop other than GNOME")
    S.notes_start()
    L.sh("snap list voco; snap connections voco", quiet=False)
    out = L.me("echo $XDG_CURRENT_DESKTOP $XDG_SESSION_TYPE; /snap/bin/voco --version; /snap/bin/voco --check-desktop-input; echo check-desktop-input=$?")[1]
    L.check("voco --check-desktop-input says the snap can't type on this desktop", says(out) and "check-desktop-input=0" not in out, out[-700:])
    # First run, as a person meets it.
    L.launch(); time.sleep(8); seen = [L.screen_words()]; L.q.shot("elsewhere-1")
    for step, name in enumerate(("Continue", "Start test")):
        if not L.press(name, 25): break
        time.sleep(3)
        if name == "Start test": L.play(L.clip(L.LONGER[0])).wait(); time.sleep(.5); L.press("Finish test", 20); time.sleep(4)
        seen.append(L.screen_words()); L.q.shot(f"elsewhere-{step + 2}")
    for name in ("Details", "Check desktop setup", "Details"):
        if L.click_words(name, 5): time.sleep(3); seen.append(L.screen_words()); L.q.shot(f"elsewhere-{name.split()[0].lower()}-{len(seen)}")
    for i, w in enumerate(seen): L.log(f"screen {i + 1}: {w[:700]}")
    L.check("setup says the snap can't type here and names the packages", any(says(w) for w in seen), " || ".join(w[:260] for w in seen)[-1400:])
    L.check("setup doesn't finish on a desktop where it can't type", (L.config() or {}).get("onboardingCompleted") is not True, str(L.config())[:300])
    L.note("notifications during setup", S.notes())
    # A VOCO whose setup was finished elsewhere, as after a switch of desktop at the sign-in screen.
    L.fresh_voco(); time.sleep(8); t = S.clock()
    rc, out = L.me("/snap/bin/voco --toggle; echo toggle=$?"); time.sleep(4); live = L.recording(); n = S.notes(t); L.q.shot("elsewhere-toggle")
    L.check("a dictation is refused with the reason, and no microphone opens", not live and any(says(s + " " + b) for _, s, b in n), f"toggle: {out[-200:]} live={live} notifications={n}")
    if live: L.me("/snap/bin/voco --toggle"); time.sleep(3)
    L.check("no microphone is left open", not L.recording(), "")
    S.denials("refusals on a desktop where the snap can't type")
