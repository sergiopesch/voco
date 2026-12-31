"""Every processor busy while VOCO dictates. The person's own busy programs (their session, normal priority) and a
system service at high priority, in rising numbers, with two dictations at each level and one right after the
pressure is gone. What must hold: words arrive whole, or VOCO ends the dictation and says so; never words lost in
silence, never a microphone left open, never a crash; and the next dictation works without a restart.
Params: levels [[label, loops for each processor, nice, "user"|"system"], ...], clips, repeats."""
import time
import vmlib as L
from scenarios import starve_kit as K

LEVELS = [["the person's programs, 1 loop a processor", 1, 0, "user"], ["the person's programs, 2 loops a processor", 2, 0, "user"],
          ["the person's programs, 4 loops a processor", 4, 0, "user"], ["the person's programs, 8 loops a processor", 8, 0, "user"],
          ["a system service at nice -20, 1 loop a processor", 1, -20, "system"], ["a system service at nice -20, 3 loops a processor", 3, -20, "system"]]


def run(P):
    K.watch(); n = K.cpus()
    if not L.open_terminal(): return
    base = K.trial("no pressure", L.LONGER, must="whole")
    L.note("the worker's start", K.worker_log(1))
    table = [("no pressure", base["verdict"], base["words"], base["opened"])]
    for label, per, nice, who in P.get("levels", LEVELS):
        count = max(1, int(per * n))
        if not K.busy(count, nice, who == "user"):
            L.note(f"{label}: the loops didn't start", ""); continue
        time.sleep(4)
        L.sh("uptime; ps -eo pcpu,ni,comm --sort=-pcpu | head -8", quiet=False, timeout=180)
        for i in range(P.get("repeats", 2)):
            r = K.trial(f"{label} ({count} loops, {n} processors), dictation {i + 1}", P.get("clips") or L.LONGER, open_wait=20, settle=40)
            table.append((f"{label} #{i + 1}", r["verdict"], r["words"], r["opened"]))
        K.idle(); time.sleep(5)
        r = K.trial(f"right after {label}", L.SHORT, must="whole")
        table.append((f"after {label}", r["verdict"], r["words"], r["opened"]))
    L.note("busy processors: what arrived", " ; ".join(f"{a} -> {b} ({c} words, microphone after {d} s)" for a, b, c, d in table))
    L.close_terminal()
