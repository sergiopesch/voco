"""The longest dictation VOCO allows: speech for more than ten minutes without a Stop. VOCO must end the dictation
itself at 10 minutes (docs/everyday-use.md, Limits), close the microphone, have typed what was said until then, give
back the memory it held for the recording, and take the next dictation as if nothing had happened. Twice in a row.

Params: rounds (2), seconds (655: how long the speech goes on), wait (300 more seconds at rest, to see when memory returns)."""
import json, time
import vmlib as L
import scenarios.endurance_lib as E


def speak_until_closed(seconds):
    """Plays every clip in turn, again and again, until the microphone closes or the time is up. Returns (seconds until
    it closed or None, the references of the clips that began)."""
    t0, said, samples = time.monotonic(), [], []
    while time.monotonic() - t0 < seconds:
        for i in E.ALL:
            said.append(i); p = L.play(L.clip(i))
            while p.poll() is None:
                time.sleep(.4 if time.monotonic() - t0 > 585 else 2.0)
                if not L.recording():
                    time.sleep(.5)
                    if not L.recording(): p.kill(); return time.monotonic() - t0, said, samples
            if len(said) % 8 == 0:
                s = E.sample(f"marathon {int(time.monotonic() - t0)} s", light=True, rest=False)
                if s: samples.append(s); L.log(f"{int(time.monotonic() - t0)} s:", E.brief(s))
            time.sleep(.25)
            if time.monotonic() - t0 >= seconds: break
    return None, said, samples


def run(P):
    rounds, seconds = P.get("rounds", 2), P.get("seconds", 655)
    E.begin(); since = L.now()
    pid = E.restart(None, True)
    if not L.check("marathon: VOCO starts", bool(pid)) or not L.open_terminal(): return
    r = E.dictate(L.terminal_text, L.LONGER, "marathon warm-up"); time.sleep(4)
    base = E.sample("marathon before"); L.log("before:", E.brief(base)); results = []
    for n in range(rounds):
        L.close_terminal(); L.open_terminal(); before = L.terminal_text()
        L.toggle(); opened = E.wait_recording(True, 6)
        if not L.check(f"marathon {n + 1}: the microphone opens", opened is not None): continue
        t0 = time.monotonic(); closed_at, said, during = speak_until_closed(seconds)
        L.q.shot(f"marathon-{n + 1}-limit")
        L.check(f"marathon {n + 1}: VOCO ends the dictation itself at ten minutes", closed_at is not None and 590 <= closed_at <= 625, f"the microphone closed after {closed_at if closed_at is None else round(closed_at, 1)} s of {seconds}")
        if closed_at is None:
            L.toggle(); E.wait_recording(False, 10)
        after = L.settle(L.terminal_text, before, 90, 4.0); got = after[len(before):] if after.startswith(before) else after
        ref = " ".join(L.CLIPS[i]["reference"] for i in said); wer, used = E.prefix_wer(ref, got)
        words = len(L.words(got)); expected = len(L.words(ref)) * min(1.0, 600 / max(1, time.monotonic() - t0))
        L.check(f"marathon {n + 1}: the ten minutes of words arrived", wer <= .2 and words >= .85 * min(used or 1, expected) and "[2~" not in got,
                f"{words} words typed; word error rate {wer:.3f} against the first {used} of {len(L.words(ref))} reference words; the text ends {got[-90:]!r}")
        time.sleep(15); s1 = E.sample(f"marathon {n + 1} after 15 s"); time.sleep(75); s2 = E.sample(f"marathon {n + 1} after 90 s")
        peak = {k: max((s["procs"][k]["anon"] for s in during if k in s["procs"]), default=0) // 1024 for k in ("voco", "webkit-web", "worker")}
        row = dict(round=n + 1, closed_at=closed_at, words=words, wer=round(wer, 3), peak_mb=peak)
        for label, s in (("after_15s", s1), ("after_90s", s2)):
            if s and base: row[label] = {k: (s["procs"][k]["anon"] - base["procs"][k]["anon"]) // 1024 for k in ("voco", "webkit-web", "worker") if k in s["procs"] and k in base["procs"] and s["procs"][k]["pid"] == base["procs"][k]["pid"]}
        sess = [v for s in E.SERIES[-(len(during) + 3):] for v in s["perf"]["sessions"].values() if v.get("limit") or (v.get("dur") or 0) > 500000]
        row["voco_says"] = sess[-1] if sess else None
        wk = [v for s in E.SERIES[-(len(during) + 3):] for v in s["worker"]["sessions"].values() if (v.get("audio_s") or 0) > 300]
        if wk: row["recognizer"] = dict(audio_s=wk[-1].get("audio_s"), share_of_real_time=round(wk[-1]["asr"] / 1000 / wk[-1]["audio_s"], 3), slowest_packet_ms=wk[-1].get("max"), oldest_in_queue_ms=wk[-1].get("age"), finish_ms=wk[-1].get("finish_ms"))
        results.append(row); print("MARATHON " + json.dumps(row), flush=True)
        L.note(f"marathon {n + 1}", json.dumps(row)[:1400])
        if "after_90s" in row:
            d = row["after_90s"]
            L.check(f"marathon {n + 1}: the memory held for the recording is given back", d.get("webkit-web", 0) < 60 and d.get("voco", 0) < 30 and d.get("worker", 0) < 60,
                    f"90 s after: {d} MB above the start (15 s after: {row.get('after_15s')}); at the most during the dictation: {peak} MB")
        if row.get("voco_says"): L.check(f"marathon {n + 1}: VOCO records the limit and a ten-minute recording", bool(row["voco_says"].get("limit")), json.dumps(row["voco_says"]))
        E.rest(f"marathon {n + 1}")
        if P.get("wait", 300): time.sleep(P.get("wait", 300)); s3 = E.sample(f"marathon {n + 1} after {90 + P.get('wait', 300)} s", light=True)
        r = E.dictate(L.terminal_text, L.SHORT, f"marathon {n + 1} next"); time.sleep(20); s4 = E.sample(f"marathon {n + 1} after the next dictation", light=True)
        own = lambda s: (s["procs"].get("webkit-web", {}).get("anon", 0) // 1024) if s else None
        L.note(f"marathon {n + 1}: the window process's own memory, MB", f"before {own(base)}, 15 s after {own(s1)}, 90 s {own(s2)}, {90 + P.get('wait', 300)} s {own(s3) if P.get('wait', 300) else '-'}, 20 s after the next dictation {own(s4)}")
        L.check(f"marathon {n + 1}: the next dictation works", E.good(r), f"opened={r['opened']} closed={r['closed']} wer={r['wer']} got={r['got']!r}")
    if len(results) > 1 and "after_90s" in results[0] and "after_90s" in results[-1]:
        a, b = results[0]["after_90s"], results[-1]["after_90s"]
        L.check("marathon: a second ten minutes leave no more behind than the first", all(b.get(k, 0) - a.get(k, 0) < 25 for k in a), f"after the first {a} MB, after the last {b} MB")
    L.close_terminal(); E.timings("marathon")
    new = L.crashes(since); L.check("marathon: nothing crashed", not new, "\n".join(new)[-500:])
