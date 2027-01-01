// Copyright 2026 VOCO Contributors
// SPDX-License-Identifier: Apache-2.0 OR MIT
//! Which key types a symbol in the keyboard layout in use.
use x11rb::protocol::xinput::{self, ConnectionExt as _, DeviceId};
use x11rb::protocol::xkb::{self, ConnectionExt as _, KeySymMap};
use x11rb::protocol::xproto::Keycode;
use x11rb::rust_connection::RustConnection;
use xkeysym::{key, RawKeysym};

/// The digits and capital letters in their places on a US keyboard, each row
/// from its first keycode: the kernel's key codes plus 8, as Linux X servers
/// number them. Each one's keysym is its ASCII code.
const US_ROWS: [(Keycode, &str); 4] = [
    (10, "1234567890"),
    (24, "QWERTYUIOP"),
    (38, "ASDFGHJKL"),
    (52, "ZXCVBNM"),
];

/// A key's first level, by itself, and its first two, also with Shift.
const BY_ITSELF: u8 = 1;
const WITHOUT_ALTGR: u8 = 2;

fn us_keycode(keysym: RawKeysym) -> Option<Keycode> {
    let symbol = char::from_u32(keysym)?;
    US_ROWS
        .iter()
        .find_map(|(first, row)| Some(first + row.find(symbol)? as Keycode))
}

/// The keyboard the person types on: the one the last key came from, whose keymap
/// the core keyboard then has. Never the XTEST keyboard, whose keys are another
/// program's, VOCO's paste keys among them, and which can lack the layout of the
/// others. After a key of its it is the one they typed on `before`, or any before
/// their first key. None without XInput 2.
fn typed_on(conn: &RustConnection, core: DeviceId, before: Option<DeviceId>) -> Option<DeviceId> {
    let devices = conn.xinput_xi_query_device(xinput::Device::ALL).ok()?;
    let devices = devices.reply().ok()?.infos;
    let last = devices.iter().find(|device| device.deviceid == core)?;
    let last = last.classes.iter().find_map(|class| {
        matches!(class.data, xinput::DeviceClassData::Key(_)).then_some(class.sourceid)
    });
    let theirs: Vec<DeviceId> = devices
        .iter()
        .filter(|device| {
            device.type_ == xinput::DeviceType::SLAVE_KEYBOARD
                && device.attachment == core
                && device.enabled
                && !device.name.ends_with(b" XTEST keyboard")
        })
        .map(|device| device.deviceid)
        .collect();
    [last, before]
        .into_iter()
        .flatten()
        .find(|keyboard| theirs.contains(keyboard))
        .or(theirs.first().copied())
}

/// The server's keymap, and which of its layouts is in use.
pub struct Layout {
    first: Keycode,
    keys: Vec<KeySymMap>,
    in_use: u8,
}

impl Layout {
    /// `keyboard` is the one the person types on, kept from one read to the next.
    pub fn read(conn: &RustConnection, keyboard: &mut Option<DeviceId>) -> Result<Self, String> {
        let state = conn
            .xkb_get_state(xkb::ID::USE_CORE_KBD.into())
            .map_err(|err| err.to_string())?
            .reply()
            .map_err(|err| err.to_string())?;
        *keyboard = typed_on(conn, state.device_id.into(), *keyboard);
        // The symbols of every key, and nothing else of the map.
        let (symbols, no_part) = (xkb::MapPart::KEY_SYMS, xkb::MapPart::default());
        let no_modifier = xkb::VMod::default();
        let map = conn
            .xkb_get_map(
                keyboard.unwrap_or(xkb::ID::USE_CORE_KBD.into()),
                symbols,
                no_part,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                no_modifier,
                0,
                0,
                0,
                0,
                0,
                0,
            )
            .map_err(|err| err.to_string())?
            .reply()
            .map_err(|err| err.to_string())?;
        Ok(Self {
            first: map.first_key_sym,
            keys: map.map.syms_rtrn.unwrap_or_default(),
            in_use: state.group.into(),
        })
    }

    /// The key that types `keysym` in the layout in use, else in the first of
    /// the keymap's layouts that has it, as beside a Russian one: of a layout's
    /// keys the one that types it with the fewest modifiers, since AltGr+8 is
    /// a British [ too. Where no layout has the letter or digit, as in Russian
    /// alone, it is the key in its place on a US keyboard. A digit that takes
    /// AltGr, as 0 on some Hungarian keyboards does, is none.
    ///
    /// A letter, which a hotkey names by its capital, is the key that types it
    /// without Shift: a Turkish keyboard has the capital I on its ı key and not
    /// on its i key, and Mongolian an X on AltGr with the key of the minus sign.
    pub fn keycode(&self, keysym: RawKeysym) -> Option<Keycode> {
        let us_keycode = us_keycode(keysym);
        let layouts = self.keys.iter().map(layouts_of).max().unwrap_or(0);
        let every = self.keys.iter().map(|key| key.width).max().unwrap_or(0);
        let (typed, levels) = match keysym {
            key::A..=key::Z => (keysym - key::A + key::a, BY_ITSELF),
            _ if us_keycode.is_some() => (keysym, WITHOUT_ALTGR),
            _ => (keysym, every),
        };
        std::iter::once(self.in_use)
            .chain(0..layouts)
            .find_map(|layout| {
                let place = (0..levels.into()).find_map(|level| {
                    self.keys
                        .iter()
                        .position(|key| symbol(key, layout, level) == Some(typed))
                })?;
                self.first.checked_add(place.try_into().ok()?)
            })
            .or(us_keycode)
    }
}

/// How many layouts the key has symbols for.
fn layouts_of(key: &KeySymMap) -> u8 {
    key.group_info & 0x0f
}

/// Which of a key's own layouts answers in the keymap's `layout`. A key with
/// fewer, as F8 has only one, wraps, clamps or redirects, as XKB's group info for
/// it says (XkbNumGroups, XkbOutOfRangeGroupInfo).
fn own_layout(key: &KeySymMap, layout: u8) -> Option<u8> {
    let layouts = layouts_of(key);
    if layout < layouts {
        return Some(layout);
    }
    let last = layouts.checked_sub(1)?;
    Some(match key.group_info & 0xc0 {
        // XkbClampIntoRange
        0x40 => last,
        // XkbRedirectIntoRange, to the first where the key lacks the one it names
        0x80 => Some((key.group_info & 0x30) >> 4)
            .filter(|to| *to <= last)
            .unwrap_or(0),
        // XkbWrapIntoRange
        _ => layout % layouts,
    })
}

/// What the key types in `layout` at `level`.
fn symbol(key: &KeySymMap, layout: u8, level: usize) -> Option<RawKeysym> {
    let width = usize::from(key.width);
    let layout = usize::from(own_layout(key, layout)?);
    (level < width)
        .then(|| key.syms.get(layout * width + level).copied())
        .flatten()
}

#[cfg(test)]
mod tests {
    use super::*;

    const X: RawKeysym = 0x58;
    const LEFT: RawKeysym = 0x5b;
    const ZERO: RawKeysym = 0x30;

    /// Keys from keycode 52, each with the symbols of its layouts, four levels
    /// each.
    fn layout(in_use: u8, keys: &[&[[RawKeysym; 4]]]) -> Layout {
        let keys = keys
            .iter()
            .map(|layouts| KeySymMap {
                kt_index: [0; 4],
                group_info: layouts.len() as u8,
                width: 4,
                syms: layouts.concat(),
            })
            .collect();
        Layout {
            first: 52,
            keys,
            in_use,
        }
    }

    #[test]
    fn a_hotkey_is_the_key_that_types_it_in_the_layout_in_use() {
        let (q, x) = ([0x71, 0x51, 0, 0], [0x78, X, 0, 0]);
        let cyrillic = [0x6de, 0x6fe, 0, 0];
        // X where US types it, and where a Dvorak layout beside it does.
        let keys: &[&[_]] = &[&[x, q], &[q, x]];
        assert_eq!(layout(0, keys).keycode(X), Some(52));
        assert_eq!(layout(1, keys).keycode(X), Some(53));
        // Russian has none: the layout beside it says, whichever comes first.
        assert_eq!(layout(1, &[&[q, q], &[x, cyrillic]]).keycode(X), Some(53));
        assert_eq!(layout(0, &[&[q, q], &[cyrillic, x]]).keycode(X), Some(53));
        // Nothing but Russian: X's place on a US keyboard, but no such place
        // for a symbol.
        assert_eq!(layout(0, &[&[cyrillic], &[cyrillic]]).keycode(X), Some(53));
        assert_eq!(layout(0, &[&[cyrillic]]).keycode(LEFT), None);
        // A key with one layout has it in the second too.
        assert_eq!(layout(1, &[&[q, cyrillic], &[x]]).keycode(X), Some(53));
        assert_eq!(layout(0, &[]).keycode(LEFT), None);
    }

    #[test]
    fn of_two_keys_the_one_that_needs_no_altgr_is_the_symbols() {
        let eight = [0x38, 0x2a, LEFT, 0];
        let bracket = [LEFT, 0x7b, 0, 0];
        assert_eq!(layout(0, &[&[eight], &[bracket]]).keycode(LEFT), Some(53));
        // German has it only with AltGr.
        assert_eq!(layout(0, &[&[eight]]).keycode(LEFT), Some(52));
        // As it has / only with Shift, on the key of the 7.
        let seven = [0x37, 0x2f, 0x7b, 0];
        assert_eq!(layout(0, &[&[eight], &[seven]]).keycode(0x2f), Some(53));
    }

    #[test]
    fn a_letter_is_the_key_that_types_it_without_shift() {
        // Turkish has the capital I on its ı key, and on its i key an İ.
        let (dotless, i) = (
            [key::idotless, key::I, 0, 0],
            [key::i, key::Iabovedot, 0, 0],
        );
        assert_eq!(layout(0, &[&[dotless], &[i]]).keycode(key::I), Some(53));
        // Mongolian has X only with AltGr, on another key than people know it by.
        let minus = [0x2d, 0x5f, X, 0];
        let cyrillic = [0x6de, 0x6fe, 0, 0];
        assert_eq!(layout(0, &[&[minus], &[cyrillic]]).keycode(X), Some(53));
        let (minus, x) = (&[[0; 4], minus], &[[0x78, X, 0, 0], cyrillic]);
        assert_eq!(layout(1, &[minus, x]).keycode(X), Some(53));
    }

    #[test]
    fn a_digit_that_takes_shift_is_its_key_and_one_that_takes_altgr_is_none() {
        // French has its digits with Shift.
        let french = [0xe0, ZERO, 0x40, 0];
        assert_eq!(layout(0, &[&[french]]).keycode(ZERO), Some(52));
        // Some Hungarian keyboards have the 0 only with AltGr.
        let hungarian = [0xed, 0xcd, ZERO, 0];
        assert_eq!(layout(0, &[&[hungarian]]).keycode(ZERO), Some(19));
    }

    #[test]
    fn a_key_with_fewer_layouts_answers_as_xkb_says() {
        let answers = |group_info, layout| {
            let key = KeySymMap {
                group_info,
                ..KeySymMap::default()
            };
            own_layout(&key, layout)
        };
        assert_eq!(answers(0, 0), None);
        assert_eq!(answers(2, 0), Some(0));
        assert_eq!(answers(2, 1), Some(1));
        // Wraps, clamps to its last, or redirects to the layout it names.
        assert_eq!(answers(2, 2), Some(0));
        assert_eq!(answers(3, 3), Some(0));
        assert_eq!(answers(2 | 0x40, 3), Some(1));
        assert_eq!(answers(3 | 0x80 | 0x10, 3), Some(1));
        // A redirect to a layout the key lacks falls to its first.
        assert_eq!(answers(2 | 0x80 | 0x30, 3), Some(0));
        // F8 has one, which answers in the second too.
        let f8 = &[[0xffc5, 0, 0, 0]];
        assert_eq!(
            layout(1, &[&[[0; 4], [0; 4]], f8]).keycode(0xffc5),
            Some(53)
        );
    }

    #[test]
    fn the_us_rows_are_the_kernels_key_codes() {
        for (symbol, code) in [('1', 10), ('0', 19), ('Q', 24), ('P', 33)] {
            assert_eq!(us_keycode(symbol.into()), Some(code));
        }
        for (symbol, code) in [('A', 38), ('D', 40), ('L', 46), ('X', 53), ('M', 58)] {
            assert_eq!(us_keycode(symbol.into()), Some(code));
        }
        assert_eq!(us_keycode(LEFT), None);
        assert_eq!(us_keycode(0xffbe), None, "F1 is no letter");
    }
}
