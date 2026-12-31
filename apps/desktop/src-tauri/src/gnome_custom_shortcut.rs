//! VOCO's entry in GNOME's custom keyboard shortcuts, which holds the snap's
//! shortcut on GNOME Wayland (gnome_shortcut.rs; AGENTS.md, Shortcut). VOCO
//! adds it only when no GNOME window shortcut or other custom shortcut uses
//! the chord, and never changes another.
//!
//! GNOME's own schema for these keys isn't in the snap's runtime, so the snap
//! carries the same IDs, paths and types (packaging/snap/schemas).

use webkit2gtk::gio::{self, prelude::*};

const MEDIA_KEYS: &str = "org.gnome.settings-daemon.plugins.media-keys";
const CUSTOM: &str = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding";
const LIST: &str = "custom-keybindings";
const VOCO_PATH: &str = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/voco/";
/// The same shortcut with Shift, listed only while a dictation is under way.
const SHIFTED_PATH: &str =
    "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/voco-shift/";
const WINDOW_KEYBINDINGS: &str = "org.gnome.desktop.wm.keybindings";
const NAME: &str = "VOCO";
const SHIFTED_NAME: &str = "VOCO, as it types";
const UNREACHABLE: &str = "VOCO can't reach GNOME's keyboard shortcuts.";

/// The schema with every key VOCO uses of it, or none: a package reads the
/// desktop's own, and GLib ends a program that asks for a key it doesn't have.
fn schema(id: &str) -> Option<gio::SettingsSchema> {
    let keys: &[&str] = match id {
        MEDIA_KEYS => &[LIST],
        CUSTOM => &["name", "command", "binding"],
        _ => &[],
    };
    gio::SettingsSchemaSource::default()?
        .lookup(id, true)
        .filter(|schema| keys.iter().all(|key| schema.has_key(key)))
}

fn settings(id: &str, path: Option<&str>) -> Option<gio::Settings> {
    let schema = schema(id)?;
    Some(gio::Settings::new_full(
        &schema,
        None::<&gio::SettingsBackend>,
        path,
    ))
}

/// The snap can write GNOME's custom shortcuts.
pub fn available() -> bool {
    schema(MEDIA_KEYS).is_some() && schema(CUSTOM).is_some()
}

/// This snap's `voco --toggle`, a launch of about 150 ms for each press and
/// repeat.
fn launch_command() -> String {
    let instance = std::env::var("SNAP_INSTANCE_NAME").unwrap_or_else(|_| "voco".into());
    format!("/snap/bin/{instance} --toggle")
}

/// A call of the running VOCO's Toggle (panel.rs), which arrives in a few
/// milliseconds and waits for the answer.
fn call() -> String {
    format!(
        "dbus-send --session --print-reply --reply-timeout=2000 --dest={} {} {}.Toggle",
        crate::panel::NAME,
        crate::panel::PATH,
        crate::panel::INTERFACE,
    )
}

/// The command GNOME runs for each press, and each repeat while the chord is
/// held: the call, and `voco --toggle` where it reached no VOCO that knows it:
/// no `dbus-send` on this system, or a VOCO from before Toggle after a revert.
/// Never where only the answer is late: VOCO holds that call and toggles once
/// GTK's thread runs, and a launch beside it made one press toggle twice.
/// GNOME splits the command as a shell would but runs no shell, hence `sh`.
fn command() -> String {
    format!(
        "sh -c 'e=$({} 2>&1 >/dev/null) && exit; case $e in *NoReply*) exit ;; esac; {}'",
        call(),
        launch_command(),
    )
}

/// The commands earlier VOCOs gave the shortcut: the launch alone, then the
/// call with the launch after any failure, a late answer's included.
fn earlier_commands() -> [String; 2] {
    let launch = launch_command();
    let either = format!("sh -c '{} >/dev/null 2>&1 || {launch}'", call());
    [launch, either]
}

/// VOCO's own shortcut, added by an earlier VOCO, takes the current command.
/// Its keys, and every other shortcut, stay as they are.
pub fn update_command() {
    let Some(media_keys) = settings(MEDIA_KEYS, None) else {
        return;
    };
    if !custom_paths(&media_keys)
        .iter()
        .any(|path| path == VOCO_PATH)
    {
        return;
    }
    let Some(voco) = settings(CUSTOM, Some(VOCO_PATH)) else {
        return;
    };
    if earlier_commands().contains(&voco.string("command").into()) {
        if let Err(error) = voco.set_string("command", &command()) {
            log::warn!("Could not update the command of VOCO's GNOME shortcut: {error}");
        }
        gio::Settings::sync();
    }
}

/// GTK accelerators compare without case or modifier order: "<Super>x" and
/// "<super>X" are one chord.
fn same_chord(first: &str, second: &str) -> bool {
    fn parts(accelerator: &str) -> (Vec<String>, String) {
        let lower = accelerator.trim().to_ascii_lowercase();
        let mut modifiers = Vec::new();
        let mut rest = lower.as_str();
        while let Some(start) = rest.strip_prefix('<') {
            let Some(end) = start.find('>') else { break };
            let name = &start[..end];
            modifiers.push(match name {
                "control" | "ctrl" | "primary" => "control".to_owned(),
                other => other.to_owned(),
            });
            rest = &start[end + 1..];
        }
        modifiers.sort();
        (modifiers, rest.to_owned())
    }
    !first.trim().is_empty() && parts(first) == parts(second)
}

fn custom_paths(media_keys: &gio::Settings) -> Vec<String> {
    media_keys
        .strv(LIST)
        .iter()
        .map(|path| path.to_string())
        .collect()
}

/// What already uses `accelerator`, by its name in GNOME, if anything.
fn conflict(accelerator: &str, media_keys: &gio::Settings) -> Option<String> {
    if let Some(window) = settings(WINDOW_KEYBINDINGS, None) {
        if let Some(schema) = schema(WINDOW_KEYBINDINGS) {
            for key in schema.list_keys() {
                let value = window.value(&key);
                let Some(bindings) = value.get::<Vec<String>>() else {
                    continue;
                };
                if bindings
                    .iter()
                    .any(|binding| same_chord(binding, accelerator))
                {
                    return Some(format!("GNOME's {key} shortcut"));
                }
            }
        }
    }
    for path in custom_paths(media_keys) {
        if path == VOCO_PATH || path == SHIFTED_PATH {
            continue;
        }
        let Some(custom) = settings(CUSTOM, Some(&path)) else {
            continue;
        };
        if same_chord(&custom.string("binding"), accelerator) {
            let name = custom.string("name");
            return Some(if name.is_empty() {
                "another custom shortcut".to_owned()
            } else {
                format!("your custom shortcut “{name}”")
            });
        }
    }
    None
}

/// GNOME lists VOCO's custom shortcut, whatever its keys and command.
pub fn listed() -> bool {
    settings(MEDIA_KEYS, None).is_some_and(|media_keys| {
        custom_paths(&media_keys)
            .iter()
            .any(|path| path == VOCO_PATH)
    })
}

/// VOCO's custom shortcut exists for `accelerator`.
pub fn present(accelerator: &str) -> bool {
    listed()
        && settings(CUSTOM, Some(VOCO_PATH)).is_some_and(|voco| {
            same_chord(&voco.string("binding"), accelerator) && voco.string("command") == command()
        })
}

/// The keys of VOCO's custom shortcut, as GNOME holds them: "<Super>x". None
/// when GNOME lists none, or it has no keys.
pub fn binding() -> Option<String> {
    if !listed() {
        return None;
    }
    let binding = settings(CUSTOM, Some(VOCO_PATH))?.string("binding");
    (!binding.trim().is_empty()).then(|| binding.to_string())
}

/// The command of VOCO's custom shortcut as GNOME holds it, for the portal
/// suite (portal_fixture.rs).
#[cfg(test)]
pub(crate) fn command_of_voco() -> Option<String> {
    listed()
        .then(|| settings(CUSTOM, Some(VOCO_PATH)).map(|voco| voco.string("command").to_string()))
        .flatten()
}

/// Gives VOCO's custom shortcut `command`, as another VOCO or a person would.
#[cfg(test)]
pub(crate) fn set_command_for_test(command: &str) {
    let voco = settings(CUSTOM, Some(VOCO_PATH)).expect("GNOME's shortcuts");
    voco.set_string("command", command).unwrap();
    gio::Settings::sync();
}

/// The custom shortcuts GNOME lists beside VOCO's own.
#[cfg(test)]
pub(crate) fn other_paths_for_test() -> String {
    let mut paths = settings(MEDIA_KEYS, None).map_or(Vec::new(), |keys| custom_paths(&keys));
    paths.retain(|path| path != VOCO_PATH);
    paths.join(" ")
}

/// Calls `changed` with the keys of VOCO's custom shortcut whenever they
/// change while GNOME lists it, as GNOME Settings does under Keyboard. The
/// signal arrives on the calling thread's main context for as long as the
/// returned settings live.
pub fn watch(changed: impl Fn(&str) + 'static) -> Option<gio::Settings> {
    let voco = settings(CUSTOM, Some(VOCO_PATH))?;
    voco.connect_changed(Some("binding"), move |_, _| {
        if let Some(binding) = binding() {
            changed(&binding);
        }
    });
    // GSettings reports changes of a key only once it has been read.
    let _ = voco.string("binding");
    Some(voco)
}

/// Lists `path` with `name`, VOCO's command and `accelerator`.
fn write(
    media_keys: &gio::Settings,
    path: &str,
    name: &str,
    accelerator: &str,
) -> Result<(), String> {
    let entry = settings(CUSTOM, Some(path)).ok_or(UNREACHABLE)?;
    let written = entry
        .set_string("name", name)
        .and_then(|()| entry.set_string("command", &command()))
        .and_then(|()| entry.set_string("binding", accelerator));
    let mut paths = custom_paths(media_keys);
    let listed = if paths.iter().any(|listed| listed == path) {
        Ok(())
    } else {
        paths.push(path.to_owned());
        media_keys.set_strv(LIST, paths)
    };
    written
        .and(listed)
        .map_err(|error| format!("GNOME didn't save VOCO's shortcut: {error}"))
}

/// Takes `gone` out of GNOME's list, and only them.
fn erase(media_keys: &gio::Settings, gone: &[&str]) {
    let mut paths = custom_paths(media_keys);
    paths.retain(|path| !gone.contains(&path.as_str()));
    let _ = media_keys.set_strv(LIST, paths);
    for path in gone {
        if let Some(entry) = settings(CUSTOM, Some(path)) {
            for key in ["name", "command", "binding"] {
                entry.reset(key);
            }
        }
    }
}

/// Adds VOCO's custom shortcut for `accelerator` ("<Super>x"), or says what
/// already uses it.
pub fn add(accelerator: &str, label: &str) -> Result<(), String> {
    let media_keys = settings(MEDIA_KEYS, None).ok_or(UNREACHABLE)?;
    if let Some(user) = conflict(accelerator, &media_keys) {
        return Err(format!(
            "{label} is already {user}. Choose another shortcut, or free {label} in GNOME Settings, under Keyboard."
        ));
    }
    let added = write(&media_keys, VOCO_PATH, NAME, accelerator);
    gio::Settings::sync();
    added
}

/// Lists VOCO's shortcut with Shift too, as `accelerator`, or with None takes
/// that one away. GNOME hears of it within milliseconds, so nothing waits for
/// the write. Keys that something else in GNOME uses stay with it.
pub fn hold_shifted(accelerator: Option<&str>) -> Result<(), String> {
    let media_keys = settings(MEDIA_KEYS, None).ok_or(UNREACHABLE)?;
    match accelerator {
        Some(accelerator) => match conflict(accelerator, &media_keys) {
            Some(user) => Err(format!("{accelerator} is already {user}")),
            None => write(&media_keys, SHIFTED_PATH, SHIFTED_NAME, accelerator),
        },
        None => {
            if custom_paths(&media_keys)
                .iter()
                .any(|path| path == SHIFTED_PATH)
            {
                erase(&media_keys, &[SHIFTED_PATH]);
            }
            Ok(())
        }
    }
}

/// For Reset: removes VOCO's custom shortcut and only it.
pub fn remove() {
    if let Some(media_keys) = settings(MEDIA_KEYS, None) {
        erase(&media_keys, &[VOCO_PATH, SHIFTED_PATH]);
        gio::Settings::sync();
    }
}

/// For a package once the snap is gone, which couldn't take its shortcut out
/// of GNOME's: GNOME gives keys to one shortcut only, so this one, whose
/// command has nothing left to run, keeps them from the companion. One whose
/// command the person wrote is theirs.
pub fn remove_left_by_snap() {
    if !listed() {
        return;
    }
    let Some(voco) = settings(CUSTOM, Some(VOCO_PATH)) else {
        return;
    };
    let left = String::from(voco.string("command"));
    if left == command() || earlier_commands().contains(&left) {
        log::info!("Removing the shortcut VOCO's snap left in GNOME's keyboard shortcuts");
        remove();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_shortcut_calls_voco_and_falls_back_to_launching_it() {
        let command = command();
        // GNOME parses the command as a desktop entry's Exec: a percent sign
        // would be a field code, and the shell part must stay one argument.
        assert!(!command.contains('%'), "{command}");
        assert!(
            command.starts_with("sh -c '") && command.ends_with('\''),
            "{command}"
        );
        assert_eq!(command.matches('\'').count(), 2, "{command}");
        assert!(command.contains(
            "--dest=com.sergiopesch.voco.Panel /com/sergiopesch/voco/Panel com.sergiopesch.voco.Panel1.Toggle"
        ), "{command}");
        // Waits for VOCO's answer, so a failed call runs the launch instead.
        assert!(
            command.contains("--print-reply")
                && command.ends_with(&format!("; {}'", launch_command())),
            "{command}"
        );
        assert!(launch_command().ends_with(" --toggle"));
    }

    /// Runs VOCO's command as GNOME does, with a `dbus-send` that ends with
    /// `error`, or without one on this system for None, and says whether it
    /// launched VOCO.
    fn launches_after(dbus_send: Option<&str>) -> bool {
        use std::os::unix::fs::{symlink, PermissionsExt};
        static RUNS: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
        let run = RUNS.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        let folder =
            std::env::temp_dir().join(format!("voco-gnome-command-{}-{run}", std::process::id()));
        std::fs::create_dir(&folder).unwrap();
        let script = |name: &str, body: &str| {
            let path = folder.join(name);
            std::fs::write(&path, format!("#!/bin/sh\n{body}\n")).unwrap();
            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o700)).unwrap();
            path
        };
        symlink("/bin/sh", folder.join("sh")).unwrap();
        let launched = folder.join("launched");
        let voco = script("voco", &format!(": > {}", launched.display()));
        if let Some(answer) = dbus_send {
            script("dbus-send", answer);
        }
        let line = command().replace(&launch_command(), &voco.display().to_string());
        let line = glib::shell_parse_argv(line).expect("GNOME can split the command");
        std::process::Command::new(&line[0])
            .args(&line[1..])
            .env("PATH", &folder)
            .status()
            .unwrap();
        let launches = launched.exists();
        std::fs::remove_dir_all(&folder).unwrap();
        launches
    }

    #[test]
    fn a_call_voco_holds_never_launches_it_too() {
        let failed = |error: &str| {
            format!("echo 'Error org.freedesktop.DBus.Error.{error}: Synthetic.' >&2; exit 1")
        };
        // VOCO answered, or has the call and toggles once GTK's thread runs.
        assert!(!launches_after(Some("echo 'method return time=1'")));
        assert!(
            !launches_after(Some(&failed("NoReply"))),
            "one press would toggle twice"
        );
        // The call reached no VOCO that knows it.
        assert!(launches_after(Some(&failed("ServiceUnknown"))));
        assert!(launches_after(Some(&failed("UnknownMethod"))));
        assert!(launches_after(None), "no dbus-send on this system");
    }

    #[test]
    fn chords_compare_without_case_or_modifier_order() {
        assert!(same_chord("<Super>x", "<super>X"));
        assert!(same_chord("<Control><Alt>t", "<Alt><Primary>T"));
        assert!(!same_chord("<Super>x", "<Super><Shift>x"));
        assert!(!same_chord("<Super>x", "<Alt>x"));
        assert!(
            !same_chord("", "<Super>x"),
            "an empty binding uses no chord"
        );
    }
}
