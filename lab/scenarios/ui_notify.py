"""What VOCO tells the person when something fails, and how often: the shortcut with no microphone in the computer
(once, five times, held down), VOCO's window process killed at rest, while dictating, and a fourth time within five
minutes, VOCO itself killed in mid-dictation and what Review then holds (copy, discard), and on GNOME the companion
switched off in mid-dictation. Every notification any program sends is written down with its time, so each check
counts them and reads their words.
params: parts (names of the parts to run; default all)."""
import time
import vmlib as L
from scenarios import ui_common as C


def hold(seconds):
    keys = ["meta_l", "x"] if L.OWN_KEY else ["f8"]
    for k in keys: L.q.key(k, True); time.sleep(.03)
    time.sleep(seconds)
    for k in reversed(keys): L.q.key(k, False); time.sleep(.03)
def dictates(label, clips=None):
    C.term_has_keyboard() or C.click(640, 420); time.sleep(.4)
    got, ref, live = L.dictate(C.term_text, clips or L.SHORT)
    return L.check(label, live and L.good(ref, got), f"live={live} wer={L.wer(ref, got):.2f} got={got!r}")
def quiet_mic():
    if L.recording(): L.toggle(); time.sleep(3)
    if L.recording(): L.cli_toggle(); time.sleep(3)


def no_microphone():
    card = L.me("pactl list cards short | awk '{print $2}' | head -1")[1].strip()
    prof = L.me("pactl list cards | grep -m1 'Active Profile' | sed 's/.*Active Profile: //'")[1].strip()
    if not card or not prof: return L.note("no microphone", f"this computer's sound card can't be switched off here: card {card!r} profile {prof!r}")
    L.me(f"pactl set-card-profile {card} off; sleep 2; echo sources:; pactl list short sources; pactl info | grep 'Default Source'", quiet=False); time.sleep(3)
    try:
        t = C.guest_time(); L.toggle(); time.sleep(5); rec = L.recording(); said = C.said(t); says = C.panel_says()
        L.check("no microphone: the shortcut opens none, and one notification says why", not rec and len(said) == 1 and "icrophone" in said[0][0] + said[0][1], f"recording {rec}; notifications {said}; the panel says {says!r}")
        quiet_mic()
        C.show("launcher"); C.park(); time.sleep(.5); C.shot("notify-no-microphone-popover"); words = C.texts(); L.log("the popover with no microphone:", words)
        L.check("no microphone: the popover says what is wrong", any("icrophone" in w and w != "Microphone" for w in words), words[:14]); C.ensure_hidden()
        t = C.guest_time()
        for _ in range(5): L.toggle(); time.sleep(2.5)
        said5 = C.said(t); L.check("no microphone: five presses bring five notifications at most, all the same", len(said5) <= 5 and len(set(said5)) <= 1, f"{len(said5)}: {sorted(set(said5))}; replaces {[n.get('replaces') for n in C.notes(t)]}")
        quiet_mic(); t = C.guest_time(); hold(3); time.sleep(4); held = C.said(t)
        L.check("no microphone: the shortcut held down for three seconds brings one notification, not a stream", len(held) <= 2, f"{len(held)}: {sorted(set(held))}")
        quiet_mic()
    finally:
        L.me(f"pactl set-card-profile {card} '{prof}'; sleep 2; echo sources:; pactl list short sources; pactl info | grep 'Default Source'", quiet=False); time.sleep(5)
    t = C.guest_time(); ok = dictates("the microphone back: the next press dictates")
    if not ok: L.log("said since:", C.said(t), "panel:", C.panel_says()); time.sleep(10); dictates("the microphone back: a press ten seconds later dictates")


def kill_web():
    pids = C.web_processes() or L.me("pgrep -f WebKitWebProcess")[1].split()
    for p in pids: L.me(f"kill -9 {p}")
    return pids


def web_crash():
    n = C.count(C.state(), "web_process_reloaded"); t = C.guest_time(); pids = kill_web(); time.sleep(7)
    r = C.count(C.state(), "web_process_reloaded") - n; said = C.said(t)
    L.check("VOCO's window process killed at rest: it loads again without a word", r == 1 and not said, f"killed {pids}; reloads {r}; notifications {said}; the panel says {C.panel_says()!r}")
    dictates("and the next dictation works")

    before = C.term_text(); t = C.guest_time(); L.toggle(); time.sleep(1); live = L.recording(); L.say(L.SHORT); kill_web(); time.sleep(7)
    said = C.said(t); mic = L.recording(); typed = C.term_text()[len(before):]
    L.check("killed while dictating: one notification says the dictation was interrupted", live and [a for a, _ in said] == ["Dictation interrupted"], f"recording before {live}; notifications {said}; typed before the kill {typed!r}")
    L.check("killed while dictating: the microphone closes", not mic, f"the panel says {C.panel_says()!r}"); quiet_mic()
    dictates("and the next dictation works again")

    t = C.guest_time(); kill_web(); time.sleep(7); third = C.said(t); kill_web(); time.sleep(7); said = C.said(t); says = C.panel_says()
    L.check("the fourth kill within five minutes: VOCO says it stopped working and how to get it back", [a for a, _ in said if a == "VOCO stopped working"] == ["VOCO stopped working"] and not third, f"after the third: {third}; after the fourth: {said}; the panel says {says!r}")
    t = C.guest_time(); L.toggle(); time.sleep(4); rec = L.recording(); L.note("the shortcut after VOCO said it stopped working", f"microphone open: {rec}; notifications {C.said(t)}; the panel says {C.panel_says()!r}"); quiet_mic()
    C.shot("notify-stopped-working")
    ok = C.panel_menu("Quit VOCO"); gone = L.wait("VOCO to quit", lambda: not L.voco_pid(), 10, .5)
    L.check("then Quit VOCO in its menu, as the notification says, ends it", bool(ok and gone), f"chosen {ok}; gone {bool(gone)}")
    if not gone: L.quit_voco(); L.me("pkill -9 -x voco; true")
    time.sleep(2); L.me("pkill -9 -f stream_worker.py; true"); L.start_voco(); L.ready(90); time.sleep(8)
    dictates("and VOCO opened again dictates")


def crash_review():
    before = C.term_text(); t = C.guest_time(); L.toggle(); time.sleep(1); live = L.recording(); L.say(L.LONGER); time.sleep(.5)
    typed = C.term_text()[len(before):]; L.me("pkill -9 -x voco"); time.sleep(5); mic = L.recording(); left = L.me("pgrep -af 'stream_worker|voco_ibus' | grep -v pgrep | cut -c1-100")[1]
    L.check("VOCO killed in mid-dictation: the microphone closes and its speech worker ends", live and not mic and "stream_worker" not in left, f"recording before {live}; open after {mic}; left {left!r}")
    L.me("pkill -9 -f stream_worker.py; true"); L.start_voco(); L.ready(90); time.sleep(9)
    said = C.said(t); L.check("VOCO run again after being killed in mid-dictation says once that the words are in Review", [a for a, _ in said if "Review" in a] == ["Dictation saved in Review"], f"notifications {said}; the panel says {C.panel_says()!r}")
    # The way the notification names, from VOCO's own window; then the panel's menu.
    C.ensure_hidden(); C.show("launcher"); C.park(); time.sleep(.6); offers = C.has("Review"); C.shot("notify-popover-offers-review"); own = offers and C.press("Review"); time.sleep(1.5); surf = C.surface()
    L.check("while words wait, the popover offers Review and opens it", bool(own) and surf == "review", f"offered {offers}; then {surf}")
    f = C.focus(); L.note("Review opens with the focus on", f and (f["role"], f["name"]))
    ok = C.open_review(); nodes = C.tree(); words = C.texts(nodes); C.shot("notify-review-after-kill"); L.log("Review:\n" + C.describe(nodes))
    box = next((n for n in nodes if n["name"] == "Recovered transcript"), None); kept = (box or {}).get("text", ""); ref = L.reference(L.LONGER)
    L.check("Review opens and holds the words of the killed dictation", ok and bool(kept.strip()) and L.wer(ref, kept) <= .5, f"typed before the kill: {typed!r}; Review holds {kept!r}; it shows {words[:10]}")
    if not ok or not box: return C.ensure_hidden()
    C.press("Copy transcript"); time.sleep(1.2); clip = C.clipboard(); shown = C.texts()
    L.check("Copy transcript puts the words on the clipboard and says so", any("Copied" in w for w in shown) and (clip is None or L.wer(kept, clip) <= .1), f"clipboard {clip!r}; the window shows {shown[:10]}")
    C.press("Discard"); time.sleep(1); asks = C.texts(); C.shot("notify-review-discard"); C.press("Keep"); time.sleep(1); still = C.has("Recovered transcript")
    C.press("Discard"); time.sleep(1); C.press("Discard transcript"); time.sleep(1.5); after = C.texts()
    L.check("Discard asks first, Keep keeps the words, Discard transcript empties Review", any("Discard this transcript" in w for w in asks) and still and any("No interrupted dictation" in w for w in after), f"asked {asks[:8]}; after Keep still there {still}; at the end {after[:8]}")
    C.ensure_hidden(); C.show("launcher"); time.sleep(.6); L.check("with nothing left to review the popover offers no Review", C.surface() == "popover" and not C.has("Review"), C.texts()[:8]); C.ensure_hidden()
    dictates("after the recovery, VOCO dictates")


def companion_off():
    """GNOME: the companion goes away in mid-dictation (an update of GNOME can switch extensions off). Are the words kept, and is the person told?"""
    ext = L.me("gnome-extensions list --enabled | grep -i voco")[1].strip()
    if not ext: return L.note("the companion switched off in mid-dictation", "no companion is on in this session")
    before = C.term_text(); t = C.guest_time(); L.toggle(); time.sleep(1); live = L.recording(); L.say(L.SHORT); time.sleep(1)
    L.me(f"gnome-extensions disable {ext}"); time.sleep(2); L.say(L.LONGER); time.sleep(.6); L.toggle(); time.sleep(6); by_key = not L.recording()
    if not by_key: L.cli_toggle(); time.sleep(8)
    typed = C.term_text()[len(before):]; said = C.said(t); clip = C.clipboard() or ""; mic = L.recording(); C.shot("notify-companion-off")
    both = L.reference(L.SHORT) + " " + L.reference(L.LONGER); have = typed + " " + clip
    L.note("the companion switched off in mid-dictation", f"recording {live}; the shortcut still stopped it: {by_key}; typed {typed!r}; clipboard {clip!r}; notifications {said}; the panel says {C.panel_says()!r}")
    L.check("companion off in mid-dictation: the microphone is closed once the dictation is stopped", not mic)
    L.check("companion off in mid-dictation: the words are in the app or on the clipboard, and a notification says where", L.wer(both, have) <= .34 and (L.wer(both, typed) <= .34 or bool(said)), f"wer of typed and clipboard together {L.wer(both, have):.2f}, of typed alone {L.wer(both, typed):.2f}; notifications {said}")
    quiet_mic(); t = C.guest_time(); time.sleep(12); m = C.menu()
    L.note("VOCO with the companion off", f"notifications in the next 12 s: {C.said(t)}; a tray icon instead: {bool(m.get('voco'))}; tray host {m.get('host')}")
    L.me(f"gnome-extensions enable {ext}"); time.sleep(8)
    dictates("with the companion on again, VOCO dictates without being started again")


PARTS = {"no microphone": no_microphone, "window process killed": web_crash, "killed in mid-dictation": crash_review, "companion off": companion_off}
def run(P):
    C.trace(); ok = C.watch_notifications(); L.check("the lab hears notifications", ok); C.ensure_hidden()
    t = C.guest_time(); L.me("notify-send -a lab-probe 'lab probe' 'heard?' 2>/dev/null; true"); time.sleep(1.5); L.log("probe heard:", [n for n in C.notes(t, None)][:2])
    C.open_term(); C.park()
    for name in P.get("parts", [n for n in PARTS if n != "companion off" or L.DE == "gnome"]):
        C.part(name, PARTS[name])
        if not L.voco_pid(): L.start_voco(); L.ready(90); time.sleep(8)
        quiet_mic(); C.ensure_hidden()
    C.close_term()
