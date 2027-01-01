//! Clipboard helpers that report what they serve. In the foreground, xclip
//! prints a line each time it has answered a request for its selection's
//! contents; TARGETS queries, which list formats, don't count. On GNOME this
//! tells VOCO when the focused app has read a paste. On X11, where another
//! program's read can't be told from the app's, the next copy waits for one.
//!
//! That is xclip 0.13 as released, which Ubuntu and Debian ship. Fedora builds
//! xclip from later source, which reports differently with `-verbose`. It never
//! says it waits for request number 1, the line 0.13 prints before any request
//! arrives; and it counts TARGETS queries as answered requests, so its counts
//! can't tell a read from an app asking which formats there are. But it has
//! `-debug`, which also names what each request asked for, and VOCO starts any
//! xclip whose help lists that option with it (report_option). Both say
//! "Waiting for selection requests" once they have asked the X server for the
//! selection, and that line is what VOCO takes as owning it. A helper that
//! names neither request 1 nor what it is asked for proves with its answers
//! only that the X server has the new owner: VOCO never takes one for a read
//! (Progress::reads_only), and the paste keeps its fixed settle. No xclip
//! reports the text, but the later ones name the window that asked by its
//! title, so never log what a helper reports.
//!
//! Each helper keeps its selection until another owner takes it, as a forked
//! xclip does, and outlives VOCO: the pipe it reports on always has a reader
//! (report_pipe), so a request after VOCO has gone still gets the text. A
//! thread per helper writes its text, reads its reports to the end and reaps it.

use std::io::{BufRead, BufReader, Write};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::process::{Child, Stdio};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use crate::process_runner;

/// Answered requests remembered per helper. Later ones don't matter: a paste
/// waits for the first read after its keys. On Wayland each clipboard manager
/// can read a copy before them, in every format it offers.
const TRACKED_REQUESTS: usize = 32;
/// An xclip prints its help within milliseconds; this only bounds a hang.
const HELP_TIMEOUT: Duration = Duration::from_secs(1);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Selection {
    Clipboard,
    Primary,
}

impl Selection {
    pub(crate) fn as_str(self) -> &'static str {
        match self {
            Self::Clipboard => "clipboard",
            Self::Primary => "primary",
        }
    }
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) enum OwnerError {
    /// The helper never started, so the selection didn't change.
    Spawn(String),
    /// The helper started; it may have taken the selection.
    Failed(String),
}

impl std::fmt::Display for OwnerError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Spawn(message) | Self::Failed(message) => formatter.write_str(message),
        }
    }
}

/// A read VOCO saw after a paste's Insert press, `inserted`, and how long after
/// it. The helper doesn't say which program read.
#[derive(Debug, Clone, Copy, PartialEq)]
pub(crate) struct SelectionRead {
    pub selection: Selection,
    pub inserted: Instant,
    pub after: Duration,
    /// How many reads the helpers answered before it, up to `inserted`.
    pub earlier: usize,
}

#[derive(Default)]
struct Progress {
    owned: bool,
    /// `served` has reads of the contents alone: the helper said it waits for
    /// request number 1, as xclip 0.13 does before any request arrives, which
    /// counts nothing else, or it names what each request asked for. Without
    /// either its counts include TARGETS queries.
    reads_only: bool,
    /// The helper closed its reports, so it has exited or is about to.
    finished: bool,
    /// When another program took the selection the helper owned: it then exits.
    lost: Option<Instant>,
    /// When VOCO saw each of the first answered requests.
    served: Vec<Instant>,
    /// And the latest one, however many there were.
    answered: Option<Instant>,
}

impl Progress {
    /// Whether the selection still has the text.
    fn held(&self) -> bool {
        self.lost.is_none() && !self.finished
    }
}

/// What one line of a helper's report says.
#[derive(Debug, PartialEq, Eq)]
enum Report {
    /// It will name what each request asks for.
    NamesTargets,
    /// What the request it answers now asks for.
    AskedFor(Asked),
    /// It has asked the X server for the selection.
    Owns,
    /// It waits for request number N, so it has answered N - 1.
    WaitsFor(u64),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Asked {
    /// Which formats there are, or GTK's own, which a GTK 3 text view tries
    /// before it asks for the text it pastes.
    Formats,
    Contents,
}

impl Report {
    fn parse(line: &[u8]) -> Option<Self> {
        let line = std::str::from_utf8(line).ok()?.trim();
        if line == "Waiting for selection requests, Control-C to quit" {
            return Some(Self::Owns);
        }
        if line == "xclip: debug: Debugging enabled." {
            return Some(Self::NamesTargets);
        }
        if let Some(target) = line.strip_prefix("xclib: debug: target: ") {
            return Some(Self::AskedFor(match target {
                "TARGETS" | "GTK_TEXT_BUFFER_CONTENTS" => Asked::Formats,
                _ => Asked::Contents,
            }));
        }
        line.strip_prefix("Waiting for selection request number ")?
            .parse()
            .ok()
            .map(Self::WaitsFor)
    }
}

/// The option that has `program`, an xclip, report what it answers: `-debug`
/// where its help lists it. xclip 0.13 as released has no such option and would
/// take it for a file to read. Asked once for each program.
fn report_option(program: &str) -> &'static str {
    static KNOWN: Mutex<Vec<(String, &'static str)>> = Mutex::new(Vec::new());
    let mut known = KNOWN
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner);
    if let Some((_, option)) = known.iter().find(|(name, _)| name == program) {
        return option;
    }
    let help = process_runner::command(program)
        .arg("-help")
        .spawn()
        .map_err(|error| error.to_string())
        .and_then(|child| process_runner::wait_with_output(child, HELP_TIMEOUT, 64 * 1024));
    let Ok(help) = help else {
        // The next copy asks again.
        return "-verbose";
    };
    let lists_debug = [help.stdout, help.stderr].iter().any(|help| {
        String::from_utf8_lossy(help)
            .lines()
            .any(|line| line.split_whitespace().next() == Some("-debug"))
    });
    let option = if lists_debug { "-debug" } else { "-verbose" };
    known.push((program.to_string(), option));
    option
}

struct Helper {
    selection: Selection,
    /// `None` where VOCO holds the selection itself.
    pid: Option<libc::pid_t>,
}

struct Shared {
    progress: Mutex<Vec<Progress>>,
    changed: Condvar,
    /// What the next reader gets of the selections that VOCO holds itself.
    text: Mutex<Arc<str>>,
}

/// The helpers of one paste, CLIPBOARD first, then PRIMARY.
pub(crate) struct SelectionOwners {
    shared: Arc<Shared>,
    helpers: Vec<Helper>,
}

impl SelectionOwners {
    pub(crate) fn new() -> Self {
        Self {
            shared: Arc::new(Shared {
                progress: Mutex::new(Vec::new()),
                changed: Condvar::new(),
                text: Mutex::default(),
            }),
            helpers: Vec::new(),
        }
    }

    fn progress(&self) -> MutexGuard<'_, Vec<Progress>> {
        // The guarded data is plain bookkeeping a panicked reader can't corrupt.
        self.shared
            .progress
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }

    /// The selections VOCO holds itself with `text` (wayland_selection.rs),
    /// which tell of every read through the notes.
    pub(crate) fn voco(selections: [Selection; 2], text: &str) -> (Self, SelectionNotes) {
        let mut owners = Self::new();
        for selection in selections {
            owners.helpers.push(Helper {
                selection,
                pid: None,
            });
            owners.progress().push(Progress {
                owned: true,
                reads_only: true,
                ..Progress::default()
            });
        }
        let notes = SelectionNotes {
            shared: Arc::clone(&owners.shared),
            selections,
        };
        owners.change_text(text);
        (owners, notes)
    }

    /// Gives `text` from now on out of the selections that still have a copy
    /// VOCO holds itself, and returns these. A helper's text stays as it is.
    pub(crate) fn change_text(&self, text: &str) -> Vec<Selection> {
        *self
            .shared
            .text
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner) = text.into();
        self.helpers
            .iter()
            .zip(self.progress().iter())
            .filter(|(helper, progress)| helper.pid.is_none() && progress.held())
            .map(|(helper, _)| helper.selection)
            .collect()
    }

    /// Starts `program`, an xclip, owning `selection` with `text`, and returns
    /// once it owns the selection.
    pub(crate) fn own(
        &mut self,
        program: &str,
        selection: Selection,
        text: &[u8],
        timeout: Duration,
    ) -> Result<(), OwnerError> {
        let (reports, helper_reader, helper_writer) = report_pipe().map_err(|error| {
            OwnerError::Spawn(format!("Could not start the input helper: {error}"))
        })?;
        let mut command = process_runner::command(program);
        command
            .args([
                report_option(program),
                "-selection",
                selection.as_str(),
                "-in",
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::from(helper_reader))
            .stderr(Stdio::from(helper_writer));
        let spawned = command.spawn();
        // The command holds this process's copies of the helper's ends: with
        // the write end still open here, the reports would never end.
        drop(command);
        let mut child = spawned.map_err(|error| {
            OwnerError::Spawn(format!("Could not start the input helper: {error}"))
        })?;
        let index = {
            let mut progress = self.progress();
            progress.push(Progress::default());
            progress.len() - 1
        };
        let pid = child.id() as libc::pid_t;
        self.helpers.push(Helper {
            selection,
            pid: Some(pid),
        });
        let (input, reports) = (child.stdin.take(), Some(std::fs::File::from(reports)));
        let child = Arc::new(Mutex::new(Some(child)));
        let shared = Arc::clone(&self.shared);
        let owned_child = Arc::clone(&child);
        let text = text.to_vec();
        let started = std::thread::Builder::new()
            .name("voco-selection-owner".to_string())
            .spawn(move || serve(shared, index, input, reports, text, owned_child));
        if let Err(error) = started {
            if let Some(mut child) = child
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .take()
            {
                let _ = child.kill();
                let _ = child.wait();
            }
            self.progress()[index].finished = true;
            return Err(OwnerError::Failed(format!(
                "Could not watch the input helper: {error}"
            )));
        }
        self.wait_owned(index, timeout)
    }

    fn wait_owned(&self, index: usize, timeout: Duration) -> Result<(), OwnerError> {
        let deadline = Instant::now() + timeout;
        let mut progress = self.progress();
        loop {
            if progress[index].owned {
                return Ok(());
            }
            if progress[index].finished {
                return Err(OwnerError::Failed(
                    "The input helper exited before it owned the selection.".into(),
                ));
            }
            let left = deadline.saturating_duration_since(Instant::now());
            if left.is_zero() {
                if let Some(pid) = self.helpers[index].pid {
                    // Unreaped until `finished` is set, which needs this lock,
                    // so the group can't be another process's.
                    // SAFETY: kill only signals the helper's own process group.
                    unsafe { libc::kill(-pid, libc::SIGKILL) };
                }
                return Err(OwnerError::Failed(format!(
                    "The input helper didn't own the selection within {} ms.",
                    timeout.as_millis()
                )));
            }
            progress = self
                .shared
                .changed
                .wait_timeout(progress, left)
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .0;
        }
    }

    /// Waits up to `timeout` until the two copies have been read `reads` times.
    pub(crate) fn wait_reads(&self, reads: usize, timeout: Duration) {
        let deadline = Instant::now() + timeout;
        let mut progress = self.progress();
        loop {
            let read: usize = progress.iter().map(|progress| progress.served.len()).sum();
            let left = deadline.saturating_duration_since(Instant::now());
            if read >= reads || left.is_zero() || progress.iter().any(|progress| progress.finished)
            {
                return;
            }
            progress = self
                .shared
                .changed
                .wait_timeout(progress, left)
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .0;
        }
    }

    /// How often the two copies had been read by `at`.
    pub(crate) fn reads_by(&self, at: Instant) -> usize {
        let progress = self.progress();
        let reads = progress.iter().flat_map(|progress| &progress.served);
        reads.filter(|&&read| read <= at).count()
    }

    /// Reads of its contents the CLIPBOARD helper had answered by `at`: none
    /// for a helper whose counts include TARGETS queries.
    pub(crate) fn clipboard_served_by(&self, at: Instant) -> usize {
        let progress = self.progress();
        self.helpers
            .iter()
            .zip(progress.iter())
            .filter(|(helper, progress)| {
                helper.selection == Selection::Clipboard && progress.reads_only
            })
            .map(|(_, progress)| progress.served.iter().filter(|&&t| t <= at).count())
            .sum()
    }

    /// Waits up to `timeout` until the CLIPBOARD helper has answered a request,
    /// and returns how long that took, or None if it didn't in time. Any
    /// request will do, a TARGETS query too: it came through the X server, so
    /// the server has the new owner.
    pub(crate) fn wait_clipboard_served(&self, timeout: Duration) -> Option<Duration> {
        let started = Instant::now();
        let deadline = started + timeout;
        let mut progress = self.progress();
        loop {
            let served = self
                .helpers
                .iter()
                .zip(progress.iter())
                .any(|(helper, progress)| {
                    helper.selection == Selection::Clipboard && !progress.served.is_empty()
                });
            if served {
                return Some(started.elapsed());
            }
            let left = deadline.saturating_duration_since(Instant::now());
            let clipboard_gone =
                self.helpers
                    .iter()
                    .zip(progress.iter())
                    .all(|(helper, progress)| {
                        helper.selection != Selection::Clipboard || progress.finished
                    });
            if left.is_zero() || clipboard_gone {
                return None;
            }
            progress = self
                .shared
                .changed
                .wait_timeout(progress, left)
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .0;
        }
    }

    /// Waits up to `timeout` until the X server has every new owner. `before`
    /// says who owned CLIPBOARD and PRIMARY, in that order, before the copy, and
    /// `owners_now` asks the server who does. A clipboard manager can own a
    /// selection before the copy and take it back after, so a helper that has
    /// answered a request or lost its selection was the owner too, whoever is
    /// now.
    pub(crate) fn wait_switched(
        &self,
        before: [u32; 2],
        owners_now: impl Fn() -> Option<[u32; 2]>,
        timeout: Duration,
    ) {
        let deadline = Instant::now() + timeout;
        // The request is usually there within half a millisecond.
        let mut pause = Duration::from_micros(200);
        while let Some(now) = owners_now() {
            let late = self
                .helpers
                .iter()
                .zip(self.progress().iter())
                .any(|(helper, progress)| {
                    let selection = helper.selection as usize;
                    now[selection] == before[selection]
                        && progress.served.is_empty()
                        && !progress.finished
                });
            if !late || Instant::now() >= deadline {
                return;
            }
            std::thread::sleep(pause);
            pause = (pause * 2).min(Duration::from_millis(5));
        }
    }

    /// Waits up to `timeout` from `inserted`, the Insert press, until the app
    /// has read a selection, and says which. The clipboard manager reads each new
    /// CLIPBOARD once: where that read hasn't come by the Insert press, the
    /// first one after it doesn't count. None without a read in time, and at
    /// once where the helpers can't tell of one.
    pub(crate) fn wait_app_read(&self, inserted: Instant, timeout: Duration) -> Option<Selection> {
        let deadline = inserted + timeout;
        let mut progress = self.progress();
        loop {
            let read = self
                .helpers
                .iter()
                .zip(progress.iter())
                .filter(|(_, progress)| progress.reads_only)
                .find(|(helper, progress)| {
                    let managers = usize::from(helper.selection == Selection::Clipboard);
                    progress.served.iter().skip(managers).any(|&t| t > inserted)
                });
            if let Some((helper, _)) = read {
                return Some(helper.selection);
            }
            let left = deadline.saturating_duration_since(Instant::now());
            let none_can_tell = progress
                .iter()
                .all(|progress| progress.finished || !progress.reads_only);
            if left.is_zero() || none_can_tell {
                return None;
            }
            progress = self
                .shared
                .changed
                .wait_timeout(progress, left)
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .0;
        }
    }

    /// Whether a helper has answered any request after `inserted`, one for the
    /// formats too, which an xclip of later source counts.
    pub(crate) fn asked_since(&self, inserted: Instant) -> bool {
        let progress = self.progress();
        progress.iter().any(|one| one.answered > Some(inserted))
    }

    /// When another program first took a selection these helpers held.
    pub(crate) fn lost(&self) -> Option<Instant> {
        self.progress()
            .iter()
            .filter_map(|progress| progress.lost)
            .min()
    }

    /// Whether another program has taken a selection these helpers held.
    pub(crate) fn lost_a_selection(&self) -> bool {
        self.lost().is_some()
    }

    /// Whether no helper holds its selection any more, so nobody can still read
    /// the text.
    pub(crate) fn all_gone(&self) -> bool {
        self.progress().iter().all(|progress| progress.finished)
    }

    /// How many reads of the text the helpers have answered, by any program,
    /// the ones that have gone since included, or None where a helper's counts
    /// include TARGETS queries.
    pub(crate) fn reads(&self) -> Option<usize> {
        let progress = self.progress();
        let all_tell = progress.iter().all(|progress| progress.reads_only);
        (all_tell && !progress.is_empty())
            .then(|| progress.iter().map(|progress| progress.served.len()).sum())
    }

    /// The first read either helper answered after `inserted`, the Insert
    /// press, waiting up to `timeout` from then. A helper whose counts include
    /// TARGETS queries tells of no read, and nothing waits for one.
    pub(crate) fn read_after(&self, inserted: Instant, timeout: Duration) -> Option<SelectionRead> {
        let deadline = inserted + timeout;
        let mut progress = self.progress();
        loop {
            let first = self
                .helpers
                .iter()
                .zip(progress.iter())
                .filter(|(_, progress)| progress.reads_only)
                .filter_map(|(helper, progress)| {
                    let served = progress.served.iter().find(|&&t| t > inserted)?;
                    Some((*served, helper.selection))
                })
                .min_by_key(|(served, _)| *served);
            if let Some((served, selection)) = first {
                let answers = progress.iter().flat_map(|progress| &progress.served);
                return Some(SelectionRead {
                    selection,
                    inserted,
                    after: served - inserted,
                    earlier: answers.filter(|&&t| t <= inserted).count(),
                });
            }
            let left = deadline.saturating_duration_since(Instant::now());
            let none_can_tell = progress
                .iter()
                .all(|progress| progress.finished || !progress.reads_only);
            if left.is_zero() || none_can_tell {
                return None;
            }
            progress = self
                .shared
                .changed
                .wait_timeout(progress, left)
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .0;
        }
    }
}

/// What becomes of selections that VOCO holds itself, as their thread sees it:
/// the part of a helper's reports, by each selection's place.
#[derive(Clone)]
pub(crate) struct SelectionNotes {
    shared: Arc<Shared>,
    selections: [Selection; 2],
}

impl SelectionNotes {
    fn progress(&self) -> MutexGuard<'_, Vec<Progress>> {
        self.shared
            .progress
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }

    /// What a program that asks now gets.
    pub(crate) fn text(&self) -> Arc<str> {
        let text = self.shared.text.lock();
        Arc::clone(&text.unwrap_or_else(std::sync::PoisonError::into_inner))
    }

    /// A program has all of the text.
    pub(crate) fn served(&self, index: usize) {
        let served = &mut self.progress()[index].served;
        if served.len() < TRACKED_REQUESTS {
            served.push(Instant::now());
        }
        self.shared.changed.notify_all();
    }

    /// Another program took the selection.
    pub(crate) fn lost(&self, index: usize) {
        self.progress()[index].lost.get_or_insert_with(Instant::now);
        self.shared.changed.notify_all();
    }

    /// Nobody can read the text from VOCO any more.
    pub(crate) fn gone(&self, index: usize) {
        self.progress()[index].finished = true;
        self.shared.changed.notify_all();
    }

    /// Whether the selection still has the text.
    pub(crate) fn holds(&self, index: usize) -> bool {
        self.progress()[index].held()
    }

    /// The selections that still have it.
    pub(crate) fn held(&self) -> Vec<Selection> {
        (0..self.selections.len())
            .filter(|&index| self.holds(index))
            .map(|index| self.selections[index])
            .collect()
    }
}

/// The pipe a helper reports on: this process's read end, then the helper's
/// standard output and standard error. A helper must outlive VOCO, still
/// holding the text, and a report written once VOCO has gone would kill it
/// with SIGPIPE. So the helper holds a read end itself, as the standard output
/// xclip never uses: the pipe then always has a reader. Its write end doesn't
/// block, so reports nobody reads any more are dropped once the pipe is full.
/// Ignoring the signal in the helper instead would need a step between fork
/// and exec, and with one the standard library forks this whole process for
/// every helper rather than spawning it.
fn report_pipe() -> std::io::Result<(OwnedFd, OwnedFd, OwnedFd)> {
    let mut ends = [0; 2];
    // SAFETY: pipe2 fills the two descriptors it is given room for.
    if unsafe { libc::pipe2(ends.as_mut_ptr(), libc::O_CLOEXEC) } != 0 {
        return Err(std::io::Error::last_os_error());
    }
    // SAFETY: both descriptors are new and owned by nothing else.
    let (reader, writer) =
        unsafe { (OwnedFd::from_raw_fd(ends[0]), OwnedFd::from_raw_fd(ends[1])) };
    // SAFETY: fcntl only changes the flags of the description `writer` owns.
    if unsafe { libc::fcntl(writer.as_raw_fd(), libc::F_SETFL, libc::O_NONBLOCK) } != 0 {
        return Err(std::io::Error::last_os_error());
    }
    let helper_reader = reader.try_clone()?;
    Ok((reader, helper_reader, writer))
}

/// Writes the text, then reads the helper's reports until it exits, and reaps it.
fn serve(
    shared: Arc<Shared>,
    index: usize,
    input: Option<std::process::ChildStdin>,
    reports: Option<std::fs::File>,
    text: Vec<u8>,
    child: Arc<Mutex<Option<Child>>>,
) {
    // xclip reads all of its input before it takes the selection. A helper that
    // fails first closes its end; the error then shows as an early exit.
    if let Some(mut input) = input {
        let _ = input.write_all(&text);
    }
    // Of a helper that names what it is asked for: whether it does, and what the
    // request asked that it counts next.
    let (mut names_targets, mut asked) = (false, None);
    if let Some(reports) = reports {
        for line in BufReader::new(reports).split(b'\n') {
            let Ok(line) = line else { break };
            let Some(report) = Report::parse(&line) else {
                continue;
            };
            let now = Instant::now();
            let mut progress = shared
                .progress
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner);
            let helper = &mut progress[index];
            match report {
                Report::NamesTargets => {
                    names_targets = true;
                    helper.reads_only = true;
                }
                Report::AskedFor(what) => asked = Some(what),
                Report::Owns => helper.owned = true,
                // xclip 0.13 names request 1 before any request arrives.
                Report::WaitsFor(1) => {
                    helper.owned = true;
                    helper.reads_only = true;
                }
                Report::WaitsFor(_) => {
                    helper.answered = Some(now);
                    let what = asked.take();
                    helper.reads_only &= !names_targets || what.is_some();
                    if what != Some(Asked::Formats) && helper.served.len() < TRACKED_REQUESTS {
                        helper.served.push(now);
                    }
                }
            }
            drop(progress);
            shared.changed.notify_all();
        }
    }
    let mut progress = shared
        .progress
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner);
    let helper = &mut progress[index];
    helper.finished = true;
    helper.lost = helper.owned.then(Instant::now);
    drop(progress);
    shared.changed.notify_all();
    if let Some(mut child) = child
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
        .take()
    {
        let _ = child.wait();
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use std::path::{Path, PathBuf};

    /// A stand-in for `xclip -verbose -selection S -in`: it adds S to `order`,
    /// keeps its input in `S.text`, reports that it owns S, then answers one
    /// request for the contents each time `S.serve` appears and one TARGETS
    /// query each time `S.query` appears, and exits when `S.clear` appears, as
    /// on SelectionClear. It reports as xclip 0.13 does: it names request 1
    /// before any arrives, and a TARGETS query isn't counted. With the files
    /// `later` and `debug` in its folder it reports as xclips built from later
    /// source do (later_xclip, fedoras_xclip).
    /// It also exits once its folder is gone or after about 10 s, so a stand-in
    /// never outlives its test: one left polling would load the whole machine.
    pub(crate) fn fake_xclip(name: &str) -> PathBuf {
        let directory = std::env::temp_dir().join(format!(
            "voco-{name}-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir(&directory).unwrap();
        let program = directory.join("xclip");
        write_program(
            &program,
            r#"#!/bin/sh
dir=${0%/*} selection=$3 debug=
if [ "$1" = -help ]; then
  echo "      -verbose     running commentary"
  [ -e "$dir/debug" ] && echo "      -debug       garrulous verbiage (foreground)"
  exit 0
elif [ "$1" = -debug ]; then
  [ -e "$dir/debug" ] || exit 1
  debug=1
  echo "xclip: debug: Debugging enabled."
fi >&2
echo "$selection" >> "$dir/order"
cat > "$dir/$selection.text" || exit 1
[ -e "$dir/$selection.fail" ] && exit 1
# Leaves the next helper unable to start, once this one has the text.
[ -e "$dir/$selection.unexec" ] && chmod -x "$0"

echo "Waiting for selection requests, Control-C to quit" >&2
number=1 polls=0
[ -e "$dir/later" ] || echo "  Waiting for selection request number $number" >&2
while [ -d "$dir" ] && [ ! -e "$dir/$selection.clear" ] && [ "$polls" -lt 5000 ]; do
  for asked in query serve; do
    [ -e "$dir/$selection.$asked" ] || continue
    rm -f "${dir:?}/$selection.$asked"
    target=UTF8_STRING
    if [ "$asked" = query ]; then
      [ -e "$dir/later" ] || continue
      target=TARGETS
    fi
    [ -n "$debug" ] && echo "xclib: debug: target: $target" >&2
    number=$((number + 1))
    echo "  Waiting for selection request number $number" >&2
  done
  polls=$((polls + 1))
  sleep 0.002
done
"#,
        );
        program
    }

    /// The same stand-in reporting as an xclip built from source later than
    /// 0.13 does with `-verbose`: it never names request 1, and it counts a
    /// TARGETS query as an answered request.
    pub(crate) fn later_xclip(name: &str) -> PathBuf {
        let program = fake_xclip(name);
        std::fs::write(program.with_file_name("later"), b"").unwrap();
        program
    }

    /// The xclip Fedora ships: that one with a `-debug`, which names what each
    /// request asks for.
    pub(crate) fn fedoras_xclip(name: &str) -> PathBuf {
        let program = later_xclip(name);
        std::fs::write(program.with_file_name("debug"), b"").unwrap();
        program
    }

    /// Writes an executable that this process never holds open for writing.
    /// Tests run in parallel threads, and a thread that forks while another
    /// writes the file gives its child that descriptor until the child execs;
    /// the kernel won't run a file open for writing, so spawning the stand-in
    /// would fail with ETXTBSY. A child process writes it instead.
    fn write_program(path: &Path, contents: &str) {
        let mut writer = std::process::Command::new("/bin/sh")
            .args(["-c", "cat > \"$1\" && chmod 755 \"$1\"", "write-program"])
            .arg(path)
            .stdin(Stdio::piped())
            .spawn()
            .unwrap();
        writer
            .stdin
            .take()
            .unwrap()
            .write_all(contents.as_bytes())
            .unwrap();
        assert!(writer.wait().unwrap().success());
    }

    pub(crate) fn signal(program: &Path, selection: Selection, what: &str) {
        std::fs::write(
            program.with_file_name(format!("{}.{what}", selection.as_str())),
            b"",
        )
        .unwrap();
    }

    fn wait_until(mut done: impl FnMut() -> bool) {
        let deadline = Instant::now() + Duration::from_secs(5);
        while !done() {
            assert!(Instant::now() < deadline, "timed out");
            std::thread::sleep(Duration::from_millis(1));
        }
    }

    fn own_both(program: &Path, text: &[u8]) -> SelectionOwners {
        let mut owners = SelectionOwners::new();
        for selection in [Selection::Clipboard, Selection::Primary] {
            owners
                .own(
                    program.to_str().unwrap(),
                    selection,
                    text,
                    Duration::from_secs(5),
                )
                .unwrap();
        }
        owners
    }

    fn release(program: &Path) {
        for selection in [Selection::Clipboard, Selection::Primary] {
            signal(program, selection, "clear");
        }
    }

    /// Releases both selections, waits until every helper has exited, then
    /// removes the stand-in's folder.
    fn finish(owners: &SelectionOwners, program: &Path) {
        release(program);
        for helper in &owners.helpers {
            let proc_path = PathBuf::from(format!("/proc/{}", helper.pid.unwrap()));
            wait_until(|| !proc_path.exists());
        }
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    #[test]
    fn the_app_read_is_the_first_answer_after_the_insert_press_not_the_earlier_one() {
        let program = fake_xclip("selection-read");
        let owners = own_both(&program, b"Synthetic phrase.");
        assert_eq!(
            std::fs::read(program.with_file_name("clipboard.text")).unwrap(),
            b"Synthetic phrase."
        );
        // Mutter's clipboard manager reads each new CLIPBOARD once.
        signal(&program, Selection::Clipboard, "serve");
        wait_until(|| owners.clipboard_served_by(Instant::now()) == 1);
        let inserted = Instant::now();
        std::thread::sleep(Duration::from_millis(20));
        assert_eq!(owners.read_after(inserted, Duration::from_millis(15)), None);
        signal(&program, Selection::Clipboard, "serve");
        let read = owners.read_after(inserted, Duration::from_secs(5)).unwrap();
        assert_eq!(read.selection, Selection::Clipboard);
        assert!(read.after >= Duration::from_millis(20));
        finish(&owners, &program);
    }

    #[test]
    fn a_format_query_is_no_read() {
        let program = fake_xclip("selection-query");
        let _folder = Folder(program.parent().unwrap().to_path_buf());
        let owners = own_both(&program, b"text");
        let inserted = Instant::now();
        signal(&program, Selection::Clipboard, "query");
        wait_until(|| !program.with_file_name("clipboard.query").exists());
        assert_eq!(owners.read_after(inserted, Duration::from_millis(30)), None);
        assert_eq!(owners.clipboard_served_by(Instant::now()), 0);
        finish(&owners, &program);
    }

    #[test]
    fn an_xclip_from_later_source_owns_without_naming_request_one() {
        let program = later_xclip("selection-later");
        let _folder = Folder(program.parent().unwrap().to_path_buf());
        let mut owners = SelectionOwners::new();
        let started = Instant::now();
        for selection in [Selection::Primary, Selection::Clipboard] {
            owners
                .own(
                    program.to_str().unwrap(),
                    selection,
                    b"Synthetic phrase.",
                    Duration::from_secs(2),
                )
                .unwrap();
        }
        let elapsed = started.elapsed();
        assert!(elapsed < Duration::from_secs(1), "{elapsed:?}");
        assert_eq!(
            std::fs::read(program.with_file_name("clipboard.text")).unwrap(),
            b"Synthetic phrase."
        );
        finish(&owners, &program);
    }

    #[test]
    fn an_xclip_that_counts_format_queries_proves_the_owner_but_tells_of_no_read() {
        let program = later_xclip("selection-later-counts");
        let _folder = Folder(program.parent().unwrap().to_path_buf());
        let owners = own_both(&program, b"text");
        // Mutter asks the new CLIPBOARD which formats it has: the X server has
        // the new owner, and that is all this answer says.
        let answer = program.clone();
        let mutter = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(20));
            signal(&answer, Selection::Clipboard, "query");
        });
        let waited = owners
            .wait_clipboard_served(Duration::from_secs(5))
            .unwrap();
        assert!(waited >= Duration::from_millis(20), "{waited:?}");
        mutter.join().unwrap();
        assert_eq!(owners.clipboard_served_by(Instant::now()), 0);
        // The app's own query and read after the Insert press are counted
        // alike, so neither is taken for the read, and nothing waits for one.
        let inserted = Instant::now();
        signal(&program, Selection::Clipboard, "query");
        wait_until(|| !program.with_file_name("clipboard.query").exists());
        signal(&program, Selection::Clipboard, "serve");
        wait_until(|| !program.with_file_name("clipboard.serve").exists());
        std::thread::sleep(Duration::from_millis(20));
        let started = Instant::now();
        assert_eq!(owners.read_after(inserted, Duration::from_secs(5)), None);
        assert!(started.elapsed() < Duration::from_secs(1));
        assert!(owners.asked_since(inserted) && !owners.asked_since(Instant::now()));
        finish(&owners, &program);
    }

    #[test]
    fn an_xclip_that_names_what_it_is_asked_for_tells_of_reads_alone() {
        let program = fedoras_xclip("selection-debug");
        let _folder = Folder(program.parent().unwrap().to_path_buf());
        let owners = own_both(&program, b"Synthetic phrase.");
        assert_eq!(
            std::fs::read(program.with_file_name("clipboard.text")).unwrap(),
            b"Synthetic phrase."
        );
        // Nobody has asked for anything, and the helpers can tell.
        assert_eq!(owners.reads(), Some(0));
        let inserted = Instant::now();
        signal(&program, Selection::Clipboard, "query");
        wait_until(|| !program.with_file_name("clipboard.query").exists());
        assert_eq!(owners.read_after(inserted, Duration::from_millis(30)), None);
        assert_eq!(owners.reads(), Some(0));
        signal(&program, Selection::Clipboard, "serve");
        let read = owners.read_after(inserted, Duration::from_secs(5)).unwrap();
        assert_eq!(read.selection, Selection::Clipboard);
        assert!(read.after >= Duration::from_millis(30));
        assert_eq!(owners.reads(), Some(1));
        finish(&owners, &program);
    }

    #[test]
    fn an_xclip_is_asked_to_name_requests_only_where_its_help_has_the_option() {
        for (program, option) in [
            (fake_xclip("option-released"), "-verbose"),
            (later_xclip("option-later"), "-verbose"),
            (fedoras_xclip("option-fedora"), "-debug"),
        ] {
            assert_eq!(report_option(program.to_str().unwrap()), option);
            // It was asked once: the answer stays, whatever is there now.
            std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
            assert_eq!(report_option(program.to_str().unwrap()), option);
        }
        assert_eq!(report_option("/nonexistent/voco-test-xclip"), "-verbose");
    }

    #[test]
    fn a_copy_voco_holds_waits_for_the_reads_it_expects_and_no_longer() {
        let (owners, notes) =
            SelectionOwners::voco([Selection::Clipboard, Selection::Primary], "text");
        let long = Duration::from_secs(60);
        owners.wait_reads(0, long);
        let started = Instant::now();
        owners.wait_reads(1, Duration::from_millis(30));
        assert!(started.elapsed() >= Duration::from_millis(30));
        std::thread::scope(|scope| {
            scope.spawn(|| {
                notes.served(0);
                std::thread::sleep(Duration::from_millis(30));
                notes.served(1);
            });
            owners.wait_reads(2, long);
            assert_eq!(owners.reads(), Some(2));
        });
        // Nobody can read a copy that is gone.
        notes.gone(0);
        owners.wait_reads(3, long);
    }

    #[test]
    fn the_lines_of_a_report_are_told_apart() {
        assert_eq!(
            Report::parse(b"Waiting for selection requests, Control-C to quit"),
            Some(Report::Owns)
        );
        assert_eq!(
            Report::parse(b"  Waiting for selection request number 1"),
            Some(Report::WaitsFor(1))
        );
        assert_eq!(
            Report::parse(b"  Waiting for selection request number 12\r"),
            Some(Report::WaitsFor(12))
        );
        assert_eq!(
            Report::parse(b"xclip: debug: Debugging enabled."),
            Some(Report::NamesTargets)
        );
        for (target, asked) in [
            ("TARGETS", Asked::Formats),
            ("GTK_TEXT_BUFFER_CONTENTS", Asked::Formats),
            ("UTF8_STRING", Asked::Contents),
            ("text/plain;charset=utf-8", Asked::Contents),
        ] {
            assert_eq!(
                Report::parse(format!("xclib: debug: target: {target}").as_bytes()),
                Some(Report::AskedFor(asked))
            );
        }
        let others: [&[u8]; 6] = [
            b"Using selection: XA_PRIMARY",
            b"    + Creating new requestor for window id 0x40001a",
            b"Waiting for one selection request.",
            b"  Waiting for selection request number x",
            b"Lost selection ownership. (window id 0xe00001 did a copy).",
            b"\xff\xfe",
        ];
        for other in others {
            assert_eq!(Report::parse(other), None);
        }
    }

    #[test]
    fn a_terminal_reads_primary() {
        let program = fake_xclip("primary-read");
        let owners = own_both(&program, b"ls -la");
        signal(&program, Selection::Clipboard, "serve");
        wait_until(|| owners.clipboard_served_by(Instant::now()) == 1);
        let inserted = Instant::now();
        signal(&program, Selection::Primary, "serve");
        let read = owners.read_after(inserted, Duration::from_secs(5)).unwrap();
        assert_eq!(read.selection, Selection::Primary);
        assert_eq!(
            std::fs::read(program.with_file_name("primary.text")).unwrap(),
            b"ls -la"
        );
        finish(&owners, &program);
    }

    #[test]
    fn the_clipboard_managers_own_read_is_not_the_apps() {
        let long = Duration::from_secs(5);
        let short = Duration::from_millis(30);
        let program = fake_xclip("app-read");
        let owners = own_both(&program, b"text");
        // The manager's read comes late, after the Insert press.
        let inserted = Instant::now();
        signal(&program, Selection::Clipboard, "serve");
        wait_until(|| owners.clipboard_served_by(Instant::now()) == 1);
        assert_eq!(owners.wait_app_read(inserted, short), None);
        signal(&program, Selection::Clipboard, "serve");
        assert_eq!(
            owners.wait_app_read(inserted, long),
            Some(Selection::Clipboard)
        );
        // Once it has read, each read after the next Insert press is the app's.
        let inserted = Instant::now();
        assert_eq!(owners.wait_app_read(inserted, short), None);
        signal(&program, Selection::Clipboard, "serve");
        assert_eq!(
            owners.wait_app_read(inserted, long),
            Some(Selection::Clipboard)
        );
        // It never reads PRIMARY, which terminals paste.
        let inserted = Instant::now();
        signal(&program, Selection::Primary, "serve");
        assert_eq!(
            owners.wait_app_read(inserted, long),
            Some(Selection::Primary)
        );
        finish(&owners, &program);
    }

    #[test]
    fn a_helper_that_fails_or_never_starts_reports_which() {
        let program = fake_xclip("selection-fail");
        signal(&program, Selection::Clipboard, "fail");
        let mut owners = SelectionOwners::new();
        let error = owners
            .own(
                program.to_str().unwrap(),
                Selection::Clipboard,
                b"text",
                Duration::from_secs(5),
            )
            .unwrap_err();
        assert!(matches!(error, OwnerError::Failed(_)), "{error:?}");
        let error = owners
            .own(
                "/definitely-missing-voco-test-helper",
                Selection::Primary,
                b"text",
                Duration::from_secs(5),
            )
            .unwrap_err();
        assert!(matches!(error, OwnerError::Spawn(_)), "{error:?}");
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }

    /// Its forks also hold other tests' descriptors, such as a socket they
    /// just closed, so it runs alone: `cargo test --lib -- --ignored
    /// stand_ins_start_while_other_threads_fork`.
    #[test]
    #[ignore = "Forks without pause; run it on its own"]
    fn stand_ins_start_while_other_threads_fork() {
        use std::sync::atomic::{AtomicBool, Ordering};
        // Other tests fork all the time, as this thread does: a stand-in
        // written while a fork held its descriptor couldn't start.
        let stop = Arc::new(AtomicBool::new(false));
        let forker = {
            let stop = Arc::clone(&stop);
            std::thread::spawn(move || {
                while !stop.load(Ordering::Relaxed) {
                    let mut child = std::process::Command::new("/bin/true");
                    // SAFETY: an empty closure; it makes the spawn fork
                    // rather than use posix_spawn.
                    unsafe { std::os::unix::process::CommandExt::pre_exec(&mut child, || Ok(())) };
                    let _ = child.status();
                }
            })
        };
        for _ in 0..40 {
            let program = fake_xclip("fork-race");
            let mut stand_in = std::process::Command::new(&program)
                .args(["-verbose", "-selection", "clipboard", "-in"])
                .stdin(Stdio::null())
                .stderr(Stdio::null())
                .spawn()
                .expect("the stand-in must start");
            signal(&program, Selection::Clipboard, "clear");
            assert!(stand_in.wait().unwrap().success());
            std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
        }
        stop.store(true, Ordering::Relaxed);
        forker.join().unwrap();
    }

    /// Removes a stand-in's folder when the test ends, by panic too: its
    /// helpers exit once the folder is gone, so none outlives the test.
    struct Folder(PathBuf);

    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn the_wait_for_a_clipboard_answer_is_bounded() {
        let program = fake_xclip("clipboard-wait");
        let _folder = Folder(program.parent().unwrap().to_path_buf());
        let owners = own_both(&program, b"text");
        let started = Instant::now();
        assert_eq!(
            owners.wait_clipboard_served(Duration::from_millis(30)),
            None
        );
        assert!(started.elapsed() >= Duration::from_millis(30));
        // An answer on PRIMARY isn't Mutter's read of the new CLIPBOARD.
        signal(&program, Selection::Primary, "serve");
        assert_eq!(
            owners.wait_clipboard_served(Duration::from_millis(30)),
            None
        );
        let answer = program.clone();
        let mutter = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(20));
            signal(&answer, Selection::Clipboard, "serve");
        });
        let waited = owners
            .wait_clipboard_served(Duration::from_secs(5))
            .unwrap();
        assert!(waited >= Duration::from_millis(20), "{waited:?}");
        mutter.join().unwrap();
        finish(&owners, &program);
    }

    #[test]
    fn the_wait_ends_when_the_clipboard_helper_is_gone() {
        let program = fake_xclip("clipboard-gone");
        let _folder = Folder(program.parent().unwrap().to_path_buf());
        let owners = own_both(&program, b"text");
        signal(&program, Selection::Clipboard, "clear");
        let started = Instant::now();
        assert_eq!(owners.wait_clipboard_served(Duration::from_secs(5)), None);
        assert!(started.elapsed() < Duration::from_secs(2));
        finish(&owners, &program);
    }

    #[test]
    fn a_stand_in_never_outlives_its_folder() {
        let program = fake_xclip("selection-orphan");
        let owners = own_both(&program, b"text");
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
        for helper in &owners.helpers {
            let proc_path = PathBuf::from(format!("/proc/{}", helper.pid.unwrap()));
            wait_until(|| !proc_path.exists());
        }
    }

    #[test]
    fn helpers_can_always_report_and_are_reaped_when_they_lose_the_selection() {
        let program = fake_xclip("selection-reap");
        let owners = own_both(&program, b"text");
        for helper in &owners.helpers {
            // The helper holds a read end of its own report pipe, so no report
            // can meet a pipe without a reader, and its write end never blocks.
            let end = |fd: u32| {
                std::fs::read_link(format!("/proc/{}/fd/{fd}", helper.pid.unwrap())).unwrap()
            };
            assert!(end(2).to_string_lossy().starts_with("pipe:"));
            assert_eq!(end(1), end(2), "standard output must be the report pipe");
            let flags =
                std::fs::read_to_string(format!("/proc/{}/fdinfo/2", helper.pid.unwrap())).unwrap();
            let flags = flags
                .lines()
                .find_map(|line| line.strip_prefix("flags:"))
                .map(|flags| i32::from_str_radix(flags.trim(), 8).unwrap())
                .unwrap();
            assert_ne!(flags & libc::O_NONBLOCK, 0, "reports must never block");
            assert_eq!(flags & libc::O_ACCMODE, libc::O_WRONLY);
        }
        release(&program);
        for helper in &owners.helpers {
            let proc_path = PathBuf::from(format!("/proc/{}", helper.pid.unwrap()));
            wait_until(|| !proc_path.exists());
            // SAFETY: waitpid only observes our own child, which the helper's
            // thread must already have reaped.
            let result =
                unsafe { libc::waitpid(helper.pid.unwrap(), std::ptr::null_mut(), libc::WNOHANG) };
            assert_eq!(result, -1);
        }
        assert_eq!(
            owners.read_after(Instant::now(), Duration::from_secs(5)),
            None
        );
        std::fs::remove_dir_all(program.parent().unwrap()).unwrap();
    }
}
