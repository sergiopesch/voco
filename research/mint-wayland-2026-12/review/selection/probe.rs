#![allow(dead_code)]
// Timing experiment only. The test never creates a virtual keyboard.
mod process_runner;
mod selection_owner;
use selection_owner::{OwnerError, Selection, SelectionOwners};
use std::{
    cell::Cell,
    process::Command,
    thread,
    time::{Duration, Instant},
};

extern crate self as log;
#[macro_export]
macro_rules! warn { ($($t:tt)*) => { panic!($($t)*) }; }

#[derive(PartialEq, Clone, Copy)]
enum KeyCode {
    Shift,
    Insert,
}
impl KeyCode {
    const KEY_INSERT: Self = Self::Insert;
}
include!("subject.rs");

const A: &[u8] = b"fixture-A";
const B: &[u8] = b"fixture-B";

fn read(s: Selection) -> Vec<u8> {
    let r = Command::new("xclip")
        .args(["-selection", s.as_str(), "-o"])
        .output()
        .unwrap();
    assert!(r.status.success());
    r.stdout
}

fn ms(n: u64) -> Duration {
    Duration::from_millis(n)
}

fn trial(
    label: &'static str,
    manager: bool,
    before: bool,
    observer: Option<Selection>,
    recipient: Option<Selection>,
) {
    let insert = Cell::new(None);
    let release = Cell::new(None);
    let wait_result = Cell::new(None);
    let reads = Cell::new(Vec::new());
    let (_, _, read_seen) = observed_transaction(
        "xclip",
        "fixture-A",
        || {
            if manager {
                assert_eq!(read(Selection::Clipboard), A);
            }
            if before {
                assert_eq!(read(Selection::Primary), A);
            }
            thread::sleep(ms(25));
            Ok(())
        },
        |owners| {
            let start = gesture(
                KeyCode::Shift,
                |key, value| {
                    if (key, value) == (KeyCode::Insert, 1) {
                        insert.set(Some(Instant::now()));
                    }
                    if (key, value) == (KeyCode::Shift, 0) {
                        release.set(Some(Instant::now()));
                    }
                    Ok(())
                },
                || None,
                |next| {
                    if next == (KeyCode::Insert, 0) {
                        let t = insert.get().unwrap();
                        let mut jobs = Vec::new();
                        for (s, delay) in [(observer, 5), (recipient, 175)] {
                            if let Some(sel) = s {
                                jobs.push(thread::spawn(move || {
                                    thread::sleep(ms(delay).saturating_sub(t.elapsed()));
                                    let result =
                                        if delay == 5 && matches!(label, "targets" | "timestamp") {
                                            let query = label.to_ascii_uppercase();
                                            let r = Command::new("xclip")
                                                .args([
                                                    "-selection",
                                                    sel.as_str(),
                                                    "-o",
                                                    "-target",
                                                    &query,
                                                ])
                                                .output()
                                                .unwrap();
                                            assert!(r.status.success());
                                            r.stdout
                                        } else {
                                            read(sel)
                                        };
                                    let data = if result == A {
                                        "A"
                                    } else if result == b"TARGETS\nUTF8_STRING\n" {
                                        "formats"
                                    } else if result == B {
                                        "B"
                                    } else {
                                        "unexpected"
                                    };
                                    (delay, t.elapsed().as_millis(), data)
                                }));
                            }
                        }
                        reads.set(jobs);
                    }
                    pause_before(
                        next,
                        true,
                        insert.get(),
                        |since, wait| {
                            let r = owners.wait_app_read(since, wait);
                            wait_result.set(r);
                            r
                        },
                        thread::sleep,
                    );
                },
            )
            .unwrap();
            Ok(Some(start))
        },
    )
    .unwrap();

    let t = insert.get().unwrap();
    let released = (release.get().unwrap() - t).as_millis();
    let seen = read_seen.label();
    let settle_ms = settle(settle_from(Some(read_seen), None).as_ref());
    let next_copy = t.elapsed().as_millis();
    let mut next = SelectionOwners::new();
    for s in [Selection::Primary, Selection::Clipboard] {
        next.own("xclip", s, B, HELPER_TIMEOUT).unwrap();
    }
    let mut extra = String::from("-");
    let mut target = String::from("-");
    for j in reads.take() {
        let (delay, taken, data) = j.join().unwrap();
        let r = format!("{data}@{taken}");
        if delay == 5 {
            extra = r;
        } else {
            target = r;
        }
    }
    println!(
        "{label},{},{released},{},{settle_ms},{next_copy},{extra},{target}",
        wait_result.get().map_or("none", Selection::as_str),
        seen
    );
}
// Only timing with no callback, as when send_paste_keys receives None.
fn no_owner() {
    let insert = Cell::new(None);
    gesture(
        KeyCode::Shift,
        |k, v| {
            if (k, v) == (KeyCode::Insert, 1) {
                insert.set(Some(Instant::now()));
            }
            Ok(())
        },
        || None,
        |next| pause_before(next, true, insert.get(), |_, _| None, thread::sleep),
    )
    .unwrap();
    let start = insert.get().unwrap();
    let released = start.elapsed().as_millis();
    let settle_ms = settle(settle_from(Some(PasteRead::Unobserved), None).as_ref());
    println!(
        "no_owner,none,{released},unobserved,{settle_ms},{},-,-",
        start.elapsed().as_millis()
    );
}
fn main() {
    use Selection::{Clipboard as C, Primary as P};
    println!("case,hold_signal,release_ms,transaction_read,settle_ms,next_copy_ms,observer,target");
    // Optional variant inside the isolated nested Muffin test container only.
    // The compositor itself handles CLIPBOARD. No scripted manager read.
    if std::env::args().nth(1).as_deref() == Some("--nested-lab") {
        assert_eq!(std::env::var("DISPLAY").as_deref(), Ok(":0"));
        assert_eq!(std::env::var("WAYLAND_DISPLAY").as_deref(), Ok("wayland-0"));
        assert!(std::path::Path::new("/dev/uinput").is_file());
        assert!(!std::path::Path::new("/dev/input").exists());
        assert!(std::path::Path::new("/h/muff68").is_file());
        for _ in 0..3 {
            trial("primary", false, false, None, Some(P));
            trial("clipboard", false, false, None, Some(C));
            trial("pre_insert_primary", false, true, None, Some(P));
            trial("targets", false, false, Some(P), Some(P));
            trial("timestamp", false, false, Some(P), Some(P));
            trial("other_primary", false, false, Some(P), Some(P));
            trial("other_clipboard", false, false, Some(C), Some(P));
        }
        return;
    }
    assert_eq!(std::env::var("DISPLAY").as_deref(), Ok(":177"));
    for _ in 0..3 {
        trial("primary", true, false, None, Some(P));
        trial("clipboard", true, false, None, Some(C));
        trial("pre_insert_primary", true, true, None, Some(P));
        trial("targets", true, false, Some(P), Some(P));
        trial("timestamp", true, false, Some(P), Some(P));
        trial("other_primary", true, false, Some(P), Some(P));
        trial("other_clipboard", true, false, Some(C), Some(P));
        trial("late_manager", false, false, Some(C), Some(P));
        trial("no_manager", false, false, None, Some(C));
        trial("no_read", true, false, None, None);
        no_owner();
    }
}
