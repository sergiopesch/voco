"""The graph of what a person may say to fix a text, walked without the model."""
import math
import unittest

import fix_graph
from fix_graph import ANYTHING, NEVER, PUNCTUATION, WORD_INSIDE, WORD_START, build, forms, plain, spoken

TYPED = ['Meet', 'at', 'the', 'beach', 'on', 'Sunday']
NEAR = [[], [], [], [['peach', .1], ['bench', .3]], [], []]


class Tokens(dict):
    """A token for each word and letter, and two for a long word, as a tokenizer has."""
    def __init__(self, words):
        self.names = []
        super().__init__((word, self.number('_' + word[:4]) + (self.number(word[4:]) if word[4:] else []))
                         for word in words)

    def number(self, name):
        if name not in self.names:
            self.names.append(name)
        return [self.names.index(name)]


class FixGraphTests(unittest.TestCase):
    def setUp(self):
        words = spoken(TYPED, NEAR)
        self.tokens = Tokens(words)
        self.other = 9000  # a word's token that no word above has
        self.graph = build(TYPED, NEAR, self.tokens, {letter: 5000 + ord(letter) for letter in 'PEACHBN'})

    def best(self, said, beside=False):
        """The least cost of saying these words, or None where the graph has no way to."""
        labels = []
        for word in said.split():
            labels += {',': [('mark', None)], '*': [(self.other, WORD_START)],
                       '**': [(self.other, WORD_START), (self.other, WORD_INSIDE)]}.get(
                word, [(token, WORD_START if at == 0 else WORD_INSIDE) for at, token in enumerate(self.tokens.get(word, []))])
        g, at = self.graph, {self.graph.start: 0.}
        for token, kind in labels:
            following = {}
            for state, score in at.items():
                for arc in range(g.first[state], g.first[state + 1]):
                    label = g.label[arc]
                    fits = label == PUNCTUATION if token == 'mark' else label in (token, kind) or label == ANYTHING
                    if fits:
                        end = g.to[arc]
                        following[end] = max(following.get(end, -math.inf), score + g.cost[arc])
            at = following
        ends = [score + g.final[state] for state, score in at.items()
                if g.final[state] > NEVER / 2 and (state == g.free) == beside]
        return max(ends, default=None)

    def test_words_as_typed_and_a_word_that_sounds_like_one_are_likely(self):
        self.assertEqual(self.best('at the beach on'), 0)
        near = self.best('at the peach on')
        self.assertAlmostEqual(near, fix_graph.SOUNDS_LIKE + fix_graph.LESS_ALIKE * .1)
        self.assertGreater(near, self.best('at the bench on'))
        self.assertGreater(self.best('at the bench on'), self.best('at the ** on'))

    def test_any_other_word_may_stand_in_the_place_and_words_may_come_and_go(self):
        self.assertEqual(self.best('at the ** on'), fix_graph.OTHER_WORD)
        self.assertEqual(self.best('at the * * on'), fix_graph.OTHER_WORD + fix_graph.MORE_WORDS)
        self.assertEqual(self.best('at the * beach on'), fix_graph.ADDED)
        self.assertEqual(self.best('at beach on'), fix_graph.LEFT_OUT)

    def test_openings_marks_and_either_first_letter(self):
        for said in ('no , at the peach on', 'No I meant the peach', 'it should be peach', 'At the Peach on', 'peach'):
            with self.subTest(said):
                self.assertAlmostEqual(self.best(said), self.best('at the peach on'))

    def test_naming_both_words(self):
        alike = fix_graph.LESS_ALIKE * .1 + .3 * fix_graph.SOUNDS_LIKE
        for said in ('change beach to peach', 'replace beach with peach', 'not beach , peach', 'peach , not beach'):
            with self.subTest(said):
                self.assertAlmostEqual(self.best(said), fix_graph.NAMED + alike)
        self.assertAlmostEqual(self.best('change beach to *'), fix_graph.NAMED + fix_graph.NAMED_OTHER)
        self.assertLess(self.best('change beach to'), self.best('change beach to *'))

    def test_letters_spell_only_words_that_sound_like_one(self):
        spelled = self.best("it's P E A C H")
        self.assertAlmostEqual(spelled, fix_graph.SPELLED + fix_graph.SOUNDS_LIKE + fix_graph.LESS_ALIKE * .1)
        self.assertLess(self.best('peach , P E A C H'), spelled)
        self.assertLess(self.best("it's P E A C"), fix_graph.NOTHING_LIKE_IT)

    def test_anything_else_is_beside_the_graph_at_a_cost(self):
        self.assertLess(self.best('Sunday the at beach Meet on'), fix_graph.NOTHING_LIKE_IT)
        self.assertEqual(self.best('Sunday the at beach Meet on', beside=True), fix_graph.NOTHING_LIKE_IT)
        self.assertEqual(self.best('at the beach on', beside=True), fix_graph.NOTHING_LIKE_IT)

    def test_only_the_last_words_are_listened_for(self):
        typed = ['word'] * 50
        words = spoken(typed, [[]] * 50)
        graph = build(typed, [[]] * 50, Tokens(words), {})
        longest = build(typed[:fix_graph.MAX_WORDS], [[]] * fix_graph.MAX_WORDS, Tokens(words), {})
        self.assertEqual(len(graph.final), len(longest.final))

    def test_words_as_written(self):
        self.assertEqual(forms('beach'), ['beach', 'Beach'])
        self.assertEqual(forms('Sunday'), ['Sunday', 'sunday'])
        self.assertEqual(forms('I'), ['I'])
        self.assertEqual(forms("I'm"), ["I'm"])
        self.assertEqual(plain("No, I 'meant' Zoë's -- pier."), ('no', 'i', 'meant', "zoë's", 'pier'))


if __name__ == '__main__':
    unittest.main()
