"""Starts the watcher every security scenario reads (who records, what VOCO's tray or panel shows, the lock, the shared
temporary folders, twice a second for the whole job) and checks what an installed, idle VOCO exposes: who may open
/dev/uinput, the modes of its files and sockets, what it listens on and the names it owns on the session bus."""
import json, re, shlex, time
import vmlib as L

AFTER = False
G = "/home/tester/guest"


def last_json(out):
    """The last line of a guest tool's output that is JSON, or None."""
    for line in reversed(out.splitlines()):
        if line[:1] in "{[":
            try: return json.loads(line)
            except ValueError: pass
    return None


def tool(script, args="", user="tester", timeout=180, stdin=None):
    """Runs one of the guest's security tools and returns what it printed as JSON (None when it printed none)."""
    rc, out = (L.me if user == "tester" else L.sh)(f"python3 {G}/{script} {args}", timeout=timeout, stdin=stdin)
    data = last_json(out)
    if data is None: L.log(f"{script} gave no answer ({rc}):", out[-1500:])
    return data


def mark(label):
    """A line in the watcher's timeline, so what it saw can be told from what the scenario did then."""
    L.me(f"""printf '{{"t": %s, "mark": "%s"}}\\n' "$(date +%s.%N)" {shlex.quote(label)} >> ~/labsec/timeline.jsonl""")


def guest_time(): return float(L.me("date +%s.%N")[1].strip() or 0)
def watching(): return L.me("systemctl --user is-active labsec-sampler")[1].strip() == "active"
def watch():
    if watching(): return True
    L.me("mkdir -p ~/labsec; systemctl --user reset-failed labsec-sampler 2>/dev/null")
    L.app(f"python3 {G}/security_sampler.py 0.5", "labsec-sampler"); time.sleep(4)
    return watching()


def analyse(since=0.0, until=None):
    return tool("security_analyse.py", f"{since} {until or ''}", timeout=240) or {}


def family():
    """VOCO's processes as vmlib sees them: {pid: name}."""
    return {p: v[0] for p, v in L.procs().items()}


def mic_open(): return L.recording()
def closes(seconds=4.0, step=.25):
    """How long the microphone took to close, or None when it is still open after `seconds`."""
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if not L.recording(): return round(time.monotonic() - t, 2)
        time.sleep(step)
    return None


PANEL = "com.sergiopesch.voco.Panel /com/sergiopesch/voco/Panel com.sergiopesch.voco.Panel1"
def panel(method, signature="", *args):
    """One call to VOCO's panel bridge from a program that isn't GNOME Shell. Returns what busctl printed."""
    return L.me(f"busctl --user call {PANEL} {method} {signature} {' '.join(args)} 2>&1", 15)[1].strip()


HOST = "/usr/libexec/voco-browser-host"
def has_browser_host(): return L.sh(f"test -x {HOST}")[0] == 0
def browser(seconds, ids=None, at=1.2):
    """A dictation asked for the way the Chromium extension asks (security_browser.py trigger), with a clip spoken once
    it has been asked. Returns the tool's answer (ready, claimed, text, frames) and how often the microphone was open."""
    L.me("mkdir -p ~/labsec; rm -f ~/labsec/browser.json; systemctl --user reset-failed labsec-browser 2>/dev/null; systemctl --user stop labsec-browser 2>/dev/null")
    L.app(f"sh -c 'python3 {G}/security_browser.py trigger {seconds} > ~/labsec/browser.json 2>&1'", "labsec-browser")
    time.sleep(at); speech = L.play(L.clip(ids[0])) if ids else None; live = []; t = time.monotonic()
    while time.monotonic() - t < seconds + 8:
        live.append(L.recording())
        if L.me("test -s ~/labsec/browser.json")[0] == 0: break
        time.sleep(.25)
    if speech: speech.wait()
    data = last_json(L.me("cat ~/labsec/browser.json")[1]) or {"error": L.me("cat ~/labsec/browser.json; systemctl --user status labsec-browser --no-pager 2>&1 | tail -4")[1][-400:]}
    data["mic_open"], data["looks"] = sum(live), len(live)
    return data


def micwatch(on=True):
    """A second, faster watcher for the moments that matter: the number of recording streams ten times a second."""
    L.me("systemctl --user stop labsec-micwatch 2>/dev/null; systemctl --user reset-failed labsec-micwatch 2>/dev/null; true")
    if on: L.app("sh -c 'while :; do echo $(date +%s.%N) $(pactl list source-outputs short 2>/dev/null | wc -l); sleep 0.08; done >> ~/labsec/micwatch.txt'", "labsec-micwatch")
def mic_between(since, until=None):
    """(looks, looks with the microphone open, the longest open run in seconds) in the fast watcher's record."""
    rows = [l.split() for l in L.me(f"awk '$1 >= {since} && $1 <= {until or 9e12}' ~/labsec/micwatch.txt 2>/dev/null", 30, keep=10**7)[1].splitlines()]
    rows = [(float(r[0]), int(r[1])) for r in rows if len(r) == 2 and r[1].isdigit()]
    longest, start = 0.0, None
    for t, n in rows:
        if n and start is None: start = t
        if n and start is not None: longest = max(longest, t - start)
        if not n: start = None
    return len(rows), sum(1 for _, n in rows if n), round(longest, 2)


def uinput():
    out = L.sh("ls -l /dev/uinput; getfacl -p /dev/uinput 2>&1 | grep -v '^#'")[1]
    users = sorted(set(re.findall(r"^user:([^:\s]+):[rw-]*[rw]", out, re.M)))
    groups = sorted(set(re.findall(r"^group:([^:\s]+):[rw-]*[rw]", out, re.M)))
    other = (re.search(r"^other::(\S+)", out, re.M) or [None, "?"])[1]
    return users, groups, other, out


def run(P):
    L.check("the watcher runs", watch(), L.me("systemctl --user status labsec-sampler --no-pager 2>&1 | tail -5; tail -c 600 ~/labsec/timeline.jsonl")[1])
    mark("base begins")
    L.sh("uname -r; cat /proc/sys/kernel/yama/ptrace_scope /proc/sys/kernel/core_pattern /proc/sys/fs/suid_dumpable 2>&1; getenforce 2>/dev/null; aa-status 2>/dev/null | head -3; "
         "id tester; loginctl list-sessions --no-pager; cat /usr/lib/udev/rules.d/70-voco-uinput.rules /lib/udev/rules.d/70-voco-uinput.rules 2>/dev/null", quiet=False)

    users, groups, other, raw = uinput()
    if L.SNAP: L.note("/dev/uinput with the snap, which ships no rule", raw)
    else: L.check("/dev/uinput: the person at the screen and nobody else", users == ["tester"] and not groups and other == "---", raw)

    # Files: folders 0700 and files 0600, owned by the person (docs/security, What VOCO keeps).
    rc, out = L.me(f"find {L.CONFIG_DIR} {L.STATE_DIR} -printf '%m %u %y %p\\n' 2>&1 | head -200")
    loose = [l for l in out.splitlines() if l and not re.match(r"(700 tester d|600 tester f) ", l)]
    L.check("VOCO's settings and state: folders 0700, files 0600, the person's", rc == 0 and not loose, f"{len(out.splitlines())} entries; not so: {loose[:12]}")
    rc, out = L.me("find $XDG_RUNTIME_DIR -maxdepth 3 \\( -iname '*voco*' -o -name voice.sock \\) -printf '%m %u %y %p\\n' 2>/dev/null; "
                   "for d in $XDG_RUNTIME_DIR/voco $XDG_RUNTIME_DIR/voco-browser; do find $d -printf '%m %u %y %p\\n' 2>/dev/null; done; stat -c '%a %U %n' $XDG_RUNTIME_DIR")
    entries = sorted(set(out.splitlines()))
    loose = [l for l in entries if l and re.match(r"\d+ \S+ [ds] ", l) and not re.match(r"(700 tester d|600 tester s) ", l)]
    L.check("VOCO's sockets and runtime files: private to the person", bool(entries) and not loose, f"{entries} | not so: {loose}")
    autostart = L.me("stat -c '%a %U %n' ~/.config/autostart/voco-login.desktop ~/snap/voco/current/.config/autostart/voco-login.desktop 2>/dev/null")[1]
    L.note("the login start entry", autostart)

    fam = family(); pids = "|".join(fam) or "none"
    L.log("VOCO's processes", fam)
    listening = L.sh(f"ss -Hxlp 2>/dev/null | grep -E 'pid=({pids}),'; echo ---; ss -Htulpn 2>/dev/null | grep -E 'pid=({pids}),'; echo ---; ss -Hxp 2>/dev/null | grep -E 'pid=({pids}),' | grep -c '@'")[1]
    unix, inet, abstract = (listening.split("---") + ["", ""])[:3]
    L.check("VOCO listens on no internet port", not inet.strip(), inet.strip()[:600])
    L.check("VOCO listens on no abstract socket, which a sandbox that shares the network could reach", "@" not in unix, unix.strip()[:1200])
    L.note("VOCO's listening sockets", unix.strip()[:1500] + f" | abstract ends among its connected sockets: {abstract.strip()}")

    names = L.me("busctl --user list --no-pager --no-legend 2>/dev/null | awk '{print $1, $2, $3}'")[1]
    mine = [l.split() for l in names.splitlines() if len(l.split()) >= 3 and l.split()[1] in fam]
    known = sorted(n for n, _, _ in mine if not n.startswith(":"))
    L.note("names VOCO's processes own on the session bus", f"{known} and {sum(n.startswith(':') for n, _, _ in mine)} connections")
    for name in known[:6]:
        L.me(f"busctl --user tree {name} --no-pager 2>&1 | head -40", quiet=False)
    L.me("busctl --user introspect com.sergiopesch.voco.Panel /com/sergiopesch/voco/Panel --no-pager 2>&1 | head -30", quiet=False)
    extra = [n for n in known if n != "com.sergiopesch.voco.Panel" and "StatusNotifierItem" not in n]
    L.note("names beyond the panel bridge and the tray", extra)
    mark("base ends")
