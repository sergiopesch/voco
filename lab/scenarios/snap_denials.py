"""Run last: every AppArmor and seccomp refusal the computer logged for VOCO's snap through all that came before,
each kind once with its count and one whole line, to be judged one by one. A snap that is refused something it
needs is broken there; one that keeps asking for what it may not have fills the person's log."""
import vmlib as L
from scenarios import snap_lib as S

AFTER = False   # it only reads the log


def run(P):
    d = S.denials("every refusal logged for VOCO's snap"); total = sum(d.values())
    hours = max(.01, float(L.sh("cut -d' ' -f1 /proc/uptime")[1] or 1) / 3600)
    L.note("AppArmor and seccomp refusals for VOCO's snap", f"{total} lines of {len(d)} kinds in all boots; this boot has run {hours:.2f} h; the most frequent: " + "; ".join(f"{n} x {k[:150]}" for k, n in sorted(d.items(), key=lambda kv: -kv[1])[:6]))
    L.sh("journalctl -b --no-pager -o short-monotonic | grep -E 'apparmor=\"DENIED\"' | grep -vE 'snap\\.voco|/snap/voco' | tail -5; snap connections voco 2>&1", quiet=False)
