//! Fixing text by voice: what VOCO pasted, and the fix the person asks for.
//!
//! VOCO keeps, in memory only, the text the current or last desktop
//! dictation pasted, exactly as it went out. Pressing the fix shortcut records
//! a few words said again; the worker hears them leaned toward the words
//! typed (`lean_words`), the rule decides where they belong
//! (`correction.rs`), and the field ladder makes the change and reads it
//! back (`fix_field.rs`). A fixed text replaces the record, so a second fix
//! sees the first. Nothing here reaches logs, metrics, the crash journal or
//! Review, and the record goes when VOCO quits.

use std::sync::{LazyLock, Mutex};

use crate::correction::{self, NoChange};
#[cfg(target_os = "linux")]
use crate::fix_field::{FieldOutcome, Method};
use crate::insertion::DeliveryOutcome;

/// The most pasted text kept. The rule reads the last 30 words, and the field
/// check needs only the end of what was pasted.
const KEEP_CHARS: usize = 4000;

#[derive(Debug, Default)]
struct Pasted {
    dictation: Option<u64>,
    text: String,
    /// A paste whose outcome is unknown: what the field holds can't be known.
    broken: bool,
}

static LAST: LazyLock<Mutex<Option<Pasted>>> = LazyLock::new(|| Mutex::new(None));

fn last() -> std::sync::MutexGuard<'static, Option<Pasted>> {
    LAST.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// The end of `text`, at most KEEP_CHARS characters.
fn kept(text: &str) -> &str {
    let count = text.chars().count();
    match text.char_indices().nth(count.saturating_sub(KEEP_CHARS)) {
        Some((at, _)) if count > KEEP_CHARS => &text[at..],
        _ => text,
    }
}

/// Every desktop paste reports here. A paste of another dictation starts a
/// new record; one without a dictation, Stop's space after a sentence, joins
/// the current one. A paste that typed nothing changes nothing.
pub fn note_paste(dictation: Option<u64>, routed: &str, outcome: Result<(), DeliveryOutcome>) {
    let mut last = last();
    if dictation.is_some()
        && last
            .as_ref()
            .is_none_or(|record| record.dictation != dictation)
    {
        *last = Some(Pasted {
            dictation,
            ..Pasted::default()
        });
    }
    let Some(record) = last.as_mut() else {
        return;
    };
    match outcome {
        Ok(()) => {
            record.text.push_str(routed);
            record.text = kept(&record.text).to_string();
        }
        Err(DeliveryOutcome::NoMutation) => {}
        Err(_) => record.broken = true,
    }
}

/// The words a fix's recognition leans toward: those typed last. Beside My
/// words and never among them: the recognizer hears them more easily, and
/// writes them no other way (worker_main.py). Empty when there is nothing to
/// fix, so the session starts as a dictation would.
pub fn lean_words() -> Vec<String> {
    let mut words = last()
        .as_ref()
        .filter(|record| !record.broken)
        .map(|record| correction::lean_list(&record.text))
        .unwrap_or_default();
    words.retain(|term| crate::config::validate_my_words(std::slice::from_ref(term)).is_ok());
    words
}

/// Forgets the last dictation: one that VOCO writes into a page's field itself
/// replaces it, and a fix must never reach back past it.
pub fn forget() {
    *last() = None;
}

/// Why a fix has nothing to work on, asked before listening: nobody should
/// say a correction that VOCO already knows it can't make.
pub fn problem() -> Option<&'static str> {
    pasted().err()
}

/// Whether the words heard so far change something already.
pub fn ready(heard: &str) -> bool {
    pasted().is_ok_and(|pasted| correction::fix(&pasted, heard).is_ok())
}

/// What the last dictation pasted, or why it can't be fixed.
fn pasted() -> Result<String, &'static str> {
    match last().as_ref() {
        Some(record) if record.broken => {
            Err("VOCO can't tell what your last dictation typed, so it won't change it.")
        }
        Some(record) if !record.text.trim().is_empty() => Ok(record.text.clone()),
        _ => Err("There's nothing to fix yet. Dictate first, then fix."),
    }
}

/// What a fix did, for the person.
#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FixReport {
    /// `fixed`, `unchanged` (nothing was touched) or `uncertain`.
    pub outcome: &'static str,
    pub message: String,
}

fn unchanged(message: impl Into<String>) -> FixReport {
    FixReport {
        outcome: "unchanged",
        message: message.into(),
    }
}

fn words_changed(before: &str, after: &str) -> usize {
    let (before, after) = (correction::words(before), correction::words(after));
    let common = before
        .iter()
        .zip(&after)
        .take_while(|(a, b)| a == b)
        .count();
    let tail = before[common..]
        .iter()
        .rev()
        .zip(after[common..].iter().rev())
        .take_while(|(a, b)| a == b)
        .count();
    (before.len() - common - tail).max(after.len() - common - tail)
}

/// Fixes the last dictation with the words heard. Blocks: run it off the main
/// thread.
pub fn fix_text(heard: &str) -> FixReport {
    let pasted = match pasted() {
        Ok(pasted) => pasted,
        Err(problem) => return unchanged(problem),
    };
    let edit = match correction::fix(&pasted, heard) {
        Ok(edit) => edit,
        Err(NoChange::TooShort) => {
            return unchanged(
                "Say the right words with a word or two on each side, at least three words.",
            )
        }
        Err(NoChange::NoPlace) => {
            return unchanged(
                "VOCO couldn't tell where those words go in what it typed. Nothing changed.",
            )
        }
        Err(NoChange::AlreadySo) => return unchanged("Your text already says that."),
    };
    if let Err(error) = crate::insertion::session_allows_input() {
        return unchanged(error.message);
    }
    #[cfg(not(target_os = "linux"))]
    return unchanged("Fixing text needs Linux's accessibility interface.");
    #[cfg(target_os = "linux")]
    change_field(&pasted, &edit)
}

#[cfg(target_os = "linux")]
fn change_field(pasted: &str, edit: &correction::Edit) -> FixReport {
    let pasted = pasted.to_string();
    let paste = |text: &str, place: &mut dyn FnMut() -> bool| {
        crate::insertion::desktop_paste_after(text, || {
            if place() {
                Ok(())
            } else {
                Err(crate::insertion::InsertionError::no_mutation(
                    "The field didn't select the words.",
                ))
            }
        })
        .map(|_| ())
        .map_err(|error| error.message)
    };
    let outcome = crate::fix_field::change(&pasted, edit, paste);
    let mut last = last();
    // A dictation that started meanwhile owns the record now.
    let current = last.as_mut().filter(|record| record.text == pasted);
    match outcome {
        FieldOutcome::Changed { method } => {
            let fixed = edit.applied(&pasted);
            let count = words_changed(&pasted, &fixed);
            if let Some(record) = current {
                record.text = fixed;
            }
            log::info!(
                "Fix changed the field ({})",
                match method {
                    Method::EditableText => "editable-text",
                    Method::SelectAndPaste => "select-and-paste",
                }
            );
            FixReport {
                outcome: "fixed",
                message: match count {
                    1 => "Fixed 1 word.".into(),
                    count => format!("Fixed {count} words."),
                },
            }
        }
        FieldOutcome::Refused { reason } => {
            log::info!("Fix refused: {reason:?}");
            unchanged(format!(
                "VOCO didn't change anything: {}.",
                reason.message()
            ))
        }
        FieldOutcome::Uncertain { .. } => {
            if let Some(record) = current {
                record.broken = true;
            }
            log::warn!("Fix uncertain: the field didn't read back as asked");
            FixReport {
                outcome: "uncertain",
                message:
                    "VOCO tried to fix your text but couldn't confirm the result. Check the field."
                        .into(),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // One test owns the shared record, so the steps run in order.
    #[test]
    fn the_record_follows_the_pastes_of_each_dictation() {
        forget();
        assert_eq!(fix_text("at the pier on").outcome, "unchanged");
        note_paste(Some(1), "Let's meet at the ", Ok(()));
        note_paste(Some(1), "peer", Err(DeliveryOutcome::NoMutation));
        note_paste(Some(1), "peer on Thursday.", Ok(()));
        note_paste(None, " ", Ok(()));
        assert_eq!(
            last().as_ref().unwrap().text,
            "Let's meet at the peer on Thursday. "
        );
        assert_eq!(
            lean_words(),
            ["Let's", "meet", "at", "the", "peer", "on", "Thursday"].map(String::from)
        );
        assert_eq!(problem(), None);
        assert!(!ready("at the"));
        assert!(!ready("at the peer on"));
        assert!(ready("at the pier on"));

        // A new dictation starts a new record.
        note_paste(Some(2), "Hello", Ok(()));
        assert_eq!(last().as_ref().unwrap().text, "Hello");

        // An uncertain paste leaves nothing to fix.
        note_paste(Some(2), " there", Err(DeliveryOutcome::Uncertain));
        assert!(fix_text("hello there you").message.contains("can't tell"));
        assert!(problem().unwrap().contains("can't tell"));
        assert!(lean_words().is_empty());
        forget();
        assert!(problem().unwrap().contains("nothing to fix"));
    }

    /// For scripts/evaluate-fix-speech.py: the shipped list and rule, one JSON
    /// request a line (`pasted`, and `heard` once it was recognized).
    #[test]
    #[ignore = "driven by scripts/evaluate-fix-speech.py"]
    fn answers_the_speech_evaluation() {
        for line in std::io::stdin().lines() {
            let request: serde_json::Value = serde_json::from_str(&line.unwrap()).unwrap();
            let pasted = request["pasted"].as_str().unwrap();
            forget();
            note_paste(Some(1), pasted, Ok(()));
            let decided = request["heard"].as_str().map(|heard| {
                correction::fix(pasted, heard)
                    .map(|edit| edit.applied(pasted))
                    .map_err(|why| format!("{why:?}"))
            });
            println!(
                "FIX {}",
                serde_json::json!({"lean": lean_words(), "decided": decided})
            );
        }
        forget();
    }

    #[test]
    fn only_the_end_is_kept() {
        let long = "word ".repeat(1000);
        assert_eq!(kept(&long).chars().count(), KEEP_CHARS);
        assert_eq!(kept("short"), "short");
    }

    #[test]
    fn changed_words_are_counted() {
        assert_eq!(
            words_changed("meet at the peer on", "meet at the pier on"),
            1
        );
        assert_eq!(words_changed("at the on", "at the old pier on"), 2);
    }
}
