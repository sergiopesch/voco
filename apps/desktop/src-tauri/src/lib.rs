#[cfg(all(not(debug_assertions), not(feature = "custom-protocol")))]
compile_error!(
    "VOCO production builds require the app's custom-protocol feature; use `cargo tauri build --features custom-protocol` instead of `cargo build --release`"
);

mod activation;
mod browser_broker;
mod browser_event_delivery;
mod browser_protocol;
mod browser_socket;
mod command_binding;
mod config;
mod confinement;
mod core_dumps;
mod crash_recovery;
#[cfg(target_os = "linux")]
mod desktop_notifications;
#[cfg(target_os = "linux")]
mod desktop_session;
mod digest_hex;
#[cfg(target_os = "linux")]
mod graphics;
#[cfg(target_os = "linux")]
mod hotkey_state;
mod hotkey_trace;
#[cfg(target_os = "linux")]
mod hyprland_keys;
mod ibus_shortcut;
mod insertion;
mod key_filters;
#[cfg(target_os = "linux")]
mod kwin_keystate;
#[cfg(target_os = "linux")]
mod locker_processes;
mod login_start;
#[cfg(all(target_os = "linux", feature = "native-capture"))]
mod native_capture;
mod native_capture_commands;
pub mod panel_setup;
#[cfg(target_os = "linux")]
mod paste_keymap;
mod performance;
#[cfg(target_os = "linux")]
mod pointer_region;
mod problem_report;
mod process_runner;
mod processor;
#[cfg(target_os = "linux")]
mod screen_reader;
mod selection_owner;
#[cfg(target_os = "linux")]
mod setup_window;
mod shortcut_arbitration;
mod shortcut_readiness;
#[cfg(target_os = "linux")]
mod shutdown_signal;
mod single_instance;
mod speech_stream;
mod tray_icons;
mod trigger_socket;
mod update_download;
mod update_install;
mod update_verify;
#[cfg(target_os = "linux")]
mod virtual_keyboard;
#[cfg(target_os = "linux")]
mod wayland_keyboard;
#[cfg(target_os = "linux")]
mod wayland_selection;
#[cfg(target_os = "linux")]
mod wayland_wire;
mod window_data;
#[cfg(target_os = "linux")]
mod window_focus;
#[cfg(target_os = "linux")]
mod window_size;
#[cfg(target_os = "linux")]
mod worker_priority;
#[cfg(target_os = "linux")]
mod worker_sandbox;
#[cfg(target_os = "linux")]
mod worker_threads;
#[cfg(target_os = "linux")]
mod x11_keyboard;

/// Check input prerequisites without launching a window or sending keys.
pub fn check_desktop_input() -> Result<String, String> {
    let status = insertion::desktop_input_status();
    if status.available {
        Ok(status.detail)
    } else {
        Err(status.detail)
    }
}

/// Request one toggle from the running application without launching a window.
pub fn toggle_running_application() -> Result<(), String> {
    trigger_socket::toggle().map_err(|error| {
        format!("Could not reach VOCO's private control socket: {error}. Open VOCO in this desktop session first.")
    })
}
#[cfg(target_os = "linux")]
mod gnome_custom_shortcut;
mod gnome_shortcut;
#[cfg(target_os = "linux")]
mod panel;
#[cfg(target_os = "linux")]
mod portal;
#[cfg(target_os = "linux")]
mod portal_eis;
#[cfg(all(test, target_os = "linux"))]
mod portal_fixture;
#[cfg(target_os = "linux")]
mod portal_keys;
#[cfg(target_os = "linux")]
#[cfg(target_os = "linux")]
mod shortcut_chord;
mod tray;

use config::{
    load_cached_update_check, save_cached_update_check, AppConfig, AppConfigPatch,
    CachedUpdateCheck, DEFAULT_HOTKEY,
};
use log::{debug, error, info, warn};
use serde::{Deserialize, Serialize};
use std::sync::atomic::{AtomicBool, AtomicI64, AtomicU64, AtomicU8, Ordering};
use std::sync::{Arc, LazyLock, Mutex};
use std::time::Instant;
use tauri::{Emitter, Manager};

// Advanced on every main page load; the crash journal rejects older writers.
static RENDERER_EPOCH: AtomicU64 = AtomicU64::new(1);

// Debounce: ignore duplicate toggle events that arrive almost immediately.
// This collapses duplicate keyboard backends and duplicate evdev devices
// without eating legitimate quick user toggles.
static LAST_TOGGLE_MS: AtomicI64 = AtomicI64::new(-1);
/// Evdev's own last toggle, for a desktop that binds the same keys.
static LAST_EVDEV_TOGGLE_MS: AtomicI64 = AtomicI64::new(-1);

// The evdev listener's preset, encoded by `Preset::encode`; a custom shortcut disables it.
static EVDEV_PRESET: AtomicU8 = AtomicU8::new(Preset::SuperX as u8);
static USE_EVDEV_HOTKEY: AtomicBool = AtomicBool::new(false);
static SHORTCUT_OBSERVATIONS: LazyLock<shortcut_readiness::Observations> =
    LazyLock::new(shortcut_readiness::Observations::default);
static IBUS_SHORTCUT_LEASE: shortcut_arbitration::ConsumingLease =
    shortcut_arbitration::ConsumingLease::new();
static SHORTCUT_RENDERER_HEARTBEAT_MS: AtomicI64 = AtomicI64::new(-1);
/// When the page's next heartbeat is overdue.
static SHORTCUT_HEARTBEAT_DUE_MS: AtomicI64 = AtomicI64::new(-1);
/// Whether something acts on the page's heartbeat. Only the IBus listener raises
/// it: the snap runs none, and ships neither the engine nor the Chromium host.
static SHORTCUT_HEARTBEAT_NEEDED: AtomicBool = AtomicBool::new(false);
static HOTKEY_BINDING_VERSION: AtomicU64 = AtomicU64::new(0);
static FRONTEND_HOTKEY_HANDLER_READY: AtomicBool = AtomicBool::new(false);
static BROWSER_EVENT_DELIVERY: LazyLock<browser_event_delivery::BrowserEventDelivery> =
    LazyLock::new(browser_event_delivery::BrowserEventDelivery::default);
static PENDING_TOGGLE_BACKEND: LazyLock<Mutex<Option<String>>> = LazyLock::new(|| Mutex::new(None));
static TRACE_START: LazyLock<Instant> = LazyLock::new(Instant::now);
static TRACE_SEQUENCE: AtomicU64 = AtomicU64::new(0);
static TRACE_MODES: LazyLock<(bool, bool)> = LazyLock::new(|| {
    trace_modes(
        std::env::var("VOCO_HOTKEY_TRACE").ok().as_deref(),
        std::env::var("VOCO_PERFORMANCE_LOG").ok().as_deref(),
    )
});
static CONFIG_WRITE_LOCK: LazyLock<Mutex<()>> = LazyLock::new(|| Mutex::new(()));
static CONFIG_REVISION: AtomicU64 = AtomicU64::new(0);
static REGISTERED_PLUGIN_SHORTCUT: Mutex<Option<PluginShortcut>> = Mutex::new(None);
/// The binding version and the chord grabbed for it under VOCO's own Shift.
static SHIFTED_PLUGIN_SHORTCUT: Mutex<Option<(u64, String)>> = Mutex::new(None);
static FALLBACK_FAILURE: Mutex<shortcut_arbitration::FallbackFailure> =
    Mutex::new(shortcut_arbitration::FallbackFailure::new());
#[cfg(target_os = "linux")]
static EVDEV_WATCHED_PATHS: LazyLock<Mutex<std::collections::HashSet<std::path::PathBuf>>> =
    LazyLock::new(|| Mutex::new(std::collections::HashSet::new()));

const TOGGLE_DICTATION_EVENT: &str = "voco:toggle-dictation";
const CONFIG_CHANGED_EVENT: &str = "voco:config-changed";
const SHORTCUT_HEARTBEAT_EVENT: &str = "voco:shortcut-heartbeat";
/// How soon the page says again that it handles the shortcut, while something
/// acts on its word: the IBus engine is armed, and a Chromium start admitted,
/// only within 3 s of it.
const HEARTBEAT_MS: i64 = 1_000;
/// And while nothing does. Each heartbeat is a round trip through the page, its
/// processes and the main thread, some 30 wake-ups: one a second was most of
/// what VOCO woke the processor for at rest.
const HEARTBEAT_AT_REST_MS: i64 = 30_000;
const TOGGLE_DEBOUNCE_MS: i64 = 120;
const HIDDEN_WINDOW_POS_X: i32 = -100;
const HIDDEN_WINDOW_POS_Y: i32 = -100;
const HIDDEN_WINDOW_SIZE: u32 = 1;

fn trace_modes(hotkey: Option<&str>, performance: Option<&str>) -> (bool, bool) {
    (hotkey == Some("1"), performance == Some("1"))
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct ConfigSnapshot {
    revision: u64,
    config: AppConfig,
}

fn now_ms() -> i64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as i64
}

fn monotonic_trace_ms() -> u128 {
    TRACE_START.elapsed().as_micros() / 1000
}

fn xdg_state_home() -> std::path::PathBuf {
    // dirs ignores an empty or relative XDG_STATE_HOME, as the XDG spec requires.
    dirs::state_dir()
        .or_else(|| dirs::home_dir().map(|home| home.join(".local/state")))
        .unwrap_or_else(std::env::temp_dir)
}

/// The snap's is in the folder its revisions share, where a process the snap was
/// updated under can still write.
fn open_crash_journal() -> Result<(), String> {
    let state_home = xdg_state_home();
    match confinement::shared_folder() {
        // A VOCO before this one kept it in its own revision's folder.
        Some(shared) => crash_recovery::initialize(&shared, Some(&state_home)),
        None => crash_recovery::initialize(&state_home, None),
    }
}

fn hotkey_trace_path() -> std::path::PathBuf {
    xdg_state_home().join("voco").join("hotkey-trace.jsonl")
}

/// The trace and performance logs' session label. RuntimeDiagnostics reports
/// insertion.rs's "wayland" or "x11-or-other" instead.
fn trace_session_label() -> &'static str {
    match session_type_from_environment() {
        SessionType::Wayland => "Wayland",
        SessionType::X11OrOther => "X11",
        SessionType::NoDesktop => "unknown",
    }
}

fn selected_backend_label() -> &'static str {
    if USE_EVDEV_HOTKEY.load(Ordering::SeqCst) {
        "evdev"
    } else {
        "global_shortcut"
    }
}

pub fn trace_hotkey_event(event: &str, backend_used: Option<&str>) {
    trace_hotkey_event_with_fields(event, backend_used, None);
}

fn trace_hotkey_event_with_fields(
    event: &str,
    backend_used: Option<&str>,
    frontend_fields: Option<&FrontendTraceFields>,
) {
    let (hotkey_enabled, performance_enabled) = *TRACE_MODES;
    if !hotkey_enabled && !performance_enabled {
        return;
    }

    let backend = match backend_used {
        Some(value) => value,
        None => selected_backend_label(),
    };
    let mut record = serde_json::json!({
        "seq": TRACE_SEQUENCE.fetch_add(1, Ordering::SeqCst) + 1,
        "event": event,
        "t_ms": monotonic_trace_ms(),
        "backend_used": backend,
        "session_type": trace_session_label(),
    });
    if let Some(fields) = frontend_fields {
        if let Some(selected_device_configured) = fields.selected_device_configured {
            record["selected_device_configured"] =
                serde_json::Value::Bool(selected_device_configured);
        }
        if let Some(system_default_resolved) = fields.system_default_resolved {
            record["system_default_resolved"] = serde_json::Value::Bool(system_default_resolved);
        }
        if let Some(track_sample_rate) = fields.track_sample_rate {
            record["track_sample_rate"] = serde_json::Value::Number(track_sample_rate.into());
        }
        if let Some(duration_ms) = fields.duration_ms {
            record["duration_ms"] = serde_json::Value::Number(duration_ms.into());
        }
        if let Some(dictation_session_id) = fields.dictation_session_id {
            record["dictation_session_id"] = serde_json::Value::Number(dictation_session_id.into());
        }
    }

    performance::lifecycle(&record);

    if !hotkey_enabled {
        return;
    }

    let line = match serde_json::to_string(&record) {
        Ok(line) => line,
        Err(error) => {
            warn!("Failed to encode hotkey trace event {event}: {error}");
            return;
        }
    };

    let path = hotkey_trace_path();
    if let Err(error) = hotkey_trace::append(&path, line.as_bytes()) {
        warn!(
            "Failed to write hotkey trace event to {}: {error}",
            path.display()
        );
    }
}

#[tauri::command]
fn trace_frontend_hotkey_event(
    app: tauri::AppHandle,
    event: String,
    fields: Option<FrontendTraceFields>,
) -> Result<(), String> {
    if let Some(fields) = fields.as_ref() {
        fields.validate()?;
    }

    match event.as_str() {
        "frontend_main_module_loaded"
        | "frontend_render_requested"
        | "frontend_app_mounted"
        | "frontend_init_started"
        | "frontend_config_load_started"
        | "frontend_config_loaded"
        | "frontend_audio_prepare_started"
        | "frontend_audio_prepare_done"
        | "frontend_init_complete"
        | "onboarding_handoff_requested"
        | "onboarding_handoff_hidden"
        | "launcher_activation_presented"
        | "launcher_activation_preserved_capture"
        | "interactive_surface_shown"
        | "interactive_surface_dismissed"
        | "popover_focus_gained"
        | "popover_focus_lost"
        | "popover_focus_loss_ignored"
        | "frontend_hotkey_listener_registered" => {
            trace_hotkey_event_with_fields(&event, None, fields.as_ref());
            Ok(())
        }
        "frontend_hotkey_handler_ready" => {
            trace_hotkey_event(&event, None);
            FRONTEND_HOTKEY_HANDLER_READY.store(true, Ordering::SeqCst);
            replay_pending_browser_stops(&app);
            replay_pending_toggle(&app);
            Ok(())
        }
        event if is_supported_dictation_trace_event(event) => {
            trace_hotkey_event_with_fields(event, None, fields.as_ref());
            Ok(())
        }
        "frontend_toggle_received" => {
            trace_hotkey_event_with_fields(&event, None, fields.as_ref());
            Ok(())
        }
        _ => Err(format!("Unsupported hotkey trace event: {event}")),
    }
}

/// A failure the window found or passed on, in the words of the recorder, the
/// speech worker or the browser engine. The person reads what it means instead
/// (plainFailure.ts).
#[tauri::command]
fn log_dictation_failure(reason: String) {
    warn!("Dictation failed: {}", one_log_line(&reason));
}

/// The window's text as part of one log line of bounded length.
fn one_log_line(text: &str) -> String {
    text.chars()
        .filter(|character| !character.is_control())
        .take(200)
        .collect()
}

/// Both logs are opt-in. The renderer asks once, so it can skip the dictation
/// traces and quality records Rust would only drop.
#[tauri::command]
fn diagnostic_logging() -> serde_json::Value {
    let performance = performance::enabled();
    serde_json::json!({"trace": TRACE_MODES.0 || performance, "performance": performance})
}

fn is_supported_dictation_trace_event(event: &str) -> bool {
    matches!(
        event,
        "dictation_trigger_start_rejected"
            | "dictation_trigger_stop_rejected"
            | "dictation_trigger_start_admitted"
            | "dictation_trigger_stop_admitted"
            | "dictation_trigger_toggle_admitted"
            | "dictation_desktop_paste_preflight_completed"
            | "dictation_desktop_modifier_wait_completed"
            | "dictation_desktop_clipboard_write_completed"
            | "dictation_desktop_keyboard_dispatch_completed"
            | "dictation_desktop_stream_started"
            | "dictation_desktop_phrase_queued"
            | "dictation_desktop_snapshot_revised"
            | "dictation_desktop_live_prefix_dispatched"
            | "dictation_desktop_first_phrase_dispatched"
            | "dictation_desktop_stream_flush_completed"
            | "dictation_desktop_stream_failed"
            | "dictation_desktop_paste_session_started"
            | "dictation_desktop_paste_unavailable"
            | "dictation_desktop_paste_requested"
            | "dictation_desktop_paste_dispatched"
            | "dictation_desktop_paste_deferred"
            | "dictation_desktop_remainder_copied"
            | "dictation_desktop_remainder_kept"
            | "dictation_desktop_stop_space_dispatched"
            | "dictation_desktop_stop_space_failed"
            | "dictation_speech_model_loading"
            | "recording_state_requested"
            | "recording_get_user_media_started"
            | "recording_get_user_media_constraints_fallback"
            | "recording_get_user_media_default_fallback"
            | "recording_get_user_media_done"
            | "recording_audio_context_ready"
            | "recording_media_source_created"
            | "recording_worklet_connected"
            | "recording_script_processor_connected"
            | "recording_state_active"
            | "dictation_capture_input_gap"
            | "dictation_capture_health_interrupted"
            | "dictation_stop_to_final_transcript"
            | "dictation_stop_to_idle"
            | "dictation_interrupted"
            | "dictation_recording_duration"
            | "dictation_recording_stopped"
            | "dictation_audio_teardown_completed"
            | "dictation_recovery_retained"
            | "dictation_recording_limit_reached"
    )
}

#[derive(Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
struct FrontendTraceFields {
    selected_device_configured: Option<bool>,
    /// With no microphone chosen, whether the window's capture opened the
    /// system's default one by its label. Never the label.
    system_default_resolved: Option<bool>,
    track_sample_rate: Option<u64>,
    duration_ms: Option<u64>,
    dictation_session_id: Option<u64>,
}

impl FrontendTraceFields {
    fn validate(&self) -> Result<(), String> {
        if let Some(sample_rate) = self.track_sample_rate {
            if !(8_000..=384_000).contains(&sample_rate) {
                return Err(format!("Unsupported track sample rate: {sample_rate}"));
            }
        }
        if let Some(duration_ms) = self.duration_ms {
            if duration_ms > 3_600_000 {
                return Err(format!("Unsupported duration: {duration_ms}"));
            }
        }
        if let Some(dictation_session_id) = self.dictation_session_id {
            if !(1..=1_000_000).contains(&dictation_session_id) {
                return Err(format!(
                    "Unsupported dictation session id: {dictation_session_id}"
                ));
            }
        }
        Ok(())
    }
}

#[tauri::command]
fn has_pending_hotkey_toggle() -> bool {
    PENDING_TOGGLE_BACKEND
        .lock()
        .map(|pending_backend| pending_backend.is_some())
        .unwrap_or(false)
}

/// The shortcuts passive Wayland evdev observes and the GNOME companion grabs,
/// in tray menu order, the default first. Every other shortcut is custom.
///
/// Super+X is the default (`config::DEFAULT_HOTKEY`) because a grab that takes
/// only an Alt chord's letter, as the companion's and GNOME's keyboard shortcuts
/// do, leaves apps seeing Alt pressed and released alone. Firefox, Thunderbird,
/// LibreOffice and Electron editors then open their menu bar, which swallows the
/// Shift+Insert pastes that follow. A lone Super opens nothing in an app, and
/// mutter doesn't open the overview once it has seen the X.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Preset {
    SuperX,
    AltD,
    AltShiftD,
}

impl Preset {
    const ALL: [Self; 3] = [Self::SuperX, Self::AltD, Self::AltShiftD];

    /// The preset a shortcut names, in any spelling the parser accepts.
    fn of(hotkey: &str) -> Option<Self> {
        let shortcut = hotkey
            .parse::<tauri_plugin_global_shortcut::Shortcut>()
            .ok()?;
        Self::ALL.into_iter().find(|preset| {
            preset
                .label()
                .parse::<tauri_plugin_global_shortcut::Shortcut>()
                .is_ok_and(|candidate| candidate == shortcut)
        })
    }

    fn label(self) -> &'static str {
        match self {
            Self::SuperX => "Super+X",
            Self::AltD => "Alt+D",
            Self::AltShiftD => "Alt+Shift+D",
        }
    }

    /// The GTK accelerator the companion grabs.
    #[cfg_attr(not(target_os = "linux"), allow(dead_code))]
    fn accelerator(self) -> &'static str {
        match self {
            Self::SuperX => "<Super>x",
            Self::AltD => "<Alt>d",
            Self::AltShiftD => "<Alt><Shift>d",
        }
    }

    /// A preset is stored as its position in ALL; anything else means custom.
    fn encode(preset: Option<Self>) -> u8 {
        preset.map_or(u8::MAX, |preset| preset as u8)
    }

    fn decode(value: u8) -> Option<Self> {
        Self::ALL.get(usize::from(value)).copied()
    }
}

/// Read at every use: a shortcut change takes effect without restarting the
/// evdev device workers.
fn evdev_preset() -> Option<Preset> {
    Preset::decode(EVDEV_PRESET.load(Ordering::SeqCst))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SessionType {
    Wayland,
    X11OrOther,
    NoDesktop,
}

fn is_set(value: Option<&str>) -> bool {
    value.is_some_and(|v| !v.is_empty())
}

/// Determines the desktop session type from environment variables.
///
/// Logic:
/// - XDG_SESSION_TYPE=wayland -> Wayland
/// - XDG_SESSION_TYPE=x11 -> X11 (even if WAYLAND_DISPLAY is set)
/// - XDG_SESSION_TYPE is tty/unset/empty:
///   - WAYLAND_DISPLAY set -> Wayland
///   - Only DISPLAY set -> X11
///   - Neither set -> NoDesktop
/// - Any other XDG_SESSION_TYPE value -> X11 (current behavior preserved)
fn determine_session_type(
    xdg_session_type: Option<&str>,
    wayland_display: Option<&str>,
    display: Option<&str>,
) -> SessionType {
    let fallback_to_display_vars = match xdg_session_type {
        Some(value) if value.eq_ignore_ascii_case("wayland") => return SessionType::Wayland,
        Some(value) if value.eq_ignore_ascii_case("x11") => return SessionType::X11OrOther,
        None | Some("") => true,
        Some(value) if value.eq_ignore_ascii_case("tty") => true,
        Some(_) => return SessionType::X11OrOther,
    };

    if fallback_to_display_vars {
        if is_set(wayland_display) {
            SessionType::Wayland
        } else if is_set(display) {
            SessionType::X11OrOther
        } else {
            SessionType::NoDesktop
        }
    } else {
        SessionType::X11OrOther
    }
}

pub fn session_type_from_environment() -> SessionType {
    let xdg_session_type = std::env::var("XDG_SESSION_TYPE").ok();
    let wayland_display = std::env::var("WAYLAND_DISPLAY").ok();
    let display = std::env::var("DISPLAY").ok();

    determine_session_type(
        xdg_session_type.as_deref(),
        wayland_display.as_deref(),
        display.as_deref(),
    )
}

fn is_wayland_session() -> bool {
    matches!(session_type_from_environment(), SessionType::Wayland)
}

fn current_desktop() -> String {
    std::env::var_os("XDG_CURRENT_DESKTOP")
        .map(|value| value.to_string_lossy().into_owned())
        .unwrap_or_default()
}

/// Passive evdev observes the presets on Wayland, except in the snap, which
/// can't read /dev/input.
fn uses_evdev_hotkey(session_is_wayland: bool, hotkey: &str) -> bool {
    !confinement::is_snap() && wayland_preset(session_is_wayland, hotkey).is_some()
}

/// Whether an XDG_CURRENT_DESKTOP value names GNOME, alone or as in "ubuntu:GNOME".
fn is_gnome_desktop(desktop: &str) -> bool {
    desktop
        .split(':')
        .any(|name| name.eq_ignore_ascii_case("gnome"))
}

/// Whether an XDG_CURRENT_DESKTOP value names Cinnamon, which sets
/// "X-Cinnamon".
fn is_cinnamon_desktop(desktop: &str) -> bool {
    desktop.split(':').any(|name| {
        name.eq_ignore_ascii_case("x-cinnamon") || name.eq_ignore_ascii_case("cinnamon")
    })
}

/// Whether an XDG_CURRENT_DESKTOP value names KDE Plasma.
#[cfg(target_os = "linux")]
fn is_plasma_desktop(desktop: &str) -> bool {
    desktop
        .split(':')
        .any(|name| name.eq_ignore_ascii_case("kde"))
}

/// On Wayland, the preset passive evdev observes and the companion grabs. X11's
/// grab already consumes every valid shortcut.
fn wayland_preset(session_is_wayland: bool, hotkey: &str) -> Option<Preset> {
    Preset::of(hotkey).filter(|_| session_is_wayland)
}

fn validate_dictation_hotkey(hotkey: &str) -> Result<(), String> {
    // The Turkish letters: the parser would take ı, whose capital is I, for
    // the i key, and refuse İ without a reason.
    let key = hotkey.rsplit('+').next().unwrap_or_default().trim();
    if matches!(key, "ı" | "İ") {
        return Err(format!(
            "VOCO can't tell {key} from I in a shortcut. Choose another key."
        ));
    }
    // Nor can any other character no US keyboard types be a key, nor the second
    // decimal key of a Brazilian number pad. The parser's own message sends the
    // person to its developers.
    if key.chars().count() == 1 && !key.is_ascii() || key == "NumpadComma" {
        return Err(format!(
            "VOCO can't use {key} in a shortcut. Choose another key."
        ));
    }
    // The parser's own errors ask people to report the key to its project.
    let shortcut = hotkey
        .parse::<tauri_plugin_global_shortcut::Shortcut>()
        .map_err(|error| {
            warn!("The parser refused a shortcut: {error}");
            format!(
                "\"{hotkey}\" isn't a shortcut VOCO can use. A shortcut is Alt, Ctrl or Super \
                 plus one other key, such as {DEFAULT_HOTKEY}."
            )
        })?;
    let required_modifiers = tauri_plugin_global_shortcut::Modifiers::ALT
        | tauri_plugin_global_shortcut::Modifiers::CONTROL
        | tauri_plugin_global_shortcut::Modifiers::SUPER
        | tauri_plugin_global_shortcut::Modifiers::META;
    if !shortcut.mods.intersects(required_modifiers) {
        return Err("A shortcut needs Alt, Ctrl or Super plus another key.".to_string());
    }

    Ok(())
}

fn validate_loaded_config(config: &AppConfig) -> Result<(), String> {
    validate_dictation_hotkey(&config.hotkey)
}

fn config_writer() -> Result<std::sync::MutexGuard<'static, ()>, String> {
    CONFIG_WRITE_LOCK
        .lock()
        .map_err(|_| "VOCO configuration writer is unavailable".to_string())
}

/// Call only after a committed write, while still holding `config_writer()`, so
/// the config and its revision come from the same write. It also keeps the
/// login start entry in step with that config.
fn publish_config(app: &tauri::AppHandle, config: AppConfig, kind: &str) -> ConfigSnapshot {
    keep_login_start_in_step(&config);
    #[cfg(target_os = "linux")]
    setup_window::settings(config.onboarding_completed);
    let snapshot = ConfigSnapshot {
        revision: CONFIG_REVISION.fetch_add(1, Ordering::SeqCst) + 1,
        config,
    };
    if let Err(error) = app.emit_to("main", CONFIG_CHANGED_EVENT, snapshot.clone()) {
        warn!("Failed to emit {kind} configuration update: {error}");
    }
    snapshot
}

/// Writes or removes the login start entry for `config`. Only turning the
/// setting on or off reports a failure (`persist_config_patch`); otherwise it
/// warns, and the next start or save tries again.
fn keep_login_start_in_step(config: &AppConfig) {
    match login_start::sync(config) {
        Ok(login_start::Change::Unchanged) => {}
        Ok(login_start::Change::Written) => info!("VOCO now starts when you sign in"),
        Ok(login_start::Change::Removed) => info!("VOCO no longer starts when you sign in"),
        Err(error) => warn!("{error}"),
    }
}

/// At startup, off the startup path: an entry an earlier VOCO, a Reset or a
/// failed write left out of step comes back in step with the settings. A
/// config VOCO can't read leaves the entry as it is.
fn keep_login_start_in_step_at_startup() {
    std::thread::spawn(|| {
        let Ok(_guard) = config_writer() else {
            return;
        };
        if let Ok(config) = AppConfig::load() {
            keep_login_start_in_step(&config);
        }
    });
}

/// Rebinds `previous` after a failed change and returns the error to report. It
/// restores only the runtime binding; config.rs keeps or restores the file.
fn restore_hotkey(
    previous: &str,
    error: String,
    rebind: impl FnOnce(&str) -> Result<(), String>,
) -> String {
    match rebind(previous) {
        Ok(()) => error,
        Err(rollback) => {
            warn!("Could not go back to the shortcut {previous}: {rollback}");
            let stop = if error.ends_with('.') { "" } else { "." };
            format!("{error}{stop} VOCO can't use {previous} again either.")
        }
    }
}

/// The settings in the file. A shortcut VOCO can't use there is an error, but not
/// for a window that reads them `to_change` another one, as a save doesn't mind it.
#[tauri::command]
fn get_config(to_change: bool) -> Result<ConfigSnapshot, String> {
    let _guard = config_writer()?;
    let config = AppConfig::load().map_err(|error| error.to_string())?;
    if !to_change {
        validate_loaded_config(&config)?;
    }
    Ok(ConfigSnapshot {
        revision: CONFIG_REVISION.load(Ordering::SeqCst),
        config,
    })
}

/// The settings that Retry read or Reset wrote, with their shortcut bound. As at
/// a start, a shortcut that something else holds stops neither: VOCO tries it
/// again every second, and Settings can change it, which the recovery panel
/// can't.
fn adopt_config(
    config: Result<AppConfig, Box<dyn std::error::Error>>,
    bind: impl FnOnce(&str) -> Result<(), String>,
) -> Result<AppConfig, String> {
    let config = config.map_err(|error| error.to_string())?;
    validate_loaded_config(&config)?;
    if let Err(error) = bind(&config.hotkey) {
        warn!("{error}");
    }
    Ok(config)
}

/// Binds the shortcut of settings already in use. The tray shows it even when
/// the grab is refused, since VOCO keeps trying it.
fn bind_adopted_hotkey(app: &tauri::AppHandle, hotkey: &str) -> Result<(), String> {
    let bound = apply_hotkey_runtime_state(app, hotkey);
    if bound.is_err() {
        tray::update_hotkey_display(app, hotkey);
    }
    // adopt_config logs a failure, so the next pass must not.
    new_fallback_failure(app, bound.clone());
    bound
}

#[tauri::command]
fn reload_config_from_disk(app: tauri::AppHandle) -> Result<ConfigSnapshot, String> {
    let _guard = config_writer()?;
    let config = adopt_config(AppConfig::load(), |hotkey| {
        bind_adopted_hotkey(&app, hotkey)
    })?;
    Ok(publish_config(&app, config, "reloaded"))
}

#[tauri::command]
fn reset_config_to_defaults(app: tauri::AppHandle) -> Result<ConfigSnapshot, String> {
    let _guard = config_writer()?;
    let config = adopt_config(AppConfig::reset_to_defaults(), |hotkey| {
        bind_adopted_hotkey(&app, hotkey)
    })?;
    // GNOME's permissions go with the settings; setup asks for them again.
    #[cfg(target_os = "linux")]
    {
        portal_keys::forget();
        gnome_shortcut::forget();
        command_binding::forget();
    }
    Ok(publish_config(&app, config, "recovered"))
}

/// The account's full name, which setup offers as the first entry of My words.
/// None when the account has no name that could be one.
#[tauri::command]
fn get_account_name() -> Option<String> {
    #[cfg(target_os = "linux")]
    {
        // GLib reads the passwd entry's full name, without its other GECOS fields.
        let name = glib::real_name().to_string_lossy().trim().to_string();
        let login = glib::user_name().to_string_lossy().to_string();
        config::account_name_entry(&name, &login)
    }
    #[cfg(not(target_os = "linux"))]
    None
}

#[tauri::command]
fn open_config_directory() -> Result<(), String> {
    let directory = AppConfig::config_dir_without_migration().map_err(|error| error.to_string())?;
    process_runner::spawn_desktop_launcher(process_runner::command("xdg-open").arg(&directory))
        .map_err(|error| format!("Failed to open {}: {error}", directory.display()))?;
    Ok(())
}

/// Applies patch, normalizes My words to NFC, validates, and returns config to save.
fn apply_and_validate_patch(
    previous: &AppConfig,
    patch: AppConfigPatch,
) -> Result<AppConfig, String> {
    // Normalize to NFC at the boundary where config enters Rust. The file's own
    // list too: an accent it holds as a character of its own is no change.
    let mut previous = previous.clone();
    config::normalize_my_words(&mut previous);
    let mut config = previous.clone();
    patch.apply_to(&mut config);
    config::normalize_my_words(&mut config);
    // A list written by hand can break the rules in several places at once, so
    // an entry or a version can go whatever is wrong with the rest.
    let only_shorter = is_shortened(&previous.my_words, &config.my_words);
    if !only_shorter {
        config::validate_my_words(&config.my_words)?;
    }
    // A version belongs to an entry, so removing the entry removes it in the
    // same patch.
    if previous.my_words != config.my_words || previous.my_words_heard != config.my_words_heard {
        let only_shorter =
            only_shorter && is_shortened(&previous.my_words_heard, &config.my_words_heard);
        let check = |config: &AppConfig| {
            config::validate_my_words_heard(&config.my_words, &config.my_words_heard)
        };
        if let Err(problem) = check(&config) {
            if !only_shorter || check(&previous).is_ok() {
                return Err(problem);
            }
        }
    }
    Ok(config)
}

/// Whether `list` is `previous`, or what is left of it with some items taken out.
fn is_shortened<T: PartialEq>(previous: &[T], list: &[T]) -> bool {
    let mut previous = previous.iter();
    list.iter().all(|kept| previous.any(|item| item == kept))
}

fn persist_config_patch(
    app: &tauri::AppHandle,
    patch: AppConfigPatch,
    notify_hotkey_change: bool,
) -> Result<ConfigSnapshot, String> {
    let _guard = config_writer()?;
    let previous = AppConfig::load().map_err(|error| error.to_string())?;
    let config = apply_and_validate_patch(&previous, patch)?;
    let hotkey_changed = previous.hotkey != config.hotkey;
    // In the snap on GNOME Wayland GNOME's keyboard shortcuts hold the chord:
    // they take the new keys first, and refuse keys something else uses.
    let rebind = |hotkey: &str| {
        #[cfg(target_os = "linux")]
        gnome_shortcut::keep_in_step(hotkey)?;
        apply_hotkey_runtime_state(app, hotkey)
    };

    if hotkey_changed {
        validate_dictation_hotkey(&config.hotkey)?;
        rebind(&config.hotkey).map_err(|error| restore_hotkey(&previous.hotkey, error, rebind))?;
    }
    let restore_after = |error: String| {
        if hotkey_changed {
            restore_hotkey(&previous.hotkey, error, rebind)
        } else {
            error
        }
    };

    // Turning the switch on or off changes the entry first, so a failure keeps
    // the setting and the entry as they were. Any other save only keeps the
    // entry in step afterwards, so an unwritable autostart folder never stops
    // setup or another setting from saving.
    let login_start_changed = previous.start_at_login != config.start_at_login;
    if login_start_changed {
        login_start::sync(&config).map_err(restore_after)?;
    }

    if let Err(error) = config.save() {
        if login_start_changed {
            keep_login_start_in_step(&previous);
        }
        return Err(restore_after(error.to_string()));
    }
    #[cfg(target_os = "linux")]
    if hotkey_changed {
        gnome_shortcut::drop_outdated(&config.hotkey);
    }

    let snapshot = publish_config(app, config, "authoritative");
    if hotkey_changed && notify_hotkey_change {
        send_passing_notification(
            "Shortcut preference saved",
            &format!("Preferred shortcut: {}", snapshot.config.hotkey),
        );
    }

    Ok(snapshot)
}

#[tauri::command]
fn save_config_patch(
    app: tauri::AppHandle,
    patch: AppConfigPatch,
) -> Result<ConfigSnapshot, String> {
    persist_config_patch(&app, patch, false)
}

// Off the GTK main thread: the save syncs a file and its directory.
#[tauri::command(async)]
fn load_cached_update_state() -> Result<Option<CachedUpdateCheck>, String> {
    load_cached_update_check().map_err(|e| e.to_string())
}

#[tauri::command(async)]
fn save_cached_update_state(cache: CachedUpdateCheck) -> Result<(), String> {
    save_cached_update_check(&cache).map_err(|e| e.to_string())
}

// --- Transcription ---

#[tauri::command]
fn sync_panel_level(app: tauri::AppHandle, epoch: u64, level: f64) {
    #[cfg(target_os = "linux")]
    panel::update_level(&app, Some(epoch), level);
}

// --- Text insertion & notifications ---

#[tauri::command]
fn begin_runtime_status_session(app: tauri::AppHandle) -> Result<u64, String> {
    tray::begin_runtime_status_session(&app)
}

#[tauri::command]
fn sync_runtime_status(
    app: tauri::AppHandle,
    snapshot: tray::RuntimeStatusSnapshot,
) -> Result<(), String> {
    tray::update_runtime_status(&app, snapshot);
    refuse_pending_toggle_while_paused(&app);
    Ok(())
}

/// What the desktop showed no notification of, as Sway and Hyprland without a
/// notification service, title and text, oldest first. VOCO's popover says it
/// the next time it opens (`unshown_notices`).
static UNSHOWN_NOTICES: Mutex<Vec<(String, String)>> = Mutex::new(Vec::new());

fn keep_unshown_notice(summary: &str, body: &str) {
    forget_unshown_notice(summary);
    if let Ok(mut notices) = UNSHOWN_NOTICES.lock() {
        notices.push((summary.into(), body.into()));
    }
}

/// Whether the notice was still unsaid.
fn forget_unshown_notice(summary: &str) -> bool {
    UNSHOWN_NOTICES.lock().is_ok_and(|mut notices| {
        let kept = notices.len();
        notices.retain(|(title, _)| title != summary);
        notices.len() < kept
    })
}

/// What no notification could say, for the popover, until that has said it
/// (`forget_unshown_notices`). The shortcut may have been mended since, by a
/// panel, an input method, a keyboard or a desktop's own binding, so what VOCO
/// said of it is asked again.
#[tauri::command(async)]
fn unshown_notices(app: tauri::AppHandle) -> Vec<String> {
    notices_that_hold(|title| match title {
        #[cfg(target_os = "linux")]
        SHORTCUT_UNREACHABLE if !gnome_shortcut::applies() => {
            evdev_preset().is_some_and(|preset| shortcut_unreachable(&app, preset))
                || held_shortcut(&app).is_some()
        }
        SHORTCUT_UNREACHABLE | SHORTCUT_SHARED => stop_shortcut_setup_issue(&app).is_some(),
        _ => true,
    })
}

/// The popover has said these for long enough to be read.
#[tauri::command(async)]
fn forget_unshown_notices(notices: Vec<String>) {
    if let Ok(mut unshown) = UNSHOWN_NOTICES.lock() {
        unshown.retain(|notice| !notices.contains(&popover_line(notice)));
    }
}

fn popover_line((title, body): &(String, String)) -> String {
    format!("{title}. {body}")
}

/// The kept notices that still say something true. The others are forgotten.
fn notices_that_hold(holds: impl Fn(&str) -> bool) -> Vec<String> {
    let notices = UNSHOWN_NOTICES.lock().map(|notices| notices.clone());
    let mut notices = notices.unwrap_or_default();
    notices.retain(|(title, body)| {
        let names_review = *title == SAVED_IN_REVIEW.0 || *body == window_restarted_notice(true);
        // The person may have found Review in the tray's menu.
        let holds = holds(title) && (!names_review || crash_recovery::waiting());
        if !holds {
            forget_unshown_notice(title);
        }
        holds
    });
    notices.iter().map(popover_line).collect()
}

fn send_notification(summary: &str, body: &str) {
    let summary = summary.to_string();
    let body = body.to_string();
    tauri::async_runtime::spawn_blocking(move || {
        if deliver_notification(&summary, &body).is_err() {
            keep_unshown_notice(&summary, &body);
        }
    });
}

/// For what is only worth knowing now, or what the person who has VOCO's window
/// open knows from it.
fn send_passing_notification(summary: &str, body: &str) {
    let summary = summary.to_string();
    let body = body.to_string();
    tauri::async_runtime::spawn_blocking(move || deliver_notification(&summary, &body));
}

fn deliver_notification(summary: &str, body: &str) -> Result<(), String> {
    #[cfg(target_os = "linux")]
    match desktop_notifications::send(summary, body) {
        Ok(()) => trace_hotkey_event("desktop_notification_accepted", None),
        Err(error) => {
            trace_hotkey_event(error.event(), None);
            warn!("Desktop notification failed: {}", error.event());
            return Err(error.event().into());
        }
    }
    Ok(())
}

/// Nothing takes the shortcut, or the focused app takes it too, or a new one
/// wasn't taken. Where no notification says so, the popover does while it holds.
const SHORTCUT_UNREACHABLE: &str = "Your shortcut can't reach VOCO yet";
const SHORTCUT_SHARED: &str = "Your shortcut also reached the app";
const SHORTCUT_KEPT: &str = "VOCO kept your shortcut";

const SAVED_IN_REVIEW: (&str, &str) = (
    "Dictation saved in Review",
    "VOCO closed before your last dictation ended. Open VOCO and choose Review to copy what it heard.",
);

/// Says that a dictation VOCO ended in the middle of is in Review. Nobody was
/// there to say so then. A desktop may never have a notification service, so
/// the popover says it until one comes.
fn announce_review() {
    if !crash_recovery::take_unannounced() {
        return;
    }
    keep_unshown_notice(SAVED_IN_REVIEW.0, SAVED_IN_REVIEW.1);
    let notify = || {
        if forget_unshown_notice(SAVED_IN_REVIEW.0) {
            send_notification(SAVED_IN_REVIEW.0, SAVED_IN_REVIEW.1);
        }
    };
    #[cfg(target_os = "linux")]
    desktop_notifications::when_served(notify);
    #[cfg(not(target_os = "linux"))]
    notify();
}

/// Fails where the desktop shows no notifications, as Sway and Hyprland
/// without a notification service, so the window can keep a notice that says
/// where the words went. What `lasts` beyond the next dictation is kept here.
#[tauri::command]
async fn show_notification(summary: String, body: String, lasts: bool) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        deliver_notification(&summary, &body).inspect_err(|_| {
            if lasts {
                keep_unshown_notice(&summary, &body);
            }
        })
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
fn open_external_url(url: String) -> Result<(), String> {
    if !is_allowed_external_url(&url) {
        return Err("Only VOCO release and desktop setup URLs are supported".to_string());
    }

    // The window shows the address, so the person can open the page by hand.
    process_runner::spawn_desktop_launcher(process_runner::command("xdg-open").arg(&url)).map_err(
        |error| {
            log::warn!("Could not open a page in the browser: {error}");
            format!("VOCO couldn't open this page in your browser: {url}")
        },
    )?;
    Ok(())
}

/// Help's Report a problem: VOCO's bug form in the person's browser, with the
/// version, the package and the desktop filled in (problem_report.rs). The
/// address is built here, never taken from the window. Off the GTK main thread,
/// as naming the package can ask two package databases.
#[tauri::command(async)]
fn open_problem_report() -> Result<(), String> {
    let url = problem_report::url_for_this_installation(&current_desktop(), trace_session_label());
    process_runner::spawn_desktop_launcher(process_runner::command("xdg-open").arg(&url))
        .map_err(|error| format!("VOCO couldn't open the form in your browser: {error}"))?;
    Ok(())
}

#[tauri::command(async)]
fn get_desktop_input_status(app: tauri::AppHandle) -> insertion::DesktopInputStatus {
    with_panel_recommendation(&app, insertion::desktop_input_status())
}

/// The GNOME companion keeps the shortcut out of the focused app. It is a
/// recommendation only: dictation works without it.
fn with_panel_recommendation(
    app: &tauri::AppHandle,
    mut input: insertion::DesktopInputStatus,
) -> insertion::DesktopInputStatus {
    if input.available {
        if let Some((detail, waits_for)) = shortcut_setup_note(app) {
            input.detail = detail;
            input.setup_area = Some(shortcut_setup_area());
            input.shortcut_waits_for = waits_for;
        }
    }
    input
}

/// What setup and Settings say about the saved chord: that nothing takes it
/// yet, with what it waits for, or else that the focused app takes it too.
/// Told that the chord "also reaches the app", a person presses it, and before
/// a fresh install's panel has loaded nothing happens.
fn shortcut_setup_note(app: &tauri::AppHandle) -> Option<(String, Option<&'static str>)> {
    #[cfg(target_os = "linux")]
    if !gnome_shortcut::applies() {
        let hotkey = tray::current_hotkey(app).unwrap_or_else(|_| DEFAULT_HOTKEY.into());
        if let Some(preset) = wayland_preset(is_wayland_session(), &hotkey) {
            if shortcut_unreachable(app, preset) {
                let status = panel_setup::cached_check();
                let waits_for = panel_setup::shortcut_waits_for(&status);
                return panel_setup::unreachable_shortcut_detail(
                    preset.label(),
                    status,
                    false,
                    login_start::compositor(),
                )
                .map(|detail| (detail, Some(waits_for)));
            }
            // VOCO's own chord is observed by nothing here, so no app takes
            // it either: the desktop's binding is the whole shortcut.
            if evdev_keyboards_for(preset) == Some(0) && desktop_binding_is_the_shortcut() {
                return None;
            }
        }
    }
    stop_shortcut_setup_issue(app).map(|detail| (detail, None))
}

/// Where setup fixes the shortcut: GNOME's own setup step in the snap on
/// GNOME Wayland, else the panel.
fn shortcut_setup_area() -> &'static str {
    #[cfg(target_os = "linux")]
    if gnome_shortcut::applies() {
        return "portal";
    }
    "panel"
}

/// The snap's shortcut on GNOME Wayland: None once VOCO's GNOME shortcut or
/// the companion holds the chord. Nothing else there does.
#[cfg(target_os = "linux")]
fn gnome_shortcut_issue(app: &tauri::AppHandle, hotkey: &str) -> Option<String> {
    if gnome_shortcut::present(hotkey) || panel::reserves_current_shortcut(app) {
        return None;
    }
    Some(if gnome_shortcut::available() {
        format!("{hotkey} doesn't reach VOCO yet. Choose Add {hotkey}, and VOCO adds it to GNOME's keyboard shortcuts.")
    } else {
        format!("{hotkey} doesn't reach VOCO yet. In GNOME Settings, under Keyboard, add a custom shortcut for {hotkey} that runs voco --toggle.")
    })
}

/// What the snap's GNOME setup shows: whether GNOME lets VOCO type, and
/// whether its keyboard shortcuts hold VOCO's.
#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct PortalSetupStatus {
    /// The snap on GNOME Wayland, where this setup applies.
    applies: bool,
    typing_allowed: bool,
    /// The companion types instead.
    panel_attached: bool,
    /// The companion also holds the saved chord. One before version 23
    /// holds only Alt chords.
    panel_holds_shortcut: bool,
    /// VOCO can keep its shortcut in GNOME's keyboard shortcuts.
    shortcut_available: bool,
    /// GNOME's keyboard shortcuts hold VOCO's, for the saved chord. GNOME
    /// Settings can remove it, so this asks GNOME each time.
    shortcut_bound: bool,
}

#[cfg(target_os = "linux")]
fn portal_setup_status(app: &tauri::AppHandle, hotkey: &str) -> PortalSetupStatus {
    let applies = portal_keys::applies();
    PortalSetupStatus {
        applies,
        typing_allowed: applies && portal_keys::allowed(),
        panel_attached: panel::is_attached(),
        panel_holds_shortcut: panel::reserves_current_shortcut(app),
        shortcut_available: gnome_shortcut::available(),
        shortcut_bound: gnome_shortcut::present(hotkey),
    }
}

#[cfg(not(target_os = "linux"))]
fn portal_setup_status(_app: &tauri::AppHandle, _hotkey: &str) -> PortalSetupStatus {
    PortalSetupStatus {
        applies: false,
        typing_allowed: false,
        panel_attached: false,
        panel_holds_shortcut: false,
        shortcut_available: false,
        shortcut_bound: false,
    }
}

fn configured_or_default_hotkey(app: &tauri::AppHandle) -> String {
    tray::current_hotkey(app).unwrap_or_else(|_| DEFAULT_HOTKEY.into())
}

#[tauri::command(async)]
fn get_portal_setup_status(app: tauri::AppHandle) -> PortalSetupStatus {
    portal_setup_status(&app, &configured_or_default_hotkey(&app))
}

/// Setup's and Settings' Allow typing: GNOME shows its dialog once.
#[tauri::command(async)]
fn allow_portal_typing(app: tauri::AppHandle) -> Result<PortalSetupStatus, String> {
    #[cfg(target_os = "linux")]
    portal_keys::allow()?;
    Ok(portal_setup_status(
        &app,
        &configured_or_default_hotkey(&app),
    ))
}

/// Setup, by itself, and Settings' Add button: VOCO's shortcut joins GNOME's
/// keyboard shortcuts with the saved keys, which asks nobody. Refused, with
/// what uses them, when something else in GNOME does.
#[tauri::command(async)]
fn hold_gnome_shortcut(app: tauri::AppHandle) -> Result<PortalSetupStatus, String> {
    let hotkey = configured_or_default_hotkey(&app);
    #[cfg(target_os = "linux")]
    gnome_shortcut::hold(&hotkey)?;
    Ok(portal_setup_status(&app, &hotkey))
}

/// Setup's other shortcuts, offered when GNOME can't hold the saved one:
/// saves the choice, and GNOME's keyboard shortcuts take it with the save.
/// Refused, with what uses those keys too, nothing changes.
#[tauri::command(async)]
fn choose_gnome_shortcut(
    app: tauri::AppHandle,
    hotkey: String,
) -> Result<PortalSetupStatus, String> {
    let hotkey = hotkey.trim().to_owned();
    validate_dictation_hotkey(&hotkey)?;
    persist_config_patch(&app, AppConfigPatch::with_hotkey(hotkey.clone()), true)?;
    Ok(portal_setup_status(&app, &hotkey))
}

/// A preset chosen in the tray's menu. A change that didn't happen says why:
/// the menu has nowhere to show it, and in the snap GNOME refuses keys
/// something else uses.
pub(crate) fn change_hotkey_from_tray(app: &tauri::AppHandle, hotkey: &str) {
    match change_hotkey_runtime(app, hotkey) {
        Ok(_) => {
            forget_unshown_notice(SHORTCUT_KEPT);
        }
        Err(error) => {
            error!("Failed to change hotkey: {error}");
            send_notification(SHORTCUT_KEPT, &error);
        }
    }
}

/// A desktop dictation starts: open the snap's typing session, if it types
/// through GNOME's portal. Its end closes when VOCO returns to idle.
#[tauri::command]
fn begin_desktop_typing() {
    #[cfg(target_os = "linux")]
    portal_keys::begin();
}

#[tauri::command(async)]
fn get_panel_setup_status() -> Result<panel_setup::PanelSetupStatus, String> {
    let status = panel_setup::check(false);
    panel_setup::invalidate_check();
    status
}

#[tauri::command(async)]
fn enable_gnome_panel() -> Result<panel_setup::PanelSetupStatus, String> {
    let status = panel_setup::check(true);
    panel_setup::invalidate_check();
    status
}

#[tauri::command(async)]
fn get_desktop_paste_status() -> insertion::DesktopPasteStatus {
    insertion::desktop_paste_diagnostics().1
}

fn stop_shortcut_setup_issue(app: &tauri::AppHandle) -> Option<String> {
    let hotkey = tray::current_hotkey(app).unwrap_or_else(|_| DEFAULT_HOTKEY.into());
    // The snap on GNOME Wayland holds any chord, a preset or not, through
    // GNOME's keyboard shortcuts or the companion.
    #[cfg(target_os = "linux")]
    if gnome_shortcut::applies() {
        return gnome_shortcut_issue(app, &hotkey);
    }
    let preset = wayland_preset(is_wayland_session(), &hotkey)?;
    panel_setup::stop_shortcut_setup_detail(
        preset.label(),
        panel_setup::cached_check(),
        panel::is_attached(),
        login_start::compositor(),
    )
}

#[tauri::command(async)]
async fn paste_desktop_text(
    text: String,
    correlation: Option<insertion::PasteCorrelation>,
) -> Result<insertion::InsertionResult, insertion::InsertionError> {
    // Helpers and the modifier wait block. Keep the UI/capture IPC event loop
    // responsive while the native transaction settles.
    tauri::async_runtime::spawn_blocking(move || {
        insertion::correlated_desktop_paste(&text, correlation.as_ref())
    })
    .await
    .map_err(|_| insertion::InsertionError {
        outcome: insertion::DeliveryOutcome::Uncertain,
        message: "Input task interrupted; review retained text before retrying.".into(),
        clipboard_changed: true,
        held_back: None,
        updated: false,
    })?
}

/// Leave undelivered dictation on the clipboard without sending any keys.
/// `session` is the dictation's, whose last paste goes in front of the text
/// while no app has read it; returns whether it did.
#[tauri::command(async)]
async fn copy_desktop_text(
    text: String,
    session: Option<String>,
) -> Result<bool, insertion::InsertionError> {
    tauri::async_runtime::spawn_blocking(move || {
        insertion::copy_desktop_text(&text, session.as_deref())
    })
    .await
    .map_err(|_| insertion::InsertionError {
        outcome: insertion::DeliveryOutcome::Uncertain,
        message: "Copy task interrupted; check the clipboard before pasting.".into(),
        clipboard_changed: true,
        held_back: None,
        updated: false,
    })?
}

/// Whether no app has taken the last paste of a dictation, which is then still
/// on the clipboard. Waits for a busy app first.
#[tauri::command(async)]
async fn desktop_paste_unread(session: String) -> bool {
    tauri::async_runtime::spawn_blocking(move || insertion::desktop_paste_unread(&session))
        .await
        .unwrap_or(false)
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct RuntimeDiagnostics {
    #[serde(flatten)]
    insertion: insertion::RuntimeDiagnostics,
    ibus_shortcut: ibus_shortcut::IbusShortcutStatus,
    shortcut: shortcut_readiness::Status,
    desktop_paste: insertion::DesktopPasteStatus,
    desktop_input: insertion::DesktopInputStatus,
}

struct BrowserIntegration(Option<browser_broker::BrowserBroker>);

/// Browser field commands act only on the broker's current session. Any other
/// session gets this error, which stops its delivery; Stop copies the rest.
const NO_BROWSER_FIELD: &str = "No enabled browser field is taking this dictation.";

impl BrowserIntegration {
    fn session(&self, id: u64) -> Option<&browser_broker::BrowserBroker> {
        self.0
            .as_ref()
            .filter(|broker| broker.get_status().session_id == Some(id))
    }
}

#[tauri::command(async)]
fn get_runtime_diagnostics(
    app: tauri::AppHandle,
    state: tauri::State<'_, ibus_shortcut::IbusShortcutService>,
) -> RuntimeDiagnostics {
    let ibus_shortcut = state.status();
    let (insertion, desktop_input, desktop_paste) = insertion::runtime_input_diagnostics();
    #[cfg(target_os = "linux")]
    let panel_reserved = panel::reserves_current_shortcut(&app);
    #[cfg(not(target_os = "linux"))]
    let panel_reserved = false;
    RuntimeDiagnostics {
        insertion,
        shortcut: shortcut_runtime_status(ibus_shortcut.available, panel_reserved),
        ibus_shortcut,
        desktop_paste,
        desktop_input: with_panel_recommendation(&app, desktop_input),
    }
}

#[cfg(target_os = "linux")]
fn gnome_shortcut_holds(hotkey: &str) -> bool {
    gnome_shortcut::present(hotkey)
}

#[cfg(not(target_os = "linux"))]
fn gnome_shortcut_holds(_hotkey: &str) -> bool {
    false
}

fn shortcut_runtime_status(
    bridge_available: bool,
    panel_reserved: bool,
) -> shortcut_readiness::Status {
    // Before the config lock, both: a companion check that isn't cached asks
    // GNOME, and whether tray icons show is asked over the session bus and in X.
    let desktop_binding = desktop_binding();
    let tray_start = tray_starts_dictation();
    let unknown = || shortcut_readiness::Status {
        hotkey: String::new(),
        route: None,
        state: "unknown",
        detail: "Shortcut configuration is unavailable.",
        by_hand: login_start::compositor(),
        tray_start,
    };
    // Match the writer's lock order and keep config/runtime observations within
    // one committed generation. This read never registers or arms a shortcut.
    let Ok(_guard) = CONFIG_WRITE_LOCK.lock() else {
        return unknown();
    };
    let Ok(config) = AppConfig::load() else {
        return unknown();
    };
    if validate_loaded_config(&config).is_err() {
        return unknown();
    }
    let Ok(plugin) = REGISTERED_PLUGIN_SHORTCUT.lock() else {
        return unknown();
    };
    let now = shortcut_monotonic_ms();
    let evdev_preset = evdev_preset();
    SHORTCUT_OBSERVATIONS.status(shortcut_readiness::Snapshot {
        hotkey: &config.hotkey,
        revision: CONFIG_REVISION.load(Ordering::SeqCst),
        now,
        renderer_current: FRONTEND_HOTKEY_HANDLER_READY.load(Ordering::SeqCst)
            && now < SHORTCUT_HEARTBEAT_DUE_MS.load(Ordering::SeqCst),
        consuming_lease: IBUS_SHORTCUT_LEASE.has_authority(now),
        plugin_hotkey: plugin.as_ref().map(|binding| binding.hotkey.as_str()),
        use_evdev: USE_EVDEV_HOTKEY.load(Ordering::SeqCst),
        evdev_preset,
        evdev_keyboards: evdev_preset.and_then(evdev_keyboards_for),
        configured_preset: Preset::of(&config.hotkey),
        bridge_available,
        panel_reserved,
        gnome_bound: gnome_shortcut_holds(&config.hotkey),
        desktop_binding,
        x11: !is_wayland_session(),
        compositor: login_start::compositor(),
        tray_start,
    })
}

#[tauri::command(async)]
fn start_browser_field(
    browser: tauri::State<'_, BrowserIntegration>,
    session_id: u64,
    trigger_id: String,
) -> Result<browser_broker::BrowserStatus, String> {
    if !trigger_id.starts_with("browser:") {
        return Err(NO_BROWSER_FIELD.to_string());
    }
    browser
        .0
        .as_ref()
        .ok_or("The local browser integration is unavailable.")?
        .start(session_id, &trigger_id)
        // The person reads what to do instead (dictationRecording.ts).
        .inspect_err(|error| warn!("Browser field refused: {error}"))
}

#[tauri::command(async)]
fn append_browser_field(
    browser: tauri::State<'_, BrowserIntegration>,
    session_id: u64,
    expected_committed_text: String,
    append_text: String,
) -> Result<browser_broker::BrowserStatus, String> {
    browser.session(session_id).ok_or(NO_BROWSER_FIELD)?.append(
        session_id,
        &expected_committed_text,
        &append_text,
    )
}

#[tauri::command(async)]
fn cancel_browser_field(
    browser: tauri::State<'_, BrowserIntegration>,
    session_id: u64,
) -> Result<browser_broker::BrowserStatus, String> {
    browser
        .session(session_id)
        .ok_or(NO_BROWSER_FIELD)?
        .cancel(session_id)
}

#[tauri::command(async)]
fn release_browser_recording(
    browser: tauri::State<'_, BrowserIntegration>,
    trigger_id: String,
) -> Result<(), String> {
    if let Some(broker) = &browser.0 {
        broker.release(&trigger_id)?;
    }
    Ok(())
}

fn main_window(app: &tauri::AppHandle) -> Result<tauri::WebviewWindow<tauri::Wry>, String> {
    app.get_webview_window("main")
        .ok_or_else(|| "Window 'main' not found".to_string())
}

/// Whether hiding VOCO's window unmaps it, which only a Wayland session's
/// does. An X11 session's stays mapped, 1 px and off-screen, whichever
/// recorder runs: the window records there where VOCO's own recorder can't
/// (native_capture_commands.rs), that choice is made after the window is,
/// and how VOCO places, sizes and focuses its windows on X11 was measured
/// with the window mapped. Unmapped, the first popover of GNOME's X11
/// session stayed open when the person clicked elsewhere.
fn hidden_window_unmaps() -> bool {
    is_wayland_session() && cfg!(all(target_os = "linux", feature = "native-capture"))
}

fn hide_overlay_window(window: &tauri::WebviewWindow<tauri::Wry>) -> Result<(), String> {
    // The popover's or Settings' size request would keep the window from shrinking.
    #[cfg(target_os = "linux")]
    window_size::release(window)?;
    if hidden_window_unmaps() {
        return window
            .hide()
            .map_err(|e| format!("Failed to hide VOCO window: {e}"));
    }
    #[cfg(target_os = "linux")]
    pointer_region::conceal(window)?;
    window
        .set_size(tauri::Size::Physical(tauri::PhysicalSize::new(
            HIDDEN_WINDOW_SIZE,
            HIDDEN_WINDOW_SIZE,
        )))
        .map_err(|e| format!("Failed to shrink overlay window: {e}"))?;

    window
        .set_position(tauri::Position::Physical(tauri::PhysicalPosition::new(
            HIDDEN_WINDOW_POS_X,
            HIDDEN_WINDOW_POS_Y,
        )))
        .map_err(|e| format!("Failed to move overlay window off-screen: {e}"))?;

    // Mapped, the hidden window could keep the keyboard it had while shown.
    #[cfg(target_os = "linux")]
    window_focus::hidden(window);
    Ok(())
}

#[tauri::command]
fn hide_status_overlay(app: tauri::AppHandle) -> Result<(), String> {
    #[cfg(target_os = "linux")]
    setup_window::hidden();
    let window = main_window(&app)?;
    hide_overlay_window(&window)
}

/// Whether clicks pass through VOCO's window: true while it is hidden. The
/// renderer asks here, never the window's own `setIgnoreCursorEvents`, which
/// removes the X11 input shape (`pointer_region.rs`).
#[tauri::command]
fn set_window_click_through(app: tauri::AppHandle, click_through: bool) -> Result<(), String> {
    // The renderer's first step as it shows a surface, before it sizes, places
    // and presents the window.
    #[cfg(target_os = "linux")]
    if !click_through {
        window_focus::showing();
    }
    let window = main_window(&app)?;
    set_click_through(&window, click_through)
}

/// Raises VOCO's window and asks for the keyboard. The renderer asks here,
/// never the window's own `setFocus`, which on X11 sends the time of the last
/// click in VOCO's own window (`window_focus.rs`).
#[tauri::command]
fn present_window(app: tauri::AppHandle) -> Result<(), String> {
    #[cfg(target_os = "linux")]
    setup_window::shown();
    let window = main_window(&app)?;
    #[cfg(target_os = "linux")]
    return window_focus::present(&window);
    #[cfg(not(target_os = "linux"))]
    window
        .set_focus()
        .map_err(|e| format!("Failed to focus VOCO's window: {e}"))
}

/// Keeps VOCO's window at this size, in device pixels: the popover's while
/// it shows, Settings' while its resize settles. The renderer asks here
/// before it resizes the window: on X11 a resize alone can be lost to the
/// move that follows it (`window_size.rs`).
#[cfg(target_os = "linux")]
#[tauri::command]
fn fix_window_size(
    app: tauri::AppHandle,
    width: u32,
    height: u32,
    hold: window_size::Hold,
) -> Result<(), String> {
    window_size::fix(&main_window(&app)?, width, height, hold)
}

#[cfg(not(target_os = "linux"))]
#[tauri::command]
fn fix_window_size(
    app: tauri::AppHandle,
    width: u32,
    height: u32,
    hold: String,
) -> Result<(), String> {
    let _ = (main_window(&app)?, width, height, hold);
    Ok(())
}

fn set_click_through(
    window: &tauri::WebviewWindow<tauri::Wry>,
    click_through: bool,
) -> Result<(), String> {
    #[cfg(target_os = "linux")]
    return pointer_region::apply(
        window,
        pointer_region::PointerRegion::from_click_through(click_through),
    );
    #[cfg(not(target_os = "linux"))]
    window
        .set_ignore_cursor_events(click_through)
        .map_err(|e| format!("Failed to set VOCO's pointer region: {e}"))
}

#[cfg(target_os = "linux")]
fn grant_webview_permissions(app: &tauri::App) {
    use glib::object::Cast;
    use webkit2gtk::PermissionRequestExt;
    use webkit2gtk::UserMediaPermissionRequestExt;
    use webkit2gtk::WebViewExt;

    if let Some(window) = app.get_webview_window("main") {
        window
            .with_webview(move |wv| {
                let Ok(webview) = wv.inner().clone().downcast::<webkit2gtk::WebView>() else {
                    warn!("Failed to downcast webview for permission hookup");
                    return;
                };
                webview.connect_permission_request(
                    |_wv, request: &webkit2gtk::PermissionRequest| {
                        if let Some(user_media_request) =
                            request.downcast_ref::<webkit2gtk::UserMediaPermissionRequest>()
                        {
                            let wants_audio = user_media_request.is_for_audio_device();
                            let wants_video = user_media_request.is_for_video_device();

                            if wants_audio && !wants_video {
                                request.allow();
                            } else {
                                request.deny();
                            }
                            true
                        } else {
                            false
                        }
                    },
                );
            })
            .ok();
    }
}

// WebKit runs the window's page in a process of its own. When that process
// crashes, the renderer that runs dictation is gone while VOCO keeps running,
// so the window loads again, and the page load resets what the old renderer
// held. A page that crashes as it loads would do so for ever, so the reloads
// stop after a few.
const WEB_PROCESS_RELOADS: usize = 3;
const WEB_PROCESS_RELOAD_WINDOW: std::time::Duration = std::time::Duration::from_secs(300);

/// Whether the window may load again now, given when it last did.
fn web_process_reload_allowed(
    reloads: &mut std::collections::VecDeque<Instant>,
    now: Instant,
) -> bool {
    while reloads
        .front()
        .is_some_and(|reload| now.duration_since(*reload) >= WEB_PROCESS_RELOAD_WINDOW)
    {
        reloads.pop_front();
    }
    if reloads.len() >= WEB_PROCESS_RELOADS {
        return false;
    }
    reloads.push_back(now);
    true
}

/// What a crashed window that loads again says about the dictation it ended,
/// given whether that dictation's text is in Review.
fn window_restarted_notice(heard: bool) -> &'static str {
    if heard {
        "VOCO's window stopped unexpectedly and has restarted. Open VOCO and choose Review to copy what it heard."
    } else {
        "VOCO's window stopped unexpectedly and has restarted. Check your text field before you start again."
    }
}

/// The same for a window that stays closed. Only the next VOCO can show Review,
/// and it doesn't announce the words again, so this names it whichever crash
/// left them there. GNOME without the panel or a tray shows no menu to quit
/// VOCO from.
fn window_closed_notice() -> &'static str {
    if crash_recovery::waiting() {
        "Its window keeps closing. Quit VOCO from its menu, or sign out and back in, then open it again and choose Review to copy what it heard."
    } else {
        "Its window keeps closing. Quit VOCO from its menu, or sign out and back in, then open it again."
    }
}

/// Puts the window away for good: no page is left to hide it. Shown, its last
/// picture would stay over the person's apps, with buttons that do nothing.
/// Hidden but mapped, as on X11, it would keep the keyboard it got during a
/// dictation. Nothing records in it any more, so it needn't stay mapped.
#[cfg(target_os = "linux")]
fn put_window_away(app: &tauri::AppHandle) {
    setup_window::gone();
    let hidden = main_window(app).and_then(|window| window.hide().map_err(|e| e.to_string()));
    if let Err(error) = hidden {
        warn!("Failed to put VOCO's window away: {error}");
    }
}

/// Said when VOCO gives up on its window, and again when the person then asks
/// for something only the window could do, which would otherwise do nothing.
pub(crate) fn say_window_closed() {
    send_notification("VOCO stopped working", window_closed_notice());
}

#[cfg(target_os = "linux")]
fn reload_when_web_process_stops(app: &tauri::App) {
    use glib::object::Cast;
    use webkit2gtk::{WebProcessTerminationReason, WebViewExt};

    let handle = app.handle().clone();
    if let Some(window) = app.get_webview_window("main") {
        window
            .with_webview(move |wv| {
                let Ok(webview) = wv.inner().clone().downcast::<webkit2gtk::WebView>() else {
                    warn!("Failed to downcast webview for web process recovery");
                    return;
                };
                let reloads = std::cell::RefCell::new(std::collections::VecDeque::new());
                webview.connect_web_process_terminated(move |webview, reason| {
                    // A process ended through WebKit's API was ended on purpose, and
                    // a signal that ends VOCO can end the window's process first.
                    if matches!(reason, WebProcessTerminationReason::TerminatedByApi)
                        || shutdown_signal::received()
                    {
                        return;
                    }
                    let interrupted = tray::dictation_active(&handle);
                    let heard = crash_recovery::window_died();
                    // Only a dictation that listened is one the person may be
                    // about to stop. While its last words go out the status
                    // doesn't say who ended it, and mostly they did.
                    let listened = tray::recording(&handle);
                    renderer_not_ready();
                    // Before the reload, whose page load comes only once a new
                    // web process is up: until then the engine would take a
                    // press and drop it with the channel.
                    close_ibus_channel(&handle);
                    if web_process_reload_allowed(&mut reloads.borrow_mut(), Instant::now()) {
                        warn!("VOCO's window stopped ({reason:?}), so it loads again");
                        trace_hotkey_event("web_process_reloaded", None);
                        webview.reload();
                        if listened {
                            if let Ok(mut lost) = DICTATION_LOST_AT.lock() {
                                *lost = Some(Instant::now());
                            }
                        }
                        // The renderer that would say so is gone.
                        if interrupted || heard {
                            send_notification("Dictation interrupted", window_restarted_notice(heard));
                        }
                    } else {
                        error!(
                            "VOCO's window stopped ({reason:?}) again after {WEB_PROCESS_RELOADS} reloads in five minutes, so it stays closed"
                        );
                        // No page load follows to end what the window held.
                        renderer_replaced(&handle);
                        if let Err(error) = tray::window_closed(&handle) {
                            warn!("{error}");
                        }
                        put_window_away(&handle);
                        say_window_closed();
                    }
                });
            })
            .ok();
    }
}

// --- Bundled speech-runtime readiness ---

/// Help's desktop setup link. The renderer and the installer carry the same URL,
/// and its anchor names a heading of docs/platform/README.md; a test checks both.
const DESKTOP_SETUP_GUIDE: &str =
    "https://github.com/sergiopesch/voco/blob/master/docs/platform/README.md#wayland-paste-keys";
/// The snap's: its section of docs/install.md, since the packages' guide is
/// about /dev/uinput, which the snap doesn't use.
const SNAP_SETUP_GUIDE: &str =
    "https://github.com/sergiopesch/voco/blob/master/docs/install.md#snap-store";

/// A VOCO release's page on GitHub. Its tag is `voco.` and a version of
/// digits, letters, dots and hyphens: the address comes from GitHub's answer
/// or the update cache, and a tag with `../` segments, a query or a fragment
/// would open another page of github.com under VOCO's name.
fn is_release_page(url: &str) -> bool {
    url.strip_prefix("https://github.com/sergiopesch/voco/releases/tag/voco.")
        .is_some_and(|version| {
            version.len() <= 64
                && version.starts_with(|first: char| first.is_ascii_digit())
                && version
                    .bytes()
                    .all(|byte| byte.is_ascii_alphanumeric() || byte == b'.' || byte == b'-')
        })
}

fn is_allowed_external_url(url: &str) -> bool {
    url == DESKTOP_SETUP_GUIDE
        || url == SNAP_SETUP_GUIDE
        || url == panel_setup::COMPANION_PAGE
        || is_release_page(url)
}

fn prepare_model_at_startup(app: &tauri::AppHandle) -> Result<(), String> {
    // The runtime would fail on this processor, so no worker starts and the
    // reason replaces the generic speech model warning.
    if let Some(problem) = processor::speech_problem() {
        tray::update_model_download_status(app, tray::ModelDownloadStatus::UnsupportedProcessor);
        send_notification("Processor not supported", problem);
        return Ok(());
    }
    info!("Preparing bundled Nemotron streaming model at startup");
    speech_stream::warmup(app)?;
    info!("Bundled Nemotron streaming model ready");
    Ok(())
}

fn shortcut_monotonic_ms() -> i64 {
    shortcut_monotonic_ms_at(Instant::now())
}

fn shortcut_monotonic_ms_at(at: Instant) -> i64 {
    let elapsed = at.saturating_duration_since(*TRACE_START);
    i64::try_from(elapsed.as_millis()).unwrap_or(i64::MAX)
}

fn shortcut_heartbeat_is_current(last: i64, now: i64) -> bool {
    last >= 0 && now >= last && now.saturating_sub(last) < 3000
}

/// The pause until the page's next heartbeat. The first after a load is
/// followed by another soon, whatever is needed.
fn heartbeat_pace(first: bool, needed: bool) -> i64 {
    if first || needed {
        HEARTBEAT_MS
    } else {
        HEARTBEAT_AT_REST_MS
    }
}

/// Asks a page that rests for its heartbeat once something acts on it, and
/// again every half second until it comes. An engine that starts is then armed
/// as soon as before, and never on an old word.
#[derive(Default)]
struct HeartbeatAsks {
    asked: Option<i64>,
}

impl HeartbeatAsks {
    fn due(&mut self, needed: bool, last: i64, now: i64) -> bool {
        // A heartbeat of the faster pace is never this old.
        if !needed || last < 0 || now.saturating_sub(last) < HEARTBEAT_MS * 3 / 2 {
            self.asked = None;
            return false;
        }
        if self
            .asked
            .is_some_and(|asked| now.saturating_sub(asked) < HEARTBEAT_MS / 2)
        {
            return false;
        }
        self.asked = Some(now);
        true
    }
}

/// How long a Chromium start waits for a page that rested. Its field stays open
/// for 2 s, and the page still has to claim it.
const START_HEARTBEAT_WAIT_MS: i64 = 1_000;

/// Whether the page is there to take a start from Chromium. The first press can
/// come right after the tab is turned on, before the listener has seen that tab
/// and asked a page that rests. So a start asks by itself and waits for the
/// answer, and still never goes out on an old word. A page that is gone isn't
/// asked.
fn page_takes_start(
    last: impl Fn() -> i64,
    now: impl Fn() -> i64,
    ask: impl FnOnce(),
    wait: impl Fn(),
) -> bool {
    let current = || shortcut_heartbeat_is_current(last(), now());
    if !current() && last() >= 0 {
        ask();
        let asked = now();
        while !current() && last() >= 0 && now() - asked < START_HEARTBEAT_WAIT_MS {
            wait();
        }
    }
    current()
}

/// Whether a Chromium tab, or a Stop from one, may need the page's word.
fn browser_needs_heartbeat(app: &tauri::AppHandle) -> bool {
    BROWSER_EVENT_DELIVERY.stop_waits()
        || app
            .try_state::<BrowserIntegration>()
            .and_then(|browser| browser.0.as_ref().map(|broker| broker.may_be_connected()))
            .unwrap_or(false)
}

/// Until a renderer says its handler is ready, toggles wait for it instead of
/// reaching a page that is gone or still loading.
fn renderer_not_ready() {
    FRONTEND_HOTKEY_HANDLER_READY.store(false, Ordering::SeqCst);
    SHORTCUT_RENDERER_HEARTBEAT_MS.store(-1, Ordering::SeqCst);
    SHORTCUT_OBSERVATIONS.clear_poll();
}

/// The page that ran dictation is gone: its unfinished entry moves to Review,
/// and its capture and Chromium exact-field session end.
fn renderer_replaced(app: &tauri::AppHandle) {
    renderer_not_ready();
    // Journal writes from the previous renderer become stale.
    let epoch = RENDERER_EPOCH.fetch_add(1, Ordering::SeqCst) + 1;
    if let Err(error) = crash_recovery::renderer_restarted(epoch) {
        log::warn!("Renderer crash recovery could not be prepared: {error}");
    }
    native_capture_commands::reset_renderer();
    #[cfg(target_os = "linux")]
    portal_keys::renderer_replaced();
    let browser = app.try_state::<BrowserIntegration>();
    if let Some(broker) = browser.as_ref().and_then(|browser| browser.0.as_ref()) {
        broker.renderer_replaced();
    }
}

/// Returns how many milliseconds the page waits before it says so again.
#[tauri::command]
fn refresh_shortcut_heartbeat(app: tauri::AppHandle, ready: bool) -> i64 {
    if !ready {
        renderer_not_ready();
        return HEARTBEAT_MS;
    }
    FRONTEND_HOTKEY_HANDLER_READY.store(true, Ordering::SeqCst);
    let now = shortcut_monotonic_ms();
    let last = SHORTCUT_RENDERER_HEARTBEAT_MS.swap(now, Ordering::SeqCst);
    let pace = heartbeat_pace(last < 0, SHORTCUT_HEARTBEAT_NEEDED.load(Ordering::SeqCst));
    SHORTCUT_HEARTBEAT_DUE_MS.store(now.saturating_add(pace + 2_000), Ordering::SeqCst);
    replay_pending_browser_stops(&app);
    pace
}

#[tauri::command]
fn ack_browser_stop(trigger_id: String) -> Result<(), String> {
    let token = trigger_id
        .strip_prefix("browser:")
        .ok_or("Invalid browser recording token")?;
    if !browser_protocol::opaque_id(token) {
        return Err("Invalid browser recording token".into());
    }
    BROWSER_EVENT_DELIVERY.acknowledge_stop(&trigger_id);
    Ok(())
}

fn refresh_shortcut_config(
    cached: &mut Option<ConfigSnapshot>,
    published_revision: u64,
    read_committed: impl FnOnce() -> Result<ConfigSnapshot, String>,
) -> Result<(), String> {
    if cached
        .as_ref()
        .is_none_or(|snapshot| snapshot.revision != published_revision)
    {
        // The reader holds CONFIG_WRITE_LOCK: config and revision must come
        // from the same completed write, never a plugin registration in flight.
        *cached = Some(read_committed()?);
    }
    Ok(())
}

/// The global-shortcut plugin grabs keys through X11, where XWayland would see
/// them only over X11 apps. So it registers only outside Wayland; a Wayland
/// chord other than the evdev presets needs a desktop shortcut for
/// `voco --toggle`. It stays registered beside an armed IBus engine: X11 gives
/// a grabbed chord to VOCO alone, so no press reaches both. With the grab gone,
/// GNOME's own grab of Super took the focus from the field, which disarms the
/// engine, and a quick Super+X reached neither and typed an x.
fn should_register_shortcut_fallback(session_is_wayland: bool) -> bool {
    !session_is_wayland
}

/// The failure of a try to register the fallback, at a start, after Retry or
/// Reset, or by a pass, unless the last one failed alike. The person hears of a
/// shortcut that something else holds.
fn new_fallback_failure(app: &tauri::AppHandle, result: Result<(), String>) -> Option<String> {
    let failure = fallback_failure().changed(result)?;
    #[cfg(target_os = "linux")]
    if failure.starts_with(SHORTCUT_HELD) {
        notify_held_shortcut(app.clone());
    }
    Some(failure)
}

fn fallback_failure() -> std::sync::MutexGuard<'static, shortcut_arbitration::FallbackFailure> {
    FALLBACK_FAILURE
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Logs a warning that would come again at every try only when its words
/// change; None, for a try that worked, starts anew.
fn warn_of_change(last: &Mutex<String>, warning: Option<String>) {
    let warning = warning.unwrap_or_default();
    let mut last = last.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    if *last != warning {
        if !warning.is_empty() {
            warn!("{warning}");
        }
        *last = warning;
    }
}

fn schedule_shortcut_arbitration(
    app: &tauri::AppHandle,
    snapshot: &ConfigSnapshot,
    posts: &mut shortcut_arbitration::ArbitrationPosts,
) {
    if !posts.should_post(snapshot.revision, shortcut_monotonic_ms()) {
        return;
    }
    let handle = app.clone();
    let revision = snapshot.revision;
    let hotkey = snapshot.config.hotkey.clone();
    let _ = app.run_on_main_thread(move || {
        // Plugin registration itself marshals synchronously to this thread.
        // Never wait here for a writer that could be awaiting a plugin callback.
        let Ok(_guard) = CONFIG_WRITE_LOCK.try_lock() else {
            return;
        };
        if CONFIG_REVISION.load(Ordering::SeqCst) != revision {
            return;
        }
        let enable_plugin = should_register_shortcut_fallback(is_wayland_session());
        let result = sync_global_shortcut_binding(&handle, &hotkey, enable_plugin);
        if let Some(error) = new_fallback_failure(&handle, result) {
            warn!("Could not arbitrate consuming shortcut and global fallback: {error}");
        }
    });
}

/// Closes VOCO's channel to the IBus engine, which disarms the shortcut at
/// once, so the lease ends with the channel and evdev takes the chord again:
/// with the lease left to run out, a press while the window loaded again
/// reached only the focused app, for up to a second.
fn close_ibus_channel(app: &tauri::AppHandle) {
    app.state::<ibus_shortcut::IbusShortcutService>()
        .shutdown(|| IBUS_SHORTCUT_LEASE.channel_closed());
}

/// What makes the passes that bring back a shortcut another program let go of,
/// or that ran into a concurrent writer. None on Wayland in the snap, where
/// VOCO grabs nothing and no engine takes the shortcut.
fn shortcut_passes(snap: bool, wayland: bool) -> Option<fn(tauri::AppHandle)> {
    match (snap, wayland) {
        (false, _) => Some(start_ibus_shortcut_listener),
        // The snap ships no IBus engine.
        (true, false) => Some(start_shortcut_passes),
        (true, true) => None,
    }
}

fn start_shortcut_passes(app_handle: tauri::AppHandle) {
    std::thread::spawn(move || {
        let mut shortcut_config = None;
        let mut arbitration_posts = shortcut_arbitration::ArbitrationPosts::default();
        loop {
            std::thread::sleep(std::time::Duration::from_secs(1));
            // While the settings can't be read, the shortcut last read stays.
            let _ = refresh_shortcut_config(
                &mut shortcut_config,
                CONFIG_REVISION.load(Ordering::SeqCst),
                || get_config(false),
            );
            if let Some(snapshot) = shortcut_config.as_ref() {
                schedule_shortcut_arbitration(&app_handle, snapshot, &mut arbitration_posts);
            }
        }
    });
}

fn start_ibus_shortcut_listener(app_handle: tauri::AppHandle) {
    std::thread::spawn(move || {
        let mut shortcut_config = None;
        let mut arbitration_posts = shortcut_arbitration::ArbitrationPosts::default();
        let mut heartbeat_asks = HeartbeatAsks::default();
        // An armed engine is asked for its chord 20 times a second. One that
        // isn't there is looked for twice a second.
        let armed_pass = std::time::Duration::from_millis(50);
        let absent_pass = std::time::Duration::from_millis(500);
        let mut pass = armed_pass;
        loop {
            std::thread::sleep(std::mem::replace(&mut pass, armed_pass));
            let state = app_handle.state::<ibus_shortcut::IbusShortcutService>();
            let engine = state.may_reach_engine();
            // Also while there is no page to arm it for, as in a VOCO whose
            // window closed for good.
            if !engine {
                pass = absent_pass;
            }
            let needed = engine || browser_needs_heartbeat(&app_handle);
            SHORTCUT_HEARTBEAT_NEEDED.store(needed, Ordering::SeqCst);
            if heartbeat_asks.due(
                needed,
                SHORTCUT_RENDERER_HEARTBEAT_MS.load(Ordering::SeqCst),
                shortcut_monotonic_ms(),
            ) {
                let _ = app_handle.emit_to("main", SHORTCUT_HEARTBEAT_EVENT, ());
            }
            // Capture the observation epoch before checking renderer readiness,
            // so a reset during this iteration cannot publish an old reply.
            let observation_ticket = SHORTCUT_OBSERVATIONS.ticket();
            let now = shortcut_monotonic_ms();
            let page_is_there = if engine {
                shortcut_heartbeat_is_current(
                    SHORTCUT_RENDERER_HEARTBEAT_MS.load(Ordering::SeqCst),
                    now,
                )
            } else {
                now < SHORTCUT_HEARTBEAT_DUE_MS.load(Ordering::SeqCst)
            };
            if !FRONTEND_HOTKEY_HANDLER_READY.load(Ordering::SeqCst) || !page_is_there {
                if let Some(snapshot) = shortcut_config.as_ref() {
                    schedule_shortcut_arbitration(&app_handle, snapshot, &mut arbitration_posts);
                }
                continue;
            }
            if refresh_shortcut_config(
                &mut shortcut_config,
                CONFIG_REVISION.load(Ordering::SeqCst),
                || get_config(false),
            )
            .is_err()
            {
                if let Some(snapshot) = shortcut_config.as_ref() {
                    schedule_shortcut_arbitration(&app_handle, snapshot, &mut arbitration_posts);
                }
                continue;
            }
            let Some(snapshot) = shortcut_config.as_ref() else {
                continue;
            };
            if !engine {
                schedule_shortcut_arbitration(&app_handle, snapshot, &mut arbitration_posts);
                continue;
            }
            let observation_started = shortcut_monotonic_ms();
            SHORTCUT_OBSERVATIONS.begin_poll(observation_ticket);
            let dictating = tray::dictation_active(&app_handle);
            let result = state.poll_trigger(&snapshot.config.hotkey, dictating, || {
                IBUS_SHORTCUT_LEASE.begin_poll();
            });
            let outcome = ibus_poll_outcome(&result);
            SHORTCUT_OBSERVATIONS.poll(
                observation_ticket,
                snapshot.revision,
                &snapshot.config.hotkey,
                observation_started,
                outcome,
            );
            IBUS_SHORTCUT_LEASE.finish_poll(shortcut_monotonic_ms(), outcome);
            schedule_shortcut_arbitration(&app_handle, snapshot, &mut arbitration_posts);
            let Ok(poll) = result else {
                pass = absent_pass;
                continue;
            };
            if CONFIG_REVISION.load(Ordering::SeqCst) != snapshot.revision {
                continue;
            }
            if poll.trigger.is_some_and(|t| t.mode == "dictation") {
                eval_toggle_with_backend(&app_handle, "ibus");
            }
        }
    });
}

/// A failed poll is uncertain only when its request may have reached the engine.
fn ibus_poll_outcome(
    result: &Result<ibus_shortcut::ShortcutPoll, ibus_shortcut::ShortcutPollFailure>,
) -> shortcut_arbitration::PollOutcome {
    use shortcut_arbitration::PollOutcome;
    match result {
        Ok(poll) if poll.armed => PollOutcome::Armed,
        Ok(_) => PollOutcome::Disarmed,
        Err(failure) if failure.may_have_armed => PollOutcome::Uncertain,
        Err(_) => PollOutcome::Unavailable,
    }
}

// --- Toggle dictation via window event ---

/// Start dictation in the tray's menu.
pub fn eval_toggle(app_handle: &tauri::AppHandle) {
    eval_toggle_with_backend(app_handle, "internal");
}

// Keep passive duplicate suppression in one place so a rejected chord is visible.
// X11 owner-events=false grabs consume their key; a pending IBus poll is not a
// reason to discard that callback or to change its normal debounce behavior.
fn suppress_passive_shortcut(app_handle: &tauri::AppHandle, backend: &str) -> bool {
    #[cfg(target_os = "linux")]
    if backend == "evdev" && panel::reserves_current_shortcut(app_handle) {
        trace_hotkey_event("eval_toggle_suppressed_panel", Some(backend));
        return true;
    }
    if IBUS_SHORTCUT_LEASE.suppresses_backend(backend, shortcut_monotonic_ms()) {
        let event = "eval_toggle_suppressed_ibus";
        trace_hotkey_event(event, Some(backend));
        return true;
    }
    if backend == "global_shortcut" && IBUS_SHORTCUT_LEASE.poll_in_flight() {
        let event = "eval_toggle_x11_consumed_during_ibus_poll";
        trace_hotkey_event(event, Some(backend));
    }
    false
}

/// GNOME Settings changed the keys of the snap's shortcut
/// (gnome_shortcut.rs): VOCO's config follows, off GTK's thread. Not before
/// setup is complete: a new setup starts from VOCO's own shortcut, and moves
/// an entry an earlier installation left in GNOME to it.
#[cfg(target_os = "linux")]
pub(crate) fn follow_gnome_shortcut(app_handle: &tauri::AppHandle, hotkey: String) {
    let app = app_handle.clone();
    tauri::async_runtime::spawn_blocking(move || {
        if tray::current_hotkey(&app).is_ok_and(|current| current == hotkey)
            || !AppConfig::load().is_ok_and(|config| config.onboarding_completed)
        {
            return;
        }
        let patch = config::AppConfigPatch {
            hotkey: config::PatchField::Set(hotkey.clone()),
            ..Default::default()
        };
        if let Err(error) = persist_config_patch(&app, patch, false) {
            warn!("VOCO's shortcut didn't follow GNOME's {hotkey}: {error}");
        }
    });
}

/// What the window hears with a toggle. The tray menu's item says Start
/// dictation, so unlike a press it is never the Stop of a dictation that VOCO
/// has just ended by itself.
fn toggle_payload(backend_used: &str) -> Option<serde_json::Value> {
    (backend_used == "internal").then(|| serde_json::json!({"triggerId": "tray:start"}))
}

fn emit_toggle_event(app_handle: &tauri::AppHandle, backend_used: &str) {
    if let Err(e) = app_handle.emit_to("main", TOGGLE_DICTATION_EVENT, toggle_payload(backend_used))
    {
        error!("Failed to emit toggle event: {e}");
    } else {
        trace_hotkey_event("toggle_event_emitted", Some(backend_used));
    }
}

fn buffer_toggle_until_frontend_ready(backend_used: &str) {
    let Ok(mut pending_backend) = PENDING_TOGGLE_BACKEND.lock() else {
        error!("Failed to lock pending toggle state");
        return;
    };

    if pending_backend.is_none() {
        *pending_backend = Some(backend_used.to_string());
    }
    trace_hotkey_event("toggle_event_buffered", Some(backend_used));
}

/// The toggle that waited for the renderer, unless the screen is locked now: a
/// lock between the toggle and the replay must not start a dictation behind it.
fn take_pending_toggle(pending: &Mutex<Option<String>>, locked: bool) -> Option<String> {
    let backend_used = match pending.lock() {
        Ok(mut pending_backend) => pending_backend.take(),
        Err(error) => {
            error!("Failed to lock pending toggle state: {error}");
            None
        }
    }?;
    if locked {
        trace_hotkey_event("pending_toggle_dropped_locked", Some(&backend_used));
        return None;
    }
    Some(backend_used)
}

fn replay_pending_toggle(app_handle: &tauri::AppHandle) {
    #[cfg(target_os = "linux")]
    let locked = desktop_session::is_locked();
    #[cfg(not(target_os = "linux"))]
    let locked = false;
    if let Some(backend_used) = take_pending_toggle(&PENDING_TOGGLE_BACKEND, locked) {
        trace_hotkey_event("pending_toggle_replayed", Some(&backend_used));
        emit_toggle_event(app_handle, &backend_used);
    }
}

/// Takes the toggle that waited, when VOCO can't read its settings. No renderer
/// takes toggles until the person fixes them and the window loads again, and
/// replayed then, perhaps hours later, it would open the microphone by itself.
fn take_paused_toggle(pending: &Mutex<Option<String>>, settings_unreadable: bool) -> bool {
    let backend_used = settings_unreadable
        .then(|| pending.lock().ok()?.take())
        .flatten();
    if let Some(backend_used) = &backend_used {
        trace_hotkey_event("pending_toggle_dropped_paused", Some(backend_used));
    }
    backend_used.is_some()
}

/// Runs after a toggle was kept and after the renderer reported its settings,
/// so whichever comes second answers the press.
fn refuse_pending_toggle_while_paused(app_handle: &tauri::AppHandle) {
    if take_paused_toggle(
        &PENDING_TOGGLE_BACKEND,
        tray::settings_unreadable(app_handle),
    ) {
        send_passing_notification(DICTATION_PAUSED.0, DICTATION_PAUSED.1);
    }
}

fn replay_pending_browser_stops(app_handle: &tauri::AppHandle) {
    BROWSER_EVENT_DELIVERY.replay(|stop| {
        app_handle
            .emit_to("main", TOGGLE_DICTATION_EVENT, stop.clone())
            .is_ok()
    });
}

/// Whether the lock refuses a dictation asked for now. Behind their own lock
/// screen nobody needs a reason, but one that may be another desktop's is
/// said: nothing else shows why VOCO doesn't start.
#[cfg(target_os = "linux")]
fn start_refused_locked(event: &str, backend_used: &str) -> bool {
    const SUMMARY: &str = "Dictation could not start";
    let Some(detail) = desktop_session::refusal() else {
        forget_unshown_notice(SUMMARY);
        return false;
    };
    trace_hotkey_event(event, Some(backend_used));
    if detail == desktop_session::UNSURE_DETAIL {
        send_notification(SUMMARY, detail);
    }
    true
}

/// Whether a press goes on to the renderer. Two routes can hear one press, and
/// the checks before `refused` drop the second copy: they go by `pressed`, when
/// the press reached VOCO. `refused` may tell the person why nothing starts, so
/// it is asked last, for the one that is left.
fn admit_press(
    last: &AtomicI64,
    last_evdev: &AtomicI64,
    pressed: i64,
    backend_used: &str,
    suppressed: impl FnOnce() -> bool,
    refused: impl FnOnce() -> bool,
) -> bool {
    if suppressed() {
        return false;
    }
    let evdev = last_evdev.load(Ordering::SeqCst);
    let repeats_evdev =
        backend_used == "socket" && shortcut_arbitration::command_repeats_evdev(evdev, pressed);
    if repeats_evdev || !shortcut_arbitration::admit_toggle(last, pressed, TOGGLE_DEBOUNCE_MS) {
        trace_hotkey_event("eval_toggle_debounced", Some(backend_used));
        return false;
    }
    if backend_used == "evdev" {
        last_evdev.store(pressed, Ordering::SeqCst);
    }
    !refused()
}

/// When VOCO's window stopped while VOCO listened, until a press comes.
static DICTATION_LOST_AT: Mutex<Option<Instant>> = Mutex::new(None);
/// As LATE_STOP_MS in dictationSession.ts, for every other dictation that VOCO
/// ends by itself.
const LATE_STOP: std::time::Duration = std::time::Duration::from_millis(1_500);
/// ALREADY_STOPPED in dictationTrigger.ts.
const ALREADY_STOPPED: (&str, &str) = (
    "Dictation had already stopped",
    "VOCO took your press as the stop, so it isn't listening. Press the shortcut again to start.",
);

/// Whether a press is the Stop of the dictation that VOCO's window took with
/// it. Kept for the window that loads next, it would start one, and open the
/// microphone the person thinks they closed.
fn takes_late_stop(lost: &Mutex<Option<Instant>>, pressed: Instant) -> bool {
    lost.lock()
        .ok()
        .and_then(|mut lost| lost.take())
        .is_some_and(|lost| pressed.saturating_duration_since(lost) < LATE_STOP)
}

fn eval_toggle_with_backend(app_handle: &tauri::AppHandle, backend_used: &str) {
    eval_press_with_backend(app_handle, backend_used, Instant::now());
}

/// A toggle whose press reached VOCO at `pressed`, which `admit_press` goes by:
/// a press can wait to be told from a held key's repeat (shortcut_arbitration.rs,
/// gnome_shortcut.rs), and counted from the toggle it would drop the next one
/// for following that wait too closely.
fn eval_press_with_backend(app_handle: &tauri::AppHandle, backend_used: &str, pressed: Instant) {
    trace_hotkey_event("eval_toggle_entered", Some(backend_used));

    // A passive listener still hears the chord on the lock screen; never start
    // a dictation behind it. The lock itself stopped any dictation in progress.
    #[cfg(target_os = "linux")]
    let refused = || start_refused_locked("eval_toggle_suppressed_locked", backend_used);
    #[cfg(not(target_os = "linux"))]
    let refused = || false;
    if !admit_press(
        &LAST_TOGGLE_MS,
        &LAST_EVDEV_TOGGLE_MS,
        shortcut_monotonic_ms_at(pressed),
        backend_used,
        || suppress_passive_shortcut(app_handle, backend_used),
        refused,
    ) {
        return;
    }
    if backend_used == "evdev" {
        notify_passive_shortcut_once(app_handle);
    }

    let ready = FRONTEND_HOTKEY_HANDLER_READY.load(Ordering::SeqCst);
    if !ready && tray::window_is_closed(app_handle) {
        // No renderer follows to take a toggle that waits, nor a press again.
        say_window_closed();
        return;
    }

    if takes_late_stop(&DICTATION_LOST_AT, pressed) && toggle_payload(backend_used).is_none() {
        trace_hotkey_event("late_stop_taken", Some(backend_used));
        send_passing_notification(ALREADY_STOPPED.0, ALREADY_STOPPED.1);
        return;
    }

    if !ready {
        buffer_toggle_until_frontend_ready(backend_used);
        refuse_pending_toggle_while_paused(app_handle);
        return;
    }

    emit_toggle_event(app_handle, backend_used);
}

/// Evdev only observes the chord, so the focused app acted on it too, often
/// moving the cursor before the first paste. Explain the fix once per launch.
fn notify_passive_shortcut_once(app_handle: &tauri::AppHandle) {
    static NOTIFIED: AtomicBool = AtomicBool::new(false);
    if NOTIFIED.load(Ordering::SeqCst) {
        return;
    }
    let app = app_handle.clone();
    // The panel check runs a bounded helper; keep it off the key listener.
    std::thread::spawn(move || {
        if let Some(detail) = stop_shortcut_setup_issue(&app) {
            if !NOTIFIED.swap(true, Ordering::SeqCst) {
                send_notification(SHORTCUT_SHARED, &detail);
            }
        }
    });
}

// --- Hotkey configuration ---

#[derive(Debug)]
struct ConfiguredHotkey {
    hotkey: String,
    /// Startup notification title and body.
    notice: Option<(&'static str, String)>,
}

fn repair_invalid_configured_hotkey(config: &mut AppConfig) -> Option<String> {
    let error = validate_dictation_hotkey(&config.hotkey).err()?;
    let invalid_hotkey = std::mem::replace(&mut config.hotkey, DEFAULT_HOTKEY.to_string());
    Some(format!(
        "Your shortcut '{invalid_hotkey}' was reset to {DEFAULT_HOTKEY}: {error}"
    ))
}

/// Said at startup and for each press while VOCO can't read its settings.
const DICTATION_PAUSED: (&str, &str) = (
    "Dictation paused",
    "VOCO could not load your settings. Open VOCO to fix them.",
);

// A settings file VOCO cannot load or repair also fails get_config, so the
// window pauses dictation until the user fixes it there.
fn configured_hotkey() -> ConfiguredHotkey {
    let Ok(mut config) = AppConfig::load() else {
        return ConfiguredHotkey {
            hotkey: DEFAULT_HOTKEY.to_string(),
            notice: Some((DICTATION_PAUSED.0, DICTATION_PAUSED.1.to_string())),
        };
    };
    let invalid_hotkey = config.hotkey.clone();
    let notice = repair_invalid_configured_hotkey(&mut config).map(|notice| match config.save() {
        Ok(()) => ("Shortcut reset", notice),
        Err(error) => (
            "Dictation paused",
            format!(
                "VOCO could not reset your shortcut '{invalid_hotkey}' to {DEFAULT_HOTKEY} ({error}). Open VOCO to fix your settings."
            ),
        ),
    });
    ConfiguredHotkey {
        hotkey: config.hotkey,
        notice,
    }
}

/// VOCO's X11 grab of the saved shortcut.
struct PluginShortcut {
    hotkey: String,
    /// The binding this registration made; a newer one voids its callbacks.
    version: u64,
    /// Shared with the grab of the same chord under VOCO's Shift, so a press
    /// that starts under one and ends under the other toggles once.
    gesture: Arc<shortcut_arbitration::PluginGesture>,
}

/// Grabs `chord` for the shortcut `binding` holds.
fn listen_for_plugin_shortcut(
    app: &tauri::AppHandle,
    chord: &str,
    binding: &PluginShortcut,
) -> Result<(), String> {
    use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut};

    let shortcut = chord
        .parse::<Shortcut>()
        .map_err(|e| format!("Invalid hotkey '{chord}': {e}"))?;
    let handle = app.clone();
    let label = chord.to_string();
    let binding_version = binding.version;
    let gesture = Arc::clone(&binding.gesture);
    // A root X11 passive grab sends keyboard input to VOCO while the chord is
    // held. Toggle on release so the following paste keys reach the focused app.
    let complete_on_release = cfg!(target_os = "linux");

    let refused = app
        .global_shortcut()
        .on_shortcut(shortcut, move |_app, _shortcut, event| {
            let current_version = HOTKEY_BINDING_VERSION.load(Ordering::SeqCst);
            let pressed = event.state == tauri_plugin_global_shortcut::ShortcutState::Pressed;
            if complete_on_release {
                // A paste during the hold would also reach VOCO; it waits instead.
                insertion::note_x11_shortcut(pressed);
            }
            if !gesture.admit(
                pressed,
                complete_on_release,
                current_version == binding_version && !USE_EVDEV_HOTKEY.load(Ordering::SeqCst),
            ) {
                return;
            }

            debug!("{label} detected via global shortcut plugin");
            trace_hotkey_event(
                "hotkey_event_received_global_shortcut",
                Some("global_shortcut"),
            );
            eval_toggle_with_backend(&handle, "global_shortcut");
        })
        .err()
        .map(|error| error.to_string());
    // Its Shift chord is only a help, and asked for in each dictation.
    if chord == binding.hotkey {
        static REFUSED: Mutex<String> = Mutex::new(String::new());
        let warning = refused
            .as_ref()
            .map(|error| format!("Could not register the global shortcut {chord}: {error}"));
        warn_of_change(&REFUSED, warning);
    }
    refused.map_or(Ok(()), |error| Err(refused_shortcut(chord, &error)))
}

/// How the refusal of a chord that something else holds begins. A key that the
/// keyboard doesn't have is refused as well, and nothing holds that one.
const SHORTCUT_HELD: &str = "Your desktop or another program already uses";

/// Why `chord` can't be grabbed, for the Shortcut page. The plugin passes on only
/// its library's text, `error`, which names the key by a struct.
fn refused_shortcut(chord: &str, error: &str) -> String {
    let why = if error.starts_with("HotKey already registered") {
        format!("{SHORTCUT_HELD} {chord}.")
    } else if error.contains("Unable to find keycode") {
        format!("Your keyboard layout has no key for {chord}.")
    } else {
        format!("VOCO can't use {chord}.")
    };
    format!("{why} Choose another shortcut.")
}

fn sync_global_shortcut_binding(
    app: &tauri::AppHandle,
    hotkey: &str,
    enable_plugin_shortcut: bool,
) -> Result<(), String> {
    let result = bind_plugin_shortcut(app, hotkey, enable_plugin_shortcut);
    // Whatever changed, the chord under VOCO's Shift follows it.
    follow_shifted_shortcut(app);
    result
}

fn bind_plugin_shortcut(
    app: &tauri::AppHandle,
    hotkey: &str,
    enable_plugin_shortcut: bool,
) -> Result<(), String> {
    use tauri_plugin_global_shortcut::GlobalShortcutExt;

    let mut current = REGISTERED_PLUGIN_SHORTCUT
        .lock()
        .map_err(|_| "Failed to lock shortcut binding state".to_string())?;

    if let Some(existing) = current.as_ref().map(|binding| binding.hotkey.clone()) {
        if !enable_plugin_shortcut || existing != hotkey {
            if app.global_shortcut().is_registered(existing.as_str()) {
                app.global_shortcut()
                    .unregister(existing.as_str())
                    .map_err(|e| format!("Failed to unregister global shortcut {existing}: {e}"))?;
            }
            *current = None;
            HOTKEY_BINDING_VERSION.fetch_add(1, Ordering::SeqCst);
            info!("Unregistered previous global shortcut {existing}");
        }
    }

    if !enable_plugin_shortcut {
        return Ok(());
    }

    if current
        .as_ref()
        .is_some_and(|binding| binding.hotkey == hotkey)
    {
        return Ok(());
    }

    let binding = PluginShortcut {
        hotkey: hotkey.to_string(),
        version: HOTKEY_BINDING_VERSION.fetch_add(1, Ordering::SeqCst) + 1,
        gesture: Arc::new(shortcut_arbitration::PluginGesture::new()),
    };
    listen_for_plugin_shortcut(app, hotkey, &binding)?;
    *current = Some(binding);
    info!("Registered global shortcut {hotkey}");
    trace_hotkey_event("global_shortcut_registered", Some("global_shortcut"));
    Ok(())
}

/// The shortcut as the X server reports it while VOCO holds Shift for a paste.
/// None for a shortcut that has Shift itself: that one is the same chord.
fn shifted_shortcut(hotkey: &str) -> Option<String> {
    let shortcut = hotkey
        .parse::<tauri_plugin_global_shortcut::Shortcut>()
        .ok()?;
    (!shortcut
        .mods
        .contains(tauri_plugin_global_shortcut::Modifiers::SHIFT))
    .then(|| format!("Shift+{hotkey}"))
}

/// Holds the shortcut with Shift too while a dictation is under way. A press
/// that lands as words go out finds VOCO's own Shift down, which made it a
/// chord nobody grabbed: the app got its letter, and the microphone stayed on.
/// Only then, so the chord stays the desktop's own the rest of the time.
pub(crate) fn follow_shifted_shortcut(app: &tauri::AppHandle) {
    let handle = app.clone();
    let follow = move || {
        sync_shifted_shortcut(&handle);
        #[cfg(target_os = "linux")]
        hear_stop_through_menus(&handle);
        #[cfg(target_os = "linux")]
        gnome_shortcut::hold_shifted(tray::dictation_active(&handle));
    };
    if let Err(error) = app.run_on_main_thread(follow) {
        warn!("Could not follow the dictation with the shortcut: {error}");
    }
}

/// On X11 an open menu keeps every key for itself, VOCO's grab gets no press,
/// and the microphone stayed on. So while a press would stop a dictation, VOCO
/// hears it in spite of such a menu. Only then: the X server tells VOCO of every
/// key meanwhile.
#[cfg(target_os = "linux")]
fn hear_stop_through_menus(app: &tauri::AppHandle) {
    static HEARS: AtomicBool = AtomicBool::new(false);

    let held = REGISTERED_PLUGIN_SHORTCUT
        .try_lock()
        .is_ok_and(|plugin| plugin.is_some());
    let hear = held && tray::dictation_stoppable(app);
    if HEARS.swap(hear, Ordering::SeqCst) != hear {
        global_hotkey::hear_through_grabs(hear);
    }
}

fn sync_shifted_shortcut(app: &tauri::AppHandle) {
    use tauri_plugin_global_shortcut::GlobalShortcutExt;

    // Registering marshals to this thread, so never wait here for a writer,
    // which may be waiting for it: a writer calls this again when it is done.
    let Ok(plugin) = REGISTERED_PLUGIN_SHORTCUT.try_lock() else {
        return;
    };
    let Ok(mut shifted) = SHIFTED_PLUGIN_SHORTCUT.try_lock() else {
        return;
    };
    let wanted = plugin
        .as_ref()
        .filter(|_| tray::dictation_active(app))
        .and_then(|binding| Some((binding.version, shifted_shortcut(&binding.hotkey)?)));
    if *shifted == wanted {
        return;
    }
    if let Some((_, previous)) = shifted.take() {
        if let Err(error) = app.global_shortcut().unregister(previous.as_str()) {
            warn!("Failed to unregister global shortcut {previous}: {error}");
        }
    }
    let (Some(binding), Some((version, chord))) = (plugin.as_ref(), wanted) else {
        return;
    };
    match listen_for_plugin_shortcut(app, &chord, binding) {
        Ok(()) => *shifted = Some((version, chord)),
        // Another program holds it: the plain shortcut still works.
        Err(error) => debug!("{error}"),
    }
}

fn apply_hotkey_runtime_state(app: &tauri::AppHandle, new_hotkey: &str) -> Result<(), String> {
    let session_is_wayland = is_wayland_session();
    let use_evdev_hotkey = uses_evdev_hotkey(session_is_wayland, new_hotkey);

    #[cfg(target_os = "linux")]
    if use_evdev_hotkey {
        ensure_evdev_hotkey_listener(app);
    }

    let enable_plugin = should_register_shortcut_fallback(session_is_wayland);
    sync_global_shortcut_binding(app, new_hotkey, enable_plugin)?;

    USE_EVDEV_HOTKEY.store(use_evdev_hotkey, Ordering::SeqCst);
    EVDEV_PRESET.store(Preset::encode(Preset::of(new_hotkey)), Ordering::SeqCst);

    tray::update_hotkey_display(app, new_hotkey);
    info!("Hotkey changed to {new_hotkey}");
    info!(
        "Hotkey runtime backend preference: {}",
        if use_evdev_hotkey {
            "evdev"
        } else if session_is_wayland {
            "voco --toggle"
        } else {
            "global-shortcut"
        }
    );

    Ok(())
}

/// Change the hotkey at runtime.
pub fn change_hotkey_runtime(app: &tauri::AppHandle, new_hotkey: &str) -> Result<(), String> {
    persist_config_patch(
        app,
        AppConfigPatch::with_hotkey(new_hotkey.to_string()),
        true,
    )?;
    Ok(())
}

// --- Socket listener ---

fn cleanup_socket_files() {
    if let Err(error) = trigger_socket::shutdown() {
        warn!("Trigger socket cleanup preserved an unsafe or changed entry: {error}");
    }
}

#[cfg(target_os = "linux")]
fn install_socket_cleanup_signal_handler() {
    let watched = shutdown_signal::watch(|signal| {
        crash_recovery::clean_exit();
        x11_keyboard::end();
        native_capture_commands::shutdown();
        cleanup_socket_files();
        insertion::hand_over_copy();
        confinement::end_clipboard_helpers();
        gnome_shortcut::end();
        std::process::exit(128 + signal);
    });
    if let Err(error) = watched {
        warn!("Failed to watch for a shutdown signal: {error}");
    }
}

/// The latest `voco --toggle` outside the snap, a held key's repeats included.
static LAST_COMMAND_CALL: Mutex<Option<Instant>> = Mutex::new(None);

/// Whether the modifier of the desktop shortcut that ran `voco --toggle` may
/// still be down (`COMMAND_MODIFIER_GRACE`). A paste asks this only where
/// neither the keyboards nor a companion say which keys are down. Unknown in
/// the snap, whose calls gnome_shortcut.rs times.
pub(crate) fn command_modifier_held() -> Option<bool> {
    let last = *LAST_COMMAND_CALL
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    shortcut_arbitration::command_modifier_held(last, Instant::now())
}

/// A `voco --toggle` outside the snap, from a desktop shortcut that runs it
/// for the press and for each repeat while its key is held. Only a press
/// toggles. One that could still be a held key's first repeat waits
/// `COMMAND_TRAIN` for the repeat that would follow it (shortcut_arbitration.rs),
/// and still counts from when it came: evdev may have read the same press.
fn command_toggle(app_handle: &tauri::AppHandle) {
    use shortcut_arbitration::{CommandCall, CommandCalls, COMMAND_TRAIN};
    static CALLS: Mutex<CommandCalls> = Mutex::new(CommandCalls::new());
    fn calls() -> std::sync::MutexGuard<'static, CommandCalls> {
        CALLS
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }
    let now = Instant::now();
    *LAST_COMMAND_CALL
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner()) = Some(now);
    let (earlier, call) = calls().note(now);
    if let Some(pressed) = earlier {
        eval_press_with_backend(app_handle, "socket", pressed);
    }
    match call {
        CommandCall::Press => eval_press_with_backend(app_handle, "socket", now),
        CommandCall::Repeat => trace_hotkey_event("socket_toggle_repeat_ignored", Some("socket")),
        CommandCall::Unsettled(serial) => {
            let app = app_handle.clone();
            std::thread::spawn(move || {
                std::thread::sleep(COMMAND_TRAIN);
                let settled = calls().settle(serial);
                if let Some(pressed) = settled {
                    eval_press_with_backend(&app, "socket", pressed);
                }
            });
        }
    }
}

fn start_socket_listener(app_handle: tauri::AppHandle) {
    let paths = match trigger_socket::paths() {
        Ok(paths) => paths,
        Err(error) => {
            error!("Trigger sockets unavailable: {error}");
            return;
        }
    };
    for path in paths {
        let handle = app_handle.clone();
        std::thread::spawn(move || loop {
            let listener = match trigger_socket::bind(&path) {
                Ok(listener) => listener,
                Err(error) => {
                    error!(
                        "Failed to create trigger socket at {}: {error}",
                        path.display()
                    );
                    std::thread::sleep(std::time::Duration::from_secs(2));
                    continue;
                }
            };
            info!("Socket listener ready: {}", path.display());
            for stream in listener.incoming() {
                match stream {
                    Ok(stream) => {
                        if let Err(error) = trigger_socket::validate_peer(&stream) {
                            warn!("Rejected trigger connection: {error}");
                            continue;
                        }
                        debug!("Toggle received via socket");
                        trace_hotkey_event("socket_toggle_received", Some("socket"));
                        // In the snap GNOME's shortcut sends this where it can't
                        // call VOCO, with no release to wait for, and again for
                        // each repeat while the chord is held (gnome_shortcut.rs).
                        #[cfg(target_os = "linux")]
                        if confinement::is_snap() {
                            // On X11 a key the person bound may hold the shortcut.
                            if !is_wayland_session() {
                                command_binding::note();
                            }
                            if gnome_shortcut::note_command_press() {
                                eval_toggle_with_backend(&handle, "socket");
                            } else {
                                trace_hotkey_event("socket_toggle_repeat_ignored", Some("socket"));
                            }
                            continue;
                        }
                        #[cfg(target_os = "linux")]
                        command_binding::note();
                        command_toggle(&handle);
                    }
                    Err(error) => {
                        warn!("Socket accept error (will rebind): {error}");
                        break;
                    }
                }
            }
        });
    }
}

// --- evdev hotkey listener (passive Wayland shortcut) ---

/// Synthetic keyboards: VOCO's own paste keys, and another tool's ydotoold, must
/// never count as the person holding a shortcut or a modifier.
#[cfg(target_os = "linux")]
fn is_ignored_evdev_device_name(name: &str) -> bool {
    let normalized = name.to_ascii_lowercase();
    normalized == virtual_keyboard::DEVICE_NAME.to_ascii_lowercase()
        || normalized.contains("ydotoold virtual device")
}

#[cfg(target_os = "linux")]
fn supports_evdev_hotkey(device: &evdev::Device) -> bool {
    supports_evdev_hotkey_parts(device.name(), device.supported_keys())
}

#[cfg(target_os = "linux")]
fn supports_evdev_hotkey_parts(
    name: Option<&str>,
    keys: Option<&evdev::AttributeSetRef<evdev::KeyCode>>,
) -> bool {
    if name.map(is_ignored_evdev_device_name).unwrap_or(false) {
        return false;
    }
    // A shortcut change never reopens devices, so watch any keyboard that can
    // type one of the presets; each preset counts only its own.
    keys.is_some_and(|keys| !hotkey_state::typable_presets(keys.iter()).is_empty())
}

#[cfg(target_os = "linux")]
fn supported_evdev_keyboard_paths() -> Vec<std::path::PathBuf> {
    evdev::enumerate()
        .filter_map(|(path, device)| supports_evdev_hotkey(&device).then_some(path))
        .collect()
}

#[cfg(target_os = "linux")]
fn mark_evdev_path_watched(path: &std::path::Path) -> bool {
    let Ok(mut watched_paths) = EVDEV_WATCHED_PATHS.lock() else {
        error!("Failed to lock evdev watched path set");
        return false;
    };

    watched_paths.insert(path.to_path_buf())
}

#[cfg(target_os = "linux")]
fn spawn_supported_evdev_device_workers(app_handle: &tauri::AppHandle) -> usize {
    let mut discovered = 0;

    for path in supported_evdev_keyboard_paths() {
        if mark_evdev_path_watched(&path) {
            discovered += 1;
            info!("Discovered evdev keyboard: {}", path.display());
            spawn_evdev_device_worker(app_handle.clone(), path);
        }
    }

    discovered
}

#[cfg(target_os = "linux")]
fn spawn_evdev_device_worker(app_handle: tauri::AppHandle, path: std::path::PathBuf) {
    use evdev::raw_stream::RawDevice;

    // However the worker ends, even by panicking, its keys go with it: they must
    // never count as a live keyboard or a held modifier.
    struct Detach<'a>(&'a std::path::Path);
    impl Drop for Detach<'_> {
        fn drop(&mut self) {
            if let Ok(mut state) = EVDEV_KEYS.lock() {
                state.detach(self.0);
            }
        }
    }

    std::thread::spawn(move || {
        let _detach = Detach(&path);
        let mut reopen_logged = false;

        loop {
            let (mut dev, typable) = match RawDevice::open(&path) {
                Ok(device) => {
                    // event paths are reused after unplug. Recheck capabilities
                    // and the virtual-device exclusion on every open.
                    if !supports_evdev_hotkey_parts(device.name(), device.supported_keys()) {
                        if let Ok(mut state) = EVDEV_KEYS.lock() {
                            state.detach(&path);
                        }
                        std::thread::sleep(std::time::Duration::from_secs(2));
                        continue;
                    }
                    let typable = device
                        .supported_keys()
                        .map(|keys| hotkey_state::typable_presets(keys.iter()))
                        .unwrap_or_default();
                    let held_keys = match device.get_key_state() {
                        Ok(keys) => keys,
                        Err(error) => {
                            warn!("Cannot synchronize keyboard {}: {error}", path.display());
                            std::thread::sleep(std::time::Duration::from_secs(2));
                            continue;
                        }
                    };
                    if let Ok(mut state) = EVDEV_KEYS.lock() {
                        state.attach(&path, held_keys.iter(), typable.clone());
                    } else {
                        error!("Failed to lock evdev keyboard state");
                        return;
                    }
                    if reopen_logged {
                        info!("Reconnected evdev keyboard at {}", path.display());
                        reopen_logged = false;
                    }
                    (device, typable)
                }
                Err(e) => {
                    if !reopen_logged {
                        warn!(
                            "Failed to open evdev keyboard {}: {e}. Retrying in 2s",
                            path.display()
                        );
                        reopen_logged = true;
                    }
                    std::thread::sleep(std::time::Duration::from_secs(2));
                    continue;
                }
            };

            info!(
                "Watching evdev keyboard: {} ({})",
                dev.name().unwrap_or("Unnamed device"),
                path.display()
            );
            trace_hotkey_event("evdev_device_worker_started", Some("evdev"));

            loop {
                // RawDevice exposes SYN_DROPPED. The synchronized wrapper can
                // fabricate key presses when repairing state, which must never
                // be treated as fresh user activation.
                let events = match dev.fetch_events() {
                    Ok(events) => Ok(events.collect::<Vec<_>>()),
                    Err(error) => Err(error),
                };
                match events {
                    Ok(events) => {
                        let (toggles, synchronize_after_batch) = match EVDEV_KEYS.lock() {
                            Ok(mut state) => state.batch(&path, &events, evdev_preset()),
                            Err(_) => {
                                error!("Failed to lock evdev keyboard state");
                                return;
                            }
                        };
                        for _ in 0..toggles {
                            trace_hotkey_event("hotkey_event_received_evdev", Some("evdev"));
                            eval_toggle_with_backend(&app_handle, "evdev");
                        }
                        if synchronize_after_batch {
                            match dev.get_key_state() {
                                Ok(keys) => {
                                    if let Ok(mut state) = EVDEV_KEYS.lock() {
                                        state.attach(&path, keys.iter(), typable.clone());
                                    }
                                }
                                Err(error) => {
                                    // Left resynchronizing, a keyboard that is gone
                                    // would block the chord on every other one.
                                    if let Ok(mut state) = EVDEV_KEYS.lock() {
                                        state.detach(&path);
                                    }
                                    warn!(
                                        "Failed to resynchronize keyboard {}: {error}",
                                        path.display()
                                    );
                                    break;
                                }
                            }
                        }
                    }
                    Err(e) => {
                        if let Ok(mut state) = EVDEV_KEYS.lock() {
                            state.detach(&path);
                        }
                        warn!(
                            "Keyboard read error on {}: {e}. Reopening device",
                            path.display()
                        );
                        break;
                    }
                }
            }

            std::thread::sleep(std::time::Duration::from_millis(500));
        }
    });
}

#[cfg(target_os = "linux")]
fn spawn_evdev_polling_supervisor(app_handle: tauri::AppHandle) {
    std::thread::spawn(move || loop {
        let discovered = spawn_supported_evdev_device_workers(&app_handle);
        if discovered > 0 {
            info!(
                "evdev polling fallback discovered {} new keyboard path(s)",
                discovered
            );
        }

        std::thread::sleep(std::time::Duration::from_secs(3));
    });
}

#[cfg(target_os = "linux")]
fn spawn_evdev_device_watcher(app_handle: tauri::AppHandle) {
    use inotify::{EventMask, Inotify, WatchMask};

    std::thread::spawn(move || {
        let mut inotify = match Inotify::init() {
            Ok(inotify) => inotify,
            Err(e) => {
                warn!(
                    "Failed to initialize inotify for /dev/input watching: {e}. Falling back to polling."
                );
                spawn_evdev_polling_supervisor(app_handle);
                return;
            }
        };

        if let Err(e) = inotify.watches().add(
            "/dev/input",
            WatchMask::CREATE
                | WatchMask::ATTRIB
                | WatchMask::MOVED_TO
                | WatchMask::DELETE_SELF
                | WatchMask::MOVE_SELF,
        ) {
            warn!("Failed to watch /dev/input for hotkey devices: {e}. Falling back to polling.");
            spawn_evdev_polling_supervisor(app_handle);
            return;
        }

        info!("Watching /dev/input for evdev hotkey device changes");

        let mut buffer = [0u8; 4096];
        loop {
            let events = match inotify.read_events_blocking(&mut buffer) {
                Ok(events) => events.collect::<Vec<_>>(),
                Err(e) => {
                    warn!("evdev device watcher failed: {e}. Falling back to polling discovery.");
                    spawn_evdev_polling_supervisor(app_handle);
                    return;
                }
            };

            let should_rescan = events.iter().any(|event| {
                event
                    .mask
                    .intersects(EventMask::DELETE_SELF | EventMask::MOVE_SELF)
                    || event
                        .name
                        .as_ref()
                        .map(|name| name.to_string_lossy().starts_with("event"))
                        .unwrap_or(false)
            });

            if should_rescan {
                let discovered = spawn_supported_evdev_device_workers(&app_handle);
                if discovered > 0 {
                    info!(
                        "evdev watcher discovered {} new keyboard path(s)",
                        discovered
                    );
                }
            }
        }
    });
}

// Shared with desktop paste, which waits for physical modifiers to be released.
#[cfg(target_os = "linux")]
static EVDEV_KEYS: LazyLock<Mutex<hotkey_state::HotkeyState>> = LazyLock::new(Default::default);

/// Whether a physical keyboard modifier is held; None without a complete view.
#[cfg(target_os = "linux")]
pub(crate) fn evdev_modifiers_held() -> Option<bool> {
    EVDEV_KEYS.lock().ok()?.modifiers_held()
}

#[cfg(not(target_os = "linux"))]
pub(crate) fn evdev_modifiers_held() -> Option<bool> {
    None
}

/// Open, synchronized keyboards that can type a preset's chord; None when the
/// key state is unavailable.
#[cfg(target_os = "linux")]
fn evdev_keyboards_for(preset: Preset) -> Option<usize> {
    Some(EVDEV_KEYS.lock().ok()?.keyboards_for(preset))
}

#[cfg(not(target_os = "linux"))]
fn evdev_keyboards_for(_preset: Preset) -> Option<usize> {
    Some(0)
}

/// One discovery supervisor per process; it keeps watching /dev/input itself.
#[cfg(target_os = "linux")]
fn ensure_evdev_hotkey_listener(app_handle: &tauri::AppHandle) {
    static STARTED: AtomicBool = AtomicBool::new(false);
    if STARTED.swap(true, Ordering::SeqCst) {
        return;
    }

    let initial_discovered = spawn_supported_evdev_device_workers(app_handle);
    if initial_discovered == 0 {
        warn!(
            "No readable keyboard for the passive shortcut at startup; VOCO keeps watching. The GNOME panel or a desktop shortcut for voco --toggle needs no keyboard access."
        );
    } else {
        info!(
            "evdev startup discovery found {} keyboard path(s)",
            initial_discovered
        );
    }
    // evdev_listener_started marks the discovery supervisor, not an open keyboard.
    info!("evdev device discovery supervisor started");
    trace_hotkey_event("evdev_listener_started", Some("evdev"));

    spawn_evdev_device_watcher(app_handle.clone());
    // Without a readable keyboard, the panel or IBus, the chord does nothing at
    // all. Give the panel its usual time to attach, then say how to fix it.
    // Setup's last screen says it too (setup_window.rs).
    let app = app_handle.clone();
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(20));
        wait_for_open_screen(screen_is_covered, std::thread::sleep);
        // A panel that attached and went has a watch of its own.
        if !setup_window::wait() && !tray::window_is_closed(&app) && panel::attachment() == 0 {
            notify_unreachable_shortcut(&app, false);
        }
    });
}

/// How long the panel may be away before VOCO says what went with it. One that
/// only lost a call, or that GNOME turns on again as the person comes back to
/// the screen, is there sooner.
#[cfg(target_os = "linux")]
const PANEL_BACK: std::time::Duration = std::time::Duration::from_secs(5);

/// The panel that took the shortcut is gone: the person or GNOME turned it off,
/// it failed, or an update took it away. Where nothing else takes the chord it
/// just stopped working, long after the notice of a start was due. Says so
/// once, unless the panel comes back.
#[cfg(target_os = "linux")]
pub(crate) fn watch_for_lost_shortcut(app: &tauri::AppHandle) {
    let (app, attachment) = (app.clone(), panel::attachment());
    std::thread::spawn(move || {
        std::thread::sleep(PANEL_BACK);
        wait_for_open_screen(screen_is_covered, std::thread::sleep);
        // Attached again, or gone once more, which has a watch of its own.
        if panel::attachment() == attachment && !tray::window_is_closed(&app) {
            notify_unreachable_shortcut(&app, true);
        }
    });
}

#[cfg(target_os = "linux")]
fn screen_is_covered() -> bool {
    desktop_session::gnome_shield_is_up() || desktop_session::is_locked()
}

/// Waits while the screen is locked or blank, and then until the panel has had
/// its time to come back. GNOME turns extensions off behind its lock screen:
/// what is missing there isn't missing for the person who returns.
#[cfg(target_os = "linux")]
fn wait_for_open_screen(covered: impl Fn() -> bool, wait: impl Fn(std::time::Duration)) {
    while covered() {
        wait(std::time::Duration::from_secs(30));
        if !covered() {
            wait(PANEL_BACK);
        }
    }
}

/// Whether nothing takes the Wayland chord: no readable keyboard, no attached
/// panel, no IBus engine, and no desktop binding known to reach VOCO.
/// Pressing it then does nothing at all.
#[cfg(target_os = "linux")]
fn shortcut_unreachable(app: &tauri::AppHandle, preset: Preset) -> bool {
    USE_EVDEV_HOTKEY.load(Ordering::SeqCst)
        && evdev_keyboards_for(preset) == Some(0)
        && !panel::is_attached()
        && !desktop_binding_is_the_shortcut()
        && !app
            .state::<ibus_shortcut::IbusShortcutService>()
            .status()
            .available
}

/// Where no panel can take a chord, a desktop binding of `voco --toggle` is
/// the shortcut once one has reached VOCO (command_binding.rs). Where the
/// panel can still load, its chord is the one setup names, and a command
/// typed once in a terminal doesn't make that chord work.
#[cfg(target_os = "linux")]
fn desktop_binding_is_the_shortcut() -> bool {
    desktop_binding() == Some(true)
}

/// None where a panel can take VOCO's chord; elsewhere whether a desktop
/// binding of `voco --toggle` has reached VOCO yet.
#[cfg(target_os = "linux")]
fn desktop_binding() -> Option<bool> {
    panel_setup::only_a_binding_helps(&panel_setup::cached_check()).then(command_binding::seen)
}

#[cfg(not(target_os = "linux"))]
fn desktop_binding() -> Option<bool> {
    None
}

#[cfg(not(target_os = "linux"))]
fn shortcut_unreachable(_app: &tauri::AppHandle, _preset: Preset) -> bool {
    false
}

/// `lost` tells that VOCO's panel took the chord until a moment ago.
#[cfg(target_os = "linux")]
fn notify_unreachable_shortcut(app: &tauri::AppHandle, lost: bool) {
    let Some(preset) = evdev_preset() else {
        return;
    };
    if !shortcut_unreachable(app, preset) {
        return;
    }
    let status = panel_setup::cached_check();
    if lost {
        let stop_in_tray = tray::recording(app).then(|| tray_shown() == Some(true));
        let (title, detail) =
            panel_setup::lost_shortcut_notice(preset.label(), status, stop_in_tray);
        // GNOME, which alone has the panel, shows notifications.
        send_passing_notification(title, &detail);
        return;
    }
    // Where the same missing panel leaves the top bar empty, one notice says
    // both, and the top bar's own stays silent.
    let detail = top_bar_is_empty()
        .then(|| panel_setup::unreachable_shortcut_and_top_bar_detail(preset.label(), &status))
        .flatten()
        .or_else(|| {
            panel_setup::unreachable_shortcut_detail(
                preset.label(),
                status,
                false,
                login_start::compositor(),
            )
        });
    if let Some(detail) = detail {
        send_notification(SHORTCUT_UNREACHABLE, &detail);
    }
}

/// Where something else holds the shortcut on X11, pressing it never reaches
/// VOCO. Say so once per launch if that still is so 20 s later, as for a
/// program that took the keys at login before VOCO.
#[cfg(target_os = "linux")]
fn notify_held_shortcut(app: tauri::AppHandle) {
    static NOTIFIED: AtomicBool = AtomicBool::new(false);
    if NOTIFIED.load(Ordering::SeqCst) {
        return;
    }
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(20));
        let seen_last_screen = setup_window::wait();
        // Setup's last screen has just said it. And what to do needs Settings,
        // which a window closed for good doesn't open.
        if seen_last_screen || tray::window_is_closed(&app) {
            return;
        }
        if let Some(refusal) = held_shortcut(&app) {
            if !NOTIFIED.swap(true, Ordering::SeqCst) {
                send_notification(SHORTCUT_UNREACHABLE, &refusal);
            }
        }
    });
}

/// What VOCO says of a shortcut that something else holds on X11, while it
/// does. Another one chosen meanwhile works at once. Not where the keys may be
/// the person's own for `voco --toggle`, or the snap's entry in GNOME's keyboard
/// shortcuts: the desktop holds those, and they work.
#[cfg(target_os = "linux")]
fn held_shortcut(app: &tauri::AppHandle) -> Option<String> {
    let held_for_voco = command_binding::seen()
        || tray::current_hotkey(app).is_ok_and(|hotkey| gnome_shortcut::present(&hotkey));
    let grabbed = REGISTERED_PLUGIN_SHORTCUT
        .lock()
        .is_ok_and(|binding| binding.is_some());
    let refusal = fallback_failure().last();
    refusal.filter(|why| !grabbed && !held_for_voco && why.starts_with(SHORTCUT_HELD))
}

/// Neither the companion nor a tray shows VOCO in the top bar.
#[cfg(target_os = "linux")]
fn top_bar_is_empty() -> bool {
    !panel::is_attached() && tray_shown() == Some(false)
}

#[cfg(target_os = "linux")]
fn tray_starts_dictation() -> bool {
    shortcut_readiness::tray_starts(panel::is_attached(), login_start::compositor(), tray_shown)
}

/// Whether the desktop shows tray icons; None when unknown.
#[cfg(target_os = "linux")]
fn tray_shown() -> Option<bool> {
    shortcut_readiness::tray_shown(
        status_notifier_host_present(),
        is_wayland_session(),
        x11_keyboard::shows_tray_icons,
    )
}

#[cfg(not(target_os = "linux"))]
fn tray_starts_dictation() -> bool {
    true
}

/// Without the companion or anything that shows tray icons, which stock Debian
/// and Fedora GNOME both lack, VOCO has nothing in the top bar. After the
/// panel's usual attach time, say so once and how to add one, unless setup's
/// last screen has just said it. With a companion, say that its update waits.
#[cfg(target_os = "linux")]
fn notify_top_bar_needs(app: tauri::AppHandle) {
    std::thread::spawn(move || {
        std::thread::sleep(std::time::Duration::from_secs(20));
        wait_for_open_screen(screen_is_covered, std::thread::sleep);
        let seen_last_screen = setup_window::wait();
        // "VOCO stopped working" has said all that helps: this names what to do
        // in a window that no longer opens, and comes with the next start. So
        // does the panel's update, which isn't noted as said yet.
        if tray::window_is_closed(&app) {
            return;
        }
        if panel::is_attached() {
            if panel_setup::panel_update_is_news(&panel_setup::cached_check()) && !seen_last_screen
            {
                let (summary, body) = panel_setup::PANEL_UPDATE_WAITS;
                send_notification(summary, body);
            }
            return;
        }
        if !top_bar_is_empty() {
            return;
        }
        let status = panel_setup::cached_check();
        let unreachable = evdev_preset()
            .filter(|preset| shortcut_unreachable(&app, *preset))
            .map(Preset::label);
        if panel_setup::top_bar_said(seen_last_screen, unreachable, &status) {
            return;
        }
        let detail = panel_setup::missing_top_bar_detail(status);
        send_passing_notification("VOCO has no icon in the top bar", &detail);
    });
}

/// Whether a tray host owns the StatusNotifierWatcher name; None when unknown.
/// A watcher can own it while nothing draws its icons, and its property
/// `IsStatusNotifierHostRegistered` doesn't tell: KDE's watcher and Ubuntu's
/// AppIndicator extension always answer yes.
#[cfg(target_os = "linux")]
fn status_notifier_host_present() -> Option<bool> {
    session_bus_name_owned("org.kde.StatusNotifierWatcher")
}

/// Whether a program has `name` on the session bus; None when unknown.
#[cfg(target_os = "linux")]
pub(crate) fn session_bus_name_owned(name: &str) -> Option<bool> {
    use glib::variant::ToVariant;
    use webkit2gtk::gio;
    let bus = gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE).ok()?;
    bus.call_sync(
        Some("org.freedesktop.DBus"),
        "/org/freedesktop/DBus",
        "org.freedesktop.DBus",
        "NameHasOwner",
        Some(&(name,).to_variant()),
        None,
        gio::DBusCallFlags::NONE,
        500,
        gio::Cancellable::NONE,
    )
    .ok()?
    .get::<(bool,)>()
    .map(|(owned,)| owned)
}

/// VOCO 2026.0.60 and earlier pasted through `voco-ydotoold.service`. After the
/// upgrade its unit file is gone, but this login's enablement link remains and
/// an instance can keep running or restarting until sign-out. Retire only
/// VOCO's own unit: the link must point at the file the old package shipped.
#[cfg(target_os = "linux")]
fn retire_legacy_input_service() {
    const UNIT: &str = "voco-ydotoold.service";
    let Some(config) = dirs::config_dir() else {
        return;
    };
    let link = config
        .join("systemd/user/graphical-session.target.wants")
        .join(UNIT);
    let ours = std::fs::read_link(&link)
        .is_ok_and(|target| target == std::path::Path::new("/usr/lib/systemd/user").join(UNIT));
    if !ours
        || std::path::Path::new("/usr/lib/systemd/user")
            .join(UNIT)
            .exists()
    {
        return;
    }
    if let Err(error) = std::fs::remove_file(&link) {
        warn!("Could not remove the retired input service link: {error}");
        return;
    }
    // Off the startup path; the manager may no longer know the unit at all.
    std::thread::spawn(|| {
        for arguments in [
            ["--user", "stop", UNIT].as_slice(),
            ["--user", "daemon-reload"].as_slice(),
        ] {
            let _ = process_runner::command("systemctl")
                .args(arguments)
                .status();
        }
        info!("Retired VOCO's previous Wayland input service");
    });
}

pub fn run() -> Result<(), String> {
    // First of all: no crash may write one, and every process VOCO starts
    // takes this over.
    let dumps_refused = core_dumps::refuse();
    let lock = activation::lock_or_ask(|| match single_instance::acquire() {
        Ok(guard) => Ok(Some(guard)),
        #[cfg(target_os = "linux")]
        Err(single_instance::SingleInstanceError::AlreadyRunning { .. }) => Ok(None),
        Err(error) => Err(error.to_string()),
    })?;
    let Some(single_instance_guard) = lock else {
        return Ok(());
    };

    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info"))
        .format_timestamp_millis()
        .init();
    if let Err(error) = dumps_refused {
        warn!("A crash could write dictated words to a core dump: {error}");
    }
    // Before GTK starts: it removes DESKTOP_AUTOSTART_ID from the environment.
    activation::note_launch();
    // Before GTK too, and before any thread that could read the environment.
    #[cfg(target_os = "linux")]
    graphics::draw_without_opengl_where_no_card_helps();
    // Before GTK and before the first call to a bus: a signal that comes before
    // this ends VOCO without its cleanup.
    #[cfg(target_os = "linux")]
    install_socket_cleanup_signal_handler();
    // Before anything else starts. Without these variables GTK would still take
    // a Wayland desktop on the default socket, where VOCO could do nothing, and
    // where GTK finds no display the Tauri library panics.
    #[cfg(target_os = "linux")]
    {
        let session = session_type_from_environment();
        if session == SessionType::NoDesktop {
            return Err(insertion::NO_DESKTOP_SESSION_DETAIL.into());
        }
        if session == SessionType::X11OrOther {
            // Left to itself GTK looks for Wayland first, so in an X11 desktop
            // over VNC or RDP the window opened on the person's Wayland desktop
            // at the computer.
            gtk::gdk::set_allowed_backends("x11,*");
        }
        if let Err(error) = activation::listen() {
            warn!("Launcher activation unavailable: {error}");
        }
        if gtk::init().is_err() {
            cleanup_socket_files();
            return Err(insertion::NO_DESKTOP_SESSION_DETAIL.into());
        }
    }

    #[cfg(target_os = "linux")]
    if is_wayland_session() {
        // The snap reaches neither systemd's user manager nor /dev/uinput; the
        // companion types for it.
        let confined = confinement::is_snap();
        if !confined {
            retire_legacy_input_service();
        }
        // Bind the originating login before another session can become active.
        if let Err(detail) = desktop_session::require_active() {
            warn!("{detail}");
        }
        // Created now so the compositor has added the device long before the
        // first paste; a failure stays visible through desktop setup status.
        if !confined {
            if let Err(detail) = virtual_keyboard::ensure() {
                warn!("{detail}");
            }
        }
    } else {
        x11_keyboard::release_left_keys();
    }
    performance::initialize();
    update_install::clear_interrupted_install();
    // In this order: the choice of recorder reads what the snap could record
    // as it started.
    confinement::note_startup();
    native_capture_commands::initialize();

    // Written before Tauri starts, in the directory this process has locked, so
    // a full or unwritable one takes the ordinary startup-failure path.
    let tray_icons = tray_icons::TrayIcons::new(single_instance_guard.directory())
        .map_err(|error| format!("could not write the tray icons: {error}"))?;
    let context = tauri::generate_context!();
    // Before Tauri starts, for the same reason.
    let window_data = window_data::directory(
        dirs::data_local_dir(),
        &context.config().identifier,
        single_instance_guard.directory(),
    )
    .map_err(|error| format!("could not make a folder for its window: {error}"))?;
    // After all that can end the start: what it moves to Review, only a start
    // that goes on can say. Recovery is optional: an unusable journal must not
    // block dictation.
    if let Err(error) = open_crash_journal() {
        warn!("Crash recovery is unavailable: {error}");
    }

    tauri::Builder::default()
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(single_instance_guard)
        .manage(ibus_shortcut::IbusShortcutService::default())
        .on_page_load(|webview, payload| {
            if matches!(payload.event(), tauri::webview::PageLoadEvent::Started) {
                if webview.label() == "main" {
                    renderer_replaced(webview.app_handle());
                }
                // Close the private channel first, so the engine drops a
                // shortcut armed or triggered for the previous renderer
                // before its replacement can start.
                close_ibus_channel(webview.app_handle());
            }
        })
        .invoke_handler(tauri::generate_handler![
            confinement::store_updates,
            login_start::login_start_available,
            login_start::login_start_by_hand,
            update_install::update_install_availability,
            update_install::install_update,
            update_install::cancel_update_install,
            update_install::update_install_status,
            update_install::dismiss_update_install,
            confinement::microphone_access,
            confinement::recording_access,
            processor::speech_processor_problem,
            crash_recovery::has_crash_recovery,
            crash_recovery::list_crash_recovery,
            crash_recovery::get_crash_journal_epoch,
            crash_recovery::dismiss_crash_recovery,
            crash_recovery::begin_crash_journal,
            crash_recovery::update_crash_journal,
            crash_recovery::finish_crash_journal,
            crash_recovery::keep_crash_journal,
            speech_stream::speech_stream,
            native_capture_commands::native_capture_capabilities,
            native_capture_commands::default_microphone_label,
            native_capture_commands::native_capture_list_sources,
            native_capture_commands::native_capture_select_source,
            native_capture_commands::native_capture_begin,
            native_capture_commands::native_capture_drain,
            native_capture_commands::native_capture_stop,
            native_capture_commands::native_capture_cancel,
            native_capture_commands::debug_native_capture_enabled,
            native_capture_commands::save_debug_native_retained_source,
            get_config,
            reload_config_from_disk,
            reset_config_to_defaults,
            save_config_patch,
            load_cached_update_state,
            save_cached_update_state,
            get_desktop_paste_status,
            get_desktop_input_status,
            get_panel_setup_status,
            enable_gnome_panel,
            begin_desktop_typing,
            get_portal_setup_status,
            allow_portal_typing,
            hold_gnome_shortcut,
            choose_gnome_shortcut,
            open_problem_report,
            activation::take_launcher_activation,
            paste_desktop_text,
            copy_desktop_text,
            desktop_paste_unread,
            get_runtime_diagnostics,
            start_browser_field,
            refresh_shortcut_heartbeat,
            ack_browser_stop,
            append_browser_field,
            cancel_browser_field,
            release_browser_recording,
            begin_runtime_status_session,
            sync_runtime_status,
            sync_panel_level,
            trace_frontend_hotkey_event,
            log_dictation_failure,
            diagnostic_logging,
            has_pending_hotkey_toggle,
            hide_status_overlay,
            set_window_click_through,
            fix_window_size,
            present_window,
            show_notification,
            unshown_notices,
            forget_unshown_notices,
            open_external_url,
            open_config_directory,
            get_account_name,
        ])
        .setup(|app| {
            // Tauri maps a visible window as it creates it, before it can say
            // that it asks for no keyboard. Where the hidden window stays
            // mapped, it is created unmapped and mapped below.
            tauri::WebviewWindowBuilder::from_config(app.handle(), &app.config().app.windows[0])?
                .data_directory(window_data)
                .visible(hidden_window_unmaps())
                .build()?;

            let browser_app = app.handle().clone();
            let browser = browser_broker::BrowserBroker::bind(move |trigger| {
                // A Stop never waits for the page.
                let page_current = trigger.action == "start"
                    && page_takes_start(
                        || SHORTCUT_RENDERER_HEARTBEAT_MS.load(Ordering::SeqCst),
                        shortcut_monotonic_ms,
                        || {
                            let _ = browser_app.emit_to("main", SHORTCUT_HEARTBEAT_EVENT, ());
                        },
                        || std::thread::sleep(std::time::Duration::from_millis(5)),
                    );
                BROWSER_EVENT_DELIVERY.dispatch(
                    trigger,
                    FRONTEND_HOTKEY_HANDLER_READY.load(Ordering::SeqCst),
                    page_current,
                    || {
                        #[cfg(target_os = "linux")]
                        {
                            start_refused_locked("browser_start_suppressed_locked", "browser")
                        }
                        #[cfg(not(target_os = "linux"))]
                        {
                            false
                        }
                    },
                    |event| {
                        browser_app
                            .emit_to("main", TOGGLE_DICTATION_EVENT, event.clone())
                            .is_ok()
                    },
                )
            });
            if let Err(error) = &browser {
                warn!("Browser integration unavailable: {error}");
            }
            app.manage(BrowserIntegration(browser.ok()));
            let startup_ms = now_ms();
            FRONTEND_HOTKEY_HANDLER_READY.store(false, Ordering::SeqCst);
            if let Ok(mut pending_backend) = PENDING_TOGGLE_BACKEND.lock() {
                *pending_backend = None;
            }
            trace_hotkey_event("app_start", Some("internal"));
            #[cfg(target_os = "linux")]
            {
                let lock_app = app.handle().clone();
                // A stop-only request: the renderer admits it for a running
                // dictation and ignores it otherwise, so a lock never starts one.
                desktop_session::watch_lock(move |said| {
                    trace_hotkey_event("session_locked_stop", Some(said));
                    // GNOME closed it at its own lock, but not for the rest.
                    portal_keys::end();
                    // A toggle still waiting for the renderer came before the lock.
                    if let Ok(mut pending_backend) = PENDING_TOGGLE_BACKEND.lock() {
                        *pending_backend = None;
                    }
                    let stop = serde_json::json!({
                        "triggerId": "session:locked",
                        "action": "stop",
                        "detail": desktop_session::stop_detail(said),
                    });
                    if let Err(error) = lock_app.emit_to("main", TOGGLE_DICTATION_EVENT, stop) {
                        error!("Could not stop dictation for the screen lock: {error}");
                    }
                });
            }
            if let Some(start) = shortcut_passes(confinement::is_snap(), is_wayland_session()) {
                start(app.handle().clone());
            }
            let configured_hotkey = configured_hotkey();
            keep_login_start_in_step_at_startup();
            let hotkey = configured_hotkey.hotkey;
            let app_handle = app.handle().clone();
            // Settings VOCO can't read open their own repair, not setup.
            #[cfg(target_os = "linux")]
            setup_window::settings(
                AppConfig::load().map_or(true, |config| config.onboarding_completed),
            );
            #[cfg(target_os = "linux")]
            portal_keys::setup(app.handle());
            EVDEV_PRESET.store(Preset::encode(Preset::of(&hotkey)), Ordering::SeqCst);
            let wayland_session = is_wayland_session();
            let use_evdev_hotkey = uses_evdev_hotkey(wayland_session, &hotkey);
            USE_EVDEV_HOTKEY.store(use_evdev_hotkey, Ordering::SeqCst);
            trace_hotkey_event(
                "hotkey_backend_selected",
                Some(if use_evdev_hotkey {
                    "evdev"
                } else {
                    "global_shortcut"
                }),
            );

            #[cfg(target_os = "linux")]
            grant_webview_permissions(app);
            #[cfg(target_os = "linux")]
            reload_when_web_process_stops(app);

            // Force WebView to load eagerly (required for Wayland)
            if let Some(window) = app.get_webview_window("main") {
                #[cfg(target_os = "linux")]
                window_focus::before_first_map(&window);
                let _ = window.show();
                let _ = window.set_always_on_top(true);
                let _ = set_click_through(&window, true);
                // Where the hidden window stays mapped, a window manager can
                // give it the keyboard: it gives it back (`window_focus.rs`).
                #[cfg(target_os = "linux")]
                if !hidden_window_unmaps() {
                    window_focus::watch(&window);
                }
                let _ = hide_overlay_window(&window);
            }

            let registered = sync_global_shortcut_binding(
                &app_handle,
                &hotkey,
                should_register_shortcut_fallback(wayland_session),
            );
            let failure = match registered {
                // While VOCO can't use the settings it asks for its default
                // keys, which may not be the person's: no notice names them,
                // and Retry or Reset asks anew.
                Err(e) if get_config(false).is_err() => Some(e),
                registered => new_fallback_failure(&app_handle, registered),
            };
            if let Some(e) = failure {
                warn!("{e}");
            }

            if use_evdev_hotkey {
                info!("evdev hotkey backend selected for {hotkey}");
            } else if wayland_session {
                info!("{hotkey} on Wayland needs a desktop shortcut for voco --toggle");
            } else {
                info!("global shortcut backend selected for {hotkey}");
            }

            info!("Hotkey backend setup attempted");
            info!(
                "[timing] app start -> hotkey backend setup attempt: {}ms",
                now_ms() - startup_ms
            );

            start_socket_listener(app_handle.clone());
            activation::start(&app_handle);

            #[cfg(target_os = "linux")]
            if use_evdev_hotkey {
                ensure_evdev_hotkey_listener(&app_handle);
            }
            #[cfg(target_os = "linux")]
            notify_top_bar_needs(app_handle.clone());

            // The renderer, the model thread and the companion all assume the
            // tray state exists, so a VOCO without it stops here.
            tray::setup_tray(app, &hotkey, tray_icons)?;
            #[cfg(target_os = "linux")]
            {
                panel::setup(app.handle());
                // After the tray state: keys GNOME Settings changed while
                // VOCO wasn't running are saved through it.
                gnome_shortcut::setup(app.handle(), &hotkey);
            }
            if let Some((title, notice)) = configured_hotkey.notice {
                warn!("{notice}");
                send_notification(title, &notice);
            }
            announce_review();

            let model_handle = app.handle().clone();
            std::thread::spawn(move || {
                if let Err(error) = prepare_model_at_startup(&model_handle) {
                    error!("Selected speech model startup failed: {error}");
                }
            });

            Ok(())
        })
        .build(context)
        .map_err(|error| error.to_string())?
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                crash_recovery::clean_exit();
                #[cfg(target_os = "linux")]
                {
                    x11_keyboard::end();
                    portal_keys::end();
                }
                performance::shutdown();
                native_capture_commands::shutdown();
                close_ibus_channel(app);
                cleanup_socket_files();
                #[cfg(target_os = "linux")]
                {
                    insertion::hand_over_copy();
                    confinement::end_clipboard_helpers();
                    gnome_shortcut::end();
                }
            }
        });

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use config::PatchField;

    #[test]
    fn every_clean_exit_hands_over_the_copy_voco_holds() {
        let (code, _) = include_str!("lib.rs").split_once("\nmod tests {").unwrap();
        let exits: Vec<_> = code.split("crash_recovery::clean_exit();").collect();
        // A signal, and the event loop's end, which Quit and an update bring.
        assert_eq!(exits.len(), 3);
        for exit in &exits[1..] {
            let (before, _) = exit
                .split_once("confinement::end_clipboard_helpers();")
                .unwrap();
            assert!(before.contains("insertion::hand_over_copy();"));
        }
    }

    #[test]
    fn the_shortcut_under_vocos_shift_is_the_same_chord_with_shift() {
        for (hotkey, shifted) in [
            ("Super+X", Some("Shift+Super+X")),
            ("Alt+D", Some("Shift+Alt+D")),
            ("Ctrl+F8", Some("Shift+Ctrl+F8")),
            // Shift is in these already.
            ("Alt+Shift+D", None),
            ("not a shortcut", None),
        ] {
            let chord = shifted_shortcut(hotkey);
            assert_eq!(chord.as_deref(), shifted, "{hotkey}");
            if let Some(chord) = chord {
                assert!(chord
                    .parse::<tauri_plugin_global_shortcut::Shortcut>()
                    .is_ok());
            }
        }
    }

    #[test]
    fn a_failure_the_window_names_is_one_bounded_log_line() {
        let reason = "Native capture operation timed out";
        assert_eq!(one_log_line(reason), reason);
        assert_eq!(
            one_log_line("NotReadableError:\n[WARN]\x1b[2J"),
            "NotReadableError:[WARN][2J"
        );
        assert_eq!(one_log_line(&"é".repeat(5000)), "é".repeat(200));
    }

    #[test]
    fn a_lock_drops_the_toggle_that_waited_for_the_renderer() {
        let pending = Mutex::new(Some("evdev".to_string()));
        assert_eq!(take_pending_toggle(&pending, true), None);
        assert_eq!(*pending.lock().unwrap(), None);
        *pending.lock().unwrap() = Some("evdev".to_string());
        assert_eq!(
            take_pending_toggle(&pending, false).as_deref(),
            Some("evdev")
        );
        assert_eq!(take_pending_toggle(&pending, false), None);
    }

    #[test]
    fn a_press_while_the_settings_are_unreadable_is_answered_and_never_replayed() {
        let pending = Mutex::new(Some("global_shortcut".to_string()));
        // Readable, or not reported yet: it goes on waiting for the renderer.
        assert!(!take_paused_toggle(&pending, false));
        assert!(pending.lock().unwrap().is_some());
        // Unreadable: answered once, and the renderer that follows the repair
        // finds nothing to replay.
        assert!(take_paused_toggle(&pending, true));
        assert!(!take_paused_toggle(&pending, true));
        assert_eq!(take_pending_toggle(&pending, false), None);
        // A press while the window then loads waits for it as at any start.
        *pending.lock().unwrap() = Some("socket".to_string());
        assert!(!take_paused_toggle(&pending, false));
        assert_eq!(
            take_pending_toggle(&pending, false).as_deref(),
            Some("socket")
        );
    }

    /// The tray of a bar that shows X11 icons only, such as i3's: it owns the
    /// screen's tray selection as long as this connection lasts.
    #[cfg(target_os = "linux")]
    fn x11_tray() -> x11rb::rust_connection::RustConnection {
        use x11rb::{connection::Connection, protocol::xproto::ConnectionExt};
        let (bar, screen) = x11rb::connect(None).expect("the private X server");
        let window = bar.setup().roots[screen].root;
        let name = bar.intern_atom(false, b"_NET_SYSTEM_TRAY_S0").unwrap();
        let selection = name.reply().unwrap().atom;
        bar.set_selection_owner(window, selection, x11rb::CURRENT_TIME)
            .unwrap()
            .check()
            .unwrap();
        bar
    }

    /// The real server, and a session bus without a StatusNotifier host. Run
    /// by the X11 application delivery suite.
    #[cfg(target_os = "linux")]
    #[test]
    #[ignore = "Needs a private X server and session bus without a tray"]
    fn on_x11_without_a_host_the_tray_is_there_while_something_shows_x11_icons() {
        assert_eq!(status_notifier_host_present(), Some(false));
        assert!(!tray_starts_dictation(), "no icon has a menu to open");
        assert!(top_bar_is_empty(), "nothing shows VOCO's icon");
        let _bar = x11_tray();
        assert!(tray_starts_dictation(), "the X11 icon has the menu");
        assert!(!top_bar_is_empty(), "the X11 icon is there");
    }

    #[test]
    fn a_voco_that_must_be_quit_names_a_way_without_a_menu() {
        // GNOME on Debian 13 and Fedora 44 shows no tray icons.
        for text in [window_closed_notice(), activation::UNANSWERED] {
            assert!(
                text.contains("or sign out and back in, then open it again"),
                "{text}"
            );
        }
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn an_updated_snap_marks_failed_pastes_and_keeps_words_in_its_shared_folder() {
        // A child, since what snapd says is in a process's environment.
        if std::env::var_os("VOCO_UPDATED_SNAP_FIXTURE").is_some() {
            open_crash_journal().unwrap();
            // Refused before it asks the desktop for anything.
            let failed = insertion::correlated_desktop_paste("", None).unwrap_err();
            println!("{}", serde_json::to_string(&failed).unwrap());
            return;
        }
        let root = std::env::temp_dir().join(format!("voco-updated-snap-{}", std::process::id()));
        let [snap, common, state] = ["17", "common", "state"].map(|folder| root.join(folder));
        std::fs::create_dir_all(&snap).unwrap();
        std::os::unix::fs::symlink("18", root.join("current")).unwrap();
        // What a VOCO up to 2026.0.82 left in its revision's folder.
        let [shared, earlier] =
            [&common, &state].map(|home| home.join("voco/crash-recovery/recovered.json"));
        std::fs::create_dir_all(earlier.parent().unwrap()).unwrap();
        let entry =
            r#"[{"id":"11111111-1111-1111-1111-111111111111","text":"Kept","createdAt":1}]"#;
        std::fs::write(&earlier, entry).unwrap();
        let start = |snap_name: &str| {
            let mut voco = std::process::Command::new(std::env::current_exe().unwrap());
            voco.args(["--exact", "--nocapture"])
                .arg("tests::an_updated_snap_marks_failed_pastes_and_keeps_words_in_its_shared_folder")
                .env("VOCO_UPDATED_SNAP_FIXTURE", "1")
                .env("SNAP_NAME", snap_name)
                .env("SNAP", &snap)
                .env("SNAP_USER_COMMON", &common)
                .env("XDG_STATE_HOME", &state);
            let output = voco.output().unwrap();
            assert!(output.status.success(), "{output:?}");
            String::from_utf8(output.stdout).unwrap()
        };
        // A package has another snap's variables where that snap's terminal
        // started it.
        assert!(!start("another").contains(r#""updated""#));
        assert!(earlier.exists() && !common.exists());
        assert!(start("voco").contains(r#""updated":true"#));
        assert!(!earlier.exists());
        assert!(std::fs::read_to_string(shared).unwrap().contains("Kept"));
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_reloaded_window_names_review_when_the_dictation_is_there() {
        assert!(window_restarted_notice(true).contains("Open VOCO and choose Review"));
        assert!(!window_restarted_notice(false).contains("Review"));
    }

    #[test]
    fn a_closed_window_names_review_whichever_crash_left_words_there() {
        use tauri::async_runtime::block_on;
        const ID: &str = "11111111-1111-1111-1111-111111111111";
        let _alone = crash_recovery::JOURNAL_TEST
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let root = std::env::temp_dir().join(format!("voco-closed-window-{}", std::process::id()));
        std::fs::create_dir(&root).unwrap();
        crash_recovery::initialize(&root, None).unwrap();
        assert!(!window_closed_notice().contains("Review"));
        block_on(crash_recovery::begin_crash_journal(ID.into(), 0)).unwrap();
        let heard = crash_recovery::update_crash_journal(ID.into(), 0, 1, "Not typed yet".into());
        block_on(heard).unwrap();
        assert!(crash_recovery::window_died());
        // The crash after which VOCO gives up came at rest.
        assert!(!crash_recovery::window_died());
        // Review opens only in a VOCO whose window loads.
        assert!(window_closed_notice().contains("open it again and choose Review"));
        block_on(crash_recovery::dismiss_crash_recovery(ID.into())).unwrap();
        assert!(!window_closed_notice().contains("Review"));
        std::fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_press_two_routes_hear_is_refused_once() {
        // Where VOCO says why nothing starts, each refusal is a notification.
        let (last, said) = (AtomicI64::new(-1), std::cell::Cell::new(0));
        let refused = || {
            said.set(said.get() + 1);
            true
        };
        let evdev = AtomicI64::new(-1);
        let press =
            |now, suppressed| admit_press(&last, &evdev, now, "test", || suppressed, refused);
        // The second copy is dropped by its route's lease, or by the debounce.
        assert!(!press(1_000, true) && !press(1_000, false) && !press(1_005, false));
        assert_eq!(said.get(), 1);
        // The next press gets its own answer.
        assert!(!press(1_000 + TOGGLE_DEBOUNCE_MS, false));
        assert_eq!(said.get(), 2);
        // Nothing refuses it: one copy goes on.
        let free = |now| admit_press(&last, &evdev, now, "test", || false, || false);
        assert!(free(5_000) && !free(5_005));
    }

    #[test]
    fn a_press_just_after_the_window_took_a_dictation_with_it_is_the_stop_of_it() {
        let now = Instant::now();
        let after = |ms| now + std::time::Duration::from_millis(ms);
        let lost = Mutex::new(None);
        // No dictation was lost: every press goes on to the window.
        assert!(!takes_late_stop(&lost, now));
        *lost.lock().unwrap() = Some(now);
        assert!(takes_late_stop(&lost, after(1_499)));
        // The next press starts, however soon it comes.
        assert!(!takes_late_stop(&lost, after(1_499)));
        // So does the first one, once the person can have seen it.
        *lost.lock().unwrap() = Some(now);
        assert!(!takes_late_stop(&lost, after(1_500)));
        // A press VOCO took before it saw the window go was that Stop too.
        *lost.lock().unwrap() = Some(after(20));
        assert!(takes_late_stop(&lost, now));
    }

    #[test]
    fn only_the_tray_menus_start_dictation_says_that_it_is_a_start() {
        assert_eq!(
            toggle_payload("internal"),
            Some(serde_json::json!({"triggerId": "tray:start"}))
        );
        for press in [
            "global_shortcut",
            "evdev",
            "ibus",
            "gnome_panel",
            "gnome_shortcut",
            "socket",
        ] {
            assert_eq!(toggle_payload(press), None, "{press}");
        }
        assert!(include_str!("../../src/App.tsx").contains("triggerId !== \"tray:start\""));
    }

    #[test]
    fn the_window_and_voco_say_the_same_to_a_late_stop() {
        let trigger = include_str!("../../src/lib/dictationTrigger.ts");
        let session = include_str!("../../src/lib/dictationSession.ts");
        for text in [ALREADY_STOPPED.0, ALREADY_STOPPED.1] {
            assert!(trigger.contains(&format!("\"{text}\"")), "{text}");
        }
        assert_eq!(LATE_STOP.as_millis(), 1_500);
        assert!(session.contains("LATE_STOP_MS = 1_500;"));
    }

    #[test]
    fn a_window_that_keeps_crashing_loads_again_three_times_in_five_minutes() {
        let mut reloads = std::collections::VecDeque::new();
        let first = Instant::now();
        let at = |seconds| first + std::time::Duration::from_secs(seconds);
        assert!(web_process_reload_allowed(&mut reloads, at(0)));
        assert!(web_process_reload_allowed(&mut reloads, at(1)));
        assert!(web_process_reload_allowed(&mut reloads, at(2)));
        assert!(!web_process_reload_allowed(&mut reloads, at(3)));
        assert!(!web_process_reload_allowed(&mut reloads, at(299)));
        // Five minutes after the first reload, one more may follow.
        assert!(web_process_reload_allowed(&mut reloads, at(300)));
        assert!(!web_process_reload_allowed(&mut reloads, at(300)));
    }

    #[test]
    fn hotkey_trace_requires_explicit_opt_in() {
        assert_eq!(trace_modes(None, None), (false, false));
        assert_eq!(trace_modes(Some("true"), None), (false, false));
        assert_eq!(trace_modes(Some("1"), None), (true, false));
        assert_eq!(trace_modes(None, Some("1")), (false, true));
    }

    #[test]
    fn external_url_allowlist_accepts_voco_releases_and_exact_setup_guide() {
        assert!(is_allowed_external_url(DESKTOP_SETUP_GUIDE));
        // The snap's companion page, exactly.
        assert!(is_allowed_external_url(panel_setup::COMPANION_PAGE));
        assert!(!is_allowed_external_url(
            "https://extensions.gnome.org/#q=elsewhere"
        ));
        assert!(!is_allowed_external_url(
            "https://extensions.gnome.org/extension/11710/voco/?redirect=elsewhere"
        ));
        assert!(!is_allowed_external_url(
            "https://github.com/sergiopesch/voco/blob/master/docs/platform/README.md?redirect=elsewhere"
        ));
        assert!(is_allowed_external_url(
            "https://github.com/sergiopesch/voco/releases/tag/voco.2026.0.16"
        ));
        assert!(!is_allowed_external_url(
            "https://github.com/sergiopesch/voco"
        ));
        assert!(is_allowed_external_url(
            "https://github.com/sergiopesch/voco/releases/tag/voco.2026.0.7-beta.1"
        ));
        // Nothing in a tag leads the browser to another page of github.com.
        for elsewhere in [
            "voco.2026.0.16/../../../../attacker/repo/releases/download/x/voco-install",
            "voco.2026.0.16/..",
            "voco.2026.0.16?tab=elsewhere",
            "voco.2026.0.16#elsewhere",
            "voco.2026.0.16%2f..%2f..",
            "voco.2026.0.16 ",
            "voco.2026.0.16\n",
            "voco.",
            "voco.-",
            "../../../attacker/repo",
            "v2026.0.16",
            "",
        ] {
            assert!(
                !is_allowed_external_url(&format!(
                    "https://github.com/sergiopesch/voco/releases/tag/{elsewhere}"
                )),
                "{elsewhere:?}"
            );
        }
        assert!(!is_allowed_external_url(&format!(
            "https://github.com/sergiopesch/voco/releases/tag/voco.2026.{}",
            "1".repeat(64)
        )));
        assert!(!is_allowed_external_url(
            "https://example.com/sergiopesch/voco/releases/tag/voco.2026.0.16"
        ));
        assert!(!is_allowed_external_url(
            "http://github.com/sergiopesch/voco/releases/tag/voco.2026.0.16"
        ));
    }

    #[test]
    fn snap_setup_guide_matches_the_renderer_and_the_install_guide() {
        assert!(is_allowed_external_url(SNAP_SETUP_GUIDE));
        let renderer = include_str!("../../src/components/ControlPanel.tsx");
        assert!(renderer.contains(&format!("const SNAP_SETUP_GUIDE = \"{SNAP_SETUP_GUIDE}\";")));
        assert!(include_str!("../../../../docs/install.md")
            .lines()
            .any(|line| line == "## Snap Store"));
        assert!(SNAP_SETUP_GUIDE.ends_with("/docs/install.md#snap-store"));
    }

    #[test]
    fn desktop_setup_guide_matches_the_renderer_the_installer_and_the_docs() {
        let renderer = include_str!("../../src/components/ControlPanel.tsx");
        assert!(renderer.contains(&format!(
            "const DESKTOP_SETUP_GUIDE = \"{DESKTOP_SETUP_GUIDE}\";"
        )));
        let installer = include_str!("../../../../install");
        assert!(installer.contains(&format!("Setup instructions: {DESKTOP_SETUP_GUIDE}\"")));
        let (path, anchor) = DESKTOP_SETUP_GUIDE
            .strip_prefix("https://github.com/sergiopesch/voco/blob/master/")
            .and_then(|page| page.split_once('#'))
            .expect("a section of a page on master");
        assert_eq!(path, "docs/platform/README.md");
        // GitHub's heading anchors, outside fenced code.
        let mut fenced = false;
        let anchors: Vec<String> = include_str!("../../../../docs/platform/README.md")
            .lines()
            .filter(|line| {
                fenced ^= line.starts_with("```");
                !fenced && line.starts_with('#')
            })
            .map(|heading| {
                let title = heading.trim_start_matches('#').trim().to_lowercase();
                title
                    .chars()
                    .filter_map(|c| match c {
                        ' ' => Some('-'),
                        c if c.is_alphanumeric() || c == '-' || c == '_' => Some(c),
                        _ => None,
                    })
                    .collect()
            })
            .collect();
        assert!(anchors.iter().any(|known| known == anchor), "{anchor}");
        let security = include_str!("../../../../docs/security/README.md");
        assert!(security.contains(&format!("(../platform/README.md#{anchor})")));
    }

    #[test]
    fn consuming_shortcut_tracks_committed_config_without_plugin_reregistration() {
        let snapshot = |revision, hotkey: &str| ConfigSnapshot {
            revision,
            config: AppConfig {
                hotkey: hotkey.to_string(),
                ..AppConfig::default()
            },
        };
        let mut cached = None;
        refresh_shortcut_config(&mut cached, 0, || Ok(snapshot(0, "Alt+D"))).unwrap();
        // Both chords use evdev on Wayland: no plugin binding revision changes.
        refresh_shortcut_config(&mut cached, 1, || Ok(snapshot(1, "Alt+Shift+D"))).unwrap();
        assert_eq!(cached.as_ref().unwrap().config.hotkey, "Alt+Shift+D");
        // A write completing between the revision check and locked read must
        // publish the revision corresponding to the actual configuration read.
        refresh_shortcut_config(&mut cached, 2, || Ok(snapshot(3, "Ctrl+Shift+V"))).unwrap();
        refresh_shortcut_config(&mut cached, 3, || {
            panic!("must retain the committed snapshot")
        })
        .unwrap();
        assert_eq!(cached.as_ref().unwrap().config.hotkey, "Ctrl+Shift+V");
        assert!(
            refresh_shortcut_config(&mut cached, 4, || Err("write/read unavailable".into()))
                .is_err()
        );
        assert_eq!(cached.as_ref().unwrap().revision, 3);
    }

    #[test]
    fn a_shortcut_another_program_let_go_of_comes_back_wherever_voco_grabs_it() {
        for (snap, wayland) in [(false, false), (false, true), (true, false), (true, true)] {
            let passes = shortcut_passes(snap, wayland);
            // Outside the snap the passes also follow the IBus engine.
            assert_eq!(
                passes.is_some(),
                !snap || should_register_shortcut_fallback(wayland),
                "snap {snap}, Wayland {wayland}"
            );
        }
    }

    #[test]
    fn ibus_poll_failure_is_uncertain_only_when_the_poll_may_have_armed() {
        use shortcut_arbitration::PollOutcome;
        let poll = |armed| -> Result<_, ibus_shortcut::ShortcutPollFailure> {
            Ok(ibus_shortcut::ShortcutPoll {
                armed,
                trigger: None,
            })
        };
        let failure = |may_have_armed| -> Result<ibus_shortcut::ShortcutPoll, _> {
            Err(ibus_shortcut::ShortcutPollFailure { may_have_armed })
        };
        assert_eq!(ibus_poll_outcome(&poll(true)), PollOutcome::Armed);
        assert_eq!(ibus_poll_outcome(&poll(false)), PollOutcome::Disarmed);
        assert_eq!(ibus_poll_outcome(&failure(true)), PollOutcome::Uncertain);
        assert_eq!(ibus_poll_outcome(&failure(false)), PollOutcome::Unavailable);
    }

    #[test]
    fn a_page_rests_only_while_nothing_acts_on_its_heartbeat() {
        assert_eq!(heartbeat_pace(false, false), HEARTBEAT_AT_REST_MS);
        assert_eq!(heartbeat_pace(false, true), HEARTBEAT_MS);
        assert_eq!(heartbeat_pace(true, false), HEARTBEAT_MS, "just loaded");
        // No listener runs here, as in the snap, so nothing has asked for more.
        assert!(!SHORTCUT_HEARTBEAT_NEEDED.load(Ordering::SeqCst));
        let mut asks = HeartbeatAsks::default();
        // A page that rests is left alone, and one that is gone isn't asked.
        assert!(!asks.due(false, 0, 20_000));
        assert!(!asks.due(true, -1, 20_000));
        // An engine started: its page is asked at once, then twice a second.
        assert!(asks.due(true, 0, 20_050));
        assert!(!asks.due(true, 0, 20_100));
        assert!(!asks.due(true, 0, 20_549));
        assert!(asks.due(true, 0, 20_550));
        // Its answer is enough for as long as it keeps the faster pace, and the
        // engine is armed only on such an answer.
        assert!(!asks.due(true, 20_560, 20_600));
        assert!(!asks.due(true, 20_560, 20_560 + HEARTBEAT_MS + 100));
        assert!(asks.due(true, 20_560, 20_560 + HEARTBEAT_MS * 2));
        assert!(!shortcut_heartbeat_is_current(0, HEARTBEAT_AT_REST_MS / 2));
    }

    /// The first press in a Chromium tab, `answer` ms after which the page's
    /// heartbeat comes: whether it starts, how often the page was asked, and
    /// how long the press waited.
    fn chromium_start(last: i64, answer: Option<(i64, i64)>) -> (bool, u32, i64) {
        use std::cell::Cell;
        let pressed = 20_000;
        let (now, asks) = (Cell::new(pressed), Cell::new(0));
        let heartbeat = || match answer {
            Some((after, at)) if asks.get() > 0 && now.get() >= pressed + after => at,
            _ => last,
        };
        let taken = page_takes_start(
            heartbeat,
            || now.get(),
            || asks.set(asks.get() + 1),
            || now.set(now.get() + 5),
        );
        (taken, asks.get(), now.get() - pressed)
    }

    #[test]
    fn a_chromium_start_asks_a_page_that_rests_and_waits_for_it() {
        let answers = Some((15, 20_015));
        assert_eq!(chromium_start(19_500, answers), (true, 0, 0), "no rest");
        assert_eq!(chromium_start(0, answers), (true, 1, 15), "rested");
        // One that hangs is given up, and nothing starts on its old word.
        assert_eq!(chromium_start(0, None), (false, 1, START_HEARTBEAT_WAIT_MS));
        // One that is gone isn't asked, and one that goes isn't waited for.
        assert_eq!(chromium_start(-1, answers), (false, 0, 0));
        assert_eq!(chromium_start(0, Some((15, -1))), (false, 1, 15));
    }

    #[test]
    fn shortcut_heartbeat_uses_expiring_monotonic_elapsed_time() {
        assert!(!shortcut_heartbeat_is_current(-1, 0));
        assert!(shortcut_heartbeat_is_current(0, 0));
        assert!(shortcut_heartbeat_is_current(1000, 3999));
        assert!(!shortcut_heartbeat_is_current(1000, 4000));
        assert!(!shortcut_heartbeat_is_current(1000, 999));
    }

    #[cfg(unix)]
    #[test]
    fn frontend_trace_fields_accept_only_bounded_values() {
        assert!(FrontendTraceFields {
            selected_device_configured: Some(true),
            system_default_resolved: None,
            track_sample_rate: Some(48000),
            duration_ms: Some(42),
            dictation_session_id: Some(1),
        }
        .validate()
        .is_ok());

        assert!(FrontendTraceFields {
            selected_device_configured: None,
            system_default_resolved: None,
            track_sample_rate: Some(1),
            duration_ms: None,
            dictation_session_id: None,
        }
        .validate()
        .unwrap_err()
        .contains("Unsupported track sample rate"));

        assert!(FrontendTraceFields {
            selected_device_configured: None,
            system_default_resolved: None,
            track_sample_rate: None,
            duration_ms: Some(3_600_001),
            dictation_session_id: None,
        }
        .validate()
        .unwrap_err()
        .contains("Unsupported duration"));

        assert!(FrontendTraceFields {
            selected_device_configured: None,
            system_default_resolved: None,
            track_sample_rate: None,
            duration_ms: None,
            dictation_session_id: Some(0),
        }
        .validate()
        .unwrap_err()
        .contains("Unsupported dictation session id"));
    }

    #[test]
    fn dictation_trace_event_allowlist_covers_frontend_emissions() {
        let sources = [
            include_str!("../../src/hooks/useDictation.ts"),
            include_str!("../../src/lib/dictationRecording.ts"),
            include_str!("../../src/lib/desktopCaptureTail.ts"),
        ];
        let emitted_events: Vec<_> = sources
            .iter()
            .flat_map(|source| {
                source
                    .split("traceDictationEvent(")
                    .skip(1)
                    .filter_map(|call| call.trim_start().strip_prefix('"'))
                    .filter_map(|literal| literal.split_once('"').map(|(event, _)| event))
            })
            .collect();
        assert!(
            emitted_events.len() > 20,
            "frontend event extraction must cover real calls"
        );
        for event in emitted_events {
            assert!(
                is_supported_dictation_trace_event(event),
                "{event} should be accepted by the frontend trace allowlist"
            );
        }
        assert!(!is_supported_dictation_trace_event(
            "dictation_transcript_text"
        ));
    }

    #[test]
    fn hotkey_presets() {
        assert_eq!(Preset::of("Super+X"), Some(Preset::SuperX));
        assert_eq!(Preset::of("super+x"), Some(Preset::SuperX));
        assert_eq!(Preset::of("SUPER+KEYX"), Some(Preset::SuperX));
        assert_eq!(Preset::of("Cmd+X"), Some(Preset::SuperX));
        assert_eq!(Preset::of("Alt+D"), Some(Preset::AltD));
        assert_eq!(Preset::of("Alt+Shift+D"), Some(Preset::AltShiftD));
        assert_eq!(Preset::of("alt + d"), Some(Preset::AltD));
        assert_eq!(Preset::of("SHIFT+ALT+KEYD"), Some(Preset::AltShiftD));
        for custom in ["Super+D", "Alt+X", "Super+Shift+X", "Ctrl+Shift+V"] {
            assert_eq!(Preset::of(custom), None, "{custom}");
        }
        assert_eq!(Preset::of("not a shortcut"), None);
    }

    #[test]
    fn presets_keep_their_order_labels_and_accelerators() {
        let pinned = [
            (Preset::SuperX, "Super+X", "<Super>x"),
            (Preset::AltD, "Alt+D", "<Alt>d"),
            (Preset::AltShiftD, "Alt+Shift+D", "<Alt><Shift>d"),
        ];
        assert_eq!(Preset::ALL, pinned.map(|(preset, ..)| preset));
        for (preset, label, accelerator) in pinned {
            assert_eq!((preset.label(), preset.accelerator()), (label, accelerator));
            assert_eq!(Preset::of(label), Some(preset));
            assert!(validate_dictation_hotkey(label).is_ok());
        }
        assert_eq!(Preset::of(DEFAULT_HOTKEY), Some(Preset::SuperX));
        for preset in [None].into_iter().chain(Preset::ALL.map(Some)) {
            assert_eq!(Preset::decode(Preset::encode(preset)), preset);
        }
        assert_eq!(Preset::encode(Some(Preset::SuperX)), 0);
        assert_eq!(Preset::decode(3), None);
        assert_eq!(Preset::decode(u8::MAX), None);
    }

    #[test]
    fn dictation_hotkey_requires_a_non_shift_modifier() {
        for hotkey in ["D", "Shift+D", "F8", "Shift+Equal"] {
            assert!(
                validate_dictation_hotkey(hotkey)
                    .unwrap_err()
                    .contains("needs Alt, Ctrl or Super"),
                "unsafe hotkey was not rejected: {hotkey}"
            );
        }
    }

    #[test]
    fn a_letter_no_us_keyboard_types_is_refused_as_the_key_alone() {
        for hotkey in ["Ctrl+Alt+ı", "ctrl + alt + ı ", "Ctrl+Shift+İ"] {
            assert!(
                validate_dictation_hotkey(hotkey)
                    .unwrap_err()
                    .contains("from I in a shortcut"),
                "{hotkey}"
            );
        }
        for hotkey in ["Ctrl+Alt+é", "Ctrl+Alt+ß", "Ctrl+Alt+Ч", "Ctrl+NumpadComma"] {
            let key = hotkey.rsplit('+').next().unwrap();
            assert_eq!(
                validate_dictation_hotkey(hotkey).unwrap_err(),
                format!("VOCO can't use {key} in a shortcut. Choose another key.")
            );
        }
        // Typed on a Turkish keyboard, a modifier's name may have ı too.
        assert!(validate_dictation_hotkey("Alt+Shıft+D").is_ok());
        assert!(validate_dictation_hotkey("Ctrl+Alt+I").is_ok());
    }

    #[test]
    fn settings_record_keys_produces_shortcuts_this_parser_checks() {
        // ControlPanel.test.tsx asserts the renderer records exactly these strings.
        let cases: Vec<serde_json::Value> =
            serde_json::from_str(include_str!("../../src/components/recordedShortcuts.json"))
                .expect("recorder cases are JSON");
        assert!(!cases.is_empty());
        for case in cases {
            let shortcut = case["shortcut"].as_str().expect("recorded shortcut");
            assert_eq!(
                validate_dictation_hotkey(shortcut).is_ok(),
                case["accepted"].as_bool().expect("expected outcome"),
                "{shortcut}"
            );
        }
    }

    #[test]
    fn invalid_persisted_hotkeys_fall_back_without_touching_valid_values() {
        let mut invalid = AppConfig {
            hotkey: "Alt+".to_string(),
            ..AppConfig::default()
        };
        assert!(repair_invalid_configured_hotkey(&mut invalid).is_some());
        assert_eq!(invalid.hotkey, DEFAULT_HOTKEY);

        let mut reserved = AppConfig {
            hotkey: "shift + alt + r".to_string(),
            ..AppConfig::default()
        };
        assert!(repair_invalid_configured_hotkey(&mut reserved).is_none());
        assert_eq!(reserved.hotkey, "shift + alt + r");

        let mut modifierless = AppConfig {
            hotkey: "F8".to_string(),
            ..AppConfig::default()
        };
        assert!(repair_invalid_configured_hotkey(&mut modifierless).is_some());
        assert_eq!(modifierless.hotkey, DEFAULT_HOTKEY);

        let mut valid = AppConfig {
            hotkey: "Ctrl+Shift+V".to_string(),
            ..AppConfig::default()
        };
        assert!(repair_invalid_configured_hotkey(&mut valid).is_none());
        assert_eq!(valid.hotkey, "Ctrl+Shift+V");
    }

    #[test]
    fn a_shortcut_voco_cannot_use_is_explained_in_its_own_words() {
        for hotkey in ["Banana", "Ctrl+Banana", "Alt+", "Alt+D+F", ""] {
            assert_eq!(
                validate_dictation_hotkey(hotkey).unwrap_err(),
                format!(
                    "\"{hotkey}\" isn't a shortcut VOCO can use. A shortcut is Alt, Ctrl or \
                     Super plus one other key, such as Super+X."
                )
            );
        }
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_refused_shortcut_is_explained_in_plain_words() {
        use global_hotkey::Error::{AlreadyRegistered, FailedToRegister};
        let chord = "Ctrl+Alt+K";
        let refusal = |error: global_hotkey::Error| {
            let error: tauri_plugin_global_shortcut::Error = error.into();
            refused_shortcut(chord, &error.to_string())
        };
        let held = refusal(AlreadyRegistered(chord.parse().unwrap()));
        assert_eq!(
            held,
            "Your desktop or another program already uses Ctrl+Alt+K. Choose another shortcut."
        );
        // The person hears only of keys that something else holds, and a
        // keyboard without the key is refused as well.
        assert!(held.starts_with(SHORTCUT_HELD));
        let no_key = refusal(FailedToRegister(
            "Unable to find keycode for key: KeyK".into(),
        ));
        assert_eq!(
            no_key,
            "Your keyboard layout has no key for Ctrl+Alt+K. Choose another shortcut."
        );
        assert!(!no_key.starts_with(SHORTCUT_HELD));
        assert_eq!(
            refusal(FailedToRegister("no server".into())),
            "VOCO can't use Ctrl+Alt+K. Choose another shortcut."
        );
    }

    #[test]
    fn config_snapshot_validation_fails_closed_for_an_unpersisted_hotkey_repair() {
        let invalid = AppConfig {
            hotkey: "F8".to_string(),
            ..AppConfig::default()
        };
        assert!(validate_loaded_config(&invalid)
            .unwrap_err()
            .contains("needs Alt, Ctrl or Super"));

        let valid = AppConfig {
            hotkey: "Alt+D".to_string(),
            ..AppConfig::default()
        };
        assert!(validate_loaded_config(&valid).is_ok());
    }

    #[test]
    fn retry_and_reset_go_on_while_something_else_holds_the_shortcut() {
        let settings = |hotkey: &str| AppConfig {
            hotkey: hotkey.to_string(),
            ..AppConfig::default()
        };
        let mut tried = Vec::new();
        let adopted = adopt_config(Ok(settings("Alt+D")), |hotkey| {
            tried.push(hotkey.to_string());
            Err("Your desktop or another program already uses Alt+D.".into())
        });
        assert_eq!(adopted.map(|config| config.hotkey), Ok("Alt+D".into()));
        assert_eq!(tried, ["Alt+D"]);

        // Settings VOCO can't use leave the shortcut as it was.
        for unusable in [Err("unreadable".into()), Ok(settings("Banana"))] {
            assert!(adopt_config(unusable, |_| unreachable!()).is_err());
        }
    }

    #[test]
    fn hotkey_rollback_rebinds_the_previous_hotkey_and_names_a_failed_restore() {
        let mut rebound = Vec::new();
        let restored = restore_hotkey("Alt+D", "save failed".into(), |hotkey| {
            rebound.push(hotkey.to_string());
            Ok(())
        });
        assert_eq!(restored, "save failed");
        let failed = restore_hotkey("Alt+D", "save failed".into(), |hotkey| {
            rebound.push(hotkey.to_string());
            Err("grab refused".into())
        });
        assert_eq!(failed, "save failed. VOCO can't use Alt+D again either.");
        // An error that is a sentence keeps its one full stop.
        assert_eq!(
            restore_hotkey("Alt+D", "Choose another shortcut.".into(), |_| Err(
                "grab refused".into()
            )),
            "Choose another shortcut. VOCO can't use Alt+D again either."
        );
        assert_eq!(rebound, ["Alt+D", "Alt+D"]);
    }

    #[test]
    fn evdev_hotkey_backend_only_handles_supported_wayland_shortcuts() {
        assert_eq!(wayland_preset(true, "Super+X"), Some(Preset::SuperX));
        assert_eq!(wayland_preset(true, "Alt+D"), Some(Preset::AltD));
        assert_eq!(wayland_preset(true, "Alt+Shift+D"), Some(Preset::AltShiftD));
        assert_eq!(wayland_preset(true, "Ctrl+Shift+V"), None);
        assert_eq!(wayland_preset(true, "Control+Space"), None);
        assert_eq!(wayland_preset(false, "Super+X"), None);
        assert_eq!(wayland_preset(false, "Alt+D"), None);
        assert_eq!(wayland_preset(false, "Alt+Shift+D"), None);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_missing_panel_is_looked_for_once_the_screen_has_been_open_for_a_while() {
        // The screen at each moment, and the seconds waited until the look.
        let waited = |covered: &[bool]| {
            let (looks, waits) = (std::cell::Cell::new(0), std::cell::RefCell::new(vec![]));
            wait_for_open_screen(
                || {
                    looks.set(looks.get() + 1);
                    covered[looks.get() - 1]
                },
                |time| waits.borrow_mut().push(time.as_secs()),
            );
            assert_eq!(looks.get(), covered.len());
            waits.into_inner()
        };
        assert!(waited(&[false]).is_empty());
        // Never behind the lock screen, nor as the person returns from it, when
        // GNOME still turns the panel on again.
        assert_eq!(waited(&[true, true, true, false, false]), [30, 30, 5]);
        // Locked again before the panel had its time.
        assert_eq!(waited(&[true, false, true, false, false]), [30, 5, 30, 5]);
    }

    #[test]
    fn the_x11_grab_registers_only_outside_wayland() {
        let backends = |wayland, hotkey| {
            (
                wayland_preset(wayland, hotkey).is_some(),
                should_register_shortcut_fallback(wayland),
            )
        };
        assert_eq!(backends(true, "Alt+D"), (true, false));
        assert_eq!(backends(true, "Super+X"), (true, false));
        assert_eq!(backends(false, "Super+X"), (false, true));
        // VOCO registers nothing: it needs a desktop shortcut for voco --toggle.
        assert_eq!(backends(true, "Ctrl+Shift+V"), (false, false));
        assert_eq!(backends(false, "Ctrl+Shift+V"), (false, true));
        assert_eq!(backends(false, "Alt+D"), (false, true));
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn evdev_watches_only_real_keyboards_that_can_type_a_preset() {
        use evdev::{AttributeSet, KeyCode};
        let keys = |codes: &[KeyCode]| codes.iter().copied().collect::<AttributeSet<KeyCode>>();
        let alt_d = keys(&[KeyCode::KEY_LEFTALT, KeyCode::KEY_D]);
        let right_alt_d = keys(&[KeyCode::KEY_RIGHTALT, KeyCode::KEY_D]);
        let super_x = keys(&[KeyCode::KEY_LEFTMETA, KeyCode::KEY_X]);
        assert!(supports_evdev_hotkey_parts(
            Some("AT Translated Set 2 keyboard"),
            Some(&*alt_d)
        ));
        assert!(supports_evdev_hotkey_parts(None, Some(&*right_alt_d)));
        assert!(supports_evdev_hotkey_parts(None, Some(&*super_x)));
        for unable in [
            keys(&[KeyCode::KEY_LEFTALT, KeyCode::KEY_R]),
            keys(&[KeyCode::KEY_LEFTMETA, KeyCode::KEY_D]),
            keys(&[KeyCode::KEY_LEFTALT, KeyCode::KEY_X]),
            keys(&[KeyCode::KEY_D]),
        ] {
            assert!(!supports_evdev_hotkey_parts(None, Some(&*unable)));
        }
        assert!(!supports_evdev_hotkey_parts(None, None));
        for synthetic in ["VOCO virtual keyboard", "ydotoold virtual device"] {
            assert!(!supports_evdev_hotkey_parts(Some(synthetic), Some(&*alt_d)));
        }
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn evdev_hotkey_ignores_synthetic_keyboards() {
        assert!(is_ignored_evdev_device_name("VOCO virtual keyboard"));
        assert!(is_ignored_evdev_device_name("ydotoold virtual device"));
        assert!(is_ignored_evdev_device_name("YDOTOOLD Virtual Device"));
        assert!(!is_ignored_evdev_device_name(
            "AT Translated Set 2 keyboard"
        ));
    }

    #[test]
    fn apply_and_validate_patch_normalizes_nfd_my_words() {
        let previous = AppConfig::default();
        let nfd_entry = "Siobha\u{301}n Kelly"; // NFD: decomposed combining acute
        let nfc_expected = "Siobhán Kelly"; // NFC: precomposed
        let nfd_version = config::HeardVersion {
            heard: "Shivon Kellie".to_string(),
            writes: "Siobha\u{301}n".to_string(), // NFD
        };
        let nfc_version_expected = "Siobhán"; // NFC

        let patch = AppConfigPatch {
            my_words: PatchField::Set(vec![nfd_entry.to_string()]),
            my_words_heard: PatchField::Set(vec![nfd_version.clone()]),
            ..AppConfigPatch::default()
        };

        let result = apply_and_validate_patch(&previous, patch).expect("should validate");
        assert_eq!(result.my_words, vec![nfc_expected]);
        assert_eq!(result.my_words_heard[0].writes, nfc_version_expected);
    }

    #[test]
    fn a_list_written_by_hand_against_the_rules_can_be_shortened() {
        let saving = |words: &[&str], heard: &[(&str, &str)]| AppConfigPatch {
            my_words: PatchField::Set(words.iter().map(|word| word.to_string()).collect()),
            my_words_heard: PatchField::Set(
                heard
                    .iter()
                    .map(|(heard, writes)| config::HeardVersion {
                        heard: heard.to_string(),
                        writes: writes.to_string(),
                    })
                    .collect(),
            ),
            ..AppConfigPatch::default()
        };
        let written = |words: &[&str], heard: &[(&str, &str)]| {
            let mut config = AppConfig::default();
            saving(words, heard).apply_to(&mut config);
            config
        };

        // Five more than the limit.
        let names: Vec<String> = (0..105).map(|number| format!("Filler{number}")).collect();
        let names: Vec<&str> = names.iter().map(String::as_str).collect();
        let long = written(&names, &[]);
        let shorter = apply_and_validate_patch(&long, saving(&names[1..], &[])).unwrap();
        assert_eq!(shorter.my_words, names[1..]);
        let changed = [&names[1..], &["Kubernetes"]].concat();
        for refused in [[&names[..], &["Kubernetes"]].concat(), changed] {
            assert_eq!(
                apply_and_validate_patch(&long, saving(&refused, &[])).unwrap_err(),
                "My words holds at most 100 entries."
            );
        }

        // Two entries and two versions VOCO can't use: each can go while the
        // other is still there.
        let entries = ["C++", "Siobhán", "naïve?"];
        let versions = [
            ("Shivon", "Siobhán"),
            ("C plus.", "Siobhán"),
            ("naive", "Zoë"),
        ];
        let wrong = written(&entries, &versions);
        assert!(apply_and_validate_patch(&wrong, saving(&entries[1..], &versions)).is_ok());
        assert!(apply_and_validate_patch(&wrong, saving(&entries, &versions[..2])).is_ok());
        // VOCO still learns a version for an entry it can use.
        let entries = &entries[..2];
        assert!(
            apply_and_validate_patch(&written(entries, &[]), saving(entries, &versions[..1]))
                .is_ok()
        );

        // An allowed list stays one: an entry never leaves its versions behind.
        let allowed = written(&["Siobhán", "GitHub"], &versions[..1]);
        assert!(apply_and_validate_patch(&allowed, saving(&["Siobhán"], &versions[..1])).is_ok());
        assert_eq!(
            apply_and_validate_patch(&allowed, saving(&["GitHub"], &versions[..1])).unwrap_err(),
            "\u{201c}Siobhán\u{201d} isn't in My words."
        );
    }

    #[test]
    fn my_words_written_by_hand_never_stop_another_setting_from_saving() {
        // An accent typed as its own character, beside an entry VOCO can't use.
        let previous = AppConfig {
            my_words: vec!["Zoe\u{308}".to_string(), "C++".to_string()],
            ..AppConfig::default()
        };
        let patch = AppConfigPatch {
            onboarding_completed: PatchField::Set(true),
            ..AppConfigPatch::default()
        };
        let saved = apply_and_validate_patch(&previous, patch).unwrap();
        assert!(saved.onboarding_completed);
        assert_eq!(saved.my_words, ["Zoë", "C++"]);
    }

    #[test]
    fn session_type_detection_from_environment_variables() {
        use SessionType::*;
        // XDG_SESSION_TYPE=wayland -> Wayland
        assert_eq!(determine_session_type(Some("wayland"), None, None), Wayland);
        assert_eq!(determine_session_type(Some("Wayland"), None, None), Wayland);
        assert_eq!(
            determine_session_type(Some("WAYLAND"), Some("wayland-0"), Some(":0")),
            Wayland
        );

        // XDG_SESSION_TYPE=x11 -> X11 (even if WAYLAND_DISPLAY is set)
        assert_eq!(determine_session_type(Some("x11"), None, None), X11OrOther);
        assert_eq!(determine_session_type(Some("X11"), None, None), X11OrOther);
        assert_eq!(
            determine_session_type(Some("x11"), Some("wayland-0"), Some(":0")),
            X11OrOther
        );

        // XDG_SESSION_TYPE=tty with WAYLAND_DISPLAY -> Wayland
        assert_eq!(
            determine_session_type(Some("tty"), Some("wayland-0"), None),
            Wayland
        );
        assert_eq!(
            determine_session_type(Some("tty"), Some("wayland-0"), Some(":0")),
            Wayland
        );

        // XDG_SESSION_TYPE=tty with only DISPLAY -> X11
        assert_eq!(
            determine_session_type(Some("tty"), None, Some(":0")),
            X11OrOther
        );

        // XDG_SESSION_TYPE=tty with neither -> NoDesktop
        assert_eq!(determine_session_type(Some("tty"), None, None), NoDesktop);

        // XDG_SESSION_TYPE unset with WAYLAND_DISPLAY -> Wayland
        assert_eq!(
            determine_session_type(None, Some("wayland-0"), None),
            Wayland
        );
        assert_eq!(
            determine_session_type(None, Some("wayland-0"), Some(":0")),
            Wayland
        );

        // XDG_SESSION_TYPE unset with only DISPLAY -> X11
        assert_eq!(determine_session_type(None, None, Some(":0")), X11OrOther);

        // XDG_SESSION_TYPE unset with neither -> NoDesktop
        assert_eq!(determine_session_type(None, None, None), NoDesktop);

        // XDG_SESSION_TYPE empty with WAYLAND_DISPLAY -> Wayland
        assert_eq!(
            determine_session_type(Some(""), Some("wayland-0"), None),
            Wayland
        );

        // XDG_SESSION_TYPE empty with only DISPLAY -> X11
        assert_eq!(
            determine_session_type(Some(""), None, Some(":0")),
            X11OrOther
        );

        // XDG_SESSION_TYPE empty with neither -> NoDesktop
        assert_eq!(determine_session_type(Some(""), None, None), NoDesktop);

        // Other XDG_SESSION_TYPE values -> X11 (current behavior)
        assert_eq!(determine_session_type(Some("mir"), None, None), X11OrOther);
        assert_eq!(
            determine_session_type(Some("unknown"), None, None),
            X11OrOther
        );
        assert_eq!(
            determine_session_type(Some("other"), Some("wayland-0"), Some(":0")),
            X11OrOther
        );

        // Empty WAYLAND_DISPLAY/DISPLAY treated as unset
        assert_eq!(
            determine_session_type(Some("tty"), Some(""), None),
            NoDesktop
        );
        assert_eq!(
            determine_session_type(Some("tty"), None, Some("")),
            NoDesktop
        );
        assert_eq!(determine_session_type(None, Some(""), Some("")), NoDesktop);
    }
}
