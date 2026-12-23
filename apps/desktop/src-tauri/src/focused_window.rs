//! Which window has the keyboard, and whether keys may ask it for its text.
//!
//! Only for a fix by keys (fix_keys.rs), which sends an app chords it must
//! never send a terminal. Each desktop answers in its own way: the X server,
//! the GNOME companion, KWin, Sway and Hyprland. Where none does, there is no
//! fix.
//!
//! A terminal is known by what makes it one. The program that draws it holds
//! the controlling end of a pseudo-terminal, `/dev/ptmx`, open: GNOME
//! Terminal, Konsole, xterm, kitty, and one inside another app's own process,
//! as in Kate. That is read from the window's process and needs no list. The
//! names below only catch the ones whose process can't be read. A browser's
//! page runs no pseudo-terminal of its own, so a terminal in one isn't seen
//! here: fix_keys.rs asks with keys such a terminal keeps to itself. Nor is VS
//! Code's, which lives in another process than its window.

use std::path::{Path, PathBuf};
use std::time::Duration;

use crate::fix_field::Refusal;

/// A window, never its title.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct Window {
    /// Tells one window of this desktop from another.
    pub(crate) id: String,
    /// The app's name, as its window gives it.
    pub(crate) class: String,
    pub(crate) process: Option<u32>,
}

/// Parts of names, in lower case: of terminals, and of windows where these
/// chords mean something else. Those hand their keys to another computer, or
/// have modes or cells, or paste beside a selection, as Emacs does.
const TERMINALS: [&str; 23] = [
    "term",
    "konsole",
    "kitty",
    "alacritty",
    "foot",
    "footclient",
    "ghostty",
    "tilix",
    "yakuake",
    "guake",
    "tilda",
    "ptyxis",
    "kgx",
    "org.gnome.console",
    "urxvt",
    "rxvt",
    "hyper",
    "tabby",
    "rio",
    "blackbox",
    "cool-retro",
    "warp",
    "contour",
];
const OTHERS: [&str; 26] = [
    "virtualbox",
    "vmware",
    "virt-manager",
    "virt-viewer",
    "remote-viewer",
    "qemu",
    "gnome-boxes",
    "org.gnome.boxes",
    "org.gnome.connections",
    "remmina",
    "vncviewer",
    "tigervnc",
    "realvnc",
    "rdp",
    "krdc",
    "anydesk",
    "teamviewer",
    "rustdesk",
    "moonlight",
    "looking-glass",
    "emacs",
    "gvim",
    "nvim",
    "neovide",
    "gnumeric",
    "calligrasheets",
];
/// Menu categories of the same two kinds, and of games.
const TERMINAL_CATEGORY: &str = "TerminalEmulator";
const OTHER_CATEGORIES: [&str; 4] = ["RemoteAccess", "Emulator", "Game", "Spreadsheet"];

/// Whether `class` is, or starts or ends a word with, one of `names`.
fn named(class: &str, names: &[&str]) -> bool {
    let class = class.to_lowercase();
    names.iter().any(|name| match name.len() {
        // Short ones only as whole words: "rio" is in "librewolf-priority".
        0..=5 if *name != "term" => class
            .split(|letter: char| !letter.is_alphanumeric())
            .any(|word| word == *name),
        _ => class.contains(name),
    })
}

/// LibreOffice's windows share a process, and one of them may be a spreadsheet,
/// where the keys go to cells: only Writer's own is known to be text.
fn office_but_writer(class: &str) -> bool {
    named(class, &["libreoffice", "soffice"]) && !named(class, &["writer"])
}

/// What a process says of the terminals it holds.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Terminals {
    Holds,
    None,
    Unreadable,
}

fn terminals(files: &Path) -> Terminals {
    let Ok(entries) = std::fs::read_dir(files) else {
        return Terminals::Unreadable;
    };
    for entry in entries.flatten() {
        // A file closed meanwhile is gone.
        if let Ok(target) = std::fs::read_link(entry.path()) {
            if target.ends_with("ptmx") {
                return Terminals::Holds;
            }
        }
    }
    Terminals::None
}

/// The libraries a window's process has loaded that change how VOCO asks it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Toolkit {
    /// Qt's own fields, and no web page in the same process.
    Qt,
    /// Right leaves the caret at the selection's start: KDE's text editor, in
    /// Kate and KWrite, and LibreOffice.
    LeavesCaret,
    Other,
}

fn toolkit_of(maps: &str) -> Toolkit {
    let has = |name: &str| maps.contains(name);
    if ["KF5TextEditor", "KF6TextEditor", "libvclplug"]
        .iter()
        .any(|name| has(name))
    {
        Toolkit::LeavesCaret
    } else if (has("libQt5Gui") || has("libQt6Gui"))
        && !["WebEngine", "WebKit", "libxul", "libcef"]
            .iter()
            .any(|web| has(web))
    {
        Toolkit::Qt
    } else {
        Toolkit::Other
    }
}

/// The menu categories of the app a window names, from its desktop entry.
fn categories(class: &str, folders: &[PathBuf]) -> Vec<String> {
    if class.is_empty() || class.contains('/') {
        return Vec::new();
    }
    let names = [
        format!("{class}.desktop"),
        format!("{}.desktop", class.to_lowercase()),
    ];
    folders
        .iter()
        .flat_map(|folder| names.iter().map(move |name| folder.join(name)))
        .find_map(|path| std::fs::read_to_string(path).ok())
        .and_then(|entry| {
            entry
                .lines()
                .find_map(|line| line.strip_prefix("Categories=").map(str::to_owned))
        })
        .map(|line| line.split(';').map(str::to_owned).collect())
        .unwrap_or_default()
}

fn application_folders() -> Vec<PathBuf> {
    let home = std::env::var_os("XDG_DATA_HOME")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|home| PathBuf::from(home).join(".local/share")));
    let shared = std::env::var("XDG_DATA_DIRS")
        .ok()
        .filter(|dirs| !dirs.is_empty())
        .unwrap_or_else(|| "/usr/local/share:/usr/share".into());
    home.into_iter()
        .chain(shared.split(':').map(PathBuf::from))
        .map(|folder| folder.join("applications"))
        .collect()
}

impl Window {
    /// What this window's process is made with, as far as it can be read.
    pub(crate) fn toolkit(&self) -> Toolkit {
        self.process
            .and_then(|process| std::fs::read(format!("/proc/{process}/maps")).ok())
            .map_or(Toolkit::Other, |maps| {
                toolkit_of(&String::from_utf8_lossy(&maps))
            })
    }

    /// Why no key may ask this window anything. A window VOCO can't place is
    /// refused too.
    pub(crate) fn refusal(&self) -> Option<Refusal> {
        let files = self
            .process
            .filter(|process| *process > 1)
            .map(|process| PathBuf::from(format!("/proc/{process}/fd")));
        self.refusal_with(files.as_deref(), &application_folders())
    }

    fn refusal_with(&self, files: Option<&Path>, folders: &[PathBuf]) -> Option<Refusal> {
        let kinds = categories(&self.class, folders);
        let is = |category: &str| kinds.iter().any(|kind| kind == category);
        if named(&self.class, &TERMINALS) || is(TERMINAL_CATEGORY) {
            return Some(Refusal::Terminal);
        }
        if self.class.is_empty()
            || named(&self.class, &OTHERS)
            || office_but_writer(&self.class)
            || OTHER_CATEGORIES.iter().any(|category| is(category))
        {
            return Some(Refusal::UnknownWindow);
        }
        match files.map_or(Terminals::Unreadable, terminals) {
            Terminals::Holds => Some(Refusal::Terminal),
            Terminals::Unreadable => Some(Refusal::UnknownWindow),
            Terminals::None => None,
        }
    }
}

/// Gets the desktop ready for that question, while the person speaks.
pub(crate) fn prepare() {
    let _ = now();
}

/// The window the keys go to, where this desktop says so.
pub(crate) fn now() -> Option<Window> {
    if !matches!(
        crate::session_type_from_environment(),
        crate::SessionType::Wayland
    ) {
        return crate::x11_keyboard::focused_window();
    }
    if crate::panel::companion_asks_for_work() {
        return crate::panel::companion_window();
    }
    if crate::hyprland_keys::here() {
        return crate::hyprland_keys::window();
    }
    if let Some(path) = std::env::var_os("SWAYSOCK") {
        return of_sway(&sway_tree(Path::new(&path))?);
    }
    plasma::now()
}

fn number(value: &serde_json::Value) -> Option<u32> {
    value.as_u64()?.try_into().ok()
}

/// Sway's window tree, over its socket: i3's messages, a magic word, the
/// length and the kind.
fn sway_tree(path: &Path) -> Option<serde_json::Value> {
    use std::io::{Read, Write};
    const MAGIC: &[u8] = b"i3-ipc";
    const GET_TREE: u32 = 4;
    const LIMIT: u32 = 16 << 20;
    let mut stream = std::os::unix::net::UnixStream::connect(path).ok()?;
    let wait = Some(Duration::from_millis(500));
    stream.set_read_timeout(wait).ok()?;
    stream.set_write_timeout(wait).ok()?;
    let ask = [MAGIC, &0u32.to_ne_bytes(), &GET_TREE.to_ne_bytes()].concat();
    stream.write_all(&ask).ok()?;
    let mut head = [0; 14];
    stream.read_exact(&mut head).ok()?;
    let length = u32::from_ne_bytes(head[6..10].try_into().ok()?);
    if &head[..6] != MAGIC || length > LIMIT {
        return None;
    }
    let mut body = vec![0; length as usize];
    stream.read_exact(&mut body).ok()?;
    serde_json::from_slice(&body).ok()
}

fn of_sway(node: &serde_json::Value) -> Option<Window> {
    if node["focused"] == true && node["pid"].is_u64() {
        let class = node["app_id"]
            .as_str()
            .or_else(|| node["window_properties"]["class"].as_str())?;
        return Some(Window {
            id: node["id"].to_string(),
            class: class.to_owned(),
            process: number(&node["pid"]),
        });
    }
    ["nodes", "floating_nodes"]
        .iter()
        .filter_map(|kind| node[kind].as_array())
        .flatten()
        .find_map(of_sway)
}

/// KWin's list of windows, which it gives a program whose desktop entry asks
/// for it, as VOCO.desktop does with `X-KDE-Wayland-Interfaces`.
///
/// Only ever ask for a window by its uuid. KWin 6 answers the older request, by
/// number, with two objects under one id, and is gone when VOCO's connection
/// ends: the whole desktop with it.
mod plasma {
    use std::sync::{Mutex, MutexGuard};
    use std::time::{Duration, Instant};

    use super::Window;
    use crate::wayland_wire::{Arg, Event, Wire, FIRST_OBJECT};

    const INTERFACE: &str = "org_kde_plasma_window_management";
    /// From here on the list gives each window's uuid. Plasma 5.24 has 14.
    const VERSION: u32 = 13;
    /// The list's request for a window by its uuid, and the event naming one.
    const GET_WINDOW_BY_UUID: u16 = 2;
    const WINDOW_WITH_UUID: u16 = 4;
    const ACTIVE: u32 = 1;
    /// More windows than this and VOCO asks no further.
    const LIMIT: usize = 500;

    /// A connection kept from one question to the next. KWin takes a third of a
    /// second to let a new one in, and a fix asks a dozen times.
    struct Kept {
        wire: Wire,
        /// The global's name, and the next id for an object of VOCO's.
        name: u32,
        next: u32,
        used: Instant,
    }

    /// Each question leaves a few objects behind, so a connection ends once
    /// nothing has been asked for this long.
    const KEEP: Duration = Duration::from_secs(20);

    fn kept() -> MutexGuard<'static, Option<Kept>> {
        static KEPT: Mutex<Option<Kept>> = Mutex::new(None);
        KEPT.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn connect() -> Option<Kept> {
        let mut wire = Wire::connect().ok()?;
        wire.list_globals().ok()?;
        let (name, _) = wire
            .global(INTERFACE)
            .filter(|(_, version)| *version >= VERSION)?;
        Some(Kept {
            wire,
            name,
            next: FIRST_OBJECT,
            used: Instant::now(),
        })
    }

    pub(super) fn now() -> Option<Window> {
        let mut kept = kept();
        let old = kept
            .take()
            .filter(|kept| kept.used.elapsed() < KEEP)
            .and_then(asked);
        // KWin may have started anew since.
        let fresh = old.is_none();
        let (connection, active) = match old {
            Some(answered) => answered,
            None => asked(connect()?)?,
        };
        if fresh {
            // Nobody asks again after the last question of a fix.
            std::thread::spawn(|| {
                while self::kept()
                    .as_ref()
                    .is_some_and(|kept| kept.used.elapsed() < KEEP)
                {
                    std::thread::sleep(KEEP);
                }
                *self::kept() = None;
            });
        }
        *kept = Some(connection);
        active
    }

    /// The active window, asked anew over `kept`: the list is bound again, so
    /// KWin tells every window as it is now. None where the connection failed.
    fn asked(mut kept: Kept) -> Option<(Kept, Option<Window>)> {
        let Kept {
            wire, name, next, ..
        } = &mut kept;
        let list = *next;
        wire.bind(*name, INTERFACE, VERSION, list).ok()?;
        let windows = listed(&wire.settle().ok()?, list);
        for (index, window) in windows.iter().enumerate() {
            let object = Arg::Uint(list + 1 + index as u32);
            wire.send(list, GET_WINDOW_BY_UUID, &[object, Arg::Text(window)])
                .ok()?;
        }
        let events = wire.settle().ok()?;
        *next = list + 1 + windows.len() as u32;
        kept.used = Instant::now();
        let active = active(&events, list).and_then(|mut active| {
            // Its uuid, which stays the window's.
            let object: u32 = active.id.parse().ok()?;
            active.id = windows.get((object - list - 1) as usize)?.clone();
            Some(active)
        });
        Some((kept, active))
    }

    /// The uuids of the windows KWin lists through `list`.
    pub(super) fn listed(events: &[Event], list: u32) -> Vec<String> {
        events
            .iter()
            .filter(|event| (event.object, event.opcode) == (list, WINDOW_WITH_UUID))
            .filter_map(|event| Some(event.text(1)?.0))
            .take(LIMIT)
            .collect()
    }

    /// The one window that says it is active, by its object, among those asked for
    /// through `list`: earlier questions' windows go on telling theirs.
    pub(super) fn active(events: &[Event], list: u32) -> Option<Window> {
        // Its state_changed, app_id_changed and pid_changed.
        let last = |object: u32, opcode: u16| {
            events
                .iter()
                .rev()
                .find(|event| (event.object, event.opcode) == (object, opcode))
        };
        let mut active = events
            .iter()
            .filter(|event| event.object > list && event.opcode == 2)
            .map(|event| event.object)
            .filter(|object| {
                last(*object, 2)
                    .and_then(|event| event.uint(0))
                    .is_some_and(|state| state & ACTIVE != 0)
            });
        let object = active.next()?;
        if active.any(|other| other != object) {
            return None;
        }
        Some(Window {
            id: object.to_string(),
            class: last(object, 1)?.text(0)?.0,
            process: last(object, 10).and_then(|event| event.uint(0)),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn window(class: &str) -> Window {
        Window {
            id: "1".into(),
            class: class.into(),
            process: Some(2),
        }
    }

    struct Folder(PathBuf);

    impl Folder {
        fn new(name: &str) -> Self {
            let path =
                std::env::temp_dir().join(format!("voco-window-{name}-{}", std::process::id()));
            std::fs::create_dir_all(&path).unwrap();
            Self(path)
        }
    }

    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn a_terminal_is_known_by_the_pseudo_terminal_it_holds() {
        let files = Folder::new("files");
        let ask = |class: &str, files: Option<&Path>| window(class).refusal_with(files, &[]);
        std::os::unix::fs::symlink("/dev/pts/3", files.0.join("1")).unwrap();
        // Started from a terminal, which every app may be.
        assert_eq!(ask("firefox", Some(&files.0)), None);
        assert_eq!(ask("my-own-shell", Some(&files.0)), None);
        std::os::unix::fs::symlink("/dev/ptmx", files.0.join("7")).unwrap();
        assert_eq!(ask("my-own-shell", Some(&files.0)), Some(Refusal::Terminal));
        assert_eq!(ask("firefox", None), Some(Refusal::UnknownWindow));
        let gone = files.0.join("gone");
        assert_eq!(ask("firefox", Some(&gone)), Some(Refusal::UnknownWindow));
        // This process has none, and a real one is found where it is held.
        let own = PathBuf::from("/proc/self/fd");
        let held = std::fs::File::open("/dev/ptmx");
        if held.is_ok() {
            assert_eq!(terminals(&own), Terminals::Holds);
        }
    }

    #[test]
    fn terminals_and_other_computers_are_known_by_name_too() {
        let files = Folder::new("none");
        let ask = |class: &str| window(class).refusal_with(Some(&files.0), &[]);
        for class in [
            "XTerm",
            "UXTerm",
            "org.gnome.Terminal",
            "gnome-terminal-server",
            "org.kde.konsole",
            "kitty",
            "foot",
            "footclient",
            "com.mitchellh.ghostty",
            "org.wezfurlong.wezterm",
            "xfce4-terminal",
            "org.gnome.Ptyxis",
        ] {
            assert_eq!(ask(class), Some(Refusal::Terminal), "{class}");
        }
        for class in [
            "org.remmina.Remmina",
            "VirtualBox Machine",
            "vncviewer",
            "Emacs",
            "gvim",
            "libreoffice-calc",
            "libreoffice-startcenter",
            "soffice",
            "",
        ] {
            assert_eq!(ask(class), Some(Refusal::UnknownWindow), "{class}");
        }
        for class in [
            "firefox",
            "chromium-browser",
            "Slack",
            "code",
            "discord",
            "obsidian",
            "org.kde.kate",
            "libreoffice-writer",
            "org.telegram.desktop",
        ] {
            assert_eq!(ask(class), None, "{class}");
        }
    }

    #[test]
    fn a_process_tells_its_toolkit() {
        for (maps, toolkit) in [
            ("libQt6Gui.so.6.4.2 libQt6Widgets.so.6", Toolkit::Qt),
            ("libQt5Gui.so.5 libQt5WebEngineCore.so.5", Toolkit::Other),
            ("libQt5Gui.so.5 libKF5TextEditor.so.5", Toolkit::LeavesCaret),
            ("libQt5Gui.so.5 libvclplug_kf5lo.so", Toolkit::LeavesCaret),
            ("libxul.so libgtk-3.so.0", Toolkit::Other),
        ] {
            assert_eq!(toolkit_of(maps), toolkit, "{maps}");
        }
    }

    #[test]
    fn a_menu_category_says_what_an_app_is() {
        let folder = Folder::new("entries");
        for (name, category) in [
            ("com.example.Shell", "System;TerminalEmulator;"),
            ("com.example.Far", "Network;RemoteAccess;"),
            ("com.example.Notes", "Office;"),
        ] {
            let entry = format!("[Desktop Entry]\nName=X\nCategories={category}\n");
            std::fs::write(folder.0.join(format!("{name}.desktop")), entry).unwrap();
        }
        let files = Folder::new("quiet");
        let ask = |class: &str| {
            window(class).refusal_with(Some(&files.0), std::slice::from_ref(&folder.0))
        };
        assert_eq!(ask("com.example.Shell"), Some(Refusal::Terminal));
        assert_eq!(ask("com.example.Far"), Some(Refusal::UnknownWindow));
        assert_eq!(ask("com.example.Notes"), None);
        assert!(categories("../passwd", std::slice::from_ref(&folder.0)).is_empty());
    }

    #[test]
    fn sway_names_its_window() {
        let sway = serde_json::json!({"id": 1, "focused": false, "nodes": [
            {"id": 2, "focused": false, "pid": 5, "app_id": "foot", "nodes": []},
            {"id": 3, "focused": false, "nodes": [], "floating_nodes": [
                {"id": 9, "focused": true, "pid": 77, "app_id": null,
                 "window_properties": {"class": "Slack"}, "nodes": []}]}]});
        let found = of_sway(&sway).unwrap();
        assert_eq!(
            (found.id.as_str(), found.class.as_str(), found.process),
            ("9", "Slack", Some(77))
        );
    }

    #[test]
    fn plasma_lists_its_windows_by_uuid() {
        use crate::wayland_wire::Event;
        // The number, then "{a}" as a string argument.
        let window = [7, 4, u32::from_ne_bytes(*b"{a}\0")];
        let events = [
            Event::of(4, 1, &[7]),
            Event::of(4, 4, &window),
            Event::of(5, 4, &window),
        ];
        assert_eq!(plasma::listed(&events, 4), ["{a}"]);
    }

    #[test]
    fn only_one_active_window_counts_on_plasma() {
        use crate::wayland_wire::Event;
        // "app" as a string argument: its length with the end, then its bytes.
        let name = [4, u32::from_ne_bytes(*b"app\0")];
        let mut events = vec![
            Event::of(5, 1, &name),
            Event::of(5, 2, &[0]),
            Event::of(6, 1, &name),
            Event::of(6, 2, &[1]),
            Event::of(6, 10, &[42]),
        ];
        let found = plasma::active(&events, 4).unwrap();
        assert_eq!((found.class.as_str(), found.process), ("app", Some(42)));
        events.push(Event::of(5, 2, &[1]));
        assert_eq!(plasma::active(&events, 4), None);
        events.push(Event::of(6, 2, &[0]));
        assert_eq!(plasma::active(&events, 4).unwrap().id, "5");
    }
}
