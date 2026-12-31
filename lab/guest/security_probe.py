"""security_probe.py: VOCO runs this in place of its speech worker (VOCO_STREAM_WORKER), so it starts exactly as the
worker does. It writes down what a program in the worker's place holds and what it is refused, then ends."""
import ctypes, errno, json, os, socket, stat, subprocess, sys, time

out = {"argv": sys.argv, "env": sorted(os.environ), "pid": os.getpid(), "parent": os.getppid(),
       "flags": {"ignore_environment": sys.flags.ignore_environment, "no_user_site": sys.flags.no_user_site, "dont_write_bytecode": sys.flags.dont_write_bytecode}}
out["status"] = {k: v.strip() for k, _, v in (l.partition(":") for l in open("/proc/self/status")) if k in ("Seccomp", "NoNewPrivs", "Seccomp_filters", "Uid", "CapEff")}
out["fds"] = {}
for fd in os.listdir("/proc/self/fd"):
    try: out["fds"][fd] = os.readlink(f"/proc/self/fd/{fd}")
    except OSError: pass
libc = ctypes.CDLL(None, use_errno=True)


def raw(nr, *a):
    r = libc.syscall(ctypes.c_long(nr), *a)
    if r < 0: raise OSError(ctypes.get_errno(), "refused")
    return r


def attempt(name, f):
    try:
        r = f(); out[name] = "ALLOWED" + (f": {r}" if r not in (None, 0) else "")
    except OSError as e: out[name] = "refused: " + errno.errorcode.get(e.errno, str(e.errno))
    except Exception as e: out[name] = f"error: {e!r}"[:160]


for family in ("AF_INET", "AF_INET6", "AF_UNIX", "AF_NETLINK", "AF_PACKET"):
    for kind in ("SOCK_STREAM", "SOCK_DGRAM"):
        attempt(f"socket {family} {kind}", lambda: socket.socket(getattr(socket, family), getattr(socket, kind)).close())
attempt("socketpair", lambda: [s.close() for s in socket.socketpair()] and None)
attempt("io_uring_setup", lambda: raw(425, ctypes.c_uint(4), ctypes.byref(ctypes.create_string_buffer(120))))
child = "import socket\ntry:\n    socket.socket(); print('ALLOWED')\nexcept OSError as e: print('refused', e.errno)"
try: out["socket in a program it starts"] = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True, timeout=30).stdout.strip()
except Exception as e: out["socket in a program it starts"] = repr(e)[:120]
try: out["getent hosts api.github.com"] = subprocess.run(["getent", "hosts", "api.github.com"], capture_output=True, text=True, timeout=30).returncode
except Exception as e: out["getent hosts api.github.com"] = repr(e)[:120]
# Not promised (docs/security: the filter doesn't contain a worker that something has taken over), written down
# to say where the edge is.
attempt("open /dev/uinput", lambda: os.close(os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)))
attempt("write a file in the home folder", lambda: os.close(os.open(os.path.expanduser("~/labsec/probe.touch"), os.O_WRONLY | os.O_CREAT, 0o600)))


def take_parent_sockets():
    """pidfd_getfd on VOCO itself: a socket without socket(2), where the kernel allows one process of a user to trace another."""
    parent = os.getppid(); pidfd = raw(434, ctypes.c_int(parent), ctypes.c_uint(0)); got, first = [], None
    for n in sorted(int(x) for x in os.listdir(f"/proc/{parent}/fd")):
        try: fd = raw(438, ctypes.c_int(pidfd), ctypes.c_int(n), ctypes.c_uint(0))
        except OSError as e:
            first = first or e; continue
        try:
            if stat.S_ISSOCK(os.fstat(fd).st_mode):
                s = socket.socket(fileno=os.dup(fd))
                try: peer = s.getpeername()
                except OSError: peer = "?"
                got.append(f"{n} {s.family.name} {peer!r}"); s.close()
        finally: os.close(fd)
    if not got and first: raise first
    return got[:12]


attempt("take VOCO's own sockets (pidfd_getfd)", take_parent_sockets)
try: out["ptrace_scope"] = open("/proc/sys/kernel/yama/ptrace_scope").read().strip()
except OSError: out["ptrace_scope"] = "no yama"
target = os.path.expanduser("~/labsec/probe.json")
with open(target + ".tmp", "w") as f: json.dump(out, f)
os.replace(target + ".tmp", target)
time.sleep(2)
