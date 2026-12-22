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
//!
//! Sway and Hyprland have no keyboard settings: a key is a line in the
//! compositor's configuration there, and every text that asks the person to
//! bind one says that instead (`bind_step`).
use crate::login_start::ByHand;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU8, Ordering};

const FILE: &str = "toggle-command";

/// Noted beside the config once the person has been told that something else
/// has the fix shortcut.
const FIX_TAKEN_FILE: &str = "fix-shortcut-taken";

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
    if let Some(path) = fix_taken_path() {
        let _ = std::fs::remove_file(path);
    }
}

fn fix_taken_path() -> Option<PathBuf> {
    path().map(|path| path.with_file_name(FIX_TAKEN_FILE))
}

/// The desktop refused VOCO the fix shortcut, because something else has it.
/// Pressing it would then do that other thing and never say why, so VOCO says
/// so, once per installation and after setup. True once the person was told.
pub fn fix_taken() -> bool {
    let done = crate::config::AppConfig::load().is_ok_and(|config| config.onboarding_completed);
    tell_fix_taken_at(fix_taken_path().as_deref(), done, |title, body| {
        crate::send_notification(title, body)
    })
}

/// GNOME still runs a VOCO panel from before the update, which leaves the fix
/// shortcut to the app, where it can type a z. Nothing else says that VOCO has
/// a fix but waits for a sign-in, so VOCO does, once per launch.
pub fn fix_waits_for_sign_in() {
    static TOLD: std::sync::Once = std::sync::Once::new();
    if !crate::config::AppConfig::load().is_ok_and(|config| config.onboarding_completed) {
        return;
    }
    TOLD.call_once(|| {
        let keys = crate::FIX_HOTKEY;
        crate::send_notification(
            &format!("Sign out once to use {keys}"),
            &format!("GNOME still runs the VOCO panel from before the update. After you sign out and back in, {keys} fixes your last dictation. Until then {keys} goes to your app."),
        );
    });
}

fn tell_fix_taken_at(path: Option<&Path>, setup_done: bool, tell: impl Fn(&str, &str)) -> bool {
    let Some(path) = path else {
        return false;
    };
    if path.exists() {
        return true;
    }
    // Without the note VOCO would say it at every start.
    if !setup_done || crate::config::atomic_write(path, "").is_err() {
        return false;
    }
    let keys = crate::FIX_HOTKEY;
    tell(
        &format!("{keys} is already in use"),
        &format!("VOCO uses {keys} to fix a word it got wrong, but something else on your desktop has those keys. Give the command voco --fix another key in your desktop's keyboard settings."),
    );
    true
}

/// The lines that give `voco --toggle` a key, by the file they go in:
/// Hyprland reads either of two. VOCO holds Shift while it pastes, so a
/// file's lines together take the key with Shift held too, and every text
/// gives them all: a second line, or Hyprland's `ignore_mods`.
/// `docs/install.md` and `shortcutPresentation.ts` give the same lines.
pub(crate) fn lines(compositor: ByHand) -> &'static [(&'static [&'static str], &'static str)] {
    match compositor {
        ByHand::Sway => &[(
            &[
                "bindsym F8 exec voco --toggle",
                "bindsym Shift+F8 exec voco --toggle",
            ],
            "Sway's configuration",
        )],
        ByHand::Hyprland => &[
            (
                &[
                    "bind = , F8, exec, voco --toggle",
                    "bind = SHIFT, F8, exec, voco --toggle",
                ],
                "hyprland.conf",
            ),
            (
                &[r#"hl.bind("F8", hl.dsp.exec_cmd("voco --toggle"), { ignore_mods = true })"#],
                "hyprland.lua",
            ),
        ],
    }
}

/// Where those lines go, for a text that gives no line.
pub(crate) fn files(compositor: ByHand) -> &'static str {
    match compositor {
        ByHand::Sway => "Sway's configuration",
        ByHand::Hyprland => "hyprland.conf or hyprland.lua",
    }
}

/// What the person does to give `voco --toggle` a key, to go on in a
/// sentence: `to` is what the desktop's keyboard settings would call it.
pub(crate) fn bind_step(compositor: Option<ByHand>, to: &str) -> String {
    match compositor {
        None => {
            format!("assign the command voco --toggle to {to} in your desktop's keyboard settings")
        }
        Some(compositor) => {
            let files: Vec<String> = lines(compositor)
                .iter()
                .map(|(lines, file)| match lines {
                    [line] => format!("a line such as {line} to {file}"),
                    lines => format!("lines such as {} to {file}", lines.join(" and ")),
                })
                .collect();
            format!("add {}", files.join(", or "))
        }
    }
}

/// `bind_step` as a sentence of its own.
pub(crate) fn bind_sentence(compositor: Option<ByHand>, to: &str) -> String {
    let step = bind_step(compositor, to);
    let mut letters = step.chars();
    let first = letters.next().map(|letter| letter.to_ascii_uppercase());
    format!("{}{}.", first.unwrap_or_default(), letters.as_str())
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
    fn a_taken_fix_shortcut_is_told_once_and_only_after_setup() {
        let folder = folder("fix-taken");
        let note = folder.join(FIX_TAKEN_FILE);
        let told = std::cell::RefCell::new(Vec::new());
        let tell = |title: &str, body: &str| told.borrow_mut().push(format!("{title}. {body}"));
        assert!(!tell_fix_taken_at(Some(&note), false, tell));
        assert!(told.borrow().is_empty());
        assert!(tell_fix_taken_at(Some(&note), true, tell));
        assert!(tell_fix_taken_at(Some(&note), true, tell));
        assert_eq!(told.borrow().len(), 1);
        assert!(told.borrow()[0].contains("Super+Z") && told.borrow()[0].contains("voco --fix"));
        // Where it can't be noted it isn't told, or every start would tell it.
        assert!(!tell_fix_taken_at(None, true, tell));
        std::fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn a_key_is_a_line_of_configuration_where_no_keyboard_settings_exist() {
        assert_eq!(
            bind_sentence(None, "a shortcut"),
            "Assign the command voco --toggle to a shortcut in your desktop's keyboard settings."
        );
        assert_eq!(
            bind_sentence(Some(ByHand::Sway), "a shortcut"),
            "Add lines such as bindsym F8 exec voco --toggle and bindsym Shift+F8 exec voco --toggle to Sway's configuration."
        );
        assert_eq!(
            bind_step(Some(ByHand::Hyprland), "a key"),
            r#"add lines such as bind = , F8, exec, voco --toggle and bind = SHIFT, F8, exec, voco --toggle to hyprland.conf, or a line such as hl.bind("F8", hl.dsp.exec_cmd("voco --toggle"), { ignore_mods = true }) to hyprland.lua"#
        );
    }

    #[test]
    fn without_a_config_folder_the_run_still_remembers() {
        let run = AtomicU8::new(UNREAD);
        assert!(!seen_at(&run, None));
        note_at(&run, None);
        assert!(seen_at(&run, None));
    }
}
