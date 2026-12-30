// Paste into the tests of apps/desktop/src-tauri/src/virtual_keyboard.rs. Never commit it there.
// It sends VOCO's own gesture to the private display :77 through XTEST. A desktop other than
// Cinnamon gets the keys and timing every desktop had before the fixes.
#[test]
#[ignore = "lab only"]
fn lab_paste() {
    use x11rb::{connection::Connection as _, protocol::xtest::ConnectionExt as _, wrapper::ConnectionExt as _};
    let (x, _) = x11rb::connect(Some(":77")).unwrap();
    let cinnamon = on_cinnamon();
    let shift = if cinnamon { crate::wayland_keyboard::shift_key() } else { KeyCode::KEY_LEFTSHIFT };
    println!("LAB {shift:?}");
    gesture(
        shift,
        |key, value| {
            let kind = if value == 1 { 2 } else { 3 };
            x.xtest_fake_input(kind, key.code() as u8 + 8, 0, x11rb::NONE, 0, 0, 0).unwrap();
            x.flush().unwrap();
            Ok(())
        },
        || None,
        |next| std::thread::sleep(gap_before(next, cinnamon)),
    )
    .unwrap();
    x.sync().unwrap();
}
