"""Does the memory an everyday action takes level off? Round 1 saw WebKit's process grow with every popover and every
changed setting, over 8 and 6 of them. Here each is done a few hundred times with a sample every few, so the curve
shows whether growth stops, and what kind of memory it is. Then the screen is locked and unlocked many times with VOCO
running and as many times without it: only the difference is VOCO's.

Params: popovers (300), settings (100), locks (16 with VOCO, 16 without), every (samples for each phase: 12)."""
import json, statistics, time
import vmlib as L
import scenarios.endurance_lib as E

WATCH = ("voco", "webkit-web", "webkit-net", "worker", "gnome-shell", "Xwayland", "Xorg", "plasmashell", "kwin_wayland", "sway")
LIMIT = {"voco": 3, "webkit-net": 3, "worker": 5, "webkit-web": 12}           # MB for each 100 actions over the second half

# What a process's memory is made of: private memory by the name of the mapping. Argument: a process id.
SMAPS = r'''
import collections, re, sys
c, name = collections.Counter(), ""
for l in open(f"/proc/{sys.argv[1]}/smaps", errors="replace"):
    m = re.match(r"[0-9a-f]+-[0-9a-f]+ \S+ \S+ \S+ (\d+)\s*(.*)", l)
    if m: name = m[2].strip() or "[anonymous]"; name = re.sub(r"[0-9a-f]{8,}|\d{3,}", "N", name) if name.startswith(("[anon", "/memfd", "/dev", "/SYSV")) else name.rsplit("/", 1)[-1]; continue
    if l.startswith(("Private_Dirty:", "Private_Clean:")): c[name] += int(l.split()[1])
print(", ".join(f"{n} {k / 1024:.1f}" for n, k in c.most_common(12)))
'''


def made_of(label):
    s = E.SERIES[-1]["procs"] if E.SERIES else {}
    for n in ("webkit-web", "gnome-shell"):
        if n in s: L.log(f"{label}: private MB of {n} by mapping:", L.sh(f"python3 /root/endurance_smaps.py {s[n]['pid']}", timeout=60)[1][:900])


def curve(name, n, samples, act, judge=True):
    """Does act(i) n times with `samples` samples on the way and prints each process's own memory at each of them."""
    time.sleep(8); every = max(1, n // samples); odd = []; t = time.monotonic()
    first = E.sample(f"level {name} 0"); made_of(f"{name}, before"); points = [(0, first)] if first else []
    for i in range(1, n + 1):
        try:
            r = act(i)
            if r: odd.append(r)
        except Exception as e: odd.append(f"#{i} raised {e!r}")
        if not i % every or i == n:
            time.sleep(4); s = E.sample(f"level {name} {i}", light=True)
            if s: points.append((i, s))
    took = time.monotonic() - t; made_of(f"{name}, after {n}")
    if len(points) < 4: L.note(f"level, {name}", "too few samples"); return {}
    out = {}
    for p in WATCH:
        v = [(i, s["procs"][p]["anon"] / 1024, s["procs"][p]["fds"], s["procs"][p]["threads"]) for i, s in points if p in s["procs"] and s["procs"][p]["pid"] == points[0][1]["procs"].get(p, {}).get("pid")]
        if len(v) < 4: continue
        late = [x for x in v if x[0] >= n / 2]; per100 = E.theil_sen([x[0] for x in late], [x[1] for x in late]) * 100
        out[p] = dict(first=round(v[0][1], 1), half=round(late[0][1], 1), last=round(v[-1][1], 1), per100_late=round(per100, 1), fds=[v[0][2], v[-1][2]], threads=[v[0][3], v[-1][3]])
        L.note(f"level, {name} x{n}: {p}", f"own memory in MB after " + ", ".join(f"{i}: {mb:.1f}" for i, mb, _, _ in v) + f"; second half {per100:+.1f} MB for each 100; files {v[0][2]} -> {v[-1][2]}, threads {v[0][3]} -> {v[-1][3]}")
        if judge and p in LIMIT: L.check(f"level, {name}: {p}'s memory levels off", per100 < LIMIT[p] or late[-1][1] - late[0][1] < 3, f"{v[0][1]:.1f} MB before, {late[0][1]:.1f} after {late[0][0]}, {v[-1][1]:.1f} after {n}: {per100:+.1f} MB for each 100 over the second half")
        if judge and p in LIMIT: L.check(f"level, {name}: {p} keeps no file", v[-1][2] - late[0][2] < 4, f"files {[x[2] for x in v]}")
    print(f"LEVEL {name} | " + json.dumps(out), flush=True)
    L.note(f"level, {name}: pace", f"{n} in {took / 60:.1f} min; {len(odd)} went differently: {odd[:8]}")
    return out


def run(P):
    k = P.get("every", 12); E.begin(); since = L.now(); L.sh("cat > /root/endurance_smaps.py", stdin=SMAPS); L.close_targets()
    pid = E.restart(None, False)                 # as a person has it: no timing log
    if not L.check("level: VOCO starts", bool(pid)): return

    def popover(i):
        E.open_popover(); time.sleep(1.5); seen = None
        if i in (1, 2) or not i % 50: seen = "Hide to tray" in L.names(); L.q.shot(f"level-popover-{i}")
        L.q.chord("esc"); time.sleep(.8)
        if seen is False: return f"#{i} the popover didn't show"
        if seen and "Hide to tray" in L.names(): L.press("Hide to tray", 6); return f"#{i} Escape left it open"

    def setting(i):
        want = "american" if (L.config() or {}).get("englishSpelling") != "american" else "british"
        E.open_popover(); time.sleep(1.5); a = L.press("Settings", 8); time.sleep(1)
        b = a and L.press("American English" if want == "american" else "British English", 8); time.sleep(.6)
        saved = (L.config() or {}).get("englishSpelling") == want; c = L.press("Hide to tray", 8); time.sleep(.8)
        if not (a and b and c and saved):
            if i <= 2: L.q.shot(f"level-setting-{i}"); L.log(L.names()[:1200])
            L.q.chord("esc"); return f"#{i} settings={a} chose={b} saved={saved} hidden={c}"

    def lock(i):
        ok = L.lock(); time.sleep(2); un = L.unlock(); time.sleep(1)
        if not (ok and un): return f"#{i} locked={ok} unlocked={un}"

    if P.get("popovers", 300): curve("the popover opened and hidden", P.get("popovers", 300), k, popover)
    if P.get("settings", 100):
        curve("a setting changed", P.get("settings", 100), k, setting)
        time.sleep(150); s = E.sample("level 150 s later", light=True); made_of("150 s after the settings")
        if s: L.note("level: 150 s at rest later", E.brief(s))
        if L.open_terminal():                    # does the next dictation, or what it sets off, give it back?
            r = E.dictate(L.terminal_text, E.ALL, "level after"); L.close_terminal(); time.sleep(30); s = E.sample("level after a dictation", light=True)
            L.check("level: dictation works after all that", E.good(r), f"wer={r['wer']} opened={r['opened']} closed={r['closed']}")
            if s: L.note("level: 30 s after the next dictation", E.brief(s))
    if P.get("locks", 16):
        n = P.get("locks", 16); with_ = curve("the screen locked, with VOCO", n, 4, lock)
        L.quit_voco(); time.sleep(3); none = curve("the screen locked, without VOCO", n, 4, lock, judge=False)
        for p in ("gnome-shell", "plasmashell", "kwin_wayland", "sway"):
            if p in with_ and p in none:
                a, b = (with_[p]["last"] - with_[p]["first"]) / n, (none[p]["last"] - none[p]["first"]) / n
                L.check(f"level: {p} keeps no more of a lock with VOCO than without", a - b < 1.5, f"{a:+.2f} MB for each lock with VOCO (the first {n} of this session), {b:+.2f} without (the next {n})")
        E.restart(None, True)
    new = L.crashes(since); L.check("level: nothing crashed", not new, "\n".join(new)[-500:])
