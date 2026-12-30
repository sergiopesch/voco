// Paste into the tests of apps/desktop/src-tauri/src/insertion.rs. Never commit it there.
// It pastes numbered text through `desktop_paste`, which is what a dictation calls: the real
// clipboard helpers, waits, checks and VOCO's uinput keyboard, with nothing added in between.
// LAB_COUNT pastes, LAB_PAUSE milliseconds apart, LAB_WARM seconds after the keyboard is made: a
// busy computer takes over 10 s to add it, and VOCO makes it at startup.
#[test]
#[ignore = "lab only"]
fn lab_paste() {
    let number = |name: &str, or: u64| {
        std::env::var(name)
            .ok()
            .and_then(|value| value.parse().ok())
            .unwrap_or(or)
    };
    // VOCO makes its keyboard when it starts, long before the first dictation.
    crate::virtual_keyboard::ensure().unwrap();
    std::thread::sleep(Duration::from_secs(number("LAB_WARM", 5)));
    for paste in 0..number("LAB_COUNT", 1) {
        match desktop_paste(&format!("voco-{paste:03}.")) {
            Ok(result) => println!(
                "LAB {paste:03} dispatched copy {} keys {}",
                result.paste_metrics.clipboard_ms, result.paste_metrics.keyboard_ms
            ),
            Err(error) => println!("LAB {paste:03} refused {error:?}"),
        }
        std::thread::sleep(Duration::from_millis(number("LAB_PAUSE", 700)));
    }
}
