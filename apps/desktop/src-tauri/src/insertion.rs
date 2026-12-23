use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use crate::process_runner;
use crate::selection_owner::{OwnerError, Selection, SelectionOwners};

// One clipboard transaction at a time. The value is the latest paste whose
// keys went out while VOCO doesn't know that the app has read it: the next copy
// first waits for it (settle), so it can't replace the clipboard before a slow
// app reads it. On GNOME the helpers report the app's read
// (selection_owner.rs), and the next copy follows it at once.
static DELIVERY: Mutex<Option<Unread>> = Mutex::new(None);
const PASTE_SETTLE: Duration = Duration::from_millis(150);
// How long a GNOME paste waits after its keys for the app to read the
// selection, and the longest an X11 copy waits for a read of the paste before it.
const READ_TIMEOUT: Duration = Duration::from_millis(300);
/// The same where VOCO holds the clipboard itself and is asked for the text: an
/// app that stalled for longer pasted the next piece twice, and this one never.
const LATE_READ: Duration = Duration::from_secs(1);
// How long a GNOME paste waits before its keys for Mutter's read of the new
// CLIPBOARD, which shows the X server has made the copy current.
const MUTTER_READ_WAIT: Duration = Duration::from_millis(100);
const HELPER_TIMEOUT: Duration = Duration::from_secs(5);
/// How long quitting waits for `wl-copy` to take each selection over.
#[cfg(target_os = "linux")]
const LEAVE_TIMEOUT: Duration = Duration::from_secs(1);
/// The least an app gets from asking for a paste's text until it has it.
#[cfg(target_os = "linux")]
const TEXT_ARRIVES: Duration = Duration::from_millis(20);
const MODIFIER_RELEASE_TIMEOUT: Duration = Duration::from_millis(1500);
const TEXT_MIME: &str = "text/plain;charset=utf-8";

// An X11 passive grab sends every key to VOCO while the dictation shortcut is
// held, the paste helper's keys included. The value is when the chord was
// pressed; a lost release expires after MODIFIER_RELEASE_TIMEOUT.
static X11_SHORTCUT_PRESSED: Mutex<Option<Instant>> = Mutex::new(None);

#[derive(Debug, serde::Serialize)]
pub struct InsertionResult {
    #[serde(rename = "pasteMetrics")]
    pub paste_metrics: PasteMetrics,
    /// Helpers acknowledge dispatch, not receipt by the focused application.
    pub outcome: &'static str,
}

#[derive(Debug, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PasteMetrics {
    pub preflight_ms: u64,
    pub settle_ms: u64,
    pub modifier_wait_ms: u64,
    pub clipboard_ms: u64,
    pub keyboard_ms: u64,
    pub routed_utf8_bytes: usize,
    pub payload_utf8_bytes: usize,
    pub payload_unicode_scalars: usize,
    pub payload_utf16_units: usize,
    /// Which selection VOCO saw the focused app read after the Insert press:
    /// "clipboard" or "primary", "none" within READ_TIMEOUT, or "unobserved"
    /// where the helpers can't tell. A read isn't proof the text was inserted.
    pub selection_read: &'static str,
    pub selection_read_ms: Option<f64>,
    /// Which keyboard sent the keys, one of `PASTE_KEY_LABELS`.
    pub paste_keys: &'static str,
}

/// Optional queue correlation; never includes destination identity or content.
#[derive(Debug, serde::Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PasteCorrelation {
    pub session: String,
    pub dictation_session_id: Option<u64>,
    pub delivery_seq: u64,
    pub hypothesis_seq: u64,
}

fn add_text_lengths(record: &mut serde_json::Value, prefix: &str, text: &str) {
    record[format!("{prefix}_utf8_bytes")] = serde_json::json!(text.len());
    record[format!("{prefix}_unicode_scalars")] = serde_json::json!(text.chars().count());
    record[format!("{prefix}_utf16_units")] = serde_json::json!(text.encode_utf16().count());
}

pub fn correlated_desktop_paste(
    text: &str,
    correlation: Option<&PasteCorrelation>,
) -> Result<InsertionResult, InsertionError> {
    let _typing = crate::fix::typing();
    let started = Instant::now();
    let result = desktop_paste(text);
    crate::fix::note_paste(
        correlation.map(|correlation| correlation.session.as_str()),
        &paste_text(text),
        result.as_ref().map(|_| ()).map_err(|error| error.outcome),
    );
    if let Some(correlation) = correlation.filter(|_| crate::performance::enabled()) {
        let mut record = serde_json::json!({"event":"native_dispatch", "session":correlation.session,
            "dictation_session_id":correlation.dictation_session_id,
            "delivery_seq":correlation.delivery_seq, "hypothesis_seq":correlation.hypothesis_seq,
            "duration_ms":started.elapsed().as_secs_f64() * 1000.0});
        add_text_lengths(&mut record, "input", text);
        match &result {
            Ok(result) => {
                let metrics = &result.paste_metrics;
                record["outcome"] = serde_json::json!("dispatched");
                record["settle_ms"] = serde_json::json!(metrics.settle_ms);
                record["modifier_wait_ms"] = serde_json::json!(metrics.modifier_wait_ms);
                record["routed_utf8_bytes"] = serde_json::json!(metrics.routed_utf8_bytes);
                record["payload_utf8_bytes"] = serde_json::json!(metrics.payload_utf8_bytes);
                record["payload_unicode_scalars"] =
                    serde_json::json!(metrics.payload_unicode_scalars);
                record["payload_utf16_units"] = serde_json::json!(metrics.payload_utf16_units);
                record["selection_read"] = serde_json::json!(metrics.selection_read);
                record["paste_keys"] = serde_json::json!(metrics.paste_keys);
                if let Some(read_ms) = metrics.selection_read_ms {
                    record["selection_read_ms"] = serde_json::json!(read_ms);
                }
            }
            Err(error) => {
                record["outcome"] = serde_json::to_value(error.outcome).unwrap_or_default();
                record["clipboard_changed"] = serde_json::json!(error.clipboard_changed);
            }
        }
        // Diagnostics are optional and may fail independently of insertion.
        let _ = crate::performance::native_speech_quality(&record);
    }
    result
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum DeliveryOutcome {
    NoMutation,
    Uncertain,
    Rejected,
}

#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct InsertionError {
    pub outcome: DeliveryOutcome,
    pub message: String,
    pub clipboard_changed: bool,
    /// The keyboard held its paste keys back after the copy, having typed
    /// nothing: the text stays pending, as after a wait for a modifier.
    #[serde(skip)]
    pub held_back: bool,
}

impl InsertionError {
    pub fn rejected(message: impl Into<String>) -> Self {
        Self {
            outcome: DeliveryOutcome::Rejected,
            message: message.into(),
            clipboard_changed: false,
            held_back: false,
        }
    }

    pub(crate) fn no_mutation(message: impl Into<String>) -> Self {
        Self {
            outcome: DeliveryOutcome::NoMutation,
            message: message.into(),
            clipboard_changed: false,
            held_back: false,
        }
    }

    fn uncertain(message: impl Into<String>) -> Self {
        Self {
            outcome: DeliveryOutcome::Uncertain,
            message: message.into(),
            clipboard_changed: false,
            held_back: false,
        }
    }
}

impl std::fmt::Display for InsertionError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.message)
    }
}

impl std::error::Error for InsertionError {}

#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct InsertionSupport {
    pub available: bool,
    pub required_commands: Vec<String>,
    pub missing_commands: Vec<String>,
    pub detail: String,
}

#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RuntimeDiagnostics {
    pub session_type: String,
    pub type_simulation: InsertionSupport,
    pub clipboard: InsertionSupport,
}

#[derive(Debug, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DesktopPasteStatus {
    pub streaming_enabled: bool,
    pub enabled: bool,
    pub available: bool,
    pub detail: String,
}

pub fn desktop_paste_enabled() -> bool {
    std::env::var("VOCO_DESKTOP_PASTE").as_deref() != Ok("0")
}

pub fn desktop_stream_enabled() -> bool {
    std::env::var("VOCO_DESKTOP_STREAM").as_deref() != Ok("0")
}

#[derive(Debug, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DesktopInputStatus {
    pub available: bool,
    pub detail: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub setup_area: Option<&'static str>,
    /// Set while the shortcut reaches nothing: `login` when only the next
    /// sign-in is missing, `setup` when the person still has something to do.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub shortcut_waits_for: Option<&'static str>,
}

/// Check input prerequisites without touching the clipboard or sending keys.
/// Onboarding must remain local even while checking readiness for later dictation.
pub fn desktop_input_status() -> DesktopInputStatus {
    if !desktop_paste_enabled() {
        return paste_disabled_status();
    }
    input_status_with(&input_preflight())
}

fn paste_disabled_status() -> DesktopInputStatus {
    DesktopInputStatus {
        available: false,
        detail: "Desktop paste is not enabled.".into(),
        setup_area: None,
        shortcut_waits_for: None,
    }
}

fn input_status_with(preflight: &InputPreflight) -> DesktopInputStatus {
    // The clipboard check covers the whole paste path: its helper, plus the key
    // helper on X11 or the virtual keyboard on Wayland.
    let support = &preflight.diagnostics.clipboard;
    DesktopInputStatus {
        available: support.available,
        detail: if support.available {
            "Desktop input helpers are ready. VOCO pastes into whichever app has keyboard focus."
                .into()
        } else {
            support.detail.clone()
        },
        // The snap's Wayland keys wait for GNOME's typing permission, which
        // the portal setup asks for.
        setup_area: (!support.available && support.detail == SNAP_NEEDS_TYPING).then_some("portal"),
        shortcut_waits_for: None,
    }
}

pub fn desktop_paste_diagnostics() -> (DesktopInputStatus, DesktopPasteStatus) {
    paste_status_for(desktop_input_status())
}

fn paste_status_for(input: DesktopInputStatus) -> (DesktopInputStatus, DesktopPasteStatus) {
    let paste = DesktopPasteStatus {
        streaming_enabled: input.available && desktop_stream_enabled(),
        enabled: desktop_paste_enabled(),
        available: input.available,
        detail: input.detail.clone(),
    };
    (input, paste)
}

/// Helper diagnostics plus input and paste status from a single helper scan,
/// so each diagnostics poll checks keyboard access once.
pub fn runtime_input_diagnostics() -> (RuntimeDiagnostics, DesktopInputStatus, DesktopPasteStatus) {
    let preflight = input_preflight();
    let input = if desktop_paste_enabled() {
        input_status_with(&preflight)
    } else {
        paste_disabled_status()
    };
    let (input, paste) = paste_status_for(input);
    (preflight.diagnostics, input, paste)
}

fn validate_text(text: &str) -> Result<(), InsertionError> {
    if !desktop_paste_enabled() {
        return Err(InsertionError::rejected("Desktop paste is not enabled."));
    }
    if text.is_empty() || text.len() > 100_000 {
        return Err(InsertionError::rejected(
            "Paste requires between 1 and 100000 UTF-8 bytes.",
        ));
    }
    Ok(())
}

/// A paste whose keys went out, and whose read by the app VOCO doesn't know of.
struct Unread {
    /// When its keys had been sent.
    sent: Instant,
    /// What holds its text and reports each read, though not whose, with the time
    /// its keys were started.
    held: Option<(Holder, Instant)>,
}

/// Where VOCO can tell that something read a paste.
enum Holder {
    /// X11's helpers.
    Helpers(SelectionOwners),
    /// VOCO itself, on Wayland but for GNOME and Plasma before 6.4.
    #[cfg(target_os = "linux")]
    Own(crate::wayland_clipboard::Asked),
}

fn delivery_slot() -> MutexGuard<'static, Option<Unread>> {
    // The slot holds a timestamp and helper handles; a panicked delivery
    // cannot corrupt either.
    DELIVERY
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn elapsed_ms(started: Instant) -> u64 {
    started.elapsed().as_millis() as u64
}

/// Give the previous recipient time to read the clipboard before replacing it:
/// PASTE_SETTLE after the keys, and on X11 until a helper has answered a
/// request since those keys were started, at most READ_TIMEOUT after that; so
/// too where VOCO holds the clipboard itself, for LATE_READ. An
/// app that reads later than PASTE_SETTLE would otherwise paste the next copy's
/// text. A read only ever lengthens the wait: no compositor reads each new
/// CLIPBOARD once there, so a clipboard manager's read can't be told from the
/// app's. Helpers that lost their selection hold nothing left to read.
fn settle(last_paste: Option<&Unread>) -> u64 {
    let Some(unread) = last_paste else {
        return 0;
    };
    let started = Instant::now();
    let wait = PASTE_SETTLE.saturating_sub(unread.sent.elapsed());
    if !wait.is_zero() {
        std::thread::sleep(wait);
    }
    match &unread.held {
        Some((Holder::Helpers(owners), keys_started)) => {
            owners.read_after(*keys_started, READ_TIMEOUT);
        }
        #[cfg(target_os = "linux")]
        Some((Holder::Own(asked), keys_started)) => {
            asked.since(*keys_started, LATE_READ);
        }
        None => {}
    }
    elapsed_ms(started)
}

/// When the app took the text of a paste, waiting up to `limit` from its keys:
/// None within where it didn't, and None where nothing tells.
#[cfg(target_os = "linux")]
fn taken_at((holder, keys): &(Holder, Instant), limit: Duration) -> Option<Option<Instant>> {
    let taken = match holder {
        Holder::Helpers(owners) => owners
            .read_after(*keys, limit)
            .map(|read| *keys + read.after),
        Holder::Own(asked) => asked.since(*keys, limit),
    };
    // Stopped before the time is up, it has nobody left to hear it from.
    (taken.is_some() || keys.elapsed() >= limit).then_some(taken)
}

/// Waits as `taken_at`, and then twice as long as the app took to ask for the
/// text, so that it has it: whether it took it.
#[cfg(target_os = "linux")]
fn wait_until_taken(held: &(Holder, Instant), limit: Duration) -> Option<bool> {
    let taken = taken_at(held, limit)?;
    if let Some(taken) = taken {
        let has_it = (taken - held.1) * 2;
        std::thread::sleep(has_it.clamp(TEXT_ARRIVES, LATE_READ));
    }
    Some(taken.is_some())
}

/// Whether the app has taken the text of the last paste, within `limit` of its
/// keys; None where nothing tells. Until then a fix sends no key.
#[cfg(target_os = "linux")]
pub(crate) fn last_paste_taken(limit: Duration) -> Option<bool> {
    let last_paste = delivery_slot();
    // VOCO saw the app read it.
    let Some(unread) = last_paste.as_ref() else {
        std::thread::sleep(TEXT_ARRIVES);
        return Some(true);
    };
    settle(Some(unread));
    wait_until_taken(unread.held.as_ref()?, limit)
}

/// Paste into whichever application has keyboard focus. Shift+Insert is the
/// paste key shared by GTK, Qt, Chromium, Firefox, Electron and terminal
/// emulators. Terminals paste PRIMARY, so both selections get the same text.
pub fn desktop_paste(text: &str) -> Result<InsertionResult, InsertionError> {
    desktop_paste_after(text, None, || Ok(()))
}

/// A desktop paste whose keys go out only after `between` succeeds, run once
/// the text is on the clipboard and the shortcut's modifiers are up. Fixing
/// text by voice selects the words to replace there, after the copy, as the
/// research's field ladder did: the selection then owns PRIMARY, and toolkits
/// paste CLIPBOARD. A `between` that fails sends no keys (`no-mutation`).
/// `window` is the window a fix is for, as `send_chords` takes it; without one
/// the keys go to whatever has the keyboard.
pub fn desktop_paste_after(
    text: &str,
    window: Option<&str>,
    between: impl FnOnce() -> Result<(), InsertionError>,
) -> Result<InsertionResult, InsertionError> {
    validate_text(text)?;
    let mut last_paste = delivery_slot();
    let started = Instant::now();
    let preflight = input_preflight();
    if !preflight.diagnostics.clipboard.available {
        return Err(InsertionError::no_mutation(
            preflight.diagnostics.clipboard.detail,
        ));
    }
    let wayland = matches!(preflight.session, SessionKind::Wayland);
    let keys = paste_keys(
        wayland,
        crate::confinement::is_snap(),
        companion_asks_for_work,
        compositor_keys,
    );
    // Create the keyboard before replacing clipboard contents, so a missing
    // device can never leave the clipboard changed with nothing typed.
    if keys == PasteKeys::Uinput {
        ensure_virtual_keyboard().map_err(InsertionError::no_mutation)?;
    }
    // Likewise GNOME's typing session: one still starting, refused or closed
    // by GNOME's Stop leaves the clipboard alone and the text pending.
    #[cfg(target_os = "linux")]
    if keys == PasteKeys::Portal {
        crate::portal_keys::ready().map_err(|failure| match failure {
            crate::portal_keys::PortalPasteError::NoMutation(message)
            | crate::portal_keys::PortalPasteError::HeldBack(message)
            | crate::portal_keys::PortalPasteError::Uncertain(message) => {
                InsertionError::no_mutation(message)
            }
        })?;
    }
    let routed = paste_text(text);
    // A space is pasted, never sent as a Space key: on a focused button,
    // checkbox or terminal prompt a Space key would act. The stream ends each
    // live paste inside the words, so every space travels inside one
    // (dictationStream.ts).
    let payload = routed.as_str();
    let helper = desktop_clipboard_helper();
    let preflight_ms = elapsed_ms(started);
    let settle_ms = settle(last_paste.as_ref());
    // Behind a locked screen keys would reach the lock screen, not the app,
    // and on Wayland they reach whichever login owns the seat. Checked after
    // the waits, just before the copy, and again before keys, on every route.
    check_session(wayland)?;
    let mut modifier_wait_ms = 0;
    // Wayland keys are raw events: a still-held shortcut modifier would turn
    // Shift+Insert into another chord. X11 delivers its keys to VOCO's grab
    // until the shortcut is released, and VOCO's Shift would turn a shortcut
    // someone is pressing into another chord (x11_keys_held).
    // The compositor's own keys go under Shift alone, whatever is held, so
    // they wait only for a modifier VOCO reads on a keyboard, never for one
    // it can only guess from the shortcut's timing.
    let held: fn() -> Option<bool> = if keys.under_own_modifiers() {
        crate::evdev_modifiers_held
    } else if wayland {
        shortcut_modifiers_held
    } else {
        x11_keys_held
    };
    let before_paste = || {
        modifier_wait_ms = wait_for_modifier_release(MODIFIER_RELEASE_TIMEOUT, held)?;
        check_session(wayland)?;
        between()
    };
    let mut held = None;
    // The next copy waits no longer for it, but a fix does.
    let mut late = None;
    let result = match reads_for(preflight.session, helper) {
        Reads::Told => observed_transaction(helper, payload, before_paste, || {
            send_paste_keys(keys, window)
        })
        .map(|(clipboard_ms, keyboard_ms, read, owners)| {
            late = owners.map(|(owners, inserted)| Unread {
                sent: inserted,
                held: Some((Holder::Helpers(owners), inserted)),
            });
            (clipboard_ms, keyboard_ms, read)
        }),
        Reads::Seen => seen_transaction(helper, payload, before_paste, || {
            send_paste_keys(keys, window).map(|_| ())
        })
        .map(|(clipboard_ms, keyboard_ms, (helpers, keys_started))| {
            held = Some((Holder::Helpers(helpers), keys_started));
            (clipboard_ms, keyboard_ms, PasteRead::Unobserved)
        }),
        Reads::Unseen => unseen_transaction(payload, before_paste, || {
            send_paste_keys(keys, window).map(|_| ())
        })
        .map(|(clipboard_ms, keyboard_ms, asked)| {
            held = asked;
            (clipboard_ms, keyboard_ms, PasteRead::Unobserved)
        }),
    };
    *last_paste = settle_from(result.as_ref().ok().map(|(_, _, read)| *read), held).or(late);
    let (clipboard_ms, keyboard_ms, read) = result?;
    Ok(InsertionResult {
        paste_metrics: PasteMetrics {
            preflight_ms,
            settle_ms,
            modifier_wait_ms,
            clipboard_ms,
            keyboard_ms,
            routed_utf8_bytes: routed.len(),
            payload_utf8_bytes: payload.len(),
            payload_unicode_scalars: payload.chars().count(),
            payload_utf16_units: payload.encode_utf16().count(),
            selection_read: read.label(),
            selection_read_ms: read.after_ms(),
            paste_keys: keys.label(),
        },
        outcome: "dispatched",
    })
}

/// What VOCO saw of the app reading a paste.
#[derive(Debug, Clone, Copy, PartialEq)]
enum PasteRead {
    Read(crate::selection_owner::SelectionRead),
    /// No read within READ_TIMEOUT: the focused widget may not paste.
    None,
    /// These helpers can't tell when the app reads, or, on X11, whose read
    /// they answered: there the next copy waits for one instead (settle).
    Unobserved,
}

impl PasteRead {
    fn label(self) -> &'static str {
        match self {
            Self::Read(read) => read.selection.as_str(),
            Self::None => "none",
            Self::Unobserved => "unobserved",
        }
    }

    fn after_ms(self) -> Option<f64> {
        match self {
            Self::Read(read) => Some(read.after.as_secs_f64() * 1000.0),
            Self::None | Self::Unobserved => None,
        }
    }
}

/// What the next copy must wait for. Once the app has read the paste, or
/// READ_TIMEOUT has passed since its Insert press, nothing is left to wait for;
/// after a failure some keys may have been sent. `held` is an X11 paste's
/// helpers with the time its keys were started.
fn settle_from(read: Option<PasteRead>, held: Option<(Holder, Instant)>) -> Option<Unread> {
    match read {
        Some(PasteRead::Read(_) | PasteRead::None) => None,
        Some(PasteRead::Unobserved) | None => Some(Unread {
            sent: Instant::now(),
            held,
        }),
    }
}

/// What the clipboard helpers say about an app reading a paste.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Reads {
    /// GNOME Wayland: xclip reports each request it answers, and Mutter's
    /// clipboard manager reads a new CLIPBOARD once, right after the copy, so
    /// the next read is the app's.
    Told,
    /// X11: xclip reports the same, but another program's read can't be told
    /// from the app's.
    Seen,
    /// wl-copy reports nothing.
    Unseen,
}

fn reads_for(session: SessionKind, helper: &str) -> Reads {
    match (session, helper) {
        (SessionKind::Wayland, "xclip") => Reads::Told,
        (SessionKind::X11OrOther, "xclip") => Reads::Seen,
        _ => Reads::Unseen,
    }
}

/// Put undelivered dictation on the clipboard without sending keys, so the
/// person can paste it where they choose.
pub fn copy_desktop_text(text: &str) -> Result<(), InsertionError> {
    validate_text(text)?;
    let helper = desktop_clipboard_helper();
    if !command_available(helper) {
        return Err(InsertionError::no_mutation(format!(
            "Copying dictation requires {helper}."
        )));
    }
    let last_paste = delivery_slot();
    settle(last_paste.as_ref());
    let text = paste_text(text);
    if own_clipboard() {
        return hold_both(&text).map(|_| ());
    }
    let (mut clipboard, mut primary) = copy_commands();
    copy_selections(&text, &mut clipboard, &mut primary)
}

/// Whether VOCO holds the clipboard itself, where the compositor lets a program
/// without a window (wayland_clipboard.rs).
fn own_clipboard() -> bool {
    #[cfg(target_os = "linux")]
    let own = crate::wayland_clipboard::offered_here();
    #[cfg(not(target_os = "linux"))]
    let own = false;
    own
}

/// Leaves what VOCO holds itself to `wl-copy`, before VOCO quits: the words
/// stay there to paste, as on every other desktop.
#[cfg(target_os = "linux")]
pub fn leave_the_clipboard() {
    let stays = crate::wayland_clipboard::take_what_stays();
    for (text, primary) in stays.into_iter().zip([false, true]) {
        let Some(text) = text else { continue };
        let mut command = process_runner::command("wl-copy");
        command.args(copy_arguments("wl-copy", primary));
        if let Err(error) = run_helper(&mut command, Some(text.as_bytes()), LEAVE_TIMEOUT) {
            log::warn!("The clipboard was not kept: {error}");
        }
    }
}

/// Copies to both selections by VOCO's own connection to the compositor.
fn hold_both(text: &str) -> Result<Holder, InsertionError> {
    #[cfg(target_os = "linux")]
    return crate::wayland_clipboard::hold(text, true)
        .map(Holder::Own)
        .map_err(|error| {
            InsertionError::no_mutation(format!("The clipboard is unavailable: {error}."))
        });
    #[cfg(not(target_os = "linux"))]
    {
        let _ = text;
        Err(InsertionError::no_mutation("The clipboard needs Linux."))
    }
}

/// A copy and its keys on Wayland, where VOCO can't tell when the app reads but
/// for a clipboard it holds itself: then it returns what tells the next copy.
fn unseen_transaction(
    text: &str,
    before_paste: impl FnOnce() -> Result<(), InsertionError>,
    send_keys: impl FnOnce() -> Result<(), InsertionError>,
) -> Result<(u64, u64, Option<(Holder, Instant)>), InsertionError> {
    if own_clipboard() {
        let mut keys_started = Instant::now();
        let transaction = paste_transaction(
            || hold_both(text),
            before_paste,
            || {
                keys_started = Instant::now();
                send_keys().map(|()| None)
            },
        )?;
        return Ok((
            transaction.clipboard_ms,
            transaction.keyboard_ms,
            Some((transaction.copied, keys_started)),
        ));
    }
    let (mut clipboard, mut primary) = copy_commands();
    clipboard_transaction(text, &mut clipboard, &mut primary, before_paste, send_keys)
        .map(|(clipboard_ms, keyboard_ms)| (clipboard_ms, keyboard_ms, None))
}

/// Puts `text` on the clipboard for a question a fix by keys asks
/// (fix_keys.rs), once the last paste has been read. False when it isn't there.
#[cfg(target_os = "linux")]
pub(crate) fn hold_selections(text: &str) -> bool {
    let mut last_paste = delivery_slot();
    settle(last_paste.as_ref());
    *last_paste = None;
    let helper = desktop_clipboard_helper();
    let reads = reads_for(session_kind(), helper);
    if reads == Reads::Unseen {
        // Only the clipboard: a fix asks several times, and each wl-copy takes
        // a while. The primary selection stays as the last paste left it.
        let text = paste_text(text);
        if own_clipboard() {
            return crate::wayland_clipboard::hold(&text, false).is_ok();
        }
        let (mut clipboard, _) = copy_commands();
        return run_helper(&mut clipboard, Some(text.as_bytes()), HELPER_TIMEOUT).is_ok();
    }
    let mut owners = SelectionOwners::new();
    let payload = paste_text(text);
    let mut own = |selection| owners.own(helper, selection, payload.as_bytes(), HELPER_TIMEOUT);
    let _ = own(Selection::Primary);
    let held = own(Selection::Clipboard).is_ok();
    // As in observed_transaction: the read proves the switch.
    if held && reads == Reads::Told {
        owners.wait_clipboard_served(MUTTER_READ_WAIT);
    }
    held
}

/// The clipboard's text.
#[cfg(target_os = "linux")]
pub(crate) fn read_clipboard() -> Option<String> {
    const LIMIT: usize = 1 << 20;
    if own_clipboard() {
        return crate::wayland_clipboard::read(LIMIT);
    }
    let helper = desktop_clipboard_helper();
    let mut command = if helper == "wl-copy" {
        let mut command = process_runner::command("wl-paste");
        command.args(["--no-newline", "--type", "text/plain"]);
        command
    } else {
        let mut command = process_runner::command("xclip");
        command.args(["-selection", "clipboard", "-out", "-target", "UTF8_STRING"]);
        command
    };
    command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    let child = command.spawn().ok()?;
    let output = process_runner::wait_with_output(child, READ_TIMEOUT, LIMIT).ok()?;
    if !output.status.success() {
        return None;
    }
    String::from_utf8(output.stdout).ok()
}

/// Sends the chords of a fix by keys, with the checks of a paste's keys. True
/// when all went out. `window` is the window they are for, by the desktop's own
/// name for it: only Hyprland can be told.
#[cfg(target_os = "linux")]
pub(crate) fn send_chords(chords: &[crate::fix_keys::Chord], window: Option<&str>) -> bool {
    use evdev::KeyCode;
    let wayland = matches!(session_kind(), SessionKind::Wayland);
    let keys = paste_keys(
        wayland,
        crate::confinement::is_snap(),
        companion_asks_for_work,
        compositor_keys,
    );
    let held: fn() -> Option<bool> = match keys {
        PasteKeys::Sway | PasteKeys::Hyprland => crate::evdev_modifiers_held,
        PasteKeys::Xtest => x11_keys_held,
        _ => shortcut_modifiers_held,
    };
    if wait_for_modifier_release(MODIFIER_RELEASE_TIMEOUT, held).is_err()
        || check_session(wayland).is_err()
    {
        return false;
    }
    // The physical keyboards' modifiers, among which VOCO's own never count;
    // KWin counts them, so it is asked only where VOCO presses Shift alone.
    let other_held = |own: &[KeyCode]| {
        crate::evdev_modifiers_held().or_else(|| match own {
            [] => held_for(OWN_RELEASE_SEEN, crate::kwin_keystate::modifiers_held),
            [KeyCode::KEY_LEFTSHIFT] => held_for(
                OWN_RELEASE_SEEN,
                crate::kwin_keystate::modifiers_held_besides_shift,
            ),
            _ => None,
        })
    };
    match keys {
        PasteKeys::Companion => crate::panel::companion_chords(chords),
        PasteKeys::Uinput => crate::virtual_keyboard::chords(chords, other_held),
        PasteKeys::Xtest => crate::x11_keyboard::chords(chords, x11_shortcut_held),
        PasteKeys::Sway => crate::wayland_keyboard::chords(chords),
        PasteKeys::Hyprland => {
            window.is_some_and(|window| crate::hyprland_keys::chords(chords, window))
        }
        // Never measured: the snap refuses every fix.
        PasteKeys::Portal => false,
    }
}

/// How long KWin may take to say that VOCO let go of the last chord's
/// modifiers. What it said before that would stop a run halfway, with the
/// pages it asked about still selected.
#[cfg(target_os = "linux")]
const OWN_RELEASE_SEEN: Duration = Duration::from_millis(150);

/// Whether a modifier stays held for `limit`: the last answer, and at once
/// when none is.
#[cfg(target_os = "linux")]
fn held_for(limit: Duration, held: impl Fn() -> Option<bool>) -> Option<bool> {
    let started = Instant::now();
    loop {
        match held() {
            Some(true) if started.elapsed() < limit => {
                std::thread::sleep(Duration::from_millis(1));
            }
            answer => return answer,
        }
    }
}

/// The desktop of a fix harness (scripts/fix_text_session.py), which sends the
/// keys and says which window has them, as the GNOME companion does; the
/// clipboard is read and written as VOCO does. Requests and answers are files.
#[cfg(all(test, target_os = "linux"))]
pub(crate) struct HarnessDesk {
    folder: std::path::PathBuf,
    requests: std::cell::Cell<u32>,
    log: std::cell::RefCell<Vec<serde_json::Value>>,
    /// As VOCO's own last paste.
    read: std::cell::Cell<bool>,
    held: std::cell::RefCell<Option<(Holder, Instant)>>,
    started: Instant,
}

#[cfg(all(test, target_os = "linux"))]
impl HarnessDesk {
    pub(crate) fn new(folder: &Path) -> Self {
        Self {
            folder: folder.to_owned(),
            requests: std::cell::Cell::new(0),
            log: std::cell::RefCell::default(),
            read: std::cell::Cell::new(false),
            held: std::cell::RefCell::default(),
            started: Instant::now(),
        }
    }

    pub(crate) fn log(&self) -> String {
        serde_json::json!(*self.log.borrow()).to_string()
    }

    fn note(&self, what: serde_json::Value) {
        self.took(what, self.started.elapsed());
    }

    /// What was done since `began`, when, and how long that took.
    fn took(&self, what: serde_json::Value, began: Duration) {
        let whole = |time: Duration| time.as_millis() as u64;
        let took = whole(self.started.elapsed() - began);
        self.log
            .borrow_mut()
            .push(serde_json::json!([whole(began), what, took]));
    }

    fn ask(&self, request: serde_json::Value) -> Option<serde_json::Value> {
        let number = self.requests.get();
        self.requests.set(number + 1);
        let part = self.folder.join("ask.part");
        std::fs::write(&part, request.to_string()).ok()?;
        std::fs::rename(&part, self.folder.join(format!("ask-{number}"))).ok()?;
        let answer = self.folder.join(format!("answer-{number}"));
        let deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < deadline {
            if let Ok(text) = std::fs::read(&answer) {
                return serde_json::from_slice(&text).ok();
            }
            std::thread::sleep(Duration::from_millis(1));
        }
        None
    }
}

#[cfg(all(test, target_os = "linux"))]
impl crate::fix_keys::Desk for HarnessDesk {
    fn window(&self) -> Option<crate::focused_window::Window> {
        let answer = self.ask(serde_json::json!({"window": true}))?;
        // KWin tells VOCO's own code.
        if answer.is_null() {
            let began = self.started.elapsed();
            let window = crate::focused_window::now();
            self.took("window".into(), began);
            return window;
        }
        Some(crate::focused_window::Window {
            id: answer["id"].as_str()?.into(),
            class: answer["class"].as_str()?.into(),
            process: answer["pid"].as_u64().map(|pid| pid as u32),
        })
    }

    fn allowed(&self) -> bool {
        true
    }

    fn send(&self, chords: &[crate::fix_keys::Chord]) -> bool {
        let keys: Vec<_> = chords
            .iter()
            .map(|chord| {
                let (modifiers, key, times) = chord.keys();
                let modifiers: Vec<u16> = modifiers.iter().map(|key| key.0).collect();
                (modifiers, key.0, times)
            })
            .collect();
        let names: Vec<_> = chords.iter().map(|chord| chord.wire()).collect();
        let began = self.started.elapsed();
        let sent = self.ask(serde_json::json!({"keys": keys})) == Some(serde_json::json!("ok"));
        self.took(serde_json::json!(names), began);
        sent
    }

    fn put(&self, text: &str) -> bool {
        let began = self.started.elapsed();
        let held = hold_selections(text);
        self.took("put".into(), began);
        held
    }

    fn get(&self) -> Option<String> {
        let text = read_clipboard();
        let seen = serde_json::json!(text);
        if self.log.borrow().last().map(|last| &last[1]) != Some(&seen) {
            self.note(seen);
        }
        text
    }

    fn paste(
        &self,
        text: &str,
        last: &mut dyn FnMut() -> bool,
    ) -> Result<(), crate::fix_field::PasteFailure> {
        use crate::fix_field::PasteFailure;
        self.note("paste".into());
        let helper = desktop_clipboard_helper();
        let place = || match last() {
            true => Ok(()),
            false => Err(InsertionError::no_mutation("The window changed.")),
        };
        // VOCO's own transaction, with the harness's keyboard for the keys.
        let keys = || {
            let began = Instant::now();
            self.ask(serde_json::json!({"paste": true}))
                .map(|_| Some(began))
                .ok_or_else(|| InsertionError::uncertain("No answer."))
        };
        let result = if helper == "xclip" {
            observed_transaction(helper, text, place, keys).map(|(_, _, read, late)| {
                self.read.set(matches!(read, PasteRead::Read(_)));
                late.map(|(owners, inserted)| (Holder::Helpers(owners), inserted))
            })
        } else {
            unseen_transaction(text, place, || keys().map(|_| ())).map(|(_, _, held)| {
                std::thread::sleep(PASTE_SETTLE);
                held
            })
        };
        let result = result.map(|held| *self.held.borrow_mut() = held);
        result.map_err(|error| match error.outcome {
            DeliveryOutcome::Uncertain => PasteFailure::Unknown,
            _ => PasteFailure::NotSent,
        })
    }

    fn taken(&self, limit: Duration) -> Option<bool> {
        if self.read.get() {
            std::thread::sleep(TEXT_ARRIVES);
            return Some(true);
        }
        wait_until_taken(self.held.borrow().as_ref()?, limit)
    }

    fn clock(&self) -> Duration {
        self.started.elapsed()
    }

    fn sleep(&self, time: Duration) {
        std::thread::sleep(time);
    }
}

/// Unknown state never blocks delivery: evdev may lack permission, and other
/// desktops, or a companion that hasn't asked for work yet, give no answer.
/// KDE Plasma's compositor says which modifiers are down where it is asked
/// (kwin_keystate.rs). Where none answers, a desktop shortcut's
/// `voco --toggle` counts its modifier as held for a moment after the call,
/// which is all VOCO learns of the keys.
fn shortcut_modifiers_held() -> Option<bool> {
    crate::evdev_modifiers_held()
        .or_else(|| {
            crate::panel::companion_asks_for_work()
                .then(crate::panel::paste_modifiers_clear)
                .and_then(Result::ok)
                .map(|clear| !clear)
        })
        .or_else(portal_keys_held)
        .or_else(compositor_modifiers_held)
        .or_else(crate::command_modifier_held)
}

#[cfg(target_os = "linux")]
fn compositor_modifiers_held() -> Option<bool> {
    crate::kwin_keystate::modifiers_held()
}

#[cfg(not(target_os = "linux"))]
fn compositor_modifiers_held() -> Option<bool> {
    None
}

/// The modifiers read between the uinput keyboard's Shift and its Insert:
/// the physical keyboards', among which VOCO's own never counts, else the
/// compositor's without Shift, which it then counts as down for VOCO's.
#[cfg(target_os = "linux")]
fn modifiers_held_under_shift() -> Option<bool> {
    crate::evdev_modifiers_held().or_else(crate::kwin_keystate::modifiers_held_besides_shift)
}

/// In the snap's portal session: the modifiers GNOME reports down, where it
/// reports them (portal_keys.rs), else what the timing of the GNOME
/// shortcut's presses says (gnome_shortcut.rs).
#[cfg(target_os = "linux")]
fn portal_keys_held() -> Option<bool> {
    crate::portal_keys::modifiers_held().or_else(crate::gnome_shortcut::keys_held)
}

#[cfg(not(target_os = "linux"))]
fn portal_keys_held() -> Option<bool> {
    None
}

/// The X11 shortcut callback reports each press and release of the chord.
pub fn note_x11_shortcut(pressed: bool) {
    *X11_SHORTCUT_PRESSED
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner()) = pressed.then(Instant::now);
}

fn x11_shortcut_held() -> Option<bool> {
    let pressed = *X11_SHORTCUT_PRESSED
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    Some(pressed.is_some_and(|at| at.elapsed() < MODIFIER_RELEASE_TIMEOUT))
}

/// An X11 paste also waits while a modifier is held: someone pressing Super+X
/// as VOCO holds Shift for Shift+Insert presses Super+Shift+X, which neither
/// IBus nor VOCO's grab takes for the shortcut, so the press is lost (#193).
fn x11_keys_held() -> Option<bool> {
    any_held(x11_shortcut_held(), x11_modifiers_held())
}

/// Held when either says so; unknown only when both are.
pub(crate) fn any_held(first: Option<bool>, second: Option<bool>) -> Option<bool> {
    match (first, second) {
        (Some(true), _) | (_, Some(true)) => Some(true),
        (None, None) => None,
        _ => Some(false),
    }
}

/// The modifiers the X server holds, from the connection that also sends the
/// paste keys (x11_keyboard.rs).
#[cfg(target_os = "linux")]
fn x11_modifiers_held() -> Option<bool> {
    crate::x11_keyboard::modifiers_held()
}

#[cfg(not(target_os = "linux"))]
fn x11_modifiers_held() -> Option<bool> {
    None
}

fn wait_for_modifier_release(
    timeout: Duration,
    mut held: impl FnMut() -> Option<bool>,
) -> Result<u64, InsertionError> {
    let started = Instant::now();
    while held() == Some(true) {
        if started.elapsed() >= timeout {
            return Err(InsertionError::no_mutation(
                "Release the keyboard modifiers before dictating; no paste keys were sent.",
            ));
        }
        std::thread::sleep(Duration::from_millis(8));
    }
    Ok(elapsed_ms(started))
}

pub(crate) fn paste_text(text: &str) -> String {
    // The focused app may be a terminal: never send control sequences or a
    // line ending that could submit a command.
    text.chars()
        .map(|ch| if ch.is_ascii_control() { ' ' } else { ch })
        .collect()
}

type SessionKind = crate::SessionType;

fn session_kind() -> SessionKind {
    crate::session_type_from_environment()
}

fn session_type_label(session: SessionKind) -> &'static str {
    match session {
        SessionKind::Wayland => "wayland",
        SessionKind::X11OrOther => "x11-or-other",
        SessionKind::NoDesktop => "no-desktop",
    }
}

fn is_executable(path: &Path) -> bool {
    #[cfg(target_family = "unix")]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::metadata(path)
            .map(|metadata| metadata.is_file() && metadata.permissions().mode() & 0o111 != 0)
            .unwrap_or(false)
    }

    #[cfg(not(target_family = "unix"))]
    {
        std::fs::metadata(path)
            .map(|metadata| metadata.is_file())
            .unwrap_or(false)
    }
}

/// Looks a bare helper name up on PATH; every caller passes a bare name.
fn command_available(command: &str) -> bool {
    std::env::var_os("PATH")
        .map(|path_env| {
            std::env::split_paths(&path_env).any(|dir| {
                let path = dir.join(command);
                is_executable(&path)
            })
        })
        .unwrap_or(false)
}

#[cfg(target_os = "linux")]
fn ensure_virtual_keyboard() -> Result<(), String> {
    crate::virtual_keyboard::require_active_session()?;
    crate::virtual_keyboard::ensure()
}

#[cfg(not(target_os = "linux"))]
fn ensure_virtual_keyboard() -> Result<(), String> {
    Err("Wayland paste keys need Linux.".into())
}

#[cfg(target_os = "linux")]
fn virtual_keyboard_access() -> Result<(), String> {
    crate::virtual_keyboard::check_access()
}

#[cfg(not(target_os = "linux"))]
fn virtual_keyboard_access() -> Result<(), String> {
    Err("Wayland paste keys need Linux.".into())
}

/// Whether VOCO may act in the person's apps now: the origin login is active
/// and unlocked, as each paste checks before its copy and its keys. Fixing
/// text by voice checks it before changing a field through the interface.
pub(crate) fn session_allows_input() -> Result<(), InsertionError> {
    check_session(matches!(session_kind(), SessionKind::Wayland))
}

/// The check just before the copy, and again just before keys after the modifier
/// wait: the screen may have locked, or the session switched, meanwhile.
/// Nothing is typed yet, so a refusal keeps the text for the next try.
fn check_session(wayland: bool) -> Result<(), InsertionError> {
    #[cfg(target_os = "linux")]
    {
        // The snap can't follow the lock through logind's signals and must not
        // type while logind refuses it, on X11 as on Wayland.
        if wayland || crate::confinement::is_snap() {
            return crate::virtual_keyboard::require_active_session()
                .map_err(InsertionError::no_mutation);
        }
        if let Some(detail) = crate::desktop_session::refusal() {
            return Err(InsertionError::no_mutation(detail));
        }
    }
    #[cfg(not(target_os = "linux"))]
    let _ = wayland;
    Ok(())
}

/// Which keyboard sends a paste's Shift+Insert.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum PasteKeys {
    /// The GNOME companion, typing inside the Shell (panel.rs).
    Companion,
    /// VOCO's own uinput device (virtual_keyboard.rs).
    Uinput,
    /// Hyprland itself, asked over its command socket (hyprland_keys.rs).
    Hyprland,
    /// A keyboard VOCO makes inside Sway (wayland_keyboard.rs).
    Sway,
    /// GNOME's RemoteDesktop portal, for the snap (portal_keys.rs).
    Portal,
    /// VOCO's own connection to the X server, through XTEST (x11_keyboard.rs).
    Xtest,
}

/// Every `PasteKeys` label, the only values performance.rs keeps in a paste's
/// `paste_keys`: a label missing here vanishes from the log.
pub(crate) const PASTE_KEY_LABELS: [&str; 6] =
    ["companion", "uinput", "hyprland", "sway", "portal", "xtest"];

impl PasteKeys {
    fn label(self) -> &'static str {
        match self {
            Self::Companion => "companion",
            Self::Uinput => "uinput",
            Self::Hyprland => "hyprland",
            Self::Sway => "sway",
            Self::Portal => "portal",
            Self::Xtest => "xtest",
        }
    }

    /// Whether the focused window is told this route's own modifiers, apart
    /// from the ones held on the person's keyboard.
    fn under_own_modifiers(self) -> bool {
        matches!(self, Self::Hyprland | Self::Sway)
    }
}

/// On GNOME Wayland, the attached companion types once its loaded copy asks
/// VOCO for work; otherwise VOCO's uinput device does, or in the snap, which
/// can't open uinput, GNOME's RemoteDesktop portal. Where the compositor has
/// keys of its own for VOCO, as Hyprland and Sway do, those go in place of
/// the uinput device's. On X11 VOCO's own connection to the X server does.
fn paste_keys(
    wayland: bool,
    confined: bool,
    companion_asks_for_work: impl FnOnce() -> bool,
    compositor_keys: impl FnOnce() -> Option<PasteKeys>,
) -> PasteKeys {
    if !wayland {
        PasteKeys::Xtest
    } else if companion_asks_for_work() {
        PasteKeys::Companion
    } else if confined {
        PasteKeys::Portal
    } else {
        compositor_keys().unwrap_or(PasteKeys::Uinput)
    }
}

/// Keys the compositor sends, or lets VOCO send, apart from the keyboards'
/// modifiers. Sway's are asked for here, the first time, before the copy.
#[cfg(target_os = "linux")]
fn compositor_keys() -> Option<PasteKeys> {
    if crate::hyprland_keys::available() {
        Some(PasteKeys::Hyprland)
    } else if crate::wayland_keyboard::available() {
        Some(PasteKeys::Sway)
    } else {
        None
    }
}

#[cfg(not(target_os = "linux"))]
fn compositor_keys() -> Option<PasteKeys> {
    None
}

#[cfg(target_os = "linux")]
fn companion_asks_for_work() -> bool {
    crate::panel::companion_asks_for_work()
}

#[cfg(not(target_os = "linux"))]
fn companion_asks_for_work() -> bool {
    false
}

#[cfg(target_os = "linux")]
fn companion_asks_for_voco() -> Option<bool> {
    crate::panel::companion_asks_for_voco()
}

#[cfg(not(target_os = "linux"))]
fn companion_asks_for_voco() -> Option<bool> {
    Some(false)
}

/// A companion that sent no Insert held the paste back: it refused, before its
/// gesture or with a modifier down under its Shift, or never took the request.
/// The text goes again, as after the portal's keyboard holds one back.
#[cfg(target_os = "linux")]
fn companion_failure(failure: crate::panel::CompanionPasteError) -> InsertionError {
    match failure {
        crate::panel::CompanionPasteError::NoMutation(message) => InsertionError {
            held_back: true,
            ..InsertionError::no_mutation(message)
        },
        crate::panel::CompanionPasteError::Uncertain(message) => InsertionError::uncertain(message),
    }
}

/// Shift+Insert through the companion, VOCO's virtual keyboard or the portal
/// on Wayland, or VOCO's X connection on X11, and through Hyprland to `window`
/// where one is named. Returns when the Insert press went out.
fn send_paste_keys(
    keys: PasteKeys,
    window: Option<&str>,
) -> Result<Option<Instant>, InsertionError> {
    match keys {
        #[cfg(target_os = "linux")]
        PasteKeys::Companion => crate::panel::companion_paste()
            .map(Some)
            .map_err(companion_failure),
        #[cfg(target_os = "linux")]
        // The modifiers, read once more just before Insert.
        PasteKeys::Uinput => crate::virtual_keyboard::paste(modifiers_held_under_shift)
            .map(Some)
            .map_err(|failure| match failure {
                crate::virtual_keyboard::PasteError::HeldBack(message) => InsertionError {
                    held_back: true,
                    ..InsertionError::no_mutation(message)
                },
                crate::virtual_keyboard::PasteError::Uncertain(message) => {
                    InsertionError::uncertain(message)
                }
            }),
        #[cfg(target_os = "linux")]
        // No modifier to read: Hyprland sends the keys under Shift alone.
        PasteKeys::Hyprland => crate::hyprland_keys::paste(window)
            .map(Some)
            .map_err(|failure| match failure {
                crate::hyprland_keys::PasteError::NoMutation(message) => {
                    InsertionError::no_mutation(message)
                }
                crate::hyprland_keys::PasteError::Uncertain(message) => {
                    InsertionError::uncertain(message)
                }
            }),
        #[cfg(target_os = "linux")]
        // No modifier to read here either: this keyboard has only its own.
        PasteKeys::Sway => crate::wayland_keyboard::paste()
            .map(Some)
            .map_err(|failure| match failure {
                crate::wayland_keyboard::PasteError::NoMutation(message) => {
                    InsertionError::no_mutation(message)
                }
                crate::wayland_keyboard::PasteError::Uncertain(message) => {
                    InsertionError::uncertain(message)
                }
            }),
        #[cfg(target_os = "linux")]
        PasteKeys::Portal => {
            crate::portal_keys::paste()
                .map(Some)
                .map_err(|failure| match failure {
                    crate::portal_keys::PortalPasteError::NoMutation(message) => {
                        InsertionError::no_mutation(message)
                    }
                    crate::portal_keys::PortalPasteError::HeldBack(message) => InsertionError {
                        held_back: true,
                        ..InsertionError::no_mutation(message)
                    },
                    crate::portal_keys::PortalPasteError::Uncertain(message) => {
                        InsertionError::uncertain(message)
                    }
                })
        }
        #[cfg(target_os = "linux")]
        // The shortcut's grab and the X server's modifiers, read once more
        // just before Insert.
        PasteKeys::Xtest => crate::x11_keyboard::paste(x11_shortcut_held)
            .map(Some)
            .map_err(|failure| match failure {
                crate::x11_keyboard::PasteError::NoMutation(message) => {
                    InsertionError::no_mutation(message)
                }
                crate::x11_keyboard::PasteError::HeldBack(message) => InsertionError {
                    held_back: true,
                    ..InsertionError::no_mutation(message)
                },
                crate::x11_keyboard::PasteError::Uncertain(message) => {
                    InsertionError::uncertain(message)
                }
            }),
        #[cfg(not(target_os = "linux"))]
        PasteKeys::Companion
        | PasteKeys::Uinput
        | PasteKeys::Hyprland
        | PasteKeys::Sway
        | PasteKeys::Portal
        | PasteKeys::Xtest => Err(InsertionError::no_mutation("Paste keys need Linux.")),
    }
}

fn build_support(
    required_commands: &[&str],
    success_detail: &str,
    failure_detail: impl FnOnce(&[String]) -> String,
    command_is_available: impl Fn(&str) -> bool,
) -> InsertionSupport {
    let required_commands = required_commands
        .iter()
        .map(|command| (*command).to_string())
        .collect::<Vec<_>>();
    let missing_commands = required_commands
        .iter()
        .filter(|command| !command_is_available(command))
        .cloned()
        .collect::<Vec<_>>();
    let available = missing_commands.is_empty();
    let detail = if available {
        success_detail.to_string()
    } else {
        failure_detail(&missing_commands)
    };

    InsertionSupport {
        available,
        required_commands,
        missing_commands,
        detail,
    }
}

const NO_DESKTOP_SESSION_DETAIL: &str =
    "VOCO can't find a desktop session. Open VOCO from your desktop, not from a text console or over SSH.";

fn runtime_diagnostics_with<F>(
    session: SessionKind,
    clipboard_program: &str,
    command_is_available: F,
    keyboard: &Result<(), String>,
) -> RuntimeDiagnostics
where
    F: Fn(&str) -> bool + Copy,
{
    // One paste path: the clipboard helper copies, then the keys go out as
    // Shift+Insert, through VOCO's own virtual keyboard on Wayland and its own
    // connection to the X server on X11. Neither needs a helper program.
    let (session_name, keys): (&str, &[&str]) = match session {
        SessionKind::NoDesktop => {
            return {
                let no_desktop_support = InsertionSupport {
                    available: false,
                    required_commands: Vec::new(),
                    missing_commands: Vec::new(),
                    detail: NO_DESKTOP_SESSION_DETAIL.to_string(),
                };
                RuntimeDiagnostics {
                    session_type: session_type_label(session).to_string(),
                    type_simulation: no_desktop_support.clone(),
                    clipboard: no_desktop_support,
                }
            }
        }
        SessionKind::Wayland => ("Wayland", &[]),
        SessionKind::X11OrOther => ("X11-like sessions", &[]),
    };
    let requires = |missing: &[String]| {
        format!(
            "Pasting on {session_name} requires: {}.",
            missing.join(", ")
        )
    };
    let mut type_simulation = build_support(
        keys,
        "Paste keys are ready. VOCO pastes into whichever app has keyboard focus.",
        requires,
        command_is_available,
    );
    let mut clipboard = build_support(
        &[&[clipboard_program], keys].concat(),
        "Clipboard paste replaces the clipboard and primary selection with the transcript and leaves it there. Automatic restoration is unavailable because these helpers cannot verify ownership or preserve all formats.",
        requires,
        command_is_available,
    );
    if let Err(detail) = keyboard {
        for support in [&mut type_simulation, &mut clipboard] {
            support.available = false;
            if support.missing_commands.is_empty() {
                support.detail = detail.clone();
            }
        }
    }

    RuntimeDiagnostics {
        session_type: session_type_label(session).to_string(),
        type_simulation,
        clipboard,
    }
}

fn clipboard_helper_for(session: SessionKind, desktop: &str, has_x_display: bool) -> &'static str {
    let gnome = crate::is_gnome_desktop(desktop);
    if matches!(session, SessionKind::Wayland) && !(gnome && has_x_display) {
        "wl-copy"
    } else {
        "xclip"
    }
}

pub fn desktop_clipboard_helper() -> &'static str {
    // GNOME lacks the wlroots data-control protocol. wl-copy's temporary focus
    // surface can stall under focus prevention; XWayland bridges the clipboard
    // without creating a focus-taking surface. Keyboard delivery remains Wayland.
    clipboard_helper_for(
        session_kind(),
        &crate::current_desktop(),
        std::env::var("DISPLAY").is_ok_and(|value| !value.is_empty()),
    )
}

fn copy_arguments(helper: &str, primary: bool) -> &'static [&'static str] {
    match (helper, primary) {
        ("wl-copy", false) => &["--type", TEXT_MIME],
        ("wl-copy", true) => &["--primary", "--type", TEXT_MIME],
        (_, false) => &["-selection", "clipboard", "-in"],
        (_, true) => &["-selection", "primary", "-in"],
    }
}

/// Commands that copy stdin to CLIPBOARD and to PRIMARY.
fn copy_commands() -> (Command, Command) {
    let helper = desktop_clipboard_helper();
    let command = |primary| {
        let mut command = process_runner::command(helper);
        command.args(copy_arguments(helper, primary));
        command
    };
    (command(false), command(true))
}

struct InputPreflight {
    session: SessionKind,
    diagnostics: RuntimeDiagnostics,
}

fn input_preflight_with(
    session: SessionKind,
    clipboard_helper: &str,
    available: impl Fn(&str) -> bool + Copy,
    probe_keyboard: impl FnOnce(SessionKind) -> Result<(), String>,
) -> InputPreflight {
    // Sample keyboard access once for this operation and again on the next one.
    let keyboard = match session {
        SessionKind::Wayland | SessionKind::X11OrOther => probe_keyboard(session),
        SessionKind::NoDesktop => Ok(()),
    };
    let diagnostics = runtime_diagnostics_with(session, clipboard_helper, available, &keyboard);
    InputPreflight {
        session,
        diagnostics,
    }
}

fn input_preflight() -> InputPreflight {
    // The snap can't open /dev/uinput; on Wayland only the companion types for it.
    let confined = crate::confinement::is_snap();
    let wayland_keyboard: fn() -> Result<(), String> = if confined {
        companion_keys_ready
    } else {
        virtual_keyboard_access
    };
    let mut preflight = input_preflight_with(
        session_kind(),
        desktop_clipboard_helper(),
        command_available,
        |session| match session {
            SessionKind::Wayland => wayland_keyboard(),
            _ => x11_keyboard_ready(),
        },
    );
    // Until login-session-observe is connected the snap can't check the session
    // it types into, so it types nothing.
    #[cfg(target_os = "linux")]
    if confined && crate::desktop_session::logind_denied() {
        for support in [
            &mut preflight.diagnostics.type_simulation,
            &mut preflight.diagnostics.clipboard,
        ] {
            support.available = false;
            support.detail = crate::desktop_session::LOGIND_DENIED_DETAIL.into();
        }
    }
    preflight
}

/// Whether the X server can take VOCO's paste keys; no key is sent.
#[cfg(target_os = "linux")]
fn x11_keyboard_ready() -> Result<(), String> {
    crate::x11_keyboard::check()
}

#[cfg(not(target_os = "linux"))]
fn x11_keyboard_ready() -> Result<(), String> {
    Ok(())
}

/// What the snap needs on GNOME Wayland before it can type.
pub(crate) const SNAP_NEEDS_TYPING: &str = "VOCO types into your apps through GNOME, which asks you once. Choose Allow typing, then turn on Allow Remote Interaction in GNOME's dialog and choose Share.";
/// On other Wayland desktops the snap can't type at all.
const SNAP_DESKTOP_UNSUPPORTED: &str = "The VOCO snap types only on GNOME and in X11 sessions. On this desktop, install VOCO's .deb or RPM from its GitHub releases instead.";

/// The snap's Wayland keys: the companion's, once it asks VOCO for work, or
/// GNOME's RemoteDesktop portal once GNOME allowed VOCO to type.
fn companion_keys_ready() -> Result<(), String> {
    snap_keys_ready(
        crate::is_gnome_desktop(&crate::current_desktop()),
        companion_asks_for_voco() == Some(true),
        portal_typing_allowed(),
    )
    .map_err(str::to_owned)
}

fn snap_keys_ready(gnome: bool, companion: bool, portal_allowed: bool) -> Result<(), &'static str> {
    match (gnome, companion, portal_allowed) {
        (false, _, _) => Err(SNAP_DESKTOP_UNSUPPORTED),
        (true, true, _) | (true, false, true) => Ok(()),
        (true, false, false) => Err(SNAP_NEEDS_TYPING),
    }
}

#[cfg(target_os = "linux")]
fn portal_typing_allowed() -> bool {
    crate::portal_keys::allowed()
}

#[cfg(not(target_os = "linux"))]
fn portal_typing_allowed() -> bool {
    false
}

/// A failed spawn proves the helper did not run. Any later error is uncertain:
/// the helper may have typed a prefix or sent the paste gesture already.
fn run_helper(
    command: &mut Command,
    input: Option<&[u8]>,
    timeout: Duration,
) -> Result<(), InsertionError> {
    command.stdout(Stdio::null()).stderr(Stdio::null());
    if input.is_some() {
        command.stdin(Stdio::piped());
    }
    let child = command.spawn().map_err(|error| {
        InsertionError::no_mutation(format!("Could not start the input helper: {error}"))
    })?;
    let result = match input {
        Some(data) => process_runner::wait_with_input_output(child, data, timeout, 64 * 1024),
        None => process_runner::wait_with_output(child, timeout, 64 * 1024),
    };
    let output = result.map_err(|error| {
        InsertionError::uncertain(format!("Input helper completion is uncertain: {error}. Text may have been partially delivered; automatic retry was stopped."))
    })?;
    if !output.status.success() {
        return Err(InsertionError::uncertain(format!(
            "Input helper exited with {}. Text may have been partially delivered; automatic retry was stopped.", output.status
        )));
    }
    Ok(())
}

/// GUI toolkits paste CLIPBOARD on Shift+Insert and terminals paste PRIMARY.
/// PRIMARY is best effort because some compositors do not provide it.
fn copy_selections(
    text: &str,
    clipboard: &mut Command,
    primary: &mut Command,
) -> Result<(), InsertionError> {
    run_helper(clipboard, Some(text.as_bytes()), Duration::from_secs(5)).map_err(|mut error| {
        error.clipboard_changed = error.outcome == DeliveryOutcome::Uncertain;
        error
    })?;
    if let Err(error) = run_helper(primary, Some(text.as_bytes()), Duration::from_secs(5)) {
        log::warn!("Could not update the primary selection: {error}");
    }
    Ok(())
}

fn clipboard_transaction(
    text: &str,
    clipboard: &mut Command,
    primary: &mut Command,
    before_paste: impl FnOnce() -> Result<(), InsertionError>,
    send_keys: impl FnOnce() -> Result<(), InsertionError>,
) -> Result<(u64, u64), InsertionError> {
    paste_transaction(
        || copy_selections(text, clipboard, primary),
        before_paste,
        || send_keys().map(|()| None),
    )
    .map(|transaction| (transaction.clipboard_ms, transaction.keyboard_ms))
}

struct Transaction<T> {
    copied: T,
    clipboard_ms: u64,
    keyboard_ms: u64,
    /// When the Insert press went out, where the keys report it.
    inserted: Option<Instant>,
}

/// The copy, then the checks just before keys, then the keys.
fn paste_transaction<T>(
    copy: impl FnOnce() -> Result<T, InsertionError>,
    before_paste: impl FnOnce() -> Result<(), InsertionError>,
    send_keys: impl FnOnce() -> Result<Option<Instant>, InsertionError>,
) -> Result<Transaction<T>, InsertionError> {
    let copy_started = Instant::now();
    let copied = copy()?;
    let clipboard_ms = elapsed_ms(copy_started);
    before_paste().map_err(|mut error| {
        error.clipboard_changed = true;
        error
    })?;
    let keys_started = Instant::now();
    let inserted = send_keys().map_err(|mut error| {
        error.clipboard_changed = true;
        // A keyboard that says it sent no Insert, as one that saw a modifier
        // go down under its Shift does, typed nothing: the text goes again
        // once the modifier is up, as after the wait above.
        if error.held_back {
            return error;
        }
        // Otherwise the clipboard changed and some key may have gone out. No
        // automatic retry or restoration is safe here.
        error.outcome = DeliveryOutcome::Uncertain;
        error.message.push_str(
            " The clipboard was changed. Check your text field before pasting to avoid duplicates.",
        );
        error
    })?;
    // Neither helper exposes atomic compare-and-restore or all MIME formats,
    // and a read isn't proof of insertion. Restoring after a sleep can erase a
    // newer copy or replace the data before a slow application reads it.
    Ok(Transaction {
        copied,
        clipboard_ms,
        keyboard_ms: elapsed_ms(keys_started),
        inserted,
    })
}

/// The GNOME paste: xclip helpers that keep both selections and report what
/// they answer, then the keys, then a wait of up to READ_TIMEOUT for the app's
/// read, the first answer after the Insert press. A read before it, during the
/// wait for a young keyboard or the gap after Shift, can't be the app's paste.
/// Mutter's clipboard manager reads each new CLIPBOARD once; until that read is
/// in, by the Insert press, another read can't be told from the app's.
fn observed_transaction(
    program: &str,
    text: &str,
    before_paste: impl FnOnce() -> Result<(), InsertionError>,
    send_keys: impl FnOnce() -> Result<Option<Instant>, InsertionError>,
) -> Result<(u64, u64, PasteRead, Option<(SelectionOwners, Instant)>), InsertionError> {
    let transaction = paste_transaction(
        || {
            let mut owners = SelectionOwners::new();
            // A helper reports owning its selection just before its request
            // leaves for the X server. Mutter's read below proves only
            // CLIPBOARD's switch, so PRIMARY goes first, for a head start.
            // PRIMARY is best effort, as with forked helpers.
            let primary = owners.own(program, Selection::Primary, text.as_bytes(), HELPER_TIMEOUT);
            if let Err(error) = &primary {
                log::warn!("Could not update the primary selection: {error}");
            }
            owners
                .own(
                    program,
                    Selection::Clipboard,
                    text.as_bytes(),
                    HELPER_TIMEOUT,
                )
                .map_err(|error| owner_error(error, primary.is_ok()))?;
            // Until the X server has the new owner, an app pastes the previous
            // copy; under load that can take 80 ms. Mutter's clipboard manager
            // reads each new CLIPBOARD once, through the server, so the new
            // helper answering it proves the switch. Without it in time the
            // keys go anyway, and the read rule below keeps the fixed settle.
            owners.wait_clipboard_served(MUTTER_READ_WAIT);
            Ok(owners)
        },
        before_paste,
        send_keys,
    )?;
    let owners = &transaction.copied;
    let read = match transaction.inserted {
        Some(inserted) if owners.clipboard_served_by(inserted) > 0 => owners
            .read_after(inserted, READ_TIMEOUT)
            .map_or(PasteRead::None, PasteRead::Read),
        _ => PasteRead::Unobserved,
    };
    // An app that hasn't read it by then still may.
    let late = transaction.inserted.filter(|_| read == PasteRead::None);
    Ok((
        transaction.clipboard_ms,
        transaction.keyboard_ms,
        read,
        late.map(|inserted| (transaction.copied, inserted)),
    ))
}

/// The X11 paste: xclip helpers that keep both selections and report what they
/// answer, CLIPBOARD first and PRIMARY best effort as with forked helpers, then
/// the keys. It returns the helpers with the time the keys were started; the
/// next copy waits for a read after it (settle): a read before the keys were
/// started can't be the app's paste.
fn seen_transaction(
    program: &str,
    text: &str,
    before_paste: impl FnOnce() -> Result<(), InsertionError>,
    send_keys: impl FnOnce() -> Result<(), InsertionError>,
) -> Result<(u64, u64, (SelectionOwners, Instant)), InsertionError> {
    let mut keys_started = Instant::now();
    let transaction = paste_transaction(
        || {
            let mut owners = SelectionOwners::new();
            owners
                .own(
                    program,
                    Selection::Clipboard,
                    text.as_bytes(),
                    HELPER_TIMEOUT,
                )
                .map_err(|error| owner_error(error, false))?;
            if let Err(error) =
                owners.own(program, Selection::Primary, text.as_bytes(), HELPER_TIMEOUT)
            {
                log::warn!("Could not update the primary selection: {error}");
            }
            Ok(owners)
        },
        before_paste,
        || {
            keys_started = Instant::now();
            send_keys().map(|()| None)
        },
    )?;
    Ok((
        transaction.clipboard_ms,
        transaction.keyboard_ms,
        (transaction.copied, keys_started),
    ))
}

/// A CLIPBOARD helper that never started typed nothing, though PRIMARY may
/// already hold the text; one that started may have taken the selection, as
/// run_helper treats a failed exit.
fn owner_error(error: OwnerError, primary_changed: bool) -> InsertionError {
    match error {
        OwnerError::Spawn(message) => {
            let mut error = InsertionError::no_mutation(message);
            if primary_changed {
                error.clipboard_changed = true;
                error
                    .message
                    .push_str(" The primary selection already holds the text.");
            }
            error
        }
        OwnerError::Failed(message) => InsertionError {
            outcome: DeliveryOutcome::Uncertain,
            message: format!(
                "{message} Text may have been partially delivered; automatic retry was stopped."
            ),
            clipboard_changed: true,
            held_back: false,
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    #[test]
    fn the_snap_names_what_it_needs_to_type_on_wayland() {
        for companion in [false, true] {
            for allowed in [false, true] {
                assert_eq!(
                    snap_keys_ready(false, companion, allowed),
                    Err(SNAP_DESKTOP_UNSUPPORTED)
                );
            }
        }
        assert_eq!(snap_keys_ready(true, true, false), Ok(()));
        assert_eq!(snap_keys_ready(true, false, true), Ok(()));
        assert_eq!(snap_keys_ready(true, false, false), Err(SNAP_NEEDS_TYPING));
        assert!(SNAP_NEEDS_TYPING.contains("Allow typing"));
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn a_modifier_counts_as_held_once_it_outlasts_voco_s_own_release() {
        let limit = Duration::from_millis(20);
        let asked = std::cell::Cell::new(0);
        // KWin reports VOCO's own Control as down for three reads more.
        let late = || {
            asked.set(asked.get() + 1);
            Some(asked.get() <= 3)
        };
        assert_eq!(held_for(Duration::from_secs(5), late), Some(false));
        assert_eq!(asked.get(), 4);
        // The person's stays down.
        let started = Instant::now();
        assert_eq!(held_for(limit, || Some(true)), Some(true));
        assert!(started.elapsed() >= limit);
        // Nothing to ask, or nothing held: no wait.
        assert_eq!(held_for(Duration::from_secs(5), || None), None);
        assert_eq!(
            held_for(Duration::from_secs(5), || Some(false)),
            Some(false)
        );
    }

    #[test]
    fn wayland_pastes_through_the_companion_only_when_it_asks_for_work() {
        let none = || None;
        assert_eq!(paste_keys(true, false, || true, none), PasteKeys::Companion);
        assert_eq!(paste_keys(true, false, || false, none), PasteKeys::Uinput);
        // The snap can't open uinput: without the companion GNOME's portal types.
        assert_eq!(paste_keys(true, true, || true, none), PasteKeys::Companion);
        assert_eq!(paste_keys(true, true, || false, none), PasteKeys::Portal);
        for confined in [false, true] {
            assert_eq!(
                paste_keys(
                    false,
                    confined,
                    || panic!("X11 asked the companion"),
                    || panic!("X11 asked the compositor")
                ),
                PasteKeys::Xtest
            );
        }
        // The compositor's own keys go where VOCO's uinput keyboard would
        // type: never in place of the companion or the snap's portal.
        for keys in [PasteKeys::Hyprland, PasteKeys::Sway] {
            assert_eq!(paste_keys(true, false, || false, || Some(keys)), keys);
            assert!(keys.under_own_modifiers());
        }
        assert_eq!(
            paste_keys(true, false, || true, || panic!("the companion types")),
            PasteKeys::Companion
        );
        assert_eq!(
            paste_keys(
                true,
                true,
                || false,
                || panic!("the snap asked the compositor")
            ),
            PasteKeys::Portal
        );
        for keys in [
            PasteKeys::Companion,
            PasteKeys::Uinput,
            PasteKeys::Portal,
            PasteKeys::Xtest,
        ] {
            assert!(!keys.under_own_modifiers());
        }
        let labels = [
            PasteKeys::Companion,
            PasteKeys::Uinput,
            PasteKeys::Hyprland,
            PasteKeys::Sway,
            PasteKeys::Portal,
            PasteKeys::Xtest,
        ]
        .map(PasteKeys::label);
        assert_eq!(
            labels, PASTE_KEY_LABELS,
            "performance.rs keeps exactly these"
        );
    }

    fn scratch_directory(name: &str) -> std::path::PathBuf {
        let directory = std::env::temp_dir().join(format!(
            "voco-{name}-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir(&directory).unwrap();
        directory
    }

    fn copy_to(path: &Path) -> Command {
        let mut copy = process_runner::command("/bin/sh");
        copy.args(["-c", "cat > \"$1\"", "copy"]).arg(path);
        copy
    }

    #[test]
    fn paste_waits_for_modifier_release_and_unknown_state_never_blocks() {
        let mut samples = [Some(true), Some(true), Some(false)].into_iter();
        wait_for_modifier_release(Duration::from_secs(1), || samples.next().unwrap()).unwrap();
        assert!(samples.next().is_none());
        wait_for_modifier_release(Duration::ZERO, || None).unwrap();
        let error = wait_for_modifier_release(Duration::ZERO, || Some(true)).unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(!error.clipboard_changed);
    }

    #[test]
    fn x11_paste_waits_for_the_shortcut_release_but_not_for_a_lost_one() {
        note_x11_shortcut(true);
        assert_eq!(x11_shortcut_held(), Some(true));
        note_x11_shortcut(false);
        assert_eq!(x11_shortcut_held(), Some(false));
        *X11_SHORTCUT_PRESSED.lock().unwrap() =
            Instant::now().checked_sub(MODIFIER_RELEASE_TIMEOUT);
        assert_eq!(x11_shortcut_held(), Some(false));
    }

    #[test]
    fn a_held_chord_or_modifier_holds_an_x11_paste_and_unknown_never_does() {
        assert_eq!(any_held(Some(false), Some(true)), Some(true));
        assert_eq!(any_held(Some(true), None), Some(true));
        assert_eq!(any_held(Some(false), None), Some(false));
        assert_eq!(any_held(Some(false), Some(false)), Some(false));
        assert_eq!(any_held(None, None), None);
    }

    #[test]
    fn next_copy_waits_only_for_the_remaining_settle_interval() {
        let unread = |sent| Unread { sent, held: None };
        assert_eq!(settle(None), 0);
        let settled = Instant::now().checked_sub(PASTE_SETTLE).unwrap();
        assert_eq!(settle(Some(&unread(settled))), 0);
        let started = Instant::now();
        assert!(settle(Some(&unread(started))) >= PASTE_SETTLE.as_millis() as u64);
        assert!(started.elapsed() >= PASTE_SETTLE);
    }

    #[test]
    fn correlation_lengths_distinguish_units_without_exporting_text() {
        let mut record = serde_json::json!({});
        add_text_lengths(&mut record, "input", " é😀");
        add_text_lengths(&mut record, "payload", &paste_text(" é😀"));
        assert_eq!(record["input_utf8_bytes"], 7);
        assert_eq!(record["input_unicode_scalars"], 3);
        assert_eq!(record["input_utf16_units"], 4);
        // The space stays in the payload.
        assert_eq!(record["payload_utf8_bytes"], 7);
        assert_eq!(record["payload_unicode_scalars"], 3);
        assert_eq!(record["payload_utf16_units"], 4);
        assert!(!record.to_string().contains("é"));
    }

    #[test]
    fn spaces_travel_inside_the_paste_never_as_a_key() {
        // The payload is the routed text itself, its spaces included.
        assert_eq!(paste_text(" next words"), " next words");
        assert_eq!(paste_text("  indented"), "  indented");
    }

    #[test]
    fn paste_text_preserves_unicode_without_control_keys_or_line_submission() {
        let routed = paste_text("café\n你好\r\t\u{1b}text");
        assert_eq!(routed, "café 你好   text");
        assert_eq!(routed.len(), "café\n你好\r\t\u{1b}text".len());
    }

    #[test]
    fn input_preflight_reuses_one_scan_and_refreshes_next_operation() {
        let scans = Cell::new(0);
        let probe = |_| {
            scans.set(scans.get() + 1);
            if scans.get() == 1 {
                Ok(())
            } else {
                Err("No access to /dev/uinput.".to_string())
            }
        };
        let first = input_preflight_with(SessionKind::Wayland, "xclip", |_| true, probe);
        assert_eq!(scans.get(), 1);
        assert!(first.diagnostics.clipboard.available);
        assert!(first.diagnostics.type_simulation.available);
        let second = input_preflight_with(SessionKind::Wayland, "xclip", |_| true, probe);
        assert_eq!(scans.get(), 2);
        // Paste cannot work without the keyboard, so readiness must not claim it.
        for support in [
            &second.diagnostics.clipboard,
            &second.diagnostics.type_simulation,
        ] {
            assert!(!support.available);
            assert!(support.missing_commands.is_empty());
            assert_eq!(support.detail, "No access to /dev/uinput.");
        }
    }

    #[test]
    fn input_preflight_preserves_missing_helpers_and_asks_each_session_its_keyboard() {
        let x11 = input_preflight_with(
            SessionKind::X11OrOther,
            "xclip",
            |_| true,
            |session| {
                assert!(
                    matches!(session, SessionKind::X11OrOther),
                    "X11 must not open the Wayland virtual keyboard"
                );
                Ok(())
            },
        );
        assert!(x11.diagnostics.clipboard.available);
        // The X11 keys go through VOCO's own connection: no helper but the
        // clipboard's.
        assert_eq!(x11.diagnostics.clipboard.required_commands, ["xclip"]);
        assert!(x11.diagnostics.type_simulation.required_commands.is_empty());
        // An X server that can't take the keys leaves paste unavailable.
        let refused = input_preflight_with(
            SessionKind::X11OrOther,
            "xclip",
            |_| true,
            |_| Err("No XTEST extension.".to_string()),
        );
        for support in [
            &refused.diagnostics.type_simulation,
            &refused.diagnostics.clipboard,
        ] {
            assert!(!support.available);
            assert_eq!(support.detail, "No XTEST extension.");
        }
        for missing in ["xclip", "none"] {
            for keyboard in [Ok(()), Err("No access to /dev/uinput.".to_string())] {
                let actual = input_preflight_with(
                    SessionKind::Wayland,
                    "xclip",
                    |name| name != missing,
                    |_| keyboard.clone(),
                );
                let expected = runtime_diagnostics_with(
                    SessionKind::Wayland,
                    "xclip",
                    |name| name != missing,
                    &keyboard,
                );
                assert_eq!(
                    serde_json::to_value(actual.diagnostics).unwrap(),
                    serde_json::to_value(expected).unwrap()
                );
            }
        }
    }

    #[test]
    fn helper_lookup_needs_an_executable_file_on_path() {
        use std::os::unix::fs::PermissionsExt;
        assert!(command_available("sh"));
        assert!(!command_available("voco-missing-helper"));
        let directory = scratch_directory("helper-lookup");
        let helper = directory.join("helper");
        std::fs::write(&helper, b"#!/bin/sh\n").unwrap();
        std::fs::set_permissions(&helper, std::fs::Permissions::from_mode(0o644)).unwrap();
        assert!(!is_executable(&helper));
        std::fs::set_permissions(&helper, std::fs::Permissions::from_mode(0o755)).unwrap();
        assert!(is_executable(&helper));
        assert!(!is_executable(&directory));
        assert!(!is_executable(&directory.join("missing")));
        std::fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn clipboard_transport_matches_session_and_preflight_requirements() {
        assert_eq!(
            clipboard_helper_for(SessionKind::Wayland, "ubuntu:GNOME", true),
            "xclip"
        );
        assert_eq!(
            clipboard_helper_for(SessionKind::Wayland, "gnome", true),
            "xclip"
        );
        assert_eq!(
            clipboard_helper_for(SessionKind::Wayland, "GNOME", false),
            "wl-copy"
        );
        assert_eq!(
            clipboard_helper_for(SessionKind::Wayland, "KDE", true),
            "wl-copy"
        );
        assert_eq!(
            clipboard_helper_for(SessionKind::X11OrOther, "GNOME", true),
            "xclip"
        );
        let missing =
            runtime_diagnostics_with(SessionKind::Wayland, "xclip", |c| c != "xclip", &Ok(()));
        assert!(!missing.clipboard.available);
        assert_eq!(missing.clipboard.missing_commands, vec!["xclip"]);
        let ready =
            runtime_diagnostics_with(SessionKind::Wayland, "xclip", |c| c != "wl-copy", &Ok(()));
        assert!(ready.clipboard.available);
        assert_eq!(ready.clipboard.required_commands, vec!["xclip"]);
        assert!(ready.type_simulation.required_commands.is_empty());
    }

    #[test]
    fn both_selections_receive_the_text() {
        assert_eq!(
            copy_arguments("xclip", false),
            &["-selection", "clipboard", "-in"]
        );
        assert_eq!(
            copy_arguments("xclip", true),
            &["-selection", "primary", "-in"]
        );
        assert_eq!(copy_arguments("wl-copy", false), &["--type", TEXT_MIME]);
        assert_eq!(
            copy_arguments("wl-copy", true),
            &["--primary", "--type", TEXT_MIME]
        );
    }

    #[test]
    fn structured_outcome_serialization_is_stable() {
        let error = InsertionError::uncertain("partial delivery");
        let json = serde_json::to_value(error).unwrap();
        assert_eq!(json["outcome"], "uncertain");
        assert_eq!(json["clipboardChanged"], false);
    }

    #[test]
    fn helper_spawn_failure_and_failed_exit_have_different_outcomes() {
        let mut missing = process_runner::command("/definitely-missing-voco-test-helper");
        assert_eq!(
            run_helper(&mut missing, None, Duration::from_secs(1))
                .unwrap_err()
                .outcome,
            DeliveryOutcome::NoMutation
        );
        let mut failed = process_runner::command("/bin/sh");
        failed.args(["-c", "exit 3"]);
        assert_eq!(
            run_helper(&mut failed, None, Duration::from_secs(1))
                .unwrap_err()
                .outcome,
            DeliveryOutcome::Uncertain
        );
    }

    #[test]
    fn hung_helper_and_blocked_stdin_are_bounded_and_uncertain() {
        let started = std::time::Instant::now();
        let mut command = process_runner::command("/bin/sh");
        command.args(["-c", "sleep 30"]);
        let error = run_helper(
            &mut command,
            Some(&vec![b'x'; 1024 * 1024]),
            Duration::from_millis(50),
        )
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
        assert!(started.elapsed() < Duration::from_secs(2));
    }

    #[test]
    fn a_refusal_just_before_keys_stays_no_mutation() {
        let directory = scratch_directory("clipboard-refusal");
        let (clipboard, primary) = (directory.join("clipboard"), directory.join("primary"));
        let refused = clipboard_transaction(
            "intended transcript\n",
            &mut copy_to(&clipboard),
            &mut copy_to(&primary),
            || Err(InsertionError::no_mutation("The screen is locked.")),
            || panic!("no key may follow a refusal"),
        )
        .unwrap_err();
        // Nothing was typed, so the text stays for the next try, but the copy
        // already replaced the clipboard.
        assert_eq!(refused.outcome, DeliveryOutcome::NoMutation);
        assert!(refused.clipboard_changed);
        assert_eq!(refused.message, "The screen is locked.");
        std::fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn clipboard_transaction_never_restores_over_a_new_copy() {
        let directory = scratch_directory("clipboard-test");
        let clipboard = directory.join("clipboard");
        let primary = directory.join("primary");
        let consumed = directory.join("consumed");
        std::fs::write(&clipboard, b"old text").unwrap();
        let mut paste = process_runner::command("/bin/sh");
        paste
            .args([
                "-c",
                "sleep 0.05; cp \"$1\" \"$2\"; printf 'new user copy' > \"$1\"",
                "paste",
            ])
            .arg(&clipboard)
            .arg(&consumed);
        clipboard_transaction(
            "intended transcript\n",
            &mut copy_to(&clipboard),
            &mut copy_to(&primary),
            || Ok(()),
            || run_helper(&mut paste, None, Duration::from_secs(5)),
        )
        .unwrap();
        assert_eq!(std::fs::read(&consumed).unwrap(), b"intended transcript\n");
        assert_eq!(std::fs::read(&primary).unwrap(), b"intended transcript\n");
        assert_eq!(std::fs::read(&clipboard).unwrap(), b"new user copy");
        std::fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn missing_primary_selection_does_not_block_the_paste() {
        let directory = scratch_directory("primary-test");
        let clipboard = directory.join("clipboard");
        let consumed = directory.join("consumed");
        let mut paste = process_runner::command("/bin/sh");
        paste
            .args(["-c", "cp \"$1\" \"$2\"", "paste"])
            .arg(&clipboard)
            .arg(&consumed);
        let result = clipboard_transaction(
            "Synthetic phrase.",
            &mut copy_to(&clipboard),
            &mut process_runner::command("/definitely-missing-voco-test-helper"),
            || Ok(()),
            || run_helper(&mut paste, None, Duration::from_secs(5)),
        );
        let delivered = std::fs::read(&consumed);
        std::fs::remove_dir_all(directory).unwrap();
        result.unwrap();
        assert_eq!(delivered.unwrap(), b"Synthetic phrase.");
    }

    #[test]
    fn held_modifiers_after_copy_block_keyboard_dispatch() {
        let directory = scratch_directory("before-paste-test");
        let clipboard = directory.join("clipboard");
        let consumed = directory.join("wrong-chord");
        let mut paste = process_runner::command("/bin/sh");
        paste
            .args(["-c", "cp \"$1\" \"$2\"", "paste"])
            .arg(&clipboard)
            .arg(&consumed);
        let result = clipboard_transaction(
            "Synthetic phrase.",
            &mut copy_to(&clipboard),
            &mut copy_to(&directory.join("primary")),
            || {
                assert_eq!(std::fs::read(&clipboard).unwrap(), b"Synthetic phrase.");
                wait_for_modifier_release(Duration::ZERO, || Some(true)).map(|_| ())
            },
            || run_helper(&mut paste, None, Duration::from_secs(5)),
        );
        let keyboard_was_dispatched = consumed.exists();
        std::fs::remove_dir_all(directory).unwrap();
        let error = result.unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(error.clipboard_changed);
        assert!(!keyboard_was_dispatched);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_companion_that_sent_no_insert_keeps_the_text_pending() {
        use crate::panel::CompanionPasteError;
        // A refusal, or a request the companion never took: no Insert went
        // out, so the paste after the copy is no-mutation, not uncertain (#354).
        let error = paste_transaction(
            || Ok(()),
            || Ok(()),
            || {
                Err(companion_failure(CompanionPasteError::NoMutation(
                    "Keyboard modifiers are held; no paste keys were sent.".into(),
                )))
            },
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(error.clipboard_changed && error.held_back);
        assert_eq!(
            error.message,
            "Keyboard modifiers are held; no paste keys were sent."
        );
        // A gesture that may have typed stays uncertain.
        let error = paste_transaction(
            || Ok(()),
            || Ok(()),
            || {
                Err(companion_failure(CompanionPasteError::Uncertain(
                    "The GNOME panel's paste may not have finished.".into(),
                )))
            },
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
    }

    #[test]
    fn keys_held_back_after_the_copy_keep_the_text_pending() {
        // A keyboard that saw a modifier go down under its Shift sent no
        // Insert: nothing typed, the clipboard changed, and no "uncertain".
        let error = paste_transaction(
            || Ok(()),
            || Ok(()),
            || {
                Err(InsertionError {
                    held_back: true,
                    ..InsertionError::no_mutation("A modifier key went down.")
                })
            },
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(error.clipboard_changed);
        assert_eq!(error.message, "A modifier key went down.");
        // Any other failure at the keys stays uncertain, whatever it claims.
        let error = paste_transaction(
            || Ok(()),
            || Ok(()),
            || Err(InsertionError::no_mutation("The keyboard refused.")),
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
    }

    #[test]
    fn failed_paste_after_copy_is_uncertain_even_if_paste_never_spawned() {
        let mut clipboard = process_runner::command("/bin/cat");
        let mut primary = process_runner::command("/bin/cat");
        let mut paste = process_runner::command("/definitely-missing-voco-test-helper");
        let error = clipboard_transaction(
            "transcript",
            &mut clipboard,
            &mut primary,
            || Ok(()),
            || run_helper(&mut paste, None, Duration::from_secs(5)),
        )
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
        assert!(error.clipboard_changed);
    }

    #[test]
    fn diagnostics_distinguish_helpers_from_verified_delivery_and_no_restore() {
        let diagnostics =
            runtime_diagnostics_with(SessionKind::Wayland, "wl-copy", |c| c == "wl-copy", &Ok(()));
        assert!(diagnostics.clipboard.available);
        assert!(diagnostics.clipboard.detail.contains("leaves it there"));
        assert!(diagnostics
            .clipboard
            .detail
            .contains("cannot verify ownership"));
        let diagnostics =
            runtime_diagnostics_with(SessionKind::X11OrOther, "xclip", |_| false, &Ok(()));
        assert!(!diagnostics.clipboard.available);
        assert_eq!(
            diagnostics.clipboard.missing_commands,
            vec!["xclip".to_string()]
        );
    }

    #[test]
    fn no_desktop_session_produces_clear_error_message() {
        let diagnostics =
            runtime_diagnostics_with(SessionKind::NoDesktop, "xclip", |_| true, &Ok(()));
        assert!(!diagnostics.clipboard.available);
        assert!(!diagnostics.type_simulation.available);
        assert_eq!(diagnostics.clipboard.detail, NO_DESKTOP_SESSION_DETAIL);
        assert_eq!(
            diagnostics.type_simulation.detail,
            NO_DESKTOP_SESSION_DETAIL
        );
        assert!(diagnostics.clipboard.required_commands.is_empty());
        assert!(diagnostics.clipboard.missing_commands.is_empty());
        assert_eq!(diagnostics.session_type, "no-desktop");
    }

    use crate::selection_owner::tests::{fake_xclip, later_xclip, signal};

    fn served_once(program: &Path) {
        // Stands in for Mutter's clipboard manager, which reads each new CLIPBOARD once.
        signal(program, Selection::Clipboard, "serve");
        let marker = program.with_file_name("clipboard.serve");
        let deadline = Instant::now() + Duration::from_secs(5);
        while marker.exists() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(1));
        }
        // The fake answers when it removes the marker; let its report arrive.
        std::thread::sleep(Duration::from_millis(20));
    }

    fn release(program: &Path) {
        for selection in [Selection::Clipboard, Selection::Primary] {
            signal(program, selection, "clear");
        }
    }

    /// Removes a stand-in's folder when the test ends, by panic too: its
    /// helpers exit once the folder is gone, so none outlives the test.
    struct Folder(std::path::PathBuf);

    impl Folder {
        fn of(program: &Path) -> Self {
            Self(program.parent().unwrap().to_path_buf())
        }
    }

    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn a_gnome_paste_ends_when_the_app_reads_it_not_after_a_fixed_settle() {
        let program = fake_xclip("observed-paste");
        let started = Instant::now();
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "Synthetic phrase.",
            || {
                served_once(&program);
                Ok(())
            },
            || {
                // The app reads the paste 10 ms after the Insert press.
                let inserted = Instant::now();
                let app = program.clone();
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_millis(10));
                    signal(&app, Selection::Clipboard, "serve");
                });
                Ok(Some(inserted))
            },
        )
        .unwrap();
        let elapsed = started.elapsed();
        let PasteRead::Read(read) = read else {
            panic!("expected the app's read, got {read:?}")
        };
        assert_eq!(read.selection, Selection::Clipboard);
        assert!(read.after >= Duration::from_millis(10));
        assert!(elapsed < READ_TIMEOUT, "{elapsed:?}");
        assert_eq!(
            settle(settle_from(Some(PasteRead::Read(read)), None).as_ref()),
            0
        );
        assert_eq!(
            std::fs::read(program.with_file_name("primary.text")).unwrap(),
            b"Synthetic phrase."
        );
        release(&program);
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    #[test]
    fn without_mutters_read_before_the_keys_the_next_copy_waits_the_settle() {
        let program = fake_xclip("unobserved-paste");
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || Ok(()),
            || {
                // Only one read, after the Insert press: it may be the clipboard manager's.
                let inserted = Instant::now();
                signal(&program, Selection::Clipboard, "serve");
                Ok(Some(inserted))
            },
        )
        .unwrap();
        assert_eq!(read, PasteRead::Unobserved);
        let started = Instant::now();
        settle(settle_from(Some(read), None).as_ref());
        assert!(started.elapsed() >= PASTE_SETTLE);
        release(&program);
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    #[test]
    fn a_gnome_paste_through_an_xclip_that_counts_format_queries_keeps_the_settle() {
        // Fedora's xclip: it never names request 1 and counts TARGETS queries.
        let program = later_xclip("later-xclip-paste");
        let _folder = Folder::of(&program);
        let started = Instant::now();
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "Synthetic phrase.",
            || {
                // Mutter asks the new CLIPBOARD which formats it has.
                signal(&program, Selection::Clipboard, "query");
                Ok(())
            },
            || {
                // The app asks for the formats, then reads, after the Insert press.
                let inserted = Instant::now();
                signal(&program, Selection::Clipboard, "query");
                signal(&program, Selection::Clipboard, "serve");
                Ok(Some(inserted))
            },
        )
        .unwrap();
        let elapsed = started.elapsed();
        assert_eq!(read, PasteRead::Unobserved);
        // Both helpers owned at once, and nothing waited for a read.
        assert!(elapsed < READ_TIMEOUT, "{elapsed:?}");
        assert_eq!(
            std::fs::read(program.with_file_name("clipboard.text")).unwrap(),
            b"Synthetic phrase."
        );
        let started = Instant::now();
        settle(settle_from(Some(read), None).as_ref());
        assert!(started.elapsed() >= PASTE_SETTLE - Duration::from_millis(5));
        release(&program);
    }

    #[test]
    fn a_gnome_paste_nobody_reads_ends_at_the_read_timeout() {
        let program = fake_xclip("unread-paste");
        let started = Instant::now();
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || {
                served_once(&program);
                Ok(())
            },
            || Ok(Some(Instant::now())),
        )
        .unwrap();
        assert_eq!(read, PasteRead::None);
        assert_eq!(read.label(), "none");
        assert!(started.elapsed() >= READ_TIMEOUT);
        assert!(settle_from(Some(read), None).is_none());
        release(&program);
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    #[test]
    fn gnome_copy_failures_keep_their_outcomes() {
        let program = fake_xclip("failed-copy");
        signal(&program, Selection::Clipboard, "fail");
        let error = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || panic!("no checks may follow a failed copy"),
            || panic!("no key may follow a failed copy"),
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
        assert!(error.clipboard_changed);
        let error = observed_transaction(
            "/definitely-missing-voco-test-helper",
            "text",
            || panic!("no checks may follow a failed copy"),
            || panic!("no key may follow a failed copy"),
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(!error.clipboard_changed);
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    #[test]
    fn a_read_before_the_insert_press_never_ends_the_paste() {
        let program = fake_xclip("pre-insert-read");
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || {
                served_once(&program);
                Ok(())
            },
            || {
                // Another program reads while a young keyboard waits before
                // Shift, and in the gap between Shift and Insert. Neither read
                // can be the app's paste.
                served_once(&program);
                served_once(&program);
                Ok(Some(Instant::now()))
            },
        )
        .unwrap();
        assert_eq!(read, PasteRead::None);
        release(&program);
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    #[test]
    fn keys_that_report_no_insert_press_leave_the_read_unobserved() {
        let program = fake_xclip("no-insert-instant");
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || {
                served_once(&program);
                Ok(())
            },
            || {
                signal(&program, Selection::Clipboard, "serve");
                Ok(None)
            },
        )
        .unwrap();
        assert_eq!(read, PasteRead::Unobserved);
        release(&program);
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    #[test]
    fn the_keys_wait_for_mutters_late_read_of_the_new_clipboard() {
        let program = fake_xclip("late-mutter-read");
        let _folder = Folder::of(&program);
        let copied = program.with_file_name("clipboard.text");
        // Under load Mutter reads the new CLIPBOARD 40 ms after the copy: an
        // app reading before then would get the previous phrase.
        let mutter = {
            let program = program.clone();
            std::thread::spawn(move || {
                let deadline = Instant::now() + Duration::from_secs(5);
                while !copied.exists() && Instant::now() < deadline {
                    std::thread::sleep(Duration::from_millis(1));
                }
                std::thread::sleep(Duration::from_millis(40));
                signal(&program, Selection::Clipboard, "serve");
            })
        };
        let app = std::sync::Mutex::new(None);
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || Ok(()),
            || {
                // The app reads 10 ms after the Insert press.
                let inserted = Instant::now();
                let program = program.clone();
                *app.lock().unwrap() = Some(std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_millis(10));
                    signal(&program, Selection::Clipboard, "serve");
                }));
                Ok(Some(inserted))
            },
        )
        .unwrap();
        mutter.join().unwrap();
        if let Some(app) = app.lock().unwrap().take() {
            app.join().unwrap();
        }
        // Mutter's read came before the keys, so the app's read counts.
        let PasteRead::Read(read) = read else {
            panic!("the keys went before Mutter's read: {read:?}")
        };
        assert_eq!(read.selection, Selection::Clipboard);
        release(&program);
    }

    #[test]
    fn primary_is_copied_before_clipboard() {
        let program = fake_xclip("primary-first");
        let _folder = Folder::of(&program);
        observed_transaction(
            program.to_str().unwrap(),
            "text",
            || Ok(()),
            || Ok(Some(Instant::now())),
        )
        .unwrap();
        assert_eq!(
            std::fs::read_to_string(program.with_file_name("order")).unwrap(),
            "primary\nclipboard\n"
        );
        release(&program);
    }

    #[test]
    fn a_clipboard_helper_that_never_starts_says_whether_primary_changed() {
        let error = owner_error(OwnerError::Spawn("No helper.".into()), true);
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(error.clipboard_changed);
        assert!(error
            .message
            .contains("primary selection already holds the text"));
        let error = owner_error(OwnerError::Spawn("No helper.".into()), false);
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(!error.clipboard_changed);
        assert!(!error.message.contains("primary"));
        let error = owner_error(OwnerError::Failed("Exited.".into()), false);
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
        assert!(error.clipboard_changed);
        // The whole copy: PRIMARY takes the text, then CLIPBOARD's helper can't start.
        let program = fake_xclip("clipboard-spawn");
        let _folder = Folder::of(&program);
        signal(&program, Selection::Primary, "unexec");
        let error = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || panic!("no checks may follow a failed copy"),
            || panic!("no key may follow a failed copy"),
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(error.clipboard_changed);
        assert!(error
            .message
            .contains("primary selection already holds the text"));
        release(&program);
    }

    #[test]
    fn xclip_tells_the_apps_read_on_gnome_and_only_shows_reads_on_x11() {
        assert_eq!(reads_for(SessionKind::Wayland, "xclip"), Reads::Told);
        assert_eq!(reads_for(SessionKind::Wayland, "wl-copy"), Reads::Unseen);
        assert_eq!(reads_for(SessionKind::X11OrOther, "xclip"), Reads::Seen);
        assert_eq!(PasteRead::Unobserved.label(), "unobserved");
        assert_eq!(PasteRead::None.after_ms(), None);
    }

    #[test]
    fn the_next_copy_waits_until_a_slow_app_has_read_vocos_own_clipboard() {
        let keys_started = Instant::now();
        let held = || {
            let asked = crate::wayland_clipboard::Asked::default();
            let unread = settle_from(
                Some(PasteRead::Unobserved),
                Some((Holder::Own(asked.clone()), keys_started)),
            );
            (asked, unread)
        };
        let (asked, unread) = held();
        let slow = PASTE_SETTLE + Duration::from_millis(200);
        let app = std::thread::spawn(move || {
            std::thread::sleep(slow);
            asked.note();
        });
        settle(unread.as_ref());
        assert!(
            keys_started.elapsed() >= slow,
            "replaced before it was read"
        );
        app.join().unwrap();
        // Nor for one that another program has taken the clipboard from: a
        // clipboard manager then answers the app, and VOCO never hears.
        let (asked, unread) = held();
        asked.lost();
        let began = Instant::now();
        settle(unread.as_ref());
        assert!(began.elapsed() < PASTE_SETTLE * 2);
        // A paste nobody takes holds up the next one no longer than that.
        settle(held().1.as_ref());
        assert!(keys_started.elapsed() < LATE_READ + Duration::from_secs(1));
    }

    /// An X11 paste of `text` through the stand-in, whose keys do `keys`.
    fn x11_paste(program: &Path, keys: impl FnOnce()) -> Option<Unread> {
        let (_, _, (helpers, keys_started)) = seen_transaction(
            program.to_str().unwrap(),
            "Synthetic phrase.",
            || Ok(()),
            || {
                keys();
                Ok(())
            },
        )
        .unwrap();
        settle_from(
            Some(PasteRead::Unobserved),
            Some((Holder::Helpers(helpers), keys_started)),
        )
    }

    #[test]
    fn the_next_x11_copy_waits_for_an_app_that_reads_late() {
        let program = fake_xclip("x11-late-read");
        let _folder = Folder::of(&program);
        let unread = x11_paste(&program, || {});
        assert_eq!(
            std::fs::read_to_string(program.with_file_name("order")).unwrap(),
            "clipboard\nprimary\n",
            "CLIPBOARD is copied first on X11"
        );
        // The app reads 180 ms after the keys, later than the fixed settle.
        let app = program.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(180));
            signal(&app, Selection::Clipboard, "serve");
        });
        let started = Instant::now();
        let waited = settle(unread.as_ref());
        let elapsed = started.elapsed();
        assert!(elapsed >= Duration::from_millis(175), "{elapsed:?}");
        assert!(elapsed < READ_TIMEOUT, "{elapsed:?}");
        assert!(waited >= 175, "{waited}");
        release(&program);
    }

    #[test]
    fn an_x11_read_never_shortens_the_settle() {
        let program = fake_xclip("x11-early-read");
        let _folder = Folder::of(&program);
        // A terminal reads PRIMARY as soon as the keys arrive.
        let unread = x11_paste(&program, || signal(&program, Selection::Primary, "serve"));
        let started = Instant::now();
        settle(unread.as_ref());
        let elapsed = started.elapsed();
        assert!(
            elapsed >= PASTE_SETTLE - Duration::from_millis(5),
            "{elapsed:?}"
        );
        assert!(elapsed < Duration::from_millis(250), "{elapsed:?}");
        release(&program);
    }

    #[test]
    fn an_x11_copy_after_an_xclip_that_counts_format_queries_waits_only_the_settle() {
        let program = later_xclip("x11-later-xclip");
        let _folder = Folder::of(&program);
        // Its answers can't tell a read, so nothing is left to wait for after
        // the settle, whatever it answered.
        let unread = x11_paste(&program, || signal(&program, Selection::Clipboard, "query"));
        let started = Instant::now();
        settle(unread.as_ref());
        let elapsed = started.elapsed();
        assert!(
            elapsed >= PASTE_SETTLE - Duration::from_millis(5),
            "{elapsed:?}"
        );
        assert!(elapsed < Duration::from_millis(250), "{elapsed:?}");
        release(&program);
    }

    #[test]
    fn an_x11_paste_nobody_reads_holds_the_next_copy_for_the_read_timeout() {
        let program = fake_xclip("x11-unread");
        let _folder = Folder::of(&program);
        // A clipboard manager's read before the keys isn't the app's paste.
        let unread = {
            let (_, _, (helpers, keys_started)) = seen_transaction(
                program.to_str().unwrap(),
                "text",
                || {
                    served_once(&program);
                    Ok(())
                },
                || Ok(()),
            )
            .unwrap();
            settle_from(
                Some(PasteRead::Unobserved),
                Some((Holder::Helpers(helpers), keys_started)),
            )
        };
        let (_, keys_started) = unread.as_ref().unwrap().held.as_ref().unwrap();
        let keys_started = *keys_started;
        settle(unread.as_ref());
        let since_keys = keys_started.elapsed();
        assert!(since_keys >= READ_TIMEOUT, "{since_keys:?}");
        assert!(
            since_keys < READ_TIMEOUT + Duration::from_millis(150),
            "{since_keys:?}"
        );
        release(&program);
    }

    #[test]
    fn x11_helpers_that_lost_the_selection_hold_back_nothing() {
        let program = fake_xclip("x11-replaced");
        let _folder = Folder::of(&program);
        let unread = x11_paste(&program, || {});
        // Another program copies: both helpers lose their selection and exit.
        release(&program);
        let started = Instant::now();
        settle(unread.as_ref());
        let elapsed = started.elapsed();
        assert!(elapsed < Duration::from_millis(250), "{elapsed:?}");
    }

    #[test]
    fn an_x11_clipboard_helper_that_never_starts_is_no_mutation() {
        let error = seen_transaction(
            "/nonexistent/voco-test-xclip",
            "text",
            || panic!("no checks run after a failed copy"),
            || panic!("no keys are sent after a failed copy"),
        )
        .err()
        .unwrap();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(!error.clipboard_changed);
    }

    /// Application-delivery fixtures run this production paste against real
    /// applications on a private display; it replaces the clipboard there.
    #[test]
    #[ignore = "Explicit fixture text and a private desktop session are required"]
    fn paste_fixture_text_into_the_focused_application() {
        let text = std::env::var("VOCO_FIXTURE_PASTE_TEXT").expect("explicit fixture text");
        assert!(
            !Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        // VOCO_FIXTURE_PANEL=1: the session's GNOME companion types the keys.
        let companion = std::env::var_os("VOCO_FIXTURE_PANEL").is_some();
        #[cfg(target_os = "linux")]
        if companion {
            crate::panel::serve_for_fixture(Duration::from_secs(10)).unwrap();
            // What the snap's `voco --check-desktop-input` asks the running VOCO.
            assert_eq!(crate::panel::ask_running_voco(), Some(true));
        }
        let result = desktop_paste(&text).unwrap();
        assert_eq!(result.outcome, "dispatched");
        if companion {
            assert_eq!(result.paste_metrics.paste_keys, "companion");
        }
    }

    /// Pastes VOCO_FIXTURE_PASTE_PIECES, split at `|`, one right after another as
    /// a fast speaker's words come, and then keeps VOCO running so many
    /// milliseconds: what a clipboard VOCO holds itself serves until it quits.
    #[test]
    #[cfg(target_os = "linux")]
    #[ignore = "Explicit fixture text and a private desktop session are required"]
    fn paste_pieces_into_the_focused_application() {
        let pieces = std::env::var("VOCO_FIXTURE_PASTE_PIECES").expect("explicit fixture text");
        assert!(
            !Path::new("/dev/input").exists() || std::env::var_os("VOCO_THROWAWAY_LOGIN").is_some(),
            "Run only in a private desktop namespace or on a machine to throw away"
        );
        let stay = std::env::var("VOCO_FIXTURE_STAY_MS").map_or(0, |ms| ms.parse().unwrap());
        let mut took = Vec::new();
        for piece in pieces.split('|') {
            let began = Instant::now();
            let result = desktop_paste(piece).map(|result| result.outcome);
            took.push(serde_json::json!([
                elapsed_ms(began),
                format!("{result:?}")
            ]));
        }
        println!("VOCO_PASTED {}", serde_json::json!(took));
        std::io::Write::flush(&mut std::io::stdout()).unwrap();
        std::thread::sleep(Duration::from_millis(stay));
        // As VOCO does when it quits.
        #[cfg(target_os = "linux")]
        leave_the_clipboard();
    }
}
