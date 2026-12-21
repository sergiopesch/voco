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

/// The words a fix's recognition leans toward: those typed last, then the
/// person's own list, at most My words' limit. None when there is nothing to
/// fix, so the session starts as a dictation would.
pub fn lean_words(own: Vec<String>) -> Vec<String> {
    let typed = last()
        .as_ref()
        .filter(|record| !record.broken)
        .map(|record| correction::lean_list(&record.text))
        .unwrap_or_default();
    let mut seen = std::collections::HashSet::new();
    typed
        .into_iter()
        .filter(|term| crate::config::validate_my_words(std::slice::from_ref(term)).is_ok())
        .chain(own)
        .filter(|term| seen.insert(term.to_lowercase()))
        .take(crate::config::MY_WORDS_MAX_TERMS)
        .collect()
}

/// Gets the field ready while the person speaks: a browser's page takes a
/// moment to show its text, a long one seconds. Returns at once, and does
/// nothing when there is nothing to fix.
pub fn prepare() {
    let something = last()
        .as_ref()
        .is_some_and(|record| !record.broken && !record.text.trim().is_empty());
    #[cfg(target_os = "linux")]
    if something {
        std::thread::spawn(|| {
            if crate::insertion::session_allows_input().is_ok() {
                crate::fix_field::prepare();
            }
        });
    }
    #[cfg(not(target_os = "linux"))]
    let _ = something;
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
    let pasted = match last().as_ref() {
        None => return unchanged("There's nothing to fix yet. Dictate first, then fix."),
        Some(record) if record.broken => {
            return unchanged(
                "VOCO can't tell what your last dictation typed, so it won't change it.",
            )
        }
        Some(record) if record.text.trim().is_empty() => {
            return unchanged("There's nothing to fix yet. Dictate first, then fix.")
        }
        Some(record) => record.text.clone(),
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
pub(crate) fn forget() {
    *last() = None;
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
        let lean = lean_words(vec!["Pier".into(), "VOCO".into()]);
        assert_eq!(
            lean,
            ["Let's", "meet", "at", "the", "peer", "on", "Thursday", "Pier", "VOCO"]
                .map(String::from)
        );

        // A new dictation starts a new record.
        note_paste(Some(2), "Hello", Ok(()));
        assert_eq!(last().as_ref().unwrap().text, "Hello");

        // An uncertain paste leaves nothing to fix.
        note_paste(Some(2), " there", Err(DeliveryOutcome::Uncertain));
        assert!(fix_text("hello there you").message.contains("can't tell"));
        assert!(lean_words(vec!["VOCO".into()]) == ["VOCO"]);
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
