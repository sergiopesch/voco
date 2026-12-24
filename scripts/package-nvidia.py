#!/usr/bin/env python3
"""Assemble the complete NVIDIA Debian package, and optionally the Fedora RPM
and the strict snap from the same staged tree, from a Tauri base package."""
import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
from debian_maintainer import render_postinst
import rpm_package
import snap_package

ROOT = Path(__file__).resolve().parents[1]
VENDORED_NOTICES = {
    "tray-icon": ("VOCO-PATCH.md", "VOCO-UPSTREAM.json", "UPSTREAM-SHA256.json", "LICENSE-APACHE", "LICENSE-MIT", "LICENSE.spdx"),
    "global-hotkey": ("VOCO-PATCH.md", "VOCO-UPSTREAM.json", "LICENSE-APACHE", "LICENSE-MIT", "LICENSE.spdx"),
    "glib": ("VOCO-PATCH.md", "VOCO-UPSTREAM.json", "upstream-fix.patch", "LICENSE", "COPYRIGHT"),
}
# The guide site and the test docs stay in the source repository.
UNPACKAGED_DOCS = {"guide", "testing"}
COPYRIGHT_PREFACE = """\
VOCO is distributed under the MIT License below. The speech runtime, speech
model, spelling data and patched libraries in this package keep their own
licenses and notices: see nvidia/, vendor/ and THIRD-PARTY-NOTICES.txt in this
folder.

"""


def packaged_docs_ignore(directory, names):
    """Skip caches everywhere and developer-only folders at the top of docs/."""
    ignored = shutil.ignore_patterns("__pycache__", "*.pyc")(directory, names)
    if Path(directory) == ROOT / "docs":
        ignored |= UNPACKAGED_DOCS & set(names)
    return ignored


def digest(path, algorithm="sha256"):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def payload_inventory(directory):
    """Record links as links, and reject dependencies outside this payload."""
    files, links = {}, {}
    for path in sorted(directory.rglob("*")):
        relative = str(path.relative_to(directory))
        if path.name == "MANIFEST.json":
            continue
        if path.is_symlink():
            target = os.readlink(path)
            if Path(target).is_absolute() or not path.resolve().is_relative_to(directory.resolve()):
                raise ValueError(f"Runtime link escapes payload: {relative}")
            if not path.is_file():
                raise ValueError(f"Runtime link is broken: {relative}")
            links[relative] = target
        elif path.is_file():
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                raise ValueError(f"Runtime contains generated cache: {relative}")
            files[relative] = digest(path)
    return {"files": files, "symlinks": links}


def normalize_payload_modes(directory):
    """Drop inherited write/special bits in the private package staging tree.

    Root ownership is supplied by dpkg-deb. Keep executable intent, preserve
    symlinks without following them, and reject non-file payload objects.
    """
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Payload root must be a regular directory")
    for parent, directories, files in os.walk(directory, followlinks=False):
        Path(parent).chmod(0o755)
        for name in directories + files:
            path = Path(parent) / name
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                continue
            if stat.S_ISDIR(mode):
                path.chmod(0o755)
            elif stat.S_ISREG(mode):
                path.chmod(0o755 if mode & 0o111 else 0o644)
            else:
                raise ValueError(f"Unsupported payload object: {path.relative_to(directory)}")


# The app and the helpers scripts/build-desktop.sh bundles beside it.
BASE_EXECUTABLES = ("usr/bin/voco", "usr/libexec/voco-browser-host", "usr/libexec/voco-update-helper")


def validate_base_executables(stage):
    """Reject incomplete direct Tauri bundles before copying the model payload."""
    for name in BASE_EXECUTABLES:
        path = stage / name
        if (path.is_symlink() or not path.is_file()
                or not path.resolve().is_relative_to(stage.resolve())
                or path.stat().st_mode & 0o111 != 0o111):
            raise ValueError(
                f"Base package is missing a regular executable /{name}; "
                "run npm run build to bundle the matching application and its helpers")


def write_copyright(source_root, doc):
    """Debian policy requires /usr/share/doc/<package>/copyright."""
    (doc / "copyright").write_text(COPYRIGHT_PREFACE + (source_root / "LICENSE").read_text())


def copy_vendored_notices(source_root, doc):
    """Ship patched dependencies' licenses and provenance, preserving doc links."""
    for crate, names in VENDORED_NOTICES.items():
        for name in names:
            path = source_root / "vendor" / crate / name
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Missing regular vendored notice: {crate}/{name}")
    for crate, names in VENDORED_NOTICES.items():
        destination = doc / "vendor" / crate
        destination.mkdir(parents=True, exist_ok=True)
        for name in names:
            shutil.copy2(source_root / "vendor" / crate / name, destination / name)


# Every file the speech worker needs from runtime/speech, besides lib/ and
# models/. test-speech-package.py checks that it names every worker module, and
# CI runs the worker protocol test from these files alone.
WORKER_FILES = ("stream_worker.py", "worker_main.py", "streaming.py", "adapters.py", "spelling.py",
                "spelling-varcon.tsv", "mywords.py", "MODEL-IDENTITY.json", "NATIVE-BUILD.json",
                "libbench_nemo_pool.so", "fix_graph.py", "fix_search.py", "libvoco_fix.so", "FIX-BUILD.json")


def stage_worker(speech):
    """Copy the speech worker into `speech` as packages ship it."""
    speech.mkdir(parents=True)
    source = ROOT / "runtime/speech"
    for name in WORKER_FILES:
        shutil.copy2(source / name, speech / name)
    for name in ("lib", "models"):
        shutil.copytree(source / name, speech / name, symlinks=True)


def stage_payload(base, stage, version, package_version):
    """Stage the complete package tree once: the base package plus the speech
    runtime, documentation and licenses. Every package format is built from it."""
    subprocess.run(["dpkg-deb", "-R", str(base), str(stage)], check=True)
    validate_base_executables(stage)
    subprocess.run(["python3", str(ROOT / "scripts/verify-glib-backport.py")], check=True)
    speech = stage / "usr/lib/voco/speech"
    stage_worker(speech)
    model = speech / "models/nemotron-speech-streaming-en-0.6b.q8_0.gguf"
    expected = json.loads((speech / "MODEL-IDENTITY.json").read_text())["model_sha256"]
    if digest(model) != expected:
        raise ValueError("Packaged model does not match pinned MODEL-IDENTITY.json")
    doc = stage / "usr/share/doc/voco"
    shutil.copytree(ROOT / "runtime/notices", doc / "nvidia", dirs_exist_ok=True)
    for name in ("report-performance.py", "report-speech-performance.py"):
        shutil.copy2(ROOT / "scripts" / name, doc / name)
    for name in ("README.md", "AGENTS.md"):
        shutil.copy2(ROOT / name, doc / name)
    shutil.copytree(ROOT / "docs", doc / "docs", dirs_exist_ok=True, ignore=packaged_docs_ignore)
    copy_vendored_notices(ROOT, doc)
    write_copyright(ROOT, doc)
    identity = {"version": package_version, "application_version": version,
                "backend": "CPU native pool", "context": 1, "cpu_threads": 4,
                "cpu_thread_policy": "At most four, reserving one CPU from process affinity for desktop work (minimum one); explicit research overrides preserved",
                **payload_inventory(speech)}
    (speech / "MANIFEST.json").write_text(json.dumps(identity, indent=2) + "\n")
    normalize_payload_modes(speech)
    normalize_payload_modes(doc)
    postinst = stage / 'DEBIAN/postinst'
    postinst.write_text(render_postinst(stage))
    postinst.chmod(0o755)
    control = stage / "DEBIAN/control"
    lines = [line for line in control.read_text().splitlines()
             if not line.startswith(("Version:", "Installed-Size:"))]
    files = [p for p in sorted(stage.rglob("*")) if p.is_file() and not p.is_symlink()
             and p.relative_to(stage).parts[0] != "DEBIAN"]
    size = (sum(path.stat().st_size for path in files) + 1023) // 1024
    control.write_text("\n".join(lines) + f"\nVersion: {package_version}\nInstalled-Size: {size}\n")
    (stage / "DEBIAN/md5sums").write_text("".join(
        f"{digest(path, 'md5')}  {path.relative_to(stage)}\n" for path in files))


def publish(temporary, destination):
    """Publish only a completely built archive; an existing file is never replaced."""
    try:
        os.link(temporary, destination)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        with tempfile.TemporaryDirectory(prefix="voco-publish-", dir=destination.parent) as folder:
            copy = Path(folder) / destination.name
            shutil.copy2(temporary, copy)
            os.link(copy, destination)


def describe(path):
    return {"package": str(path), "bytes": path.stat().st_size, "sha256": digest(path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--debian-version", help="Local revision, e.g. 2026.0.35+local1")
    parser.add_argument("--rpm", type=Path, metavar="OUTPUT.rpm",
                        help="Also build the Fedora package from the same staged tree")
    parser.add_argument("--snap", type=Path, metavar="OUTPUT.snap",
                        help="Also build the strict snap from the same staged tree")
    args = parser.parse_args()
    base, output = args.base.resolve(), args.output.resolve()
    rpm_output = args.rpm.resolve() if args.rpm else None
    snap_output = args.snap.resolve() if args.snap else None
    version = json.loads((ROOT / "package.json").read_text())["version"]
    package_version = args.debian_version or version
    if package_version != version and not package_version.startswith(version + "+"):
        parser.error("Debian revision must extend the application version with +suffix")
    subprocess.run(["dpkg", "--validate-version", package_version], check=True)
    actual = subprocess.check_output(["dpkg-deb", "-f", str(base), "Version"], text=True).strip()
    if actual != version:
        parser.error(f"Base package version {actual} does not match source {version}")
    if output.exists():
        parser.error("Output already exists; choose a new filename")
    if rpm_output is not None:
        rpm_package.validate_version(package_version)
        if rpm_output.exists() or rpm_output == output:
            parser.error("RPM output already exists; choose a new filename")
        rpm_output.parent.mkdir(parents=True, exist_ok=True)
    if snap_output is not None:
        snap_package.validate_version(package_version)
        if snap_output.exists() or snap_output in (output, rpm_output):
            parser.error("Snap output already exists; choose a new filename")
        snap_output.parent.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="voco-package-", dir=output.parent) as directory:
        stage = Path(directory) / "stage"
        stage_payload(base, stage, version, package_version)
        temporary_output = Path(directory) / "package.deb"
        subprocess.run(["dpkg-deb", "--root-owner-group", "-Zzstd", "-z9", "--build",
                        str(stage), str(temporary_output)], check=True)
        temporary_rpm = temporary_snap = None
        if rpm_output is not None:
            temporary_rpm = rpm_package.build_rpm(stage, Path(directory) / "rpm", package_version)
        if snap_output is not None:
            temporary_snap = snap_package.build_snap(stage, Path(directory) / "snap", package_version)
        # Every archive is complete before any is published.
        publish(temporary_output, output)
        if temporary_rpm is not None:
            publish(temporary_rpm, rpm_output)
        if temporary_snap is not None:
            publish(temporary_snap, snap_output)
    summary = {**describe(output), "version": package_version, "application_version": version}
    if rpm_output is not None:
        summary["rpm"] = {**describe(rpm_output), "release": rpm_package.RELEASE}
    if snap_output is not None:
        summary["snap"] = describe(snap_output)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
