import json, sys
sys.path.insert(0, sys.argv[1] + '/harness')
from rules import checked, elsewhere, apply
from text import words
from core import planted
R = sys.argv[1] + '/results/'
trials = json.load(open(R + 'trials.json'))['trials']
runs = {(r['arm'], r['id']): r for r in map(json.loads, open(R + 'runs.jsonl'))}
lean = {}
for r in map(json.loads, open(R + 'lean.jsonl')):
    lean.setdefault(r['id'], []).append(r['text'])
def bound(window, heard):
    d = checked(window, heard)
    if d is None: return None
    here, _ = elsewhere(window, heard, d[0], d[1])
    if here * 2 > len(heard): return None
    return d
out = []
ids = [t['id'] for t in trials]
for n, t in enumerate(trials):
    run = runs.get(('P', t['id']))
    if not run: continue
    typed = words(run['text'])
    other = words(runs[('P', ids[(n + 1) % len(ids)])]['text'])
    for heard_text in sorted(set(lean.get(t['id'], [])))[:2]:
        heard = words(heard_text)
        for kind in ('far', 'near', 'same', 'elsewhere'):
            base = other if kind == 'elsewhere' else planted(typed, t, kind)
            window = base[-30:]
            d = bound(window, heard)
            out.append(dict(window=window, heard=heard, decision=list(d[:4]) if d else None,
                            result=apply(window, heard, d) if d else None))
json.dump(out, open(sys.argv[2], 'w'), ensure_ascii=False)
print(len(out), sum(o['decision'] is not None for o in out))
