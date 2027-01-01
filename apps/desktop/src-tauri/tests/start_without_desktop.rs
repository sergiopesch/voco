//! `voco` started where there is no desktop: in an SSH login, on a text console
//! or by a unit without the desktop's variables. GTK found no display there and
//! the Tauri library panicked.
#![cfg(target_os = "linux")]
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::os::unix::io::AsRawFd;
use std::path::PathBuf;
use std::process::{Child, Command, Output, Stdio};
use std::time::{Duration, Instant};

const SENTENCE: &str = "VOCO could not start: VOCO can't find a desktop session. Open VOCO from your desktop, not from a text console or over SSH.";

/// A login's own folders, with no session bus and no display in them.
struct Login(PathBuf);

impl Login {
    fn new(test: &str) -> Self {
        // Short, since a socket's path may hold 107 bytes.
        let root = std::env::temp_dir().join(format!("voco-{test}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&root);
        std::fs::DirBuilder::new()
            .mode(0o700)
            .create(&root)
            .unwrap();
        // The notification: this one fails, as with no service to show it.
        let notify = root.join("notify-send");
        std::fs::write(&notify, "#!/bin/sh\necho \"$@\"\necho 'no service' >&2\n").unwrap();
        std::fs::set_permissions(&notify, std::fs::Permissions::from_mode(0o700)).unwrap();
        Self(root)
    }

    fn voco(&self, variables: &[(&str, &str)]) -> Output {
        ended(self.start(variables), || ())
    }

    fn start(&self, variables: &[(&str, &str)]) -> Child {
        Command::new(env!("CARGO_BIN_EXE_voco"))
            .env_clear()
            .env("PATH", &self.0)
            .env("HOME", &self.0)
            .env("XDG_RUNTIME_DIR", &self.0)
            .envs(variables.iter().copied())
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap()
    }
}

/// What the program said, with `meanwhile` run until it ended.
fn ended(mut child: Child, mut meanwhile: impl FnMut()) -> Output {
    let deadline = Instant::now() + Duration::from_secs(20);
    while child.try_wait().unwrap().is_none() {
        if Instant::now() > deadline {
            child.kill().unwrap();
            panic!("voco ran on: {:?}", child.wait_with_output().unwrap());
        }
        meanwhile();
        std::thread::sleep(Duration::from_millis(10));
    }
    child.wait_with_output().unwrap()
}

/// A stand-in for an X server, and the `DISPLAY` that reaches it.
fn x11_server() -> (std::net::TcpListener, String) {
    let (listener, display) = (6100..7000)
        .find_map(|port| {
            let listener = std::net::TcpListener::bind(("127.0.0.1", port)).ok()?;
            Some((listener, format!("127.0.0.1:{}", port - 6000)))
        })
        .unwrap();
    listener.set_nonblocking(true).unwrap();
    (listener, display)
}

impl Drop for Login {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[test]
fn a_start_without_a_desktop_says_so_and_starts_nothing() {
    let login = Login::new("bare");
    for variables in [
        // An SSH login or a text console, and a unit without variables.
        &[("XDG_SESSION_TYPE", "tty")][..],
        &[],
        // A display that isn't there or doesn't let VOCO in.
        &[("XDG_SESSION_TYPE", "x11"), ("DISPLAY", ":65535")],
        &[("WAYLAND_DISPLAY", "wayland-gone")],
        &[("XDG_SESSION_TYPE", "wayland")],
    ] {
        let output = login.voco(variables);
        let said = String::from_utf8_lossy(&output.stderr);
        assert_eq!(output.status.code(), Some(1), "{variables:?}: {said}");
        assert_eq!(said.trim_end(), SENTENCE, "{variables:?}");
        // Whoever started VOCO without a terminal reads it on the desktop.
        let notified = String::from_utf8_lossy(&output.stdout);
        assert!(notified.contains("VOCO can't find a desktop session."));
        // The next start finds no lock and no recovery journal of this one.
        assert!(!login.0.join(".local").exists());
    }
}

#[test]
fn a_login_without_a_desktop_leaves_the_one_on_the_default_socket_alone() {
    // The person's Wayland desktop at the computer, which GTK would take.
    let login = Login::new("default");
    let wayland = std::os::unix::net::UnixListener::bind(login.0.join("wayland-0")).unwrap();
    wayland.set_nonblocking(true).unwrap();
    for variables in [&[("XDG_SESSION_TYPE", "tty")][..], &[]] {
        let mut asked = false;
        let output = ended(login.start(variables), || asked |= wayland.accept().is_ok());
        let said = String::from_utf8_lossy(&output.stderr);
        assert_eq!(output.status.code(), Some(1), "{variables:?}: {said}");
        assert_eq!(said.trim_end(), SENTENCE, "{variables:?}");
        assert!(!asked, "{variables:?}");
    }
}

#[test]
fn a_running_voco_is_reached_without_a_desktop() {
    let login = Login::new("hand");
    let runtime = login.0.join("voco");
    std::fs::DirBuilder::new()
        .mode(0o700)
        .create(&runtime)
        .unwrap();
    // The VOCO that runs on the desktop holds the lock and hears launches.
    let lock = std::fs::File::create(runtime.join("instance.lock")).unwrap();
    lock.set_permissions(std::fs::Permissions::from_mode(0o600))
        .unwrap();
    // SAFETY: the descriptor is open for the whole call.
    assert_eq!(
        unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) },
        0
    );
    let socket = login.0.join("voco-activate.sock");
    let listener = std::os::unix::net::UnixListener::bind(&socket).unwrap();
    std::fs::set_permissions(&socket, std::fs::Permissions::from_mode(0o600)).unwrap();
    listener.set_nonblocking(true).unwrap();
    let mut asked = 0;
    // It closes the connection once it has taken the request, and the second
    // start waits for that.
    let voco = login.start(&[("XDG_SESSION_TYPE", "tty")]);
    let output = ended(voco, || asked += u32::from(listener.accept().is_ok()));
    let said = String::from_utf8_lossy(&output.stderr);
    assert_eq!((output.status.code(), said.as_ref()), (Some(0), ""));
    assert_eq!(asked, 1);
}

#[test]
fn an_x11_desktop_is_asked_before_a_wayland_one_on_the_default_socket() {
    // An X11 desktop over VNC or RDP, beside the person's Wayland desktop at
    // the computer. Neither of these two lets VOCO in, so it asks both.
    let login = Login::new("beside");
    let wayland = std::os::unix::net::UnixListener::bind(login.0.join("wayland-0")).unwrap();
    wayland.set_nonblocking(true).unwrap();
    let (x11, display) = x11_server();
    for session in ["x11", "tty"] {
        let mut asked = Vec::new();
        let voco = login.start(&[("XDG_SESSION_TYPE", session), ("DISPLAY", &display)]);
        let output = ended(voco, || {
            // GTK waits for each before it tries the next, so none is missed.
            if x11.accept().is_ok() {
                asked.push("x11");
            }
            if wayland.accept().is_ok() {
                asked.push("wayland");
            }
        });
        assert_eq!(asked.first(), Some(&"x11"), "{session}: {asked:?}");
        assert_eq!(output.status.code(), Some(1), "{session}");
    }
}

#[test]
fn an_exit_asked_for_while_gtk_starts_is_an_orderly_one() {
    // A thread that starts before the signals are blocked, as one of a GTK
    // module, takes the signal itself: VOCO died without its cleanup.
    let login = Login::new("term");
    let (x11, display) = x11_server();
    for signal in [libc::SIGTERM, libc::SIGINT] {
        let voco = login.start(&[("XDG_SESSION_TYPE", "x11"), ("DISPLAY", &display)]);
        let pid = voco.id() as i32;
        // GTK waits for this server's answer, which never comes.
        let mut held = None;
        let output = ended(voco, || {
            if let (None, Ok((client, _))) = (&held, x11.accept()) {
                held = Some(client);
                // SAFETY: the child hasn't been waited for, so its ID is its own.
                assert_eq!(unsafe { libc::kill(pid, signal) }, 0);
            }
        });
        assert_eq!(output.status.code(), Some(128 + signal), "{output:?}");
    }
}
