//! Text-only crash journal. Normal completion deletes the active entry; Review
//! shows a previous process's unfinished entry, however that process ended, or
//! a Stop that could neither paste nor copy its text. No output replay. Best
//! effort: damaged files are skipped, and no earlier session or failure can
//! block a new one.
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use std::ffi::{CStr, OsStr};
use std::fs::{self, File};
use std::io::{Read, Write};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard, PoisonError};

const MAX_TEXT: usize = 256 * 1024;
const MAX_RECOVERIES: usize = 5;
const MAX_FILE: u64 = MAX_TEXT as u64 * 6 * MAX_RECOVERIES as u64 + 1024;
const ACTIVE: &CStr = c"active.json";
const RECOVERED: &CStr = c"recovered.json";
const PENDING: &CStr = c"pending.tmp";
static STATE: Mutex<State> = Mutex::new(State::new());
/// Held by a test that uses the process's one journal.
#[cfg(test)]
pub(crate) static JOURNAL_TEST: Mutex<()> = Mutex::new(());

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct Entry {
    pub id: String,
    pub text: String,
    pub created_at: u64,
}

struct State {
    root: Option<PathBuf>,
    /// Where a VOCO before this one kept its journal, if somewhere else.
    earlier: Option<PathBuf>,
    journal: Option<Journal>,
    epoch: u64,
    closed: bool,
}

struct Journal {
    directory: File,
    active: Option<(Entry, u64)>,
    recovered: Vec<Entry>,
    /// Whether a dictation has moved to Review that nobody was told about: the
    /// VOCO or the window that ran it is gone.
    unannounced: bool,
}

fn safe_id(id: &str) -> bool {
    id.len() == 36
        && id
            .bytes()
            .all(|byte| byte.is_ascii_hexdigit() || byte == b'-')
}

fn valid_entry(entry: &Entry) -> bool {
    safe_id(&entry.id) && entry.text.len() <= MAX_TEXT && entry.created_at <= 8_640_000_000_000_000
}

/// Opens the state root. It may be a link `user` made, as to another volume;
/// one another user planted there is never followed.
fn open_root(root: &Path, user: u32) -> std::io::Result<File> {
    let open = |path: &Path, flags| {
        fs::OpenOptions::new()
            .read(true)
            .custom_flags(flags | libc::O_CLOEXEC)
            .open(path)
    };
    // The link is held open, so the one that is read is the one whose owner was
    // checked, whatever takes its place meanwhile.
    let link = open(root, libc::O_PATH | libc::O_NOFOLLOW)?;
    let metadata = link.metadata()?;
    if !metadata.is_symlink() || metadata.uid() != user {
        return open(root, libc::O_NOFOLLOW | libc::O_DIRECTORY);
    }
    let mut target = [0u8; libc::PATH_MAX as usize];
    let length = unsafe {
        libc::readlinkat(
            link.as_raw_fd(),
            c"".as_ptr(),
            target.as_mut_ptr().cast(),
            target.len(),
        )
    };
    let length = usize::try_from(length).map_err(|_| std::io::Error::last_os_error())?;
    // A relative target starts at the link's own folder.
    let folder = root.parent().unwrap_or(Path::new("/"));
    open(
        &folder.join(OsStr::from_bytes(&target[..length])),
        libc::O_DIRECTORY,
    )
}

/// Whether a directory of ours is private, once `repair` has changed the loose
/// mode it may have inherited from a umask. FAT and exFAT, as on a removable
/// volume, accept that change and ignore it, so the mode is read again.
fn made_private(directory: &File, repair: impl FnOnce(&File) -> std::io::Result<()>) -> bool {
    let private = || {
        directory
            .metadata()
            .is_ok_and(|metadata| metadata.mode() & 0o077 == 0)
    };
    private() || (repair(directory).is_ok() && private())
}

fn private_child(parent: &File, name: &CStr) -> Result<File, String> {
    // All child operations stay anchored to an open directory and never follow links.
    let made = unsafe { libc::mkdirat(parent.as_raw_fd(), name.as_ptr(), 0o700) };
    if made < 0 && std::io::Error::last_os_error().kind() != std::io::ErrorKind::AlreadyExists {
        return Err("Cannot create private recovery directory".into());
    }
    let fd = unsafe {
        libc::openat(
            parent.as_raw_fd(),
            name.as_ptr(),
            libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC,
        )
    };
    if fd < 0 {
        return Err("Cannot open private recovery directory".into());
    }
    let file = unsafe { File::from_raw_fd(fd) };
    let metadata = file
        .metadata()
        .map_err(|_| "Cannot inspect recovery directory")?;
    if metadata.uid() != crate::browser_socket::effective_uid() {
        return Err("Recovery directory must be owned by you".into());
    }
    if !made_private(&file, |directory| {
        directory.set_permissions(fs::Permissions::from_mode(0o700))
    }) {
        return Err("Cannot make recovery directory private (0700)".into());
    }
    Ok(file)
}

impl Journal {
    fn open(root: &Path) -> Result<Self, String> {
        fs::DirBuilder::new()
            .recursive(true)
            .mode(0o700)
            .create(root)
            .map_err(|_| "Cannot create state directory")?;
        // The state root is only an anchor: it may be shared or group-writable
        // (umask 002 is common). Privacy rests on the children, which are opened
        // through their parent's descriptor without following links, must be ours
        // and are kept 0700; another writer can only remove or replace one, and a
        // replacement is refused.
        let parent = open_root(root, crate::browser_socket::effective_uid())
            .map_err(|_| "Cannot open state directory")?;
        let app = private_child(&parent, c"voco")?;
        let directory = private_child(&app, c"crash-recovery")?;
        let mut journal = Self {
            directory,
            active: None,
            recovered: Vec::new(),
            unannounced: false,
        };
        let _ = journal.remove(PENDING);
        // Keep every valid entry of a damaged collection.
        let entries: Vec<serde_json::Value> = journal.read_json(RECOVERED).unwrap_or_default();
        journal.recovered = entries
            .into_iter()
            .filter_map(|entry| serde_json::from_value(entry).ok())
            .filter(valid_entry)
            .take(MAX_RECOVERIES)
            .collect();
        if let Err(error) = journal.recover_active() {
            log::warn!("Interrupted dictation could not be moved to Review: {error}");
        }
        Ok(journal)
    }

    /// Whether the active session has nothing for Review: nothing was recognized,
    /// or it is over and only its file couldn't be deleted.
    fn nothing_for_review(&self) -> bool {
        self.active
            .as_ref()
            .is_some_and(|(entry, _)| entry.text.trim().is_empty())
    }

    /// Moves an unfinished session's text into Review. A failure here never
    /// blocks the next session.
    fn recover_active(&mut self) -> Result<(), String> {
        if self.nothing_for_review() {
            // Until its file is deleted the session stays, so that the next one
            // replaces that file rather than move it.
            self.remove(ACTIVE)?;
            self.active = None;
            return Ok(());
        }
        self.active = None;
        if let Some(entry) = self.read(ACTIVE) {
            if !entry.text.trim().is_empty() && !self.recovered.iter().any(|old| old.id == entry.id)
            {
                let mut recovered = self.recovered.clone();
                recovered.insert(0, entry);
                recovered.truncate(MAX_RECOVERIES);
                // The checkpoint is removed only once its text is safely in Review.
                self.save(RECOVERED, &recovered)?;
                self.recovered = recovered;
                self.unannounced = true;
            }
        }
        self.remove(ACTIVE)
    }

    /// Moves what an earlier VOCO left in `root` here: its Review, and a
    /// dictation it didn't end. Its files go only once the text is safe.
    fn adopt(&mut self, root: &Path) -> Result<(), String> {
        // Not made where no VOCO kept a journal. Opening it checks it.
        if !root.join("voco/crash-recovery").exists() {
            return Ok(());
        }
        let earlier = Self::open(root)?;
        let mut recovered = self.recovered.clone();
        for entry in &earlier.recovered {
            if !recovered.iter().any(|known| known.id == entry.id) {
                recovered.push(entry.clone());
            }
        }
        if recovered.len() > self.recovered.len() {
            // The oldest make room, whichever folder they were in: a VOCO put
            // back to an earlier revision keeps newer words there.
            recovered.sort_by_key(|entry| std::cmp::Reverse(entry.created_at));
            recovered.truncate(MAX_RECOVERIES);
            self.save(RECOVERED, &recovered)?;
            self.recovered = recovered;
            self.unannounced |= earlier.unannounced;
        }
        earlier.remove(RECOVERED)
    }

    /// Opens a file we own for reading and tightens a loose mode. Anything else
    /// (link, special or foreign file, unreadable, oversized) reads as absent;
    /// a save replaces it atomically and a removal deletes it.
    fn open_file(&self, name: &CStr) -> Option<File> {
        let fd = unsafe {
            libc::openat(
                self.directory.as_raw_fd(),
                name.as_ptr(),
                libc::O_RDONLY | libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC,
            )
        };
        if fd < 0 {
            return None;
        }
        let file = unsafe { File::from_raw_fd(fd) };
        let metadata = file.metadata().ok()?;
        if !metadata.is_file()
            || metadata.uid() != crate::browser_socket::effective_uid()
            || metadata.nlink() != 1
            || metadata.len() > MAX_FILE
        {
            return None;
        }
        if metadata.mode() & 0o077 != 0 && unsafe { libc::fchmod(file.as_raw_fd(), 0o600) } != 0 {
            return None;
        }
        Some(file)
    }

    fn read_json<T: DeserializeOwned>(&self, name: &CStr) -> Option<T> {
        let mut bytes = Vec::new();
        self.open_file(name)?
            .take(MAX_FILE)
            .read_to_end(&mut bytes)
            .ok()?;
        serde_json::from_slice(&bytes).ok()
    }

    fn read(&self, name: &CStr) -> Option<Entry> {
        self.read_json(name).filter(valid_entry)
    }

    fn remove(&self, name: &CStr) -> Result<(), String> {
        if unsafe { libc::unlinkat(self.directory.as_raw_fd(), name.as_ptr(), 0) } != 0 {
            return if std::io::Error::last_os_error().kind() == std::io::ErrorKind::NotFound {
                Ok(())
            } else {
                Err("Cannot remove recovery file".into())
            };
        }
        self.directory
            .sync_all()
            .map_err(|_| "Cannot sync recovery directory".to_string())
    }

    fn save<T: Serialize>(&self, name: &CStr, entry: &T) -> Result<(), String> {
        // A leftover from an interrupted save must not block this one.
        let _ = self.remove(PENDING);
        let fd = unsafe {
            libc::openat(
                self.directory.as_raw_fd(),
                PENDING.as_ptr(),
                libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL | libc::O_NOFOLLOW | libc::O_CLOEXEC,
                0o600,
            )
        };
        if fd < 0 {
            return Err("Cannot create private recovery checkpoint".into());
        }
        let mut file = unsafe { File::from_raw_fd(fd) };
        let result = (|| {
            let bytes =
                serde_json::to_vec(entry).map_err(|_| "Cannot encode recovery checkpoint")?;
            file.write_all(&bytes)
                .and_then(|_| file.sync_all())
                .map_err(|_| "Cannot save recovery checkpoint")?;
            // renameat replaces the name itself, so a damaged or linked target is
            // replaced, never written through.
            if unsafe {
                libc::renameat(
                    self.directory.as_raw_fd(),
                    PENDING.as_ptr(),
                    self.directory.as_raw_fd(),
                    name.as_ptr(),
                )
            } != 0
            {
                return Err("Cannot commit recovery checkpoint".into());
            }
            self.directory
                .sync_all()
                .map_err(|_| "Cannot sync recovery checkpoint".into())
        })();
        if result.is_err() {
            let _ = self.remove(PENDING);
        }
        result
    }

    fn dismiss(&mut self, id: &str) -> Result<(), String> {
        let recovered: Vec<_> = self
            .recovered
            .iter()
            .filter(|entry| entry.id != id)
            .cloned()
            .collect();
        if recovered.len() == self.recovered.len() {
            return Ok(());
        }
        self.save(RECOVERED, &recovered)?;
        self.recovered = recovered;
        Ok(())
    }

    fn begin(&mut self, id: String) -> Result<(), String> {
        if !safe_id(&id) {
            return Err("Invalid crash recovery session".into());
        }
        // Text that couldn't move to Review before, as on a full disk, moves
        // now: this session takes its place. Where it still can't, this session
        // goes without a checkpoint rather than replace it.
        if self.active.is_none() {
            self.recover_active()?;
        }
        let created_at = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map_or(0, |elapsed| elapsed.as_millis() as u64);
        let entry = Entry {
            id,
            text: String::new(),
            created_at,
        };
        // An unfinished session of this process was handled or abandoned, not a
        // crash: its checkpoint is replaced rather than moved to Review.
        self.save(ACTIVE, &entry)?;
        self.active = Some((entry, 0));
        Ok(())
    }

    fn update(&mut self, id: &str, sequence: u64, text: String) -> Result<(), String> {
        if text.len() > MAX_TEXT {
            return Err("Crash recovery text limit reached".into());
        }
        let Some((entry, previous)) = self.active.as_ref() else {
            return Err("Recovery session is closed".into());
        };
        if entry.id != id || sequence <= *previous {
            return Err("Stale recovery checkpoint".into());
        }
        let next = Entry {
            text,
            ..entry.clone()
        };
        self.save(ACTIVE, &next)?;
        self.active = Some((next, sequence));
        Ok(())
    }

    fn finish(&mut self, id: &str) -> Result<(), String> {
        if let Some((entry, _)) = self.active.as_mut().filter(|(entry, _)| entry.id == id) {
            // The dictation is over even when its file can't be deleted, so
            // that file is only ever deleted or replaced, never kept for Review.
            entry.text.clear();
            self.remove(ACTIVE)?;
            self.active = None;
        }
        Ok(())
    }

    /// Ends the session like `finish`, but moves its text into Review.
    fn keep(&mut self, id: &str) -> Result<(), String> {
        if self
            .active
            .as_ref()
            .is_some_and(|(entry, _)| entry.id == id)
        {
            // The window that asks for this tells the person itself.
            let unannounced = self.unannounced;
            let moved = self.recover_active();
            self.unannounced = unannounced;
            moved?;
        }
        Ok(())
    }
}

impl State {
    const fn new() -> Self {
        Self {
            root: None,
            earlier: None,
            journal: None,
            epoch: 0,
            closed: false,
        }
    }

    /// Opens the journal on first use, so a failed start is retried later. Not
    /// once VOCO is ending: opening it moves what the last run left to Review,
    /// and only a start that goes on can say so.
    fn journal(&mut self) -> Result<&mut Journal, String> {
        let journal = match self.journal.take() {
            Some(journal) => journal,
            None if self.closed => return Err("VOCO is ending".into()),
            None => {
                let mut journal = Journal::open(
                    self.root
                        .as_deref()
                        .ok_or("Crash recovery is not initialized")?,
                )?;
                if let Some(Err(error)) = self.earlier.as_deref().map(|root| journal.adopt(root)) {
                    log::warn!("Review couldn't take over what an earlier VOCO kept: {error}");
                }
                journal
            }
        };
        Ok(self.journal.insert(journal))
    }

    /// Only the current renderer may write, and nothing once VOCO is ending.
    fn current(&mut self, epoch: u64) -> Result<&mut Journal, String> {
        if self.closed || self.epoch != epoch {
            return Err("Recovery renderer is no longer current".into());
        }
        self.journal()
    }

    fn initialize(&mut self, root: &Path, earlier: Option<&Path>) -> Result<(), String> {
        self.root = Some(root.into());
        self.earlier = earlier.map(Into::into);
        self.journal()?;
        Ok(())
    }

    fn take_unannounced(&mut self) -> bool {
        self.journal
            .as_mut()
            .is_some_and(|journal| std::mem::take(&mut journal.unannounced))
    }

    /// VOCO is ending. A dictation still running may have words that reached no
    /// app, so its text stays where a crash leaves it, for the next start to
    /// move to Review. Any other leaves nothing.
    fn close(&mut self) {
        self.closed = true;
        let Some(journal) = self.journal.as_ref() else {
            return;
        };
        if journal.nothing_for_review() {
            if let Err(error) = journal.remove(ACTIVE) {
                log::warn!("Crash journal cleanup failed: {error}");
            }
        }
    }

    /// The journal while a session may still end or move. Not once VOCO is
    /// ending: that interrupts a running dictation, and the window's answer to
    /// an interruption would delete the text `close` left for the next start.
    fn open_journal(&mut self) -> Option<&mut Journal> {
        self.journal.as_mut().filter(|_| !self.closed)
    }

    /// The process that ran the window has died, and nothing it began can end.
    /// Its text goes to Review, and this says whether there was any.
    fn window_died(&mut self) -> bool {
        if let Some(Err(error)) = self.open_journal().map(Journal::recover_active) {
            log::warn!("Interrupted dictation could not be moved to Review: {error}");
        }
        self.take_unannounced()
    }

    /// Whether Review holds anything, whichever dictation left it there.
    fn waiting(&mut self) -> bool {
        self.journal()
            .is_ok_and(|journal| !journal.recovered.is_empty())
    }

    fn renderer_restarted(&mut self, epoch: u64) -> Result<(), String> {
        self.epoch = epoch;
        // The replaced renderer cannot finish its session; keep its text for Review.
        match self.open_journal() {
            Some(journal) => journal.recover_active(),
            None => Ok(()),
        }
    }

    /// Idempotent and session-bound: a repeated, superseded or stale-renderer
    /// finish has nothing of its own left to delete.
    fn finish(&mut self, id: &str, epoch: u64) -> Result<(), String> {
        let current = epoch == self.epoch;
        match self.open_journal() {
            Some(journal) if current => journal.finish(id),
            _ => Ok(()),
        }
    }

    fn keep(&mut self, id: &str, epoch: u64) -> Result<(), String> {
        let current = epoch == self.epoch;
        match self.open_journal() {
            Some(journal) if current => journal.keep(id),
            _ => Ok(()),
        }
    }
}

fn state() -> MutexGuard<'static, State> {
    // A panic elsewhere must not disable recovery for the rest of the process.
    STATE.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Opens the journal in `root`. `earlier` is where a VOCO before this one kept
/// it instead, whose text moves here.
pub fn initialize(root: &Path, earlier: Option<&Path>) -> Result<(), String> {
    state().initialize(root, earlier)
}

/// Whether a dictation has moved to Review and the person hasn't been told: once
/// for each, for the caller to say.
pub fn take_unannounced() -> bool {
    state().take_unannounced()
}

/// Before anything of VOCO stops: stopping the microphone interrupts a running
/// dictation, whose text this leaves for the next start.
pub fn clean_exit() {
    state().close();
}

/// Whether the dictation of a window that died now waits in Review, for the
/// caller to say.
pub fn window_died() -> bool {
    state().window_died()
}

pub fn renderer_restarted(epoch: u64) -> Result<(), String> {
    state().renderer_restarted(epoch)
}

/// Runs a command where it may wait for the disk. A sync can take seconds, and
/// a computer with one processor answers every command of the window from one
/// thread: waiting there would hold up the microphone and the recording.
async fn off_the_runtime<T: Send + 'static>(
    command: impl FnOnce() -> Result<T, String> + Send + 'static,
) -> Result<T, String> {
    tauri::async_runtime::spawn_blocking(command)
        .await
        .map_err(|_| "Crash recovery stopped unexpectedly")?
}

#[tauri::command]
pub async fn get_crash_journal_epoch() -> Result<u64, String> {
    off_the_runtime(|| Ok(state().epoch)).await
}

/// Whether text waits in Review, for the window to offer Review and a notice to
/// name it. The text itself stays here until the person opens Review.
pub fn waiting() -> bool {
    state().waiting()
}

#[tauri::command]
pub async fn has_crash_recovery() -> Result<bool, String> {
    off_the_runtime(|| Ok(waiting())).await
}

#[tauri::command]
pub async fn list_crash_recovery() -> Result<Vec<Entry>, String> {
    off_the_runtime(|| Ok(state().journal()?.recovered.clone())).await
}
#[tauri::command]
pub async fn dismiss_crash_recovery(id: String) -> Result<(), String> {
    off_the_runtime(move || state().journal()?.dismiss(&id)).await
}
#[tauri::command]
pub async fn begin_crash_journal(id: String, epoch: u64) -> Result<(), String> {
    off_the_runtime(move || {
        let begun = state().current(epoch).and_then(|journal| journal.begin(id));
        // What VOCO couldn't move to Review as it started may have moved here.
        crate::announce_review();
        begun
    })
    .await
}
#[tauri::command]
pub async fn update_crash_journal(
    id: String,
    epoch: u64,
    sequence: u64,
    text: String,
) -> Result<(), String> {
    off_the_runtime(move || state().current(epoch)?.update(&id, sequence, text)).await
}
/// Deletes the checkpoint of a dictation that is over, and answers whether snapd
/// has updated the snap under this process, which the person then reads.
#[tauri::command]
pub async fn finish_crash_journal(id: String, epoch: u64) -> Result<bool, String> {
    off_the_runtime(move || {
        state()
            .finish(&id, epoch)
            .map(|()| crate::confinement::replaced())
    })
    .await
}

#[tauri::command]
pub async fn keep_crash_journal(id: String, epoch: u64) -> Result<(), String> {
    off_the_runtime(move || state().keep(&id, epoch)).await
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;
    const ID: &str = "11111111-1111-1111-1111-111111111111";
    const OTHER: &str = "22222222-2222-2222-2222-222222222222";
    fn root() -> std::path::PathBuf {
        let root = std::env::temp_dir().join(format!(
            "voco-crash-journal-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::DirBuilder::new().mode(0o700).create(&root).unwrap();
        root
    }
    fn opened(root: &Path) -> State {
        let mut state = State::new();
        state.initialize(root, None).unwrap();
        state
    }
    #[test]
    fn a_command_that_waits_for_the_disk_leaves_the_runtime_free() {
        type Command = std::pin::Pin<Box<dyn std::future::Future<Output = ()> + Send>>;
        let _alone = JOURNAL_TEST.lock().unwrap_or_else(PoisonError::into_inner);
        let commands: [Command; 8] = [
            Box::pin(async { drop(get_crash_journal_epoch().await) }),
            Box::pin(async { drop(has_crash_recovery().await) }),
            Box::pin(async { drop(list_crash_recovery().await) }),
            Box::pin(async { drop(dismiss_crash_recovery(ID.into()).await) }),
            Box::pin(async { drop(begin_crash_journal(ID.into(), 0).await) }),
            Box::pin(async { drop(update_crash_journal(ID.into(), 0, 1, "".into()).await) }),
            Box::pin(async { drop(finish_crash_journal(ID.into(), 0).await) }),
            Box::pin(async { drop(keep_crash_journal(ID.into(), 0).await) }),
        ];
        // Another command holds the journal while it syncs.
        let syncing = state();
        let mut running = Vec::new();
        for (index, mut command) in commands.into_iter().enumerate() {
            let (answer, answered) = std::sync::mpsc::channel();
            running.push(std::thread::spawn(move || {
                let mut context = std::task::Context::from_waker(std::task::Waker::noop());
                let _ = answer.send(command.as_mut().poll(&mut context).is_pending());
                tauri::async_runtime::block_on(command);
            }));
            assert_eq!(
                answered.recv_timeout(std::time::Duration::from_secs(5)),
                Ok(true),
                "command {index} held a thread of the runtime"
            );
        }
        drop(syncing);
        // They still reach the journal, which the next test may open.
        for command in running {
            command.join().unwrap();
        }
    }
    #[test]
    fn an_updated_snap_keeps_the_words_of_its_last_dictation() {
        // snapd's folders of the two revisions and the one they share. Once it
        // has put 18 in, 17's process can't change `17` any more.
        let snap = root();
        let [old, new, shared] = ["17", "18", "common"].map(|folder| snap.join(folder));
        let mut running = State::new();
        running.initialize(&shared, Some(&old)).unwrap();
        running.current(0).unwrap().begin(ID.into()).unwrap();
        // Recursive, so nothing of VOCO's was there, and nothing can be made.
        let _ = fs::remove_dir_all(&old);
        fs::write(&old, "").unwrap();
        let journal = running.current(0).unwrap();
        journal.update(ID, 1, "After the update".into()).unwrap();
        journal.keep(ID).unwrap();
        journal.begin(OTHER.into()).unwrap();
        journal.update(OTHER, 1, "Typed".into()).unwrap();
        journal.finish(OTHER).unwrap();
        drop(running);
        let mut reopened = State::new();
        reopened.initialize(&shared, Some(&new)).unwrap();
        // The old process said so itself.
        assert!(!reopened.take_unannounced());
        let kept = &reopened.journal().unwrap().recovered;
        assert_eq!(kept.len(), 1);
        assert_eq!(kept[0].text, "After the update");
        assert!(!new.exists(), "made an empty journal");
        fs::remove_dir_all(snap).unwrap();
    }

    #[test]
    fn review_takes_over_what_an_earlier_voco_kept_elsewhere() {
        let (earlier, root) = (root(), root());
        let files = earlier.join("voco/crash-recovery");
        let mut journal = Journal::open(&earlier).unwrap();
        journal.begin(OTHER.into()).unwrap();
        journal.update(OTHER, 1, "In Review".into()).unwrap();
        journal.keep(OTHER).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Cut short".into()).unwrap();
        drop(journal);
        let texts = |state: &mut State| {
            let recovered = &state.journal().unwrap().recovered;
            recovered.iter().map(|e| e.text.clone()).collect::<Vec<_>>()
        };
        // On a full disk the text stays where it is, for the next start.
        let full = root.join("voco/crash-recovery/pending.tmp/full");
        fs::create_dir_all(&full).unwrap();
        let mut state = State::new();
        state.initialize(&root, Some(&earlier)).unwrap();
        assert!(texts(&mut state).is_empty());
        assert!(!state.take_unannounced());
        assert!(files.join("recovered.json").exists());
        fs::remove_dir_all(full.parent().unwrap()).unwrap();
        // The last start moved the unfinished one to the earlier Review, so only
        // one that finds it unfinished can say so.
        let mut journal = Journal::open(&earlier).unwrap();
        journal
            .begin("33333333-3333-3333-3333-333333333333".into())
            .unwrap();
        journal
            .update("33333333-3333-3333-3333-333333333333", 1, "Newest".into())
            .unwrap();
        drop(journal);
        let mut state = State::new();
        state.initialize(&root, Some(&earlier)).unwrap();
        assert_eq!(texts(&mut state), ["Newest", "Cut short", "In Review"]);
        assert!(state.take_unannounced());
        for file in ["active.json", "recovered.json", "pending.tmp"] {
            assert!(!files.join(file).exists(), "{file} stayed");
        }
        let kept = root.join("voco/crash-recovery/recovered.json");
        assert_eq!(fs::metadata(kept).unwrap().mode() & 0o777, 0o600);
        // Discarded, it doesn't come back.
        for id in [ID, OTHER, "33333333-3333-3333-3333-333333333333"] {
            state.journal().unwrap().dismiss(id).unwrap();
        }
        let mut state = State::new();
        state.initialize(&root, Some(&earlier)).unwrap();
        assert!(texts(&mut state).is_empty());
        assert!(!state.take_unannounced());
        fs::remove_dir_all(root).unwrap();
        fs::remove_dir_all(earlier).unwrap();
    }

    #[test]
    fn a_full_review_still_takes_the_newest_words_an_earlier_voco_kept() {
        // After `snap revert` a VOCO up to 2026.0.82 kept a dictation cut short in
        // its own folder, while five entries waited in the shared one.
        let (earlier, root) = (root(), root());
        let entry = |at: u64| Entry {
            id: format!("{at:08}-1111-1111-1111-111111111111"),
            text: format!("Words {at}"),
            created_at: at,
        };
        let shared = Journal::open(&root).unwrap();
        shared.save(RECOVERED, &[6, 5, 4, 3, 2].map(entry)).unwrap();
        let reverted = Journal::open(&earlier).unwrap();
        reverted.save(RECOVERED, &[entry(1)]).unwrap();
        reverted.save(ACTIVE, &entry(7)).unwrap();
        drop((shared, reverted));
        let mut state = State::new();
        state.initialize(&root, Some(&earlier)).unwrap();
        let kept = Journal::open(&root).unwrap().recovered;
        let kept: Vec<_> = kept.iter().map(|entry| entry.created_at).collect();
        assert_eq!(kept, [7, 6, 5, 4, 3]);
        assert!(state.take_unannounced());
        fs::remove_dir_all(root).unwrap();
        fs::remove_dir_all(earlier).unwrap();
    }

    #[test]
    fn crash_only_text_survives_and_clean_capture_keeps_previous_crash() {
        let root = root();
        let mut first = Journal::open(&root).unwrap();
        first.begin(ID.into()).unwrap();
        first.update(ID, 1, "Private fixture text".into()).unwrap();
        assert!(first.recovered.is_empty());
        drop(first);
        let mut second = Journal::open(&root).unwrap();
        assert_eq!(second.recovered[0].text, "Private fixture text");
        second.begin(OTHER.into()).unwrap();
        second.update(OTHER, 1, "Normal".into()).unwrap();
        second.finish(OTHER).unwrap();
        assert!(second.read(ACTIVE).is_none());
        drop(second);
        assert_eq!(Journal::open(&root).unwrap().recovered.len(), 1);
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn stale_updates_and_finish_cannot_mutate_a_new_capture() {
        let root = root();
        let mut journal = Journal::open(&root).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 2, "New".into()).unwrap();
        assert!(journal.update(ID, 1, "Old".into()).is_err());
        journal.finish(ID).unwrap();
        journal.begin(OTHER.into()).unwrap();
        journal.finish(ID).unwrap();
        assert!(journal.update(ID, 3, "Late".into()).is_err());
        assert_eq!(journal.read(ACTIVE).unwrap().id, OTHER);
        assert!(journal.update(OTHER, 1, "x".repeat(MAX_TEXT + 1)).is_err());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn unsafe_files_are_skipped_repaired_or_replaced_never_written_through() {
        let root = root();
        let mut journal = Journal::open(&root).unwrap();
        journal.begin(ID.into()).unwrap();
        let file = root.join("voco/crash-recovery/active.json");
        assert_eq!(fs::metadata(&file).unwrap().mode() & 0o777, 0o600);
        fs::hard_link(&file, root.join("link")).unwrap();
        assert!(journal.read(ACTIVE).is_none());
        fs::remove_file(root.join("link")).unwrap();
        fs::set_permissions(&file, fs::Permissions::from_mode(0o644)).unwrap();
        assert_eq!(journal.read(ACTIVE).unwrap().id, ID);
        assert_eq!(fs::metadata(&file).unwrap().mode() & 0o777, 0o600);
        fs::remove_file(&file).unwrap();
        symlink(root.join("target"), &file).unwrap();
        assert!(journal.read(ACTIVE).is_none());
        journal.update(ID, 1, "Replaces the link".into()).unwrap();
        assert!(!root.join("target").exists());
        assert!(fs::symlink_metadata(&file).unwrap().is_file());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn a_dictation_without_words_is_not_review_and_an_exit_refuses_new_writes() {
        let root = root();
        let mut journal = Journal::open(&root).unwrap();
        journal.begin(ID.into()).unwrap();
        drop(journal);
        let mut state = opened(&root);
        let journal = state.current(0).unwrap();
        assert!(journal.recovered.is_empty());
        journal.begin(OTHER.into()).unwrap();
        state.close();
        assert!(state.current(0).is_err());
        assert!(!root.join("voco/crash-recovery/active.json").exists());
        assert!(Journal::open(&root).unwrap().recovered.is_empty());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_dictation_running_as_voco_ends_waits_in_review() {
        let root = root();
        let mut state = opened(&root);
        let journal = state.current(0).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Not typed yet".into()).unwrap();
        state.close();
        // Stopping the microphone interrupts the dictation, and the window
        // answers while VOCO ends: none of that may lose the text.
        state.finish(ID, 0).unwrap();
        state.renderer_restarted(1).unwrap();
        state.finish(ID, 1).unwrap();
        assert!(state.current(1).is_err());
        let journal = Journal::open(&root).unwrap();
        assert_eq!(journal.recovered.len(), 1);
        assert_eq!(journal.recovered[0].text, "Not typed yet");
        assert!(journal.read(ACTIVE).is_none());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn an_exit_as_voco_starts_leaves_the_last_dictation_to_the_next_start() {
        let root = root();
        let mut journal = Journal::open(&root).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Not typed yet".into()).unwrap();
        drop(journal);
        // A signal while GTK starts: the journal isn't open yet, and the start
        // goes on beside the exit until the process ends.
        let mut state = State::new();
        state.close();
        assert!(state.initialize(&root, None).is_err());
        assert!(!state.take_unannounced());
        let mut state = opened(&root);
        assert!(state.take_unannounced(), "nobody was told of the dictation");
        assert_eq!(state.journal().unwrap().recovered.len(), 1);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn only_the_start_that_moves_a_dictation_to_review_says_so() {
        let root = root();
        let mut state = opened(&root);
        assert!(!state.take_unannounced());
        // Nothing was recognized before this one ended.
        state.current(0).unwrap().begin(ID.into()).unwrap();
        let mut state = opened(&root);
        assert!(!state.take_unannounced());
        let journal = state.current(0).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Cut short".into()).unwrap();
        let mut state = opened(&root);
        assert!(state.take_unannounced());
        assert!(!state.take_unannounced());
        // Another start finds it in Review, and has nothing to add.
        assert!(!opened(&root).take_unannounced());
        assert_eq!(Journal::open(&root).unwrap().recovered.len(), 1);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_move_to_review_is_told_of_whatever_went_wrong_beside_it() {
        let root = root();
        let directory = root.join("voco/crash-recovery");
        let active = directory.join("active.json");
        let mut state = opened(&root);
        let journal = state.current(0).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Cut short".into()).unwrap();
        // The journal can't be opened as VOCO starts, and can a little later.
        fs::rename(&directory, root.join("elsewhere")).unwrap();
        fs::write(&directory, b"").unwrap();
        let mut state = State::new();
        assert!(state.initialize(&root, None).is_err());
        assert!(!state.take_unannounced());
        fs::remove_file(&directory).unwrap();
        fs::rename(root.join("elsewhere"), &directory).unwrap();
        state.current(0).unwrap();
        assert!(state.take_unannounced());
        // A Stop that keeps its text there says so by itself.
        let journal = state.current(0).unwrap();
        journal.begin(OTHER.into()).unwrap();
        journal.update(OTHER, 1, "Kept at Stop".into()).unwrap();
        state.keep(OTHER, 0).unwrap();
        assert!(!state.take_unannounced());
        assert_eq!(state.journal().unwrap().recovered.len(), 2);
        assert!(!active.exists());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_finished_dictation_that_could_not_be_deleted_stays_out_of_review() {
        // VOCO ends, another page takes over, or the page's process dies with the
        // file still stuck and the next dictation takes its place.
        for next in ["exit", "page", "dictation"] {
            let root = root();
            let path = root.join("voco/crash-recovery/active.json");
            let mut state = opened(&root);
            let journal = state.current(0).unwrap();
            journal.begin(ID.into()).unwrap();
            journal.update(ID, 1, "Typed in full".into()).unwrap();
            // A directory in its place makes the delete fail, even for root.
            let typed = fs::read(&path).unwrap();
            fs::remove_file(&path).unwrap();
            fs::create_dir(&path).unwrap();
            assert!(state.finish(ID, 0).is_err());
            if next == "dictation" {
                assert!(!state.window_died());
            }
            fs::remove_dir(&path).unwrap();
            fs::write(&path, typed).unwrap();
            match next {
                "exit" => state.close(),
                "page" => state.renderer_restarted(1).unwrap(),
                _ => state.current(0).unwrap().begin(OTHER.into()).unwrap(),
            }
            assert_eq!(path.exists(), next == "dictation");
            assert!(state.journal().unwrap().recovered.is_empty());
            assert!(Journal::open(&root).unwrap().recovered.is_empty());
            fs::remove_dir_all(root).unwrap();
        }
    }

    #[test]
    fn renderer_restart_recovers_old_capture_and_rejects_its_commands() {
        let root = root();
        let mut state = opened(&root);
        state.renderer_restarted(1).unwrap();
        let journal = state.current(1).unwrap();
        journal.begin(ID.into()).unwrap();
        journal
            .update(ID, 1, "Renderer crash fixture".into())
            .unwrap();
        state.renderer_restarted(2).unwrap();
        assert!(state.current(1).is_err());
        let journal = state.current(2).unwrap();
        assert_eq!(journal.recovered[0].id, ID);
        journal.begin(OTHER.into()).unwrap();
        state.finish(ID, 2).unwrap();
        state.finish(OTHER, 1).unwrap();
        assert_eq!(
            state.journal().unwrap().active.as_ref().unwrap().0.id,
            OTHER
        );
        state.finish(OTHER, 2).unwrap();
        assert_eq!(Journal::open(&root).unwrap().recovered[0].id, ID);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn the_next_dictation_never_replaces_text_that_could_not_move_to_review() {
        let root = root();
        let mut state = opened(&root);
        let journal = state.current(0).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Cut short".into()).unwrap();
        // A directory in Review's place makes the move fail, even for root. An
        // empty checkpoint could still be saved, as on a disk that is nearly full.
        let blocker = root.join("voco/crash-recovery/recovered.json");
        fs::create_dir(&blocker).unwrap();
        let mut state = opened(&root);
        assert!(state.current(0).unwrap().begin(OTHER.into()).is_err());
        assert!(!state.take_unannounced());
        fs::remove_dir(&blocker).unwrap();
        state.current(0).unwrap().begin(OTHER.into()).unwrap();
        let recovered = &state.journal().unwrap().recovered;
        assert_eq!(recovered.len(), 1);
        assert_eq!(recovered[0].text, "Cut short");
        assert!(state.take_unannounced());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_window_that_died_says_whether_its_words_are_in_review() {
        let root = root();
        let mut state = opened(&root);
        for (epoch, replaced_first) in [(1, false), (2, true)] {
            let journal = state.current(epoch - 1).unwrap();
            // Nothing had been recognized: Review has nothing new.
            journal.begin(ID.into()).unwrap();
            assert!(!state.window_died());
            let id = format!("{epoch:08}-1111-1111-1111-111111111111");
            let journal = state.current(epoch - 1).unwrap();
            journal.begin(id.clone()).unwrap();
            journal.update(&id, 1, "Not typed yet".into()).unwrap();
            // The next page may take over before or after the notice.
            if replaced_first {
                state.renderer_restarted(epoch).unwrap();
            }
            assert!(state.window_died());
            assert_eq!(state.journal().unwrap().recovered[0].id, id);
            state.renderer_restarted(epoch).unwrap();
            assert!(!state.take_unannounced());
        }
        // A text that couldn't be moved isn't there to choose.
        let journal = state.current(2).unwrap();
        journal.begin(OTHER.into()).unwrap();
        journal.update(OTHER, 1, "Left behind".into()).unwrap();
        let blocker = root.join("voco/crash-recovery/pending.tmp");
        fs::create_dir(&blocker).unwrap();
        assert!(!state.window_died());
        fs::remove_dir(&blocker).unwrap();
        fs::remove_dir_all(root).unwrap();
    }

    /// VOCO gives up on a window that crashes again and again. The words may
    /// have come with an earlier crash than the last.
    #[test]
    fn words_wait_in_review_until_the_person_discards_them() {
        let root = root();
        let mut state = opened(&root);
        assert!(!state.waiting());
        let journal = state.current(0).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Heard by VOCO".into()).unwrap();
        // A dictation under way is no text to review.
        assert!(!state.waiting());
        assert!(state.window_died());
        state.renderer_restarted(1).unwrap();
        // The next crash comes at rest and brings no words of its own.
        assert!(!state.window_died());
        assert!(state.waiting());
        state.journal().unwrap().dismiss(ID).unwrap();
        assert!(!state.waiting());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn failed_dismiss_does_not_change_visible_recovery_or_current_capture() {
        let root = root();
        let mut journal = Journal::open(&root).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Prior crash".into()).unwrap();
        journal.recover_active().unwrap();
        journal.begin(OTHER.into()).unwrap();
        // A directory in the staging slot makes the next save fail, even for root.
        let blocker = root.join("voco/crash-recovery/pending.tmp");
        fs::create_dir(&blocker).unwrap();
        assert!(journal.dismiss(ID).is_err());
        assert_eq!(journal.recovered[0].id, ID);
        assert_eq!(journal.active.as_ref().unwrap().0.id, OTHER);
        fs::remove_dir(&blocker).unwrap();
        journal.dismiss(ID).unwrap();
        assert!(journal.recovered.is_empty());
        assert_eq!(journal.active.as_ref().unwrap().0.id, OTHER);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn failed_delete_keeps_current_identity_for_a_safe_retry() {
        let root = root();
        let mut journal = Journal::open(&root).unwrap();
        journal.begin(ID.into()).unwrap();
        // A directory in its place makes the delete fail, even for root.
        let path = root.join("voco/crash-recovery/active.json");
        fs::remove_file(&path).unwrap();
        fs::create_dir(&path).unwrap();
        assert!(journal.finish(ID).is_err());
        assert_eq!(journal.active.as_ref().unwrap().0.id, ID);
        fs::remove_dir(&path).unwrap();
        journal.finish(ID).unwrap();
        assert!(journal.active.is_none());
        journal.begin(OTHER.into()).unwrap();
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn damaged_entries_are_skipped_and_valid_crashes_kept() {
        let root = root();
        let directory = root.join("voco/crash-recovery");
        let mut journal = Journal::open(&root).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Kept crash fixture".into()).unwrap();
        journal.recover_active().unwrap();
        let kept = serde_json::to_string(&journal.recovered[0]).unwrap();
        drop(journal);
        let invalid = format!(
            r#"{{"id":"{OTHER}","text":"Invalid date fixture","createdAt":{}}}"#,
            u64::MAX
        );
        let collection = format!(r#"[{kept},{invalid},{{"id":"../escape"}},7]"#);
        fs::write(directory.join("recovered.json"), collection).unwrap();
        fs::write(directory.join("active.json"), invalid).unwrap();
        let mut journal = Journal::open(&root).unwrap();
        assert_eq!(journal.recovered.len(), 1);
        assert_eq!(journal.recovered[0].text, "Kept crash fixture");
        assert!(!directory.join("active.json").exists());
        journal.begin(OTHER.into()).unwrap();
        drop(journal);
        fs::write(directory.join("recovered.json"), b"{truncated").unwrap();
        assert!(Journal::open(&root).unwrap().recovered.is_empty());
        let oversized = File::create(directory.join("recovered.json")).unwrap();
        oversized.set_len(MAX_FILE + 1).unwrap();
        let mut journal = Journal::open(&root).unwrap();
        assert!(journal.recovered.is_empty());
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Later crash".into()).unwrap();
        drop(journal);
        assert_eq!(
            Journal::open(&root).unwrap().recovered[0].text,
            "Later crash"
        );
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn loose_directories_are_repaired_but_links_and_files_refused() {
        let root = root();
        let app = root.join("voco");
        let directory = app.join("crash-recovery");
        fs::create_dir_all(&directory).unwrap();
        fs::set_permissions(&app, fs::Permissions::from_mode(0o755)).unwrap();
        fs::set_permissions(&directory, fs::Permissions::from_mode(0o775)).unwrap();
        fs::set_permissions(&root, fs::Permissions::from_mode(0o777)).unwrap();
        Journal::open(&root).unwrap();
        for path in [&app, &directory] {
            assert_eq!(fs::metadata(path).unwrap().mode() & 0o777, 0o700);
        }
        fs::rename(&directory, root.join("elsewhere")).unwrap();
        symlink(root.join("elsewhere"), &directory).unwrap();
        assert!(Journal::open(&root).is_err());
        fs::remove_file(&directory).unwrap();
        fs::write(&directory, b"").unwrap();
        assert!(Journal::open(&root).is_err());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_state_home_the_person_linked_elsewhere_keeps_the_journal() {
        let root = root();
        let (target, link) = (root.join("volume"), root.join("state"));
        fs::create_dir(&target).unwrap();
        symlink(&target, &link).unwrap();
        let mut journal = Journal::open(&link).unwrap();
        journal.begin(ID.into()).unwrap();
        journal
            .update(ID, 1, "Linked state fixture".into())
            .unwrap();
        drop(journal);
        assert_eq!(
            Journal::open(&link).unwrap().recovered[0].text,
            "Linked state fixture"
        );
        let app = target.join("voco");
        let directory = app.join("crash-recovery");
        for path in [&app, &directory] {
            assert_eq!(fs::symlink_metadata(path).unwrap().mode() & 0o777, 0o700);
        }
        // Inside it, a link in place of either of VOCO's own folders is refused.
        for path in [&directory, &app] {
            let elsewhere = root.join("elsewhere");
            fs::rename(path, &elsewhere).unwrap();
            symlink(&elsewhere, path).unwrap();
            assert!(Journal::open(&link).is_err());
            fs::remove_file(path).unwrap();
            fs::rename(&elsewhere, path).unwrap();
        }
        assert_eq!(Journal::open(&link).unwrap().recovered.len(), 1);
        // A relative target starts at the link's own folder.
        fs::remove_file(&link).unwrap();
        symlink("volume", &link).unwrap();
        assert_eq!(Journal::open(&link).unwrap().recovered.len(), 1);
        // To anyone but the link's owner, it is a link another user planted.
        let user = fs::symlink_metadata(&link).unwrap().uid();
        assert!(open_root(&link, user).is_ok());
        assert!(open_root(&link, user + 1).is_err());
        assert!(open_root(&target, user + 1).is_ok());
        // A link to nothing, or to a file, is no state home.
        fs::remove_dir_all(&target).unwrap();
        assert!(Journal::open(&link).is_err());
        fs::write(&target, b"").unwrap();
        assert!(Journal::open(&link).is_err());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn a_volume_that_ignores_permissions_keeps_no_journal() {
        let root = root();
        let set = |mode| fs::set_permissions(&root, fs::Permissions::from_mode(mode)).unwrap();
        let directory = File::open(&root).unwrap();
        let repair =
            |directory: &File| directory.set_permissions(fs::Permissions::from_mode(0o700));
        set(0o755);
        assert!(!made_private(&directory, |_| Ok(())), "ignored, as on FAT");
        assert!(!made_private(&directory, |_| Err(
            std::io::ErrorKind::PermissionDenied.into()
        )));
        assert!(made_private(&directory, repair));
        assert_eq!(directory.metadata().unwrap().mode() & 0o777, 0o700);
        // One that is private already, as FAT mounted so, needs no change.
        assert!(made_private(&directory, |_| unreachable!()));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn abandoned_session_never_blocks_the_next_begin() {
        let root = root();
        let mut journal = Journal::open(&root).unwrap();
        journal.begin(ID.into()).unwrap();
        journal
            .update(ID, 1, "Handled failure fixture".into())
            .unwrap();
        // No finish, as after a failed delete or an abandoned session.
        journal.begin(OTHER.into()).unwrap();
        let saved = journal.read(ACTIVE).unwrap();
        assert_eq!((saved.id.as_str(), saved.text.as_str()), (OTHER, ""));
        assert!(journal.update(ID, 2, "Late".into()).is_err());
        fs::write(root.join("voco/crash-recovery/pending.tmp"), b"stale").unwrap();
        journal.update(OTHER, 1, "Current".into()).unwrap();
        drop(journal);
        let journal = Journal::open(&root).unwrap();
        assert_eq!(journal.recovered.len(), 1);
        assert_eq!(journal.recovered[0].id, OTHER);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn finish_and_dismiss_are_idempotent() {
        let root = root();
        let mut state = State::new();
        state.root = Some(root.clone());
        state.finish(ID, 0).unwrap();
        state.current(0).unwrap().begin(ID.into()).unwrap();
        state.finish(OTHER, 0).unwrap();
        state.finish(ID, 9).unwrap();
        assert_eq!(state.journal().unwrap().active.as_ref().unwrap().0.id, ID);
        state.finish(ID, 0).unwrap();
        state.finish(ID, 0).unwrap();
        assert!(state.journal().unwrap().active.is_none());
        assert!(!root.join("voco/crash-recovery/active.json").exists());
        state.journal().unwrap().dismiss(ID).unwrap();
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn kept_session_moves_to_review_and_stale_keeps_change_nothing() {
        let root = root();
        let mut state = opened(&root);
        let journal = state.current(0).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Undelivered fixture".into()).unwrap();
        state.keep(OTHER, 0).unwrap();
        state.keep(ID, 9).unwrap();
        assert!(state.journal().unwrap().recovered.is_empty());
        state.keep(ID, 0).unwrap();
        let journal = state.journal().unwrap();
        assert!(journal.active.is_none() && journal.read(ACTIVE).is_none());
        assert_eq!(journal.recovered[0].text, "Undelivered fixture");
        state.keep(ID, 0).unwrap();
        assert_eq!(Journal::open(&root).unwrap().recovered.len(), 1);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn failed_start_is_retried_by_later_commands() {
        let root = root();
        fs::write(root.join("voco"), b"").unwrap();
        let mut state = State::new();
        assert!(state.initialize(&root, None).is_err());
        state.renderer_restarted(2).unwrap();
        state.finish(ID, 2).unwrap();
        fs::remove_file(root.join("voco")).unwrap();
        state.current(2).unwrap().begin(ID.into()).unwrap();
        state.finish(ID, 2).unwrap();
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn sixth_crash_evicts_only_the_oldest() {
        let root = root();
        for crash in 0..6 {
            let id = format!("{crash:08}-1111-1111-1111-111111111111");
            let mut journal = Journal::open(&root).unwrap();
            journal.begin(id.clone()).unwrap();
            journal.update(&id, 1, format!("Crash {crash}")).unwrap();
        }
        let journal = Journal::open(&root).unwrap();
        let texts: Vec<_> = journal
            .recovered
            .iter()
            .map(|entry| entry.text.as_str())
            .collect();
        assert_eq!(
            texts,
            ["Crash 5", "Crash 4", "Crash 3", "Crash 2", "Crash 1"]
        );
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn crash_child() {
        let Some(root) = std::env::var_os("VOCO_JOURNAL_CRASH_FIXTURE") else {
            return;
        };
        let root = std::path::PathBuf::from(root);
        let mut journal = Journal::open(&root).unwrap();
        journal.begin(ID.into()).unwrap();
        journal
            .update(ID, 1, "Synthetic crash recovery fixture.".into())
            .unwrap();
        fs::write(root.join("ready"), b"ready").unwrap();
        loop {
            std::thread::park();
        }
    }

    #[test]
    fn killed_process_reopens_only_its_last_committed_text() {
        let root = root();
        let mut child = std::process::Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "crash_recovery::tests::crash_child",
                "--nocapture",
            ])
            .env("VOCO_JOURNAL_CRASH_FIXTURE", &root)
            .stdout(std::process::Stdio::null())
            .spawn()
            .unwrap();
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
        while !root.join("ready").exists() && std::time::Instant::now() < deadline {
            std::thread::sleep(std::time::Duration::from_millis(10));
        }
        let ready = root.join("ready").exists();
        child.kill().unwrap();
        child.wait().unwrap();
        assert!(
            ready,
            "isolated crash child did not commit its synthetic checkpoint"
        );
        let journal = Journal::open(&root).unwrap();
        assert_eq!(journal.recovered.len(), 1);
        assert_eq!(
            journal.recovered[0].text,
            "Synthetic crash recovery fixture."
        );
        assert!(journal.read(ACTIVE).is_none());
        fs::remove_dir_all(root).unwrap();
    }

    /// The next test's child: a dictation with words, and VOCO's own signal
    /// thread waiting.
    #[test]
    fn signalled_child() {
        let Some(root) = std::env::var_os("VOCO_JOURNAL_SIGNAL_FIXTURE") else {
            return;
        };
        let root = PathBuf::from(root);
        initialize(&root, None).unwrap();
        let mut state = state();
        let journal = state.current(0).unwrap();
        journal.begin(ID.into()).unwrap();
        journal.update(ID, 1, "Not typed yet".into()).unwrap();
        drop(state);
        crate::install_socket_cleanup_signal_handler();
        fs::write(root.join("ready"), b"ready").unwrap();
        loop {
            std::thread::park();
        }
    }

    #[test]
    fn a_signal_that_ends_voco_leaves_the_words_for_review_at_once() {
        let root = root();
        let mut command = std::process::Command::new(std::env::current_exe().unwrap());
        command
            .args([
                "--exact",
                "crash_recovery::tests::signalled_child",
                "--nocapture",
            ])
            .env("VOCO_JOURNAL_SIGNAL_FIXTURE", &root)
            .stdout(std::process::Stdio::null());
        let mut child = command.spawn().unwrap();
        let wait = |seconds, done: &mut dyn FnMut() -> bool| {
            let deadline = std::time::Instant::now() + std::time::Duration::from_secs(seconds);
            while !done() && std::time::Instant::now() < deadline {
                std::thread::sleep(std::time::Duration::from_millis(10));
            }
        };
        wait(20, &mut || root.join("ready").exists());
        // SAFETY: a signal to this test's own child, which is not reaped yet.
        unsafe { libc::kill(child.id() as libc::pid_t, libc::SIGTERM) };
        // A sign-out doesn't wait for a Stop, so VOCO doesn't either.
        wait(5, &mut || child.try_wait().unwrap().is_some());
        // Does nothing to a child the signal has ended.
        child.kill().unwrap();
        let status = child.wait().unwrap();
        assert_eq!(status.code(), Some(128 + libc::SIGTERM));
        let journal = Journal::open(&root).unwrap();
        assert_eq!(journal.recovered.len(), 1);
        assert_eq!(journal.recovered[0].text, "Not typed yet");
        fs::remove_dir_all(root).unwrap();
    }
}
