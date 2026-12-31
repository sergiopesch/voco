"""A Ctrl+C in the terminal VOCO was opened from is VOCO's, not the worker's."""
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class InterruptTests(unittest.TestCase):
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
