"""ctypes side of fix_search.cpp: hears a fix as what its text makes likely.

Loaded at a fix, never for a dictation. A missing or refused library leaves a
fix heard as a dictation is.
"""
import ctypes as c
from pathlib import Path

import numpy as np

import fix_graph

LIBRARY = Path(__file__).resolve().parent / 'libvoco_fix.so'
# The hearings the desktop chooses among (fix_hearing.rs). The search returns
# more: the same words at several places of the graph, and with other marks.
MOST, SEARCHED = 24, 400


class FixSearch:
    def __init__(self, recognizer, model_path):
        lib = c.CDLL(str(LIBRARY))

        def function(name, arguments, result):
            f = getattr(lib, name)
            f.argtypes, f.restype = arguments, result
            return f
        ints, floats = c.POINTER(c.c_int), c.POINTER(c.c_float)
        opening = function('voco_fix_open', [c.c_void_p, c.c_char_p], c.c_void_p)
        self._close = function('voco_fix_close', [c.c_void_p], None)
        self._error = function('voco_fix_error', [c.c_void_p], c.c_char_p)
        self._tokens = function('voco_fix_tokens', [c.c_void_p, c.c_char_p, ints, c.c_int], c.c_int)
        self._start = function('voco_fix_start', [c.c_void_p, c.c_void_p, c.c_int, ints, ints, ints, floats,
                                                  floats, c.c_int, c.c_int], c.c_void_p)
        self._heard = function('voco_fix_heard', [c.c_void_p, c.c_int], c.c_int)
        self._text = function('voco_fix_text', [c.c_void_p, c.c_int, floats, c.POINTER(c.c_bool)], c.c_char_p)
        self._forget = function('voco_fix_forget', [c.c_void_p], None)
        self.fixer = opening(recognizer, str(model_path).encode())
        if not self.fixer:
            raise RuntimeError('fix search unavailable')
        # A letter within a word, which a word cut in two shows: "xP" is x and P.
        self.inside = {}
        letters = [letter.upper() for letter in fix_graph.LETTERS]
        for letter, tokens in zip(letters, self.tokens(['x' + letter for letter in letters])):
            if len(tokens) == 2:
                self.inside[letter] = tokens[1]

    def tokens(self, words):
        """The model's tokens of each word."""
        text = '\n'.join(words).encode()
        room = 2 * len(text) + 2 * len(words) + 8
        out = (c.c_int * room)()
        if self._tokens(self.fixer, text, out, room) > room:
            raise RuntimeError('fix search unavailable')
        flat, at, each = out[:room], 0, []
        for _ in words:
            count = flat[at]
            each.append(flat[at + 1:at + 1 + count])
            at += 1 + count
        return each

    def start(self, options, typed, near):
        """The C API's stream for a fix of the words `typed`; fix_graph.build says what `near` is."""
        words = fix_graph.spoken(typed, near)
        tokens = dict(zip(words, self.tokens(words)))
        graph = fix_graph.build(typed, near, tokens, self.inside)

        def array(values, kind, pointer):
            return np.asarray(values, kind).ctypes.data_as(c.POINTER(pointer))
        stream = self._start(
            self.fixer, c.byref(options), len(graph.final), array(graph.first, np.int32, c.c_int),
            array(graph.label, np.int32, c.c_int), array(graph.to, np.int32, c.c_int),
            array(graph.cost, np.float32, c.c_float), array(graph.final, np.float32, c.c_float),
            graph.start, graph.free)
        if not stream:
            raise RuntimeError('fix search unavailable')
        return stream

    def heard(self):
        """[(text, score, beside the graph)], best first: the same words once within
        the graph and once beside it, at the summed likelihood of every way to
        reach them."""
        together = {}
        score, beside = c.c_float(), c.c_bool()
        for at in range(self._heard(self.fixer, SEARCHED)):
            text = self._text(self.fixer, at, c.byref(score), c.byref(beside)).decode(errors='ignore').strip()
            words = (fix_graph.plain(text), beside.value)
            if words in together:
                together[words][1] = float(np.logaddexp(together[words][1], score.value))
            else:
                together[words] = [text, score.value, beside.value]
        return sorted(map(tuple, together.values()), key=lambda hearing: -hearing[1])[:MOST]

    def forget(self):
        self._forget(self.fixer)

    def close(self):
        if self.fixer:
            self._close(self.fixer)
            self.fixer = None
