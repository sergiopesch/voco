//! The size of VOCO's window while it shows the popover.
//!
//! The popover has one size, and the window isn't resizable while it shows
//! it. Asked to resize, GTK sends the request with its next layout and counts
//! the next size the X server reports as the answer. VOCO moves the window
//! right after it resizes it, and a move goes to the X server at once. When
//! the window manager's answer to the move, which carries the size the window
//! still has, reached GTK between the resize request and its own answer, GTK
//! took the old size for the window's size. A window that isn't resizable and
//! has no size request publishes the size it has as the only one it accepts
//! (`gtk_window_update_fixed_size`), so GTK told the window manager to keep
//! the hidden window's size: about one popover in twenty under KWin
//! appeared squeezed into a 200 px square.
//!
//! With a size request GTK publishes that size instead, whatever size the
//! window has when a layout runs. So on X11 the popover's size is the
//! window's size request for as long as the popover shows. The hidden window
//! and Settings have none: hiding removes it, and so does the renderer before
//! it shows Settings.
//!
//! A Wayland surface takes a new size at once, with no answer to wait for, so
//! there the window keeps the size tao sets.

use gtk::gdk::prelude::*;
use gtk::prelude::WidgetExt;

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

/// Gives the window the popover's size as its size request, where the
/// session is X11. Main thread only, like every GTK call.
pub(crate) fn fix(
    window: &tauri::WebviewWindow<tauri::Wry>,
    width: u32,
    height: u32,
) -> Result<(), String> {
    apply(window, |scale_factor| {
        SizeRequest::from_physical(width, height, scale_factor)
    })
}

/// Removes the window's size request. Main thread only.
pub(crate) fn release(window: &tauri::WebviewWindow<tauri::Wry>) -> Result<(), String> {
    apply(window, |_| SizeRequest::Unset)
}

fn apply(
    window: &tauri::WebviewWindow<tauri::Wry>,
    request: impl FnOnce(i32) -> SizeRequest,
) -> Result<(), String> {
    let gtk_window = window
        .gtk_window()
        .map_err(|e| format!("Failed to reach VOCO's window: {e}"))?;
    let on_x11 = gtk_window
        .window()
        .is_some_and(|surface| surface.display().backend().is_x11());
    if on_x11 {
        let (width, height) = request(gtk_window.scale_factor()).gtk_size();
        gtk_window.set_size_request(width, height);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::SizeRequest;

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
