"""A second person on the same computer, with their own VOCO, and switching between the two through the display
manager. The first person's dictation must stop when their session leaves the screen, their microphone close and
no key of theirs reach the second person's session; /dev/uinput belongs to whoever is in front; each VOCO types
only its own person's words into its own person's apps; and each works again when its person is back."""
import json, time
import vmlib as L
from scenarios import session_lib as S

TWO = "second"


def recording(user): return "Source Output" in S.as_user(user, "pactl list source-outputs 2>/dev/null")[1]
def term_text(user):
    if user == "tester": return L.terminal_text()
    return "".join(json.loads(l)["b"] for l in L.sh(f"cat /tmp/lab-term-{user}.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{"))
def uinput(): return L.sh("getfacl -p /dev/uinput 2>/dev/null | grep -E '^user:[a-z]' | tr '\\n' ' '")[1]
def in_front(): return next((s.get("Name") for s in S.sessions().values() if s.get("Active") == "yes" and s.get("Seat") == "seat0"), "")


def make_person():
    """The second account, with VOCO set up as the first one's is: the same settings, the entry that starts it at login."""
    L.sh(f"""id {TWO} >/dev/null 2>&1 || useradd -m -c 'Blake Second' -s /bin/bash {TWO}; echo {TWO}:tester | chpasswd
H=/home/{TWO}; mkdir -p $H/.ssh $H/.config/voco $H/.config/autostart $H/.config/environment.d $H/.config/plasma-workspace/env
cp /home/tester/.ssh/authorized_keys $H/.ssh/; chmod 700 $H/.ssh $H/.config/voco; cp -a /home/tester/guest $H/
sed -i 's#/tmp/lab-term.jsonl#/tmp/lab-term-{TWO}.jsonl#' $H/guest/term.py
printf '%s' '{json.dumps(L.SEED)}' > $H/.config/voco/config.json; chmod 600 $H/.config/voco/config.json
cp /home/tester/.config/autostart/voco-login.desktop $H/.config/autostart/ 2>/dev/null
cp /home/tester/.config/environment.d/voco-lab.conf $H/.config/environment.d/; cp /home/tester/.config/plasma-workspace/env/voco-lab.sh $H/.config/plasma-workspace/env/ 2>/dev/null
printf 'export VOCO_PERFORMANCE_LOG=1 VOCO_HOTKEY_TRACE=1\\n' >> $H/.profile; cp $H/.profile $H/.xsessionrc; echo yes > $H/.config/gnome-initial-setup-done
chown -R {TWO}: $H; usermod -aG autologin,nopasswdlogin {TWO} 2>/dev/null; true""", quiet=False)
    L.sh(f"""cd /home/{TWO}; g() {{ sudo -u {TWO} dbus-run-session gsettings set "$@" 2>&1 | grep -v '^$'; }}
g org.gnome.desktop.session idle-delay 0; g org.gnome.shell welcome-dialog-last-shown-version 99.0; g org.gnome.desktop.interface toolkit-accessibility true
g org.gnome.shell enabled-extensions "['voco-panel@sergiopesch.com']"; g org.gnome.desktop.screensaver lock-enabled false; true""", quiet=False)


def to_greeter():
    """What "Switch user" in the desktop's menu asks of the display manager."""
    if L.DE == "gnome":
        return L.me("gdbus call --system --dest org.gnome.DisplayManager --object-path /org/gnome/DisplayManager/LocalDisplayFactory --method org.gnome.DisplayManager.LocalDisplayFactory.CreateTransientDisplay 2>&1")[1]
    seat = "dbus-send --system --print-reply --dest=org.freedesktop.DisplayManager /org/freedesktop/DisplayManager/Seat0 org.freedesktop.DisplayManager.Seat."
    out = L.me(f"{seat}SwitchToUser string:{TWO} string: 2>&1 | tail -2")[1]
    if "rror" in out: out += L.me(f"{seat}SwitchToGreeter 2>&1 | tail -2")[1]
    return out


def first_login():
    """Signs the second person in at the greeter. Returns their login's id, or ''."""
    said = to_greeter(); time.sleep(8); L.q.shot("users-greeter"); L.log("switch user:", said[:300], "| greeter shows:", L.screen_words()[:300], "| logind:", S.brief())
    ready = lambda: S.desk(TWO) and L.sh(f"pgrep -u {TWO} -x {L.UP}")[0] == 0
    for attempt in range(3):
        if ready(): break
        if L.DE in ("gnome", "kde"):
            if not L.click_words("Blake", 10):
                # No name to click: GDM offers "Not listed?", where the account's name is typed.
                if L.click_words("listed?", 6): time.sleep(2); L.q.type(TWO); L.q.chord("ret")
            time.sleep(3)
        L.q.type("tester"); L.q.chord("ret")
        if S.until(ready, 50, 2): break
        L.q.shot(f"users-greeter-{attempt}"); L.log("greeter shows:", L.screen_words()[:300])
    sid = S.desk(TWO)
    if sid: time.sleep(15); L.DE == "gnome" and L.q.chord("esc"); time.sleep(1)
    return sid or ""


def show(sid):
    """Brings a login to the screen, as choosing that person at the greeter does once both are signed in."""
    L.sh(f"loginctl activate {sid}"); ok = bool(S.until(lambda: S.prop(sid, "Active") == "yes", 8, .3)); time.sleep(2.5); return ok


def switches(n, one, two):
    """The second person takes the screen at n moments across the first one's flow of words, with VOCO typing through its
    own uinput keyboard, whose keys go to whoever is in front."""
    own = L.DE == "gnome"; bad = []
    if own: L.me("gnome-extensions disable voco-panel@sergiopesch.com"); time.sleep(4)
    toggle = L.cli_toggle if own else L.toggle
    if not L.open_terminal(): return
    for i in range(n):
        S.at_rest(); before = L.terminal_text(); two_before = term_text(TWO); toggle(); live = bool(S.until(L.recording, 5, .15)); speech = S.Speech(S.TALK[:2]); time.sleep(2.6 + (i * .37) % 3.1)
        t0 = S.wall(); L.sh(f"loginctl activate {two}"); front = bool(S.until(lambda: S.prop(two, "Active") == "yes", 8, .1)); time.sleep(2); open_ = L.recording(); speech.stop()
        w = S.watched(t0 - .5); tr = S.trace(t0 - 1.2, "paste:|session_locked_stop"); said = [r["t"] for r in w if r["what"] == "Active" and r.get("value") is False]; m = S.measure(t0, min(said) if said else None, w, tr)
        crossed = term_text(TWO)[len(two_before):]; show(one); L.q.click(640, 420); time.sleep(.5)
        L.log(f"person switch {i}: live={live} front={front} open={open_} closed={m['mic']} s, reported {m['said']} s after; keys late {m['keys_late']}; Insert presses in between {m['kernel_keys_in_window']}; pastes in between {m['pastes_in_window']}; crossed {crossed!r}; typed {len(L.terminal_text()[len(before):].split())} words")
        if not live or not front or open_ or m["keys_late"] or crossed: bad.append((i, dict(live=live, front=front, open=open_, late=m["keys_late"], crossed=crossed)))
    if own: L.me("gnome-extensions enable voco-panel@sergiopesch.com"); time.sleep(5)
    L.check(f"{n} switches to the second person across the flow of words: the microphone closes and nothing reaches their session", not bad, f"{n - len(bad)} of {n}; trouble: {bad}"); L.close_terminal()


def run(P):
    S.prepare()
    one = S.desk(); make_person()
    L.note("before the second person", f"in front: {in_front()}; /dev/uinput: {uinput()}; logind: {S.brief()}")
    two = first_login()
    if not two:
        L.check("the second person signs in at the greeter", False, f"logind: {S.brief()}"); L.q.shot("users-no-login")
        if S.active_vt() != S.prop(one, "VTNr"): L.sh(f"loginctl activate {one}"); time.sleep(3)
        return
    S.watch_start(TWO); pids = L.wait("the second VOCO", lambda: S.voco_pids(TWO), 90, 2); L.wait("its worker", lambda: L.sh(f"pgrep -u {TWO} -f stream_worker.py")[0] == 0, 90, 2); time.sleep(8)
    L.check("the second person's VOCO starts at their login, once, beside the first person's", bool(pids) and len(pids) == 1 and len(S.voco_pids()) == 1, f"second: {pids}; first: {S.voco_pids()}; logind: {S.brief()}")
    S.facts("the second person", TWO)
    acl = uinput(); L.check("/dev/uinput belongs to the person in front", in_front() == TWO and f"user:{TWO}" in acl and "user:tester" not in acl, f"in front: {in_front()}; {acl}")
    # The first person, now in the background: their command opens nothing.
    L.cli_toggle(); time.sleep(1.5); bg = L.recording(); S.at_rest() if bg else None
    L.check("the first person's voco --toggle opens no microphone while the second is in front", not bg, f"recording={bg}; trace {S.show(S.trace(S.wall() - 5, 'eval_toggle|session_locked|dictation_trigger'), S.wall())}")
    # The second person dictates.
    t, run_ = L.terminal_command(f"python3 /home/{TWO}/guest/term.py")
    S.as_user(TWO, f"rm -f /tmp/lab-term-{TWO}.jsonl; systemd-run --user --collect -q --unit=lab-term -- {run_}"); time.sleep(6); L.q.click(640, 420); time.sleep(.6); L.q.shot("users-second-terminal")
    one_before = L.terminal_text() if L.me("test -e /tmp/lab-term.jsonl")[0] == 0 else ""
    before = term_text(TWO); L.toggle(); live2 = bool(S.until(lambda: recording(TWO), 4, .3)); press = L.toggle; how = "the shortcut"
    if not live2:   # their panel may not be loaded at a first login: the command is what the desktop's own binding would run
        press = lambda: S.as_user(TWO, "voco --toggle"); press(); live2 = bool(S.until(lambda: recording(TWO), 4, .3)); how = "voco --toggle"
    live1 = L.recording(); L.say(L.LONGER); time.sleep(.7); press(); time.sleep(4); got = term_text(TWO)[len(before):]
    L.check("the second person's dictation arrives in their own app, and the first person's VOCO hears nothing of it", live2 and not live1 and L.good(L.reference(L.LONGER), got), f"started by {how}; second listening={live2}, first listening={live1}; arrived={got!r}")
    if recording(TWO): press(); time.sleep(2)
    if not live2: L.q.shot("users-second-dictation"); L.log(S.as_user(TWO, "journalctl --user -b --no-pager -o cat _COMM=voco | tail -12 | cut -c1-300")[1])
    # Back to the first person, who dictates; in the middle of it the second person takes the screen.
    back = show(one); acl = uinput(); L.check("back at the first person, /dev/uinput is theirs again", back and f"user:tester" in acl and f"user:{TWO}" not in acl, f"in front: {in_front()}; {acl}")
    for route in P.get("routes", ["as set up", "own keyboard"]):
        if route == "own keyboard" and L.DE == "gnome":
            # Without the panel VOCO types with its own uinput keyboard, whose keys go to whoever is in front.
            L.me("gnome-extensions disable voco-panel@sergiopesch.com"); time.sleep(4); toggle = L.cli_toggle
        elif route == "own keyboard": continue
        else: toggle = L.toggle
        if not L.open_terminal(): break
        S.at_rest(); before = L.terminal_text(); two_before = term_text(TWO)
        toggle(); live = bool(S.until(L.recording, 5, .2)); speech = S.Speech(S.TALK); time.sleep(P.get("lead", 5)); typed = L.terminal_text()[len(before):]
        t0 = S.wall(); ok = show(two); closed = bool(S.until(lambda: not L.recording(), 8, .2)); time.sleep(6); speech.stop(); time.sleep(1)
        w = S.watched(t0 - .5); tr = S.trace(t0 - 1); said = [r["t"] for r in w if r["what"] == "Active" and r.get("value") is False]; m = S.measure(t0, min(said) if said else None, w, tr)
        crossed = term_text(TWO)[len(two_before):]; L.q.shot(f"users-switched-{route.replace(' ', '-')}")
        L.log(f"switch mid-dictation ({route}): watcher {S.show(w, t0)}"); L.log(f"switch mid-dictation ({route}): trace {S.show(tr, t0, 60)}")
        L.check(f"typing {route}: the first person's dictation stops and its microphone closes when the second takes the screen", live and ok and closed and not L.recording(),
                f"listening={live} typed before the switch={len(typed.split())} words; switched={ok}; closed {m['mic']} s after; VOCO's stop {m['stop']}")
        L.check(f"typing {route}: no key of the first person's VOCO reaches the second person's session", not m["keys_late"] and not crossed,
                f"keys later than logind's report (s after it): {m['keys_late']}; between the switch and the report: pastes {m['pastes_in_window']}, Insert presses the kernel saw {m['kernel_keys_in_window']}; refused {m['refused']}; the second person's terminal got {crossed!r}")
        back = show(one); time.sleep(1); at_back = L.terminal_text(); L.q.click(640, 420); time.sleep(.5)
        S.at_rest(); b = L.terminal_text(); toggle(); live = bool(S.until(L.recording, 5, .2)); L.say(L.SHORT); time.sleep(.7); toggle(); got = L.settle(L.terminal_text, b)[len(b):]
        L.check(f"typing {route}: back in front, the first person's dictation works again", back and live and L.good(L.reference(L.SHORT), got), f"back={back} live={live} got={got!r}; arrived while away={at_back[len(before) + len(typed):]!r}")
        if route == "own keyboard": L.me("gnome-extensions enable voco-panel@sergiopesch.com"); time.sleep(5)
        L.close_terminal()
    if P.get("sweep"): switches(P["sweep"], one, two)
    # The second person leaves; the first must be as before.
    S.as_user(TWO, "pkill -f guest/term.py; true"); show(two); time.sleep(1); S.logout(TWO); S.until(lambda: not S.desk(TWO), 40, 1); time.sleep(4)
    if S.prop(one, "Active") != "yes": show(one)
    time.sleep(3); L.q.shot("users-end"); left = L.sh(f"pgrep -a -u {TWO} | cut -c1-80 | head -5")[1]
    L.note("after the second person logged out", f"in front: {in_front()}; /dev/uinput: {uinput()}; of theirs still running: {left!r}; logind: {S.brief()}")
    S.at_rest()
