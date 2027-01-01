//! VOCO's side of CI's portal suite (scripts/test-gnome-portals.py, AGENTS.md,
//! Delivery): the snap's real typing and shortcut code against a private
//! GNOME Shell, its xdg-desktop-portal and GNOME backend. The suite answers
//! GNOME's dialog, presses keys inside the Shell and reads the field; this
//! process does what VOCO does, one command at a time, and reports what each
//! call returned.
//!
//! Each stdin line is one JSON command; each answer is one stdout line that
//! starts with [`REPLY`]. Without a tauri app nothing toggles or stops, so the
//! answers carry the counts of the toggles and stops the code asked for.

use serde_json::{json, Value};
use std::io::BufRead;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant};
use webkit2gtk::gio;

const REPLY: &str = "VOCO-PORTAL-FIXTURE ";
/// The Toggle calls of GNOME's shortcut that were presses, which toggle, and
/// all of them, a held chord's repeats included.
static TOGGLES: AtomicUsize = AtomicUsize::new(0);
static CALLS: AtomicUsize = AtomicUsize::new(0);

/// What VOCO does with a Toggle call of GNOME's shortcut (panel.rs), without
/// an app to toggle: only a press, never a held chord's repeat, would.
fn shortcut_called() {
    CALLS.fetch_add(1, Ordering::SeqCst);
    crate::gnome_shortcut::note_bus_call(|_| {
        TOGGLES.fetch_add(1, Ordering::SeqCst);
    });
}

fn counts() -> Value {
    json!({
        "stops": crate::portal_keys::STOPS_REQUESTED.load(Ordering::SeqCst),
        "toggles": TOGGLES.load(Ordering::SeqCst),
        "calls": CALLS.load(Ordering::SeqCst),
        "keysHeld": crate::gnome_shortcut::keys_held(),
        "modifiersHeld": crate::portal_keys::modifiers_held(),
        "keyboard": crate::portal_keys::has_keyboard(),
    })
}

fn status() -> Value {
    // The connection every portal call uses: GIO's shared session bus.
    let bus = gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE)
        .expect("the private session bus");
    json!({
        "busName": bus.unique_name().map(|name| name.to_string()),
        "applies": crate::portal_keys::applies(),
        "typingAllowed": crate::portal_keys::allowed(),
        "shortcutPortal": crate::portal_keys::gnome_has_shortcut_portal(),
        "shortcutAvailable": crate::gnome_shortcut::available(),
        "binding": crate::gnome_custom_shortcut::binding(),
        "command": crate::gnome_custom_shortcut::command_of_voco(),
    })
}

/// The session `begin` opens in the background, once GNOME started it. Its
/// first paste comes well after that in a real dictation, which needs speech
/// first. Without GNOME's permission nothing opens.
fn started_session() -> Option<String> {
    if !crate::portal_keys::allowed() {
        return None;
    }
    let deadline = Instant::now() + Duration::from_secs(10);
    loop {
        let session = crate::portal_keys::session();
        if session.is_some() || Instant::now() >= deadline {
            return session;
        }
        std::thread::sleep(Duration::from_millis(10));
    }
}

fn outcome<T: serde::Serialize, E: serde::Serialize>(result: Result<T, E>) -> Value {
    match result {
        Ok(value) => json!({ "ok": value }),
        Err(error) => json!({ "error": error }),
    }
}

fn run(command: &Value) -> Value {
    let text = || command["text"].as_str().expect("text").to_owned();
    match command["do"].as_str().expect("a command") {
        "status" => status(),
        "allow-typing" => outcome(crate::portal_keys::allow()),
        // Setup, and a saved change of shortcut: VOCO's GNOME shortcut takes
        // these keys.
        "hold-shortcut" => outcome(crate::gnome_shortcut::hold(&text())),
        "keep-shortcut" => outcome(crate::gnome_shortcut::keep_in_step(&text())),
        "shortcut-present" => json!({ "present": crate::gnome_shortcut::present(&text()) }),
        // A dictation starts, or ends.
        "dictating" => {
            crate::gnome_shortcut::hold_shifted(text() == "yes");
            json!({ "ok": true })
        }
        "forget-shortcut" => {
            crate::gnome_shortcut::forget();
            json!({ "ok": true })
        }
        // The bridge GNOME's shortcut calls, served as the snap serves it:
        // each Toggle call is counted, and the presses among them.
        "serve-shortcut" => outcome(crate::panel::serve_shortcut_for_fixture(
            shortcut_called,
            Duration::from_secs(10),
        )),
        // A desktop dictation starts: the renderer asks for the session,
        // then reports the dictation starting.
        "begin" => {
            crate::portal_keys::begin();
            crate::portal_keys::note_dictating(true);
            json!({ "session": started_session() })
        }
        // A session asked for by a dictation whose status never changed.
        "begin-idle" => {
            crate::portal_keys::begin();
            json!({ "session": started_session() })
        }
        "session" => json!({ "session": crate::portal_keys::session() }),
        // The renderer reports idle once the dictation's last paste is done.
        "end" => {
            crate::portal_keys::note_dictating(false);
            json!({ "ok": true })
        }
        "paste" => outcome(crate::insertion::desktop_paste(&text())),
        // The next sessions type as on a GNOME without the keyboard
        // connection, or with one that reports no modifiers, or with it again.
        "keyboard" => {
            crate::portal_keys::use_keyboard(
                command["wanted"].as_bool().expect("wanted"),
                command["silent"].as_bool().unwrap_or(false),
            );
            json!({ "ok": true })
        }
        // VOCO's Shift stays down this long before Insert, so the suite can
        // press a modifier under it.
        "shift-hold" => {
            crate::portal_eis::SHIFT_HOLD_MS
                .store(command["ms"].as_u64().expect("ms"), Ordering::SeqCst);
            json!({ "ok": true })
        }
        // As for a speech worker that has warmed up. The suite has none, so
        // this process stands in for it.
        "raise-priority" => outcome(crate::worker_priority::ask_as_the_snap()),
        "counts" => json!({}),
        other => panic!("Unknown portal fixture command: {other}"),
    }
}

#[test]
#[ignore = "The portal suite's private GNOME session is required"]
fn serve_the_portal_suite() {
    assert!(
        !std::path::Path::new("/dev/input").exists(),
        "Run only in a private desktop namespace"
    );
    assert!(
        crate::confinement::is_snap(),
        "The suite runs VOCO as its snap"
    );
    for line in std::io::stdin().lock().lines() {
        let line = line.expect("a command line");
        let command: Value = serde_json::from_str(&line).expect("a JSON command");
        if command["do"] == "quit" {
            // What VOCO does about its GNOME shortcut as it ends.
            crate::gnome_shortcut::end();
            break;
        }
        let began = Instant::now();
        let mut reply = run(&command);
        reply["ms"] = json!(began.elapsed().as_secs_f64() * 1000.0);
        reply["counts"] = counts();
        println!("{REPLY}{reply}");
    }
}
