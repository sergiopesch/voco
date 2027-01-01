//! Speech worker bridge: an explicit local executable, bounded IPC and reaping.
use crate::tray::{update_model_download_status, ModelDownloadStatus};
use crate::worker_threads::{self, Threads};
use serde_json::Value;
use std::time::Instant;
use std::{
    io::{BufRead, BufReader, Read, Write},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{mpsc, LazyLock, Mutex},
    thread::{self, JoinHandle},
    time::Duration,
};
/// How long a worker may take to load the speech model. It reads 700 MB, twice
/// where memory is short, and at login a slow disk serves every program the
/// desktop starts: killed too early, it would only have to read it all again. A
/// worker that can't start doesn't wait for this: it exits, and its pipe says so.
const LOAD_DEADLINE: Duration = Duration::from_secs(300);

struct Worker {
    child: Child,
    threads: Threads,
    /// The session it recognizes, from its start to its finish or cancel.
    session: Option<Value>,
    requests: Option<mpsc::SyncSender<Value>>,
    responses: mpsc::Receiver<Result<Value, String>>,
    io_thread: Option<JoinHandle<()>>,
}
impl Drop for Worker {
    fn drop(&mut self) {
        self.requests.take();
        let _ = self.child.kill();
        let _ = self.child.wait();
        if let Some(thread) = self.io_thread.take() {
            let _ = thread.join();
        }
    }
}
fn read_response(output: &mut impl BufRead) -> Result<Value, String> {
    let mut line = String::new();
    let bytes = output
        .take(1024 * 1024 + 1)
        .read_line(&mut line)
        .map_err(|_| "worker read failed")?;
    if bytes == 0 {
        return Err("worker closed output".into());
    }
    if line.len() > 1024 * 1024 || !line.ends_with('\n') {
        return Err("worker response truncated or too large".into());
    }
    serde_json::from_str(&line).map_err(|_| "invalid worker response".into())
}
// ChildStdin is unbuffered, and serializing into it costs one write(2) per JSON
// token, about two per audio sample. Build the line, then send it in one write.
fn write_request(input: &mut impl Write, request: &Value) -> Result<(), String> {
    let mut line = serde_json::to_vec(request).map_err(|_| "worker write failed")?;
    line.push(b'\n');
    input
        .write_all(&line)
        .and_then(|()| input.flush())
        .map_err(|_| "worker write failed".into())
}
fn configured_path(name: &str) -> Result<PathBuf, String> {
    let default = match name {
        "VOCO_STREAM_PYTHON" => "/usr/bin/python3",
        "VOCO_STREAM_WORKER" => "/usr/lib/voco/speech/stream_worker.py",
        _ => return Err("Unknown runtime path".into()),
    };
    let path = PathBuf::from(std::env::var_os(name).unwrap_or_else(|| default.into()));
    if !path.is_absolute() || !path.is_file() {
        return Err(format!("{name} must name an absolute local file"));
    }
    Ok(path)
}
fn receive_response(
    responses: &mpsc::Receiver<Result<Value, String>>,
    timeout: Duration,
    startup: bool,
) -> Result<Value, String> {
    responses
        .recv_timeout(timeout)
        .map_err(|error| match error {
            mpsc::RecvTimeoutError::Timeout if startup => "worker warm-up timed out",
            mpsc::RecvTimeoutError::Timeout => "worker response timed out",
            mpsc::RecvTimeoutError::Disconnected => "worker disconnected",
        })?
}
impl Worker {
    fn record_failure(&mut self, stage: &str, error: &str) {
        // Observe natural exit before Drop terminates a stuck worker. Missing
        // status means the process has not exited yet, never a successful exit.
        let status = self.child.try_wait().ok().flatten();
        crate::performance::speech_worker_failure(stage, error, status);
    }

    fn start(threads: Threads) -> Result<Self, String> {
        let mut command = Command::new(configured_path("VOCO_STREAM_PYTHON")?);
        // Ignore PYTHON* variables and the user's site-packages, and write no
        // bytecode. -I would also drop the script's directory, which holds
        // the worker's own modules.
        command
            .args(["-E", "-s", "-B"])
            .arg(configured_path("VOCO_STREAM_WORKER")?)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());
        #[cfg(target_os = "linux")]
        {
            crate::worker_sandbox::keep_worker_environment(&mut command, std::env::vars_os());
            if threads == Threads::One {
                command.env(worker_threads::VARIABLE, "1");
            }
            crate::worker_sandbox::deny_network(&mut command);
        }
        let mut child = command.spawn().map_err(|error| {
            // A sandbox step that fails, fails the spawn: keep the system's reason.
            log::warn!("Speech worker spawn failed: {error}");
            "worker spawn failed"
        })?;
        let mut input = child.stdin.take().ok_or("worker stdin missing")?;
        let mut output = BufReader::new(child.stdout.take().ok_or("worker stdout missing")?);
        let (request_tx, request_rx) = mpsc::sync_channel::<Value>(1);
        let (response_tx, response_rx) = mpsc::channel();
        let io_thread = thread::spawn(move || {
            let ready = read_response(&mut output);
            let valid = ready.as_ref().is_ok_and(|value| value["ready"] == true);
            if response_tx.send(ready).is_err() || !valid {
                return;
            }
            for request in request_rx {
                let result =
                    write_request(&mut input, &request).and_then(|()| read_response(&mut output));
                let failed = result.is_err();
                if response_tx.send(result).is_err() || failed {
                    return;
                }
            }
        });
        let mut worker = Self {
            child,
            threads,
            session: None,
            requests: Some(request_tx),
            responses: response_rx,
            io_thread: Some(io_thread),
        };
        let ready = receive_response(&worker.responses, LOAD_DEADLINE, true).and_then(|ready| {
            if ready["ready"] == true {
                Ok(ready)
            } else {
                Err("worker did not become ready".into())
            }
        });
        if let Err(error) = ready {
            worker.record_failure("startup", &error);
            return Err(error);
        }
        // Its threads for recognition exist from the warm-up on, to its end.
        #[cfg(target_os = "linux")]
        crate::worker_priority::raise(worker.child.id());
        if threads == Threads::One {
            log::info!("Other programs hold the processors: recognizing with one thread");
            let id = worker.child.id();
            thread::spawn(move || return_to_usual_threads(id));
        }
        Ok(worker)
    }
}
static WORKER: LazyLock<Mutex<Option<Worker>>> = LazyLock::new(|| Mutex::new(None));

/// Once the processors stay free, gives the usual threads back to a worker that
/// started with one, so the wait for the new one falls between dictations.
fn return_to_usual_threads(id: u32) {
    let mut lull = worker_threads::Lull::default();
    loop {
        thread::sleep(Duration::from_secs(10));
        let choice = lull.lasts(worker_threads::choose());
        let Ok(mut slot) = WORKER.lock() else { return };
        match replace_one_thread(&mut slot, id, choice, Worker::start) {
            None => {}
            Some(Ok(())) => return,
            Some(Err(error)) => {
                log::warn!("Speech worker did not restart with its usual threads: {error}");
                return;
            }
        }
    }
}

/// None while worker `id` has to stay: it recognizes a dictation, or the
/// processors are still taken. Otherwise the outcome, which is also Ok when
/// another worker took its place.
fn replace_one_thread(
    slot: &mut Option<Worker>,
    id: u32,
    choice: Threads,
    create_worker: impl FnOnce(Threads) -> Result<Worker, String>,
) -> Option<Result<(), String>> {
    let Some(worker) = slot.as_ref().filter(|worker| worker.child.id() == id) else {
        return Some(Ok(()));
    };
    if choice == Threads::One || worker.session.is_some() {
        return None;
    }
    // The old model leaves memory before the new one loads.
    slot.take();
    Some(create_worker(choice).map(|worker| *slot = Some(worker)))
}

fn request_metadata(request: &Value) -> Value {
    // Logging needs four bounded identifiers, never a second copy of each audio
    // packet. Keep this projection finite even for an invalid IPC request.
    serde_json::json!({
        "op": request["op"].as_str().filter(|op|
            matches!(*op, "warmup" | "start" | "push" | "finish" | "cancel")
        ).unwrap_or("invalid"),
        "session": request["session"].as_str().filter(|session| session.len() <= 80),
        "seq": request["seq"].as_u64(),
        "dictation_session_id": request["dictation_session_id"].as_u64(),
    })
}

/// Settings own the spelling and My words: every session start carries the
/// saved choices, so desktop and Chromium exact-field dictation write alike, and
/// a start from the webview can't name others. A Say it check asks only for
/// the words as recognized, so it shows what the recognizer heard.
fn with_configured_settings(
    mut request: Value,
    spelling: impl FnOnce() -> crate::config::EnglishSpelling,
    words: impl FnOnce() -> (Vec<String>, Vec<crate::config::HeardVersion>),
) -> Value {
    if request["op"] == "start" {
        if let Some(fields) = request.as_object_mut() {
            let check = fields.remove("words_check") == Some(Value::Bool(true));
            let spelling = if check {
                crate::config::EnglishSpelling::AsRecognised
            } else {
                spelling()
            };
            let (words, heard) = words();
            fields.insert("spelling".into(), spelling.protocol_name().into());
            fields.insert("words".into(), words.into());
            fields.insert(
                "heard".into(),
                serde_json::to_value(heard).unwrap_or_else(|_| Value::Array(Vec::new())),
            );
        }
    }
    request
}

fn exchange(request: Value, report: impl FnOnce(ModelDownloadStatus)) -> Result<Value, String> {
    // Never start a worker the processor can't run.
    if let Some(problem) = crate::processor::speech_problem() {
        return Err(problem.into());
    }
    exchange_in_slot(
        request,
        &WORKER,
        worker_threads::choose,
        Worker::start,
        report,
    )
}

fn exchange_in_slot(
    request: Value,
    slot: &Mutex<Option<Worker>>,
    choose_threads: impl FnOnce() -> Threads,
    create_worker: impl FnOnce(Threads) -> Result<Worker, String>,
    report: impl FnOnce(ModelDownloadStatus),
) -> Result<Value, String> {
    let warmup = request["op"] == "warmup";
    let start = request["op"] == "start";
    let mut guard = slot.lock().map_err(|_| "worker lock failed")?;
    let result = exchange_with_worker(request, &mut guard, choose_threads, create_worker);
    // A start loads the model when no worker has it, so its outcome replaces
    // what the load before it left in the tray and the panel. Still holding the
    // slot: a start waiting behind a failed load creates the next worker, and
    // its Ready must come after this Failed.
    if warmup || start {
        report(match result {
            Ok(_) => ModelDownloadStatus::Ready,
            Err(_) => ModelDownloadStatus::Failed,
        });
    }
    result
}

fn exchange_with_worker(
    request: Value,
    guard: &mut Option<Worker>,
    choose_threads: impl FnOnce() -> Threads,
    create_worker: impl FnOnce(Threads) -> Result<Worker, String>,
) -> Result<Value, String> {
    // An idle worker can exit without an exchange observing its closed pipes.
    // Only these pre-session boundaries may replace a known-dead child, and
    // only a start one with too many threads for the processors that are free:
    // its request goes to the new worker alone. An uncertain liveness result
    // must never cause request replay.
    if request["op"] == "warmup" || request["op"] == "start" {
        if let Some(worker) = guard.as_mut() {
            if worker
                .child
                .try_wait()
                .map_err(|_| "worker liveness check failed")?
                .is_some()
            {
                worker.record_failure("liveness", "worker exited while idle");
                guard.take();
            }
        }
    }
    if guard.is_none() {
        if request["op"] != "warmup" && request["op"] != "start" {
            return Err("worker lost".into());
        }
        *guard = Some(create_worker(choose_threads())?);
    } else if request["op"] == "start"
        && guard
            .as_ref()
            .is_some_and(|worker| worker.threads == Threads::Usual)
        && choose_threads() == Threads::One
    {
        // The old model leaves memory before the new one loads.
        guard.take();
        *guard = Some(create_worker(Threads::One)?);
    }
    if request["op"] == "warmup" {
        return Ok(serde_json::json!({"ready": true}));
    }
    let worker = guard.as_mut().ok_or("worker missing")?;
    // Retain only the response identity; transfer ownership of the audio array
    // through the channel instead of cloning its JSON number values again.
    let session = request["session"].clone();
    let seq = request["seq"].clone();
    let opens = request["op"] == "start";
    let closes = request["op"] == "finish" || request["op"] == "cancel";
    let result: Result<Value, String> = (|| {
        worker
            .requests
            .as_ref()
            .ok_or("worker closed")?
            .try_send(request)
            .map_err(|error| match error {
                mpsc::TrySendError::Full(_) => "worker request channel full",
                mpsc::TrySendError::Disconnected(_) => "worker disconnected",
            })?;
        let response = receive_response(&worker.responses, Duration::from_secs(10), false)?;
        if response["session"] != session || response["seq"] != seq {
            return Err("worker response identity mismatch".into());
        }
        if response.get("error").is_some() {
            return Err("worker rejected request".into());
        }
        Ok(response)
    })();
    if opens {
        worker.session = Some(session);
    } else if closes && worker.session.as_ref() == Some(&session) {
        worker.session = None;
    }
    if let Err(error) = &result {
        worker.record_failure("exchange", error);
        guard.take();
    }
    result
}
// Backend startup owns eager warmup. Session starts use the same serialized
// worker slot, so an early recording cannot create a second model process.
pub(crate) fn warmup(app: &tauri::AppHandle) -> Result<(), String> {
    let request = serde_json::json!({"op": "warmup"});
    let metadata = request_metadata(&request);
    let started = Instant::now();
    let result = exchange(request, |status| update_model_download_status(app, status));
    crate::performance::speech_exchange(&metadata, &result, started.elapsed());
    result.map(|_| ())
}

/// What a failed request says to the person, whose notification shows it. The
/// reason itself names VOCO's parts and stays in the logs. The processor's
/// message is already written for them.
fn told(op: &str, error: String) -> String {
    if crate::performance::worker_error_code(&error) == "processor_unsupported" {
        return error;
    }
    log::warn!("Speech recognition failed at {op}: {error}");
    if op == "start" {
        "Speech recognition couldn't start. Close programs you don't need, then try again. If that doesn't help, install VOCO again."
    } else {
        "Speech recognition stopped unexpectedly. Start again."
    }
    .into()
}

#[tauri::command]
pub async fn speech_stream(app: tauri::AppHandle, request: Value) -> Result<Value, String> {
    if request["op"] == "quality" {
        crate::performance::speech_quality(&request)?;
        return Ok(serde_json::json!({"logged":true}));
    }
    if request["op"] == "diagnostic" {
        crate::performance::speech_queue_failure(&request)?;
        return Ok(serde_json::json!({"logged":true}));
    }
    // Install update refuses to install while a session runs, and no session
    // starts while it installs.
    let session = request["session"].as_str().unwrap_or_default().to_string();
    let op = request["op"].as_str().unwrap_or_default().to_string();
    if op == "start" {
        crate::update_install::session_starting(&session)?;
    }
    let result = tauri::async_runtime::spawn_blocking(move || {
        let request = with_configured_settings(
            request,
            crate::config::AppConfig::english_spelling_for_dictation,
            crate::config::AppConfig::my_words_for_dictation,
        );
        let metadata = request_metadata(&request);
        let started = Instant::now();
        let result = exchange(request, |status| update_model_download_status(&app, status));
        crate::performance::speech_exchange(&metadata, &result, started.elapsed());
        result
    })
    .await
    .map_err(|_| "worker task failed".to_string())
    .and_then(|result| result);
    if (op == "start" && result.is_err()) || op == "finish" || op == "cancel" {
        crate::update_install::session_ended(&session);
    }
    result.map_err(|error| told(&op, error))
}
#[cfg(test)]
mod tests {
    use super::*;
    fn free() -> Threads {
        Threads::Usual
    }

    fn exited_worker() -> Worker {
        let mut child = Command::new("/bin/true").spawn().unwrap();
        child.wait().unwrap();
        let (requests, receiver) = mpsc::sync_channel(1);
        drop(receiver);
        let (sender, responses) = mpsc::channel();
        drop(sender);
        Worker {
            child,
            threads: Threads::Usual,
            session: None,
            requests: Some(requests),
            responses,
            io_thread: None,
        }
    }

    fn live_worker(requests_seen: std::sync::Arc<Mutex<Vec<Value>>>, fail_request: bool) -> Worker {
        let child = Command::new("/bin/sleep").arg("30").spawn().unwrap();
        let (requests, receiver) = mpsc::sync_channel::<Value>(1);
        let (sender, responses) = mpsc::channel();
        let io_thread = thread::spawn(move || {
            for request in receiver {
                let response = if fail_request {
                    Err("worker response timed out".into())
                } else {
                    Ok(
                        serde_json::json!({"session":request["session"], "seq":request["seq"],
                        "text":null, "mode":"append-only"}),
                    )
                };
                requests_seen.lock().unwrap().push(request);
                if sender.send(response).is_err() {
                    break;
                }
            }
        });
        Worker {
            child,
            threads: Threads::Usual,
            session: None,
            requests: Some(requests),
            responses,
            io_thread: Some(io_thread),
        }
    }

    fn one_thread_worker(requests_seen: std::sync::Arc<Mutex<Vec<Value>>>) -> Worker {
        let mut worker = live_worker(requests_seen, false);
        worker.threads = Threads::One;
        worker
    }

    #[test]
    fn audio_array_is_moved_to_worker_without_a_second_allocation() {
        let seen = std::sync::Arc::new(Mutex::new(Vec::new()));
        let mut slot = Some(live_worker(seen.clone(), false));
        let request = serde_json::json!({
            "op":"push", "session":"fixture", "seq":1,
            "audio":vec![0.25_f32; 960], "rate":48000,
        });
        let allocation = request["audio"].as_array().unwrap().as_ptr() as usize;
        exchange_with_worker(request, &mut slot, free, |_| {
            panic!("worker unexpectedly replaced")
        })
        .unwrap();
        let received = seen.lock().unwrap();
        assert_eq!(
            received[0]["audio"].as_array().unwrap().as_ptr() as usize,
            allocation
        );
        assert_eq!(received[0]["audio"].as_array().unwrap().len(), 960);
        assert_eq!(received[0]["audio"][959], 0.25);
    }

    #[test]
    fn only_a_session_start_carries_the_configured_settings() {
        use crate::config::{EnglishSpelling, HeardVersion};
        let saved = || {
            (
                vec!["GitHub".into(), "New Zealand".into()],
                vec![HeardVersion {
                    heard: "get hub".into(),
                    writes: "GitHub".into(),
                }],
            )
        };
        let start = with_configured_settings(
            serde_json::json!({"op":"start", "session":"fixture", "seq":0, "spelling":"klingon",
                "words":["Injected"], "heard":[{"heard":"x", "writes":"Injected"}]}),
            || EnglishSpelling::American,
            saved,
        );
        assert_eq!(start["spelling"], "american");
        assert_eq!(start["words"], serde_json::json!(["GitHub", "New Zealand"]));
        assert_eq!(
            start["heard"],
            serde_json::json!([{"heard": "get hub", "writes": "GitHub"}])
        );
        assert_eq!(start["session"], "fixture");
        let start = with_configured_settings(
            serde_json::json!({"op":"start", "session":"fixture", "seq":0}),
            EnglishSpelling::default,
            Default::default,
        );
        assert_eq!(start["spelling"], "british");
        assert_eq!(start["words"], serde_json::json!([]));
        assert_eq!(start["heard"], serde_json::json!([]));
        // A Say it check keeps the list but not the spelling.
        let check = with_configured_settings(
            serde_json::json!({"op":"start", "session":"fixture", "seq":0, "words_check": true}),
            || panic!("a check must not read the spelling"),
            saved,
        );
        assert_eq!(check["spelling"], "as-recognised");
        assert_eq!(check["words"], serde_json::json!(["GitHub", "New Zealand"]));
        assert!(check.get("words_check").is_none());
        let not_a_check = with_configured_settings(
            serde_json::json!({"op":"start", "session":"fixture", "seq":0, "words_check": "yes"}),
            || EnglishSpelling::American,
            saved,
        );
        assert_eq!(not_a_check["spelling"], "american");
        for op in ["push", "finish", "cancel", "warmup"] {
            let request = with_configured_settings(
                serde_json::json!({"op":op, "session":"fixture", "seq":1}),
                || panic!("{op} must not read settings"),
                || panic!("{op} must not read settings"),
            );
            assert!(
                request.get("spelling").is_none()
                    && request.get("words").is_none()
                    && request.get("heard").is_none()
            );
        }
        let invalid = with_configured_settings(
            serde_json::json!("start"),
            || panic!("a non-object request must not read settings"),
            || panic!("a non-object request must not read settings"),
        );
        assert_eq!(invalid, serde_json::json!("start"));
    }

    #[test]
    fn telemetry_projection_preserves_only_bounded_identifiers() {
        let metadata = request_metadata(&serde_json::json!({
            "op":"push", "session":"fixture", "seq":3, "dictation_session_id":4,
            "audio":[0.25], "text":"private fixture", "rate":48000,
        }));
        assert_eq!(
            metadata,
            serde_json::json!({
                "op":"push", "session":"fixture", "seq":3, "dictation_session_id":4,
            })
        );
        let invalid = request_metadata(&serde_json::json!({
            "op":"private fixture", "session":"x".repeat(81),
            "seq":["private fixture"], "dictation_session_id":-1,
        }));
        assert_eq!(
            invalid,
            serde_json::json!({
                "op":"invalid", "session":null, "seq":null, "dictation_session_id":null,
            })
        );
    }

    #[test]
    fn moved_request_still_rejects_mismatched_response_identity() {
        for response in [
            serde_json::json!({"session":"wrong", "seq":1}),
            serde_json::json!({"session":"fixture", "seq":2}),
        ] {
            let mut slot = Some(live_worker(Default::default(), false));
            let (sender, responses) = mpsc::channel();
            sender.send(Ok(response)).unwrap();
            slot.as_mut().unwrap().responses = responses;
            let result = exchange_with_worker(
                serde_json::json!({"op":"push", "session":"fixture", "seq":1, "audio":[0.25]}),
                &mut slot,
                free,
                |_| panic!("request must never replay"),
            );
            assert_eq!(result.unwrap_err(), "worker response identity mismatch");
            assert!(slot.is_none());
        }
    }

    #[test]
    fn known_dead_worker_is_replaced_only_before_start_or_warmup() {
        for op in ["start", "warmup"] {
            let seen = std::sync::Arc::new(Mutex::new(Vec::new()));
            let creates = std::cell::Cell::new(0);
            let mut slot = Some(exited_worker());
            let request = serde_json::json!({"op":op, "session":"fixture", "seq":0});
            let result = exchange_with_worker(request.clone(), &mut slot, free, |_| {
                creates.set(creates.get() + 1);
                Ok(live_worker(seen.clone(), false))
            });
            assert!(result.is_ok());
            assert_eq!(creates.get(), 1);
            assert!(slot.as_mut().unwrap().child.try_wait().unwrap().is_none());
            assert_eq!(
                seen.lock().unwrap().as_slice(),
                if op == "start" {
                    std::slice::from_ref(&request)
                } else {
                    &[]
                }
            );
        }
    }

    #[test]
    fn a_start_that_works_after_a_failed_warmup_reports_the_model_ready() {
        let slot = Mutex::new(None);
        let statuses = std::cell::RefCell::new(Vec::new());
        let report = |status| statuses.borrow_mut().push(status);
        let timed_out = |_| Err("worker warm-up timed out".into());
        let start = serde_json::json!({"op":"start", "session":"fixture", "seq":0});

        let warmup = serde_json::json!({"op":"warmup"});
        assert!(exchange_in_slot(warmup, &slot, free, timed_out, report).is_err());
        assert!(exchange_in_slot(start.clone(), &slot, free, timed_out, report).is_err());
        assert_eq!(*statuses.borrow(), [ModelDownloadStatus::Failed; 2]);

        let create = |_| Ok(live_worker(Default::default(), false));
        exchange_in_slot(start.clone(), &slot, free, create, report).unwrap();
        assert_eq!(statuses.borrow()[2..], [ModelDownloadStatus::Ready]);

        // No worker can be started later either: the model needs attention again.
        slot.lock().unwrap().take();
        assert!(exchange_in_slot(start, &slot, free, timed_out, report).is_err());
        assert_eq!(statuses.borrow()[3..], [ModelDownloadStatus::Failed]);
    }

    #[test]
    fn a_warmup_that_works_reports_the_model_ready_and_audio_reports_nothing() {
        let slot = Mutex::new(None);
        let statuses = std::cell::RefCell::new(Vec::new());
        let report = |status| statuses.borrow_mut().push(status);
        let create = |_| Ok(live_worker(Default::default(), false));

        exchange_in_slot(
            serde_json::json!({"op":"warmup"}),
            &slot,
            free,
            create,
            report,
        )
        .unwrap();
        assert_eq!(*statuses.borrow(), [ModelDownloadStatus::Ready]);

        for op in ["push", "finish", "cancel"] {
            let request = serde_json::json!({"op":op, "session":"fixture", "seq":1});
            exchange_in_slot(request, &slot, free, create, report).unwrap();
        }
        // Nor does a worker that dies in a session: the next start replaces it.
        for op in ["push", "finish", "cancel"] {
            *slot.lock().unwrap() = Some(live_worker(Default::default(), true));
            let request = serde_json::json!({"op":op, "session":"fixture", "seq":1});
            assert!(exchange_in_slot(request, &slot, free, create, report).is_err());
        }
        assert_eq!(statuses.borrow().len(), 1);
    }

    #[test]
    fn a_failed_warmup_is_reported_before_a_waiting_start_gets_the_worker_slot() {
        let slot = Mutex::new(None);
        let mut slot_was_held = false;
        let result = exchange_in_slot(
            serde_json::json!({"op":"warmup"}),
            &slot,
            free,
            |_| Err("worker warm-up timed out".into()),
            |status| {
                assert_eq!(status, ModelDownloadStatus::Failed);
                slot_was_held = slot.try_lock().is_err();
            },
        );
        assert!(result.is_err());
        assert!(slot_was_held, "a start could report Ready before Failed");
    }

    #[test]
    fn live_worker_is_reused_at_start_boundary() {
        let seen = std::sync::Arc::new(Mutex::new(Vec::new()));
        let mut slot = Some(live_worker(seen.clone(), false));
        let pid = slot.as_ref().unwrap().child.id();
        let request = serde_json::json!({"op":"start", "session":"fixture", "seq":0});
        exchange_with_worker(request.clone(), &mut slot, free, |_| {
            panic!("live worker replaced")
        })
        .unwrap();
        assert_eq!(slot.as_ref().unwrap().child.id(), pid);
        assert_eq!(seen.lock().unwrap().as_slice(), &[request]);
    }

    #[test]
    fn only_a_start_gives_up_a_worker_with_too_many_threads() {
        let seen = std::sync::Arc::new(Mutex::new(Vec::new()));
        let mut slot = Some(live_worker(Default::default(), false));
        let pid = slot.as_ref().unwrap().child.id();
        for op in ["warmup", "push", "finish", "cancel"] {
            let request = serde_json::json!({"op":op, "session":"earlier", "seq":1});
            let looked = || panic!("looked at the processors for {op}");
            exchange_with_worker(request, &mut slot, looked, |_| panic!("replaced for {op}"))
                .unwrap();
            assert_eq!(slot.as_ref().unwrap().child.id(), pid);
        }

        let start = serde_json::json!({"op":"start", "session":"fixture", "seq":0});
        let taken = || Threads::One;
        exchange_with_worker(start.clone(), &mut slot, taken, |threads| {
            assert_eq!(threads, Threads::One);
            Ok(one_thread_worker(seen.clone()))
        })
        .unwrap();
        // The new worker alone got the request, once.
        assert_eq!(
            seen.lock().unwrap().as_slice(),
            std::slice::from_ref(&start)
        );

        // A worker with one thread keeps up either way, so the next start reuses it.
        let looked = || panic!("looked at the processors again");
        exchange_with_worker(start, &mut slot, looked, |_| panic!("replaced again")).unwrap();
        assert_eq!(seen.lock().unwrap().len(), 2);
    }

    #[test]
    fn a_missing_worker_starts_with_the_threads_the_processors_allow() {
        for op in ["warmup", "start"] {
            for threads in [Threads::Usual, Threads::One] {
                let mut slot = None;
                let request = serde_json::json!({"op":op, "session":"fixture", "seq":0});
                exchange_with_worker(
                    request,
                    &mut slot,
                    || threads,
                    |chosen| {
                        assert_eq!(chosen, threads);
                        Ok(live_worker(Default::default(), false))
                    },
                )
                .unwrap();
            }
        }
    }

    #[test]
    fn the_usual_threads_return_between_dictations_once_the_processors_are_free() {
        let mut slot = Some(one_thread_worker(Default::default()));
        let id = slot.as_ref().unwrap().child.id();
        let keep = |_| panic!("the worker had to stay");
        let ask = |slot: &mut Option<Worker>, op: &str, session: &str| {
            let request = serde_json::json!({"op":op, "session":session, "seq":0});
            exchange_with_worker(request, slot, free, keep).unwrap();
        };

        // Not during a dictation, whichever way another session's cancel arrives.
        ask(&mut slot, "start", "fixture");
        ask(&mut slot, "cancel", "earlier");
        assert_eq!(
            replace_one_thread(&mut slot, id, Threads::Usual, keep),
            None
        );
        // Not while the processors are taken.
        ask(&mut slot, "finish", "fixture");
        assert_eq!(replace_one_thread(&mut slot, id, Threads::One, keep), None);

        let create = |threads| {
            assert_eq!(threads, Threads::Usual);
            Ok(live_worker(Default::default(), false))
        };
        let replaced = replace_one_thread(&mut slot, id, Threads::Usual, create);
        assert_eq!(replaced, Some(Ok(())));
        assert_ne!(slot.as_ref().unwrap().child.id(), id);
        // Another worker already took its place: nothing is left to do.
        let done = replace_one_thread(&mut slot, id, Threads::Usual, keep);
        assert_eq!(done, Some(Ok(())));

        // A failed start leaves the slot empty for the next one to fill.
        let mut slot = Some(one_thread_worker(Default::default()));
        let id = slot.as_ref().unwrap().child.id();
        let refused = replace_one_thread(&mut slot, id, Threads::Usual, |_| {
            Err("worker spawn failed".into())
        });
        assert_eq!(refused, Some(Err("worker spawn failed".into())));
        assert!(slot.is_none());
    }

    #[test]
    fn a_failure_tells_the_person_what_to_do_and_names_no_part_of_voco() {
        for reason in [
            "worker closed output",
            "worker lost",
            "worker response timed out",
            "worker warm-up timed out",
            "VOCO_STREAM_WORKER must name an absolute local file",
        ] {
            for (op, advice) in [("start", "try again"), ("push", "Start again.")] {
                let message = told(op, reason.into());
                assert!(message.contains(advice), "{message}");
                assert!(!message.contains("worker") && !message.contains('_'));
            }
        }
        let unsupported = crate::processor::tests::LACKS_F16C;
        assert_eq!(told("start", unsupported.into()), unsupported);
    }

    #[test]
    fn repeated_warmup_reuses_live_worker_without_starting_a_session() {
        let seen = std::sync::Arc::new(Mutex::new(Vec::new()));
        let mut slot = Some(live_worker(seen.clone(), false));
        let pid = slot.as_ref().unwrap().child.id();
        for _ in 0..2 {
            let result =
                exchange_with_worker(serde_json::json!({"op":"warmup"}), &mut slot, free, |_| {
                    panic!("warmup replaced a live worker")
                })
                .unwrap();
            assert_eq!(result["ready"], true);
            assert_eq!(slot.as_ref().unwrap().child.id(), pid);
        }
        assert!(seen.lock().unwrap().is_empty());
    }

    #[test]
    fn audio_and_finish_never_restart_or_replay_after_worker_exit() {
        for op in ["push", "finish"] {
            let mut slot = Some(exited_worker());
            let result = exchange_with_worker(
                serde_json::json!({"op":op, "session":"fixture", "seq":1}),
                &mut slot,
                free,
                |_| panic!("in-session request restarted worker"),
            );
            assert_eq!(result.unwrap_err(), "worker disconnected");
            assert!(slot.is_none());
        }
    }

    #[test]
    fn uncertain_start_is_not_issued_twice() {
        let seen = std::sync::Arc::new(Mutex::new(Vec::new()));
        let creates = std::cell::Cell::new(0);
        let mut slot = Some(exited_worker());
        let request = serde_json::json!({"op":"start", "session":"fixture", "seq":0});
        let result = exchange_with_worker(request.clone(), &mut slot, free, |_| {
            creates.set(creates.get() + 1);
            Ok(live_worker(seen.clone(), true))
        });
        assert_eq!(result.unwrap_err(), "worker response timed out");
        assert_eq!(creates.get(), 1);
        assert_eq!(seen.lock().unwrap().as_slice(), &[request]);
        assert!(slot.is_none());
    }

    #[test]
    fn a_request_reaches_the_worker_in_one_write() {
        struct Writes(Vec<Vec<u8>>);
        impl Write for Writes {
            fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
                self.0.push(bytes.to_vec());
                Ok(bytes.len())
            }
            fn flush(&mut self) -> std::io::Result<()> {
                Ok(())
            }
        }
        struct Closed;
        impl Write for Closed {
            fn write(&mut self, _: &[u8]) -> std::io::Result<usize> {
                Err(std::io::ErrorKind::BrokenPipe.into())
            }
            fn flush(&mut self) -> std::io::Result<()> {
                Ok(())
            }
        }
        // One 100 ms packet of 44.1 kHz capture, as the renderer sends it.
        let audio: Vec<f32> = (0..4410).map(|n| (n - 2205) as f32 / 65536.0).collect();
        let request = serde_json::json!({
            "op":"push", "session":"fixture", "seq":1, "audio":audio, "rate":44100,
        });
        let mut writes = Writes(Vec::new());
        write_request(&mut writes, &request).unwrap();
        let mut line = serde_json::to_vec(&request).unwrap();
        line.push(b'\n');
        assert_eq!(writes.0, [line]);
        assert_eq!(
            write_request(&mut Closed, &request).unwrap_err(),
            "worker write failed"
        );
    }

    #[test]
    fn a_slow_disk_has_time_to_load_the_model() {
        // 5 MB/s is what a hard disk may leave the worker while a desktop starts.
        let (model_bytes, bytes_per_second) = (700_000_000, 5_000_000);
        assert!(LOAD_DEADLINE.as_secs() * bytes_per_second >= 2 * model_bytes);
    }

    #[test]
    fn closed_output_and_disconnected_channel_are_not_timeouts() {
        assert_eq!(
            read_response(&mut &b""[..]).unwrap_err(),
            "worker closed output"
        );
        let (tx, rx) = mpsc::channel::<Result<Value, String>>();
        assert_eq!(
            receive_response(&rx, Duration::ZERO, true).unwrap_err(),
            "worker warm-up timed out"
        );
        drop(tx);
        assert_eq!(
            receive_response(&rx, Duration::ZERO, true).unwrap_err(),
            "worker disconnected"
        );
    }

    #[test]
    fn worker_errors_map_to_their_log_codes() {
        let (tx, rx) = mpsc::channel::<Result<Value, String>>();
        let push = serde_json::json!({"op":"push", "session":"fixture", "seq":1});
        let lost = exchange_with_worker(push.clone(), &mut None, free, |_| panic!("no restart"));
        let mut errors = vec![
            (read_response(&mut &b""[..]).unwrap_err(), "output_eof"),
            (
                read_response(&mut &b"\xff\n"[..]).unwrap_err(),
                "read_failed",
            ),
            (
                read_response(&mut &b"{\"ready\":true}"[..]).unwrap_err(),
                "response_bounds",
            ),
            (
                read_response(&mut &b"garbage\n"[..]).unwrap_err(),
                "response_invalid",
            ),
            (
                receive_response(&rx, Duration::ZERO, true).unwrap_err(),
                "startup_timeout",
            ),
            (
                receive_response(&rx, Duration::ZERO, false).unwrap_err(),
                "response_timeout",
            ),
            (lost.unwrap_err(), "worker_lost"),
        ];
        drop(tx);
        let disconnected = receive_response(&rx, Duration::ZERO, false);
        errors.push((disconnected.unwrap_err(), "channel_disconnected"));
        for (response, expected) in [
            (
                serde_json::json!({"session":"wrong", "seq":1}),
                "identity_mismatch",
            ),
            (
                serde_json::json!({"session":"fixture", "seq":1, "error":"fixture"}),
                "request_rejected",
            ),
        ] {
            let mut slot = Some(live_worker(Default::default(), false));
            let (sender, responses) = mpsc::channel();
            sender.send(Ok(response)).unwrap();
            slot.as_mut().unwrap().responses = responses;
            let result =
                exchange_with_worker(push.clone(), &mut slot, free, |_| panic!("no restart"));
            errors.push((result.unwrap_err(), expected));
        }
        // Codes come from the producers, so a reworded message can't fall back unnoticed.
        for (error, expected) in errors {
            assert_eq!(
                crate::performance::worker_error_code(&error),
                expected,
                "{error}"
            );
        }
    }

    #[test]
    fn response_requires_complete_bounded_json() {
        assert!(read_response(&mut &b"{\"ready\":true}\n"[..]).is_ok());
        assert!(read_response(&mut &b"{\"ready\":true}"[..]).is_err());
        assert!(read_response(&mut &b"garbage\n"[..]).is_err());
        assert!(read_response(&mut vec![b' '; 1024 * 1024 + 2].as_slice()).is_err());
    }
}
