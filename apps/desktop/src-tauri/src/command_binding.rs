//! Whether a desktop binding of `voco --toggle` has reached this VOCO.
//!
//! On a Wayland desktop without VOCO's GNOME panel nothing can take a chord
//! for VOCO, and where VOCO can read no keyboard either, as after a package
//! install, its own shortcut does nothing: the person binds `voco --toggle`
//! in their desktop's keyboard settings. VOCO can't see such a binding, so it
//! notes, beside the config, the first toggle that arrives by the command.
//! Without that note it said at every start that the shortcut can't reach it,
//! to someone who had long made one that does.
//!
//! A `voco --toggle` typed in a terminal leaves the same note: VOCO can't tell
//! the two apart, and stops claiming what it no longer knows. Reset forgets it.
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU8, Ordering};

const FILE: &str = "toggle-command";

const UNREAD: u8 = 0;
const NOT_SEEN: u8 = 1;
const SEEN: u8 = 2;
/// The note, read from disk once: a toggle must not wait for the filesystem.
static STATE: AtomicU8 = AtomicU8::new(UNREAD);

fn path() -> Option<PathBuf> {
    crate::config::AppConfig::config_dir_without_migration()
        .ok()
        .map(|folder| folder.join(FILE))
}

/// Whether the command has ever toggled this installation's VOCO.
pub fn seen() -> bool {
    seen_at(&STATE, path().as_deref())
}

/// The command just toggled VOCO.
pub fn note() {
    note_at(&STATE, path().as_deref());
}

/// Reset: setup starts over, and so does what VOCO knows of the desktop.
pub fn forget() {
    forget_at(&STATE, path().as_deref());
}

fn seen_at(state: &AtomicU8, path: Option<&Path>) -> bool {
    match state.load(Ordering::SeqCst) {
        UNREAD => {
            let seen = path.is_some_and(Path::exists);
            state.store(if seen { SEEN } else { NOT_SEEN }, Ordering::SeqCst);
            seen
        }
        state => state == SEEN,
    }
}

fn note_at(state: &AtomicU8, path: Option<&Path>) {
    if seen_at(state, path) {
        return;
    }
    state.store(SEEN, Ordering::SeqCst);
    if let Some(path) = path {
        if let Err(error) = crate::config::atomic_write(path, "") {
            log::warn!("Could not record that a desktop shortcut reached VOCO: {error}");
        }
    }
}

fn forget_at(state: &AtomicU8, path: Option<&Path>) {
    if let Some(path) = path {
        let _ = std::fs::remove_file(path);
    }
    state.store(NOT_SEEN, Ordering::SeqCst);
}

#[cfg(test)]
mod tests {
    use super::*;

    fn folder(name: &str) -> PathBuf {
        let folder = std::env::temp_dir().join(format!(
            "voco-command-binding-{name}-{}",
            std::process::id()
        ));
        let _ = std::fs::remove_dir_all(&folder);
        std::fs::create_dir_all(&folder).unwrap();
        folder
    }

    #[test]
    fn a_toggle_by_the_command_is_remembered_across_starts_until_reset() {
        let folder = folder("remembered");
        let note = folder.join(FILE);
        let first_run = AtomicU8::new(UNREAD);
        assert!(!seen_at(&first_run, Some(&note)));
        note_at(&first_run, Some(&note));
        assert!(seen_at(&first_run, Some(&note)));
        // The next start reads it from disk.
        let next_run = AtomicU8::new(UNREAD);
        assert!(seen_at(&next_run, Some(&note)));
        forget_at(&next_run, Some(&note));
        assert!(!seen_at(&next_run, Some(&note)));
        assert!(!seen_at(&AtomicU8::new(UNREAD), Some(&note)));
        std::fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn the_note_is_read_from_disk_once_and_written_once() {
        let folder = folder("once");
        let note = folder.join(FILE);
        let run = AtomicU8::new(UNREAD);
        assert!(!seen_at(&run, Some(&note)));
        // Another process's note isn't looked for again: a toggle never waits
        // for the filesystem.
        std::fs::write(&note, "").unwrap();
        assert!(!seen_at(&run, Some(&note)));
        note_at(&run, Some(&note));
        std::fs::remove_file(&note).unwrap();
        note_at(&run, Some(&note));
        assert!(!note.exists(), "a second toggle writes nothing");
        assert!(seen_at(&run, Some(&note)));
        std::fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn without_a_config_folder_the_run_still_remembers() {
        let run = AtomicU8::new(UNREAD);
        assert!(!seen_at(&run, None));
        note_at(&run, None);
        assert!(seen_at(&run, None));
    }
}
