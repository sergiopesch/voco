//! The size VOCO's window keeps on X11 while a resize is on its way.
//!
//! Asked to resize, GTK sends the request with its next layout and counts
//! the next size the X server reports as the answer. VOCO moves the window
//! right after it resizes it, and a move goes to the X server at once. When
//! the window manager's answer to the move, which carries the size the window
//! still has, reached GTK between the resize request and its own answer, GTK
//! took the old size for the window's size and asked for it again, within
//! what the window allows:
//!
//! - The popover has one size, and the window isn't resizable while it shows
//!   it. A window that isn't resizable and has no size request publishes the
//!   size it has as the only one it accepts
//!   (`gtk_window_update_fixed_size`), so GTK told the window manager to keep
//!   the hidden window's size: about one popover in twenty under KWin, and
//!   one in three under Mutter, appeared squeezed into a 200 px square.
//! - Settings is resizable, with a minimum size. The old size is smaller
//!   than that minimum, so GTK asked for the minimum
//!   (`gtk_window_compute_configure_request`), after its request for
//!   Settings' own size: about one Settings window in forty under KWin
//!   opened large and shrank to its minimum.
//!
//! With a size request GTK asks for at least that size, whatever size the
//! window has when a layout runs. So on X11 the window's size request is the
//! popover's size for as long as the popover shows, and Settings' size while
//! its resize settles: for [`SETTLING`], after which the person may make
//! Settings smaller. Hiding the window removes the request.
//!
//! A Wayland surface takes a new size at once, with no answer to wait for, so
//! there the window keeps the size tao sets.
//!
//! On either, a maximized window takes neither size nor place. Settings hidden
//! while maximized left the window so, and the next popover covered the whole
//! screen under Marco and lay in the screen's corner in GNOME on Wayland. So
//! the window stops being maximized as it hides on X11, where it stays mapped,
//! and before the popover shows. A Wayland compositor has no time to answer a
//! window that hides, and GTK would map it maximized again.

use std::cell::RefCell;
use std::time::Duration;

use gtk::gdk::prelude::*;
use gtk::prelude::{GtkWindowExt, WidgetExt};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum SizeRequest {
    /// GTK sizes the window from its content and from what VOCO asks for next.
    Unset,
    /// Every layout asks for this size, in GTK's own pixels.
    Exactly { width: i32, height: i32 },
}

impl SizeRequest {
    /// The renderer places the popover in device pixels; GTK counts in
    /// pixels of the window's scale, as tao does when it resizes.
    pub(crate) fn from_physical(width: u32, height: u32, scale_factor: i32) -> Self {
        let scale = f64::from(scale_factor.max(1));
        let logical = |pixels: u32| (f64::from(pixels) / scale).round().max(1.0) as i32;
        Self::Exactly {
            width: logical(width),
            height: logical(height),
        }
    }

    /// What `gtk_widget_set_size_request` takes: -1 removes a request.
    fn gtk_size(self) -> (i32, i32) {
        match self {
            Self::Unset => (-1, -1),
            Self::Exactly { width, height } => (width, height),
        }
    }
}

/// How long the window keeps the size it is asked for.
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Deserialize)]
#[serde(rename_all = "kebab-case")]
pub(crate) enum Hold {
    /// The popover: for as long as it shows.
    WhileShown,
    /// Settings: for [`SETTLING`], then the person may resize it.
    WhileSettling,
}

/// How long Settings keeps its size request. A window manager answers a
/// resize within milliseconds; an answer that is later than this is lost as
/// it was before. Nobody resizes a window in the second after it opened.
const SETTLING: Duration = Duration::from_secs(1);

thread_local! {
    /// The timer that ends Settings' size request, while one runs. GTK's
    /// thread only, where every call here is made.
    static SETTLED: RefCell<Option<gtk::glib::SourceId>> = const { RefCell::new(None) };
}

/// Makes this size the window's size request, where the session is X11, and
/// the popover's window one that isn't maximized. Main thread only, like
/// every GTK call.
pub(crate) fn fix(
    window: &tauri::WebviewWindow<tauri::Wry>,
    width: u32,
    height: u32,
    hold: Hold,
) -> Result<(), String> {
    let gtk_window = gtk_window(window)?;
    if hold == Hold::WhileShown && gtk_window.is_maximized() {
        gtk_window.unmaximize();
    }
    if !on_x11(&gtk_window) {
        return Ok(());
    }
    request(
        &gtk_window,
        SizeRequest::from_physical(width, height, gtk_window.scale_factor()),
    );
    if hold == Hold::WhileSettling {
        let settled = gtk::glib::timeout_add_local_once(SETTLING, move || {
            // This timer has run: forget it before anything can remove it again.
            SETTLED.with(|timer| timer.borrow_mut().take());
            gtk_window.set_size_request(-1, -1);
        });
        SETTLED.with(|timer| *timer.borrow_mut() = Some(settled));
    }
    Ok(())
}

/// Removes the window's size request, as it hides, and lets it take the size
/// of a hidden window. Main thread only.
pub(crate) fn release(window: &tauri::WebviewWindow<tauri::Wry>) -> Result<(), String> {
    let gtk_window = gtk_window(window)?;
    if on_x11(&gtk_window) {
        if gtk_window.is_maximized() {
            gtk_window.unmaximize();
        }
        request(&gtk_window, SizeRequest::Unset);
    }
    Ok(())
}

/// Sets the size request, and ends the timer of an earlier one: the request
/// it would remove is no longer the window's.
fn request(gtk_window: &gtk::ApplicationWindow, size: SizeRequest) {
    if let Some(timer) = SETTLED.with(|timer| timer.borrow_mut().take()) {
        timer.remove();
    }
    let (width, height) = size.gtk_size();
    gtk_window.set_size_request(width, height);
}

fn gtk_window(window: &tauri::WebviewWindow<tauri::Wry>) -> Result<gtk::ApplicationWindow, String> {
    window
        .gtk_window()
        .map_err(|e| format!("Failed to reach VOCO's window: {e}"))
}

fn on_x11(gtk_window: &gtk::ApplicationWindow) -> bool {
    gtk_window
        .window()
        .is_some_and(|surface| surface.display().backend().is_x11())
}

#[cfg(test)]
mod tests {
    use super::{Hold, SizeRequest};

    #[test]
    fn the_renderer_names_how_long_a_size_is_kept() {
        assert_eq!(
            serde_json::from_str::<Hold>("\"while-shown\"").unwrap(),
            Hold::WhileShown
        );
        assert_eq!(
            serde_json::from_str::<Hold>("\"while-settling\"").unwrap(),
            Hold::WhileSettling
        );
        assert!(serde_json::from_str::<Hold>("\"for-ever\"").is_err());
    }

    #[test]
    fn the_popover_asks_for_its_size_in_gtk_pixels() {
        assert_eq!(
            SizeRequest::from_physical(420, 380, 1),
            SizeRequest::Exactly {
                width: 420,
                height: 380
            }
        );
        assert_eq!(
            SizeRequest::from_physical(840, 760, 2),
            SizeRequest::Exactly {
                width: 420,
                height: 380
            }
        );
    }

    #[test]
    fn a_scale_gtk_never_reports_counts_as_one() {
        assert_eq!(
            SizeRequest::from_physical(420, 380, 0),
            SizeRequest::from_physical(420, 380, 1)
        );
    }

    #[test]
    fn a_size_request_is_never_smaller_than_a_pixel() {
        assert_eq!(
            SizeRequest::from_physical(0, 1, 2),
            SizeRequest::Exactly {
                width: 1,
                height: 1
            }
        );
    }

    #[test]
    fn no_request_is_what_gtk_calls_minus_one() {
        assert_eq!(SizeRequest::Unset.gtk_size(), (-1, -1));
        assert_eq!(
            SizeRequest::Exactly {
                width: 420,
                height: 380
            }
            .gtk_size(),
            (420, 380)
        );
    }
}
