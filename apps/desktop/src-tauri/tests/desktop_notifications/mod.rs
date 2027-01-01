use super::*;
use std::io::{BufRead, BufReader};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{mpsc, Arc};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

// Every fixture owns a private bus, which can't start the notification program
// installed on this machine. Tests never send to the user's desktop or mutate
// the process-wide session bus environment, even under parallel cargo test.
struct Fixture {
    daemon: Child,
    address: String,
    observer: gio::DBusConnection,
    last_sender: Arc<Mutex<String>>,
    calls: Arc<AtomicU32>,
    main_loop: glib::MainLoop,
    thread: Option<JoinHandle<()>>,
}

fn connect(address: &str) -> gio::DBusConnection {
    gio::DBusConnection::for_address_sync(
        address,
        gio::DBusConnectionFlags::AUTHENTICATION_CLIENT
            | gio::DBusConnectionFlags::MESSAGE_BUS_CONNECTION,
        None,
        gio::Cancellable::NONE,
    )
    .unwrap()
}

fn ask_bus(connection: &gio::DBusConnection, method: &str, about: glib::Variant) -> glib::Variant {
    connection
        .call_sync(
            Some("org.freedesktop.DBus"),
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            method,
            Some(&about),
            None,
            gio::DBusCallFlags::NONE,
            1_000,
            gio::Cancellable::NONE,
        )
        .unwrap()
}

impl Fixture {
    fn new() -> Self {
        Self::start(true)
    }

    fn start(served: bool) -> Self {
        let mut daemon = Command::new("dbus-daemon")
            .args(["--nofork", "--print-address=1", "--config-file"])
            .arg(concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/tests/desktop_notifications/bus.conf"
            ))
            .stdout(Stdio::piped())
            .spawn()
            .expect("private notification fixture needs dbus-daemon");
        let output = daemon.stdout.take().unwrap();
        let (address_tx, address_rx) = mpsc::channel();
        std::thread::spawn(move || {
            let mut address = String::new();
            BufReader::new(output).read_line(&mut address).unwrap();
            let _ = address_tx.send(address.trim().to_owned());
        });
        let address = match address_rx.recv_timeout(Duration::from_secs(5)) {
            Ok(address) if !address.is_empty() => address,
            _ => {
                let _ = daemon.kill();
                let _ = daemon.wait();
                panic!("private notification bus did not start");
            }
        };
        let observer = connect(&address);
        let last_sender = Arc::new(Mutex::new(String::new()));
        let calls = Arc::new(AtomicU32::new(0));
        let context = glib::MainContext::new();
        let main_loop = glib::MainLoop::new(Some(&context), false);
        let mut fixture = Self {
            daemon,
            address,
            observer,
            last_sender,
            calls,
            main_loop,
            thread: None,
        };
        let address = fixture.address.clone();
        let last_sender = fixture.last_sender.clone();
        let calls = fixture.calls.clone();
        let main_loop = fixture.main_loop.clone();
        let (ready_tx, ready_rx) = mpsc::channel();
        fixture.thread = Some(std::thread::spawn(move || {
            context
                .with_thread_default(|| {
                    let connection = connect(&address);
                    if served {
                        ask_bus(&connection, "RequestName", (SERVICE, 0u32).to_variant());
                    }
                    let info = gio::DBusNodeInfo::for_xml(
                        r#"
                    <node><interface name="org.freedesktop.Notifications">
                      <method name="Notify">
                        <arg type="s" direction="in"/><arg type="u" direction="in"/>
                        <arg type="s" direction="in"/><arg type="s" direction="in"/>
                        <arg type="s" direction="in"/><arg type="as" direction="in"/>
                        <arg type="a{sv}" direction="in"/><arg type="i" direction="in"/>
                        <arg type="u" direction="out"/>
                      </method>
                    </interface></node>"#,
                    )
                    .unwrap()
                    .lookup_interface(SERVICE)
                    .unwrap();
                    let registration = connection
                        .register_object(
                            PATH,
                            &info,
                            move |_, sender, _, _, _, parameters, invocation| {
                                let count = calls.fetch_add(1, Ordering::SeqCst) + 1;
                                *last_sender.lock().unwrap() = sender.to_owned();
                                assert_eq!(parameters.type_().as_str(), "(susssasa{sv}i)");
                                assert_eq!(parameters.child_get::<String>(0), "VOCO");
                                assert_eq!(parameters.child_get::<u32>(1), 0);
                                assert_eq!(parameters.child_get::<String>(2), "voco");
                                assert!(parameters.child_get::<Vec<String>>(5).is_empty());
                                let hints =
                                    parameters.child_get::<HashMap<String, glib::Variant>>(6);
                                assert_eq!(
                                    hints["desktop-entry"].get::<String>().as_deref(),
                                    Some("VOCO")
                                );
                                assert_eq!(hints["urgency"].get::<u8>(), Some(1));
                                assert_eq!(parameters.child_get::<i32>(7), -1);
                                match parameters.child_get::<String>(3).as_str() {
                                    "reject" => invocation.return_dbus_error(
                                        "org.freedesktop.DBus.Error.Failed",
                                        "private server detail",
                                    ),
                                    "invalid" => {
                                        invocation.return_value(Some(&(0u32,).to_variant()))
                                    }
                                    "timeout" => {
                                        // Reply after the client's production deadline.
                                        std::thread::sleep(Duration::from_millis(3_500));
                                        invocation.return_value(Some(&(count,).to_variant()));
                                    }
                                    _ => invocation.return_value(Some(&(count,).to_variant())),
                                }
                            },
                            |_, _, _, _, _| false.to_variant(),
                            |_, _, _, _, _, _| false,
                        )
                        .unwrap();
                    let _ = ready_tx.send(());
                    main_loop.run();
                    connection.unregister_object(registration).unwrap();
                    connection.close_sync(gio::Cancellable::NONE).unwrap();
                })
                .unwrap();
        }));
        ready_rx.recv_timeout(Duration::from_secs(5)).unwrap();
        fixture
    }

    fn send(&self, client: &Notifications, summary: &str) -> Result<(), NotificationError> {
        client.send_with(summary, "Synthetic notification", || {
            Ok(connect(&self.address))
        })
    }

    fn sender_alive(&self, sender: &str) -> bool {
        ask_bus(&self.observer, "NameHasOwner", (sender,).to_variant())
            .get::<(bool,)>()
            .unwrap()
            .0
    }

    // The bus daemon notices a closed connection asynchronously, so a name can
    // briefly outlive close_sync from another connection's point of view.
    fn sender_released(&self, sender: &str) -> bool {
        let deadline = Instant::now() + Duration::from_secs(2);
        while self.sender_alive(sender) {
            if Instant::now() >= deadline {
                return false;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        true
    }

    fn sender(&self) -> String {
        self.last_sender.lock().unwrap().clone()
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        self.main_loop.quit();
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
        let _ = self.observer.close_sync(gio::Cancellable::NONE);
        let _ = self.daemon.kill();
        let _ = self.daemon.wait();
    }
}

#[test]
fn retains_sender_between_notifications_and_reconnects_only_after_disconnect() {
    let fixture = Fixture::new();
    let client = Notifications(Mutex::new(None));
    fixture.send(&client, "first").unwrap();
    let first_sender = fixture.sender();
    assert!(
        fixture.sender_alive(&first_sender),
        "sender must outlive Notify"
    );
    client
        .send_with("second", "Synthetic notification", || {
            panic!("must reuse sender")
        })
        .unwrap();
    assert_eq!(fixture.sender(), first_sender);
    assert!(fixture.sender_alive(&first_sender));

    client
        .0
        .lock()
        .unwrap()
        .as_ref()
        .unwrap()
        .close_sync(gio::Cancellable::NONE)
        .unwrap();
    assert!(
        fixture.sender_released(&first_sender),
        "closed sender must leave the bus"
    );
    fixture.send(&client, "after disconnect").unwrap();
    assert_ne!(fixture.sender(), first_sender);
    assert!(fixture.sender_alive(&fixture.sender()));
    assert_eq!(fixture.calls.load(Ordering::SeqCst), 3);
}

#[test]
fn failures_are_finite_do_not_retry_and_do_not_poison_next_request() {
    let fixture = Fixture::new();
    let client = Notifications(Mutex::new(None));
    assert_eq!(
        fixture.send(&client, "reject"),
        Err(NotificationError::RequestFailed)
    );
    assert_eq!(fixture.calls.load(Ordering::SeqCst), 1);
    assert_eq!(
        fixture.send(&client, "invalid"),
        Err(NotificationError::InvalidReply)
    );
    assert_eq!(fixture.calls.load(Ordering::SeqCst), 2);
    let started = Instant::now();
    assert_eq!(
        fixture.send(&client, "timeout"),
        Err(NotificationError::RequestFailed)
    );
    assert!(started.elapsed() < Duration::from_secs(5));
    assert_eq!(fixture.calls.load(Ordering::SeqCst), 3);
    fixture.send(&client, "next").unwrap();
    assert_eq!(fixture.calls.load(Ordering::SeqCst), 4);
    assert_eq!(
        NotificationError::RequestFailed.event(),
        "desktop_notification_request_failed"
    );
}

#[test]
fn unavailable_connection_returns_a_fixed_error() {
    let client = Notifications(Mutex::new(None));
    let result = client.send_with("Synthetic", "Synthetic", || {
        Err(glib::Error::new(
            gio::IOErrorEnum::Failed,
            "private connection detail",
        ))
    });
    assert_eq!(result, Err(NotificationError::ConnectionUnavailable));
}

#[test]
fn a_notice_that_must_not_be_lost_waits_for_the_service_and_is_sent_once() {
    let fixture = Fixture::start(false);
    let client = connect(&fixture.address);
    let sent = Arc::new(AtomicU32::new(0));
    let context = glib::MainContext::new();
    let sent_after = |wait: Duration, enough: u32| {
        let deadline = Instant::now() + wait;
        while sent.load(Ordering::SeqCst) < enough && Instant::now() < deadline {
            context.iteration(false);
            std::thread::sleep(Duration::from_millis(5));
        }
        sent.load(Ordering::SeqCst)
    };
    context
        .with_thread_default(|| {
            let count = sent.clone();
            when_served_on(&client, move || {
                count.fetch_add(1, Ordering::SeqCst);
            });
            // VOCO is up before the notification service, as early in a login.
            assert_eq!(sent_after(Duration::from_millis(300), 1), 0);
            ask_bus(
                &fixture.observer,
                "RequestName",
                (SERVICE, 0u32).to_variant(),
            );
            assert_eq!(sent_after(Duration::from_secs(5), 1), 1);
            // A service that restarts gets no second one.
            ask_bus(&fixture.observer, "ReleaseName", (SERVICE,).to_variant());
            ask_bus(
                &fixture.observer,
                "RequestName",
                (SERVICE, 0u32).to_variant(),
            );
            assert_eq!(sent_after(Duration::from_millis(300), 2), 1);
        })
        .unwrap();
}

/// The next test's child: the window's own commands, on that test's private bus.
#[test]
fn unserved_window_child() {
    let Some(root) = std::env::var_os("VOCO_UNSERVED_NOTICE_FIXTURE") else {
        return;
    };
    use crate::crash_recovery::{
        begin_crash_journal, dismiss_crash_recovery, initialize, list_crash_recovery,
        renderer_restarted, update_crash_journal,
    };
    use tauri::async_runtime::block_on;
    let show = |title: &str, lasts| {
        let shown = crate::show_notification(title.into(), "Synthetic notification".into(), lasts);
        assert_eq!(
            block_on(shown),
            Err("desktop_notification_request_failed".into())
        );
    };
    // The window keeps what it says of a dictation, and VOCO the rest.
    show("Of a dictation", false);
    show("Lasting", true);
    show("Another", true);
    show("Lasting", true);
    crate::send_notification("From VOCO", "Synthetic notification");
    let started = Instant::now();
    while crate::UNSHOWN_NOTICES.lock().unwrap().len() < 3 {
        assert!(started.elapsed() < Duration::from_secs(5));
        std::thread::sleep(Duration::from_millis(5));
    }
    let waiting = || crate::notices_that_hold(|_| true);
    let three = [
        "Another. Synthetic notification",
        "Lasting. Synthetic notification",
        "From VOCO. Synthetic notification",
    ];
    assert_eq!(waiting(), three);
    // A popover that closed too soon to be read hasn't said them.
    assert_eq!(waiting(), three);
    crate::forget_unshown_notices(three[..2].iter().map(|one| one.to_string()).collect());
    assert_eq!(waiting(), three[2..]);
    crate::forget_unshown_notices(waiting());
    assert!(waiting().is_empty(), "said twice");
    // A shortcut that reaches VOCO by now: the popover names what still holds.
    for title in [crate::SHORTCUT_UNREACHABLE, "Lasting"] {
        show(title, true);
    }
    assert_eq!(
        crate::notices_that_hold(|title| title != crate::SHORTCUT_UNREACHABLE),
        ["Lasting. Synthetic notification"]
    );
    assert_eq!(
        waiting(),
        ["Lasting. Synthetic notification"],
        "said after it was mended"
    );
    crate::forget_unshown_notices(waiting());

    // A dictation that VOCO ended in the middle of moves to Review.
    let id = "00000000-0000-4000-8000-000000000001";
    initialize(root.as_ref(), None).unwrap();
    block_on(begin_crash_journal(id.into(), 0)).unwrap();
    block_on(update_crash_journal(id.into(), 0, 1, "Cut short".into())).unwrap();
    renderer_restarted(1).unwrap();
    crate::announce_review();
    let (title, body) = crate::SAVED_IN_REVIEW;
    assert_eq!(waiting(), [format!("{title}. {body}")]);
    crate::forget_unshown_notices(waiting());
    assert!(
        !crate::forget_unshown_notice(title),
        "a service says it too"
    );
    // Found in the tray's menu and discarded before the popover opened.
    crate::keep_unshown_notice(title, body);
    crate::keep_unshown_notice(
        "Dictation interrupted",
        crate::window_restarted_notice(true),
    );
    for entry in block_on(list_crash_recovery()).unwrap() {
        block_on(dismiss_crash_recovery(entry.id)).unwrap();
    }
    assert!(waiting().is_empty());
}

#[test]
fn the_window_hears_that_no_service_shows_its_notice() {
    let fixture = Fixture::start(false);
    let root = std::env::temp_dir().join(format!("voco-unserved-{}", std::process::id()));
    let child = Command::new(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "desktop_notifications::tests::unserved_window_child",
        ])
        .env("VOCO_UNSERVED_NOTICE_FIXTURE", &root)
        .env("DBUS_SESSION_BUS_ADDRESS", &fixture.address)
        .stdout(Stdio::null())
        .status();
    let _ = std::fs::remove_dir_all(root);
    assert!(child.unwrap().success(), "the window heard nothing");
}
