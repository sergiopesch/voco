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
//! The rule only ever refuses when unsure: no change is a normal answer.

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
#[cfg(test)]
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

fn uncapitalized(word: &str) -> String {
    with_first(word, |first| first.to_lowercase().collect())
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

/// The change that fixes `pasted` with what was `heard`, or why there is none.
pub fn fix(pasted: &str, heard: &str) -> Result<Edit, NoChange> {
    let typed = words(pasted);
    let heard_words = words(heard);
    let heard_shown = surface(heard);
    // Every heard token holds exactly one normalized word.
    if heard_words.len() < 3 || heard_shown.len() != heard_words.len() {
        return Err(NoChange::TooShort);
    }
    let offset = typed.len().saturating_sub(WINDOW);
    let window = &typed[offset..];
    let Some(decision) = checked(window, &heard_words) else {
        let said = window
            .windows(heard_words.len())
            .any(|run| run == heard_words);
        return Err(if said {
            NoChange::AlreadySo
        } else {
            NoChange::NoPlace
        });
    };
    // Compared inside the place only: a word repeated at its end would
    // otherwise carry the change past the typed word that ends it.
    let ends = decision.i + 1..heard_words.len() - decision.j - 1;
    let (a, (b, c)) = change(
        &window[decision.p + 1..decision.q],
        &heard_words[ends.clone()],
    );
    let next = heard_shown.get(ends.start + c).copied();
    let new_shown = &heard_shown[ends][a..c];
    let (a, b) = (decision.p + 1 + a, decision.p + 1 + b);
    form(pasted, offset + a, offset + b, new_shown, next).ok_or(NoChange::NoPlace)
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
        let mut edits = 0;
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
            let decided = apply(&window, &spoken, checked(&window, &spoken).unwrap());
            assert_eq!(
                words(&edit.applied(&pasted)),
                decided,
                "{pasted:?} {heard:?}"
            );
            let applied = edit.applied(&pasted);
            assert!(!applied.contains("  "), "{pasted:?} {heard:?} {applied:?}");
            assert_eq!(applied, applied.trim(), "{pasted:?} {heard:?}");
            edits += 1;
        }
        assert!(edits > 1_000, "{edits}");
    }

    #[test]
    fn no_change_is_explained() {
        assert_eq!(fix(TYPED, "the pier"), Err(NoChange::TooShort));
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
        let mut fixed = 0;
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
            let decision = checked(&typed[offset..], &heard_words).unwrap();
            let mut wanted = typed[..offset].to_vec();
            wanted.extend(apply(&typed[offset..], &heard_words, decision));
            assert_eq!(
                words(&edit.applied(&pasted)),
                wanted,
                "{pasted:?} {heard:?}"
            );
        }
        assert!(fixed > 200, "{fixed}");
    }
}
