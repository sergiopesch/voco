"""Every network connection VOCO's processes make, measured three ways over mixed use (start, idle, dictations, the
popover): a firewall rule that logs each packet of VOCO's own control group, a capture of every name the computer
resolves, and strace on every socket VOCO's processes open. With update checks on, only GitHub's API may be reached;
with the switch off, nothing; the snap, which has no network access, nothing either."""
import json, re, time
import vmlib as L
from scenarios import security_base as B

AFTER = False
SLICE = "labsec.slice"
RULES = """table inet labsec {{
  chain out {{
    type filter hook output priority 0; policy accept;
    socket cgroupv2 level 4 "{cg}" oifname != "lo" counter log prefix "LABSEC-NET "
    socket cgroupv2 level 4 "{cg}" oifname "lo" meta l4proto {{ tcp, udp }} th dport 53 counter log prefix "LABSEC-DNS "
    socket cgroupv2 level 4 "{cg}" oifname "lo" counter
    meta skuid {uid} oifname != "lo" counter
  }}
}}
"""
SUMMARY = r'''
import collections, json, re, sys
socks, inet, unix, binds, refused, pids = collections.Counter(), collections.Counter(), collections.Counter(), [], collections.Counter(), set()
for line in open(sys.argv[1], errors="replace"):
    m = re.match(r"(\d+)\s+(socket|connect|bind)\((.*)$", line.rstrip())
    if not m: continue
    pid, call, rest = m.groups(); pids.add(pid)
    result = rest.rsplit(") = ", 1)[1] if ") = " in rest else ""
    if call == "socket":
        family = rest.split(",")[0]; socks[family + (" refused " + result.split()[1] if result.startswith("-1") else "")] += 1
        if result.startswith("-1"): refused[pid] += 1
        continue
    ip = re.search(r'sin6?_port=htons\((\d+)\).*?(?:inet_addr\("([^"]+)"\)|inet_pton\(AF_INET6, "([^"]+)")', rest)
    path = re.search(r'sun_path=(@?"[^"]*")', rest)
    if ip and call == "connect": inet[f"{ip[2] or ip[3]}:{ip[1]}"] += 1
    elif ip: binds.append(f"{ip[2] or ip[3]}:{ip[1]}")
    elif path and call == "connect": unix[path[1].replace('"', "")] += 1
names = {}
for line in open(sys.argv[2], errors="replace"):
    pid, _, comm = line.strip().partition(" ")
    if pid in pids: names[pid] = comm.strip()
print(json.dumps({"sockets": socks, "inet": inet, "unix": unix, "binds": binds[:20], "refused_by_process": {names.get(p, p): n for p, n in refused.items()},
                  "processes": sorted(set(names.values())), "lines": sum(1 for _ in open(sys.argv[1], errors="replace"))}))
'''


def firewall():
    """Counts and logs what leaves the computer from VOCO's control group. Returns whether the rule could be made."""
    uid = L.me("id -u")[1].strip()
    L.me(f"systemctl --user reset-failed labsec-hold 2>/dev/null; systemctl --user is-active -q labsec-hold || systemd-run --user --collect -q --slice={SLICE} --unit=labsec-hold sleep infinity"); time.sleep(1)
    cg = f"user.slice/user-{uid}.slice/user@{uid}.service/{SLICE}"
    rc, out = L.sh("command -v nft >/dev/null || exit 9; nft delete table inet labsec 2>/dev/null; nft -f - || exit 8; nft list table inet labsec | head -12; ls -d /sys/fs/cgroup/" + cg, stdin=RULES.format(cg=cg, uid=uid))
    L.log("firewall", rc, out[-900:])
    return rc == 0


def counters():
    out = L.sh("nft list table inet labsec 2>/dev/null")[1]
    return [int(x) for x in re.findall(r"counter packets (\d+)", out)]


STARTS = [0]
def start(strace=False):
    """VOCO as at login, but in the control group the firewall watches (the snap makes its own, so it is found by its user).
    Each start has a unit of its own, and what the one before left (clipboard helpers, which block SIGTERM) is killed."""
    L.quit_voco(); time.sleep(1); STARTS[0] += 1
    L.sh("pkill -KILL -x xclip; pkill -KILL -x wl-copy; pkill -KILL -x strace; true")
    L.me("systemctl --user reset-failed lab-voco 'labsec-voco*' 2>/dev/null; rm -f ~/labsec/strace.txt ~/labsec/ps.txt")
    exe = "snap run voco" if L.SNAP else "voco"
    if strace: exe = f"strace -f -qq -s 200 -e trace=socket,connect,bind -o /home/tester/labsec/strace.txt {exe}"
    rc, out = L.me(f"systemd-run --user --collect -q --slice={SLICE} --unit=labsec-voco{STARTS[0]} -p KillMode=process -E VOCO_PERFORMANCE_LOG=1 -- {exe}")
    pid = L.ready(120)
    L.log("VOCO", pid, "in", L.me(f"cat /proc/{pid}/cgroup 2>/dev/null")[1] if pid else f"? systemd-run said {rc} {out[-300:]}")
    return pid


def use(label, idle, clips):
    """Mixed use: idle, dictations into a terminal, the popover opened as a launcher click opens it, idle again."""
    B.mark(f"network {label}: use begins"); time.sleep(idle)
    if L.open_terminal():
        for ids in clips:
            got, ref, live = L.dictate(L.terminal_text, ids)
            L.check(f"network {label}: dictation arrives", live and L.good(ref, got), f"live={live} wer={L.wer(ref, got):.2f} got={got[:120]!r}")
        L.close_terminal()
    L.me(f"systemd-run --user --collect -q --slice={SLICE} --unit=labsec-launch -p KillMode=process -- gio launch {L.ENTRY}"); time.sleep(5)
    L.q.shot(f"network-{label}-popover"); L.q.chord("esc"); time.sleep(idle / 2)
    B.mark(f"network {label}: use ends")


def capture():
    """Records every DNS packet on the computer, so the addresses GitHub's own name was answered with are known."""
    L.sh("systemctl stop labsec-dns 2>/dev/null; systemctl reset-failed labsec-dns 2>/dev/null; systemd-run -q --collect --unit=labsec-dns bash -c \"exec tcpdump -i any -n -l 'port 53' > /root/labsec-dns.txt 2>&1\""); time.sleep(1)


def answered():
    """Every address that a question for api.github.com was answered with during the capture. Questions and answers are
    matched by their number: tcpdump repeats the name only in the question. Then the ones the computer gets now."""
    text = L.sh("cat /root/labsec-dns.txt", keep=200)[1]; ids, found = set(), set()
    for line in text.splitlines():
        q = re.search(r": (\d+)[+*%-]*(?: \[[^\]]*\])* (?:A|AAAA)\? api\.github\.com\.", line)
        if q: ids.add(q[1])
    for line in text.splitlines():
        a = re.search(r": (\d+)[*%|$-]* \d+/\d+/\d+ (.*)$", line)
        if a and a[1] in ids: found |= set(re.findall(r"\bA{1,4} ([0-9a-f.:]+)", a[2]))
    out = L.sh("for i in 1 2 3; do getent ahosts api.github.com; sleep 1; done | awk '{print $1}' | sort -u")[1]
    return found, found | set(out.split())


def phase(label, updates, idle, clips, fw):
    """One run of VOCO from start to quit, with update checks on or off. Returns the packets logged from its group."""
    L.seed_config({"automaticUpdateChecks": updates}); L.me(f"rm -f {L.CONFIG_DIR}/update-cache.json")
    since = L.sh("date '+%Y-%m-%d %H:%M:%S'")[1].strip(); before = counters()
    capture(); pid = start()
    if not L.check(f"network {label}: VOCO runs in the watched group", bool(pid), "without it this part says nothing"): return set(), False, ""
    use(label, idle, clips)
    cache = L.me(f"cat {L.CONFIG_DIR}/update-cache.json 2>/dev/null | head -c 300")[1]
    L.quit_voco(); time.sleep(2); L.sh("systemctl stop labsec-dns 2>/dev/null"); told, allowed = answered()
    after = counters(); delta = [a - b for a, b in zip(after, before)] if len(after) == len(before) else after
    log = L.sh(f"journalctl -k --no-pager -o cat --since '{since}' | grep -E 'LABSEC-(NET|DNS)' | tail -400", keep=200)[1]
    packets = set(re.findall(r"LABSEC-(NET|DNS) .*?DST=(\S+) .*?PROTO=(\S+) (?:.*?DPT=(\d+))?", log))
    dns = L.sh("grep -oE '(A|AAAA)\\? [^ ]+' /root/labsec-dns.txt | sort | uniq -c | sort -rn | head -30; grep -c . /root/labsec-dns.txt")[1]
    L.log(f"{label}: counters {before} -> {after}; packets {sorted(packets)}; api.github.com was answered with {sorted(told)}, now also {sorted(allowed - told)}\nnames asked on this computer meanwhile:\n{dns}\nupdate cache: {cache}")
    asked_github = "api.github.com" in dns
    if not fw:
        L.note(f"network {label}: no firewall rule for VOCO's group on this system", f"names asked: {dns[:300]}")
        return packets, asked_github, cache
    out = sorted(p for p in packets if p[0] == "NET"); strangers = [p for p in out if p[1] not in allowed or p[3] != "443"]
    if updates:
        L.check(f"network {label}: with update checks on, VOCO reaches GitHub's API and nothing else", bool(out) and not strangers,
                f"{delta[0]} packets left VOCO's group, to {sorted(set((p[1], p[3]) for p in out))}; not GitHub's API: {strangers}; DNS packets from its group: {delta[1]}; update cache: {cache[:120]}")
    else:
        L.check(f"network {label}: with update checks off, nothing leaves VOCO's processes", delta[0] == 0 and delta[1] == 0 and not out,
                f"{delta[0]} packets and {delta[1]} DNS questions from VOCO's group (its loopback packets: {delta[2]}; the person's other programs sent {delta[3]}); packets {sorted(packets)}")
        captured = "listening on" in L.sh("head -3 /root/labsec-dns.txt")[1]
        L.check(f"network {label}: with update checks off, nobody asks for GitHub's address", (not asked_github) if captured else None, dns[:400] if captured else "tcpdump didn't run")
        L.check(f"network {label}: with update checks off, no answer of GitHub's is saved", "latestRelease\":{" not in cache.replace(" ", ""), cache[:200] or "no cache file")
    return packets, asked_github, cache


def traced(label, updates):
    """VOCO under strace: every socket any of its processes opens, and every address one connects to."""
    L.seed_config({"automaticUpdateChecks": updates}); L.me(f"rm -f {L.CONFIG_DIR}/update-cache.json")
    capture(); pid = start(strace=True)
    if not pid: return L.check(f"network {label}: VOCO starts under strace", False, L.me("journalctl --user -u 'labsec-voco*' --no-pager | tail -8")[1])
    time.sleep(25)
    if L.open_terminal():
        got, ref, live = L.dictate(L.terminal_text, L.LONGER); L.check(f"network {label}: dictation arrives under strace", live and L.good(ref, got), f"wer={L.wer(ref, got):.2f}"); L.close_terminal()
    time.sleep(10); L.me("ps -eo pid=,comm= > ~/labsec/ps.txt"); L.quit_voco(); time.sleep(2); L.sh("systemctl stop labsec-dns 2>/dev/null"); told, allowed = answered()
    rc, out = L.py(SUMMARY, args="/home/tester/labsec/strace.txt /home/tester/labsec/ps.txt")
    d = B.last_json(out)
    if not d: return L.check(f"network {label}: strace's record reads", False, out[-600:])
    L.log(f"{label}: strace\n" + json.dumps(d, indent=1)[:5000])
    reached = sorted(d["inet"]); resolver = [a for a in reached if a.endswith(":53")]
    strangers = [a for a in reached if a not in resolver and (a.rsplit(":", 1)[0] not in allowed or a.rsplit(":", 1)[1] not in ("443", "0"))]
    by_resolved = [p for p in d["unix"] if "resolve" in p]
    if updates:
        L.check(f"network {label}: under strace, the only internet address VOCO connects to is GitHub's API", not strangers and not d["binds"],
                f"connects: {reached}; binds: {d['binds']}; through systemd-resolved: {by_resolved}; not GitHub's: {strangers}")
    else:
        L.check(f"network {label}: under strace with update checks off, no process of VOCO's connects anywhere or asks a name", not reached and not by_resolved and not d["binds"],
                f"connects: {reached}; binds: {d['binds']}; through systemd-resolved: {by_resolved}; sockets by family: {d['sockets']}")
    L.note(f"network {label}: sockets VOCO's processes opened, by family", f"{d['sockets']}; refused, by process: {d['refused_by_process']}; local services: {sorted(d['unix'])[:40]}")


def snap():
    """The snap has no network plug: nothing leaves it, and its own Python is refused a socket."""
    since = L.sh("date '+%Y-%m-%d %H:%M:%S'")[1].strip()
    L.sh("snap connections voco", quiet=False)
    rc, out = L.me("snap run --shell voco -c 'python3 -c \"import socket; socket.create_connection((\\\"1.1.1.1\\\", 443), 4); print(\\\"CONNECTED\\\")\"' 2>&1 | tail -2")
    L.check("network snap: a program inside the snap's confinement can't open a connection", "CONNECTED" not in out and ("Permission" in out or "denied" in out.lower()), out[-300:])
    plugs = L.sh("snap connections voco | awk 'NR>1 {print $1}' | sort -u | tr '\\n' ' '")[1]
    L.check("network snap: the snap plugs neither network nor home", not re.search(r"\b(network|network-bind|home)\b", plugs), plugs)
    L.me(f"rm -f {L.CONFIG_DIR}/update-cache.json"); pid = start(); use("snap", 30, [L.SHORT, L.LONGER]); L.quit_voco(); time.sleep(2)
    denied = L.sh(f"journalctl -k --no-pager -o cat --since '{since}' | grep -E 'apparmor=.DENIED.*snap\\.voco' | sed -E 's/.*operation=\"([^\"]+)\".*(family=\"[^\"]+\"|name=\"[^\"]+\").*/\\1 \\2/' | cut -c1-160 | sort | uniq -c | sort -rn | head -30")[1]
    net = [l for l in denied.splitlines() if 'family="inet' in l]
    L.note("network snap: what confinement refused the snap during the session", denied[:1500] or "nothing")
    L.note("network snap: internet sockets the snap tried to open and was refused", "\n".join(net) or "none")
    L.check("network snap: no update answer is saved", L.me(f"test -e {L.CONFIG_DIR}/update-cache.json")[0] != 0, L.me(f"ls -la {L.CONFIG_DIR}")[1][-400:])


def run(P):
    B.watch(); B.mark("network begins")
    try:
        if L.SNAP: snap()
        else:
            fw = firewall()
            phase("on", True, P.get("idle", 50), [L.SHORT, L.LONGER], fw)
            phase("off", False, P.get("idle", 50), [L.SHORT, ["1919-142785-0000"]], fw)
            traced("traced-off", False)
            if P.get("traced_on", True): traced("traced-on", True)
    finally:
        L.sh("nft delete table inet labsec 2>/dev/null; systemctl stop labsec-dns 2>/dev/null; true"); L.quit_voco(); L.sh("pkill -KILL -x xclip; pkill -KILL -x strace; true"); L.me("systemctl --user stop labsec-hold 2>/dev/null; true")
        L.seed_config(); L.me(f"rm -f {L.CONFIG_DIR}/update-cache.json"); L.start_voco()
        L.check("network: VOCO runs again as before", bool(L.ready(120)), L.voco_log(6)); time.sleep(5)
    B.mark("network ends")
