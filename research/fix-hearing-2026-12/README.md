# Hearing a spoken fix as what its text makes likely, December 2026

**Question:** Over half of the hard spoken fixes are misheard: a fix is a few
words without context, heard by a streaming recognizer. Can the shipped model
hear them better, since VOCO knows the text the fix is for, without changing more
text that was right?

**Answer:** Yes. On 508 fixes of a fresh set, in VOCO's own way of asking, right
fixes went from 271 to 343, damaged texts from 4 to 2, and texts that were right
already but changed from 12 to 13 of 184. A wrong word that became another wrong one
rose from 22 to 39. Of the 72 more, 31 come from more silence at the end and 41 from
searching the sound for what the text makes likely.

All audio is synthetic speech, so the figures compare two ways of hearing. They
don't say how often a person's fix will work.

## What was wrong

- **The end was cut off.** VOCO ends a fix by asking for the words so far
  (`peek`), which fed the recognizer 0.56 s of silence. The earlier studies
  measured `finish`, which feeds more. The recognizer writes a word up to about
  half a second after it is said, so in VOCO itself the last word was often missing
  from an answer that the studies had seen whole: "the pier on" was heard as
  "The".
- **Word by word is not enough.** The greedy decoder keeps the likeliest token at
  each step. For "at the pier" it wrote "at the beer", which the model itself, over
  the whole phrase, holds eight times less likely than "at the pier" (log
  likelihoods -4.15 and -2.03).
- **The engine's own ending favours a full stop** by 7.5 in log odds, enough to end
  "No, Pierre" as "No. P.".

## What was built

The engine encodes sound once. A small library beside it (`fix_search.cpp`) keeps
the encoder's output, 640 numbers for each 80 ms, and searches it with the model's
own prediction network and joint, by a beam search over a graph of tokens
(`fix_graph.py`). The graph holds what people say to fix this very text:

- the typed words, with one changed, added or left out, after an opening such as
  "no, I meant" or without one, and a second change at a further cost;
- in the changed place, an everyday word that sounds like the typed one, dearer the
  less alike it sounds, or any word at all, dearer still;
- "change A to B", "not A, B" and "B, not A", and words spelled letter by letter;
- anything else, beside the graph, at a cost of 6.

Rust then sums the likelihood of the hearings that would do the same to the text,
takes the likeliest outcome (`fix_hearing.rs`), and gives that hearing to the rule
of the [placement study](../fix-placement-2026-12/README.md), which decides as
before. `peek` feeds 1.12 s.

The engine's libraries and the model are the shipped ones, byte for byte, and a
dictation never loads the new one.

## Sets

- **Tuned on:** every third of the 1,292 recorded fixes of the
  [first study](../fix-by-sound-2026-12/README.md), 431.
- **Held out:** its 634 others, in other voices. Looked at once the costs were
  chosen, and nothing changed after.
- **Fresh:** the 37 longer dictations of the placement study, 508 fixes in six
  voices with noise in half of them, scored once with the finished product code: the
  worker's own classes and Rust's choice and rule. No cost was chosen on it.

Each recording is also said to its text as it should be, where nothing may change,
and to another text.

## Results

Tuned on and held out, where both ways hear the whole recording and the engine's
`finish`:

| | | Right | Partly right | Same word still wrong | Damaged | Refused | Right already, changed | Another text, changed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Tuned on (431) | before | 224 | 13 | 20 | 4 | 170 | 54 of 370 | 5 of 216 |
| | with the search | 257 | 11 | 21 | 4 | 138 | 52 of 370 | 5 of 216 |
| Held out (634) | before | 348 | 7 | 58 | 6 | 215 | 99 of 462 | 6 of 317 |
| | with the search | 380 | 6 | 56 | 3 | 189 | 91 of 462 | 6 of 317 |

Fresh, as VOCO itself asks for the words, 0.25 s after the last one:

| 508 fixes | Right | Partly right | Same word still wrong | Damaged | Refused | Heard word for word |
| --- | --- | --- | --- | --- | --- | --- |
| VOCO before | 271 | 2 | 22 | 4 | 209 | 223 |
| with 1.12 s of silence alone | 302 | 3 | 25 | 4 | 174 | 273 |
| with the search too | 343 | 4 | 39 | 2 | 120 | 339 |

81 fixes that were not right before are right, and 9 that were right are not. Of
184 said to a text that was right already, 12, 13 and 13 changed it. Of 254 said to
another text, none changed anything in any arm.

### How much silence brings the words out

99 of the tuned-on recordings, cut 0.25 s after the words:

| Silence fed | Greedy, right | All words right | Search, right | All words right |
| --- | --- | --- | --- | --- |
| 0.56 s, as shipped | 34 | 34 | 45 | 52 |
| 1.12 s | 41 | 43 | 47 | 55 |
| 1.68 s | 44 | 47 | 49 | 59 |
| `finish` | 43 | 43 | | |

1.12 s was chosen: a third step costs as much again for two more. People pause
within a fix too, and the recognizer then hears a longer pause than they made. With
half a second of quiet in the middle of 24 longer fixes, 14 were right whether VOCO
had asked there not at all, for 0.56 s or for 1.12 s.

## What was tried

On the tuned-on set. "Changed" is text that was right already, of 370.

| Change | Right | Damaged | Changed |
| --- | --- | --- | --- |
| Before | 224 | 4 | 54 |
| As built | 257 | 4 | 52 |
| Sounding less alike costs 6 instead of 10 a unit | 258 | 4 | 56 |
| 15 instead of 10, and 0.5 more for any of them | 252 | 4 | 51 |
| A word of the same sound costs 1 | 249 | 4 | 47 |
| Refuse where the best two outcomes are within 0.5 | 242 | 3 | 41 |
| Changes nothing: 1 likelier | 239 | 2 | 36 |
| Changes nothing: 1 less likely | 274 | 5 | 70 |
| No second change and no spelling | 255 | 4 | 52 |
| 16 token sequences kept instead of 32 | 257 | 5 | 53 |
| The recognizer's own hearing counts 2 more | 250 | 3 | 57 |

- Asking more of a change trades fixes for changes of right text, about one for
  one. The costs built in are where neither harm rose: refusing near ties would have
  taken 15 fixes for 11 fewer changes of right text.
- Taking the model's own sense of language away (a fifth or two fifths of its
  prediction network's score) gave as many right or fewer: on 323 fixes 207 to 210
  and 199 to 204, instead of 208.
- Weighing the whole sentence by the prediction network gave no more: 208 and 208.
- A free beam search, without the graph, gave 193 instead of the greedy 186 of 323,
  and 59 changes of right text instead of 51. The text is what helps, not the
  search alone.

## What it costs

On 21 recordings, on four cores with nothing else running, in seconds:

| | Start | One step (0.56 s of sound), median and worst | `peek`, median and worst |
| --- | --- | --- | --- |
| Dictation, no search | 0.00 | 0.15, 0.22 | 0.28, 0.40 |
| A fix of 30 words | 0.54 | 0.27, 0.52 | 0.65, 0.93 |
| A fix of 8 words | 0.10 | 0.28, 0.53 | 0.62, 1.03 |

- The search uses three threads. On one, the worst step took 0.9 s, longer than the
  sound it holds.
- From the end of the words to the changed field, VOCO in a private X11 session took
  1.04 s in the middle of nine fixes and 2.12 s at most, where it had taken 0.73 s and
  2.09 s. All 17 steps of that suite passed, and all 31 in GNOME, where the median was
  1.22 s.
- A worker that has heard one 12 s fix holds about 60 MB more, beside its 970 MB.
- Rust takes about 0.2 s to list the near-sounding words of a 30 word text.
- A dictation is what it was: 1,128 answers of the worker in seven runs of
  `scripts/check-speech.sh`, partial and final, are the same as those of the worker
  before.

## What still fails

- **Words of the same sound**: "sails" for "sales", "fair" for "fare". The sound
  can't say which, so these are a large part of what is still wrong, in both
  directions. The product contract's second try is for them.
- **Near ties**: "Harry" and "hairy", "guard" and "God", "nine" and "night" are
  within 0.5 of each other in the model's own likelihood. A bigger model could tell
  more of them apart.
- **An "um" within the phrase** can melt into the word beside it: "The um, rule is"
  became "The emerald is", and "The um, certain" "The uncertain". 5 of the 9 fixes
  lost on the fresh set are these.
- **Spelled words** can lose or change a letter: "F, R, E, I, G, H, T" was written
  "FREGHT". Of the 35 spelled in the fresh set 10 came out right, 8 before.
- **Names no list knows** compete as any word, so the recognizer's own spelling
  stands: "Brixton" was heard as "brickstain". My words are left to the recognizer.
- **What the rule doesn't do**: given exactly what was said, it fixes 1,072 of the
  1,292, refuses 206 and gets 14 wrong. That is the ceiling for any hearing.

## What couldn't be measured

- **Another model.** NVIDIA's Parakeet Unified EN 0.6B, or a second pass by an
  offline model, may tell the near ties apart. Hugging Face and NGC, which hold the
  files, are not reachable from the test machine, so nothing here says whether it
  would. A second model would also double the download, and is the owner's decision.
- **People's voices.** No recordings of people were at hand.

## Limits

- Synthetic voices, English only, one recognizer; the sentences of all three sets
  come from the authors of VOCO's rules.
- The first two tables search saved encoder output through the research copy of the
  graph, which gives the same first hearing as the product's on 88 of 93 recordings
  compared; the fresh set ran the product's code.

## Files

- `results/tuned-on.jsonl`, `held-out.jsonl`: each trial with what was heard and
  what came of it, before and after, and the likeliest hearings.
- `results/fresh.jsonl`: the same through the product's code: `app` as VOCO heard it
  before, `greedy2` with the longer silence alone, `new` with the search.
- `harness/final.py` made the last; it needs the recordings, which aren't kept here.
  `harness/hear.py` hears any recording for a text and prints the hearings and the
  decision. `scripts/evaluate-fix-speech.py` compares the arms `shipped` and
  `leaned` with flite's voices.

## The sealed test

[The placement study's sealed test](../fix-placement-2026-12/README.md#the-sealed-test)
was heard again through the joined code: a random part of it, once, after everything
was frozen. "Before" is the recognizer's own words and the rule as they were before
the placement study.

| | Before | Now |
| --- | --- | --- |
| Right, of 692 | 212 | 236 |
| Partly right | 31 | 37 |
| The same word still wrong | 49 | 51 |
| Damaged | 28 | 13 |
| Refused | 372 | 355 |
| Text already right, changed, of 360 | 75 | 42 |
| Other texts changed, of 120 | 2 | 1 |

The gain in right fixes is smaller here than on the fresh set, since most of these
sentences were kept because the recognizer mishears them. The harm is about half.
