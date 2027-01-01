// Copyright 2026 VOCO Contributors
// SPDX-License-Identifier: Apache-2.0 OR MIT
//! The keys pressed while another client has the keyboard to itself.
//!
//! An open menu grabs the keyboard, and so do a window manager's overview and a
//! remote desktop viewer. Every key then goes to that client, and a passive
//! grab, which each hotkey is, gets none. XInput's raw events still tell of each
//! key, to a client that asked for them and knows version 2.1. They name no
//! modifiers, so those come from XKB's state events, in the same order.
use x11rb::protocol::xinput::{self, ConnectionExt as _};
use x11rb::protocol::xkb::{self, ConnectionExt as _};
use x11rb::protocol::xproto::{ModMask, Window};
use x11rb::rust_connection::RustConnection;

/// Asks the server for every key and modifier, or for none of them any more.
/// Returns the modifiers held now, while it is asked for them.
pub fn hear(conn: &RustConnection, root: Window, every_key: bool) -> Option<ModMask> {
    let keys = xinput::XIEventMask::RAW_KEY_PRESS | xinput::XIEventMask::RAW_KEY_RELEASE;
    let keys = xinput::EventMask {
        deviceid: xinput::Device::ALL_MASTER.into(),
        mask: vec![if every_key { keys } else { Default::default() }],
    };
    let core = xkb::ID::USE_CORE_KBD.into();
    let modifiers = xkb::StatePart::MODIFIER_STATE;
    let state = xkb::SelectEventsAux::new().state_notify(xkb::SelectEventsAuxStateNotify {
        affect_state: modifiers,
        state_details: if every_key {
            modifiers
        } else {
            Default::default()
        },
    });
    let (no_event, no_part) = (xkb::EventType::default(), xkb::MapPart::default());
    conn.xinput_xi_select_events(root, &[keys])
        .ok()?
        .ignore_error();
    conn.xkb_select_events(core, no_event, no_event, no_part, no_part, &state)
        .ok()?
        .ignore_error();
    if !every_key {
        return None;
    }
    Some(conn.xkb_get_state(core).ok()?.reply().ok()?.mods)
}
