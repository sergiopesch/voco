"""First-run setup of the snap on GNOME Wayland, the ways a person can answer GNOME's Remote Desktop dialog: Cancel,
Escape, Share without the switch, and at last Allow. Each refusal must keep the step, say what happened and offer
the button again (AGENTS.md, Onboarding). Then the last screen with Super+X already taken by another GNOME shortcut:
setup must say by what and offer VOCO's other shortcuts (docs/install.md, Snap Store), and a change made in GNOME's
own keyboard settings must show in VOCO (docs/everyday-use.md)."""
import time
import vmlib as L
from scenarios import snap_lib as S

MK = "org.gnome.settings-daemon.plugins.media-keys"
BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings"


# What VOCO says after each way to refuse (portal_keys.rs), and where its page has the button once a refusal stands.
SAYS = {"cancel": "GNOME didn't allow VOCO to type", "escape": "GNOME didn't allow VOCO to type", "share-without-switch": "GNOME didn't allow VOCO to type", "share-without-remember": "GNOME didn't remember the permission"}
ALLOW = (169, 405)


def words(label): return S.eyes(label)


def fresh(keep_gnome=False):
    """VOCO as never run: no settings, no state; GNOME's keyboard shortcuts as a new account has them unless kept."""
    L.quit_voco(); time.sleep(1); L.me(f"rm -rf {L.CONFIG_DIR} {L.STATE_DIR}")
    if not keep_gnome: L.me(f"dconf reset -f {BASE}/; gsettings reset {MK} custom-keybindings; true")


def other_shortcut(binding="<Super>x", name="My notes"):
    """Another custom shortcut of the person's own on VOCO's keys."""
    p = f"{BASE}/custom0/"
    L.me(f"gsettings set {MK}.custom-keybinding:{p} name '{name}'; gsettings set {MK}.custom-keybinding:{p} command 'true'; gsettings set {MK}.custom-keybinding:{p} binding '{binding}'; gsettings set {MK} custom-keybindings \"['{p}']\"")
    L.log("GNOME now holds\n" + S.shortcuts())


def refusals():
    """Each way to refuse GNOME's dialog on the step before the voice test. Returns whether setup is still on that step."""
    fresh(); L.launch(); time.sleep(8); w = words("setup-first")
    if not L.press("Continue", 40): return L.check("setup's first screen has Continue", False, w[:300])
    time.sleep(2.5); w = words("setup-typing-step")
    L.check("setup asks for GNOME's permission and says what GNOME will show", S.near(w, "Allow typing") and S.near(w, "turn on Allow Remote Interaction, then choose Share"), w[:500])
    for how in ("cancel", "escape", "share-without-switch", "share-without-remember"):
        t = S.clock(); sessions = S.typing_sessions()
        S.press_button("Allow typing", 12, at=ALLOW); time.sleep(3); d = S.dialog()
        if not L.check(f"{how}: Allow typing opens GNOME's dialog", bool(d), "" if d else words(f"setup-{how}-no-dialog")[:300]): continue
        L.q.shot(f"setup-{how}-dialog")
        if how == "cancel": S.dialog_cancel(d)
        elif how == "escape": L.q.chord("esc"); time.sleep(2.5)
        elif how == "share-without-switch":
            S.dialog_allow(d, switch=False); still = S.has_dialog(); w = words("setup-share-without-switch-pressed")
            L.check("Share without the switch: GNOME's dialog stays, and VOCO says it waits for it", still and S.near(w, "Waiting for GNOME", .75), w[:400])
            L.q.chord("esc"); time.sleep(2.5)
        else:
            # The dialog's own "Remember This Selection", which starts ticked: without it GNOME gives VOCO nothing to keep.
            box = L.click_words("Remember This Selection", 8, find=True)
            if not box: L.log("no Remember This Selection on this GNOME's dialog"); L.q.chord("esc"); time.sleep(2.5); continue
            L.q.click(*box); time.sleep(1); S.dialog_allow(d)
        time.sleep(2); w = words(f"setup-after-{how}"); S.crop(f"setup-after-{how}-words", 90, 320, 960, 150, 120)
        L.check(f"{how}: the step stays, says what happened and offers the button again", S.near(w, "Allow typing") and S.near(w, SAYS[how], .7), w[-500:])
        L.check(f"{how}: the refusal says what to do next", S.near(w, "Choose Allow typing again", .75) or S.near(w, "Remember This Selection", .75), w[-300:])
        L.check(f"{how}: no permission is saved", L.me(f"test -s {L.CONFIG_DIR}/remote-desktop-token")[0] != 0, L.me(f"ls -la {L.CONFIG_DIR}")[1])
        L.note(f"{how}: notifications, GNOME typing sessions", f"{S.notes(t)} sessions {sessions} -> {S.typing_sessions()} (GNOME keeps one for each dialog that was refused; no icon shows for it)")
        if S.has_dialog(): L.check(f"{how}: GNOME's dialog is gone", False, ""); L.q.shot(f"setup-{how}-dialog-still-open"); L.q.chord("esc"); time.sleep(2.5)
    return True


def rest_of_setup():
    """From the voice test to the last screen. Returns the last screen's words, or None."""
    if not S.voice_test(): return None
    if not (S.go_on() and L.press("Skip for now", 30)): L.q.shot("no-continue"); return None
    time.sleep(3); return words("setup-last")


def taken():
    """The last screen without the permission, then with it while another shortcut holds Super+X."""
    w = rest_of_setup()
    if w is None: return L.check("setup reaches its last screen", False, L.screen_words()[:400])
    low = w.lower()
    L.check("typing not allowed yet: the last screen offers Allow typing and names no shortcut to press", S.near(w, "Allow typing") and "press again to finish" not in low, w[:800])
    if "done" in low.split() and L.press("Done", 6): time.sleep(3); w = words("setup-done-without-typing")
    L.check("setup doesn't complete while typing isn't allowed", (L.config() or {}).get("onboardingCompleted") is not True, f"{L.config()} | {w[:300]}")
    other_shortcut()
    S.press_button("Allow typing", 15, at=(169, 345))
    time.sleep(3); S.dialog_allow(); time.sleep(4); w = words("setup-last-allowed"); low = w.lower()
    L.check("allowed: GNOME's answer is saved", L.me(f"test -s {L.CONFIG_DIR}/remote-desktop-token")[0] == 0, L.me(f"ls -la {L.CONFIG_DIR}")[1])
    L.check("Super+X taken: setup says what uses it", S.near(w, "is already your custom shortcut My notes", .7), w[-400:])
    L.check("Super+X taken: setup offers VOCO's other shortcuts", "alt+d" in low and "alt+shift+d" in low, w[:800])
    L.check("Super+X taken: setup names no shortcut to press yet", "press again to finish" not in low, w[:800])
    L.note("the config while the shortcut is refused", L.me(f"cat {L.CONFIG_DIR}/config.json; ls {L.CONFIG_DIR}")[1])
    if not L.press("Use Alt+D", 15): L.q.shot("no-use-alt-d"); return
    time.sleep(3); w = words("setup-alt-d"); cfg = L.config() or {}
    held = S.shortcuts()
    L.check("Use Alt+D: GNOME holds Alt+D for VOCO, the other shortcut is untouched, and VOCO saved it",
            "<Alt>d" in held and "binding='<Super>x'" in held and "My notes" in held and cfg.get("hotkey") == "Alt+D", f"config hotkey={cfg.get('hotkey')!r}\n{held}")
    done = L.press("Done", 15); time.sleep(3)
    L.check("setup finishes with the other shortcut", done and (L.config() or {}).get("onboardingCompleted") is True, str(L.config())[:300])
    if not L.open_terminal(): return
    before = L.terminal_text(); L.q.chord("alt+d"); time.sleep(1.5); live = L.recording(); L.say(L.SHORT); time.sleep(.7); L.q.chord("alt+d")
    got = L.settle(L.terminal_text, before)[len(before):]
    L.check("Alt+D starts and stops dictation", live and L.good(L.reference(L.SHORT), got) and not L.recording(), f"live={live} got={got!r}")
    L.toggle(); time.sleep(2); L.check("Super+X, still the other shortcut's, starts nothing", not L.recording(), ""); S.rest()
    # The person frees Super+X and gives it to VOCO in GNOME's own keyboard settings.
    L.me(f"dconf reset -f {BASE}/custom0/; gsettings set {MK} custom-keybindings \"['{BASE}/voco/']\"; gsettings set {MK}.custom-keybinding:{BASE}/voco/ binding '<Super>x'"); time.sleep(3)
    cfg = L.config() or {}
    L.check("a change of VOCO's keys in GNOME's settings shows in VOCO", cfg.get("hotkey") == "Super+X", f"config hotkey={cfg.get('hotkey')!r}\n{S.shortcuts()}")
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("Super+X dictates after that change", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest(); L.close_terminal()


def run(P):
    if not (L.SNAP and L.SESSION == "wayland" and L.DE == "gnome"): return L.note("snap_setup", "only the snap on GNOME Wayland asks GNOME for its typing permission")
    S.notes_start()
    try:
        if refusals(): taken()
    finally:
        cfg = L.config() or {}
        if not (cfg.get("onboardingCompleted") and cfg.get("hotkey", "Super+X") == "Super+X" and L.me(f"test -s {L.CONFIG_DIR}/remote-desktop-token")[0] == 0 and "voco/" in S.shortcuts()):
            L.log("setup is walked again the lab's proven way, so what follows has a working VOCO"); L.q.shot("before-repair"); fresh(); S.walk_setup() or L.setup(required=False); time.sleep(3)
        S.gnome_keeps()
        L.note("after setup: config, GNOME's shortcuts", f"{L.config()}\n{S.shortcuts()}")
