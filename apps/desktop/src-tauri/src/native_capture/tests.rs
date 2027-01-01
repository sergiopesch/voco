use super::*;
use protocol::{Block, BATCH_BLOCKS};
fn source() -> Source {
    Source {
        selection_token: pulse::source_token(1, 4, "explicit-source", Some("55")),
        name: "explicit-source".into(),
        label: "Selected microphone".into(),
        index: 4,
        object_serial: Some("55".into()),
        is_monitor: false,
    }
}
fn identity() -> Identity {
    Identity {
        capture_id: "native-1-1".into(),
        session_id: 7,
        generation: 2,
    }
}
fn block(sequence: u64, start: u64) -> Block {
    Block {
        sequence,
        frame_start: start,
        bytes: vec![1, 2, 3, 4],
    }
}
fn session() -> Session {
    Session {
        identity: identity(),
        delivery: Delivery::default(),
        lease: Instant::now(),
        failure: None,
        failure_logged: false,
        audit: None,
        audit_requested: false,
    }
}
#[derive(Default)]
struct Fake {
    status: Status,
    blocks: Vec<Block>,
    stopped: bool,
    cancelled: bool,
    acknowledged: usize,
    fail_start: bool,
    startup_delay: Duration,
    begin_calls: usize,
    catalog_revision: u64,
    catalog_sources: Option<Vec<Source>>,
    default_index: Option<u32>,
    /// What a connection made now would say; unset, it agrees with this one.
    new_connection_default: Option<Result<String, String>>,
    fail_blocks: bool,
}
impl CaptureBackend for Fake {
    fn connect() -> Result<Self, String> {
        Ok(Self::default())
    }
    fn default_lookup(&self) -> DefaultLookup {
        let answer = self.new_connection_default.clone().unwrap_or_else(|| {
            let sources = self
                .catalog_sources
                .clone()
                .unwrap_or_else(|| vec![source()]);
            Ok(sources
                .iter()
                .find(|s| s.index == self.default_index.unwrap_or(4))
                .map(|s| s.name.clone())
                .unwrap_or_default())
        });
        Box::new(move || answer)
    }
    fn enumerate(&mut self, epoch: u64) -> Result<(u64, Vec<Source>, Option<String>), String> {
        let mut sources = self
            .catalog_sources
            .clone()
            .unwrap_or_else(|| vec![source()]);
        for item in &mut sources {
            item.selection_token =
                pulse::source_token(epoch, item.index, &item.name, item.object_serial.as_deref());
        }
        let default = sources
            .iter()
            .find(|s| s.index == self.default_index.unwrap_or(4))
            .map(|s| s.selection_token.clone());
        Ok((self.catalog_revision.max(1), sources, default))
    }
    fn begin(&mut self, _: &Source) -> Result<(), String> {
        self.begin_calls += 1;
        thread::sleep(self.startup_delay);
        if self.fail_start {
            Err("source disappeared".into())
        } else {
            self.status.ready = true;
            Ok(())
        }
    }
    fn tick(&mut self) {}
    fn wait(&mut self, wake: &File, limit: Option<Duration>) -> bool {
        use std::{io::Read, os::fd::AsRawFd};
        let mut wanted = libc::pollfd {
            fd: wake.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        let limit = limit.map_or(-1, |limit| limit.as_millis() as i32 + 1);
        if unsafe { libc::poll(&mut wanted, 1, limit) } > 0 {
            let _ = (&*wake).read(&mut [0; 8]);
        }
        true
    }
    fn stop(&mut self) {
        self.stopped = true;
        self.status.stopped = true;
        self.status.cork_ack = true;
        self.status.barrier_ack = true;
    }
    fn cancel(&mut self) {
        self.cancelled = true;
        self.blocks.clear();
        if self.status.error.is_none() {
            self.status = Status {
                stopped: true,
                ..Status::default()
            };
        }
    }
    fn status(&self) -> Status {
        self.status.clone()
    }
    fn blocks(&self) -> Result<Vec<Block>, String> {
        if self.fail_blocks {
            return Err("Fake block read failure".into());
        }
        Ok(self.blocks.iter().take(BATCH_BLOCKS).cloned().collect())
    }
    fn ack(&mut self, n: usize) -> Result<(), String> {
        if n > self.blocks.len() {
            return Err("fake ACK overflow".into());
        }
        self.blocks.drain(..n);
        self.acknowledged += n;
        Ok(())
    }
}
fn active() -> Worker<Fake> {
    Worker {
        pulse: Some(Fake {
            status: Status {
                ready: true,
                frames: 2,
                blocks: 2,
                ..Status::default()
            },
            blocks: vec![block(1, 0), block(2, 1)],
            ..Fake::default()
        }),
        sources: vec![source()],
        epoch: 1,
        approved: Some(source().selection_token),
        chosen: None,
        session: Some(session()),
        held: None,
        next_capture: 1,
        request_deadline: None,
        audit_attempted: false,
        audit_enabled: false,
    }
}
fn drain(ack: u64) -> Request {
    Request::Drain(DrainRequest {
        capture_id: identity().capture_id,
        session_id: 7,
        generation: 2,
        ack_through_sequence: ack,
    })
}
fn bytes(response: Response) -> Vec<u8> {
    match response {
        Response::Bytes(bytes) => bytes,
        _ => panic!("Wrong response"),
    }
}
#[test]
fn acknowledgement_replays_exact_packet_then_advances_once() {
    let mut worker = active();
    let first = bytes(worker.handle(drain(0)).unwrap());
    worker.pulse.as_mut().unwrap().status.stopped = true;
    assert_eq!(first, bytes(worker.handle(drain(0)).unwrap()));
    assert!(worker.handle(drain(1)).is_err());
    assert!(worker.handle(drain(3)).is_err());
    assert_eq!(worker.pulse.as_ref().unwrap().acknowledged, 0);
    let fresh = bytes(worker.handle(drain(2)).unwrap());
    assert_ne!(first, fresh);
    assert_eq!(worker.pulse.as_ref().unwrap().acknowledged, 2);
    worker.handle(drain(2)).unwrap();
    assert_eq!(worker.pulse.as_ref().unwrap().acknowledged, 2);
}
#[test]
fn packet_contains_exact_stereo_bytes_and_contiguous_offsets() {
    let mut worker = active();
    let packet = bytes(worker.handle(drain(0)).unwrap());
    let length = u32::from_le_bytes(packet[..4].try_into().unwrap()) as usize;
    let header: serde_json::Value = serde_json::from_slice(&packet[4..4 + length]).unwrap();
    assert_eq!(header["version"], 1);
    assert_eq!(header["captureId"], identity().capture_id);
    assert_eq!(header["blocks"][1]["byteOffset"], 4);
    assert_eq!(header["blocks"][1]["frameStart"], 1);
    assert_eq!(&packet[4 + length..], &[1, 2, 3, 4, 1, 2, 3, 4]);
}
#[test]
fn packet_keeps_block_order_offsets_and_exact_bytes() {
    let mut delivery = Delivery::default();
    let blocks = [
        block(1, 0),
        Block {
            sequence: 2,
            frame_start: 1,
            bytes: (5..=12).collect(),
        },
    ];
    let receipt = session().receipt(&Status::default());
    let packet = delivery.issue(&identity(), &blocks, &receipt).unwrap();
    let length = u32::from_le_bytes(packet[..4].try_into().unwrap()) as usize;
    let header: serde_json::Value = serde_json::from_slice(&packet[4..4 + length]).unwrap();
    for (index, (offset, bytes, frames)) in [(0, 4, 1), (4, 8, 2)].into_iter().enumerate() {
        assert_eq!(header["blocks"][index]["byteOffset"], offset);
        assert_eq!(header["blocks"][index]["byteLength"], bytes);
        assert_eq!(header["blocks"][index]["frames"], frames);
    }
    assert_eq!(packet[4 + length..], (1..=12).collect::<Vec<u8>>());
    assert_eq!(delivery.replay(), Some(packet));
}
#[test]
fn stop_does_not_ack_audio_and_next_begin_waits_for_complete_delivery() {
    let mut worker = active();
    worker.handle(Request::Stop(identity())).unwrap();
    assert!(worker.release_complete().is_err());
    worker.handle(drain(0)).unwrap();
    let packet = bytes(worker.handle(drain(2)).unwrap());
    let size = u32::from_le_bytes(packet[..4].try_into().unwrap()) as usize;
    let value: serde_json::Value = serde_json::from_slice(&packet[4..4 + size]).unwrap();
    assert_eq!(value["receipt"]["acknowledgedSequence"], 2);
    assert_eq!(value["receipt"]["health"]["healthy"], true);
    worker.release_complete().unwrap();
    assert!(worker.session.is_none());
}
#[test]
fn stale_stop_cancel_and_ack_never_touch_owned_stream() {
    let mut worker = active();
    let mut old = identity();
    old.generation += 1;
    assert!(worker.handle(Request::Stop(old.clone())).is_err());
    assert!(worker.handle(Request::Cancel(old)).is_err());
    assert!(!worker.pulse.as_ref().unwrap().stopped);
    assert!(!worker.pulse.as_ref().unwrap().cancelled);
    let mut wrong = match drain(0) {
        Request::Drain(v) => v,
        _ => unreachable!(),
    };
    wrong.session_id += 1;
    assert!(worker.handle(Request::Drain(wrong)).is_err());
    assert_eq!(worker.pulse.as_ref().unwrap().acknowledged, 0);
}
#[test]
fn lease_loss_stops_and_invalidates_automatic_completion() {
    let mut worker = active();
    worker.session.as_mut().unwrap().lease = Instant::now() - Duration::from_secs(6);
    worker.tick();
    assert!(worker.pulse.as_ref().unwrap().stopped);
    let receipt = worker
        .session
        .as_ref()
        .unwrap()
        .receipt(&worker.pulse.as_ref().unwrap().status());
    assert!(!receipt.health.healthy);
    assert_eq!(
        receipt.health.reason.as_deref(),
        Some("Renderer drain lease expired")
    );
}
#[test]
fn a_capture_nobody_drained_gives_way_once_its_lease_ran_out() {
    let mut worker = active();
    let approved = worker.approved.clone().unwrap();
    // Within its lease the renderer may still drain it, so nothing replaces it.
    assert!(worker.handle(Request::List).is_err());
    worker.session.as_mut().unwrap().lease = Instant::now() - Duration::from_secs(6);
    worker.tick();
    // Its audio waits for an acknowledgement that will never come.
    assert_eq!(worker.pulse.as_ref().unwrap().blocks.len(), 2);
    assert!(worker.handle(Request::List).is_ok());
    assert!(worker.session.is_none());
    // It failed, so its microphone has to be selected again.
    assert!(worker.approved.is_none());
    let current = worker.sources[0].selection_token.clone();
    assert_ne!(current, approved);
    worker
        .handle(Request::Select(current.clone(), true, false))
        .unwrap();
    worker
        .handle(Request::Begin(BeginRequest {
            session_id: 8,
            generation: 3,
            selection_token: current,
        }))
        .unwrap();
    // The one it replaced can't be drained any more.
    assert!(worker.handle(drain(0)).is_err());
}
#[test]
fn holes_moves_and_missing_stop_ack_are_never_healthy() {
    for reason in [
        "audio-hole",
        "source-moved",
        "server-overflow",
        "source-removed",
    ] {
        let status = Status {
            stopped: true,
            cork_ack: true,
            barrier_ack: true,
            error: Some(reason.into()),
            ..Status::default()
        };
        assert!(!session().receipt(&status).health.healthy);
    }
    assert!(
        !session()
            .receipt(&Status {
                stopped: true,
                ..Status::default()
            })
            .health
            .healthy
    );
}
#[test]
fn select_requires_acknowledgement_and_supported_exact_token() {
    let mut worker = Worker::<Fake>::new();
    worker.handle(Request::List).unwrap();
    assert!(worker
        .handle(Request::Select(source().selection_token, false, false))
        .is_err());
    assert!(worker
        .handle(Request::Select("browser-device-id".into(), true, false))
        .is_err());
    worker.sources[0].object_serial = None;
    assert!(worker
        .handle(Request::Select(source().selection_token, true, false))
        .is_err());
    assert!(worker.approved.is_none());
}
#[test]
fn startup_failure_closes_backend_and_revokes_selection() {
    let begin = |selection_token| {
        Request::Begin(BeginRequest {
            session_id: 1,
            generation: 0,
            selection_token,
        })
    };
    let mut worker = Worker::<Fake>::new();
    worker.handle(Request::List).unwrap();
    let old = source().selection_token;
    worker
        .handle(Request::Select(old.clone(), true, false))
        .unwrap();
    worker.pulse.as_mut().unwrap().fail_start = true;
    assert!(worker.handle(begin(old.clone())).is_err());
    assert!(worker.pulse.is_none());
    assert!(worker.approved.is_none());
    assert!(worker.session.is_none());
    // The closed connection's catalog can't grant its tokens again.
    assert!(worker.sources.is_empty());
    assert!(worker
        .handle(Request::Select(old.clone(), true, false))
        .is_err());
    assert!(worker.approved.is_none());
    worker.handle(Request::List).unwrap();
    let current = worker.sources[0].selection_token.clone();
    assert_ne!(current, old);
    worker
        .handle(Request::Select(current.clone(), true, false))
        .unwrap();
    worker.handle(begin(current)).unwrap();
    assert!(worker.session.is_some());
}
#[test]
fn startup_error_wins_over_an_expired_deadline_and_closes_the_backend() {
    let mut worker = Worker::<Fake>::new();
    worker.handle(Request::List).unwrap();
    worker
        .handle(Request::Select(source().selection_token, true, false))
        .unwrap();
    let backend = worker.pulse.as_mut().unwrap();
    backend.startup_delay = Duration::from_millis(5);
    backend.status.error = Some("source-removed".into());
    let result = worker.dispatch(
        Request::Begin(BeginRequest {
            session_id: 1,
            generation: 0,
            selection_token: source().selection_token,
        }),
        Instant::now() + Duration::from_millis(1),
    );
    assert_eq!(result.err().as_deref(), Some("source-removed"));
    assert!(worker.pulse.is_none());
    assert!(worker.approved.is_none());
    assert!(worker.session.is_none());
    assert!(worker.sources.is_empty());
}
#[test]
fn invalid_native_blocks_fail_before_pending_delivery() {
    let mut delivery = Delivery::default();
    let receipt = session().receipt(&Status::default());
    for blocks in [
        vec![block(2, 0)],
        vec![block(1, 1)],
        vec![Block {
            sequence: 1,
            frame_start: 0,
            bytes: vec![0; 3],
        }],
    ] {
        assert!(delivery.issue(&identity(), &blocks, &receipt).is_err());
        assert!(delivery.replay().is_none());
    }
}
#[test]
fn cap_receipt_is_explicit_and_does_not_synthesize_missing_frames() {
    let receipt = session().receipt(&Status {
        frames: MAX_FRAMES,
        blocks: 3000,
        stopped: true,
        cork_ack: true,
        barrier_ack: true,
        limit_reached: true,
        ..Status::default()
    });
    assert!(receipt.health.healthy);
    assert!(receipt.limit_reached);
    assert_eq!(receipt.produced_frames, MAX_FRAMES);
    assert_eq!(receipt.acknowledged_sequence, 0);
}

#[test]
fn renderer_reset_cancels_and_revokes_but_worker_can_enumerate_again() {
    let mut worker = active();
    worker.handle(Request::ResetRenderer).unwrap();
    assert!(worker.pulse.is_none());
    assert!(worker.session.is_none());
    assert!(worker.sources.is_empty());
    assert!(worker.approved.is_none());
    assert!(worker
        .handle(Request::Begin(BeginRequest {
            session_id: 8,
            generation: 0,
            selection_token: source().selection_token
        }))
        .is_err());
    worker.handle(Request::List).unwrap();
    assert_eq!(worker.sources.len(), 1);
    assert!(worker.approved.is_none());
}

#[test]
fn lost_old_begin_reply_cannot_cancel_newer_owner() {
    let mut worker = active();
    let mut stale = identity();
    stale.generation += 1;
    worker.abandon_begin(&stale);
    assert!(worker.session.is_some());
    worker.abandon_begin(&identity());
    assert!(worker.session.is_none());
    assert!(worker.pulse.as_ref().unwrap().cancelled);
}

#[test]
fn expired_queued_begin_does_not_start_and_late_ready_is_cancelled() {
    let mut worker = Worker::<Fake>::new();
    worker.handle(Request::List).unwrap();
    worker
        .handle(Request::Select(source().selection_token, true, false))
        .unwrap();
    let begin = || {
        Request::Begin(BeginRequest {
            session_id: 1,
            generation: 0,
            selection_token: source().selection_token,
        })
    };
    assert!(worker
        .dispatch(begin(), Instant::now() - Duration::from_secs(1))
        .is_err());
    assert_eq!(worker.pulse.as_ref().unwrap().begin_calls, 0);
    worker.pulse.as_mut().unwrap().startup_delay = Duration::from_millis(5);
    assert!(worker
        .dispatch(begin(), Instant::now() + Duration::from_millis(1))
        .is_err());
    assert!(worker.pulse.is_none());
    assert!(worker.session.is_none());
    assert!(worker.approved.is_none());
}

#[test]
fn delayed_pre_reset_selection_and_begin_cannot_use_new_catalog() {
    let mut worker = active();
    let stale = source().selection_token;
    worker.handle(Request::ResetRenderer).unwrap();
    worker.handle(Request::List).unwrap();
    let current = worker.sources[0].selection_token.clone();
    assert_ne!(stale, current);
    worker
        .handle(Request::Select(current.clone(), true, false))
        .unwrap();
    assert!(worker
        .handle(Request::Select(stale.clone(), true, false))
        .is_err());
    assert!(worker
        .handle(Request::Begin(BeginRequest {
            session_id: 7,
            generation: 2,
            selection_token: stale
        }))
        .is_err());
    assert_eq!(worker.approved.as_ref(), Some(&current));
    assert_eq!(worker.pulse.as_ref().unwrap().begin_calls, 0);
}
#[test]
fn healthy_cancel_retains_grant_but_interrupted_cancel_requires_reselection() {
    let mut worker = active();
    worker.handle(Request::Cancel(identity())).unwrap();
    assert_eq!(worker.approved.as_ref(), Some(&source().selection_token));
    worker
        .handle(Request::Begin(BeginRequest {
            session_id: 8,
            generation: 3,
            selection_token: source().selection_token,
        }))
        .unwrap();
    assert_eq!(worker.pulse.as_ref().unwrap().begin_calls, 1);
    let mut worker = active();
    worker.pulse.as_mut().unwrap().status.error = Some("source-removed".into());
    worker.handle(Request::Cancel(identity())).unwrap();
    assert!(worker.approved.is_none());
    assert!(worker.pulse.is_none());
}

#[test]
fn unhealthy_fully_delivered_release_revokes_native_grant() {
    for lease_failure in [false, true] {
        let mut worker = active();
        worker.handle(Request::Stop(identity())).unwrap();
        if lease_failure {
            worker.session.as_mut().unwrap().failure = Some("Renderer drain lease expired".into());
        } else {
            worker.pulse.as_mut().unwrap().status.error = Some("source-removed".into());
        }
        worker.handle(drain(0)).unwrap();
        worker.handle(drain(2)).unwrap();
        worker.release_complete().unwrap();
        assert!(worker.approved.is_none());
        assert!(worker
            .handle(Request::Begin(BeginRequest {
                session_id: 8,
                generation: 3,
                selection_token: source().selection_token
            }))
            .is_err());
    }
}
#[test]
fn cancelling_session_lease_failure_revokes_even_if_c_status_is_healthy() {
    let mut worker = active();
    worker.session.as_mut().unwrap().failure = Some("Renderer drain lease expired".into());
    assert!(worker.pulse.as_ref().unwrap().status.error.is_none());
    worker.handle(Request::Cancel(identity())).unwrap();
    assert!(worker.pulse.is_none());
    assert!(worker.approved.is_none());
}

/// An idle worker whose connection lists `explicit-source`, a headset and a
/// source without a PipeWire serial, and still names `explicit-source` as the
/// default.
fn idle_with_a_headset(new_connection_default: Result<&str, &str>) -> Worker<Fake> {
    let mut worker = active();
    worker.handle(Request::Cancel(identity())).unwrap();
    let mut headset = source();
    headset.index = 9;
    headset.name = "headset".into();
    headset.object_serial = Some("99".into());
    let mut unrecordable = source();
    unrecordable.index = 11;
    unrecordable.name = "no-serial".into();
    unrecordable.object_serial = None;
    let backend = worker.pulse.as_mut().unwrap();
    backend.catalog_sources = Some(vec![source(), headset, unrecordable]);
    backend.default_index = Some(4);
    backend.new_connection_default =
        Some(new_connection_default.map(Into::into).map_err(Into::into));
    worker
}
fn listed_default(worker: &mut Worker<Fake>) -> Option<String> {
    let Response::Sources(list) = worker.handle(Request::List).unwrap() else {
        panic!("catalog expected")
    };
    list.default_selection_token.map(|token| {
        let source = list.sources.iter().find(|s| s.selection_token == token);
        source.expect("the default is a listed source").name.clone()
    })
}

/// What a list says of the microphone the person chose: its name while the
/// list has it, and None in place of the name once it is gone.
fn listed_choice(worker: &mut Worker<Fake>) -> Option<Option<String>> {
    let Response::Sources(list) = worker.handle(Request::List).unwrap() else {
        panic!("catalog expected")
    };
    let token = list.chosen_selection_token?;
    let source = list.sources.iter().find(|s| s.selection_token == token);
    Some(source.map(|s| s.name.clone()))
}

/// A window that crashed is loaded again, and its new page knew nothing of the
/// microphone chosen in the old one: it recorded the system default.
#[test]
fn a_replaced_page_is_told_the_chosen_microphone_and_granted_nothing() {
    let sources = || {
        let mut headset = source();
        headset.index = 9;
        headset.name = "headset".into();
        headset.object_serial = Some("99".into());
        vec![source(), headset]
    };
    let connect = |worker: &mut Worker<Fake>, sources| {
        worker.pulse = Some(Fake {
            catalog_sources: Some(sources),
            ..Fake::default()
        });
        worker.epoch += 1;
        listed_choice(worker)
    };
    let mut worker = Worker::<Fake>::new();
    assert_eq!(connect(&mut worker, sources()), None);
    let headset = worker.sources[1].selection_token.clone();
    worker
        .handle(Request::Select(headset.clone(), true, true))
        .unwrap();
    worker.handle(Request::ResetRenderer).unwrap();
    assert_eq!(
        connect(&mut worker, sources()),
        Some(Some("headset".into()))
    );
    // Only the new page's own selection grants it, by this connection's token.
    assert!(worker.approved.is_none());
    assert!(worker.handle(Request::Select(headset, true, true)).is_err());
    let headset = worker.sources[1].selection_token.clone();
    worker.handle(Request::Select(headset, true, true)).unwrap();
    // Unplugged while the page loads, it is a choice that is gone.
    worker.handle(Request::ResetRenderer).unwrap();
    assert_eq!(connect(&mut worker, vec![source()]), Some(None));
    // The system default taken by a start is nobody's choice.
    let default = worker.sources[0].selection_token.clone();
    worker
        .handle(Request::Select(default, true, false))
        .unwrap();
    worker.handle(Request::ResetRenderer).unwrap();
    assert_eq!(connect(&mut worker, sources()), None);
}

/// PipeWire can leave a connection that lasts with the default of before a
/// change: the headset that became the default was never recorded.
#[test]
fn a_list_names_the_default_a_new_connection_reports_not_its_own() {
    let mut worker = idle_with_a_headset(Ok("headset"));
    assert_eq!(listed_default(&mut worker).as_deref(), Some("headset"));
}

#[test]
fn a_list_keeps_its_connections_default_where_no_other_connection_opens() {
    let mut worker = idle_with_a_headset(Err("server-connect-failed"));
    assert_eq!(
        listed_default(&mut worker).as_deref(),
        Some("explicit-source")
    );
    assert!(worker.pulse.is_some());
}

#[test]
fn a_default_that_cannot_be_recorded_is_no_default() {
    for name in ["", "unlisted", "no-serial"] {
        let mut worker = idle_with_a_headset(Ok(name));
        assert_eq!(listed_default(&mut worker), None, "{name:?}");
    }
}

#[test]
fn harmless_catalog_changes_preserve_exact_source_grant_and_next_begin() {
    let mut worker = active();
    worker.handle(Request::Cancel(identity())).unwrap();
    let approved = worker.approved.clone();
    let mut renamed_label = source();
    renamed_label.label = "Updated display label".into();
    let mut unrelated = source();
    unrelated.index = 9;
    unrelated.name = "other-source".into();
    unrelated.object_serial = Some("99".into());
    let backend = worker.pulse.as_mut().unwrap();
    backend.catalog_revision = 42;
    backend.catalog_sources = Some(vec![renamed_label, unrelated]);
    backend.default_index = Some(9);
    let Response::Sources(list) = worker.handle(Request::List).unwrap() else {
        panic!("catalog expected")
    };
    assert_eq!(worker.approved, approved);
    assert_ne!(list.default_selection_token, approved);
    worker.pulse.as_mut().unwrap().catalog_sources = Some(vec![source()]);
    worker.pulse.as_mut().unwrap().catalog_revision = 43;
    worker.handle(Request::List).unwrap();
    assert_eq!(worker.approved, approved);
    worker
        .handle(Request::Begin(BeginRequest {
            session_id: 8,
            generation: 2,
            selection_token: approved.unwrap(),
        }))
        .unwrap();
    assert_eq!(worker.pulse.as_ref().unwrap().begin_calls, 1);
}

#[test]
fn catalog_identity_changes_revoke_and_missing_serial_cannot_be_selected() {
    for field in 0..4 {
        let mut worker = active();
        worker.handle(Request::Cancel(identity())).unwrap();
        let old = worker.approved.clone().unwrap();
        let mut changed = source();
        match field {
            0 => changed.object_serial = Some("replacement".into()),
            1 => changed.name = "replacement".into(),
            2 => changed.index = 8,
            _ => changed.object_serial = None,
        }
        worker.pulse.as_mut().unwrap().catalog_sources = Some(vec![changed]);
        // Even without a catalog event revision, identity replacement must revoke.
        worker.handle(Request::List).unwrap();
        assert!(worker.approved.is_none());
        assert!(worker.handle(Request::Select(old, true, false)).is_err());
        if field == 3 {
            let token = worker.sources[0].selection_token.clone();
            assert!(worker.handle(Request::Select(token, true, false)).is_err());
        }
    }
}

#[test]
fn source_token_encoding_is_unambiguous_and_connection_scoped() {
    let token = pulse::source_token(1, 4, "a:b", Some("c"));
    assert_ne!(token, pulse::source_token(1, 4, "a", Some("b:c")));
    assert_ne!(token, pulse::source_token(2, 4, "a:b", Some("c")));
}

#[test]
fn retained_export_requires_exact_stopped_session_without_releasing_it() {
    let mut worker = active();
    worker.session.as_mut().unwrap().audit_requested = true;
    assert!(worker.handle(Request::VerifyStopped(identity())).is_err());
    worker.pulse.as_mut().unwrap().status.stopped = true;
    let mut stale = identity();
    stale.generation += 1;
    assert!(worker.handle(Request::VerifyStopped(stale)).is_err());
    worker.handle(Request::VerifyStopped(identity())).unwrap();
    assert!(worker.session.is_some());
    assert!(!worker.pulse.as_ref().unwrap().cancelled);
}

#[test]
fn audit_records_actual_partial_ack_rejection_without_accepting_or_dropping_pcm() {
    let mut worker = active();
    worker.session.as_mut().unwrap().audit = Some(audit::Audit::for_test());
    let first = bytes(worker.handle(drain(0)).unwrap());
    assert!(worker.handle(drain(1)).is_err());
    let replay = bytes(worker.handle(drain(0)).unwrap());
    assert_eq!(first, replay);
    assert_eq!(worker.pulse.as_ref().unwrap().acknowledged, 0);
    let events = worker
        .session
        .as_ref()
        .unwrap()
        .audit
        .as_ref()
        .unwrap()
        .test_events();
    assert_eq!(events[0]["kind"], "drain");
    assert_eq!(events[1]["kind"], "drainRejected");
    assert_eq!(events[1]["ackAccepted"], false);
    assert_eq!(events[2]["replay"], true);
    // Dropping an unterminated in-memory audit does not create filesystem artifacts.
    worker.session.as_mut().unwrap().audit = None;
}

#[test]
fn audit_distinguishes_accepted_ack_from_later_response_failure() {
    let mut worker = active();
    worker.session.as_mut().unwrap().audit = Some(audit::Audit::for_test());
    worker.handle(drain(0)).unwrap();
    worker.pulse.as_mut().unwrap().fail_blocks = true;
    assert!(worker.handle(drain(2)).is_err());
    assert_eq!(worker.pulse.as_ref().unwrap().acknowledged, 2);
    let events = worker
        .session
        .as_ref()
        .unwrap()
        .audit
        .as_ref()
        .unwrap()
        .test_events();
    assert_eq!(events[1]["kind"], "drainRejected");
    assert_eq!(events[1]["ackAccepted"], true);
    assert_eq!(events[1]["responseIssued"], false);
    assert_eq!(events[1]["acknowledgedAfter"], 2);
    worker.session.as_mut().unwrap().audit = None;
}

#[test]
#[ignore = "Explicit offline fixture export requires a dedicated XDG_STATE_HOME"]
fn export_actual_audit_fake_backend_bundle() {
    let root = std::env::var_os("VOCO_AUDIT_TEST_EXPORT_ROOT").expect("explicit export root");
    assert_eq!(std::env::var_os("XDG_STATE_HOME"), Some(root.clone()));
    assert!(std::path::Path::new(&root).is_absolute());
    let mut worker = active();
    let descriptor = CaptureDescriptor {
        identity: identity(),
        source: source(),
        format: "s16le",
        sample_rate: 44100,
        channels: 2,
        channel_map: ["front-left", "front-right"],
        frame_bytes: 4,
        max_frames: MAX_FRAMES,
    };
    let mut audit = audit::Audit::for_test();
    audit.descriptor(&descriptor);
    worker.session.as_mut().unwrap().audit = Some(audit);
    let first = bytes(worker.handle(drain(0)).unwrap());
    assert_eq!(first, bytes(worker.handle(drain(0)).unwrap()));
    worker.handle(Request::Stop(identity())).unwrap();
    // Keep this generated fixture synchronous; the actual manager still produces its final response.
    let mut audit = worker.session.as_mut().unwrap().audit.take().unwrap();
    let final_packet = bytes(worker.handle(drain(2)).unwrap());
    let request = DrainRequest {
        capture_id: identity().capture_id,
        session_id: 7,
        generation: 2,
        ack_through_sequence: 2,
    };
    audit.drain(&request, 0, 2, &final_packet, false);
    let receipt = worker
        .session
        .as_ref()
        .unwrap()
        .receipt(&worker.pulse.as_ref().unwrap().status());
    println!("NATIVE_AUDIT_FIXTURE_GUI_PID={}", std::process::id());
    let path = audit.test_export(&receipt).unwrap();
    println!("NATIVE_AUDIT_FIXTURE={}", path.display());
}

#[test]
fn retained_export_rejects_later_unaudited_stopped_capture() {
    let mut worker = active();
    worker.pulse.as_mut().unwrap().status.stopped = true;
    assert!(!worker.session.as_ref().unwrap().audit_requested);
    assert!(worker.handle(Request::VerifyStopped(identity())).is_err());
    assert!(worker.session.is_some());
}

#[test]
fn audited_orphan_and_renderer_reset_terminate_once_without_active_disk_work() {
    for reset in [false, true] {
        let mut worker = active();
        let (send, receive) = mpsc::sync_channel(1);
        let mut audit = audit::Audit::for_test();
        audit.observe_terminal(send);
        worker.session.as_mut().unwrap().audit = Some(audit);
        worker.session.as_mut().unwrap().audit_requested = true;
        worker.audit_attempted = true;
        let mut stale = identity();
        stale.generation += 1;
        worker.abandon_begin(&stale);
        assert!(receive.try_recv().is_err());
        assert!(!worker.pulse.as_ref().unwrap().cancelled);
        if reset {
            worker.handle(Request::ResetRenderer).unwrap();
            assert!(worker.pulse.is_none());
            assert_eq!(receive.try_recv().unwrap().0, "reset");
        } else {
            worker.abandon_begin(&identity());
            assert!(worker.pulse.as_ref().unwrap().cancelled);
            assert_eq!(receive.try_recv().unwrap().0, "cancel");
        }
        assert!(worker.session.is_none());
        assert!(worker.audit_attempted);
        assert!(receive.try_recv().is_err());
    }
}

#[test]
fn cancel_reset_and_shutdown_audit_the_receipt_from_before_cancel() {
    for (request, reason) in [
        (Request::Cancel(identity()), "cancel"),
        (Request::ResetRenderer, "reset"),
        (Request::Shutdown, "shutdown"),
    ] {
        let mut worker = active();
        let (send, receive) = mpsc::sync_channel(1);
        let mut audit = audit::Audit::for_test();
        audit.observe_terminal(send);
        worker.session.as_mut().unwrap().audit = Some(audit);
        worker.handle(request).unwrap();
        // Cancel zeroes the status, so only a receipt taken first keeps the counts.
        let (observed, receipt) = receive.try_recv().unwrap();
        let receipt = receipt.expect("receipt");
        assert_eq!(observed, reason);
        assert_eq!(receipt.state, "stopping");
        assert_eq!(receipt.produced_frames, 2);
        assert_eq!(receipt.last_sequence, 2);
    }
}

#[test]
fn delivered_stop_finishes_the_audit_once_as_complete() {
    let mut worker = active();
    let (send, receive) = mpsc::sync_channel(2);
    let mut audit = audit::Audit::for_test();
    audit.observe_terminal(send);
    worker.session.as_mut().unwrap().audit = Some(audit);
    worker.handle(Request::Stop(identity())).unwrap();
    worker.handle(drain(0)).unwrap();
    assert!(receive.try_recv().is_err());
    worker.handle(drain(2)).unwrap();
    assert_eq!(receive.try_recv().unwrap().0, "complete");
    worker.release_complete().unwrap();
    assert!(worker.session.is_none());
    assert!(receive.try_recv().is_err());
}

/// Every look for a command until one sent after a while arrives, the last
/// being the one that found it.
fn looks_until_a_command(worker: &mut Worker<Fake>) -> usize {
    let (commands, incoming) = mpsc::sync_channel(1);
    let wake = Wake::new().unwrap();
    let woken = wake.0.clone();
    let sender = thread::spawn(move || {
        thread::sleep(Duration::from_millis(600));
        let (reply, _) = mpsc::sync_channel(1);
        commands
            .send(Envelope {
                deadline: Instant::now() + CALL_TIMEOUT,
                request: Request::List,
                reply,
            })
            .unwrap();
        wake.wake();
        thread::sleep(Duration::from_millis(100));
        // Dropping both is how a service that went away ends its worker.
        drop((commands, wake));
    });
    let mut looks = 0;
    loop {
        worker.tick();
        looks += 1;
        match worker.next_command(&incoming, &woken) {
            Ok(envelope) => {
                assert!(matches!(envelope.request, Request::List));
                break;
            }
            Err(error) => assert!(matches!(error, mpsc::RecvTimeoutError::Timeout)),
        }
    }
    loop {
        worker.tick();
        match worker.next_command(&incoming, &woken) {
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Ok(_) => panic!("No second command was sent"),
        }
    }
    sender.join().unwrap();
    looks
}

#[test]
fn an_idle_worker_wakes_only_for_a_command() {
    assert_eq!(looks_until_a_command(&mut Worker::new()), 1, "no backend");
    let mut worker = active();
    worker.session = None;
    assert!(looks_until_a_command(&mut worker) <= 2, "no session");
    let mut worker = active();
    worker.handle(Request::Stop(identity())).unwrap();
    worker.handle(drain(0)).unwrap();
    worker.handle(drain(2)).unwrap();
    assert!(looks_until_a_command(&mut worker) <= 2, "stopped and read");
}

#[test]
fn a_live_session_is_checked_often_and_when_its_lease_ends() {
    assert_eq!(Worker::<Fake>::new().wait_limit(), None, "no backend");
    let mut worker = active();
    assert_eq!(worker.wait_limit(), Some(LIVE_CHECK), "live capture");
    worker.handle(drain(0)).unwrap();
    worker.pulse.as_mut().unwrap().stop();
    assert_eq!(worker.wait_limit(), Some(LIVE_CHECK), "blocks to deliver");
    worker.session.as_mut().unwrap().lease = Instant::now() - (LEASE - LIVE_CHECK / 2);
    assert!(
        worker.wait_limit().unwrap() <= LIVE_CHECK / 2,
        "the lease ends first"
    );
    worker.session.as_mut().unwrap().lease = Instant::now() - LEASE;
    worker.tick();
    assert!(worker.session.as_ref().unwrap().failure.is_some());
    assert_eq!(worker.wait_limit(), None, "abandoned and stopped");
}

/// A worker and the far end of its channel, whose commands are sent and woken
/// as the service does.
struct Asked {
    worker: Worker<Fake>,
    commands: SyncSender<Envelope>,
    incoming: Receiver<Envelope>,
    wake: Wake,
}
impl Asked {
    /// Recording, with everything before `frames` read.
    fn recording(frames: u64) -> Self {
        let (commands, incoming) = mpsc::sync_channel(8);
        let mut asked = Self {
            worker: active(),
            commands,
            incoming,
            wake: Wake::new().unwrap(),
        };
        let pulse = asked.worker.pulse.as_mut().unwrap();
        pulse.blocks.clear();
        pulse.status.blocks = 0;
        pulse.status.frames = 0;
        asked.hears(frames);
        asked
    }
    fn hears(&mut self, frames: u64) {
        let pulse = self.worker.pulse.as_mut().unwrap();
        pulse.status.blocks += 1;
        pulse.blocks.push(Block {
            sequence: pulse.status.blocks,
            frame_start: pulse.status.frames,
            bytes: vec![1; frames as usize * 4],
        });
        pulse.status.frames += frames;
        // The sound server's news ends a wait as a command does. A slow
        // machine doesn't make a held drain's wait pass here.
        self.wake.wake();
        if let Some(held) = self.worker.held.as_mut() {
            held.asked = Instant::now();
        }
    }
    fn ask(&self, request: Request) -> Receiver<Result<Response, String>> {
        let (reply, answer) = mpsc::sync_channel(1);
        self.commands
            .send(Envelope {
                deadline: Instant::now() + CALL_TIMEOUT,
                request,
                reply,
            })
            .unwrap();
        self.wake.wake();
        answer
    }
    fn step(&mut self) {
        let woken = self.wake.0.clone();
        assert!(self.worker.step(&self.incoming, &woken));
    }
}
fn blocks_of(packet: &[u8]) -> Vec<u64> {
    let size = u32::from_le_bytes(packet[..4].try_into().unwrap()) as usize;
    let header: serde_json::Value = serde_json::from_slice(&packet[4..4 + size]).unwrap();
    header["blocks"]
        .as_array()
        .unwrap()
        .iter()
        .map(|block| block["sequence"].as_u64().unwrap())
        .collect()
}
fn answered(answer: &Receiver<Result<Response, String>>) -> Option<Vec<u64>> {
    let response = answer.try_recv().ok()?;
    Some(blocks_of(&bytes(response.unwrap())))
}

#[test]
fn a_drain_waits_for_fifty_milliseconds_of_audio() {
    let mut asked = Asked::recording(441);
    let first = asked.ask(drain(0));
    asked.step();
    assert!(answered(&first).is_none(), "10 ms are not worth an answer");
    for _ in 0..3 {
        asked.hears(441);
        asked.step();
        assert!(answered(&first).is_none());
    }
    asked.hears(441);
    asked.step();
    assert_eq!(answered(&first), Some(vec![1, 2, 3, 4, 5]));
    // Nothing is worth a second one until the next 50 ms end, by the count of
    // the recording: a late answer doesn't move the ones after it.
    asked.hears(882);
    let second = asked.ask(drain(5));
    asked.step();
    asked.step();
    assert!(answered(&second).is_none());
    asked.hears(1323);
    asked.step();
    assert_eq!(answered(&second), Some(vec![6, 7]));
    // What was read late is answered at once.
    asked.hears(2205);
    let third = asked.ask(drain(7));
    asked.step();
    assert_eq!(answered(&third), Some(vec![8]));
}

#[test]
fn a_held_drain_is_answered_when_the_microphone_gives_nothing() {
    let mut asked = Asked::recording(441);
    let answer = asked.ask(drain(0));
    let started = Instant::now();
    let mut looks = 0;
    while answered(&answer).is_none() {
        asked.step();
        looks += 1;
    }
    assert!(started.elapsed() >= BATCH_WAIT, "{looks} looks");
    assert!(looks <= 5, "{looks} looks");
}

#[test]
fn what_ends_fails_or_repeats_is_told_without_a_wait() {
    // Stop, as any other command, comes after the drain it found held.
    let mut asked = Asked::recording(441);
    let held = asked.ask(drain(0));
    asked.step();
    let stop = asked.ask(Request::Stop(identity()));
    asked.step();
    assert_eq!(answered(&held), Some(vec![1]));
    assert!(matches!(stop.try_recv(), Ok(Ok(Response::Receipt(_)))));
    let rest = asked.ask(drain(1));
    asked.step();
    assert_eq!(answered(&rest), Some(vec![]), "a stopped capture");
    // A failure of the sound server, a lease that ran out and the limit.
    for end in [0, 1, 2] {
        let mut asked = Asked::recording(441);
        let held = asked.ask(drain(0));
        asked.step();
        assert!(answered(&held).is_none());
        let pulse = asked.worker.pulse.as_mut().unwrap();
        match end {
            0 => pulse.status.error = Some("source-removed".into()),
            1 => asked.worker.session.as_mut().unwrap().lease = Instant::now() - LEASE,
            _ => pulse.status.limit_reached = true,
        }
        asked.step();
        assert_eq!(answered(&held), Some(vec![1]));
    }
    // An answer that was lost is repeated.
    let mut asked = Asked::recording(2205);
    for _ in 0..2 {
        let answer = asked.ask(drain(0));
        asked.step();
        assert_eq!(answered(&answer), Some(vec![1]));
    }
    // A stale identity and an ACK of nothing are refused.
    let mut stale = match drain(0) {
        Request::Drain(request) => request,
        _ => unreachable!(),
    };
    stale.generation += 1;
    for refused in [Request::Drain(stale), drain(9)] {
        let answer = asked.ask(refused);
        asked.step();
        assert!(matches!(answer.try_recv(), Ok(Err(_))));
    }
}

#[test]
fn a_held_drain_keeps_the_lease_from_when_it_was_asked() {
    let mut asked = Asked::recording(441);
    asked.worker.session.as_mut().unwrap().lease = Instant::now() - (LEASE - LIVE_CHECK / 4);
    let held = asked.ask(drain(0));
    asked.step();
    let renewed = asked.worker.session.as_ref().unwrap().lease;
    assert!(renewed.elapsed() < LEASE / 2, "the page is there");
    thread::sleep(BATCH_WAIT);
    asked.step();
    assert!(answered(&held).is_some());
    assert_eq!(asked.worker.session.as_ref().unwrap().lease, renewed);
}
