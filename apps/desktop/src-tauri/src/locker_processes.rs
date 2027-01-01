//! Screen lockers that tell nobody they lock: no logind hint and no name on a
//! bus. Each runs only while it covers the screen, so VOCO knows them by their
//! process.
use std::fs;
use std::io::Read;
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::time::{Duration, Instant};

use x11rb::protocol::res::{ClientIdMask, ClientIdSpec, ConnectionExt as _};

/// The names the kernel gives these lockers' processes, as `/proc/PID/comm`
/// holds them, at most 15 bytes: swaylock, hyprlock, gtklock and waylock on
/// Wayland; i3lock, slock, xsecurelock, xtrlock and xlock on X11; physlock on
/// the console; and of xscreensaver its `xscreensaver-gfx`, which runs while
/// it blanks or locks, and `xscreensaver-auth`, its password dialog. Each
/// exists only while its locker covers the screen. Never a program that also
/// runs while the screen is free, such as `xscreensaver` itself, `swayidle`
/// or `light-locker`.
pub const LOCKERS: [&str; 12] = [
    "swaylock",
    "hyprlock",
    "gtklock",
    "waylock",
    "i3lock",
    "slock",
    "xsecurelock",
    "xtrlock",
    "physlock",
    "xlock",
    "xscreensaver-gf",
    "xscreensaver-au",
];

/// A look this young answers the next question too: a paste asks before its
/// copy and again before its keys.
pub const LOOK_AGE: Duration = Duration::from_millis(100);

/// The kernel's longest `comm`, 15 bytes, and its newline.
const COMM_BYTES: usize = 16;

/// The user every supported distribution calls nobody. slock drops to it once
/// it has read the password, except as Debian and Ubuntu package it.
const NOBODY: u32 = 65534;

/// How long the X server may take to say who is connected to it, which it
/// does within a few milliseconds. The shortcut that stops a dictation waits
/// for a look, so a server that doesn't answer must not hold one up.
const DISPLAY_BUDGET: Duration = Duration::from_millis(300);

/// Who VOCO runs for, which tells this login's lockers from another's.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Own {
    /// VOCO's audit login, or None where the kernel recorded none.
    pub login: Option<u32>,
    /// The user VOCO runs as.
    pub user: u32,
}

/// Whether a locker's process of this login runs now, from one pass over
/// `proc`, the kernel's process folder. A locker is of this login when the
/// kernel recorded VOCO's own audit login for it, which a process keeps
/// through setuid, as slock does when it drops to nobody, or when it runs as
/// VOCO's user. The user alone tells where no login is recorded: for every
/// program of a login through Ubuntu's LightDM, whose PAM files leave
/// `pam_loginuid` out, and for a locker that a system unit runs as the user,
/// as a sleep hook does. Another person's locker covers another screen, so
/// two processes without a recorded login are never taken for one login. slock
/// started in either way has dropped to nobody, and nothing in `proc` says
/// whose it is: it counts where `on_display` says it is on VOCO's display.
/// Where both logins are recorded they say enough, and nothing is asked. Of
/// each process only `comm` is read, and of one named as a locker `loginuid`
/// and, where that isn't VOCO's, the users in `status`: nothing else, and
/// nothing is started or signalled.
pub fn running(proc: &Path, own: Own, on_display: impl Fn(u32) -> bool) -> bool {
    let Ok(processes) = fs::read_dir(proc) else {
        return false;
    };
    processes.flatten().any(|process| {
        let name = process.file_name();
        let Some(pid) = name.to_str().and_then(|name| name.parse().ok()) else {
            return false;
        };
        let process = process.path();
        if !is_locker(&process.join("comm")) {
            return false;
        }
        // A process that ended between the reads locks nothing.
        let login = audit_login(&process.join("loginuid"));
        if login.is_some() && login == own.login {
            return true;
        }
        let user = real_user(&process.join("status"));
        let unrecorded = login.is_none() || own.login.is_none();
        user == Some(own.user) || (user == Some(NOBODY) && unrecorded && on_display(pid))
    })
}

/// Whether the process `pid` is connected to VOCO's own X server, as that
/// server tells it: a locker that isn't covers another desktop, somebody
/// else's or this person's. slock connects before it drops to nobody, so the
/// server lists it by then. It covers no Wayland desktop, where asking would
/// only start XWayland. No answer in time reads as not connected, and while
/// the server owes one it isn't asked again, so at most one thread waits.
pub fn on_own_display(pid: u32) -> bool {
    static ASKED: AtomicBool = AtomicBool::new(false);
    if crate::is_wayland_session() || ASKED.swap(true, Ordering::SeqCst) {
        return false;
    }
    let clients = || {
        let (server, _) = x11rb::connect(None).ok()?;
        let every = ClientIdSpec {
            client: x11rb::NONE,
            mask: ClientIdMask::LOCAL_CLIENT_PID,
        };
        let clients = server.res_query_client_ids(&[every]).ok()?;
        Some(clients.reply().ok()?.ids)
    };
    let (answer, answered) = mpsc::channel();
    std::thread::spawn(move || {
        let clients = clients().unwrap_or_default();
        ASKED.store(false, Ordering::SeqCst);
        let _ = answer.send(clients);
    });
    answered
        .recv_timeout(DISPLAY_BUDGET)
        .is_ok_and(|clients| clients.iter().any(|client| client.value == [pid]))
}

/// VOCO's own audit login, or None where the kernel recorded none.
pub fn own_login(proc: &Path) -> Option<u32> {
    audit_login(&proc.join("self/loginuid"))
}

fn is_locker(comm: &Path) -> bool {
    let mut name = [0u8; COMM_BYTES];
    let Ok(length) = fs::File::open(comm).and_then(|mut file| file.read(&mut name)) else {
        return false;
    };
    let name = name[..length]
        .strip_suffix(b"\n")
        .unwrap_or(&name[..length]);
    LOCKERS.iter().any(|locker| locker.as_bytes() == name)
}

/// The audit login the kernel recorded for a process. None where it keeps
/// none, and for its all-ones value, which a process has until a login sets
/// one.
fn audit_login(path: &Path) -> Option<u32> {
    let login: u32 = fs::read_to_string(path).ok()?.trim().parse().ok()?;
    (login != u32::MAX).then_some(login)
}

/// The user that started a process, the first of the four its `status`
/// lists: a setuid locker keeps it while it runs as root.
fn real_user(status: &Path) -> Option<u32> {
    fs::read_to_string(status)
        .ok()?
        .lines()
        .find_map(|line| line.strip_prefix("Uid:"))?
        .split_whitespace()
        .next()?
        .parse()
        .ok()
}

/// The last look and what it saw.
pub struct Looks(Option<(Instant, bool)>);

impl Looks {
    pub const fn new() -> Self {
        Self(None)
    }

    /// What `look` sees now, or what the last look saw while it is younger
    /// than `LOOK_AGE`.
    pub fn at(&mut self, now: Instant, look: impl FnOnce() -> bool) -> bool {
        match self.0 {
            Some((then, seen)) if now.saturating_duration_since(then) < LOOK_AGE => seen,
            _ => {
                let seen = look();
                self.0 = Some((now, seen));
                seen
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// VOCO's own user in these tests.
    const USER: u32 = 1000;

    /// A stand-in for `/proc`: each process is a folder with its `comm` and,
    /// where the kernel keeps audit logins, its `loginuid`.
    struct Proc(std::path::PathBuf);

    impl Proc {
        fn new(test: &str) -> Self {
            let proc = Self(
                std::env::temp_dir().join(format!("voco-lockers-{}-{test}", std::process::id())),
            );
            let _ = fs::remove_dir_all(&proc.0);
            // What every /proc also holds, beside the processes.
            for other in ["sys", "self", "1234abc", "thread-self"] {
                fs::create_dir_all(proc.0.join(other)).unwrap();
            }
            fs::write(proc.0.join("uptime"), "1.00 1.00\n").unwrap();
            proc
        }

        fn add(&self, pid: u32, comm: &str, login: Option<u32>) -> &Self {
            let process = self.0.join(pid.to_string());
            fs::create_dir(&process).unwrap();
            fs::write(process.join("comm"), format!("{comm}\n")).unwrap();
            if let Some(login) = login {
                fs::write(process.join("loginuid"), login.to_string()).unwrap();
            }
            self
        }

        /// The users of a process, as the kernel lists them: real,
        /// effective, saved and file system.
        fn users(&self, pid: u32, real: u32, effective: u32) -> &Self {
            fs::write(
                self.0.join(pid.to_string()).join("status"),
                format!(
                    "Name:\tlocker\nUmask:\t0022\nUid:\t{real}\t{effective}\t{effective}\t{effective}\nGid:\t{real}\t{real}\t{real}\t{real}\n"
                ),
            )
            .unwrap();
            self
        }

        fn end(&self, pid: u32) -> &Self {
            fs::remove_dir_all(self.0.join(pid.to_string())).unwrap();
            self
        }

        fn locked(&self, login: Option<u32>) -> bool {
            running(&self.0, Own { login, user: USER }, |pid| {
                panic!("asked for the display of {pid}")
            })
        }
    }

    impl Drop for Proc {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn the_lockers_are_the_names_of_processes_that_run_only_while_locked() {
        assert_eq!(
            LOCKERS,
            [
                "swaylock",
                "hyprlock",
                "gtklock",
                "waylock",
                "i3lock",
                "slock",
                "xsecurelock",
                "xtrlock",
                "physlock",
                "xlock",
                "xscreensaver-gf",
                "xscreensaver-au",
            ]
        );
        let names: std::collections::HashSet<_> = LOCKERS.iter().collect();
        assert_eq!(names.len(), LOCKERS.len());
        for locker in LOCKERS {
            // The kernel cuts a longer name, so one could never match.
            assert!(
                !locker.is_empty() && locker.len() < COMM_BYTES,
                "{locker} is no process name"
            );
        }
        // Programs that run while the screen is free lock nothing by running.
        for free in [
            "xscreensaver",
            "xscreensaver-sy",
            "light-locker",
            "xfce4-screensav",
            "mate-screensave",
            "cinnamon-screen",
            "swayidle",
            "hypridle",
            "xss-lock",
            "xautolock",
        ] {
            assert!(!LOCKERS.contains(&free), "{free} also runs unlocked");
        }
    }

    #[test]
    fn a_lockers_process_locks_for_as_long_as_it_runs() {
        let proc = Proc::new("runs");
        proc.add(1, "systemd", Some(4294967295))
            .add(812, "sway", Some(1000))
            .add(901, "voco", Some(1000));
        assert!(!proc.locked(Some(1000)));
        proc.add(1500, "swaylock", Some(1000));
        assert!(proc.locked(Some(1000)));
        proc.end(1500);
        assert!(!proc.locked(Some(1000)));
        for locker in LOCKERS {
            proc.add(1600, locker, Some(1000));
            assert!(proc.locked(Some(1000)), "{locker} was not seen");
            proc.end(1600);
        }
    }

    #[test]
    fn only_a_whole_name_of_a_process_counts() {
        let proc = Proc::new("names");
        // Daemons that run unlocked, a longer and a shorter name, another case.
        for (pid, comm) in [
            (20, "xscreensaver"),
            (21, "light-locker"),
            (22, "swaylock-fancy"),
            (23, "i3loc"),
            (24, "Swaylock"),
            (25, "slock2"),
            (26, ""),
        ] {
            proc.add(pid, comm, Some(1000));
        }
        // A folder that is no process, whatever it holds.
        let other = proc.0.join("self");
        fs::write(other.join("comm"), "swaylock\n").unwrap();
        fs::write(other.join("loginuid"), "1000").unwrap();
        // A process whose name can't be read, as one that just ended.
        fs::create_dir(proc.0.join("27")).unwrap();
        assert!(!proc.locked(Some(1000)));
        assert!(!proc.locked(None));
        // The kernel cut xscreensaver-gfx to 15 bytes.
        proc.add(28, "xscreensaver-gf", Some(1000));
        assert!(proc.locked(Some(1000)));
    }

    #[test]
    fn a_locker_counts_for_its_own_login_whoever_it_runs_as() {
        let proc = Proc::new("logins");
        // Another person's locker, on another screen.
        proc.add(40, "i3lock", Some(1001));
        assert!(!proc.locked(Some(1000)));
        assert!(proc.locked(Some(1001)));
        // slock drops to nobody and keeps the login that started it.
        proc.add(41, "slock", Some(1000));
        assert!(proc.locked(Some(1000)));
        proc.end(41);
        // A locker that ended before its login was read locks nothing.
        proc.add(42, "swaylock", None);
        assert!(!proc.locked(Some(1000)));
        assert!(!proc.locked(None));
        // A kernel without audit logins: the user tells whose locker it is.
        proc.users(42, USER, USER);
        assert!(proc.locked(None));
        proc.end(42);
        proc.add(43, "swaylock", None).users(43, 1001, 1001);
        assert!(!proc.locked(None));
    }

    #[test]
    fn a_locker_without_voco_s_login_counts_when_it_runs_as_voco_s_user() {
        let proc = Proc::new("users");
        // A system unit with User= runs the locker as the person, as a sleep
        // hook does: the kernel records no login for it.
        proc.add(50, "swaylock", Some(u32::MAX))
            .users(50, USER, USER);
        assert!(proc.locked(Some(1000)));
        proc.end(50);
        // The other way round, as after a login through Ubuntu's LightDM:
        // VOCO without a login, the locker of a user unit with one.
        proc.add(51, "i3lock", Some(1000)).users(51, USER, USER);
        assert!(proc.locked(None));
        proc.end(51);
        // Neither with a login.
        proc.add(52, "i3lock", Some(u32::MAX)).users(52, USER, USER);
        assert!(proc.locked(None));
        proc.end(52);
        // A setuid locker runs as root and stays the person's.
        proc.add(53, "physlock", Some(u32::MAX)).users(53, USER, 0);
        assert!(proc.locked(Some(1000)));
        proc.end(53);
        // Another person's, and root's own, cover another screen: with a
        // login, without one, and whether or not VOCO has one.
        proc.add(54, "i3lock", Some(u32::MAX)).users(54, 1001, 1001);
        proc.add(55, "physlock", Some(u32::MAX)).users(55, 0, 0);
        proc.add(56, "slock", Some(1001)).users(56, 1001, 1001);
        assert!(!proc.locked(Some(1000)));
        assert!(!proc.locked(None));
        // A process whose users can't be read, as one that just ended.
        proc.add(57, "swaylock", Some(u32::MAX));
        fs::write(proc.0.join("57/status"), "Name:\tswaylock\n").unwrap();
        assert!(!proc.locked(Some(1000)));
    }

    #[test]
    fn slock_as_nobody_without_voco_s_login_counts_on_voco_s_display() {
        let proc = Proc::new("nobody");
        // Which slock is on VOCO's display, and whether it counts for a VOCO
        // with and without a login of its own.
        let locked = |here: u32| {
            [Some(1000), None]
                .map(|login| running(&proc.0, Own { login, user: USER }, |pid| pid == here))
        };
        // From a system unit, as a sleep hook is, and from a key in a login
        // through Ubuntu's LightDM: no login is recorded for it.
        proc.add(60, "slock", Some(u32::MAX))
            .users(60, NOBODY, NOBODY);
        assert_eq!(
            locked(60),
            [true, true],
            "a sleep hook's slock was not seen"
        );
        // The same one on another desktop.
        assert_eq!(locked(0), [false, false], "another desktop's slock counted");
        proc.end(60);
        // From a unit of the person's own, which has the login that VOCO
        // lacks after LightDM.
        proc.add(61, "slock", Some(1000)).users(61, NOBODY, NOBODY);
        assert_eq!(locked(61), [true, true]);
        assert_eq!(locked(0), [true, false]);
        // VOCO's own login tells enough, so the server isn't asked.
        assert!(proc.locked(Some(1000)));
        proc.end(61);
        // Another person's keeps that person's login, which tells as much.
        proc.add(62, "slock", Some(1001)).users(62, NOBODY, NOBODY);
        assert!(!proc.locked(Some(1000)));
        assert_eq!(locked(0), [false, false]);
    }

    /// The work of the test below, in a process of its own whose X server
    /// takes a connection and never answers it.
    #[test]
    fn silent_server_child() {
        if std::env::var_os("VOCO_SILENT_SERVER_FIXTURE").is_none() {
            return;
        }
        let (tell, told) = mpsc::channel();
        std::thread::spawn(move || tell.send([70, 71, 72].map(on_own_display)));
        let told = told.recv_timeout(Duration::from_secs(5));
        assert_eq!(told, Ok([false; 3]), "a look waits for the X server");
    }

    #[test]
    fn an_x_server_that_never_answers_holds_up_no_look() {
        // How often the server may be asked while it owes an answer: once on
        // X11, and never on Wayland, where that would start XWayland.
        for (session, questions) in [("x11", 1), ("wayland", 0)] {
            // Never accepted from: a connection is made and gets no answer,
            // as from an X server that is stopped.
            let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            let display = server.local_addr().unwrap().port() - 6000;
            let status = std::process::Command::new(std::env::current_exe().unwrap())
                .args(["--exact", "locker_processes::tests::silent_server_child"])
                .env("VOCO_SILENT_SERVER_FIXTURE", "1")
                .env("XDG_SESSION_TYPE", session)
                .env("DISPLAY", format!("127.0.0.1:{display}"))
                .stdout(std::process::Stdio::null())
                .status()
                .unwrap();
            assert!(status.success(), "a look on {session} never ended");
            server.set_nonblocking(true).unwrap();
            let asked = std::iter::from_fn(|| server.accept().ok()).count();
            assert_eq!(asked, questions, "questions on {session}");
        }
    }

    /// The real server. Run by the X11 application delivery suite.
    #[test]
    #[ignore = "Needs a private X server"]
    fn a_program_on_voco_s_display_is_told_by_a_real_server() {
        use std::process::{Command, Stdio};
        let start = |program: &str, arguments: &[&str]| {
            let mut command = Command::new(program);
            command.args(arguments).stdin(Stdio::null());
            command.stdout(Stdio::null()).stderr(Stdio::null());
            command.spawn().expect(program)
        };
        // As VOCO's window does: a server may start afresh, and drop whoever
        // just connected, when its last program leaves.
        let _window = x11rb::connect(None).unwrap();
        // xclip stays connected for as long as its selection is its own.
        let mut here = start("xclip", &["-quiet", "-in", "-selection", "secondary"]);
        let mut elsewhere = start("sleep", &["60"]);
        let patience = Instant::now() + Duration::from_secs(5);
        let mut told = [false; 2];
        while told != [true, false] && Instant::now() < patience {
            std::thread::sleep(Duration::from_millis(20));
            told = [here.id(), elsewhere.id()].map(on_own_display);
        }
        for program in [&mut here, &mut elsewhere] {
            program.kill().unwrap();
            program.wait().unwrap();
        }
        assert_eq!(told, [true, false]);
        assert!(!on_own_display(here.id()));
    }

    #[test]
    fn voco_reads_its_own_login_where_the_kernel_keeps_one() {
        let proc = Proc::new("own");
        assert_eq!(own_login(&proc.0), None);
        fs::write(proc.0.join("self/loginuid"), "1000").unwrap();
        assert_eq!(own_login(&proc.0), Some(1000));
        // The value of a process no login was recorded for is no login:
        // every such process carries it, whoever it belongs to.
        fs::write(proc.0.join("self/loginuid"), "4294967295\n").unwrap();
        assert_eq!(own_login(&proc.0), None);
        let nobody = Own {
            login: None,
            user: USER,
        };
        assert!(!running(Path::new("/nonexistent/proc"), nobody, |_| true));
    }

    #[test]
    fn a_look_answers_for_a_tenth_of_a_second() {
        let mut looks = Looks::new();
        let start = Instant::now();
        let count = std::cell::Cell::new(0);
        let mut at = |after_ms: u64, seen: bool| {
            looks.at(start + Duration::from_millis(after_ms), || {
                count.set(count.get() + 1);
                seen
            })
        };
        assert!(!at(0, false));
        // The check before a paste's keys reuses the one before its copy.
        assert!(!at(99, true));
        assert_eq!(count.get(), 1);
        assert!(at(100, true));
        assert_eq!(count.get(), 2);
        assert!(at(150, false));
        assert!(!at(200, false));
        assert_eq!(count.get(), 3);
    }
}
