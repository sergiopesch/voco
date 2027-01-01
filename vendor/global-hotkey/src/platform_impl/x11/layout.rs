// Copyright 2026 VOCO Contributors
// SPDX-License-Identifier: Apache-2.0 OR MIT
//! Which key types a symbol in the keyboard layout in use.
use std::ops::Range;
use x11rb::protocol::xinput::{self, ConnectionExt as _, DeviceId};
use x11rb::protocol::xkb::{self, ConnectionExt as _, KeySymMap};
use x11rb::protocol::xproto::Keycode;
use x11rb::rust_connection::RustConnection;
use xkeysym::{key, RawKeysym};

/// Keys in their places, each row from its first keycode: the kernel's key codes
/// plus 8, as Linux X servers number them.
type Rows = [(Keycode, &'static str)];

/// The digits and letters of a US keyboard. Each one's keysym is its ASCII code.
const US_ROWS: &Rows = &[
    (10, "1234567890"),
    (24, "QWERTYUIOP"),
    (38, "ASDFGHJKL"),
    (52, "ZXCVBNM"),
];

/// The number pad. Each key's keysym is its ASCII code plus KP_Space.
const NUMBER_PAD: &Rows = &[
    (63, "*"),
    (79, "789-456+1230."),
    (104, "\r"),
    (106, "/"),
    (125, "="),
];

/// A key's first level, by itself, and its second, with Shift. Those above take
/// AltGr.
const BY_ITSELF: Range<u8> = 0..1;
const SHIFTED: Range<u8> = 1..2;
const WITHOUT_ALTGR: Range<u8> = 0..2;

fn key_in(rows: &Rows, symbol: RawKeysym) -> Option<Keycode> {
    let symbol = char::from_u32(symbol)?;
    rows.iter()
        .find_map(|(first, row)| Some(first + row.find(symbol)? as Keycode))
}

/// The key that types a letter or digit on a US keyboard.
fn us_keycode(keysym: RawKeysym) -> Option<Keycode> {
    key_in(US_ROWS, capital(keysym))
}

/// The number pad's key of that name. Settings names those keys by their place,
/// since Num Lock and the layout change what they type: a German decimal key
/// types a comma, and Arabic has its own digits there.
fn number_pad_keycode(keysym: RawKeysym) -> Option<Keycode> {
    key_in(NUMBER_PAD, keysym.checked_sub(key::KP_Space)?)
}

fn capital(keysym: RawKeysym) -> RawKeysym {
    match keysym {
        key::a..=key::z => keysym - key::a + key::A,
        _ => keysym,
    }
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
    /// the keymap's layouts that has it, as beside a Russian one. Where no layout
    /// has the letter or digit, as in Russian alone, it is the key in its place on
    /// a US keyboard, which is how Settings names it.
    ///
    /// A small letter is the key that types it by itself, and a capital the key
    /// that types it with Shift: a Turkish keyboard has the capital I on its ı key
    /// and not on its i key, and Mongolian an X on AltGr with its minus sign.
    ///
    /// Another symbol is the key that types it with the fewest modifiers, since a
    /// British keyboard has [ on AltGr+8 too. A Russian one has / by itself beside
    /// the left Shift, and with Shift on its backslash key. Only a hotkey with no
    /// Shift of its own (`alone`) tells these two apart: with Shift, Settings names
    /// a key by either symbol, and the lowest such key is taken.
    ///
    /// A digit is the key in its place on a US keyboard if that has it at all, as
    /// the Russian layout of Czech has 4 there on AltGr: Settings names that key by
    /// its digit. Else it takes no AltGr, as 0 on some Hungarian keyboards does on
    /// their í key. A number pad key is the key in that place, whatever it types.
    pub fn keycode(&self, keysym: RawKeysym, alone: bool) -> Option<Keycode> {
        if let Some(keycode) = number_pad_keycode(keysym) {
            return Some(keycode);
        }
        let us_keycode = us_keycode(keysym);
        let layouts = self.keys.iter().map(layouts_of).max().unwrap_or(0);
        let every = 0..self.keys.iter().map(|key| key.width).max().unwrap_or(0);
        let types = |key: &KeySymMap, layout, mut levels: Range<u8>| {
            levels.any(|level| symbol(key, layout, level) == Some(keysym))
        };
        let lowest = |layout, levels: Range<u8>| {
            let place = self
                .keys
                .iter()
                .position(|key| types(key, layout, levels.clone()))?;
            self.first.checked_add(place.try_into().ok()?)
        };
        let fewest_modifiers = |layout, mut levels: Range<u8>| {
            levels.find_map(|level| lowest(layout, level..level + 1))
        };
        let in_us_place = |layout| {
            us_keycode.filter(|keycode| {
                let place = keycode.checked_sub(self.first).map(usize::from);
                place
                    .and_then(|place| self.keys.get(place))
                    .is_some_and(|key| types(key, layout, every.clone()))
            })
        };
        std::iter::once(self.in_use)
            .chain(0..layouts)
            .find_map(|layout| match keysym {
                key::a..=key::z => lowest(layout, BY_ITSELF),
                key::A..=key::Z => lowest(layout, SHIFTED),
                key::_0..=key::_9 => {
                    in_us_place(layout).or_else(|| fewest_modifiers(layout, WITHOUT_ALTGR))
                }
                _ if alone => fewest_modifiers(layout, every.clone()),
                _ => lowest(layout, WITHOUT_ALTGR)
                    .or_else(|| fewest_modifiers(layout, every.clone())),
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
fn symbol(key: &KeySymMap, layout: u8, level: u8) -> Option<RawKeysym> {
    let (width, level) = (usize::from(key.width), usize::from(level));
    let layout = usize::from(own_layout(key, layout)?);
    (level < width)
        .then(|| key.syms.get(layout * width + level).copied())
        .flatten()
}

#[cfg(test)]
mod tests {
    use super::super::{keys_in, modifiers_to_x11_mods, typed_keysym, Held, HotKeyState};
    use super::*;
    use crate::hotkey::HotKey;
    use std::collections::BTreeMap;

    /// Cyrillic_che, where a Russian layout has no Latin letter.
    const CHE: RawKeysym = 0x6de;
    const CYRILLIC: [RawKeysym; 4] = [CHE, 0x6fe, 0, 0];

    // Whether a hotkey has no Shift of its own (typed_keysym).
    const ALONE: bool = true;
    const WITH_SHIFT: bool = false;

    /// Keys from keycode `first`, each with the symbols of its layouts, as wide as
    /// its widest, as the server sends them.
    fn layout(first: Keycode, in_use: u8, keys: &[&[[RawKeysym; 4]]]) -> Layout {
        let keys = keys
            .iter()
            .map(|layouts| {
                let levels = |symbols: &[RawKeysym; 4]| {
                    let last = symbols.iter().rposition(|symbol| *symbol != 0);
                    last.map_or(0, |last| last + 1)
                };
                let width = layouts.iter().map(levels).max().unwrap_or(0);
                let symbols = layouts.iter().flat_map(|symbols| &symbols[..width]);
                KeySymMap {
                    kt_index: [0; 4],
                    group_info: layouts.len() as u8,
                    width: width as u8,
                    syms: symbols.copied().collect(),
                }
            })
            .collect();
        Layout {
            first,
            keys,
            in_use,
        }
    }

    #[test]
    fn a_hotkey_is_the_key_that_types_it_in_the_layout_in_use() {
        use xkeysym::key::{bracketleft, d, e, h, q, x, D, E, H, Q, X};
        let (us_q, us_x) = ([q, Q, 0, 0], [x, X, 0, 0]);
        // X where US types it, and where a Dvorak layout beside it does.
        let keys: &[&[_]] = &[&[us_x, us_q], &[us_q, us_x]];
        for (keysym, alone) in [(x, ALONE), (X, WITH_SHIFT)] {
            assert_eq!(layout(52, 0, keys).keycode(keysym, alone), Some(52));
            assert_eq!(layout(52, 1, keys).keycode(keysym, alone), Some(53));
        }
        // Russian has none: the layout beside it says, whichever comes first.
        let keys: &[&[_]] = &[&[us_q, us_q], &[us_x, CYRILLIC]];
        assert_eq!(layout(52, 1, keys).keycode(x, ALONE), Some(53));
        let keys: &[&[_]] = &[&[us_q, us_q], &[CYRILLIC, us_x]];
        assert_eq!(layout(52, 0, keys).keycode(x, ALONE), Some(53));
        // Of two layouts beside it the first says, not the lower key.
        let keys: &[&[_]] = &[&[us_q, us_x, CYRILLIC], &[us_x, us_q, CYRILLIC]];
        assert_eq!(layout(52, 2, keys).keycode(x, ALONE), Some(53));
        // A key with one layout has it in the second too.
        let keys: &[&[_]] = &[&[us_q, CYRILLIC], &[us_x]];
        assert_eq!(layout(52, 1, keys).keycode(x, ALONE), Some(53));
        // US, then Dvorak: the key marked D types d, then e; the key marked H
        // types h, then d. Between them are a key that types neither and one
        // without symbols.
        let us_then_dvorak: &[&[_]] = &[
            &[[d, D, 0, 0], [e, E, 0, 0]],
            &[[CHE, CHE, 0, 0]],
            &[],
            &[[h, H, 0, 0], [d, D, 0, 0]],
        ];
        for (in_use, keysym, its_key) in [
            (0, D, 40),
            (1, D, 43),
            (0, H, 43),
            (1, E, 40),
            // One without the letter keeps the key of one that has it.
            (1, H, 43),
            (0, E, 40),
            (1, CHE, 41),
        ] {
            let found = layout(40, in_use, us_then_dvorak).keycode(keysym, WITH_SHIFT);
            assert_eq!(found, Some(its_key), "{keysym:#x} in layout {in_use}");
        }
        assert_eq!(layout(52, 0, &[]).keycode(bracketleft, ALONE), None);
    }

    #[test]
    fn a_letter_is_the_key_that_types_it_with_the_hotkeys_own_shift() {
        use xkeysym::key::{ccircumflex, i, idotless, minus, underscore, x};
        use xkeysym::key::{Ccircumflex, Iabovedot, I, X};
        // Turkish: the ı key, which types I with Shift, comes before the i key.
        let turkish = layout(47, 0, &[&[[idotless, I, 0, 0]], &[[i, Iabovedot, 0, 0]]]);
        assert_eq!(turkish.keycode(i, ALONE), Some(48));
        assert_eq!(turkish.keycode(I, WITH_SHIFT), Some(47));
        // Mongolian has X only with AltGr, on another key than people know it by.
        let mongolian: &[&[_]] = &[&[[minus, underscore, X, 0]], &[CYRILLIC]];
        let beside_us: &[&[_]] = &[
            &[[minus, 0, 0, 0], [minus, underscore, X, 0]],
            &[[x, X, 0, 0], CYRILLIC],
        ];
        for (keysym, alone) in [(x, ALONE), (X, WITH_SHIFT)] {
            for (in_use, keys) in [(0, mongolian), (0, beside_us), (1, beside_us)] {
                let found = layout(52, in_use, keys).keycode(keysym, alone);
                assert_eq!(found, Some(53), "{keysym:#x} in layout {in_use}");
            }
        }
        // Portuguese Esperanto has x only on the third level of its ĉ key.
        let esperanto = layout(28, 0, &[&[[ccircumflex, Ccircumflex, x, X]]]);
        assert_eq!(esperanto.keycode(x, ALONE), Some(53));
    }

    #[test]
    fn a_symbol_without_shift_is_the_key_that_types_it_alone() {
        use xkeysym::key::{backslash, bar, slash, XF86_AudioPause, XF86_AudioPlay, _7};
        // Russian has / with Shift on its backslash key, and alone on the key
        // beside the left Shift. Armenian has none.
        let russian_and_armenian: &[&[_]] = &[
            &[[backslash, slash, 0, 0], CYRILLIC],
            &[[slash, bar, 0, 0], CYRILLIC],
        ];
        for in_use in [0, 1] {
            let layout = layout(93, in_use, russian_and_armenian);
            assert_eq!(layout.keycode(slash, ALONE), Some(94));
            assert_eq!(layout.keycode(slash, WITH_SHIFT), Some(93));
        }
        // Some keyboards have a Pause key beside a Play key that is Pause
        // with Shift.
        let play = [XF86_AudioPlay, XF86_AudioPause, 0, 0];
        let media = layout(172, 0, &[&[play], &[[XF86_AudioPause, 0, 0, 0]]]);
        assert_eq!(media.keycode(XF86_AudioPause, ALONE), Some(173));
        assert_eq!(media.keycode(XF86_AudioPause, WITH_SHIFT), Some(172));
        // German types / only with Shift, on the key of the 7.
        let german = layout(16, 0, &[&[[_7, slash, 0, 0]]]);
        assert_eq!(german.keycode(slash, WITH_SHIFT), Some(16));
        assert_eq!(german.keycode(slash, ALONE), Some(16));
    }

    #[test]
    fn a_symbol_is_the_key_that_types_it_without_altgr() {
        use xkeysym::key::{asterisk, backslash, braceleft, bracketleft, comma, l, period};
        use xkeysym::key::{plus, slash, Left, _7, _8, L};
        // UK: [ is on its own key, and with AltGr on the 8 key too.
        let eight = [_8, asterisk, bracketleft, 0];
        let uk = layout(17, 0, &[&[eight], &[[bracketleft, braceleft, 0, 0]]]);
        // Neo has the arrows on letter keys.
        let neo = layout(46, 0, &[&[[l, L, 0, Left]], &[[Left, 0, 0, 0]]]);
        // German types [ only with AltGr, and / with Shift on the key of the 7.
        let german = layout(16, 0, &[&[[_7, slash, braceleft, 0]], &[eight]]);
        let slash_on_two = layout(16, 0, &[&[[_8, 0, slash, 0]], &[[_7, slash, 0, 0]]]);
        // US, then Russian, which has / with Shift on its backslash key, then
        // a layout that has it with AltGr alone. The one in use still decides.
        let us_and_more = |in_use| {
            let of = |symbol| [symbol, 0, 0, 0];
            let keys: &[&[_]] = &[
                &[of(backslash), [backslash, slash, 0, 0], of(plus)],
                &[of(slash), [period, comma, 0, 0], of(CHE)],
                &[of(comma), of(CHE), [CHE, CHE, slash, 0]],
            ];
            layout(51, in_use, keys)
        };
        // Russian in use beside German, whose [ is on AltGr alone.
        let german_and_russian: &[&[_]] = &[&[[_8, 0, bracketleft, 0], [_8, asterisk, 0, 0]]];
        for alone in [ALONE, WITH_SHIFT] {
            assert_eq!(uk.keycode(bracketleft, alone), Some(18));
            assert_eq!(neo.keycode(Left, alone), Some(47));
            assert_eq!(german.keycode(bracketleft, alone), Some(17));
            assert_eq!(german.keycode(slash, alone), Some(16));
            assert_eq!(slash_on_two.keycode(slash, alone), Some(17));
            assert_eq!(us_and_more(0).keycode(slash, alone), Some(52));
            assert_eq!(us_and_more(1).keycode(slash, alone), Some(51));
            assert_eq!(us_and_more(2).keycode(slash, alone), Some(53));
            let beside_german = layout(17, 1, german_and_russian);
            assert_eq!(beside_german.keycode(bracketleft, alone), Some(17));
        }
    }

    #[test]
    fn a_digit_is_the_key_settings_names_by_it() {
        use xkeysym::key::{agrave, at, iacute, odiaeresis, plus, Iacute, Odiaeresis, _0, _4};
        // French has its digits with Shift.
        let french = layout(19, 0, &[&[[agrave, _0, at, 0]]]);
        // Czech's Russian layout has 4 with AltGr on the 4 key, and with Shift on
        // another key.
        let czech_russian = layout(13, 0, &[&[[CHE, CHE, _4, 0]], &[[plus, _4, 0, 0]]]);
        // Some Hungarian keyboards have the 0 only with AltGr, left of the 1.
        let mut hungarian: [&[[RawKeysym; 4]]; 40] = [&[]; 40];
        hungarian[19 - 10] = &[[odiaeresis, Odiaeresis, 0, 0]];
        hungarian[49 - 10] = &[[iacute, Iacute, _0, 0]];
        let hungarian = layout(10, 0, &hungarian);
        // Others have it there without AltGr.
        let moved = layout(49, 0, &[&[[_0, 0xa7, 0, 0]]]);
        // And one key can have it with Shift beside another that types it alone.
        let twice = layout(52, 0, &[&[[agrave, _0, 0, 0]], &[[_0, 0, 0, 0]]]);
        for alone in [ALONE, WITH_SHIFT] {
            assert_eq!(french.keycode(_0, alone), Some(19));
            assert_eq!(czech_russian.keycode(_4, alone), Some(13));
            assert_eq!(hungarian.keycode(_0, alone), Some(19));
            assert_eq!(moved.keycode(_0, alone), Some(49));
            assert_eq!(twice.keycode(_0, alone), Some(53));
        }
    }

    #[test]
    fn a_letter_or_digit_no_layout_has_is_its_key_on_a_us_keyboard() {
        use xkeysym::key::{bracketleft, semicolon};
        let russian = layout(40, 0, &[&[CYRILLIC]]);
        for (symbol, its_key) in [
            ('1', 10),
            ('0', 19),
            ('Q', 24),
            ('P', 33),
            ('A', 38),
            ('D', 40),
            ('L', 46),
            ('X', 53),
            ('x', 53),
            ('M', 58),
        ] {
            let alone = !symbol.is_ascii_uppercase();
            let found = russian.keycode(symbol.into(), alone);
            assert_eq!(found, Some(its_key), "{symbol}");
        }
        // Another key's name says nothing about where it is.
        assert_eq!(russian.keycode(semicolon, WITH_SHIFT), None);
        assert_eq!(russian.keycode(bracketleft, ALONE), None);
        assert_eq!(russian.keycode(key::F1, ALONE), None);
    }

    #[test]
    fn a_number_pad_key_is_that_key_whatever_it_types() {
        use xkeysym::key::{KP_Decimal, KP_Delete, KP_End, KP_Separator, KP_1};
        // Armenian has KP_1 on its 1 key too.
        let armenian = layout(10, 0, &[&[[KP_1, 0, 0, 0]]]);
        assert_eq!(armenian.keycode(KP_1, ALONE), Some(87));
        // A German keyboard's decimal key types a comma, and only a key few
        // keyboards have is KP_Decimal.
        let mut german: [&[[RawKeysym; 4]]; 39] = [&[]; 39];
        german[0] = &[[KP_Delete, KP_Separator, 0, 0]];
        german[129 - 91] = &[[KP_Decimal, KP_Decimal, 0, 0]];
        let german = layout(91, 0, &german);
        assert_eq!(german.keycode(KP_Decimal, WITH_SHIFT), Some(91));
        // Arabic has its own digits there.
        let arabic = layout(87, 0, &[&[[KP_End, 0x0100_0661, 0, 0]]]);
        assert_eq!(arabic.keycode(KP_1, ALONE), Some(87));
    }

    #[test]
    fn a_hotkey_moves_to_its_key_in_the_new_layout_by_its_own_shift() {
        use xkeysym::key::{backslash, bar, slash};
        // On the US / key: a hotkey, the one VOCO adds for its own Shift, and
        // one whose Shift is the person's.
        let mut hotkeys = BTreeMap::from([(61, vec![])]);
        let mut add = |name: &str| {
            let hotkey: HotKey = name.parse().unwrap();
            let (keysym, alone) = typed_keysym(&hotkeys, hotkey).unwrap();
            hotkeys.get_mut(&61).unwrap().push(HotKeyState {
                id: hotkey.id(),
                held: Held::No,
                heard: None,
                mods: modifiers_to_x11_mods(hotkey.mods),
                keysym,
                alone,
                refused: None,
            });
            hotkey.id()
        };
        let (plain, added) = (add("Ctrl+Slash"), add("Shift+Ctrl+Slash"));
        let own = add("Alt+Shift+Slash");
        // US, then Russian.
        let mut keys: [&[[RawKeysym; 4]]; 44] = [&[]; 44];
        keys[0] = &[[backslash, bar, 0, 0], [backslash, slash, 0, 0]];
        keys[61 - 51] = &[[slash, 0, 0, 0], CYRILLIC];
        keys[94 - 51] = &[[0; 4], [slash, bar, 0, 0]];
        let moves = |layout| keys_in(&hotkeys, &layout);
        assert_eq!(
            moves(layout(51, 0, &keys)),
            [(61, plain, 61), (61, added, 61), (61, own, 61)]
        );
        assert_eq!(
            moves(layout(51, 1, &keys)),
            [(61, plain, 94), (61, added, 94), (61, own, 51)]
        );
        // No key types it any more: each stays.
        assert_eq!(
            moves(layout(51, 0, &[&[CYRILLIC]])),
            [(61, plain, 61), (61, added, 61), (61, own, 61)]
        );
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
        let keys: &[&[_]] = &[&[CYRILLIC, CYRILLIC], &[[key::F8, 0, 0, 0]]];
        assert_eq!(layout(73, 1, keys).keycode(key::F8, ALONE), Some(74));
    }

    /// Every key VOCO's Settings can record, by the name it records, on the
    /// US keyboard of xkeyboard-config, but for those whose name is another
    /// key's: a second Play, Pause or Print key.
    /// The symbols are numbers here: written as this file's table names them,
    /// a wrong name would agree with itself.
    #[test]
    fn every_key_settings_can_record_is_its_own_on_a_us_keyboard() {
        const TYPED: [(Keycode, &str, &str); 5] = [
            (10, "1234567890-=", "!@#$%^&*()_+"),
            (24, "qwertyuiop[]", "QWERTYUIOP{}"),
            (38, "asdfghjkl;'`", "ASDFGHJKL:\"~"),
            (51, "\\zxcvbnm,./", "|ZXCVBNM<>?"),
            (65, " ", " "),
        ];
        const NAMED: [(Keycode, &str, RawKeysym); 53] = [
            (22, "Backspace", 0xff08),
            (36, "Enter", 0xff0d),
            (63, "NumpadMultiply", 0xffaa),
            (66, "CapsLock", 0xffe5),
            (67, "F1", 0xffbe),
            (68, "F2", 0xffbf),
            (69, "F3", 0xffc0),
            (70, "F4", 0xffc1),
            (71, "F5", 0xffc2),
            (72, "F6", 0xffc3),
            (73, "F7", 0xffc4),
            (74, "F8", 0xffc5),
            (75, "F9", 0xffc6),
            (76, "F10", 0xffc7),
            (77, "NumLock", 0xff7f),
            (78, "ScrollLock", 0xff14),
            (79, "Numpad7", 0xff95),
            (80, "Numpad8", 0xff97),
            (81, "Numpad9", 0xff9a),
            (82, "NumpadSubtract", 0xffad),
            (83, "Numpad4", 0xff96),
            (84, "Numpad5", 0xff9d),
            (85, "Numpad6", 0xff98),
            (86, "NumpadAdd", 0xffab),
            (87, "Numpad1", 0xff9c),
            (88, "Numpad2", 0xff99),
            (89, "Numpad3", 0xff9b),
            (90, "Numpad0", 0xff9e),
            (91, "NumpadDecimal", 0xff9f),
            (95, "F11", 0xffc8),
            (96, "F12", 0xffc9),
            (104, "NumpadEnter", 0xff8d),
            (106, "NumpadDivide", 0xffaf),
            (107, "PrintScreen", 0xff61),
            (110, "Home", 0xff50),
            (111, "ArrowUp", 0xff52),
            (112, "PageUp", 0xff55),
            (113, "ArrowLeft", 0xff51),
            (114, "ArrowRight", 0xff53),
            (115, "End", 0xff57),
            (116, "ArrowDown", 0xff54),
            (117, "PageDown", 0xff56),
            (118, "Insert", 0xff63),
            (119, "Delete", 0xffff),
            (121, "AudioVolumeMute", 0x1008_ff12),
            (122, "AudioVolumeDown", 0x1008_ff11),
            (123, "AudioVolumeUp", 0x1008_ff13),
            (125, "NumpadEqual", 0xffbd),
            (127, "Pause", 0xff13),
            (171, "MediaTrackNext", 0x1008_ff17),
            (172, "MediaPlay", 0x1008_ff14),
            (173, "MediaTrackPrevious", 0x1008_ff16),
            (174, "MediaStop", 0x1008_ff15),
        ];
        // What some of them have on a second level: with Num Lock on, the
        // number pad has digits, and with Shift, the Play key is MediaPause.
        const SECOND_LEVEL: [(Keycode, RawKeysym); 15] = [
            (79, 0xffb7),
            (80, 0xffb8),
            (81, 0xffb9),
            (83, 0xffb4),
            (84, 0xffb5),
            (85, 0xffb6),
            (87, 0xffb1),
            (88, 0xffb2),
            (89, 0xffb3),
            (90, 0xffb0),
            (91, 0xffae),
            (107, 0xff15),
            (127, 0xff6b),
            (172, 0x1008_ff31),
            (174, 0x1008_ff2c),
        ];
        let mut keys: BTreeMap<Keycode, (String, [RawKeysym; 2])> = NAMED
            .iter()
            .map(|(keycode, name, keysym)| (*keycode, ((*name).to_owned(), [*keysym, 0])))
            .collect();
        for (keycode, keysym) in SECOND_LEVEL {
            keys.get_mut(&keycode).unwrap().1[1] = keysym;
        }
        for (first, plain, shifted) in TYPED {
            for ((keycode, plain), shifted) in (first..).zip(plain.chars()).zip(shifted.chars()) {
                let name = if plain == ' ' {
                    "Space".to_owned()
                } else {
                    plain.to_string()
                };
                keys.insert(keycode, (name, [plain.into(), shifted.into()]));
            }
        }
        let us: Vec<_> = (0..=Keycode::MAX)
            .map(|keycode| {
                keys.get(&keycode)
                    .map_or(vec![], |(_, levels)| vec![[levels[0], levels[1], 0, 0]])
            })
            .collect();
        let us = layout(0, 0, &us.iter().map(Vec::as_slice).collect::<Vec<_>>());
        let wrong: Vec<_> = keys
            .iter()
            .flat_map(|(keycode, (name, _))| {
                [format!("Ctrl+{name}"), format!("Ctrl+Shift+{name}")]
                    .map(|hotkey| (*keycode, hotkey))
            })
            .filter_map(|(keycode, hotkey)| {
                let typed = typed_keysym(&BTreeMap::new(), hotkey.parse().unwrap());
                let found = typed.and_then(|(keysym, alone)| us.keycode(keysym, alone));
                (found != Some(keycode)).then_some((hotkey, keycode, found))
            })
            .collect();
        assert_eq!(wrong, []);
        assert_eq!(us.keycode(key::XF86_AudioPause, WITH_SHIFT), Some(172));
    }
}
