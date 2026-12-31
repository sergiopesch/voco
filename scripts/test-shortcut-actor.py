#!/usr/bin/env python3
"""Run the unit tests of the vendored global-hotkey, with the X11 actor's.

Cargo tests no dependency of the application that has development dependencies,
and in its own directory the crate asks for its examples' windowing libraries,
which the application's lockfile lacks. So this tests the vendored source under
the crate's own manifest without the examples, with the versions the application
locks, offline. The tests need no display.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
CRATE = ROOT / "vendor/global-hotkey"
APPLICATION = ROOT / "apps/desktop/src-tauri"


def library_manifest():
    """The vendored manifest without its examples, what they depend on and the
    optional crates, whose features the application leaves off."""
    tables = re.split(r"(?m)^(?=\[)", (CRATE / "Cargo.toml").read_text())
    manifest = "".join(table for table in tables
                       if not table.startswith(("[[example]]", "[dev-dependencies"))
                       and "\noptional = true\n" not in table)
    # A feature that turned an optional crate on turns on nothing.
    manifest = re.sub(r'(?m)^(\w+) = \["dep:\1"\]$', r"\1 = []", manifest)
    library = 'path = "src/lib.rs"'
    assert manifest.count(library) == 1, "The vendored manifest names its library once"
    source = json.dumps(str(CRATE / "src/lib.rs"))
    return manifest.replace(library, f"path = {source}") + "\n[workspace]\n"


def locked(lockfile):
    return set(re.findall(r'(?m)^name = "(.+)"\nversion = "(.+)"$', lockfile.read_text()))


def main():
    with tempfile.TemporaryDirectory(prefix="voco-shortcut-actor-") as temporary:
        manifest = Path(temporary) / "Cargo.toml"
        lockfile = manifest.with_name("Cargo.lock")
        manifest.write_text(library_manifest())
        shutil.copyfile(APPLICATION / "Cargo.lock", lockfile)
        # Drops the application's other crates from the copy, which --locked
        # then holds the tests to.
        subprocess.run(["cargo", "metadata", "--offline", "--format-version", "1",
                        "--filter-platform", "x86_64-unknown-linux-gnu",
                        "--manifest-path", str(manifest)], check=True, stdout=subprocess.DEVNULL)
        other = locked(lockfile) - locked(APPLICATION / "Cargo.lock")
        assert not other, f"Versions the application doesn't lock: {sorted(other)}"
        target = os.environ.get("CARGO_TARGET_DIR", str(APPLICATION / "target"))
        result = subprocess.run(["cargo", "test", "--locked", "--offline", "--lib",
                                 "--manifest-path", str(manifest), "--target-dir", target])
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
