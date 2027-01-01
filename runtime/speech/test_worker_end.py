"""The worker's own process, with a scripted model, when VOCO ends while it is busy."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent

# Stands in for streaming.py: it loads or finishes until VOCO's end of the pipe is gone.
STREAMING = '''
import select, sys
def until_nobody_reads():
    # The protocol is the worker's own copy of standard output, descriptor 3.
    poll = select.poll(); poll.register(3, 0); assert poll.poll(10000), 'VOCO never went'
class Metrics:
    run_id = 'scripted'
    def emit(self, event, **_):
        if event == 'request_failed': print(event, file=sys.stderr, flush=True)
    def close(self): print('metrics closed', file=sys.stderr, flush=True)
class StreamingSession:
    context = mode = 'scripted'; load_ms = warmup_ms = audio_s = 0; rate = None; metrics = {}
    class gate: processed_s = skipped_s = pending_n = 0
    class model: sha256 = 'scripted'
    def __init__(self, _):
        if BUSY == 'load': until_nobody_reads()
    def start(self, *_): pass
    def finish(self):
        until_nobody_reads()
        if BUSY == 'failed finish': raise RuntimeError('scripted')
        return 'words nobody reads'
    def close(self): print('model closed', file=sys.stderr, flush=True)
'''


class WorkerEndTests(unittest.TestCase):
    def worker(self, busy):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name in ('stream_worker.py', 'worker_main.py', 'mywords.py', 'spelling.py', 'spelling-varcon.tsv'):
            shutil.copy(ROOT / name, folder.name)
        (Path(folder.name) / 'streaming.py').write_text(f'BUSY = {busy!r}\n' + STREAMING)
        child = subprocess.Popen([sys.executable, '-E', '-s', '-B', f'{folder.name}/stream_worker.py'],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(child.stderr.close)
        return child

    def test_the_answer_nobody_reads_is_no_failure(self):
        # A traceback here made Ubuntu show "The application VOCO has closed unexpectedly".
        for busy in ('load', 'finish', 'failed finish'):
            with self.subTest(busy):
                child = self.worker(busy)
                if busy != 'load':
                    self.assertTrue(json.loads(child.stdout.readline())['ready'])
                    for seq, op in enumerate(('start', 'finish')):
                        child.stdin.write(json.dumps({'op': op, 'session': 'one', 'seq': seq}).encode() + b'\n')
                        child.stdin.flush()
                        if op == 'start':
                            child.stdout.readline()
                # VOCO is gone.
                child.stdin.close()
                child.stdout.close()
                status = child.wait(timeout=20)
                # Only the recognizer's own failure is logged as one.
                failed = 'request_failed\n' if busy == 'failed finish' else ''
                self.assertEqual((status, child.stderr.read().decode()), (0, failed + 'model closed\nmetrics closed\n'))


if __name__ == '__main__':
    unittest.main()
