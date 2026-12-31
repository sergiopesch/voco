"""Which everyday action costs something that never comes back? Each action is repeated many times on its own, with a
sample before, halfway and after: locking and unlocking, opening and hiding the popover, changing a setting, starting
and stopping with no speech, a paste-heavy dictation, and quitting and starting VOCO. Growth in the second half as in
the first is a leak of that action; growth only in the first half is warm-up.

Params: locks (16), popovers (30), settings (20), toggles (40), dictations (10), only ([names])."""
import json, time
import vmlib as L
import scenarios.endurance_lib as E

WATCH = ("voco", "webkit-web", "webkit-net", "worker", "gnome-shell", "ibus-daemon", "pipewire", "wireplumber", "pipewire-pulse", "Xwayland", "kwin_wayland", "plasmashell", "sway")


def delta(a, b):
    d = {}
    for n in WATCH:
        p, q = b["procs"].get(n), a["procs"].get(n)
        if p and q and p["pid"] == q["pid"]: d[n] = [round((p["anon"] - q["anon"]) / 1024, 1), p["fds"] - q["fds"], p["threads"] - q["threads"]]
    d["_"] = dict(clients=b["pulse"]["clients"] - a["pulse"]["clients"], pw=((b.get("pw") or {}).get("n") or 0) - ((a.get("pw") or {}).get("n") or 0), tmp=b["tmp"]["n"] - a["tmp"]["n"], run=b["run"]["n"] - a["run"]["n"],
                  shm=b["shm"] - a["shm"], helpers=b["helpers"]["n"] - a["helpers"]["n"], zombies=len(b["zombies"]), rec=b["pulse"]["rec"], journal_kb=round(((b.get("journal") or {}).get("voco", [0])[0] - (a.get("journal") or {}).get("voco", [0])[0]) / 1024, 1),
                  state_kb=round((b["dirs"].get(L.STATE_DIR, [0])[0] - a["dirs"].get(L.STATE_DIR, [0])[0]) / 1024, 1))
    return d


def phase(name, n, action, settle=8):
    """Repeats one action n times, in two halves, and judges what each half cost."""
    time.sleep(settle); s0 = E.sample(f"churn {name} 0"); done = 0; notes = []; s1 = s2 = None
    for half in (1, 2):
        for i in range(n // 2):
            try:
                r = action(done); done += 1
                if r is not None: notes.append(r)
            except Exception as e: notes.append(f"#{done} raised {e!r}"); done += 1
        time.sleep(settle); s = E.sample(f"churn {name} {half}")
        if half == 1: s1 = s
        else: s2 = s
    if n < 2 or not (s0 and s1 and s2): L.note(f"churn, {name}", "no samples"); return
    a, b = delta(s0, s1), delta(s1, s2); half = max(1, n // 2)
    print(f"CHURN {name} | n={n} first half {json.dumps(a)} second half {json.dumps(b)}", flush=True)
    L.note(f"churn, {name} x{n}: own memory in MB, files, threads (first half | second half)", "; ".join(f"{k} {a[k]} | {b[k]}" for k in a if k != "_" and k in b) + f"; other: {a['_']} | {b['_']}")
    for k in [k for k in b if k != "_"]:
        (mb, fd, th), fa = b[k], a.get(k, [0, 0, 0])
        per100 = mb / half * 100
        leak_mem = mb > 3 and fa[0] > 1.5 and per100 > (8 if k in ("voco", "webkit-net") else 20)
        if k in ("voco", "webkit-web", "webkit-net", "worker", "gnome-shell"):
            L.check(f"churn, {name}: {k}'s memory comes back", not leak_mem, f"{fa[0]:+.1f} MB in the first {half}, {mb:+.1f} MB in the next {half} ({per100:+.1f} MB for each 100)")
        if k in ("voco", "webkit-web", "webkit-net", "worker"):
            L.check(f"churn, {name}: {k} keeps no file or thread", not ((fd >= 3 and fa[1] >= 3) or (th >= 3 and fa[2] >= 3)), f"files {fa[1]:+d} then {fd:+d}, threads {fa[2]:+d} then {th:+d}")
    o, o1 = b["_"], a["_"]
    L.check(f"churn, {name}: nothing piles up beside VOCO", not ((o["clients"] >= 2 and o1["clients"] >= 2) or (o["tmp"] >= 2 and o1["tmp"] >= 2) or (o["run"] >= 2 and o1["run"] >= 2) or (o["shm"] >= 2 and o1["shm"] >= 2) or (o["helpers"] >= 2 and o1["helpers"] >= 2) or o["zombies"] or o["rec"]),
            f"first half {o1}, second half {o}")
    if notes: L.note(f"churn, {name}: what went differently", str(notes[:14])[:1200])


def run(P):
    only = P.get("only"); E.begin(); since = L.now()
    pid = E.restart(None, True); L.note("churn: VOCO", f"pid {pid}")
    want = lambda n: not only or n in only

    def lock(i):
        ok = L.lock(); time.sleep(2.5); un = L.unlock(); time.sleep(1.5)
        if not (ok and un): L.q.shot(f"churn-lock-{i}"); return f"#{i} locked={ok} unlocked={un}"

    def popover(i):
        L.me(f"systemd-run --user --collect -q -p KillMode=process -- gio launch {L.ENTRY}"); time.sleep(1.8)
        if i == 0: L.q.shot("churn-popover")
        L.q.chord("esc"); time.sleep(1.0)
        if i % 5 == 0 and "Hide to tray" in L.names(): L.q.shot(f"churn-popover-open-{i}"); L.press("Hide to tray", 8); return f"#{i} Escape left the popover open"

    def setting(i):
        want_ = "american" if (L.config() or {}).get("englishSpelling") != "american" else "british"
        L.me(f"systemd-run --user --collect -q -p KillMode=process -- gio launch {L.ENTRY}"); time.sleep(1.8)
        a = L.press("Settings", 8); time.sleep(1.2)
        b = a and L.press("American English" if want_ == "american" else "British English", 8); time.sleep(.8)
        saved = (L.config() or {}).get("englishSpelling") == want_
        c = L.press("Hide to tray", 8); time.sleep(1.0)
        if not (a and b and c and saved):
            if i < 2: L.q.shot(f"churn-setting-{i}"); L.log(L.names()[:1500])
            L.q.chord("esc"); return f"#{i} settings={a} chose={b} saved={saved} hidden={c}"

    def toggle(i):
        L.toggle(); o = E.wait_recording(True, 6)
        if o is None: time.sleep(1); return f"#{i} the microphone didn't open"
        time.sleep(.4); L.toggle(); c = E.wait_recording(False, 8)
        if c is None: L.toggle(); E.wait_recording(False, 8); return f"#{i} the stop wasn't taken"
        time.sleep(.5)

    def dictation(i):
        r = E.dictate(L.terminal_text, E.ALL, f"churn all {i}", settle=30)
        if not E.good(r): return f"#{i} wer={r['wer']} opened={r['opened']} closed={r['closed']}"

    def requit(i):
        p = E.restart(None, True, "kill" if i % 3 == 2 else "term")
        if not p: return f"#{i} didn't start"

    if want("toggles") and L.open_terminal(): phase("starting and stopping with no speech", P.get("toggles", 40), toggle); L.close_terminal()
    if want("dictations") and L.open_terminal(): phase("a 71 s dictation", P.get("dictations", 10), dictation); L.close_terminal()
    if want("popovers"): phase("opening and hiding the popover", P.get("popovers", 30), popover)
    if want("settings") and not L.SNAP: phase("changing a setting", P.get("settings", 20), setting)
    if want("locks"): phase("locking and unlocking", P.get("locks", 16), lock)
    if want("restarts"):
        # A restart gives new processes, so what can pile up is outside them: files, helpers, the sound server.
        time.sleep(5); a = E.sample("churn restarts 0"); n = P.get("restarts", 8)
        notes = [x for x in (requit(i) for i in range(n)) if x]
        time.sleep(5); b = E.sample("churn restarts 1")
        if a and b:
            d = delta(a, b)
            L.check(f"churn, {n} restarts: nothing piles up beside VOCO", not (d["_"]["clients"] >= 3 or d["_"]["tmp"] >= 3 or d["_"]["run"] >= 3 or d["_"]["shm"] >= 3 or d["_"]["helpers"] >= 3 or d["_"]["zombies"]),
                    f"{d['_']}; the desktop: " + "; ".join(f"{k} {v}" for k, v in d.items() if k != "_") + f"; XDG_RUNTIME_DIR now: {b['run']['ours']}; {notes}")
    E.rest("churn end")
    new = L.crashes(since); L.check("churn: nothing crashed", not new, "\n".join(new)[-500:])
