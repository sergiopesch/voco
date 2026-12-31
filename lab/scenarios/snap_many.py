"""Hundreds of dictations in a row through the snap's portal path, quick ones and spoken ones, looking for what
grows or stays behind: GNOME typing sessions, VOCO's open files, threads and memory, clipboard helpers in the
snap's own scope (which hold back a store update), and the second GNOME shortcut VOCO adds only while it dictates."""
import time
import vmlib as L
from scenarios import snap_lib as S


def measure(label):
    p = L.procs(); voco = [v for v in p.values() if v[0] == "voco"]; web = [v for v in p.values() if v[0].startswith("WebKit")]; work = [v for v in p.values() if v[0] == "worker"]
    scope = S.scope().splitlines(); clips = sum(1 for l in scope if " xclip " in f" {l} ")
    m = {"files": sum(v[3] for v in voco), "threads": sum(v[4] for v in voco), "voco MB": sum(v[2] for v in voco), "web MB": sum(v[2] for v in web), "worker MB": sum(v[2] for v in work),
         "in scope": len(scope), "xclip": clips, "sessions": S.typing_sessions(), "shifted": "voco-shift" in S.shortcuts(), "streams": L.streams()}
    L.log(label, m); return m


def run(P):
    if not L.SNAP: return L.note("snap_many", "for the snap")
    portal = L.SESSION == "wayland" and L.DE == "gnome"
    quick, spoken = int(P.get("quick", 160)), int(P.get("spoken", 40))
    if not L.open_terminal(): return
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("many: VOCO dictates before the run", live and L.good(ref, got), repr(got)); S.rest()
    time.sleep(3); first = measure("before"); since = L.now()

    # Quick ones: on and off again with nothing said, at distances a hurried person makes.
    stuck = 0; never = 0
    for i in range(quick):
        L.toggle(); time.sleep((1.4, 2.2, 3.0, 1.1)[i % 4]); on = L.recording() if i % 8 == 0 else True
        L.toggle(); time.sleep((1.6, 1.3, 2.4, 1.2)[i % 4])
        if i % 8 == 0:
            if not on: never += 1; L.log(f"quick {i}: the microphone never opened")
            time.sleep(1.5)
            if L.recording(): stuck += 1; L.log(f"quick {i}: still recording after the second press\n{L.voco_log(8)}"); S.rest()
        if i % 40 == 39: measure(f"after {i + 1} quick")
    S.rest(); time.sleep(4); mid = measure("after the quick ones")
    L.check(f"{quick} quick dictations: every press sampled started and stopped one", stuck == 0 and never == 0, f"never opened {never}, stuck {stuck}, of {(quick + 7) // 8} sampled")

    # Spoken ones: the words must keep arriving.
    bad = []
    for i in range(spoken):
        got, ref, live = L.dictate(L.terminal_text, L.SHORT)
        if not (live and L.good(ref, got)): bad.append((i, live, got)); L.log(f"spoken {i}: live={live} got={got!r}\n{L.voco_log(6)}"); S.rest()
        time.sleep(.8)
    S.rest(); time.sleep(6); last = measure("after the spoken ones")
    L.check(f"{spoken} spoken dictations after them: the words arrive each time", not bad, f"{spoken - len(bad)} of {spoken}; wrong: {bad[:6]}")
    L.check("nothing stays behind: no typing session, no open microphone, no second GNOME shortcut at rest", last["sessions"] <= 0 and last["streams"] == "0" and not last["shifted"],
            f"{last}") if portal else L.check("no open microphone at rest", last["streams"] == "0", f"{last}")
    L.check("VOCO's open files and threads don't grow", last["files"] <= first["files"] + 12 and last["threads"] <= first["threads"] + 8, f"before {first}\nmiddle {mid}\nafter {last}")
    L.check("clipboard helpers in the snap's scope don't pile up", last["xclip"] <= 2, f"{last['xclip']} xclip of {last['in scope']} processes\n{S.scope()[-600:]}")
    L.note("memory before, in the middle and after", f"voco {first['voco MB']} / {mid['voco MB']} / {last['voco MB']} MB; web {first['web MB']} / {mid['web MB']} / {last['web MB']} MB; worker {first['worker MB']} / {mid['worker MB']} / {last['worker MB']} MB")
    L.check("memory doesn't run away", last["voco MB"] + last["web MB"] <= first["voco MB"] + first["web MB"] + 150, f"{first} -> {last}")
    L.check("no crash during the run", not L.crashes(since), "\n".join(L.crashes(since))[-400:])
    if portal: L.note("GNOME's portal and Shell after the run", L.me("ps -o rss=,comm= -C xdg-desktop-portal,xdg-desktop-portal-gnome,gnome-shell,xdg-permission-store | head; journalctl --user -b --no-pager -o cat -p warning _COMM=xdg-desktop-por 2>/dev/null | sort | uniq -c | sort -rn | head -8 | cut -c1-300")[1])
    L.close_terminal()
