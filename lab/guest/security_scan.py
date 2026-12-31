"""security_scan.py: searches the computer's writable places for words, as root. The words come on standard input
as JSON ({"groups": {name: [regex, ...]}, "roots": [...], "cores": true}) and are never written to a file here.
Prints JSON: every file that holds a match, the journal's matches, and what each core dump holds."""
import json, os, re, stat, subprocess, sys, time

ask = json.load(sys.stdin)
GROUPS = {name: re.compile("|".join(f"(?:{p})" for p in pats).encode(), re.I) for name, pats in ask["groups"].items()}
ROOTS = ask.get("roots") or ["/home", "/root", "/tmp", "/var", "/run", "/dev/shm", "/etc", "/opt", "/srv", "/usr/local", "/mnt", "/media"]
SKIP = tuple(ask.get("skip") or ["/proc", "/sys", "/var/lib/snapd", "/var/lib/flatpak", "/var/lib/dpkg", "/var/lib/rpm", "/var/cache", "/var/lib/apt", "/var/lib/dnf", "/var/lib/PackageKit",
        "/run/snapd", "/var/lib/systemd/coredump", "/var/lib/docker", "/var/lib/selinux", "/var/lib/texmf", "/home/tester/snap/firefox", "/var/lib/swcatalog", "/var/lib/app-info", "/run/udev", "/run/credentials"])
LIMIT, CHUNK, OVER = 400 << 20, 8 << 20, 512
out = {"files": [], "skipped": [], "errors": 0, "scanned": 0, "bytes": 0, "cores": [], "journal": {}}


def search(stream, limit=None):
    """Counts each group's matches in a stream of bytes, with one example of the text around a match."""
    found, tail, total = {}, b"", 0
    while True:
        block = stream.read(CHUNK)
        if not block: break
        total += len(block); data = tail + block
        for name, rx in GROUPS.items():
            for m in rx.finditer(data):
                if m.end() <= len(tail): continue   # counted with the block before
                hit = found.setdefault(name, {"count": 0, "example": ""})
                hit["count"] += 1
                if not hit["example"]: hit["example"] = data[max(0, m.start() - 50):m.end() + 50].decode("utf-8", "replace")
        tail = data[-OVER:]
        if limit and total > limit: break
    return found, total


def walk(root):
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if not os.path.join(folder, d).startswith(SKIP) and not (folder.startswith("/run/user/") and d in ("gvfs", "doc"))]
        for name in files:
            path = os.path.join(folder, name)
            try:
                st = os.lstat(path)
                if not stat.S_ISREG(st.st_mode): continue
                if st.st_size > LIMIT: out["skipped"].append(f"{path} ({st.st_size >> 20} MB)"); continue
                if st.st_size == 0: continue
                with open(path, "rb") as f: found, total = search(f)
                out["scanned"] += 1; out["bytes"] += total
                if found: out["files"].append({"path": path, "uid": st.st_uid, "mode": oct(stat.S_IMODE(st.st_mode)), "size": st.st_size, "age": round(time.time() - st.st_mtime), "found": found})
            except OSError: out["errors"] += 1


for root in ROOTS:
    if os.path.isdir(root): walk(root)

# The journal keeps long fields compressed, so it is read as text too.
try:
    p = subprocess.Popen(["journalctl", "--no-pager", "-o", "short", "-a"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out["journal"], out["journal_bytes"] = search(p.stdout); p.wait()
except OSError as e: out["journal"] = {"error": repr(e)}

if ask.get("cores"):
    folder = "/var/lib/systemd/coredump"
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        path = os.path.join(folder, name); st = os.stat(path)
        info = {"file": name, "MB": st.st_size >> 20, "mode": oct(stat.S_IMODE(st.st_mode)), "uid": st.st_uid, "age": round(time.time() - st.st_mtime)}
        try: info["acl"] = [l for l in subprocess.run(["getfacl", "-p", path], capture_output=True, text=True).stdout.split() if l.startswith("user:") and not l.startswith("user::")]
        except OSError: pass
        tool = {"zst": ["zstd", "-dc"], "lz4": ["lz4", "-dc"], "xz": ["xz", "-dc"]}.get(name.rsplit(".", 1)[-1])
        try:
            if tool:
                p = subprocess.Popen(tool + [path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                info["found"], info["raw_MB"] = search(p.stdout); info["raw_MB"] >>= 20; p.wait(); info["decoder"] = p.returncode
            else:
                with open(path, "rb") as f: info["found"], info["raw_MB"] = search(f); info["raw_MB"] >>= 20
        except OSError as e: info["error"] = repr(e)
        out["cores"].append(info)
    for other in ("/var/crash", "/var/spool/abrt", "/var/lib/apport/coredump"):
        if os.path.isdir(other): out.setdefault("other_crash_folders", {})[other] = os.listdir(other)[:20]
print(json.dumps(out))
