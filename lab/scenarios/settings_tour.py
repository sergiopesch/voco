"""Every page of the Settings window, read and pressed through AT-SPI as a screen reader's user would: the spelling
choice, the start-at-login switch against the autostart entry, the microphone list with a second microphone that comes
and goes, the shortcut editor with refused keys, Check for updates, and the address Report a problem opens.
What each control saves must be in config.json, and nothing else may change."""
import json, re, time, urllib.parse
import vmlib as L
import scenarios.audio_common as A
import scenarios.settings_common as S

AUTOSTART = "~/.config/autostart/voco-login.desktop"


def saved(key, want, seconds=6):
    return bool(L.wait(f"{key}={want}", lambda: (S.read_config() or {}).get(key) == want, seconds, .5))


def spelling():
    for label, want in (("American English", "american"), ("Leave spelling as recognised", "as-recognised"), ("British English", "british")):
        ok = S.press(label, "radio button")
        L.check(f"Spelling: choosing {label} saves {want}", ok and saved("englishSpelling", want), json.dumps(S.read_config())[:300])


def login_switch():
    name = "Start VOCO when you sign in"
    sw = [r for r in S.rows() if r["name"].startswith(name) and r["role"] not in ("label", "static", "paragraph", "section")]
    if not sw: return L.note("Start at login: no switch on this desktop", S.said()[:300])
    L.log("the switch:", sw)
    had = L.me(f"stat -c '%a %U %s' {AUTOSTART} 2>&1; cat {AUTOSTART} 2>&1")[1]
    L.check("Start at login: the entry exists while the switch is on", "TryExec" in had and (S.read_config() or {}).get("startAtLogin", True), had[:500])
    ok = S.press(name, sw[0]["role"]); off = saved("startAtLogin", False); time.sleep(.5)
    gone = L.me(f"test -e {AUTOSTART}")[0] != 0
    L.check("Start at login: switching it off saves that and removes the entry", ok and off and gone, f"pressed={ok} saved={off} entry gone={gone} " + L.me("ls -la ~/.config/autostart/")[1][-300:])
    ok = S.press(name, sw[0]["role"]); on = saved("startAtLogin", True); time.sleep(.5)
    back = L.me(f"stat -c '%a %U' {AUTOSTART} 2>&1; ls -ld --time-style=+ ~/.config/autostart")[1]
    L.check("Start at login: switching it on writes the entry again", ok and on and back.startswith("6"), back)


def login_refused():
    """The entry can't be changed: a folder VOCO may not write to, then an entry that is a link into somebody's dotfiles.
    Settings must say so, keep the switch and the setting as they were, and go on saving other settings."""
    name, folder = "Start VOCO when you sign in", "~/.config/autostart"
    for label, prep, undo in (("a folder that may not be written to", f"chmod 555 {folder}", f"chmod 755 {folder}"),
                              ("an entry that is a link", f"mv {AUTOSTART} ~/lab-entry.desktop; ln -s ~/lab-entry.desktop {AUTOSTART}", f"rm -f {AUTOSTART}; mv ~/lab-entry.desktop {AUTOSTART}")):
        L.me(prep); sw = next((r for r in S.rows() if r["name"].startswith(name) and r["role"] not in ("label", "static", "paragraph", "section")), None)
        if not sw: L.me(undo); return
        ok = S.press(name, sw["role"]); time.sleep(2); got = S.rows(); c = S.read_config() or {}
        now = next((r for r in got if r["name"].startswith(name) and r["role"] == sw["role"]), None); on = now is not None and ("checked" in now["st"] or "pressed" in now["st"])
        L.check(f"Start at login: {label}: Settings says it couldn't, and the switch and the setting stay on", ok and c.get("startAtLogin") is True and on and "sign in" in " ".join(S.alerts(got)), f"startAtLogin={c.get('startAtLogin')} switch on={on} says {S.alerts(got)}")
        L.q.shot("tour-login-refused"); S.press("American English", "radio button")
        L.check(f"Start at login: {label}: another setting still saves", saved("englishSpelling", "american"), str(S.alerts()))
        S.press("British English", "radio button"); saved("englishSpelling", "british"); L.me(undo)


def combo(label, got=None):
    return next((r for r in (got if got is not None else S.rows()) if r["role"] == "combo box" and r["name"].startswith(label)), None)
def value(label):
    """What a list shows as chosen: WebKit names a list by its label and its value."""
    r = combo(label)
    return None if not r else (r["text"] or r["name"][len(label):]).strip()
def other(label):
    """Chooses another option of a list with the arrow keys, as a keyboard user does. Returns (was, now)."""
    was = value(label)
    for key in ("down", "up"):
        if not S.focus(label + "*", "combo box"): break
        time.sleep(.3); L.q.chord(key); time.sleep(1.2)
        if value(label) != was: break
    return was, value(label)


MICS = ("Input device", "Microphone")
def mic_options(leave_open=False):
    """Opens the microphone list as a click does and returns (the list's name, [(option, chosen)])."""
    box = next((r for r in S.rows() if r["role"] == "combo box" and r["name"] in MICS), None)
    if not box: return None, []
    if "expanded" not in box["st"]: S.press(box["name"], "combo box"); time.sleep(1)
    got = S.rows(); opts = [(r["name"] or r["text"], "selected" in r["st"] or "checked" in r["st"]) for r in got if r["role"] in ("list item", "option", "menu item")]
    if not opts: L.log("the open list:\n" + "\n".join(S.line(r) for r in got if r["d"] >= box["d"] - 1)[:1500])
    if not leave_open: S.press(box["name"], "combo box"); time.sleep(.6)
    return box, opts


def microphone():
    """The list of microphones, with a second one made inside the computer (QEMU's USB sound card can only play)."""
    box, before = mic_options()
    if not box: return L.check("Microphone: Settings lists the input devices", False, S.said()[:400])
    L.check("Microphone: Settings lists the input devices", len(before) >= 2, f"{box['name']!r} shows {box['text']!r}; options {before}")
    L.q.shot("tour-microphones")
    m = A.make_mic("second"); time.sleep(3)
    if not m: L.note("Microphone: a second microphone", "the sound server makes none"); return
    _, auto = mic_options()
    S.press("Refresh devices", "push button"); time.sleep(2.5)
    _, plugged = mic_options(True); L.q.shot("tour-second-mic-listed")
    new = [o for o, _ in plugged if o not in [b for b, _ in before]]; mine = [o for o in new if "output monitor" not in o.lower()]
    L.check("Microphone: a microphone that appears is listed after Refresh devices", bool(mine), f"before {before}; without a refresh {auto}; after it {plugged}")
    if mine:
        ok = S.press(mine[0], "-", 0, 5); time.sleep(1.5); got = S.dump("microphone, the second one chosen"); c = S.read_config() or {}; box2 = combo(box["name"], got)
        L.check("Microphone: another microphone can be chosen from the list", ok and box2 is not None and mine[0][:20] in box2["text"] + S.said(got), f"list shows {box2 and box2['text']!r}; selectedMic={c.get('selectedMic')!r}; {S.alerts(got)}")
        S.hide(); time.sleep(1)
        if L.open_terminal():
            words, opened, told = A.dictate_into(m, L.SHORT)
            L.check("Microphone: a dictation spoken into the chosen microphone arrives", opened is not None and L.good(L.reference(L.SHORT), words), f"opened after {opened} s; got {words!r}; told {told}")
            A.drop_mic(m); m = None; time.sleep(3)
            S.dictate(L.SHORT, "Microphone: the chosen microphone gone, a dictation is spoken into the built-in one")
            L.log("told:", S.notices()[-400:]); L.close_terminal()
        S.open_settings()
    if m: A.drop_mic(m); time.sleep(3)
    S.press("Refresh devices", "push button"); time.sleep(2.5)
    box3, after = mic_options(); got = S.rows()
    L.check("Microphone: a microphone that is gone leaves the list", not any(o in [a for a, _ in after] for o in new), f"{after} | list shows {box3 and box3['text']!r} | alerts {S.alerts(got)} | selectedMic={(S.read_config() or {}).get('selectedMic')!r}")
    L.q.shot("tour-second-mic-gone")


def shortcut():
    """The editor opens recording. A key alone is refused, a chord is saved at once, a typed shortcut that is no
    shortcut is refused, and afterwards Super+X is back."""
    if not S.section("Shortcut"): return L.check("Shortcut: its page opens", False)
    got = S.dump("Shortcut"); L.q.shot("tour-shortcut")
    if not S.press("Change shortcut", "push button", 0, 6): return L.note("Shortcut: no Change shortcut button on this desktop", S.said(got)[:500])
    time.sleep(1); got = S.dump("Shortcut: editor open")
    L.check("Shortcut: the editor opens already recording", "press your shortcut" in json.dumps(got).lower(), S.said(got)[-300:])
    L.q.chord("j"); time.sleep(1); got = S.rows()
    L.check("Shortcut: a key without a modifier is refused and nothing is saved", "hold ctrl, alt or super" in S.said(got).lower() and (S.read_config() or {}).get("hotkey", "Super+X") == "Super+X", S.said(got)[-260:])
    # On Wayland only the presets reach VOCO by themselves (docs/platform); on X11 VOCO grabs any chord it accepts.
    chord, name = ("alt+d", "Alt+D") if L.SESSION == "wayland" else ("ctrl+alt+j", "Ctrl+Alt+J")
    L.q.chord(chord); time.sleep(2); c = S.read_config() or {}; got = S.dump(f"Shortcut: after {name}")
    took = c.get("hotkey") not in (None, "Super+X")
    L.check(f"Shortcut: {name} pressed while recording is saved at once", took and c.get("hotkey") == name, f"hotkey={c.get('hotkey')!r} | {S.said(got)[-300:]}")
    L.q.shot("tour-shortcut-saved")
    if took:
        S.hide(); time.sleep(1)
        L.q.chord(chord); time.sleep(2); rec = L.recording()
        if rec: L.q.chord(chord); time.sleep(2.5)
        L.check(f"Shortcut: {name} then starts and stops dictation", rec and not L.recording(), f"microphone opened={rec}, still open={L.recording()}")
        L.toggle(); time.sleep(2); old = L.recording()
        if old: L.toggle(); time.sleep(2.5)
        L.check("Shortcut: the old Super+X no longer starts dictation", not old)
        if not S.open_settings("Shortcut"): return L.check("Shortcut: Settings opens again", False)
        S.press("Change shortcut", "push button", 0, 6); time.sleep(1)
    # Leave recording for the field and type what is no shortcut.
    L.q.chord("esc"); time.sleep(.8); got = S.dump("Shortcut: after Escape")
    f = next((r for r in got if r["role"] == "entry"), None)
    if f:
        for text in ("Banana", "X", "Super+", "Ctrl+Alt+Delete+Q+W"):
            shown = S.fill(f["name"].split(" ")[0] + "*", text); time.sleep(.3)
            ok = S.press("Apply shortcut", "push button", 0, 4); time.sleep(1.5); got = S.rows(); c = S.read_config() or {}
            L.check(f"Shortcut: typed {text!r} is refused with a reason and not saved", c.get("hotkey") != text and bool(S.alerts(got) or "invalid" in json.dumps(got)), f"field={shown!r} apply={ok} hotkey={c.get('hotkey')!r} says {S.alerts(got)} | {S.said(got)[-240:]}")
        if L.SESSION == "x11":   # chords GNOME itself holds: VOCO can't have them, and must keep the one it has
            for text in ("Alt+F2", "Super+L"):
                shown = S.fill(f["name"].split(" ")[0] + "*", text); time.sleep(.3); was = (S.read_config() or {}).get("hotkey")
                ok = S.press("Apply shortcut", "push button", 0, 4); time.sleep(1.8); got = S.rows(); now = (S.read_config() or {}).get("hotkey"); why = S.said(got)[-320:]
                L.check(f"Shortcut: {text}, which the desktop holds, is refused and the old one kept", now == was, f"field={shown!r} apply={ok} {was!r} -> {now!r} says {S.alerts(got)} | {why}")
                L.check(f"Shortcut: {text}: the refusal is in plain words", "HotKey already registered" not in why and "HotKey {" not in why if now == was else None, why)
                if now != was: S.press("Change shortcut", "push button", 0, 6); time.sleep(1); L.q.chord("esc"); time.sleep(.8)
        if L.SESSION == "wayland":   # a chord no route of this desktop takes: what does Settings say about it?
            shown = S.fill(f["name"].split(" ")[0] + "*", "Ctrl+Alt+J"); ok = S.press("Apply shortcut", "push button", 0, 4); time.sleep(2); got = S.dump("Shortcut: Ctrl+Alt+J typed and applied")
            L.note("Shortcut: a chord only a desktop keybinding could deliver, typed and applied", f"field={shown!r} apply={ok} hotkey={(S.read_config() or {}).get('hotkey')!r} | {S.said(got)[-500:]}")
            L.q.shot("tour-shortcut-custom")
            if not S.field(f["name"].split(" ")[0] + "*"): S.press("Change shortcut", "push button", 0, 6); time.sleep(1); L.q.chord("esc"); time.sleep(.8)
        shown = S.fill(f["name"].split(" ")[0] + "*", "Super+X"); ok = S.press("Apply shortcut", "push button", 0, 4); time.sleep(2)
        L.check("Shortcut: Super+X typed and applied is saved", saved("hotkey", "Super+X"), f"field={shown!r} apply={ok} | {S.said()[-300:]}")
    else:
        L.note("Shortcut: no field after Escape", S.said(got)[-300:])
    if (S.read_config() or {}).get("hotkey") != "Super+X":
        L.log("the shortcut is put back by hand"); S.restore(); S.open_settings()


URLS = "/tmp/lab-urls.log"
def report():
    """Report a problem opens the person's browser. A stand-in browser records the address; nothing is sent."""
    S.bash(f"""mkdir -p ~/.local/share/applications; cp ~/.config/mimeapps.list /tmp/lab-mimeapps.bak 2>/dev/null; rm -f {URLS}
printf '#!/bin/sh\\nprintf "%%s\\\\n" "$@" >> {URLS}\\n' > ~/lab-browser.sh; chmod +x ~/lab-browser.sh
printf '[Desktop Entry]\\nType=Application\\nName=Lab browser\\nExec=/home/tester/lab-browser.sh %%u\\nMimeType=x-scheme-handler/https;x-scheme-handler/http;text/html;\\n' > ~/.local/share/applications/lab-browser.desktop
update-desktop-database ~/.local/share/applications 2>/dev/null
xdg-mime default lab-browser.desktop x-scheme-handler/https x-scheme-handler/http text/html; xdg-settings set default-web-browser lab-browser.desktop 2>&1; xdg-mime query default x-scheme-handler/https""", quiet=False)
    if not S.section("Help"): return L.check("Help: its page opens", False)
    got = S.dump("Help"); L.q.shot("tour-help")
    ok = S.press("Report a problem", "push button", 0, 6); time.sleep(4)
    url = L.me(f"cat {URLS} 2>/dev/null")[1].strip()
    L.log("Report a problem opened:", url)
    u = urllib.parse.urlsplit(url.splitlines()[-1]) if url else None; q = urllib.parse.parse_qs(u.query) if u else {}
    env = (q.get("environment") or [""])[0]
    shape = re.fullmatch(r"VOCO [0-9.]+ \((snap|\.deb|RPM|built from source)\), ([A-Za-z0-9:_.-]{1,40}|an unknown desktop) on [A-Za-z0-9]{1,12}\. Add your distribution and the app you dictated into\.", env)
    host = L.me("hostname")[1].strip()
    private = [w for w in ("tester", "Alex", "Rivers", host, "/home", "Zxqvoco") if w and w.lower() in urllib.parse.unquote(url).lower()]
    L.check("Help: Report a problem opens VOCO's bug form with only the version, package kind, desktop and session", bool(ok and u and u.netloc == "github.com" and u.path == "/sergiopesch/voco/issues/new" and set(q) <= {"template", "install", "environment"} and shape and not private and len(url.splitlines()) == 1),
            f"query={q} private={private}")
    S.bash("rm -f ~/.local/share/applications/lab-browser.desktop ~/lab-browser.sh; if [ -e /tmp/lab-mimeapps.bak ]; then cp /tmp/lab-mimeapps.bak ~/.config/mimeapps.list; else rm -f ~/.config/mimeapps.list; fi; update-desktop-database ~/.local/share/applications 2>/dev/null; true")


def updates():
    if not S.section("Updates"): return L.check("Updates: its page opens", False)
    S.press("Update settings", "-", 0, 4); time.sleep(.8)
    got = S.dump("Updates", True); L.q.shot("tour-updates")
    before = L.me(f"stat -c '%Y %s' {S.C}/update-cache.json 2>&1; cat {S.C}/update-cache.json 2>&1 | head -c 700")[1]
    ok = S.press("Check for updates", "push button", 0, 6); t = time.monotonic()
    L.wait("the check to end", lambda: not any(r["role"] == "push button" and r["name"].startswith("Checking") for r in S.rows()), 40, 1)
    took = time.monotonic() - t; got = S.dump("Updates: after Check for updates")
    status = [r["text"] for r in got if r["role"] == "status bar"]
    L.check("Updates: Check for updates ends with an answer", ok and took < 38 and bool(status), f"{took:.0f} s: {status} | cache before: {before[:200]} | now: " + L.me(f"cat {S.C}/update-cache.json 2>&1 | head -c 500")[1])
    for name, key in (("Update channel", "updateChannel"), ("Update checks", "automaticUpdateChecks"), ("Installation method", "installChannel")):
        before = (S.read_config() or {}).get(key); was, now = other(name); time.sleep(1); after = (S.read_config() or {}).get(key)
        L.check(f"Updates: another choice for {name} is saved", was != now and before != after, f"the list: {was!r} -> {now!r}; {key}: {before!r} -> {after!r}")
    L.q.shot("tour-updates-changed")


def run(P):
    S.restore()
    L.check("Settings opens from the launcher", S.open_settings(shot="tour-general"), S.said()[:300])
    S.dump("General", True)
    spelling(); login_switch(); login_refused(); microphone()
    S.section("My words"); S.dump("My words"); L.q.shot("tour-words")
    shortcut(); report(); updates()
    S.hide(); time.sleep(1)
    L.check("Hide to tray leaves no window", not any("showing" in r["st"] and r["role"] not in ("frame", "document web") for r in S.rows()), str(S.rows())[:300])
    # The entry removed by hand comes back at the next start, as the switch says.
    L.me(f"rm -f {AUTOSTART}"); S.restore(); time.sleep(2)
    L.check("Start at login: an entry removed by hand is written again at the next start", L.me(f"test -s {AUTOSTART}")[0] == 0, L.me("ls -la ~/.config/autostart/ 2>&1")[1][-300:])
