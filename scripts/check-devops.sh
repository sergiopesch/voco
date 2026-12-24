#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "${ROOT_DIR}"

for command in git node npm python3; do
  if ! command -v "${command}" >/dev/null 2>&1; then
    echo "Required DevOps preflight command is unavailable: ${command}" >&2
    exit 1
  fi
done

npm run verify:versions

node --input-type=module - <<'JS'
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import path from 'node:path';
const root = createRequire(path.resolve('package.json'));
const desktop = createRequire(path.resolve('apps/desktop/package.json'));
assert.equal(root.resolve('vite'), desktop.resolve('vite'),
  'Root renderer fixtures and the desktop must resolve the same Vite build');
console.log('Renderer fixtures and desktop share the Vite build tool.');
JS

PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-check-shell-syntax.py

# Every tracked shell script, including the extensionless installer and IBus launcher.
git ls-files -z -- install packaging/ibus/voco-ibus-engine '*.sh' \
  | xargs -0 bash scripts/check-shell-syntax.sh

# Every desktop test sandbox starts from the same namespaces, private mounts and
# cleared session variables; a suite's own arguments only follow them.
(
  bwrap() { printf '%s\n' "$@"; }
  source scripts/lib/test-sandbox.sh
  voco_bwrap /fixture --ro-bind /deps /tmp/deps --setenv SUITE 1 -- run --inside
) | PYTHONDONTWRITEBYTECODE=1 python3 -c '
import sys
expected = """--die-with-parent --new-session --unshare-ipc --unshare-net --unshare-pid --unshare-uts
  --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --tmpfs /run/user --tmpfs /run/dbus --bind /fixture /fixture
  --setenv HOME /fixture/home --setenv XDG_RUNTIME_DIR /fixture/runtime --setenv XDG_CONFIG_HOME /fixture/config
  --setenv XDG_CACHE_HOME /fixture/cache --setenv XDG_DATA_HOME /fixture/data --setenv XDG_STATE_HOME /fixture/state
  --unsetenv DISPLAY --unsetenv WAYLAND_DISPLAY --unsetenv XAUTHORITY --unsetenv DBUS_SESSION_BUS_ADDRESS
  --unsetenv DBUS_SYSTEM_BUS_ADDRESS --unsetenv AT_SPI_BUS_ADDRESS --unsetenv IBUS_ADDRESS --unsetenv PULSE_SERVER
  --unsetenv PYTHONOPTIMIZE --ro-bind /deps /tmp/deps --setenv SUITE 1 run --inside""".split()
if sys.stdin.read().split() != expected:
    raise SystemExit("scripts/lib/test-sandbox.sh no longer builds the isolated desktop sandbox")
print("Desktop test sandboxes are isolated.")
'

# The installer embeds the shared install steps and its UI byte for byte.
python3 scripts/sync-installer-ui.py --check

bash scripts/test-verify-release.sh

PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-install-presentation.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-install-performance.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-install-launch.py
PYTHONDONTWRITEBYTECODE=1 python3 scripts/test-install-journey.py

# Every tracked Node script; node --check reads only its first argument.
git ls-files -z -- '*.mjs' '*.cjs' | xargs -0 -n1 node --check --

PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'
import ast
import subprocess

tracked = subprocess.run(
    ["git", "ls-files", "-z", "--", "*.py"],
    check=True, capture_output=True, text=True,
).stdout.split("\0")
paths = [path for path in tracked if path]
for path in paths:
    with open(path, encoding="utf-8") as source:
        ast.parse(source.read(), filename=path)
print(f"Python syntax is valid in {len(paths)} tracked files.")
PY

PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'
import json
import os
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

metainfo_path = Path("packaging/tauri/com.sergiopesch.voco.metainfo.xml")
metadata = ET.parse(metainfo_path).getroot()
if metadata.findtext("id") != "com.sergiopesch.voco":
    raise SystemExit(f"Unexpected AppStream component ID in {metainfo_path}")
launchables = [
    node.text
    for node in metadata.findall("launchable")
    if node.attrib.get("type") == "desktop-id"
]
if launchables != ["VOCO.desktop"]:
    raise SystemExit(f"Unexpected desktop launchable in {metainfo_path}: {launchables!r}")

desktop_path = Path("packaging/tauri/VOCO.desktop")
desktop_fields = {}
for raw_line in desktop_path.read_text().splitlines():
    if not raw_line or raw_line.startswith("["):
        continue
    key, separator, value = raw_line.partition("=")
    if not separator:
        raise SystemExit(f"Malformed Tauri desktop entry line: {raw_line!r}")
    desktop_fields[key] = value
expected_desktop_fields = {
    "Type": "Application",
    "Name": "VOCO",
    # KDE Plasma 6.3 to 6.5 match a program to its entry by this path, and
    # only then tell it which modifiers are held (kwin_keystate.rs). The
    # snap's entry, which snapcraft writes, runs `voco`.
    "Exec": "/usr/bin/voco",
    # And which window has the keys (focused_window.rs).
    "X-KDE-Wayland-Interfaces": "org_kde_kwin_keystate,org_kde_plasma_window_management",
    "Icon": "voco",
    "Terminal": "false",
    # Tray first: VOCO can't complete a launcher's startup sequence (AGENTS.md).
    "StartupNotify": "false",
}
for field, expected_value in expected_desktop_fields.items():
    if desktop_fields.get(field) != expected_value:
        raise SystemExit(
            f"Unexpected Tauri desktop entry {field}: {desktop_fields.get(field)!r}"
        )

component_path = Path("packaging/ibus/voco.xml")
component = ET.parse(component_path).getroot()
expected = {
    "name": "org.freedesktop.IBus.Voco",
    "exec": "/usr/libexec/voco-ibus-engine",
    "engines/engine/name": "voco",
    "engines/engine/rank": "0",
}
for field, value in expected.items():
    actual = component.findtext(field)
    if actual != value:
        raise SystemExit(f"Unexpected IBus component {field}: {actual!r}")

launcher = Path("packaging/ibus/voco-ibus-engine")
if not os.access(launcher, os.X_OK):
    raise SystemExit("IBus launcher must be executable")
# The engine sees every key of IBus's clients: it starts as the speech worker
# does, without PYTHON* variables or the user's site-packages, and never with
# -I, which drops the script's folder and with it the engine's own modules.
command = [line for line in launcher.read_text().splitlines() if line.startswith("exec ")]
if command != ['exec /usr/bin/python3 -E -s -B -u /usr/lib/voco/ibus/voco_ibus_engine.py --ibus "$@"']:
    raise SystemExit(f"IBus launcher must start the engine with -E -s -B: {command!r}")

config = json.loads(Path("apps/desktop/src-tauri/tauri.conf.json").read_text())
if config["bundle"].get("targets") != ["deb"]:
    raise SystemExit("Default Tauri bundle targets must remain Debian-only")
# VOCO builds only for Linux, so the icons folder holds just the bundle's PNGs.
icons = {Path(path).name for path in subprocess.run(
    ["git", "ls-files", "apps/desktop/src-tauri/icons"], capture_output=True, text=True, check=True).stdout.split()}
bundled = {Path(path).name for path in config["bundle"].get("icon", [])}
if icons != bundled:
    raise SystemExit(f"apps/desktop/src-tauri/icons must hold only the bundle's icons: "
                     f"unused {sorted(icons - bundled)}, missing {sorted(bundled - icons)}")
linux_bundle = config["bundle"]["linux"]
deb = linux_bundle["deb"]
if set(linux_bundle) != {"deb"}:
    raise SystemExit("The Debian package is the only Linux bundle")
if deb.get("desktopTemplate") != "../../../packaging/tauri/VOCO.desktop":
    raise SystemExit("Debian desktop template is not packaging/tauri/VOCO.desktop")
if deb.get("files", {}).get(
    "/usr/share/metainfo/com.sergiopesch.voco.metainfo.xml"
) != "../../../packaging/tauri/com.sergiopesch.voco.metainfo.xml":
    raise SystemExit("Debian AppStream metadata is not mapped from packaging/tauri")
required_dependencies = {"ibus", "python3", "python3-gi", "gir1.2-ibus-1.0",
                         "xclip", "wl-clipboard", "libnotify-bin",
                         "libc6 (>= 2.39)", "libstdc++6 (>= 13.2.0)"}
if not required_dependencies.issubset(deb.get("depends", [])):
    raise SystemExit("Debian IBus runtime dependencies are incomplete")
if "recommends" in deb:
    raise SystemExit("VOCO pastes through its own virtual keyboard; the package recommends nothing")
if deb.get("files", {}).get("/usr/lib/udev/rules.d/70-voco-uinput.rules") != "../../../packaging/udev/70-voco-uinput.rules":
    raise SystemExit("The package must ship the /dev/uinput access rule")
required_files = {
    "/usr/share/metainfo/com.sergiopesch.voco.metainfo.xml",
    "/usr/share/ibus/component/voco.xml",
    "/usr/libexec/voco-ibus-engine",
    "/usr/lib/voco/ibus/voco_ibus_engine.py",
    "/usr/lib/voco/ibus/voco_ibus_protocol.py",
}
if not required_files.issubset(deb.get("files", {})):
    raise SystemExit("Debian IBus package mappings are incomplete")
print("Persistent IBus package metadata is valid.")
PY

# The Fedora RPM is built from the Debian package's staged tree, so Tauri keeps
# bundling only the .deb; these are the RPM's own source gates.
PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
import rpm_package
import snap_package

spec_path = Path("packaging/rpm/voco.spec.in")
spec = spec_path.read_text()
depends = json.loads(Path("apps/desktop/src-tauri/tauri.conf.json").read_text())["bundle"]["linux"]["deb"]["depends"]
if set(depends) | set(rpm_package.TAURI_IMPLIED_DEPENDS) != set(rpm_package.DEBIAN_TO_FEDORA):
    raise SystemExit("Every Debian dependency needs its Fedora name in scripts/rpm_package.py DEBIAN_TO_FEDORA")
requires = tuple(re.findall(r"^Requires:\s+(.+?)\s*$", spec, re.M))
if requires != rpm_package.FEDORA_REQUIRES:
    raise SystemExit(f"{spec_path} must require exactly the mapped Fedora names: {requires}")
for floor in ("glibc >= 2.39", "libstdc++ >= 13.2"):
    if floor not in requires:
        raise SystemExit(f"{spec_path} is missing the verified ABI floor {floor}")
# The guided installer refuses an older glibc before downloading either package.
installer_floor = re.findall(r"glibc_floor=([0-9.]+)", Path("scripts/lib/install-common.sh").read_text())
if len(installer_floor) != 1 or f"libc6 (>= {installer_floor[0]})" not in depends \
        or f"glibc >= {installer_floor[0]}" not in requires:
    raise SystemExit("The installer's glibc_floor must equal the packages' libc6 and glibc floors")
extra = re.findall(r"^(Recommends|Suggests|Supplements|Enhances|Conflicts|Obsoletes|Provides|"
                   r"BuildRequires|Source\d*|Patch\d*|Epoch|BuildArch):", spec, re.M | re.I)
if extra:
    raise SystemExit(f"{spec_path} declares {extra}; VOCO's RPM recommends, provides and downloads nothing")
sections = {"prep", "build", "install", "check", "clean", "conf", "generate_buildrequires", "pre",
            "post", "preun", "postun", "pretrans", "posttrans", "preuntrans", "postuntrans",
            "verifyscript", "triggerprein", "triggerin", "triggerun", "triggerpostun",
            "filetriggerin", "filetriggerun", "filetriggerpostun", "transfiletriggerin",
            "transfiletriggerun", "transfiletriggerpostun"}
if [name for name in re.findall(r"^%(\w+)", spec, re.M) if name in sections] != ["post"] \
        or "\n%post\n@POST@\n\n%files\n" not in spec:
    raise SystemExit(f"{spec_path} may run only packaging/rpm/post.sh, and it builds nothing")
if not re.search(r"^ExclusiveArch:\s+x86_64$", spec, re.M) or rpm_package.RELEASE != "1":
    raise SystemExit(f"{spec_path} must stay x86_64 release 1, the installer's voco-<version>-1.x86_64.rpm")
if "%" in Path("packaging/rpm/post.sh").read_text():
    raise SystemExit("packaging/rpm/post.sh must not contain rpm macros")
for macro in ("__provides_exclude_from ^/usr/lib/voco/speech/", "_build_id_links none", "__os_install_post %{nil}"):
    if f"%global {macro}" not in spec:
        raise SystemExit(f"{spec_path} must keep %global {macro}")
print("Fedora RPM packaging metadata is valid.")
snap_package.check_recipe(snap_package.TEMPLATE.read_text())
print("The snap recipe declares only the reviewed confinement, plugs and slot.")
PY

PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'
import re
from pathlib import Path

workflow_path = Path(".github/workflows/ci.yml")
workflow = workflow_path.read_text()
commands = [line.strip() for line in workflow.splitlines()]
if sorted(path.name for path in Path(".github/workflows").iterdir()) != ["ci.yml"]:
    raise SystemExit("CI is the only workflow; releases are assembled locally")
if "\npermissions:\n  contents: read\n" not in workflow or "checks: write" in workflow:
    raise SystemExit(f"{workflow_path} must stay read-only")
unpinned = [action for action in re.findall(r"uses: (\S+)", workflow)
            if not re.fullmatch(r"[\w.-]+/[\w.-]+(?:/[\w.-]+)*@[0-9a-f]{40}", action)]
if unpinned:
    raise SystemExit(f"{workflow_path} actions must be pinned to full commit SHAs: {unpinned}")
if workflow.count("actions/checkout@") != workflow.count("persist-credentials: false"):
    raise SystemExit(f"{workflow_path} checkouts must not persist credentials")
steps = "\n".join(line for line in workflow.splitlines() if not line.lstrip().startswith("#"))
for forbidden in ("package-nvidia.py", "sign-release-checksums", "assemble-release", "secrets."):
    if forbidden in steps:
        raise SystemExit(f"Hosted CI must not assemble or sign releases: {forbidden}")
hosted = "run: bash scripts/test-private-ibus-engine-hosted.sh"
for suite in ("", " --native-desktop", " --full-application", " --browser-application", " --browser-toolbar"):
    if commands.count(hosted + suite) != 1:
        raise SystemExit(f"{workflow_path} must run the isolated gate `{hosted}{suite}` exactly once")
if "\n  application:\n" not in workflow:
    raise SystemExit(f"{workflow_path} is missing the release-build application job")
application = workflow.split("\n  application:\n", 1)[1]
release_build = "cargo build --locked --release --features custom-protocol --bin voco --bin voco-browser-host"
if release_build not in application or application.index(release_build) > application.index("--full-application"):
    raise SystemExit("The application job must test the release build of both executables")
if commands.count(hosted + " --gnome-panel-container") != 1:
    raise SystemExit(f"{workflow_path} must run the GNOME companion suite on a newer Shell exactly once")
if commands.count(hosted + " --gnome-portals") != 1:
    raise SystemExit(f"{workflow_path} must prove the snap's portal path on GNOME 50 exactly once")
images = [image for image in re.findall(r"(?:VOCO_PANEL_IMAGE|image): (\S+)", workflow) if not image.startswith("${{")]
if not images or any(not re.search(r"@sha256:[0-9a-f]{64}$", image) for image in images):
    raise SystemExit(f"{workflow_path} container images must be pinned by digest: {images}")
for suite in ("english-spelling", "my-words", "setup-words", "update-checks"):
    if commands.count(f"run: npm run test:{suite}-renderer") != 1:
        raise SystemExit(f"{workflow_path} must run the {suite} renderer gate exactly once")
if 'export LOCPATH="$RUNNER_TEMP/locales" LC_ALL=de_DE.UTF-8' not in commands:
    raise SystemExit(f"{workflow_path} must run the installer suites in a decimal-comma locale")
if 'python3 scripts/generate-spelling-table.py --check "$RUNNER_TEMP/varcon.txt"' not in commands:
    raise SystemExit(f"{workflow_path} must check the spelling table against the pinned VarCon file")
if 'python3 scripts/generate-everyday-words.py --check "$RUNNER_TEMP/2of12full.txt" "$RUNNER_TEMP/2of12id.txt"' not in commands:
    raise SystemExit(f"{workflow_path} must check the everyday words against the pinned 12dicts files")
if 'python3 scripts/generate-word-sounds.py --check "$RUNNER_TEMP/cmudict.whl"' not in commands:
    raise SystemExit(f"{workflow_path} must check how words sound against the pinned CMUdict")
if commands.count('python3 scripts/stage-speech-worker.py "$RUNNER_TEMP/packaged-speech"') != 1:
    raise SystemExit(f"{workflow_path} must run the speech worker from the files a package ships, once")
if commands.count("run: bash scripts/test-sway-keyboard.sh") != 1:
    raise SystemExit(f"{workflow_path} must type with VOCO's keyboard in a real Sway, once")
if commands.count("python3 scripts/test-snap-dbus-probe.py") != 1:
    raise SystemExit(f"{workflow_path} must prove the snap confinement the companion protocol relies on, once")
# The maintainer builds VOCO's snap from the release's staged tree; hosted CI
# builds only the probe snaps in scripts/fixtures.
for forbidden in ("snap_package", "verify-snap-package", "packaging/snap", "--snap "):
    if forbidden in steps:
        raise SystemExit(f"Hosted CI must not build VOCO's snap: {forbidden}")
if commands.count("run: npm run test:chromium-exact-field") != 1:
    raise SystemExit(f"{workflow_path} must run the Chromium recipient and background lifecycle gates")
# The state machines' models are a gate: TLC, pinned by its hash, checks them.
if 'scripts/check-specs.sh' not in workflow or not re.search(r'[0-9a-f]{64}  \$RUNNER_TEMP/tla2tools\.jar" \| sha256sum --check --strict', workflow):
    raise SystemExit(f"{workflow_path} must check the TLA+ models with a TLC pinned by its hash")
# Downloads ride out a short outage: every curl in CI and its provisioning
# retries for at least a minute, which curl's default backoff after three
# tries (about 7 s) doesn't.
for source in (workflow, Path("scripts/provision-ci-speech.sh").read_text()):
    # A curl invocation, with its options; "curl" in a package list is not one.
    for call in re.findall(r"\bcurl\s+-[^\n]*(?:\\\n[^\n]*)*", source):
        tries, delay = re.search(r"--retry (\d+)", call), re.search(r"--retry-delay (\d+)", call)
        if not tries or not delay or int(tries[1]) * int(delay[1]) < 60:
            raise SystemExit(f"curl must retry for at least a minute: {call.splitlines()[0].strip()}")
# A stalled package mirror fails its step in minutes instead of holding the runner.
for step in re.split(r"\n(?=      - |  \S)", steps):
    # Playwright's --with-deps installs the browser's packages with apt.
    installs = re.search(r"\b(?:apt-get|dnf) install\b|playwright install --with-deps|\$\{\{ matrix\.tools \}\}", step)
    if step.startswith("      - ") and installs and not re.search(r"^        timeout-minutes: \d+$", step, re.M):
        name = step.splitlines()[0].strip()
        raise SystemExit(f"{workflow_path} needs timeout-minutes on the step that installs packages: {name}")
if not all(re.search(rf"\s{helper}\s", workflow) for helper in ("xdotool", "xclip")):
    raise SystemExit(f"{workflow_path} must install xclip, which VOCO copies with, and xdotool, which its desktop gates press keys with")
if "run: npm run test:private-ibus" in workflow:
    raise SystemExit(f"{workflow_path} bypasses the hosted IBus namespace wrapper")
if "rustsec/audit-check@" in workflow:
    raise SystemExit(f"{workflow_path} uses the non-reproducible Node audit action")
if workflow.count('cargo install cargo-audit --version "0.23.0" --locked') != 1:
    raise SystemExit(f"{workflow_path} must install one lockfile-pinned cargo-audit tool")
if workflow.count("\n          cargo audit\n") != 1:
    raise SystemExit(f"{workflow_path} must run one Rust dependency audit")
rust_version = re.search(r'^rust-version = "([^"]+)"$',
                         Path("apps/desktop/src-tauri/Cargo.toml").read_text(), re.M)
toolchains = set(re.findall(r"^\s+toolchain: (\S+)$", workflow, re.M))
if not rust_version or toolchains != {rust_version[1]}:
    raise SystemExit(f"{workflow_path} Rust toolchains {sorted(toolchains)} must match Cargo.toml rust-version")
print("CI workflow gates, pins and permissions are valid.")
PY

if grep -En 'set_global_engine|register_component|delete_surrounding_text|get_surrounding_text' \
  apps/desktop/src-tauri/resources/voco_ibus_engine.py; then
  echo "Persistent IBus engine contains a forbidden global or destructive API." >&2
  exit 1
fi

npm run rehearse:release
