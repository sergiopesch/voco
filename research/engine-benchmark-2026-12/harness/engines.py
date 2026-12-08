"""TEST ONLY: speech engines behind one streaming interface for VOCO's benchmark.

Every engine takes mono float32 packets. After each `push` and at `end` it
returns the text VOCO could have pasted so far. VOCO pastes each new suffix at
once and stops dictation if earlier text changes, so for a usable engine this
text only ever grows.

  VocoWorker   VOCO's shipped speech worker, through its own JSON protocol:
               the pinned runtime and model, the silence gate, My words and
               spelling as an empty start leaves them. Its text is what VOCO
               would paste.
  TcStream     a streaming model on transcribe.cpp; the text is its running
               text ("full") or only what it has committed ("committed")
  TcOffline    one transcribe.cpp decode at Stop (accuracy ceiling, no live text)
"""
import base64
import json
import os
import select
import subprocess
import sys
import time

import numpy as np

RATE = 16000


class VocoWorker:
    live = True

    def __init__(self, runtime, context, threads, rate=RATE):
        self.rate = rate
        environment = {"PATH": "/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
                       "VOCO_NEMOTRON_CONTEXT": str(context), "NEMO_SPEECH_CPU_THREADS": str(threads)}
        # The flags VOCO starts its worker with (speech_stream.rs).
        self.child = subprocess.Popen(["/usr/bin/python3", "-E", "-s", "-B", os.path.join(runtime, "stream_worker.py")],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      env=environment)
        self.pending = bytearray()
        ready = self._read(120)
        if not ready.get("ready"):
            raise RuntimeError(f"worker not ready: {ready}")
        self.count = 0
        self.peak_rss_kb = 0

    def _read(self, timeout=120):
        deadline = time.monotonic() + timeout
        while True:
            newline = self.pending.find(b"\n")
            if newline >= 0:
                line = bytes(self.pending[:newline])
                del self.pending[:newline + 1]
                return json.loads(line)
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.child.stdout], [], [], remaining)[0]:
                raise RuntimeError("worker gave no complete response in time")
            chunk = os.read(self.child.stdout.fileno(), 1 << 20)
            if not chunk:
                raise RuntimeError("worker closed its output")
            self.pending.extend(chunk)

    def _ask(self, request):
        self.child.stdin.write(json.dumps(request).encode() + b"\n")
        self.child.stdin.flush()
        response = self._read()
        if "error" in response:
            raise RuntimeError(response["error"])
        return response

    def rss_kb(self):
        try:
            with open(f"/proc/{self.child.pid}/status") as status:
                for line in status:
                    if line.startswith("VmRSS:"):
                        value = int(line.split()[1])
                        self.peak_rss_kb = max(self.peak_rss_kb, value)
                        return value
        except OSError:
            pass
        return None

    def begin(self):
        self.count += 1
        self.session, self.seq, self.last = f"bench-{self.count}", 0, ""
        self._ask({"op": "start", "session": self.session, "seq": 0})

    def push(self, audio):
        self.seq += 1
        packed = base64.b64encode(np.ascontiguousarray(audio, dtype="<f4").tobytes()).decode()
        text = self._ask({"op": "push", "session": self.session, "seq": self.seq,
                          "audio_f32": packed, "rate": self.rate})["text"]
        if text is not None:
            self.last = text
        return self.last

    def end(self):
        self.seq += 1
        text = self._ask({"op": "finish", "session": self.session, "seq": self.seq})["text"]
        self.rss_kb()
        return text if text is not None else self.last

    def close(self):
        self.child.stdin.close()
        self.child.wait(timeout=30)


def transcribe_cpp(source):
    sys.path.insert(0, os.path.join(source, "bindings/python/src"))
    import transcribe_cpp as module
    return module


class TcStream:
    live = True

    def __init__(self, tc, model, threads, family=None, language=None, commit="auto", view="full"):
        self.tc, self.language, self.commit, self.view = tc, language, commit, view
        self.family = family(tc) if family else None
        self.model = tc.Model(model, backend="cpu")
        self.session = self.model.session(n_threads=threads)

    def begin(self):
        self.stream = self.session.stream(language=self.language, family=self.family, commit_policy=self.commit)

    def push(self, audio):
        self.stream.feed(np.ascontiguousarray(audio, dtype=np.float32))
        return getattr(self.stream.text(), self.view).strip()

    def end(self):
        self.stream.finalize()
        text = self.stream.text().full.strip()
        self.stream.reset()
        return text

    def close(self):
        pass


class TcOffline:
    live = False

    def __init__(self, tc, model, threads, language=None):
        self.language = language
        self.model = tc.Model(model, backend="cpu")
        self.session = self.model.session(n_threads=threads)

    def begin(self):
        self.audio = []

    def push(self, audio):
        self.audio.append(np.asarray(audio, dtype=np.float32))
        return ""

    def end(self):
        return self.session.run(np.concatenate(self.audio), language=self.language, timestamps="none").text.strip()

    def close(self):
        pass
