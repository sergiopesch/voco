"""The worker writes each session's listed words as listed, append-only."""
import unittest

from mywords import BOOST
from test_worker_spelling import session


class WorkerMyWordsTests(unittest.TestCase):
    HYPOTHESES = ['Please add git', 'Please add git hub', 'Please add git hub to the colo',
                  'Please add git hub to the color']
    FINAL = 'Please add git hub to the colors.'

    def test_listed_words_are_boosted_and_written_as_listed(self):
        responses, rows = session(self.HYPOTHESES, self.FINAL, spelling='british', words=['GitHub'])
        self.assertEqual(session.model.phrases, ['GitHub'])
        self.assertEqual(session.model.boost, BOOST)
        self.assertEqual([response['text'] for response in responses],
                         [None, 'Please add ', None, 'Please add GitHub to the colo', None,
                          'Please add GitHub to the colours.'])
        # Diagnostics never mention the list, not even how long it is.
        self.assertFalse(any({'text', 'transcript', 'audio', 'words', 'phrases', 'my_words'} & row.keys() for row in rows))
        self.assertFalse(any('GitHub' in str(value) for row in rows for value in row.values()))

    def test_a_start_without_words_is_as_recognised(self):
        responses, rows = session(self.HYPOTHESES, self.FINAL)
        self.assertEqual(session.model.phrases, [])
        self.assertEqual([response['text'] for response in responses][1:], self.HYPOTHESES + [self.FINAL])

    def test_taught_versions_are_written_but_never_boosted(self):
        responses, rows = session(['I met shi', 'I met shivon', 'I met shivon at the'],
                                  'I met Shivon at the theater.', spelling='british', words=['Siobhán'],
                                  heard=[{'heard': 'Shivon', 'writes': 'Siobhán'}])
        self.assertEqual(session.model.phrases, ['Siobhán'])
        self.assertEqual([response['text'] for response in responses][1:],
                         ['I met ', None, 'I met Siobhán at the', 'I met Siobhán at the theatre.'])
        self.assertFalse(any(name in str(value) for row in rows for value in row.values()
                             for name in ('Shivon', 'Siobhán')))
        for heard in ('Shivon', None, [3]):
            with self.subTest(heard=heard):
                responses, rows = session(['the color'], 'the color', words=['Siobhán'], heard=heard)
                self.assertTrue(all('error' in response for response in responses))
                self.assertEqual(rows[0]['error_code'], 'invalid_words')

    def test_a_fixs_words_are_boosted_but_written_as_heard(self):
        # `git` typed at a sentence's start must not capitalise the others, and a
        # listed word leans once, under the list's own spelling.
        responses, rows = session(['the git', 'the git hub color'], 'the git hub color', spelling='british',
                                  words=['Git Hub'], lean=['The', 'Color', 'git', 'GIT HUB', 'C++'])
        self.assertEqual(session.model.phrases, ['Git Hub', 'The', 'Color', 'git'])
        self.assertEqual(responses[-1]['text'], 'the Git Hub colour')
        self.assertFalse(any('Color' in str(value) for row in rows for value in row.values()))
        for lean in ('The', [3], None):
            with self.subTest(lean=lean):
                responses, rows = session(['the color'], 'the color', lean=lean)
                self.assertTrue(all('error' in response for response in responses))
                self.assertEqual(rows[0]['error_code'], 'invalid_words')

    def test_unusable_entries_are_skipped_and_a_malformed_list_rejects_the_start(self):
        # Of two entries that match alike, both are boosted and the first one's spelling is written.
        responses, rows = session(['the git hub'], 'the git hub', words=['C++', 'GitHub', 'github'])
        self.assertEqual(responses[-1]['text'], 'the GitHub')
        self.assertEqual(session.model.phrases, ['GitHub', 'github'])
        for words in ('GitHub', [3], None):
            with self.subTest(words=words):
                responses, rows = session(['the color'], 'the color', words=words)
                self.assertTrue(all('error' in response for response in responses))
                self.assertEqual(rows[0]['error_code'], 'invalid_words')


if __name__ == '__main__':
    unittest.main()
