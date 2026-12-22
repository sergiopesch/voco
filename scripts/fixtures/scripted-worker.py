"""A stand-in for runtime/speech/stream_worker.py that hears a script, not the sound.

It speaks worker_main.py's protocol and writes the sentence in say.txt beside it, one word for
every 0.3 s of sound louder than silence, or for the seconds a first word such as `@0.1` names, and
all of them at a peek or the finish. A soak or a race
between a key and a paste then runs on a busy machine too, where the model can't keep up. What it
proves is the keys, the typing and the change, never recognition.
"""
import base64
import json
from pathlib import Path
import sys

import numpy as np

SAY = Path(__file__).with_name('say.txt')
print(json.dumps({'ready': True, 'worker_run_id': 'scripted'}), flush=True)
words, pace, heard, last = [], .3, 0.0, None
for line in sys.stdin:
    request = json.loads(line)
    op, text = request['op'], None
    if op == 'start':
        words, pace, heard, last = SAY.read_text().split(), .3, 0.0, None
        if words and words[0].startswith('@'):
            pace = float(words.pop(0)[1:])
    elif op == 'push':
        sound = np.frombuffer(base64.b64decode(request['audio_f32']), '<f4') if 'audio_f32' in request else np.array(request['audio'])
        for at in range(0, len(sound), 160):
            if np.abs(sound[at:at + 160]).max(initial=0) > .01:
                heard += len(sound[at:at + 160]) / request['rate']
        now = ' '.join(words[:int(heard / pace)])
        if now and now != last:
            text = last = now
    elif op in ('peek', 'finish'):
        text = ' '.join(words) if heard > .1 else ''
    print(json.dumps({'session': request['session'], 'seq': request['seq'], 'text': text, 'mode': 'append-only'}), flush=True)
