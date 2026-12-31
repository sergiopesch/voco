"""Keep model-library stdout away from the bounded JSON protocol."""
import os
import signal
import sys
# A Ctrl+C in the terminal VOCO was opened from is VOCO's: it closes this input.
signal.signal(signal.SIGINT, signal.SIG_IGN)
protocol = os.fdopen(os.dup(1), 'w', buffering=1)
os.dup2(2, 1)
from worker_main import main
sys.exit(main(protocol))
