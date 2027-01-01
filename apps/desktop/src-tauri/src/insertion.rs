use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use crate::key_filters::KeyFilters;
use crate::process_runner;
use crate::selection_owner::{OwnerError, Selection, SelectionOwners, SelectionRead};

// One clipboard transaction at a time, with what the next one must know.
static DELIVERY: Mutex<Delivery> = Mutex::new(Delivery {
    last: None,
    dictation: None,
    app_reads: AppReads::Unseen,
    shell_kept: false,
    no_app_kept: false,
    keyboard_kept: false,
    readers: Readers::UNKNOWN,
    menu_kept: false,
});
const PASTE_SETTLE: Duration = Duration::from_millis(150);
// How long a GNOME paste waits after its keys for the app to read the
// selection, and the longest an X11 copy waits for a read of the paste before it.
const READ_TIMEOUT: Duration = Duration::from_millis(300);
// How long a GNOME paste waits before its keys for Mutter's read of the new
// CLIPBOARD, which shows the X server has made the copy current.
const MUTTER_READ_WAIT: Duration = Duration::from_millis(100);
// How often GNOME's or Cinnamon's compositor reads each new CLIPBOARD by itself.
const COMPOSITOR_READS: usize = 1;
// The longest VOCO waits before its keys for the programs that read each copy by
// themselves, on X11 and where it holds the copy on Wayland (Readers), and how
// long it looks for one at a dictation's first paste. They read within a few
// milliseconds, Mutter on X11 within about 35.
const READERS_WAIT: Duration = Duration::from_millis(100);
const READERS_LOOK: Duration = Duration::from_millis(50);
// How long after its keys VOCO waits for an app to read a paste of the same
// dictation before it copies the next one (hold). A busy app reads a paste only
// once it gets to the keys, and by then the clipboard must still hold that text.
const UNREAD_WAIT: Duration = Duration::from_secs(3);
// How long a paste waits while GNOME Shell itself has the keyboard, or no app
// has it, before VOCO says that it waits (wait_for_shell, wait_for_app). A look
// into a menu needs no notice, nor does a window that closes before the next.
const SHELL_WAIT: Duration = Duration::from_secs(3);
// How often one paste copies its text: again after another program took a
// selection between the copy and the keys. A program that takes over every
// copy, as some clipboard managers do, holds the same text, so after the second
// copy the keys go out all the same.
const COPIES: u32 = 2;
// The longest an X11 paste waits before its keys for the X server to have both
// selections' new owners, which it says itself.
const X11_OWNER_WAIT: Duration = Duration::from_millis(500);
// How long after its keys VOCO waits for the app's read on X11 or XWayland before it
// wakes the app to take the text (wake_reader). A busy app is woken later (hold).
const WAKE_WAIT: Duration = Duration::from_millis(60);
const NO_APP: &str = "No app you can see has the keyboard, so VOCO sent no words.";
const HELPER_TIMEOUT: Duration = Duration::from_secs(5);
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
    /// For held modifiers, for Bounce Keys, for GNOME Shell while it had the
    /// keyboard itself and, on X11, for a program that had it.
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
    let started = Instant::now();
    let dictation = correlation.map(|paste| paste.session.as_str());
    let result = paste(text, dictation).map_err(|error| {
        log_failed_paste(crate::confinement::is_snap(), dictation, &error.message);
        InsertionError {
            updated: crate::confinement::replaced(),
            ..error
        }
    });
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

/// The dictation whose failed paste the log last named, and the reason.
static LOGGED_FAILURE: Mutex<(String, String)> = Mutex::new((String::new(), String::new()));

/// A paste that fails with nothing typed is tried again in silence, and what a
/// snap may do can change under it. So the snap's log names the reason, which
/// never holds dictated words: once for each dictation, or as the reason changes.
fn log_failed_paste(confined: bool, dictation: Option<&str>, reason: &str) -> bool {
    let failure = (dictation.unwrap_or_default().to_owned(), reason.to_owned());
    let mut logged = LOGGED_FAILURE
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    if !confined || *logged == failure {
        return false;
    }
    log::warn!("A paste failed: {reason}");
    *logged = failure;
    true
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
    /// Why the paste sent no Insert after all: the text stays pending, as after
    /// a wait for a modifier.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub held_back: Option<HeldBack>,
    /// snapd updated the snap under this process (confinement::replaced): no
    /// later paste is likely to work either.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub updated: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum HeldBack {
    /// Another program took a selection after VOCO's copy.
    Replaced,
    /// No app has read the paste before, and a busy one still may.
    Unread,
    /// GNOME Shell has the keyboard itself, for a menu, a dialog or the overview.
    Shell,
    /// On X11 no app's window has the keyboard, as with none open.
    NoApp,
    /// On X11 an open menu of an app, a panel or the window manager gets the keys.
    Menu,
}

impl InsertionError {
    pub fn rejected(message: impl Into<String>) -> Self {
        Self {
            outcome: DeliveryOutcome::Rejected,
            message: message.into(),
            clipboard_changed: false,
            held_back: None,
            updated: false,
        }
    }

    fn no_mutation(message: impl Into<String>) -> Self {
        Self {
            outcome: DeliveryOutcome::NoMutation,
            message: message.into(),
            clipboard_changed: false,
            held_back: None,
            updated: false,
        }
    }

    fn uncertain(message: impl Into<String>) -> Self {
        Self {
            outcome: DeliveryOutcome::Uncertain,
            message: message.into(),
            clipboard_changed: false,
            held_back: None,
            updated: false,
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
    /// Only a restart helps: snapd updated the snap under this process.
    pub updated: bool,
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
    // An updated snap's old process starts nothing: it couldn't save the typing
    // permission GNOME would hand it, and the new one would have to ask again.
    if crate::confinement::replaced() {
        return DesktopInputStatus {
            available: false,
            detail: crate::confinement::REPLACED_DETAIL.into(),
            setup_area: None,
            shortcut_waits_for: None,
        };
    }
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
        updated: input.detail == crate::confinement::REPLACED_DETAIL,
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

struct Delivery {
    /// The latest paste whose keys went out while VOCO doesn't know that the
    /// app has read it: the next copy first waits for it (settle, hold), so it
    /// can't replace the clipboard before a slow app reads it. On GNOME the
    /// helpers report the app's read (selection_owner.rs), and the next copy
    /// follows it at once.
    last: Option<Unread>,
    /// The dictation `app_reads` is about, by its stream's session.
    dictation: Option<String>,
    app_reads: AppReads,
    /// GNOME Shell kept the keyboard for as long as VOCO waits for it.
    shell_kept: bool,
    /// The same for a wait for an app (wait_for_app).
    no_app_kept: bool,
    /// On X11, a program kept the keyboard for as long as VOCO waits for it.
    keyboard_kept: bool,
    /// The programs that read copies by themselves, on X11 and where VOCO holds
    /// the copy.
    readers: Readers,
    /// On X11, a menu that did nothing with a paste stayed open for as long.
    menu_kept: bool,
}

/// The programs that read each new copy by themselves, on X11 and where VOCO
/// holds the copy on Wayland (wayland_selection.rs): clipboard managers, and an
/// app that looks at each copy or passes it on. VOCO gives them time before its
/// keys, as it gives Mutter's clipboard manager on GNOME Wayland, so the next read
/// is the app's.
#[derive(Debug, Clone, Copy)]
struct Readers {
    /// How often the desktop's own clipboard manager reads a copy
    /// (desktop_reads). It runs whatever the person does.
    desktop: usize,
    /// The most reads a copy of this dictation had before its keys, or `None`
    /// before its first copy.
    early: Option<usize>,
}

impl Readers {
    const UNKNOWN: Self = Self {
        desktop: 0,
        early: None,
    };

    /// Waits until each has read a new copy. A dictation's first copy shows how
    /// often they read: all that READERS_LOOK sees, as one may read more than once.
    fn wait(&self, copied: &SelectionOwners) {
        let copied_at = Instant::now();
        if self.early.is_none() {
            std::thread::sleep(READERS_LOOK);
        }
        copied.wait_reads(
            self.early.unwrap_or(self.desktop),
            READERS_WAIT.saturating_sub(copied_at.elapsed()),
        );
    }

    /// Takes in how often a paste's copy was read before its keys.
    fn learn(&mut self, paste: &Held) {
        let early = paste.owners.reads_by(paste.keys);
        self.early = self.early.max(Some(early));
    }
}

/// Whether the app a dictation goes to reads its pastes besides a program that
/// reads every copy by itself, whose reads hide whether the app has read one.
/// Seen by a paste that was read both before its keys and after them.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum AppReads {
    Unseen,
    Seen,
    /// It stopped: VOCO waited for it once and doesn't again.
    Stopped,
}

/// A paste whose keys went out, and whose read by the app VOCO doesn't know of.
struct Unread {
    /// The earliest that the next copy may replace its text.
    ready: Instant,
    /// The helpers that hold its text, where they tell of reads.
    held: Option<Held>,
    /// The stream session of the dictation it belongs to.
    dictation: Option<String>,
}

/// A paste's helpers, which report each read, though not whose.
struct Held {
    text: String,
    owners: SelectionOwners,
    /// When its keys were started: the app can only have read it after that.
    keys: Instant,
    /// By when an app that isn't busy has read it.
    due: Instant,
    /// How many reads the desktop itself makes of each copy, whatever runs.
    own_reads: usize,
}

/// Who has read a paste's text, as far as its helpers tell.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum TextRead {
    /// Somebody, since its keys: the app, or a program VOCO can't tell from it.
    /// Says whether a program that reads copies by itself had read it before.
    SinceKeys { again: bool },
    /// Only a program that reads copies by itself, before the keys: a clipboard
    /// manager, or an app that passes each copy on, as a remote desktop's does.
    BeforeKeys,
    /// Nobody, so no app can have it: the app is still busy, or the keys went
    /// where nothing pastes. That stays so once somebody copied something else.
    Never,
    /// The helpers can't tell, or somebody copied something else right after
    /// the keys: an app that wasn't busy pasted that then.
    Unknown,
}

/// How long after the keys an app that began to read a paste `after` them keeps
/// its text. An app may ask more than once for one paste, as GTK 3 does, first
/// for its own format and then for the text. One that starts late is busy, so it
/// gets as long from then as every app gets from the keys.
fn late_read_settle(after: Duration) -> Duration {
    if after > PASTE_SETTLE {
        after + PASTE_SETTLE
    } else {
        Duration::ZERO
    }
}

/// Once an app on X11 or XWayland has read a paste: makes sure it sees the text
/// (x11_keyboard::wake_apps), twice, as the answer can still be on its way.
fn wake_reader() {
    #[cfg(target_os = "linux")]
    for _ in 0..2 {
        std::thread::sleep(crate::virtual_keyboard::KEY_GAP);
        crate::x11_keyboard::wake_apps();
    }
}

impl Held {
    /// The first read of the text by `timeout` after its keys, once a late
    /// reader has had time for all of it.
    fn read_since_keys(&self, timeout: Duration) -> Option<SelectionRead> {
        let read = self.owners.read_after(self.keys, timeout)?;
        let settle = late_read_settle(read.after);
        if self.keys.elapsed() < settle {
            wake_reader();
        }
        std::thread::sleep(settle.saturating_sub(self.keys.elapsed()));
        Some(read)
    }

    /// Whether somebody may have the text since its keys: a program asked for it,
    /// or for its formats where xclip tells of that, or
    /// another one took a selection before an app that isn't busy had read it.
    /// For text that goes out again if not, so unlike above, doubt counts.
    fn maybe_taken(&self) -> bool {
        let replaced = self.owners.lost().is_some_and(|lost| lost < self.due);
        replaced || self.owners.asked_since(self.keys)
    }

    /// Who has read the text by `timeout` after its keys. A read since the keys
    /// ends the wait, and so does another copy, after which nobody can.
    fn read_within(&self, timeout: Duration) -> TextRead {
        // In steps, since a lost selection alone doesn't end read_after's wait.
        const STEP: Duration = Duration::from_millis(50);
        loop {
            #[cfg(target_os = "linux")]
            crate::x11_keyboard::wake_apps();
            let until = (self.keys.elapsed() + STEP).min(timeout);
            if let Some(read) = self.read_since_keys(until) {
                let again = read.earlier > self.own_reads;
                return TextRead::SinceKeys { again };
            }
            // Asked first: once a selection is lost its reads are all counted.
            let lost = self.owners.lost();
            let Some(reads) = self.owners.reads() else {
                return TextRead::Unknown;
            };
            let by_itself = reads > self.own_reads;
            if lost.is_some_and(|lost| by_itself || lost < self.due) {
                return TextRead::Unknown;
            }
            if self.keys.elapsed() >= timeout || self.owners.all_gone() {
                return if by_itself {
                    TextRead::BeforeKeys
                } else {
                    TextRead::Never
                };
            }
        }
    }

    /// Copies `text`, which has this paste's in front, while nobody has read it
    /// and a busy app may still have its keys to come. foot and kitty then paste
    /// from the copy those keys came with, and nothing once another has taken its
    /// place. So a copy that VOCO holds itself stays and gives out `text` from
    /// now on. The commands copy it to the selections that somebody else has
    /// taken, and to both where helpers hold them: an app asks X11 and GNOME for
    /// whatever is there by then.
    fn copy_over(
        &self,
        text: &str,
        (mut clipboard, mut primary): (Command, Command),
    ) -> Result<(), InsertionError> {
        let kept = self.owners.change_text(text);
        copy_selections_besides(&kept, text, &mut clipboard, &mut primary)
    }
}

fn delivery_slot() -> MutexGuard<'static, Delivery> {
    // The slot holds a timestamp, a text and helper handles; a panicked
    // delivery cannot corrupt any.
    DELIVERY
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn elapsed_ms(started: Instant) -> u64 {
    started.elapsed().as_millis() as u64
}

/// Give the previous recipient time to read the clipboard before replacing it:
/// until `ready` (settle_from), and on X11 also until a helper has answered a
/// request since those keys were started, at most READ_TIMEOUT after that, and
/// a late one has had time for the rest (late_read_settle). An app that reads
/// later would otherwise paste the next copy's text. A read only ever lengthens
/// the wait, since a clipboard manager's can't always be told from the app's.
/// Helpers that lost their selection hold nothing left to read.
fn settle(last_paste: Option<&Unread>) -> u64 {
    let Some(unread) = last_paste else {
        return 0;
    };
    let started = Instant::now();
    let wait = unread.ready.saturating_duration_since(started);
    if !wait.is_zero() {
        std::thread::sleep(wait);
    }
    if let Some(held) = &unread.held {
        held.read_since_keys(READ_TIMEOUT);
    }
    elapsed_ms(started)
}

impl Delivery {
    /// The last paste, where it belongs to `dictation` and its helpers tell of
    /// reads.
    fn last_of(&self, dictation: Option<&str>) -> Option<&Held> {
        let last = self.last.as_ref()?;
        (dictation.is_some() && last.dictation.as_deref() == dictation)
            .then_some(last.held.as_ref())
            .flatten()
    }

    /// After settle: holds the next words of `dictation` back while no app has
    /// read its last paste. A busy app still has that paste's keys to come, and
    /// pastes whatever the clipboard holds by then: with the next words there,
    /// the last ones would be lost and the next ones typed twice. So VOCO waits
    /// up to `timeout` after the keys, and then:
    /// - where nobody has read the text, it refuses the next words, which stay
    ///   pending, until somebody does. It never sends that text again, since a
    ///   busy app would paste it twice. Once somebody has copied something else
    ///   nobody can read it any more, so the words wait for Stop, which copies
    ///   them all.
    /// - where only a program that reads by itself has, the app may have it from
    ///   there, so the next words go out. VOCO waits for the app only where it
    ///   saw it read this dictation's pastes, and only once.
    fn hold(&mut self, dictation: Option<&str>, timeout: Duration) -> Result<(), InsertionError> {
        if self.dictation.as_deref() != dictation {
            self.dictation = dictation.map(str::to_owned);
            self.app_reads = AppReads::Unseen;
            self.readers = Readers::UNKNOWN;
        }
        let Some(held) = self.last_of(dictation) else {
            return Ok(());
        };
        let mut read = held.read_within(Duration::ZERO);
        if read == TextRead::Never
            || (read == TextRead::BeforeKeys && self.app_reads == AppReads::Seen)
        {
            read = held.read_within(timeout);
        }
        match (read, self.app_reads) {
            (TextRead::Never, _) => {
                return Err(InsertionError {
                    held_back: Some(HeldBack::Unread),
                    ..InsertionError::no_mutation(
                        "No app has taken VOCO's last words yet, so it sent no more.",
                    )
                })
            }
            (TextRead::SinceKeys { again: true }, AppReads::Unseen) => {
                self.app_reads = AppReads::Seen
            }
            (TextRead::BeforeKeys, AppReads::Seen) => self.app_reads = AppReads::Stopped,
            _ => {}
        }
        Ok(())
    }

    /// The last paste of `dictation`, while nobody has read its text.
    fn unread(&self, dictation: Option<&str>) -> Option<&Held> {
        self.last_of(dictation)
            .filter(|held| held.read_within(Duration::ZERO) == TextRead::Never)
    }
}

/// Paste into whichever application has keyboard focus. Shift+Insert is the
/// paste key shared by GTK, Qt, Chromium, Firefox, Electron and terminal
/// emulators. Terminals paste PRIMARY, so both selections get the same text.
/// `dictation` is the stream session the text belongs to, if any.
fn paste(text: &str, dictation: Option<&str>) -> Result<InsertionResult, InsertionError> {
    validate_text(text)?;
    let mut slot = delivery_slot();
    let delivery = &mut *slot;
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
    let settled = Instant::now();
    settle(delivery.last.as_ref());
    delivery.hold(dictation, UNREAD_WAIT)?;
    let settle_ms = elapsed_ms(settled);
    let mut told = None;
    let shell_keeps = || {
        told = gnome_keyboard();
        told.map(|who| who == GnomeKeyboard::Shell)
    };
    let mut shell_wait_ms = wait_for_shell(SHELL_WAIT, shell_keeps, &mut delivery.shell_kept)?;
    let nobody = || {
        if !wayland {
            return no_app_has_keyboard(wayland);
        }
        // GNOME's first answer is the one that ended the wait for the Shell.
        let who = told.take().or_else(gnome_keyboard)?;
        Some(who == GnomeKeyboard::Nobody)
    };
    shell_wait_ms += wait_for_app(SHELL_WAIT, nobody, &mut delivery.no_app_kept)?;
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
    let mut modifier_wait_ms = 0;
    let mut bounce_wait_ms = 0;
    let mut menu = false;
    let (keyboard_kept, menu_kept) = (&mut delivery.keyboard_kept, &mut delivery.menu_kept);
    let shell_kept = &mut delivery.shell_kept;
    let keys_free = |copied| {
        let left = |waited| MODIFIER_RELEASE_TIMEOUT.saturating_sub(Duration::from_millis(waited));
        let mut went_down = false;
        modifier_wait_ms += wait_for_modifier_release(left(modifier_wait_ms), || {
            held().inspect(|&down| went_down |= down)
        })?;
        if copied {
            bounce_wait_ms += wait_for_bounce_keys(preflight.filters.bounce, held)?;
        }
        if !wayland {
            modifier_wait_ms +=
                wait_for_keyboard(left(modifier_wait_ms), x11_keyboard_taken, keyboard_kept);
            if *keyboard_kept {
                // A menu of GNOME's can have opened since the look before the copy.
                wait_for_shell(Duration::ZERO, shell_has_keyboard, shell_kept)?;
            }
            menu = x11_menu_shows(*keyboard_kept) == Some(true);
            if !menu {
                *menu_kept = false;
            } else if *menu_kept {
                return Err(menu_has_keyboard(true));
            } else if copied {
                // A clipboard manager reads each copy by itself: by now it has,
                // and a read after the keys is a text field's.
                std::thread::sleep(PASTE_SETTLE);
            }
        }
        // Behind a locked screen keys would reach the lock screen, not the app,
        // and on Wayland they reach whichever login owns the seat. Checked
        // after the waits, just before the copy, and again before keys, on
        // every route.
        check_session(wayland)?;
        check_app(wayland)?;
        Ok(went_down)
    };
    let reads = reads_for(preflight.session, helper, vocos_copy_available);
    if matches!(reads, Reads::Own | Reads::Seen) && delivery.readers.early.is_none() {
        delivery.readers.desktop = desktop_reads(wayland);
    }
    let readers = delivery.readers;
    let result = copied_again(reads, keys_free, |before_keys, again| match reads {
        Reads::Told => observed_transaction(helper, payload, before_keys, |owners| {
            send_paste_keys(keys, Some(owners), again)
        }),
        Reads::Seen => seen_transaction(
            payload,
            readers.desktop,
            || {
                xclip_copy(helper, payload, x11_selection_owners)
                    .inspect(|owners| readers.wait(owners))
            },
            before_keys,
            |owners| send_paste_keys(keys, Some(owners), again),
        ),
        Reads::Own => seen_transaction(
            payload,
            readers.desktop,
            || vocos_copy(payload).inspect(|owners| readers.wait(owners)),
            before_keys,
            |owners| send_paste_keys(keys, Some(owners), again),
        ),
        Reads::Unseen => {
            let (mut clipboard, mut primary) = copy_commands();
            clipboard_transaction(payload, &mut clipboard, &mut primary, before_keys, || {
                send_paste_keys(keys, None, again).map(|_| ())
            })
            .map(|(clipboard_ms, keyboard_ms)| {
                (clipboard_ms, keyboard_ms, PasteRead::Unobserved, None)
            })
        }
    });
    let cinnamon = crate::is_cinnamon_desktop(&crate::current_desktop());
    let (clipboard_ms, keyboard_ms, read, held) = match result {
        Ok(observed) => observed,
        Err(error) => {
            // Without a copy the clipboard still holds the last paste's text.
            if error.clipboard_changed {
                delivery.last = settle_from(None, None, cinnamon);
            }
            return Err(error);
        }
    };
    if let (true, Some(held)) = (menu, &held) {
        let wait = SHELL_WAIT.saturating_sub(Duration::from_millis(modifier_wait_ms));
        let (taken, kept) = (delivery.keyboard_kept, &mut delivery.menu_kept);
        if !taken_from_menu(held, wait, || x11_menu_shows(taken), kept) {
            delivery.last = None;
            return Err(InsertionError {
                clipboard_changed: true,
                ..menu_has_keyboard(delivery.menu_kept)
            });
        }
    }
    if matches!(read, PasteRead::Read(read) if read.earlier > COMPOSITOR_READS)
        && delivery.app_reads == AppReads::Unseen
    {
        delivery.app_reads = AppReads::Seen;
    }
    if let (Reads::Own | Reads::Seen, Some(held)) = (reads, &held) {
        delivery.readers.learn(held);
    }
    delivery.last = settle_from(Some(read), held, cinnamon).map(|last| Unread {
        dictation: dictation.map(str::to_owned),
        ..last
    });
    Ok(InsertionResult {
        paste_metrics: PasteMetrics {
            preflight_ms,
            settle_ms,
            modifier_wait_ms: shell_wait_ms + modifier_wait_ms + bounce_wait_ms,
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
    Read(SelectionRead),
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

/// What the next copy must wait for. Once the app has read the paste, and a
/// late reader had time for all of it, or READ_TIMEOUT has passed since its
/// Insert press, nothing is left to wait for; after a failure some keys may
/// have been sent. On Cinnamon a read ends no wait: it can be a clipboard
/// history's, and an app that reads after it would paste the next copy's text,
/// losing this one. The next copy there waits as long as it would without a
/// read. `held` has a paste's helpers where VOCO didn't see them read: the next
/// copy may have more to wait for (hold).
fn settle_from(read: Option<PasteRead>, held: Option<Held>, cinnamon: bool) -> Option<Unread> {
    let ready = match read {
        Some(PasteRead::Read(read)) => {
            let least = if cinnamon {
                READ_TIMEOUT
            } else {
                Duration::ZERO
            };
            let wait = late_read_settle(read.after).max(least);
            if wait.is_zero() {
                return None;
            }
            read.inserted + wait
        }
        Some(PasteRead::None) => held.as_ref().map(|_| Instant::now())?,
        Some(PasteRead::Unobserved) | None => Instant::now() + PASTE_SETTLE,
    };
    Some(Unread {
        ready,
        held,
        dictation: None,
    })
}

/// What the clipboard helpers say about an app reading a paste.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Reads {
    /// GNOME and Cinnamon Wayland: xclip reports each request it answers. The
    /// clipboard manager of Mutter, or of Muffin, its fork, reads a new
    /// CLIPBOARD once, right after the copy, so the next read is taken for the
    /// app's. On Cinnamon it only lets Shift up (settle_from).
    Told,
    /// X11: xclip reports the same. Any program may read a copy by itself there,
    /// so VOCO looks at who does before its keys (Readers).
    Seen,
    /// KDE Plasma, Sway, Hyprland and the other Wayland compositors that let a
    /// program set the selections without a window: VOCO holds the copy itself
    /// (wayland_selection.rs), and sees as much as xclip does on X11.
    Own,
    /// wl-copy reports nothing.
    Unseen,
}

fn reads_for(
    session: SessionKind,
    helper: &str,
    vocos_copy_available: impl FnOnce() -> bool,
) -> Reads {
    match (session, helper) {
        (SessionKind::Wayland, "xclip") => Reads::Told,
        (SessionKind::X11OrOther, "xclip") => Reads::Seen,
        (SessionKind::Wayland, _) if vocos_copy_available() => Reads::Own,
        _ => Reads::Unseen,
    }
}

#[cfg(target_os = "linux")]
fn vocos_copy_available() -> bool {
    crate::wayland_selection::available()
}

#[cfg(not(target_os = "linux"))]
fn vocos_copy_available() -> bool {
    false
}

/// A copy VOCO holds itself. Where the compositor took none, wl-copy makes it,
/// which tells of no read, as where VOCO can't copy itself at all.
fn vocos_copy(text: &str) -> Result<SelectionOwners, InsertionError> {
    #[cfg(target_os = "linux")]
    match crate::wayland_selection::own(text, HELPER_TIMEOUT) {
        Ok(owners) => return Ok(owners),
        Err(error) => left_to_helpers(&error)?,
    }
    let (mut clipboard, mut primary) = copy_commands();
    copy_selections(text, &mut clipboard, &mut primary)?;
    Ok(SelectionOwners::new())
}

/// Whether wl-copy may make the copy that VOCO couldn't: not where the
/// compositor may still take VOCO's, as when wl-copy doesn't end in time.
#[cfg(target_os = "linux")]
fn left_to_helpers(error: &std::io::Error) -> Result<(), InsertionError> {
    if !crate::wayland_selection::may_still_take(error) {
        log::warn!("VOCO couldn't hold its copy itself, so wl-copy does: {error}");
        return Ok(());
    }
    log::warn!("The compositor didn't take VOCO's copy in time: {error}");
    Err(InsertionError {
        clipboard_changed: true,
        ..InsertionError::uncertain(
            "The desktop didn't take VOCO's copy in time. Automatic typing stopped.",
        )
    })
}

/// How often the desktop's own clipboard manager reads each new CLIPBOARD: once
/// on KDE Plasma (Klipper, part of its panel), and on GNOME's and Cinnamon's X11
/// (their window manager).
#[cfg(target_os = "linux")]
fn desktop_reads(wayland: bool) -> usize {
    if !wayland && crate::x11_keyboard::window_manager_reads_copies() {
        return COMPOSITOR_READS;
    }
    usize::from(crate::session_bus_name_owned("org.kde.klipper") == Some(true))
}

#[cfg(not(target_os = "linux"))]
fn desktop_reads(_wayland: bool) -> usize {
    0
}

/// As VOCO ends, gives the copy it still holds to wl-copy, which keeps it on the
/// clipboard as it does where VOCO can't copy itself. The xclip helpers outlive
/// VOCO anyway.
#[cfg(target_os = "linux")]
pub(crate) fn hand_over_copy() {
    // A compositor that no longer answers mustn't keep VOCO from ending.
    const TIMEOUT: Duration = Duration::from_millis(500);
    let Some((text, held)) = crate::wayland_selection::end() else {
        return;
    };
    let (clipboard, primary) = copy_commands();
    for (selection, mut command) in [
        (Selection::Clipboard, clipboard),
        (Selection::Primary, primary),
    ] {
        if held.contains(&selection) {
            if let Err(error) = run_helper(&mut command, Some(text.as_bytes()), TIMEOUT) {
                log::warn!(
                    "VOCO's last words left the {} selection: {error}",
                    selection.as_str()
                );
            }
        }
    }
}

/// A paste of no dictation, for the fixtures.
#[cfg(test)]
pub fn desktop_paste(text: &str) -> Result<InsertionResult, InsertionError> {
    paste(text, None)
}

/// Put undelivered dictation on the clipboard without sending keys, so the
/// person can paste it where they choose. While no app has read the last paste
/// of the same `dictation`, a busy one may still paste what the clipboard then
/// holds, so that text stays in front of this one; returns whether it does.
pub fn copy_desktop_text(text: &str, dictation: Option<&str>) -> Result<bool, InsertionError> {
    validate_text(text)?;
    let helper = desktop_clipboard_helper();
    if !command_available(helper) {
        return Err(InsertionError::no_mutation(format!(
            "Copying dictation requires {helper}."
        )));
    }
    let mut delivery = delivery_slot();
    settle(delivery.last.as_ref());
    let text = paste_text(text);
    let (mut clipboard, mut primary) = copy_commands();
    let unread = delivery.unread(dictation);
    let in_front = unread.is_some();
    match unread {
        Some(held) => held.copy_over(&(held.text.clone() + &text), (clipboard, primary))?,
        None => copy_selections(&text, &mut clipboard, &mut primary)?,
    }
    delivery.last = None;
    Ok(in_front)
}

/// Whether nobody has read the last paste of `dictation`, once VOCO has waited
/// for a busy app as it does before more words (hold): the text is in no app,
/// only on the clipboard. VOCO puts it back there if somebody copied something
/// else since. False where the helpers can't tell.
pub fn desktop_paste_unread(dictation: &str) -> bool {
    let mut delivery = delivery_slot();
    if delivery.hold(Some(dictation), UNREAD_WAIT).is_ok() {
        return false;
    }
    let replaced = delivery
        .last_of(Some(dictation))
        .filter(|held| held.owners.lost_a_selection());
    if let Some(held) = replaced {
        if let Err(error) = held.copy_over(&held.text, copy_commands()) {
            log::warn!("Could not copy the last words again: {error}");
            return false;
        }
        delivery.last = None;
    }
    true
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

/// The windows the X server has as the owners of CLIPBOARD and PRIMARY, from
/// the same connection.
#[cfg(target_os = "linux")]
fn x11_selection_owners() -> Option<[u32; 2]> {
    crate::x11_keyboard::selection_owners()
}

#[cfg(not(target_os = "linux"))]
fn x11_selection_owners() -> Option<[u32; 2]> {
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

/// With Bounce Keys on, the desktop ignores a key that goes down within `bounce`
/// after it came up: VOCO's Shift then, and the app would get a plain Insert.
/// VOCO can't tell when a Shift last came up, the person's in a shortcut or a
/// capital, or its own in the paste before. So each paste waits that long just
/// before its keys. A modifier that goes down meanwhile keeps the text for the
/// next try.
fn wait_for_bounce_keys(
    bounce: Option<Duration>,
    mut held: impl FnMut() -> Option<bool>,
) -> Result<u64, InsertionError> {
    let Some(bounce) = bounce else {
        return Ok(0);
    };
    let started = Instant::now();
    while started.elapsed() < bounce {
        wait_for_modifier_release(Duration::ZERO, &mut held)?;
        std::thread::sleep(Duration::from_millis(8));
    }
    Ok(elapsed_ms(started))
}

/// On X11 another program can have the keyboard to itself with no modifier down
/// any more: a window manager keeps it for some tens of milliseconds after Alt
/// comes up to end a switch between windows, and takes the keys sent meanwhile.
/// Waits until it is free, but no longer than `timeout`: a program such as a
/// remote desktop's keeps the keyboard for as long as it has the focus, and is
/// then where the keys belong. After such a wait `kept` stays set, and no paste
/// waits again until the keyboard has been free.
fn wait_for_keyboard(
    timeout: Duration,
    mut taken: impl FnMut() -> Option<bool>,
    kept: &mut bool,
) -> u64 {
    let started = Instant::now();
    while taken() == Some(true) {
        if *kept || started.elapsed() >= timeout {
            *kept = true;
            return elapsed_ms(started);
        }
        std::thread::sleep(Duration::from_millis(8));
    }
    *kept = false;
    elapsed_ms(started)
}

/// On X11 an open menu gets the keys too, and most do nothing with a paste: its
/// words were lost, without a word where a clipboard manager had read them. Some
/// have a text field, as a start menu's search, so the first paste goes out.
/// Where nobody takes it, its words stay pending, and so do the next ones until
/// the menu has closed: `told` is whether VOCO says that it waits.
fn menu_has_keyboard(told: bool) -> InsertionError {
    InsertionError {
        held_back: told.then_some(HeldBack::Menu),
        ..InsertionError::no_mutation("An open menu has the keyboard, and it takes no words.")
    }
}

/// Whether somebody may have taken a paste that went out with a menu on the
/// screen. An app that isn't busy has by `due`, a field's whose menu has closed
/// meanwhile too. After that VOCO waits for as long as the menu shows, at most
/// `timeout` from the keys, and says so only then (`kept`): a look into a menu
/// needs no notice.
fn taken_from_menu(
    held: &Held,
    timeout: Duration,
    mut menu_shows: impl FnMut() -> Option<bool>,
    kept: &mut bool,
) -> bool {
    while !held.maybe_taken() && Instant::now() < held.due {
        std::thread::sleep(Duration::from_millis(8));
    }
    let untaken = || {
        // A look at the screen asks about each of its windows.
        std::thread::sleep(Duration::from_millis(32));
        Some(!held.maybe_taken() && menu_shows() == Some(true))
    };
    wait_for_keyboard(timeout.saturating_sub(held.keys.elapsed()), untaken, kept);
    let taken = held.maybe_taken();
    *kept &= !taken;
    taken
}

/// While a menu, a dialog or the overview of GNOME is open, the Shell takes
/// every key itself: a paste's keys reach no app, and its words were lost. So a
/// paste waits, before its copy, until the Shell gives the keyboard back. After
/// `timeout` the words are held back instead, and stay pending; `kept` is then
/// set, and each later try looks once, without a wait, until the keyboard has been
/// with an app again. Only the GNOME companion can tell, in X11 sessions too, and
/// an unknown state doesn't block.
fn wait_for_shell(
    timeout: Duration,
    has_keyboard: impl FnMut() -> Option<bool>,
    kept: &mut bool,
) -> Result<u64, InsertionError> {
    hold_back_until(
        timeout,
        has_keyboard,
        kept,
        HeldBack::Shell,
        "A menu, dialog or overview of GNOME's has the keyboard, so VOCO sent no words.",
    )
}

/// The same while no app has the keyboard on X11: at VOCO's own hidden window,
/// which stays mapped there and gets it from a window manager, as from Mutter
/// when the window in front closes, or at no app's window, with none open
/// (window_focus.rs). On GNOME's Wayland its companion tells of the last. The
/// paste would be lost and count as typed.
fn wait_for_app(
    timeout: Duration,
    nobody: impl FnMut() -> Option<bool>,
    kept: &mut bool,
) -> Result<u64, InsertionError> {
    hold_back_until(timeout, nobody, kept, HeldBack::NoApp, NO_APP)
}

fn hold_back_until(
    timeout: Duration,
    taken: impl FnMut() -> Option<bool>,
    kept: &mut bool,
    held_back: HeldBack,
    message: &str,
) -> Result<u64, InsertionError> {
    let waited = wait_for_keyboard(timeout, taken, kept);
    if *kept {
        return Err(InsertionError {
            held_back: Some(held_back),
            ..InsertionError::no_mutation(message)
        });
    }
    Ok(waited)
}

/// Who gets the keys in GNOME's session, as its companion tells. On X11 the X
/// server knows better whether an app does: GNOME doesn't count the window of a
/// launcher that takes the keyboard for itself.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum GnomeKeyboard {
    Shell,
    Nobody,
    App,
}

#[cfg(target_os = "linux")]
fn gnome_keyboard() -> Option<GnomeKeyboard> {
    crate::panel::keyboard()
}

#[cfg(not(target_os = "linux"))]
fn gnome_keyboard() -> Option<GnomeKeyboard> {
    None
}

fn shell_has_keyboard() -> Option<bool> {
    gnome_keyboard().map(|who| who == GnomeKeyboard::Shell)
}

#[cfg(target_os = "linux")]
fn x11_keyboard_taken() -> Option<bool> {
    crate::x11_keyboard::keyboard_taken()
}

#[cfg(not(target_os = "linux"))]
fn x11_keyboard_taken() -> Option<bool> {
    None
}

#[cfg(target_os = "linux")]
fn x11_menu_shows(taken: bool) -> Option<bool> {
    crate::x11_keyboard::menu_shows(taken)
}

#[cfg(not(target_os = "linux"))]
fn x11_menu_shows(_taken: bool) -> Option<bool> {
    None
}

fn paste_text(text: &str) -> String {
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
    crate::virtual_keyboard::check_access()?;
    crate::virtual_keyboard::check_layout()
}

#[cfg(not(target_os = "linux"))]
fn virtual_keyboard_access() -> Result<(), String> {
    Err("Wayland paste keys need Linux.".into())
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

/// The check beside check_session's, for where the keyboard went since
/// wait_for_app. The next try waits for an app again.
fn check_app(wayland: bool) -> Result<(), InsertionError> {
    if no_app_has_keyboard(wayland) == Some(true) {
        return Err(InsertionError::no_mutation(NO_APP));
    }
    Ok(())
}

/// Only the X server says where the keyboard is. An open start menu can take it
/// while the focus stays at no window: its search field gets the keys.
#[cfg(target_os = "linux")]
fn no_app_has_keyboard(wayland: bool) -> Option<bool> {
    let menu = || x11_keyboard_taken() == Some(true) && x11_menu_shows(true) == Some(true);
    (!wayland).then(|| crate::window_focus::nobody_would_see_a_paste() && !menu())
}

#[cfg(not(target_os = "linux"))]
fn no_app_has_keyboard(_wayland: bool) -> Option<bool> {
    None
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
/// gesture or under its Shift, for a modifier or because the Shell had taken the
/// keyboard, or it never took the request. The text goes again.
#[cfg(target_os = "linux")]
fn companion_failure(failure: crate::panel::CompanionPasteError) -> InsertionError {
    match failure {
        crate::panel::CompanionPasteError::NoMutation(message) => {
            InsertionError::no_mutation(message)
        }
        crate::panel::CompanionPasteError::Uncertain(message) => InsertionError::uncertain(message),
    }
}

/// A Hyprland that refused both forms of the request, or was never asked, sent
/// no key: the text goes again, after a refusal through VOCO's own keyboard.
#[cfg(target_os = "linux")]
fn hyprland_failure(failure: crate::hyprland_keys::PasteError) -> InsertionError {
    match failure {
        crate::hyprland_keys::PasteError::NoMutation(message) => {
            InsertionError::no_mutation(message)
        }
        crate::hyprland_keys::PasteError::Uncertain(message) => InsertionError::uncertain(message),
    }
}

/// Runs a paste's copy and keys, and again for as long as another program took a
/// selection in between, at most COPIES times. `keys_free` waits until keys may
/// go out, told whether the copy is made, and says whether a modifier was down
/// meanwhile. `paste` gets what to do between the copy and the keys, and whether
/// another run may follow.
fn copied_again<T>(
    reads: Reads,
    mut keys_free: impl FnMut(bool) -> Result<bool, InsertionError>,
    mut paste: impl FnMut(BeforeKeys, bool) -> Result<T, InsertionError>,
) -> Result<T, InsertionError> {
    let mut copies = 1;
    loop {
        let again = copies < COPIES;
        // Before the copy too: while Control is down, the copy the person is
        // making would replace VOCO's, and the keys would paste theirs.
        keys_free(false)?;
        let mut before_keys = || {
            // wl-copy doesn't tell VOCO of a newer copy, but one made with the
            // keyboard takes a modifier.
            let maybe_replaced = keys_free(true)? && reads == Reads::Unseen;
            if maybe_replaced && again {
                return Err(replaced());
            }
            Ok(())
        };
        match paste(&mut before_keys, again) {
            Err(error) if again && error.held_back == Some(HeldBack::Replaced) => copies += 1,
            result => return result,
        }
    }
}

/// What a paste does between its copy and its keys (copied_again).
type BeforeKeys<'a> = &'a mut dyn FnMut() -> Result<(), InsertionError>;

/// VOCO copies the text again (copied_again).
fn replaced() -> InsertionError {
    InsertionError {
        held_back: Some(HeldBack::Replaced),
        ..InsertionError::no_mutation(
            "Something else was copied as VOCO typed, so it sent no paste keys.",
        )
    }
}

/// Shift+Insert through the companion, VOCO's virtual keyboard or the portal
/// on Wayland, or VOCO's X connection on X11. Returns when the Insert press
/// went out. `copied` holds the selections where its helpers tell of what
/// becomes of them; with `only_ours`, no keys go out once another program has
/// taken one, which the app would then paste.
fn send_paste_keys(
    keys: PasteKeys,
    copied: Option<&SelectionOwners>,
    only_ours: bool,
) -> Result<Option<Instant>, InsertionError> {
    let taken = || only_ours && copied.is_some_and(SelectionOwners::lost_a_selection);
    if taken() {
        return Err(replaced());
    }
    // A keyboard that reads the modifiers just before Insert looks at the
    // selections with them.
    let held_back = |message| {
        if taken() {
            replaced()
        } else {
            InsertionError::no_mutation(message)
        }
    };
    let sent = match keys {
        #[cfg(target_os = "linux")]
        PasteKeys::Companion => crate::panel::companion_paste()
            .map(Some)
            .map_err(companion_failure),
        #[cfg(target_os = "linux")]
        // The modifiers, read once more just before Insert.
        PasteKeys::Uinput => crate::virtual_keyboard::paste(
            || taken().then_some(true).or_else(modifiers_held_under_shift),
            |inserted, wait| {
                if let Some(copied) = copied {
                    copied.wait_app_read(inserted, wait);
                }
            },
        )
        .map(Some)
        .map_err(|failure| match failure {
            crate::virtual_keyboard::PasteError::HeldBack(message)
            | crate::virtual_keyboard::PasteError::NoMutation(message) => held_back(message),
            crate::virtual_keyboard::PasteError::Uncertain(message) => {
                InsertionError::uncertain(message)
            }
        }),
        #[cfg(target_os = "linux")]
        // No modifier to read: Hyprland sends the keys under Shift alone.
        PasteKeys::Hyprland => crate::hyprland_keys::paste()
            .map(Some)
            .map_err(hyprland_failure),
        #[cfg(target_os = "linux")]
        // No modifier to read here either: this keyboard has only its own.
        PasteKeys::Sway => crate::wayland_keyboard::paste()
            .map(Some)
            .map_err(|failure| match failure {
                crate::wayland_keyboard::PasteError::NoMutation(message) => held_back(message),
                crate::wayland_keyboard::PasteError::Uncertain(message) => {
                    InsertionError::uncertain(message)
                }
            }),
        #[cfg(target_os = "linux")]
        PasteKeys::Portal => {
            crate::portal_keys::paste()
                .map(Some)
                .map_err(|failure| match failure {
                    crate::portal_keys::PortalPasteError::HeldBack(message)
                    | crate::portal_keys::PortalPasteError::NoMutation(message) => {
                        held_back(message)
                    }
                    crate::portal_keys::PortalPasteError::Uncertain(message) => {
                        InsertionError::uncertain(message)
                    }
                })
        }
        #[cfg(target_os = "linux")]
        // The shortcut's grab and the X server's modifiers, read once more
        // just before Insert.
        PasteKeys::Xtest => {
            crate::x11_keyboard::paste(|| any_held(Some(taken()), x11_shortcut_held()))
                .map(Some)
                .map_err(|failure| match failure {
                    crate::x11_keyboard::PasteError::HeldBack(message)
                    | crate::x11_keyboard::PasteError::NoMutation(message) => held_back(message),
                    crate::x11_keyboard::PasteError::Uncertain(message) => {
                        InsertionError::uncertain(message)
                    }
                })
        }
        #[cfg(not(target_os = "linux"))]
        PasteKeys::Companion
        | PasteKeys::Uinput
        | PasteKeys::Hyprland
        | PasteKeys::Sway
        | PasteKeys::Portal
        | PasteKeys::Xtest => Err(InsertionError::no_mutation("Paste keys need Linux.")),
    }?;
    // On Wayland the app may run through XWayland.
    #[cfg(target_os = "linux")]
    if let Some(sent) = sent.filter(|_| keys == PasteKeys::Xtest || crate::x11_keyboard::has_apps())
    {
        if let Some(copied) = copied {
            copied.read_after(sent, WAKE_WAIT);
        }
        wake_reader();
    }
    Ok(sent)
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

pub(crate) const NO_DESKTOP_SESSION_DETAIL: &str =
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
    let bridged = crate::is_gnome_desktop(desktop) || crate::is_cinnamon_desktop(desktop);
    if matches!(session, SessionKind::Wayland) && !(bridged && has_x_display) {
        "wl-copy"
    } else {
        "xclip"
    }
}

pub fn desktop_clipboard_helper() -> &'static str {
    // GNOME and Cinnamon lack the wlroots data-control protocol. wl-copy's
    // temporary focus surface can stall under focus prevention, and takes the
    // app's focus away just before the paste keys; XWayland bridges the clipboard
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
    /// The desktop's Slow Keys and Bounce Keys, as this operation found them.
    filters: KeyFilters,
}

fn input_preflight_with(
    session: SessionKind,
    clipboard_helper: &str,
    available: impl Fn(&str) -> bool + Copy,
    probe_keyboard: impl FnOnce(SessionKind) -> Result<(), String>,
    read_filters: impl FnOnce(SessionKind) -> KeyFilters,
) -> InputPreflight {
    // Sample keyboard access once for this operation and again on the next one.
    let mut filters = KeyFilters::default();
    let keyboard = match session {
        SessionKind::Wayland | SessionKind::X11OrOther => probe_keyboard(session).and_then(|()| {
            filters = read_filters(session);
            filters.check(match session {
                // Insert goes down and up at once (x11_keyboard.rs, paster.js).
                SessionKind::X11OrOther => Duration::ZERO,
                _ if companion_asks_for_voco() == Some(true) => Duration::ZERO,
                _ => crate::key_filters::KEY_HELD,
            })
        }),
        SessionKind::NoDesktop => Ok(()),
    };
    let diagnostics = runtime_diagnostics_with(session, clipboard_helper, available, &keyboard);
    InputPreflight {
        session,
        diagnostics,
        filters,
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
        key_filters,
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

/// The desktop's Slow Keys and Bounce Keys, where VOCO can read them: on X11,
/// and on GNOME Wayland whichever keyboard types there.
#[cfg(target_os = "linux")]
fn key_filters(session: SessionKind) -> KeyFilters {
    match session {
        SessionKind::X11OrOther => crate::x11_keyboard::key_filters(),
        SessionKind::Wayland if crate::is_gnome_desktop(&crate::current_desktop()) => {
            crate::key_filters::gnome_beside(crate::screen_reader::keeps_insert)
        }
        _ => KeyFilters::default(),
    }
}

#[cfg(not(target_os = "linux"))]
fn key_filters(_session: SessionKind) -> KeyFilters {
    KeyFilters::default()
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
    copy_selections_besides(&[], text, clipboard, primary)
}

/// As copy_selections, but leaves the `kept` selections as they are.
fn copy_selections_besides(
    kept: &[Selection],
    text: &str,
    clipboard: &mut Command,
    primary: &mut Command,
) -> Result<(), InsertionError> {
    let copy = |selection, command: &mut Command| {
        if kept.contains(&selection) {
            return Ok(());
        }
        run_helper(command, Some(text.as_bytes()), Duration::from_secs(5))
    };
    copy(Selection::Clipboard, clipboard).map_err(|mut error| {
        error.clipboard_changed = error.outcome == DeliveryOutcome::Uncertain;
        error
    })?;
    if let Err(error) = copy(Selection::Primary, primary) {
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
        |_| send_keys().map(|()| None),
    )
    .map(|transaction| (transaction.clipboard_ms, transaction.keyboard_ms))
}

struct Transaction<T> {
    copied: T,
    clipboard_ms: u64,
    keyboard_ms: u64,
    keys_started: Instant,
    /// When the Insert press went out, where the keys report it.
    inserted: Option<Instant>,
}

/// The copy, then the checks just before keys, then the keys.
fn paste_transaction<T>(
    copy: impl FnOnce() -> Result<T, InsertionError>,
    before_paste: impl FnOnce() -> Result<(), InsertionError>,
    send_keys: impl FnOnce(&T) -> Result<Option<Instant>, InsertionError>,
) -> Result<Transaction<T>, InsertionError> {
    let copy_started = Instant::now();
    let copied = copy()?;
    let clipboard_ms = elapsed_ms(copy_started);
    before_paste().map_err(|mut error| {
        error.clipboard_changed = true;
        error
    })?;
    let keys_started = Instant::now();
    let inserted = send_keys(&copied).map_err(|mut error| {
        error.clipboard_changed = true;
        // A keyboard that says it sent no Insert typed nothing, whether it
        // can't type now or saw a modifier go down under its Shift: the text
        // goes again, as after the wait above.
        if error.outcome == DeliveryOutcome::NoMutation {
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
        keys_started,
        inserted,
    })
}

/// How long the copy and the keys took, what VOCO saw of the app's read, and
/// the helpers while it saw none and they can still tell of one.
type Observed = (u64, u64, PasteRead, Option<Held>);

/// The GNOME and Cinnamon paste: xclip helpers that keep both selections and
/// report what they answer, then the keys, then a wait of up to READ_TIMEOUT for
/// the app's read, the first answer after the Insert press. A read before it, during the
/// wait for a young keyboard or the gap after Shift, can't be the app's paste.
/// Mutter's clipboard manager reads each new CLIPBOARD once; until that read is
/// in, by the Insert press, another read can't be told from the app's. Without
/// the app's read it returns the helpers, for the next paste to wait on.
fn observed_transaction(
    program: &str,
    text: &str,
    before_paste: impl FnOnce() -> Result<(), InsertionError>,
    send_keys: impl FnOnce(&SelectionOwners) -> Result<Option<Instant>, InsertionError>,
) -> Result<Observed, InsertionError> {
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
            // Nothing proves PRIMARY's switch, which a terminal pastes: wait for
            // it here, before the keys, because they all go out at once.
            std::thread::sleep(crate::virtual_keyboard::KEY_GAP);
            Ok(owners)
        },
        before_paste,
        send_keys,
    )?;
    let owners = transaction.copied;
    let keys = transaction.keys_started;
    let read = match transaction.inserted {
        Some(inserted) if owners.clipboard_served_by(inserted) > 0 => owners
            .read_after(inserted, READ_TIMEOUT)
            .map_or(PasteRead::None, PasteRead::Read),
        _ => PasteRead::Unobserved,
    };
    let held = (read == PasteRead::None).then(|| Held {
        text: text.to_owned(),
        owners,
        keys,
        due: transaction.inserted.unwrap_or(keys) + READ_TIMEOUT,
        own_reads: COMPOSITOR_READS,
    });
    Ok((
        transaction.clipboard_ms,
        transaction.keyboard_ms,
        read,
        held,
    ))
}

/// An X11 copy: xclip helpers that keep both selections and report what they
/// answer, CLIPBOARD first and PRIMARY best effort as with forked helpers. It
/// ends once `owners_now`, the server's owners of the two, shows that it has the
/// new ones.
fn xclip_copy(
    program: &str,
    text: &str,
    owners_now: impl Fn() -> Option<[u32; 2]>,
) -> Result<SelectionOwners, InsertionError> {
    let before = owners_now();
    let mut owners = SelectionOwners::new();
    owners
        .own(
            program,
            Selection::Clipboard,
            text.as_bytes(),
            HELPER_TIMEOUT,
        )
        .map_err(|error| owner_error(error, false))?;
    if let Err(error) = owners.own(program, Selection::Primary, text.as_bytes(), HELPER_TIMEOUT) {
        log::warn!("Could not update the primary selection: {error}");
    }
    // A helper reports owning its selection just before its request leaves for
    // the X server, and a busy computer can stop it there. Until the server has
    // the new owner an app pastes the previous copy, and VOCO would count these
    // words as typed.
    if let Some(before) = before {
        owners.wait_switched(before, owners_now, X11_OWNER_WAIT);
    }
    Ok(owners)
}

/// The paste on X11, and on Wayland where VOCO holds its copy itself: `copy`, then
/// the keys. It returns the copy's owners with the time the keys were started; the
/// next copy waits for a read after it (settle, hold): a read before the keys
/// were started can't be the app's paste. `own_reads` is Held's.
fn seen_transaction(
    text: &str,
    own_reads: usize,
    copy: impl FnOnce() -> Result<SelectionOwners, InsertionError>,
    before_paste: impl FnOnce() -> Result<(), InsertionError>,
    send_keys: impl FnOnce(&SelectionOwners) -> Result<Option<Instant>, InsertionError>,
) -> Result<Observed, InsertionError> {
    let transaction = paste_transaction(copy, before_paste, send_keys)?;
    let keys = transaction.keys_started;
    let held = Held {
        text: text.to_owned(),
        owners: transaction.copied,
        keys,
        due: transaction.inserted.unwrap_or(keys) + READ_TIMEOUT,
        own_reads,
    };
    Ok((
        transaction.clipboard_ms,
        transaction.keyboard_ms,
        PasteRead::Unobserved,
        Some(held),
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
            held_back: None,
            updated: false,
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::{Cell, RefCell};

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
    fn an_updated_snap_is_no_unfinished_setup() {
        let status = |detail: &str| DesktopInputStatus {
            available: false,
            detail: detail.into(),
            ..paste_disabled_status()
        };
        let updated = |detail| paste_status_for(status(detail)).1.updated;
        assert!(updated(crate::confinement::REPLACED_DETAIL));
        assert!(!updated(SNAP_NEEDS_TYPING));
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
    fn with_bounce_keys_on_a_paste_waits_until_the_desktop_takes_its_shift_again() {
        const BOUNCE: Duration = Duration::from_millis(60);
        // A Shift that VOCO doesn't know of can have come up just now.
        let started = Instant::now();
        assert!(wait_for_bounce_keys(Some(BOUNCE), || Some(false)).unwrap() >= 60);
        assert!(started.elapsed() >= BOUNCE);
        // Bounce Keys off: nothing to wait for.
        let waited = wait_for_bounce_keys(None, || panic!("asked for nothing"));
        assert_eq!(waited.unwrap(), 0);
        // A modifier that goes down during the delay keeps the text.
        let reads = Cell::new(0);
        let taps = || Some(reads.replace(reads.get() + 1) == 2);
        let refused = wait_for_bounce_keys(Some(BOUNCE), taps);
        assert_eq!(refused.unwrap_err().outcome, DeliveryOutcome::NoMutation);
        assert_eq!(reads.get(), 3);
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
        let unread = |ready| Unread {
            ready,
            held: None,
            dictation: None,
        };
        assert_eq!(settle(None), 0);
        assert_eq!(settle(Some(&unread(Instant::now()))), 0);
        let started = Instant::now();
        let unobserved = settle_from(Some(PasteRead::Unobserved), None, true);
        assert!(settle(unobserved.as_ref()) >= PASTE_SETTLE.as_millis() as u64 - 1);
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

    fn no_filters(_session: SessionKind) -> KeyFilters {
        KeyFilters::default()
    }

    #[test]
    fn slow_keys_and_a_long_bounce_keys_leave_paste_unavailable_and_say_why() {
        let with = |filters| {
            input_preflight_with(
                SessionKind::X11OrOther,
                "xclip",
                |_| true,
                |_| Ok(()),
                move |_| filters,
            )
        };
        let millis = |millis| Some(Duration::from_millis(millis));
        let slow = KeyFilters {
            slow: millis(300),
            ..KeyFilters::default()
        };
        let bounce = |delay| KeyFilters {
            slow: None,
            again: None,
            bounce: millis(delay),
        };
        for (filters, named) in [(slow, "Slow Keys"), (bounce(5000), "Bounce Keys")] {
            let refused = with(filters);
            for support in [
                &refused.diagnostics.type_simulation,
                &refused.diagnostics.clipboard,
            ] {
                assert!(!support.available, "{named}");
                assert!(support.detail.contains(named), "{}", support.detail);
            }
            assert!(!input_status_with(&refused).available);
        }
        // A delay that VOCO waits out goes with the paste that must wait.
        let short = with(bounce(300));
        assert!(short.diagnostics.clipboard.available);
        assert_eq!(short.filters.bounce, millis(300));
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
        let first =
            input_preflight_with(SessionKind::Wayland, "xclip", |_| true, probe, no_filters);
        assert_eq!(scans.get(), 1);
        assert!(first.diagnostics.clipboard.available);
        assert!(first.diagnostics.type_simulation.available);
        let second =
            input_preflight_with(SessionKind::Wayland, "xclip", |_| true, probe, no_filters);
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
            no_filters,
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
            no_filters,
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
                    no_filters,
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
            clipboard_helper_for(SessionKind::Wayland, "X-Cinnamon", true),
            "xclip"
        );
        assert_eq!(
            clipboard_helper_for(SessionKind::Wayland, "X-Cinnamon", false),
            "wl-copy"
        );
        for desktop in ["COSMIC", "sway", "Hyprland", "XFCE", "Budgie:wlroots", ""] {
            assert_eq!(
                clipboard_helper_for(SessionKind::Wayland, desktop, true),
                "wl-copy"
            );
        }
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
    fn the_snaps_log_names_why_a_paste_failed_once_for_each_dictation() {
        let logged = |dictation, reason| log_failed_paste(true, Some(dictation), reason);
        assert!(logged("first", "Release the keyboard modifiers."));
        assert!(!logged("first", "Release the keyboard modifiers."));
        assert!(logged("first", "Pasting on Wayland requires: xclip."));
        assert!(!logged("first", "Pasting on Wayland requires: xclip."));
        assert!(logged("second", "Pasting on Wayland requires: xclip."));
        assert!(!log_failed_paste(
            false,
            None,
            "A package's log is as it was."
        ));
    }

    #[test]
    fn structured_outcome_serialization_is_stable() {
        assert_eq!(
            serde_json::to_value(InsertionError {
                held_back: Some(HeldBack::Unread),
                ..InsertionError::no_mutation("held")
            })
            .unwrap(),
            serde_json::json!({"outcome":"no-mutation", "message":"held",
                "clipboardChanged":false, "heldBack":"unread"})
        );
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
            |_| {
                Err(companion_failure(CompanionPasteError::NoMutation(
                    "Keyboard modifiers are held; no paste keys were sent.".into(),
                )))
            },
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(error.clipboard_changed);
        assert_eq!(
            error.message,
            "Keyboard modifiers are held; no paste keys were sent."
        );
        // A gesture that may have typed stays uncertain.
        let error = paste_transaction(
            || Ok(()),
            || Ok(()),
            |_| {
                Err(companion_failure(CompanionPasteError::Uncertain(
                    "The GNOME panel's paste may not have finished.".into(),
                )))
            },
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_hyprland_that_refused_the_keys_keeps_the_text_pending() {
        use crate::hyprland_keys::PasteError;
        let paste = |failure| {
            paste_transaction(|| Ok(()), || Ok(()), |_| Err(hyprland_failure(failure)))
                .map(|_| ())
                .unwrap_err()
        };
        // It typed nothing: the next try goes through VOCO's own keyboard, as
        // the message says, so the text must still be there for it.
        let error = paste(PasteError::NoMutation(
            "VOCO's own keyboard types from now on.".into(),
        ));
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(error.clipboard_changed);
        assert_eq!(error.message, "VOCO's own keyboard types from now on.");
        // Asked and silent, Hyprland may have sent the keys: never again.
        let error = paste(PasteError::Uncertain("Hyprland didn't say.".into()));
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn keys_refused_after_the_copy_keep_the_text_pending() {
        // GNOME's portal has no session for a test, so no key goes out. The
        // text is still to type, and nobody is told to look for it in the app.
        let error = paste_transaction(
            || Ok(()),
            || Ok(()),
            |_| send_paste_keys(PasteKeys::Portal, None, false),
        )
        .map(|_| ())
        .unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(error.clipboard_changed);
        assert!(!error.message.contains("avoid duplicates"), "{error}");
    }

    #[test]
    fn only_keys_that_may_have_gone_out_end_the_typing() {
        let paste = |failure: InsertionError| {
            paste_transaction(|| Ok(()), || Ok(()), |_| Err(failure))
                .map(|_| ())
                .unwrap_err()
        };
        // A keyboard that saw a modifier go down under its Shift sent no
        // Insert, and one that says it can't type sent no key: nothing typed,
        // though the clipboard changed.
        for message in ["A modifier key went down.", "There is no X server."] {
            let error = paste(InsertionError::no_mutation(message));
            assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
            assert!(error.clipboard_changed);
            assert_eq!(error.message, message);
        }
        // A key that may have gone out is never followed by the same text.
        let error = paste(InsertionError::uncertain("The keyboard stopped."));
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
        assert!(error.clipboard_changed);
        assert!(error.message.contains("to avoid duplicates"));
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

    use crate::selection_owner::tests::{fake_xclip, fedoras_xclip, later_xclip, signal};
    use crate::selection_owner::SelectionNotes;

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
            |_| {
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
            settle(settle_from(Some(PasteRead::Read(read)), None, false).as_ref()),
            0
        );
        // One that began to read late may ask again, so it gets the settle once more.
        let late = SelectionRead {
            after: PASTE_SETTLE + Duration::from_millis(30),
            ..read
        };
        let settled = settle_from(Some(PasteRead::Read(late)), None, false).unwrap();
        assert_eq!(settled.ready, late.inserted + late.after + PASTE_SETTLE);
        assert_eq!(
            std::fs::read(program.with_file_name("primary.text")).unwrap(),
            b"Synthetic phrase."
        );
        release(&program);
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    #[test]
    fn a_read_on_cinnamon_never_lets_the_next_copy_replace_the_text_early() {
        let program = fake_xclip("other-reader-paste");
        let _folder = Folder::of(&program);
        let mut inserted = Instant::now();
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "Synthetic phrase.",
            || {
                served_once(&program);
                Ok(())
            },
            |_| {
                // A clipboard history reads PRIMARY before the app does.
                inserted = Instant::now();
                signal(&program, Selection::Primary, "serve");
                Ok(Some(inserted))
            },
        )
        .unwrap();
        assert!(matches!(read, PasteRead::Read(read) if read.selection == Selection::Primary));
        assert!(inserted.elapsed() < READ_TIMEOUT);
        settle(settle_from(Some(read), None, true).as_ref());
        assert!(inserted.elapsed() >= READ_TIMEOUT);
        // Later than that, nothing more is waited for.
        assert_eq!(settle(settle_from(Some(read), None, true).as_ref()), 0);
        release(&program);
    }

    #[test]
    fn without_mutters_read_before_the_keys_the_next_copy_waits_the_settle() {
        let program = fake_xclip("unobserved-paste");
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || Ok(()),
            |_| {
                // Only one read, after the Insert press: it may be the clipboard manager's.
                let inserted = Instant::now();
                signal(&program, Selection::Clipboard, "serve");
                Ok(Some(inserted))
            },
        )
        .unwrap();
        assert_eq!(read, PasteRead::Unobserved);
        let started = Instant::now();
        settle(settle_from(Some(read), None, false).as_ref());
        assert!(started.elapsed() >= PASTE_SETTLE);
        release(&program);
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    #[test]
    fn a_gnome_paste_through_an_xclip_that_counts_format_queries_keeps_the_settle() {
        // It never names request 1, and has no option to tell the two apart.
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
            |_| {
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
        settle(settle_from(Some(read), None, false).as_ref());
        assert!(started.elapsed() >= PASTE_SETTLE - Duration::from_millis(5));
        release(&program);
    }

    #[test]
    fn a_gnome_paste_through_fedoras_xclip_ends_when_the_app_reads_it() {
        let program = fedoras_xclip("fedora-paste");
        let _folder = Folder::of(&program);
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "Synthetic phrase.",
            || {
                // Mutter asks for the formats, then reads.
                signal(&program, Selection::Clipboard, "query");
                served_once(&program);
                Ok(())
            },
            |_| {
                let inserted = Instant::now();
                let app = program.clone();
                std::thread::spawn(move || {
                    signal(&app, Selection::Clipboard, "query");
                    std::thread::sleep(Duration::from_millis(40));
                    signal(&app, Selection::Clipboard, "serve");
                });
                Ok(Some(inserted))
            },
        )
        .unwrap();
        let PasteRead::Read(read) = read else {
            panic!("expected the app's read, got {read:?}")
        };
        // Its query for the formats, 40 ms earlier, wasn't taken for the read.
        assert!(read.after >= Duration::from_millis(40), "{read:?}");
        release(&program);
    }

    #[test]
    fn a_gnome_paste_nobody_reads_ends_at_the_read_timeout() {
        let program = fake_xclip("unread-paste");
        let started = Instant::now();
        let (_, _, read, held) = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || {
                served_once(&program);
                Ok(())
            },
            |_| Ok(Some(Instant::now())),
        )
        .unwrap();
        assert_eq!(read, PasteRead::None);
        assert_eq!(read.label(), "none");
        assert!(started.elapsed() >= READ_TIMEOUT);
        // It waited as long as an app gets, on Cinnamon too.
        let settled = settle_from(Some(read), held, false);
        assert_eq!(settle(settled.as_ref()), 0);
        // The next words wait for a read all the same (hold).
        assert!(settled.is_some_and(|last| last.held.is_some()));
        assert!(settle_from(Some(read), None, true).is_none());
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
            |_| panic!("no key may follow a failed copy"),
        )
        .err()
        .unwrap();
        assert_eq!(error.outcome, DeliveryOutcome::Uncertain);
        assert!(error.clipboard_changed);
        let error = observed_transaction(
            "/definitely-missing-voco-test-helper",
            "text",
            || panic!("no checks may follow a failed copy"),
            |_| panic!("no key may follow a failed copy"),
        )
        .err()
        .unwrap();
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
            |_| {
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
            |_| {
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
                let reads = Instant::now();
                signal(&program, Selection::Clipboard, "serve");
                reads
            })
        };
        let app = std::sync::Mutex::new(None);
        let mut keys = Instant::now();
        let (_, _, read, _) = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || {
                keys = Instant::now();
                Ok(())
            },
            |_| {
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
        // PRIMARY, which no read proves, still gets its moment after Mutter's.
        let reads = mutter.join().unwrap();
        assert!(keys - reads >= crate::virtual_keyboard::KEY_GAP);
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
            |_| Ok(Some(Instant::now())),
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
            |_| panic!("no key may follow a failed copy"),
        )
        .err()
        .unwrap();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(error.clipboard_changed);
        assert!(error
            .message
            .contains("primary selection already holds the text"));
        release(&program);
    }

    #[test]
    fn xclip_tells_the_apps_read_on_gnome_and_only_shows_reads_on_x11() {
        let offered = |session, helper, offers| reads_for(session, helper, || offers);
        for offers in [false, true] {
            assert_eq!(offered(SessionKind::Wayland, "xclip", offers), Reads::Told);
            assert_eq!(
                offered(SessionKind::X11OrOther, "xclip", offers),
                Reads::Seen
            );
        }
        // KDE Plasma, Sway and Hyprland let VOCO hold its copy itself.
        assert_eq!(offered(SessionKind::Wayland, "wl-copy", true), Reads::Own);
        assert_eq!(
            offered(SessionKind::Wayland, "wl-copy", false),
            Reads::Unseen
        );
        assert_eq!(PasteRead::Unobserved.label(), "unobserved");
        assert_eq!(PasteRead::None.after_ms(), None);
    }

    /// seen_transaction with the xclip stand-in `program`, as on X11.
    fn x11_transaction(
        program: &str,
        text: &str,
        before_paste: impl FnOnce() -> Result<(), InsertionError>,
        send_keys: impl FnOnce(&SelectionOwners) -> Result<Option<Instant>, InsertionError>,
    ) -> Result<Observed, InsertionError> {
        seen_transaction(
            text,
            0,
            || xclip_copy(program, text, || None),
            before_paste,
            send_keys,
        )
    }

    /// An X11 paste of `text` through the stand-in, whose keys do `keys`.
    fn x11_paste(program: &Path, keys: impl FnOnce()) -> Option<Unread> {
        let (_, _, read, held) = x11_transaction(
            program.to_str().unwrap(),
            "Synthetic phrase.",
            || Ok(()),
            |_| {
                keys();
                Ok(None)
            },
        )
        .unwrap();
        settle_from(Some(read), held, false)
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
        // It may ask again for the same paste, so it gets the settle once more.
        assert!(elapsed >= Duration::from_millis(325), "{elapsed:?}");
        assert!(elapsed < Duration::from_millis(500), "{elapsed:?}");
        assert!(waited >= 325, "{waited}");
        // Later than that, nothing more is waited for.
        assert!(settle(unread.as_ref()) < 50);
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
            let (_, _, read, held) = x11_transaction(
                program.to_str().unwrap(),
                "text",
                || {
                    served_once(&program);
                    Ok(())
                },
                |_| Ok(None),
            )
            .unwrap();
            settle_from(Some(read), held, false)
        };
        let keys_started = unread.as_ref().unwrap().held.as_ref().unwrap().keys;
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

    /// The state after `paste`, in a dictation whose app has `app_reads` so far.
    fn after(paste: Option<Unread>, app_reads: AppReads) -> Delivery {
        let mut paste = paste.unwrap();
        settle(Some(&paste));
        paste.dictation = Some("this".into());
        Delivery {
            last: Some(paste),
            dictation: Some("this".into()),
            app_reads,
            shell_kept: false,
            no_app_kept: false,
            keyboard_kept: false,
            readers: Readers::UNKNOWN,
            menu_kept: false,
        }
    }

    /// In place of UNREAD_WAIT, a little longer than settle's own wait.
    const TEST_WAIT: Duration = Duration::from_millis(600);

    fn held_back(result: Result<(), InsertionError>) -> Option<HeldBack> {
        let error = result.err()?;
        // Nothing was typed, so the renderer keeps the words and tries again.
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        error.held_back
    }

    /// A paste whose copy a clipboard manager read before the keys.
    fn managed_paste(program: &Path) -> Option<Unread> {
        let (_, _, read, held) = x11_transaction(
            program.to_str().unwrap(),
            "Synthetic phrase.",
            || {
                served_once(program);
                Ok(())
            },
            |_| Ok(None),
        )
        .unwrap();
        settle_from(Some(read), held, false)
    }

    #[test]
    fn a_paste_nobody_has_read_holds_the_next_words_back_until_an_app_reads_it() {
        let program = fake_xclip("held-words");
        let _folder = Folder::of(&program);
        let paste = x11_paste(&program, || {});
        let mut delivery = after(paste, AppReads::Seen);
        for waits in [true, false, false] {
            // The wait ends that long after the keys, so later tries add none.
            let started = Instant::now();
            assert_eq!(
                held_back(delivery.hold(Some("this"), TEST_WAIT)),
                Some(HeldBack::Unread)
            );
            let elapsed = started.elapsed();
            assert_eq!(elapsed >= Duration::from_millis(200), waits, "{elapsed:?}");
            assert!(elapsed < TEST_WAIT, "{elapsed:?}");
        }
        // Stop copies that text in front of the words held back, or says that
        // it is still on the clipboard.
        let unread = delivery.unread(Some("this")).unwrap();
        assert_eq!(unread.text, "Synthetic phrase.");
        // The busy app gets to the keys: it has the text once, so more may go.
        served_once(&program);
        assert_eq!(held_back(delivery.hold(Some("this"), TEST_WAIT)), None);
        assert!(delivery.unread(Some("this")).is_none());
        release(&program);
    }

    #[test]
    fn fedoras_xclip_holds_the_next_words_back_until_an_app_reads_the_last_ones() {
        let program = fedoras_xclip("held-fedora");
        let _folder = Folder::of(&program);
        // The app asks for the formats and then hangs.
        let paste = x11_paste(&program, || signal(&program, Selection::Clipboard, "query"));
        let mut delivery = after(paste, AppReads::Unseen);
        assert_eq!(
            held_back(delivery.hold(Some("this"), TEST_WAIT)),
            Some(HeldBack::Unread)
        );
        served_once(&program);
        assert_eq!(held_back(delivery.hold(Some("this"), TEST_WAIT)), None);
        release(&program);
    }

    /// A paste whose copy VOCO holds itself, read `early` times before its keys
    /// by programs that read every copy, one of them the desktop's own if
    /// `own_reads` is 1. The notes stand in for the copy's readers after that.
    fn vocos_paste(own_reads: usize, early: usize) -> (Held, SelectionNotes) {
        let (owners, notes) = SelectionOwners::voco(
            [Selection::Clipboard, Selection::Primary],
            "Synthetic phrase.",
        );
        let (_, _, read, held) = seen_transaction(
            "Synthetic phrase.",
            own_reads,
            || Ok(owners),
            || {
                (0..early).for_each(|_| notes.served(0));
                Ok(())
            },
            |_| Ok(Some(Instant::now())),
        )
        .unwrap();
        assert_eq!(read, PasteRead::Unobserved);
        (held.unwrap(), notes)
    }

    #[test]
    fn on_wayland_an_apps_read_is_told_from_the_desktops_own_clipboard_managers() {
        for (own_reads, early, refused) in [
            // Sway or Hyprland alone, KDE Plasma with Klipper's read, and
            // Plasma before that read.
            (0, 0, Some(HeldBack::Unread)),
            (1, 1, Some(HeldBack::Unread)),
            (1, 0, Some(HeldBack::Unread)),
            // Another manager read it too: the app may have it from there.
            (0, 1, None),
            (1, 2, None),
        ] {
            let case = format!("{own_reads} {early}");
            let (held, notes) = vocos_paste(own_reads, early);
            let unread = settle_from(Some(PasteRead::Unobserved), Some(held), false);
            let mut delivery = after(unread, AppReads::Unseen);
            let held = held_back(delivery.hold(Some("this"), TEST_WAIT));
            assert_eq!(held, refused, "{case}");
            // The app takes it, PRIMARY as a terminal does.
            notes.served(1);
            let held = held_back(delivery.hold(Some("this"), TEST_WAIT));
            assert_eq!(held, None, "{case}");
        }
    }

    #[test]
    fn stop_leaves_vocos_own_copy_where_a_busy_app_got_it_and_gives_it_more_text() {
        let directory = scratch_directory("copy-over");
        let _folder = Folder(directory.clone());
        // What the helpers were given for CLIPBOARD and for PRIMARY.
        let copies = |paste: &Held, text: &str| {
            let paths = ["clipboard", "primary"].map(|name| directory.join(name));
            paste
                .copy_over(text, (copy_to(&paths[0]), copy_to(&paths[1])))
                .unwrap();
            paths.map(|path| {
                let copied = std::fs::read_to_string(&path).ok();
                let _ = std::fs::remove_file(path);
                copied
            })
        };
        let all = "Synthetic phrase. And the words held back.";
        let (paste, notes) = vocos_paste(0, 0);
        assert_eq!(copies(&paste, all), [None, None]);
        assert_eq!(&*notes.text(), all);
        // Somebody copied something else: only that selection needs the words
        // again, as a terminal may still paste them from the other.
        notes.lost(0);
        assert_eq!(copies(&paste, all), [Some(all.into()), None]);
        notes.lost(1);
        assert_eq!(copies(&paste, all), [Some(all.into()), Some(all.into())]);

        // A helper's text can't change, so others copy the new one.
        let program = fake_xclip("copy-over");
        let _program = Folder::of(&program);
        let paste = x11_paste(&program, || {}).unwrap().held.unwrap();
        assert_eq!(copies(&paste, all), [Some(all.into()), Some(all.into())]);
        release(&program);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn helpers_copy_for_voco_unless_the_compositor_may_still_take_its_own() {
        use std::io::{Error, ErrorKind};
        let refused = Error::from(ErrorKind::PermissionDenied);
        assert!(left_to_helpers(&refused).is_ok());
        let late = left_to_helpers(&Error::from(ErrorKind::TimedOut)).unwrap_err();
        assert_eq!(late.outcome, DeliveryOutcome::Uncertain);
        assert!(late.clipboard_changed);
    }

    #[test]
    fn the_keys_wait_for_the_programs_that_read_every_copy_on_wayland() {
        // Each read comes that many milliseconds after the one before.
        let wait = |readers: &Readers, reads: &[u64]| {
            let (owners, notes) = SelectionOwners::voco(
                [Selection::Clipboard, Selection::Primary],
                "Synthetic phrase.",
            );
            let started = Instant::now();
            std::thread::scope(|scope| {
                scope.spawn(|| {
                    for (index, after) in reads.iter().enumerate() {
                        std::thread::sleep(Duration::from_millis(*after));
                        notes.served(index % 2);
                    }
                });
                readers.wait(&owners);
                started.elapsed()
            })
        };
        // A dictation's first copy shows how often they read: one may read
        // more than once, so VOCO looks for a while whatever it sees.
        let mut readers = Readers::UNKNOWN;
        assert!(wait(&readers, &[1]) >= READERS_LOOK);
        // With none, the next copies lose no time; with more, they wait for all.
        readers.learn(&vocos_paste(0, 0).0);
        assert!(wait(&readers, &[]) < READERS_LOOK);
        readers.learn(&vocos_paste(0, 2).0);
        readers.learn(&vocos_paste(0, 1).0);
        let two = wait(&readers, &[1, 20]);
        assert!(two >= Duration::from_millis(21) && two < READERS_WAIT);
        assert!(wait(&readers, &[1]) >= READERS_WAIT);
        // Klipper is known to read before the first copy, and may be slow.
        let plasma = Readers {
            desktop: 1,
            ..Readers::UNKNOWN
        };
        assert!(wait(&plasma, &[70]) >= Duration::from_millis(70));
    }

    #[test]
    fn the_next_words_go_out_as_soon_as_a_busy_app_reads_the_last_ones() {
        // Only beside a clipboard manager does a later read show the app: alone,
        // it can be a program's that reads every copy by itself, only later.
        for (manager, app_reads) in [(false, AppReads::Unseen), (true, AppReads::Seen)] {
            let program = fake_xclip("busy-app");
            let _folder = Folder::of(&program);
            let paste = if manager {
                managed_paste(&program)
            } else {
                x11_paste(&program, || {})
            };
            let mut delivery = after(paste, AppReads::Unseen);
            let app = program.clone();
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(300));
                signal(&app, Selection::Clipboard, "serve");
            });
            if manager {
                // Its read hides that the app hasn't read yet.
                assert_eq!(held_back(delivery.hold(Some("this"), UNREAD_WAIT)), None);
                std::thread::sleep(Duration::from_millis(400));
            }
            let started = Instant::now();
            assert_eq!(held_back(delivery.hold(Some("this"), UNREAD_WAIT)), None);
            let elapsed = started.elapsed();
            assert!(
                manager || elapsed >= Duration::from_millis(280),
                "{elapsed:?}"
            );
            assert!(elapsed < Duration::from_millis(1500), "{elapsed:?}");
            assert_eq!(delivery.app_reads, app_reads);
            release(&program);
        }
    }

    #[test]
    fn a_clipboard_managers_read_holds_words_back_once_and_only_where_the_app_read_before() {
        for (app_reads, waits) in [
            (AppReads::Unseen, false),
            (AppReads::Seen, true),
            (AppReads::Stopped, false),
        ] {
            let program = fake_xclip("managers-read");
            let _folder = Folder::of(&program);
            let mut delivery = after(managed_paste(&program), app_reads);
            let started = Instant::now();
            // The app may have the text from the manager, so nothing is refused.
            assert_eq!(held_back(delivery.hold(Some("this"), TEST_WAIT)), None);
            let elapsed = started.elapsed();
            assert_eq!(elapsed >= Duration::from_millis(200), waits, "{elapsed:?}");
            let now = if waits { AppReads::Stopped } else { app_reads };
            assert_eq!(delivery.app_reads, now);
            assert!(delivery.unread(Some("this")).is_none());
            release(&program);
        }
    }

    #[test]
    fn mutters_own_read_of_a_copy_is_no_apps() {
        let program = fake_xclip("mutters-read");
        let _folder = Folder::of(&program);
        let (_, _, read, held) = observed_transaction(
            program.to_str().unwrap(),
            "text",
            || {
                served_once(&program);
                Ok(())
            },
            |_| Ok(Some(Instant::now())),
        )
        .unwrap();
        let paste = settle_from(Some(read), held, false);
        let mut delivery = after(paste, AppReads::Unseen);
        assert_eq!(
            held_back(delivery.hold(Some("this"), TEST_WAIT)),
            Some(HeldBack::Unread)
        );
        release(&program);
    }

    #[test]
    fn nothing_holds_words_back_where_helpers_cannot_tell_or_another_dictation_pasted() {
        // Another program has copied something else since.
        let replaced = fake_xclip("held-replaced");
        let _replaced = Folder::of(&replaced);
        let paste = x11_paste(&replaced, || {});
        release(&replaced);
        let later = later_xclip("held-later-xclip");
        let _later = Folder::of(&later);
        let counts_queries = x11_paste(&later, || {});
        let other = fake_xclip("held-other");
        let _other = Folder::of(&other);
        for (paste, dictation) in [
            (paste, Some("this")),
            (counts_queries, Some("this")),
            // The words of another dictation, and those of none, as Stop's space.
            (x11_paste(&other, || {}), Some("next")),
            (x11_paste(&other, || {}), None),
        ] {
            let mut delivery = after(paste, AppReads::Seen);
            let started = Instant::now();
            assert_eq!(held_back(delivery.hold(dictation, UNREAD_WAIT)), None);
            assert!(delivery.unread(dictation).is_none());
            let elapsed = started.elapsed();
            assert!(elapsed < Duration::from_millis(500), "{elapsed:?}");
        }
        release(&later);
        release(&other);
    }

    #[test]
    fn another_copy_while_words_wait_never_drops_the_ones_nobody_read() {
        let program = fake_xclip("held-then-replaced");
        let _folder = Folder::of(&program);
        let paste = x11_paste(&program, || {});
        let mut delivery = after(paste, AppReads::Unseen);
        // The app is busy, or nothing takes text, and the person copies
        // something else: both helpers go, and nobody read the words.
        release(&program);
        for _ in 0..2 {
            // No app can read them any more, so nothing is waited for.
            let started = Instant::now();
            assert_eq!(
                held_back(delivery.hold(Some("this"), UNREAD_WAIT)),
                Some(HeldBack::Unread)
            );
            let elapsed = started.elapsed();
            assert!(elapsed < Duration::from_secs(1), "{elapsed:?}");
        }
        let unread = delivery.unread(Some("this")).unwrap();
        assert_eq!(unread.text, "Synthetic phrase.");
    }

    #[test]
    fn a_paste_into_an_open_menu_goes_again_only_where_nobody_can_have_it() {
        // Whether `after` the keys somebody may have it, and whether VOCO then
        // says that it waits.
        let xclips = [fake_xclip, later_xclip, fedoras_xclip];
        let paste = |xclip: usize, menu: bool, after: u64, what: Option<&str>| {
            let program = xclips[xclip](&format!("menu-{xclip}-{menu}-{after}"));
            let _folder = Folder::of(&program);
            let held = x11_paste(&program, || {}).unwrap().held.unwrap();
            let mut kept = false;
            let taken = std::thread::scope(|scope| {
                scope.spawn(|| {
                    std::thread::sleep(Duration::from_millis(after));
                    for selection in [Selection::Clipboard, Selection::Primary] {
                        what.inspect(|what| signal(&program, selection, what));
                    }
                });
                taken_from_menu(&held, TEST_WAIT, || Some(menu), &mut kept)
            });
            assert!(taken || held.keys.elapsed() >= READ_TIMEOUT);
            release(&program);
            (taken, kept)
        };
        for xclip in 0..xclips.len() {
            // A plain menu takes nothing, and has closed or stays open.
            assert_eq!(paste(xclip, false, 0, None), (false, false));
            assert_eq!(paste(xclip, true, 0, None), (false, true));
            // A start menu's search field does, a busy one late.
            assert_eq!(paste(xclip, true, 20, Some("serve")), (true, false));
            assert_eq!(paste(xclip, true, 400, Some("serve")), (true, false));
            // Somebody copies something else: at once, and the field may have got
            // that, or the words from there; or later, from the menu.
            assert_eq!(paste(xclip, true, 20, Some("clear")), (true, false));
            assert_eq!(paste(xclip, true, 400, Some("clear")), (false, true));
        }
        // Only xclip 0.13 as released tells nothing of a question for the formats.
        for (xclip, taken) in [(0, false), (1, true), (2, true)] {
            assert_eq!(paste(xclip, true, 30, Some("query")), (taken, !taken));
        }
    }

    /// The runs of a paste whose selections another program takes before the
    /// keys: once, as a person's copy does, or each time.
    fn runs_while_taken(name: &str, each_time: bool) -> (u32, Option<HeldBack>, String) {
        let program = fake_xclip(name);
        let _folder = Folder::of(&program);
        let runs = Cell::new(0);
        let keys_free = |_| Ok(false);
        let error = copied_again(Reads::Seen, keys_free, |before_keys, again| {
            runs.set(runs.get() + 1);
            x11_transaction(
                program.to_str().unwrap(),
                "Synthetic phrase.",
                || {
                    if each_time || runs.get() == 1 {
                        release(&program);
                    }
                    before_keys()
                },
                |owners| {
                    let deadline = Instant::now() + Duration::from_secs(5);
                    while program.with_file_name("clipboard.clear").exists()
                        && !owners.lost_a_selection()
                        && Instant::now() < deadline
                    {
                        std::thread::sleep(Duration::from_millis(1));
                    }
                    for selection in ["clipboard", "primary"] {
                        let _ = std::fs::remove_file(
                            program.with_file_name(format!("{selection}.clear")),
                        );
                    }
                    // No companion asks this process for work, so the keys
                    // themselves go nowhere.
                    send_paste_keys(PasteKeys::Companion, Some(owners), again)
                },
            )
        })
        .err()
        .unwrap();
        let copies = std::fs::read_to_string(program.with_file_name("order")).unwrap();
        release(&program);
        (runs.get(), error.held_back, copies)
    }

    #[test]
    fn a_copy_the_person_makes_before_the_keys_never_goes_out_in_place_of_the_words() {
        let (runs, held_back, copies) = runs_while_taken("persons-copy", false);
        assert_eq!(runs, 2);
        // The second run got as far as the keys, with both selections VOCO's.
        assert_eq!(held_back, None);
        assert_eq!(copies, "clipboard\nprimary\nclipboard\nprimary\n");
    }

    #[test]
    fn a_program_that_takes_every_copy_over_never_stops_a_paste() {
        let (runs, held_back, copies) = runs_while_taken("taken-over", true);
        assert_eq!(runs, COPIES);
        assert_eq!(held_back, None);
        assert_eq!(copies, "clipboard\nprimary\nclipboard\nprimary\n");
    }

    /// What a paste does in order, with a modifier down during these of its
    /// waits, until its keys go out.
    fn steps(reads: Reads, down: &[usize]) -> Vec<&'static str> {
        let steps = RefCell::new(Vec::new());
        let (mut waits, step) = (0, |step| steps.borrow_mut().push(step));
        let keys_free = |_| {
            step("wait");
            waits += 1;
            Ok(down.contains(&waits))
        };
        copied_again(reads, keys_free, |before_keys, _| {
            step("copy");
            before_keys()?;
            step("keys");
            Ok(())
        })
        .unwrap();
        steps.into_inner()
    }

    #[test]
    fn a_paste_waits_for_modifiers_before_its_copy_and_before_its_keys() {
        const ONCE: [&str; 4] = ["wait", "copy", "wait", "keys"];
        for reads in [Reads::Told, Reads::Seen, Reads::Unseen] {
            assert_eq!(steps(reads, &[]), ONCE);
            // The person's copy came first, so VOCO's is the newer one.
            assert_eq!(steps(reads, &[1]), ONCE);
        }
        // xclip tells of a newer copy itself.
        assert_eq!(steps(Reads::Seen, &[2]), ONCE);
        assert_eq!(steps(Reads::Told, &[2]), ONCE);
        // wl-copy doesn't, and a modifier went down after VOCO's copy: VOCO
        // copies again, once, however often that happens.
        let twice = ["wait", "copy", "wait", "wait", "copy", "wait", "keys"];
        assert_eq!(steps(Reads::Unseen, &[2]), twice);
        assert_eq!(steps(Reads::Unseen, &[2, 4]), twice);
    }

    #[test]
    fn an_x11_paste_waits_for_a_window_switch_to_end_but_not_for_a_viewers_keyboard() {
        let states = |states: Vec<Option<bool>>| {
            let mut states = states.into_iter();
            move || states.next().unwrap()
        };
        let mut kept = false;
        let switch = states(vec![Some(true), Some(true), Some(false)]);
        let waited = wait_for_keyboard(MODIFIER_RELEASE_TIMEOUT, switch, &mut kept);
        assert!((16..1000).contains(&waited), "{waited}");
        assert!(!kept);
        // An unknown state never blocks.
        assert_eq!(
            wait_for_keyboard(MODIFIER_RELEASE_TIMEOUT, || None, &mut kept),
            0
        );
        // A remote desktop viewer keeps the keyboard: the paste goes to it after
        // one wait, and the next ones at once.
        let started = Instant::now();
        wait_for_keyboard(Duration::from_millis(40), || Some(true), &mut kept);
        assert!(started.elapsed() >= Duration::from_millis(40));
        assert!(kept);
        let once = states(vec![Some(true)]);
        wait_for_keyboard(MODIFIER_RELEASE_TIMEOUT, once, &mut kept);
        assert!(kept);
        // Once the keyboard has been free, the next switch is waited for again.
        wait_for_keyboard(MODIFIER_RELEASE_TIMEOUT, || Some(false), &mut kept);
        assert!(!kept);
    }

    #[test]
    fn a_paste_waits_while_gnome_shell_has_the_keyboard_and_is_then_held_back() {
        let states = |states: Vec<Option<bool>>| {
            let mut states = states.into_iter();
            move || states.next().unwrap()
        };
        let mut kept = false;
        // A menu that closes again costs the paste a wait and no words.
        let menu = states(vec![Some(true), Some(true), Some(false)]);
        let waited = wait_for_shell(SHELL_WAIT, menu, &mut kept).unwrap();
        assert!((16..1000).contains(&waited), "{waited}");
        // Without a companion that can tell, a paste goes out as ever.
        assert_eq!(wait_for_shell(SHELL_WAIT, || None, &mut kept).unwrap(), 0);
        // The Shell keeps the keyboard: nothing goes to it, neither then nor in
        // the next tries, which each look once.
        let started = Instant::now();
        let error = wait_for_shell(Duration::from_millis(40), || Some(true), &mut kept);
        assert!(started.elapsed() >= Duration::from_millis(40));
        for error in [
            error,
            wait_for_shell(SHELL_WAIT, states(vec![Some(true)]), &mut kept),
        ] {
            let error = error.unwrap_err();
            assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
            assert_eq!(
                serde_json::to_value(&error).unwrap()["heldBack"],
                serde_json::json!("shell")
            );
        }
        let menu = |told| serde_json::to_value(menu_has_keyboard(told)).unwrap();
        assert_eq!(menu(true)["heldBack"], "menu");
        assert!(menu(false)["heldBack"].is_null(), "VOCO says nothing yet");
        // Once the menu has closed, the words go out, and another one is waited for.
        wait_for_shell(SHELL_WAIT, states(vec![Some(false)]), &mut kept).unwrap();
        assert!(!kept);
        // The same where no app's window has the keyboard, which the renderer
        // words its own way. Wayland doesn't say who has it.
        let between = states(vec![Some(true), Some(true), Some(false)]);
        let waited = wait_for_app(SHELL_WAIT, between, &mut kept).unwrap();
        assert!((16..1000).contains(&waited), "{waited}");
        let error = wait_for_app(Duration::from_millis(40), || Some(true), &mut kept).unwrap_err();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert_eq!(
            serde_json::to_value(&error).unwrap()["heldBack"],
            serde_json::json!("no-app")
        );
        assert_eq!(no_app_has_keyboard(true), None);
    }

    #[test]
    fn an_x11_clipboard_helper_that_never_starts_is_no_mutation() {
        let error = x11_transaction(
            "/nonexistent/voco-test-xclip",
            "text",
            || panic!("no checks run after a failed copy"),
            |_| panic!("no keys are sent after a failed copy"),
        )
        .err()
        .unwrap();
        assert_eq!(error.outcome, DeliveryOutcome::NoMutation);
        assert!(!error.clipboard_changed);
    }

    fn xclip(arguments: &[&str], input: &str) -> String {
        let mut command = process_runner::command("xclip");
        command.args(arguments);
        if input.is_empty() {
            return String::from_utf8(command.output().unwrap().stdout).unwrap();
        }
        run_helper(&mut command, Some(input.as_bytes()), HELPER_TIMEOUT).unwrap();
        String::new()
    }

    /// A real app that hangs: the process VOCO_FIXTURE_BUSY_APP, stopped until
    /// this is dropped, with a field focused that then takes what VOCO pasted.
    struct BusyApp(libc::pid_t);

    impl BusyApp {
        fn stop() -> Self {
            assert!(
                !Path::new("/dev/input").exists(),
                "Run only in a private desktop namespace"
            );
            Self::stop_alone()
        }

        /// For a test that reaches no desktop but its own.
        fn stop_alone() -> Self {
            let app = std::env::var("VOCO_FIXTURE_BUSY_APP").expect("the app's process");
            let app = Self(app.parse().unwrap());
            // SAFETY: kill only signals the fixture's process.
            assert_eq!(unsafe { libc::kill(app.0, libc::SIGSTOP) }, 0);
            app
        }
    }

    impl Drop for BusyApp {
        fn drop(&mut self) {
            // SAFETY: as above.
            unsafe { libc::kill(self.0, libc::SIGCONT) };
        }
    }

    /// The real server and app. Run by the X11 application delivery suite.
    #[test]
    #[ignore = "Needs a private X server and VOCO_FIXTURE_BUSY_APP"]
    fn the_words_after_a_busy_apps_wait_until_it_takes_the_last_ones() {
        let busy = BusyApp::stop();
        paste("Typed while", Some("this")).unwrap();
        let next = || paste(" the app hung.", Some("this"));
        assert_eq!(next().unwrap_err().held_back, Some(HeldBack::Unread));
        drop(busy);
        let deadline = Instant::now() + Duration::from_secs(5);
        while let Err(error) = next() {
            assert_eq!(error.held_back, Some(HeldBack::Unread));
            assert!(Instant::now() < deadline, "the app never took the words");
            std::thread::sleep(Duration::from_millis(50));
        }
    }

    /// As above, but the person copies something else and then stops.
    #[test]
    #[ignore = "Needs a private X server and VOCO_FIXTURE_BUSY_APP"]
    fn stop_copies_the_words_a_busy_app_never_took_whatever_was_copied_since() {
        let _busy = BusyApp::stop();
        paste("No word", Some("this")).unwrap();
        for _ in 0..2 {
            let next = paste(" is", Some("this")).unwrap_err();
            assert_eq!(next.held_back, Some(HeldBack::Unread));
            xclip(&["-selection", "clipboard", "-in"], "something else");
            std::thread::sleep(Duration::from_millis(300));
        }
        assert!(copy_desktop_text(" is lost.", Some("this")).unwrap());
        let copied = xclip(&["-selection", "clipboard", "-o"], "");
        assert_eq!(copied, "No word is lost.");
    }

    /// The same where every word had gone out by Stop.
    #[test]
    #[ignore = "Needs a private X server and VOCO_FIXTURE_BUSY_APP"]
    fn stop_puts_the_last_words_back_where_no_app_took_them() {
        let _busy = BusyApp::stop();
        paste("All in one phrase.", Some("this")).unwrap();
        std::thread::sleep(READ_TIMEOUT + Duration::from_millis(100));
        xclip(&["-selection", "clipboard", "-in"], "something else");
        std::thread::sleep(Duration::from_millis(100));
        assert!(desktop_paste_unread("this"));
        let copied = xclip(&["-selection", "clipboard", "-o"], "");
        assert_eq!(copied, "All in one phrase.");
    }

    /// Against the Sway `SWAYSOCK` names, run by scripts/test-sway-keyboard.sh. Its
    /// foot, the process VOCO_FIXTURE_BUSY_APP, has the focus and writes what it
    /// gets to VOCO_FIXTURE_TYPED. It pastes from the copy that was there when
    /// the keys came, and nothing once another has its place. The script then
    /// reads what this process leaves on the clipboard.
    #[cfg(target_os = "linux")]
    #[test]
    #[ignore = "Needs a headless Sway and VOCO_FIXTURE_BUSY_APP in it"]
    fn a_terminal_that_hangs_past_stop_gets_every_word_and_the_last_outlive_voco() {
        let _persons = crate::wayland_keyboard::another_keyboard();
        assert!(crate::wayland_keyboard::available(), "Run only in Sway");
        // A Klipper on the script's own session bus, which has none.
        assert_eq!(desktop_reads(true), 0);
        let _klipper = own_session_bus_name("org.kde.klipper");
        assert_eq!(desktop_reads(true), 1);

        let paste = |text: &str| {
            let (_, _, read, held) = seen_transaction(
                text,
                0,
                || vocos_copy(text),
                || Ok(()),
                |owners| send_paste_keys(PasteKeys::Sway, Some(owners), true),
            )
            .unwrap();
            let mut delivery = delivery_slot();
            delivery.dictation = Some("this".into());
            delivery.last = settle_from(Some(read), held, false).map(|last| Unread {
                dictation: Some("this".into()),
                ..last
            });
        };
        let typed = std::env::var("VOCO_FIXTURE_TYPED").expect("the app's text");
        let arrives = |text: &str| {
            let deadline = Instant::now() + Duration::from_secs(5);
            while std::fs::read_to_string(&typed).unwrap() != text {
                assert!(Instant::now() < deadline, "{text:?} never arrived");
                std::thread::sleep(Duration::from_millis(20));
            }
        };
        paste("One");
        arrives("One");
        // Every word had gone out by Stop.
        let busy = BusyApp::stop_alone();
        paste(" two");
        assert!(desktop_paste_unread("this"));
        drop(busy);
        arrives("One two");
        // Some were held back.
        let busy = BusyApp::stop_alone();
        paste(" three");
        assert!(copy_desktop_text(" and four", Some("this")).unwrap());
        drop(busy);
        arrives("One two three and four");
        hand_over_copy();
    }

    /// Has `name` on the session bus for as long as the connection is kept.
    #[cfg(target_os = "linux")]
    fn own_session_bus_name(name: &str) -> webkit2gtk::gio::DBusConnection {
        use glib::variant::ToVariant;
        use webkit2gtk::gio;
        let none = gio::Cancellable::NONE;
        let bus = gio::bus_get_sync(gio::BusType::Session, none).unwrap();
        bus.call_sync(
            Some("org.freedesktop.DBus"),
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "RequestName",
            Some(&(name, 0u32).to_variant()),
            None,
            gio::DBusCallFlags::NONE,
            500,
            none,
        )
        .unwrap();
        bus
    }

    /// How long an X11 copy took until its keys, and how often it had asked for
    /// the X server's owners by then: `owners` says who they are each time,
    /// first before the copy.
    fn x11_keys_after(program: &Path, owners: impl Fn(u32) -> [u32; 2]) -> (Duration, u32) {
        let asked = std::cell::Cell::new(0);
        let started = Instant::now();
        let mut at_keys = None;
        let owners_now = || Some(owners(asked.replace(asked.get() + 1)));
        seen_transaction(
            "text",
            0,
            || xclip_copy(program.to_str().unwrap(), "text", owners_now),
            || Ok(()),
            |_| {
                at_keys = Some((started.elapsed(), asked.get()));
                Ok(None)
            },
        )
        .unwrap();
        at_keys.unwrap()
    }

    #[test]
    fn x11_keys_wait_until_the_server_has_both_new_owners() {
        let program = fake_xclip("x11-late-owner");
        let _folder = Folder::of(&program);
        // Both helpers have reported by the second answer, but the server gets
        // CLIPBOARD's request by the fourth and PRIMARY's by the seventh.
        let (_, asked) = x11_keys_after(&program, |answer| match answer {
            0..=2 => [1, 2],
            3..=5 => [3, 2],
            _ => [3, 4],
        });
        assert_eq!(asked, 7, "the keys went before the server had the copy");
        release(&program);
    }

    #[test]
    fn x11_keys_go_after_a_bounded_wait_for_an_owner_that_never_changes() {
        let program = fake_xclip("x11-same-owner");
        let _folder = Folder::of(&program);
        let (elapsed, _) = x11_keys_after(&program, |_| [1, 2]);
        assert!(elapsed >= X11_OWNER_WAIT, "{elapsed:?}");
        assert!(elapsed < X11_OWNER_WAIT * 4, "{elapsed:?}");
        release(&program);
    }

    #[test]
    fn a_clipboard_manager_that_takes_the_copy_back_costs_x11_keys_no_wait() {
        let program = fake_xclip("x11-manager");
        let _folder = Folder::of(&program);
        // It owned both before the copy and does again: it read PRIMARY, and
        // CLIPBOARD's helper has lost its selection and is gone.
        let (elapsed, _) = x11_keys_after(&program, |answer| {
            if answer == 1 {
                signal(&program, Selection::Clipboard, "clear");
                signal(&program, Selection::Primary, "serve");
            }
            [1, 2]
        });
        assert!(elapsed < X11_OWNER_WAIT, "{elapsed:?}");
        release(&program);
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
}
