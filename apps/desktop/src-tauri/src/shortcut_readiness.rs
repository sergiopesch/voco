//! Observations only: none of these methods registers, arms, or admits a shortcut.
use crate::login_start::ByHand;
use crate::shortcut_arbitration::{PollOutcome, ENGINE_ARM_MS};
use crate::Preset;
use serde::Serialize;
use std::sync::Mutex;

#[derive(Debug, Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub(crate) struct Status {
    pub hotkey: String,
    pub route: Option<&'static str>,
    pub state: &'static str,
    pub detail: &'static str,
    /// Sway or Hyprland, which have no keyboard settings: the renderer's own
    /// texts then name the compositor's configuration too.
    pub by_hand: Option<ByHand>,
    /// `tray_starts`: only then does a text send the person to the tray. The
    /// renderer says it (`shortcutPresentation.ts`), so no detail here does.
    pub tray_start: bool,
}

/// Whether VOCO's tray menu, the only menu with Start dictation, can be opened
/// here. The companion takes the tray icon's place and its menu has no Start,
/// GNOME without an AppIndicator extension shows no tray icons, and Sway's own
/// bar, which VOCO can't tell from another, shows the icon without its menu.
/// A tray nobody could ask about counts as there.
pub(crate) fn tray_starts(
    companion: bool,
    compositor: Option<ByHand>,
    shown: impl FnOnce() -> Option<bool>,
) -> bool {
    !companion && compositor != Some(ByHand::Sway) && shown() != Some(false)
}

/// Whether the desktop shows tray icons; None when nobody could say. `host` is
/// a StatusNotifier host. Without one the tray library shows an X11 icon with
/// the same menu in an X11 session, where something, such as i3's bar, shows
/// those (`x11_tray`).
pub(crate) fn tray_shown(
    host: Option<bool>,
    wayland: bool,
    x11_tray: impl FnOnce() -> Option<bool>,
) -> Option<bool> {
    match host {
        Some(false) if !wayland => x11_tray(),
        _ => host,
    }
}

struct PollObservation {
    revision: u64,
    hotkey: String,
    at: i64,
    outcome: PollOutcome,
}

#[derive(Default)]
pub(crate) struct Observations {
    poll: Mutex<(u64, Option<PollObservation>)>,
}

pub(crate) struct Snapshot<'a> {
    pub hotkey: &'a str,
    pub revision: u64,
    pub now: i64,
    pub renderer_current: bool,
    pub consuming_lease: bool,
    pub plugin_hotkey: Option<&'a str>,
    pub use_evdev: bool,
    /// The evdev listener's preset; None for a custom shortcut.
    pub evdev_preset: Option<Preset>,
    /// Keyboards that can type the `evdev_preset` chord; None when unknown or
    /// without a preset.
    pub evdev_keyboards: Option<usize>,
    pub configured_preset: Option<Preset>,
    pub bridge_available: bool,
    pub panel_reserved: bool,
    /// GNOME's keyboard shortcuts hold the snap's chord (gnome_shortcut.rs).
    pub gnome_bound: bool,
    /// None where a panel can take the chord. Elsewhere only the desktop's
    /// own binding of `voco --toggle` reaches VOCO: whether one has yet.
    pub desktop_binding: Option<bool>,
    /// An X11 session, where VOCO grabs any chord that nothing else holds.
    pub x11: bool,
    /// Sway or Hyprland, where that binding is a line of configuration.
    pub compositor: Option<ByHand>,
    pub tray_start: bool,
}

impl Observations {
    pub fn clear_poll(&self) {
        if let Ok(mut poll) = self.poll.lock() {
            poll.0 = poll.0.wrapping_add(1);
            poll.1 = None;
        }
    }

    pub fn ticket(&self) -> u64 {
        self.poll.lock().map(|poll| poll.0).unwrap_or(u64::MAX)
    }

    pub fn begin_poll(&self, ticket: u64) {
        if let Ok(mut poll) = self.poll.lock() {
            if poll.0 == ticket {
                poll.1 = None;
            }
        }
    }

    pub fn poll(&self, ticket: u64, revision: u64, hotkey: &str, at: i64, outcome: PollOutcome) {
        if let Ok(mut poll) = self.poll.lock() {
            if poll.0 == ticket {
                poll.1 = Some(PollObservation {
                    revision,
                    hotkey: hotkey.to_owned(),
                    at,
                    outcome,
                });
            }
        }
    }

    pub fn status(&self, snapshot: Snapshot<'_>) -> Status {
        let status = |route, state, detail| Status {
            hotkey: snapshot.hotkey.to_owned(),
            route,
            state,
            detail,
            by_hand: snapshot.compositor,
            tray_start: snapshot.tray_start,
        };
        if !snapshot.renderer_current {
            return status(
                None,
                "unknown",
                "The shortcut handler is not currently confirmed.",
            );
        }
        // VOCO's X11 grab takes the chord ahead of an armed IBus engine.
        if !snapshot.use_evdev && snapshot.plugin_hotkey == Some(snapshot.hotkey) {
            return status(
                Some("global-shortcut"),
                "available",
                "The configured shortcut has an active global registration.",
            );
        }
        let Ok(poll) = self.poll.lock() else {
            return status(None, "unknown", "Shortcut observations are unavailable.");
        };
        let current = poll.1.as_ref().filter(|p| {
            p.revision == snapshot.revision
                && p.hotkey == snapshot.hotkey
                && snapshot.now >= p.at
                && snapshot.now.saturating_sub(p.at) < ENGINE_ARM_MS
        });
        if current.is_some_and(|p| p.outcome == PollOutcome::Armed) {
            return status(
                Some("ibus"),
                "available",
                "VOCO Dictation has armed this shortcut in the current input context.",
            );
        }
        // The admission lease outlasts the engine's own arm. Its existence is a
        // reason to withhold passive readiness, never proof of success.
        if snapshot.consuming_lease {
            return status(
                None,
                "unknown",
                "The input-context shortcut is being checked.",
            );
        }
        // A fresh GNOME panel lease means Shell consumes the chord and toggles.
        if snapshot.panel_reserved {
            return status(
                Some("gnome-panel"),
                "available",
                "VOCO's GNOME panel handles this shortcut.",
            );
        }
        // GNOME's own shortcut consumes the chord and toggles, as the panel does.
        if snapshot.gnome_bound {
            return status(
                Some("gnome-shortcut"),
                "available",
                "GNOME holds this shortcut for VOCO.",
            );
        }
        if snapshot.use_evdev
            && snapshot.evdev_preset.is_some()
            && snapshot.evdev_preset == snapshot.configured_preset
        {
            match snapshot.evdev_keyboards {
                Some(0) => {}
                Some(_) => {
                    return status(
                        Some("evdev"),
                        "available",
                        "A live synchronized keyboard supports the configured shortcut.",
                    )
                }
                None => return status(None, "unknown", "Keyboard observations are unavailable."),
            }
        }
        // An idle bridge has no insertion session, so its engineActive field
        // cannot describe shortcut focus. A current disarmed reply and a live
        // connection support setup guidance, never shortcut availability.
        if snapshot.bridge_available && current.is_some_and(|p| p.outcome == PollOutcome::Disarmed)
        {
            return status(
                Some("ibus"),
                "focus-required",
                "Select VOCO Dictation and focus an eligible text field.",
            );
        }
        // Another shortcut helps here, so Settings must offer it: a binding of
        // the desktop's isn't the only way in. One that has reached VOCO may be
        // what holds the chord, and is the shortcut then.
        if snapshot.x11 && snapshot.desktop_binding != Some(true) {
            return status(
                None,
                "unavailable",
                "VOCO can't use this shortcut now. Your desktop or another program may already use it. Choose another shortcut.",
            );
        }
        // No route of VOCO's own takes the chord. Where no panel can either,
        // the shortcut is the key the person binds in their desktop, which
        // VOCO never learns: the hotkey above is not what they press.
        match snapshot.desktop_binding {
            Some(true) => status(
                Some("desktop-binding"),
                "available",
                // Typed in a terminal, the command leaves the same note.
                "The command voco --toggle has reached VOCO, so a key you gave it in your desktop starts and stops dictation. VOCO can't see which key, or whether you have set one.",
            ),
            Some(false) => status(
                Some("desktop-binding"),
                "unavailable",
                // The lines are command_binding.rs's, which a test compares.
                match snapshot.compositor {
                    None => "No shortcut reaches VOCO yet. Assign the command voco --toggle to a key in your desktop's keyboard settings.",
                    Some(ByHand::Sway) => "No shortcut reaches VOCO yet. Add lines such as bindsym F8 exec voco --toggle and bindsym Shift+F8 exec voco --toggle to Sway's configuration.",
                    Some(ByHand::Hyprland) => r#"No shortcut reaches VOCO yet. Add lines such as bind = , F8, exec, voco --toggle and bind = SHIFT, F8, exec, voco --toggle to hyprland.conf, or a line such as hl.bind("F8", hl.dsp.exec_cmd("voco --toggle"), { ignore_mods = true }) to hyprland.lua."#,
                },
            ),
            None => status(None, "unavailable", "No working route is currently confirmed for this shortcut."),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn snapshot() -> Snapshot<'static> {
        Snapshot {
            hotkey: "Alt+D",
            revision: 1,
            now: 100,
            renderer_current: true,
            consuming_lease: false,
            plugin_hotkey: None,
            use_evdev: true,
            evdev_preset: Some(Preset::AltD),
            evdev_keyboards: Some(0),
            configured_preset: Some(Preset::AltD),
            bridge_available: false,
            panel_reserved: false,
            gnome_bound: false,
            desktop_binding: None,
            x11: false,
            compositor: None,
            tray_start: true,
        }
    }
    #[test]
    fn where_only_a_desktop_binding_helps_it_is_the_shortcut() {
        let o = Observations::default();
        // On another desktop the configured chord reaches nothing, whether or
        // not a binding has: the route says VOCO's hotkey isn't the keys.
        let waiting = o.status(Snapshot {
            desktop_binding: Some(false),
            ..snapshot()
        });
        assert_eq!(
            (waiting.route, waiting.state),
            (Some("desktop-binding"), "unavailable")
        );
        assert!(waiting.detail.contains("voco --toggle"));
        assert!(waiting.detail.contains("your desktop's keyboard settings"));
        // Sway and Hyprland have none: the key is a line of configuration.
        for compositor in [ByHand::Sway, ByHand::Hyprland] {
            let step = crate::command_binding::bind_step(Some(compositor), "a key");
            let detail = o
                .status(Snapshot {
                    desktop_binding: Some(false),
                    compositor: Some(compositor),
                    ..snapshot()
                })
                .detail;
            // The step begins the sentence here, with a capital.
            assert!(detail.contains(&format!("A{}.", &step[1..])), "{detail}");
            assert!(!detail.contains("keyboard settings"), "{detail}");
        }
        let bound = o.status(Snapshot {
            desktop_binding: Some(true),
            ..snapshot()
        });
        assert_eq!(
            (bound.route, bound.state),
            (Some("desktop-binding"), "available")
        );
        // The command typed once in a terminal gets here too, with no key bound.
        assert!(bound
            .detail
            .starts_with("The command voco --toggle has reached VOCO"));
        assert!(bound.detail.ends_with("or whether you have set one."));
        // A route of VOCO's own that works is still the one reported.
        let readable = o.status(Snapshot {
            evdev_keyboards: Some(1),
            desktop_binding: Some(true),
            ..snapshot()
        });
        assert_eq!(readable.route, Some("evdev"));
        // Where a panel can take the chord, a binding changes nothing.
        assert_eq!(o.status(snapshot()).route, None);
    }
    #[test]
    fn only_a_tray_menu_that_can_be_opened_starts_a_dictation() {
        assert!(tray_starts(false, None, || Some(true)));
        assert!(tray_starts(false, None, || None));
        assert!(tray_starts(false, Some(ByHand::Hyprland), || Some(true)));
        // GNOME on Debian 13 and Fedora 44, before the companion loads.
        assert!(!tray_starts(false, None, || Some(false)));
        // The companion hides the icon even where a host would show it.
        assert!(!tray_starts(true, None, || Some(true)));
        assert!(!tray_starts(false, Some(ByHand::Sway), || Some(true)));
        for tray_start in [true, false] {
            let status = Observations::default().status(Snapshot {
                tray_start,
                ..snapshot()
            });
            assert_eq!(status.tray_start, tray_start);
        }
    }
    #[test]
    fn without_a_host_only_x11_can_still_show_the_icon() {
        // i3 with its bar, without one, and an X server that doesn't answer.
        for x11_tray in [Some(true), Some(false), None] {
            assert_eq!(tray_shown(Some(false), false, || x11_tray), x11_tray);
        }
        // On Wayland the tray library shows no X11 icon, whoever shows others'.
        assert_eq!(tray_shown(Some(false), true, || Some(true)), Some(false));
        for host in [Some(true), None] {
            assert_eq!(tray_shown(host, false, || Some(false)), host);
        }
    }
    #[test]
    fn no_detail_sends_the_person_to_a_tray_that_may_not_be_there() {
        let o = Observations::default();
        let stale = Snapshot {
            renderer_current: false,
            ..snapshot()
        };
        let checking = Snapshot {
            consuming_lease: true,
            ..snapshot()
        };
        let unread = Snapshot {
            evdev_keyboards: None,
            ..snapshot()
        };
        let binding = |compositor| Snapshot {
            desktop_binding: Some(false),
            compositor,
            ..snapshot()
        };
        let mut said: Vec<_> = [
            stale,
            checking,
            unread,
            binding(None),
            binding(Some(ByHand::Sway)),
            binding(Some(ByHand::Hyprland)),
            Snapshot {
                x11: true,
                ..snapshot()
            },
            snapshot(),
        ]
        .into_iter()
        .map(|s| o.status(s))
        .collect();
        o.poll(o.ticket(), 1, "Alt+D", 100, PollOutcome::Disarmed);
        said.push(o.status(Snapshot {
            bridge_available: true,
            ..snapshot()
        }));
        assert_eq!(said.last().unwrap().state, "focus-required");
        for status in said {
            assert!(!status.detail.contains("tray"), "{}", status.detail);
        }
    }
    #[test]
    fn an_x11_shortcut_that_something_else_holds_can_be_changed() {
        let o = Observations::default();
        let x11 = |desktop_binding| Snapshot {
            desktop_binding,
            x11: true,
            use_evdev: false,
            evdev_preset: None,
            evdev_keyboards: None,
            ..snapshot()
        };
        // Another desktop, and GNOME, where a panel could load.
        for desktop_binding in [Some(false), None] {
            let held = o.status(x11(desktop_binding));
            assert_eq!((held.route, held.state), (None, "unavailable"));
            assert_eq!(
                held.detail,
                "VOCO can't use this shortcut now. Your desktop or another program may already \
                 use it. Choose another shortcut."
            );
        }
        // A binding of `voco --toggle` that has reached VOCO may be what holds it.
        assert_eq!(o.status(x11(Some(true))).route, Some("desktop-binding"));
        let grabbed = o.status(Snapshot {
            plugin_hotkey: Some("Alt+D"),
            ..x11(Some(false))
        });
        assert_eq!(grabbed.route, Some("global-shortcut"));
    }
    #[test]
    fn only_a_live_keyboard_for_the_chord_makes_evdev_available() {
        let o = Observations::default();
        assert_eq!(o.status(snapshot()).state, "unavailable");
        let live = || Snapshot {
            evdev_keyboards: Some(1),
            ..snapshot()
        };
        assert_eq!(o.status(live()).route, Some("evdev"));
        let unknown = o.status(Snapshot {
            evdev_keyboards: None,
            ..snapshot()
        });
        assert_eq!(unknown.state, "unknown");
        assert_eq!(unknown.detail, "Keyboard observations are unavailable.");
        let other_route = Snapshot {
            use_evdev: false,
            ..live()
        };
        assert_eq!(o.status(other_route).state, "unavailable");
    }
    #[test]
    fn old_runtime_mode_cannot_advertise_new_config() {
        let o = Observations::default();
        for preset in [Preset::AltShiftD, Preset::SuperX] {
            let mut s = snapshot();
            s.evdev_keyboards = Some(1);
            s.hotkey = preset.label();
            s.configured_preset = Some(preset);
            assert_eq!(o.status(s).state, "unavailable");
        }
    }
    #[test]
    fn armed_poll_requires_current_config_and_fresh_heartbeat() {
        let o = Observations::default();
        o.poll(o.ticket(), 1, "Alt+D", 100, PollOutcome::Armed);
        assert_eq!(o.status(snapshot()).route, Some("ibus"));
        let mut s = snapshot();
        s.revision = 2;
        assert_ne!(o.status(s).state, "available");
        let mut s = snapshot();
        s.hotkey = "Alt+Shift+D";
        assert_ne!(o.status(s).state, "available");
        let mut s = snapshot();
        s.now = 1100;
        assert_ne!(o.status(s).state, "available");
        let mut s = snapshot();
        s.renderer_current = false;
        assert_eq!(o.status(s).state, "unknown");
        o.clear_poll();
        assert_ne!(o.status(snapshot()).state, "available");
    }
    #[test]
    fn uncertain_lease_does_not_prove_ready_or_enable_passive_route() {
        let o = Observations::default();
        for outcome in [PollOutcome::Uncertain, PollOutcome::Unavailable] {
            o.poll(o.ticket(), 1, "Alt+D", 100, outcome);
            let mut s = snapshot();
            s.evdev_keyboards = Some(1);
            s.consuming_lease = true;
            s.bridge_available = true;
            assert_eq!(o.status(s).state, "unknown");
        }
    }
    #[test]
    fn late_poll_after_renderer_reset_cannot_restore_readiness() {
        let o = Observations::default();
        let ticket = o.ticket();
        o.clear_poll();
        o.poll(ticket, 1, "Alt+D", 100, PollOutcome::Armed);
        assert_ne!(o.status(snapshot()).state, "available");
    }
    #[test]
    fn gnome_panel_lease_is_an_available_route_without_devices() {
        let o = Observations::default();
        let reserved = || Snapshot {
            panel_reserved: true,
            ..snapshot()
        };
        assert_eq!(o.status(reserved()).route, Some("gnome-panel"));
        let stale = Snapshot {
            renderer_current: false,
            ..reserved()
        };
        assert_eq!(o.status(stale).state, "unknown");
    }
    #[test]
    fn plugin_must_match_current_key_and_selected_route() {
        let o = Observations::default();
        let mut s = snapshot();
        s.use_evdev = false;
        s.plugin_hotkey = Some("Alt+Shift+D");
        assert_ne!(o.status(s).state, "available");
        let mut s = snapshot();
        s.use_evdev = false;
        s.plugin_hotkey = Some("Alt+D");
        assert_eq!(o.status(s).route, Some("global-shortcut"));
        // The X11 grab takes the chord whatever the IBus engine says.
        o.poll(o.ticket(), 1, "Alt+D", 100, PollOutcome::Armed);
        let mut s = snapshot();
        s.use_evdev = false;
        s.plugin_hotkey = Some("Alt+D");
        s.consuming_lease = true;
        assert_eq!(o.status(s).route, Some("global-shortcut"));
    }
    #[test]
    fn idle_connected_bridge_needs_a_current_disarmed_poll_for_focus_guidance() {
        let o = Observations::default();
        let connected = || Snapshot {
            bridge_available: true,
            ..snapshot()
        };
        assert_eq!(o.status(connected()).state, "unavailable");
        o.poll(o.ticket(), 1, "Alt+D", 100, PollOutcome::Disarmed);
        assert_eq!(o.status(snapshot()).state, "unavailable");
        let status = o.status(connected());
        assert_eq!(status.state, "focus-required");
        assert_eq!(status.route, Some("ibus"));
        for s in [
            Snapshot {
                now: 1100,
                ..connected()
            },
            Snapshot {
                revision: 2,
                ..connected()
            },
            Snapshot {
                hotkey: "Alt+Shift+D",
                ..connected()
            },
        ] {
            assert_eq!(o.status(s).state, "unavailable");
        }
        for outcome in [PollOutcome::Uncertain, PollOutcome::Unavailable] {
            o.poll(o.ticket(), 1, "Alt+D", 100, outcome);
            assert_eq!(o.status(connected()).state, "unavailable");
        }
        o.poll(o.ticket(), 1, "Alt+D", 100, PollOutcome::Armed);
        assert_eq!(o.status(connected()).state, "available");
    }
}
