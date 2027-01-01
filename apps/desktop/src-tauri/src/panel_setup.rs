//! Bounded, explicit companion setup; no package hook changes a user profile.
use crate::command_binding::{bind_sentence, bind_step};
use crate::login_start::ByHand;
use serde::{Deserialize, Serialize};
use std::path::Path;
use std::sync::{Mutex, PoisonError};
use std::time::{Duration, Instant};

/// How long a companion check may be reused. Attach, detach, name loss and
/// explicit checks clear it sooner; the TTL catches edits on disk.
const CHECK_TTL: Duration = Duration::from_secs(20);
/// A failed check, or a Shell that did not answer, may be a slow start at
/// login, so it is retried soon; a missing python3 still isn't started every poll.
const FAILED_CHECK_TTL: Duration = Duration::from_secs(2);

type CheckResult = Result<PanelSetupStatus, String>;

/// Where the snap's companion comes from, since the snap can't ship it: its own
/// page on extensions.gnome.org, which opens only on an exact match.
pub const COMPANION_PAGE: &str = "https://extensions.gnome.org/extension/11710/voco/";

#[derive(Default)]
struct CheckCache {
    generation: u64,
    /// When the result stops being reused, and the result.
    entry: Option<(Instant, CheckResult)>,
}

static CHECK_CACHE: Mutex<CheckCache> = Mutex::new(CheckCache {
    generation: 0,
    entry: None,
});

#[derive(Clone, Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PanelSetupStatus {
    pub status: String,
    pub detail: String,
    pub can_enable: bool,
    /// The companion's page, for the snap, which can't install it.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub url: Option<String>,
}

/// What a text about the shortcut may go by. A check that failed in the helper
/// says as little as one that never ran, and its own line, which is for the
/// panel's status, would add that the shortcut stops a dictation to a text that
/// says it doesn't reach VOCO.
fn answered(status: CheckResult) -> CheckResult {
    status.and_then(|panel| match panel.status.as_str() {
        "unavailable" => Err(panel.detail),
        _ => Ok(panel),
    })
}

/// On Wayland only the desktop can consume these chords: VOCO's GNOME panel,
/// or elsewhere a desktop keybinding for `voco --toggle`. Passive evdev
/// observation alone lets the focused application also act on them (Alt+D
/// focuses a browser address or deletes a terminal word), moving the cursor.
/// Apps rarely bind Super+X, so its notice claims no effect.
pub fn stop_shortcut_setup_detail(
    hotkey: &str,
    status: Result<PanelSetupStatus, String>,
    attached: bool,
    compositor: Option<ByHand>,
) -> Option<String> {
    let Ok(panel) = answered(status) else {
        return Some(format!(
            "VOCO cannot confirm that GNOME keeps {hotkey} out of the app you are dictating into. Check the VOCO panel in Help."
        ));
    };
    let remedy = shortcut_remedy(panel, attached, compositor)?;
    let effect = match crate::Preset::of(hotkey) {
        Some(crate::Preset::SuperX) => "an app that has its own use for it acts on it too",
        _ => "browsers move the cursor to the address bar, so your words land there, and terminals delete a word",
    };
    Some(format!(
        "{hotkey} also reaches the app you are dictating into: {effect}. {remedy}"
    ))
}

/// The same chords when no keyboard is readable and nothing consumes them: they
/// do nothing at all. Same remedy as above, except where only a desktop
/// binding can help: nothing observes the chord there, so any key will do.
pub fn unreachable_shortcut_detail(
    hotkey: &str,
    status: Result<PanelSetupStatus, String>,
    attached: bool,
    compositor: Option<ByHand>,
) -> Option<String> {
    let remedy = match answered(status) {
        status if only_a_binding_helps(&status) => bind_sentence(compositor, "a shortcut"),
        Ok(panel) => shortcut_remedy(panel, attached, compositor)?,
        // No panel can load on Sway or Hyprland, so there is none to check.
        Err(_) if compositor.is_some() => bind_sentence(compositor, "a shortcut"),
        Err(_) => format!(
            "Check the VOCO panel in Help, or {}.",
            bind_step(None, "a shortcut")
        ),
    };
    Some(format!("{hotkey} doesn't reach VOCO yet. {remedy}"))
}

/// One notice where nothing takes the chord and VOCO shows nowhere in the top
/// bar for one reason, the panel that isn't loaded. Each of the two notices
/// then asked for the same sign-in, 20 s after a first start. None where their
/// remedies differ: each notice then says its own.
pub fn unreachable_shortcut_and_top_bar_detail(
    hotkey: &str,
    status: &Result<PanelSetupStatus, String>,
) -> Option<String> {
    let remedy = match status.as_ref().ok()?.status.as_str() {
        "restart" => "Both come with the VOCO panel, which loads the next time you sign in. Save your work, then sign out and back in.",
        "disabled" => "Both come with the VOCO panel. Open VOCO from the app menu, choose Enable live panel in Help, then sign out and back in.",
        "active" => PANEL_NOT_CONNECTED,
        _ => return None,
    };
    Some(format!(
        "{hotkey} doesn't reach VOCO yet, and VOCO has no icon in the top bar. {remedy}"
    ))
}

/// Whether no panel can take a chord here, on another desktop or a GNOME the
/// panel doesn't support: only the desktop's own binding of `voco --toggle`
/// reaches VOCO then.
pub fn only_a_binding_helps(status: &Result<PanelSetupStatus, String>) -> bool {
    matches!(status, Ok(panel) if matches!(panel.status.as_str(), "other-desktop" | "unsupported"))
}

/// What a chord that reaches nothing waits for: `login` when an enabled panel
/// only has to load at the next sign-in, as after a fresh package install,
/// else `setup`, something the person still has to do. Setup's last screen
/// tells them apart: only after a sign-in is there nothing left but to press it.
pub fn shortcut_waits_for(status: &Result<PanelSetupStatus, String>) -> &'static str {
    match status {
        Ok(panel) if panel.status == "restart" => "login",
        _ => "setup",
    }
}

/// The notice once the panel that took the chord is gone. `stop_in_tray` is
/// None outside a dictation. In one, the chord no longer stops it, so how to
/// stop it comes first: in the tray's menu where the desktop shows that, else
/// by locking the screen, as opening VOCO opens nothing then.
pub fn lost_shortcut_notice(
    hotkey: &str,
    status: Result<PanelSetupStatus, String>,
    stop_in_tray: Option<bool>,
) -> (&'static str, String) {
    let remedy = match &status {
        // GNOME loaded it in this session, so it is back at once.
        Ok(panel) if panel.status == "disabled" => {
            "Open VOCO from the app menu and choose Enable live panel in Help.".into()
        }
        _ => missing_top_bar_detail(status),
    };
    let Some(stop_in_tray) = stop_in_tray else {
        return (
            "Your shortcut no longer reaches VOCO",
            format!("{hotkey} went through VOCO's GNOME panel, which has stopped. {remedy}"),
        );
    };
    let stop = if stop_in_tray {
        "Choose Stop dictation in VOCO's tray menu."
    } else {
        "Lock your screen to stop it."
    };
    (
        "VOCO is still listening",
        format!("{hotkey} can't stop this dictation, because VOCO's GNOME panel has stopped. {stop} To get the shortcut back: {remedy}"),
    )
}

/// What to say where VOCO shows nowhere in the top bar: neither its panel nor
/// a tray. The panel's own state decides, so an enabled panel that loads at
/// the next sign-in is never said to need enabling.
pub fn missing_top_bar_detail(status: Result<PanelSetupStatus, String>) -> String {
    let Ok(panel) = status else {
        return TOP_BAR_UNKNOWN.into();
    };
    match panel.status.as_str() {
        "optional" => "Open VOCO from the app menu and choose Get the VOCO panel in Help.".into(),
        "disabled" => "Open VOCO from the app menu, choose Enable live panel in Help, then sign out and back in.".into(),
        "restart" => "The VOCO panel loads the next time you sign in. Save your work, then sign out and back in.".into(),
        "active" => PANEL_NOT_CONNECTED.into(),
        "other-desktop" => "Your desktop shows no tray icons. Open VOCO from the app menu for Settings and Help.".into(),
        "unsupported" => "The VOCO panel supports GNOME 46, 48, 50 and 51. Open VOCO from the app menu for Settings and Help.".into(),
        // Each names its own remedy: missing files, extensions turned off, a
        // copy in the way, a load error.
        "missing" | "blocked" | "error" => panel.detail,
        _ => TOP_BAR_UNKNOWN.into(),
    }
}

/// Whether setup's last screen says what the top bar waits for. It shows the
/// panel's state where the person or a sign-in can still load the panel; a
/// desktop without a panel or a tray, and the snap's optional one, it doesn't
/// mention.
fn last_screen_says(status: &Result<PanelSetupStatus, String>) -> bool {
    matches!(status, Ok(panel) if matches!(panel.status.as_str(), "restart" | "disabled" | "missing" | "blocked" | "error"))
}

/// Whether something else tells the person what the top bar waits for. After
/// setup that is its last screen alone, for which the shortcut's notice is
/// dropped. Else it is that notice, due at the same moment where a chord,
/// `unreachable`, reaches nothing: two notices asked for one sign-in.
pub fn top_bar_said(
    seen_last_screen: bool,
    unreachable: Option<&str>,
    status: &Result<PanelSetupStatus, String>,
) -> bool {
    if seen_last_screen {
        return last_screen_says(status);
    }
    unreachable
        .is_some_and(|hotkey| unreachable_shortcut_and_top_bar_detail(hotkey, status).is_some())
}

/// The notice where an upgrade replaced the panel on the disk and GNOME still
/// runs the earlier one, attached and working: only the panel's check said that
/// what the update brings waits for a sign-in, so nobody who hadn't used the
/// guided installer learned it.
pub const PANEL_UPDATE_WAITS: (&str, &str) = (
    "VOCO's panel was updated",
    "GNOME loads it the next time you sign in. Save your work, then sign out and back in.",
);

/// Whether a panel's update waits for a sign-in and that hasn't been said for
/// this release yet, neither by this notice nor by the guided installer.
#[cfg(target_os = "linux")]
pub fn panel_update_is_news(status: &Result<PanelSetupStatus, String>) -> bool {
    let waits = matches!(status, Ok(panel) if panel.status == "restart");
    waits
        && match crate::single_instance::runtime_directory() {
            Ok(folder) => first_said(&folder.join("panel-update"), env!("CARGO_PKG_VERSION")),
            Err(_) => true,
        }
}

/// Whether `release` is new to `note`, which then holds it. The note lies with
/// VOCO's tray icons, in the folder that goes with the login the earlier panel
/// runs in. One that can't be written is no reason to say nothing.
#[cfg(target_os = "linux")]
fn first_said(note: &Path, release: &str) -> bool {
    if std::fs::read(note).is_ok_and(|said| said == release.as_bytes()) {
        return false;
    }
    if let Err(error) = std::fs::write(note, release) {
        log::warn!("Could not note the panel's update: {error}");
    }
    true
}

const TOP_BAR_UNKNOWN: &str = "Open VOCO from the app menu and check the VOCO panel in Help.";
const PANEL_NOT_CONNECTED: &str =
    "VOCO's GNOME panel is enabled but not connected yet. Reopen VOCO, or sign out and back in.";

/// What makes VOCO's Wayland chord reliable here; None once the panel holds it.
fn shortcut_remedy(
    panel: PanelSetupStatus,
    attached: bool,
    compositor: Option<ByHand>,
) -> Option<String> {
    Some(match panel.status.as_str() {
        "active" if attached => return None,
        "active" => PANEL_NOT_CONNECTED.into(),
        "disabled" => "Enable the VOCO panel in Help, then sign out and back in.".into(),
        "other-desktop" | "unsupported" => match compositor.map(crate::command_binding::files) {
            None => "Choose another shortcut in VOCO and assign the command voco --toggle to it in your desktop's keyboard settings.".into(),
            // The example line's key isn't the one they choose, so none is given.
            Some(files) => format!("Choose another shortcut in VOCO and bind it to the command voco --toggle in {files}."),
        },
        _ => panel.detail,
    })
}

pub fn check(enable: bool) -> Result<PanelSetupStatus, String> {
    let desktop = crate::current_desktop();
    check_on(&desktop, || {
        #[cfg(target_os = "linux")]
        if crate::confinement::is_snap() {
            return Ok(snap_status(
                crate::session_type_from_environment() == crate::SessionType::Wayland,
                crate::panel::companion_asks_for_voco(),
            ));
        }
        run_helper(enable)
    })
}

/// Only GNOME can load the companion, so elsewhere VOCO doesn't start python3
/// and GI to learn that.
fn check_on(desktop: &str, gnome: impl FnOnce() -> CheckResult) -> CheckResult {
    if !crate::is_gnome_desktop(desktop) {
        return Ok(other_desktop());
    }
    gnome()
}

/// Names no key and no menu: on some of these desktops only a key the person
/// binds reaches VOCO, and some show no tray menu.
fn other_desktop() -> PanelSetupStatus {
    PanelSetupStatus {
        status: "other-desktop".into(),
        detail: "VOCO's live panel is only for GNOME. You don't need it on this desktop.".into(),
        can_enable: false,
        url: None,
    }
}

/// The snap can't ask GNOME Shell about extensions, nor enable one, so the
/// companion's own attachment says it runs: `asking`, from the running VOCO,
/// None when none answered. Without it, setup points to the page the snap's
/// companion comes from.
fn snap_status(wayland: bool, asking: Option<bool>) -> PanelSetupStatus {
    match asking {
        // The snap types without it, through GNOME's portal on Wayland and
        // its own X connection on X11; the panel only adds its meter and Stop.
        Some(false) => PanelSetupStatus {
            status: "optional".into(),
            detail: if wayland {
                "Optional: the VOCO panel adds live microphone bars and Stop to your top bar, and VOCO then types without GNOME's orange icon. Get it from extensions.gnome.org."
            } else {
                "Optional: the VOCO panel adds live microphone bars and Stop to your top bar. Get it from extensions.gnome.org."
            }
            .into(),
            can_enable: false,
            url: Some(COMPANION_PAGE.into()),
        },
        Some(true) => PanelSetupStatus {
            status: "active".into(),
            detail: "Live panel bars and Stop are active.".into(),
            can_enable: false,
            url: None,
        },
        // Only `voco --check-panel` asks while no VOCO runs.
        None => PanelSetupStatus {
            status: "unavailable".into(),
            detail: "Only the running VOCO can tell whether the VOCO panel is connected. Open VOCO, then check again.".into(),
            can_enable: false,
            url: None,
        },
    }
}

fn run_helper(enable: bool) -> CheckResult {
    let child = crate::process_runner::command("/usr/bin/python3")
        .args([
            "-I",
            "-c",
            include_str!("../resources/voco_gnome_panel.py"),
            if enable { "--enable" } else { "--check" },
        ])
        .spawn()
        .map_err(|_| "Panel status is unavailable".to_string())?;
    let output = crate::process_runner::wait_with_output(child, Duration::from_secs(4), 4096)?;
    if !output.status.success() {
        return Err("Panel status is unavailable".to_string());
    }
    serde_json::from_slice(&output.stdout).map_err(|_| "Invalid panel setup response".to_string())
}

/// `check(false)` for the shortcut recommendation, read by the once-a-second
/// diagnostics poll, the setup input check and the once-per-launch passive
/// shortcut notice; each would otherwise start python3 and GI. Explicit setup
/// status stays uncached.
pub fn cached_check() -> CheckResult {
    cached_check_with(&CHECK_CACHE, Instant::now, || check(false))
}

/// Forget the cached check: the companion attached, detached or was enabled,
/// or an explicit check saw its current state.
pub fn invalidate_check() {
    invalidate(&CHECK_CACHE);
}

fn invalidate(cache: &Mutex<CheckCache>) {
    let mut cache = cache.lock().unwrap_or_else(PoisonError::into_inner);
    cache.generation = cache.generation.wrapping_add(1);
    cache.entry = None;
}

fn cached_check_with(
    cache: &Mutex<CheckCache>,
    now: impl Fn() -> Instant,
    check: impl FnOnce() -> CheckResult,
) -> CheckResult {
    let started = now();
    let generation = {
        let cache = cache.lock().unwrap_or_else(PoisonError::into_inner);
        if let Some((expires, result)) = &cache.entry {
            if started < *expires {
                return result.clone();
            }
        }
        cache.generation
    };
    // The bounded check runs unlocked. Keep its result only if nothing
    // invalidated the cache meanwhile, so a stale answer cannot outlive Attach.
    let result = check();
    // A success ages from when the check began. A failure waits from when it
    // returned, so a helper that timed out is not restarted back to back.
    let expires = match &result {
        Ok(setup) if setup.status != "unavailable" => started + CHECK_TTL,
        _ => now() + FAILED_CHECK_TTL,
    };
    let mut cache = cache.lock().unwrap_or_else(PoisonError::into_inner);
    if cache.generation == generation {
        cache.entry = Some((expires, result.clone()));
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    fn panel(status: &str) -> Result<PanelSetupStatus, String> {
        Ok(PanelSetupStatus {
            status: status.into(),
            detail: "Sign out and back in to load the shortcut.".into(),
            can_enable: false,
            url: None,
        })
    }

    #[test]
    fn the_snap_learns_its_companion_from_the_attachment_and_offers_it_as_optional() {
        // The snap types through GNOME's portal without it (AGENTS.md).
        for wayland in [true, false] {
            let missing = snap_status(wayland, Some(false));
            assert_eq!(missing.status, "optional");
            assert_eq!(missing.url.as_deref(), Some(COMPANION_PAGE));
            assert!(!missing.can_enable, "the snap can't enable an extension");
            assert!(missing.detail.starts_with("Optional:"));
        }
        assert!(snap_status(true, Some(false))
            .detail
            .contains("without GNOME's orange icon"));
        let active = snap_status(true, Some(true));
        assert_eq!((active.status.as_str(), active.url), ("active", None));
        assert_eq!(snap_status(false, Some(true)).status, "active");
        // A check outside VOCO, with no VOCO to ask, claims neither.
        let unknown = snap_status(true, None);
        assert_eq!(unknown.status, "unavailable");
        assert!(unknown.detail.contains("Open VOCO, then check again"));
    }

    #[test]
    fn a_passive_wayland_shortcut_recommends_live_companion() {
        let detail = stop_shortcut_setup_detail("Alt+D", panel("restart"), false, None)
            .expect("unloaded companion is recommended");
        assert!(detail.starts_with("Alt+D also reaches the app you are dictating into"));
        assert!(detail.ends_with("Sign out and back in to load the shortcut."));
        let super_x =
            stop_shortcut_setup_detail("Super+X", panel("disabled"), false, None).unwrap();
        assert!(super_x.starts_with(
            "Super+X also reaches the app you are dictating into: an app that has its own use for it acts on it too."
        ));
        assert!(super_x.contains("Enable the VOCO panel"));
        assert!(
            stop_shortcut_setup_detail("Alt+Shift+D", panel("disabled"), false, None)
                .is_some_and(|detail| detail.contains("Enable the VOCO panel"))
        );
        assert!(stop_shortcut_setup_detail("Alt+D", Err("bus".into()), false, None).is_some());
        assert!(stop_shortcut_setup_detail("Alt+D", panel("active"), false, None).is_some());
        assert!(stop_shortcut_setup_detail("Alt+D", panel("active"), true, None).is_none());
        // Without a companion that can grab the chord, evdev only observes it.
        for status in ["other-desktop", "unsupported"] {
            assert!(
                stop_shortcut_setup_detail("Alt+D", panel(status), false, None)
                    .is_some_and(|detail| detail.contains("voco --toggle"))
            );
        }
        // A previous companion that is still loaded attaches without grabbing Start.
        assert!(stop_shortcut_setup_detail("Alt+D", panel("restart"), true, None).is_some());
    }

    #[test]
    fn unreachable_shortcut_names_the_same_remedy() {
        let disabled =
            unreachable_shortcut_detail("Alt+D", panel("disabled"), false, None).unwrap();
        assert!(disabled.starts_with("Alt+D doesn't reach VOCO yet."));
        assert!(disabled.contains("Enable the VOCO panel in Help"));
        // Nothing observes the chord there, so no other shortcut is asked for.
        for status in ["other-desktop", "unsupported"] {
            assert_eq!(
                unreachable_shortcut_detail("Alt+Shift+D", panel(status), false, None).as_deref(),
                Some("Alt+Shift+D doesn't reach VOCO yet. Assign the command voco --toggle to a shortcut in your desktop's keyboard settings.")
            );
        }
        // Sway and Hyprland have no keyboard settings: a key is a line of
        // their configuration.
        assert_eq!(
            unreachable_shortcut_detail("Super+X", panel("other-desktop"), false, Some(ByHand::Sway)).as_deref(),
            Some("Super+X doesn't reach VOCO yet. Add lines such as bindsym F8 exec voco --toggle and bindsym Shift+F8 exec voco --toggle to Sway's configuration.")
        );
        assert_eq!(
            unreachable_shortcut_detail(
                "Super+X",
                Err("bus".into()),
                false,
                Some(ByHand::Hyprland)
            )
            .as_deref(),
            Some(
                r#"Super+X doesn't reach VOCO yet. Add lines such as bind = , F8, exec, voco --toggle and bind = SHIFT, F8, exec, voco --toggle to hyprland.conf, or a line such as hl.bind("F8", hl.dsp.exec_cmd("voco --toggle"), { ignore_mods = true }) to hyprland.lua."#
            )
        );
        let leaks =
            stop_shortcut_setup_detail("Alt+D", panel("other-desktop"), false, Some(ByHand::Sway))
                .unwrap();
        assert!(
            leaks.ends_with("Choose another shortcut in VOCO and bind it to the command voco --toggle in Sway's configuration."),
            "{leaks}"
        );
        // A fresh package install: the installer enabled the panel, and it
        // loads at the next sign-in.
        assert_eq!(
            unreachable_shortcut_detail("Super+X", panel("restart"), false, None).as_deref(),
            Some("Super+X doesn't reach VOCO yet. Sign out and back in to load the shortcut.")
        );
        assert!(
            unreachable_shortcut_detail("Alt+D", Err("bus".into()), false, None)
                .is_some_and(|detail| detail.contains("voco --toggle"))
        );
        // The helper's own failure says no more than one that never ran.
        for text in [stop_shortcut_setup_detail, unreachable_shortcut_detail] {
            let failed = text("Super+X", panel("unavailable"), false, None);
            assert!(failed
                .as_ref()
                .is_some_and(|detail| detail.contains("Check the VOCO panel in Help")));
            assert_eq!(failed, text("Super+X", Err("bus".into()), false, None));
        }
        // An attached panel consumes the chord, so there is nothing to report.
        assert!(unreachable_shortcut_detail("Alt+D", panel("active"), true, None).is_none());
    }

    #[test]
    fn only_a_panel_that_loads_at_sign_in_leaves_nothing_but_the_sign_in() {
        assert_eq!(shortcut_waits_for(&panel("restart")), "login");
        for status in [
            "disabled",
            "active",
            "other-desktop",
            "unsupported",
            "missing",
            "blocked",
            "error",
            "unavailable",
        ] {
            assert_eq!(shortcut_waits_for(&panel(status)), "setup", "{status}");
        }
        assert_eq!(shortcut_waits_for(&Err("bus".into())), "setup");
    }

    #[test]
    fn only_where_no_panel_can_load_is_a_binding_the_whole_shortcut() {
        for status in ["other-desktop", "unsupported"] {
            assert!(only_a_binding_helps(&panel(status)), "{status}");
        }
        // Where the panel can still load, its chord is the one setup names.
        for status in [
            "restart",
            "disabled",
            "active",
            "missing",
            "blocked",
            "error",
            "unavailable",
        ] {
            assert!(!only_a_binding_helps(&panel(status)), "{status}");
        }
        assert!(!only_a_binding_helps(&Err("bus".into())));
    }

    #[test]
    fn one_notice_where_the_shortcut_and_the_icon_wait_for_the_same_panel() {
        let both = |status| unreachable_shortcut_and_top_bar_detail("Super+X", &panel(status));
        // A fresh package install: one sign-in brings both.
        let fresh = both("restart").unwrap();
        assert!(fresh
            .starts_with("Super+X doesn't reach VOCO yet, and VOCO has no icon in the top bar."));
        assert!(fresh.ends_with("Save your work, then sign out and back in."));
        assert_eq!(fresh.matches("sign out and back in").count(), 1, "{fresh}");
        assert!(both("disabled")
            .unwrap()
            .contains("choose Enable live panel in Help, then sign out and back in"));
        assert!(both("active").unwrap().contains("not connected yet"));
        // Elsewhere the two have different remedies, or the panel names its own.
        for status in [
            "other-desktop",
            "unsupported",
            "optional",
            "missing",
            "blocked",
            "error",
            "pending",
        ] {
            assert_eq!(both(status), None, "{status}");
        }
        assert_eq!(
            unreachable_shortcut_and_top_bar_detail("Super+X", &Err("bus".into())),
            None
        );
    }

    #[test]
    fn a_shortcut_lost_with_its_panel_says_how_to_get_it_back() {
        let (title, detail) = lost_shortcut_notice("Super+X", panel("disabled"), None);
        assert_eq!(title, "Your shortcut no longer reaches VOCO");
        assert_eq!(detail, "Super+X went through VOCO's GNOME panel, which has stopped. Open VOCO from the app menu and choose Enable live panel in Help.");
        // GNOME loaded the panel in this session: turned on, it is back at once.
        assert!(!detail.contains("sign out"));
        let (_, blocked) = lost_shortcut_notice("Alt+D", panel("blocked"), None);
        assert!(blocked.starts_with("Alt+D went through"));
        assert!(blocked.ends_with("Sign out and back in to load the shortcut."));
        // In a dictation, how to stop it comes first.
        for (tray, stop) in [
            (true, "Choose Stop dictation in VOCO's tray menu."),
            (false, "Lock your screen to stop it."),
        ] {
            let (title, detail) = lost_shortcut_notice("Super+X", panel("disabled"), Some(tray));
            assert_eq!(title, "VOCO is still listening");
            assert!(detail.starts_with("Super+X can't stop this dictation"));
            assert!(detail.find(stop) < detail.find("Enable live panel"));
            assert!(detail.contains(stop), "{detail}");
        }
    }

    #[test]
    fn a_missing_top_bar_icon_names_what_the_panel_still_needs() {
        // After a fresh package install the installer has enabled the panel:
        // told to enable it, a person finds nothing to enable.
        let enabled = missing_top_bar_detail(panel("restart"));
        assert!(enabled.contains("sign out and back in"));
        assert!(!enabled.contains("Enable"), "{enabled}");
        let disabled = missing_top_bar_detail(panel("disabled"));
        assert!(disabled.contains("choose Enable live panel in Help, then sign out and back in"));
        assert!(missing_top_bar_detail(panel("optional")).contains("Get the VOCO panel in Help"));
        assert!(missing_top_bar_detail(panel("active")).contains("not connected yet"));
        assert!(missing_top_bar_detail(panel("other-desktop")).contains("shows no tray icons"));
        // No panel can be enabled on a GNOME the panel doesn't support.
        let unsupported = missing_top_bar_detail(panel("unsupported"));
        assert!(unsupported.contains("GNOME 46, 48, 50 and 51"));
        assert!(!unsupported.contains("Enable"), "{unsupported}");
        // VOCO's popover shows Review only while it holds something.
        for status in ["other-desktop", "unsupported"] {
            let detail = missing_top_bar_detail(panel(status));
            assert!(!detail.contains("Review"), "{detail}");
        }
        // These states carry their own remedy.
        for status in ["missing", "blocked", "error"] {
            assert_eq!(
                missing_top_bar_detail(panel(status)),
                "Sign out and back in to load the shortcut."
            );
        }
        // An unknown state promises nothing: Help shows the panel's state.
        for unknown in [panel("unavailable"), panel("pending"), Err("bus".into())] {
            let detail = missing_top_bar_detail(unknown);
            assert_eq!(
                detail,
                "Open VOCO from the app menu and check the VOCO panel in Help."
            );
        }
    }

    #[test]
    fn a_top_bar_notice_follows_setup_only_where_its_last_screen_left_it_unsaid() {
        for status in ["restart", "disabled", "missing", "blocked", "error"] {
            assert!(last_screen_says(&panel(status)), "{status}");
        }
        for unsaid in [
            "other-desktop",
            "unsupported",
            "optional",
            "active",
            "unavailable",
        ] {
            assert!(!last_screen_says(&panel(unsaid)), "{unsaid}");
        }
        assert!(!last_screen_says(&Err("bus".into())));
    }

    #[test]
    fn the_top_bar_keeps_its_notice_where_nothing_else_says_it() {
        // Setup finished since the start: the shortcut's notice was dropped, so
        // it said nothing for a panel that runs but never connected.
        assert!(!top_bar_said(true, Some("Super+X"), &panel("active")));
        assert!(top_bar_said(true, Some("Super+X"), &panel("restart")));
        // Else that notice says both, where both wait for the same panel.
        for status in ["restart", "disabled", "active"] {
            let panel = panel(status);
            assert!(top_bar_said(false, Some("Super+X"), &panel), "{status}");
            assert!(!top_bar_said(false, None, &panel), "{status}");
        }
        assert!(!top_bar_said(false, Some("Super+X"), &panel("missing")));
    }

    #[test]
    fn an_updated_panel_is_said_to_wait_once_for_each_release() {
        let folder = std::env::temp_dir().join(format!("voco-panel-update-{}", std::process::id()));
        std::fs::create_dir(&folder).unwrap();
        let note = folder.join("panel-update");
        let said: Vec<_> = ["2026.0.83", "2026.0.83", "2026.0.84", "2026.0.84"]
            .map(|release| first_said(&note, release))
            .into();
        std::fs::remove_dir_all(&folder).unwrap();
        assert_eq!(said, [true, false, true, false]);
        // No folder, no note: said again at the next start, never kept back.
        assert!(first_said(&note, "2026.0.84"));
        // Nothing waits for a sign-in.
        for status in ["active", "disabled", "missing", "blocked", "other-desktop"] {
            assert!(!panel_update_is_news(&panel(status)), "{status}");
        }
        assert!(!panel_update_is_news(&Err("bus".into())));
    }

    #[test]
    fn only_gnome_starts_the_companion_helper() {
        let runs = Cell::new(0);
        let helper = || {
            runs.set(runs.get() + 1);
            panel("active")
        };
        for desktop in ["KDE", "", "X-Cinnamon", "sway", "i3"] {
            let status = check_on(desktop, helper).unwrap();
            assert_eq!(
                (status.status.as_str(), status.can_enable),
                ("other-desktop", false)
            );
            assert_eq!(
                status.detail,
                "VOCO's live panel is only for GNOME. You don't need it on this desktop."
            );
        }
        assert_eq!(runs.get(), 0);
        for desktop in ["ubuntu:GNOME", "GNOME", "GNOME-Flashback:GNOME"] {
            assert_eq!(check_on(desktop, helper).unwrap().status, "active");
        }
        assert_eq!(runs.get(), 3);
    }

    #[test]
    fn cached_check_is_reused_until_invalidated_or_expired() {
        let cache = Mutex::new(CheckCache::default());
        let start = Instant::now();
        let clock = Cell::new(start);
        let now = || clock.get();
        let runs = Cell::new(0);
        let check = || {
            runs.set(runs.get() + 1);
            panel("active")
        };
        let status = |result: CheckResult| result.map(|setup| setup.status);

        assert_eq!(
            status(cached_check_with(&cache, now, check)),
            Ok("active".into())
        );
        clock.set(start + CHECK_TTL / 2);
        assert_eq!(
            status(cached_check_with(&cache, now, check)),
            Ok("active".into())
        );
        assert_eq!(runs.get(), 1, "a fresh check is reused");

        invalidate(&cache);
        assert!(cached_check_with(&cache, now, check).is_ok());
        assert_eq!(
            runs.get(),
            2,
            "attach, detach and enabling force a new check"
        );

        clock.set(start + CHECK_TTL / 2 + CHECK_TTL);
        assert!(cached_check_with(&cache, now, check).is_ok());
        assert_eq!(runs.get(), 3, "the TTL catches changes on disk");

        // A check that races an invalidation is returned but never reused.
        clock.set(start + CHECK_TTL * 4);
        let raced = cached_check_with(&cache, now, || {
            invalidate(&cache);
            panel("restart")
        });
        assert_eq!(status(raced), Ok("restart".into()));
        assert_eq!(
            status(cached_check_with(&cache, now, check)),
            Ok("active".into())
        );
        assert_eq!(runs.get(), 4);

        // A failure, or a Shell that did not answer, is reused only briefly:
        // a missing python3 is not started every poll, yet a transient D-Bus
        // timeout cannot hold a false recommendation for the full TTL.
        for failure in [Err("bus".to_string()), panel("unavailable")] {
            invalidate(&cache);
            let failed = cached_check_with(&cache, now, || {
                clock.set(clock.get() + Duration::from_secs(4)); // the helper timed out
                failure.clone()
            });
            assert_eq!(status(failed), status(failure.clone()));
            let before = runs.get();
            assert_eq!(
                status(cached_check_with(&cache, now, check)),
                status(failure.clone())
            );
            assert_eq!(runs.get(), before, "reused just after the slow check");
            clock.set(clock.get() + FAILED_CHECK_TTL);
            assert_eq!(
                status(cached_check_with(&cache, now, check)),
                Ok("active".into())
            );
            assert_eq!(runs.get(), before + 1, "then checked again");
        }
    }
}
