"""The clock stepping forward and back by hours, a jump of days while idle, and a change of timezone, each in the
middle of a dictation: VOCO's timers and timeouts must not notice, so every dictation arrives whole. The clock is
set back to the runner's time at the end."""
import time
import vmlib as L
from scenarios import starve_kit as K


def real_time(): L.sh(f"date -u -s @{int(time.time())} >/dev/null; date -u", quiet=False)


def run(P):
    K.watch()
    if not L.open_terminal(): return
    zone = L.sh("timedatectl show -p Timezone --value")[1].strip() or "Etc/UTC"
    L.sh("timedatectl set-ntp false 2>&1; systemctl stop chronyd systemd-timesyncd 2>/dev/null; timedatectl | head -8", quiet=False)
    K.trial("before the clock moves", L.LONGER, must="whole")
    steps = [("the clock steps 3 hours forward", "date -s '+3 hours'"), ("the clock steps 7 hours back", "date -s '-7 hours'"),
             ("the timezone changes to Pacific/Kiritimati", "timedatectl set-timezone Pacific/Kiritimati"), ("the timezone changes to America/Los_Angeles", "timedatectl set-timezone America/Los_Angeles"),
             ("the clock steps 2 days forward", "date -s '+2 days'"), ("the clock steps 400 days back", "date -s '-400 days'")]
    for label, command in steps:
        for at in P.get("at", [3, 9]):
            K.trial(f"{label}, {at} s into a dictation", L.LONGER, during=lambda: L.sh(command + " >/dev/null 2>&1"), at=at, must="whole")
            L.sh("date", quiet=False)
        real_time()
    # Jumps while idle, then a dictation: the shortcut's debounce, the model, the microphone.
    for label, command in (("a jump of 3 days forward while idle", "date -s '+3 days'"), ("a jump of 3 days back while idle", "date -s '-3 days'")):
        L.sh(command + " >/dev/null 2>&1"); time.sleep(4)
        K.trial(f"after {label}", L.SHORT, must="whole"); real_time()
    # A step in the very moment of the shortcut, each way.
    for label, command in (("forward", "date -s '+5 hours'"), ("back", "date -s '-5 hours'")):
        L.sh(f"(sleep 0.3; {command}) >/dev/null 2>&1 &"); K.trial(f"the clock steps {label} as the shortcut is pressed", L.SHORT, must="whole"); real_time()
    L.sh(f"timedatectl set-timezone {zone}; timedatectl set-ntp true 2>&1; systemctl start chronyd systemd-timesyncd 2>/dev/null; true")
    real_time(); time.sleep(2)
    K.trial("with the clock right again", L.SHORT, must="whole")
    L.close_terminal()
