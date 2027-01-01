"""More programs that people write in, for delivery_targets.py: Emacs, a Java Swing window (the toolkit of JetBrains' editors)
and Visual Studio Code. Each has its own way to paste. Not a test by itself."""
import time
import vmlib as L
from scenarios import delivery_common as C

AFTER = False
def run(P): L.note("delivery_apps", "targets only")


class Emacs(C.Target):
    """Emacs in a window of its own on a text file; Ctrl+X Ctrl+S saves what it holds."""
    passive = False; name = "Emacs"; file = "/tmp/lab-ddoc-emacs.txt"
    def open(s):
        if not C.install("emacs", "emacs", "emacs"): return False
        L.me(f"rm -f {s.file}*; : > {s.file}"); s.unit = C.unit("emacs"); L.app(f"emacs -Q -mm {s.file}", s.unit)
        ok = L.wait("Emacs", lambda: C.running(s.file), 40, .5); time.sleep(7); s.focus(); L.me("emacs --version | head -1; emacs -Q --batch --eval '(princ window-system)' 2>&1 | tail -1", quiet=False); return bool(ok)
    def read(s):
        L.q.chord("ctrl+x"); L.q.chord("ctrl+s"); time.sleep(1.2); text = C._cat(s.file); return text[:-1] if text.endswith("\n") else text
    def close(s): C.kill(s.file, "-9"); L.me(f"systemctl --user stop {s.unit} 2>/dev/null; true"); time.sleep(1)


class Java(C.Target):
    """A Java Swing text area."""
    name = "Java Swing text area"; log = "/tmp/lab-djava"
    def open(s):
        if not C.install("javac", "default-jdk", "java-latest-openjdk-devel"): return False
        L.me(f"rm -f {s.log}*; : > {s.log}.txt"); s.unit = C.unit("java"); L.app(f"java /home/tester/guest/DeliveryArea.java {s.log}", s.unit)
        ok = L.wait("the Java window", lambda: L.me(f"test -s {s.log}")[0] == 0, 60, 1); time.sleep(3); s.focus(); L.me("java --version | head -1", quiet=False)
        if not ok: L.me(f"journalctl --user -u {s.unit} --no-pager | tail -8", quiet=False)
        return bool(ok)
    def read(s): return C._cat(f"{s.log}.txt")
    def close(s): C.kill("DeliveryArea.java"); L.me(f"systemctl --user stop {s.unit} 2>/dev/null; true"); time.sleep(1)


SETTINGS = """{"window.newWindowDimensions": "maximized", "workbench.startupEditor": "none", "editor.wordWrap": "on", "telemetry.telemetryLevel": "off", "update.mode": "none",
"security.workspace.trust.enabled": false, "files.trimTrailingWhitespace": false, "files.insertFinalNewline": false, "chat.disableAIFeatures": true, "workbench.secondarySideBar.defaultVisibility": "hidden",
"extensions.autoUpdate": false, "extensions.ignoreRecommendations": true, "workbench.enableExperiments": false}"""
class Code(C.Target):
    """Visual Studio Code, from its maker's own package, on a text file; Ctrl+S saves what it holds."""
    passive = False; name = "Visual Studio Code"; file = "/tmp/lab-ddoc-code.txt"
    def open(s):
        if not C.have("code"):
            kind, name = ("rpm", "/root/code.rpm") if L.FAMILY == "fedora" else ("deb", "/root/code.deb")
            L.sh(f"curl -fsSL --retry 3 -o {name} https://update.code.visualstudio.com/latest/linux-{kind}-x64/stable; ls -l {name}", timeout=600, quiet=False); L.pm_install(name)
        if not C.have("code"): return False
        L.me(f"rm -f {s.file}; : > {s.file}; mkdir -p ~/lab-code/User; cat > ~/lab-code/User/settings.json", stdin=SETTINGS); s.unit = C.unit("code")
        L.app(f"code --wait --new-window --user-data-dir /home/tester/lab-code --password-store=basic --skip-welcome --skip-release-notes --disable-extensions {s.file}", s.unit)
        ok = L.wait("Visual Studio Code", lambda: C.running("lab-code"), 40, 1); time.sleep(16); C.click_window((640, 330)); L.q.shot("code"); L.me("code --version | head -2", quiet=False); return bool(ok)
    def focus(s): C.click_window((640, 330))
    def read(s):
        L.q.chord("ctrl+s"); time.sleep(1.5); return C._cat(s.file)
    def close(s): C.kill("lab-code"); L.me(f"systemctl --user stop {s.unit} 2>/dev/null; true"); time.sleep(2)


APPS = {"emacs": Emacs, "java": Java, "code": Code}
