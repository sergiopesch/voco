// The production module loads libxkbcommon itself. These declarations stand in
// for the two crates it uses, for an offline test on x86_64 Linux.
extern crate self as evdev;
extern crate self as libc;
use std::ffi::{c_char, c_int, c_void};
pub const RTLD_NOW: c_int = 2;
pub const RTLD_LOCAL: c_int = 0;
#[link(name = "dl")]
extern "C" {
    pub fn dlopen(path: *const c_char, flags: c_int) -> *mut c_void;
    pub fn dlsym(handle: *mut c_void, name: *const c_char) -> *mut c_void;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct KeyCode(u16);
impl KeyCode {
    pub const KEY_LEFTSHIFT: Self = Self(42);
    pub const KEY_RIGHTSHIFT: Self = Self(54);
    pub const KEY_INSERT: Self = Self(110);
    pub fn code(self) -> u16 {
        self.0
    }
}

mod paste_keymap;
use paste_keymap::PasteShift;

// SAFETY: the Python caller supplies readable keymap bytes for the call.
#[no_mangle]
pub unsafe extern "C" fn choose(data: *const u8, size: usize) -> c_int {
    let text = std::str::from_utf8(std::slice::from_raw_parts(data, size)).expect("UTF-8 keymap");
    match paste_keymap::paste_shift(text) {
        Some(PasteShift::Key(code)) => i32::from(code.code()),
        Some(PasteShift::Neither) => 0,
        None => -1,
    }
}
