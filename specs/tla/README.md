# TLA+ models

These are [TLA+](https://lamport.azurewebsites.net/tla/tla.html) specifications
of VOCO's state machines whose cases are easy to miss: two things that happen
at once, a timer that fires late, an answer that arrives after VOCO stopped
waiting for it. Each names the code it models. The model checker, TLC, visits
every state a model can reach and checks the properties below in each.

| Model | Code | Properties |
| --- | --- | --- |
| `DictationSession` | `apps/desktop/src/lib/dictationSession.ts`, driven by `dictationRecording.ts`, `useDictation.ts` and `App.tsx` | A Stop waits only for a start in flight, where another press, but no Stop, takes it back. The session's own writes keep the store on its phase. A session that was asked to stop, or cancelled, never records, also when asked before "starting" was shown, and it ends. A start waits only for a Stop the person asked for, and starts unless another press, a Stop, the lock or a notice of how that Stop went drops it; no press starts anything until the person can have seen that VOCO ended a recording by itself; behind the lock nothing records or waits to |
| `NativeCapture` | `apps/desktop/src/lib/nativeCapture.ts` | A capture whose Begin was refused or came too late doesn't go on recording, and Rust records for none that stopped or was cancelled. Polling starts only at activation. An interruption is reported once, never for a cancelled capture. A stopped capture had its tail confirmed and never failed. Cancel is final |
| `UpdateCheck` | `apps/desktop/src/lib/updateCheckCoordinator.ts` | "Checking" is shown only while a check will replace it, so never once every check has ended. A result comes from the newest check for the selected channel |
| `UpdateInstall` | `Install` and `Gate` in `apps/desktop/src-tauri/src/update_install.rs` | An accepted Cancel stops the install before the password prompt. The prompt opens only when no session may be running and none ended a moment ago, and no recognition starts from then on. A wait for dictation ends, also when the dictation never does. Installed is final |
| `CommandCalls` | `CommandTrain`, `admit_toggle` and `command_repeats_evdev` in `apps/desktop/src-tauri/src/shortcut_arbitration.rs` | Each call is taken for a press, a repeat or one still open by the gap before it alone. No call toggles twice. A held key toggles once however late its timer runs, and every tap toggles. A press that another route reports within the debounce toggles once, and so does one that evdev reads and the command reports later than that, within the time a desktop takes to run it. No press that the command alone reports is lost |
| `ShortcutPresses` | `Presses` in `apps/desktop/src-tauri/src/gnome_shortcut.rs` | Each press toggles once, however soon after the last it comes, however long it is held and whether or not GNOME delivered it twice, at GNOME's default repeat timing and at a fast keyboard's. Only a chord let go right after its first repeat at the default timing, or one whose first repeat comes later than that timing allows, toggles at most once more, never for as long as it is held |

## Checking them

```bash
VOCO_TLA_TOOLS=~/tla2tools.jar scripts/check-specs.sh
```

`VOCO_TLA_TOOLS` is the path of a `tla2tools.jar` from the
[TLA+ releases](https://github.com/tlaplus/tlaplus/releases), which needs Java
11 or later. The script checks every `.cfg` here against the module it is named
after, `Module.cfg` or `Module.name.cfg`, and fails on the first property a
model violates, with TLC's trace of how it got there. Module names as arguments
check only those. CI's Rust job runs it on every pull request, with TLC 1.7.4
pinned by its hash.

## What a model covers

A model holds the decisions of one state machine: its states, the events it
takes, and what it does with each event in each state. Timers, IPC, the desktop
and the person are its environment, and each model says what it assumes of
them. `ShortcutPresses`, for one, assumes a repeat runs early or late by less
than the margins VOCO allows it, except in its `late` configuration, where a
press's first repeat may come later, and that a new press comes neither at once
after the last call nor while that one is still open, nor, with a repeat delay
as short as an ordinary press, when the last press's first repeat is due: VOCO
takes one there for that repeat. `UpdateInstall` assumes that the renderer reports a
dictation within five seconds of its session's start or not at all.

The models are bounded, a few sessions, checks or key presses and a short
stretch of time, so TLC proves a property for every behaviour within those
bounds and no further. They don't cover the code around the state machine:
that the code takes the transition the model says is for the unit tests beside
each machine. The two shortcut machines have a test that lists every state
against every kind of call.

Change a state machine, its model and its tests together. A property that
no longer holds is a finding: write the cause down before changing the model
to fit the code.
