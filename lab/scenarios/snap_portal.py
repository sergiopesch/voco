"""GNOME's Remote Desktop permission after setup (docs/install.md, Snap Store): the orange icon and its Stop, which
must end the dictation and copy the rest of the words; and the permission taken away behind VOCO's back, where
GNOME asks again when a dictation starts: cancelled, left unanswered, and allowed. Nothing may be typed without the
permission, no words may be lost silently, and the microphone must never stay open after a Stop."""
import time
import vmlib as L
from scenarios import snap_lib as S

STORE = "gdbus call --session --dest org.freedesktop.impl.portal.PermissionStore --object-path /org/freedesktop/impl/portal/PermissionStore --method org.freedesktop.impl.portal.PermissionStore."


def gnome_stop():
    """The orange icon while VOCO dictates, and a click on it."""
    idle = S.orange(); S.crop("bar-idle")
    before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(6)
    busy = S.orange(); S.crop("bar-dictating"); new = S.new_orange(busy, idle)
    L.note("orange in the top bar", f"idle={idle} dictating={busy} new={new} typing sessions={S.typing_sessions()} microphone={live}")
    L.check("GNOME shows a remote-access session while VOCO dictates", S.typing_sessions() == 1, f"sessions={S.typing_sessions()}")
    if not new:
        L.check("GNOME's orange icon is on the screen", False, f"{busy}"); L.q.shot("no-orange"); speech.wait(); S.rest(); return
    # The widest new run of orange is the icon with a background; the microphone sign is a thin outline.
    run = max(new, key=lambda r: r[2]); x = (run[0] + run[1]) // 2; t = S.clock(); L.q.click(x, 14); time.sleep(1.3); L.q.shot("orange-clicked"); S.crop("bar-clicked")
    words = L.screen_words(); L.note("after a click on the orange icon", words[:500])
    # A menu with its own Stop, if this GNOME shows one: only near the icon, never a notification's words.
    pos = L.click_words("Stop", 3, find=True) if " stop " in f" {words.lower()} " else None
    if pos and pos[0] > 860 and pos[1] < 300: L.q.click(*pos); L.log("clicked Stop at", pos); time.sleep(.5)
    time.sleep(2.2); stopped = not L.recording(); at_stop = L.terminal_text()[len(before):]; sessions = S.typing_sessions()
    speech.wait(); time.sleep(2.5); later = L.terminal_text()[len(before):]; n = S.notes(t); L.q.shot("after-gnome-stop")
    L.check("GNOME's Stop ends the dictation and closes the microphone", stopped and sessions <= 0, f"recording={not stopped} sessions={sessions} clicked x={x}")
    L.check("nothing is typed after GNOME's Stop", later == at_stop, f"at stop {at_stop!r}, later {later!r}")
    L.note("what VOCO said at GNOME's Stop", n)
    L.note("the clipboard after GNOME's Stop", S.clipboard())
    L.q.click(640, 420); time.sleep(.5); rest = S.paste_clipboard()
    said = L.reference(L.LONGER).split(); both = (at_stop + " " + rest).strip()
    # The words up to the stop are a beginning of the clip: typed and copied together must match that beginning.
    k = max(1, len(L.words(both))); e = L.wer(" ".join(said[:k]), both)
    L.check("the rest of the words are on the clipboard, and with the typed ones they are what was said", bool(rest.strip()) and not at_stop.rstrip().endswith(rest.strip()) and e <= .34,
            f"typed={at_stop!r} pasted from the clipboard={rest!r} wer against the clip's first {k} words={e:.2f}")
    S.rest(); time.sleep(2)
    got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check("the next dictation connects again by itself", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest()


def revoke():
    """Takes GNOME's stored permission away, as a lost or reset permission store does. Returns whether it was there."""
    token = L.me(f"cat {L.CONFIG_DIR}/remote-desktop-token")[1].strip()
    L.me(f"for t in remote-desktop screencast; do echo \"$t: $({STORE}List $t 2>&1)\"; done; ls -la ~/.local/share/flatpak/db/ 2>&1", quiet=False)
    found = ""
    for table in ("remote-desktop", "screencast"):
        rc, out = L.me(f"{STORE}Lookup {table} {token}")
        if rc == 0: found = table; L.log("GNOME's record", table, out[:300].replace(token, "<token>"))
    if not found: return ""
    L.me(f"{STORE}Delete {found} {token}", quiet=False); return found


def revoked(P):
    """The permission is gone and VOCO's token points at nothing."""
    table = revoke()
    if not L.check("GNOME's permission store holds VOCO's permission, and it can be removed", bool(table), table): return

    # 1. A dictation starts: GNOME asks again. The person cancels.
    t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(4); L.q.shot("revoked-1"); d = S.dialog(); live = L.recording()
    L.check("permission gone: GNOME asks again when a dictation starts", bool(d), f"dialog={d} microphone={live}")
    L.say(L.SHORT); time.sleep(.5)
    if d: S.dialog_cancel(d)
    time.sleep(1.5); L.q.shot("revoked-1-cancelled"); live2 = L.recording(); typed = L.terminal_text()[len(before):]
    L.note("permission gone, dialog cancelled", f"microphone before={live} after={live2} typed={typed!r} sessions={S.typing_sessions()} notifications={S.notes(t)}")
    L.q.click(640, 420); time.sleep(.5)
    if L.recording(): L.toggle()
    time.sleep(3.5); open_ = L.recording(); typed = L.terminal_text()[len(before):]; n = S.notes(t); rest = S.paste_clipboard()
    L.check("permission gone: nothing is typed", typed == "", repr(typed))
    L.check("permission gone: the microphone is closed after Stop", not open_, "")
    L.check("permission gone: the words said are copied, not lost", L.good(L.reference(L.SHORT), rest), f"clipboard pasted={rest!r} notifications={n}")
    L.note("permission gone: what VOCO said", n)
    S.rest()

    # 2. Left unanswered: how long GNOME's dialog and the microphone stay.
    if P.get("unanswered"):
        t = S.clock(); L.toggle(); time.sleep(4); d = S.has_dialog(); live = L.recording(); waited = 4
        while waited < 150 and (S.has_dialog() or waited < 20): time.sleep(10); waited += 12
        L.q.shot("revoked-unanswered"); still = S.has_dialog(); live2 = L.recording()
        L.note("permission gone, dialog left unanswered", f"dialog at start={d}, gone after about {waited}s={not still}; microphone at start={live}, then={live2}; notifications={S.notes(t)}")
        L.check("an unanswered dialog goes away by itself", not still, f"after {waited}s")
        if still: L.q.chord("esc"); time.sleep(2)
        L.q.click(640, 420); S.rest()
        L.check("after an unanswered dialog the microphone can be closed", not L.recording(), "")

    # 3. The next dictation asks again; the person allows it, and the words said meanwhile arrive.
    t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(4); d = S.dialog(); live = L.recording()
    L.check("permission gone: the next dictation asks again", bool(d), f"dialog={d} microphone={live}")
    L.say(L.SHORT); time.sleep(.5)
    if d: S.dialog_allow(d)
    L.q.shot("revoked-allowed"); time.sleep(1); L.q.click(640, 420); time.sleep(2.5)
    if L.recording(): L.toggle()
    got = L.settle(L.terminal_text, before, 14)[len(before):]; time.sleep(1); rest = "" if L.good(L.reference(L.SHORT), got) else S.paste_clipboard()
    L.check("allowed in GNOME's dialog during a dictation: the words arrive, typed or copied", L.good(L.reference(L.SHORT), got) or L.good(L.reference(L.SHORT), rest), f"typed={got!r} clipboard={rest!r} notifications={S.notes(t)}")
    S.rest(); time.sleep(2)
    t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(2.5); asked = S.has_dialog(); L.say(L.SHORT); time.sleep(.7); L.toggle()
    got = L.settle(L.terminal_text, before, 14)[len(before):]
    L.check("allowed again: the next dictation types with no dialog", not asked and L.good(L.reference(L.SHORT), got), f"dialog={asked} got={got!r} notifications={S.notes(t)}")
    if asked: L.q.shot("still-asking"); L.q.chord("esc"); time.sleep(2)
    S.rest()
    for _ in range(2):   # leave the computer able to type, whatever happened above
        if not asked and L.good(L.reference(L.SHORT), got): break
        L.toggle(); time.sleep(4); d = S.dialog()
        if d: S.dialog_allow(d)
        L.q.click(640, 420); S.rest(); time.sleep(2)
        got, _, _ = L.dictate(L.terminal_text, L.SHORT); asked = S.has_dialog(); L.log("repair:", repr(got), asked)
        if asked: L.q.chord("esc"); time.sleep(2)
        S.rest()


def run(P):
    if not (L.SNAP and L.SESSION == "wayland" and L.DE == "gnome"): return L.note("snap_portal", "only the snap on GNOME Wayland types through the portal")
    S.notes_start()
    if not L.open_terminal(): return
    L.me("gnome-shell --version; cat /sys/class/dmi/id/product_name 2>/dev/null; gsettings get org.gnome.desktop.peripherals.keyboard delay; gsettings get org.gnome.desktop.peripherals.keyboard repeat-interval", quiet=False)
    gnome_stop()
    if P.get("revoke", True): revoked(P); S.gnome_keeps()
    L.close_terminal()
