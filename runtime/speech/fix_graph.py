"""What a person may say to fix one text, as a graph of the recognizer's tokens.

A fix is a few words of the dictation with one of them changed, most often to a
word that sounds like the typed one, after an opening such as "no, I meant" or
naming both words, as in "change beach to pier". fix_search.cpp searches the
sound of a fix over this graph, which makes such phrases likelier than others
and still lets any word stand in the changed place. Words beside the graph
compete at the cost NOTHING_LIKE_IT, so a person who says something else is
heard as before.

Costs are natural logs, chosen on synthetic fixes and checked on other voices
and sentences (research/fix-hearing-2026-12).
"""

# Labels that stand for the likeliest tokens of a kind, as fix_search.cpp's Label.
WORD_START, WORD_INSIDE, ANYTHING, PUNCTUATION = -1, -2, -3, -4
NEVER = -1e30

# An everyday word in a typed one's place: at once, and for each unit of how
# different they sound (by_sound.rs's `unalike`, 0 the same and 1 nothing alike).
SOUNDS_LIKE, LESS_ALIKE = .5, -10.
# Any other word there, and any more words after it.
OTHER_WORD, MORE_WORDS = -3., -4.
# A word added, one left out, and a second change in the same phrase.
ADDED, LEFT_OUT, SECOND = -4., -3., -3.
# Naming both words, and spelling the new one letter by letter.
NAMED, SPELLED = -1., -2.
NAMED_OTHER = OTHER_WORD * .6
NOTHING_LIKE_IT = -6.

OPENINGS = tuple(tuple(opening.split()) for opening in (
    'no|sorry|um|uh|oh|wait|actually|I meant|I mean|I said|it should be|that should be|should be|'
    "it's|make it|change it to|change that to|it should say|no I meant|no I said|sorry I meant|"
    "no it should be|no it's|I meant to say").split('|'))
LETTERS = 'abcdefghijklmnopqrstuvwxyz'
MAX_WORDS = 30


def forms(word):
    """A word as written, and with its first letter the other way: the
    recognizer capitalizes what it takes for the start of a sentence."""
    other = word[:1].swapcase() + word[1:]
    return [word] if other == word or word == 'I' or word.startswith("I'") else [word, other]


def plain(text):
    """A hearing's words as the rule compares them, without case or marks."""
    return tuple(filter(None, (''.join(c for c in word.lower() if c.isalnum() or c in "_'").strip("'")
                               for word in text.split())))


class Graph:
    """Flat arrays for voco_fix_start: arcs of state s are first[s]..first[s + 1]."""
    def __init__(self, arcs, finals, start, free):
        self.start, self.free, self.final = start, free, finals
        self.first, self.label, self.to, self.cost = [0], [], [], []
        for state in arcs:
            for label, to, cost in state:
                self.label.append(label)
                self.to.append(to)
                self.cost.append(cost)
            self.first.append(len(self.label))


class Builder:
    def __init__(self, tokens):
        self.tokens = tokens
        self.arcs, self.finals, self.joined = [], [], []

    def state(self, final=False):
        """A new state; a phrase may end in one that is final, after any mark."""
        self.arcs.append([])
        self.finals.append(0. if final else NEVER)
        return len(self.arcs) - 1

    def pausing(self, final=False):
        """A state between words, where the recognizer may write a mark."""
        at = self.state(final)
        self.arc(at, PUNCTUATION, at)
        return at

    def arc(self, start, label, end, cost=0.):
        self.arcs[start].append((label, end, cost))

    def also(self, start, end):
        """Whatever leaves `end` leaves `start` too."""
        self.joined.append((start, end))

    def word(self, start, word, end, cost=0.):
        for form in forms(word):
            self.path(start, self.tokens[form], end, cost)

    def path(self, start, tokens, end, cost):
        for at, token in enumerate(tokens):
            following = end if at == len(tokens) - 1 else self.state()
            self.arc(start, token, following, 0. if at else cost)
            start = following

    def phrase(self, start, words, end, cost=0.):
        for at, word in enumerate(words):
            following = end if at == len(words) - 1 else self.state()
            self.word(start, word, following, 0. if at else cost)
            start = following

    def choice(self, start, words, end):
        """One of many words with a cost each, sharing their beginnings."""
        costs = {}
        for word, cost in words:
            for form in forms(word):
                tokens = tuple(self.tokens[form])
                if tokens:
                    costs[tokens] = max(cost, costs.get(tokens, NEVER))
        after = {(): start}
        for tokens, cost in costs.items():
            for at in range(1, len(tokens)):
                if tokens[:at] not in after:
                    after[tokens[:at]] = self.state()
                    self.arc(after[tokens[:at - 1]], tokens[at - 1], after[tokens[:at]])
            self.arc(after[tokens[:-1]], tokens[-1], end, cost)

    def any_words(self, start, end, cost):
        """Any word at all, then what `end` allows, or more words."""
        inside = self.state(self.finals[end] > NEVER)
        self.arc(start, WORD_START, inside, cost)
        self.arc(inside, WORD_INSIDE, inside)
        self.arc(inside, WORD_START, inside, MORE_WORDS)
        self.also(inside, end)

    def done(self, start, free):
        for _ in range(3):  # joined states lead to others at most this deep
            for state, other in self.joined:
                have = set(self.arcs[state])
                self.arcs[state] += [arc for arc in self.arcs[other] if arc not in have]
                self.finals[state] = max(self.finals[state], self.finals[other])
        self.finals[start] = NEVER
        return Graph(self.arcs, self.finals, start, free)


def spoken(typed, near):
    """Every word whose tokens the graph needs."""
    words = {'I', 'not', 'to', 'with', 'for', 'change', 'replace', 'swap', 'switch'}
    words.update(word for opening in OPENINGS for word in opening)
    words.update(typed)
    words.update(word for words_near in near for word, _ in words_near)
    forms_needed = {form for word in words for form in forms(word)}
    # A letter said alone begins a word; one after another letter may not.
    forms_needed.update(letter.upper() for letter in LETTERS)
    return sorted(forms_needed)


def build(typed, near, tokens, inside):
    """The graph for the words `typed`, where near[i] lists the everyday words
    that sound like typed[i] with how different they sound. `tokens` gives the
    tokens of each of spoken()'s words, `inside` a letter's token within a word."""
    typed, near = typed[-MAX_WORDS:], near[-MAX_WORDS:]
    b, count = Builder(tokens), len(typed)
    alike = [[(word, SOUNDS_LIKE + LESS_ALIKE * apart if apart > 0 else 0.) for word, apart in words]
             for words in near]
    named = [[(word, cost - .7 * SOUNDS_LIKE) for word, cost in words] for words in alike]

    start, opened = b.state(), b.pausing()
    b.also(start, opened)
    free = b.state(True)
    b.arc(free, ANYTHING, free)
    b.arc(start, ANYTHING, free, NOTHING_LIKE_IT)
    for opening in OPENINGS:
        b.phrase(start, opening, opened)

    # The words as typed: before any change, after one, and after two.
    before, after, last = ([b.pausing(True) for _ in range(count + 1)] for _ in range(3))
    for i, word in enumerate(typed):
        for row in (before, after, last):
            b.word(row[i], word, row[i + 1])
        b.also(opened, before[i])
        if alike[i]:
            b.choice(before[i], alike[i], after[i + 1])
            b.choice(after[i], [(other, cost + SECOND) for other, cost in alike[i]], last[i + 1])
        b.any_words(before[i], after[i + 1], OTHER_WORD)
        b.any_words(before[i], after[i], ADDED)
        b.any_words(after[i], last[i + 1], OTHER_WORD + SECOND)
        if i + 2 <= count:
            b.any_words(before[i], after[i + 2], OTHER_WORD + ADDED * .5)
        if i + 1 < count:
            b.word(before[i], typed[i + 1], after[i + 2], LEFT_OUT)
    spell(b, opened, alike, tokens, inside)
    name(b, start, typed, alike, named)
    return b.done(start, free)


def spell(b, opened, alike, tokens, inside):
    """"P I E R", or "pier, P I E R"."""
    costs = {}
    for words in alike:
        for word, cost in words:
            if len(word) > 2 and all(letter in LETTERS for letter in word):
                costs[word] = max(cost, costs.get(word, NEVER))
    said = {'': b.state()}
    b.also(opened, said[''])
    for word, cost in costs.items():
        for end in range(1, len(word) + 1):
            if word[:end] in said:
                continue
            at = said[word[:end]] = b.pausing()
            letter = word[end - 1].upper()
            alone = tokens[letter]
            for token in ([alone[0]] if len(alone) == 1 else []) + ([inside[letter]] if letter in inside else []):
                b.arc(said[word[:end - 1]], token, at, SPELLED if end == 1 else 0.)
        b.finals[said[word]] = max(b.finals[said[word]], cost)
    for words in alike:
        if words:
            whole = b.pausing()
            b.also(whole, said[''])
            b.choice(opened, [(word, cost + SPELLED) for word, cost in words], whole)


def name(b, start, typed, alike, named):
    """"Change beach to pier", "not beach, pier" and "pier, not beach"."""
    end, verb, no = b.pausing(True), b.state(), b.state()
    for word in ('change', 'replace', 'swap', 'switch'):
        b.word(start, word, verb, NAMED)
    b.word(start, 'not', no, NAMED)
    for i, word in enumerate(typed):
        for length in range(1, min(3, len(typed) - i) + 1):
            old, new = b.state(), b.state()
            b.phrase(verb, typed[i:i + length], old)
            for to in ('to', 'with', 'for'):
                b.word(old, to, new, -1. if to == 'for' else 0.)
            b.any_words(new, end, NAMED_OTHER)
            if length > 1:
                continue
            if alike[i]:
                b.choice(new, named[i], end)
            if i:  # "change beach to the pier"
                beside = b.state()
                b.word(new, typed[i - 1], beside, -1.)
                b.any_words(beside, end, NAMED_OTHER)
                if alike[i]:
                    b.choice(beside, named[i], end)
        wrong, right, but = b.pausing(), b.pausing(), b.state()
        b.word(no, word, wrong)
        b.any_words(wrong, end, NAMED_OTHER)
        b.any_words(start, right, NAMED_OTHER + NAMED)
        if alike[i]:
            b.choice(wrong, named[i], end)
            b.choice(start, [(other, cost + NAMED) for other, cost in named[i]], right)
        b.word(right, 'not', but)
        b.word(but, word, end)
