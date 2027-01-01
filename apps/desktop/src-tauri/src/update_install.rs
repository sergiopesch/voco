//! Install update (AGENTS.md, Installer and packages): download the release
//! into the private update folder, verify it, install it through pkexec and
//! the packaged helper, then restart.
//!
//! One install runs at a time, on its own thread. The renderer follows it
//! through `voco:update-install` events and can cancel until the password
//! prompt, the checks after the download and a wait for dictation to end
//! included: once the prompt is up, the system owns what happens.

use crate::update_download::{self, Cancel, DownloadError, Progress};
use crate::update_verify::{self, PackageKind, VerifyError, Version};
use serde::Serialize;
use std::io::{BufRead, BufReader, Read};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;
use tauri::Emitter;

pub const EVENT: &str = "voco:update-install";
const PKEXEC: &str = "/usr/bin/pkexec";
const HELPER: &str = "/usr/libexec/voco-update-helper";
/// The packages' VOCO: the one Install update restarts, and the one their
/// login start entry names (`login_start.rs`).
pub(crate) const INSTALLED_APP: &str = "/usr/bin/voco";
/// pkexec's own exit codes: the prompt dismissed; or the action not allowed,
/// a password that wasn't accepted included, or no prompt possible (`NO_AGENT`).
const PKEXEC_DISMISSED: i32 = 126;
const PKEXEC_NOT_AUTHORIZED: i32 = 127;
/// What pkexec writes, untranslated, in each of its messages about a session
/// where no polkit authentication agent runs, as Sway and Hyprland start none,
/// and VOCO has no terminal on which pkexec could ask itself. The helper never
/// ran then, so none of the output is the package manager's.
const NO_AGENT: &str = "authentication agent";
/// The helper's, from `voco-update-helper.rs`.
const HELPER_REFUSED: i32 = 10;
const HELPER_INSTALL_FAILED: i32 = 11;
const HELPER_NOT_INSTALLED: i32 = 12;
/// The most of the helper's error output kept for the message and the log.
const HELPER_ERROR_BYTES: usize = 4096;
const MANUAL: &str = "You can still update with the installer command on the release page.";
/// After a failure that left the new release's program on disk.
const REPLACED: &str = "VOCO's program was replaced all the same, so quit VOCO and open it again. If it doesn't open, run the installer command on the release page.";

/// What the renderer shows. `received` and `total` come with downloading.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase", tag = "stage")]
pub enum InstallEvent {
    Downloading {
        version: String,
        file: usize,
        files: usize,
        received: u64,
        total: Option<u64>,
    },
    Verifying {
        version: String,
    },
    /// Verified; waiting for dictation to end.
    Waiting {
        version: String,
    },
    /// The system's password prompt is up.
    Authorizing {
        version: String,
    },
    Installing {
        version: String,
    },
    /// Installed; waiting for dictation to finish, if one started meanwhile.
    Installed {
        version: String,
    },
    Restarting {
        version: String,
    },
    Cancelled {
        version: String,
    },
    Failed {
        version: String,
        message: String,
    },
}

/// How long after its start a recognition session counts as live even before
/// the renderer reports dictation, which can lag the start request.
const FRESH_SESSION: Duration = Duration::from_secs(5);

/// How long the password prompt stays away after a dictation. The prompt takes
/// the keyboard: the app may not have read the last paste yet, since a paste
/// can end with its keys (`insertion.rs`), and the next dictation, which the
/// closed gate would refuse, often follows within moments.
const AFTER_DICTATION: Duration = Duration::from_secs(3);

/// The longest a release that is ready waits for dictation to end. A recording
/// ends by itself after 10 minutes, so only one that never ends, or dictations
/// without a pause of AFTER_DICTATION between them, reach this.
const DICTATION_WAIT: Duration = Duration::from_secs(15 * 60);
/// How often it looks, and so how soon it hears Cancel.
const DICTATION_POLL: Duration = Duration::from_millis(250);

/// Where Install update stands. `specs/tla/UpdateInstall.tla` models these
/// stages with the recognition sessions they exclude.
#[derive(Default)]
enum Install {
    /// No install is running.
    #[default]
    Idle,
    /// Downloading the release, checking it, or waiting for dictation to end.
    /// Cancel still stops it.
    Fetching(Cancel),
    /// The system's password prompt or the package manager. Nothing cancels
    /// it now, and no recognition starts.
    Installing,
    /// The new release is installed and this VOCO is about to be replaced.
    /// No recognition starts and no other install does, even when the restart
    /// fails: this process then runs beside files of the release after it.
    Installed,
}

/// Why an install didn't go on to the password prompt.
#[derive(Debug, PartialEq, Eq)]
enum Unclosed {
    /// Cancel was chosen before the prompt.
    Cancelled,
    /// A recognition session may be running, or ended a moment ago.
    Dictating,
}

/// Recognition sessions and the install exclude each other (AGENTS.md: never
/// install while dictating). Every recognition, dictation, the voice test, Say
/// it and the browser field, starts with a speech `start`, so the gate sits there.
#[derive(Default)]
struct Gate {
    /// The open session and when it started.
    open: Option<(String, std::time::Instant)>,
    /// When a session was last known to run: at its end, or when `close`
    /// last found one.
    ran: Option<std::time::Instant>,
    install: Install,
}

impl Gate {
    fn start(&mut self, session: &str, now: std::time::Instant) -> Result<(), &'static str> {
        match self.install {
            Install::Idle | Install::Fetching(_) => {}
            Install::Installing => {
                return Err(
                    "VOCO is installing an update and will restart. Dictate again once it has.",
                )
            }
            Install::Installed => return Err(
                "VOCO was updated and is restarting. If it doesn't, quit VOCO and open it again.",
            ),
        }
        self.open = Some((session.to_string(), now));
        Ok(())
    }

    fn end(&mut self, session: &str, now: std::time::Instant) {
        if self.open.as_ref().is_some_and(|(open, _)| open == session) {
            self.open = None;
            self.ran = Some(now);
        }
    }

    /// An install starts, one at a time, and never after one that succeeded.
    fn begin(&mut self, cancel: Cancel) -> Result<(), &'static str> {
        match self.install {
            Install::Idle => {
                self.install = Install::Fetching(cancel);
                Ok(())
            }
            Install::Fetching(_) | Install::Installing => {
                Err("An update is already being installed.")
            }
            Install::Installed => {
                Err("The update is installed. Quit VOCO and open it again to use it.")
            }
        }
    }

    /// Cancel, which counts only until the password prompt. True when it did.
    fn cancel(&mut self) -> bool {
        match &self.install {
            Install::Fetching(cancel) => {
                cancel.cancel();
                true
            }
            _ => false,
        }
    }

    /// The download failed or was cancelled, or the install was refused at
    /// the prompt's door. Called last, once the download folder is cleared
    /// and the ending reported: an install admitted before that would lose
    /// its files to this one's cleanup, and show this one's ending.
    fn abandon(&mut self) {
        if matches!(self.install, Install::Fetching(_)) {
            self.install = Install::Idle;
        }
    }

    /// The release is downloaded and checked: close the gate for the
    /// password prompt, unless Cancel was chosen meanwhile or a session may
    /// still be running, or ran within AFTER_DICTATION. The renderer reports
    /// dictation, or a session started moments ago; one the renderer abandoned
    /// without finishing doesn't block for ever. A Stop's last text is pasted
    /// after its session ended, while the renderer still reports dictation, so
    /// each look counts as well. Cancel is taken under the same lock that reads it
    /// here, so one that was accepted is never passed over. A refusal leaves
    /// the install as it is: `close_when_quiet` asks again while a dictation
    /// runs, and `abandon` ends it.
    fn close(&mut self, dictating: bool, now: std::time::Instant) -> Result<(), Unclosed> {
        let Install::Fetching(cancel) = &self.install else {
            return Err(Unclosed::Cancelled);
        };
        let cancelled = cancel.is_cancelled();
        let fresh = self
            .open
            .as_ref()
            .is_some_and(|(_, started)| now.duration_since(*started) < FRESH_SESSION);
        if dictating || fresh {
            self.ran = Some(now);
        }
        if cancelled {
            return Err(Unclosed::Cancelled);
        }
        if self
            .ran
            .is_some_and(|ran| now.duration_since(ran) < AFTER_DICTATION)
        {
            return Err(Unclosed::Dictating);
        }
        self.install = Install::Installing;
        Ok(())
    }

    /// The helper failed and the program on disk is still the one running:
    /// recognition may start again.
    fn reopen(&mut self) {
        if matches!(self.install, Install::Installing) {
            self.install = Install::Idle;
        }
    }

    /// The release's files are on disk: the helper installed it, or failed
    /// after the package manager had replaced VOCO's program.
    fn installed(&mut self) {
        if matches!(self.install, Install::Installing) {
            self.install = Install::Installed;
        }
    }

    /// An install is under way, so its last stage isn't forgotten yet.
    fn running(&self) -> bool {
        matches!(self.install, Install::Fetching(_) | Install::Installing)
    }
}

/// Close the gate once no dictation runs: where one does, or just did,
/// `waiting` hears it once and the gate is asked again every `poll`, for at
/// most `patience`.
/// Cancel still counts while it waits.
fn close_when_quiet(
    mut close: impl FnMut() -> Result<(), Unclosed>,
    waiting: impl FnOnce(),
    patience: Duration,
    poll: Duration,
) -> Result<(), Unclosed> {
    let mut closed = close();
    if closed == Err(Unclosed::Dictating) {
        waiting();
        let since = std::time::Instant::now();
        while closed == Err(Unclosed::Dictating) && since.elapsed() < patience {
            std::thread::sleep(poll);
            closed = close();
        }
    }
    closed
}

static GATE: Mutex<Gate> = Mutex::new(Gate {
    open: None,
    ran: None,
    install: Install::Idle,
});

fn with_gate<T>(action: impl FnOnce(&mut Gate) -> T) -> T {
    let mut gate = GATE.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    action(&mut gate)
}

/// A recognition session is starting; refused while an update installs.
pub fn session_starting(session: &str) -> Result<(), String> {
    with_gate(|gate| gate.start(session, std::time::Instant::now())).map_err(String::from)
}

/// A recognition session finished, was cancelled, or failed to start.
pub fn session_ended(session: &str) {
    with_gate(|gate| gate.end(session, std::time::Instant::now()));
}

/// Why Install update can't run here, if it can't: the snap and the source
/// build update another way.
pub fn unavailable_reason(
    is_snap: bool,
    executable: Option<&Path>,
    kind: Option<PackageKind>,
) -> Option<&'static str> {
    if is_snap {
        return Some("The Snap Store keeps VOCO up to date.");
    }
    if executable != Some(Path::new(INSTALLED_APP)) {
        return Some("This VOCO isn't the installed package, so it can't update itself.");
    }
    if kind.is_none() {
        return Some("This system has neither APT nor DNF.");
    }
    None
}

/// Whether this process, whose `current_exe` is `executable`, came from the
/// package. The kernel adds " (deleted)" to that path once an upgrade or a
/// reinstall has replaced the file under a running VOCO. Such a copy still
/// can't install an update (`unavailable_reason`).
pub(crate) fn from_the_package(executable: Option<&Path>) -> bool {
    executable
        .and_then(Path::to_str)
        .is_some_and(|path| path.strip_suffix(" (deleted)").unwrap_or(path) == INSTALLED_APP)
}

/// The guided installer's choice, as the helper makes it.
pub fn package_kind() -> Option<PackageKind> {
    let present = |path: &str| Path::new(path).is_file();
    if present("/usr/bin/apt-get") && present("/usr/bin/dpkg-query") {
        Some(PackageKind::Deb)
    } else if present("/usr/bin/dnf") && present("/usr/bin/rpm") {
        Some(PackageKind::Rpm)
    } else {
        None
    }
}

/// Only a newer release than this one is ever downloaded.
pub fn target_version(requested: &str, current: &str) -> Result<Version, &'static str> {
    let version = Version::parse(requested).ok_or("That isn't a VOCO release version.")?;
    match Version::parse(current) {
        Some(current) if version <= current => {
            Err("VOCO is already on this release or a newer one.")
        }
        _ => Ok(version),
    }
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Availability {
    pub available: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub reason: Option<&'static str>,
}

/// Whether Settings offers Install update on this installation.
#[tauri::command]
pub fn update_install_availability() -> Availability {
    let executable = std::env::current_exe().ok();
    let reason = unavailable_reason(
        crate::confinement::is_snap(),
        executable.as_deref(),
        package_kind(),
    );
    Availability {
        available: reason.is_none(),
        reason,
    }
}

/// Start installing `version`. Returns at once; events report the rest.
#[tauri::command]
pub fn install_update(app: tauri::AppHandle, version: String) -> Result<(), String> {
    let executable = std::env::current_exe().ok();
    let kind = package_kind();
    if let Some(reason) =
        unavailable_reason(crate::confinement::is_snap(), executable.as_deref(), kind)
    {
        return Err(reason.into());
    }
    let kind = kind.ok_or("This system has neither APT nor DNF.")?;
    let version = target_version(&version, env!("CARGO_PKG_VERSION"))?;
    if crate::tray::dictation_active(&app) {
        return Err("Finish dictating first, then install the update.".into());
    }
    let cancel = Cancel::default();
    with_gate(|gate| gate.begin(cancel.clone()))?;
    remember(&InstallEvent::Downloading {
        version: version.to_string(),
        file: 1,
        files: 3,
        received: 0,
        total: None,
    });
    let spawned = std::thread::Builder::new()
        .name("voco-update-install".into())
        .spawn(move || {
            if run(&app, kind, version, &cancel) {
                restart_after_install(&app, version);
            }
        });
    if spawned.is_err() {
        with_gate(Gate::abandon);
        // Nothing is downloading after all.
        if let Ok(mut last) = LAST.lock() {
            *last = None;
        }
        return Err("VOCO couldn't start the update.".into());
    }
    Ok(())
}

/// Stop the download, the checks after it or the wait for dictation. Once the
/// password prompt is up, nothing is cancelled. True when the install will stop.
#[tauri::command]
pub fn cancel_update_install() -> bool {
    with_gate(Gate::cancel)
}

/// The last stage reported, so a window opened later shows where the install
/// is, or how it ended, until the user closes it.
static LAST: Mutex<Option<InstallEvent>> = Mutex::new(None);

fn remember(event: &InstallEvent) {
    if let Ok(mut last) = LAST.lock() {
        *last = Some(event.clone());
    }
}

/// Where Install update is: its last stage, or nothing.
#[tauri::command]
pub fn update_install_status() -> Option<InstallEvent> {
    LAST.lock().ok().and_then(|last| last.clone())
}

/// Forget an install that ended, once the user closes its window.
#[tauri::command]
pub fn dismiss_update_install() {
    let running = with_gate(|gate| gate.running());
    if let Ok(mut last) = LAST.lock() {
        if !running {
            *last = None;
        }
    }
}

fn emit(app: &tauri::AppHandle, event: InstallEvent) {
    remember(&event);
    if let Err(error) = app.emit_to("main", EVENT, &event) {
        log::warn!("Failed to report the update's progress: {error}");
    }
}

/// VOCO starts: remove the download of an install that Quit, a crash or the
/// end of the session interrupted. Only the installed VOCO installs, and it
/// calls this with the instance lock held and before a window can ask for an
/// install, so none of its own is running. A helper that an earlier VOCO left
/// at the password prompt then finds no package and refuses, instead of
/// replacing the files under this VOCO.
pub fn clear_interrupted_install() {
    if std::env::current_exe().ok().as_deref() != Some(Path::new(INSTALLED_APP)) {
        return;
    }
    if let Err(error) = update_download::clear_interrupted(&crate::xdg_state_home()) {
        log::warn!("Couldn't remove the download of an interrupted update: {error}");
    }
}

/// The whole install. True when it succeeded and VOCO should restart.
fn run(app: &tauri::AppHandle, kind: PackageKind, version: Version, cancel: &Cancel) -> bool {
    let name = version.to_string();
    let failed = |message: String| InstallEvent::Failed {
        version: name.clone(),
        message: format!("{message} Nothing was installed. {MANUAL}"),
    };
    let folder = match empty_folder(&crate::xdg_state_home()) {
        Ok(folder) => folder,
        Err(message) => {
            emit(app, failed(message));
            with_gate(Gate::abandon);
            return false;
        }
    };
    let outcome = download_and_verify(
        &mut |event| emit(app, event),
        kind,
        &version,
        &folder,
        cancel,
    );
    // An install that ends before the prompt: its download is cleared and
    // its ending reported before the gate admits another.
    let finish = |event: InstallEvent| {
        let _ = update_download::clear(&folder);
        emit(app, event);
        with_gate(Gate::abandon);
        false
    };
    let cancelled = || InstallEvent::Cancelled {
        version: name.clone(),
    };
    match outcome {
        Ok(()) => {}
        Err(Stop::Cancelled) => return finish(cancelled()),
        Err(Stop::Failed(message)) => return finish(failed(message)),
    }
    // From here nothing is cancelled, the prompt being the system's, and
    // until VOCO exits no recognition may start. A Cancel chosen while the
    // release was checked, or while a dictation holds the install back, still
    // stops it here.
    let closed = close_when_quiet(
        || {
            let dictating = crate::tray::dictation_active(app);
            with_gate(|gate| gate.close(dictating, std::time::Instant::now()))
        },
        || {
            emit(
                app,
                InstallEvent::Waiting {
                    version: name.clone(),
                },
            )
        },
        DICTATION_WAIT,
        DICTATION_POLL,
    );
    match closed {
        Ok(()) => {}
        Err(Unclosed::Cancelled) => return finish(cancelled()),
        Err(Unclosed::Dictating) => {
            return finish(failed(format!(
                "Dictation didn't end within {} minutes, so VOCO didn't install the update.",
                DICTATION_WAIT.as_secs() / 60
            )))
        }
    }
    emit(
        app,
        InstallEvent::Authorizing {
            version: name.clone(),
        },
    );
    let result = run_helper(&folder, &version, |line| {
        if let Some(event) = stage_event(line, &name) {
            emit(app, event);
        }
    });
    let _ = update_download::clear(&folder);
    match result {
        Ok(()) => {
            with_gate(Gate::installed);
            emit(app, InstallEvent::Installed { version: name });
            true
        }
        Err(message) => {
            // A package manager can fail after it replaced VOCO's files, in
            // a package's own script for one. This process then runs beside
            // the new release's files, as after an install that succeeded,
            // and nothing more starts in it.
            let replaced = std::env::current_exe()
                .is_ok_and(|program| program_replaced(Path::new("/proc/self/exe"), &program));
            with_gate(if replaced {
                Gate::installed
            } else {
                Gate::reopen
            });
            let advice = if replaced { REPLACED } else { MANUAL };
            emit(
                app,
                InstallEvent::Failed {
                    version: name,
                    message: format!("{message} {advice}"),
                },
            );
            false
        }
    }
}

/// Whether the program at `installed` is no longer the one that runs.
/// `running` is the kernel's link to this process's own program, which
/// outlives its name. A package manager writes the new program beside the old
/// and renames it over it, so the path then leads to another file, or to none
/// while it is being replaced. A path that can't be read counts as replaced:
/// nothing shows the running program is still installed.
fn program_replaced(running: &Path, installed: &Path) -> bool {
    use std::os::unix::fs::MetadataExt;
    let Ok(running) = std::fs::metadata(running) else {
        return false;
    };
    std::fs::metadata(installed).map_or(true, |installed| {
        (installed.dev(), installed.ino()) != (running.dev(), running.ino())
    })
}

/// The download's private folder with nothing in it, or why there is none.
fn empty_folder(state_home: &Path) -> Result<PathBuf, String> {
    update_download::folder(state_home)
        .and_then(|folder| update_download::clear(&folder).map(|()| folder))
        .map_err(|error| {
            let why = crate::config::why_unusable(&state_home.join("voco/update"), &error);
            format!("VOCO couldn't prepare its update folder: {why}")
        })
}

enum Stop {
    Cancelled,
    Failed(String),
}

fn download_and_verify(
    report: &mut impl FnMut(InstallEvent),
    kind: PackageKind,
    version: &Version,
    folder: &Path,
    cancel: &Cancel,
) -> Result<(), Stop> {
    let name = version.to_string();
    let assets = update_download::assets(kind, version);
    let files = assets.len();
    for (index, asset) in assets.iter().enumerate() {
        let limit = if index + 1 == files {
            update_verify::MAX_PACKAGE_BYTES
        } else {
            update_verify::MAX_MANIFEST_BYTES
        };
        let url = update_download::asset_url(version, asset);
        update_download::fetch(
            &url,
            &folder.join(asset),
            limit,
            cancel,
            |progress: Progress| {
                report(InstallEvent::Downloading {
                    version: name.clone(),
                    file: index + 1,
                    files,
                    received: progress.received,
                    total: progress.total,
                })
            },
        )
        .map_err(|error| match error {
            DownloadError::Cancelled => Stop::Cancelled,
            error => {
                log::warn!("Install update's download failed: {error:?}");
                Stop::Failed(error.to_string())
            }
        })?;
    }
    if cancel.is_cancelled() {
        return Err(Stop::Cancelled);
    }
    report(InstallEvent::Verifying { version: name });
    verify(kind, version, folder).map_err(|error| Stop::Failed(error.to_string()))
}

/// The installer's checks, in its order, on the downloaded files.
fn verify(kind: PackageKind, version: &Version, folder: &Path) -> Result<(), VerifyError> {
    let checksums = folder.join(update_verify::CHECKSUMS);
    let package = folder.join(kind.asset_name(version));
    update_verify::verify_signature(folder, &checksums, &folder.join(update_verify::SIGNATURE))?;
    let manifest = update_verify::read_manifest(&checksums)?;
    update_verify::verify_package(&manifest, kind, version, &package)?;
    update_verify::verify_identity(kind, version, &package)
}

/// The event for one of the helper's `VOCO-UPDATE` stage lines, if it names one.
fn stage_event(line: &str, version: &str) -> Option<InstallEvent> {
    let version = version.to_string();
    match line.strip_prefix("VOCO-UPDATE ")? {
        // The helper reports verifying once the password was accepted.
        "verifying" | "installing" => Some(InstallEvent::Installing { version }),
        _ => None,
    }
}

/// Why the install failed, in dpkg's or APT's own words. DNF's output is only
/// logged.
fn apt_reason(output: &str) -> Option<&str> {
    let under = |heading: &str| {
        let mut lines = output.lines();
        lines.find(|line| line.starts_with(heading))?;
        lines.next().map(str::trim)
    };
    // dpkg gives its reason on the line under this one.
    if let Some(reason) = under("dpkg: error processing ") {
        return Some(reason);
    }
    // APT starts each of its errors with "E: ". That dpkg returned an error code
    // says no more than the helper's exit status.
    let error = output
        .lines()
        .filter_map(|line| line.strip_prefix("E: "))
        .map(str::trim)
        .find(|error| !error.contains("returned an error code"))?;
    // APT 2 and 3.0 say this whenever a dependency can't be met, also with nothing
    // on hold. The dependency is on the line under the heading.
    if error.contains("you have held broken packages") {
        return under("The following packages have unmet dependencies:");
    }
    // APT 3 can go on after a colon on more lines, which only the log has.
    if error.ends_with(':') {
        error.rfind(". ").map(|end| &error[..=end])
    } else {
        Some(error)
    }
}

/// What the user reads for the helper's exit, with its own words when it refused
/// and APT's when APT did.
fn helper_failure(code: Option<i32>, output: &str) -> String {
    let detail = output
        .lines()
        .rev()
        .find_map(|line| line.strip_prefix("voco-update-helper: "))
        .map(str::trim)
        .filter(|detail| !detail.is_empty());
    let with_detail = |lead: &str, detail: Option<&str>| match detail {
        Some(detail) if detail.ends_with(['.', '?']) => format!("{lead}: {detail}"),
        Some(detail) => format!("{lead}: {detail}."),
        None => format!("{lead}."),
    };
    match code {
        Some(PKEXEC_DISMISSED) => {
            "The password prompt was dismissed, so nothing was installed.".into()
        }
        Some(PKEXEC_NOT_AUTHORIZED) if output.contains(NO_AGENT) => {
            "No program in this session can ask for an administrator's password, so nothing was installed.".into()
        }
        Some(PKEXEC_NOT_AUTHORIZED) => {
            "Your system didn't allow the update, so nothing was installed.".into()
        }
        Some(HELPER_REFUSED) => format!(
            "{} Nothing was installed.",
            with_detail("The update was refused", detail)
        ),
        Some(HELPER_INSTALL_FAILED) => with_detail(
            "The package manager couldn't install the update",
            apt_reason(output).or(detail),
        ),
        Some(HELPER_NOT_INSTALLED) => with_detail("The update didn't take", detail),
        _ => with_detail("The update stopped", detail),
    }
}

/// Run the helper through pkexec, reporting each stage it prints.
fn run_helper(folder: &Path, version: &Version, mut stage: impl FnMut(&str)) -> Result<(), String> {
    run_helper_with(
        PKEXEC,
        &[
            HELPER.as_ref(),
            folder.as_os_str(),
            version.to_string().as_ref(),
        ],
        &mut stage,
    )
}

fn run_helper_with(
    program: &str,
    arguments: &[&std::ffi::OsStr],
    stage: &mut impl FnMut(&str),
) -> Result<(), String> {
    let mut command = Command::new(program);
    command
        .args(arguments)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    crate::shutdown_signal::hold_back(&mut command);
    let mut child = command
        .spawn()
        .map_err(|error| format!("VOCO couldn't ask for the administrator's password: {error}."))?;
    let stderr = child.stderr.take();
    // Read to the end, so the package manager never writes into a closed
    // pipe, and keep only the tail, where its reason and the helper's are.
    let errors = std::thread::spawn(move || {
        let mut tail: Vec<u8> = Vec::new();
        if let Some(mut stderr) = stderr {
            let mut buffer = [0u8; 8192];
            loop {
                match stderr.read(&mut buffer) {
                    Ok(0) => break,
                    Ok(read) => {
                        tail.extend_from_slice(&buffer[..read]);
                        let excess = tail.len().saturating_sub(HELPER_ERROR_BYTES);
                        tail.drain(..excess);
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::Interrupted => {}
                    Err(_) => break,
                }
            }
        }
        String::from_utf8_lossy(&tail).into_owned()
    });
    if let Some(stdout) = child.stdout.take() {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            stage(&line);
        }
    }
    let status = child
        .wait()
        .map_err(|error| format!("The update stopped: {error}."))?;
    let detail = errors.join().unwrap_or_default();
    if status.success() {
        Ok(())
    } else {
        log::warn!("Install update stopped with {status}:\n{detail}");
        Err(helper_failure(status.code(), &detail))
    }
}

/// After an install, wait for any dictation to end, then start the new VOCO
/// once this one has gone, as the installer's detached launch does.
fn restart_after_install(app: &tauri::AppHandle, version: Version) {
    while crate::tray::dictation_active(app) {
        std::thread::sleep(Duration::from_millis(250));
    }
    let name = version.to_string();
    match spawn_relaunch(std::process::id()) {
        Ok(()) => {
            emit(app, InstallEvent::Restarting { version: name });
            // Give the renderer a moment to show it.
            std::thread::sleep(Duration::from_millis(600));
            app.exit(0);
        }
        Err(error) => {
            log::warn!("Couldn't restart VOCO after the update: {error}");
            emit(
                app,
                InstallEvent::Failed {
                    version: name.clone(),
                    message: format!(
                        "VOCO {name} is installed, but VOCO couldn't restart itself. Quit VOCO and open it again."
                    ),
                },
            );
        }
    }
}

/// A shell in its own session waits up to 10 s for `pid` to exit, then starts
/// the installed VOCO with this desktop's environment. A VOCO that's still
/// running would only take the start as a request to show itself.
fn spawn_relaunch(pid: u32) -> std::io::Result<()> {
    let mut command = relaunch_command(pid, INSTALLED_APP);
    // SAFETY: setsid is async-signal-safe and touches no memory.
    unsafe {
        command.pre_exec(|| {
            if libc::setsid() == -1 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    command.spawn().map(drop)
}

fn relaunch_command(pid: u32, app: &str) -> Command {
    let mut command = Command::new("/bin/sh");
    command
        .arg("-c")
        .arg(r#"i=0; while kill -0 "$1" 2>/dev/null && [ "$i" -lt 100 ]; do sleep 0.1; i=$((i+1)); done; exec "$2""#)
        .arg("voco-relaunch")
        .arg(pid.to_string())
        .arg(app)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    // The new VOCO sets the limit itself, and gives this one back to what it opens.
    crate::core_dumps::allow_again(&mut command);
    command
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_installed_package_updates_itself() {
        let installed = Some(Path::new("/usr/bin/voco"));
        assert_eq!(
            unavailable_reason(false, installed, Some(PackageKind::Deb)),
            None
        );
        assert_eq!(
            unavailable_reason(false, installed, Some(PackageKind::Rpm)),
            None
        );
        assert!(unavailable_reason(true, installed, Some(PackageKind::Deb))
            .unwrap()
            .contains("Snap Store"));
        for build in [Some(Path::new("/home/u/voco/target/release/voco")), None] {
            assert!(unavailable_reason(false, build, Some(PackageKind::Deb)).is_some());
        }
        assert!(unavailable_reason(false, installed, None).is_some());
    }

    #[test]
    fn an_update_folder_voco_cannot_use_says_which_and_what_to_do() {
        let state = std::env::temp_dir().join(format!("voco-no-update-{}", std::process::id()));
        let folder = state.join("voco/update");
        std::fs::create_dir_all(state.join("voco")).unwrap();
        let link = |target: &Path| std::os::unix::fs::symlink(target, &folder).unwrap();
        let told = |why: &str| {
            assert_eq!(
                empty_folder(&state).unwrap_err(),
                format!(
                    "VOCO couldn't prepare its update folder: {} {why}, then try again.",
                    folder.display()
                )
            );
            std::fs::remove_file(&folder).unwrap();
        };
        std::fs::write(&folder, "").unwrap();
        told("isn't a folder. Move it somewhere else");
        link(&state.join("gone"));
        told("is a symbolic link to a folder that isn't there. Put the folder back, or delete the link");
        link(&state);
        told("is a symbolic link or belongs to another user. Delete it");
        std::fs::remove_dir_all(&state).unwrap();
    }

    #[test]
    fn only_a_newer_release_is_installed() {
        assert_eq!(
            target_version("2026.0.66", "2026.0.65")
                .unwrap()
                .to_string(),
            "2026.0.66"
        );
        assert_eq!(
            target_version("2027.0.1", "2026.0.65").unwrap().to_string(),
            "2027.0.1"
        );
        for older_or_same in ["2026.0.65", "2026.0.64", "2025.0.99"] {
            assert!(
                target_version(older_or_same, "2026.0.65").is_err(),
                "{older_or_same}"
            );
        }
        for invalid in [
            "v2026.0.66",
            "voco.2026.0.66",
            "2026.1.66",
            "2026.0.66-beta",
            "../x",
            "",
        ] {
            assert!(target_version(invalid, "2026.0.65").is_err(), "{invalid}");
        }
    }

    #[test]
    fn the_helpers_stages_and_exits_read_as_the_user_should_see_them() {
        assert_eq!(
            stage_event("VOCO-UPDATE verifying", "2026.0.66"),
            Some(InstallEvent::Installing {
                version: "2026.0.66".into()
            })
        );
        assert_eq!(
            stage_event("VOCO-UPDATE installed 2026.0.66", "2026.0.66"),
            None
        );
        assert_eq!(stage_event("Reading package lists...", "2026.0.66"), None);
        assert!(helper_failure(Some(126), "").contains("dismissed"));
        assert_eq!(
            helper_failure(Some(127), ""),
            "Your system didn't allow the update, so nothing was installed."
        );
        assert_eq!(
            helper_failure(Some(10), "noise\nvoco-update-helper: VOCO 2026.0.66 is installed, not older than 2026.0.66\n"),
            "The update was refused: VOCO 2026.0.66 is installed, not older than 2026.0.66. Nothing was installed."
        );
        assert!(
            helper_failure(Some(11), "voco-update-helper: apt-get exited with 100")
                .ends_with("apt-get exited with 100.")
        );
        assert!(helper_failure(None, "").starts_with("The update stopped"));
    }

    #[test]
    fn the_helper_runs_and_reports_its_stages_and_failure() {
        let mut seen = Vec::new();
        let script = "echo 'VOCO-UPDATE verifying'; echo 'VOCO-UPDATE installing'; echo 'voco-update-helper: apt-get exited with 100' >&2; exit 11";
        let result = run_helper_with(
            "/bin/sh",
            &["-c".as_ref(), script.as_ref()],
            &mut |line: &str| {
                seen.push(line.to_string());
            },
        );
        assert_eq!(seen, ["VOCO-UPDATE verifying", "VOCO-UPDATE installing"]);
        assert_eq!(
            result.unwrap_err(),
            "The package manager couldn't install the update: apt-get exited with 100."
        );
        assert!(run_helper_with("/bin/true", &[], &mut |_: &str| {}).is_ok());
        assert!(run_helper_with("/nonexistent/pkexec", &[], &mut |_: &str| {}).is_err());
    }

    #[test]
    fn a_ctrl_c_where_voco_was_started_does_not_reach_the_package_manager() {
        let script = "kill -INT $$; kill -TERM $$; echo 'VOCO-UPDATE installed 2026.0.66'";
        let mut seen = Vec::new();
        let result = run_helper_with(
            "/bin/sh",
            &["-c".as_ref(), script.as_ref()],
            &mut |line: &str| seen.push(line.to_string()),
        );
        assert_eq!(result, Ok(()));
        assert_eq!(seen, ["VOCO-UPDATE installed 2026.0.66"]);
    }

    #[test]
    fn the_package_managers_long_output_is_drained_and_the_reason_kept() {
        // 64 KiB of output, more than a pipe holds, then the helper's reason.
        let script = "head -c 65536 /dev/zero | tr '\\0' x >&2; echo >&2; echo 'VOCO-UPDATE installed 2026.0.66'; echo 'voco-update-helper: apt-get exited with 100' >&2; exit 11";
        let mut seen = Vec::new();
        let result = run_helper_with(
            "/bin/sh",
            &["-c".as_ref(), script.as_ref()],
            &mut |line: &str| {
                seen.push(line.to_string());
            },
        );
        assert_eq!(
            seen,
            ["VOCO-UPDATE installed 2026.0.66"],
            "the helper ran to its end"
        );
        assert_eq!(
            result.unwrap_err(),
            "The package manager couldn't install the update: apt-get exited with 100."
        );
    }

    #[test]
    fn the_package_managers_own_reason_is_shown_and_its_output_logged() {
        // The package manager's output, then the helper's line and exit.
        let fail = |output: &str| {
            let script = "printf '%s\\n' \"$1\" 'voco-update-helper: the package manager exited with exit status: 100' >&2; exit 11";
            let arguments = ["-c", script, "sh", output].map(std::ffi::OsStr::new);
            crate::config::tests::logged(|| {
                run_helper_with("/bin/sh", &arguments, &mut |_: &str| {}).unwrap_err()
            })
        };
        // APT's words for a package on hold, a broken-off dpkg and a lock, then
        // dpkg's for a full disk, and APT 2.8's, 3.0's and 3.2's for a missing
        // dependency.
        for (error, shown) in [
            (
                "E: Held packages were changed and -y was used without --allow-change-held-packages.",
                "Held packages were changed and -y was used without --allow-change-held-packages.",
            ),
            (
                "E: dpkg was interrupted, you must manually run 'dpkg --configure -a' to correct the problem. ",
                "dpkg was interrupted, you must manually run 'dpkg --configure -a' to correct the problem.",
            ),
            (
                "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), is another process using it?",
                "Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), is another process using it?",
            ),
            (
                "dpkg: error processing archive /var/cache/voco-update/9/voco_2_amd64.deb (--unpack):\r\n cannot copy extracted data for './usr/share/voco/blob' to '/usr/share/voco/blob.dpkg-new': failed to write (No space left on device)\r\nErrors were encountered while processing:\r\n /var/cache/voco-update/9/voco_2_amd64.deb\r\nE: Sub-process /usr/bin/dpkg returned an error code (1)",
                "cannot copy extracted data for './usr/share/voco/blob' to '/usr/share/voco/blob.dpkg-new': failed to write (No space left on device).",
            ),
            (
                "The following packages have unmet dependencies:\n voco : Depends: libexample9 (>= 2) but it is not installable\nE: Unable to correct problems, you have held broken packages.",
                "voco : Depends: libexample9 (>= 2) but it is not installable.",
            ),
            (
                "The following packages have unmet dependencies:\n voco : Depends: libexample9 (>= 2) but it is not installable\nE: Unable to correct problems, you have held broken packages.\nE: The following information from --solver 3.0 may provide additional context:\n   Unable to satisfy dependencies. Reached two conflicting decisions:\n   1. voco:amd64=2 is selected as a downgrade\n   2. voco:amd64=2 Depends libexample9 (>= 2)\n      but none of the choices are installable:\n      [no choices]",
                "voco : Depends: libexample9 (>= 2) but it is not installable.",
            ),
            (
                "E: Unable to satisfy dependencies. Reached two conflicting assignments:\n   1. voco:amd64=2 is selected as an upgrade\n   2. voco:amd64=2 Depends libexample9 (>= 2)\n      but none of the choices are installable:\n      [no choices]",
                "Unable to satisfy dependencies.",
            ),
        ] {
            let (message, _) = fail(&format!("Reading package lists...\n{error}"));
            assert_eq!(
                message,
                format!("The package manager couldn't install the update: {shown}")
            );
        }
        // Output with no such line, as DNF's, or a dpkg that gave no reason
        // where VOCO looks for it: the log has what it said.
        for output in [
            "Problem: nothing provides libexample",
            "dpkg: error: 1 expected program not found in PATH or not executable\nE: Sub-process /usr/bin/dpkg returned an error code (2)",
        ] {
            let (message, logged) = fail(output);
            assert_eq!(
                message,
                "The package manager couldn't install the update: the package manager exited with exit status: 100."
            );
            assert!(
                logged.iter().any(|line| line.contains(output)),
                "{logged:?}"
            );
        }
    }

    #[test]
    fn a_session_with_no_password_prompt_is_not_an_account_without_rights() {
        let refused = |said: &str| {
            let script = "printf '%s\\n' \"$1\" >&2; exit 127";
            let arguments = ["-c", script, "sh", said].map(std::ffi::OsStr::new);
            run_helper_with("/bin/sh", &arguments, &mut |_: &str| {}).unwrap_err()
        };
        // pkexec 124 to 127 where no polkit agent runs: without a terminal to
        // ask on, and with one it can't use.
        for said in [
            "Error creating textual authentication agent: Error opening current controlling terminal for the process (`/dev/tty'): No such device or address",
            "Error registering local authentication agent: GDBus.Error:org.freedesktop.PolicyKit1.Error.Failed: An authentication agent already exists for the given subject",
            "Error executing command as another user: No authentication agent found.",
        ] {
            assert_eq!(
                refused(said),
                "No program in this session can ask for an administrator's password, so nothing was installed.",
                "{said}"
            );
        }
        // With one, a wrong password, or an account or a session that may not.
        assert_eq!(
            refused("Error executing command as another user: Not authorized\n\nThis incident has been reported."),
            "Your system didn't allow the update, so nothing was installed."
        );
    }

    #[test]
    fn a_program_renamed_over_is_no_longer_the_one_that_runs() {
        let folder = std::env::temp_dir().join(format!("voco-replaced-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        let (installed, running, new) = (
            folder.join("voco"),
            folder.join("running"),
            folder.join("voco.dpkg-new"),
        );
        std::fs::write(&installed, "old").unwrap();
        // The kernel's link to a running program is another name for its file.
        std::fs::hard_link(&installed, &running).unwrap();
        assert!(!program_replaced(&running, &installed));
        // As dpkg and rpm install a file: written beside it, renamed over it.
        std::fs::write(&new, "new").unwrap();
        std::fs::rename(&new, &installed).unwrap();
        assert!(program_replaced(&running, &installed));
        // Removed, as midway through an upgrade: not installed any more.
        std::fs::remove_file(&installed).unwrap();
        assert!(program_replaced(&running, &installed));
        // Nothing to compare with: as before, a failed helper installed nothing.
        assert!(!program_replaced(&folder.join("none"), &installed));
        // This test's own program is the one that runs.
        assert!(!program_replaced(
            Path::new("/proc/self/exe"),
            &std::env::current_exe().unwrap()
        ));
        std::fs::remove_dir_all(&folder).unwrap();
    }

    /// A gate whose install has downloaded and checked its release.
    fn fetching() -> (Gate, Cancel) {
        let (mut gate, cancel) = (Gate::default(), Cancel::default());
        gate.begin(cancel.clone()).unwrap();
        (gate, cancel)
    }

    #[test]
    fn no_recognition_starts_while_an_update_installs() {
        let start = std::time::Instant::now();
        let later = start + Duration::from_secs(60);
        let (mut gate, _) = fetching();
        gate.start("a", start).unwrap();
        assert_eq!(
            gate.close(false, start + Duration::from_secs(1)),
            Err(Unclosed::Dictating),
            "a session that just started blocks the install"
        );
        // The install it blocked is over once its download is cleared.
        assert!(gate.running());
        assert!(gate.begin(Cancel::default()).is_err());
        gate.abandon();
        assert!(!gate.running());
        let (mut gate, _) = fetching();
        gate.start("a", start).unwrap();
        assert_eq!(
            gate.close(true, later),
            Err(Unclosed::Dictating),
            "dictation the renderer reports blocks the install"
        );
        let (mut gate, _) = fetching();
        gate.start("a", start).unwrap();
        gate.end("a", start);
        assert_eq!(gate.close(false, later), Ok(()));
        assert!(
            gate.start("b", later).is_err(),
            "no session starts during the install"
        );
        gate.reopen();
        gate.start("b", later).unwrap();
        // A session the renderer abandoned, once stale, doesn't block for ever.
        gate.begin(Cancel::default()).unwrap();
        assert_eq!(gate.close(false, later + Duration::from_secs(10)), Ok(()));
        // Ending another session leaves the open one.
        let (mut gate, _) = fetching();
        gate.start("c", start).unwrap();
        gate.end("other", start);
        assert_eq!(gate.close(false, start), Err(Unclosed::Dictating));
    }

    /// `close_when_quiet` on `gate`, one second passing for it from each look
    /// to the next, with `dictating` naming what the renderer reports at each
    /// look, by its number. Returns how often it looked and how often it said
    /// that it waits.
    fn wait_for_quiet(
        gate: &mut Gate,
        patience: Duration,
        mut dictating: impl FnMut(&mut Gate, u32) -> bool,
    ) -> (Result<(), Unclosed>, u32, u32) {
        let start = std::time::Instant::now();
        let (mut looks, mut said) = (0, 0);
        let closed = close_when_quiet(
            || {
                looks += 1;
                let dictating = dictating(gate, looks);
                gate.close(dictating, start + Duration::from_secs(looks.into()))
            },
            || said += 1,
            patience,
            Duration::from_millis(1),
        );
        (closed, looks, said)
    }

    #[test]
    fn a_release_that_is_ready_waits_for_dictation_to_end() {
        let long = Duration::from_secs(60);
        // Nobody dictates: the prompt comes at once, and nothing says it waits.
        let (mut gate, _) = fetching();
        assert_eq!(
            wait_for_quiet(&mut gate, long, |_, _| false),
            (Ok(()), 1, 0)
        );
        // A dictation under way as the checks end keeps its download: the
        // gate closes three seconds after the last look that finds one.
        let (mut gate, _) = fetching();
        assert_eq!(
            wait_for_quiet(&mut gate, long, |gate, look| {
                assert!(gate.running(), "still this install while it waits");
                look < 4
            }),
            (Ok(()), 6, 1)
        );
        assert!(gate.start("b", std::time::Instant::now()).is_err());
    }

    #[test]
    fn the_password_prompt_stays_away_for_a_moment_after_a_dictation() {
        let start = std::time::Instant::now();
        let at = |milliseconds| start + Duration::from_millis(milliseconds);
        let (mut gate, _) = fetching();
        gate.start("a", at(0)).unwrap();
        gate.end("a", at(8_000));
        // Its last text is pasted after its session ended.
        assert_eq!(gate.close(true, at(9_000)), Err(Unclosed::Dictating));
        assert_eq!(
            gate.close(false, at(9_250)),
            Err(Unclosed::Dictating),
            "the app may still be reading the last paste"
        );
        // The next dictation follows within that moment and isn't refused.
        gate.start("b", at(11_000)).unwrap();
        gate.end("b", at(20_000));
        // No look found that one: its end counts.
        assert_eq!(gate.close(false, at(20_250)), Err(Unclosed::Dictating));
        assert_eq!(gate.close(false, at(22_750)), Err(Unclosed::Dictating));
        assert_eq!(gate.close(false, at(23_000)), Ok(()));
        // Cancel counts in that moment too.
        let (mut gate, _) = fetching();
        assert_eq!(gate.close(true, at(0)), Err(Unclosed::Dictating));
        assert!(gate.cancel());
        assert_eq!(gate.close(false, at(250)), Err(Unclosed::Cancelled));
    }

    #[test]
    fn the_wait_for_dictation_can_be_cancelled_and_ends_by_itself() {
        let (mut gate, _) = fetching();
        assert_eq!(
            wait_for_quiet(&mut gate, Duration::from_secs(60), |gate, look| {
                if look == 3 {
                    assert!(gate.cancel(), "Cancel is accepted while it waits");
                }
                true
            }),
            (Err(Unclosed::Cancelled), 3, 1)
        );
        // A dictation that never ends: the install gives up, not installed.
        let (mut gate, _) = fetching();
        let started = std::time::Instant::now();
        let (closed, looks, said) =
            wait_for_quiet(&mut gate, Duration::from_millis(30), |_, _| true);
        assert_eq!((closed, said), (Err(Unclosed::Dictating), 1));
        assert!(looks > 1, "it asked again");
        assert!(started.elapsed() >= Duration::from_millis(30));
        gate.abandon();
        assert!(!gate.running());
    }

    #[test]
    fn cancel_counts_until_the_password_prompt_and_never_after() {
        let now = std::time::Instant::now();
        // No install: nothing to cancel.
        assert!(!Gate::default().cancel());
        // While the release downloads or is checked, Cancel is accepted, and
        // the install then stops short of the prompt: also when it came after
        // the last download, while the signature and checksum were checked.
        let (mut gate, cancel) = fetching();
        assert!(gate.cancel());
        assert!(cancel.is_cancelled());
        assert_eq!(gate.close(false, now), Err(Unclosed::Cancelled));
        // Still that install until its download is cleared: no other starts,
        // and a second Cancel is answered as the first was.
        assert!(gate.begin(Cancel::default()).is_err());
        assert!(gate.cancel());
        gate.abandon();
        assert!(!gate.running());
        gate.start("a", now).unwrap();
        // Cancelled and dictating at once: it was cancelled.
        let (mut gate, _) = fetching();
        assert!(gate.cancel());
        assert_eq!(gate.close(true, now), Err(Unclosed::Cancelled));
        // At the prompt and after, Cancel is refused, so the window never
        // says an install will stop that won't.
        let (mut gate, cancel) = fetching();
        assert_eq!(gate.close(false, now), Ok(()));
        assert!(!gate.cancel());
        assert!(!cancel.is_cancelled());
        gate.installed();
        assert!(!gate.cancel());
    }

    #[test]
    fn one_install_runs_at_a_time_and_none_after_one_that_succeeded() {
        let now = std::time::Instant::now();
        let (mut gate, _) = fetching();
        assert!(gate.running());
        assert_eq!(
            gate.begin(Cancel::default()),
            Err("An update is already being installed.")
        );
        // A download that failed or was cancelled leaves room for the next.
        gate.abandon();
        assert!(!gate.running());
        gate.begin(Cancel::default()).unwrap();
        assert_eq!(gate.close(false, now), Ok(()));
        assert_eq!(
            gate.begin(Cancel::default()),
            Err("An update is already being installed.")
        );
        // Abandoning is for a download: it can't reopen a gate at the prompt.
        gate.abandon();
        assert!(gate.start("a", now).is_err());
        // The helper installed nothing: recognition and Install update are back.
        gate.reopen();
        gate.start("a", now).unwrap();
        gate.end("a", now);
        gate.begin(Cancel::default()).unwrap();
        assert_eq!(gate.close(false, now + FRESH_SESSION), Ok(()));
        // Installed: this VOCO only waits to be replaced. No session starts,
        // no other install does, and a failed restart changes neither, where
        // a second install's refusal used to let recognition start again.
        gate.installed();
        assert!(!gate.running(), "its window can be closed");
        assert_eq!(
            gate.start("b", now),
            Err("VOCO was updated and is restarting. If it doesn't, quit VOCO and open it again.")
        );
        assert_eq!(
            gate.begin(Cancel::default()),
            Err("The update is installed. Quit VOCO and open it again to use it.")
        );
        gate.reopen();
        gate.abandon();
        assert!(gate.start("b", now).is_err());
        assert!(gate.begin(Cancel::default()).is_err());
    }

    #[test]
    fn the_relaunch_waits_for_this_voco_to_exit() {
        let dir = std::env::temp_dir().join(format!("voco-relaunch-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let marker = dir.join("launched");
        let app = dir.join("app.sh");
        std::fs::write(&app, format!("#!/bin/sh\ntouch '{}'\n", marker.display())).unwrap();
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&app, std::fs::Permissions::from_mode(0o755)).unwrap();
        let mut waited_on = Command::new("/bin/sleep").arg("0.5").spawn().unwrap();
        let mut relaunch = relaunch_command(waited_on.id(), app.to_str().unwrap())
            .spawn()
            .unwrap();
        std::thread::sleep(Duration::from_millis(250));
        assert!(!marker.exists(), "launched before the old VOCO exited");
        waited_on.wait().unwrap();
        assert!(relaunch.wait().unwrap().success());
        assert!(marker.exists());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn the_new_voco_starts_with_the_core_limit_this_one_started_with() {
        // The limit is the whole process's, so the rest runs in one of its own.
        let Some(dir) = std::env::var_os("VOCO_RELAUNCH_LIMIT_FIXTURE") else {
            let dir =
                std::env::temp_dir().join(format!("voco-relaunch-limit-{}", std::process::id()));
            std::fs::create_dir_all(&dir).unwrap();
            let status = Command::new(std::env::current_exe().unwrap())
                .args([
                    "--exact",
                    "update_install::tests::the_new_voco_starts_with_the_core_limit_this_one_started_with",
                ])
                .env("VOCO_RELAUNCH_LIMIT_FIXTURE", &dir)
                .stdout(Stdio::null())
                .status()
                .unwrap();
            let _ = std::fs::remove_dir_all(&dir);
            assert!(status.success());
            return;
        };
        // SAFETY: both calls use the live structure they are given.
        unsafe {
            let mut limit = std::mem::zeroed::<libc::rlimit>();
            assert_eq!(libc::getrlimit(libc::RLIMIT_CORE, &raw mut limit), 0);
            limit.rlim_cur = 0;
            assert_eq!(libc::setrlimit(libc::RLIMIT_CORE, &raw const limit), 0);
        }
        let _ = crate::core_dumps::refuse();
        let limits = PathBuf::from(dir).join("limits");
        let app = limits.with_file_name("app.sh");
        let script = format!("#!/bin/sh\ncat /proc/self/limits >'{}'\n", limits.display());
        std::fs::write(&app, script).unwrap();
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&app, std::fs::Permissions::from_mode(0o755)).unwrap();
        // No process has this ID, so the start waits for none.
        let status = relaunch_command(i32::MAX as u32, app.to_str().unwrap()).status();
        assert!(status.unwrap().success());
        let limits = std::fs::read_to_string(&limits).unwrap();
        let line = limits.lines().find(|line| line.contains("core file size"));
        assert_eq!(line.unwrap().split_whitespace().nth(4), Some("0"));
    }

    #[test]
    fn events_serialize_for_the_renderer() {
        let event = InstallEvent::Downloading {
            version: "2026.0.66".into(),
            file: 3,
            files: 3,
            received: 10,
            total: Some(20),
        };
        assert_eq!(
            serde_json::to_value(&event).unwrap(),
            serde_json::json!({"stage":"downloading","version":"2026.0.66","file":3,"files":3,"received":10,"total":20})
        );
        assert_eq!(
            serde_json::to_value(InstallEvent::Failed {
                version: "2026.0.66".into(),
                message: "x".into()
            })
            .unwrap(),
            serde_json::json!({"stage":"failed","version":"2026.0.66","message":"x"})
        );
    }

    /// The whole user-side path against a published release: VOCO's own
    /// addresses, GitHub's redirect to its asset host, the size limits, the
    /// signature by the release key, the checksum and the package's identity.
    #[test]
    #[ignore = "downloads a published release from GitHub: set VOCO_UPDATE_E2E_VERSION and VOCO_UPDATE_E2E_FOLDER"]
    fn a_published_release_downloads_and_verifies() {
        let version = Version::parse(&std::env::var("VOCO_UPDATE_E2E_VERSION").unwrap()).unwrap();
        let state = PathBuf::from(std::env::var("VOCO_UPDATE_E2E_FOLDER").unwrap());
        let folder = update_download::folder(&state).unwrap();
        update_download::clear(&folder).unwrap();
        let kind = package_kind().expect("APT or DNF");
        let mut stages = Vec::new();
        let mut last = None;
        let result = download_and_verify(
            &mut |event| match event {
                InstallEvent::Downloading {
                    file,
                    received,
                    total,
                    ..
                } => last = Some((file, received, total)),
                event => stages.push(event),
            },
            kind,
            &version,
            &folder,
            &Cancel::default(),
        );
        assert!(
            result.is_ok(),
            "{}",
            match result {
                Err(Stop::Failed(message)) => message,
                _ => "cancelled".into(),
            }
        );
        let (file, received, total) = last.unwrap();
        assert_eq!((file, Some(received)), (3, total));
        assert_eq!(
            stages,
            [InstallEvent::Verifying {
                version: version.to_string()
            }]
        );
        eprintln!(
            "verified {} ({received} bytes) in {}",
            kind.asset_name(&version),
            folder.display()
        );
    }
}
