"""What VOCO's snap does to the computer while nobody uses it, and whether a screen reader can read its window.
Every refusal of AppArmor or seccomp is a line in the person's log: how many VOCO causes an hour at rest, with its
permissions, without login-session-observe, and with WebKit's memory watcher off. Then VOCO's window as assistive
tools see it."""
import time
import vmlib as L
from scenarios import snap_lib as S


def rest_for(label, seconds):
    """Refusals and use while VOCO rests for some seconds. Returns lines an hour."""
    t = int(S.clock()) + 1; time.sleep(1); use = L.usage(seconds); d = S.denials(since=t); n = sum(d.values()); hour = round(n * 3600 / seconds)
    L.note(f"{label}: refusals logged in {seconds} s at rest", f"{n} lines, about {hour} an hour: " + "; ".join(f"{c} x {k[:230]}" for k, c in sorted(d.items(), key=lambda kv: -kv[1])[:4]) + f" | {use}"); return hour


def again(env=""):
    L.quit_voco(); time.sleep(1); L.me("systemctl --user reset-failed lab-voco 2>/dev/null; systemctl --user stop lab-voco 2>/dev/null")
    L.me(f"systemd-run --user --collect -q --unit=lab-voco -E VOCO_PERFORMANCE_LOG=1 {env} -- snap run voco"); L.ready(90); time.sleep(20)


def reader():
    """VOCO's window through AT-SPI, as a screen reader finds it, beside the words that stand on it."""
    L.quit_voco(); time.sleep(1); t = S.clock(); L.launch(); time.sleep(12); seen = L.screen_words(); names = L.names(); L.q.shot("window-for-a-reader")
    shown = S.near(seen, "Hide to tray") or S.near(seen, "System default")
    L.note("VOCO's window: the words on the screen, and what a screen reader finds", f"window shown={shown} | screen: {seen[:300]} | AT-SPI: {names[:600]!r}")
    L.check("a screen reader finds the controls of VOCO's window", shown and any(w in names.lower() for w in ("hide to tray", "help", "settings")), names[:600])
    L.sh(f"journalctl --no-pager -o short-monotonic --since=@{int(t)} | grep -E 'bus=\"accessibility\"' | tail -4", quiet=False)
    L.q.chord("esc"); time.sleep(1)


def run(P):
    if not L.SNAP: return L.note("snap_quiet", "for the snap")
    s = int(P.get("seconds", 100)); again(); base = rest_for("as installed", s)
    L.check("at rest VOCO's snap doesn't fill the person's log", base <= 60, f"about {base} refusal lines an hour")
    L.sh("snap disconnect voco:login-session-observe"); time.sleep(5); off = rest_for("without login-session-observe", 60); L.sh("snap connect voco:login-session-observe"); time.sleep(4)
    L.check("without its session permission VOCO doesn't ask for it over and over", off - base <= 120, f"about {off} lines an hour, {base} with it")
    if P.get("watcher", True):
        again("-E WEBKIT_DISABLE_MEMORY_PRESSURE_MONITOR=1"); L.note("with WebKit's memory watcher off", f"about {rest_for('with WEBKIT_DISABLE_MEMORY_PRESSURE_MONITOR=1', s)} lines an hour; {base} as installed")
    if P.get("reader", True): reader()
    again()
