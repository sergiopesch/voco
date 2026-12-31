"""Checks the lab before a push: every Python file compiles and names only what exists, and every run file
names real distributions, desktops and scenarios. A mistake here would cost half an hour of a computer's time."""
import ast, json, subprocess, sys
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent; bad = []
DISTROS = {"ubuntu2404", "ubuntu2604", "debian13", "fedora44"}
DESKTOPS = {"gnome", "xfce", "mate", "cinnamon", "cinnamon-wayland", "kde", "sway", "hyprland"}
PACKAGES = {"branch", "released", "snap-store", "snap-branch", "none"}
KEYS = {"name", "distro", "session", "desktop", "package", "setup", "scenarios", "params", "minutes", "cpus", "ram", "disk", "packages", "log", "build", "cpu"}
for path in sorted(LAB.rglob("*.py")):
    try: compile(path.read_text(), str(path), "exec")
    except SyntaxError as e: bad.append(f"{path}:{e.lineno}: {e.msg}")
flakes = subprocess.run([sys.executable, "-m", "pyflakes", *map(str, sorted(LAB.rglob("*.py")))], capture_output=True, text=True)
if "No module named pyflakes" in flakes.stderr: print("lint: pyflakes isn't installed (pip install pyflakes); undefined names go unchecked", file=sys.stderr)
bad += [l for l in flakes.stdout.splitlines() if "undefined name" in l or "invalid syntax" in l or "referenced before assignment" in l]
for path in sorted((LAB / "scenarios").glob("*.py")):
    try: tree = ast.parse(path.read_text())
    except SyntaxError: continue
    if not any(isinstance(n, ast.FunctionDef) and n.name == "run" and len(n.args.args) == 1 for n in tree.body): bad.append(f"{path}: a scenario needs def run(P)")
for path in sorted((LAB / "runs").glob("*.json")):
    try: run = json.loads(path.read_text())
    except ValueError as e: bad.append(f"{path}: {e}"); continue
    if not isinstance(run.get("vms"), list) or not run["vms"]: bad.append(f"{path}: needs a list of vms"); continue
    if not run.get("about"): bad.append(f"{path}: say in 'about' what the run is for")
    for vm in run["vms"]:
        vm = {**run.get("defaults", {}), **vm}; where = f"{path}: {vm.get('name')}"
        if not vm.get("name"): bad.append(f"{where}: needs a name")
        if vm.get("distro") not in DISTROS: bad.append(f"{where}: distro must be one of {sorted(DISTROS)}")
        if vm.get("desktop", "gnome") not in DESKTOPS: bad.append(f"{where}: desktop must be one of {sorted(DESKTOPS)}")
        if vm.get("session", "wayland") not in ("wayland", "x11"): bad.append(f"{where}: session is wayland or x11")
        if vm.get("package", "branch") not in PACKAGES: bad.append(f"{where}: package must be one of {sorted(PACKAGES)}")
        if set(vm) - KEYS: bad.append(f"{where}: unknown keys {sorted(set(vm) - KEYS)}")
        for s in vm.get("scenarios", []):
            if not (LAB / "scenarios" / f"{s}.py").exists(): bad.append(f"{where}: no scenario lab/scenarios/{s}.py")
        if len(json.dumps(vm)) > 6000: bad.append(f"{where}: too large for a job's matrix")
print("\n".join(bad) or "lint: the lab is consistent"); sys.exit(bool(bad))
