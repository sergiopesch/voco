//! What a start of the real program does with a download that an earlier
//! VOCO's Install update left, because it quit or crashed during it.
#![cfg(target_os = "linux")]
use std::fs::{self, DirBuilder};
use std::os::unix::fs::DirBuilderExt;
use std::path::Path;
use std::process::{Command, Stdio};

/// Start `voco` with `home` as its home. There is no display, so it ends by
/// itself once it needs one.
fn start(home: &Path) {
    let output = Command::new(env!("CARGO_BIN_EXE_voco"))
        .env_clear()
        .env("PATH", home)
        .env("HOME", home)
        .env("XDG_RUNTIME_DIR", home.join("run"))
        .stdin(Stdio::null())
        .output()
        .unwrap();
    assert!(!output.status.success(), "voco started without a display");
}

#[test]
fn the_next_start_removes_a_download_that_was_cut_short() {
    let home = std::env::temp_dir().join(format!("voco-leftover-{}", std::process::id()));
    let _ = fs::remove_dir_all(&home);
    let private = |path: &Path| {
        DirBuilder::new()
            .recursive(true)
            .mode(0o700)
            .create(path)
            .unwrap()
    };
    private(&home.join("run"));
    let state = home.join(".local/state/voco");
    let update = state.join("update");

    // Most starts find no download, and make no folder for one.
    start(&home);
    assert!(state.join("crash-recovery").is_dir(), "VOCO's startup ran");
    assert!(!update.exists());

    private(&update);
    for file in ["voco_checksums.txt", "voco_2026.0.83_amd64.deb"] {
        fs::write(update.join(file), "cut short").unwrap();
    }
    start(&home);
    assert_eq!(fs::read_dir(&update).unwrap().count(), 0);

    // A link in the folder's place is left alone, and so is what it names.
    let elsewhere = home.join("elsewhere");
    fs::rename(&update, &elsewhere).unwrap();
    fs::write(elsewhere.join("mine"), "").unwrap();
    std::os::unix::fs::symlink(&elsewhere, &update).unwrap();
    start(&home);
    assert!(elsewhere.join("mine").exists());
    fs::remove_dir_all(&home).unwrap();
}
