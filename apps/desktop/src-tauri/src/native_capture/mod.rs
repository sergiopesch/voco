//! Native Pulse capture, which records in every session whose sound server it can record
//! from (native_capture_commands.rs decides). The worker alone owns the Pulse shim; renderer
//! requests never run inside an audio callback. Raw audit persistence is opt-in.
pub(crate) mod audit;
pub(crate) mod private_bundle;
pub mod protocol;
mod pulse;
pub(crate) mod retained;
#[cfg(test)]
mod tests;

pub use protocol::{
    BeginRequest, CaptureDescriptor, DrainRequest, Identity, Source, SourceList, StopReceipt,
};
use protocol::{Delivery, Health, MAX_FRAMES};
use pulse::{Pulse, Status};

/// The label of the sound server's default source (pulse.rs).
pub fn default_source_label() -> Result<Option<String>, String> {
    pulse::default_source_label()
}

/// Whether the sound server gives its sources PipeWire's serial (pulse.rs).
pub fn sources_carry_serials(
    access: impl FnOnce() -> crate::confinement::MicrophoneAccess,
) -> Result<Option<bool>, String> {
    pulse::sources_carry_serials(access)
}
use std::fs::File;
use std::io::Write;
use std::os::fd::FromRawFd;
use std::sync::{
    mpsc::{self, Receiver, SyncSender},
    Arc, Mutex,
};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

const LEASE: Duration = Duration::from_secs(5);
/// The longest a capturing or still-draining session goes without a check.
/// Audio, a change at the sound server and a command end the worker's wait at
/// once; what nothing tells, such as audio that stays out, is looked for at
/// this pace.
const LIVE_CHECK: Duration = Duration::from_millis(100);
/// The batch a drain waits for, in frames: 50 ms, two to a packet for the
/// speech worker, which groups 100 ms. Each answer costs the page, its
/// processes and the main thread a round trip.
const BATCH_FRAMES: u64 = 2205;
/// The longest a drain waits for its batch, as when a microphone gives nothing.
const BATCH_WAIT: Duration = Duration::from_millis(100);
const CALL_TIMEOUT: Duration = Duration::from_secs(8);
type Reply = SyncSender<Result<Response, String>>;
enum Request {
    List,
    Select(String, bool, bool),
    Begin(BeginRequest),
    Drain(DrainRequest),
    Stop(Identity),
    VerifyStopped(Identity),
    Cancel(Identity),
    ResetRenderer,
    Shutdown,
}
enum Response {
    Sources(SourceList),
    Source(Source),
    Descriptor(CaptureDescriptor),
    Bytes(Vec<u8>),
    Receipt(StopReceipt),
    Empty,
}
struct Envelope {
    deadline: Instant,
    request: Request,
    reply: Reply,
}
/// A drain that waits for its batch.
struct Held {
    envelope: Envelope,
    asked: Instant,
}
/// Lives in a static and is never dropped; `shutdown()` is the joined teardown.
/// The worker owns every resource, and a disconnected channel also shuts it down.
pub struct NativeCaptureService {
    // Dropped in this order: the last wake-up finds the channel disconnected.
    commands: SyncSender<Envelope>,
    wake: Wake,
    thread: Mutex<Option<JoinHandle<()>>>,
}
/// Ends the worker's wait for the sound server: an eventfd it waits on too.
struct Wake(Arc<File>);
impl Wake {
    fn new() -> std::io::Result<Self> {
        let fd = unsafe { libc::eventfd(0, libc::EFD_CLOEXEC | libc::EFD_NONBLOCK) };
        if fd < 0 {
            return Err(std::io::Error::last_os_error());
        }
        // SAFETY: eventfd returned a descriptor that nothing else owns.
        Ok(Self(Arc::new(unsafe { File::from_raw_fd(fd) })))
    }
    fn wake(&self) {
        // A full counter, the only refusal, is a wake-up already waiting.
        let _ = (&*self.0).write(&1u64.to_ne_bytes());
    }
}
impl Drop for Wake {
    fn drop(&mut self) {
        self.wake();
    }
}
impl NativeCaptureService {
    pub fn new() -> Result<Self, String> {
        let (commands, incoming) = mpsc::sync_channel(8);
        let wake = Wake::new().map_err(|e| e.to_string())?;
        let woken = wake.0.clone();
        let worker = thread::Builder::new()
            .name("voco-native-capture".into())
            .spawn(move || worker(incoming, &woken))
            .map_err(|e| e.to_string())?;
        Ok(Self {
            commands,
            wake,
            thread: Mutex::new(Some(worker)),
        })
    }
    fn call(&self, request: Request) -> Result<Response, String> {
        let (reply, result) = mpsc::sync_channel(1);
        self.commands
            .try_send(Envelope {
                deadline: Instant::now() + CALL_TIMEOUT,
                request,
                reply,
            })
            .map_err(|_| "Native capture worker unavailable or busy".to_string())?;
        self.wake.wake();
        result
            .recv_timeout(CALL_TIMEOUT)
            .map_err(|_| "Native capture command deadline exceeded".to_string())?
    }
    pub fn list_sources(&self) -> Result<SourceList, String> {
        match self.call(Request::List)? {
            Response::Sources(v) => Ok(v),
            _ => Err("Native response mismatch".into()),
        }
    }
    pub fn select_source(
        &self,
        selection_token: String,
        acknowledged: bool,
        chosen: bool,
    ) -> Result<Source, String> {
        match self.call(Request::Select(selection_token, acknowledged, chosen))? {
            Response::Source(v) => Ok(v),
            _ => Err("Native response mismatch".into()),
        }
    }
    pub fn begin(&self, request: BeginRequest) -> Result<CaptureDescriptor, String> {
        request.validate()?;
        match self.call(Request::Begin(request))? {
            Response::Descriptor(v) => Ok(v),
            _ => Err("Native response mismatch".into()),
        }
    }
    pub fn drain(&self, request: DrainRequest) -> Result<Vec<u8>, String> {
        match self.call(Request::Drain(request))? {
            Response::Bytes(v) => Ok(v),
            _ => Err("Native response mismatch".into()),
        }
    }
    pub fn stop(&self, identity: Identity) -> Result<StopReceipt, String> {
        match self.call(Request::Stop(identity))? {
            Response::Receipt(v) => Ok(v),
            _ => Err("Native response mismatch".into()),
        }
    }
    pub fn verify_stopped(&self, identity: Identity) -> Result<(), String> {
        match self.call(Request::VerifyStopped(identity))? {
            Response::Empty => Ok(()),
            _ => Err("Native response mismatch".into()),
        }
    }
    pub fn cancel(&self, identity: Identity) -> Result<(), String> {
        match self.call(Request::Cancel(identity))? {
            Response::Empty => Ok(()),
            _ => Err("Native response mismatch".into()),
        }
    }
    pub fn reset_renderer(&self) -> Result<(), String> {
        match self.call(Request::ResetRenderer)? {
            Response::Empty => Ok(()),
            _ => Err("Native response mismatch".into()),
        }
    }
    pub fn shutdown(&self) -> Result<(), String> {
        self.call(Request::Shutdown)?;
        let thread = self
            .thread
            .lock()
            .map_err(|_| "Native worker join poisoned")?
            .take();
        if let Some(thread) = thread {
            thread.join().map_err(|_| "Native worker panicked")?;
        }
        Ok(())
    }
}
struct Session {
    identity: Identity,
    delivery: Delivery,
    lease: Instant,
    failure: Option<String>,
    /// The first unhealthy receipt is logged once; its reason names no audio,
    /// text or device identity.
    failure_logged: bool,
    audit: Option<audit::Audit>,
    audit_requested: bool,
}
impl Session {
    fn check(&self, identity: &Identity) -> Result<(), String> {
        if self.identity != *identity {
            Err("Stale native capture identity".into())
        } else {
            Ok(())
        }
    }
    fn receipt(&self, status: &Status) -> StopReceipt {
        let mut reason = self.failure.clone().or_else(|| status.error.clone());
        if status.stopped && (!status.cork_ack || !status.barrier_ack) && reason.is_none() {
            reason = Some("Native stop boundary was not acknowledged".into());
        }
        StopReceipt {
            state: if status.stopped {
                "stopped"
            } else {
                "stopping"
            },
            produced_frames: status.frames,
            last_sequence: status.blocks,
            cork_acknowledged: status.cork_ack,
            barrier_acknowledged: status.barrier_ack,
            health: Health {
                healthy: reason.is_none(),
                reason,
            },
            limit_reached: status.limit_reached,
            acknowledged_sequence: self.delivery.acknowledged(),
        }
    }
}
/// The token of the source named `name` that VOCO can record, which needs its
/// PipeWire serial.
fn default_token(sources: &[Source], name: &str) -> Option<String> {
    sources
        .iter()
        .find(|s| !name.is_empty() && s.name == name && s.object_serial.is_some())
        .map(|s| s.selection_token.clone())
}
type DefaultLookup = Box<dyn FnOnce() -> Result<String, String> + Send>;
trait CaptureBackend {
    fn connect() -> Result<Self, String>
    where
        Self: Sized;
    /// Asks a connection of its own, made when the answer is called for, for
    /// the name of the system's default source, empty when there is none.
    fn default_lookup(&self) -> DefaultLookup;
    fn enumerate(&mut self, epoch: u64) -> Result<(u64, Vec<Source>, Option<String>), String>;
    fn begin(&mut self, source: &Source) -> Result<(), String>;
    fn tick(&mut self);
    /// Waits for the sound server, for a write to `wake` or, when there is
    /// one, for the limit. False when it couldn't wait.
    fn wait(&mut self, wake: &File, limit: Option<Duration>) -> bool;
    fn stop(&mut self);
    fn cancel(&mut self);
    fn status(&self) -> Status;
    fn blocks(&self) -> Result<Vec<protocol::Block>, String>;
    fn ack(&mut self, count: usize) -> Result<(), String>;
}
struct Worker<B: CaptureBackend> {
    pulse: Option<B>,
    sources: Vec<Source>,
    epoch: u64,
    approved: Option<String>,
    /// The microphone the person chose, kept until VOCO quits so that a page
    /// that replaces another can select it again. It grants nothing itself.
    chosen: Option<Source>,
    session: Option<Session>,
    held: Option<Held>,
    next_capture: u64,
    request_deadline: Option<Instant>,
    audit_attempted: bool,
    audit_enabled: bool,
}
impl<B: CaptureBackend> Worker<B> {
    fn new() -> Self {
        Self {
            pulse: None,
            sources: Vec::new(),
            epoch: 0,
            approved: None,
            chosen: None,
            session: None,
            held: None,
            next_capture: 0,
            request_deadline: None,
            audit_attempted: false,
            audit_enabled: audit::enabled(),
        }
    }
    fn pulse(&mut self) -> Result<&mut B, String> {
        self.pulse
            .as_mut()
            .ok_or_else(|| "Native source must be explicitly selected".into())
    }
    /// A catalog, and any grant from it, never outlives the connection that listed it.
    fn disconnect(&mut self) {
        self.pulse = None;
        self.approved = None;
        self.sources.clear();
    }
    /// Starts capture and waits at most 5 s for it. An error wins over the deadline,
    /// and the deadline over a late ready.
    fn start(
        pulse: &mut B,
        source: &Source,
        request_deadline: Option<Instant>,
    ) -> Result<(), String> {
        pulse.begin(source)?;
        let limit = Instant::now() + Duration::from_secs(5);
        let deadline = request_deadline.unwrap_or(limit).min(limit);
        loop {
            pulse.tick();
            let status = pulse.status();
            if let Some(error) = status.error {
                return Err(error);
            }
            if Instant::now() >= deadline {
                return Err("Native startup deadline exceeded".into());
            }
            if status.ready {
                return Ok(());
            }
            thread::sleep(Duration::from_millis(1));
        }
    }
    /// How long the worker may wait for an event: until the next check of a
    /// live session, no later than its lease ends. None without one, when only
    /// the sound server or a command gives the worker something to do.
    fn wait_limit(&self) -> Option<Duration> {
        let session = self.session.as_ref()?;
        let status = self.pulse.as_ref()?.status();
        let drained = session.delivery.acknowledged() == status.blocks;
        if status.stopped && (session.failure.is_some() || drained) {
            return None;
        }
        // A lease that ended is a failure the last tick found already.
        let lease = if session.failure.is_none() {
            LEASE.saturating_sub(session.lease.elapsed())
        } else {
            LIVE_CHECK
        };
        let batch = self.held.as_ref().map_or(LIVE_CHECK, |held| {
            BATCH_WAIT.saturating_sub(held.asked.elapsed())
        });
        Some(lease.min(batch).min(LIVE_CHECK))
    }
    fn next_command(
        &mut self,
        incoming: &Receiver<Envelope>,
        wake: &File,
    ) -> Result<Envelope, mpsc::RecvTimeoutError> {
        let limit = self.wait_limit();
        let Some(pulse) = self.pulse.as_mut() else {
            return incoming
                .recv()
                .map_err(|_| mpsc::RecvTimeoutError::Disconnected);
        };
        // A command is sent before its wake-up is, so one that this misses
        // ends the wait.
        match incoming.try_recv() {
            Ok(envelope) => Ok(envelope),
            Err(mpsc::TryRecvError::Disconnected) => Err(mpsc::RecvTimeoutError::Disconnected),
            Err(mpsc::TryRecvError::Empty) => {
                if pulse.wait(wake, limit) {
                    Err(mpsc::RecvTimeoutError::Timeout)
                } else {
                    incoming.recv_timeout(LIVE_CHECK)
                }
            }
        }
    }
    /// Whether a request is a drain that should wait for its batch. What ends,
    /// fails or repeats is answered at once, and so is every other request.
    fn waits_for_batch(&self, request: &Request) -> bool {
        let (Request::Drain(request), Some(session), Some(pulse)) =
            (request, self.session.as_ref(), self.pulse.as_ref())
        else {
            return false;
        };
        let status = pulse.status();
        session.check(&request.identity()).is_ok()
            && session.failure.is_none()
            && status.error.is_none()
            && !status.stopped
            && !status.limit_reached
            && session.delivery.settled_by(request.ack_through_sequence)
            && status.frames / BATCH_FRAMES == session.delivery.issued_frames() / BATCH_FRAMES
    }
    /// The page was there when it asked, and its lease runs from then.
    fn renew_lease(&mut self, asked: Instant) {
        if let Some(session) = self.session.as_mut() {
            session.lease = asked;
        }
    }
    fn answer_held(&mut self) {
        if let Some(Held { envelope, asked }) = self.held.take() {
            self.answer(envelope);
            self.renew_lease(asked);
        }
    }
    fn answer(&mut self, envelope: Envelope) {
        let result = self.dispatch(envelope.request, envelope.deadline);
        // Only a successful, undeliverable Begin can create an orphan.
        // A stale rejected request must never cancel a newer owner.
        let begun = match &result {
            Ok(Response::Descriptor(value)) => Some(value.identity.clone()),
            _ => None,
        };
        if envelope.reply.send(result).is_err() {
            if let Some(identity) = begun {
                self.abandon_begin(&identity);
            }
        }
    }
    /// Takes the sound server's news, then a command or a wait for either.
    /// False once the worker is to end.
    fn step(&mut self, incoming: &Receiver<Envelope>, wake: &File) -> bool {
        self.tick();
        if self.held.as_ref().is_some_and(|held| {
            held.asked.elapsed() >= BATCH_WAIT || !self.waits_for_batch(&held.envelope.request)
        }) {
            self.answer_held();
        }
        match self.next_command(incoming, wake) {
            Ok(envelope) => {
                // Stop, or any other command, keeps its place behind the drain
                // and doesn't wait for a batch.
                self.answer_held();
                if self.waits_for_batch(&envelope.request) {
                    let asked = Instant::now();
                    self.renew_lease(asked);
                    self.held = Some(Held { envelope, asked });
                    return true;
                }
                let shutdown = matches!(envelope.request, Request::Shutdown);
                self.answer(envelope);
                !shutdown
            }
            Err(mpsc::RecvTimeoutError::Timeout) => true,
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                let _ = self.handle(Request::Shutdown);
                false
            }
        }
    }
    fn tick(&mut self) {
        if let Some(pulse) = self.pulse.as_mut() {
            pulse.tick();
            if let Some(session) = self.session.as_mut() {
                let status = pulse.status();
                if session.lease.elapsed() >= LEASE
                    && session.failure.is_none()
                    && (!status.stopped || session.delivery.acknowledged() != status.blocks)
                {
                    session.failure = Some("Renderer drain lease expired".into());
                    pulse.stop();
                }
            }
        }
        let expired_stopped = self
            .session
            .as_ref()
            .is_some_and(|session| session.failure.is_some())
            && self
                .pulse
                .as_ref()
                .is_some_and(|pulse| pulse.status().stopped);
        if expired_stopped {
            self.finish_audit("lease-expired");
        }
    }
    fn release_complete(&mut self) -> Result<(), String> {
        if let Some(session) = &self.session {
            let status = self
                .pulse
                .as_ref()
                .ok_or("Native worker state missing")?
                .status();
            if !status.stopped || session.delivery.acknowledged() != status.blocks {
                // Nobody drained this one for a whole lease, so nobody will
                // acknowledge the rest: kept, it would refuse every later one.
                if status.stopped && session.failure.is_some() {
                    let abandoned = session.identity.clone();
                    self.handle(Request::Cancel(abandoned))?;
                    return Ok(());
                }
                return Err("Previous native capture is not fully stopped and acknowledged".into());
            }
            if !session.receipt(&status).health.healthy {
                self.approved = None;
            }
            self.finish_audit("failure");
            self.session = None;
        }
        Ok(())
    }
    /// Call this before cancelling: `vc_cancel` zeroes the status the receipt reads.
    fn finish_audit(&mut self, reason: &'static str) {
        if let Some(session) = self.session.as_mut() {
            if let Some(audit) = session.audit.take() {
                let receipt = self.pulse.as_ref().map(|p| session.receipt(&p.status()));
                audit.finish(reason, receipt);
            }
        }
    }
    fn dispatch(&mut self, request: Request, deadline: Instant) -> Result<Response, String> {
        if Instant::now() >= deadline {
            return Err("Native command expired before dispatch".into());
        }
        self.request_deadline = Some(deadline);
        let result = self.handle(request);
        self.request_deadline = None;
        result
    }
    fn abandon_begin(&mut self, identity: &Identity) {
        if self
            .session
            .as_ref()
            .is_some_and(|s| s.identity == *identity)
        {
            let _ = self.handle(Request::Cancel(identity.clone()));
        }
    }
    fn handle(&mut self, request: Request) -> Result<Response, String> {
        match request {
            Request::List => {
                self.release_complete()?;
                // Reconnect only while idle. No active stream is silently migrated.
                if self
                    .pulse
                    .as_ref()
                    .is_some_and(|p| p.status().error.is_some())
                {
                    self.disconnect();
                }
                if self.pulse.is_none() {
                    self.pulse = Some(B::connect()?);
                    self.epoch += 1;
                }
                let epoch = self.epoch;
                let pulse = self.pulse()?;
                // The default is the one a connection made for this list
                // names. PipeWire's Pulse server answers each connection from
                // that connection's own copy of the default, and PipeWire
                // sends a change of it to no connection that exists while
                // another client is connecting. This connection, which lasts,
                // then named the earlier default until the default changed
                // again, and every dictation recorded that microphone. Its
                // answer stands only where no other connection opens. A
                // dictation's start waits for this list, so the other
                // connection is asked while this one lists its sources.
                let lookup = pulse.default_lookup();
                let (catalog, default_now) = thread::scope(|scope| {
                    let asked = thread::Builder::new()
                        .name("voco-default-source".into())
                        .spawn_scoped(scope, lookup);
                    (
                        pulse.enumerate(epoch),
                        asked.ok().and_then(|asked| asked.join().ok()),
                    )
                });
                let (revision, sources, connection_default) = match catalog {
                    Ok(catalog) => catalog,
                    Err(error) => {
                        self.disconnect();
                        return Err(error);
                    }
                };
                let default_selection_token = match default_now {
                    Some(Ok(name)) => default_token(&sources, &name),
                    _ => connection_default,
                };
                self.sources = sources.clone();
                // Catalog refresh does not grant a newly returned selection token.
                if self
                    .approved
                    .as_ref()
                    .is_some_and(|token| !sources.iter().any(|s| &s.selection_token == token))
                {
                    self.approved = None;
                }
                let chosen_selection_token = self.chosen.as_ref().map(|s| {
                    pulse::source_token(epoch, s.index, &s.name, s.object_serial.as_deref())
                });
                Ok(Response::Sources(SourceList {
                    revision: format!("{epoch}:{revision}"),
                    sources,
                    default_selection_token,
                    chosen_selection_token,
                }))
            }
            Request::Select(token, acknowledged, chosen) => {
                if !acknowledged {
                    return Err("Explicit native microphone acknowledgement is required".into());
                }
                self.release_complete()?;
                let source = self
                    .sources
                    .iter()
                    .find(|s| s.selection_token == token)
                    .cloned()
                    .ok_or("Source selection is stale")?;
                if source.object_serial.is_none() {
                    return Err(
                        "Native capture requires a PipeWire source identity; check that PipeWire and its Pulse compatibility service are running".into(),
                    );
                }
                self.approved = Some(token);
                self.chosen = chosen.then(|| source.clone());
                Ok(Response::Source(source))
            }
            Request::Begin(request) => {
                request.validate()?;
                self.release_complete()?;
                if self.approved.as_deref() != Some(&request.selection_token) {
                    return Err("Native microphone selection is not acknowledged".into());
                }
                let source = self
                    .sources
                    .iter()
                    .find(|s| s.selection_token == request.selection_token)
                    .cloned()
                    .ok_or("Selected source disappeared")?;
                let mut pending_audit = if self.audit_enabled && !self.audit_attempted {
                    self.audit_attempted = true;
                    Some(audit::Audit::reserve()?)
                } else {
                    None
                };
                let request_deadline = self.request_deadline;
                if let Err(error) = Self::start(self.pulse()?, &source, request_deadline) {
                    if let Some(pulse) = self.pulse.as_mut() {
                        pulse.cancel();
                    }
                    self.disconnect();
                    if let Some(audit) = pending_audit.take() {
                        audit.finish("failure", None);
                    }
                    return Err(error);
                }
                self.next_capture += 1;
                let identity = Identity {
                    capture_id: format!("native-{}-{}", self.epoch, self.next_capture),
                    session_id: request.session_id,
                    generation: request.generation,
                };
                let descriptor = CaptureDescriptor {
                    identity: identity.clone(),
                    source,
                    format: "s16le",
                    sample_rate: 44100,
                    channels: 2,
                    channel_map: ["front-left", "front-right"],
                    frame_bytes: 4,
                    max_frames: MAX_FRAMES,
                };
                if let Some(audit) = pending_audit.as_mut() {
                    audit.descriptor(&descriptor);
                }
                self.session = Some(Session {
                    identity,
                    delivery: Delivery::default(),
                    lease: Instant::now(),
                    failure: None,
                    failure_logged: false,
                    audit_requested: pending_audit.is_some(),
                    audit: pending_audit,
                });
                Ok(Response::Descriptor(descriptor))
            }
            Request::Drain(request) => {
                let identity = request.identity();
                let session = self.session.as_mut().ok_or("No active native capture")?;
                session.check(&identity)?;
                session.lease = Instant::now();
                let before = session.delivery.acknowledged();
                let pulse = self.pulse.as_mut().ok_or("Native worker missing")?;
                let mut ack_accepted = false;
                let outcome = (|| {
                    let count = session.delivery.acknowledge(request.ack_through_sequence)?;
                    if count != 0 {
                        pulse.ack(count)?;
                    }
                    ack_accepted = true;
                    if let Some(bytes) = session.delivery.replay() {
                        return Ok((bytes, true, false));
                    }
                    let receipt = session.receipt(&pulse.status());
                    if let Some(reason) = receipt.health.reason.as_deref() {
                        if !session.failure_logged {
                            session.failure_logged = true;
                            log::warn!(
                                "Native capture interrupted after {} frames: {reason}",
                                receipt.produced_frames
                            );
                        }
                    }
                    let blocks = pulse.blocks()?;
                    let terminal = blocks.is_empty()
                        && receipt.state == "stopped"
                        && receipt.acknowledged_sequence == receipt.last_sequence;
                    let bytes = session.delivery.issue(&identity, &blocks, &receipt)?;
                    Ok::<_, String>((bytes, false, terminal))
                })();
                match outcome {
                    Ok((bytes, replay, terminal)) => {
                        if let Some(audit) = session.audit.as_mut() {
                            audit.drain(
                                &request,
                                before,
                                session.delivery.acknowledged(),
                                &bytes,
                                replay,
                            );
                        }
                        if terminal && session.audit.is_some() {
                            let healthy = session.receipt(&pulse.status()).health.healthy;
                            self.finish_audit(if healthy { "complete" } else { "failure" });
                        }
                        Ok(Response::Bytes(bytes))
                    }
                    Err(error) => {
                        if let Some(audit) = session.audit.as_mut() {
                            audit.rejected(
                                &request,
                                ack_accepted,
                                before,
                                session.delivery.acknowledged(),
                                &error,
                            );
                        }
                        Err(error)
                    }
                }
            }
            Request::Stop(identity) => {
                self.session
                    .as_ref()
                    .ok_or("No active native capture")?
                    .check(&identity)?;
                self.session.as_mut().expect("checked session").lease = Instant::now();
                self.pulse()?.stop();
                let deadline = Instant::now() + Duration::from_millis(3100);
                while !self.pulse()?.status().stopped && Instant::now() < deadline {
                    self.pulse()?.tick();
                    thread::sleep(Duration::from_millis(1));
                }
                let status = self.pulse()?.status();
                let session = self.session.as_mut().expect("checked session");
                let receipt = session.receipt(&status);
                if let Some(audit) = session.audit.as_mut() {
                    audit.stop(&receipt);
                }
                Ok(Response::Receipt(receipt))
            }
            Request::VerifyStopped(identity) => {
                self.session
                    .as_ref()
                    .ok_or("No native capture session")?
                    .check(&identity)?;
                if !self
                    .session
                    .as_ref()
                    .expect("checked session")
                    .audit_requested
                {
                    return Err("Native session did not request diagnostic capture".into());
                }
                if !self.pulse()?.status().stopped {
                    return Err("Native capture is still active".into());
                }
                Ok(Response::Empty)
            }
            Request::Cancel(identity) => {
                self.session
                    .as_ref()
                    .ok_or("No active native capture")?
                    .check(&identity)?;
                let failed = self.session.as_ref().is_some_and(|s| s.failure.is_some());
                self.finish_audit("cancel");
                self.pulse()?.cancel();
                if failed || self.pulse()?.status().error.is_some() {
                    self.disconnect();
                }
                self.session = None;
                Ok(Response::Empty)
            }
            Request::ResetRenderer | Request::Shutdown => {
                self.finish_audit(if matches!(request, Request::Shutdown) {
                    "shutdown"
                } else {
                    "reset"
                });
                if let Some(pulse) = self.pulse.as_mut() {
                    pulse.cancel();
                }
                self.disconnect();
                self.session = None;
                Ok(Response::Empty)
            }
        }
    }
}
fn worker(incoming: Receiver<Envelope>, wake: &File) {
    let mut state = Worker::<Pulse>::new();
    while state.step(&incoming, wake) {}
}
