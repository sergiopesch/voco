"""Keep model-library stdout away from the bounded JSON protocol."""
import os
import signal
import sys
# A Ctrl+C in the terminal VOCO was opened from is VOCO's: it closes this input.
signal.signal(signal.SIGINT, signal.SIG_IGN)
protocol = os.fdopen(os.dup(1), 'w', buffering=1)
os.dup2(2, 1)
from worker_main import main
try:
    status = main(protocol)
except BrokenPipeError:
    # VOCO ended while the worker was busy, so nobody reads its answer. A
    # traceback would have Ubuntu report that VOCO closed unexpectedly. What is
    # still buffered goes nowhere, or closing the protocol would fail again.
    os.dup2(os.open(os.devnull, os.O_WRONLY), protocol.fileno())
    status = 0
sys.exit(status)
