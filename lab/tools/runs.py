"""Follows the computers a push started, and brings their logs and screenshots here.

  python3 lab/tools/runs.py wait COMMIT [SECONDS]   waits (540 s at most by default) for the run of that pushed commit;
                                                    exit 0 when it has ended, 3 while it still runs: call it again
  python3 lab/tools/runs.py fetch COMMIT|RUN DIR    writes each job's log to DIR/<job>.log and its screenshots to
                                                    DIR/<job>/<name>.jpg, and prints each computer's summary
  python3 lab/tools/runs.py status COMMIT|RUN       one line for each job
"""
import base64, json, re, subprocess, sys, time
from pathlib import Path

REPO = "sergiopesch/voco"
def api(path, raw=False):
    p = subprocess.run(["gh", "api", f"repos/{REPO}/{path}"], capture_output=True, text=True, errors="replace")
    if p.returncode: return None
    return p.stdout if raw else json.loads(p.stdout)


def find(ref):
    """The lab's run for a pushed commit, or a run by its number."""
    if ref.isdigit() and len(ref) < 20: return api(f"actions/runs/{ref}")
    full = subprocess.run(["git", "rev-parse", "--verify", "-q", ref + "^{commit}"], capture_output=True, text=True).stdout.strip()
    ref = full or ref   # the API wants all forty characters
    runs = (api(f"actions/runs?head_sha={ref}&per_page=30") or {}).get("workflow_runs", [])
    runs = [r for r in runs if r["name"] == "Distribution lab"]
    return max(runs, key=lambda r: r["run_number"]) if runs else None


def jobs(run):
    out, page = [], 1
    while True:
        got = (api(f"actions/runs/{run['id']}/jobs?per_page=100&page={page}") or {}).get("jobs", [])
        out += got; page += 1
        if len(got) < 100: return out


def show(run):
    print(f"run {run['id']} {run['status']} {run['conclusion'] or ''} {run['html_url']}")
    for j in jobs(run): print(f"  {j['status']:11} {j['conclusion'] or '-':9} {j['id']} {j['name']}")


def slug(name): return re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-")
def fetch(run, folder):
    folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
    for j in jobs(run):
        if j["status"] != "completed" or j["name"] == "plan": continue
        text = api(f"actions/jobs/{j['id']}/logs", raw=True)
        if text is None: print(f"-- {j['name']}: no log yet"); continue
        name, lines, shots = slug(j["name"]), [], 0
        for line in text.splitlines():
            line = re.sub(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ", "", line)
            if m := re.match(r"SHOT (\S+) (\S+)$", line):
                (folder / name).mkdir(exist_ok=True); shot = folder / name / f"{m[1]}.jpg"
                try: shot.write_bytes(base64.b64decode(m[2])); line = f"SHOT {m[1]} -> {shot}"; shots += 1
                except ValueError: line = f"SHOT {m[1]} (unreadable)"
            lines.append(line)
        (folder / f"{name}.log").write_text("\n".join(lines) + "\n")
        print(f"\n-- {j['name']}: {j['conclusion']}; {folder / (name + '.log')} ({len(lines)} lines, {shots} screenshots)")
        start = max((i for i, l in enumerate(lines) if l.startswith("==== SUMMARY")), default=None)
        if start is not None: print("\n".join(l[:600] for l in lines[start:start + 400] if not l.startswith("##[")))
        elif j["name"].startswith("package"): print("\n".join(lines[-12:])[:3000])
        else: print("  no summary: the job ended early. Its last lines:\n" + "\n".join(lines[-25:])[:5000])


if len(sys.argv) < 3: sys.exit(__doc__)
cmd, ref = sys.argv[1:3]
if cmd == "wait":
    end = time.monotonic() + float(sys.argv[3] if len(sys.argv) > 3 else 540); run = None
    while time.monotonic() < end:
        run = find(ref)
        if run and run["status"] == "completed": break
        time.sleep(30)
    if not run: sys.exit(f"no Distribution lab run for {ref} yet (did the push change a file in lab/runs?)")
    show(run); sys.exit(0 if run["status"] == "completed" else 3)
run = find(ref)
if not run: sys.exit(f"no Distribution lab run for {ref}")
if cmd == "status": show(run)
elif cmd == "fetch": show(run); fetch(run, sys.argv[3])
else: sys.exit(__doc__)
