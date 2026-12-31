"""One computer of a run file: its desktop, VOCO from the package it tests, then each scenario in turn.
After every scenario the same questions are asked (vmlib.after): did anything crash, does VOCO run, is the
microphone closed, does a dictation still arrive?"""
import importlib, sys, time, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import vmlib as L


def scenarios():
    budget = 60 * L.LAB.get("minutes", 75)
    for name in L.LAB.get("scenarios", []):
        if time.monotonic() - L.T0 > budget: L.check(f"{name}: started", False, "the job's minutes were used up before it"); continue
        mod = importlib.import_module(f"scenarios.{name}")
        since = L.now(); L.group(f"scenario {name}"); L.log("scenario", name, "begins")
        try: mod.run(L.LAB.get("params", {}).get(name, {}))
        except SystemExit: raise
        except Exception as e:
            traceback.print_exc(); L.check(f"{name}: ran to its end", False, repr(e)); L.q.shot(f"{name}-exception")
        L.end()
        if getattr(mod, "AFTER", L.PKG != "none"):
            L.group(f"after {name}")
            try: L.after(name, since)
            except SystemExit: raise
            except Exception as e: traceback.print_exc(); L.check(f"{name}: the checks after it ran", False, repr(e))
            L.end()


L.host_audio()
try:
    L.prepare(); L.desktop(); L.group("provision"); L.provision(); L.end(); scenarios(); L.diagnostics()
except SystemExit: raise
except Exception as e:
    traceback.print_exc(); L.check("lab", False, repr(e))
    try: L.q.shot("exception")
    except Exception: pass
L.summary(); L.qemu.kill()
sys.exit(any(ok is False for _, ok, _ in L.RESULTS))
