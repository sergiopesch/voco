//! Installs a VOCO release that Install update downloaded (AGENTS.md,
//! Installer and packages). Only pkexec runs it, through VOCO's own polkit
//! action, which always asks for an administrator's password.
//!
//! It takes two arguments from VOCO, the user's download folder and the release
//! version, and nothing else. It copies the release's three files out of that
//! folder into one only root can change, verifies them there exactly as VOCO
//! and the guided installer do, installs that copy with the system's package
//! manager, and checks that the package manager then reports that release.
//! Each line it prints on stdout starting with `VOCO-UPDATE ` names a stage.
#[path = "../digest_hex.rs"]
mod digest_hex;
#[allow(dead_code)]
#[path = "../update_verify.rs"]
mod update_verify;

use std::ffi::{CString, OsStr};
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitStatus, Stdio};
use std::sync::mpsc;
use std::time::{Duration, Instant};
use update_verify::{
    PackageKind, Version, CHECKSUMS, MAX_MANIFEST_BYTES, MAX_PACKAGE_BYTES, SIGNATURE,
};

/// Root's own staging folder, on disk rather than in memory: a package is
/// about 700 MB. Removed again, once empty, after every run.
const STAGING: &str = "/var/cache/voco-update";
/// Held for as long as an update uses STAGING. The empty file stays until the
/// computer restarts: removing it would let two updates hold two locks.
const LOCK: &str = "/run/voco-update.lock";
const SYSTEM_PATH: &str = "/usr/sbin:/usr/bin:/sbin:/bin";

/// Exit codes VOCO reads. pkexec itself exits 126 when the password prompt is
/// dismissed and 127 when it isn't allowed, so these stay below them.
const REFUSED: i32 = 10;
const INSTALL_FAILED: i32 = 11;
const NOT_INSTALLED: i32 = 12;

fn main() {
    let code = match run(std::env::args_os().skip(1).collect()) {
        Ok(()) => 0,
        Err((code, message)) => {
            eprintln!("voco-update-helper: {message}");
            code
        }
    };
    std::process::exit(code);
}

type Outcome = Result<(), (i32, String)>;

fn refuse(message: impl Into<String>) -> (i32, String) {
    (REFUSED, message.into())
}

fn stage(name: &str) {
    let mut stdout = io::stdout().lock();
    let _ = writeln!(stdout, "VOCO-UPDATE {name}");
    let _ = stdout.flush();
}

fn run(arguments: Vec<std::ffi::OsString>) -> Outcome {
    let [folder, version] = arguments.as_slice() else {
        return Err(refuse(
            "expected the download folder and the release version",
        ));
    };
    // SAFETY: geteuid has no preconditions.
    if unsafe { libc::geteuid() } != 0 {
        return Err(refuse("runs only as root, through pkexec"));
    }
    // pkexec 126 and later keep the caller's umask, and a desktop session's is
    // often 0002, which would leave what the helper creates writable by its group.
    // SAFETY: umask has no preconditions.
    unsafe { libc::umask(0o022) };
    let owner: libc::uid_t = std::env::var("PKEXEC_UID")
        .ok()
        .and_then(|uid| uid.parse().ok())
        .ok_or_else(|| refuse("runs only through pkexec"))?;
    let version = version
        .to_str()
        .and_then(Version::parse)
        .ok_or_else(|| refuse("not a VOCO release version"))?;
    let folder = Path::new(folder);
    if !folder.is_absolute() {
        return Err(refuse("the download folder must be an absolute path"));
    }
    let kind = PackageKind::of_this_system()
        .ok_or_else(|| refuse("this system has neither APT nor DNF"))?;
    // Before the version: the package manager can report two while it upgrades.
    let _lock = lock(Path::new(LOCK)).map_err(refuse)?;
    // A release older than or equal to the installed one is never installed, so
    // an old signed release can't be put back over a newer one.
    match installed_version(kind) {
        Installed::Release(installed) if installed >= version => {
            return Err(refuse(format!(
                "VOCO {installed} is installed, not older than {version}"
            )))
        }
        Installed::Release(_) => {}
        Installed::Other => {
            return Err(refuse(
                "the installed VOCO isn't a release; reinstall it with the installer",
            ))
        }
        Installed::Missing => return Err(refuse("VOCO isn't installed by the package manager")),
    }

    stage("verifying");
    let staging =
        Staging::create().map_err(|error| refuse(format!("can't prepare {STAGING}: {error}")))?;
    let package_name = kind.asset_name(&version);
    let source = UserFolder::open(folder, owner).map_err(refuse)?;
    for (name, limit) in [
        (CHECKSUMS, MAX_MANIFEST_BYTES),
        (SIGNATURE, MAX_MANIFEST_BYTES),
        (package_name.as_str(), MAX_PACKAGE_BYTES),
    ] {
        source
            .copy(name, limit, &staging.path.join(name))
            .map_err(|error| refuse(format!("can't copy {name}: {error}")))?;
    }
    let checksums = staging.path.join(CHECKSUMS);
    let package = staging.path.join(&package_name);
    update_verify::verify_signature(&staging.path, &checksums, &staging.path.join(SIGNATURE))
        .and_then(|()| update_verify::read_manifest(&checksums))
        .and_then(|manifest| update_verify::verify_package(&manifest, kind, &version, &package))
        .and_then(|()| update_verify::verify_identity(kind, &version, &package))
        .map_err(|error| refuse(error.to_string()))?;

    stage("installing");
    let installed = install(kind, &package);
    drop(staging);
    outcome(installed, installed_version(kind), &version)?;
    stage(&format!("installed {version}"));
    Ok(())
}

/// What the run came to, with the version the package manager reports after it.
/// An error alone doesn't say that the update isn't installed: APT also fails
/// over another package that was left half configured, after it installed VOCO.
/// The release wasn't there before the run, so one reported now came from it.
fn outcome(run: Outcome, now: Installed, version: &Version) -> Outcome {
    match (run, now) {
        (run, Installed::Release(now)) if now == *version => {
            if let Err((_, reason)) = run {
                eprintln!("voco-update-helper: VOCO {version} is installed, but {reason}");
            }
            Ok(())
        }
        (Err(failed), _) => Err(failed),
        (Ok(()), Installed::Release(now)) => Err((
            NOT_INSTALLED,
            format!("the package manager reports VOCO {now}"),
        )),
        (Ok(()), Installed::Other | Installed::Missing) => Err((
            NOT_INSTALLED,
            "the package manager reports no VOCO release".into(),
        )),
    }
}

fn system_command(program: &str) -> Command {
    let mut command = Command::new(program);
    command
        .env_clear()
        .env("PATH", SYSTEM_PATH)
        .env("LC_ALL", "C")
        .stdin(Stdio::null());
    // Should the helper end before an install does, its output is no longer read.
    // Rust gives a program it starts the default SIGPIPE, which ends DNF at its
    // next line then. APT ignores the signal itself.
    // SAFETY: signal is async-signal-safe and touches no memory.
    unsafe {
        command.pre_exec(|| {
            libc::signal(libc::SIGPIPE, libc::SIG_IGN);
            Ok(())
        });
    }
    command
}

enum Installed {
    Release(Version),
    /// Installed, with a version no release has, such as a local build's.
    Other,
    Missing,
}

/// The installed VOCO's version, as the package manager reports it.
fn installed_version(kind: PackageKind) -> Installed {
    match installed_text(kind) {
        Some(text) => Version::parse(&text).map_or(Installed::Other, Installed::Release),
        None => Installed::Missing,
    }
}

fn installed_text(kind: PackageKind) -> Option<String> {
    let output = match kind {
        PackageKind::Deb => system_command("/usr/bin/dpkg-query")
            .args([
                "--show",
                "--showformat=${db:Status-Abbrev} ${Version}",
                "--",
                "voco",
            ])
            .stderr(Stdio::null())
            .output(),
        PackageKind::Rpm => system_command("/usr/bin/rpm")
            .args(["--query", "--queryformat=ii %{VERSION}", "--", "voco"])
            .stderr(Stdio::null())
            .output(),
    }
    .ok()?;
    let text = String::from_utf8_lossy(&output.stdout);
    // dpkg's "ii " is an installed package; anything else, such as one removed
    // with its configuration kept, isn't.
    let version = text.trim_end().strip_prefix("ii ")?.trim();
    (output.status.success() && !version.is_empty()).then(|| version.to_string())
}

/// Exactly `apt-get install` or `dnf install` on the staged copy. APT waits up
/// to two minutes for another program's lock, such as an automatic update's;
/// for DNF, `install` waits.
fn install_command(kind: PackageKind, package: &Path) -> Command {
    let mut command = match kind {
        PackageKind::Deb => {
            let mut command = system_command("/usr/bin/apt-get");
            command.env("DEBIAN_FRONTEND", "noninteractive").args([
                "-o",
                "DPkg::Lock::Timeout=120",
                "-o",
                "Dpkg::Options::=--force-confdef",
                "-o",
                "Dpkg::Options::=--force-confold",
                "install",
                "--yes",
                "--",
            ]);
            command
        }
        PackageKind::Rpm => {
            let mut command = system_command("/usr/bin/dnf");
            // No "--": DNF 5 refuses it as an unknown argument. The staged
            // copy's path is absolute, so it can't be read as an option.
            command.args(["install", "--assumeyes"]);
            command
        }
    };
    command.arg(package);
    command
}

/// Run `command` and pass its output on to `output`. VOCO reads that, and can be
/// quit or end before an install does. A program that wrote to VOCO itself would
/// then end at its next line: not APT, but the scripts and hooks it starts, and
/// where a hook ends before dpkg starts, as apt-listchanges' can, APT installs
/// nothing. So they all write to a pipe of the helper's own, read whatever
/// becomes of VOCO.
fn run_to_the_end(
    mut command: Command,
    mut output: impl Write + Send + 'static,
) -> io::Result<ExitStatus> {
    let (mut reader, writer) = io::pipe()?;
    let mut child = command.stdout(writer.try_clone()?).stderr(writer).spawn()?;
    // It holds the pipe's other end too, which would never be read to its end.
    drop(command);
    let (reading, read) = mpsc::channel::<()>();
    std::thread::spawn(move || {
        let _reading = reading;
        let mut chunk = [0; 4096];
        loop {
            match reader.read(&mut chunk) {
                Ok(0) => break,
                Ok(length) => drop(output.write_all(&chunk[..length])),
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Err(_) => break,
            }
        }
    });
    let status = child.wait();
    // The last lines, but not for as long as a service a package started, which
    // can keep the pipe open.
    let _ = read.recv_timeout(Duration::from_secs(1));
    status
}

/// The file that rpm locks for a transaction. DNF waits for another DNF, but
/// where any other program holds this lock it fails at once without a terminal,
/// and it has no option to wait.
fn rpm_lock() -> Option<PathBuf> {
    let output = system_command("/usr/bin/rpm")
        .args(["--eval", "%{_dbpath}"])
        .stderr(Stdio::null())
        .output()
        .ok()?;
    let folder = PathBuf::from(OsStr::from_bytes(output.stdout.trim_ascii_end()));
    folder.is_absolute().then(|| folder.join(".rpm.lock"))
}

/// Whether another program holds rpm's lock `path`, which this leaves alone.
fn is_held(path: &Path) -> bool {
    let Ok(file) = File::open(path) else {
        return false;
    };
    // SAFETY: flock is plain data; fcntl only fills it in, for an open file.
    unsafe {
        let mut lock: libc::flock = std::mem::zeroed();
        lock.l_type = libc::F_WRLCK as libc::c_short;
        libc::fcntl(file.as_raw_fd(), libc::F_GETLK, &mut lock) == 0
            && lock.l_type != libc::F_UNLCK as libc::c_short
    }
}

/// Wait until no other program holds `lock`. False once `end` has passed.
fn wait_for(lock: &Path, end: Instant) -> bool {
    while is_held(lock) {
        if Instant::now() >= end {
            return false;
        }
        std::thread::sleep(Duration::from_millis(500));
    }
    true
}

fn install(kind: PackageKind, package: &Path) -> Outcome {
    let lock = match kind {
        PackageKind::Deb => None,
        PackageKind::Rpm => rpm_lock(),
    };
    // As long as APT waits for its lock.
    let end = Instant::now() + Duration::from_secs(120);
    // The package manager's own output goes to VOCO's log, never to stdout,
    // which carries only the stages.
    install_once_free(lock.as_deref(), end, || {
        run_to_the_end(install_command(kind, package), io::stderr())
    })
}

/// Run `install` once no other program holds `lock`, and once more where one
/// took it before DNF came to its transaction.
fn install_once_free(
    lock: Option<&Path>,
    end: Instant,
    mut install: impl FnMut() -> io::Result<ExitStatus>,
) -> Outcome {
    let failed = |reason: String| Err((INSTALL_FAILED, reason));
    let mut again = true;
    loop {
        if lock.is_some_and(|lock| !wait_for(lock, end)) {
            return failed("another program is still installing software".into());
        }
        match install() {
            Ok(status) if status.success() => return Ok(()),
            Ok(_) if again && lock.is_some_and(is_held) => again = false,
            Ok(status) => return failed(format!("the package manager exited with {status}")),
            Err(error) => return failed(format!("can't run the package manager: {error}")),
        }
    }
}

/// One update at a time: a second helper would clear the first one's package
/// away as a leftover while the package manager still needs it. Programs the
/// helper starts keep the lock too, as the package manager can outlive it.
fn lock(path: &Path) -> Result<File, String> {
    let failed = |error: io::Error| format!("can't lock {}: {error}", path.display());
    let file = std::fs::OpenOptions::new()
        .append(true)
        .create(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(path)
        .map_err(failed)?;
    // SAFETY: file is open for both calls, which touch no memory.
    let locked = unsafe {
        libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) == 0
            && libc::fcntl(file.as_raw_fd(), libc::F_SETFD, 0) == 0
    };
    if locked {
        return Ok(file);
    }
    let error = io::Error::last_os_error();
    Err(if error.kind() == io::ErrorKind::WouldBlock {
        "another VOCO update is still running".into()
    } else {
        failed(error)
    })
}

/// A fresh folder under STAGING, which only root can change. Dropping it
/// removes the folder and, once empty, STAGING itself.
struct Staging {
    path: PathBuf,
}

impl Staging {
    fn create() -> io::Result<Self> {
        let root = Path::new(STAGING);
        match std::fs::create_dir(root) {
            Ok(()) => {}
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
            Err(error) => return Err(error),
        }
        let info = std::fs::symlink_metadata(root)?;
        if !info.is_dir() || !only_root_can_change(info.uid(), info.gid(), info.mode()) {
            return Err(io::Error::other("not a folder only root can change"));
        }
        // Readable by everyone, as the release files are public: APT's
        // sandboxed download user can then read the package.
        std::fs::set_permissions(root, std::os::unix::fs::PermissionsExt::from_mode(0o755))?;
        // Leftovers of a run that was killed.
        for entry in std::fs::read_dir(root)? {
            let _ = std::fs::remove_dir_all(entry?.path());
        }
        let path = root.join(format!("{}", std::process::id()));
        std::fs::create_dir(&path)?;
        std::fs::set_permissions(&path, std::os::unix::fs::PermissionsExt::from_mode(0o755))?;
        Ok(Self { path })
    }
}

/// Owned by root, and writable by no one else. Group root counts as root: a
/// helper from before the umask fix left STAGING `root:root 0775` behind.
fn only_root_can_change(uid: libc::uid_t, gid: libc::gid_t, mode: u32) -> bool {
    uid == 0 && mode & 0o002 == 0 && (mode & 0o020 == 0 || gid == 0)
}

impl Drop for Staging {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.path);
        let _ = std::fs::remove_dir(STAGING);
    }
}

/// The download folder, opened without following a link at its last step and
/// held open, so each file is read relative to the folder that was checked.
struct UserFolder {
    fd: OwnedFd,
    owner: libc::uid_t,
}

impl UserFolder {
    fn open(path: &Path, owner: libc::uid_t) -> Result<Self, String> {
        let fd = open_at(libc::AT_FDCWD, path.as_os_str(), libc::O_DIRECTORY)
            .map_err(|error| format!("can't open the download folder: {error}"))?;
        let info = fd_stat(&fd).map_err(|error| error.to_string())?;
        if info.st_mode & libc::S_IFMT != libc::S_IFDIR
            || info.st_uid != owner
            || info.st_mode & 0o077 != 0
        {
            return Err("the download folder isn't private to the user who asked".into());
        }
        Ok(Self { fd, owner })
    }

    /// Copy `name` into `target`, which must not exist: a regular file the
    /// user owns, at most `limit` bytes, never through a link.
    fn copy(&self, name: &str, limit: u64, target: &Path) -> io::Result<()> {
        if name.contains('/') || name.starts_with('.') {
            return Err(io::Error::other("not a release file name"));
        }
        let fd = open_at(self.fd.as_raw_fd(), OsStr::new(name), libc::O_NONBLOCK)?;
        let info = fd_stat(&fd)?;
        if info.st_mode & libc::S_IFMT != libc::S_IFREG
            || info.st_uid != self.owner
            || info.st_nlink != 1
        {
            return Err(io::Error::other("not a regular file of the user's"));
        }
        if info.st_size < 0 || info.st_size as u64 > limit {
            return Err(io::Error::other("larger than a release file"));
        }
        let mut source = File::from(fd).take(limit + 1);
        let mut output = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o644)
            .custom_flags(libc::O_NOFOLLOW)
            .open(target)?;
        let copied = io::copy(&mut source, &mut output)?;
        if copied > limit || copied != info.st_size as u64 {
            return Err(io::Error::other("the file changed while it was copied"));
        }
        output.sync_all()
    }
}

fn open_at(directory: libc::c_int, name: &OsStr, flags: libc::c_int) -> io::Result<OwnedFd> {
    let name =
        CString::new(name.as_bytes()).map_err(|_| io::Error::other("a path with a NUL byte"))?;
    // SAFETY: name is a valid C string; the returned descriptor is checked.
    let fd = unsafe {
        libc::openat(
            directory,
            name.as_ptr(),
            libc::O_RDONLY | libc::O_NOFOLLOW | libc::O_CLOEXEC | flags,
        )
    };
    if fd < 0 {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: openat returned a new descriptor this value now owns.
    Ok(unsafe { OwnedFd::from_raw_fd(fd) })
}

fn fd_stat(fd: &OwnedFd) -> io::Result<libc::stat> {
    // SAFETY: stat is plain data, filled in by fstat on success.
    let mut info: libc::stat = unsafe { std::mem::zeroed() };
    // SAFETY: fd is open and info is a valid stat buffer.
    if unsafe { libc::fstat(fd.as_raw_fd(), &mut info) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(info)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn arguments(values: &[&str]) -> Vec<std::ffi::OsString> {
        values.iter().map(Into::into).collect()
    }

    #[test]
    fn dnf_gets_no_double_dash() {
        let command = install_command(PackageKind::Rpm, Path::new("/staged/voco.rpm"));
        assert_eq!(
            command.get_args().collect::<Vec<_>>(),
            ["install", "--assumeyes", "/staged/voco.rpm"]
        );
    }

    #[test]
    fn staging_must_be_root_s_alone() {
        // What the helper makes itself, and what an older helper left under
        // a desktop's umask 0002.
        assert!(only_root_can_change(0, 0, 0o40755));
        assert!(only_root_can_change(0, 0, 0o40775));
        // Another group could write to it, or anyone, or it isn't root's.
        assert!(!only_root_can_change(0, 1000, 0o40775));
        assert!(!only_root_can_change(0, 0, 0o40777));
        assert!(!only_root_can_change(1000, 0, 0o40755));
    }

    #[test]
    fn one_update_runs_at_a_time_until_its_package_manager_ends() {
        let folder = Dir::new(0o700);
        let path = folder.0.join("lock");
        let held = lock(&path).unwrap();
        assert_eq!(
            lock(&path).unwrap_err(),
            "another VOCO update is still running"
        );
        // The helper is gone, and what it started still runs.
        let mut package_manager = system_command("/bin/cat")
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .spawn()
            .unwrap();
        drop(held);
        assert!(lock(&path).is_err());
        drop(package_manager.stdin.take());
        package_manager.wait().unwrap();
        // The next update locks the same file again, once any program another
        // test started meanwhile, which keeps the lock too, has ended.
        assert!((0..500).any(|_| {
            std::thread::sleep(std::time::Duration::from_millis(10));
            lock(&path).is_ok()
        }));
    }

    #[test]
    fn a_program_it_runs_outlives_the_reader_of_its_output() {
        let folder = Dir::new(0o700);
        let (reader, writer) = io::pipe().unwrap();
        drop(reader);
        let status = system_command("/bin/sh")
            .args(["-c", "echo one; echo two; : > finished"])
            .current_dir(&folder.0)
            .stdout(writer)
            .stderr(Stdio::null())
            .status()
            .unwrap();
        assert!(status.success(), "{status}");
        assert!(folder.0.join("finished").exists());
    }

    struct Gone;
    impl Write for Gone {
        fn write(&mut self, _: &[u8]) -> io::Result<usize> {
            Err(io::ErrorKind::BrokenPipe.into())
        }
        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }

    #[test]
    fn a_script_of_the_package_manager_outlives_voco_too() {
        let folder = Dir::new(0o700);
        // APT gives what it starts the default SIGPIPE back.
        let mut command = system_command("/usr/bin/env");
        command
            .args(["--default-signal=PIPE", "/bin/sh", "-c"])
            .arg("for line in 1 2 3; do echo $line; echo $line >&2; sleep .05; done; : > finished")
            .current_dir(&folder.0);
        let status = run_to_the_end(command, Gone).unwrap();
        assert!(status.success(), "{status}");
        assert!(folder.0.join("finished").exists());
    }

    #[test]
    fn a_service_that_keeps_its_output_open_does_not_hold_the_helper() {
        struct Lines(mpsc::Sender<Vec<u8>>);
        impl Write for Lines {
            fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
                let _ = self.0.send(bytes.to_vec());
                Ok(bytes.len())
            }
            fn flush(&mut self) -> io::Result<()> {
                Ok(())
            }
        }
        let (sender, lines) = mpsc::channel();
        let mut command = system_command("/bin/sh");
        command.args(["-c", "sleep 20 & echo $!; exit 3"]);
        let started = Instant::now();
        let status = run_to_the_end(command, Lines(sender)).unwrap();
        assert!(started.elapsed() < Duration::from_secs(15));
        assert_eq!(status.code(), Some(3));
        let service = String::from_utf8(lines.try_iter().flatten().collect()).unwrap();
        // SAFETY: kill touches no memory; this is the sleep the script started.
        assert_eq!(
            unsafe { libc::kill(service.trim().parse().unwrap(), libc::SIGKILL) },
            0
        );
    }

    #[test]
    fn dnf_waits_for_a_program_that_holds_rpms_lock() {
        let folder = Dir::new(0o700);
        let lock = folder.0.join(".rpm.lock");
        // As rpm locks it, until its stdin ends or the seconds are over.
        let hold = |seconds: &str| {
            let mut holder = Command::new("python3")
                .args(["-c", "import fcntl, select, sys\nlock = open(sys.argv[1], 'w')\nfcntl.lockf(lock, fcntl.LOCK_EX)\nprint(flush=True)\nselect.select([0], [], [], float(sys.argv[2]))"])
                .arg(&lock)
                .arg(seconds)
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .spawn()
                .unwrap();
            let mut line = [0; 1];
            holder
                .stdout
                .as_mut()
                .unwrap()
                .read_exact(&mut line)
                .unwrap();
            holder
        };
        let shell = |code: &str| Command::new("/bin/sh").args(["-c", code]).status();
        let soon = || Instant::now() + Duration::from_secs(30);
        assert!(!is_held(&lock), "no such file");

        let mut holder = hold("30");
        assert!(is_held(&lock));
        let ended = install_once_free(Some(&lock), Instant::now(), || unreachable!());
        assert_eq!(
            ended.unwrap_err(),
            (
                INSTALL_FAILED,
                "another program is still installing software".into()
            )
        );
        drop(holder.stdin.take());
        holder.wait().unwrap();
        assert!(!is_held(&lock));

        let mut holder = hold("1");
        install_once_free(Some(&lock), soon(), || {
            assert!(!is_held(&lock), "DNF started while the lock was held");
            shell("exit 0")
        })
        .unwrap();
        holder.wait().unwrap();

        // Taken between the look and DNF's transaction, once and then again.
        for held in [1, 2] {
            let mut holders = Vec::new();
            let ended = install_once_free(Some(&lock), soon(), || {
                if holders.len() < held {
                    holders.push(hold("1"));
                    shell("exit 1")
                } else {
                    shell("exit 0")
                }
            });
            assert_eq!(ended.is_ok(), held == 1, "{ended:?}");
            for mut holder in holders {
                holder.wait().unwrap();
            }
        }
        // Any other failure is DNF's own.
        let mut runs = 0;
        let ended = install_once_free(Some(&lock), soon(), || {
            runs += 1;
            shell("exit 1")
        });
        assert!(ended.is_err() && runs == 1);
    }

    #[test]
    fn an_error_over_another_package_does_not_undo_the_update() {
        let version = |text| Version::parse(text).unwrap();
        let after = |run, now| outcome(run, now, &version("2026.0.84"));
        let failed = || Err((INSTALL_FAILED, "the package manager exited with 100".into()));
        assert_eq!(
            after(failed(), Installed::Release(version("2026.0.84"))),
            Ok(())
        );
        // VOCO itself wasn't installed, or not completely.
        for now in [
            Installed::Release(version("2026.0.83")),
            Installed::Other,
            Installed::Missing,
        ] {
            assert_eq!(after(failed(), now), failed());
        }
        assert_eq!(
            after(Ok(()), Installed::Release(version("2026.0.84"))),
            Ok(())
        );
        for now in [
            Installed::Release(version("2026.0.83")),
            Installed::Other,
            Installed::Missing,
        ] {
            assert_eq!(after(Ok(()), now).unwrap_err().0, NOT_INSTALLED);
        }
    }

    #[test]
    fn it_takes_exactly_a_folder_and_a_version() {
        for refused in [&[][..], &["/tmp"], &["/tmp", "2026.0.66", "extra"]] {
            let (code, _) = run(arguments(refused)).unwrap_err();
            assert_eq!(code, REFUSED);
        }
    }

    #[test]
    fn it_refuses_to_run_as_anyone_but_root() {
        // SAFETY: geteuid has no preconditions.
        if unsafe { libc::geteuid() } == 0 {
            return;
        }
        let (code, message) = run(arguments(&["/tmp", "2026.0.66"])).unwrap_err();
        assert_eq!(
            (code, message.as_str()),
            (REFUSED, "runs only as root, through pkexec")
        );
    }

    struct Dir(PathBuf);
    impl Dir {
        fn new(mode: u32) -> Self {
            use std::os::unix::fs::PermissionsExt;
            use std::sync::atomic::{AtomicU64, Ordering};
            static NEXT: AtomicU64 = AtomicU64::new(0);
            let path = std::env::temp_dir().join(format!(
                "voco-update-helper-test-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::SeqCst)
            ));
            std::fs::create_dir(&path).unwrap();
            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(mode)).unwrap();
            Self(path)
        }
    }
    impl Drop for Dir {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn me() -> libc::uid_t {
        // SAFETY: getuid has no preconditions.
        unsafe { libc::getuid() }
    }

    #[test]
    fn the_download_folder_must_be_private_and_the_users() {
        let private = Dir::new(0o700);
        assert!(UserFolder::open(&private.0, me()).is_ok());
        assert!(UserFolder::open(&private.0, me() + 1).is_err());
        let shared = Dir::new(0o755);
        assert!(UserFolder::open(&shared.0, me()).is_err());
        let link = private.0.join("link");
        std::os::unix::fs::symlink(&private.0, &link).unwrap();
        assert!(
            UserFolder::open(&link, me()).is_err(),
            "a link as the folder"
        );
    }

    #[test]
    fn only_a_regular_unlinked_file_within_its_limit_is_copied() {
        let source = Dir::new(0o700);
        let target = Dir::new(0o755);
        let folder = UserFolder::open(&source.0, me()).unwrap();
        std::fs::write(source.0.join("voco_checksums.txt"), b"manifest").unwrap();
        folder
            .copy("voco_checksums.txt", 64, &target.0.join("a"))
            .unwrap();
        assert_eq!(std::fs::read(target.0.join("a")).unwrap(), b"manifest");
        assert!(
            folder
                .copy("voco_checksums.txt", 64, &target.0.join("a"))
                .is_err(),
            "never overwrites"
        );
        assert!(
            folder
                .copy("voco_checksums.txt", 4, &target.0.join("b"))
                .is_err(),
            "over its limit"
        );
        std::os::unix::fs::symlink("/etc/hostname", source.0.join("linked")).unwrap();
        assert!(
            folder.copy("linked", 64, &target.0.join("c")).is_err(),
            "a link"
        );
        std::fs::hard_link(source.0.join("voco_checksums.txt"), source.0.join("hard")).unwrap();
        assert!(
            folder.copy("hard", 64, &target.0.join("d")).is_err(),
            "a second hard link"
        );
        std::fs::create_dir(source.0.join("folder")).unwrap();
        assert!(
            folder.copy("folder", 64, &target.0.join("e")).is_err(),
            "a folder"
        );
        for name in ["../x", ".hidden", "a/b"] {
            assert!(
                folder.copy(name, 64, &target.0.join("f")).is_err(),
                "{name}"
            );
        }
    }
}
