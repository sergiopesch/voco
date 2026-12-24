# Code map

This page gives one line per file or small group of files, and paths in each
section are relative to that section's directory. The [architecture overview](README.md) explains how
the parts fit together.

The production path is `runtime/speech/` → `speech_stream.rs` →
`dictationStream.ts` → `insertion.rs`.

## Desktop shell: `apps/desktop/src-tauri/src/`

- `lib.rs` — App setup and most Tauri commands: startup order (on Wayland, warming the virtual keyboard and retiring the old `voco-ydotoold.service` link), shortcut routes, `admit_toggle` and its 120 ms debounce, the evdev listener and the CLI checks.
- `main.rs` — Command-line entry point; see [Command line](#command-line).
- `speech_stream.rs` — The speech worker process and the `speech_stream` command: NDJSON requests, deadlines, size limits and restarting a dead idle worker.
- `processor.rs` — Whether the processor has the AVX2, FMA and F16C the speech runtime needs, read once from `/proc/cpuinfo`, and the message that names what's missing.
- `worker_sandbox.rs` — Confines the speech worker before its Python starts: only the variables it reads, close-on-exec descriptors, no-new-privileges and a seccomp filter that refuses network sockets and io_uring.
- `insertion.rs` — Desktop paste and copy: the paste checks, the clipboard transaction, which keyboard sends Shift+Insert (`PasteKeys`: the companion, VOCO's uinput device, Hyprland, VOCO's keyboard in Sway, GNOME's portal or XTEST), the modifier waits and the three failure outcomes.
- `correction.rs` — The fix rule, ported from the research's checked rule: where the words said again belong in the last dictation's text, or why it refuses. Around that rule it puts spelled letters together, leaves small misheard words as typed and fixes a second mistake in the same phrase. Pure; its fixture holds the research harness's decisions.
- `fix.rs` — The record of the last dictation's pasted text, the lean list a fix's recording starts with, and the `fix_text` command, which turns a fix into a report that names no words.
- `fix_field.rs` — The focused field, read and changed over the accessibility bus: the active-window, selection and caret checks, waking the active Chromium window, the caret's path through a page, the units, EditableText first, then selection and one paste, and the read-back.
- `fix_field_tests.rs` — `fix_field.rs` against a scripted accessible app that fails, lies, hangs, types or loses the focus at a chosen call.
- `fix_hearing.rs` — The text a fix's recording is listened to for, each word with the everyday words that sound like it, and the choice among the worker's hearings by what each would change.
- `by_sound.rs` — Where a fix goes by how its words sound, asked only after `correction.rs` refused: beside a typed word, after an opening, where both words are named, or the other of two words that sound the same. Also says when a word heard is more likely the typed one misheard.
- `pronunciations.txt` — How words sound, one letter a phoneme, generated from CMUdict by `scripts/generate-word-sounds.py`, with its notice.
- `same-sounding.txt` — Everyday words that sound the same, generated with it.
- `fix_keys.rs` — A fix in an app that shares no text: asks the field with Shift+Page Up and Ctrl+Insert whether the text before the caret ends with what VOCO pasted, selects the words, pastes over them and reads the text again; words a key replaced meanwhile are put back where the text shows which.
- `fix_keys_tests.rs` — `fix_keys.rs` against a scripted app: editors, password fields and terminals, with typing, a lock or another window at every step, and pastes that come late or never.
- `chord_keys.rs` — The chords `fix_keys.rs` may ask for, as keys and as the companion's names, and one run of them, in pieces no other key can come within, through a keyboard that can say whether a modifier is held.
- `focused_window.rs` — Which window has the keyboard, from the X server, the companion, KWin, Hyprland or Sway, and whether it is a terminal, by the pseudo-terminal its process holds, or another kind VOCO's keys must not ask.
- `selection_owner.rs` — The paste helpers on GNOME Wayland and X11: foreground xclip owners that keep their selection, report each request they answer, and are reaped when replaced.
- `desktop_session.rs` — Retains the originating graphical login and checks its active seat before Wayland paste, and follows its screen lock: logind's `LockedHint` and `Active` and, outside the snap, logind's `Lock` signal, the Xfce, Cinnamon and MATE screensavers on the session bus and the lockers known by their process; bounded logind discovery supports user-manager app launches.
- `locker_processes.rs` — The screen lockers that report to nobody, by the names of their processes, and the look through `/proc` for one that runs in this login.
- `virtual_keyboard.rs` — VOCO's uinput keyboard for Wayland paste keys: one device per process with only Shift, Insert and the keys of `chord_keys.rs`; a paste leaves 12 ms between key events.
- `hyprland_keys.rs` — The keys Hyprland itself sends, a paste's and a fix's chords: `sendshortcut` over its command socket, in its hyprlang or Lua form, and the active window a fix asks about.
- `wayland_clipboard.rs` — The clipboard held and read by VOCO itself where the compositor offers only `ext_data_control_v1`, as KDE Plasma from 6.4, which an earlier wl-clipboard reaches only with a window that takes the focus.
- `wayland_keyboard.rs` — VOCO's keyboard inside Sway, of the virtual keyboard protocol, with the seat's keymap and its own modifiers.
- `kwin_keystate.rs` — The modifiers KWin says are held, from one object of `org_kde_kwin_keystate` and a thread that keeps its last state.
- `wayland_wire.rs` — VOCO's own Wayland client: messages, file passing, the registry and a compositor's errors.
- `x11_keyboard.rs` — X11 paste keys through XTEST on VOCO's own connection to the X server, which also reads the held modifiers, once more just before Insert.
- `pointer_region.rs` — Which part of VOCO's window takes the pointer: one pixel while hidden, and on X11 a region larger than any window while shown, so a window manager's frame never copies an input shape smaller than the window.
- `window_focus.rs` — Presents VOCO's window with the X server's current time on X11, so a window manager gives it the keyboard however long ago the person last clicked in a VOCO window. Hidden and still mapped there, the window gives the keyboard back when it has it: it is unmapped and mapped again with a user time of zero.
- `window_size.rs` — Makes the size VOCO asks for the window's GTK size request on X11, the popover's while it shows and Settings' for a second while its resize settles, so GTK never asks the window manager for an older or smaller size when a move is answered before the resize.
- `config.rs` — Settings file, field-level updates, the My words rules, the copy from the legacy `voice` directory and the update cache.
- `confinement.rs` — Whether VOCO runs as its strict snap, which skips what confinement forbids and leaves updates to the Snap Store; the plug checks through `snapctl`; and the clean exit that ends this run's xclip helpers.
- `text_sharing.rs` — The desktop's accessibility support, which Settings' **Fix text in more apps** turns on and off so that more apps show a fix their text.
- `login_start.rs` — The XDG autostart entry `voco-login.desktop` that starts the packages or the snap at login, kept in step with `startAtLogin` once setup is complete. It also says where the entry starts nothing, in Sway and Hyprland, so Settings and setup give the line to add to their configuration.
- `update_install.rs` — Install update's commands: where it's offered, the download, verification, `pkexec` helper run and restart, reported as `voco:update-install` events.
- `update_download.rs` — Install update's download: release asset addresses, the redirect allowlist, size limits and cancelling, with libsoup.
- `update_verify.rs` — Checks shared with the root helper: the release key's signature, the signed manifest, SHA-256 and package identity.
- `bin/voco-update-helper.rs` — The root helper `pkexec` runs: copies the download out of the user's reach, verifies it again, installs it with APT or DNF and checks the result.
- `crash_recovery.rs` — Text-only crash journal and the Review store.
- `tray.rs` — Tray icon, menu, status line and meter animation.
- `tray_icons.rs` — Writes the state icons and 64 meter frames once, to paths that stay valid for the process lifetime, after removing the ones an earlier VOCO left behind.
- `panel.rs` — GNOME companion bridge on D-Bus (`com.sergiopesch.voco.Panel1`), its shortcut lease and the work it hands the companion through `NextRequest`.
- `panel_setup.rs` — Bounded companion check and setup; a check is reused for 20 seconds, or 2 seconds after a failure.
- `portal.rs` — The thread and main context that hold every GNOME portal request, session and signal for the snap.
- `portal_keys.rs` — The snap's paste keys through GNOME's RemoteDesktop portal: the saved permission, a session per desktop dictation and Shift+Insert.
- `portal_eis.rs` — That session's keyboard connection to GNOME (libei's protocol): the paste keys, and the modifiers GNOME reports down.
- `gnome_shortcut.rs` — The snap's shortcut on GNOME Wayland: keeping VOCO's entry in GNOME's keyboard shortcuts in step with the saved chord, telling its presses from a held chord's repeats, and its paste wait.
- `kde_shortcut.rs` — The dictation and fix shortcuts on KDE Plasma's Wayland session, held by KWin through KGlobalAccel's D-Bus service, and kept in step with System Settings.
- `gnome_custom_shortcut.rs` — VOCO's entry in GNOME's custom keyboard shortcuts for the snap, read and written through GSettings; added or moved only when no GNOME window shortcut or other custom shortcut uses the chord.
- `shortcut_chord.rs` — A shortcut in GNOME's spelling, a GTK accelerator, or as Qt's number for KDE, and back from either.
- `portal_fixture.rs` — Test-only: the portal suite's VOCO, an ignored test that runs the portal code and production paste one command at a time.
- `ibus_shortcut.rs` — Client for the optional IBus engine's private socket (protocol 6).
- `shortcut_arbitration.rs` — Tells confirmed IBus authority apart from an unanswered poll, and guards evdev and X11 toggles; tells a held desktop shortcut's `voco --toggle` repeats from presses (`CommandCalls`), and how long its modifier counts as held.
- `shortcut_readiness.rs` — Shortcut status observations and their text; it never registers or admits a shortcut.
- `hotkey_state.rs` — Physical key state per evdev device for the passive shortcut listener, each preset's chord matched with exactly its own modifiers, and the count of live keyboards that can type it, which shortcut status reports.
- `hotkey_trace.rs` — Opt-in shortcut timing trace, enabled with `VOCO_HOTKEY_TRACE=1`.
- `trigger_socket.rs` — Owner-only trigger socket `voco.sock`, with its `voice.sock` alias, that `voco --toggle` connects to.
- `command_binding.rs` — The note that a desktop binding of `voco --toggle` has reached VOCO, so it stops reporting the shortcut as unreachable where no panel can load.
- `activation.rs` — Owner-only launcher socket `voco-activate.sock`, and the check that a launcher click started VOCO; either presents the window, and neither toggles capture.
- `single_instance.rs` — Process lock that allows one VOCO per user.
- `desktop_notifications.rs` — Notifications that keep their D-Bus sender for the app's lifetime, because GNOME removes notifications whose sender disappears.
- `performance.rs` — Opt-in performance metadata log, enabled with `VOCO_PERFORMANCE_LOG=1`.
- `problem_report.rs` — The address of VOCO's bug form with this installation's version, package and desktop filled in, for Help's Report a problem.
- `process_runner.rs` — Bounded helper processes: timeouts, output limits and reaping.
- `digest_hex.rs` — Lowercase hex for SHA-256 digests.
- `native_capture_commands.rs` — Chooses the recorder: VOCO's own on Wayland, and on X11 where the sound server's sources carry PipeWire's serial, asked once at startup; otherwise the window's. Tauri commands for native capture and for the label of the system's default microphone, callable only from VOCO's main page.
- `native_capture/mod.rs` — Native capture manager: the capture worker, the 5 ms pump, the 5-second drain lease and retained audio.
- `native_capture/pulse.rs` — Rust side of the libpulse shim; libpulse types stay in C. Reads the system's default source, and whether the server's sources carry PipeWire's serial, each on a connection of its own.
- `native_capture/protocol.rs` — Packets and acknowledgements between native capture and the renderer.
- `native_capture/audit.rs` — Opt-in, one-shot capture audit for debugging.
- `native_capture/retained.rs` — Opt-in record of the audio the renderer retained, for the same audit.
- `native_capture/private_bundle.rs` — Writes private audit bundles after capture ends.
- `native_capture/tests.rs` — Native capture unit tests.
- `browser_broker.rs` — Chromium exact-field broker: claims, sessions, appends and receipts. Only a matching receipt proves a field changed.
- `browser_event_delivery.rs` — Delivers browser Start and Stop to the renderer, so a Stop survives a briefly unresponsive renderer without turning into a toggle.
- `browser_protocol.rs` — Bounded, versioned messages shared by the broker and the native host.
- `browser_socket.rs` — Same-user transport under `$XDG_RUNTIME_DIR/voco-browser/`, and the `SO_PEERCRED` peer check that the trigger, activation and IBus sockets share.
- `bin/voco-browser-host.rs` — Chromium native messaging host that relays framed messages between the extension and VOCO.

## Renderer: `apps/desktop/src/`

### Top level

- `App.tsx` — Root component: startup, window surfaces, update checks and runtime diagnostics.
- `main.tsx` — Renderer entry point.
- `store/useStore.ts` — Zustand store for app state and the current surface.
- `types/index.ts` — Shared renderer types.
- `styles.css` — Base styles and window surfaces.
- `preferences.css` — Settings window layout.
- `motion.css` — Shared motion styles.
- `english-spelling.css` — The spelling cards, the sample sentence and the popover's note for earlier setups.
- `my-words.css` — Setup's words step and progress marks, Say it, what VOCO heard, and the My words list with its taught versions.
- `vite-env.d.ts` — Vite type references.

### Components: `components/`

- `ControlPanel.tsx` — Settings window with the Settings, Microphone, My words, Shortcut, Updates and Help sections.
- `ControlPanel.test.tsx` — Settings guidance and controls.
- `UpdateInstall.tsx`, `updateInstall.css` — Install update's button and its window: steps, download progress, Cancel, and a failure's reason with Try again.
- `UpdateInstall.test.tsx` — What the window offers at each stage.
- `recordedShortcuts.json` — Key presses, the shortcut **Record keys** makes of each and whether Rust accepts it; `ControlPanel.test.tsx` and `lib.rs` both check it.
- `EnglishSpellingChoice.tsx` — Setup's spelling question, the Settings spelling cards and the popover note that earlier setups see until they choose.
- `MyWords.tsx` — The My words page: adding and removing entries, Say it for each, and the versions VOCO learned.
- `SetupWords.tsx` — Setup's words step: the account's name, Say it, and any other words the person adds.
- `WordCheck.tsx` — Say it's button and what VOCO heard, with Teach VOCO, and the taught versions under an entry.
- `Onboarding.tsx` — First-run voice test, after the spelling question, and desktop setup check. Its text stays in the window.
- `Onboarding.test.tsx` — Onboarding states.
- `CrashReview.tsx` — Review window: copy or discard interrupted dictations.
- `crashReview.css` — Review styles.
- `ConfigRecoveryPanel.tsx` — Shown when the settings file can't be read: Retry, Open and Reset.
- `ConfigRecoveryPanel.test.tsx` — Recovery panel actions.
- `PanelSetup.tsx` — GNOME companion status and setup button.
- `TextSharing.tsx` — Settings' switches for fixing text: **Fix text in more apps** and **Fix text with the clipboard**.
- `StartByHand.tsx` — The line that starts VOCO at sign-in from Sway's or Hyprland's configuration, for setup and Settings.
- `PortalSetup.tsx` — The snap's GNOME permissions in setup, Help and the shortcut page: Allow typing, then Add and the shortcut, such as Add Super+X.
- `NativeMicrophoneSettings.tsx` — Microphone list for native capture.
- `NativeMicrophoneSettings.test.tsx` — The system default shown while nothing is chosen, and a chosen microphone.
- `DeviceSelect.tsx` — Accessible device picker.
- `VoiceSignal.tsx` — Level display for the microphone signal.
- `StatusMark.tsx` — Status glyph.
- `Tooltip.tsx` — Tooltip.
- `SettingsIcon.tsx` — Settings navigation icons.

### Hooks: `hooks/`

- `useDictation.ts` — Recording lifecycle: capture, the dictation stream, Stop, crash journal and notifications.
- `useDictation.desktopLifecycle.test.ts` — Start, Stop and cancel against a delayed paste.
- `useDictation.desktopTail.test.ts` — Stop tail accounting with deterministic capture and worker IPC.
- `useGlobalShortcut.ts` — Receives toggles and browser triggers from Rust and reports renderer readiness.
- `useFixText.ts` — The fix shortcut: ends a running dictation, listens for the words said again, asks Rust to fix them and notifies.
- `useFixText.test.ts` — How a fix's recording ends: heard, failed or never started.
- `useWordCheck.ts` — One Say it check: starts it, ends it when the person stops speaking, and returns what VOCO heard.
- `useNativeCaptureSettings.ts` — Native microphone list and selection.
- `useGlassPointer.ts` — Pointer highlight on buttons.
- `useGlassPointer.test.ts` — Pointer highlight.

### Library: `lib/`

- `englishSpelling.ts` — The two spellings' labels, flags, examples and sample sentences; `test_spelling.py` checks that the converter turns each into the other.
- `myWords.ts` — The My words rules, the taught versions of each entry, and `judgeCheck`, what a Say it check heard and what to teach.
- `myWords.test.ts` — The list rules, checks and taught versions.
- `everydayWords.ts` — Loads `everyday-words.txt`, the everyday words Say it warns about, in its own chunk.
- `everyday-words.txt` — Everyday English words, generated from 12dicts 2020.12.07 by `scripts/generate-everyday-words.py`, with their notices.
- `dictationStream.ts` — `DictationStream`: 100 ms packets, one request at a time, append-only results, paste outcomes and Stop retries.
- `dictationStream.test.ts` — Append-only results, backlog limit and delivery outcomes.
- `dictationStream.startup.test.ts` — Importing the module leaves model warmup to Rust.
- `dictationRecording.ts` — Start and Stop for one recording: delivery callbacks, the Stop copy and notifications.
- `dictationRecording.test.ts` — Start and Stop ordering and cleanup.
- `desktopCaptureTail.ts` — `DictationStreamInput`, the recording sample cap, the Stop tail and capture teardown.
- `audioCaptureBuffer.ts` — In-memory audio for the current recording; `collectAudioSamplesRange` is its only reader.
- `audioCaptureBuffer.test.ts` — Buffer bounds and ranges.
- `audioCaptureFlush.ts` — AudioWorklet flush acknowledgement with an 80 ms timeout.
- `audioCaptureFlush.test.ts` — Flush acknowledgement.
- `captureHealth.ts` — WebKit capture liveness: ended track, 3-second system mute and 5-second sample gap.
- `captureHealth.test.ts` — Capture liveness.
- `captureDescriptor.ts` — Capture backend selection and the retained audio format.
- `captureDescriptor.test.ts` — Retained audio format.
- `audioInput.ts` — Opens the WebKit microphone stream at 44.1 kHz and picks the device: the chosen one, or the system's default by its label. The only code that stops a microphone stream, and never within 250 ms of its start.
- `audioInput.test.ts` — The system's default microphone by its label, the snap's microphone access, the first opening that names WebKit's devices, and no stop within 250 ms of a start.
- `audioLevel.ts` — Level meter values for every capture path, shown in the window, the tray and the companion.
- `nativeCapture.ts` — Renderer side of native capture: sources, packets and acknowledgements.
- `nativeCapture.test.ts` — Native capture protocol and ownership.
- `nativeCaptureSettings.ts` — Native capture availability and source selection commands.
- `nativeCaptureSettings.test.ts` — `defaultSourceStep`: each start with none chosen reads the system's default again.
- `nativeCaptureAudit.ts` — Renderer half of the opt-in capture audit.
- `nativeCaptureAudit.test.ts` — Audit records.
- `browserStreamDelivery.ts` — Chromium exact-field delivery; a missing receipt is never retried.
- `browserStreamDelivery.test.ts` — Browser delivery and Stop.
- `crashRecovery.ts` — `CrashJournal` and the Review commands.
- `crashRecovery.test.ts` — Journal updates and failures.
- `dictationRecovery.ts` — The 600-second recording limit, the capture sample limit and error text helpers.
- `dictationRecovery.test.ts` — Recovery helpers.
- `dictationSession.ts` — Session state machine and a queued Stop.
- `dictationSession.test.ts` — Session state machine.
- `dictationTrigger.ts` — Rules for which triggers may start or stop a recording.
- `dictationTrigger.test.ts` — Browser trigger rules.
- `dictationPresentation.ts` — Status labels and desktop setup state.
- `dictationPresentation.test.ts` — Status labels.
- `activityMode.ts` — Whether dictation is active and whether a toggle is allowed.
- `activityMode.test.ts` — Activity rules.
- `primedStream.ts` — Closes a microphone stream opened ahead of a start that no start took.
- `primedStream.test.ts` — The stream closes when idle, and is left to a start in flight.
- `shortcutPresentation.ts` — Shortcut and microphone labels, and time limits for diagnostics requests.
- `shortcutPresentation.test.ts` — Presentation helpers.
- `microphoneRefresh.ts` — Orders device list refreshes against explicit access requests.
- `microphoneRefresh.test.ts` — Refresh ordering.
- `configSnapshot.ts` — When to apply a settings snapshot from Rust.
- `configSnapshot.test.ts` — Snapshot rules.
- `updates.ts` — GitHub release check, version comparison and the update cache.
- `updates.test.ts` — Versions and channel selection.
- `updateCheckCoordinator.ts` — Runs update checks, keeps only the latest request's result and notifies about a new release.
- `updateCheckCoordinator.test.ts` — Coordinator behaviour.
- `updateInstall.ts` — Install update's stages, steps and progress from Rust's events, and its command wrappers.
- `updateInstall.test.ts` — Stages, progress and where a failure stopped.
- `windowRemap.ts` — Shows interactive windows on Wayland without treating the remap as a blur.
- `windowRemap.test.ts` — Window remap.
- `popoverPlacement.ts` — Places the popover inside the work area, centred, because the tray never reports where its icon is.
- `popoverPlacement.test.ts` — Placement.
- `animationFrameLease.ts` — Shared animation-frame scheduling.
- `animationFrameLease.test.ts` — Frame scheduling.
- `tauri.ts` — Typed wrappers for Tauri commands.

### Tests: `__tests__/`

- `audioInput.test.ts` — Microphone device selection.
- `audioLevel.test.ts` — Companion level updates.
- `globalShortcutReadiness.test.ts` — Shortcut readiness handshake.
- `nativeIpcCsp.test.ts` — The content security policy allows Tauri's native IPC.
- `store.test.ts` — Store behaviour.
- `windowSurfacePermissions.test.ts` — Window capabilities grant only the window commands VOCO uses.

## Desktop build and resources: `apps/desktop/`

- `package.json` — Workspace scripts: `dev`, `dev:frontend`, `build`, `build:frontend`, `check`, `lint` and `test`.
- `index.html`, `vite.config.ts`, `tsconfig.json`, `eslint.config.js` — Renderer build and lint configuration.
- `public/audio-processor.js` — AudioWorklet that captures WebKit audio where the window records and confirms each flush.
- `public/tray/*.png` — Tray state icons.
- `public/flags/` — The British and American flags, drawn from their official proportions.
- `public/icons/`, `public/textures/`, `public/favicon.png` — Interface icons and textures, with their licences.
- `tests/brand-motion.html`, `tests/brand-motion.tsx` — Isolated presentation fixture for the motion test.
- `src-tauri/Cargo.toml`, `src-tauri/Cargo.lock` — Rust dependencies. `native-capture` is the default feature, and `[patch.crates-io]` points glib, global-hotkey and tray-icon at `vendor/`.
- `src-tauri/build.rs` — Compiles the libpulse shim when `native-capture` is on.
- `src-tauri/native/native_capture_pulse.c`, `.h` — C shim that owns the libpulse record stream.
- `src-tauri/tauri.conf.json` — Window, bundle and content security policy settings.
- `src-tauri/capabilities/default.json` — Tauri permissions for the main window.
- `src-tauri/resources/voco_ibus_engine.py` — The IBus engine that takes the dictation shortcut.
- `src-tauri/resources/voco_ibus_protocol.py` — The engine's private socket protocol.
- `src-tauri/resources/voco_ibus_engine_test.py`, `voco_ibus_protocol_test.py` — Engine and protocol tests.
- `src-tauri/resources/voco_gnome_panel.py` — Companion check and setup through GNOME Shell's D-Bus API.
- `src-tauri/tests/glib_variant_iter.rs` — Regression test for the glib variant iterator fix.
- `src-tauri/tests/desktop_notifications/mod.rs` — Notification tests on a private bus.
- `src-tauri/examples/browser_broker_fixture.rs` — Test-only broker driver, never packaged.
- `src-tauri/icons/*` — Application icons.

## Speech worker: `runtime/speech/`

- `stream_worker.py` — Worker entry point; keeps native library output away from the JSON protocol.
- `worker_main.py` — Protocol loop: ready line, request size limit, default thread count and request dispatch.
- `streaming.py` — Streaming session: sample-rate checks, silence gate, frame batching and the opt-in timing log.
- `spelling.py` — British or American spelling for the whole hypothesis; a push returns only text that can't change.
- `mywords.py` — My words: the list rules, the phrases the recognizer boosts, and each listed occurrence written as listed, append-only.
- `spelling-varcon.tsv` — The spelling table, generated from VarCon 2020.12.07 by `scripts/generate-spelling-table.py`, with VarCon's notices.
- `adapters.py` — Loads the native library and the model, checks the model's SHA-256, and starts a stream with My words' phrases through the C API's options.
- `nemo_bridge.cpp` — C++ bridge between the worker and NeMo-Speech.cpp.
- `fix_graph.py` — What a person may say to fix one text, as a graph of the recognizer's tokens with costs.
- `fix_search.cpp` — `libvoco_fix.so`: a fix's stream, which keeps the encoder's output and beam-searches it over that graph.
- `fix_search.py` — Loads `libvoco_fix.so` at the first fix, starts a fix's stream and reads its hearings.
- `MODEL-IDENTITY.json` — Model source, revision, hash and CPU requirement, and the NVIDIA GGUF and tokenizer the model is built from.
- `NATIVE-BUILD.json` — Build receipt for the pinned native library.
- `test_cpu_threads.py` — Default thread count.
- `test_diagnostics.py` — Protocol framing, diagnostics and private metrics logs.
- `test_model_identity.py` — The model integrity check, the worker's native revision and the NVIDIA notice match the pinned identity files, the NVIDIA GGUF and the tokenizer included.
- `test_mywords.py` — Listed spellings, the list rules, and pushes that only ever extend.
- `test_spelling.py` — The table and its notices, conversion rules, append-only streaming and the benchmark replay.
- `test_streaming.py` — Silence gate accounting and log privacy.
- `test_timing.py` — Timing instrumentation keeps sample order and transcripts.
- `test_worker_audio.py` — A push's samples from base64 float32 and from a JSON list, bit for bit, and malformed audio rejected.
- `test_worker_protocol.py` — Protocol and lifecycle checks against the real model.
- `test_fix_graph.py` — Which phrases the graph holds, and what each costs.
- `test_worker_fix.py` — A fix's session in the protocol loop, content-free diagnostics, and the search on the real model where it is provisioned.
- `test_worker_mywords.py` — Each session's My words in the protocol loop: the boosted phrases, listed spellings and content-free diagnostics.
- `test_worker_spelling.py` — Each session's spelling in the protocol loop, and a missing table failing startup.

## Native runtime and notices: `runtime/`

- `native/build.py` — Builds the pinned, patched NeMo-Speech.cpp libraries and the bridge.
- `native/build_fix.py` — Builds `libvoco_fix.so` against the libraries in `runtime/speech/`, from the headers of the commits they were built from.
- `native/README.md` — [Native runtime guide](../../runtime/native/README.md): what ships, the patches and how to rebuild.
- `native/first-chunk.patch`, `native/thread-pool.patch` — Patches applied to the pinned upstream source.
- `notices/*` — Licences and notices for the model, ggml and third-party code.

## GNOME companion: `integrations/gnome/`

- `voco-panel@sergiopesch.com/extension.js` — Entry point: creates the companion on enable and destroys it on disable.
- `voco-panel@sergiopesch.com/companion.js` — The D-Bus client: attaches to VOCO, polls its state and answers its requests.
- `voco-panel@sergiopesch.com/indicator.js` — Panel pill, meter and menu.
- `voco-panel@sergiopesch.com/paster.js` — Types Shift+Insert through the Shell's virtual keyboard.
- `voco-panel@sergiopesch.com/shortcut.js` — Grabs the dictation chord while VOCO keeps reserving it.
- `voco-panel@sergiopesch.com/version.js` — The running Shell's major version.
- `voco-panel@sergiopesch.com/model.js` — Presentation model shared with the Node tests.
- `voco-panel@sergiopesch.com/metadata.json` — Extension metadata for GNOME Shell 46, 48, 50 and 51.
- `voco-panel@sergiopesch.com/stylesheet.css` — Pill and meter styles.
- `voco-panel@sergiopesch.com/voco-symbol.png` — Microphone symbol.
- `package.json` — Marks the directory as ES modules for the tests.
- `README.md` — [Companion guide](../../integrations/gnome/README.md).

## Chromium extension: `integrations/chromium/`

- `manifest.json` — Manifest V3 extension "VOCO Exact Field".
- `background.js` — Toolbar action, per-tab enablement and the native messaging port.
- `content.js` — Field eligibility, `Alt+Shift+V`, appends and receipts.
- `README.md` — [Extension guide](../../integrations/chromium/README.md).

## Packaging: `packaging/`

- `udev/70-voco-uinput.rules` — The `uaccess` rule that gives the user of the active local session access to `/dev/uinput`.
- `udev/voco-uinput.conf` — Loads the `uinput` module at boot, from `/usr/lib/modules-load.d/`.
- `ibus/voco.xml`, `ibus/voco-ibus-engine` — IBus component and engine launcher.
- `chromium/com.voco.exact_field.json` — Native messaging host manifest.
- `tauri/VOCO.desktop`, `tauri/com.sergiopesch.voco.metainfo.xml` — Desktop entry and AppStream metadata.
- `debian/postinst.py.in` — The Debian package's only maintainer action: repairs group-writable VOCO directories to 0755 and applies the `/dev/uinput` rule.
- `rpm/voco.spec.in` — The Fedora RPM's spec template: the Fedora requirements, no build stages, and the payload and dependency-generator settings.
- `rpm/post.sh` — The RPM's only scriptlet: applies the `/dev/uinput` rule, as the Debian `postinst` does.
- `polkit/com.sergiopesch.voco.update.policy` — The polkit action that lets `pkexec` run only `voco-update-helper`, always with an administrator's password.
- `snap/snapcraft.yaml.in` — The strict snap's recipe template: `core24`, the GNOME extension, VOCO's plugs and the panel slot, and the parts that put Ubuntu's Python, NumPy, SentencePiece, xclip and notify-send in private folders.
- `snap/wrappers/python3`, `snap/wrappers/run-helper` — Run the worker's Python and the helpers from those folders, with their libraries.
- `snap/schemas/voco-gnome-custom-shortcut.gschema.xml` — GNOME's custom-shortcut schema, with the same IDs, paths and types, which the snap's runtime lacks.
- `published-release.json` — The version the README installs.
- `release-key.gpg` — The release signing key that `update_verify.rs` builds in for Install update.

## Scripts: `scripts/`

### Build and packaging

- `setup.sh` — Prepares a development checkout; `--install` builds, packages and installs the complete Debian package.
- `build-desktop.sh` — Builds the renderer, the browser host and the base Debian bundle.
- `package-nvidia.py` — Turns the base package into the complete one: speech runtime, notices, documentation and the maintainer script. With `--rpm` and `--snap`, it also builds the Fedora RPM and the strict snap from the same staged tree.
- `rpm_package.py` — Renders the RPM spec for the staged tree and runs rpmbuild, and holds the RPM checks: scriptlets, folder ownership, requirements, and file and dependency parity with the Debian package.
- `snap_package.py` — Copies the staged tree's snap payload, renders the snap recipe with the store listing from the metainfo and runs snapcraft, and holds the snap checks: the recipe's reviewed lines, the built metadata, the wrappers, library resolution and file parity with the Debian package.
- `package-gnome-panel.py` — Builds a reproducible companion zip.
- `provision-ci-speech.sh` — Copies the speech payload of a checksum-pinned published package into `runtime/speech/` for CI, and builds the fix search beside it.
- `check-privacy.sh` and `privacy/` — Run a release build in a pinned container, offline and online, trace its network calls and DNS, and judge them (`privacy/analyze.py`, tested by `test-check-privacy.py`).
- `stage-speech-worker.py` — Copies the speech worker as packages ship it, from `package-nvidia.py`'s list, so CI runs the worker protocol test from that copy alone.
- `graft-model-tokenizer.py` — Adds NVIDIA's SentencePiece tokenizer to NVIDIA's GGUF, giving the pinned model; `provision-ci-speech.sh` runs it.
- `generate-spelling-table.py` — Generates, or with `--check` verifies, `runtime/speech/spelling-varcon.tsv` from the pinned VarCon file.
- `generate-word-sounds.py` — Generates, or with `--check` verifies, `pronunciations.txt` and `same-sounding.txt` from the pinned CMUdict.
- `generate-everyday-words.py` — Generates, or with `--check` verifies, `apps/desktop/src/lib/everyday-words.txt` from the pinned 12dicts files.
- `debian_maintainer.py` — Generates and checks the maintainer script.
- `sync-installer-ui.py`, `lib/install-ui.sh`, `lib/install-apt-ui.py`, `lib/install-brand.json` — Installer interface sources, and the script that embeds them and the install steps in `install`.
- `lib/install-common.sh` — Install steps that `setup.sh --install` sources and `sync-installer-ui.py` embeds in `install`: package manager detection, the glibc and processor check, the APT and DNF installs and their checks, and the desktop input check. `test-install-common.sh` tests them.
- `lib/test-speech-runtime.sh` — Speech runtime setup for disposable test desktops.
- `lib/browser-app-sandbox.sh` — The private desktop the two Chromium application launchers share.
- `lib/test-sandbox.sh` — `voco_bwrap`, the Bubblewrap namespace the CI desktop suites run in.
- `lib/uinput-bridge.sh` — Starts and stops the uinput bridge for disposable test desktops.

### Checks

- `test-unit.sh` — `npm test`: fast checks that need no microphone, speech model or desktop session.
- `check-devops.sh`, `check-shell-syntax.sh`, `check-version-consistency.mjs` — Repository, shell and version checks.
- `check-specs.sh` — Model-checks the TLA+ specifications in `specs/tla` with TLC, given `VOCO_TLA_TOOLS`.
- `verify-deb-package.sh`, `verify-speech-payload.py` — Package contents.
- `verify-rpm-package.sh` — The RPM's contents and policy; given the Debian package, it also proves that both carry the same files and dependencies.
- `verify-snap-package.sh` — The snap's metadata, wrappers, libraries and speech payload, and that it carries the Debian package's files except those strict confinement can't use.
- `distro-dependencies.py` — Prints the packages' dependencies by Debian or Fedora names, for CI's Debian 13 and Fedora 44 runtime jobs.
- `verify-speech-engine.py` — Checks that shipping source and dependency metadata don't reference the retired Whisper recognizer.
- `verify-glib-backport.py`, `verify-shortcut-backport.py`, `verify-tray-backport.py` — Vendored crate provenance and resolution.
- `verify-native-capture-audit.py` — Checks a capture audit bundle.

### Release

- `assemble-release.sh` — Builds the Debian package and the RPM, verifies them and signs one release from a signed tag on the maintainer's Linux computer; with `VOCO_RELEASE_SNAP=1` it also builds and verifies the snap. It uploads nothing.
- `sign-release-checksums.sh` — Detached, armored signatures for checksum lists, on the maintainer's computer.
- `verify-release.sh` — Offline checksum and signature verification.
- `test-verify-release.sh` — Signs and verifies with a throwaway key.
- `rehearse-release.sh`, `render-release-body.sh` — Local release checks, and the GitHub release notes.

### Speech evaluation

- `test-speech-baseline.mjs` — Accuracy and continuity gate on the public corpus.
- `evaluate-dictation-worker.py` — Replays the public fixtures through the worker with chosen settings; `--words` sends a My words list and taught versions with every start (tested by `test-evaluate-dictation-worker.py`).
- `check-speech.sh` and `speech-check-summary.mjs` — One command for the speech evidence: the gate, word error rate and latency unpaced and in real time, and My words in six conditions from `tests/fixtures/mywords/benchmark.json`, judged by the [My words gates](../../.claude/rules/speech.md#my-words) against its pinned bar, optionally beside another commit's worker (`--against`). The summary is tested by `speech-check-summary.test.mjs`.
- `speech-score.mjs`, `speech-integrity.mjs`, `score-dictation-worker.mjs` — Word error rate and integrity scoring.
- `dictation-quality.mjs`, `dictation-quality-cli.mjs`, `comparative-dictation.mjs` — Extra quality metrics and comparisons.
- `test-speech-continuity.mjs`, `audio_continuity.py` — Continuity checks for lost audio.
- `browser-long-accuracy.mjs`, `browser-capture-lifecycle.mjs` — Long-recording helpers for the browser tests.
- `speech_worker.py` — Bounded JSON framing for evaluation workers.
- `typesafe-evaluate.py` — Research tooling; see the [evaluation protocol](../testing/typesafe-evaluation.md).
- `*.test.mjs` next to these files — Their unit tests.

### Reports

- `report-performance.py`, `report-speech-performance.py`, `report-dictation-quality-events.py`, `report-typesafe-evaluation.py`, `report-linux-runtime.sh` — Summaries of the opt-in logs and runtime state.

### Desktop and integration tests

- `test-private-ibus-engine-hosted.sh` — Entry point for the private desktop suites in CI.
- `test-private-ibus-engine.py`, `test-private-ibus-engine.sh` — IBus engine on a headless IBus daemon.
- `test-gnome-panel.py`, `test-gnome-panel.sh`, `test-panel-model.mjs`, `test-panel-setup.py` — GNOME companion.
- `test-gnome-panel-container.sh` — The companion suite on a GNOME Shell no hosted runner ships, in a digest-pinned Fedora image under rootless Podman.
- `test-gnome-portals.py`, `test-gnome-portals.sh` — The snap's typing through GNOME 50's portal and its shortcut through GNOME's keyboard shortcuts.
- `test-application-delivery.py`, `test-application-delivery.sh` — Paste into real applications on a private desktop.
- `test-browser-delivery.mjs`, `test-browser-full-app.mjs`, `test-browser-full-app.sh`, `test-browser-toolbar-app.mjs`, `test-browser-toolbar-app.sh`, `test-browser-toolbar-action.py`, `browser-app-harness.mjs` — Chromium paste, exact field and toolbar.
- `test-chromium-exact-field.mjs`, `chromium-background.test.cjs`, `chromium-content-lifecycle.test.cjs` — Extension scripts.
- `test-native-desktop.py`, `test-native-desktop.sh`, `test-native-full-app.py`, `test-native-atspi.py`, `test-native-recovery-controls.py` — GTK and WebKit fields in a private X11 session.
- `test-native-wayland.py`, `test-native-wayland.sh` — Wayland toolkit and lifecycle checks.
- `test-fix-text-terminals.py` — What a fix by keys does to terminals and the shells and editors in them, as VOCO knows them and passed off as an unknown app.
- `test-fix-text.py`, `test-fix-text-native.py`, `test-fix-text-browsers.py`, `fix_text_session.py` — One checked fix in real fields of GTK, Qt, KDE, LibreOffice and browsers, in private headless sessions, and the session, keyboard, clipboard and reading the three share.
- `test-text-sharing.sh` — Settings' **Fix text in more apps** switch against a private session's own accessibility service.
- `test-fix-gnome.py`, `test-fix-login.sh`, `evaluate-fix-speech.py` — Fixing by voice whole through the companion or a compositor, privately or in the login of a throwaway machine, and how fixes are heard and placed on synthetic speech, with and without the search.
- `test-sway-keyboard.sh` — VOCO's keyboard in a real headless Sway: Super held on another keyboard, and Shift+Insert received under Shift alone. CI's Rust job runs it.
- `test-native-gnome.py`, `test-native-gnome.sh`, `test_native_crash_review.py`, `test_native_cursor_capture.py`, `test_native_onboarding_capture.py` — The packaged app in a private GNOME session.
- `native_tray_app.py` — The tray app helpers the GNOME, KDE and Wayland suites share: readiness, the registered tray item and its menu.
- `test-native-kde.py`, `test-native-kde.sh`, `test-native-kde-identity.py` — KWin and Plasma in a private session.
- `test-native-capture-callbacks.py`, `test-native-capture-pulse-latency.py`, `native-capture-lifecycle.test.c`, `test-native-capture-renderer.mjs`, `test_verify_native_capture_audit.py` — Native capture.
- `test-dictation-renderer.mjs`, `test-microphone-app-renderer.mjs`, `test-english-spelling-renderer.mjs`, `test-my-words-renderer.mjs`, `test-setup-words-renderer.mjs`, `test-update-checks-renderer.mjs`, `renderer-fixture.mjs`, `test-brand-motion.mjs`, `audio-worklet-capture.test.mjs` — Renderer and AudioWorklet.
- `test-speech-package.py`, `test-speech-worker.py`, `test-audio-continuity.py` — Speech packaging and worker pipes.
- `test-rpm-package.py` — The RPM's file list, spec, header policy and parity checks; with rpmbuild installed, a real build.
- `test-snap-package.py` — The snap's payload, store listing, recipe and build command, and each of its checks against deliberate mistakes.
- `test-snap-dbus-probe.py` — What a strict snap's `dbus` slot allows, with the probe snap in `fixtures/snap-dbus-probe`: an unconfined caller's pending call answered, the snap's own calls to it refused.
- `test-model-tokenizer.py` — The tokenizer graft adds one metadata entry, keeps every tensor byte, fetches one bounded range and replaces a model only with the pinned result.
- `test-install-apt.py`, `test-install-common.sh`, `test-install-journey.py`, `test-install-launch.py`, `test-install-performance.py`, `test-install-presentation.py` — Installer.
- `test-install-update-app.sh`, `test-install-update-app.py` — Install update in the real app, from a build one version below a published release to that release, on a disposable machine.
- `test-glib-variant.py`, `test-debian-maintainer.py`, `test-check-shell-syntax.py`, `test-report-dictation-quality-events.py`, `test-report-performance.py`, `test-report-speech-timing.py`, `test-typesafe-evaluation.py` — Other checks.
- `fixtures/*` — Test-only helpers: synthetic fields, probe extensions, a `wl-copy` and an input-state relay through the private Shell probe, the [uinput bridge](../testing/README.md#the-uinput-bridge) that replays VOCO's virtual keyboard on a private Xvfb, a stand-in for `/dev/uinput` where the machine has none (`uinput-shim.c`), a scripted recognizer (`scripted-worker.py`), a fake logind whose session the full-application suite locks, asks to lock and takes out of the foreground, and a stand-in for the Xfce screensaver that it activates. None is installed.

### Brand

- `generate-icons.py`, `generate-brand-banner.py`, `prepare-brand-masters.py` — Icons, the README banner and brand masters.
- `generate-installer-art.py` — Draws the installer's microphone from the brand symbol into `lib/install-brand.json`: an indexed image and three mosaics; `--check` verifies them.

## Test fixtures: `tests/`

- `fixtures/speech/*` — Public development speech corpus; see its [README](../../tests/fixtures/speech/README.md).
- `fixtures/speech/adversarial/*` — Held-out speakers; see its [README](../../tests/fixtures/speech/adversarial/README.md).
- `fixtures/installer/*` — Installer test fixtures.
- `fixtures/mywords/entries.json`, `fixtures/mywords/benchmark.json` — The My words rules' shared cases, which `config.rs`, `mywords.py` and `myWords.ts` each run, and the pinned My words benchmark `check-speech.sh` judges.
- `fixtures/typesafe/calibration.json` — Synthetic calibration cases for the evaluation tooling.

## Vendored code: `vendor/`

- `glib/`, `global-hotkey/`, `tray-icon/` — Patched crates, each with a `VOCO-PATCH.md`; see [Security](../security/README.md#dependency-policy).
- `provenance/`, `README.md`, `THIRD-PARTY-NOTICES.txt` — Provenance and notices.

## Brand assets: `assets/`

- `voco-logo.png` — Square primary logo, the source of the larger app icons.
- `voco-symbol.png` — Simplified symbol, the source of icons up to 64 px.
- `voco-symbol-ui.png` — 128 px symbol that the window and the GNOME companion show.
- `voco-readme-banner.svg` — README banner, written by `scripts/generate-brand-banner.py`.
- `brand-sources/*` — Source images for the logo, the symbol and the two window textures, with notes on the textures. [Branding](../branding.md) covers their use.

## Specifications: `specs/`

- `tla/README.md` — What each TLA+ model covers, what it assumes, and how to check it.
- `tla/DictationSession.tla` — One recording at a time: start, queued Stop, cancel and their completions.
- `tla/NativeCapture.tla` — The renderer's native capture session: polling, Stop, cancel and interruptions.
- `tla/UpdateCheck.tla` — Update checks that overlap or outlive their channel.
- `tla/UpdateInstall.tla` — Install update's stages and the recognition sessions they exclude.
- `tla/CommandCalls.tla` — The `voco --toggle` calls of a held or tapped desktop shortcut.
- `tla/ShortcutPresses.tla` — The `Toggle` calls of the snap's GNOME shortcut, at GNOME's repeat timing.
- `tla/*.cfg` — The bounded model TLC checks for the module each is named after.

## Repository root

- `README.md`, `AGENTS.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `LICENSE` — Overview, agent and contributor guides, security policy, code of conduct and licence.
- `CLAUDE.md`, `docs/guide/CLAUDE.md` — Import the `AGENTS.md` beside them, for Claude Code.
- `.claude/rules/*.md` — The rules of each area, listed in `AGENTS.md`; the paths at the top of each say which files it covers.
- `.claude/skills/verify/SKILL.md` — How to prove a change to each area in the running app, what it needs and how long it takes; `/verify` in Claude Code.
- `.claude/commands/*.md` — The issue routines, `/triage` and `/fix-issue`.
- `REVIEW.md` — What a review of a pull request reports, and what it leaves to CI.
- `install` — Guided installer for the signed release: the Debian package with APT, or the RPM with DNF.
- `KEYS` — Release signing key.
- `package.json` — Root npm scripts, including `npm test`, `test:ibus`, `test:speech-baseline`, `verify:security` and `verify:devops`.
- `package-lock.json`, `.nvmrc` — Pinned npm dependencies, and Node 24.
- `.editorconfig`, `.gitattributes`, `.gitignore` — Editor settings, LF line endings with byte-exact vendored files and notices, and ignored paths.
- `.github/workflows/ci.yml` — CI on pull requests and pushes to the default branch.
- `.github/dependabot.yml` — Weekly Cargo, npm and GitHub Actions updates, holding x11rb at the version global-hotkey builds.
- `.github/CODEOWNERS`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/ISSUE_TEMPLATE/*` — Review owner, pull request template and issue forms.
- `docs/` — Documentation; the [index](../README.md) lists every guide.

## Command line

`voco` with no arguments starts VOCO, or presents the running instance. If it
can't take its single-instance lock or reach the running instance, it prints
"VOCO could not start: …", shows a notification and exits 1.

| Option | Behaviour | Exit status |
| --- | --- | --- |
| `--toggle` | Asks the VOCO running in this session to start or stop. It doesn't launch VOCO, change focus or confirm the recording state. | 1 if VOCO's socket can't be reached |
| `--fix` | Asks the VOCO running in this session to fix its last dictation by voice, as the fix shortcut does. | 1 if VOCO's fix socket can't be reached |
| `--check-desktop-input` | Checks the paste prerequisites: the clipboard helper, plus an X server that takes XTEST keys on X11 or access to `/dev/uinput` on Wayland. In the snap on GNOME Wayland, it passes when the running VOCO says the companion asks it for work or GNOME has let VOCO type; on other Wayland desktops the snap can't type. It doesn't launch VOCO, create a keyboard or send keys. | 1 on failure |
| `--check-panel` | Checks the GNOME companion without changing settings. | 2 unless the companion is active, the desktop isn't GNOME, GNOME isn't 46, 48, 50 or 51, or, in the snap, it is optional; 1 on error |
| `--setup-panel` | Enables the packaged GNOME companion for this user, on GNOME 46, 48, 50 or 51. It may need a sign-out and never restarts Shell. | As for `--check-panel` |
| `--version` | Prints `VOCO` and the version. | 0 |
| `--help`, `-h` | Prints usage. | 0 |

Any other argument prints "Unknown arguments. Run voco --help for usage." and
exits 2.
