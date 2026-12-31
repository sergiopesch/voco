"""The faults this domain has proven, again and often enough for a rate: a shortcut pressed while the settings can't be
read must not come back later by itself (after Retry it opened the microphone, after Reset it closed setup), a link to
nothing must not become fresh settings, a list written by hand must be repairable in Settings, a word added to the file
while Settings is open must survive the next change there, and VOCO's own words must explain a shortcut it can't use.
With {"package": "released"} the published release is installed over this branch first, and asked the same."""
import json, time
import vmlib as L
import scenarios.settings_common as S
import scenarios.settings_edit as E

C = S.C
GOOD, BROKEN = json.dumps(S.PLAIN), '{"onboardingCompleted": true, "hotk'


def install_released():
    name = "/root/voco-released." + ("rpm" if L.FAMILY == "fedora" else "deb")
    before = L.sh("sha256sum /usr/bin/voco")[1][:16]; S.stop_voco()
    L.sh(f"wget -q -O {name} {L.released_url()} && ls -l {name}", timeout=900, quiet=False)
    rc, out = L.pm_install(name, reinstall=True); after = L.sh("sha256sum /usr/bin/voco")[1][:16]
    ok = L.check(f"the published {L.VERSION} is installed over this branch", rc == 0 and after != before, f"{before} -> {after}\n{out[-400:]}")
    S.restore(); return ok


def broken():
    """VOCO started on a file cut off in the middle, its recovery panel on the screen."""
    S.stop_voco(); L.me(f"rm -rf {C} ~/.config/voice; mkdir -p {C}; chmod 700 {C}"); S.write_config(BROKEN); S.start_voco(wait=False); time.sleep(5)
    S.present(); return bool(S.shows("settings need attention", 20))
def press_and_wait(presses, gap):
    for _ in range(presses): L.toggle(); time.sleep(1.2)
    time.sleep(gap); return L.recording()


def paused(tag, times):
    """presses: how often the shortcut is pressed while paused; gap: how long the person then takes to choose."""
    plan = [(1, 2), (1, 20), (3, 5), (1, 2), (2, 45), (1, 8)][:times]
    opened, words, told = [], None, 0
    for n, (presses, gap) in enumerate(plan):
        if not broken(): L.note(f"{tag}: the recovery panel did not open", S.said()[:200]); continue
        L.open_terminal()
        before = L.terminal_text(); S.notices_start(); early = press_and_wait(presses, gap); note = S.notices(); told += "paused" in note.lower() or "could not load" in note.lower()
        S.write_config(GOOD); ok = S.press("Retry loading settings", "push button", 0, 6); alone = S.silence(8)
        if alone is not None and words is None:      # the microphone is open though nobody asked: what is said now?
            L.say(L.SHORT); time.sleep(1.5); L.toggle(); words = L.settle(L.terminal_text, before)[len(before):]; L.q.shot("known-retry-typed")
        S.rest(); L.close_terminal(); opened.append(alone); L.log(tag, "Retry", n, {"presses": presses, "gap": gap, "pressed": ok, "microphone while paused": early, "opened by itself after": alone}, S.trace(8))
    bad = [o for o in opened if o is not None]
    L.check(f"{tag}: a shortcut pressed while the settings can't be read never opens the microphone after Retry", bool(opened) and not bad, f"it opened by itself in {len(bad)} of {len(opened)}, after {opened} s; what was then said was typed: {words!r}")
    L.check(f"{tag}: a shortcut pressed while the settings can't be read is answered", told == len(plan) or None, f"a notification about it in {told} of {len(plan)}")
    # Without a press before it, Retry is quiet and setup stays: what the press alone changes.
    if broken():
        S.write_config(GOOD); S.press("Retry loading settings", "push button", 0, 6); alone = S.silence(8); S.rest()
        L.check(f"{tag}: Retry with no press before it starts nothing", alone is None, str(alone))
    gone = []
    for n in range(times + 1):
        if not broken(): continue
        if n < times: press_and_wait(1, plan[n % len(plan)][1])
        S.notices_start(); S.press("Reset to defaults", "push button", 0, 6); S.shows("Confirm reset", 6); S.press("Confirm reset", "push button", 0, 6)
        S.gone("settings need attention", 15); time.sleep(5); up = bool(S.shows("Which English do you write", 3)); L.q.shot(f"known-reset-{n}")
        L.log(tag, "Reset", n, {"press before": n < times, "setup on the screen": up}, S.notices()[-200:])
        if n < times: gone.append(not up)
        else: L.check(f"{tag}: Reset with no press before it shows setup", up, S.said()[:200])
    L.check(f"{tag}: a shortcut pressed while the settings can't be read never closes the setup that Reset opens", bool(gone) and not any(gone), f"setup was gone in {sum(gone)} of {len(gone)}")


def link(tag):
    """The settings kept elsewhere, on a drive that isn't there yet when VOCO starts at login."""
    S.stop_voco(); S.bash(f"rm -rf {C} ~/drive ~/away; mkdir -p {C} ~/drive; chmod 700 {C}; printf '%s' '{json.dumps({**S.PLAIN, 'myWords': ['Kubernetes']})}' > ~/drive/config.json; ln -s ~/drive/config.json {C}/config.json; mv ~/drive ~/away")
    S.start_voco(wait=False); time.sleep(8); S.present(); time.sleep(5); kind = L.me(f"stat -c %F {C}/config.json; ls {C}")[1].replace("\n", " "); said = S.said()[:200]; L.q.shot("known-link")
    L.check(f"{tag}: a settings link whose target is away stays a link, and Settings asks what to do", kind.startswith("symbolic link") and "need attention" in said, f"config.json is now a {kind} | {said}")
    S.stop_voco(); L.me(f"rm -rf {C} ~/drive ~/away")


def by_hand(tag):
    S.restore({"myWords": [f"Filler{n:03d}" for n in range(105)]})
    if S.open_settings("My words"):
        left = []
        for n in range(5): S.press(f"Remove Filler{n:03d}", "push button", 0, 5); time.sleep(1.2); left.append(len(E.words()))
        L.check(f"{tag}: a list of 105 entries written by hand can be shortened in Settings", left[-1] == 100, f"after each of five Removes the file holds {left}; VOCO says {S.alerts()}")
        S.hide()
    S.restore({"myWords": ["LongPepper"]}); lost = []
    if S.open_settings("My words"):
        for n in range(4):
            E.edit({"myWords+": f"Byhand{n}"}); time.sleep(2); S.fill("Word or name*", f"Inwindow{n}"); S.press("Add", "push button", 0, 3); time.sleep(1.3); now = E.words()
            lost.append(f"Byhand{n}" not in now); L.log(tag, "hand edit", n, now)
        L.check(f"{tag}: a word added to the file while Settings is open survives the next word added there", not any(lost), f"lost {sum(lost)} of {len(lost)}; the file holds {E.words()}; VOCO says {S.alerts()}")
        L.q.shot("known-lost-word"); S.hide()
    S.stop_voco(); L.me(f"rm -rf {C}; mkdir -p {C}; chmod 700 {C}"); S.write_config({**S.PLAIN, "hotkey": "Banana"}); S.notices_start(); S.start_voco(); time.sleep(4); note = S.notices()
    L.check(f"{tag}: a shortcut VOCO can't use is explained without another project's address", "Banana" in note and "tauri-apps" not in note, note[-420:])


def run(P):
    tag = f"released {L.VERSION}" if P.get("package") == "released" else "this branch"
    if P.get("package") == "released" and not install_released(): return
    paused(tag, P.get("times", 6)); link(tag); by_hand(tag); S.restore()
