//! VOCO's own recorder captures wherever it can record from the sound server.
//! A Wayland session has no other recorder. An X11 session asks the sound
//! server once, at startup, whether its sources carry the PipeWire serial
//! native capture records by: PipeWire's PulseAudio service gives every source
//! one, and VOCO then records as on Wayland. PulseAudio itself gives none, so
//! there, and where no server answers in time, the window records, as every
//! X11 session's did before.
use serde::Serialize;
use serde_json::Value;
use std::sync::OnceLock;
use std::time::Duration;
use tauri::{ipc::Response, Manager, WebviewWindow};

static STATE: OnceLock<CaptureState> = OnceLock::new();

pub struct CaptureState {
    enabled: bool,
    #[cfg(all(target_os = "linux", feature = "native-capture"))]
    service: Result<Option<crate::native_capture::NativeCaptureService>, String>,
}

/// How long an X11 start waits for the sound server to list a source, asking
/// again every `PROBE_GAP`: started at a login, VOCO can be there before it.
const PROBE_BUDGET: Duration = Duration::from_secs(3);
const PROBE_GAP: Duration = Duration::from_millis(200);

/// What an X11 session's sound server says of the serials native capture
/// records by.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Serials {
    Given,
    Withheld,
    Unanswered,
}

/// Starts the choice of recorder. An X11 session's waits for the sound server,
/// so it is made off the main thread, and whoever needs it first waits for it
/// (`state`). `confinement::note_startup` has to have run: the snap asks the
/// server nothing before it may record.
pub fn initialize() {
    let chosen = std::thread::Builder::new()
        .name("voco-capture-backend".into())
        .spawn(|| {
            state();
        });
    if chosen.is_err() {
        state();
    }
}

/// `VOCO_DEV_NATIVE_CAPTURE=1` and `VOCO_WINDOW_CAPTURE=1` name an X11
/// session's recorder without asking the sound server.
fn named_recorder() -> Option<bool> {
    let set = |name: &str| std::env::var(name).as_deref() == Ok("1");
    if set("VOCO_DEV_NATIVE_CAPTURE") {
        Some(true)
    } else if set("VOCO_WINDOW_CAPTURE") {
        Some(false)
    } else {
        None
    }
}

/// Whether VOCO's own recorder captures. Wayland has no other; `named` is an
/// X11 session's recorder named in the environment, native when true.
fn enabled_for_session(
    compiled: bool,
    wayland: bool,
    named: Option<bool>,
    serials: impl FnOnce() -> Serials,
) -> bool {
    compiled && (wayland || named.unwrap_or_else(|| serials() == Serials::Given))
}

/// The sound server's answer within `budget`. A server that lists no source
/// yet, or isn't there yet, is asked again after `gap`; `elapsed` is the time
/// since the first question, which one slow answer can use up by itself.
fn serials_within(
    budget: Duration,
    gap: Duration,
    mut ask: impl FnMut() -> Result<Option<bool>, String>,
    elapsed: impl Fn() -> Duration,
    mut wait: impl FnMut(Duration),
) -> Serials {
    loop {
        match ask() {
            Ok(Some(true)) => return Serials::Given,
            Ok(Some(false)) => return Serials::Withheld,
            Ok(None) | Err(_) => {}
        }
        if elapsed() + gap > budget {
            return Serials::Unanswered;
        }
        wait(gap);
    }
}

#[cfg(all(target_os = "linux", feature = "native-capture"))]
fn serials_from_server() -> Serials {
    // A snap that couldn't record when it started gets no answer, and none
    // later: the window records there until VOCO is started again.
    if !crate::confinement::microphone_access_at_start().allowed {
        return Serials::Unanswered;
    }
    let started = std::time::Instant::now();
    serials_within(
        PROBE_BUDGET,
        PROBE_GAP,
        || {
            crate::native_capture::sources_carry_serials(
                crate::confinement::microphone_access_at_start,
            )
        },
        || started.elapsed(),
        std::thread::sleep,
    )
}
#[cfg(not(all(target_os = "linux", feature = "native-capture")))]
fn serials_from_server() -> Serials {
    Serials::Unanswered
}

fn choose() -> CaptureState {
    let wayland = crate::is_wayland_session();
    let enabled = enabled_for_session(
        cfg!(all(target_os = "linux", feature = "native-capture")),
        wayland,
        named_recorder(),
        || {
            let serials = serials_from_server();
            log::info!("An X11 session's sound server: PipeWire serials {serials:?}");
            serials
        },
    );
    log::info!(
        "Recording with {}",
        if enabled {
            "VOCO's own recorder"
        } else {
            "the window"
        }
    );
    CaptureState {
        enabled,
        #[cfg(all(target_os = "linux", feature = "native-capture"))]
        service: if enabled {
            crate::native_capture::NativeCaptureService::new().map(Some)
        } else {
            Ok(None)
        },
    }
}

/// The recorder, waiting for the choice where an X11 session's is still being
/// made. Never from the main thread before the renderer asked, which would
/// hold the window up for as long as the sound server takes.
fn state() -> &'static CaptureState {
    STATE.get_or_init(choose)
}

pub(crate) fn uses_native_backend() -> bool {
    state().enabled
}

/// Whether the window records dictations, or may: true until the recorder is
/// chosen. It waits for no choice, so the main thread can ask.
pub(crate) fn window_may_record() -> bool {
    !STATE.get().is_some_and(|state| state.enabled)
}

/// The service once the recorder is chosen. It waits for no choice: a page
/// load and a quit ask on the main thread, and have nothing to reset or shut
/// down before there is one.
#[cfg(all(target_os = "linux", feature = "native-capture"))]
fn service() -> Result<&'static crate::native_capture::NativeCaptureService, String> {
    STATE
        .get()
        .ok_or("Capture backend has not been chosen")?
        .service
        .as_ref()
        .map_err(Clone::clone)?
        .as_ref()
        .ok_or_else(|| "Native capture backend is disabled".into())
}

fn trusted_origin(label: &str, url: &tauri::Url) -> bool {
    if label != "main" || !url.username().is_empty() || url.password().is_some() {
        return false;
    }
    if cfg!(feature = "custom-protocol") {
        url.scheme() == "tauri" && url.host_str() == Some("localhost") && url.port().is_none()
    } else {
        cfg!(debug_assertions)
            && url.scheme() == "http"
            && url.host_str() == Some("localhost")
            && url.port() == Some(5173)
    }
}

fn require_main(window: &WebviewWindow) -> Result<(), String> {
    let url = window.url().map_err(|e| e.to_string())?;
    if trusted_origin(window.label(), &url) {
        Ok(())
    } else {
        Err("Native capture is restricted to VOCO's main application page".into())
    }
}

#[derive(Serialize)]
pub struct Capabilities {
    enabled: bool,
}

/// Off the main thread, like the next: both wait for an X11 session's choice.
#[tauri::command(async)]
pub fn native_capture_capabilities(window: WebviewWindow) -> Result<Capabilities, String> {
    require_main(&window)?;
    Ok(Capabilities {
        enabled: state().enabled,
    })
}

#[tauri::command(async)]
pub fn debug_native_capture_enabled(window: WebviewWindow) -> Result<bool, String> {
    require_main(&window)?;
    #[cfg(all(target_os = "linux", feature = "native-capture"))]
    return Ok(state().enabled && crate::native_capture::retained::enabled());
    #[cfg(not(all(target_os = "linux", feature = "native-capture")))]
    Ok(false)
}

#[tauri::command(async)]
pub fn save_debug_native_retained_source(
    window: WebviewWindow,
    request: tauri::ipc::Request<'_>,
) -> Result<Option<String>, String> {
    require_main(&window)?;
    if !state().enabled {
        return Ok(None);
    }
    #[cfg(all(target_os = "linux", feature = "native-capture"))]
    {
        let service = service()?;
        crate::native_capture::retained::save(request.body(), |identity| {
            service.verify_stopped(identity)
        })
    }
    #[cfg(not(all(target_os = "linux", feature = "native-capture")))]
    {
        let _ = request;
        Ok(None)
    }
}

#[cfg_attr(
    not(all(target_os = "linux", feature = "native-capture")),
    allow(dead_code)
)]
enum Operation {
    List,
    Select(String, bool, bool),
    Begin(Value),
    /// The level that the last batch moved the meter to comes with the read
    /// after it, and so costs no round trip of its own.
    Drain(Value, Option<f64>),
    Stop(Value),
    Cancel(Value),
}

#[cfg(all(target_os = "linux", feature = "native-capture"))]
fn json(value: impl Serialize) -> Result<Response, String> {
    serde_json::to_string(&value)
        .map(Response::new)
        .map_err(|e| e.to_string())
}

/// The person reads a sentence (plainFailure.ts), so the recorder's own name
/// for a failure is kept here. It names no audio, text or device.
#[cfg(all(target_os = "linux", feature = "native-capture"))]
fn logged<T>(what: &str, result: Result<T, String>) -> Result<T, String> {
    result.inspect_err(|reason| log::warn!("Native capture couldn't {what}: {reason}"))
}

async fn perform(window: WebviewWindow, operation: Operation) -> Result<Response, String> {
    require_main(&window)?;
    if !state().enabled {
        return Err("Native capture backend is disabled".into());
    }
    #[cfg(all(target_os = "linux", feature = "native-capture"))]
    {
        let service = logged("run", service())?;
        tauri::async_runtime::spawn_blocking(move || {
            let decode_error =
                |e: serde_json::Error| format!("Invalid native capture request: {e}");
            match operation {
                Operation::List => json(logged("list the microphones", service.list_sources())?),
                Operation::Select(token, acknowledged, chosen) => json(logged(
                    "select a microphone",
                    service.select_source(token, acknowledged, chosen),
                )?),
                Operation::Begin(request) => {
                    let request = serde_json::from_value(request).map_err(decode_error)?;
                    json(logged("start", service.begin(request))?)
                }
                Operation::Drain(request, level) => {
                    let request = serde_json::from_value(request).map_err(decode_error)?;
                    if let Some(level) = level {
                        crate::panel::update_level(window.app_handle(), None, level);
                    }
                    service.drain(request).map(Response::new)
                }
                Operation::Stop(request) => {
                    json(service.stop(serde_json::from_value(request).map_err(decode_error)?)?)
                }
                Operation::Cancel(request) => {
                    json(service.cancel(serde_json::from_value(request).map_err(decode_error)?)?)
                }
            }
        })
        .await
        .map_err(|e| e.to_string())?
    }
    #[cfg(not(all(target_os = "linux", feature = "native-capture")))]
    {
        let _ = operation;
        Err("Native capture backend is not compiled in".into())
    }
}

/// The label of the system's default microphone, for the window's own capture:
/// with no microphone chosen it opens the device with this label. None where
/// the sound server names no default, or it can't be asked.
#[tauri::command]
pub async fn default_microphone_label(window: WebviewWindow) -> Result<Option<String>, String> {
    require_main(&window)?;
    #[cfg(all(target_os = "linux", feature = "native-capture"))]
    {
        tauri::async_runtime::spawn_blocking(crate::native_capture::default_source_label)
            .await
            .map_err(|error| error.to_string())?
    }
    #[cfg(not(all(target_os = "linux", feature = "native-capture")))]
    {
        Ok(None)
    }
}

#[tauri::command]
pub async fn native_capture_list_sources(window: WebviewWindow) -> Result<Response, String> {
    perform(window, Operation::List).await
}
#[tauri::command]
pub async fn native_capture_select_source(
    window: WebviewWindow,
    selection_token: String,
    acknowledged: bool,
    chosen: bool,
) -> Result<Response, String> {
    perform(
        window,
        Operation::Select(selection_token, acknowledged, chosen),
    )
    .await
}
#[tauri::command]
pub async fn native_capture_begin(
    window: WebviewWindow,
    request: Value,
) -> Result<Response, String> {
    perform(window, Operation::Begin(request)).await
}
#[tauri::command]
pub async fn native_capture_drain(
    window: WebviewWindow,
    request: Value,
    level: Option<f64>,
) -> Result<Response, String> {
    perform(window, Operation::Drain(request, level)).await
}
#[tauri::command]
pub async fn native_capture_stop(
    window: WebviewWindow,
    request: Value,
) -> Result<Response, String> {
    perform(window, Operation::Stop(request)).await
}
#[tauri::command]
pub async fn native_capture_cancel(
    window: WebviewWindow,
    request: Value,
) -> Result<Response, String> {
    perform(window, Operation::Cancel(request)).await
}

pub fn reset_renderer() {
    #[cfg(all(target_os = "linux", feature = "native-capture"))]
    if let Ok(service) = service() {
        if let Err(error) = service.reset_renderer() {
            log::warn!("Native capture renderer reset failed: {error}");
        }
    }
}

pub fn shutdown() {
    #[cfg(all(target_os = "linux", feature = "native-capture"))]
    if let Ok(service) = service() {
        if let Err(error) = service.shutdown() {
            log::warn!("Native capture shutdown failed: {error}");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    fn unasked() -> Serials {
        panic!("the sound server was asked")
    }

    #[test]
    fn an_x11_session_records_natively_only_where_the_server_gives_serials() {
        assert!(enabled_for_session(true, false, None, || Serials::Given));
        assert!(!enabled_for_session(true, false, None, || {
            Serials::Withheld
        }));
        assert!(!enabled_for_session(true, false, None, || {
            Serials::Unanswered
        }));
    }

    #[test]
    fn wayland_and_a_named_recorder_ask_the_server_nothing() {
        assert!(enabled_for_session(true, true, None, unasked));
        // Wayland has no window capture to name.
        assert!(enabled_for_session(true, true, Some(false), unasked));
        assert!(enabled_for_session(true, false, Some(true), unasked));
        assert!(!enabled_for_session(true, false, Some(false), unasked));
        assert!(!enabled_for_session(false, true, Some(true), unasked));
        assert!(!enabled_for_session(false, false, None, unasked));
    }

    /// The answers a server gives in turn, 10 ms each, on a clock that only
    /// the answers and the waits move.
    fn asked(
        answers: &[Result<Option<bool>, String>],
        answer_takes: Duration,
    ) -> (Serials, usize, Duration) {
        let clock = Cell::new(Duration::ZERO);
        let questions = Cell::new(0);
        let serials = serials_within(
            PROBE_BUDGET,
            PROBE_GAP,
            || {
                clock.set(clock.get() + answer_takes);
                let answer = answers[questions.get().min(answers.len() - 1)].clone();
                questions.set(questions.get() + 1);
                answer
            },
            || clock.get(),
            |gap| clock.set(clock.get() + gap),
        );
        (serials, questions.get(), clock.get())
    }

    #[test]
    fn the_first_answer_about_a_listed_source_decides() {
        let fast = Duration::from_millis(10);
        assert_eq!(asked(&[Ok(Some(true))], fast), (Serials::Given, 1, fast));
        assert_eq!(
            asked(&[Ok(Some(false))], fast),
            (Serials::Withheld, 1, fast)
        );
    }

    #[test]
    fn a_server_that_is_not_there_yet_is_asked_again() {
        let fast = Duration::from_millis(10);
        let late = [Err("no socket".to_string()), Ok(None), Ok(Some(true))];
        assert_eq!(
            asked(&late, fast),
            (Serials::Given, 3, 3 * fast + 2 * PROBE_GAP)
        );
    }

    #[test]
    fn no_answer_within_the_budget_is_no_answer_and_no_wait_runs_past_it() {
        let (serials, questions, took) = asked(&[Ok(None)], Duration::from_millis(10));
        assert_eq!(serials, Serials::Unanswered);
        assert!(questions > 10, "{questions}");
        assert!(took <= PROBE_BUDGET, "{took:?}");
        // One answer slower than the budget is the only question.
        let (serials, questions, _) = asked(&[Err("silent".into())], Duration::from_secs(5));
        assert_eq!((serials, questions), (Serials::Unanswered, 1));
    }
    #[test]
    fn capture_rejects_other_windows_and_untrusted_origins() {
        for url in [
            "https://example.com",
            "http://localhost:5174",
            "http://127.0.0.1:5173",
            "tauri://evil",
            "tauri://user@localhost",
        ] {
            assert!(!trusted_origin("main", &url.parse().unwrap()), "{url}");
        }
        let url = if cfg!(feature = "custom-protocol") {
            "tauri://localhost"
        } else {
            "http://localhost:5173"
        };
        assert!(trusted_origin("main", &url.parse().unwrap()));
        assert!(!trusted_origin("overlay", &url.parse().unwrap()));
    }
}
