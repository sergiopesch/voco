//! Which Shift key makes Shift+Insert in a session's keymap.
//!
//! A key's name doesn't say what it does: a layout can give the left Shift
//! another job, such as switching layouts, and can call a key Shift_R that
//! holds Control. So VOCO asks libxkbcommon, which the compositor and every
//! toolkit take their keys from, what each step of its paste would do: Shift
//! and nothing else goes down, Insert is Insert under it, and nothing is left
//! held, locked or switched afterwards, in every layout of the keymap, since
//! a keymap doesn't say which of them is in use. Caps Lock and Num Lock count
//! too: an option can make a Shift key release Caps Lock instead while it is on.
//!
//! An Insert key that is the Compose key without Shift, as another option makes
//! it, still counts, here as on X11. Apps that take its Shift for used up paste
//! nothing, as KDE's own do, and Chromium on X11. But most Wayland apps and half
//! the X11 ones paste, Firefox and LibreOffice among them, so refusing would take
//! away more than it saves.
//!
//! GTK loads the library in every Wayland session, so VOCO opens the same one
//! rather than linking it. Without it, or with a keymap it can't read, there
//! is no answer.

use std::ffi::{c_char, c_int, c_void, CStr};
use std::path::Path;
use std::sync::OnceLock;

use evdev::KeyCode;

/// What a keymap says of VOCO's two Shift keys.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PasteShift {
    /// This key and Insert paste. The left one wherever it does.
    Key(KeyCode),
    /// Neither while Caps Lock or Num Lock is as it is now, and one of them
    /// once both are off.
    Locked,
    /// With either key the gesture would be some other command.
    Neither,
}

/// Which lock keys are on.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Locks {
    pub caps: bool,
    pub num: bool,
}

impl Locks {
    const ALL: [Self; 4] = [
        Self {
            caps: false,
            num: false,
        },
        Self {
            caps: true,
            num: false,
        },
        Self {
            caps: false,
            num: true,
        },
        Self {
            caps: true,
            num: true,
        },
    ];

    /// As the keyboards' lights show them, which the desktop sets. A light
    /// there is none of counts as off. So does each in the snap, which may not
    /// read them: every paste that tried would leave refusals in the system log.
    pub fn now() -> Self {
        if crate::confinement::is_snap() {
            return Self::default();
        }
        Self::lit(Path::new("/sys/class/leds"))
    }

    fn lit(lights: &Path) -> Self {
        let mut locks = Self::default();
        for light in std::fs::read_dir(lights).into_iter().flatten().flatten() {
            let name = light.file_name();
            let lock = match name.to_string_lossy().rsplit_once("::") {
                Some((_, "capslock")) => &mut locks.caps,
                Some((_, "numlock")) => &mut locks.num,
                _ => continue,
            };
            *lock |=
                std::fs::read_to_string(light.path().join("brightness")).is_ok_and(|brightness| {
                    brightness.trim().parse().is_ok_and(|level: u32| level > 0)
                });
        }
        locks
    }
}

/// Every evdev keymap adds 8 to the kernel's key codes.
const KEYCODE_OFFSET: u32 = 8;
const TEXT_V1: c_int = 1;
/// No include paths and no environment: the keymap is whole as it comes.
const CONTEXT_FLAGS: c_int = 1 | 2;
const LOG_LEVEL_CRITICAL: c_int = 10;
const UP: c_int = 0;
const DOWN: c_int = 1;
const MODS_EFFECTIVE: c_int = 1 << 3;
const LAYOUT_EFFECTIVE: c_int = 1 << 7;
const SHIFT_L: u32 = 0xffe1;
const SHIFT_R: u32 = 0xffe2;
const LEVEL2_LATCH: u32 = 0xfe02;
const INSERT: u32 = 0xff63;

type Object = *mut c_void;

/// Declares the functions VOCO takes from the library, and how it finds them.
macro_rules! functions {
    ($($name:ident: $symbol:literal, fn($($argument:ty),*) $(-> $result:ty)?;)*) => {
        struct Xkb {
            $($name: unsafe extern "C" fn($($argument),*) $(-> $result)?,)*
        }

        impl Xkb {
            /// # Safety
            /// `library` is an open libxkbcommon that is never closed.
            unsafe fn of(library: *mut c_void) -> Option<Self> {
                $(
                    let $name = libc::dlsym(library, $symbol.as_ptr());
                    if $name.is_null() {
                        return None;
                    }
                )*
                Some(Self {
                    $($name: std::mem::transmute::<
                        *mut c_void,
                        unsafe extern "C" fn($($argument),*) $(-> $result)?,
                    >($name),)*
                })
            }
        }
    };
}

// As xkbcommon.h declares them, all from its stable 0.5 interface.
functions! {
    context_new: c"xkb_context_new", fn(c_int) -> Object;
    context_unref: c"xkb_context_unref", fn(Object);
    context_set_log_level: c"xkb_context_set_log_level", fn(Object, c_int);
    keymap_new_from_buffer: c"xkb_keymap_new_from_buffer",
        fn(Object, *const c_char, usize, c_int, c_int) -> Object;
    keymap_unref: c"xkb_keymap_unref", fn(Object);
    keymap_num_layouts: c"xkb_keymap_num_layouts", fn(Object) -> u32;
    keymap_mod_get_index: c"xkb_keymap_mod_get_index", fn(Object, *const c_char) -> u32;
    state_new: c"xkb_state_new", fn(Object) -> Object;
    state_unref: c"xkb_state_unref", fn(Object);
    state_update_mask: c"xkb_state_update_mask",
        fn(Object, u32, u32, u32, u32, u32, u32) -> c_int;
    state_update_key: c"xkb_state_update_key", fn(Object, u32, c_int) -> c_int;
    state_serialize_mods: c"xkb_state_serialize_mods", fn(Object, c_int) -> u32;
    state_serialize_layout: c"xkb_state_serialize_layout", fn(Object, c_int) -> u32;
    state_key_get_syms: c"xkb_state_key_get_syms", fn(Object, u32, *mut *const u32) -> c_int;
}

fn library() -> Option<&'static Xkb> {
    static LIBRARY: OnceLock<Option<Xkb>> = OnceLock::new();
    LIBRARY
        .get_or_init(|| {
            // SAFETY: the library is never closed.
            unsafe {
                let library = libc::dlopen(
                    c"libxkbcommon.so.0".as_ptr(),
                    libc::RTLD_NOW | libc::RTLD_LOCAL,
                );
                (!library.is_null()).then(|| Xkb::of(library)).flatten()
            }
        })
        .as_ref()
}

/// One of libxkbcommon's objects, given back when it goes.
struct Owned(Object, unsafe extern "C" fn(Object));

impl Owned {
    fn new(object: Object, unref: unsafe extern "C" fn(Object)) -> Option<Self> {
        (!object.is_null()).then_some(Self(object, unref))
    }
}

impl Drop for Owned {
    fn drop(&mut self) {
        // SAFETY: the object is one reference this holds, given back once.
        unsafe { (self.1)(self.0) }
    }
}

/// The Shift key that pastes in this keymap with `locks` on: the first one that
/// does whatever is locked, or else that does now. `None` where it can't be told.
pub fn paste_shift(keymap: &str, locks: Locks) -> Option<PasteShift> {
    let xkb = library()?;
    let text = keymap.trim_end_matches('\0');
    // SAFETY: each object outlives the calls made with it, and the buffer is
    // `text`'s own bytes and length.
    unsafe {
        let context = Owned::new((xkb.context_new)(CONTEXT_FLAGS), xkb.context_unref)?;
        (xkb.context_set_log_level)(context.0, LOG_LEVEL_CRITICAL);
        let keymap = Owned::new(
            (xkb.keymap_new_from_buffer)(context.0, text.as_ptr().cast(), text.len(), TEXT_V1, 0),
            xkb.keymap_unref,
        )?;
        let layouts = (xkb.keymap_num_layouts)(keymap.0);
        let index = |name: &CStr| (xkb.keymap_mod_get_index)(keymap.0, name.as_ptr());
        let shift = 1_u32.checked_shl(index(c"Shift"))?;
        if layouts == 0 {
            return None;
        }
        let lock = |on: bool, name: &CStr| {
            on.then(|| 1_u32.checked_shl(index(name)))
                .flatten()
                .unwrap_or(0)
        };
        let pastes = |key, locks: Locks| {
            let locked = lock(locks.caps, c"Lock") | lock(locks.num, c"Mod2");
            for layout in 0..layouts {
                if !pastes_in(xkb, &keymap, shift, key, layout, locked)? {
                    return Some(false);
                }
            }
            Some(true)
        };
        let first = |states: &[Locks]| {
            for key in [KeyCode::KEY_LEFTSHIFT, KeyCode::KEY_RIGHTSHIFT] {
                let mut all = true;
                for locks in states {
                    all &= pastes(key, *locks)?;
                }
                if all {
                    return Some(Some(key));
                }
            }
            Some(None)
        };
        if let Some(key) = first(&Locks::ALL)? {
            return Some(PasteShift::Key(key));
        }
        if let Some(key) = first(&[locks])? {
            return Some(PasteShift::Key(key));
        }
        Some(match first(&[Locks::default()])? {
            Some(_) => PasteShift::Locked,
            None => PasteShift::Neither,
        })
    }
}

/// Whether VOCO's gesture with `key` as Shift is Shift+Insert, and only that,
/// in `layout` with the modifiers `locked` locked.
///
/// # Safety
/// `keymap` is a keymap of this library.
unsafe fn pastes_in(
    xkb: &Xkb,
    keymap: &Owned,
    shift: u32,
    key: KeyCode,
    layout: u32,
    locked: u32,
) -> Option<bool> {
    let state = Owned::new((xkb.state_new)(keymap.0), xkb.state_unref)?;
    (xkb.state_update_mask)(state.0, 0, 0, locked, 0, 0, layout);
    let code = |key: KeyCode| u32::from(key.code()) + KEYCODE_OFFSET;
    let held = || {
        (
            (xkb.state_serialize_mods)(state.0, MODS_EFFECTIVE),
            (xkb.state_serialize_layout)(state.0, LAYOUT_EFFECTIVE),
        )
    };
    // The symbol an app sees for a key pressed now, before the key itself
    // changes anything. 0 for none, which types nothing. A key with several
    // symbols is none of VOCO's.
    let symbol = |key: KeyCode| {
        let mut symbols = std::ptr::null();
        match (xkb.state_key_get_syms)(state.0, code(key), &mut symbols) {
            0 => Some(0),
            1 => Some(*symbols),
            _ => None,
        }
    };
    let at_rest = held();
    if !matches!(symbol(key), Some(0 | SHIFT_L | SHIFT_R | LEVEL2_LATCH)) {
        return Some(false);
    }
    (xkb.state_update_key)(state.0, code(key), DOWN);
    if held() != (at_rest.0 | shift, at_rest.1) || symbol(KeyCode::KEY_INSERT) != Some(INSERT) {
        return Some(false);
    }
    (xkb.state_update_key)(state.0, code(KeyCode::KEY_INSERT), DOWN);
    if held() != (at_rest.0 | shift, at_rest.1) {
        return Some(false);
    }
    (xkb.state_update_key)(state.0, code(KeyCode::KEY_INSERT), UP);
    (xkb.state_update_key)(state.0, code(key), UP);
    Some(held() == at_rest)
}

#[cfg(test)]
mod tests {
    use super::*;

    const LEFT: Option<PasteShift> = Some(PasteShift::Key(KeyCode::KEY_LEFTSHIFT));
    const RIGHT: Option<PasteShift> = Some(PasteShift::Key(KeyCode::KEY_RIGHTSHIFT));
    const NEITHER: Option<PasteShift> = Some(PasteShift::Neither);

    fn unlocked(keymap: &str) -> Option<PasteShift> {
        paste_shift(keymap, Locks::default())
    }

    /// A whole keymap of VOCO's keys and T, with each key's symbols and
    /// modifiers as given, the text between the key's braces.
    fn keymap(left: &str, right: &str, insert: &str, modifiers: &str) -> String {
        format!(
            r#"xkb_keymap {{
xkb_keycodes "voco" {{ minimum = 8; maximum = 255; <LFSH> = 50; <RTSH> = 62; <INS> = 118; <AD05> = 28; }};
xkb_types "voco" {{
  type "ONE_LEVEL" {{ modifiers = none; level_name[1] = "Any"; }};
  type "TWO_LEVEL" {{ modifiers = Shift; map[Shift] = 2; level_name[1] = "Base"; level_name[2] = "Shift"; }};
  type "ALPHABETIC" {{ modifiers = Shift+Lock; map[Shift] = 2; map[Lock] = 2; level_name[1] = "Base"; level_name[2] = "Caps"; }};
  type "PC_CONTROL_LEVEL2" {{ modifiers = Control; map[Control] = 2; level_name[1] = "Base"; level_name[2] = "Control"; }};
}};
xkb_compatibility "voco" {{
  interpret.useModMapMods = AnyLevel; interpret.repeat = False;
  interpret Shift_Lock+AnyOf(Shift+Lock) {{ action = LockMods(modifiers = Shift); }};
  interpret ISO_Level2_Latch+Exactly(Shift) {{ useModMapMods = level1; action = LatchMods(modifiers = Shift, clearLocks, latchToLock); }};
  interpret ISO_Next_Group+AnyOfOrNone(all) {{ useModMapMods = level1; action = LockGroup(group = +1); }};
  interpret Caps_Lock+AnyOfOrNone(all) {{ action = LockMods(modifiers = Lock); }};
  interpret Any+Exactly(Lock) {{ action = LockMods(modifiers = Lock); }};
  interpret Any+AnyOf(all) {{ action = SetMods(modifiers = modMapMods, clearLocks); }};
}};
xkb_symbols "voco" {{
  key <AD05> {{ [ t, T ] }};
  key <LFSH> {{ {left} }};
  key <RTSH> {{ {right} }};
  key <INS> {{ {insert} }};
  {modifiers}
}};
}};
"#
        )
    }

    const BOTH: &str = "modifier_map Shift { <LFSH>, <RTSH> };";
    const L: &str = "[ Shift_L ]";
    const R: &str = "[ Shift_R ]";
    const I: &str = "[ Insert ]";

    #[test]
    fn the_left_shift_pastes_wherever_it_can() {
        let toggles_with_control =
            "type = \"PC_CONTROL_LEVEL2\", [ Shift_L, ISO_Next_Group ], [ Shift_L, ISO_Next_Group ]";
        for (left, right) in [
            (L, R),
            (L, "[ ISO_Next_Group ]"),
            (L, "[ t, T ]"),
            (toggles_with_control, R),
            ("[ Shift_L ], [ Shift_L ]", R),
        ] {
            assert_eq!(
                unlocked(&keymap(left, right, I, BOTH)),
                LEFT,
                "{left} {right}"
            );
        }
        // As Muffin sends it, with the text's end.
        assert_eq!(unlocked(&(keymap(L, R, I, BOTH) + "\0")), LEFT);
    }

    #[test]
    fn the_right_shift_pastes_only_where_the_left_one_does_not() {
        for left in [
            // A letter, with and without holding Shift besides typing itself.
            "[ t, T ]",
            "[ t, T ], [ Shift_L ]",
            "[ Shift_L ], [ t, T ]",
            // Another command, a layout switch, a lock.
            "[ ISO_Next_Group ]",
            "[ XF86AudioPlay ]",
            "[ Shift_Lock ]",
            "[ NoSymbol ]",
            // More than one symbol for one press.
            "[ { Shift_L, t } ]",
        ] {
            assert_eq!(unlocked(&keymap(left, R, I, BOTH)), RIGHT, "{left}");
        }
    }

    #[test]
    fn a_shift_key_that_latches_shift_pastes() {
        // Held under Insert, a latching Shift is Shift, and nothing stays
        // latched after another key.
        const LATCH: &str = "[ ISO_Level2_Latch ]";
        assert_eq!(unlocked(&keymap(LATCH, LATCH, I, BOTH)), LEFT);
        assert_eq!(unlocked(&keymap("[ t, T ]", LATCH, I, BOTH)), RIGHT);
    }

    #[test]
    fn a_key_called_shift_that_holds_something_else_never_pastes() {
        // The review's keymap: Shift_R by name, Control by what it does.
        let control = "modifier_map Control { <RTSH> }; modifier_map Shift { <LFSH> };";
        assert_eq!(unlocked(&keymap("[ t, T ]", R, I, control)), NEITHER);
        assert_eq!(unlocked(&keymap(L, R, I, control)), LEFT);
        let left_controls = "modifier_map Control { <LFSH> }; modifier_map Shift { <RTSH> };";
        assert_eq!(unlocked(&keymap(L, R, I, left_controls)), RIGHT);
        // An action of its own, whatever the modifier map says; Shift and
        // another modifier together; and no modifier at all.
        for right in [
            "[ Shift_R ], actions[1] = [ SetMods(modifiers = Control) ]",
            "[ Shift_R ], actions[1] = [ SetMods(modifiers = Shift+Mod4) ]",
            "[ Shift_R ], actions[1] = [ LockMods(modifiers = Shift) ]",
            "[ Shift_R ], actions[1] = [ NoAction() ]",
        ] {
            assert_eq!(
                unlocked(&keymap("[ t, T ]", right, I, BOTH)),
                NEITHER,
                "{right}"
            );
        }
        assert_eq!(unlocked(&keymap("[ t, T ]", R, I, "")), NEITHER);
    }

    #[test]
    fn neither_key_pastes_where_both_or_insert_have_other_jobs() {
        for (left, right) in [
            ("[ t, T ]", "[ ISO_Next_Group ]"),
            ("[ ISO_Next_Group ]", "[ ISO_Next_Group ]"),
            // Each is Shift in one layout only, and the one in use is unknown.
            ("[ Shift_L ], [ t, T ]", "[ t, T ], [ Shift_R ]"),
        ] {
            assert_eq!(
                unlocked(&keymap(left, right, I, BOTH)),
                NEITHER,
                "{left} {right}"
            );
        }
        for insert in ["[ Delete ]", "[ Insert, Delete ]", "[ NoSymbol ]"] {
            assert_eq!(unlocked(&keymap(L, R, insert, BOTH)), NEITHER, "{insert}");
        }
    }

    #[test]
    fn an_insert_key_that_is_compose_without_shift_pastes() {
        // The option compose:ins. Most Wayland apps paste with it.
        let compose = "type = \"TWO_LEVEL\", [ Multi_key, Insert ]";
        assert_eq!(unlocked(&keymap(L, R, compose, BOTH)), LEFT);
        assert_eq!(unlocked(&keymap("[ t, T ]", R, compose, BOTH)), RIGHT);
    }

    #[test]
    fn a_shift_key_that_releases_caps_lock_never_pastes_while_it_is_on() {
        // The option shift:both_capslock_cancel, whole and on one key each.
        let cancels = |name| format!("type = \"ALPHABETIC\", [ {name}, Caps_Lock ]");
        let (left, right) = (cancels("Shift_L"), cancels("Shift_R"));
        let caps = |num| Locks { caps: true, num };
        for num in [false, true] {
            let both = keymap(&left, &right, I, BOTH);
            assert_eq!(paste_shift(&both, Locks { caps: false, num }), LEFT);
            assert_eq!(paste_shift(&both, caps(num)), Some(PasteShift::Locked));
            // One key that pastes whatever is locked goes before one that doesn't.
            assert_eq!(unlocked(&keymap(&left, R, I, BOTH)), RIGHT);
            assert_eq!(paste_shift(&keymap(&left, R, I, BOTH), caps(num)), RIGHT);
            assert_eq!(paste_shift(&keymap(L, &right, I, BOTH), caps(num)), LEFT);
            // With no key left in any state, the lock isn't what to change.
            let neither = keymap("[ t, T ]", "[ ISO_Next_Group ]", I, BOTH);
            assert_eq!(paste_shift(&neither, caps(num)), NEITHER);
        }
        // An Insert that is none under Shift and Caps Lock together.
        let insert = "type = \"ALPHABETIC\", [ NoSymbol, Insert ]";
        let map = keymap(L, R, insert, BOTH);
        assert_eq!(unlocked(&map), LEFT);
        assert_eq!(paste_shift(&map, caps(false)), Some(PasteShift::Locked));
    }

    #[test]
    fn a_shift_key_that_ends_caps_lock_when_pressed_alone_pastes() {
        // The option shift:breaks_caps: Insert goes down under the key, so
        // Caps Lock stays, and the key has no symbol while it is on.
        let breaks = "type = \"ALPHABETIC\", [ Shift_L ], actions[1] = [ SetMods(modifiers = Shift), SetMods(modifiers = Shift+Lock, clearLocks) ]";
        let map = keymap(breaks, "[ t, T ]", I, BOTH);
        for locks in Locks::ALL {
            assert_eq!(paste_shift(&map, locks), LEFT, "{locks:?}");
        }
    }

    #[test]
    fn the_keyboards_lights_say_which_locks_are_on() {
        let lights = std::env::temp_dir().join(format!("voco-lights-{}", std::process::id()));
        let light = |name: &str, level: &str| {
            let folder = lights.join(name);
            std::fs::create_dir_all(&folder).unwrap();
            std::fs::write(folder.join("brightness"), level).unwrap();
        };
        let lit = || Locks::lit(&lights);
        assert_eq!(Locks::lit(&lights.join("none")), Locks::default());
        light("input3::capslock", "0\n");
        light("input3::numlock", "1\n");
        light("input3::scrolllock", "1\n");
        light("tpacpi::kbd_backlight", "2\n");
        assert_eq!(
            lit(),
            Locks {
                caps: false,
                num: true
            }
        );
        // A second keyboard, and a light that is brighter than on.
        light("input7::capslock", "255\n");
        assert_eq!(
            lit(),
            Locks {
                caps: true,
                num: true
            }
        );
        std::fs::remove_dir_all(&lights).unwrap();
    }

    #[test]
    fn a_keymap_that_cannot_be_read_gives_no_answer() {
        for text in ["", "\0", "xkb_keymap {", "not a keymap"] {
            assert_eq!(unlocked(text), None, "{text}");
        }
    }

    /// Every keymap in the folder `VOCO_TEST_KEYMAPS`, one line for each: the
    /// key with no lock on, Caps Lock, Num Lock and both.
    /// `research/mint-wayland-2026-12/validation/lab/stock-layouts.sh` makes
    /// the folder from the layouts and options a system ships.
    #[test]
    #[ignore = "Needs VOCO_TEST_KEYMAPS, a folder of compiled keymaps"]
    fn stock_layouts_and_the_key_each_pastes_with() {
        let folder = std::env::var_os("VOCO_TEST_KEYMAPS").expect("VOCO_TEST_KEYMAPS");
        let mut files: Vec<_> = std::fs::read_dir(folder)
            .unwrap()
            .map(|entry| entry.unwrap().path())
            .collect();
        files.sort();
        for file in files {
            let text = std::fs::read_to_string(&file).unwrap();
            let shifts = Locks::ALL.map(|locks| paste_shift(&text, locks));
            println!(
                "KEYMAP {} {shifts:?}",
                file.file_name().unwrap().to_string_lossy()
            );
        }
    }
}
