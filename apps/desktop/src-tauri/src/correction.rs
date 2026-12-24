//! Fixing text by voice: where words said again belong in what VOCO typed.
//!
//! A pure function of the text VOCO pasted in the last dictation and the words
//! the person said to fix it. It is the rule the voice correction research
//! measured (rule 3 of `research/voice-correction-checked-2026-11`), with the
//! one refusal that record's post hoc analysis found stopped its last
//! collateral change. It decides on normalized words and then writes the
//! change into the pasted characters, keeping each replaced word's own
//! punctuation, so the form of the text holds where the words are right.
//!
//! Where it finds no place, how the words sound may (`by_sound.rs`).
//!
//! The rule only ever refuses when unsure: no change is a normal answer.

use crate::by_sound::{self, Sounded};

/// The rule looks at the last WINDOW words typed.
pub const WINDOW: usize = 30;

/// A heard run must fit its place better than anywhere else by this much.
const MARGIN: usize = 1;

/// A word as the rule compares it: lower case, letters, digits, underscores
/// and apostrophes only, without apostrophes at its ends.
pub fn norm(word: &str) -> String {
    let kept: String = word
        .chars()
        .flat_map(char::to_lowercase)
        .filter(|c| c.is_alphanumeric() || *c == '_' || *c == '\'')
        .collect();
    kept.trim_matches('\'').to_string()
}

/// A text's normalized words, with those that normalize to nothing dropped.
pub fn words(text: &str) -> Vec<String> {
    text.split_whitespace()
        .map(norm)
        .filter(|word| !word.is_empty())
        .collect()
}

/// Edit distance between two sequences.
fn distance<T: PartialEq>(a: &[T], b: &[T]) -> usize {
    let mut row: Vec<usize> = (0..=b.len()).collect();
    for (i, x) in a.iter().enumerate() {
        let mut previous = row[0];
        row[0] = i + 1;
        for (j, y) in b.iter().enumerate() {
            let here = (row[j + 1] + 1)
                .min(row[j] + 1)
                .min(previous + usize::from(x != y));
            previous = row[j + 1];
            row[j + 1] = here;
        }
    }
    row[b.len()]
}

/// Whether two words are the same or nearly spelled alike: one letter apart
/// from four letters, two from eight.
fn close(a: &str, b: &str) -> bool {
    if a == b {
        return true;
    }
    let a: Vec<char> = a.chars().collect();
    let b: Vec<char> = b.chars().collect();
    let longest = a.len().max(b.len());
    longest >= 4 && distance(&a, &b) <= if longest >= 8 { 2 } else { 1 }
}

fn exact(a: &str, b: &str) -> bool {
    a == b
}

type Same = fn(&str, &str) -> bool;

/// Every place (p, q) whose end words match the heard words' ends, with the
/// edit distance between the typed and heard words strictly between them.
fn candidates(window: &[String], heard: &[String], same: Same) -> Vec<((usize, usize), usize)> {
    let interior = &heard[1..heard.len() - 1];
    let mut found = Vec::new();
    for (p, first) in window.iter().enumerate() {
        if !same(first, &heard[0]) {
            continue;
        }
        for q in p + 1..window.len() {
            if same(&window[q], &heard[heard.len() - 1])
                && (q - p - 1).abs_diff(interior.len()) <= 1
            {
                found.push(((p, q), distance(&window[p + 1..q], interior)));
            }
        }
    }
    found
}

/// The single cheapest place, when its cost is at least one and at most half
/// the interior, rounded up.
fn place(heard: &[String], found: &[((usize, usize), usize)]) -> Option<(usize, usize)> {
    let lowest = found.iter().map(|(_, cost)| *cost).min()?;
    let best: Vec<_> = found.iter().filter(|(_, cost)| *cost == lowest).collect();
    let interior = heard.len() - 2;
    (best.len() == 1 && (1..=interior.div_ceil(2)).contains(&lowest)).then(|| best[0].0)
}

/// The steps in order: heard words dropped at the start, at the end, and how
/// end words match. Both ends exact first, then nearly alike, then one heard
/// word dropped from either end, then both.
fn steps() -> Vec<(usize, usize, Same)> {
    let mut order: Vec<(usize, usize, Same)> = vec![(0, 0, exact), (0, 0, close)];
    let drops = [(0, 1), (1, 0), (1, 1)];
    order.extend(drops.iter().map(|&(i, j)| (i, j, exact as Same)));
    order.extend(drops.iter().map(|&(i, j)| (i, j, close as Same)));
    order
}

/// A decision: the typed words strictly between `p` and `q` become the heard
/// words strictly between their ends, after `i` heard words were dropped at
/// the start and `j` at the end. `step` is the step that decided.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Decision {
    pub p: usize,
    pub q: usize,
    pub i: usize,
    pub j: usize,
    pub step: usize,
}

/// Rule 2: the first step that finds any place decides, change or not.
fn decide(window: &[String], heard: &[String]) -> Option<Decision> {
    for (step, (i, j, same)) in steps().into_iter().enumerate() {
        if heard.len() < i + j + 3 {
            continue;
        }
        let part = &heard[i..heard.len() - j];
        let found = candidates(window, part, same);
        if !found.is_empty() {
            let (p, q) = place(part, &found)?;
            return Some(Decision { p, q, i, j, step });
        }
    }
    None
}

/// For each end position e, the least word edit distance between all the
/// heard words and a run of window words ending just before e, and where the
/// cheapest such run starts (Sellers' approximate matching).
fn fits(window: &[String], heard: &[String]) -> (Vec<usize>, Vec<usize>) {
    let mut cost = vec![0; window.len() + 1];
    let mut start: Vec<usize> = (0..=window.len()).collect();
    for (row, word) in heard.iter().enumerate() {
        let (mut diagonal, mut diagonal_start) = (cost[0], start[0]);
        cost[0] = row + 1;
        for column in 1..=window.len() {
            let options = [
                (
                    diagonal + usize::from(&window[column - 1] != word),
                    diagonal_start,
                ),
                (cost[column] + 1, start[column]),
                (cost[column - 1] + 1, start[column - 1]),
            ];
            (diagonal, diagonal_start) = (cost[column], start[column]);
            (cost[column], start[column]) = options.into_iter().min().unwrap_or_default();
        }
    }
    (cost, start)
}

/// How well all the heard words fit the place (p, q), and the best place
/// that shares no word with it.
fn here_and_away(window: &[String], heard: &[String], p: usize, q: usize) -> (usize, usize) {
    let (cost, start) = fits(window, heard);
    let here = (q + 1..=window.len())
        .filter(|&e| start[e] <= p)
        .map(|e| cost[e])
        .min()
        .unwrap_or(heard.len());
    let away = (1..=window.len())
        .filter(|&e| e <= p || start[e] > q)
        .map(|e| cost[e])
        .min()
        .unwrap_or(heard.len());
    (here, away)
}

/// Rule 3 and the post hoc bound. Rule 2's decision, refused when a later step
/// decided and all the heard words don't fit the place better by MARGIN than
/// any run of typed words that shares no word with it, or when more than half
/// the heard words don't fit the place at all.
pub fn checked(window: &[String], heard: &[String]) -> Option<Decision> {
    let decision = decide(window, heard)?;
    let (here, away) = here_and_away(window, heard, decision.p, decision.q);
    if decision.step > 0 && away.saturating_sub(here) < MARGIN {
        return None;
    }
    if here * 2 > heard.len() {
        return None;
    }
    Some(decision)
}

/// The window's words after the decision.
pub fn apply(window: &[String], heard: &[String], decision: Decision) -> Vec<String> {
    let mut out = window[..=decision.p].to_vec();
    out.extend_from_slice(&heard[decision.i + 1..heard.len() - decision.j - 1]);
    out.extend_from_slice(&window[decision.q..]);
    out
}

/// (a, (b, c)): the words before[a..b] became after[a..c].
fn change(before: &[String], after: &[String]) -> (usize, (usize, usize)) {
    let shortest = before.len().min(after.len());
    let mut a = 0;
    while a < shortest && before[a] == after[a] {
        a += 1;
    }
    let mut tail = 0;
    while tail < shortest - a && before[before.len() - 1 - tail] == after[after.len() - 1 - tail] {
        tail += 1;
    }
    (a, (before.len() - tail, after.len() - tail))
}

/// Byte ranges of the text's whitespace-separated tokens that hold a word.
fn tokens(text: &str) -> Vec<(usize, usize)> {
    let mut spans = Vec::new();
    let mut start = None;
    for (index, c) in text.char_indices().chain([(text.len(), ' ')]) {
        match (c.is_whitespace(), start) {
            (false, None) => start = Some(index),
            (true, Some(from)) => {
                if !norm(&text[from..index]).is_empty() {
                    spans.push((from, index));
                }
                start = None;
            }
            _ => {}
        }
    }
    spans
}

/// An accent of its own belongs to the word it stands on.
fn word_char(c: char) -> bool {
    c.is_alphanumeric() || matches!(c, '_' | '\'' | '\u{300}'..='\u{36f}')
}

/// A token split into its leading punctuation, its core and its trailing
/// punctuation.
fn edge(token: &str) -> (&str, &str, &str) {
    let core_start = token.find(word_char).unwrap_or(token.len());
    let core_end = token
        .rfind(word_char)
        .map(|at| at + token[at..].chars().next().map_or(1, char::len_utf8))
        .unwrap_or(core_start);
    (
        &token[..core_start],
        &token[core_start..core_end],
        &token[core_end..],
    )
}

/// The heard text's tokens without the punctuation around them.
fn surface(text: &str) -> Vec<&str> {
    tokens(text)
        .into_iter()
        .map(|(a, b)| edge(&text[a..b]).1)
        .collect()
}

/// Whether text that ends so has ended a sentence.
fn ends_sentence(text: &str) -> bool {
    text.trim_end_matches(CLOSERS).ends_with(ENDERS)
}

const ENDERS: [char; 4] = ['.', '?', '!', '\u{2026}'];
const OPENERS: [char; 5] = ['"', '(', '[', '\u{201c}', '\u{2018}'];
const CLOSERS: [char; 6] = ['"', '\'', ')', ']', '\u{201d}', '\u{2019}'];

fn capital(word: &str) -> bool {
    word.chars().next().is_some_and(char::is_uppercase)
}

fn with_first(word: &str, change: impl Fn(char) -> String) -> String {
    let mut letters = word.chars();
    letters.next().map_or_else(String::new, |first| {
        format!("{}{}", change(first), letters.as_str())
    })
}

fn capitalized(word: &str) -> String {
    with_first(word, |first| first.to_uppercase().collect())
}

/// A word without the capital it was given; the recognizer also writes one in
/// capitals only, "AFFECT".
fn uncapitalized(word: &str) -> String {
    match in_capitals(word) {
        true => word.to_lowercase(),
        false => with_first(word, |first| first.to_lowercase().collect()),
    }
}

/// Whether every letter is a capital, and there are several.
fn in_capitals(word: &str) -> bool {
    word.chars().filter(|c| c.is_uppercase()).count() > 1 && !word.chars().any(char::is_lowercase)
}

/// Small words that name nothing. The recognizer starts a sentence after a
/// pause, so one of these can be heard with a capital it hasn't in the text.
const SMALL_WORDS: [&str; 55] = [
    "a", "all", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from", "had", "has",
    "have", "he", "her", "his", "how", "if", "in", "is", "it", "its", "my", "no", "not", "of",
    "on", "one", "or", "our", "she", "so", "that", "the", "their", "then", "there", "they", "this",
    "to", "was", "we", "were", "what", "when", "where", "which", "who", "why", "with", "yes",
    "you", "your",
];

/// A change to the pasted text: the characters `start..end` (byte offsets)
/// become `replacement`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Edit {
    pub start: usize,
    pub end: usize,
    pub replacement: String,
}

impl Edit {
    pub fn applied(&self, text: &str) -> String {
        format!(
            "{}{}{}",
            &text[..self.start],
            self.replacement,
            &text[self.end..]
        )
    }
}

/// How the typed words become the new ones, in order: a typed word and the new
/// one in its place, a typed word that goes, or a new one that comes.
/// Word for word wherever that costs no more, and otherwise the most alike.
fn aligned(typed: &[String], new: &[String]) -> Vec<(Option<usize>, Option<usize>)> {
    const GAP: usize = 100;
    let instead = |a: &String, b: &String| {
        if a == b {
            return 0;
        }
        let (a, b): (Vec<char>, Vec<char>) = (a.chars().collect(), b.chars().collect());
        GAP + GAP * distance(&a, &b) / (2 * a.len().max(b.len()).max(1))
    };
    let mut cost = vec![vec![0; new.len() + 1]; typed.len() + 1];
    for i in 0..=typed.len() {
        for j in 0..=new.len() {
            cost[i][j] = match (i, j) {
                (0, _) => j * GAP,
                (_, 0) => i * GAP,
                _ => (cost[i - 1][j - 1] + instead(&typed[i - 1], &new[j - 1]))
                    .min(cost[i - 1][j] + GAP)
                    .min(cost[i][j - 1] + GAP),
            };
        }
    }
    let (mut i, mut j, mut pairs) = (typed.len(), new.len(), Vec::new());
    while i + j > 0 {
        if i > 0 && j > 0 && cost[i][j] == cost[i - 1][j - 1] + instead(&typed[i - 1], &new[j - 1])
        {
            (i, j) = (i - 1, j - 1);
            pairs.push((Some(i), Some(j)));
        } else if i > 0 && cost[i][j] == cost[i - 1][j] + GAP {
            i -= 1;
            pairs.push((Some(i), None));
        } else {
            j -= 1;
            pairs.push((None, Some(j)));
        }
    }
    pairs.reverse();
    pairs
}

/// Where and what to write so that the pasted text's words a..b become `new`,
/// in the text's own form: a word in another's place takes its punctuation, a
/// sentence keeps its capital and its stop, and quotation marks stay in pairs.
/// `next` is how the word after was heard. A word always stands on both sides
/// (`checked`).
fn form(text: &str, a: usize, b: usize, new: &[&str], next: Option<&str>) -> Option<Edit> {
    let spans = tokens(text);
    let before = spans.get(a.checked_sub(1)?)?.1;
    let after = *spans.get(b)?;
    let token = |index: usize| edge(&text[spans[index].0..spans[index].1]);
    let space_before = |index: usize| &text[spans[index - 1].1..spans[index].0];
    let shown: Vec<String> = (a..b).map(|index| norm(token(index).1)).collect();
    let heard: Vec<String> = new.iter().map(|word| norm(word)).collect();

    // What stands after the word before, up to the word after.
    let mut out = String::new();
    let starts =
        |out: &str| ends_sentence(&text[..before]) && out.trim().is_empty() || ends_sentence(out);
    // From words that go, for the one that follows: an opening quotation mark,
    // a line's end, and the capital of the sentence they began.
    let (mut opening, mut line, mut sentence) = (String::new(), None, false);
    let pairs = aligned(&shown, &heard);
    for (at, &(typed, said)) in pairs.iter().enumerate() {
        match (typed.map(|index| a + index), said.map(|index| new[index])) {
            (Some(index), None) => {
                let (lead, core, trail) = token(index);
                sentence |= capital(core) && starts(&out);
                if space_before(index).contains('\n') {
                    line = Some(space_before(index));
                }
                let opens = lead.contains(OPENERS);
                let closes = trail.contains(CLOSERS);
                if opens && !closes {
                    opening.push_str(lead);
                }
                let kept: String = trail
                    .chars()
                    .filter(|c| ENDERS.contains(c) || CLOSERS.contains(c) && !opens)
                    .collect();
                let ended = ends_sentence(&text[..before]) && out.is_empty() || ends_sentence(&out);
                if !(kept.is_empty() || ended && ends_sentence(&kept)) {
                    out.push_str(&kept);
                }
            }
            (typed, Some(word)) => {
                let (lead, core, trail) = typed.map_or(("", "", ""), token);
                let begins = starts(&out);
                // A new word takes the capital of the one it comes before.
                let place = pairs[at..].iter().find_map(|&(typed, _)| typed);
                let was_capital = capital(token(place.map_or(b, |index| a + index)).1);
                let word = if begins && (was_capital || sentence) {
                    capitalized(word)
                } else if !begins && !capital(core) && SMALL_WORDS.contains(&norm(word).as_str()) {
                    uncapitalized(word)
                } else {
                    word.to_string()
                };
                let space = typed.map_or(" ", space_before);
                out.push_str(line.take().unwrap_or(space));
                out.push_str(&std::mem::take(&mut opening));
                out.push_str(&format!("{lead}{word}{trail}"));
                sentence = false;
            }
            (None, None) => {}
        }
    }

    // The word after changes only by its first letter's case, where it starts
    // the sentence now or no longer does, and by a mark that was opened.
    let mut end = if a == b { before } else { spans[b - 1].1 };
    let (lead, core, _) = token(b);
    let began = ends_sentence(&text[..spans[b - 1].1]);
    let begins = starts(&out);
    let first = if begins && !began && sentence && !capital(core) {
        capitalized(core)
    } else if began
        && !begins
        && !in_capitals(core)
        && next.is_some_and(|word| !capital(word) && norm(word) == norm(core))
    {
        uncapitalized(core)
    } else {
        core.to_string()
    };
    if first != core || !opening.is_empty() || line.is_some() {
        out.push_str(line.unwrap_or(space_before(b)));
        out.push_str(&format!("{opening}{lead}{first}"));
        end = after.0 + lead.len() + core.len();
    }

    // Only what changes: the space before the first word stays where it is.
    let kept = text[before..end]
        .char_indices()
        .zip(out.chars())
        .find(|((_, old), new)| old != new || !old.is_whitespace())
        .map_or(end - before, |((at, _), _)| at)
        .min(out.len());
    let start = if out.trim().is_empty() {
        before
    } else {
        before + kept
    };
    Some(Edit {
        start,
        end,
        replacement: if start == before {
            out
        } else {
            out[kept..].to_string()
        },
    })
}

/// Why no change was made.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NoChange {
    /// Fewer than three words were heard: too few to place.
    TooShort,
    /// The heard words fit no place in the text, or more than one equally.
    NoPlace,
    /// The text already says what was heard.
    AlreadySo,
}

/// Typed words `a..b` that become the heard words `new`, found otherwise than
/// between two typed words.
#[derive(Debug, Clone, PartialEq, Eq)]
struct Pointed {
    a: usize,
    b: usize,
    new: std::ops::Range<usize>,
}

/// Small words the recognizer writes for one another wherever they are said
/// quickly: "a graph" for "the graph".
const WEAK: [&[&str]; 3] = [
    &["a", "an", "the", "that"],
    &["and", "in", "an"],
    &["are", "were", "or", "our"],
];

/// One dictation's words and one hearing's, each as compared and as shown.
struct Both<'a> {
    typed: &'a [String],
    typed_shown: &'a [&'a str],
    heard: &'a [String],
    heard_shown: &'a [&'a str],
    /// Heard words that began a sentence, whose capital says nothing.
    began: &'a [bool],
}

/// The typed words `a..b` become `new`, as shown.
struct Written {
    a: usize,
    b: usize,
    new: Vec<String>,
}

impl Both<'_> {
    /// The change of the typed words `a..b` into the heard words `c..d`. A small
    /// word heard as another stays as typed where a word that says something
    /// changes, since it is that word the fix is for.
    fn written(&self, (a, b): (usize, usize), (c, d): (usize, usize)) -> Written {
        let pairs = aligned(&self.typed[a..b], &self.heard[c..d]);
        let weak_pair = |typed: usize, said: usize| weak(&self.typed[typed], &self.heard[said]);
        let says = pairs.iter().any(|&pair| match pair {
            (Some(typed), Some(said)) => {
                self.typed[a + typed] != self.heard[c + said] && !weak_pair(a + typed, c + said)
            }
            _ => false,
        });
        let new = pairs.iter().filter_map(|&(typed, said)| {
            let shown = match (typed, said?) {
                (Some(typed), said) if says && weak_pair(a + typed, c + said) => {
                    self.typed_shown[a + typed]
                }
                (_, said) => self.heard_shown[c + said],
            };
            Some(shown.to_string())
        });
        let mut change = Written {
            a,
            b,
            new: new.collect(),
        };
        let stays = |word: Option<&String>, at: usize| {
            word.is_some_and(|word| norm(word) == self.typed[at])
        };
        while change.a < change.b && stays(change.new.first(), change.a) {
            change.new.remove(0);
            change.a += 1;
        }
        while change.a < change.b && stays(change.new.last(), change.b - 1) {
            change.new.pop();
            change.b -= 1;
        }
        change
    }

    /// The same, with the second of two mistakes in one phrase: the words heard
    /// on beside the place, as far as they are the typed ones, may hold it, as
    /// "bread and milk from" does for "bred and male from". None before the
    /// heard word `from`, where the fix's own words begin.
    ///
    /// Between two typed words (`anchored`) the place is sure and the phrase may
    /// hold a word misheard. The first one heard is misheard most: there such a
    /// word must sound just the same, and further along it must not.
    fn further(
        &self,
        from: usize,
        typed: (usize, usize),
        heard: (usize, usize),
        anchored: bool,
    ) -> Written {
        let mut change = self.written(typed, heard);
        let word = |said: usize, old: usize| {
            let shown = self.heard_shown[said];
            if (self.began[said] || said == from)
                && self.heard[said] != "i"
                && !capital(self.typed_shown[old])
            {
                uncapitalized(shown)
            } else {
                shown.to_string()
            }
        };
        let kept = |words: std::ops::Range<usize>| {
            let shown = self.typed_shown[words].iter();
            shown.map(|word| word.to_string()).collect::<Vec<_>>()
        };
        let another = |old: usize, said: usize| {
            // Names are heard in too many spellings: "Barclay" for "Berkeley".
            let names = capital(self.typed_shown[old]) && capital(self.heard_shown[said]);
            by_sound::another_word(
                &self.typed[old],
                &self.heard[said],
                !anchored || said == from,
            ) && !(anchored
                && (names
                    || said == from && !by_sound::same_sound(&self.typed[old], &self.heard[said])))
        };
        let mut same = 0;
        for (old, said) in (0..typed.0).rev().zip((from..heard.0).rev()) {
            if self.typed[old] == self.heard[said] {
                same += 1;
            } else if same > 0 && another(old, said) {
                let mut new = vec![word(said, old)];
                new.extend(kept(old + 1..change.a));
                new.append(&mut change.new);
                (change.a, change.new) = (old, new);
            } else if !weak(&self.typed[old], &self.heard[said]) {
                break;
            }
        }
        let mut same = 0;
        for (old, said) in (typed.1..self.typed.len()).zip(heard.1..self.heard.len()) {
            if self.typed[old] == self.heard[said] {
                same += 1;
            } else if same > 0 && another(old, said) {
                change.new.extend(kept(change.b..old));
                change.new.push(word(said, old));
                change.b = old + 1;
            } else if !weak(&self.typed[old], &self.heard[said]) {
                break;
            }
        }
        change
    }
}

fn weak(a: &str, b: &str) -> bool {
    a != b
        && WEAK
            .iter()
            .any(|same| same.contains(&a) && same.contains(&b))
}

/// Where the run of words is typed, when that is one place only.
fn only_place(window: &[String], run: &[String]) -> Option<usize> {
    let mut found = (0..(window.len() + 1).saturating_sub(run.len()))
        .filter(|&at| window[at..at + run.len()] == *run);
    let first = found.next()?;
    found.next().is_none().then_some(first)
}

/// A letter the recognizer wrote for a word it only caught the start or end of:
/// "H" for "huh". "I", "a" and "o" are words.
fn cut_short(heard: &str, typed: &str) -> bool {
    heard.chars().count() == 1
        && typed.chars().count() > 1
        && !heard.chars().all(|c| c.is_numeric())
        && !["i", "a", "o"].contains(&heard)
}

/// The dictation's last or first words, said with the words that lead to them:
/// its end is as sure an end as a typed word is. At least two typed words lead
/// up to it, every one heard as typed and the two nearest typed together
/// nowhere else. One word becomes any other; two only what is alike.
fn at_edge(typed: &[String], window: &[String], heard: &[String]) -> Option<Pointed> {
    let back = |words: &[String]| words.iter().rev().cloned().collect::<Vec<_>>();
    let meets = |window: &[String], heard: &[String], forward: bool| {
        let whole = |words: &[String]| {
            if forward {
                words.concat()
            } else {
                back(words).concat()
            }
        };
        [(1, 1), (2, 2), (2, 1), (1, 2)]
            .into_iter()
            .find(|&(old, new)| {
                let (Some(said), Some(put)) =
                    (heard.len().checked_sub(new), window.len().checked_sub(old))
                else {
                    return false;
                };
                said >= 2
                    && put >= said
                    && heard[..said] == window[put - said..put]
                    && only_place(window, &heard[said - 2..said]).is_some()
                    && heard[said] != window[put]
                    && !cut_short(&heard[said], &window[put])
                    && ((old, new) != (1, 1) || !by_sound::small(&window[put], &heard[said]))
                    && ((old, new) == (1, 1)
                        || alike(&whole(&window[put..]), &whole(&heard[said..])))
            })
    };
    if let Some((old, new)) = meets(window, heard, true) {
        return Some(Pointed {
            a: window.len() - old,
            b: window.len(),
            new: heard.len() - new..heard.len(),
        });
    }
    // The first typed word counts only while the rule reads that far back.
    (typed.len() == window.len())
        .then(|| meets(&back(window), &back(heard), false))
        .flatten()
        .map(|(old, new)| Pointed {
            a: 0,
            b: old,
            new: 0..new,
        })
}

/// Small words that sound the same, of which the recognizer writes one or the
/// other, mostly where a phrase ends: "the graph. Two" for "the graph to".
const SAME_SOUND: [&[&str]; 8] = [
    &["to", "too", "two"],
    &["for", "four", "fur"],
    &["by", "buy", "bye"],
    &["in", "inn"],
    &["their", "there", "they're"],
    &["your", "you're"],
    &["its", "it's"],
    &["here", "hear"],
];

/// The heard words with an end that isn't typed as the typed word that sounds
/// the same, when there is one.
fn ends_as_typed(window: &[String], heard: &[String]) -> Option<Vec<String>> {
    let mut sounded = heard.to_vec();
    for at in [0, heard.len() - 1] {
        if window.contains(&heard[at]) {
            continue;
        }
        let alike = SAME_SOUND
            .iter()
            .find(|same| same.contains(&heard[at].as_str()))
            .and_then(|same| window.iter().find(|word| same.contains(&word.as_str())));
        if let Some(typed) = alike {
            sounded[at].clone_from(typed);
        }
    }
    (sounded != heard).then_some(sounded)
}

/// Hesitations, which the recognizer sometimes writes. They are never words to
/// type, wherever they are said.
const FILLERS: [&str; 9] = ["um", "uh", "er", "erm", "ah", "hm", "hmm", "mm", "mhm"];

/// What people say before the words they are fixing: "no, at the pier on",
/// "it should be at the pier on". Longer ones first where one begins another.
const OPENINGS: [&[&str]; 40] = [
    &["it", "should", "have", "been"],
    &["that", "should", "have", "been"],
    &["i", "meant", "to", "say"],
    &["i", "was", "saying"],
    &["it", "should", "be"],
    &["it", "should", "say"],
    &["it", "should", "read"],
    &["it", "was", "meant", "to", "be"],
    &["that", "should", "be"],
    &["that", "should", "say"],
    &["this", "should", "be"],
    &["this", "should", "say"],
    &["change", "it", "to"],
    &["change", "that", "to"],
    &["change", "this", "to"],
    &["correct", "it", "to"],
    &["correct", "that", "to"],
    &["change", "to"],
    &["should", "be"],
    &["should", "say"],
    &["i", "meant"],
    &["i", "mean"],
    &["i", "said"],
    &["i", "say"],
    &["make", "it"],
    &["make", "that"],
    &["it", "is"],
    &["it's"],
    &["its"],
    &["that's"],
    &["no"],
    &["nope"],
    &["sorry"],
    &["actually"],
    &["wait"],
    &["oh"],
    &["oops"],
    &["okay"],
    &["ok"],
    &["well"],
];

/// Where words may begin after each of the openings heard one after another,
/// the last one first, and at the first word, with at least `left` of them.
fn openings(heard: &[String], left: usize) -> Vec<usize> {
    let mut places = vec![0];
    while let Some(next) = OPENINGS.iter().find_map(|opening| {
        let from = places[places.len() - 1];
        (heard.len() >= from + opening.len() + left
            && opening.iter().zip(&heard[from..]).all(|(a, b)| a == b))
        .then_some(from + opening.len())
    }) {
        places.push(next);
    }
    places.reverse();
    places
}

/// Where the words of the fix may begin: after each of the openings heard one
/// after another, as in "no, I meant", the last one first, and at the first
/// word. Or only where the person began again with the same two words, "at the,
/// at the pier on". Never where fewer than three words are left.
fn beginnings(window: &[String], heard: &[String]) -> Vec<usize> {
    let mut places = openings(heard, 3);
    places.reverse();
    let typed_twice = |pair: &[String]| window.windows(2).filter(|run| *run == pair).count() > 1;
    let again = (1..heard.len().saturating_sub(2)).rfind(|&at| {
        let pair = &heard[at..at + 2];
        places
            .iter()
            .any(|&from| from < at && heard[from..from + 2] == *pair)
            && !typed_twice(pair)
    });
    if let Some(again) = again {
        return vec![again];
    }
    places.reverse();
    places
}

/// Whether a word could be what was typed for the other: at least half of its
/// letters are the same.
fn alike(a: &str, b: &str) -> bool {
    let (a, b): (Vec<char>, Vec<char>) = (a.chars().collect(), b.chars().collect());
    distance(&a, &b) * 2 <= a.len().max(b.len())
}

/// Where the heard words belong, and how many of them only opened the fix.
/// First without every opening. With one, only when the end words are typed as
/// heard, since then it may be among the words to fix, and never so that it is
/// written where nothing like it stood, or a word typed after it goes: "I meant
/// they call me Beth" must not make "as I am. They" into "as I meant they".
fn placed(window: &[String], heard: &[String]) -> Option<Decision> {
    let beginnings = beginnings(window, heard);
    let opened = beginnings[0];
    let decided = beginnings.iter().find_map(|&from| {
        let heard = &heard[from..];
        let decision = checked(window, heard).or_else(|| {
            let sounded = ends_as_typed(window, heard)?;
            checked(window, &sounded).filter(|found| (found.i, found.j) == (0, 0))
        })?;
        let unsure = (opened - from).min(heard.len() - 1);
        if unsure > 0 {
            let typed = &window[decision.p + 1..decision.q];
            let said = &heard[1..heard.len() - decision.j - 1];
            let (a, (b, c)) = change(typed, said);
            let mut written = a..c.min(unsure - 1);
            // A step past the first may drop a word heard at the end alone.
            if !matches!((decision.i, decision.step), (0, 0 | 2))
                || a < unsure && b != c
                || !written.all(|at| alike(&said[at], &typed[at]))
            {
                return None;
            }
        }
        Some(Decision {
            i: decision.i + from,
            ..decision
        })
    })?;
    // The opening may be typed as well: "no it is not from" can be meant for
    // "No is not from" or say no to a later "it is from". Where the opening
    // stands as heard and all of it fits another change, neither is sure.
    let elsewhere = beginnings
        .iter()
        .filter(|&&from| from < decided.i)
        .filter_map(|&from| Some((from, checked(window, &heard[from..])?)))
        .any(|(from, found)| {
            (found.i, found.j, found.step) == (0, 0, 0)
                && window[found.p..].starts_with(&heard[from..opened])
                && apply(window, &heard[from..], found) != apply(window, heard, decided)
        });
    (!elsewhere).then_some(decided)
}

/// What the person says is typed and shouldn't be, after the right words: the
/// place "not" is heard in "at the pier on Friday, not beach".
fn rejected(window: &[String], heard: &[String]) -> Option<usize> {
    let at = heard.iter().rposition(|word| word == "not")?;
    let words = &heard[at + 1..];
    (at >= 3 && !words.is_empty() && window.windows(words.len()).any(|run| run == words))
        .then_some(at)
}

/// Where the heard words belong. Words said to be wrong must be the very words
/// that go, and then only point to the place.
fn located(window: &[String], heard: &[String]) -> Option<Decision> {
    if let Some(at) = rejected(window, heard) {
        let decision = placed(window, &heard[..at])
            .filter(|found| {
                let (typed, said) = (
                    &window[found.p + 1..found.q],
                    &heard[found.i + 1..at - found.j - 1],
                );
                let (a, (b, _)) = change(typed, said);
                a < b && heard[at + 1..].ends_with(&typed[a..b])
            })
            .map(|found| Decision {
                j: found.j + heard.len() - at,
                ..found
            });
        // Otherwise "not" may be a word of the fix, put between two typed words
        // or in the place of one, but never in the place of several.
        return decision.or_else(|| {
            placed(window, heard).filter(|found| {
                let typed = &window[found.p + 1..found.q];
                let said = &heard[found.i + 1..heard.len() - found.j - 1];
                let (a, (b, c)) = change(typed, said);
                !(a..c).contains(&at.wrapping_sub(found.i + 1))
                    || a == b
                    || (b, c) == (a + 1, a + 1)
            })
        });
    }
    placed(window, heard)
}

/// The change that fixes `pasted` with what was `heard`, or why there is none.
pub fn fix(pasted: &str, heard: &str) -> Result<Edit, NoChange> {
    decided(pasted, heard).map(|(edit, _)| edit)
}

/// The change to make when the person says again, at once, words the text
/// already has: the one word of them that has a single other spelling of the
/// same sound, as "sales" has "sails", gets it. So does a small word that was
/// heard as another, as "the" is as "a".
pub fn swap(pasted: &str, heard: &str) -> Option<Edit> {
    if let Ok((edit, _)) = decided_with_letters(pasted, heard) {
        return only_article(pasted, &edit).then_some(edit);
    }
    let typed = words(pasted);
    let offset = typed.len().saturating_sub(WINDOW);
    let window = &typed[offset..];
    let heard: Vec<String> = words(heard)
        .into_iter()
        .filter(|word| !FILLERS.contains(&word.as_str()) || window.contains(word))
        .collect();
    let Some(Sounded::Typed {
        twin: Some((at, twin)),
    }) = by_sound::placed(window, &heard, &openings(&heard, 1))
    else {
        return None;
    };
    let shown = surface(pasted);
    let twin = match capital(shown[offset + at]) {
        true => capitalized(twin),
        false => twin.to_string(),
    };
    let written = Written {
        a: at,
        b: at + 1,
        new: vec![twin],
    };
    pointed(pasted, offset, &written, false)
}

/// Whether what was `heard` so far fixes `pasted`, and nothing said next could
/// belong to it. Without a typed word after the new ones, "on the old" would
/// make "on the beach" "on the old" before the person says "pier".
pub fn settled(pasted: &str, heard: &str) -> bool {
    decided(pasted, heard).is_ok_and(|(_, open)| !open)
}

/// The heard words with those that were spelled out put together: "it's p i e r"
/// and "it's P.I.E. R." say "pier". Only everyday words of three letters or
/// more.
fn spelled_out(heard: &str) -> Option<String> {
    let letters = |token: &str| -> Option<(String, bool)> {
        let parts = || token.split(|c: char| !c.is_alphanumeric());
        let one = parts().all(|part| part.chars().count() < 2);
        let joined: String = parts().collect();
        // "BOSTO. N." holds more than one letter in a token.
        let shown = one || joined.chars().all(char::is_uppercase);
        (shown && !joined.is_empty()).then(|| (joined.to_lowercase(), one))
    };
    let tokens: Vec<&str> = heard.split_whitespace().collect();
    let mut out: Vec<String> = Vec::new();
    let (mut at, mut found) = (0, false);
    while at < tokens.len() {
        let run: Vec<(String, bool)> = tokens[at..].iter().map_while(|t| letters(t)).collect();
        let word: String = run.iter().map(|(letters, _)| letters.as_str()).collect();
        if word.len() > 2 && run.iter().any(|(_, one)| *one) && by_sound::everyday(&word) {
            out.push(format!("{word}."));
            found = true;
        } else {
            out.extend(
                tokens[at..at + run.len().max(1)]
                    .iter()
                    .map(|t| t.to_string()),
            );
        }
        at += run.len().max(1);
    }
    found.then(|| out.join(" "))
}

/// The change, and whether the words it writes were the last ones heard. What
/// was spelled counts as a word only where the letters as heard have no place.
fn decided(pasted: &str, heard: &str) -> Result<(Edit, bool), NoChange> {
    let decided = decided_with_letters(pasted, heard)?;
    match only_article(pasted, &decided.0) {
        true => Err(NoChange::AlreadySo),
        false => Ok(decided),
    }
}

/// Whether the change is only "a" for "the", which are heard as one another. Said
/// again, the person means it (`swap`).
fn only_article(pasted: &str, edit: &Edit) -> bool {
    let (typed, written) = (words(pasted), words(&edit.applied(pasted)));
    let mut changed = typed.iter().zip(&written).filter(|(a, b)| a != b);
    typed.len() == written.len()
        && changed
            .next()
            .is_some_and(|(a, b)| [a, b].iter().all(|word| WEAK[0].contains(&word.as_str())))
        && changed.next().is_none()
}

fn decided_with_letters(pasted: &str, heard: &str) -> Result<(Edit, bool), NoChange> {
    decided_as_heard(pasted, heard).or_else(|refused| match spelled_out(heard) {
        Some(heard) => decided_as_heard(pasted, &heard),
        None => Err(refused),
    })
}

fn decided_as_heard(pasted: &str, heard: &str) -> Result<(Edit, bool), NoChange> {
    let typed = words(pasted);
    let offset = typed.len().saturating_sub(WINDOW);
    let window = &typed[offset..];
    // Every token of `surface` holds exactly one normalized word.
    let (mut heard_shown, mut heard_words) = (Vec::new(), Vec::new());
    // The heard words that a hesitation came before, and those that began a
    // sentence.
    let (mut hesitated, mut began) = (Vec::new(), Vec::new());
    let mut ended = true;
    for (from, to) in tokens(heard) {
        let starts = std::mem::replace(&mut ended, ends_sentence(&heard[from..to]));
        let mut shown = edge(&heard[from..to]).1;
        let mut word = norm(shown);
        if let Some(meant) = by_sound::after_hesitation(&word).filter(|_| !window.contains(&word)) {
            shown = shown.get(shown.len() - meant.len()..).unwrap_or(shown);
            word = meant.to_string();
        }
        if FILLERS.contains(&word.as_str()) && !window.contains(&word) {
            hesitated.push(heard_words.len());
        } else {
            heard_shown.push(shown);
            heard_words.push(word);
            began.push(starts);
        }
    }
    let typed_shown = surface(pasted).split_off(offset);
    let both = Both {
        typed: window,
        typed_shown: &typed_shown,
        heard: &heard_words,
        heard_shown: &heard_shown,
        began: &began,
    };
    // Where the spelling finds no place, the sound may.
    let by_sound = |refused: NoChange| {
        let mut beginnings = openings(&heard_words, 1);
        if let ([_], Some(from)) = (
            &beginnings[..],
            by_sound::after_misheard_opening(window, &heard_words),
        ) {
            beginnings.insert(0, from);
        }
        let from = beginnings[0];
        let change = match by_sound::placed(window, &heard_words, &beginnings) {
            Some(Sounded::Change(change)) => change,
            Some(Sounded::Typed { .. }) => return Err(NoChange::AlreadySo),
            None => return Err(refused),
        };
        let started = began[change.new.start] || change.new.start == from;
        let shown = &heard_shown[change.new.clone()];
        // The typed word spelled out, as in "BOSTO. N.".
        if window[change.a..change.b].concat() == heard_words[change.new.clone()].concat()
            && shown.iter().any(|word| word.chars().count() == 1)
        {
            return Err(NoChange::AlreadySo);
        }
        // Letters, as in "P.R." and "PAST. E.", are what the recognizer writes
        // for part of a word.
        let part = |word: &&str| word.contains('.') || cut_short(&norm(word), "letters");
        if shown.iter().any(part) && !pasted.contains(shown[0]) {
            return Err(refused);
        }
        // Two words for one, of which the second began a sentence: a word cut off.
        let (typed, heard) = ((change.a, change.b), (change.new.start, change.new.end));
        if !change.named
            && typed.1 - typed.0 < shown.len()
            && began[heard.0 + 1..heard.1].contains(&true)
            && by_sound::unalike(&window[typed.0..typed.1], &heard_words[heard.0..heard.1]) > 0.1
        {
            return Err(refused);
        }
        let from = beginnings.into_iter().find(|&at| at <= heard.0);
        let written = match (change.named, from) {
            (false, Some(from)) => both.further(from, typed, heard, false),
            _ => both.written(typed, heard),
        };
        // Never sure yet: the next word may show another place.
        pointed(pasted, offset, &written, started)
            .map(|edit| (edit, true))
            .ok_or(refused)
    };
    if heard_words.len() < 3 {
        return by_sound(NoChange::TooShort);
    }
    let Some(decision) = located(window, &heard_words) else {
        let openings = beginnings(window, &heard_words);
        let said = openings.iter().any(|from| {
            window
                .windows(heard_words.len() - from)
                .any(|run| run == &heard_words[*from..])
        });
        if said {
            return Err(NoChange::AlreadySo);
        }
        let from = openings[0];
        let heard = &heard_words[from..];
        let Some(found) = at_edge(&typed, window, heard) else {
            return by_sound(NoChange::NoPlace);
        };
        // A capital the recognizer only gave what follows a pause says nothing.
        let started = found.new.start == 0;
        let open = found.new.end == heard.len();
        let new = (found.new.start + from, found.new.end + from);
        let written = both.further(from, (found.a, found.b), new, false);
        return pointed(pasted, offset, &written, started)
            .map(|edit| (edit, open))
            .ok_or(NoChange::NoPlace);
    };
    // Compared inside the place only: a word repeated at its end would
    // otherwise carry the change past the typed word that ends it.
    let ends = decision.i + 1..heard_words.len() - decision.j - 1;
    let (a, (b, c)) = change(
        &window[decision.p + 1..decision.q],
        &heard_words[ends.clone()],
    );
    // A word dropped at an end of the heard words may be the one that was meant:
    // "please have the cereal" where "add the serial" is typed.
    let place = (decision.p + 1 + a, decision.p + 1 + b);
    let heard = (ends.start + a, ends.start + c);
    let passed = [
        (decision.q + 1, heard_words.len() - 1, decision.j == 1),
        (
            decision.p.wrapping_sub(1),
            decision.i.wrapping_sub(1),
            decision.i > beginnings(window, &heard_words)[0],
        ),
    ];
    let doubtful = passed.into_iter().any(|(typed, said, dropped)| {
        dropped
            && window.get(typed).is_some_and(|word| {
                let (old, new) = (&window[place.0..place.1], &heard_words[heard.0..heard.1]);
                by_sound::doubtful(old, new, (word, &heard_words[said]))
            })
    });
    // "Market in, not marketing" names both words: "not" isn't one to type.
    let names_both = heard_words[heard.0..heard.1].contains(&"not".to_string())
        && by_sound::names_both(window, &heard_words);
    if doubtful || names_both {
        return by_sound(NoChange::NoPlace);
    }
    // A hesitation where a typed word stood, as in "at the, um, on Friday", is
    // the person looking for the word, not asking for none.
    if a == c && hesitated.contains(&(ends.start + a)) {
        return Err(NoChange::NoPlace);
    }
    let next = heard_shown.get(ends.start + c).copied();
    let from = beginnings(window, &heard_words)[0].min(ends.start);
    let written = both.further(from, place, heard, true);
    let new: Vec<&str> = written.new.iter().map(String::as_str).collect();
    // `next` is the word after only where that stayed the last one.
    let next = next.filter(|_| written.b == place.1);
    // A second word further along may have been the last one heard.
    let open = written.b > place.1;
    if written.b == window.len() {
        pointed(pasted, offset, &written, false)
    } else {
        form(pasted, offset + written.a, offset + written.b, &new, next)
    }
    .map(|edit| (edit, open))
    .ok_or(NoChange::NoPlace)
}

/// `form` for words that may be the text's first or last: it writes between two
/// words, so it gets one of our own on each side.
fn pointed(pasted: &str, offset: usize, written: &Written, started: bool) -> Option<Edit> {
    const BEFORE: &str = "0. ";
    let (a, b) = (offset + written.a, offset + written.b);
    let mut new = written.new.clone();
    // A name keeps its own.
    if started
        && !new.is_empty()
        && by_sound::everyday(&norm(&new[0]))
        && norm(&new[0]) != "i"
        && !surface(pasted)
            .get(a)
            .is_some_and(|word| capital(edge(word).1))
    {
        new[0] = uncapitalized(&new[0]);
    }
    let new: Vec<&str> = new.iter().map(String::as_str).collect();
    let edit = form(&format!("{BEFORE}{pasted} 0"), a + 1, b + 1, &new, None)?;
    let end = edit.end.checked_sub(BEFORE.len())?;
    (end <= pasted.len()).then_some(Edit {
        start: edit.start.checked_sub(BEFORE.len())?,
        end,
        replacement: edit.replacement,
    })
}

/// The words a correction's recognition leans toward: the last WINDOW words
/// typed, each once, as typed, without the punctuation around them.
pub fn lean_list(pasted: &str) -> Vec<String> {
    let shown = surface(pasted);
    let mut seen = std::collections::HashSet::new();
    shown[shown.len().saturating_sub(WINDOW)..]
        .iter()
        .filter(|term| seen.insert(term.to_lowercase()))
        .map(|term| term.to_string())
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn w(text: &str) -> Vec<String> {
        words(text)
    }

    fn rule3(window: &str, heard: &str) -> Option<String> {
        let (window, heard) = (w(window), w(heard));
        checked(&window, &heard).map(|d| apply(&window, &heard, d).join(" "))
    }

    const TYPED: &str = "let's meet at the peer on thursday afternoon";
    const FIXED: &str = "let's meet at the pier on thursday afternoon";

    #[test]
    fn a_word_heard_in_capitals_loses_them_all() {
        let fixed = |typed: &str, heard: &str| fix(typed, heard).unwrap().applied(typed);
        let typed = "Could you effect the change before the meeting starts?";
        assert_eq!(
            fixed(typed, "No, AFFECT."),
            "Could you affect the change before the meeting starts?"
        );
        // One typed so keeps them.
        assert_eq!(
            fixed(
                "We met there. NASA called us today",
                "met there and nasa called"
            ),
            "We met there. And NASA called us today"
        );
    }

    #[test]
    fn the_research_cases_decide_as_recorded() {
        assert_eq!(rule3(TYPED, "at the pier on").as_deref(), Some(FIXED));
        // A nearly alike end, and a garbled first word dropped.
        assert_eq!(
            rule3(TYPED, "at the pier on thursdays").as_deref(),
            Some(FIXED)
        );
        assert_eq!(
            rule3(TYPED, "eat the pier on thursday").as_deref(),
            Some(FIXED)
        );
        // Already so: the first step that finds a place decides, no later one.
        assert_eq!(rule3(TYPED, "at the peer on"), None);
        assert_eq!(rule3(TYPED, "red the pier in"), None);
        // The second study's collateral change, which rule 3 refuses.
        let rows =
            "sixteenth row seamed make one at the beginning seventeenth how make one knit three";
        assert_eq!(rule3(rows, "nineteenth row make one"), None);
    }

    /// Every decision the research's Python rule 3, with the post hoc bound,
    /// makes on the checked study's fresh items (far, near, same and
    /// elsewhere trials, the corrections as leaned recognition heard them),
    /// made by `scripts/generate-correction-cases.py`.
    #[test]
    fn decides_as_the_research_rule_on_its_trials() {
        #[derive(serde::Deserialize)]
        struct Case {
            window: Vec<String>,
            heard: Vec<String>,
            decision: Option<[usize; 4]>,
            result: Option<Vec<String>>,
        }
        let cases: Vec<Case> = serde_json::from_str(include_str!(
            "../../../../tests/fixtures/correction/rule-cases.json"
        ))
        .unwrap();
        assert!(cases.len() > 1000);
        for case in &cases {
            let decision = checked(&case.window, &case.heard);
            assert_eq!(
                decision.map(|d| [d.p, d.q, d.i, d.j]),
                case.decision,
                "{:?} {:?}",
                case.window,
                case.heard
            );
            assert_eq!(
                decision.map(|d| apply(&case.window, &case.heard, d)),
                case.result
            );
        }
        assert!(cases.iter().filter(|case| case.decision.is_some()).count() > 500);
    }

    #[test]
    fn the_change_keeps_the_texts_form() {
        let pasted = "Let's meet at the peer on Thursday afternoon. ";
        let edit = fix(pasted, "At the pier on").unwrap();
        assert_eq!(
            edit.applied(pasted),
            "Let's meet at the pier on Thursday afternoon. "
        );
        // A replaced word keeps its punctuation.
        let pasted = "We sailed to the peer, then home.";
        let edit = fix(pasted, "to the pier then").unwrap();
        assert_eq!(edit.applied(pasted), "We sailed to the pier, then home.");
        // An accent written as a character of its own goes with its word.
        let pasted = "at the cafe\u{301}, on Friday";
        let edit = fix(pasted, "the pier on").unwrap();
        assert_eq!(edit.applied(pasted), "at the pier, on Friday");
        // A sentence's first word keeps its capital.
        let pasted = "It rained. Peer pressure won. We left.";
        let edit = fix(pasted, "rained. Pure pressure won").unwrap();
        assert_eq!(
            edit.applied(pasted),
            "It rained. Pure pressure won. We left."
        );
    }

    fn fixed(pasted: &str, heard: &str) -> Result<String, NoChange> {
        fix(pasted, heard).map(|edit| edit.applied(pasted))
    }

    /// People open a fix with words that are none of the text's.
    #[test]
    fn what_opens_a_fix_is_never_typed() {
        let pasted = "Meet me at the beach on Friday evening.";
        let pier = Ok("Meet me at the pier on Friday evening.".to_string());
        for heard in [
            "No, at the pier on Friday.",
            "I meant at the pier on Friday.",
            "No, I said at the pier on Friday.",
            "It should be at the pier on Friday.",
            "Sorry, change it to at the pier on Friday.",
            "Um, at the uh pier on Friday.",
            "At the, at the pier on Friday.",
            "At the pee. At the pier on Friday.",
            "At the pier on Friday, not beach.",
            "I meant me at the pier. Two",
        ] {
            match heard {
                // Nothing typed ends it, so nothing says how far it goes.
                "I meant me at the pier. Two" => {
                    assert_eq!(fixed(pasted, heard), Err(NoChange::NoPlace))
                }
                _ => assert_eq!(fixed(pasted, heard), pier, "{heard}"),
            }
        }
        // The research rule alone typed the opening over other words.
        let pasted = "I am as anxious as I am. They call me both suddenly.";
        assert_eq!(
            fixed(pasted, "I meant they call me Beth suddenly").as_deref(),
            Ok("I am as anxious as I am. They call me Beth suddenly.")
        );
        assert_eq!(
            fixed(pasted, "I meant they call me both suddenly"),
            Err(NoChange::AlreadySo)
        );
        assert_eq!(
            fixed(
                "It is as it was. I am sure of it.",
                "it should be I am sure of it"
            ),
            Err(NoChange::AlreadySo)
        );
        // Where such words are typed, they can be the ones to fix.
        assert_eq!(
            fixed("Then I send at the pier.", "then I said at the").as_deref(),
            Ok("Then I said at the pier.")
        );
        assert_eq!(
            fixed("I sad at the pier.", "I said at the").as_deref(),
            Ok("I said at the pier.")
        );
        assert_eq!(
            fixed("There is no fact way out.", "is no easy way out").as_deref(),
            Ok("There is no easy way out.")
        );
    }

    #[test]
    fn an_opening_that_is_typed_too_leaves_two_places() {
        let pasted = "And no is not from fear. It is from love.";
        assert!(fixed(pasted, "no it is not from").is_err());
        assert_eq!(
            fixed("It is from love, not fear.", "no it is not from").as_deref(),
            Ok("It is not from love, not fear.")
        );
    }

    #[test]
    fn a_hesitation_in_the_place_of_a_word_takes_none_away() {
        let pasted = "Meet me at the beach on Friday evening.";
        for heard in ["at the, um, on Friday", "at the er on Friday"] {
            assert_eq!(fixed(pasted, heard), Err(NoChange::NoPlace), "{heard}");
        }
        assert_eq!(
            fixed("Put her in the car now.", "put er in the car"),
            Err(NoChange::NoPlace)
        );
        // Said without a hesitation, a word that isn't there still goes.
        assert_eq!(
            fixed("Meet me at the the pier on Friday.", "um me at the pier").as_deref(),
            Ok("Meet me at the pier on Friday.")
        );
    }

    #[test]
    fn a_word_said_to_be_wrong_only_points_at_itself() {
        let pasted = "Meet me at the beach on the morning of Friday.";
        // "Friday" is typed, but it isn't what the fix would take out.
        assert_eq!(
            fixed(pasted, "at the beach on, not Friday"),
            Err(NoChange::NoPlace)
        );
        // A "not" the person wants is a word like another.
        assert_eq!(
            fixed("But I do think it is open.", "but I do not think it").as_deref(),
            Ok("But I do not think it is open.")
        );
        assert_eq!(
            fixed("Well it is now a good day.", "well it is not a good").as_deref(),
            Ok("Well it is not a good day.")
        );
    }

    #[test]
    fn the_texts_ends_end_a_change() {
        let pasted = "Mark is bringing the drinks. We meet on the beach.";
        for (heard, wanted) in [
            (
                "Meet on the pier.",
                Ok("Mark is bringing the drinks. We meet on the pier."),
            ),
            ("No, we meet on the old pier.", Err(NoChange::NoPlace)),
            (
                "Matt is bringing the",
                Ok("Matt is bringing the drinks. We meet on the beach."),
            ),
            (
                "It should be Matt is bringing",
                Ok("Matt is bringing the drinks. We meet on the beach."),
            ),
            // One word leads up to it, or one isn't heard as typed.
            ("Um, the pier now.", Err(NoChange::NoPlace)),
            ("We met on a pier.", Err(NoChange::NoPlace)),
            ("Meet on the beach.", Err(NoChange::AlreadySo)),
        ] {
            assert_eq!(fixed(pasted, heard), wanted.map(String::from), "{heard}");
        }
        // A clipped word heard as one letter is no word to write.
        assert_eq!(
            fixed("So he cares, huh?", "So he cares. H."),
            Err(NoChange::NoPlace)
        );
        // The two words that lead up to it are typed twice.
        assert_eq!(
            fixed("Go to the shop, then to the bank.", "to the bench"),
            Err(NoChange::NoPlace)
        );
        // The text goes further back than the rule reads.
        let long = format!("Mark is bringing the drinks{}", " so we walk".repeat(12));
        assert_eq!(fixed(&long, "Matt is bringing the"), Err(NoChange::NoPlace));
        // A capital only where the text had one, and every mark stays.
        assert_eq!(
            fixed("(plain to see) or not!", "Plane to see").as_deref(),
            Ok("(plane to see) or not!")
        );
    }

    #[test]
    fn a_change_that_ends_the_words_waits_for_more() {
        let pasted = "Mark is bringing the drinks. We meet on the beach.";
        for (heard, ends) in [
            ("meet on the old", false),
            ("Matt is bringing the", true),
            ("is buying the drinks", true),
            ("nothing of the kind", false),
        ] {
            assert_eq!(settled(pasted, heard), ends, "{heard}");
        }
    }

    #[test]
    fn a_small_end_word_may_be_written_as_it_sounds() {
        let pasted = "Send the draft to Martin for lunch.";
        assert_eq!(
            fixed(pasted, "the graph. Two").as_deref(),
            Ok("Send the graph to Martin for lunch.")
        );
        assert_eq!(
            fixed(pasted, "to Margaret. Four").as_deref(),
            Ok("Send the draft to Margaret for lunch.")
        );
    }

    #[test]
    fn words_added_and_removed() {
        let pasted = "meet at the pier on Thursday";
        let edit = fix(pasted, "at the old pier on").unwrap();
        assert_eq!(edit.applied(pasted), "meet at the old pier on Thursday");
        let pasted = "meet me at at the pier on Thursday";
        let edit = fix(pasted, "me at the pier").unwrap();
        assert_eq!(edit.applied(pasted), "meet me at the pier on Thursday");
    }

    /// More or fewer words than before keep the text's form too: a sentence
    /// still starts with its capital and ends with its stop.
    #[test]
    fn another_number_of_words_keeps_the_texts_form() {
        for (pasted, heard, fixed) in [
            // More words in a sentence's first place.
            (
                "It rained. Peer pressure groups won it. We left.",
                "rained the pier pressure groups won",
                "It rained. The pier pressure groups won it. We left.",
            ),
            // One added before it, and the word after it starts nothing now.
            (
                "It rained. Beer won it.",
                "rained the beer won",
                "It rained. The beer won it.",
            ),
            // A sentence's last word goes, and its stop stays.
            (
                "We went home now. Then we slept.",
                "went home then we",
                "We went home. Then we slept.",
            ),
            // Its first word goes, and the next one takes the capital.
            (
                "It rained. So peers won it.",
                "rained peers won",
                "It rained. Peers won it.",
            ),
            // The stop between two sentences, with a word fewer around it.
            (
                "We met at the big peer. Sam left early.",
                "at the pier sam left",
                "We met at the pier. Sam left early.",
            ),
            // A line's end inside them.
            (
                "Buy bread, old\nwhite milk and tea today.",
                "bread cold milk and tea",
                "Buy bread, cold\nmilk and tea today.",
            ),
            // A quotation's marks stay in pairs.
            (
                "He said \u{201c}go home now\u{201d} and left.",
                "go home and left",
                "He said \u{201c}go home\u{201d} and left.",
            ),
            (
                "He said \u{201c}please go home\u{201d} and left.",
                "said go home",
                "He said \u{201c}go home\u{201d} and left.",
            ),
            // A comma belongs to the word that goes.
            (
                "A big, old pier stood there.",
                "a old pier",
                "A old pier stood there.",
            ),
        ] {
            let edit = fix(pasted, heard).expect(heard);
            assert_eq!(edit.applied(pasted), fixed, "{heard:?}");
        }
    }

    /// The recognizer starts a sentence after each pause, so a small word of
    /// the fix can come with a capital that the middle of a sentence hasn't.
    #[test]
    fn a_small_word_takes_no_capital_inside_a_sentence() {
        for (pasted, heard, fixed) in [
            (
                "She listened anxiously an reflected on it.",
                "She listened anxiously. And reflected on",
                "She listened anxiously and reflected on it.",
            ),
            (
                "We met at the peer on Thursday.",
                "at the Pierre on",
                "We met at the Pierre on Thursday.",
            ),
            (
                "It rained. An then we left.",
                "rained. And then we",
                "It rained. And then we left.",
            ),
        ] {
            let edit = fix(pasted, heard).expect(heard);
            assert_eq!(edit.applied(pasted), fixed, "{heard:?}");
        }
    }

    /// A repeated word at the end of the place: the change found from both
    /// ends then runs into the typed word that ends it.
    #[test]
    fn a_word_repeated_at_the_end_of_its_place_is_written() {
        for (pasted, heard, fixed) in [
            ("I would say no", "say no no", "I would say no no"),
            ("I would say no.", "say no no", "I would say no no."),
            (
                "It was very good, thanks",
                "was very very good",
                "It was very very good, thanks",
            ),
        ] {
            let edit = fix(pasted, heard).unwrap();
            assert_eq!(edit.applied(pasted), fixed, "{heard:?}");
        }
    }

    /// Whether the words written are those the rule decided on, but for a small
    /// word that stays as typed and a second mistake in the phrase, which is a
    /// heard word that sounds like the one it takes the place of.
    fn as_decided(
        written: &[String],
        decided: &[String],
        typed: &[String],
        heard: &[String],
    ) -> bool {
        written.len() == decided.len()
            && written.iter().zip(decided).all(|(word, wanted)| {
                word == wanted
                    || weak(wanted, word) && typed.contains(word)
                    || by_sound::another_word(wanted, word, true) && heard.contains(word)
            })
    }

    /// Every edit of short texts over few words, where words repeat most,
    /// says in the text exactly what the rule decided, and never panics.
    #[test]
    fn every_edit_writes_what_the_rule_decided() {
        let vocabulary = ["no", "good.", "\u{201c}Very", "beach,", "beaches"];
        let mut seed = 7_u64;
        let mut next = |bound: usize| {
            seed = seed
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            (seed >> 33) as usize % bound
        };
        let (mut edits, mut exact) = (0, 0);
        for _ in 0..8_000 {
            let mut say = |most: usize| {
                let count = 3 + next(most);
                (0..count)
                    .map(|_| vocabulary[next(5)])
                    .collect::<Vec<_>>()
                    .join(" ")
            };
            let (pasted, heard) = (say(6), say(4));
            let Ok(edit) = fix(&pasted, &heard) else {
                continue;
            };
            let (window, spoken) = (words(&pasted), words(&heard));
            let Some(decision) = located(&window, &spoken) else {
                continue;
            };
            let decided = apply(&window, &spoken, decision);
            let written = words(&edit.applied(&pasted));
            assert!(
                as_decided(&written, &decided, &window, &spoken),
                "{pasted:?} {heard:?} {written:?}"
            );
            exact += usize::from(written == decided);
            let applied = edit.applied(&pasted);
            assert!(!applied.contains("  "), "{pasted:?} {heard:?} {applied:?}");
            assert_eq!(applied, applied.trim(), "{pasted:?} {heard:?}");
            edits += 1;
        }
        assert!(edits > 1_000, "{edits}");
        assert!(exact * 10 > edits * 9, "{exact} of {edits}");
    }

    #[test]
    fn the_sound_places_what_the_spelling_cannot() {
        let pasted = "Please send the draft to Martin. He is on the beach.";
        for heard in [
            "No, the graph.",
            "I meant graph.",
            "Send the graph.",
            "Change draft to graph.",
        ] {
            assert_eq!(
                fixed(pasted, heard).as_deref(),
                Ok("Please send the graph to Martin. He is on the beach."),
                "{heard}"
            );
            // The next word may still show another place.
            assert!(!settled(pasted, heard), "{heard}");
        }
        // The recognizer's capital after a pause is none of the word's.
        assert_eq!(
            fixed(pasted, "Change beach to. Pier.").as_deref(),
            Ok("Please send the draft to Martin. He is on the pier.")
        );
    }

    #[test]
    fn a_word_that_sounds_the_same_is_offered() {
        let pasted = "Sales of the ship were torn. The patients waited.";
        assert_eq!(fix(pasted, "Sales of the ship"), Err(NoChange::AlreadySo));
        let swapped = |heard| swap(pasted, heard).map(|edit| edit.applied(pasted));
        assert_eq!(
            swapped("sales of the ship").as_deref(),
            Some("Sails of the ship were torn. The patients waited.")
        );
        assert_eq!(
            swapped("No, the patients.").as_deref(),
            Some("Sales of the ship were torn. The patience waited.")
        );
        assert_eq!(swapped("were torn"), None);
        assert_eq!(swapped("the sails of"), None);
        // Nobody means "inn", and "a" is how "the" is heard until it is said twice.
        let pasted = "The cats are in the kitchen.";
        assert_eq!(swap(pasted, "cats are in the"), None);
        assert_eq!(fix(pasted, "are in a kitchen"), Err(NoChange::AlreadySo));
        assert_eq!(
            swap(pasted, "are in a kitchen")
                .map(|edit| edit.applied(pasted))
                .as_deref(),
            Some("The cats are in a kitchen.")
        );
    }

    #[test]
    fn a_fix_the_recognizer_misheard_around_its_word_still_lands() {
        for (pasted, heard, right) in [
            // The verb that names both words, its "to", and "not".
            (
                "My brother plays the base in a band.",
                "We place base with bass.",
                "My brother plays the bass in a band.",
            ),
            (
                "Please test the rest of the parts.",
                "Change rest test.",
                "Please test the test of the parts.",
            ),
            (
                "Turn left at the church.",
                "Nut church. Search.",
                "Turn left at the search.",
            ),
            (
                "My sister works in the marketing town.",
                "Market in, not marketing.",
                "My sister works in the market in town.",
            ),
            // The opening.
            (
                "I put the letter against the wall.",
                "I met ladder.",
                "I put the ladder against the wall.",
            ),
            (
                "I put the letter against the wall.",
                "A said ladder.",
                "I put the ladder against the wall.",
            ),
            // A small word, where the person says to change it.
            (
                "I can make the call at three.",
                "Change can to can't.",
                "I can't make the call at three.",
            ),
            // Letters.
            (
                "I put the letter against the wall.",
                "It's L A D D E R.",
                "I put the ladder against the wall.",
            ),
            // A hesitation run into the word, and a small word beside it.
            (
                "She bought a new coat for the trip.",
                "A new unboat for the.",
                "She bought a new boat for the trip.",
            ),
            (
                "Please send the draft to Martin.",
                "Send a graph to Martin.",
                "Please send the graph to Martin.",
            ),
        ] {
            assert_eq!(fixed(pasted, heard).as_deref(), Ok(right), "{heard}");
        }
    }

    #[test]
    fn two_mistakes_in_one_phrase_are_both_fixed() {
        for (pasted, heard, right) in [
            (
                "Fetch the bred and the male from the hall.",
                "The bread and the mail from the.",
                "Fetch the bread and the mail from the hall.",
            ),
            (
                "The bored will meat again in June.",
                "The board will meet again.",
                "The board will meet again in June.",
            ),
        ] {
            assert_eq!(fixed(pasted, heard).as_deref(), Ok(right), "{heard}");
        }
    }

    #[test]
    fn what_may_only_be_misheard_changes_nothing() {
        for (pasted, heard) in [
            // Another word fits what was heard better than the one that would go.
            (
                "Please add the serial to the list for tomorrow.",
                "Please have the cereal.",
            ),
            // Letters that are no everyday word, or the word that is typed.
            ("I put the letter against the wall.", "It's L A D E R."),
            ("The office in Boston is closed.", "It's BOSTO. N."),
            // Part of a word, written as letters.
            ("Meet me at the beach on Friday.", "No, the PR."),
            // The same said twice names no two words.
            (
                "Her sun will sale across the bay.",
                "Not sun will sail, sun will sail.",
            ),
            // Small words, which are heard as one another.
            ("He said it was late.", "He said is."),
            (
                "They pass the library on the way.",
                "At the library on the.",
            ),
        ] {
            assert!(fix(pasted, heard).is_err(), "{heard}");
        }
    }

    #[test]
    fn a_name_keeps_its_capital() {
        assert_eq!(
            fixed("They met cloudy at the door.", "I said Chloe.").as_deref(),
            Ok("They met Chloe at the door.")
        );
    }

    #[test]
    fn one_word_named_twice_is_offered_as_its_twin() {
        let pasted = "The sales on the ship were torn.";
        for heard in [
            "Change sales to sales.",
            "Replace sails with sales.",
            "Sales, not sales.",
        ] {
            assert_eq!(fix(pasted, heard), Err(NoChange::AlreadySo), "{heard}");
            assert_eq!(
                swap(pasted, heard)
                    .map(|edit| edit.applied(pasted))
                    .as_deref(),
                Some("The sails on the ship were torn."),
                "{heard}"
            );
        }
    }

    #[test]
    fn no_change_is_explained() {
        assert_eq!(fix(TYPED, "elephant"), Err(NoChange::TooShort));
        assert_eq!(
            fix(TYPED, "nothing here matches anything"),
            Err(NoChange::NoPlace)
        );
        // Said as it stands: that is the reason, not a place VOCO can't find.
        assert_eq!(fix(TYPED, "at the peer on"), Err(NoChange::AlreadySo));
    }

    #[test]
    fn only_the_last_window_of_words_is_searched() {
        let early = "the peer was old ";
        let filler = "and then we walked a long way ".repeat(5);
        let pasted = format!("{early}{filler}");
        assert_eq!(fix(&pasted, "the pier was old"), Err(NoChange::NoPlace));
    }

    #[test]
    fn non_ascii_text_keeps_its_offsets() {
        let pasted = "Notes café: we meet at the peer on Thursday.";
        let edit = fix(pasted, "at the pier on").unwrap();
        assert_eq!(
            edit.applied(pasted),
            "Notes café: we meet at the pier on Thursday."
        );
    }

    #[test]
    fn the_lean_list_is_the_window_once_each() {
        assert_eq!(
            lean_list("The cat, the dog. The cat!"),
            vec!["The".to_string(), "cat".into(), "dog".into()]
        );
    }

    /// Random texts, with punctuation, marks and other scripts in them, and
    /// words said again with slips: the words that come out are the ones the
    /// rule decided on, and everything outside the change is as it was.
    #[test]
    fn the_written_change_is_the_decided_one() {
        let mut seed = 0x2545_f491_4f6c_dd1du64;
        let mut next = |below: usize| {
            seed ^= seed << 13;
            seed ^= seed >> 7;
            seed ^= seed << 17;
            (seed % below as u64) as usize
        };
        const WORDS: [&str; 24] = [
            "at",
            "the",
            "pier",
            "peer",
            "on",
            "Friday,",
            "\u{201c}Then",
            "we",
            "went.",
            "It's",
            "caf\u{e9}",
            "cafe\u{301}!",
            "well-known",
            "(see",
            "3.5",
            "don't",
            "\u{2014}",
            "I\u{307}stanbul",
            "\u{130}zmir",
            "\u{1f642}",
            "na\u{ef}ve;",
            "\u{4f60}\u{597d}",
            "...",
            "beach",
        ];
        const GAPS: [&str; 6] = [" ", " ", " ", "  ", "\u{a0}", "\n"];
        let (mut fixed, mut exact) = (0, 0);
        for _ in 0..8_000 {
            let count = 3 + next(40);
            let mut said = Vec::new();
            let mut pasted = String::new();
            for _ in 0..count {
                let word = WORDS[next(WORDS.len())];
                said.push(word);
                pasted.push_str(word);
                pasted.push_str(GAPS[next(GAPS.len())]);
            }
            let from = next(count - 2);
            let mut heard = said[from..(from + 3 + next(6)).min(count)].to_vec();
            for _ in 0..1 + next(2) {
                let at = next(heard.len());
                match next(3) {
                    0 => heard[at] = WORDS[next(WORDS.len())],
                    1 => heard.insert(at, WORDS[next(WORDS.len())]),
                    _ if heard.len() > 3 => {
                        heard.remove(at);
                    }
                    _ => {}
                }
            }
            let heard = heard.join(" ");
            let Ok(edit) = fix(&pasted, &heard) else {
                continue;
            };
            fixed += 1;
            let (typed, heard_words) = (words(&pasted), words(&heard));
            let offset = typed.len().saturating_sub(WINDOW);
            let Some(decision) = located(&typed[offset..], &heard_words) else {
                continue;
            };
            let mut wanted = typed[..offset].to_vec();
            wanted.extend(apply(&typed[offset..], &heard_words, decision));
            let written = words(&edit.applied(&pasted));
            assert!(
                as_decided(&written, &wanted, &typed, &heard_words),
                "{pasted:?} {heard:?} {written:?}"
            );
            exact += usize::from(written == wanted);
        }
        assert!(fixed > 200, "{fixed}");
        assert!(exact * 10 > fixed * 9, "{exact} of {fixed}");
    }
}
