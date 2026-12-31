"""The speech worker's confinement, measured on the running worker and from its own place: seccomp and no-new-privileges
on every thread, no descriptor beyond its pipes, only the variables it reads, and every socket, socket pair and io_uring
refused, also in a program it starts. Then where that ends: what a program in the worker's place could still do."""
import json, re, time
import vmlib as L
from scenarios import security_base as B

ALLOWED = {"HOME", "XDG_STATE_HOME", "LANG", "LC_ALL", "LC_CTYPE", "NEMO_SPEECH_CPU_THREADS", "VOCO_NEMOTRON_CONTEXT", "VOCO_NEMOTRON_MODEL",
           "VOCO_NEMO_BACKEND", "VOCO_PERFORMANCE_LOG", "VOCO_SILENCE_GATE"}
# The snap's wrapper adds its library path, and Python sets nothing else.
SNAP_ADDS = {"LD_LIBRARY_PATH"}
TAKE = "take VOCO's own sockets (pidfd_getfd)"


def running_worker():
    L.ready(90)
    pid = next((p for p, n in B.family().items() if n == "worker"), None)
    if not pid: return L.check("a speech worker runs", False, str(B.family()))
    rc, out = L.sh(f"""cd /proc/{pid} || exit 1
echo CMD $(tr '\\0' ' ' < cmdline)
for t in task/*; do echo THREAD $(grep -E '^(Seccomp|NoNewPrivs|Seccomp_filters):' $t/status | tr -s '\\t\\n' ' '); done
echo ENV $(tr '\\0' '\\n' < environ | cut -d= -f1 | sort | tr '\\n' ' ')
for f in fd/*; do echo FD $(basename $f) $(readlink $f); done
echo NS $(for n in net pid mnt user ipc; do readlink ns/$n; done | tr '\\n' ' ')
echo PARENTNS $(for n in net pid mnt user ipc; do readlink /proc/$(awk '{{print $4}}' stat)/ns/$n; done | tr '\\n' ' ')
echo UID $(grep -E '^(Uid|Gid|Groups|CapEff):' status | tr -s '\\t\\n' ' ')
echo CGROUP $(cat cgroup)""")
    L.log(f"worker {pid}\n{out}")
    threads = re.findall(r"^THREAD (.*)$", out, re.M)
    bad = [t for t in threads if "Seccomp: 2" not in t or "NoNewPrivs: 1" not in t]
    L.check("every thread of the worker runs under a seccomp filter with no new privileges", bool(threads) and not bad, f"{len(threads)} threads; not so: {bad[:4]}; one: {threads[:1]}")
    env = set((re.search(r"^ENV (.*)$", out, re.M) or [None, ""])[1].split())
    extra = env - ALLOWED - (SNAP_ADDS if L.SNAP else set())
    L.check("the worker has only the variables it reads", bool(env) and not extra, f"has {sorted(env)}; beyond the list: {sorted(extra)}")
    fds = dict(re.findall(r"^FD (\d+) (.*)$", out, re.M))
    sockets = {n: t for n, t in fds.items() if t.startswith("socket:") and t != fds.get("2")}   # its standard output points at standard error, by design
    odd = {n: t for n, t in fds.items() if int(n) > 2 and not t.startswith(("/usr/", "/snap/", "anon_inode:", "/dev/null", "/dev/urandom", "pipe:")) and "/voco/" not in t}
    L.check("the worker holds no socket beyond VOCO's standard error", len(fds) >= 3 and not sockets, f"sockets: {sockets}; 0-2: {[fds.get(str(i)) for i in range(3)]}")
    L.note("the worker's other descriptors", f"{len(fds)} in all; outside the system's and VOCO's own files: {odd}")
    cmd = (re.search(r"^CMD (.*)$", out, re.M) or [None, ""])[1]
    L.check("the worker's Python ignores the environment and the user's packages", " -E " in f" {cmd} " and " -s " in f" {cmd} " and " -B " in f" {cmd} ", cmd)
    L.note("the worker's namespaces are VOCO's own", str(re.findall(r"^(?:NS|PARENTNS) .*$", out, re.M)))
    return pid


def in_its_place():
    """VOCO starts the lab's probe as its worker, so the probe gets exactly what the worker gets."""
    if L.SNAP: return L.note("the probe in the worker's place", "not tried: the snap names its own worker, and reads no file of the home folder")
    L.me("rm -f ~/labsec/probe.json ~/labsec/probe.touch"); L.quit_voco(); time.sleep(1)
    L.me("systemctl --user reset-failed lab-voco 2>/dev/null; systemctl --user stop lab-voco 2>/dev/null")
    L.me(f"systemd-run --user --collect -q --unit=labsec-probe -E VOCO_PERFORMANCE_LOG=1 -E VOCO_STREAM_WORKER={B.G}/security_probe.py -- voco")
    got = L.wait("the probe", lambda: L.me("test -s ~/labsec/probe.json")[0] == 0, 60)
    time.sleep(2); raw = L.me("cat ~/labsec/probe.json")[1]
    L.me("systemctl --user stop labsec-probe 2>/dev/null; pkill -x voco; true"); time.sleep(2)
    try: d = json.loads(raw)
    except ValueError: d = None
    if not got or not d:
        return L.check("VOCO started the probe as its worker", False, raw[:400] + " | " + L.voco_log(15))
    L.log("probe\n" + json.dumps(d, indent=1)[:6000])
    st = d.get("status", {})
    L.check("in the worker's place: seccomp filter and no new privileges", st.get("Seccomp") == "2" and st.get("NoNewPrivs") == "1", str(st))
    tried = {k: v for k, v in d.items() if k.startswith("socket AF_") or k in ("socketpair", "io_uring_setup")}
    opened = {k: v for k, v in tried.items() if v != "refused: EACCES"}
    L.check("in the worker's place: every socket, socket pair and io_uring is refused with permission denied", len(tried) == 12 and not opened, f"{len(tried)} tried; not refused so: {opened}")
    child = d.get("socket in a program it starts", "")
    L.check("a program the worker starts is refused a socket too", child.startswith("refused 13"), child)
    L.check("no name is resolved from the worker's place", d.get("getent hosts api.github.com") not in (0, "0"), str(d.get("getent hosts api.github.com")))
    fds = d.get("fds", {}); beyond = {n: t for n, t in fds.items() if int(n) > 2 and not t.startswith("/proc/")}
    L.check("the probe inherited nothing beyond its three standard streams", not beyond, f"{fds}")
    extra = set(d.get("env", [])) - ALLOWED
    L.check("the probe got only the worker's variables", not extra, f"{d.get('env')}")
    fl = d.get("flags", {})
    L.check("Python started with -E -s -B", fl.get("ignore_environment") == 1 and fl.get("no_user_site") == 1 and fl.get("dont_write_bytecode") == 1, str(fl))
    # Not promised: docs/security says the filter doesn't contain a worker that something has taken over.
    L.note("the edge, as documented: a program in the worker's place still",
           f"opens /dev/uinput: {d.get('open /dev/uinput')}; writes in the home folder: {d.get('write a file in the home folder')}; "
           f"takes VOCO's own sockets with pidfd_getfd: {d.get(TAKE)} (ptrace_scope {d.get('ptrace_scope')})")


def run(P):
    B.watch(); B.mark("worker begins")
    running_worker()
    try: in_its_place()
    finally:
        if not L.voco_pid(): L.start_voco()
        L.check("VOCO runs again with its own worker", bool(L.ready(120)), L.voco_log(8)); time.sleep(5)
    B.mark("worker ends")
