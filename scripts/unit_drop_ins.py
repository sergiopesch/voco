"""The systemd drop-ins that keep VOCO when memory runs out.

Desktops start each program in a unit of its own. When memory runs out, Linux
ends one process, and systemd's default (OOMPolicy=stop) then ends everything
else in that unit: a lost speech worker, which VOCO replaces, took all of VOCO
with it. A running unit's policy can't be changed, so the packages carry one
drop-in for each name a desktop gives VOCO's unit. systemd looks for them under
the name up to its last hyphen, or up to the @ (systemd.unit(5)), with every
hyphen in the desktop entry's own name written as \\x2d, except by Cinnamon.
"""
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
FOLDER = "usr/lib/systemd/user"
UNITS = (
    # GNOME (gnome-desktop's gnome-systemd.c): a click on the launcher and the
    # start at login.
    "app-gnome-VOCO-.scope", "app-gnome-voco\\x2dlogin-.scope",
    # Cinnamon from 6.8 (cinnamon-desktop's file of that name), which leaves a
    # hyphen in the entry's name as it is.
    "app-cinnamon-VOCO-.scope", "app-cinnamon-voco-login-.scope",
    # KDE Plasma's launchers (KIO): a scope or a service, by its version.
    "app-VOCO-.scope", "app-VOCO@.service",
    # The start at login where systemd runs the startup entries, as in Plasma.
    "app-voco\\x2dlogin@.service",
    # Fedora's Sway, whose helper (sway-systemd's assign-cgroups.py) moves a
    # program there at its first window, by the name the window has.
    "app-voco-.scope",
)


def folder(unit):
    return f"{FOLDER}/{unit}.d"


def packaged(unit):
    # The name must stay VOCO's own: systemd reads only one of several drop-ins
    # with the same name, and gnome-session ships an override.conf.
    return f"{folder(unit)}/voco.conf"


def source(unit):
    return f"packaging/systemd/voco-{unit.rsplit('.', 1)[1]}.conf"


def verify(root):
    """The unpacked package holds exactly these drop-ins, as reviewed."""
    found = {path.relative_to(root).as_posix(): path
             for path in (root / "usr/lib/systemd").rglob("*") if not path.is_dir()}
    if set(found) != {packaged(unit) for unit in UNITS}:
        raise ValueError(f"Unexpected systemd files in the package: {sorted(found)}")
    for unit in UNITS:
        path = found[packaged(unit)]
        if not stat.S_ISREG(path.lstat().st_mode) or stat.S_IMODE(path.lstat().st_mode) != 0o644:
            raise ValueError(f"Unexpected mode for /{packaged(unit)}")
        if path.read_bytes() != (ROOT / source(unit)).read_bytes():
            raise ValueError(f"/{packaged(unit)} differs from {source(unit)}")
    return len(found)


if __name__ == "__main__":
    print(f"{verify(Path(sys.argv[1]))} systemd drop-ins match the reviewed ones.")
