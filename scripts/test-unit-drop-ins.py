"""When Linux ends one of VOCO's processes for memory, systemd keeps the rest of
VOCO in every unit a desktop starts it in, and in no other program's unit."""
import configparser
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest

import unit_drop_ins as drop_ins

ROOT = Path(__file__).resolve().parents[1]
HEX = "0123456789abcdef0123456789abcdef"


def escaped(entry):
    """A desktop entry's name in a unit's: all but letters, digits and :_. as \\xNN."""
    return re.sub(r"[^A-Za-z0-9:_.]", lambda character: f"\\x{ord(character[0]):02x}", entry)


def folders(unit):
    """Where systemd looks for a unit's drop-ins, nearest first (systemd.unit(5))."""
    prefix, kind = unit.rsplit(".", 1)
    prefix, at, instance = prefix.partition("@")
    while prefix:
        for name in dict.fromkeys((prefix + at + instance, prefix + at)):
            yield f"{name}.{kind}.d"
        prefix = prefix.rstrip("-").rpartition("-")
        prefix = prefix[0] + prefix[1]
    yield f"{kind}.d"


def policy(unit, packaged):
    """The OOMPolicy the packaged drop-ins give a unit; systemd's own is stop."""
    for folder in folders(unit):
        path = f"/{drop_ins.FOLDER}/{folder}/voco.conf"
        if path in packaged:
            settings = configparser.ConfigParser()
            settings.optionxform = str
            settings.read_string((ROOT / "apps/desktop/src-tauri" / packaged[path]).read_text())
            return settings.get(unit.rsplit(".", 1)[1].capitalize(), "OOMPolicy", fallback="stop")
    return "stop"


class UnitDropInTest(unittest.TestCase):
    def setUp(self):
        config = json.loads((ROOT / "apps/desktop/src-tauri/tauri.conf.json").read_text())
        self.packaged = config["bundle"]["linux"]["deb"]["files"]
        login = re.search(r'ENTRY_NAME: &str = "(.+)\.desktop"',
                          (ROOT / "apps/desktop/src-tauri/src/login_start.rs").read_text())[1]
        self.launcher, self.login, self.program = "VOCO", escaped(login), "voco"
        self.cinnamon_login = login  # Cinnamon escapes no hyphen.

    def test_the_memory_killer_takes_one_process_and_not_all_of_voco(self):
        for unit in (f"app-gnome-{self.launcher}-4242.scope", f"app-gnome-{self.login}-1430.scope",
                     f"app-cinnamon-{self.launcher}-4242.scope", f"app-cinnamon-{self.cinnamon_login}-1430.scope",
                     f"app-{self.launcher}-{HEX}.scope", f"app-{self.launcher}@{HEX}.service",
                     f"app-{self.login}@{HEX}.service", f"app-{self.login}@autostart.service",
                     f"app-{self.program}-4242.scope",
                     # The guided installer's (voco_launch_installed_app in install).
                     f"app-{self.launcher}-4242.scope"):
            with self.subTest(unit=unit):
                self.assertEqual(policy(unit, self.packaged), "continue")

    def test_other_programs_keep_their_policy(self):
        for unit in ("app-gnome-org.example.Notes-4242.scope", f"app-org.example.Notes@{HEX}.service",
                     f"app-gnome-{self.launcher}\\x2dtools-4242.scope", "app-gnome-voco-4242.scope",
                     f"app-{self.program}\\x2dtools-4242.scope",
                     "session-2.scope", "voco.service"):
            with self.subTest(unit=unit):
                self.assertEqual(policy(unit, self.packaged), "stop")

    def test_the_bundle_holds_every_reviewed_drop_in(self):
        self.assertEqual({path: source for path, source in self.packaged.items() if "/systemd/" in path},
                         {f"/{drop_ins.packaged(unit)}": f"../../../{drop_ins.source(unit)}"
                          for unit in drop_ins.UNITS})

    def test_the_package_check_finds_any_difference(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for unit in drop_ins.UNITS:
                target = root / drop_ins.packaged(unit)
                target.parent.mkdir(parents=True)
                shutil.copyfile(ROOT / drop_ins.source(unit), target)
                target.chmod(0o644)
            self.assertEqual(drop_ins.verify(root), len(drop_ins.UNITS))
            first = root / drop_ins.packaged(drop_ins.UNITS[0])
            first.chmod(0o755)
            with self.assertRaisesRegex(ValueError, "mode"):
                drop_ins.verify(root)
            first.chmod(0o644)
            first.write_text("[Scope]\n")
            with self.assertRaisesRegex(ValueError, "differs"):
                drop_ins.verify(root)
            first.unlink()
            with self.assertRaisesRegex(ValueError, "Unexpected systemd files"):
                drop_ins.verify(root)


if __name__ == "__main__":
    unittest.main()
