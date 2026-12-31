"""What a dictation costs besides recognition: two minutes of speech with every process's CPU time and context switches
by thread, the programs started a second, and the bytes written, next to the same computer playing the same speech with
no dictation. Recognition is the work a person asked for; the rest is what could be lighter.

Params: seconds (120), perf (false: as a person has it, no timing log)."""
import json, threading, time
import vmlib as L
import scenarios.endurance_lib as E


def forks(): return int(L.sh("awk '/^processes/ {print $2}' /proc/stat")[1] or 0)


def measured(label, seconds):
    """Speaks for `seconds` and returns each process's cost a second over the middle of it."""
    stop = threading.Event()
    def speak():
        while not stop.is_set():
            for i in E.ALL:
                if stop.is_set(): break
                L.say([i], gap=.2)
    t = threading.Thread(target=speak, daemon=True); t.start(); time.sleep(8)
    f0 = forks(); a = E.sample(f"{label} begin", rest=False); time.sleep(seconds); b = E.sample(f"{label} end", rest=False); f1 = forks()
    stop.set(); t.join(30)
    if not a or not b: return None
    secs = b["mono"] - a["mono"]; rows = {}
    for n, p in b["procs"].items():
        q = a["procs"].get(n)
        if not q or q["pid"] != p["pid"]: continue
        r = rows[n] = dict(cpu=round((p["ticks"] - q["ticks"]) / secs, 2), sw=round((p["vol"] + p["inv"] - q["vol"] - q["inv"]) / secs, 1), anon_mb=round((p["anon"] - q["anon"]) / 1024, 1), wrote_kb_s=round((p["wchar"] - q["wchar"]) / 1024 / secs, 1))
        if "tnames" in p and "tnames" in q:
            th = {k: (v[0], round((v[1] - q["tnames"].get(k, [0, 0, 0])[1]) / secs, 1), round((v[2] - q["tnames"].get(k, [0, 0, 0])[2]) / secs, 2)) for k, v in p["tnames"].items()}
            r["threads"] = dict(sorted(((k, v) for k, v in th.items() if v[1] >= 1), key=lambda x: -x[1][1])[:12])
    rows["_"] = dict(forks_s=round((f1 - f0) / secs, 1), secs=round(secs, 1)); return rows


def run(P):
    seconds = P.get("seconds", 120); E.begin()
    if not L.check("dictating: VOCO starts", bool(E.restart(None, bool(P.get("perf"))))) or not L.open_terminal(): return
    E.dictate(L.terminal_text, L.LONGER, "warm-up"); time.sleep(5)
    base = measured("speech, no dictation", min(60, seconds))
    before = L.terminal_text(); L.toggle(); opened = E.wait_recording(True, 6)
    if not L.check("dictating: the microphone opens", opened is not None): L.close_terminal(); return
    rows = measured("dictating", seconds)
    # By thread's number, not name: most of VOCO's threads are called voco.
    pid = L.voco_pid()
    L.sh(f"for t in /proc/{pid}/task/*; do echo \"$(basename $t) $(cat $t/comm)\"; done > /tmp/endurance-comm.txt", timeout=20)
    L.toggle(); E.wait_recording(False, 8); got = L.settle(L.terminal_text, before, 30, 3)[len(before):]
    L.check("dictating: the words arrived", len(L.words(got)) > seconds, f"{len(L.words(got))} words; the text ends {got[-80:]!r}")
    if rows and base:
        for n, r in rows.items():
            if n == "_": continue
            if r["cpu"] >= .3 or r["sw"] >= 20:
                b = base.get(n, {}); L.note(f"dictating: {n}", f"{r['cpu']:.1f}% of one CPU, {r['sw']:.0f} context switches a second (same speech, no dictation: {b.get('cpu', 0):.1f}%, {b.get('sw', 0):.0f}); {r['anon_mb']:+.1f} MB, writes {r['wrote_kb_s']} KB/s" + (f"; by thread (count, switches a second, % CPU): {json.dumps(r['threads'])}" if "threads" in r else ""))
        L.note("dictating: programs started a second", f"{rows['_']['forks_s']} while dictating, {base['_']['forks_s']} without")
        print("DICTATING " + json.dumps(dict(dictating=rows, speech_only=base)), flush=True)
    L.close_terminal(); E.restart(None, True)
