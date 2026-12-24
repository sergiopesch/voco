# Fewer refused and fewer wrong fixes, December 2026

**Question:** Of the spoken fixes VOCO still refused or got wrong after
[placing them by sound](../fix-by-sound-2026-12/README.md), which could a better
rule get right, without changing more text that was right?

**Answer:** Some, and with less harm. On 1,926 synthetic fixes, right ones went
from 923 to 1,007 and damaged ones from 29 to 20. Counting a second try, 1,089
became 1,209. About a fifth of the fixes can't be helped by any rule: the right
word isn't in what the recognizer heard.

All audio is synthetic speech, and the figures compare two versions of the rule.
They don't say how often a person's fix will work. Both sets of the first study
were used to tune this one; only the fresh set below was not.

**On a test the rule's author never saw, it got no more right, only did less harm:**
see [the sealed test](#the-sealed-test).

## Why fixes failed

Of the first study's 1,926 tries, 194 said only the word, or spelled it without
an opening, which VOCO mostly refuses on purpose. The other 1,732, before this
study:

| What the recognizer heard | Right | Refused | Changed, not right |
| --- | --- | --- | --- |
| The right word | 896 | 193 | 43 |
| The words around one to take out | 23 | 27 | 2 |
| A word that sounds the same | 0 | 131 | 19 |
| Part of two mistakes | 0 | 10 | 28 |
| Neither: another word, or the wrong one again | 0 | 253 | 107 |

The last row is out of reach for a rule: 360 of 1,732, or 21%. So is a word
that sounds the same at the first asking, since the text may be right.

## What changed

- **Misheard frames.** "We place base with bass", "I met ladder" and "nut beach
  pier" are read as the fixes they are, when the word named as wrong is heard just
  as it is typed.
- **Spelling.** "It's P I E R" is "pier", for everyday words. A hesitation that ran
  into a word is taken off it: "unboat".
- **Two mistakes in one phrase** are both fixed where the words between match.
- **The end of the hearing.** A first or last word misheard no longer hides the
  place of the others.
- **A second try.** "Change sales to sails" is heard as one word twice. Its twin is
  now offered and written when said again. "A" for "the" waits for a second try
  too, and "in" is never offered as "inn".
- **More refusals.** Nothing is written that may only be the typed word misheard: a
  small word for a small one, a word cut off, letters, a name in another spelling.
  After an opening alone, words people seldom fix cost more. A place is refused
  when a heard word dropped beside it fits the text better than the change does.

## Results

| | | Right | Partly right | Same word still wrong | Damaged | Refused |
| --- | --- | --- | --- | --- | --- | --- |
| First study, tuned on (1,292) | before | 605 | 24 | 76 | 22 | 565 |
| | after | 661 | 26 | 61 | 14 | 530 |
| First study, held out then (634) | before | 318 | 11 | 59 | 7 | 239 |
| | after | 346 | 7 | 56 | 6 | 219 |
| Fresh (508) | before | 285 | 6 | 21 | 8 | 188 |
| | after | 310 | 4 | 24 | 5 | 165 |

Said again, a little slower, after a refusal:

| | Second tries | Right | Still wrong or partly | Damaged | Refused |
| --- | --- | --- | --- | --- | --- |
| First study, before | 614 | 166 | 39 | 16 | 393 |
| First study, after | 576 | 202 | 34 | 5 | 335 |

Changes to text that should have stayed:

| | Before | After |
| --- | --- | --- |
| Voice correction research, right already or another place (1,480) | 9 | 5 |
| The same, after "No," | 10 | 7 |
| The same, after "I meant" | 10 | 6 |
| Research's fixes that came out right (740) | 674 | 670 |
| First study's words said to text that was right already (1,571) | 300 | 262 |
| Fresh, right already (333) | 40 | 37 |
| First study's words said to twelve other texts each, drawn anew (23,112) | 396 | 304 |
| Heard with the lean of the other text (441) | 13 | 12 |
| Fresh, another text (508) | 5 | 3 |

The rows for text that was right already use words that sound like others on
purpose, so most of them are misheard; a person's text holds fewer.

The fresh set has 37 longer sentences (`fresh_items.py`), heard after the rule was
finished. Two faults it showed were then corrected: "change can to can't" was
refused, and "PAST. E." was written as "past E". That moved one fix, from 309 to
310.

A decision takes about 1 ms and at most 17 ms on a busy test machine. A long phrase
that began with "not" took up to 0.6 s before, since each pair of sounds was looked
up in a list.

## What was tried and dropped

- Hearing the fix again with a stronger lean, none, or silence around it: none of
  them beat the first hearing on 202 recordings.
- Aligning the whole phrase by phonemes: about 8 more right of 1,926.
- Looser limits when the same fix is refused twice: at best 2 more right and 4 more
  wrong. The recognizer repeats its mistakes.

## What a rule may not do now

These need a change of the product contract. None is built in.

- **The word and its spelling**, "Pier, P I E R", without an opening: 57 tries.
- **Naming two words that sound the same** and changing at the first asking.
- **A word that doesn't sound like the typed one**, beside three words heard as
  typed: "Dinner is at five" for "nine". Tried on the first study's sets: 5 right,
  5 still wrong, and 1 or 2 more wrong changes among the 1,480.
- **A word that was left out**, beside words on one side only.

## Limits

- Synthetic voices, English only, one recognizer, and sentences written by the
  rule's author.
- `results/` has every try with each rule's outcome.

## The sealed test

Another author wrote 144 errors in 136 sentences, most of them kept because the
recognizer mishears them, with voices the rule wasn't tuned on and noise in 28% of
the fixes. The frozen rule was scored on it once. It is harder than the sets above,
so only compare rules on it.

| | Rule before | Frozen rule | With one word said alone |
| --- | --- | --- | --- |
| Right, of 1,542 | 474 | 458 | 478 |
| Partly right | 60 | 64 | 65 |
| The same word still wrong | 115 | 111 | 115 |
| Damaged | 55 | 53 | 53 |
| Refused | 838 | 856 | 831 |
| Text already right, changed, of 1,584 | 329 | 308 | 309 |
| Other texts changed, of 6,168 | 92 | 57 | 61 |

Of the 1,542, 832 were misheard, and 58 of those came out right; of the 710 heard as
said, 400 did. The last column takes a word said without "no" where it sounds much
alike. Its limit was chosen on the 68 such tries of the tuning sets.

More look-ahead for the recognizer, 1.12 s instead of 0.56 s, which a fix could
afford, didn't help: on the 634 tries of the first held-out set, 454 instead of 449
words of 2,593 were wrong and 334 instead of 346 fixes right.
