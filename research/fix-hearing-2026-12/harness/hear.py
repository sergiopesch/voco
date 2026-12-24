#!/usr/bin/env python3
"""Hears fixes as the product does: JSON lines {"audio": 16 kHz wav, "typed": text} in, one JSON line each out.

  /tmp/words/venv/bin/python /tmp/team/out/hear/hear.py [--end peek|finish] [--arm shipped|leaned] < in.jsonl > out.jsonl

Out: the input's fields and `text` (the recognizer's own words), `hearings` ([words, natural log
likelihood, whether beside the text's graph], best first), `heard` (what Rust chooses, which the rule
gets) and `decided` ({"Ok": fixed text} or {"Err": why}). `leaned` is the recognizer without the search.
"""
import argparse, importlib.util, json, sys
from pathlib import Path
import numpy as np, wave
def load(path):
    spec = importlib.util.spec_from_file_location('evaluate', path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
def main():
    p = argparse.ArgumentParser(); p.add_argument('--end', default='peek'); p.add_argument('--arm', default='shipped')
    p.add_argument('--root', default='/home/claude/wt/hear'); p.add_argument('--binary', default='/tmp/team/out/hear/build/fixrule'); a = p.parse_args()
    sys.path.insert(0, a.root + '/scripts'); E = load(a.root + '/scripts/evaluate-fix-speech.py'); W, R = E.Worker(), E.Shipped(a.binary)
    for line in sys.stdin:
        x = json.loads(line)
        if x['audio'].endswith('.npy'): s = np.load(x['audio']); s = s.astype(np.float32) / 32768 if s.dtype == np.int16 else s.astype(np.float32)
        else:
            with wave.open(x['audio']) as w:
                assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, 'needs 16 kHz mono 16-bit wav'
                s = np.frombuffer(w.readframes(w.getnframes()), '<i2').astype(np.float32) / 32768
        g = W.hear(s, a.end, **E.listening(R, x['typed'], a.arm)); d = R.ask(x['typed'], g)
        print(json.dumps({**x, 'text': g['text'], 'hearings': g.get('hearings', []), 'heard': d['chosen'], 'decided': d['decided']}, ensure_ascii=False), flush=True)
main()
