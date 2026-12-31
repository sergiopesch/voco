"""Short dictations as fast as VOCO accepts them: 300 by default, each a two-second clip into the terminal, the next
one started as soon as the last one's words have arrived. Then the edge: how soon after a Stop does VOCO take the next
start, pressed without waiting for the words, at a few gaps. Every dictation must open the microphone, type its words
and close the microphone, and VOCO's memory, files, threads and the sound server's clients must be where they began.

Params: count (300), gaps ([1.0, .6, .35, .2]), each (12 at each gap), heap."""
import json, statistics, time
import vmlib as L
import scenarios.endurance_lib as E


def fast(read, i):
    """One dictation with no waiting that a person in a hurry wouldn't do."""
    before = read(); t0 = time.monotonic(); L.toggle(); opened = E.wait_recording(True, 6)
    r = dict(i=i, opened=opened, closed=None, got="", wer=1.0)
    if opened is None: time.sleep(1); return r
    L.say(L.SHORT, gap=0); time.sleep(.25); L.toggle(); t1 = time.monotonic(); r["closed"] = E.wait_recording(False, 8)
    if r["closed"] is None: L.toggle(); r["second_stop"] = E.wait_recording(False, 8)
    # The words: as soon as they are there and have stopped changing for 0.4 s.
    last, since = read(), time.monotonic()
    while time.monotonic() - t1 < 10:
        now = read()
        if now != last: last, since = now, time.monotonic()
        elif now != before and time.monotonic() - since > .4: break
        time.sleep(.1)
    got = last[len(before):] if last.startswith(before) else last
    r.update(got=got, wer=round(L.wer(L.reference(L.SHORT), got), 2), words_s=round(time.monotonic() - t1, 2), total_s=round(time.monotonic() - t0, 2)); return r


def edge(read, gap, n):
    """Stop, then the next start `gap` seconds later without waiting for the words: is it taken, and are words lost?"""
    took = stuck = 0; before = read()
    for i in range(n):
        L.toggle(); opened = E.wait_recording(True, 4)
        if opened is None:
            # Not taken. Is VOCO at rest (the press was dropped), or did it only take long?
            time.sleep(1.5)
            if not L.recording(): L.toggle(); opened = E.wait_recording(True, 6); stuck += opened is None
            if opened is None: continue
        else: took += 1
        L.say(L.SHORT, gap=0); time.sleep(.25); L.toggle(); time.sleep(gap)
    time.sleep(1.5)
    if L.recording(): L.toggle(); E.wait_recording(False, 8)
    after = L.settle(read, before, 12, 2.0); got = after[len(before):] if after.startswith(before) else after
    heard = len([w for w in L.words(got) if w == "HEAR"]); spoke = n - stuck
    return dict(gap=gap, tries=n, taken_at_once=took, never_started=stuck, phrases_typed=heard, phrases_spoken=spoke, text=got[-160:])


def run(P):
    count = P.get("count", 300); env = E.heap_env() if P.get("heap") else None
    E.begin(); since = L.now()
    pid = E.restart(env, True); L.note("rapid: VOCO", f"pid {pid}; {E.environment_of(pid) if pid else ''}")
    if not L.open_terminal(): return
    read = L.terminal_text
    for _ in range(3): fast(read, -1)                # warm-up: the first dictations of a process allocate what stays
    time.sleep(3); first = E.sample("rapid begin"); warm = first; rows = []; t = time.monotonic()
    for i in range(count):
        r = fast(read, i); rows.append(r)
        if not (r["opened"] is not None and r["closed"] is not None and r["wer"] <= .34):
            L.log("RAPID miss", json.dumps(r));
            if len([x for x in rows if x["wer"] > .34]) <= 3: L.q.shot(f"rapid-{i}")
        if i % 50 == 49:
            s = E.sample(f"rapid {i + 1}", light=True)
            if i == 49 and count >= 150: warm = s          # the allocator's own warm-up is over: 9 MB in 50 on Sway, then level
            L.log(f"{i + 1} dictations in {(time.monotonic() - t) / 60:.1f} min:", E.brief(s))
            L.close_terminal(); L.open_terminal()          # a terminal with 50 lines more is read faster than one with 300
    minutes = (time.monotonic() - t) / 60; time.sleep(6); last = E.sample("rapid end")
    ok = [r for r in rows if r["opened"] is not None and r["closed"] is not None and r["wer"] <= .34]
    never = [r["i"] for r in rows if r["opened"] is None]; unstopped = [r["i"] for r in rows if r["opened"] is not None and r["closed"] is None]
    wrong = [(r["i"], r["wer"], r["got"][:50]) for r in rows if r["opened"] is not None and r["wer"] > .34]
    L.check(f"rapid: every dictation arrived ({len(ok)} of {len(rows)} in {minutes:.1f} min)", len(ok) >= len(rows) - max(1, len(rows) // 100),
            f"the microphone never opened: {never[:20]}; a stop wasn't taken: {unstopped[:20]}; words wrong or missing: {wrong[:12]}")
    if ok:
        w = sorted(r["words_s"] for r in ok); tt = sorted(r["total_s"] for r in ok); o = sorted(r["opened"] for r in ok); k = max(1, len(ok) // 3)
        L.note("rapid: pace", f"{len(rows) / minutes:.1f} dictations a minute; start to microphone open: median {statistics.median(o):.2f} s, slowest {o[-1]:.2f}; Stop to words on the screen: median {statistics.median(w):.2f} s, p95 {w[int(.95 * len(w)) - 1]:.2f}, slowest {w[-1]:.2f}; a whole dictation: median {statistics.median(tt):.2f} s")
        early, late = statistics.median(r["words_s"] for r in ok[:k]), statistics.median(r["words_s"] for r in ok[-k:])
        L.check("rapid: the last hundred are as fast as the first", late <= early * 1.5 + .3, f"Stop to words: first third {early:.2f} s, last third {late:.2f} s")
    if first and last:
        d = {}
        for n, p in last["procs"].items():
            q = first["procs"].get(n)
            if q and q["pid"] == p["pid"]: d[n] = dict(anon_mb=round((p["anon"] - q["anon"]) / 1024, 1), pss_mb=round((p["pss"] - q["pss"]) / 1024, 1), fds=p["fds"] - q["fds"], threads=p["threads"] - q["threads"])
        print("RAPID-DELTA " + json.dumps(d), flush=True)
        L.note(f"rapid: change over {len(rows)} dictations", json.dumps({n: v for n, v in d.items() if n.split('#')[0] in ("voco", "webkit-web", "webkit-net", "worker", "gnome-shell", "pipewire", "wireplumber", "pipewire-pulse", "ibus-daemon", "Xwayland")}))
        for n, limit in (("voco", 8), ("webkit-web", 20), ("worker", 20), ("gnome-shell", 40)):
            if n not in d: continue
            late = (last["procs"][n]["anon"] - ((warm or first)["procs"].get(n) or first["procs"][n])["anon"]) / 1024
            L.check(f"rapid: {n}'s memory after {len(rows)} dictations", late < limit, f"{d[n]['anon_mb']:+.1f} MB of its own memory from the first, {late:+.1f} MB since the fiftieth, {d[n]['pss_mb']:+.1f} MB in all; {d[n]['fds']:+d} files, {d[n]['threads']:+d} threads")
        for n in ("voco", "webkit-web", "worker"):
            if n in d: L.check(f"rapid: {n} holds no more files or threads than before", d[n]["fds"] < 5 and d[n]["threads"] < 5, f"{d[n]['fds']:+d} files, {d[n]['threads']:+d} threads")
        L.check("rapid: the sound server has no more clients than before", last["pulse"]["clients"] - first["pulse"]["clients"] < 3 and last["pulse"]["rec"] == 0, f"{first['pulse']['clients']} -> {last['pulse']['clients']} clients, {last['pulse']['rec']} recording; PipeWire objects {(first.get('pw') or {}).get('n')} -> {(last.get('pw') or {}).get('n')}")
        L.check("rapid: no zombies, no more helpers, nothing new in /tmp", not last["zombies"] and last["helpers"]["n"] <= max(4, first["helpers"]["n"] + 2) and last["tmp"]["n"] - first["tmp"]["n"] < 4,
                f"zombies {last['zombies']}; helpers {first['helpers']['n']} -> {last['helpers']['n']}; /tmp {first['tmp']['n']} -> {last['tmp']['n']}; XDG_RUNTIME_DIR {first['run']['n']} -> {last['run']['n']}")
        L.note("rapid: logs", f"journal {first.get('journal')} -> {last.get('journal')}; state folder {first['dirs']} -> {last['dirs']}")
    E.timings("rapid")
    # The edge.
    L.close_terminal(); L.open_terminal(); results = []
    for gap in P.get("gaps", [1.0, .6, .35, .2]):
        E.rest("rapid edge"); r = edge(read, gap, P.get("each", 12)); results.append(r); print("EDGE " + json.dumps(r), flush=True); time.sleep(2)
    L.note("rapid: the next start, pressed this long after a Stop without waiting for the words", "; ".join(f"{r['gap']} s: {r['taken_at_once']}/{r['tries']} taken at once, {r['phrases_typed']}/{r['phrases_spoken']} phrases typed" for r in results))
    worst = [r for r in results if r["phrases_typed"] < r["phrases_spoken"]]
    L.check("rapid: a start pressed right after a Stop loses no words of either dictation", not worst, json.dumps(worst)[:900])
    E.rest("rapid end"); L.close_terminal()
    new = L.crashes(since); L.check("rapid: nothing crashed", not new, "\n".join(new)[-500:])
