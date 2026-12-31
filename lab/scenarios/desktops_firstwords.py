"""Does VOCO hear every word of the first dictation after signing in? The computer restarts again and again; each time the
first dictation begins a chosen number of seconds after VOCO's speech model is ready. The words that arrive are compared with
the clip, and so is the sound itself, at three places: what the lab played, what VOCO's own recorder was given (its developer
capture audit), and, in some trials, what another recorder in the same computer heard. So a missing word has an address: the
lab, the virtual sound card and PipeWire, VOCO's capture, or recognition. Then the lab's own suspect: a screenshot taken
while the clip plays, which stops the virtual computer for a moment, against the same dictation without one."""
import json, re, subprocess, time
import vmlib as L

FLAGS = ("VOCO_DEV_NATIVE_CAPTURE=1", "VOCO_DEBUG_CAPTURE_AUDIO=1", "VOCO_DEBUG_NATIVE_CAPTURE=1", "VOCO_PERFORMANCE_LOG=1", "VOCO_HOTKEY_TRACE=1")
AUDITS = "~/.local/state/voco/debug-native-captures"
AUTOSTART = "~/.config/autostart/lab-firstwords.desktop"


def prepare():
    """VOCO keeps what its recorder is given, and the terminal opens by itself at sign-in."""
    L.me("mkdir -p ~/.config/environment.d ~/.config/autostart /tmp/fw; cat > ~/.config/environment.d/voco-audit.conf", stdin="\n".join(FLAGS) + "\n")
    L.sh("grep -q VOCO_DEBUG_NATIVE_CAPTURE /etc/environment || printf '%s\\n' " + " ".join(FLAGS) + " >> /etc/environment")
    L.me("cat > ~/firstwords-term.sh; chmod +x ~/firstwords-term.sh", stdin="#!/bin/sh\nrm -f /tmp/lab-term.jsonl\nexec " + L.terminal_command("python3 /home/tester/guest/term.py")[1] + "\n")
    L.me(f"cat > {AUTOSTART}", stdin="[Desktop Entry]\nType=Application\nName=Lab terminal\nExec=/home/tester/firstwords-term.sh\nTerminal=false\n")
def undo():
    L.me(f"rm -rf {AUTOSTART} ~/firstwords-term.sh ~/.config/environment.d/voco-audit.conf {AUDITS} /tmp/fw")
    L.sh("sed -i '/VOCO_DEV_NATIVE_CAPTURE\\|VOCO_DEBUG_CAPTURE_AUDIO\\|VOCO_DEBUG_NATIVE_CAPTURE/d' /etc/environment")


def ready_at():
    """When VOCO said its speech model is ready, in the computer's own seconds; None before."""
    m = re.findall(r"^(\d+\.\d+) .*streaming model ready", L.me("journalctl --user -b --no-pager -o short-unix _COMM=voco 2>/dev/null | grep 'streaming model ready' | tail -1")[1], re.M)
    return float(m[-1]) if m else None
def clock(): return float(L.sh("date +%s.%N")[1].split()[0])


def sign_in():
    """Restarts the computer, and returns as soon as the terminal has the keyboard and VOCO is ready: when it was."""
    L.sh("systemctl reboot")
    for u in ("root", "tester"): subprocess.run(L.SSH + ["-O", "exit", f"{u}@127.0.0.1"], capture_output=True)
    time.sleep(8); L.up(); L.me("mkdir -p /tmp/fw")
    if not L.wait("the desktop", lambda: L.me(f"pgrep -x {L.UP}")[0] == 0 and L.me("test -n \"$DISPLAY$WAYLAND_DISPLAY\"")[0] == 0, 150, .7): return None
    L.wait("the terminal opened at sign-in", lambda: L.me("pgrep -f guest/term.py")[0] == 0 and L.me("test -e /tmp/lab-term.jsonl")[0] == 0, 40, .5)
    for attempt in range(10):   # leave GNOME's overview, and see a key arrive
        if L.DE == "gnome": L.q.chord("esc"); time.sleep(.5)
        L.q.click(640, 420); time.sleep(.2); before = L.terminal_text(); L.q.chord("z"); time.sleep(.6)
        if "z" in L.terminal_text()[len(before):]: break
    else: L.note("the terminal opened at sign-in has the keyboard", "it never did"); L.q.shot("firstwords-no-keyboard")
    t = L.wait("VOCO to be ready", ready_at, 90, .4)
    # A desktop that shows GNOME's panel attaches it within a second or two; the shortcut is the panel's there.
    return t


def busy(): return L.sh("echo load $(cut -d' ' -f1-3 /proc/loadavg) cpu-pressure $(sed -n 1p /proc/pressure/cpu | cut -d' ' -f2,3) steal $(awk '/^cpu /{print $9}' /proc/stat); ps -eo pcpu,comm --sort=-pcpu | sed -n 2,5p | tr -s ' \\n' ' '")[1]


def newest(before):
    """The audit VOCO finished for this dictation: its folder, once COMMIT.json says it is whole."""
    def look():
        now = set(L.me(f"ls -d {AUDITS}/native-*/COMMIT.json 2>/dev/null")[1].split())
        return sorted(now - before)[0].rsplit("/", 1)[0] if now - before else None
    return L.wait("VOCO's capture audit", look, 12, .4)


def dictation(tag, clip, lead=.8, photographs=(), witness=False):
    """One dictation, heard at every place. Returns the words that arrived and what each recording lost."""
    ids, path = [clip], L.clip(clip); before_text = L.terminal_text(); have = set(L.me(f"ls -d {AUDITS}/native-*/COMMIT.json 2>/dev/null")[1].split())
    played = L.W / "played.raw"; host = subprocess.Popen(["parec", "-s", "unix:/tmp/labpulse.sock", "-d", "labmic.monitor", "--raw", "--format=s16le", "--rate=16000", "--channels=1"], stdout=open(played, "wb"))
    start = L.now(); t0 = clock(); L.toggle(); time.sleep(lead); live = L.recording()
    if not live: time.sleep(.6); live = L.recording()
    if witness: L.app("sh -c 'exec parecord --raw --format=s16le --rate=44100 --channels=2 /tmp/fw/witness.raw'", "lab-witness"); time.sleep(.9)
    speech, t = L.play(path), time.monotonic()
    for at in photographs:
        time.sleep(max(0, t + at - time.monotonic())); L.q.q("screendump", filename=f"{L.W}/during.png", format="png")
    speech.wait(); time.sleep(.7); L.toggle(); got = L.settle(L.terminal_text, before_text); got = got[len(before_text):] if got.startswith(before_text) else got
    host.terminate(); host.wait(); witness and L.me("systemctl --user stop lab-witness")
    folder = newest(have); L.put(path, "/tmp/fw/clip.wav"); L.put(played, "/tmp/fw/played.raw"); names = ["played=/tmp/fw/played.raw:16000:1"]
    if folder: names.append(f"voco={folder}/raw.s16le:44100:2")
    if witness: names.append("witness=/tmp/fw/witness.raw:44100:2")
    out = L.me("python3 ~/guest/desktops_audio.py /tmp/fw/clip.wav " + " ".join(names) + " 2>&1", 90)[1]; heard = next((json.loads(l[5:]) for l in out.splitlines() if l.startswith("AUDIO")), {"error": out[-300:]})
    if folder: L.me(f"rm -rf {folder}")
    r = {"tag": tag, "words": round(L.wer(L.reference(ids), got), 2), "live": live, "t0": t0, "got": got[:300], "heard": heard}
    said = L.me(f"journalctl --user --since=@{start} --no-pager -o cat 2>/dev/null | grep -aiE 'xrun|overrun|resync|recover|spa\\.alsa|pw\\.node|deficit|gap' | tail -6")[1]
    if said: r["sound server"] = said[-700:]
    r["voco"] = L.perf_events("capture_input_gap|health_interrupted|dictation_interrupted|dictation_recording_duration", 2)[-600:]
    L.log("trial", json.dumps(r, ensure_ascii=False)); return r


def lost(r, place):
    h = r["heard"].get(place) or {}; return h.get("lost_ms") if "lost_ms" in h else None
def verdict(r):
    """Where the words went, in one phrase."""
    p, v, w = lost(r, "played"), lost(r, "voco"), lost(r, "witness")
    if p is None or p > 5: return "the lab didn't play the clip whole"
    if v is None: return "VOCO's capture audit is missing or doesn't hold the clip"
    if v > 5: return f"{v} ms missing from what VOCO was given" + (f"; {w} ms from what another recorder heard" if w is not None else "")
    return "the sound reached VOCO whole" + ("" if r["words"] <= .34 else ", so recognition or typing lost the words")


def first_words(P, label):
    rows = []
    for turn in range(P.get("rounds", 3)):
        for wait in P.get("offsets", (0, 5, 10, 20, 40)):
            ready = sign_in()
            if not ready: L.check(f"{label}: VOCO is ready after signing in", False, L.voco_log(20)[-800:]); L.q.shot("firstwords-not-ready"); continue
            time.sleep(max(0, ready + wait - clock())); load = busy() if wait else ""
            clip = (L.LONGER, L.SHORT)[turn % 2][0]
            r = dictation(f"{label}, {wait} s after ready, round {turn + 1}", clip, witness=turn == 1); r["after"] = round(r["t0"] - ready, 1); r["load"] = load or busy(); rows.append(r)
            second = dictation(f"{label}, the next dictation", L.SHORT[0]); second["after"] = round(second["t0"] - ready, 1); second["second"] = True; rows.append(second)
    for second in (False, True):
        of = [r for r in rows if bool(r.get("second")) == second]; bad = [r for r in of if not r["live"] or r["words"] > .2 or (lost(r, "voco") or 0) > 40]
        L.check(f"{label}: {'the dictation after it' if second else 'the first dictation after signing in'} hears every word", not bad if of else False,
            f"{len(of) - len(bad)} of {len(of)}; " + "; ".join(f"{r['after']} s: wer {r['words']}, {verdict(r)}, got {r['got'][:120]!r}, load {r.get('load', '')[:160]}" for r in bad)[:1300])
    L.note(f"{label}: sound missing from VOCO's own recording, ms", "; ".join(f"{r['after']} s: {lost(r, 'voco')}" for r in rows))
    return rows


def photographs(P):
    """The same short dictation with and without a screenshot of the whole screen in its middle, in turn."""
    rows = {"without": [], "with": []}
    for i in range(P.get("pairs", 10)):
        for kind in ("without", "with"): rows[kind].append(dictation(f"{kind} a screenshot, {i + 1}", L.SHORT[0], photographs=(1.2, 1.45) if kind == "with" else (), witness=i % 2 == 1))
    for i in range(P.get("long_pairs", 3)):
        for kind in ("without", "with"): rows[kind].append(dictation(f"{kind} screenshots, long clip {i + 1}", L.LONGER[0], photographs=(4, 9.9, 10.2) if kind == "with" else ()))
    for kind, of in rows.items():
        ms = [lost(r, "voco") for r in of]; cut = sum(1 for m in ms if (m or 0) > 5); wrong = sum(1 for r in of if r["words"] > .2)
        L.note(f"dictations {kind} a screenshot in the middle of speech", f"{cut} of {len(of)} lost sound (ms: {ms}); wrong words in {wrong}: {[r['got'][:60] for r in of if r['words'] > .2][:6]}")
    plain = rows["without"]; bad = [r for r in plain if r["words"] > .2 or (lost(r, "voco") or 0) > 40]
    L.check("with nothing disturbing the virtual computer, no sound and no word is lost", not bad, f"{len(plain) - len(bad)} of {len(plain)}; " + "; ".join(f"wer {r['words']}, {verdict(r)}, {r['got'][:80]!r}" for r in bad)[:900])


def run(P):
    prepare()
    try:
        rows = first_words(P, "this version"); photographs(P)
        cut = [r for r in rows if (lost(r, "voco") or 0) > 40 or r["words"] > .2]
        if P.get("released") and (cut or P.get("released") == "always"):
            # The same steps with 2026.0.82, which people have: is it there too?
            name = "voco.rpm" if L.FAMILY == "fedora" else "voco.deb"; rc, out = L.sh(f"wget -q -O /root/released-{name} {L.released_url()} && " + (f"rpm -Uvh --replacepkgs --replacefiles --oldpackage /root/released-{name} 2>&1 | tail -3" if L.FAMILY == "fedora" else f"DEBIAN_FRONTEND=noninteractive apt-get install -y --reinstall --allow-downgrades /root/released-{name} 2>&1 | tail -3"), timeout=900)
            L.note("the released package goes over this version", out[-300:])
            if rc == 0: first_words({**P, "rounds": 1}, "2026.0.82")
            L.put(L.package_file(), f"/root/{name}", "root"); L.pm_install(f"/root/{name}", reinstall=True)
            if L.FAMILY == "fedora": L.sh(f"rpm -Uvh --replacepkgs --replacefiles --oldpackage /root/{name}", timeout=600)
    finally: undo(); L.restart(); L.ready(90); time.sleep(5)
