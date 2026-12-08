# Engine benchmark, December 2026: pre-registration

Written 2026-12-07 before any engine ran on the benchmark corpus on this
machine. What was known when this was written:

- The [October benchmark](../engine-benchmark-2026-10/README.md) and its
  results for the current engine on a cloud server.
- Each candidate's own model card and the published figures of the runtime
  that runs it.
- A first look the same day, outside this record: Cohere Transcribe 2 Nano and
  VOCO's worker on the 12 clips of `tests/fixtures/speech` (LibriSpeech
  dev-clean and other speakers; the corpus below is test-clean and test-other,
  so no clip is shared).
- A smoke test of this harness on three or four of those clips for each engine
  and condition, to see that it runs. It showed, on about 12 seconds of audio:
  processing per audio second of 0.13 for the current engine, 0.10 for the
  same model on transcribe.cpp, 0.46 for both unified models at the 1.12 s
  look-ahead and 2.6 for Moonshine, whose text changed earlier words in three
  clips of four. Nothing here was chosen from those numbers except the
  screen's early stop below.

No engine had been run on the corpus below.

## Questions

1. **Engine.** Does an open-weights speech engine do VOCO's job better than
   the one it ships: NVIDIA Nemotron Speech Streaming English 0.6B, Q8, at a
   560 ms look-ahead, on four CPU threads?
2. **Limits.** Where does the shipped recognizer stop keeping VOCO's promises:
   text that keeps up with speech, never changes once shown, and is right?

Both are about recognition through VOCO's speech worker. Capture, the paste
and the desktop are outside this record.

## Machine and runtimes

One laptop: AMD Ryzen 7 PRO 8840HS (8 cores, 16 threads), 27 GB, Ubuntu 26.04,
on mains power. Every run happens in a container of Ubuntu 24.04 with no
network, one configuration at a time, four threads unless a condition says
otherwise.

- **Current engine:** VOCO's shipped payload at this commit, unchanged: the
  worker (`runtime/speech/stream_worker.py`), the pinned NeMo-Speech.cpp
  libraries and the pinned model, driven through the worker's own JSON
  protocol. Its text is what VOCO would paste.
- **Candidates:** transcribe.cpp at one pinned commit, built with the CPU
  features VOCO ships (AVX2, FMA, F16C; AVX-512 off), Q8_0 model files pinned by
  SHA-256.
- **Runtime control:** the current model on transcribe.cpp at the same
  look-ahead, so a difference between runtimes isn't read as a difference
  between models.

## Corpus and metrics

October's corpus, rebuilt from the same pinned downloads by October's
`corpus.py`: 311 utterances, 42.2 minutes, 6,381 reference words (LibriSpeech-PC
test-clean and test-other, FLEURS en_us, VoxPopuli en). The rebuilt manifest
must equal October's.

October's metrics, by October's `score.py`: WER, punctuation error rate (PER),
capitalisation errors, word delay (against October's Parakeet word times),
Stop to final, processing per audio second, backlog, and revised utterances.
Under a change of pace, October's word times are scaled by the same factor.
Audio is fed in 100 ms packets as fast as the engine takes it, and the measured
call times are replayed on a real-time clock.

**Rig check.** The current engine's final text here must equal October's
`nemo-en-r6` final text for every utterance, since recognition is
deterministic. If it doesn't, the difference is explained before anything else
is read.

**Drift check.** The current engine's four-thread run is repeated after the
last timed run, and each run records the machine's load average when it starts
and ends. If its processing per audio second moved by more than 10%, the
timed runs between them are repeated or reported as unreliable.

## Question 1: candidates

A candidate is included if its weights are open under a licence that lets VOCO
redistribute them, it was built to transcribe while audio arrives, its
published English accuracy is at least the current engine's, and a CPU runtime
runs it:

| Candidate | Licence | Live settings |
| --- | --- | --- |
| NVIDIA Parakeet Unified EN 0.6B | NVIDIA Open Model | buffered, look-ahead 320 ms, 480 ms, 560 ms, 1.12 s, 2.08 s with 5.6 s of left context; 560 ms and 1.12 s again with 2.4 s |
| NVIDIA Nemotron Labs Unified ASR 0.6B, language `en` | OpenMDW-1.1 | the same seven |
| Moonshine Streaming Medium | MIT | its running text, and its stable-prefix commits, decoding at the runtime's default interval (240 ms) |

The unified models stream by encoding a window again at every step: the left
context, a chunk and the look-ahead to its right, written here in 80 ms frames
as (left, chunk, right). The settings are (70, 2, 2), (70, 2, 4), (70, 2, 5),
(70, 7, 7) and (70, 13, 13); NVIDIA's cards report the last three, and at
320 ms report (70, 1, 3), which steps twice as often as (70, 2, 2). The cards
say this costs more processing than the current engine's cached streaming and
that a left context of 2 to 3 s saves some of it at a cost in accuracy, so
(30, 2, 5) and (30, 7, 7) are run too.

Models that only transcribe finished audio can't type live. Four are run once
per utterance at Stop as accuracy ceilings, not as candidates: both unified
models, Cohere Transcribe 2 Nano and Cohere Transcribe 2.

**Screen.** Each live setting first runs every tenth utterance of each set (32
utterances, about four minutes). A setting whose processing per audio second
there is above 1.2 can't keep up on four threads; it is recorded as such and
not run on the full corpus. A screen stops as soon as its processing time
passes 1.2 times the audio of all 32, since it then can't pass. Every other
setting runs on all 311. Moonshine's
stable-prefix setting is screened only if its running text keeps up. For
information only, each unified model's 560 ms setting is also screened on
eight threads, twice VOCO's maximum.

**A candidate setting beats the current engine** only if, on all 311
utterances at four threads, every line holds:

1. It never changes text it has shown: 0 revised utterances.
2. It keeps up: no utterance's backlog passes VOCO's 3-second bound, and
   processing per audio second is at most 0.5.
3. Its median word delay is at most 0.25 s above the current engine's here.
4. Its WER is lower, and the 95% interval of the paired bootstrap difference
   (2,000 resamples of utterances, October's `analyze.py`) excludes zero.

A setting that holds lines 1, 2 and 4 but not 3 is reported as a trade
(more accurate, slower) for the maintainer to judge. Anything else is not
better. PER, capitalisation, each set's WER and memory are reported for every
row. Whether a candidate can lean toward a user's word list while streaming, as
My words needs, is reported from its runtime's documentation, not measured.

## Question 2: limits of the shipped recognizer

All through the real worker at 560 ms, on all 311 utterances unless said.

| Condition | What changes | What is read |
| --- | --- | --- |
| Threads | 3, 2 and 1 worker threads | processing per audio second, backlog, utterances over 3 s |
| Busy machine | four threads while 16 busy loops occupy every logical CPU, on every fifth utterance of each set | the same |
| One long dictation | the corpus joined into a single 60-minute session | call time and backlog against minutes dictated, memory, revisions, WER |
| Noise | pink noise, and babble of six other corpus utterances, at 20, 10, 5 and 0 dB SNR | WER |
| Level | 20 dB and 40 dB quieter; 18 dB louder with hard clipping | WER |
| Pace | 1.25 and 1.5 times faster, 0.8 times (slower), pitch kept (`sox tempo -s`) | WER, backlog |
| Room | synthetic reverberation, RT60 0.3 s and 0.6 s | WER |
| 48 kHz | the audio resampled to 48 kHz and sent at that rate, as a desktop microphone delivers it | WER against 16 kHz, processing |
| No speech | 60 s each of digital silence, pink noise at -60, -40 and -20 dBFS, and synthetic key clicks | words typed (the right number is 0) |

Noise, reverberation and clicks are generated from fixed seeds; none is a
recording of a room or a microphone. SNR is against the utterance's overall
RMS.

A condition is a **limit** when the recognizer stops keeping a promise there:
an utterance passes the 3-second backlog bound, text is revised, any word is
typed for no speech, or WER is at least double the clean WER. Conditions are
reported whether or not they are limits. For comparison, each candidate model
that passes lines 1 and 2 above runs its most accurate passing setting under
six of the conditions, for WER only: pink noise at 10 dB, babble at 10 and
5 dB, the 0.6 s room, 40 dB quieter and 1.25 times faster.

Timed conditions (threads, busy machine, long dictation, 48 kHz, pace, every
candidate) run alone. Accuracy-only conditions may run three at a time, since
their text doesn't depend on timing.

## What this can't show

One CPU. Read and broadcast speech, English only, no conversation. No real
microphone, room or background recording. 311 utterances give intervals of
about ±0.3 to 0.6 points. Candidates run on a different runtime from the
current engine; the runtime control bounds that difference but doesn't remove
it. Nothing here compares VOCO with other dictation apps.

## Note, 7 December 2026, after the baseline stage

Written after the first six runs (the current engine, the runtime control and
the four offline ceilings) were scored, while the screens were running, and
before anything below was run.

**The rig check passed.** The current engine's final text equals October's
`nemo-en-r6` for all 311 utterances.

**The runtime control is not a control.** `tc-nemotron-r6` gave different text
from the current engine in 119 utterances and a WER of 5.41 against 6.03
(paired bootstrap −0.63, 95% −1.08 to −0.19): lower on LibriSpeech and
VoxPopuli, higher on FLEURS. The two model files hold different weights. VOCO's
file has the weights of NVIDIA's repository at `ebe59e5`, its checkpoint of
March 2026. The transcribe.cpp file published as
`handy-computer/nemotron-speech-streaming-en-0.6b-gguf` (`7df420c`) has the
weights of the `nemotron-speech-streaming-jan2026` branch (`c0acae9`), the
checkpoint NVIDIA released in January 2026 and replaced in March, though its
README names a later commit. Three bias tensors were compared value for value
with each `.nemo`. So that run differs from the current engine in runtime and
in checkpoint at once, and nothing is read from it about either alone.

**What replaces it.** The January checkpoint is converted to a Q8 GGUF with
NVIDIA's own `convert_model.py` at VOCO's pinned NeMo-Speech.cpp commit, and
run through VOCO's worker, which is unchanged except for the model digest it
accepts. The March `.nemo` is converted the same way first: its tensors must
equal those of NVIDIA's published GGUF, or the recipe is not the one NVIDIA
used and the difference is reported. Then:

- the same checkpoint on two runtimes (January on VOCO's worker, January on
  transcribe.cpp) is the runtime control;
- two checkpoints on the same runtime (January and March on VOCO's worker) is
  a new question.

**Question 3, added after seeing results.** Does the January 2026 checkpoint do
VOCO's job better than the March 2026 checkpoint VOCO ships? The 311
utterances raised the question, so they can't answer it. A second corpus is
built from the same pinned downloads with the same sizes of step, shifted so
that no utterance is shared (`harness/corpus_b.py`): every 24th LibriSpeech-PC
test-clean utterance from the 13th, every 36th test-other utterance from the
19th, every 5th FLEURS sentence from the 3rd, and the first 3 to 20 s utterance
of VoxPopuli's 61st to 120th speakers. LibriSpeech's speakers are the same
people as in the first corpus; VoxPopuli's are not. No engine has run on it.

The January checkpoint **beats** the March one only if, through VOCO's worker
at 560 ms on four threads:

1. on the second corpus its WER is lower and the 95% interval of the paired
   bootstrap difference excludes zero;
2. on the first corpus it revises no utterance, no utterance's backlog passes
   3 seconds and its median word delay is at most 0.05 s above the March
   checkpoint's.

Reported besides, without a bar: each set's WER on both corpora, PER and
capitalisation, the filler words each checkpoint types ("uh", "um"), the six
comparison conditions and the no-speech clips for the January checkpoint, and
the transcribe.cpp run of the January checkpoint on the second corpus.

What this can't show: NVIDIA reports the March checkpoint as the more accurate
on its own test sets, which include meetings and earnings calls; neither
corpus here has conversational speech. My words was not run on the January
checkpoint, and VOCO's release gates pin the March checkpoint's output.
Passing the bar above is a reason to look further, not to ship.

## Note, 7 December 2026, after converting the checkpoints

Written at 23:25 UTC. The January checkpoint's accuracy-only runs had been
started at 23:21, and none of their output had been read.

The March `.nemo`, converted as above (`harness/convert-checkpoint.sh`, image
`harness/Containerfile.convert`), was compared with the model VOCO ships, which
is NVIDIA's published GGUF with one metadata key added and every tensor copied
unchanged (`harness/gguf_compare.py`). Of 653 tensors, 652 are equal in type,
shape and bytes: every trained weight, the mel filterbank included. One
differs, `encoder.pos_enc.pe`, the table of sines and cosines the converter
computes for positions: 399,200 of its 10,238,976 values, by at most 0.00049
where the values reach 1. The cause wasn't looked for; NVIDIA's converter
doesn't pin the library versions it runs with.

So the recipe isn't proven tensor for tensor, and a check of what the model
types replaces that proof: the converted March model, through VOCO's worker,
must give all 311 utterances the final text the shipped model gives
(`voco-marchconv-r6` against `voco-r6`). The result is reported either way,
and if any text differs, every result of the converted January model carries
that caveat. The January `.nemo` was converted by the same script and image.
