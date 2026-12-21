fn main() {
    let arguments: Vec<_> = std::env::args_os().skip(1).collect();
    match arguments.as_slice() {
        [] => {}
        [arg] if arg == "--check-panel" || arg == "--setup-panel" => {
            match voco_lib::panel_setup::check(arg == "--setup-panel") {
                Ok(status) => {
                    println!("{}", status.detail);
                    if !matches!(
                        status.status.as_str(),
                        "active" | "other-desktop" | "unsupported" | "optional"
                    ) {
                        std::process::exit(2);
                    }
                }
                Err(error) => {
                    eprintln!("{error}");
                    std::process::exit(1);
                }
            }
            return;
        }
        [arg] if arg == "--toggle" => {
            if let Err(error) = voco_lib::toggle_running_application() {
                eprintln!("{error}");
                std::process::exit(1);
            }
            return;
        }
        [arg] if arg == "--fix" => {
            if let Err(error) = voco_lib::fix_running_application() {
                eprintln!("{error}");
                std::process::exit(1);
            }
            return;
        }
        [arg] if arg == "--check-desktop-input" => {
            match voco_lib::check_desktop_input() {
                Ok(detail) => println!("{detail}"),
                Err(detail) => {
                    eprintln!("{detail}");
                    std::process::exit(1);
                }
            }
            return;
        }
        [arg] if arg == "--version" => {
            println!("VOCO {}", env!("CARGO_PKG_VERSION"));
            return;
        }
        [arg] if arg == "--help" || arg == "-h" => {
            println!("Usage: voco [--toggle | --fix | --check-desktop-input | --check-panel | --setup-panel | --version | --help]\n\nWithout arguments, launch VOCO or present the existing idle app.\n--toggle  Request Start/Stop from VOCO already running in this desktop session.\n          Does not change focus, launch VOCO, or confirm recording state.\n--fix     Ask VOCO already running to listen for a fix to its last dictation.\n          Does not launch VOCO or change focus.\n--check-desktop-input  Check paste prerequisites without launching VOCO or sending keys.\n--check-panel  Check the GNOME companion without changing settings.\n--setup-panel  Enable the packaged GNOME companion (GNOME 46, 48, 50, 51) for this user.\n               May require signing out and back in; does not restart Shell.");
            return;
        }
        _ => {
            eprintln!("Unknown arguments. Run voco --help for usage.");
            std::process::exit(2);
        }
    }
    if let Err(error) = voco_lib::run() {
        eprintln!("VOCO could not start: {error}");
        #[cfg(target_os = "linux")]
        {
            let _ = std::process::Command::new("notify-send")
                .arg("--app-name=VOCO")
                .arg("--icon=audio-input-microphone")
                .arg("--")
                .arg("VOCO could not start")
                .arg(&error)
                .spawn();
        }
        std::process::exit(1);
    }
}
