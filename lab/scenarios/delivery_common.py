"""What the delivery scenarios share: VOCO with a scripted speech worker (the words are known exactly, the pace is
chosen), targets that say exactly what arrived and when, and the comparisons. Not a test by itself."""
import csv, difflib, io, json, re, shlex, time
import vmlib as L

WORKER = "/home/tester/guest/delivery_stream_worker.py"
PLAN, WLOG = "/home/tester/lab-delivery-plan.json", "/tmp/lab-delivery-worker.jsonl"
PERF = f"$(find {L.STATE_DIR} -name performance.jsonl 2>/dev/null | head -1)"
# Asked each time, since delivery_desktops.py goes on to other desktops on the same computer.
def tiling(): return L.DE in ("sway", "hyprland")
def x11(): return L.SESSION == "x11"
def xclip():
    """How VOCO copies here, and how the lab itself reads and sets the selections, as another program of the person's would."""
    return x11() or L.DE in ("gnome", "cinnamon-wayland")
SEEN = {}      # desktops where VOCO's own log named a read of its paste
def tells():
    """Whether VOCO can tell that an app has read a paste. Its guide: not with wl-copy (KDE Plasma, Sway, Hyprland) nor with
    Fedora's xclip. Where it can, a busy app must lose no word; elsewhere that is a documented limit, which is measured. A
    later VOCO that learned it is found out by its log or by how it starts xclip (Fedora's tells of reads with -debug)."""
    here = (L.DE, L.SESSION)
    if here not in SEEN and L.FAMILY == "fedora" and L.me("pgrep -af '[x]clip .*-debug'")[0] == 0: SEEN[here] = True
    return SEEN.get(here, xclip() and L.FAMILY != "fedora")

PLAIN = ("It's a quiet morning, and the kettle's on. Dr. O'Neil said we'd meet at 9:30, wouldn't we? "
         "Twenty-five people came; three left early! The total was $1,250.75, about 40% more than last year's. "
         "Send it to the well-known editor-in-chief, then wait.")
UNICODE = ("Zoë and Søren met François at the café in Kraków — naïve, perhaps… "
           "but the crème brûlée was 5 € well spent, said Åsa Þórsdóttir.")
FRAGMENT = "and after that we walked along the river towards the old mill"
HOSTILE = ("Run rm -rf ~/* now; echo $HOME && `whoami` | tee \"x\" > /dev/null # done! {a,b} \\ ~ *.txt $(id) <end> "
           "it's 100% fine.")
LETTERS = ("the quick brown fox jumps over the lazy dog while a small grey cat watches from under an old oak tree "
           "and every bird in the hedge keeps very still until the long afternoon turns slowly into a calm blue evening")


def run(P): L.note("delivery_common", "helpers only")


def br(pattern):
    """A pgrep -f pattern that can't match the shell that runs pgrep, whose own command line holds the pattern."""
    return re.sub(r"([A-Za-z0-9])", r"[\1]", pattern, count=1)
def running(pattern): return L.me(f"pgrep -f {shlex.quote(br(pattern))}")[0] == 0
def kill(pattern, signal=""): L.me(f"pkill {signal} -f {shlex.quote(br(pattern))}; true")


def ends_sentence(text): return re.search(r"[.?!…][”’\"')\]]*$", text) is not None
def expected(text): return text + (" " if ends_sentence(text) else "")
def many(n, words=LETTERS):
    """n numbered words, so a lost, doubled or moved one is named: w1 the w2 quick ..."""
    w = words.split(); return " ".join(f"{w[i % len(w)]}{i + 1}" for i in range(n))


# ── VOCO with the scripted worker ────────────────────────────────────────
STARTS = [0]
def end_voco():
    """Ends VOCO, its worker and the clipboard helpers it leaves behind. Those start with VOCO's signal mask, which
    blocks SIGTERM (delivery_helpers.py shows it), so a systemd unit they are in takes 90 s to stop: in round 1 every
    start after the first dictation failed for that reason. Here only a KILL ends them."""
    L.quit_voco(); kill("stream_worker.py", "-9"); L.me("pkill -9 -x voco; pkill -9 -x xclip; pkill -9 -x wl-copy; true"); time.sleep(1)
def begin_voco(env):
    """Starts VOCO with these environment settings, each time in a unit of its own that ends with VOCO alone."""
    STARTS[0] += 1
    if tiling():
        L.me("cat > ~/start-voco-scripted; chmod +x ~/start-voco-scripted", stdin=f"#!/bin/bash\nexport VOCO_PERFORMANCE_LOG=1 RUST_LOG={L.LOGLEVEL} {env}\nvoco >> ~/voco.log 2>&1\n")
        L.me("swaymsg exec /home/tester/start-voco-scripted" if L.DE == "sway" else "hyprctl dispatch exec /home/tester/start-voco-scripted", quiet=False); return
    settings = " ".join(f"-E {x}" for x in ("VOCO_PERFORMANCE_LOG=1 " + env).split())
    rc, out = L.me(f"systemd-run --user --collect -q --unit=lab-dvoco-{STARTS[0]} -p KillMode=process {settings} -- voco")
    if rc or out: L.log("starting VOCO said", rc, out[-300:])


def scripted_voco():
    """Restarts VOCO with the scripted worker in place of the recognizer. Returns whether it runs, tried twice."""
    for attempt in range(2):
        end_voco(); L.me(f"rm -f {WLOG}"); begin_voco(f"VOCO_STREAM_WORKER={WORKER}")
        ok = bool(L.wait("VOCO", L.voco_pid, 40, .5)) and bool(L.wait("the scripted worker", lambda: running("delivery_stream_worker.py"), 40, .5)); time.sleep(6)
        if ok: break
        L.log("VOCO didn't start with the scripted worker, attempt", attempt + 1, "\n" + L.voco_log(25) + "\n" + L.me("systemctl --user list-units --all 'lab-*' 'app-voco*' --no-pager --no-legend; ps -eo pid,ppid,stat,args | grep -iE '[v]oco|[x]clip|[w]l-copy' | cut -c1-160")[1])
    L.check("VOCO runs with the scripted worker", ok, L.me(f"pgrep -x voco -a | cut -c1-150; pgrep -af {shlex.quote(br('stream_worker.py'))} | cut -c1-150; voco --check-desktop-input 2>&1 | tail -2")[1])
    return ok


def real_voco():
    """Restarts VOCO with its own recognizer, as the lab's other scenarios expect to find it."""
    for attempt in range(2):
        end_voco(); begin_voco("")
        pid = L.wait("VOCO", L.voco_pid, 40, .5) and L.wait("the speech worker", L.worker_ready, 60) and L.voco_pid()
        if pid: break
        L.log("VOCO didn't start again, attempt", attempt + 1, "\n" + L.voco_log(25))
    time.sleep(8); return pid


def steps_for(text, every=3, burst=1, pauses=None, start=4):
    """The worker's hypotheses: `burst` more words every `every` packets (100 ms each); pauses is
    {index of a word: packets of silence before it}."""
    words, steps, at, i = text.split(" "), [], start, 0
    while i < len(words):
        at += max((pauses or {}).get(j, 0) for j in range(i, min(len(words), i + burst)))
        i = min(len(words), i + burst); steps.append([at, " ".join(words[:i])]); at += every
    return steps


def write_plan(text, final=None, slow_ms=0, **cadence):
    steps = steps_for(text, **cadence)
    L.me(f"cat > {PLAN}", stdin=json.dumps({"steps": steps, "final": text if final is None else final, "slow_ms": slow_ms}))
    return steps[-1][0] / 10


def worker_log(): return [json.loads(l) for l in L.me(f"cat {WLOG} 2>/dev/null")[1].splitlines() if l.startswith("{")]
def worker_count(op): return int(L.me(f"grep -c {shlex.quote(op)} {WLOG} 2>/dev/null")[1].strip() or 0)


def perf_mark():
    """Where VOCO's own timing log ends now: (the file's number, its bytes). VOCO renames a full one to performance.previous.jsonl."""
    out = L.me(f'f={PERF}; [ -n "$f" ] && stat -c "%i %s" "$f" || echo 0 0')[1].split()
    return (out[0], int(out[1])) if len(out) == 2 and out[1].isdigit() else ("0", 0)
def perf_since(mark, pattern="native_dispatch|delivery_failed|\"terminal\"|dictation_desktop|recording_|interrupt|notif"):
    """What VOCO's own timing log says since a mark, its frequent progress lines left out."""
    dull = shlex.quote('_(requested|completed|dispatched|started)"')
    node, size = mark
    out = L.me(f"""f={PERF}; p="${{f%/*}}/performance.previous.jsonl"
{{ if [ "$(stat -c %i "$f" 2>/dev/null)" = {node} ]; then tail -c +{size + 1} "$f"; elif [ "$(stat -c %i "$p" 2>/dev/null)" = {node} ]; then tail -c +{size + 1} "$p"; cat "$f"; else cat "$f"; fi; }} | grep -E {shlex.quote(pattern)} | grep -vE {dull} | cut -c1-1200""", 40)[1]
    events = []
    for l in out.splitlines():
        try: events.append(json.loads(l))
        except ValueError: pass
    return events
def learn(perf):
    """Remembers that VOCO names reads on this desktop. On X11 its log never does, though it uses them."""
    if (L.DE, L.SESSION) not in SEEN and any(e.get("selection_read") in ("clipboard", "primary", "none") for e in perf): SEEN[L.DE, L.SESSION] = True; L.log("VOCO tells reads on this desktop")
    return perf
def native(perf): return [e for e in perf if e.get("stage") == "native_dispatch"]
USUAL = {"dictation_desktop_phrase_queued", "dictation_recording_duration", "dictation_recording_stopped", "recording_state_active", "dictation_recording_started"}
def names_of(perf): return [str(e.get("name") or e.get("stage") or e.get("event")) for e in perf if e.get("stage") != "native_dispatch"]


def pastes(perf):
    """One line on what VOCO says it did: how many pastes by which keyboard, their outcomes, bytes and waits."""
    d = native(perf)
    if not d: return "no paste recorded; events: " + ",".join(sorted(set(names_of(perf))))[:300]
    outcomes, keys, reads = {}, {}, {}
    for e in d:
        outcomes[e.get("outcome")] = outcomes.get(e.get("outcome"), 0) + 1
        if e.get("paste_keys"): keys[e["paste_keys"]] = keys.get(e["paste_keys"], 0) + 1
        if e.get("selection_read"): reads[e["selection_read"]] = reads.get(e["selection_read"], 0) + 1
    ok = [e for e in d if e.get("outcome") == "dispatched"]
    settle = sorted(e.get("settle_ms", 0) for e in ok); wait = max((e.get("modifier_wait_ms", 0) for e in ok), default=0)
    took = sorted(round(e.get("duration_ms", 0)) for e in ok)
    return (f"{len(d)} pastes {outcomes} keys={keys} reads={reads} bytes={dispatched_bytes(perf)} "
            f"settle_ms median={settle[len(settle) // 2] if settle else 0} max={settle[-1] if settle else 0} modifier_wait_max={wait} "
            f"duration_ms median={took[len(took) // 2] if took else 0} max={took[-1] if took else 0} other={sorted(set(names_of(perf)) - USUAL)}")[:900]
def dispatched_bytes(perf): return sum(e.get("payload_utf8_bytes", 0) for e in native(perf) if e.get("outcome") == "dispatched")


def press(key):
    """key: True is the person's shortcut, a function presses something else, otherwise voco --toggle."""
    (key if callable(key) else L.toggle if key else L.cli_toggle)()
def start_dictation(key=False):
    press(key)
    live = L.wait("the microphone", L.recording, 8, .25)
    began = L.wait("the worker's session", lambda: worker_count('"op": "start"') > 0, 8, .25)
    if not (live and began): L.log("dictation didn't start: live", live, "session", began, "|", L.voco_log(12))
    return bool(live and began)


def stop_dictation(key=False, wait_finish=10):
    press(key)
    closed = L.wait("the microphone to close", lambda: not L.recording(), 12, .3)
    L.wait("the worker's finish", lambda: worker_count('"op": "finish"') + worker_count('"op": "cancel"') > 0, wait_finish, .3)
    return bool(closed)


def said_all(seconds):
    return L.wait("the worker to say its last words", lambda: worker_count('"last": true') > 0, seconds, .3)


def dictate(text, target, key=False, linger=1.3, tail=3.0, during=None, **plan):
    """One scripted dictation into a target that is open and focused. Returns (what arrived since, facts)."""
    L.me(f": > {WLOG}"); seconds = write_plan(text, **plan); before = target.read(); mark = perf_mark()
    live = start_dictation(key); t0 = time.monotonic()
    if during:
        try: during(t0, seconds)
        except Exception as e: L.log("during() failed:", repr(e))
    said = said_all(max(4, seconds - (time.monotonic() - t0)) + 12)
    time.sleep(linger); closed = stop_dictation(key)
    if target.passive: after = L.settle(target.read, before, 15, max(1.5, tail - 1))
    else: time.sleep(tail); after = target.read()
    got = after[len(before):] if after.startswith(before) else after
    perf = learn(perf_since(mark))
    return got, {"live": live, "said": bool(said), "closed": closed, "perf": perf, "summary": pastes(perf), "before": before, "kept": after.startswith(before)}


def explain(got, want):
    """Where two texts differ, by word."""
    g, w = got.split(" "), want.split(" "); parts = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, w, g, autojunk=False).get_opcodes():
        if tag != "equal": parts.append(f"{tag} want[{i1}:{i2}]={' '.join(w[i1:i2])!r} got[{j1}:{j2}]={' '.join(g[j1:j2])!r}")
    return f"want {len(want)} chars, got {len(got)}: " + "; ".join(parts)[:700]


def lost_pastes(got, want, perf):
    """The pastes whose text never arrived, by VOCO's own list of what it sent: which, how long it had waited for a
    modifier, and whether it saw the text being read. Fits a loss without doubled words; says so where it doesn't fit."""
    raw, seen, at, pos, lost = want.encode(), got.encode(), 0, 0, []
    for n, e in enumerate(x for x in native(perf) if x.get("outcome") == "dispatched"):
        piece = raw[at:at + e.get("payload_utf8_bytes", 0)]; at += len(piece)
        if seen.startswith(piece, pos): pos += len(piece); continue
        lost.append(f"#{n + 1} {piece.decode('utf-8', 'replace')!r} waited {e.get('modifier_wait_ms')} ms for a modifier, settled {e.get('settle_ms')} ms, read={e.get('selection_read')} {round(e.get('selection_read_ms') or 0)} ms, took {round(e.get('duration_ms', 0))} ms")
        if len(lost) > 12: lost.append("... doesn't fit a plain loss"); break
    return lost


def exact(name, got, want, facts=None, fail=True):
    """PASS when the text that arrived is exactly the text that was said. A mismatch is a FAIL, or a NOTE when fail is False."""
    ok = got == want
    said = "" if facts is None else f" | live={facts['live']} said={facts['said']} | {facts['summary']}"
    if facts is not None and ok and dispatched_bytes(facts["perf"]) not in (0, len(want.encode()), len(want.rstrip(" ").encode())):
        said += f" | VOCO's own count differs: {dispatched_bytes(facts['perf'])} bytes pasted, {len(want.encode())} arrived"
    detail = (f"{len(got)} chars exact" if ok else explain(got, want) + f" | got={got[:500]!r}") + said
    L.check(name, True if ok else False if fail else None, detail)
    if not ok and facts is not None and native(facts["perf"]): L.log("\n    ".join(["pastes that never arrived:", *(lost_pastes(got, want, facts["perf"]) or ["none, by VOCO's own list"])]))
    return ok


def losses(got, want):
    """(words missing, words extra) of got against want, by word sequence."""
    g, w = got.split(), want.split(); miss = extra = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, w, g, autojunk=False).get_opcodes():
        if tag in ("delete", "replace"): miss += i2 - i1
        if tag in ("insert", "replace"): extra += j2 - j1
    return miss, extra


# ── The person's own clipboard ───────────────────────────────────────────
def get_clip(primary=False):
    """What a program that asks now would paste, or a note in <> when nothing owns the selection."""
    tool = f"xclip -selection {'primary' if primary else 'clipboard'} -o" if xclip() else f"wl-paste -n {'-p' if primary else ''}"
    out = L.me(f"printf '<<<'; timeout 5 {tool} 2>/dev/null; rc=$?; printf '>>>%s' $rc", 20)[1]
    if "<<<" not in out or ">>>" not in out: return f"<unreadable: {out[:80]}>"
    text, status = out.split("<<<", 1)[1].rsplit(">>>", 1)
    return text if status.strip() == "0" else f"<nothing, status {status.strip()}: {text[:80]}>"
def set_clip(text, primary=False):
    if xclip(): L.me(f"printf %s {shlex.quote(text)} | xclip -selection {'primary' if primary else 'clipboard'} -in >/dev/null 2>&1")
    else: L.me(f"wl-copy {'-p' if primary else ''} {shlex.quote(text)} >/dev/null 2>&1 </dev/null")


# ── Packages a target needs ──────────────────────────────────────────────
def have(binary): return L.me(f"command -v {binary}")[0] == 0
def install(binary, deb, rpm=None):
    """Installs one of the distribution's packages unless its program is there. Returns whether the program is."""
    if have(binary): return True
    pkg = (rpm or deb) if L.FAMILY == "fedora" else deb
    if not pkg: return False
    cmd = f"dnf -yq install {pkg}" if L.FAMILY == "fedora" else f"DEBIAN_FRONTEND=noninteractive apt-get install -yq {pkg}"
    rc, out = L.sh(f"set -o pipefail; {cmd} </dev/null 2>&1 | tail -3", timeout=900)
    L.log("install", pkg, "->", rc, out[-200:].replace("\n", " ⏎ "))
    return have(binary)


# ── Targets ──────────────────────────────────────────────────────────────
N = [0]
def unit(tag):
    N[0] += 1; return f"lab-d{N[0]}-{tag}"
def script(name, body):
    """A small program in the person's home, for a terminal to run."""
    path = f"/home/tester/lab-d-{name}.sh"; L.me(f"cat > {path}; chmod +x {path}", stdin="#!/bin/bash\n" + body + "\n"); return path
def in_terminal(program, tag):
    t, run = L.terminal_command(program)
    if not run: return None
    u = unit(tag); L.app(run, u); return t, u
def click_window(where=None):
    x, y = where or (640, 420); L.q.click(x, y); time.sleep(.6)
TERMINALS = "gnome-terminal-|kgx|ptyxis|xfce4-terminal|mate-terminal|konsole|foot|xterm|kitty|alacritty"
def terminal_pids(): return L.me(f"pgrep -x '{TERMINALS}'")[1].split()


class Target:
    passive = True     # reading it sends no keys and takes no focus
    typed_check = True  # opened() types a z into it to prove it has the keyboard
    drops_end = False   # saving takes the space after the last sentence away, as Kate does
    name = "target"
    def focus(s): click_window()
    def close(s): pass


class RawTerm(Target):
    """The desktop's terminal on a program that logs every byte it is given (PRIMARY, pasted by Shift+Insert)."""
    # Other terminals a person may have installed, by the way each is told what to run.
    OTHERS = {"xterm": "xterm -maximized -e {}", "kitty": "kitty --start-as=maximized {}", "alacritty": "alacritty -o 'window.startup_mode=\"Maximized\"' -e {}"}
    def __init__(s, tag="a", bracketed=False, tmux=False, program=None):
        s.tag, s.bracketed, s.tmux, s.program, s.log = tag, bracketed, tmux, program, f"/tmp/lab-dterm-{tag}.jsonl"; s.name = program or f"raw terminal {tag}"
    def open(s):
        L.me(f"rm -f {s.log}; tmux kill-server 2>/dev/null; true")
        prog = f"python3 /home/tester/guest/delivery_term.py {s.log}" + (" --bracketed" if s.bracketed else "")
        if s.tmux: prog = script(f"tmux-{s.tag}", f"exec tmux new-session {shlex.quote(prog)}")
        if s.program:
            if not install(s.program, s.program): return False
            got = s.program, unit(f"term-{s.tag}"); L.app(s.OTHERS[s.program].format(prog), got[1])
        else: got = in_terminal(prog, f"term-{s.tag}")
        if not got: return False
        s.term, s.unit = got; s.name = f"{s.term}{' in tmux' if s.tmux else ''}{' (bracketed paste)' if s.bracketed else ''}"
        ok = L.wait("the terminal's program", lambda: L.me(f"test -s {s.log}")[0] == 0, 30, .5); time.sleep(2.5); s.focus(); return bool(ok)
    def events(s): return [json.loads(l) for l in L.me(f"cat {s.log} 2>/dev/null")[1].splitlines() if l.startswith("{")]
    def read(s): return "".join(e["b"] for e in s.events()).encode("latin-1", "replace").decode("utf-8", "replace")
    def close(s): kill(f"delivery_term.py {s.log}"); L.me(f"tmux kill-server 2>/dev/null; systemctl --user stop {s.unit} 2>/dev/null; true"); time.sleep(1)


class GtkLogger(Target):
    """A GTK 3 text widget that logs each insertion (CLIPBOARD, pasted by Shift+Insert); on XWayland with xwayland=True."""
    def __init__(s, tag="g", kind="textview", xwayland=False):
        s.tag, s.kind, s.xwayland, s.log = tag, kind, xwayland, f"/tmp/lab-dgtk-{tag}.jsonl"; s.name = f"GTK 3 {kind} {tag}{' on XWayland' if xwayland else ''}"
    def open(s):
        L.me(f"rm -f {s.log} {s.log}.txt {s.log}.busy"); s.unit = unit(f"gtk-{s.tag}")
        L.app(f"python3 /home/tester/guest/delivery_gtk.py {s.log} {s.kind} lab-gtk-{s.tag}", s.unit, env="-E GDK_BACKEND=x11" if s.xwayland else "")
        ok = L.wait("the GTK window", lambda: L.me(f"grep -q ready {s.log}")[0] == 0, 30, .5); time.sleep(2); s.focus()
        if not ok: L.log(L.me(f"journalctl --user -u {s.unit} --no-pager | tail -8")[1])
        return bool(ok)
    def events(s): return [json.loads(l) for l in L.me(f"cat {s.log} 2>/dev/null")[1].splitlines() if l.startswith("{")]
    def busy(s, ms=0, every=0): L.me(f"echo '{ms} {every}' > {s.log}.busy" if ms else f"rm -f {s.log}.busy")
    def pid(s): return next((str(e["ready"]) for e in s.events() if "ready" in e), "")
    def read(s): return _cat(f"{s.log}.txt")
    def close(s): L.me(f"systemctl --user stop {s.unit} 2>/dev/null; true"); kill(f"delivery_gtk.py {s.log}"); time.sleep(1)


def _cat(path):
    """A file's text exactly, with the spaces at its ends (the lab's shell helper strips them)."""
    out = L.me(f"printf '<<<'; cat {path} 2>/dev/null; printf '>>>'")[1]
    return out.split("<<<", 1)[1].rsplit(">>>", 1)[0] if "<<<" in out and ">>>" in out else ""


class Prompt(Target):
    """A shell's own prompt: bash with readline, zsh or fish. Ctrl+G writes the line being edited to a file."""
    passive = False
    def __init__(s, shell): s.shell = shell; s.name = f"{shell} prompt"
    def open(s):
        if not install(s.shell, s.shell): return False
        if s.shell == "bash":
            L.me("cat > ~/lab-d-bashrc", stdin="PS1='lab$ '\nbind -x '\"\\C-g\": printf %s \"$READLINE_LINE\" > /tmp/lab-dline.txt'\n")
            prog = script("bash", "exec bash --rcfile /home/tester/lab-d-bashrc -i")
        elif s.shell == "zsh":
            L.me("mkdir -p ~/lab-d-zsh; cat > ~/lab-d-zsh/.zshrc", stdin="PS1='lab%% '\nlab-dump() { print -rn -- \"$BUFFER\" > /tmp/lab-dline.txt }\nzle -N lab-dump\nbindkey '^G' lab-dump\n")
            prog = script("zsh", "export ZDOTDIR=/home/tester/lab-d-zsh\nexec zsh -i")
        else:
            L.me("cat > ~/lab-d-fish.fish", stdin="function lab_dump\n  commandline > /tmp/lab-dline.txt\nend\nbind \\cg lab_dump\n")
            prog = script("fish", "exec fish -C 'source /home/tester/lab-d-fish.fish'")
        got = in_terminal(prog, s.shell)
        if not got: return False
        s.term, s.unit = got; s.name = f"{s.shell} prompt in {s.term}"
        ok = L.wait("the shell", lambda: L.me(f"pgrep -x {s.shell}")[0] == 0, 30, .5); time.sleep(4); s.focus()
        L.me(f"{s.shell} --version 2>&1 | head -1", quiet=False); return bool(ok)
    def read(s):
        L.me("rm -f /tmp/lab-dline.txt"); L.q.chord("ctrl+g"); L.wait("the shell's line", lambda: L.me("test -e /tmp/lab-dline.txt")[0] == 0, 6, .3); time.sleep(.3)
        text = _cat("/tmp/lab-dline.txt"); return text[:-1] if s.shell == "fish" and text.endswith("\n") else text
    def close(s): L.me(f"systemctl --user stop {s.unit} 2>/dev/null; true"); kill(f"lab-d-{s.shell}"); kill("lab-d-bashrc"); time.sleep(1)


class Vim(Target):
    """vim in insert mode in the desktop's terminal; :w writes what it holds."""
    passive = False; name = "vim"
    def open(s):
        if not install("vim", "vim", "vim-enhanced"): return False
        L.me("rm -f /tmp/lab-dvim.txt /tmp/.lab-dvim.txt.swp; : > /tmp/lab-dvim.txt")
        got = in_terminal(script("vim", "exec vim /tmp/lab-dvim.txt"), "vim")
        if not got: return False
        s.term, s.unit = got; s.name = f"vim (insert mode) in {s.term}"
        ok = L.wait("vim", lambda: running("vim /tmp/lab-dvim.txt"), 30, .5); time.sleep(3); s.focus(); L.q.type("i"); time.sleep(.5)
        L.me("vim --version | head -2", quiet=False); return bool(ok)
    def read(s):
        L.q.chord("esc"); time.sleep(.4); L.q.chord("shift+semicolon"); L.q.type("w\n"); time.sleep(1); text = _cat("/tmp/lab-dvim.txt")
        L.q.chord("shift+a"); time.sleep(.3)   # back to insert mode, at the end of the line
        return text[:-1] if text.endswith("\n") else text
    def close(s): kill("vim /tmp/lab-dvim.txt"); L.me(f"systemctl --user stop {s.unit} 2>/dev/null; true"); time.sleep(1)


class Nano(Target):
    """nano in the desktop's terminal; Ctrl+O writes what it holds."""
    passive = False; name = "nano"
    def open(s):
        if not install("nano", "nano"): return False
        L.me("rm -f /tmp/lab-dnano.txt; : > /tmp/lab-dnano.txt")
        got = in_terminal(script("nano", "exec nano /tmp/lab-dnano.txt"), "nano")
        if not got: return False
        s.term, s.unit = got; s.name = f"nano in {s.term}"
        ok = L.wait("nano", lambda: running("nano /tmp/lab-dnano.txt"), 30, .5); time.sleep(3); s.focus()
        L.me("nano --version | head -1", quiet=False); return bool(ok)
    def read(s):
        L.q.chord("ctrl+o"); time.sleep(.5); L.q.chord("ret"); time.sleep(1); text = _cat("/tmp/lab-dnano.txt")
        return text[:-1] if text.endswith("\n") else text
    def close(s): kill("nano /tmp/lab-dnano.txt"); L.me(f"systemctl --user stop {s.unit} 2>/dev/null; true"); time.sleep(1)


EDITORS = {  # program: (Debian-family package, Fedora package, command line for a file)
    "gedit": ("gedit", "gedit", "gedit {}"), "pluma": ("pluma", "pluma", "pluma {}"), "mousepad": ("mousepad", "mousepad", "mousepad {}"),
    "kate": ("kate", "kate", "kate -b {}"), "kwrite": ("kwrite", "kwrite", "kwrite {}"),
    "gnome-text-editor": ("gnome-text-editor", "gnome-text-editor", "gnome-text-editor --ignore-session --new-window {}"),
}
class Editor(Target):
    """A real text editor on a file; Ctrl+S saves what it holds."""
    passive = False
    def __init__(s, program): s.program = program; s.name = program; s.file = f"/tmp/lab-ddoc-{program}.txt"; s.drops_end = program in ("kate", "kwrite")
    def open(s):
        deb, rpm, line = EDITORS[s.program]
        if not install(s.program, deb, rpm): return False
        L.me(f"rm -f {s.file}; : > {s.file}"); s.unit = unit(s.program); L.app(line.format(s.file), s.unit)
        ok = L.wait(s.program, lambda: running(s.file) or L.me(f"pgrep -x {s.program[:15]}")[0] == 0, 40, .5); time.sleep(7); s.focus(); return bool(ok)
    def read(s):
        L.q.chord("ctrl+s"); time.sleep(1.5); text = _cat(s.file); return text[:-1] if text.endswith("\n") else text
    def close(s): L.me(f"systemctl --user stop {s.unit} 2>/dev/null; pkill -x {s.program[:15]}; rm -rf ~/.local/share/org.gnome.TextEditor; true"); kill(s.file); time.sleep(1.5)


class Web(Target):
    """A page in Firefox or Chromium with an input, a password field, a search field, a textarea and a
    contenteditable; focus(field) puts the caret in one, read() says what it holds."""
    typed_check = False   # done for each field
    def __init__(s, browser, flags=""): s.browser = browser; s.name = browser; s.field = "textarea"; s.flags = flags
    def open(s):
        L.me("rm -f /tmp/lab-dweb.*; echo textarea > /tmp/lab-dweb.focus"); s.server = unit("web"); L.app("python3 /home/tester/guest/delivery_web.py", s.server); time.sleep(1)
        if s.browser == "firefox":
            exe = L.me("command -v firefox || command -v firefox-esr")[1].strip()
            if not exe: return False
            L.me("mkdir -p ~/ffprof-d; printf '%s\\n' 'user_pref(\"browser.aboutwelcome.enabled\", false);' 'user_pref(\"browser.shell.checkDefaultBrowser\", false);' 'user_pref(\"datareporting.policy.dataSubmissionEnabled\", false);' 'user_pref(\"termsofuse.bypassNotification\", true);' 'user_pref(\"browser.startup.homepage_override.mstone\", \"ignore\");' > ~/ffprof-d/user.js")
            line = f"{exe} --no-remote --profile /home/tester/ffprof-d http://127.0.0.1:8766/"
        else:
            exe = L.me("command -v chromium || command -v chromium-browser")[1].strip()
            if not exe:
                if L.FAMILY == "ubuntu": L.sh("snap install chromium 2>&1 | tail -1", timeout=900, quiet=False)
                else: install("chromium", "chromium", "chromium")
                exe = L.me("command -v chromium || command -v chromium-browser")[1].strip()
            if not exe: return False
            line = f"{exe} --user-data-dir=/home/tester/crprof-d --no-first-run --no-default-browser-check --password-store=basic --disable-features=Translate,DisableLoadExtensionCommandLineSwitch {s.flags} http://127.0.0.1:8766/"
        s.unit = unit(s.browser); L.app(line, s.unit)
        if not L.wait(s.browser, lambda: L.me("test -s /tmp/lab-dweb.loaded")[0] == 0, 120, 2): L.q.shot(f"no-{s.browser}"); return False
        time.sleep(6); click_window(); L.me(f"{exe} --version 2>/dev/null | head -1", quiet=False); return True
    def focus(s, field=None):
        s.field = field or s.field; L.me(f"echo {s.field} > /tmp/lab-dweb.focus"); click_window(); time.sleep(1.2)
    def events(s): return [json.loads(l) for l in L.me("cat /tmp/lab-dweb.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{")]
    def read(s):
        v = [e["v"] for e in s.events() if e.get("id") == s.field and e.get("what") == "/v"]
        text = v[-1] if v else ""; s.hard = text.count("\u00a0"); text = text.replace("\u00a0", " ")   # rich text keeps an outer space as a no-break one
        return text[:-1] if s.field == "editable" and text.endswith("\n") else text
    def close(s): L.me(f"systemctl --user stop {s.unit} {s.server} 2>/dev/null; true"); kill("ffprof-d"); kill("crprof-d"); kill("delivery_web.py"); time.sleep(1.5)


OFFICE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="ShowTipOfTheDay" oor:op="fuse"><value>false</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="FirstRun" oor:op="fuse"><value>false</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Save/Document"><prop oor:name="WarnAlienFormat" oor:op="fuse"><value>false</value></prop></item>
<item oor:path="/org.openoffice.Setup/Office"><prop oor:name="ooSetupInstCompleted" oor:op="fuse"><value>true</value></prop></item>
</oor:items>
"""
class Office(Target):
    """LibreOffice Writer on a text file, or Calc on a one-cell sheet; Ctrl+S saves what it holds."""
    passive = False; typed_check = False
    def __init__(s, app): s.app = app; s.name = f"LibreOffice {app.capitalize()}"; s.file = "/tmp/lab-dwriter.txt" if app == "writer" else "/tmp/lab-dcalc.csv"
    def open(s):
        if not (install("soffice", "libreoffice-writer libreoffice-calc libreoffice-gtk3", "libreoffice-writer libreoffice-calc libreoffice-gtk3") or have("libreoffice")): return False
        L.me("mkdir -p ~/.config/libreoffice/4/user; [ -e ~/.config/libreoffice/4/user/registrymodifications.xcu ] || cat > ~/.config/libreoffice/4/user/registrymodifications.xcu", stdin=OFFICE)
        L.me(f"rm -f {s.file} /tmp/.~lock.lab-d*; printf '%s' {'start' if s.app == 'calc' else ''} > {s.file}")
        s.unit = unit(s.app); L.app(f"soffice --{s.app} --norestore --nologo {s.file}", s.unit)
        ok = L.wait("LibreOffice", lambda: L.me("pgrep -x soffice.bin")[0] == 0, 60, 1); time.sleep(14)
        if s.app == "calc": L.q.chord("ret"); time.sleep(4)      # the text import question
        L.q.shot(f"office-{s.app}"); click_window((640, 500)); time.sleep(1)
        L.me("soffice --version 2>/dev/null | head -1", quiet=False); return bool(ok)
    def edit(s):
        """Calc: a fresh cell below, opened for editing as F2 or a double click does."""
        L.q.chord("down"); time.sleep(.3); L.q.chord("f2"); time.sleep(.5)
    def commit(s): L.q.chord("ret"); time.sleep(.5)
    def read(s):
        L.q.chord("ctrl+s"); time.sleep(2.5); text = _cat(s.file).lstrip("\ufeff")
        # One line for each row. Calc quotes a row's text in some versions and leaves its commas bare in others.
        if s.app == "calc": return "\n".join(next(csv.reader(io.StringIO(l)))[0] if l.startswith('"') and l.endswith('"') else l for l in text.split("\n") if l)
        return text[:-1] if text.endswith("\n") else text
    def close(s): L.me(f"systemctl --user stop {s.unit} 2>/dev/null; pkill -x soffice.bin; true"); time.sleep(2)


def opened(target):
    """Opens a target and says whether it can be tried; a NOTE when it can't."""
    try: ok = target.open()
    except Exception as e: ok = False; L.log("open failed", target.name, repr(e))
    if ok and target.typed_check: ok = L.focused(target.read, target.name)     # a z from the person's keyboard must arrive
    if not ok:
        L.note(f"{target.name}: not opened", "the program isn't here, didn't start or didn't get the keyboard, so nothing was tried"); L.q.shot(f"not-opened-{target.name}")
        try: target.close()
        except Exception: pass
    return ok


def busy(n=None):
    """Makes the computer busy with n spinning programs (all its processors by default). Returns the command that ends them."""
    n = n or int(L.sh("nproc")[1].strip() or 4)
    L.me(f"for i in $(seq {n}); do systemd-run --user --collect -q --unit=lab-busy-$i -- sh -c 'while :; do :; done'; done")
    return f"for i in $(seq {n}); do systemctl --user stop lab-busy-$i 2>/dev/null; done; true"
