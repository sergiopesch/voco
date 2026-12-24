# Placing a spoken fix by its sound, December 2026

**Question:** A spoken fix often names the right word and too little around it, so
the checked rule finds no place: "No, the pier", "send the graph", "change beach
to pier". Can how words sound say where such a fix goes, without changing the
wrong text?

**Answer:** Mostly. On 47 new sentences in voices the rule was never tuned on,
right fixes went from 126 to 318 of 634, and fixes that damaged a right word from
5 to 7. Another 30 came out right when a same-sounding word was said a second
time. The price is seen when the person repeats text that is already right and the
recognizer mishears it: on the voice correction research's 1,480 collateral
trials, wrong changes rose from 1 to 9.

All audio here is synthetic speech, so the figures compare two versions of the
rule. They don't say how often a person's fix will work.

## What went wrong before

Of 1,292 synthetic fixes, 541 said only the word or spelled it, which VOCO refuses
on purpose without an opening such as "no". Of the other 751, 358 came out right:

| Why the rest didn't | Tries |
| --- | --- |
| Heard right, but with words on one side only, or none | about 154 |
| Heard as the word already typed, mostly one that sounds the same | 71 |
| Misheard, and refused | about 84 |
| Misheard, and written | 53 |

Hearing each fix five ways (no lean, two stronger leans, padded with silence) and
voting on it was tried first. On 202 recordings it went from 101 to 104 right, so
it was dropped. The speech engine gives no second-best answers to choose from.

## The rule

It is asked only after the checked rule refuses (`by_sound.rs`). Pronunciations
are CMUdict's. Two words differ by the edit distance between their phonemes,
divided by the longer one's length: a vowel for another costs 0.5, two consonants
that are often confused 0.4, any other 1.

| What was said | Limit on the difference |
| --- | --- |
| Both words: "change beach to pier", "pier, not beach" | 0.3, to the word named as wrong |
| Two or more typed words on one side | 0.4 |
| One typed word on one side | 0.2, or 0.4 after an opening |
| Nothing beside it, after an opening: "No, pier" | 0.4, or 0.35 for a short word |

Another place within 0.17 of the best one refuses (0.1 where both words are named).
A word that is already typed is never changed at the first asking. If it has a
single everyday word that sounds the same, VOCO offers it, and writes it only when
the same is said again at once.

The limits were chosen on `everyday_items.py` and on the research's trials. Looser
ones fixed more and damaged more: 0.6 and 0.5 beside typed words gave 8 more right
and 4 more damaged of the 1,292.

## Results

| | Right | Partly right | The same word still wrong | Damaged | Refused | Right when said again |
| --- | --- | --- | --- | --- | --- | --- |
| Tuned on, before (1,292) | 358 | 21 | 43 | 14 | 856 | |
| Tuned on, after | 605 | 24 | 76 | 22 | 565 | 62 |
| Held out, before (634) | 126 | 8 | 17 | 5 | 478 | |
| Held out, after | 318 | 11 | 59 | 7 | 239 | 30 |

"The same word still wrong" is mostly a misheard fix in the right place: "bill" to
"pill" typed "post". Saying it again can still fix it.

Said to text they weren't about, the held-out fixes changed 135 of 7,608, up from
22; the others 208 of 15,504, up from 98. Nearly all are "No," or "I meant" before
a single word.

On the voice correction research's trials ([its record](https://github.com/sergiopesch/voco/tree/claude/beautiful-thompson-u05jyb/research/voice-correction-checked-2026-11)):

| | Right of 740 | Wrong place of 1,480 |
| --- | --- | --- |
| Before | 672 | 1 |
| After | 674 | 9 |
| After, said with "No," | 671 | 10 |
| After, said with "I meant" | 675 | 10 |

All nine repeat text that was right already and was misheard. On text a fix wasn't about, 7, 50 and 100 dictations away,
1 of 1,110 changed.

## Limits

- Synthetic voices, English only, and one recognizer.
- The held-out sentences were written by the rule's author.
- `results/` has every try: what was typed, wanted and heard, and each rule's
  outcome.
