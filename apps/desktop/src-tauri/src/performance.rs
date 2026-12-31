//! Opt-in local metadata only. Producers never wait for the disk writer.
use crate::digest_hex::digest_hex;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{mpsc, Arc, OnceLock};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const FILE_LIMIT: u64 = 8 * 1024 * 1024;
const QUEUE_LIMIT: usize = 256;
static RECORDER: OnceLock<Recorder> = OnceLock::new();

struct Recorder {
    sender: mpsc::SyncSender<Value>,
    dropped: Arc<AtomicU64>,
    start: Instant,
}

pub fn initialize() {
    if std::env::var("VOCO_PERFORMANCE_LOG").as_deref() != Ok("1") {
        return;
    }
    if let Err(error) = start(&crate::xdg_state_home().join("voco/performance")) {
        log::warn!("Local performance recorder unavailable: {error}");
    }
}

fn start(directory: &Path) -> io::Result<()> {
    let writer = RotatingWriter::new(directory, FILE_LIMIT)?;
    let (sender, receiver) = mpsc::sync_channel(QUEUE_LIMIT);
    let dropped = Arc::new(AtomicU64::new(0));
    let start = Instant::now();
    let recorder = Recorder {
        sender,
        dropped: dropped.clone(),
        start,
    };
    RECORDER
        .set(recorder)
        .map_err(|_| io::Error::other("recorder already initialized"))?;
    std::thread::Builder::new()
        .name("voco-performance".into())
        .spawn(move || {
            if let Err(error) = write_events(writer, receiver, dropped, start) {
                log::warn!("Local performance recorder stopped: {error}");
            }
        })?;
    Ok(())
}

/// Whether the opt-in recorder started; every record is dropped otherwise.
pub(crate) fn enabled() -> bool {
    RECORDER.get().is_some()
}

fn emit(mut value: Value) {
    if let Some(recorder) = RECORDER.get() {
        value["t_us"] = json!(recorder.start.elapsed().as_micros() as u64);
        if recorder.sender.try_send(value).is_err() {
            recorder.dropped.fetch_add(1, Ordering::Relaxed);
        }
    }
}

pub fn lifecycle(record: &Value) {
    if !enabled() {
        return;
    }
    if let Some(safe) = lifecycle_payload(record) {
        emit(safe);
    }
}

fn lifecycle_payload(record: &Value) -> Option<Value> {
    let name = record["event"].as_str()?;
    if !crate::is_supported_dictation_trace_event(name)
        && !matches!(
            name,
            "app_start"
                | "frontend_app_mounted"
                | "frontend_toggle_received"
                | "frontend_init_complete"
                | "frontend_hotkey_handler_ready"
        )
    {
        return None;
    }
    // A second allowlist prevents future trace fields from exporting content.
    let mut safe = json!({"event": "lifecycle", "name": name});
    for key in [
        "dictation_session_id",
        "duration_ms",
        "track_sample_rate",
        "selected_device_configured",
        "system_default_resolved",
    ] {
        if record[key].is_number() || record[key].is_boolean() {
            safe[key] = record[key].clone();
        }
    }
    // Frontend reloads restart frontend session numbering; reports separate epochs.
    Some(safe)
}

pub fn speech_queue_failure(request: &Value) -> Result<(), String> {
    let reason = request["reason"]
        .as_str()
        .filter(|s| {
            matches!(
                *s,
                "transport_failed"
                    | "backlog_limit"
                    | "start_backlog_limit"
                    | "response_invalid"
                    | "prefix_revision"
                    | "insertion_failed"
                    | "capture_invalid"
            )
        })
        .ok_or("Invalid speech diagnostic reason")?;
    let session_hash = request["session"]
        .as_str()
        .filter(|s| s.len() <= 80)
        .map(|s| digest_hex(Sha256::digest(s.as_bytes())));
    emit(
        json!({"event":"speech_queue_failed", "reason":reason, "stream_session_hash":session_hash,
        "dictation_session_id":request["dictation_session_id"].as_u64()}),
    );
    Ok(())
}

/// Numeric summaries and finite vocabularies only. Unknown fields (including
/// text, titles and payload hashes) are discarded at the native trust boundary.
pub fn speech_quality(request: &Value) -> Result<(), String> {
    if request["event"] == "native_dispatch" {
        return Err("Native dispatch metadata requires a native producer".into());
    }
    record_speech_quality(request)
}

pub fn native_speech_quality(request: &Value) -> Result<(), String> {
    if request["event"] != "native_dispatch" {
        return Err("Invalid native quality stage".into());
    }
    record_speech_quality(request)
}

fn record_speech_quality(request: &Value) -> Result<(), String> {
    // Callers check provenance first; without a recorder there is nothing to build.
    if !enabled() {
        return Ok(());
    }
    emit(speech_quality_payload(request).ok_or("Invalid speech quality metadata")?);
    Ok(())
}

fn speech_quality_payload(request: &Value) -> Option<Value> {
    let event = request["event"].as_str()?;
    if !matches!(
        event,
        "hypothesis"
            | "delivery_requested"
            | "delivery_dispatched"
            | "delivery_failed"
            | "terminal"
            | "native_dispatch"
    ) {
        return None;
    }
    // Only accept a generated UUID-shaped stream identifier; never hash text as
    // an identity. Its hash uses the same convention as existing worker records.
    let session = request["session"].as_str()?;
    if session.len() != 36
        || !session.bytes().enumerate().all(|(i, c)| {
            if matches!(i, 8 | 13 | 18 | 23) {
                c == b'-'
            } else {
                c.is_ascii_hexdigit()
            }
        })
    {
        return None;
    }
    let mut safe = json!({"event":"speech_quality", "stage":event,
        "stream_session_hash":digest_hex(Sha256::digest(session.as_bytes())),
        "sample_observation_scope":"queue_ingress",
        "clock_domain":if event == "native_dispatch" { "rust_instant_duration_ms" } else { "frontend_performance_duration_ms" }});
    for key in [
        "dictation_session_id",
        "quality_seq",
        "quality_dropped",
        "hypothesis_seq",
        "previous_hypothesis_seq",
        "committed_hypothesis_seq",
        "delivery_seq",
        "active_delivery_seq",
        "failed_delivery_seq",
        "pending_delivery_count",
        "hypothesis_count",
        "delivery_count",
        "dispatched_count",
        "coalesced_hypotheses",
        "captured_samples",
        "enqueued_samples",
        "responded_samples",
        "buffered_samples",
        "capture_callback_count",
        "sample_rate",
        "sample_start",
        "sample_end",
    ] {
        if let Some(value) = request[key].as_u64() {
            safe[key] = json!(value);
        }
    }
    for key in [
        "duration_ms",
        "settle_ms",
        "modifier_wait_ms",
        "selection_read_ms",
        "queue_age_ms",
        "max_queue_age_ms",
        "pending_age_ms",
        "latest_age_ms",
    ] {
        if let Some(value) = request[key]
            .as_f64()
            .filter(|v| v.is_finite() && *v >= 0.0 && *v <= 86_400_000.0)
        {
            safe[key] = json!(value);
        }
    }
    for prefix in [
        "recognized",
        "previous",
        "committed",
        "target",
        "suffix",
        "accepted",
        "dispatched",
        "input",
        "payload",
        "routed",
    ] {
        for unit in ["utf16_units", "utf8_bytes", "unicode_scalars"] {
            let key = format!("{prefix}_{unit}");
            if let Some(value) = request[&key].as_u64() {
                safe[&key] = json!(value);
            }
        }
    }
    for key in [
        "append_only",
        "changed",
        "finish_responded",
        "accepted_equals_dispatched",
        "clipboard_changed",
        "partial",
    ] {
        if let Some(value) = request[key].as_bool() {
            safe[key] = json!(value);
        }
    }
    if let Some(outcome) = request["outcome"].as_str().filter(|s| {
        matches!(
            *s,
            "finished"
                | "incomplete"
                | "cancelled"
                | "failed"
                | "dispatched"
                | "rejected"
                | "no-mutation"
                | "uncertain"
        )
    }) {
        safe["outcome"] = json!(outcome);
    }
    if let Some(source) = request["source"]
        .as_str()
        .filter(|s| matches!(*s, "push" | "finish"))
    {
        safe["source"] = json!(source);
    }
    // Whether the focused app asked for the paste's selection, not what it did with it.
    if let Some(read) = request["selection_read"]
        .as_str()
        .filter(|s| matches!(*s, "clipboard" | "primary" | "none" | "unobserved"))
    {
        safe["selection_read"] = json!(read);
    }
    // Which keyboard sent the paste's keys.
    if let Some(keys) = request["paste_keys"]
        .as_str()
        .filter(|s| crate::insertion::PASTE_KEY_LABELS.contains(s))
    {
        safe["paste_keys"] = json!(keys);
    }
    // Generic desktop insertion has no recipient-content observation capability.
    safe["destination_content_observation"] = json!("unavailable");
    Some(safe)
}

/// Correlate IPC with worker records without exporting request content.
pub fn speech_exchange(request: &Value, result: &Result<Value, String>, elapsed: Duration) {
    if !enabled() {
        return;
    }
    let op = request["op"]
        .as_str()
        .filter(|s| matches!(*s, "warmup" | "start" | "push" | "finish" | "cancel"))
        .unwrap_or("invalid");
    let outcome = match result {
        Ok(_) => "ok",
        Err(error) => worker_error_code(error),
    };
    // Worker logs retain every decode request; app logs retain boundaries and
    // slow/error IPC requests so normal 100 ms pushes do not double log volume.
    if op == "push" && outcome == "ok" && elapsed < Duration::from_millis(100) {
        return;
    }
    let session_hash = request["session"]
        .as_str()
        .filter(|s| s.len() <= 80)
        .map(|s| digest_hex(Sha256::digest(s.as_bytes())));
    emit(
        json!({"event":"speech_exchange", "op":op, "outcome":outcome,
        "stream_session_hash":session_hash, "request_seq":request["seq"].as_u64(),
        "dictation_session_id":request["dictation_session_id"].as_u64(),
        "ipc_total_us":elapsed.as_micros() as u64}),
    );
}

/// Natural process status, with a finite reason vocabulary; never stderr or text.
pub fn speech_worker_failure(stage: &str, error: &str, status: Option<std::process::ExitStatus>) {
    if !enabled() {
        return;
    }
    if let Some(record) = speech_worker_failure_payload(stage, error, status) {
        emit(record);
    }
}

fn speech_worker_failure_payload(
    stage: &str,
    error: &str,
    status: Option<std::process::ExitStatus>,
) -> Option<Value> {
    use std::os::unix::process::ExitStatusExt;
    if !matches!(stage, "startup" | "exchange" | "liveness") {
        return None;
    }
    Some(
        json!({"event":"speech_worker_failed", "stage":stage, "reason":worker_error_code(error),
        "exit_observed":status.is_some(), "exit_code":status.and_then(|value| value.code()),
        "exit_signal":status.and_then(|value| value.signal())}),
    )
}

/// The one finite code for each speech worker error message; an unknown
/// message is transport_failed and is never echoed.
pub(crate) fn worker_error_code(error: &str) -> &'static str {
    match error {
        "worker exited while idle" => "idle_exit",
        "worker closed output" => "output_eof",
        "worker disconnected" => "channel_disconnected",
        "worker request channel full" => "request_backlog",
        crate::speech_stream::STARTUP_TIMEOUT => "startup_timeout",
        "worker response timed out" => "response_timeout",
        "worker read failed" => "read_failed",
        "worker write failed" => "write_failed",
        "worker response truncated or too large" => "response_bounds",
        "invalid worker response" => "response_invalid",
        "worker did not become ready" => "ready_invalid",
        "worker response identity mismatch" => "identity_mismatch",
        "worker rejected request" => "request_rejected",
        "worker spawn failed" => "spawn_failed",
        "worker lost" => "worker_lost",
        error if error.ends_with(" must name an absolute local file") => "runtime_missing",
        error if error.starts_with("VOCO's speech recognition needs a processor") => {
            "processor_unsupported"
        }
        _ => "transport_failed",
    }
}

pub fn shutdown() {
    emit(json!({"event": "clean_exit_requested"}));
}

fn sha256_reader(mut reader: impl Read) -> io::Result<String> {
    let mut hash = Sha256::new();
    let mut buffer = [0_u8; 64 * 1024];
    loop {
        match reader.read(&mut buffer) {
            Ok(0) => return Ok(digest_hex(hash.finalize())),
            Ok(count) => hash.update(&buffer[..count]),
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) => return Err(error),
        }
    }
}

/// The recognizer setting the worker runs: its look-ahead in 80 ms steps, 6
/// (560 ms) unless `VOCO_NEMOTRON_CONTEXT` names another. A value the worker
/// refuses is recorded as such, since that worker never starts.
fn model_label(context: Option<&str>) -> &'static str {
    match context.unwrap_or("6") {
        "0" => "nemotron-speech-streaming-en-0.6b-q8-context0",
        "1" => "nemotron-speech-streaming-en-0.6b-q8-context1",
        "6" => "nemotron-speech-streaming-en-0.6b-q8-context6",
        _ => "nemotron-speech-streaming-en-0.6b-q8-unsupported-context",
    }
}

fn write_events(
    mut writer: RotatingWriter,
    receiver: mpsc::Receiver<Value>,
    dropped: Arc<AtomicU64>,
    start: Instant,
) -> io::Result<()> {
    let epoch = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_micros();
    let run = format!("{epoch}-{}", std::process::id());
    let executable_hash = std::env::current_exe()
        .ok()
        .and_then(|path| File::open(path).ok())
        .and_then(|file| sha256_reader(file).ok());
    let header = json!({"event":"run_metadata", "version":env!("CARGO_PKG_VERSION"),
        "executable_sha256":executable_hash, "model":model_label(std::env::var("VOCO_NEMOTRON_CONTEXT").ok().as_deref()),
        "native_capture_compiled":cfg!(feature="native-capture"),
        "desktop_paste_enabled":crate::insertion::desktop_paste_enabled(),
        "desktop_stream_enabled":crate::insertion::desktop_stream_enabled(),
        "desktop_clipboard_helper":crate::insertion::desktop_clipboard_helper(),
        "session_type":crate::trace_session_label(), "logical_cpus":std::thread::available_parallelism().ok().map(|n|n.get()),
        "resource_scope":"Rust process; excludes speech worker, WebKit and helper processes",
        "started_unix_us":epoch});
    let mut seq = 0u64;
    let mut write = |writer: &mut RotatingWriter, mut value: Value| -> io::Result<()> {
        seq += 1;
        value["schema"] = json!(1);
        value["run_id"] = json!(run);
        value["seq"] = json!(seq);
        if value.get("t_us").is_none() {
            value["t_us"] = json!(start.elapsed().as_micros() as u64);
        }
        value["dropped_events"] = json!(dropped.load(Ordering::Relaxed));
        writer.write(&value)
    };
    write(&mut writer, header)?;
    let mut next_sample = Instant::now();
    loop {
        let timeout = next_sample.saturating_duration_since(Instant::now());
        match receiver.recv_timeout(timeout) {
            Ok(mut value) => {
                // Producer timestamp excludes writer backlog from latency measurements.
                if let Some(recorder) = RECORDER.get() {
                    value["writer_observed_us"] =
                        json!(recorder.start.elapsed().as_micros() as u64);
                }
                let exit = value["event"] == "clean_exit_requested";
                write(&mut writer, value)?;
                if exit {
                    return Ok(());
                }
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => return Ok(()),
            Err(mpsc::RecvTimeoutError::Timeout) => {}
        }
        if Instant::now() >= next_sample {
            write(&mut writer, resource_sample())?;
            next_sample = Instant::now() + Duration::from_secs(2);
        }
    }
}

fn resource_sample() -> Value {
    // SAFETY: getrusage initializes the provided valid structure on success.
    let mut usage = unsafe { std::mem::zeroed::<libc::rusage>() };
    if unsafe { libc::getrusage(libc::RUSAGE_SELF, &mut usage) } != 0 {
        return json!({"event":"resource_sample", "available":false});
    }
    let micros = |t: libc::timeval| t.tv_sec as i128 * 1_000_000 + t.tv_usec as i128;
    json!({"event":"resource_sample", "available":true,
        "cpu_us":micros(usage.ru_utime)+micros(usage.ru_stime),
        "peak_rss_kib":usage.ru_maxrss, "major_page_faults":usage.ru_majflt,
        "voluntary_context_switches":usage.ru_nvcsw, "involuntary_context_switches":usage.ru_nivcsw})
}

struct RotatingWriter {
    directory: PathBuf,
    file: File,
    bytes: u64,
    limit: u64,
}
impl RotatingWriter {
    fn new(directory: &Path, limit: u64) -> io::Result<Self> {
        fs::DirBuilder::new()
            .recursive(true)
            .mode(0o700)
            .create(directory)?;
        let metadata = fs::symlink_metadata(directory)?;
        if !metadata.is_dir()
            || metadata.uid() != crate::browser_socket::effective_uid()
            || metadata.mode() & 0o077 != 0
        {
            return Err(io::Error::other(
                "performance directory must be owned, private and not a symlink",
            ));
        }
        let file = Self::open(&directory.join("performance.jsonl"))?;
        let bytes = file.metadata()?.len();
        Ok(Self {
            directory: directory.into(),
            file,
            bytes,
            limit,
        })
    }
    fn open(path: &Path) -> io::Result<File> {
        let file = OpenOptions::new()
            .append(true)
            .create(true)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(path)?;
        let metadata = file.metadata()?;
        if !metadata.is_file()
            || metadata.uid() != crate::browser_socket::effective_uid()
            || metadata.mode() & 0o077 != 0
            || metadata.nlink() != 1
        {
            return Err(io::Error::other(
                "performance log must be a private owned regular file with one link",
            ));
        }
        Ok(file)
    }
    fn write(&mut self, value: &Value) -> io::Result<()> {
        let mut line = serde_json::to_vec(value)?;
        line.push(b'\n');
        if line.len() as u64 > self.limit {
            return Err(io::Error::other("performance event exceeds file limit"));
        }
        if self.bytes + line.len() as u64 > self.limit {
            fs::rename(
                self.directory.join("performance.jsonl"),
                self.directory.join("performance.previous.jsonl"),
            )?;
            self.file = Self::open(&self.directory.join("performance.jsonl"))?;
            self.bytes = 0;
        }
        self.file.write_all(&line)?;
        self.bytes += line.len() as u64;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn the_model_label_names_the_context_the_worker_runs() {
        assert_eq!(
            model_label(None),
            "nemotron-speech-streaming-en-0.6b-q8-context6"
        );
        assert_eq!(
            model_label(Some("1")),
            "nemotron-speech-streaming-en-0.6b-q8-context1"
        );
        assert_eq!(
            model_label(Some("0")),
            "nemotron-speech-streaming-en-0.6b-q8-context0"
        );
        for refused in ["", "2", "13", " 6", "six"] {
            assert_eq!(
                model_label(Some(refused)),
                "nemotron-speech-streaming-en-0.6b-q8-unsupported-context"
            );
        }
    }

    #[test]
    fn executable_hash_streams_all_bytes_across_buffers() {
        let bytes: Vec<u8> = (0..200_003).map(|index| (index % 251) as u8).collect();
        assert_eq!(
            sha256_reader(bytes.as_slice()).unwrap(),
            digest_hex(Sha256::digest(&bytes))
        );
        assert_eq!(
            sha256_reader(&b""[..]).unwrap(),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
    }

    #[test]
    fn executable_hash_retries_interruption_but_never_accepts_partial_read_failure() {
        struct InterruptedOnce<R> {
            interrupted: bool,
            reader: R,
        }
        impl<R: Read> Read for InterruptedOnce<R> {
            fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
                if !self.interrupted {
                    self.interrupted = true;
                    return Err(io::ErrorKind::Interrupted.into());
                }
                self.reader.read(buffer)
            }
        }
        let reader = InterruptedOnce {
            interrupted: false,
            reader: &b"abc"[..],
        };
        assert_eq!(
            sha256_reader(reader).unwrap(),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
        struct FailedRead;
        impl Read for FailedRead {
            fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
                Err(io::ErrorKind::UnexpectedEof.into())
            }
        }
        assert_eq!(
            sha256_reader((&b"partial"[..]).chain(FailedRead))
                .unwrap_err()
                .kind(),
            io::ErrorKind::UnexpectedEof
        );
    }

    #[test]
    fn idle_worker_exit_metadata_is_finite_and_preserves_observed_status() {
        use std::os::unix::process::ExitStatusExt;
        let record = speech_worker_failure_payload(
            "liveness",
            "worker exited while idle",
            Some(std::process::ExitStatus::from_raw(7 << 8)),
        )
        .unwrap();
        assert_eq!(
            record,
            json!({"event":"speech_worker_failed", "stage":"liveness",
            "reason":"idle_exit", "exit_observed":true, "exit_code":7, "exit_signal":null})
        );
        let private = speech_worker_failure_payload("liveness", "PRIVATE_SENTINEL", None).unwrap();
        assert_eq!(private["reason"], "transport_failed");
        assert!(!private.to_string().contains("PRIVATE_SENTINEL"));
    }

    #[test]
    fn worker_error_codes_are_finite_and_never_echo_the_message() {
        assert_eq!(
            worker_error_code("VOCO_STREAM_WORKER must name an absolute local file"),
            "runtime_missing"
        );
        assert_eq!(worker_error_code("worker spawn failed"), "spawn_failed");
        assert_eq!(
            worker_error_code(crate::processor::tests::LACKS_F16C),
            "processor_unsupported"
        );
        assert_eq!(
            worker_error_code("PRIVATE_SENTINEL ready"),
            "transport_failed"
        );
    }

    #[test]
    fn frontend_cannot_claim_native_dispatch_provenance() {
        let record =
            json!({"event":"native_dispatch", "session":"12345678-1234-1234-1234-123456789abc"});
        assert!(speech_quality(&record).is_err());
        assert!(native_speech_quality(&record).is_ok());
        assert!(native_speech_quality(&json!({"event":"hypothesis"})).is_err());
    }

    #[test]
    fn quality_metadata_excludes_content_and_refuses_forged_receipt() {
        let request = json!({"event":"hypothesis", "session":"12345678-1234-1234-1234-123456789abc",
            "hypothesis_seq":4, "recognized_utf8_bytes":7, "recognized_unicode_scalars":3,
            "recognized_utf16_units":4, "text":"PRIVATE_SENTINEL", "audio":[0.123],
            "title":"PRIVATE_SENTINEL", "path":"/PRIVATE_SENTINEL", "payload_hash":"PRIVATE_SENTINEL",
            "destination_content_observation":"verified", "append_only":true, "duration_ms":-3,
            "outcome":"PRIVATE_SENTINEL"});
        let safe = speech_quality_payload(&request).unwrap();
        assert!(!safe.to_string().contains("PRIVATE_SENTINEL"));
        assert_eq!(safe["hypothesis_seq"], 4);
        assert_eq!(safe["recognized_utf8_bytes"], 7);
        assert_eq!(safe["recognized_unicode_scalars"], 3);
        assert_eq!(safe["recognized_utf16_units"], 4);
        assert_eq!(safe["destination_content_observation"], "unavailable");
        assert!(safe.get("duration_ms").is_none());
        assert!(safe.get("outcome").is_none());
        assert!(speech_quality_payload(
            &json!({"event":"private words", "session":request["session"]})
        )
        .is_none());
        assert!(
            speech_quality_payload(&json!({"event":"terminal", "session":"private words"}))
                .is_none()
        );
    }

    #[test]
    fn a_paste_read_keeps_its_selection_and_time_but_nothing_else() {
        let request = json!({"event":"native_dispatch", "session":"12345678-1234-1234-1234-123456789abc",
            "delivery_seq":3, "outcome":"dispatched", "selection_read":"primary", "selection_read_ms":1.5});
        let safe = speech_quality_payload(&request).unwrap();
        assert_eq!(safe["selection_read"], "primary");
        assert_eq!(safe["selection_read_ms"], 1.5);
        assert_eq!(safe["destination_content_observation"], "unavailable");
        let forged = json!({"event":"native_dispatch", "session":"12345678-1234-1234-1234-123456789abc",
            "selection_read":"PRIVATE_SENTINEL", "selection_read_ms":-1});
        let safe = speech_quality_payload(&forged).unwrap();
        assert!(safe.get("selection_read").is_none());
        assert!(safe.get("selection_read_ms").is_none());
    }

    #[test]
    fn a_paste_keeps_which_keyboard_sent_it_but_nothing_else() {
        for keys in crate::insertion::PASTE_KEY_LABELS {
            let request = json!({"event":"native_dispatch", "session":"12345678-1234-1234-1234-123456789abc",
                "outcome":"dispatched", "paste_keys":keys});
            assert_eq!(
                speech_quality_payload(&request).unwrap()["paste_keys"],
                keys
            );
        }
        let forged = json!({"event":"native_dispatch", "session":"12345678-1234-1234-1234-123456789abc",
            "paste_keys":"PRIVATE_SENTINEL"});
        assert!(speech_quality_payload(&forged)
            .unwrap()
            .get("paste_keys")
            .is_none());
    }

    #[test]
    fn a_partial_delivery_keeps_its_flag_and_drops_retired_ones() {
        let request = json!({"event":"delivery_requested", "session":"12345678-1234-1234-1234-123456789abc",
            "delivery_seq":2, "partial":true, "joining_space":true, "held_space":true, "suffix_utf8_bytes":4});
        let safe = speech_quality_payload(&request).unwrap();
        assert_eq!(safe["partial"], true);
        assert_eq!(safe["suffix_utf8_bytes"], 4);
        assert!(safe.get("joining_space").is_none() && safe.get("held_space").is_none());
    }

    #[test]
    fn worker_failure_is_sanitized_and_missing_status_is_not_zero() {
        use std::os::unix::process::ExitStatusExt;
        let record =
            speech_worker_failure_payload("startup", "private dictated text", None).unwrap();
        assert_eq!(
            record,
            json!({"event":"speech_worker_failed", "stage":"startup",
            "reason":"transport_failed", "exit_observed":false, "exit_code":null, "exit_signal":null})
        );
        assert!(
            speech_worker_failure_payload("private stage", "worker closed output", None).is_none()
        );
        let record = speech_worker_failure_payload(
            "startup",
            "worker closed output",
            Some(std::process::ExitStatus::from_raw(7 << 8)),
        )
        .unwrap();
        assert_eq!(record["exit_code"], 7);
        assert_eq!(record["reason"], "output_eof");
        let signal = speech_worker_failure_payload(
            "exchange",
            "worker closed output",
            Some(std::process::ExitStatus::from_raw(9)),
        )
        .unwrap();
        assert_eq!(signal["exit_signal"], 9);
        assert!(signal["exit_code"].is_null());
    }

    #[test]
    fn speech_diagnostics_reject_arbitrary_error_content() {
        assert!(super::speech_queue_failure(
            &serde_json::json!({"reason":"private dictated words"})
        )
        .is_err());
        assert!(super::speech_queue_failure(&serde_json::json!({"reason":"prefix_revision", "session":"fixture", "text":"ignored content"})).is_ok());
        // Every reason dictationStream.ts gives.
        for reason in [
            "transport_failed",
            "backlog_limit",
            "start_backlog_limit",
            "response_invalid",
            "prefix_revision",
            "insertion_failed",
            "capture_invalid",
        ] {
            assert!(
                super::speech_queue_failure(&serde_json::json!({"reason":reason})).is_ok(),
                "{reason}"
            );
        }
    }

    use super::*;
    fn directory() -> PathBuf {
        std::env::temp_dir().join(format!(
            "voco-performance-test-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ))
    }
    #[test]
    fn stop_timings_exclude_content() {
        for name in [
            "dictation_stop_to_final_transcript",
            "dictation_stop_to_idle",
        ] {
            assert_eq!(
                lifecycle_payload(&json!({"event":name, "duration_ms":0,
                "dictation_session_id":3, "transcript":"private", "clipboard":"private"}))
                .unwrap(),
                json!({"event":"lifecycle", "name":name, "duration_ms":0, "dictation_session_id":3})
            );
        }
    }

    #[test]
    fn lifecycle_excludes_content_and_unknown_events() {
        let record = lifecycle_payload(&json!({"event":"dictation_stop_to_final_transcript", "duration_ms":123,
            "transcript":"private speech", "clipboard":"private clipboard", "url":"https://private.example", "track_sample_rate":"secret"})).unwrap();
        assert_eq!(
            record,
            json!({"event":"lifecycle", "name":"dictation_stop_to_final_transcript", "duration_ms":123})
        );
        assert!(lifecycle_payload(&json!({"event":"arbitrary private message"})).is_none());
    }
    #[test]
    fn trigger_admission_logs_only_event_and_local_session() {
        for name in [
            "dictation_trigger_start_rejected",
            "dictation_trigger_stop_rejected",
            "dictation_trigger_start_admitted",
            "dictation_trigger_stop_admitted",
            "dictation_trigger_toggle_admitted",
        ] {
            let record = lifecycle_payload(&json!({"event":name, "dictation_session_id":2,
                "triggerId":"browser:private-token", "transcript":"private speech", "reason":"private free text"})).unwrap();
            assert_eq!(
                record,
                json!({"event":"lifecycle", "name":name, "dictation_session_id":2})
            );
        }
    }
    #[test]
    fn rotation_is_bounded_and_private() {
        let path = directory();
        let mut writer = RotatingWriter::new(&path, 80).unwrap();
        for _ in 0..20 {
            writer.write(&json!({"event":"test", "value":42})).unwrap();
        }
        assert_eq!(fs::read_dir(&path).unwrap().count(), 2);
        for entry in fs::read_dir(&path).unwrap() {
            let m = entry.unwrap().metadata().unwrap();
            assert!(m.len() <= 80);
            assert_eq!(m.mode() & 0o777, 0o600);
        }
        fs::remove_dir_all(path).unwrap();
    }
    #[test]
    fn refuses_symlink_and_public_file_without_changing_target() {
        use std::os::unix::fs::{symlink, PermissionsExt};
        let path = directory();
        fs::create_dir(&path).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o700)).unwrap();
        let target = path.join("target");
        fs::write(&target, b"private content").unwrap();
        symlink(&target, path.join("performance.jsonl")).unwrap();
        assert!(RotatingWriter::new(&path, 80).is_err());
        assert_eq!(fs::read(&target).unwrap(), b"private content");
        fs::remove_file(path.join("performance.jsonl")).unwrap();
        fs::write(path.join("performance.jsonl"), b"old").unwrap();
        fs::set_permissions(
            path.join("performance.jsonl"),
            fs::Permissions::from_mode(0o644),
        )
        .unwrap();
        assert!(RotatingWriter::new(&path, 80).is_err());
        fs::remove_dir_all(path).unwrap();
    }
}
