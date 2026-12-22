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
use crate::fix_field::{FieldOutcome, Method, PasteFailure};
use crate::insertion::DeliveryOutcome;

/// The most pasted text kept. The rule reads the last 30 words, and the field
/// check needs only the end of what was pasted.
const KEEP_CHARS: usize = 4000;

/// Where a dictation went, and whether VOCO knows what it typed.
#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
enum Standing {
    #[default]
    Known,
    /// A paste whose outcome is unknown: what the field holds can't be known.
    PasteUnknown,
    /// Nor after a fix that didn't read back as asked.
    FixUnknown,
    /// The browser extension wrote it, never the desktop paste.
    Browser,
}

#[derive(Default)]
struct Pasted {
    /// The recognition session that typed it, which no other dictation has,
    /// not even one after the window's page reloads and counts from 1 again.
    dictation: String,
    text: String,
    standing: Standing,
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

/// The record of `dictation`, a new one where another dictation's stood.
fn record_of<'a>(last: &'a mut Option<Pasted>, dictation: &str) -> &'a mut Pasted {
    if last
        .as_ref()
        .is_some_and(|record| record.dictation != dictation)
    {
        *last = None;
    }
    last.get_or_insert_with(|| Pasted {
        dictation: dictation.to_string(),
        ..Pasted::default()
    })
}

/// Every desktop paste reports here. A paste of another dictation starts a
/// new record; one without a dictation, Stop's space after a sentence, joins
/// the current one. A paste that typed nothing adds nothing.
pub fn note_paste(dictation: Option<&str>, routed: &str, outcome: Result<(), DeliveryOutcome>) {
    let mut last = last();
    let record = match dictation {
        Some(dictation) => record_of(&mut last, dictation),
        None => match last.as_mut() {
            Some(record) => record,
            None => return,
        },
    };
    match outcome {
        Ok(()) => {
            record.text.push_str(routed);
            record.text = kept(&record.text).to_string();
        }
        // Rejected before the clipboard was touched, or held back before any key.
        Err(DeliveryOutcome::NoMutation | DeliveryOutcome::Rejected) => {}
        Err(DeliveryOutcome::Uncertain) => record.standing = Standing::PasteUnknown,
    }
}

/// The browser extension is writing a dictation: it is the last one now, and
/// the one before it, wherever it went, is no longer VOCO's to fix.
pub fn note_browser() {
    *last() = Some(Pasted {
        standing: Standing::Browser,
        ..Pasted::default()
    });
}

/// The words a fix's recognition leans toward: those typed last. Beside My
/// words and never among them: the recognizer hears them more easily, and
/// writes them no other way (worker_main.py). Empty when there is nothing to
/// fix, so the session starts as a dictation would.
pub fn lean_words() -> Vec<String> {
    let mut words = last()
        .as_ref()
        .filter(|record| record.standing == Standing::Known)
        .map(|record| correction::lean_list(&record.text))
        .unwrap_or_default();
    words.retain(|term| crate::config::validate_my_words(std::slice::from_ref(term)).is_ok());
    words
}

#[cfg(test)]
fn forget() {
    *last() = None;
}

/// Why a fix has nothing to work on, asked before listening: nobody should
/// say a correction that VOCO already knows it can't make.
pub fn problem() -> Option<&'static str> {
    // snapd lets the snap find other apps on the accessibility bus, not read
    // or change their text.
    if crate::confinement::is_snap() {
        return Some("The VOCO snap isn't allowed to read text in other apps, so it can't fix it. VOCO's .deb and RPM can.");
    }
    pasted().err()
}

/// Whether the words heard so far change something already.
pub fn ready(heard: &str) -> bool {
    pasted().is_ok_and(|(_, pasted)| correction::fix(&pasted, heard).is_ok())
}

/// The last dictation and what it pasted, or why it can't be fixed.
fn pasted() -> Result<(String, String), &'static str> {
    let last = last();
    let record = last
        .as_ref()
        .ok_or("There's nothing to fix yet. Dictate first, then fix.")?;
    match record.standing {
        Standing::PasteUnknown => {
            Err("VOCO can't tell what your last dictation typed, so it won't change it.")
        }
        Standing::FixUnknown => {
            Err("VOCO couldn't confirm its last fix, so it won't change that text again.")
        }
        Standing::Browser => Err(
            "VOCO's browser extension typed your last dictation, and VOCO can't fix text there yet.",
        ),
        Standing::Known if record.text.trim().is_empty() => {
            Err("Your last dictation typed nothing, so there's nothing to fix.")
        }
        Standing::Known => Ok((record.dictation.clone(), record.text.clone())),
    }
}

/// Gets the field ready while the person speaks: a browser's page takes a
/// moment to show its text, a long one seconds. Returns at once, and does
/// nothing when there is nothing to fix.
pub fn prepare() {
    #[cfg(target_os = "linux")]
    if pasted().is_ok() {
        std::thread::spawn(|| {
            if crate::insertion::session_allows_input().is_ok() {
                crate::fix_field::prepare();
            }
        });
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
    let (dictation, pasted) = match pasted() {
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
    let _ = dictation;
    #[cfg(not(target_os = "linux"))]
    return unchanged("Fixing text needs Linux's accessibility interface.");
    #[cfg(target_os = "linux")]
    change_field(&dictation, &pasted, &edit)
}

#[cfg(target_os = "linux")]
fn change_field(dictation: &str, pasted: &str, edit: &correction::Edit) -> FixReport {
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
        .map_err(|error| match error.outcome {
            DeliveryOutcome::Uncertain => PasteFailure::Unknown,
            DeliveryOutcome::NoMutation | DeliveryOutcome::Rejected => PasteFailure::NotSent,
        })
    };
    report(
        dictation,
        pasted,
        edit,
        crate::fix_field::change(pasted, edit, paste),
    )
}

/// Keeps the record in step with what the field holds now, and says what
/// happened.
#[cfg(target_os = "linux")]
fn report(
    dictation: &str,
    pasted: &str,
    edit: &correction::Edit,
    outcome: FieldOutcome,
) -> FixReport {
    let mut last = last();
    // A dictation that started meanwhile owns the record now.
    let current = last
        .as_mut()
        .filter(|record| record.standing == Standing::Known && record.dictation == dictation);
    match outcome {
        FieldOutcome::Changed { method } => {
            let fixed = edit.applied(pasted);
            let count = words_changed(pasted, &fixed);
            if let Some(record) = current {
                match record.text == pasted {
                    true => record.text = kept(&fixed).to_string(),
                    // More of it was typed while the fix ran.
                    false => record.standing = Standing::FixUnknown,
                }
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
                record.standing = Standing::FixUnknown;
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
        let text = || last().as_ref().unwrap().text.clone();
        forget();
        assert_eq!(fix_text("at the pier on").outcome, "unchanged");
        note_paste(Some("one"), "Let's meet at the ", Ok(()));
        note_paste(Some("one"), "peer", Err(DeliveryOutcome::NoMutation));
        note_paste(Some("one"), "peer on Thursday.", Ok(()));
        note_paste(None, " ", Ok(()));
        assert_eq!(text(), "Let's meet at the peer on Thursday. ");
        assert_eq!(
            lean_words(),
            ["Let's", "meet", "at", "the", "peer", "on", "Thursday"].map(String::from)
        );
        assert_eq!(problem(), None);
        assert!(!ready("at the"));
        assert!(!ready("at the peer on"));
        assert!(ready("at the pier on"));

        // A paste VOCO refused to start typed nothing: the rest still stands.
        note_paste(Some("one"), "x", Err(DeliveryOutcome::Rejected));
        assert_eq!(text(), "Let's meet at the peer on Thursday. ");

        // A new dictation starts a new record, one that typed nothing too.
        note_paste(Some("two"), "Hello", Ok(()));
        assert_eq!(text(), "Hello");
        note_paste(Some("three"), "Hi", Err(DeliveryOutcome::NoMutation));
        assert!(fix_text("hello there you")
            .message
            .contains("typed nothing"));

        // An uncertain paste leaves nothing to fix.
        note_paste(Some("two"), " there", Err(DeliveryOutcome::Uncertain));
        assert!(fix_text("hello there you").message.contains("can't tell"));
        assert!(problem().unwrap().contains("can't tell"));
        assert!(lean_words().is_empty());

        // The browser extension's dictation is the last one, not the desktop
        // one before it, which may stand in the field the person is in.
        note_paste(Some("four"), "meet at the peer on Friday", Ok(()));
        note_browser();
        assert!(fix_text("at the pier on").message.contains("browser"));
        assert!(lean_words().is_empty());
        note_paste(None, " ", Ok(()));
        assert!(fix_text("at the pier on").message.contains("browser"));

        // What the field's outcome does to the record.
        #[cfg(target_os = "linux")]
        {
            let pasted = "meet at the peer on Friday";
            let edit = correction::fix(pasted, "at the pier on").unwrap();
            let changed = || FieldOutcome::Changed {
                method: Method::EditableText,
            };
            let unsure = || FieldOutcome::Uncertain { detail: "".into() };
            note_paste(Some("five"), pasted, Ok(()));
            assert_eq!(
                report("five", pasted, &edit, changed()).message,
                "Fixed 1 word."
            );
            assert_eq!(text(), "meet at the pier on Friday");
            // Typed further meanwhile: the record can't say what is there.
            note_paste(Some("six"), pasted, Ok(()));
            note_paste(None, " ", Ok(()));
            report("six", pasted, &edit, changed());
            assert!(fix_text("at the pier on").message.contains("last fix"));
            note_paste(Some("seven"), pasted, Ok(()));
            assert_eq!(
                report("seven", pasted, &edit, unsure()).outcome,
                "uncertain"
            );
            assert!(fix_text("at the pier on").message.contains("last fix"));
            // Another dictation owns the record by then.
            note_paste(Some("eight"), pasted, Ok(()));
            report("seven", pasted, &edit, unsure());
            assert_eq!(last().as_ref().unwrap().standing, Standing::Known);
        }
        forget();
        assert!(problem().unwrap().contains("nothing to fix"));
    }

    /// The snap is told by its environment, so it gets a process of its own.
    #[test]
    fn the_snap_takes_no_fix_and_no_keys_for_one() {
        let output = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--ignored", "--exact", "fix::tests::in_the_snap"])
            .env("SNAP_NAME", "voco")
            .output()
            .unwrap();
        let said = String::from_utf8_lossy(&output.stdout);
        assert!(
            output.status.success() && said.contains("1 passed"),
            "{said}"
        );
    }

    #[test]
    #[ignore = "the_snap_takes_no_fix_and_no_keys_for_one runs it"]
    fn in_the_snap() {
        note_paste(Some("one"), "meet at the peer on Friday", Ok(()));
        assert!(problem().unwrap().contains("snap"));
        assert!(!crate::fix_has_its_keys("Super+X"));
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
            note_paste(Some("one"), pasted, Ok(()));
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
