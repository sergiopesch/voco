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

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{LazyLock, Mutex};

use crate::correction::{self, NoChange};
#[cfg(target_os = "linux")]
use crate::fix_field::{FieldOutcome, Method, PasteFailure, Refusal};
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
}

#[derive(Default)]
struct Pasted {
    /// The recognition session that typed it, which no other dictation has,
    /// not even one after the window's page reloads and counts from 1 again.
    dictation: String,
    text: String,
    standing: Standing,
    /// The change to make if the next thing said is again what the text has.
    offered: Option<correction::Edit>,
}

static LAST: LazyLock<Mutex<Option<Pasted>>> = LazyLock::new(|| Mutex::new(None));

fn last() -> std::sync::MutexGuard<'static, Option<Pasted>> {
    LAST.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Held for a whole change to a field, and for each paste of a dictation. A
/// change moves the caret to the words and back: a dictation started
/// meanwhile would type its first words there.
static TYPING: Mutex<()> = Mutex::new(());

/// Waits for a change or a paste under way to end, and holds the next one off.
pub fn typing() -> std::sync::MutexGuard<'static, ()> {
    TYPING
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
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

/// Every desktop paste reports here, and every phrase the browser extension
/// wrote into its field, under a name of its own for that dictation. The
/// first of another dictation starts a new record; one without a dictation, Stop's space after a sentence, joins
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

/// What the worker listens for in a fix (fix_hearing.rs): null when there is
/// nothing to fix.
pub fn listened_for() -> serde_json::Value {
    pasted().map_or(serde_json::Value::Null, |(_, pasted)| {
        crate::fix_hearing::listened_for(&pasted)
    })
}

/// Which of the worker's hearings of a fix to go by, where it gave several.
pub fn heard_as(text: &str, hearings: &[crate::fix_hearing::Hearing]) -> String {
    match pasted() {
        Ok((_, pasted)) => {
            let (listed, _) = crate::config::AppConfig::my_words_for_dictation();
            crate::fix_hearing::choose(&pasted, text, hearings, &listed).to_string()
        }
        Err(_) => text.to_string(),
    }
}

#[cfg(test)]
fn forget() {
    *last() = None;
}

/// Whether the screen locked, or logind asked for it, since the person last
/// pressed the fix shortcut. logind's request leaves no state behind to read
/// (desktop_session.rs), so a fix remembers it: whoever stands at the
/// keyboard after it may not be the person who asked.
static LOCKED_SINCE_PRESS: AtomicBool = AtomicBool::new(false);

/// The fix shortcut was pressed, with the screen free.
pub fn note_press() {
    LOCKED_SINCE_PRESS.store(false, Ordering::SeqCst);
}

/// The screen locked, or logind asked for it.
pub fn note_lock() {
    LOCKED_SINCE_PRESS.store(true, Ordering::SeqCst);
}

pub(crate) const LOCKED: &str =
    "The screen locked before VOCO could fix your text. Press the fix shortcut to try again.";

/// Whether the fix asked for may still change the person's text: no lock came
/// since, and the login is active and free now. Asked before listening, before
/// a field is looked for and last of all before each change.
pub fn allowed() -> Result<(), String> {
    if LOCKED_SINCE_PRESS.load(Ordering::SeqCst) || crate::desktop_session::is_locked() {
        return Err(LOCKED.into());
    }
    crate::insertion::session_allows_input().map_err(|error| error.message)
}

/// Why a fix has nothing to work on, asked before listening: nobody should
/// say a correction that VOCO already knows it can't make.
pub fn problem() -> Option<&'static str> {
    if LOCKED_SINCE_PRESS.load(Ordering::SeqCst) {
        return Some(LOCKED);
    }
    // snapd lets the snap find other apps on the accessibility bus, not read
    // or change their text.
    if crate::confinement::is_snap() {
        return Some("The VOCO snap isn't allowed to read text in other apps, so it can't fix it. VOCO's .deb and RPM can.");
    }
    pasted().err()
}

/// Whether the words heard so far change something already.
pub fn ready(heard: &str) -> bool {
    pasted().is_ok_and(|(_, pasted)| correction::settled(&pasted, heard))
}

/// The last dictation and what it pasted, or why it can't be fixed.
fn pasted() -> Result<(String, String), &'static str> {
    let last = last();
    let record = last
        .as_ref()
        .ok_or("VOCO hasn't typed anything yet. Dictate first, then press the fix shortcut.")?;
    match record.standing {
        Standing::PasteUnknown => Err(
            "VOCO can't tell how much of your last dictation was typed, so it won't change it. Correct this one by hand.",
        ),
        Standing::FixUnknown => Err(
            "VOCO couldn't confirm its last fix, so it won't change that text again. Correct it by hand; your next dictation can be fixed.",
        ),
        Standing::Known if record.text.trim().is_empty() => {
            Err("Your last dictation typed nothing. Dictate first, then press the fix shortcut.")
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
        std::thread::spawn(crate::by_sound::prepare);
        std::thread::spawn(|| {
            if allowed().is_ok() {
                crate::fix_field::prepare();
            }
        });
        std::thread::spawn(|| {
            if with_clipboard() {
                crate::focused_window::prepare();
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
    // Before the words: behind a lock they may be cut short, or someone else's.
    if let Err(problem) = allowed() {
        return unchanged(problem);
    }
    let (dictation, pasted) = match pasted() {
        Ok(pasted) => pasted,
        Err(problem) => return unchanged(problem),
    };
    let offered = last().as_mut().and_then(|record| record.offered.take());
    let edit = match correction::fix(&pasted, heard) {
        Ok(edit) => edit,
        Err(NoChange::TooShort) => {
            return unchanged(
                "VOCO heard too few words to know where they go. Press the fix shortcut and say the right word with a word or two on each side: “at the pier on”, or “No, the pier”.",
            )
        }
        Err(NoChange::NoPlace) => {
            return unchanged(
                "VOCO couldn't tell where that goes in your last dictation. Press the fix shortcut and say the right word with the words around it, as they are in your text.",
            )
        }
        // Words that sound the same are heard the same, so the person can only
        // ask for the other one by saying it again.
        Err(NoChange::AlreadySo) => match correction::swap(&pasted, heard) {
            Some(edit) if offered.as_ref() == Some(&edit) => edit,
            offer => {
                let message = match offer {
                    Some(_) => "Your text already has the words VOCO heard. If you meant a word that sounds the same, press the fix shortcut and say it once more, and VOCO will write the other one.",
                    None => "Your text already has the words VOCO heard. If it misheard you, press the fix shortcut and say it again with the words around it. A name it keeps mishearing can go in My words.",
                };
                if let Some(record) = last().as_mut().filter(|record| record.text == pasted) {
                    record.offered = offer;
                }
                return unchanged(message);
            }
        },
    };
    #[cfg(not(target_os = "linux"))]
    let _ = dictation;
    #[cfg(not(target_os = "linux"))]
    return unchanged("Fixing text needs Linux's accessibility interface.");
    #[cfg(target_os = "linux")]
    change_field(&dictation, &pasted, &edit)
}

/// VOCO's paste, whose keys go out once `place` says the words are selected.
#[cfg(target_os = "linux")]
fn paste_when(
    text: &str,
    window: Option<&str>,
    place: &mut dyn FnMut() -> bool,
) -> Result<(), PasteFailure> {
    crate::insertion::desktop_paste_after(text, window, || {
        if allowed().is_ok() && place() {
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
}

#[cfg(target_os = "linux")]
fn change_field(dictation: &str, pasted: &str, edit: &correction::Edit) -> FixReport {
    let _typing = typing();
    let mut outcome =
        crate::fix_field::change(pasted, edit, &|| allowed().is_ok(), |text, place| {
            // To the window itself, since a launcher in front of it on Hyprland
            // has the keyboard while the field still says that it does.
            // Where Hyprland names no window, nothing goes out.
            let window = crate::hyprland_keys::window().map(|window| window.id);
            if window.is_none() && crate::hyprland_keys::here() {
                return Err(PasteFailure::NotSent);
            }
            paste_when(text, window.as_deref(), place)
        });
    if let FieldOutcome::Refused { reason } = outcome {
        if reason.unread() && with_clipboard() {
            outcome = crate::fix_keys::change(&KeysDesk::default(), pasted, edit, reason);
        }
    }
    report(dictation, pasted, edit, outcome)
}

/// Whether the person lets VOCO fix text through keys and the clipboard where
/// an app shares none. A config that can't be read says no.
#[cfg(target_os = "linux")]
fn with_clipboard() -> bool {
    crate::config::AppConfig::load().is_ok_and(|config| config.fix_with_clipboard)
}

/// The person's desktop, for a fix by keys, with the window it last saw with the
/// keyboard: the one that fix_keys.rs compared just before it sends any.
#[cfg(target_os = "linux")]
#[derive(Default)]
struct KeysDesk(std::cell::RefCell<Option<String>>);

#[cfg(target_os = "linux")]
impl crate::fix_keys::Desk for KeysDesk {
    fn window(&self) -> Option<crate::focused_window::Window> {
        let window = crate::focused_window::now();
        *self.0.borrow_mut() = window.as_ref().map(|window| window.id.clone());
        window
    }

    fn allowed(&self) -> bool {
        allowed().is_ok()
    }

    fn send(&self, chords: &[crate::fix_keys::Chord]) -> bool {
        crate::insertion::send_chords(chords, self.0.borrow().as_deref())
    }

    fn put(&self, text: &str) -> bool {
        crate::insertion::hold_selections(text)
    }

    fn get(&self) -> Option<String> {
        crate::insertion::read_clipboard()
    }

    fn paste(&self, text: &str, last: &mut dyn FnMut() -> bool) -> Result<(), PasteFailure> {
        let window = self.0.borrow().clone();
        paste_when(text, window.as_deref(), last)
    }

    fn taken(&self, limit: std::time::Duration) -> Option<bool> {
        crate::insertion::last_paste_taken(limit)
    }

    fn clock(&self) -> std::time::Duration {
        static START: LazyLock<std::time::Instant> = LazyLock::new(std::time::Instant::now);
        START.elapsed()
    }

    fn sleep(&self, time: std::time::Duration) {
        std::thread::sleep(time);
    }
}

/// What the person reads after a refusal, with the switch in Settings that may
/// help. Fix text in more apps comes first, since it changes less and proves
/// more: `off` says it isn't on. `keys` says that fixing with the clipboard is
/// off, and could reach this window.
#[cfg(target_os = "linux")]
fn advice(reason: Refusal, off: impl Fn() -> bool, keys: impl Fn() -> bool) -> &'static str {
    let could_help = matches!(reason, Refusal::NotShared | Refusal::NoField);
    match reason {
        Refusal::NotShared if off() => "This app doesn't share its text, so VOCO can't fix it here yet. Turn on Fix text in more apps in VOCO's settings, then close the app and open it again.",
        // An app can say that its window is active and hide what is in it, or
        // another app's window claim to be active still.
        _ if could_help && off() => "VOCO couldn't find the text you dictated. Click at its end and press the fix shortcut again. If that doesn't help, turn on Fix text in more apps in VOCO's settings, then close the app and open it again.",
        _ if reason.unread() && keys() => "This app doesn't share its text. To let VOCO fix it anyway, turn on Fix text with the clipboard in VOCO's settings, then press the fix shortcut again.",
        _ => reason.message(),
    }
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
                    Method::Keys => "keys",
                }
            );
            FixReport {
                outcome: "fixed",
                // What VOCO heard may still be wrong, and it can't know.
                message: format!(
                    "Fixed {count} {}. If it still isn't right, press the fix shortcut and say it again.",
                    if count == 1 { "word" } else { "words" }
                ),
            }
        }
        FieldOutcome::Refused { reason } => {
            log::info!("Fix refused: {reason:?}");
            unchanged(advice(
                reason,
                || crate::text_sharing::now().is_some_and(|now| !now.on),
                || {
                    !with_clipboard()
                        && crate::focused_window::now()
                            .is_some_and(|window| window.refusal().is_none())
                },
            ))
        }
        FieldOutcome::Uncertain { detail } => {
            if let Some(record) = current {
                record.standing = Standing::FixUnknown;
            }
            log::warn!("Fix uncertain: the field didn't read back as asked");
            FixReport {
                outcome: "uncertain",
                message: if detail == crate::fix_keys::MENDED {
                    "A key you pressed during the fix went into your text. VOCO put back the words it replaced. Read it through."
                } else {
                    "VOCO tried to change your text but couldn't confirm the result. Read it through. If it's wrong, undo it in the app or correct it by hand."
                }
                .into(),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_dictations_paste_waits_for_a_change_under_way() {
        let change = typing();
        // Nothing to paste, so nothing leaves the test.
        let paste =
            std::thread::spawn(|| crate::insertion::correlated_desktop_paste("", None).is_err());
        std::thread::sleep(std::time::Duration::from_millis(200));
        assert!(!paste.is_finished());
        drop(change);
        assert!(paste.join().unwrap());
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn the_switch_is_named_only_where_it_is_off_and_could_help() {
        let names = |reason, off| {
            advice(reason, || off, || false).contains("Turn on Fix text")
                || advice(reason, || off, || false).contains("turn on Fix text")
        };
        assert!(names(Refusal::NotShared, true) && names(Refusal::NoField, true));
        for reason in [Refusal::NotShared, Refusal::NoField, Refusal::HiddenField] {
            assert!(!names(reason, false));
        }
        for reason in [Refusal::Moved, Refusal::Password, Refusal::HiddenField] {
            assert!(!names(reason, true));
        }
        // The clipboard is offered only where the app shares nothing, the other
        // switch is on already and the keys could reach the window.
        let clipboard =
            |reason, off, keys| advice(reason, || off, || keys).contains("with the clipboard");
        for reason in [Refusal::NotShared, Refusal::NoField, Refusal::HiddenField] {
            assert!(clipboard(reason, false, true));
            assert!(!clipboard(reason, false, false));
        }
        assert!(!clipboard(Refusal::NotShared, true, true));
        for reason in [Refusal::Terminal, Refusal::Password, Refusal::Moved] {
            assert!(!clipboard(reason, false, true));
        }
    }

    // One test owns the shared record, so the steps run in order.
    #[test]
    fn the_record_follows_the_pastes_of_each_dictation() {
        let text = || last().as_ref().unwrap().text.clone();
        forget();
        assert_eq!(fix_text("at the pier on").outcome, "unchanged");
        // A lock, asked for or real, ends the fix that was asked for before it:
        // VOCO neither listens nor changes anything until the next press.
        note_paste(Some("zero"), "meet at the peer on Friday", Ok(()));
        note_press();
        assert_eq!(problem(), None);
        note_lock();
        assert_eq!(problem(), Some(LOCKED));
        assert_eq!(fix_text("at the pier on").message, LOCKED);
        note_press();
        assert_eq!(problem(), None);
        assert!(!fix_text("nothing like it").message.contains("lock"));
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
        // one before it, which may stand in the field the person is in. What
        // its field refused, the field doesn't hold.
        note_paste(Some("four"), "meet at the peer on Friday", Ok(()));
        note_paste(Some("browser:7"), "Hello", Ok(()));
        note_paste(Some("browser:7"), " there", Ok(()));
        note_paste(Some("browser:7"), " you", Err(DeliveryOutcome::Rejected));
        assert_eq!(text(), "Hello there");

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
                "Fixed 1 word. If it still isn't right, press the fix shortcut and say it again."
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
        // Words the text has already, one of which another word sounds like: the
        // second time in a row, and only then, VOCO tries the other one.
        note_paste(Some("nine"), "the sales were torn", Ok(()));
        let offered = || last().as_ref().unwrap().offered.is_some();
        assert!(fix_text("the sales were").message.contains("once more"));
        assert!(offered());
        assert!(fix_text("nothing like it here")
            .message
            .contains("couldn't tell"));
        assert!(!offered());
        assert!(fix_text("the sales were").message.contains("once more"));
        let again = fix_text("sales were torn");
        assert!(!again.message.contains("once more"), "{}", again.message);
        forget();
        assert!(problem().unwrap().contains("Dictate first"));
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

    /// For scripts/evaluate-fix-speech.py: the shipped lists, choice and rule, one
    /// JSON request a line (`pasted`, and once it was recognized `heard`, with
    /// the worker's `hearings` if it gave any).
    #[test]
    #[ignore = "driven by scripts/evaluate-fix-speech.py"]
    fn answers_the_speech_evaluation() {
        for line in std::io::stdin().lines() {
            let request: serde_json::Value = serde_json::from_str(&line.unwrap()).unwrap();
            let pasted = request["pasted"].as_str().unwrap();
            forget();
            note_paste(Some("one"), pasted, Ok(()));
            let hearings: Vec<crate::fix_hearing::Hearing> =
                serde_json::from_value(request["hearings"].clone()).unwrap_or_default();
            let chosen = request["heard"]
                .as_str()
                .map(|heard| crate::fix_hearing::choose(pasted, heard, &hearings, &[]));
            let decided = chosen.map(|heard| {
                correction::fix(pasted, heard)
                    .map(|edit| edit.applied(pasted))
                    .map_err(|why| format!("{why:?}"))
            });
            println!(
                "FIX {}",
                serde_json::json!({"lean": lean_words(), "fix": listened_for(),
                    "chosen": chosen, "decided": decided})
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
