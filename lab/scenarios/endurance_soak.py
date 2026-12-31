"""Hours of mixed use: cycles of short and long dictations into rotating apps, with the popover opened, a setting
changed, the screen locked, idle gaps and a quit and restart now and then. After every cycle everything VOCO costs the
computer is sampled; at the end a slope is fitted to each series. Memory, open files, threads, the sound server's
clients, files in /tmp and XDG_RUNTIME_DIR must stay level, no zombie may stay, the microphone must be closed at rest,
and the words must arrive as well and as fast in the last third as in the first.

Params: minutes (90), heap (glibc's heap checks on VOCO), perf (false: no timing log, as a person has it),
restart_at ([3, 6]: cycles after which VOCO is quit and started again), lock_every (5), popover_every (2), suspend_at ([])."""
import json, statistics, time
import vmlib as L
import scenarios.endurance_lib as E


def popover(cycle, change):
    """A click on VOCO's launcher opens the popover of the running VOCO; perhaps a setting is changed; then it is hidden."""
    pid = L.voco_pid()
    # gio exits at once; without KillMode=process systemd would end the second voco before it has asked the first.
    L.me(f"systemd-run --user --collect -q -p KillMode=process -- gio launch {L.ENTRY}"); time.sleep(2.5)
    r = dict(cycle=cycle, same_voco=L.voco_pid() == pid)
    if cycle <= 2: L.log("the popover shows\n" + L.names()[:1500]); L.q.shot(f"soak-popover-{cycle}")
    if change and not L.SNAP:
        want = "american" if (L.config() or {}).get("englishSpelling") != "american" else "british"
        r["settings"] = L.press("Settings", 8); time.sleep(1.5)
        if cycle <= 4: L.log("Settings shows\n" + L.names()[:2500]); L.q.shot(f"soak-settings-{cycle}")
        r["chose"] = r["settings"] and L.press("American English" if want == "american" else "British English", 8); time.sleep(1)
        r["saved"] = (L.config() or {}).get("englishSpelling") == want
        r["hidden"] = L.press("Hide to tray", 8)
    else:
        L.q.chord("esc")
    time.sleep(1.2)
    if "Hide to tray" in L.names():                  # still showing: a dictation now would go to VOCO's own window
        r["still_open"] = True; L.q.shot(f"soak-popover-open-{cycle}"); L.press("Hide to tray", 8); time.sleep(1)
    return r


def one_cycle(k, P, env, perf, stats):
    targets = ("terminal", "editor", "browser") if L.DE == "gnome" else ("terminal", "browser")
    if P.get("targets"): targets = tuple(P["targets"])
    if k in P.get("restart_at", [3, 6]):
        how = "kill" if stats["restarts"] % 2 else "term"; pid = E.restart(env, perf, how); stats["restarts"] += 1
        L.check(f"cycle {k}: VOCO starts again after a {'kill' if how == 'kill' else 'quit'}", bool(pid), L.voco_log(8) if not pid else f"pid {pid}")
    if k % P.get("lock_every", 5) == 0:
        ok = L.lock(); time.sleep(4); un = L.unlock(); stats["locks"].append((k, ok, un)); time.sleep(3)
        if not (ok and un): L.q.shot(f"soak-lock-{k}")
    if k in P.get("suspend_at", []):
        L.sh("systemctl suspend", timeout=20); L.q.suspend_resume(10); time.sleep(8); L.up(120); stats["suspends"] += 1; time.sleep(6)
    if k % P.get("popover_every", 2) == 0: stats["popovers"].append(popover(k, change=k % 4 == 0))
    t = targets[k % len(targets)]; opener, read, close = L.TARGETS[t]
    if not opener():
        close(); L.log(f"cycle {k}: {t} didn't open; the terminal instead"); stats["target_failed"].append((k, t)); t = "terminal"; opener, read, close = L.TARGETS[t]
        if not opener(): close(); return
    if t != "terminal" and not L.focused(read, t): stats["target_failed"].append((k, t + " had no keyboard"))
    E.rest(f"cycle {k}") or stats["open_at_rest"].append(k)
    plan = [("short", L.SHORT), ("longer", L.LONGER), ("long", L.LONG), ("all", E.ALL), ("short", ["1919-142785-0000"])]
    for kind, ids in plan[:P.get("dictations", 5)]:
        r = E.dictate(read, ids, f"c{k} {t} {kind}", settle=30 if len(ids) > 1 else 20); r.update(kind=kind, target=t, cycle=k)
        if not E.good(r): L.q.shot(f"soak-c{k}-{kind}"); L.log("VOCO said:\n" + L.voco_log(12))
        if kind == "all": time.sleep(2); E.sample(f"c{k} after {kind}", cycle=k, rest=False)
        time.sleep(1.0)
    close()
    time.sleep(150 if k % P.get("long_idle_every", 7) == 0 else P.get("idle", 12))
    s = E.sample(f"c{k} rest", cycle=k, rest=True); L.log(f"cycle {k} ({t}):", E.brief(s))


def run(P):
    minutes = P.get("minutes", 90); perf = P.get("perf", True)
    env = E.heap_env() if P.get("heap") else None
    if P.get("heap"): L.check("the computer has glibc's checking allocator", env is not None, L.sh("ls -l /lib/x86_64-linux-gnu/libc_malloc_debug* /lib64/libc_malloc_debug* 2>&1 | head -4")[1])
    E.begin(); since = L.now()
    pid = E.restart(env, perf)
    if not L.check("the soak's VOCO starts", bool(pid), f"pid {pid}; {E.environment_of(pid) if pid else L.voco_log(10)}"): return
    L.me("voco --version; gnome-extensions list --enabled 2>/dev/null | grep -i voco; voco --check-panel 2>&1 | tail -2", quiet=False)
    stats = dict(restarts=0, locks=[], popovers=[], target_failed=[], open_at_rest=[], suspends=0)
    E.sample("start", cycle=0, rest=True); end = time.monotonic() + minutes * 60; k = 0
    while time.monotonic() < end:
        k += 1
        try: one_cycle(k, P, env, perf, stats)
        except Exception as e:                      # one bad cycle must not end two hours of work
            L.log(f"cycle {k} raised {e!r}"); L.q.shot(f"soak-c{k}-exception"); L.close_targets(); stats.setdefault("raised", []).append((k, repr(e)))
            if not L.voco_pid(): L.check(f"cycle {k}: VOCO still runs", False, L.voco_log(25)); E.restart(env, perf)
        if L.crashes(since) and not stats.get("crash_seen"):
            stats["crash_seen"] = k; L.log(f"a crash was recorded during cycle {k}")
    time.sleep(20); E.sample("end", cycle=k + 1, rest=True)

    # What arrived.
    D = E.DICTATIONS; bad = [r for r in D if not E.good(r)]
    L.check(f"soak: every dictation arrived ({len(D) - len(bad)} of {len(D)} in {k} cycles)", len(bad) <= max(1, len(D) // 50),
            "; ".join(f"{r['tag']}: opened={r['opened']} closed={r['closed']} wer={r['wer']} self_stopped={r.get('self_stopped')} got={r['got'][:80]!r}" for r in bad[:12]))
    for kind in ("short", "longer", "long", "all"):
        v = [r for r in D if r.get("kind") == kind and r["opened"] is not None]
        if len(v) < 3: continue
        w = [r["wer"] for r in v]; n = max(1, len(w) // 3)
        early, late = statistics.median(w[:n]), statistics.median(w[-n:])
        L.check(f"soak: {kind} dictations are as accurate late as early", late <= early + .1, f"n={len(w)} word error rate: median {statistics.median(w):.3f}, worst {max(w):.3f}, first third {early:.3f}, last third {late:.3f}")
        o = [r["opened"] for r in v]; c = [r["closed"] for r in v if r["closed"] is not None]
        L.note(f"soak: {kind}: the microphone opens and closes", f"opens after {statistics.median(o):.2f} s (worst {max(o):.2f}), closes after {statistics.median(c) if c else -1:.2f} s (worst {max(c) if c else -1:.2f}); self-stopped {sum(1 for r in v if r.get('self_stopped'))}")
    L.note("soak: what happened besides dictation", json.dumps({k_: (v if not isinstance(v, list) or len(v) < 12 else v[:12]) for k_, v in stats.items()})[:1400])
    locks = stats["locks"]
    if locks: L.check("soak: every lock locked and every unlock unlocked", all(a and b for _, a, b in locks), str(locks))
    pops = [p for p in stats["popovers"] if "settings" in p]
    if pops: L.check("soak: a setting changed through Settings each time", all(p.get("saved") for p in pops), str(pops)[:900])
    L.check("soak: the popover hid every time", not any(p.get("still_open") for p in stats["popovers"]), str([p for p in stats["popovers"] if p.get("still_open")])[:500])
    L.check("soak: the popover never started a second VOCO", all(p.get("same_voco") for p in stats["popovers"]), str([p for p in stats["popovers"] if not p.get("same_voco")])[:500])
    L.check("soak: no microphone stream was open before a dictation", not stats["open_at_rest"], str(stats["open_at_rest"]))

    # What it cost.
    T = E.timings("soak")
    for key, name, factor, floor in (("final", "Stop to the final text", 1.6, 250), ("speech_to_first", "speech to the first words", 1.4, 300), ("rtf", "recognition time per second of speech", 1.4, .05)):
        if key in T: L.check(f"soak: {name} doesn't drift", T[key]["late"] <= T[key]["early"] * factor + floor, json.dumps({a: round(b, 3) for a, b in T[key].items()}))
    E.report("soak")
    last = E.SERIES[-1] if E.SERIES else None
    if last:
        L.note("soak: VOCO's state folder at the end", json.dumps(last["statefiles"])[:1200])
        L.note("soak: left in /tmp and XDG_RUNTIME_DIR", json.dumps({"tmp": last["tmp"], "run": last["run"], "shm": last["shm"]})[:1200])
        L.note("soak: journal", json.dumps(last.get("journal")) + f" unit={last.get('unit')} voco.log={last.get('vocolog')}")
        c = {}
        for s in E.SERIES:
            for a, b in s["perf"]["counts"].items(): c[a] = c.get(a, 0) + b
        L.note("soak: VOCO's own record of the run", json.dumps({a: b for a, b in sorted(c.items()) if not a.startswith(("recording_", "dictation_desktop_paste_", "dictation_desktop_keyboard", "dictation_desktop_clipboard", "dictation_desktop_modifier", "dictation_desktop_phrase", "dictation_trigger"))})[:1400])
        pastes = c.get("dictation_desktop_paste_dispatched", 0)
        L.note("soak: pastes", f"{pastes} pastes dispatched, {c.get('dictation_desktop_paste_deferred', 0)} deferred, dropped log events {max(s['perf']['dropped'] for s in E.SERIES)}")
        bad_events = {a: b for a, b in c.items() if a in ("dictation_interrupted", "dictation_desktop_stream_failed", "dictation_desktop_remainder_kept", "dictation_desktop_paste_unavailable", "speech_worker_failed", "speech_queue_failed", "dictation_capture_health_interrupted") or (a.startswith("exchange_") and not a.endswith("_ok"))}
        L.check("soak: VOCO recorded no failure of its own", not bad_events, json.dumps(bad_events))
    new = L.crashes(since)
    L.check("soak: nothing crashed", not new, "\n".join(new)[-600:])
    L.performance("soak")
