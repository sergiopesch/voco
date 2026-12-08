# Speech engine benchmark, December 2026

**Questions.**

1. Does an open-weights speech engine do VOCO's job better than the one it
   ships, NVIDIA Nemotron Speech Streaming English 0.6B at a 560 ms look-ahead
   on four CPU threads? The candidates are NVIDIA's two unified models, Parakeet
   Unified EN 0.6B and Nemotron Labs Unified ASR 0.6B, and Moonshine Streaming
   Medium.
2. Where does the shipped recognizer stop keeping VOCO's promises: text that
   keeps up with speech, never changes once shown, and is right?
3. Added on the day, after the first results: does NVIDIA's January 2026
   checkpoint of VOCO's model do the job better than the March 2026 checkpoint
   VOCO ships?

**Answers.**

1. No candidate beats the current engine by the bar set before the runs. Both
   unified models are more accurate, by 1.2 to 2.1 points of WER, and never
   revised text. But at the settings this CPU can keep up with they show each
   word 0.6 to 1.4 s later than the current engine and cost two to three times
   its processing. At the current engine's own 560 ms look-ahead they can't
   keep up on four threads. That makes them a trade, not a replacement.
   Moonshine Streaming Medium can't keep up here and rewrites text it has shown.
2. It kept all three with one thread instead of four, at 48 kHz, with speech
   1.5 times faster, in pink noise down to 5 dB SNR, in a babble of voices
   down to 10 dB, 20 dB quieter, clipped, in a reverberant room and through one
   60-minute dictation, and it typed nothing for silence, noise or key clicks.
   It stopped keeping up when every CPU was busy with other work, with text up
   to 17 s behind speech. Its accuracy broke, with WER at least doubled, in
   pink noise as loud as the speech, in babble at 5 dB and with speech 40 dB
   quieter. Within one long dictation it also typed nothing for sentences far
   quieter than the speech just before them.
3. No. On a second corpus of 310 utterances that shares none with the first,
   the January checkpoint's WER through VOCO's worker was 5.63 against the
   March checkpoint's 5.39, a difference of +0.24 points whose 95% interval,
   [−0.23, +0.70], includes zero. The half point it gained on the first corpus
   didn't repeat. It is also much weaker when other voices talk, and it writes
   numbers in digits.

The plan, its bars and two dated notes are in
[PREREGISTRATION.md](PREREGISTRATION.md), committed before any engine ran on the
corpus; [pull request 401](https://github.com/sergiopesch/voco/pull/401) lists
those commits and their times. The harness is in [harness/](harness/) and every run's per-utterance
results are in [results/](results/). Neither `npm test` nor CI runs it. This
record describes the measurements of 7 and 8 December 2026; VOCO's
documentation describes how it works now.

## Setup

- **Machine:** one laptop, AMD Ryzen 7 PRO 8840HS (8 cores, 16 threads, AVX2,
  FMA, F16C; the runtimes were built without AVX-512), 27 GB, Ubuntu 26.04, on
  mains power. Every run happened in an Ubuntu 24.04 container with no
  network, with 4 threads unless a row says otherwise.
- **Current engine:** VOCO's shipped speech payload at `668db81`, unchanged: the
  worker, the pinned NeMo-Speech.cpp libraries (`a5b6953`) and the pinned model,
  driven through the worker's own JSON protocol at its 560 ms look-ahead. Its
  text is what VOCO would paste.
- **Candidates' runtime:** [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp)
  at `fcdf11c`, built by [`build-transcribe-cpp.sh`](harness/build-transcribe-cpp.sh)
  with the CPU features VOCO ships.
- **Models,** all Q8_0 and pinned by SHA-256 in [`fetch.sh`](harness/fetch.sh):

  | Model | File size | Weights licence |
  | --- | --- | --- |
  | Nemotron Speech Streaming English 0.6B, March 2026 checkpoint, HF `ebe59e5` (VOCO's model) | 700 MB | NVIDIA Open Model License |
  | The same model, January 2026 checkpoint, HF `c0acae9`: handy-computer's GGUF `7df420c`, and NVIDIA's `.nemo` converted here | 730 MB, 700 MB | NVIDIA Open Model License |
  | Parakeet Unified EN 0.6B, handy-computer's GGUF `843b1b1` | 731 MB | NVIDIA Open Model License |
  | Nemotron Labs Unified ASR 0.6B, handy-computer's GGUF `b4e9896`, language `en` | 740 MB | OpenMDW-1.1 |
  | Moonshine Streaming Medium, handy-computer's GGUF `56302cd` | 296 MB | MIT |
  | Cohere Transcribe 2 Nano, handy-computer's GGUF `e964315` | 528 MB | Apache 2.0 |
  | Cohere Transcribe 2, handy-computer's GGUF `c5ee570` | 2,352 MB | Apache 2.0 |

- **Audio:** October's corpus, rebuilt from the same pinned downloads: 311
  public utterances, 42.2 minutes and 6,381 reference words from LibriSpeech-PC
  test-clean and test-other, FLEURS en_us and VoxPopuli en. The rebuilt
  manifest equals [October's](../engine-benchmark-2026-10/README.md), and the
  current engine's final text here equals October's `nemo-en-r6` run for all 311
  utterances. Question 3 adds a second corpus of 310 utterances that shares
  none with the first ([`corpus_b.py`](harness/corpus_b.py)).
- **Feeding and metrics:** as in October, by October's `score.py`: audio goes in
  100 ms packets as fast as the engine takes it, and the measured call times
  are replayed on a real-time clock. WER, punctuation error rate (PER), word
  delay against October's Parakeet word times, processing per audio second,
  backlog and revised utterances. Differences are paired bootstraps over
  utterances, 2,000 resamples, by October's `analyze.py`.
- **Unified models' settings** are written (left, chunk, right) in 80 ms
  frames: each step encodes the left context, a chunk and the look-ahead to its
  right again. The look-ahead named below is chunk plus right.

## Results

### Question 1: candidates

All 311 utterances, four threads. Delay is from a word's end to the moment it
is shown. Processing is seconds of computing for each second of audio.

| Engine and setting | WER | Difference from current, 95% interval | PER | Word delay p50 / p90 | Processing | Revised | Memory |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Current engine**, 560 ms | 6.03 | – | 41.2 | 0.48 / 0.88 s | 0.129 | 0 | 977 MB |
| Parakeet Unified EN (70, 7, 7), 1.12 s | 4.25 | −1.79 [−2.35, −1.21] | 59.7 | 1.20 / 1.54 s | 0.420 | 0 | 1,125 MB |
| Parakeet Unified EN (70, 13, 13), 2.08 s | 3.93 | −2.10 [−2.71, −1.59] | 58.9 | 1.86 / 2.44 s | 0.258 | 0 | 1,130 MB |
| Parakeet Unified EN (30, 2, 5), 560 ms | 4.91 | −1.13 [−1.64, −0.61] | 61.4 | 0.80 / 1.04 s | 0.850 | 0 | 1,103 MB |
| Parakeet Unified EN (30, 7, 7), 1.12 s | 4.62 | −1.41 [−1.95, −0.87] | 61.2 | 1.14 / 1.47 s | 0.286 | 0 | 1,114 MB |
| Nemotron Labs Unified (70, 7, 7), 1.12 s | 4.62 | −1.41 [−1.92, −0.91] | 55.0 | 1.17 / 1.49 s | 0.426 | 0 | 1,153 MB |
| Nemotron Labs Unified (70, 13, 13), 2.08 s | 4.12 | −1.91 [−2.45, −1.39] | 57.1 | 1.84 / 2.41 s | 0.261 | 0 | 1,156 MB |
| Nemotron Labs Unified (30, 2, 5), 560 ms | 5.20 | −0.83 [−1.37, −0.32] | 53.6 | 0.79 / 0.96 s | 0.838 | 0 | 1,134 MB |
| Nemotron Labs Unified (30, 7, 7), 1.12 s | 4.81 | −1.22 [−1.71, −0.71] | 56.0 | 1.10 / 1.41 s | 0.289 | 0 | 1,137 MB |

Screened out on 32 utterances, because processing passed 1.2 s for each
second of audio:

| Engine and setting | Processing | Note |
| --- | --- | --- |
| Parakeet Unified EN (70, 2, 2), (70, 2, 4), (70, 2, 5): 320, 480, 560 ms | 1.42, 1.43, 1.42 | stopped after 28 utterances |
| Nemotron Labs Unified, the same three | 1.37, 1.40, 1.39 | stopped after 28 utterances |
| Either model at (70, 2, 5) on 8 threads, for information | 0.89, 0.89 | twice VOCO's maximum |
| Moonshine Streaming Medium, running text | 2.25 | stopped after 21 utterances; all 21 revised |

Moonshine's stable-prefix setting was to be screened only if its running text
kept up, so it never ran.

Against the four lines of the bar:

- **Lines 1 and 2, never revises and keeps up** (processing at most 0.5, no
  backlog over 3 s): the six settings with a 1.12 s or 2.08 s look-ahead pass.
  Both (30, 2, 5) settings never fell 3 s behind, but at 0.84 and 0.85 they
  are over the processing line.
- **Line 3, median word delay at most 0.25 s above the current engine's**: none
  passes. The nearest, (30, 2, 5), is 0.30 and 0.32 s above and fails line 2;
  the six that pass lines 1 and 2 are 0.62 to 1.38 s above.
- **Line 4, lower WER with an interval that excludes zero**: all eight pass.

So no setting beats the current engine, and six are the trade the plan names:
more accurate, later. Their punctuation is worse while streaming, a PER of 54
to 61 against 41, and better than the current engine's only at Stop.

Models that can't type live, run once per utterance at Stop as accuracy
ceilings:

| Model at Stop | WER | Difference from current, 95% interval | PER | Stop to final p50 | Processing | Memory |
| --- | --- | --- | --- | --- | --- | --- |
| Parakeet Unified EN | 3.56 | −2.48 [−3.05, −1.91] | 39.7 | 0.39 s | 0.055 | 1,257 MB |
| Nemotron Labs Unified | 3.95 | −2.08 [−2.69, −1.56] | 38.3 | 0.40 s | 0.057 | 1,281 MB |
| Cohere Transcribe 2 Nano | 4.26 | −1.77 [−2.31, −1.24] | 28.7 | 0.30 s | 0.041 | 791 MB |
| Cohere Transcribe 2 | 3.48 | −2.55 [−3.14, −2.01] | 28.2 | 1.21 s | 0.165 | 2,516 MB |

WER by set:

| Engine | LibriSpeech clean | LibriSpeech other | FLEURS | VoxPopuli |
| --- | --- | --- | --- | --- |
| Current engine | 2.40 | 5.15 | 7.84 | 9.71 |
| Parakeet Unified EN (70, 7, 7) | 1.43 | 2.90 | 6.93 | 6.39 |
| Parakeet Unified EN (70, 13, 13) | 1.43 | 2.39 | 6.41 | 6.05 |
| Nemotron Labs Unified (70, 7, 7) | 1.59 | 3.63 | 7.71 | 6.32 |
| Nemotron Labs Unified (70, 13, 13) | 1.23 | 3.05 | 7.12 | 5.79 |
| Parakeet Unified EN at Stop | 1.38 | 2.39 | 5.70 | 5.26 |
| Cohere Transcribe 2 at Stop | 1.28 | 1.89 | 3.95 | 7.32 |

**Under six conditions.** Each model's most accurate setting that kept up,
(70, 13, 13), against the current engine in the same condition, on all 311
utterances. Text only: these runs weren't timed. In brackets, the candidate's
WER minus the current engine's and its 95% interval.

| Condition | Current engine | Parakeet Unified EN | Nemotron Labs Unified |
| --- | --- | --- | --- |
| Pink noise at 10 dB SNR | 7.44 | 5.31 (−2.13 [−2.77, −1.50]) | 5.53 (−1.91 [−2.57, −1.32]) |
| Babble at 10 dB | 8.89 | 7.27 (−1.61 [−2.51, −0.71]) | 7.24 (−1.65 [−2.56, −0.64]) |
| Babble at 5 dB | 18.68 | 18.65 (−0.03 [−2.42, +2.59]) | 17.58 (−1.10 [−3.25, +1.01]) |
| Room, RT60 0.6 s | 7.21 | 4.78 (−2.43 [−2.97, −1.93]) | 5.01 (−2.19 [−2.79, −1.63]) |
| 40 dB quieter | 21.92 | 4.73 (−17.19 [−21.57, −13.20]) | 5.67 (−16.25 [−20.44, −12.30]) |
| 1.25 times faster | 6.27 | 4.33 (−1.94 [−2.51, −1.36]) | 4.36 (−1.91 [−2.44, −1.42]) |

The unified models keep their lead in noise, in a room and with faster
speech, and lose it in loud babble. Speech 40 dB quieter costs them almost
nothing, where the current engine's WER more than triples.

**My words.** transcribe.cpp's documentation says its streaming path ignores
vocabulary terms. VOCO's My words boost would have to be ported to it before a
unified model could replace the current engine; that wasn't measured.

### Question 2: limits of the shipped recognizer

The current engine through VOCO's worker at 560 ms. A condition is a limit
when an utterance passes the 3-second backlog bound, text is revised, a word is
typed for no speech, or WER is at least double the clean 6.03.

| Condition | WER | Processing | Backlog, worst | Over 3 s | Limit |
| --- | --- | --- | --- | --- | --- |
| 4 threads, as shipped | 6.03 | 0.129 | 0.07 s | 0 | – |
| 3 threads | 6.03 | 0.155 | 0.08 s | 0 | no |
| 2 threads | 6.03 | 0.199 | 0.12 s | 0 | no |
| 1 thread | 6.03 | 0.355 | 0.24 s | 0 | no |
| 4 threads, 16 busy loops on 16 CPUs (63 utterances) | 6.17 | 0.818 | 17.4 s | 8 of 63 | **yes** |
| 48 kHz input | 5.99 | 0.132 | 0.09 s | 0 | no |
| 1.25 times faster | 6.27 | 0.136 | 0.10 s | 0 | no |
| 1.5 times faster | 6.64 | 0.137 | 0.08 s | 0 | no |
| 0.8 times (slower) | 6.17 | 0.125 | 0.09 s | 0 | no |
| Pink noise at 20, 10 and 5 dB SNR | 6.24, 7.44, 9.56 | not timed | – | – | no |
| Pink noise at 0 dB | 15.17 | not timed | – | – | **yes** |
| Babble of six voices at 20 and 10 dB | 6.55, 8.89 | not timed | – | – | no |
| Babble at 5 dB | 18.68 | not timed | – | – | **yes** |
| Babble at 0 dB | 59.35 | not timed | – | – | **yes** |
| 20 dB quieter | 8.45 | not timed | – | – | no |
| 40 dB quieter | 21.92 | not timed | – | – | **yes** |
| 18 dB louder, clipped | 6.11 | not timed | – | – | no |
| Room, RT60 0.3 s and 0.6 s | 6.41, 7.21 | not timed | – | – | no |

No run revised text. With one thread a word is shown 0.61 s after it ends
(median), against 0.48 s with four, and Stop takes 0.38 s against 0.12 s.

**One 60-minute dictation.** Call time and memory didn't grow: the 95th
percentile of a call was 66 to 68 ms in each ten minutes, the worst backlog
0.09 s, and the worker held 977 MB from the first minute to the last. No text
was revised. But the WER was 7.99 where the same 468 utterances dictated one by
one give 5.23, and all of the difference is in one place:

| Minutes | Sets | One by one | Joined |
| --- | --- | --- | --- |
| 0 to 10 | LibriSpeech clean | 2.30 | 2.06 |
| 10 to 20 | LibriSpeech clean and other | 4.93 | 4.81 |
| 20 to 30 | FLEURS | 7.87 | 26.28 |
| 30 to 40 | FLEURS, VoxPopuli | 9.14 | 11.07 |
| 40 to 50 | VoxPopuli, LibriSpeech clean | 3.18 | 3.12 |
| 50 to 60 | LibriSpeech clean and other | 4.98 | 4.98 |

In 16 stretches, 274 reference words in all and each within FLEURS, the
engine typed nothing or next to nothing, usually for a whole utterance. This
corpus's FLEURS recordings are very quiet and uneven: their level runs from
−69 to −20 dBFS. The seven utterances that lost at least four words in five
have a median level of −65 dBFS and follow a recording 40 dB louder (median);
the other 63 FLEURS utterances follow one of about their own level (median
step +0.7 dB). Dictated alone, the same quiet utterances are recognized. So
within one dictation, speech far quieter than what came just before it can be
taken for silence. That is an observation over 70 utterances, not a tested
cause, and by the plan's definition the condition isn't a limit: the whole
hour's WER is under double.

**No speech.** For 60 s each of digital silence, pink noise at −60, −40 and
−20 dBFS, and synthetic key clicks, the engine typed no word.

### Question 3: the January checkpoint

Both checkpoints through VOCO's worker at 560 ms on four threads. The January
one is NVIDIA's `.nemo`, converted as the plan's second note describes.

| | March, as shipped | January | January minus March |
| --- | --- | --- | --- |
| Second corpus, WER (line 1) | 5.39 | 5.63 | +0.24 [−0.23, +0.70] |
| First corpus, WER | 6.03 | 5.55 | −0.49 [−0.99, −0.02] |
| First corpus, revised utterances | 0 | 0 | |
| First corpus, backlog, worst | 0.07 s | 0.07 s | |
| First corpus, word delay, median | 0.484 s | 0.463 s | −0.021 s |
| First corpus, processing | 0.129 | 0.128 | |

Line 1 fails: on the corpus built to answer the question, the January
checkpoint isn't more accurate. Line 2 holds, since it revises nothing, keeps
up and shows words no later. So the January checkpoint doesn't beat the March
one. Its lead on the first corpus is there through VOCO's worker as well, but
it didn't repeat on utterances it hadn't been seen on:

| Set | First corpus, March | January | Second corpus, March | January |
| --- | --- | --- | --- | --- |
| LibriSpeech clean | 2.40 | 1.94 | 1.77 | 2.63 |
| LibriSpeech other | 5.15 | 4.35 | 5.37 | 5.64 |
| FLEURS | 7.84 | 8.87 | 8.27 | 8.13 |
| VoxPopuli | 9.71 | 7.92 | 8.05 | 7.69 |

Reported besides, without a bar:

- **Punctuation and capitals.** The January checkpoint's PER is 43.0 against
  41.2 on the first corpus and 50.0 against 42.3 on the second. Its
  capitalisation error rate is 2.1 against 2.6, and 2.6 against 2.6.
- **Written forms.** The January checkpoint writes numbers in digits, 25 times
  on the first corpus and 24 on the second, where the March checkpoint wrote
  none; the scoring counts both forms as the same words. The March checkpoint
  typed "uh" four times on the first corpus and the January one no filler; each
  typed one "ah" on the second.
- **Six conditions,** first corpus, text only:

  | Condition | March | January | January minus March |
  | --- | --- | --- | --- |
  | Pink noise at 10 dB SNR | 7.44 | 7.01 | −0.44 [−1.03, +0.12] |
  | Babble at 10 dB | 8.89 | 12.18 | +3.29 [+1.72, +5.13] |
  | Babble at 5 dB | 18.68 | 29.29 | +10.61 [+7.73, +13.71] |
  | Room, RT60 0.6 s | 7.21 | 6.88 | −0.33 [−0.95, +0.37] |
  | 40 dB quieter | 21.92 | 23.54 | +1.61 [+0.39, +3.11] |
  | 1.25 times faster | 6.27 | 6.19 | −0.08 [−0.76, +0.74] |

  It typed no word for the no-speech clips.
- **The other runtime.** The same January weights on transcribe.cpp, from
  handy-computer's GGUF, give 5.41 on the first corpus and 5.45 on the second.
  The worker's WER with them is +0.14 [−0.17, +0.46] and +0.18 (−0.50 to
  +0.70) from those, so the two runtimes agree within the intervals, though
  they typed the same final text for only 117 of 311 and 100 of 310
  utterances. Against the March checkpoint on the second corpus the
  transcribe.cpp run is +0.06 [−0.57, +0.76].

## Findings

- **VOCO keeps its engine and its checkpoint.** No candidate here beats the
  current engine by the bar set before the runs, and the January checkpoint
  doesn't beat the March one.
- **The unified models are a trade worth watching.** They are the first
  candidates measured for VOCO that are both more accurate and never revise
  text. What they cost today is delay, 0.6 to 1.4 s more for each word, and two
  to three times the processing, and their streaming path takes no vocabulary.
  A runtime that ran their 560 ms setting within this CPU's budget, with My
  words, would change the answer; that is the measurement to repeat.
- **Where the shipped recognizer stops** on this machine: a CPU with no free
  thread, where text falls far behind speech; other voices nearly as loud as the
  speaker; and very quiet speech.
- **Quiet speech is the lead to follow.** The current engine's WER is 8.45 with
  speech 20 dB quieter and 21.92 at 40 dB, and within one dictation it typed
  nothing for sentences about 40 dB quieter than the one before. The unified
  models, on the other runtime, lose almost nothing at 40 dB. Whether that is
  the model or how each runtime scales its input wasn't tested. Bringing quiet
  input up to level before recognition is the experiment that would tell, and
  it wasn't run here.

## What happened that the plan didn't say

- **The runtime control ran other weights.** handy-computer's GGUF of VOCO's
  model holds NVIDIA's January 2026 checkpoint, not the March one VOCO ships,
  so `tc-nemotron-r6` isn't the same model on another runtime. The note of 7
  December in the plan says what replaced it, and Question 3 came from it.
- **Converting the checkpoints.** NVIDIA's converter, run here on the March
  `.nemo`, gives VOCO's shipped model in 652 of 653 tensors, every trained
  weight included; the table of position encodings differs by at most 0.00049.
  The converted March model then typed the same final text as the shipped one
  for all 311 utterances, so the converted January model is taken as a fair
  copy of NVIDIA's January weights. Its accuracy-only runs had started at
  23:21:52 UTC, two minutes before that note's commit, and none of their
  output had been read. The note gives its own time as 23:25; its commit is
  stamped 23:23:49.
- **Other work on the machine.** From 22:41 to 22:46 UTC a dependency update
  and an audit ran on the laptop, over the last minutes of the busy-machine run
  and the first of the 48 kHz run. The 48 kHz run's processing, 0.132, is
  within 3% of the clean run's. The drift check, the current engine again after
  the last timed run, gave 0.127 against 0.129. The accuracy-only runs (noise,
  level, room, no speech, the candidates' six conditions and the January
  checkpoint's) shared the machine with compiles and test suites; only their
  text is reported.
- **How Question 3's runs were started.** They ran on the night from a runner
  of their own, two at a time beside the chain; `run-all.sh checkpoint` holds
  the same commands. Two of them, the January checkpoint's no-speech clips and
  its faster-speech run, were cut off when that runner ended early and were
  run again whole.
- **Unavailable:** Moonshine's stable-prefix setting, by the screen's rule.
  Whether a unified model can take My words while streaming, read from
  documentation only.

## What this can't show

One CPU. Read and broadcast speech in English, with no conversation, no real
microphone or room, and noise and reverberation that are synthetic. 311
utterances give intervals of about ±0.5 points. The candidates ran on another
runtime than the current engine. Nothing here compares VOCO with other
dictation apps, and nothing here is a reason by itself to change what VOCO
ships: VOCO's release gates and My words are pinned to the March checkpoint's
output.

## Files

- [PREREGISTRATION.md](PREREGISTRATION.md): the plan, its bars and its notes.
- [harness/](harness/): `run-all.sh` runs the stages; `bench.sh` runs one
  command in the benchmark's container; `run.py`, `engines.py` and `stress.py`
  run one configuration; `score.py` scores with October's metrics and
  `joined_vs_alone.py` reads the hour-long dictation; `fetch.sh` pins every
  download; `corpus_b.py` builds the second corpus; `convert-checkpoint.sh`,
  `gguf_compare.py` and `checkpoint-worker.sh` make and check the January
  model's copy of the speech payload.
- [results/runs/](results/runs/): every run, one line for each utterance, with
  each call's time.
- [results/](results/): the summaries (`summary-*.json`), the paired
  bootstraps (`bootstrap-*.txt`), the stage logs (`run-all.log` and
  `checkpoint-runs.log`), the second corpus's manifest and the Python packages
  of the two container images.

## Reproduce

On Linux with podman, about 30 GB of disk and a VOCO checkout whose speech
runtime is provisioned (`scripts/provision-ci-speech.sh`). `BENCH` is a new
folder for the downloads, the corpora and the results:

```bash
cd research/engine-benchmark-2026-12/harness
export BENCH=~/engine-bench VOCO_REPO=~/code/voco TC_ROOT=~/engine-bench/transcribe
podman build -t localhost/voco-engine-bench:1 -f Containerfile .
bash fetch.sh "$BENCH"                      # every download, pinned, about 13 GB
bash build-transcribe-cpp.sh "$TC_ROOT"     # the candidates' runtime
bash bench.sh py /research/engine-benchmark-2026-10/harness/corpus.py \
  --downloads /opt/bench/downloads --out /opt/bench/corpus
bash run-all.sh                             # Questions 1 and 2, several hours
```

Question 3 needs the second corpus and the two converted checkpoints, each in
a copy of the speech payload:

```bash
bash bench.sh py /research/engine-benchmark-2026-12/harness/corpus_b.py \
  --downloads /opt/bench/downloads --out /opt/bench/corpus-b \
  --not-in /opt/bench/corpus/manifest.jsonl
git clone https://github.com/NVIDIA/NeMo-Speech.cpp "$BENCH/nemo-speech-src"
git -C "$BENCH/nemo-speech-src" checkout a5b6953c4a579a2bbd1c0913ad8a85c2a4d99953
podman build -t localhost/voco-engine-convert:1 -f Containerfile.convert .
for checkpoint in march jan; do
  bash convert-checkpoint.sh "$BENCH/nemo-speech-src" \
    "$BENCH/downloads/nemotron-en-${checkpoint}2026.nemo" "$BENCH/converted/${checkpoint}2026.q8_0.gguf"
  bash checkpoint-worker.sh "$VOCO_REPO/runtime/speech" \
    "$BENCH/converted/${checkpoint}2026.q8_0.gguf" "$BENCH/voco-speech-$checkpoint"
done
bash run-all.sh checkpoint
```

`score.py` prints a table for the runs it is given, and October's
`analyze.py` the paired bootstrap of each run against the first one named. A
timed run is only comparable with another from the same machine with nothing
else running.

## Data and licences

The audio isn't included; `fetch.sh` downloads it. The results and the second
corpus's manifest contain the reference transcripts and each engine's
transcripts of this audio:

- [LibriSpeech](https://www.openslr.org/12/) by Vassil Panayotov, Guoguo Chen,
  Daniel Povey and Sanjeev Khudanpur, CC BY 4.0, with the punctuated and
  capitalised references of [LibriSpeech-PC](https://www.openslr.org/145/),
  CC BY 4.0.
- [FLEURS](https://huggingface.co/datasets/google/fleurs) by Google, CC BY 4.0.
- [VoxPopuli](https://huggingface.co/datasets/facebook/voxpopuli) by Meta, CC0.

Model licences are in the table above; no model file is in the repository.
