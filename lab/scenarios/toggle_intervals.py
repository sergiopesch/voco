"""The shortcut pressed again and again, from 30 ms to 3 s apart, without and then with speech: every press must reach
VOCO and be accounted for in its own trace, no key may leak into the app, and VOCO must end with the microphone
closed and take the next dictation whole."""
import threading, time
import vmlib as L
from scenarios import toggle_lib as T

LADDER = [30, 45, 60, 90, 125, 160, 200, 260, 330, 420, 550, 700, 900, 1200, 1600, 2200, 3000]


def ladder(P, speech):
    """One storm for each interval. With speech a recorded voice talks through all of them."""
    name = "with speech" if speech else "silent"; n = P.get("presses", 16); rows, bad = [], []
    stop, playing = threading.Event(), []
    def talk():
        while not stop.is_set():
            for i in L.LONG:
                if stop.is_set(): return
                playing[:] = [L.play(L.clip(i))]; playing[0].wait()
    voice = threading.Thread(target=talk, daemon=True)
    if speech: voice.start(); time.sleep(.5)
    try:
        for ms in P.get("intervals", LADDER):
            if speech and ms < 90: continue
            count = n if ms < 1500 else max(6, n // 2)
            r = T.storm(f"{name} {ms} ms", lambda: T.presses(count, ms / 1000), count, speech=speech)
            c = r["counts"]
            # Debounced presses are VOCO's rule (120 ms). A compositor's command taken for a held key's repeat is its rule too (150 ms).
            row = dict(ms=ms, sent=count, reached=r["reached"], debounced=c["debounced"], repeats=c["socket-repeat"] + c["bus-repeat"], emitted=c["emitted"],
                       renderer=c["renderer"], starts=c["starts"], live=c["live"], stops=c["stops"], left=r["left_recording"], thought=r["thought"])
            rows.append(row)
            if r["lost"] or r["unhanded"] or r["unheard"] > 0 or not r["ok"]: bad.append({**row, "lost": r["lost"], "unhanded": r["unhanded"], "unheard": r["unheard"]})
            time.sleep(2.2)   # past the 2 s in which a compositor's command still counts as part of the last train
    finally:
        stop.set()
    if speech:   # the voice plays on the runner, into the computer's microphone
        for p in playing: p.terminate()
        voice.join(20); time.sleep(2)
    sent = sum(r["sent"] for r in rows)
    L.check(f"{name}: each of {sent} presses reached VOCO, was debounced or handed on, and nothing else went wrong", not bad, f"faults: {bad}")
    odd = [(r["ms"], r["thought"]) for r in rows if r["left"]]
    L.note(f"{name}: storms of an even number of presses that left VOCO listening", f"{len(odd)} of {len(rows)}: {odd}")
    L.note(f"{name}: table", " ; ".join(f"{r['ms']}ms sent={r['sent']} reached={r['reached']} deb={r['debounced']} rep={r['repeats']} emit={r['emitted']} win={r['renderer']} "
                                        f"starts={r['starts']} live={r['live']} stops={r['stops']} left={int(r['left'])}" for r in rows))
    T.one_dictation(f"{name}: after {sent} presses a 15 s dictation arrives whole", L.LONGER)


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    T.keyboard_keeps_up()
    since = L.now()
    ladder(P, speech=False)
    if P.get("speech", True): ladder(P, speech=True)
    L.check("intervals: nothing crashed", not L.crashes(since), L.crashes(since))
    L.note("intervals: VOCO's processes", f"{T.people()} {L.usage(5)}")
    L.close_terminal()
