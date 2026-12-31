"""The plan job: which computers this push asks for, and which packages must be built for them first.
A run file is lab/runs/<name>.json: {"about": "...", "build": "<commit, optional>", "defaults": {...}, "vms": [{...}]}."""
import hashlib, json, os, subprocess, sys, urllib.request

REPO, SHA, BEFORE = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"], os.environ.get("BEFORE", "")
def git(*a): return subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout
def api(path):
    r = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{path}", headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json", "User-Agent": "voco-lab"})
    return json.load(urllib.request.urlopen(r, timeout=60))


def product_key(ref):
    """Names the product's source at a commit: everything but the lab and the workflows."""
    lines = [l for l in git("ls-tree", "-r", ref).splitlines() if not l.split("\t", 1)[1].startswith(("lab/", ".github/"))]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def artifact_run(name):
    """The run that holds a package built earlier from the same source, if its artifact is still there."""
    for a in api(f"actions/artifacts?name={name}&per_page=20")["artifacts"]:
        if not a["expired"]: return str(a["workflow_run"]["id"])
    return ""


try: changed = git("diff", "--name-only", "--diff-filter=AM", BEFORE, SHA, "--", "lab/runs").split()
except subprocess.CalledProcessError: changed = git("diff", "--name-only", "--diff-filter=AM", f"{SHA}~1", SHA, "--", "lab/runs").split()
matrix, builds, seen = [], {}, {}
for path in sorted(p for p in changed if p.endswith(".json")):
    run = json.load(open(path)); stem = os.path.basename(path)[:-5]
    for vm in run["vms"]:
        vm = {**run.get("defaults", {}), **vm}; vm["name"] = f"{stem} / {vm['name']}"
        vm["timeout"] = int(vm.get("minutes", 75)) + 50; vm["artifact"] = vm["artifact_run"] = ""
        flavor = vm.get("package", "branch")
        if flavor in ("branch", "snap-branch"):
            ref = git("rev-parse", vm.get("build") or run.get("build") or SHA).strip(); key = product_key(ref)
            kind = "snap" if flavor == "snap-branch" else "rpm" if vm["distro"].startswith("fedora") else "deb"
            vm["artifact"] = f"voco-lab-{kind}-{key}"; vm["build_commit"] = ref
            if vm["artifact"] not in seen: seen[vm["artifact"]] = artifact_run(vm["artifact"])
            vm["artifact_run"] = seen[vm["artifact"]]
            if not vm["artifact_run"]:
                b = builds.setdefault(key, {"key": key, "ref": ref, "snap": False}); b["snap"] = b["snap"] or kind == "snap"
        matrix.append(vm)
print(json.dumps(matrix, indent=1), file=sys.stderr); print("builds", json.dumps(list(builds.values())), file=sys.stderr)
with open(os.environ["GITHUB_OUTPUT"], "a") as f:
    f.write(f"matrix={json.dumps(matrix)}\nbuilds={json.dumps(list(builds.values()))}\n")
