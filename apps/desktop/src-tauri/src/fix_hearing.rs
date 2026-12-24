//! Hearing a fix as what its text makes likely.
//!
//! A fix is a few words without context, and the recognizer alone mishears
//! many. Its worker therefore also searches the sound of a fix for phrases
//! such as people say to fix this very text (runtime/speech/fix_graph.py).
//! `listened_for` gives it the text's words, each with the everyday words that
//! sound like it, and `choose` picks among what it then says may have been
//! said. The choice only replaces the words heard: where they belong, and
//! whether they change anything, is still `correction.rs`'s to say.

use std::collections::HashMap;

use crate::correction::{self, NoChange};

/// One hearing: the words, how likely as a natural log, and whether they are
/// beside what the text makes likely.
pub type Hearing = (String, f32, bool);

/// The most different two words may sound for one to be listened for in the
/// other's place, on `by_sound::unalike`'s scale.
const NEAR: f32 = 0.45;
/// A hearing this much less likely than the best, as a natural log, or any
/// after the first MOST, has no say.
const FAR_BEHIND: f32 = 8.0;
const MOST: usize = 16;
/// The longest word sent: longer ones are web addresses and the like.
const LONGEST: usize = 40;

/// The last words of `pasted` with their near-sounding words, as the worker's
/// `start` reads them.
pub fn listened_for(pasted: &str) -> serde_json::Value {
    let mut words: Vec<&str> = pasted
        .split_whitespace()
        .map(|word| word.trim_matches(|c: char| !(c.is_alphanumeric() || c == '_')))
        .filter(|word| !correction::norm(word).is_empty() && word.chars().count() <= LONGEST)
        .filter(|word| !word.contains(char::is_control))
        .collect();
    words.drain(..words.len().saturating_sub(correction::WINDOW));
    // A few threads: 30 words with every everyday one take a while.
    let near: Vec<_> = std::thread::scope(|scope| {
        let work: Vec<_> = words
            .chunks(words.len().div_ceil(4).max(1))
            .map(|words| {
                scope.spawn(move || {
                    let near = |word: &&str| crate::by_sound::near(&correction::norm(word), NEAR);
                    words.iter().map(near).collect::<Vec<_>>()
                })
            })
            .collect();
        work.into_iter()
            .flat_map(|work| work.join().unwrap_or_default())
            .collect()
    });
    if words.is_empty() || near.len() != words.len() {
        return serde_json::Value::Null;
    }
    serde_json::json!({"words": words, "near": near})
}

/// What a hearing would do to the text.
#[derive(PartialEq, Eq, Hash)]
enum Outcome {
    Changes(Vec<String>),
    AlreadySo,
    Nothing,
}

/// The words to fix `pasted` with: `text`, the recognizer's own, or a hearing
/// that is likelier given the text. Hearings that would do the same to the text
/// count together, so the likeliest outcome wins rather than the likeliest
/// wording.
pub fn choose<'a>(
    pasted: &str,
    text: &'a str,
    hearings: &'a [Hearing],
    listed: &[String],
) -> &'a str {
    let best = |beside: bool| hearings.iter().find(|hearing| hearing.2 == beside);
    let Some((_, likeliest, _)) = best(false) else {
        return text;
    };
    // The person says something else than a fix of this text.
    if best(true).is_some_and(|(_, score, _)| score > likeliest) {
        return text;
    }
    // My words are the recognizer's to hear: the search knows none of them.
    if names_listed(pasted, text, listed) {
        return text;
    }
    let mut outcomes: HashMap<Outcome, (f32, &str)> = HashMap::new();
    let plausible = hearings
        .iter()
        .filter(|(_, score, beside)| !beside && *score >= likeliest - FAR_BEHIND)
        .take(MOST);
    for (heard, score, _) in plausible {
        let outcome = match correction::fix(pasted, heard) {
            Ok(edit) => Outcome::Changes(correction::words(&edit.applied(pasted))),
            Err(NoChange::AlreadySo) => Outcome::AlreadySo,
            Err(_) => Outcome::Nothing,
        };
        // The first of an outcome is its likeliest wording.
        outcomes
            .entry(outcome)
            .and_modify(|(sum, _)| *sum = add_logs(*sum, *score))
            .or_insert((*score, heard));
    }
    outcomes
        .into_values()
        .max_by(|a, b| a.0.total_cmp(&b.0))
        .map_or(text, |(_, heard)| heard)
}

/// Whether `text` has a word of My words that the text to fix has not.
fn names_listed(pasted: &str, text: &str, listed: &[String]) -> bool {
    let typed = correction::words(pasted);
    let said = correction::words(text);
    listed
        .iter()
        .flat_map(|term| correction::words(term))
        .any(|word| said.contains(&word) && !typed.contains(&word))
}

fn add_logs(a: f32, b: f32) -> f32 {
    let most = a.max(b);
    most + ((a - most).exp() + (b - most).exp()).ln()
}

#[cfg(test)]
mod tests {
    use super::*;

    const TYPED: &str = "We will meet at the beach on Sunday.";

    fn hearing(text: &str, score: f32) -> Hearing {
        (text.into(), score, false)
    }

    fn chosen(text: &str, hearings: &[Hearing]) -> String {
        choose(TYPED, text, hearings, &[]).to_string()
    }

    #[test]
    fn the_worker_listens_for_the_last_words_and_those_that_sound_like_them() {
        let asked = listened_for(&format!("{} {TYPED} — ok", "word ".repeat(40)));
        let words: Vec<_> = asked["words"].as_array().unwrap().iter().collect();
        assert_eq!(words.len(), correction::WINDOW);
        assert_eq!(words[words.len() - 2], "Sunday");
        assert_eq!(words[words.len() - 1], "ok");
        let at = words.iter().position(|word| *word == "beach").unwrap();
        let near = asked["near"][at].as_array().unwrap();
        let apart = |word: &str| {
            let pair = near.iter().find(|pair| pair[0] == word)?;
            pair[1].as_f64()
        };
        assert!(apart("peach").unwrap() < apart("bench").unwrap());
        assert_eq!(apart("beach"), None);
        assert_eq!(apart("kitchen"), None);
        // What the rule calls equally alike is.
        let rule = crate::by_sound::unalike(&["beach".into()], &["peach".into()]);
        assert!((apart("peach").unwrap() as f32 - rule).abs() < 1e-6);
    }

    #[test]
    fn nothing_is_listened_for_without_words() {
        assert!(listened_for("").is_null());
        assert!(listened_for(" — … ").is_null());
        assert_eq!(
            listened_for("a\u{7}b fine")["words"],
            serde_json::json!(["fine"])
        );
        let address = format!("see {}", "x".repeat(200));
        assert_eq!(listened_for(&address)["words"], serde_json::json!(["see"]));
    }

    #[test]
    fn the_likeliest_outcome_wins_over_the_likeliest_wording() {
        // Two wordings of one change together outweigh another change.
        let hearings = [
            hearing("at the bench on", -1.0),
            hearing("at the pier on", -1.3),
            hearing("the pier on", -1.4),
        ];
        assert_eq!(chosen("at the beer on", &hearings), "at the pier on");
        // Words the text has already are an outcome too.
        let hearings = [
            hearing("at the beach on", -1.0),
            hearing("at the pier on", -2.0),
        ];
        assert_eq!(chosen("at the beer on", &hearings), "at the beach on");
    }

    #[test]
    fn what_is_likelier_beside_the_text_leaves_the_recognizers_words() {
        let hearings = [
            ("what time is it".into(), -2.0, true),
            hearing("at the pier on", -2.5),
        ];
        assert_eq!(chosen("what time is it", &hearings), "what time is it");
        assert_eq!(chosen("at the beer on", &[]), "at the beer on");
        assert_eq!(chosen("so", &[("no".into(), -1.0, true)]), "so");
    }

    #[test]
    fn a_hearing_far_behind_has_no_say() {
        // Fifteen poor wordings of one change never add up to the best one.
        let mut hearings = vec![hearing("at the pier on", -1.0)];
        hearings.extend((0..15).map(|_| hearing("at the bench on", -9.5)));
        assert_eq!(chosen("at the beer on", &hearings), "at the pier on");
    }

    #[test]
    fn one_of_my_words_stays_as_the_recognizer_heard_it() {
        let hearings = [hearing("at the pier on", -1.0)];
        let listed = ["Piera".to_string()];
        assert_eq!(
            choose(TYPED, "at the Piera on", &hearings, &listed),
            "at the Piera on"
        );
        // One the text has already says nothing about the new word.
        let listed = ["Sunday".to_string()];
        assert_eq!(
            choose(TYPED, "at the beer on Sunday", &hearings, &listed),
            "at the pier on"
        );
    }
}
