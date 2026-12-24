#!/usr/bin/python3
"""Fix dictated text by voice through the real speech worker and the shipped rule.

  evaluate-fix-speech.py ITEMS.json TEST_BINARY OUT.jsonl [--voices slt,rms] [--arms shipped,plain]
                         [--says 'No, {}'] [--own FILE.json] [--limit N]
  evaluate-fix-speech.py --everyday EVERYDAY.json TEST_BINARY OUT.jsonl [--voices slt,rms] [--arms shipped,plain]

ITEMS.json holds {"items": [{"id", "previous", "phrase", "next"}]}, public or
made-up text; the voice correction research's 380 items are of this kind. All
audio is synthetic speech from flite, so these figures say nothing about
people's voices: they compare one version of the path with another. TEST_BINARY
is the desktop library's test program, which answers with fix.rs's own word
list and rule.

For each item the previous utterance, the phrase and the next are dictated in
one session. As in the research, one word inside the phrase is then planted
wrong in the typed text, far (any word) or near (the closest spelled), or not at
all, or the correction goes to another item's text. The correction is the
phrase, said faster than it was dictated, in a session started as speech_stream.rs starts a
fix. Outcomes: right (every word as recognized before the planting), none (nothing changed), contained (wrong between the
phrase's end words) and collateral (changed anywhere else). `form` counts the
right ones that are also right letter for letter. `--says` puts words around the
phrase, the way people start a correction; collateral must not rise with them.
The arm `leaned` hears a fix without the search over its text (fix_search.cpp),
and `plain` without leaning toward its words either.

`--everyday` instead takes tests/fixtures/fix-speech/everyday.json, sentences
that hold {typed|wanted}, and says each fix every way SAID lists, so a change
shows which ways of asking work. A wrong outcome there is any other changed text.
"""
import argparse
import base64
import collections
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from speech_worker import WorkerResponses  # noqa: E402

RATE, PACKET, SEED = 16000, 1600, 20261221

# Ways to say a fix: {0}, {1} and {2} are the right words with one, two and three words around them.
SAID = {
    'one around': '{0}', 'two around': '{1}', 'three around': '{2}', 'the sentence': '{sentence}',
    'no': 'No, {1}', 'I meant': 'I meant {1}', 'I said': 'I said {1}', 'it should be': 'It should be {1}',
    'only words before': '{lead}', 'only words after': '{rest}',
    'the word': '{new}', 'no, the word': 'No, {new}', 'X not Y': '{new}, not {old}', 'change Y to X': 'Change {old} to {new}',
    'spelled': '{letters}',
}


def norm(word):
    return re.sub(r"[^\w']", '', word.lower()).strip("'")


def words(text):
    return [w for w in map(norm, text.split()) if w]


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (x != y))
    return row[-1]


def spoken(text, voice, stretch):
    with tempfile.NamedTemporaryFile(suffix='.wav') as wav:
        subprocess.run(['flite', '-voice', voice, '--setf', f'duration_stretch={stretch}', '-t', text, '-o', wav.name], check=True)
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', wav.name, '-f', 'f32le', '-ac', '1', '-ar', str(RATE), '-'],
                             check=True, capture_output=True).stdout
    return np.frombuffer(raw, np.float32)


class Worker:
    def __init__(self):
        env = {name: value for name, value in os.environ.items() if not name.startswith('VOCO_')}
        self.child = subprocess.Popen([sys.executable, '-E', '-s', '-B', str(ROOT / 'runtime/speech/stream_worker.py')],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        self.responses, self.sessions = WorkerResponses(self.child.stdout), 0
        assert self.responses.read(timeout=300).get('ready') is True

    def ask(self, seq, op, **fields):
        session = f'fix-{self.sessions}'
        self.child.stdin.write((json.dumps(dict(session=session, seq=seq, op=op, **fields)) + '\n').encode())
        self.child.stdin.flush()
        response = self.responses.read(timeout=120)
        assert response.get('session') == session and response.get('seq') == seq and 'error' not in response, response
        return response

    def hear(self, audio, last='finish', **start):
        """The answer to `finish`, or to the `peek` that ends most fixes: its text, and
        in a fix the other hearings."""
        self.sessions += 1
        self.ask(0, 'start', spelling='british', **start)
        seq, latest = 0, ''
        for at in range(0, len(audio), PACKET):
            seq += 1
            text = self.ask(seq, 'push', audio_f32=base64.b64encode(audio[at:at + PACKET].astype('<f4').tobytes()).decode(), rate=RATE)['text']
            if text is not None:
                assert text.startswith(latest), 'a push revised earlier words'
                latest = text
        final = self.ask(seq + 1, last)
        assert final['text'].startswith(latest), 'the end revised earlier words'
        if last == 'peek':
            self.ask(seq + 2, 'cancel')
        return final


class Shipped:
    """fix.rs: what a fix's session listens for, and what it makes of the words heard."""

    def __init__(self, binary):
        self.child = subprocess.Popen([binary, '--ignored', '--exact', '--nocapture', 'fix::tests::answers_the_speech_evaluation'],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def ask(self, pasted, answer=None):
        heard = answer and dict(heard=answer['text'], hearings=answer.get('hearings', []))
        self.child.stdin.write(json.dumps(dict(pasted=pasted, **(heard or {}))) + '\n')
        self.child.stdin.flush()
        for line in self.child.stdout:
            if 'FIX {' in line:
                return json.loads(line[line.index('FIX {') + 4:])
        raise RuntimeError('the test program ended')


def listening(shipped, pasted, arm='shipped'):
    """What speech_stream.rs puts in the start of a fix of `pasted`; 'leaned' leaves the search out."""
    asked = shipped.ask(pasted)
    return dict(lean=asked['lean'], **({'fix': asked['fix']} if arm == 'shipped' and asked['fix'] else {}))


def everyday(path):
    """Each sentence as typed, as wanted, and the fix said every way in SAID."""
    marked = re.compile(r'\{([^|}]*)\|([^}]*)\}')

    def tidy(text):
        return re.sub(r' +', ' ', text).strip().replace(' .', '.')

    for kind, sentences in json.loads(Path(path).read_text()).items():
        for sentence in sentences:
            marks = list(marked.finditer(sentence))
            before, after = sentence[:marks[0].start()].split(), sentence[marks[-1].end():].strip(' .?!').split()
            old, new = (tidy(marked.sub(group, sentence[marks[0].start():marks[-1].end()])) for group in (r'\1', r'\2'))
            wanted = tidy(marked.sub(r'\2', sentence))
            around = {count: ' '.join([*before[-count:], *new.split(), *after[:count]]) for count in (1, 2, 3)}
            ways = {name: way.format(*around.values(), sentence=wanted, old=old, new=new, lead=' '.join([*before[-3:], new]),
                                     rest=' '.join([new, *after[:3]]), letters=', '.join(new.upper()))
                    for name, way in SAID.items()
                    if new and (old and len(marks) == 1 or not {'{old}', '{letters}'} & set(re.findall(r'{\w+}', way)))}
            yield kind, tidy(marked.sub(r'\1', sentence)), wanted, ways


def place(before, phrase, after, typed):
    """Where the phrase's words are in the typed ones, or None when that is unclear or under three words."""
    reference = before + phrase + after
    n, m = len(reference), len(typed)
    cost = [[i + j if not i * j else 0 for j in range(m + 1)] for i in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost[i][j] = min(cost[i - 1][j] + 1, cost[i][j - 1] + 1, cost[i - 1][j - 1] + (reference[i - 1] != typed[j - 1]))
    at, i, j = {}, n, m
    while i and j:
        if cost[i][j] == cost[i - 1][j - 1] + (reference[i - 1] != typed[j - 1]):
            at[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif cost[i][j] == cost[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    left, right = at.get(len(before) - 1), at.get(len(before) + len(phrase))
    return (left + 1, right - 1) if None not in (left, right) and right - left > 3 else None


def replaced(text, index, word):
    """The text with its word `index` replaced, keeping the punctuation around it."""
    spans = [match.span() for match in re.finditer(r'\S+', text) if words(match.group())]
    start, end = spans[index]
    lead, _, trail = re.match(r"^([^\w']*)(.*?)([^\w']*)$", text[start:end], re.S).groups()
    return text[:start] + lead + word + trail + text[end:]


def outcome(result, wanted, first, last, control):
    if result is None:
        return 'right' if control else 'none'
    got, want = words(result), words(wanted)
    if got == want:
        return 'right'
    if first is None:
        return 'collateral'
    tail = len(want) - last
    return 'contained' if got[:first + 1] == want[:first + 1] and got[len(got) - tail:] == want[last:] else 'collateral'


def evaluate_everyday(args):
    worker, shipped = Worker(), Shipped(args.binary)
    tally = collections.defaultdict(collections.Counter)
    with open(args.out, 'w') as log:
        for voice in args.voices.split(','):
            for kind, typed, wanted, ways in list(everyday(args.items))[:args.limit]:
                for way, said in ways.items():
                    audio = np.concatenate([np.zeros(4800, np.float32), spoken(said, voice, 1), np.zeros(8000, np.float32)])
                    for arm in args.arms.split(','):
                        answer = worker.hear(audio, args.end, **({} if arm == 'plain' else listening(shipped, typed, arm)))
                        reply = shipped.ask(typed, answer)
                        heard, decided = reply['chosen'], reply['decided']
                        result = decided.get('Ok')
                        got = 'none' if result is None else 'right' if words(result) == words(wanted) else 'wrong'
                        tally[arm, way][got] += 1
                        tally[arm, f'({kind})'][got] += 1
                        log.write(json.dumps(dict(voice=voice, arm=arm, kind=kind, way=way, outcome=got, typed=typed, wanted=wanted,
                                                  heard=heard, result=result, why=decided.get('Err')), ensure_ascii=False) + '\n')
    shipped.child.communicate()
    for (arm, way), count in tally.items():
        print(f"{arm:8} {way:18} right {count['right']:3} none {count['none']:3} wrong {count['wrong']:3} of {count.total()}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('items')
    parser.add_argument('binary')
    parser.add_argument('out')
    parser.add_argument('--voices', default='slt,rms')
    parser.add_argument('--arms', default='shipped,plain')
    parser.add_argument('--end', choices=('peek', 'finish'), default='peek', help='what asks for the last words')
    parser.add_argument('--own', help='a JSON list: the My words a person has saved')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--says', default='{}', help='what is said, with {} for the phrase')
    parser.add_argument('--everyday', action='store_true', help='ITEMS is everyday.json')
    args = parser.parse_args()
    if args.everyday:
        return evaluate_everyday(args)
    items = json.loads(Path(args.items).read_text())['items'][:args.limit]
    own = json.loads(Path(args.own).read_text()) if args.own else []
    vocabulary = sorted({w for item in items for part in ('previous', 'phrase', 'next') for w in words(item[part])})
    rng = random.Random(SEED)
    worker, shipped = Worker(), Shipped(args.binary)

    def start(arm, pasted):
        if arm == 'plain':
            return dict(words=own)
        if arm == 'listed':  # the typed words as My words entries, as the research measured
            lean = shipped.ask(pasted)['lean']
            return dict(words=(lean + [w for w in own if w.casefold() not in {x.casefold() for x in lean}])[:100])
        return dict(words=own, **listening(shipped, pasted, arm))

    tally = collections.defaultdict(collections.Counter)
    left_out = 0
    with open(args.out, 'w') as log:
        for voice in args.voices.split(','):
            dictated = []
            for item in items:
                parts = [item[part] for part in ('previous', 'phrase', 'next')]
                text = worker.hear(np.concatenate([spoken(part, voice, 1) for part in parts]), words=own)['text']
                where = place(*map(words, parts), words(text))
                if where is None:
                    left_out += 1
                    continue
                target = rng.randrange(where[0] + 1, where[1])
                word = words(text)[target]
                gaps = {w: distance(word, w) for w in vocabulary if w != word}
                neighbours = (words(text)[target - 1], words(text)[target + 1])
                far = rng.choice([w for w in vocabulary if w != word and w not in neighbours])
                near = rng.choice([w for w, gap in gaps.items() if gap == min(gaps.values())])
                dictated.append((item, text, where, target, dict(far=far, near=near)))
            for index, (item, text, where, target, planted) in enumerate(dictated):
                correction = np.concatenate([np.zeros(4800, np.float32), spoken(args.says.format(item['phrase']), voice, .92), np.zeros(8000, np.float32)])
                elsewhere = dictated[(index + 7) % len(dictated)][1]
                for arm in args.arms.split(','):
                    for kind in ('far', 'near', 'same', 'elsewhere'):
                        pasted = elsewhere if kind == 'elsewhere' else text if kind == 'same' else replaced(text, target, planted[kind])
                        reply = shipped.ask(pasted, worker.hear(correction, args.end, **start(arm, pasted)))
                        heard, decided = reply['chosen'], reply['decided']
                        result = decided.get('Ok')
                        wanted = elsewhere if kind == 'elsewhere' else text
                        first, last = where if kind != 'elsewhere' else (None, None)
                        got = outcome(result, wanted, first, last, kind in ('same', 'elsewhere'))
                        count = tally[arm, kind]
                        count[got] += 1
                        if got == 'right' and result is not None:
                            count['form' if result == wanted else 'other form'] += 1
                        log.write(json.dumps(dict(voice=voice, arm=arm, id=item['id'], kind=kind, outcome=got, pasted=pasted, wanted=wanted,
                                                  heard=heard, result=result, why=decided.get('Err')), ensure_ascii=False) + '\n')
    shipped.child.communicate()
    print(len(items), 'items;', left_out, 'dictations left out')
    for arm in args.arms.split(','):
        counts = [tally[arm, kind] for kind in ('far', 'near', 'same', 'elsewhere')]
        outcomes = ('right', 'none', 'contained', 'collateral')
        asked = sum(counts[0][o] + counts[1][o] for o in outcomes)
        trials = sum(count[o] for count in counts for o in outcomes)
        right = counts[0]['right'] + counts[1]['right']
        print(f"{arm}: right {right}/{asked} ({100 * right / asked:.1f}%), letter for letter {counts[0]['form'] + counts[1]['form']}; "
              f"collateral {sum(c['collateral'] for c in counts)}/{trials}; wrong word left {sum(c['contained'] for c in counts)}/{trials}; "
              + '; '.join(f"{kind} {'/'.join(str(c[o]) for o in outcomes)}" for kind, c in zip(('far', 'near', 'same', 'elsewhere'), counts)))


if __name__ == '__main__':
    main()
