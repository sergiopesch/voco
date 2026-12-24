"""A fix's session: what the worker takes and answers, with a scripted model and with the real one."""
import io
import json
import os
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from test_worker_spelling import FakeMetrics, ScriptedModel
from worker_main import serve

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT.parents[1] / 'tests/fixtures/fix-speech'
RUNTIME = [ROOT / 'libvoco_fix.so', ROOT / 'lib/libnemo_speech_asr.so',
           ROOT / 'models/nemotron-speech-streaming-en-0.6b.q8_0.gguf']
FIX = {'words': ['at', 'the', 'station'], 'near': [[], [], [['stadium', .3], ['stationed', .25]]]}


class SearchedModel(ScriptedModel):
    hearings = None

    def start(self, phrases=(), boost=None, fix=None):
        super().start(phrases, boost)
        self.fix = fix

    def peek(self):
        self.hearings = [('At the color stadium', -1.5, False), ('voco now', -7., True)]
        return 'At the color'


def serving(model, *requests):
    output, metrics = io.StringIO(), FakeMetrics()
    lines = [json.dumps({'session': 'one', 'seq': seq, **request}) for seq, request in enumerate(requests)]
    serve(output, io.BytesIO(('\n'.join(lines) + '\n').encode()), model, metrics)
    return [json.loads(line) for line in output.getvalue().splitlines()][1:], metrics.rows


class FixSessionTests(unittest.TestCase):
    def test_hearings_are_written_as_the_text_is_and_never_logged(self):
        model = SearchedModel([], 'unused')
        answers, rows = serving(model, {'op': 'start', 'fix': FIX, 'spelling': 'british', 'words': ['VOCO']}, {'op': 'peek'})
        self.assertEqual(model.fix, (FIX['words'], FIX['near']))
        self.assertEqual(answers[1]['text'], 'At the colour')
        self.assertEqual(answers[1]['hearings'], [['At the colour stadium', -1.5, False], ['VOCO now', -7., True]])
        logged = json.dumps(rows).lower()
        for word in ('stadium', 'colour', 'station', 'hearings'):
            self.assertNotIn(word, logged)

    def test_a_dictation_starts_as_ever_and_answers_without_hearings(self):
        model = SearchedModel([], 'Hello there')
        with patch.object(model, 'start', wraps=model.start) as start:
            answers, _ = serving(model, {'op': 'start'}, {'op': 'finish'})
        self.assertEqual(start.call_args.kwargs, {})
        self.assertEqual(len(start.call_args.args), 2)
        self.assertEqual(set(answers[1]), {'session', 'seq', 'text', 'mode'})

    def test_a_malformed_text_to_fix_is_refused(self):
        for fix in ([], {}, {'words': ['a'], 'near': []}, {'words': ['a b'], 'near': [[]]}, {'words': ['a\n'], 'near': [[]]},
                    {'words': [''], 'near': [[]]}, {'words': ['a'] * 31, 'near': [[]] * 31},
                    {'words': ['a'], 'near': [[['b', 2]]]}, {'words': ['a'], 'near': [[['b', True]]]},
                    {'words': ['a'], 'near': [[['b c', .1]]]}, {'words': ['a'], 'near': [['b']]}):
            with self.subTest(fix):
                answers, rows = serving(SearchedModel([], ''), {'op': 'start', 'fix': fix})
                self.assertIn('error', answers[0])
                self.assertEqual(rows[0]['error_code'], 'invalid_fix')

    def test_no_words_to_fix_is_a_plain_session(self):
        model = SearchedModel([], '')
        serving(model, {'op': 'start', 'fix': {'words': [], 'near': []}})
        self.assertIsNone(model.fix)


@unittest.skipUnless(all(path.exists() for path in RUNTIME), 'needs the speech runtime with libvoco_fix.so')
class RealSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('NEMO_SPEECH_CPU_THREADS', '2')
        from streaming import StreamingSession
        cls.session = StreamingSession(warmup=False)
        cls.addClassCleanup(cls.session.close)

    def say(self, name, fix=None, rate=16000, end='finish'):
        with wave.open(str(FIXTURES / name)) as clip:
            self.assertEqual(clip.getframerate(), 16000)
            sound = np.frombuffer(clip.readframes(clip.getnframes()), '<i2').astype(np.float32) / 32768
        if rate == 48000:  # another rate goes through the runtime's own resampler
            sound = np.repeat(sound, 3)
        self.session.start((), None, fix)
        pushes = [self.session.push(sound[at:at + rate // 10], rate) for at in range(0, len(sound), rate // 10)]
        text = getattr(self.session, end)()
        return pushes, text, self.session.hearings

    TEXT = (['meet', 'at', 'the', 'station', 'on', 'Thursday'], [[], [], [], [['stadium', .35]], [], []])

    def test_a_fix_gives_its_likeliest_hearings_at_a_peek_and_at_the_end(self):
        for end, rate in (('finish', 16000), ('peek', 16000), ('finish', 48000)):
            with self.subTest(end, rate=rate):
                _, text, hearings = self.say('stadium.wav', self.TEXT, rate, end)
                self.assertIn('stadium', text)
                self.assertIn('stadium', hearings[0][0])
                self.assertFalse(hearings[0][2])
                self.assertEqual([score for _, score, _ in hearings], sorted((score for _, score, _ in hearings), reverse=True))

    def test_a_searched_session_hears_live_what_another_does(self):
        self.assertEqual(self.say('library.wav', self.TEXT)[0], self.say('library.wav')[0])

    def test_a_dictation_after_a_fix_is_the_dictation_before_it(self):
        before = self.say('dictation.wav')
        self.say('stadium.wav', self.TEXT)
        self.assertEqual(self.say('dictation.wav'), before)
        self.assertIsNone(before[2])

    def test_a_missing_library_leaves_a_fix_heard_as_a_dictation(self):
        model = self.session.model
        kept, model.fixes = model.fixes, None
        try:
            with patch('fix_search.LIBRARY', ROOT / 'no-such-library.so'):
                _, text, hearings = self.say('stadium.wav', self.TEXT)
        finally:
            model.fixes = kept
        self.assertIn('stadium', text)
        self.assertIsNone(hearings)


if __name__ == '__main__':
    unittest.main()
