//! Whether WebKit draws VOCO's window through OpenGL.
//!
//! A computer without a graphics card, as most virtual machines are, runs
//! OpenGL on its processor. WebKit then compiles each effect of a page the
//! first time it draws it, which took seconds, and until then the window kept
//! its last picture at its last size: the first popover showed its own corner,
//! the first Settings 420x380 in a corner of the window, and the first focus
//! mark came as late. Its process also held some 250 MB more. Without OpenGL
//! WebKit draws at once, the same but for the blur behind the glass, so there
//! VOCO turns it off.

use std::fs;
use std::io::ErrorKind;
use std::path::Path;

/// The cards of virtual machines. Few pass OpenGL on to the host's, and VOCO's
/// window needs none.
const VIRTUAL_CARDS: [&str; 2] = ["virtio_gpu", "vmwgfx"];

/// Whether the kernel lists a card that renders. True where VOCO can't tell.
fn has_card(drm: &Path) -> bool {
    let cards = match fs::read_dir(drm) {
        Ok(cards) => cards,
        Err(error) => return error.kind() != ErrorKind::NotFound,
    };
    cards
        .flatten()
        .filter(|card| card.file_name().to_string_lossy().starts_with("renderD"))
        .any(|card| {
            let driver = fs::read_link(card.path().join("device/driver"));
            !driver.is_ok_and(|driver| VIRTUAL_CARDS.iter().any(|name| driver.ends_with(name)))
        })
}

/// Before GTK starts: WebKit reads its environment once, and its page process
/// crashed when the policy in its settings changed later. A value someone set,
/// such as 0, which keeps OpenGL, stays.
pub(crate) fn draw_without_opengl_where_no_card_helps() {
    const VARIABLE: &str = "WEBKIT_DISABLE_COMPOSITING_MODE";
    if std::env::var_os(VARIABLE).is_none() && !has_card(Path::new("/sys/class/drm")) {
        std::env::set_var(VARIABLE, "1");
    }
}

#[cfg(test)]
mod tests {
    use super::has_card;
    use std::fs;
    use std::os::unix::fs::symlink;

    #[test]
    fn only_a_real_card_draws_through_opengl() {
        let drm = std::env::temp_dir().join(format!("voco-graphics-{}", std::process::id()));
        let _ = fs::remove_dir_all(&drm);
        // No kernel graphics at all, as in a container.
        assert!(!has_card(&drm));
        // A screen nothing renders for, such as Hyper-V's or a plain framebuffer.
        fs::create_dir_all(drm.join("card0")).unwrap();
        assert!(!has_card(&drm));
        let add = |node: &str, driver: &str| {
            let device = drm.join(node).join("device");
            fs::create_dir_all(&device).unwrap();
            symlink(
                format!("../../../bus/drivers/{driver}"),
                device.join("driver"),
            )
            .unwrap();
        };
        add("renderD128", "virtio_gpu");
        add("renderD129", "vmwgfx");
        assert!(!has_card(&drm));
        // One passed through to the virtual machine counts.
        add("renderD130", "amdgpu");
        assert!(has_card(&drm));
        // So does one that names no driver, and a list VOCO can't read.
        fs::remove_dir_all(drm.join("renderD130")).unwrap();
        fs::create_dir(drm.join("renderD131")).unwrap();
        assert!(has_card(&drm));
        fs::write(drm.join("version"), "").unwrap();
        assert!(has_card(&drm.join("version")));
        fs::remove_dir_all(&drm).unwrap();
    }
}
