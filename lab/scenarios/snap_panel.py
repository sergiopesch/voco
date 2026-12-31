"""The optional GNOME panel with the snap (docs/install.md: "VOCO then types through it, without GNOME's orange
icon"). The extension is built from this branch as extensions.gnome.org would carry it and installed for the person.
With it GNOME's custom shortcut and the panel both hold Super+X: one press must still be one toggle. Words must
arrive without a remote-access session; the panel turned off in the middle of a dictation must lose no words; and
turned off for good, VOCO must go back to GNOME's portal by itself."""
import subprocess, sys, time
import vmlib as L
from scenarios import snap_lib as S

UUID = "voco-panel@sergiopesch.com"


def install():
    zip_ = L.W / "voco-panel.zip"; zip_.unlink(missing_ok=True)
    p = subprocess.run([sys.executable, str(L.REPO / "scripts/package-gnome-panel.py"), str(zip_)], capture_output=True, text=True)
    if not L.check("the panel builds from this branch", p.returncode == 0 and zip_.exists(), (p.stdout + p.stderr)[-400:]): return False
    L.put(zip_, "voco-panel.zip")
    L.me("gnome-extensions install --force ~/voco-panel.zip; echo install=$?; ls ~/.local/share/gnome-shell/extensions/", quiet=False)
    L.restart(); L.ready(90); time.sleep(8)   # GNOME on Wayland finds a newly installed extension at the next sign-in
    L.me(f"gnome-extensions enable {UUID}; echo enable=$?; sleep 6; gnome-extensions info {UUID} | head -12; voco --check-panel; echo check-panel=$?; voco --check-desktop-input; echo check-desktop-input=$?", quiet=False)
    out = L.me(f"gnome-extensions info {UUID}")[1]
    return L.check("GNOME loads the panel", "ACTIVE" in out.upper() or "ENABLED" in out.upper(), out[-400:])


def attached(): return L.me("voco --check-panel >/dev/null 2>&1; echo $?")[1].strip() == "0"


def run(P):
    if not (L.SNAP and L.SESSION == "wayland" and L.DE == "gnome"): return L.note("snap_panel", "the panel is for GNOME on Wayland")
    S.notes_start(); idle_before = S.orange(); S.crop("bar-before-panel")
    if not install(): return
    S.notes_start(); time.sleep(4); S.crop("bar-with-panel"); L.q.shot("with-panel")
    L.note("with the panel", f"check-panel says attached={attached()}; GNOME's shortcuts:\n{S.shortcuts()}")
    if not L.open_terminal(): return
    idle = S.orange()
    # One dictation: no remote-access session, the words arrive.
    t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(6)
    sessions = S.typing_sessions(); new = S.new_orange(S.orange(), idle); S.crop("bar-panel-dictating"); speech.wait(); time.sleep(.7); L.toggle()
    got = L.settle(L.terminal_text, before)[len(before):]; e = L.wer(L.reference(L.LONGER), got)
    L.check("with the panel VOCO types without GNOME's remote-access session", live and sessions == 0 and e <= .34, f"live={live} sessions={sessions} new orange={new} wer={e:.2f} got={got!r} notifications={S.notes(t)}")
    S.rest()
    # Both GNOME's custom shortcut and the panel hold Super+X: every press is one toggle.
    wrong = []
    for i in range(P.get("presses", 12)):
        want = i % 2 == 0; S.tap(); time.sleep(2.6 if want else 3.0)
        if L.recording() != want: wrong.append(i); S.rest(); break
    L.check("with the panel, each press of Super+X is one toggle", not wrong, f"wrong at press {wrong}; {S.shortcuts().count('binding=')} GNOME shortcuts")
    S.rest()
    # The panel turned off in the middle of a dictation.
    t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(5)
    L.me(f"gnome-extensions disable {UUID}"); speech.wait(); time.sleep(.8); still = L.recording()
    if still: L.toggle()
    got = L.settle(L.terminal_text, before)[len(before):]; time.sleep(1.5); open_ = L.recording(); rest = S.paste_clipboard(); both = L.wer(L.reference(L.LONGER), got + " " + rest)
    L.note("the panel turned off in the middle of a dictation", f"started={live} recording until Stop={still} typed={got!r} clipboard={rest!r} notifications={S.notes(t)}")
    L.check("panel turned off in the middle: the microphone is closed after Stop", not open_, "")
    L.check("panel turned off in the middle: the words are typed or copied, none lost", both <= .34 or L.wer(L.reference(L.LONGER), got) <= .34, f"wer of typed and clipboard={both:.2f}")
    S.rest(); time.sleep(3)
    # Without the panel again: back to GNOME's portal by itself.
    t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.SHORT[0])); time.sleep(1.5); sessions = S.typing_sessions(); speech.wait(); time.sleep(.7); L.toggle()
    got = L.settle(L.terminal_text, before)[len(before):]
    L.check("panel off: VOCO types through GNOME's portal again, with no restart", live and sessions == 1 and L.good(L.reference(L.SHORT), got), f"live={live} sessions={sessions} got={got!r} notifications={S.notes(t)}")
    S.rest(); S.crop("bar-panel-off")
    if P.get("keep", True):
        # On again, for the scenarios that follow (stops, the lock screen).
        L.me(f"gnome-extensions enable {UUID}"); time.sleep(8)
        got, ref, live = L.dictate(L.terminal_text, L.SHORT)
        L.check("panel on again: VOCO types through it again", live and L.good(ref, got) and attached(), f"live={live} attached={attached()} got={got!r}"); S.rest()
    L.close_terminal(); L.note("orange before the panel was installed", idle_before)
