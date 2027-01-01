//! Whether anything on this desktop shows VOCO's tray icon.
//!
//! The icon is a StatusNotifier item. Where no StatusNotifier host runs,
//! libayatana-appindicator puts the same icon and menu in the X server's older
//! notification area (XEmbed), which MATE's panel has on Debian and i3bar
//! everywhere. Asked only for a StatusNotifier host, VOCO said there that it
//! had no icon, with the icon in the panel. GTK reaches the notification area
//! only in an X11 session: one that something keeps in XWayland shows VOCO
//! nothing.

use x11rb::connection::Connection;
use x11rb::protocol::xproto::ConnectionExt as _;

/// None when unknown, which counts as there.
pub(crate) fn present(status_notifier: Option<bool>, x11_session: bool) -> Option<bool> {
    either(status_notifier, x11_session, || {
        let (connection, screen) = x11rb::connect(None).ok()?;
        notification_area(&connection, screen)
    })
}

fn either(
    status_notifier: Option<bool>,
    x11_session: bool,
    notification_area: impl FnOnce() -> Option<bool>,
) -> Option<bool> {
    if status_notifier == Some(true) || !x11_session {
        return status_notifier;
    }
    match notification_area() {
        Some(false) => status_notifier,
        there_or_unknown => there_or_unknown,
    }
}

/// The panel that shows the notification area owns its selection, one for each
/// screen. GNOME Shell takes it only for an extension that shows old icons.
fn notification_area(connection: &impl Connection, screen: usize) -> Option<bool> {
    let name = format!("_NET_SYSTEM_TRAY_S{screen}");
    let selection = connection.intern_atom(false, name.as_bytes()).ok()?;
    let owner = connection
        .get_selection_owner(selection.reply().ok()?.atom)
        .ok()?;
    Some(owner.reply().ok()?.owner != x11rb::NONE)
}

#[cfg(test)]
mod tests {
    use super::*;
    use x11rb::wrapper::ConnectionExt as _;

    #[test]
    fn either_kind_of_tray_shows_the_icon() {
        let asked = || panic!("asked the X server");
        // Xfce, Plasma, Ubuntu's GNOME, and Sway's bar on Wayland.
        assert_eq!(either(Some(true), true, asked), Some(true));
        assert_eq!(either(Some(true), false, asked), Some(true));
        // MATE and i3bar have only the older area.
        assert_eq!(either(Some(false), true, || Some(true)), Some(true));
        assert_eq!(either(None, true, || Some(true)), Some(true));
        // GNOME on X11 without an extension, and Xfce without its tray plugin.
        assert_eq!(either(Some(false), true, || Some(false)), Some(false));
        // GNOME on Wayland without one: XWayland's area shows VOCO nothing.
        assert_eq!(either(Some(false), false, asked), Some(false));
        // Nobody knows while either can't be asked.
        assert_eq!(either(None, true, || Some(false)), None);
        assert_eq!(either(Some(false), true, || None), None);
        assert_eq!(either(None, false, asked), None);
    }

    /// The real server, with a second connection as the panel. Run by the X11
    /// application delivery suite.
    #[test]
    #[ignore = "Needs a private X server without a panel"]
    fn a_panel_s_notification_area_is_found_on_a_real_server() {
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        assert_eq!(present(Some(false), true), Some(false));
        let (panel, screen) = x11rb::connect(None).expect("the private X server");
        let window = panel.setup().roots[screen].root;
        let name = format!("_NET_SYSTEM_TRAY_S{screen}");
        let selection = panel.intern_atom(false, name.as_bytes()).unwrap();
        let selection = selection.reply().unwrap().atom;
        for (owner, shown) in [(window, true), (x11rb::NONE, false)] {
            panel
                .set_selection_owner(owner, selection, x11rb::CURRENT_TIME)
                .unwrap();
            panel.sync().unwrap();
            assert_eq!(present(Some(false), true), Some(shown));
            assert_eq!(present(Some(false), false), Some(false));
        }
    }
}
