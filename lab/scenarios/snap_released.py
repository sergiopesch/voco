"""The faults round 1 found, asked of the VOCO people have today: the Snap Store's (run after snap_store). Two presses
half a second apart, the microphone permission taken away while VOCO runs, the refusals VOCO logs at rest and a
screen reader's view of its window. The same checks run on this branch's snap in snap_evidence, snap_plugs and
snap_quiet; the fixes this branch already holds aren't asked again."""
import time
import vmlib as L
from scenarios import snap_lib as S, snap_evidence, snap_plugs, snap_quiet


def run(P):
    L.sh("snap list voco; snap info voco | grep -E '^(installed|tracking|refresh)'; voco --version 2>/dev/null || true", quiet=False); L.me("voco --version", quiet=False)
    S.notes_start(); S.start_traced()
    if not L.open_terminal(): return
    if L.SESSION == "wayland": snap_evidence.edges(P.get("gaps", [.36, .46, .50, .54, .60, .72]), int(P.get("times", 3)))
    S.rest(); L.sh("snap disconnect voco:audio-record", quiet=False); time.sleep(2)
    snap_plugs.refused("the store's VOCO, audio-record away while it runs", "audio-record", snap_plugs.MIC)
    L.close_terminal(); snap_quiet.again(); L.note("the store's VOCO at rest", f"about {snap_quiet.rest_for('store', 60)} refusal lines an hour"); snap_quiet.reader(); snap_quiet.again()
