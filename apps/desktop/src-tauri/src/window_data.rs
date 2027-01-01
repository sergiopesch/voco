//! Where VOCO's window keeps its data and cache.
//!
//! Left to itself, Tauri makes the folder as it opens the window, and ends VOCO
//! without a word to the person when it can't. Nothing dictation needs is in
//! it, so VOCO finds the folder first and does without that one if it must.
use std::{fs, io, path::Path, path::PathBuf};

/// Tauri's own choice, `~/.local/share/com.sergiopesch.voco`, or a folder in
/// VOCO's private `runtime` one when that can't be made.
pub fn directory(
    data_home: Option<PathBuf>,
    identifier: &str,
    runtime: &Path,
) -> io::Result<PathBuf> {
    if let Some(folder) = data_home.map(|home| home.join(identifier)) {
        match fs::create_dir_all(&folder) {
            Ok(()) => return Ok(folder),
            Err(error) => log::warn!(
                "VOCO couldn't make {}, so its window keeps its data only until you sign out: {error}",
                folder.display()
            ),
        }
    }
    let folder = runtime.join("window");
    fs::create_dir_all(&folder)?;
    Ok(folder)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    const IDENTIFIER: &str = "com.sergiopesch.voco";

    #[test]
    fn the_window_opens_when_its_data_folder_cannot_be_made() {
        let root = std::env::temp_dir().join(format!("voco-window-data-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let runtime = root.join("runtime");
        fs::create_dir_all(&runtime).unwrap();
        let find = |home: Option<PathBuf>| directory(home, IDENTIFIER, &runtime).unwrap();

        // The usual folder, made or already there.
        let home = root.join("home/.local/share");
        assert_eq!(find(Some(home.clone())), home.join(IDENTIFIER));
        assert_eq!(find(Some(home.clone())), home.join(IDENTIFIER));
        assert!(home.join(IDENTIFIER).is_dir() && !runtime.join("window").exists());

        // A file where a folder must go fails for root too, as a folder of
        // root's or a full disk fails for the person.
        let file = root.join("file");
        fs::write(&file, "").unwrap();
        let linked = root.join("linked");
        fs::create_dir(&linked).unwrap();
        symlink(root.join("gone"), linked.join(IDENTIFIER)).unwrap();
        for home in [Some(file.join("share")), Some(linked), None] {
            assert_eq!(find(home), runtime.join("window"));
            assert!(runtime.join("window").is_dir());
        }
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn tauri_leaves_the_window_to_voco() {
        // A window Tauri opens by itself takes Tauri's folder, whatever VOCO found.
        let config: serde_json::Value =
            serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let windows = config["app"]["windows"].as_array().unwrap();
        assert_eq!(windows.len(), 1);
        assert_eq!(windows[0]["create"], false);
    }
}
