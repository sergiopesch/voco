"""Extract the pinned selection and timing implementation into a scratch directory."""
import pathlib
import re
import subprocess
import sys

REV = "52f86cfaf5e9a36a544acaf8d56282ad411458fd"
out = pathlib.Path(sys.argv[2])
out.mkdir(exist_ok=True)


def src(name):
    path = f"{REV}:apps/desktop/src-tauri/src/{name}.rs"
    return subprocess.check_output(["git", "-C", sys.argv[1], "show", path], text=True)


def item(source, marker):
    """Extract one top-level item in the pinned rustfmt-formatted source."""
    i = source.index(marker)
    return source[i:source.index("\n}", i) + 2] + "\n"


(out / "selection_owner.rs").write_text(src("selection_owner"))
(out / "process_runner.rs").write_text(
    "use std::{process::{Command, Stdio}, os::unix::process::CommandExt};\n"
    + item(src("process_runner"), "pub(crate) fn command(")
)
keyboard = src("virtual_keyboard")
insertion = src("insertion")
constants = re.compile(
    r"^(?:pub\(crate\) )?const (?:KEY_GAP|CINNAMON_SHIFT_HOLD|CINNAMON_READ_WAIT|"
    r"WENT_DOWN|PASTE_SETTLE|READ_TIMEOUT|MUTTER_READ_WAIT|HELPER_TIMEOUT):"
)
pieces = [s for s in (keyboard + insertion).splitlines() if constants.match(s)]
for marker in ["const fn paste_steps(", "fn pause_before(", "pub(crate) fn gesture("]:
    pieces.append(item(keyboard, marker))
pieces.append("#[derive(Debug)]\n" + item(keyboard, "pub enum PasteError"))
for marker in ["pub enum DeliveryOutcome", "pub struct InsertionError", "enum PasteRead"]:
    if marker == "enum PasteRead":
        pieces.append("#[derive(Copy, Clone)]")
    body = item(insertion, marker).replace("#[serde(skip)]", "")
    pieces.append("#[derive(Debug)]\n" + body)
for marker in [
    "impl InsertionError {",
    "struct Unread {",
    "impl PasteRead {",
    "fn elapsed_ms(",
    "fn settle(",
    "fn settle_from(",
    "struct Transaction<T>",
    "fn paste_transaction<T>",
    "fn observed_transaction(",
    "fn owner_error(",
]:
    pieces.append(item(insertion, marker))
(out / "subject.rs").write_text("\n".join(pieces) + "\n")
(out / "probe.rs").write_text(pathlib.Path(__file__).with_name("probe.rs").read_text())
(out / "Cargo.toml").write_text("""[package]
name = "selection-probe"
version = "0.0.0"
edition = "2021"
[[bin]]
name = "probe"
path = "probe.rs"
[dependencies]
libc = "=0.2.183"
[workspace]
""")
