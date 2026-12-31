"""A worker whose VOCO has gone ends quietly, as it does at the end of its input."""
import io
import json
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from test_worker_spelling import FakeMetrics, ScriptedModel
from worker_main import serve

ROOT = Path(__file__).resolve().parent


class ClosedProtocol(io.StringIO):
    """The protocol pipe once VOCO has gone: the ready line fits, later answers do not."""

    def __init__(self, answers):
        super().__init__()
        self.answers = answers

    def write(self, text):
        if self.getvalue().count('\n') >= self.answers:
            raise BrokenPipeError(32, 'Broken pipe')
        return super().write(text)


def requests(*entries):
    return io.BytesIO(''.join(json.dumps(entry) + '\n' for entry in entries).encode())


class ParentGoneTests(unittest.TestCase):
    def closed_after_start(self, model, push):
        metrics = FakeMetrics()
        source = requests({'op': 'start', 'session': 'one', 'seq': 0}, {'session': 'one', 'seq': 1, **push})
        with self.assertRaises(BrokenPipeError):
            serve(ClosedProtocol(answers=2), source, model, metrics)
        return [row['event'] for row in metrics.rows]

    def test_a_closed_protocol_is_not_a_failed_request(self):
        events = self.closed_after_start(ScriptedModel([None], ''), {'op': 'push', 'rate': 16000, 'audio': [0.]})
        self.assertEqual(events.count('protocol_closed'), 1)
        self.assertNotIn('request_failed', events)

    def test_a_rejected_request_that_cannot_be_answered_closes_the_same_way(self):
        # A sequence number already used is always rejected.
        events = self.closed_after_start(ScriptedModel([None], ''), {'op': 'push', 'seq': 0, 'rate': 16000, 'audio': [0.]})
        self.assertEqual(events[-2:], ['request_failed', 'protocol_closed'])

    def test_the_worker_ends_without_a_traceback_when_voco_has_gone(self):
        # The real entry point with a scripted model. The worker is held still
        # while pushes queue up and VOCO's end of both pipes closes, as when
        # VOCO is killed during a dictation, and then let go.
        stand_in = textwrap.dedent('''
            import os, sys
            sys.path.insert(0, sys.argv[1])
            protocol = os.fdopen(os.dup(1), 'w', buffering=1)
            os.dup2(2, 1)
            import worker_main
            from test_worker_spelling import FakeMetrics, ScriptedModel
            worker_main.work = lambda protocol: worker_main.serve(
                protocol, sys.stdin.buffer, ScriptedModel([None] * 20, ''), FakeMetrics())
            sys.exit(worker_main.main(protocol))
        ''')
        child = subprocess.Popen([sys.executable, '-c', stand_in, str(ROOT)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.assertTrue(json.loads(child.stdout.readline())['ready'])
            child.stdin.write(json.dumps({'op': 'start', 'session': 'one', 'seq': 0}).encode() + b'\n')
            child.stdin.flush()
            child.stdout.readline()
            child.send_signal(signal.SIGSTOP)
            for seq in range(1, 21):
                child.stdin.write(json.dumps({'op': 'push', 'session': 'one', 'seq': seq, 'rate': 16000,
                                              'audio': [0.]}).encode() + b'\n')
            child.stdin.close()
            child.stdout.close()
            child.send_signal(signal.SIGCONT)
            errors = child.stderr.read().decode()
            self.assertEqual(child.wait(timeout=30), 0, errors)
            self.assertNotIn('Traceback', errors)
            self.assertNotIn('BrokenPipeError', errors)
        finally:
            child.stderr.close()
            if child.poll() is None:
                child.kill()
                child.wait()

    def test_a_ctrl_c_where_voco_was_started_is_left_to_voco(self):
        # A terminal sends it to every program VOCO has running from it.
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(ROOT / 'stream_worker.py', folder)
            Path(folder, 'worker_main.py').write_text(textwrap.dedent('''
                import sys
                def main(protocol):
                    print('ready', file=protocol, flush=True)
                    sys.stdin.read()
                    return 0
            '''))
            child = subprocess.Popen([sys.executable, '-E', '-s', '-B', str(Path(folder, 'stream_worker.py'))],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                self.assertEqual(child.stdout.readline(), b'ready\n')
                child.send_signal(signal.SIGINT)
                _, errors = child.communicate(timeout=30)
                self.assertEqual((child.returncode, errors), (0, b''))
            finally:
                if child.poll() is None:
                    child.kill()
                    child.communicate()


if __name__ == '__main__':
    unittest.main()
