# Architecture

VOCO is a Linux desktop app for local English dictation. You press a shortcut,
speak, and VOCO pastes your words into the app that has keyboard focus while
you talk. Recognition runs on the CPU with NVIDIA Nemotron Speech Streaming
0.6B. Audio and text stay on the computer. Update checks read GitHub's
releases API, and only **Install update**, which you choose, downloads a
release.

The [code map](code-map.md) lists every source file.
[Platform support](../platform/README.md) covers desktops and helper programs,
and [Security](../security/README.md) covers trust boundaries and data handling.

## Components

| Component | Location | Role |
| --- | --- | --- |
| Desktop shell | `apps/desktop/src-tauri/src/` | Rust on Tauri 2. Native capture, shortcuts, tray, sockets, paste, configuration, crash journal and the speech worker process. |
| Renderer | `apps/desktop/src/` | React and TypeScript in WebKitGTK. Window, onboarding, settings, recording orchestration and the window's own capture. |
| Speech worker | `runtime/speech/` | Python process with a C++ bridge to the native recognizer. One warm worker serves every recording. |
| Native runtime | `runtime/native/` | Pinned, patched build of NeMo-Speech.cpp and ggml for x86-64 with AVX2, FMA and F16C. |
| Virtual keyboard | `apps/desktop/src-tauri/src/virtual_keyboard.rs`, `packaging/udev/` | VOCO's own uinput keyboard sends the Wayland paste keys when neither the GNOME companion nor the compositor does. The package's udev rule gives the user of the active local session access to `/dev/uinput`. |
| Wayland copies | `apps/desktop/src-tauri/src/wayland_selection.rs`, `wayland_wire.rs` | On KDE Plasma, Sway and Hyprland VOCO holds each copy it pastes itself, so it sees when an app has read it. |
| Compositor keys | `apps/desktop/src-tauri/src/hyprland_keys.rs`, `wayland_keyboard.rs`, `kwin_keystate.rs`, `screen_reader.rs`, `wayland_wire.rs` | Hyprland sends the paste keys when asked over its command socket; in Sway VOCO types with a keyboard of the compositor's own protocol; KWin says which modifiers are held, and Orca whether Insert is one of its keys. |
| GNOME companion | `integrations/gnome/` | Optional extension for GNOME 46, 48, 50 and 51: panel pill, live meter, Stop, a shortcut grab and the paste keys on Wayland. |
| IBus engine | `apps/desktop/src-tauri/resources/`, `packaging/ibus/` | Optional input source that consumes the shortcut in IBus-aware fields. It never edits text. |
| Chromium extension | `integrations/chromium/` | Optional delivery into one plain text field of an enabled tab, through `voco-browser-host`. |
| Packages | `packaging/`, `scripts/package-nvidia.py`, `scripts/rpm_package.py`, `scripts/snap_package.py` | One staged tree becomes the Debian package, the Fedora RPM and the strict snap, with the same files apart from what confinement forbids; see [Linux packaging](../linux-packaging.md). |

## Production path

```text
microphone
   |   VOCO's recorder: native capture through libpulse (Rust), on Wayland
   |                    and on X11 with PipeWire's PulseAudio service
   |   the window's:    WebKit capture through an AudioWorklet, on X11 with
   |                    PulseAudio itself
   v
renderer: useDictation.ts -> dictationRecording.ts
   |   capture health, in-memory audio for the Stop tail, crash journal
   |   100 ms packets; Stop flushes the partial packet
   v
speech_stream.rs          Tauri command `speech_stream`; NDJSON over stdin/stdout
   v
runtime/speech worker     Nemotron Speech Streaming 0.6B Q8 on the CPU
   |   answers with the whole transcript when it changes, otherwise null
   v
dictationStream.ts        append-only: only the new suffix moves on
   |
   +--> insertion.rs      clipboard, then Shift+Insert into the focused app
   +--> browser broker    exact-field append in an enabled Chromium tab
```

### Capture

VOCO has two recorders, and each session uses one for as long as VOCO runs.
Its own records wherever it can record from the sound server: in every
Wayland session, and in an X11 session whose sound server is PipeWire's
PulseAudio service. The window records in the X11 sessions that are left.

An X11 session chooses at startup (`native_capture_commands.rs`). Off the
main thread, it lists the sound server's sources once and looks for the
PipeWire `object.serial` that VOCO's recorder names a source by. PipeWire's
PulseAudio service gives every source one; PulseAudio itself gives none.
While no server answers, or it lists no source yet, as at a login, VOCO asks
again every 200 ms for at most 3 seconds. Sources with a serial choose VOCO's
recorder. Sources without one, or no answer in time, leave the recording to
the window, as does a snap that couldn't record when it started, which asks
nothing. Whatever needs the choice first waits for it. `VOCO_WINDOW_CAPTURE=1`
names the window's recorder for an X11 session without asking, and
`VOCO_DEV_NATIVE_CAPTURE=1` VOCO's own.

VOCO's recorder is Rust, recording through libpulse from PipeWire's
PulseAudio service as 16-bit stereo at 44,100 Hz. A microphone choice names
one source by its PipeWire `object.serial`, which PulseAudio itself doesn't
set, so under plain PulseAudio a Wayland session lists every source as
unavailable. PipeWire's Pulse server can read the first digits of a source
name as a serial, and two sources can have the same name. VOCO requests a
microphone by serial when it matches the Pulse index and fits the server's
positive signed integer range. Otherwise it requests the name, as it does
for a speaker monitor, which needs its `.monitor` suffix. Before it lets
audio flow, VOCO checks the stream's name, index and stereo format and
reads the source's serial again.

With no microphone chosen, each start asks which source is the system's
default on a connection to the sound server made for that question.
The capture worker's own connection
lasts, and PipeWire can leave such a connection with the default of before a
change: its Pulse server answers each connection from that connection's own
copy, and a change reaches no connection that exists while another client is
connecting. The capture worker waits, in one
poll, for the sound server and for a command, so at rest it doesn't wake at
all, and it reads audio as it comes. While recording it also looks every
100 ms for what nothing tells, such as audio that stays out. The renderer asks
for audio once at a time. The worker answers when another 50 ms of the
recording are there, after 100 ms if they don't come, and at once when the
capture stops or fails or another command comes, so Stop waits for no batch.
Each question also carries the level that the last batch moved the meter to, for
the tray and the companion.
Capture ends with "Renderer drain lease expired" if the
renderer stops draining for 5 seconds, and the next start or microphone list
then takes its place; only VOCO's main page may call it. Rust records from its
answer to a start on, so the renderer cancels a capture whose answer it
refuses before it says the microphone didn't start, and one whose answer comes
too late as soon as it comes.

Where the window records, the renderer captures through WebKit with an
AudioWorklet. Three
faults of WebKitGTK's capture, none of which the page can prevent, moved the
sessions that can to VOCO's recorder: its capture pipeline can crash the web
process when a stream stops while the pipeline's thread is stalled; through
its Pulse source WebKit follows the system's default microphone by itself and
opens a stopped capture again when the default changes, a recording stream
that stays open until VOCO quits; and the page's audio context keeps a
playback stream, and the sound card with it, running while VOCO is idle. If WebKit
offers only the ScriptProcessor fallback, VOCO can't confirm it receives every
sample, so it doesn't type that recording. With no microphone chosen, the
renderer asks Rust for the label of the sound server's default source and
opens the WebKit device with that label; WebKit by itself opens the first
device it lists. A default that WebKit doesn't list, such as a virtual source,
leaves the choice to WebKit. Every request asks for 44.1 kHz, the rate
WebKit's audio graph runs at: asked for no rate, WebKit names none to its
capture source, and the PipeWire source that Debian 13 ships then settles on
1 Hz, a stream of silence.

WebKit names its microphones only once one has been opened in the page, so
with none chosen the first start opens the one WebKit chooses, reads the
names and then opens the default. No microphone stream is stopped within
250 ms of its start: a stop at the moment of a start can leave GStreamer's
source waiting for ever for a buffer, and WebKit's main thread waiting for it,
so the window answers nothing more. The stream opened for the names stays
open, unread, until it is that old.

For WebKit capture, `captureHealth.ts` checks every 250 ms. It interrupts the
recording if the track ends, stays muted by the system for 3 seconds, or
delivers no samples for 5 seconds. Both capture paths stop normally after 600
seconds, and VOCO notifies "Dictation stopped" with the reason, since nobody
pressed Stop (`stopAtLimit`). The renderer lets go of each sample once the
speech queue has it, and keeps the rest only to forward it at Stop. The opt-in
capture audit keeps them all to compare at the end.

Silence is valid audio: VOCO's own recorder gets zeros from a muted
microphone and goes on. A recording of a second or more, by the clock, that
brought no words and no sample other than zero tells the person at Stop that
the microphone sent only silence, or no audio where not even zeros came. At the
time limit that is the only notice.

Native capture names each failure with a code or an internal message, such as
`source-removed`. `plainFailure.ts` turns it into what the person reads: what
happened to the microphone and what to do. It does the same for what the window
itself finds wrong with recognition; `speech_stream.rs` words the worker's
failures. Whenever the person reads other words than the failure's own, the
window sends those to the log (`log_dictation_failure`): some, such as a capture
request that Rust never answered, only the window knows.

### Recognition

`speech_stream.rs` owns one worker process behind a mutex. It runs
`/usr/bin/python3 -E -s -B /usr/lib/voco/speech/stream_worker.py`, whose
interpreter and script `VOCO_STREAM_PYTHON` and `VOCO_STREAM_WORKER` can
override. The flags make Python ignore `PYTHON*` variables and your own
site-packages, and write no bytecode. Just before Python starts,
`worker_sandbox.rs` marks every descriptor beyond the worker's standard streams
close-on-exec and installs a seccomp filter: the worker can open no socket or
socket pair, not even a Unix one, and no io_uring. If any of that fails, the
worker doesn't start. The worker gets only the variables it reads (`ENVIRONMENT`
in `worker_sandbox.rs`), none of the session's bus, display or agent addresses;
the full-application test checks the running worker's environment and filter. The worker has five minutes to report ready, since a slow or busy disk takes
that long to read the model, and 10 seconds for each response, and a response line
may be at most 1 MiB. VOCO warms the worker at startup before it reports ready.
When that fails, the tray and panel read **Speech model needs attention**, and
dictation stays available: every start creates a worker when none has the model,
and sets the status again, so the warning goes as soon as a start works and
comes back when one can't. Each is reported while its exchange holds the mutex,
so a start that waited behind a failed one has the last word. A failed request's
reason names VOCO's parts, so it stays in the logs, and the person reads what to
do instead.
The runtime needs AVX2, FMA and F16C, so `processor.rs` reads the first
`flags` line of `/proc/cpuinfo` once. When one is missing, no worker starts:
startup notifies once, the tray and panel read **Processor not supported**, and
every start, the voice test and Say it included, is refused with the message
that names what's missing before a microphone opens. A file without a `flags`
line, or none at all, counts as capable, as in the installer.
A worker that died while idle is replaced at the next warmup or start, never
during a recording, and so is one with too many threads for a busy computer.

The worker loads `nemotron-speech-streaming-en-0.6b.q8_0.gguf` and rejects it
if its SHA-256 doesn't match the pinned value. That file is NVIDIA's GGUF plus
one metadata entry, `asr.tokenizer.spm_model`: the SentencePiece tokenizer from
NVIDIA's checkpoint, which NeMo-Speech.cpp needs to turn boost phrases into the
model's pieces ([runtime provisioning](../linux-packaging.md#runtime-provisioning)).
It streams with 560 ms of look-ahead: before it writes a word, it hears that
much of what follows. On VOCO's public speech fixtures that writes fewer wrong
words and takes about a third less CPU than 160 ms, for words that show about
0.1 s later ([2026.0.65](../releases/2026.0.65.md)). `VOCO_NEMOTRON_CONTEXT`
selects 0, 1 or 6 (80, 160 or 560 ms) for research, and any other value stops
the worker. The [engine benchmark](../../research/engine-benchmark-2026-10/README.md)
compares the steps.
The worker sets `NEMO_SPEECH_CPU_THREADS`
to one less than the CPUs it may run on, between 1 and 4. The recognizer's
threads spin while they wait for one another, so beside programs that hold the
processors three or four recognize many times slower than one, which keeps up.
When a dictation starts, or a worker is missing, `worker_threads.rs` reads
`/proc/stat` twice, 150 ms apart, and again over 450 ms when too few CPUs were
free for the usual threads. When they are still taken, `speech_stream.rs`
replaces the worker with one that has a single thread before it sends the start;
the audio waits meanwhile. It gives the usual count back between dictations, once
three looks ten seconds apart found CPUs free, because on a free computer more
threads finish the last words sooner. With `NEMO_SPEECH_CPU_THREADS` set in VOCO's own environment it never
chooses.

Once a worker has loaded its model, `worker_priority.rs` asks RealtimeKit, the
system service that gives PipeWire its priority, for nice level -11 for each of
the worker's threads that recognize. An app that gets busy during a dictation
then no longer holds recognition back, however many processors it keeps busy. A
nice level doesn't count against work that systemd gives a processor share of
its own, such as a system service; beside that, the single thread keeps up.
Where each app of the session has such a share too, as on Fedora but
not on Debian or Ubuntu, VOCO asks the user's systemd to move the worker into a unit
of its own, `voco-speech-<pid>.scope`, with a share ten times as large, which ends
with the worker.
The snap can't reach RealtimeKit and asks the desktop portal to pass its request
on, which xdg-desktop-portal does for a snap from version 1.20. Where nobody
grants the priority, as in the snap on Ubuntu 24.04, the worker runs with the
usual one.

The default digital-silence gate skips long runs of exact zeros but keeps 640 ms before
sound and 1.5 seconds after it.

`DictationStream` groups audio into packets of `round(rate × 0.1)` samples and
sends one request at a time. A packet's samples travel as little-endian
float32 in base64 (`audio_f32`): the same samples bit for bit as a JSON list of
numbers, in a quarter of the bytes, with nothing to print or parse per sample
in the renderer, in Rust or in the worker. The worker still takes that list
(`audio`), which fixtures and the evaluation tools send. `DictationStream`
accepts only results that extend the previous one. If the recognizer revises earlier words, or falls more than three seconds
behind, recognition stops for that recording. While the start waits for a worker
that loads the model, as VOCO starts, after a worker died or when one with a
single thread takes its place, speech waits instead: at most 60 seconds of it,
about 12 MB at 48 kHz, and at most 60 seconds after the start, Stop or not.
After three seconds VOCO notifies that the model is loading. The three seconds
then count from the least that was still waiting, so recognition may catch up on
the rest but not fall behind it. After Stop no speech comes to count, so what
waits has as long as it took to say: if more than three seconds of it are left
then, recognition stops, about a minute after Stop at the latest. A Stop with
three seconds or less waiting has no such limit.

Each start carries `spelling`: `british`, `american` or `as-recognised`.
`speech_stream.rs` sets it from the saved settings, read without the writer lock
or a save, so the webview can't choose another; a start without one is as
recognised. `spelling.py` converts the whole hypothesis with
`spelling-varcon.tsv`, the unambiguous forms of VarCon 2020.12.07, about 3,200
each way. Only lowercase words convert, so names stay even at the start of a
sentence, as do code-like tokens and words whose spelling depends on meaning. A
push returns only text no later hypothesis can change: an open word goes out up
to the first letter where a table word starting with it is spelled differently.
The generator leaves out any conversion that would make one of the most common
words wait (`NEVER_HELD`), so "he", "must", "will", "a" and "call" never do;
British keeps "hemoglobin" and the other hem- words, "mustache" and "willful" as
recognised, and American keeps "aetiology" and "callisthenics".
Finish returns the converted final text, which extends every push, so
`DictationStream`'s append-only check still holds, and a converter fault would
stop the recording rather than paste a revision.
`test_spelling.py` replays the [engine benchmark](../../research/engine-benchmark-2026-10/README.md)'s
hypotheses to check that few words wait.

Each start also carries `words`, the saved My words list, and `heard`, its
taught versions, which `speech_stream.rs` reads the same way and filters to what
Settings could save.
`mywords.py` skips any entry that still breaks the list rules, so a
hand-edited config can't stop dictation, and of two entries that match alike
it writes the first one's spelling. With entries left,
`adapters.py` starts the stream through the C API's own recognition options with
one speech context: the phrases and a pinned boost. NeMo-Speech.cpp tokenizes
them with the model's embedded SentencePiece tokenizer and, during greedy
decoding, adds a bias to the pieces that continue a listed phrase. Without
entries the start goes through `bench_start` as before, so recognition is
unchanged. The worker then writes each listed occurrence as listed, comparing
words without case or accents and joining words the recognizer split, before
spelling, which never converts a listed occurrence. It leaves the words that
hold a sentence together, such as "is a" with Isa listed, "just in" with Justin
(a preposition only after another word) or "I am" with "a.m.", unless the entry or version has them as words of its own.
A capital inside an entry gives it the words it shows, "we" and "work" for
WeWork, but not small words alone, as in ToDo. A taught version matches the same
way and writes its entry, or the one word of it it was taught for; it is never
boosted, and full stops never join its words. Of the versions a list can't hold,
a hand-edited one or one that matches an entry or an earlier version other than
by spelling its own entry as other words, the worker skips each. A push holds
back any tail
that later text could still turn into a listed term or a taught version, and
the open last word while it could grow into one; finish writes the final text,
which extends every push.

Say it, in setup's words step and on the My words page, records like setup's
voice test: the `words:check` trigger keeps its text in VOCO's window, with no
paste, copy or crash journal, and its start asks for `words_check`, which
`speech_stream.rs` turns into a start with the saved list and taught versions
but no spelling, so the window shows what the recognizer heard.
`useWordCheck.ts` ends the check once the level has shown speech and then
quiet, once the words stop changing, or after eight seconds, and the shortcut
ends it too. `judgeCheck` in `lib/myWords.ts` then reads the text: the entry as
listed, nothing, part of it, something it can't learn, or a version to teach, which is
the one misheard word of a longer entry unless that word is an everyday one,
then the whole entry. Where VOCO heard a full stop the entry has, as in "Dr.",
it is always the one word, since no version holds a full stop, and never an
initial or a title, which would change that letter or title everywhere.
`everyday-words.txt`, which `scripts/generate-everyday-words.py` generates from
the pinned 12dicts files, says which words are everyday; it loads in its own
chunk on the first check.

### Delivery

Each chunk the stream delivers goes to `insertion.rs`, one paste at a time:

1. VOCO checks the clipboard helper, plus an X server that takes XTEST keys on
   X11 or, on Wayland, access to `/dev/uinput` (in the snap, the companion or
   GNOME's permission to type). On X11 and GNOME Wayland it also checks that
   Slow Keys is off, since the desktop would ignore its short key presses, and
   that Bounce Keys asks for no more than a second between two
   (`key_filters.rs`). It then picks the keyboard (`PasteKeys`): XTEST
   on X11; on Wayland the GNOME companion's while it's attached and its loaded
   copy asks VOCO for work, otherwise in the snap GNOME's RemoteDesktop portal,
   otherwise Hyprland's own keys or VOCO's keyboard in Sway, otherwise its own
   virtual keyboard, which it makes sure exists, so a missing device fails
   before the clipboard changes.
2. ASCII control characters, including newlines and tabs, become spaces, so a
   terminal never receives Enter.
3. Unless VOCO saw the app read the previous paste, it waits until 150 ms have
   passed after that paste's keys, so the app can read the clipboard first. On
   X11 it then waits for the first request the previous paste's helpers answer
   since those keys were started, at most 300 ms after that: an app that reads
   later than 150 ms would otherwise paste this copy's text. It does the same on
   Wayland where VOCO holds the copy itself (step 4). A clipboard manager's read
   can't always be told from the app's there, so a read only lengthens the wait. Where nothing
   tells of a read at all (step 4), the 150 ms are the whole wait.
   An app may ask for one paste twice, first for its own format, as GTK 3 does.
   So when the first request came later than 150 ms after the keys, the wait
   lasts 150 ms from then. Fedora's xclip names what each request asks for, so
   there only the one for the text counts. With Ubuntu's and Debian's an app that
   stops between the two still loses that phrase. While nobody has read a paste of
   this dictation, a busy app may still paste it, so the next one [is held
   back](#a-busy-app-or-none).
   With the GNOME companion attached, VOCO then waits up to 3 seconds
   (`SHELL_WAIT`) while GNOME Shell has the keyboard itself, as it has with a
   menu, a dialog or the overview open, and as long again on Wayland while no
   window has it. Then it holds the words back too. In an
   X11 session it asks once more after step 5, when another program has kept the
   keyboard.
4. Just before the copy it waits for held modifiers (step 5) and checks that
   the screen isn't locked and the session is still active, and does both again
   just before the keys. On X11 it checks both times too that VOCO's own hidden
   window, which stays mapped there, doesn't have the keyboard, and that some
   app's window does: with none open, a window manager keeps it in a window of
   its own that nobody sees, or gives it to the desktop's with the icons. The
   text would be lost and count as typed. It copies the text to
   CLIPBOARD, then PRIMARY. PRIMARY is best effort; a
   failure there only logs a warning. On GNOME Wayland and on X11 the helpers
   are xclip in the foreground (`selection_owner.rs`), which report each request
   they answer and keep their selection until the next copy. On GNOME Wayland
   PRIMARY goes first, then
   CLIPBOARD, and VOCO waits up to 100 ms for Mutter's clipboard manager to read
   the new CLIPBOARD. A helper reports owning its selection just before the X
   server gets its request, and an app pasting before the server has it gets the
   previous copy. The manager reads through the server, so its read, answered by
   the new helper, shows CLIPBOARD has switched; PRIMARY, which nothing reads
   that way, has only its head start and 12 ms more before the keys. On X11 VOCO asks the server itself who
   owns both selections, before the copy and after it, and waits at most 500 ms
   until both owners have changed. Then it gives the programs that read each
   copy by themselves [the time they need](#copies-voco-holds-itself): on GNOME
   and Cinnamon the window manager is one of them on X11 too.
   Ubuntu and Debian ship xclip 0.13, which
   names the request it waits for from the start and doesn't count a query for
   the formats on offer, so each request it counts is a read. Fedora's xclip,
   built from later source, names no request until it has answered one and
   counts those queries too, but with `-debug` it also names what each request
   asked for. VOCO looks for that option in the xclip's own help, once, and
   counts only the requests for the text. From an xclip with neither, an answer
   shows that CLIPBOARD has switched, and VOCO takes none for an app's read.
   On KDE Plasma, Sway and Hyprland [VOCO holds the copy
   itself](#copies-voco-holds-itself); elsewhere on Wayland, and where the
   compositor refuses that, `wl-copy` makes it and tells of no read.
5. It waits up to 1.5 seconds in all, before and after the copy, for the
   shortcut's modifier keys to be released.
   On Wayland it reads evdev, or asks the GNOME companion with a `modifiers`
   request, or, on KDE Plasma from 6.3, asks KWin (`kwin_keystate.rs`);
   unknown state doesn't block. Where none answers, a desktop
   shortcut that runs `voco --toggle` tells VOCO of a press and of no release,
   so the paste waits until 400 ms after the last call, time to let go of a
   modifier the key was bound with (`command_modifier_held`). On X11 VOCO's grab receives
   every key while the chord is held, so the paste waits for the release. It
   also waits while the X server reports Shift, Control, Alt, Super or AltGr
   held: the Shift of Shift+Insert would turn a shortcut someone is pressing,
   such as Super+X, into Super+Shift+X. In the same 1.5 seconds it waits until
   no other program has the X server's keyboard to itself, as the window manager
   has for a moment after Alt+Tab. A program that keeps it longer, such as a
   remote desktop viewer, gets the keys, and later pastes don't wait for it. An
   [open menu](#a-busy-app-or-none) gets one paste at most.
   Where Hyprland or Sway sends the keys (step 6), no modifier held on a
   keyboard can join them, so VOCO waits only for one it reads on a keyboard.
   With Bounce Keys on, on X11 and GNOME Wayland, the desktop ignores a Shift
   pressed too soon after the last one came up, VOCO's or the person's, and the
   app would get a plain Insert. VOCO can't tell when that was, so after the copy
   it also waits out that setting's delay, and a modifier that goes down
   meanwhile keeps the text pending.
6. It sends Shift+Insert: through the companion, GNOME's portal in the snap,
   Hyprland, VOCO's keyboard in Sway or the virtual keyboard on Wayland, and
   through the XTEST extension on its own connection to the X server on X11
   (`x11_keyboard.rs`), with the Shift key that its keymap leaves for it.
   The portal's keyboard connection and the virtual keyboard send
   the keys 12 ms apart, read the modifiers once more just before Insert and send
   none with one down, so the text stays pending. On X11 and through the companion
   they are read just before the first key, and the four keys then go out at once,
   so nothing the person types comes between them and arrives under VOCO's Shift,
   which made Super+L a chord that locks nothing. The companion looks once more
   after them, and with a modifier down the paste is uncertain. On X11 the same
   write asks what was down under Insert: with another modifier, or with a Shift
   the server didn't count as one, the paste is uncertain. Chromium can
   leave the text it asked for unread until the X server sends it something more,
   so VOCO then changes a property of the root window twice, which wakes it
   (`wake_apps`), on Wayland too while an app runs through XWayland. Hyprland and Sway send under Shift alone, so
   they read none. Toolkits paste CLIPBOARD and terminals paste PRIMARY. If
   somebody else copied something since step 4, no keys go out and VOCO copies
   its text again, once: an xclip helper exits when it loses its selection, the
   compositor says so of a copy VOCO holds itself, and
   VOCO looks just before the keys, and with the virtual keyboard again just
   before Insert. `wl-copy` tells of no loss, so there VOCO copies again
   when a modifier was down after the copy.
7. On GNOME Wayland it waits up to 300 ms after the Insert press, which the
   keyboard that sent it reports, for the app to read the paste. Mutter's clipboard
   manager reads each new CLIPBOARD once, right after the copy. When that read
   came by the Insert press, the next request either helper answers after the
   press is the app's, and the next paste can copy at once. A read only says
   the app asked for the text, so it never changes the paste's outcome.

#### Copies VOCO holds itself

`wl-copy` keeps a copy and says nothing about it, so VOCO couldn't see whether
an app had read a paste. Where the compositor offers `ext_data_control_v1` or the
older `zwlr_data_control_v1`, as KDE Plasma, Sway and Hyprland do, VOCO offers
the text itself (`wayland_selection.rs`), as text only. Each copy has its own
connection and thread, and the thread ends once other programs have taken both
selections. The compositor names no reader, but it passes on each request for the text and tells when a selection is
lost, which is all that xclip tells on X11. The thread hands the text out
without waiting for the reader, so one that stops halfway holds up nothing, and
a request counts as a read once the reader has all of the text.

Clipboard histories read each new copy within a few milliseconds. Before the keys
VOCO waits for them, up to 100 ms, so the next read is the app's (`Readers`), and
it does the same on X11. Klipper, which is part of Plasma's panel,
reads once and is recognised by its name on the session bus. So does the window
manager of GNOME and Cinnamon on X11, which is recognised by the name it gives
itself (`_NET_SUPPORTING_WM_CHECK`, `_NET_WM_NAME`). Any other reader
shows in the first 50 ms of a dictation's first copy, and later copies wait for
as many reads as there were.

A copy held by VOCO goes when VOCO does. So at each clean exit `wl-copy` gets the
text and keeps it (`hand_over_copy`). After a crash only a clipboard history
still has it.

Some terminals, foot and kitty among them, paste from the copy that was there
when the keys came, even after a newer one, and paste nothing if that copy is
gone. So at Stop, while nobody has read the last paste, VOCO's copy stays and
gives out the new text from then on (`Held::copy_over`). `wl-copy` then copies
only to a selection that somebody else has taken. On KDE Plasma these terminals
also paste nothing if they lost the focus while they hung, whoever holds the
copy.

#### A busy app, or none

An app that is busy still has a paste's keys to come, and pastes whatever the
clipboard holds when it gets to them. So VOCO keeps at most one paste of a
dictation unread. Where its copies say that nobody has read the last one
(on GNOME, Cinnamon and KDE Plasma, nobody but the desktop), the next paste
waits until 3 seconds after those keys (`UNREAD_WAIT`). Then `Delivery::hold`
refuses it, the words stay pending, and VOCO notifies "VOCO is waiting to type"
once for each wait. Each new result and each quiet stretch tries again without a
wait, so the words go out soon after the app reads. VOCO never sends the unread
text again: a busy app would paste it twice, and so would a person who pasted it
there, which is why the notice says to wait for a busy app and to paste only
where no text field had the keyboard, or where the app responds without the
words. [Stop](#stop) copies the unread text with
the words held back.

A copy that somebody makes during that wait replaces the text with
nobody having read it. No app can then take it any more, so VOCO holds the next
words back until Stop, which copies all of them. A copy made less than 300 ms
after the keys (`READ_TIMEOUT`) is different: an app that wasn't busy pasted that
copy instead, those words are lost, and the next ones go out.

While GNOME Shell has the keyboard itself, a paste's keys reach no app at all, so
VOCO sends none (`wait_for_shell`). After its 3 seconds the words stay pending,
the same notice says to close the menu, dialog or overview, and each new result
and quiet stretch asks again. A press of the shortcut still stops VOCO then, and
Stop copies them. Only the companion can tell, and only from version
26. Without it those keys are lost, and the words after them wait as above,
where the helpers tell.

The same happens while no app has the keyboard, as with no window open
(`wait_for_app`): a paste waits up to 3 seconds for one, then its words stay
pending and the notice says so. On X11 the X server tells, and on GNOME Wayland
the companion from version 27. Elsewhere on Wayland nothing does: the first paste
goes out, and the words after it wait as above, where the helpers tell.

On X11, a menu of an app, a panel or the window manager gets the keys while it
is open too, and most menus do nothing with a paste. Its words were lost
wherever a clipboard manager had read them, as Xfce's reads each copy. VOCO
takes a menu to be open while a window is on the screen that no window manager
manages and that calls itself a menu, a pop-up menu, a drop-down menu or a combo
box's list (`x11_keyboard::menu_shows`). The first paste still goes out, since a
start menu can have a search field. VOCO then waits until somebody asks for it,
the menu closes or about 3 seconds have passed. If nobody has asked, its words
stay pending, no later paste goes out until the menu has closed, and after the
3 seconds the notice says to close it. Any request counts there, one for the
formats too, since those words go out again, so this works with Fedora's xclip as
well.

Chromium and Electron hand their menus the keys without taking the X server's
keyboard, and call them plain menus. GTK 4 calls each of its popovers that, and
one can hold a text field that is slow to read a paste. Since those take the
keyboard, a plain menu counts only while nobody has it. So VOCO can't tell the
menus of GTK 4, and it sees none of Cinnamon's or GNOME's, which draw theirs
without a window. A paste into one of those goes as before, and so does one
beside a clipboard manager that takes over each copy or reads it only after the
keys.

VOCO can't tell whether an app has read a paste when a clipboard manager reads
the copy after the keys or takes over each copy, as wl-clip-persist does, or
where `wl-copy` makes the copy.
There the next paste goes out as in step 3. An app that stays busy for longer
than that can lose words and get others twice, and a dictation with no text
field focused is lost without a word, all but the last paste, which stays on
the clipboard. When a manager reads a copy before the keys, VOCO waits the 3
seconds only if an earlier paste of the dictation was read again after its keys,
by the app then, and only once.

Spaces travel inside pastes, never at their edge, and VOCO never types them as
keys: Chromium's address bar strips the spaces around pasted text, and its
rich-text fields turn a space pasted alone into a no-break space. So the
stream ends each live paste between two graphemes without whitespace and holds
the rest, usually the last letter, for the next hypothesis: "Hello" pastes as
"Hell", then "Hello linux" adds "o linu". One `Intl.Segmenter` finds the
graphemes, so a paste never separates a letter from its combining marks or
splits a ZWJ sequence. So the last letter doesn't stay hidden through a pause,
the held text goes out on its own once 0.75 s of audio has brought no new words
(`QUIET_RELEASE_S`); on the public speech fixtures recognition adds words every
0.6 s or sooner about four times in five, so in 100 ms packets this waits 0.8 s, and counting
audio rather than time keeps it from firing while the worker is behind. The
release goes through `deliver()`, so it waits for a paste in flight, keeps a
trailing space for the next words and never fires after Stop or cancel. The
next words then begin with their space, which is pasted alone, as the address
bar keeps a paste of only whitespace; a rich-text field turns that one into a
no-break space. The final text, which nothing extends, goes out whole after
such a space. A browser field appends the words exactly, but a trailing space, which a
push has when spelling or My words holds back the open word after it, waits for
the words it joins. A delivery record marks `partial` a delivery that reached
only part of its hypothesis. VOCO never restores the previous clipboard.

`desktop_session.rs` binds the session VOCO started in, once: the one its
process belongs to, else the one `XDG_SESSION_ID` names. A VOCO that runs under
the user's systemd, as GNOME's login entries do, usually has neither, and binds
the user's one graphical session. Where there are several it binds none, and
every paste on Wayland or from the snap is refused. A session that logind
reports as `closing` isn't counted and is never bound this way: the user has
signed out of it, and only a program it left behind keeps it listed. Where only
such sessions are left, VOCO binds none either.

`desktop_session.rs` follows the screen lock of the session VOCO started in,
through logind's `LockedHint` and `Active`: it subscribes to the session's
changes, then reads both values on the same main context. A VOCO whose session
may not take its keys, such as an X11 desktop over RDP or a VOCO started over
SSH, follows the lock of the session its window is in. It asks the display's
socket which process listens there, the X server or the compositor, and logind
which session that process is in. A display manager may start the X server
outside the session: then it is the graphical session VOCO runs in or its
session ID names, or the one whose X display logind knows to be VOCO's. When
nothing tells, as over SSH on GNOME and Plasma on Wayland, whose compositor
runs in no session, VOCO follows every session its window could be in: your
graphical ones, or without one those of your text consoles, where a compositor
may have been started from. It then starts nothing while any of them is locked
or while none is in front, and a notification gives that reason for each start
it refuses. A display server that you started by hand in another session, such
as a VNC server over SSH, is covered by no session's lock, so VOCO follows none
there and logs that. The snap can't ask logind for a process's session, and
logind names none for a VNC server that runs in the user manager: there VOCO's
window could be in the session at the computer too, so it follows that one,
unless logind knows it by another X display. When a session VOCO follows this
way ends, VOCO forgets its lock, and with the last one it looks again. While logind doesn't
answer, it keeps trying, up to every 30 s. GNOME and KDE Plasma set
`LockedHint`. A session that is no longer active, after a switch to another
user or a console or behind light-locker's greeter, counts as locked until it
is active again. The
Xfce, Cinnamon and MATE screensavers set no hint, so the `.deb` and RPM follow those
three on the session bus as well: each one's `ActiveChanged`, subscribed by its
bus name, and one `GetActive` whenever that name gets an owner, which covers a
screensaver that starts after VOCO. One that leaves the bus reads as not
active. The lockers that tell nobody, such as swaylock and i3lock, run only
while they lock, so the `.deb` and RPM know them by their process:
`locker_processes.rs` reads `/proc` for a process of this login with one of
their names, once a second while a dictation runs or starts or Settings'
microphone test is open (`soundCheckOpen` in the renderer's status), for each
shortcut and before a paste's copy and keys, where a look younger than 100 ms
answers again. slock drops to nobody, so on X11, where no login is recorded for
it or for VOCO, VOCO asks its own X server whether slock is connected to it, and
waits at most 300 ms for the answer. The screen counts as locked while any of
these says so, and
only the change from none of them to one stops a dictation. logind's request
to lock the session, its `Lock` signal, stops a dictation too, as an event
that locks nothing afterwards. A locker that is none of these is one VOCO
can't see. While the screen is locked, a paste
fails with no change, checked before the copy and again just before keys on
every route, and neither a shortcut nor the Chromium extension starts dictation. When the screen locks during a dictation, VOCO
stops it and notifies "Dictation stopped"; words it couldn't type go to the
clipboard as after any Stop. A dictation that was still starting is cancelled
where it stands, before its typing session and its microphone open. The voice
test and Say it end the same way, with a notification only where the stop brings
a reason of its own (`stop_detail`), since no locked screen explains that one.
The microphone test in Settings closes its microphone at the same event, and its
page shows **Test microphone** again.

`virtual_keyboard.rs` keeps one uinput keyboard per process, "VOCO virtual
keyboard", with only Insert and the two Shift keys. VOCO creates it at startup in
a Wayland session: the compositor sees a new device only after udev and libinput add it,
so a device made for each paste could lose its first keys. A keyboard created
later waits until it is 500 ms old before its first key. Each key event goes out
in its own report, 12 ms after the one before. On Cinnamon Shift instead
comes up once the app has read the paste, 60 ms after Insert at the earliest and
1 s at the latest. The next copy there still waits until 300 ms after Insert.
Both fixed times are there because xclip can't say whether the app or some
clipboard history read. From 6.8 its compositor, Muffin, hands each key to IBus and gives it to
the app when IBus answers, with the modifiers held at that moment, so Shift must
outlast the answer. On every desktop VOCO reads the session's keymap before its
keys and asks libxkbcommon what they would do in it. Where the left Shift does
something else, such as switch layouts, it uses the right one. On Cinnamon it
reads the keymap before the copy too, and where neither makes Shift+Insert, it
copies and sends nothing and says so; elsewhere the keymap can be another
keyboard's, so VOCO presses the left one then. A layout option can take Shift
away only while Caps Lock is on, so VOCO also looks at the keyboards' lock
lights, except in the snap, which may not read them. Just before Insert VOCO reads
the physical keyboards' modifiers again: with one down, as when the shortcut is
pressed to stop just as words go out, it sends no Insert, lets Shift up and
keeps the words for the next paste. If the device stops accepting keys, VOCO
releases Shift and drops it, and the next paste creates a new one. The evdev
shortcut listener ignores the device by name, so its keys never count as the
shortcut or a held modifier. Where VOCO reads no keyboard on KDE Plasma from
6.3, the read just before Insert asks KWin instead, leaving out Shift, which
KWin counts for VOCO's own key. When VOCO exits, the kernel removes the device
and releases any key it still held. An X server keeps a key down after the
program that pressed it has gone, so on X11 VOCO's exit first waits, at most
500 ms, for a paste whose keys are going out, and starts no other, and its start
releases the keys that a killed VOCO left down.

On Hyprland and Sway the compositor's own route sends the keys, and the
virtual keyboard only where the compositor refuses it, for the rest of that
process: the compositor joins
the modifiers of every keyboard, so a modifier held on yours would make
VOCO's Shift+Insert another chord, and where VOCO can read no keyboard it
couldn't see that coming. `hyprland_keys.rs` asks Hyprland over its command
socket, `$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket.sock`, to
send Shift+Insert itself with `sendshortcut`, in the words a hyprlang
configuration reads or the Lua a Lua configuration reads, whichever worked
last. Hyprland tells the window Shift is down, sends Insert, then tells it no
modifier is down; a key pressed after that under a modifier still held
arrives without it until the modifier is pressed again. In Sway,
`wayland_keyboard.rs` makes a keyboard of the `zwp_virtual_keyboard_v1`
protocol on the seat, with the keymap the seat gives a client, if Shift and
Insert sit at a keyboard's own codes there. Sway never groups such a keyboard
with another, so the window hears its modifiers alone. `kwin_keystate.rs`
keeps one object of KWin's `org_kde_kwin_keystate`, version 5, which KWin
tells of every change of Shift, Control, Alt, Meta and AltGr, never a key; a
thread keeps the last state. KWin 6.3 to 6.5 offer it only to a program whose
desktop entry asks for it and names its path, which the packages'
`VOCO.desktop` does. These two and `wayland_selection.rs` speak the
Wayland wire protocol through `wayland_wire.rs`, VOCO's own client, with no
library.

The Orca screen reader has GNOME 48, Plasma 6.4 and later keep its modifier keys
for it on Wayland, Insert among them with its desktop keys, and an app gets an
Insert only when it is pressed a second time at once. `paster.js` in the
companion and `virtual_keyboard.rs` then press it twice. The first press must
reach no app where Orca doesn't keep Insert, or the words come twice: the
companion has GNOME Shell take it as a shortcut, and VOCO's own keyboard asks
Orca first (`screen_reader.rs`). On Plasma VOCO's keyboard also waits until the
repeat delay after the last paste's first Insert is over, or KWin would give the
app this one's. `AGENTS.md` has the key order of each and why.

On GNOME with the companion attached, the companion types the keys instead.
VOCO never calls the Shell, because a confined VOCO can't: snapd's `dbus` slot
lets a snap receive from unconfined peers, never send to them. So the companion
asks VOCO for work. It keeps one `com.sergiopesch.voco.Panel1.NextRequest` call
pending, and VOCO answers it with each paste, modifier check and change of
its state, in order, or with nothing after 20 seconds. The call stays on the
thread that serves the panel, because gio's invocations can't cross threads;
the paste thread hands it work through that thread's main context, and takes
back work no call has taken there, so withdrawn work can never still be typed.

The companion types with one Clutter virtual keyboard per enable, inside the
Shell, so there's no device to settle. It refuses while a modifier is held
or no app has the keyboard: the Shell itself does, or nobody, as with no window
open or at Ubuntu's desktop icons (`keyboardElsewhere` in `paster.js`). It says why
with `PasteRefused`; VOCO keeps the words for the next paste. Otherwise it sends
Shift, Insert and their releases at once, in one turn of the Shell's main loop,
and reports the Insert press's monotonic time with `PasteDone`, which VOCO reads
as the press for step 7. Mutter's input thread takes those keys before it reads
the person's keyboard again. A modifier that is down right after them may have
been ahead of them, so the companion then reports the paste as uncertain. The
right Shift stands in while GNOME's `xkb-options` setting makes the left one
switch layouts, since the Shell shows an extension no keymap. VOCO
accepts a report only from the attached Shell and only for its open request, and
waits up to 1 second for it. GNOME disables the companion at the lock screen.
Until the attached companion's first `NextRequest`, the `.deb` and
RPM keep VOCO's own keyboard. The screen lock and origin checks run on this route too.

A failed paste has one of three outcomes:

| Outcome | Meaning | Result |
| --- | --- | --- |
| No change | No keys were sent, or an open menu on X11 had them and no app read the text. The screen was locked or the session inactive, VOCO's own hidden window had the keyboard on X11, or no app's window on X11 or on GNOME with the companion, a helper is missing, VOCO can't open `/dev/uinput` or create its keyboard, the X server can't take the keys, the modifiers stayed held, or went down just before the keys or under VOCO's Shift, no app had read the paste before, GNOME Shell had the keyboard itself, the companion, GNOME's portal, the compositor or the X server refused, or the companion went away. | The text stays pending for the next result. Stop retries it 3 times, 250 ms apart. |
| Rejected | VOCO refused before touching the clipboard. Paste is off, or the text is outside 1 to 100,000 bytes. | Typing stops for this recording. |
| Uncertain | A helper failed after it started, the virtual keyboard stopped accepting keys, a modifier went down with the keys on X11 or through the companion, their Shift was none on X11, or the companion didn't answer within 1 second or was disabled between its keys, so the clipboard or the app may already hold the text. | Typing stops, and VOCO never replays that text. |

When typing stops, VOCO notifies "VOCO stopped typing" and keeps listening.
Recognition runs through Stop, so the full transcript is still available.

### Stop

Stop flushes capture, forwards the retained samples the stream hasn't received,
sends the partial packet and asks the worker to finish. The AudioWorklet must
confirm its flush within 80 ms, or the recording counts as interrupted. Then:

- If every word was typed, VOCO first makes sure somebody has read the last
  paste, where it can tell, and waits for a busy app until 3 seconds after its
  keys (`desktop_paste_unread`). If nobody has, the words are still on the
  clipboard, or VOCO puts them back there if something else was copied since. It
  notifies "Dictation copied to clipboard", asks you to wait for a busy app and
  otherwise to paste them, and pastes no space over them. Then it clears the
  audio and deletes the journal entry.
  When the text ends a sentence, it first pastes one space on its own after it,
  so the next dictation or typing starts apart. That paste carries no
  correlation, so the stream's delivery records and the quality report never see
  it; a trace says whether it went out, and a failed one changes nothing else.
- If words are left, VOCO copies them, what waited included, to CLIPBOARD and
  PRIMARY, and notifies "Dictation copied to clipboard" with a prompt to press
  Shift+Insert or Ctrl+V. After an uncertain paste it also warns that some
  words may already be in the app. When no app has read the last paste, its
  text goes in front of the copy, so a busy app that wakes pastes all of it
  once, and so can you anywhere else.
- If that copy fails too, the text moves to Review ("Dictation saved in
  Review").
- Where the desktop shows no notifications, `show_notification` fails, and the
  popover keeps either notice until the next dictation. It does the same for the
  other notices that nothing else shows: that the lock or the time limit stopped
  the dictation, that a Stop took too long to start the next one, or that the
  journal's text couldn't be deleted. What isn't about the last dictation, as a
  shortcut that can't reach VOCO or an update, waits in Rust instead
  (`UNSHOWN_NOTICES` in `lib.rs`) until the popover opens and says it once
  (`unshown_notices`), unless it has been settled since, as by a binding that
  gives VOCO its shortcut. A popover that closes within 5 seconds may not have
  been read, so the next one says it again.
- A recognition failure ends the dictation at once, without a Stop and
  without waiting for the worker. The words recognized before it are final, so
  what isn't typed yet goes out as above: pasted, else copied, else kept in
  Review. Then VOCO notifies "Dictation interrupted". Words recognition revised
  stay untyped.
- A capture interruption ends the dictation at once too, and VOCO types nothing
  more: the microphone also goes as another login or a text console comes to the
  front, where keys could land in the wrong place. The worker still recognizes
  all that came before, and VOCO copies what isn't typed, or keeps it in Review.
  Then it notifies "Dictation interrupted", asks you to check the text field and
  says why. If the worker needs more than half a second, as it does while the
  speech model loads, that notification comes first and says that VOCO still
  works on your words. If VOCO had heard only silence, it doesn't wait for the
  worker. When the screen locked first, or within half a second after, the
  lock is why, and VOCO notifies "Dictation stopped" instead.

A press of the shortcut while the person's own Stop still finishes asks for the
next dictation. It waits in the session (`queuedAction`) and starts once this one
is over and Rust has heard so; each further press flips it, and the screen lock
drops it. So does a Stop that still arrives then, though the tray and panel offer
none while VOCO finishes: one chosen just before, or the one on GNOME's
remote-access icon in the snap. When this Stop ends in one of the
notifications above, or in "VOCO heard nothing", it is refused, and the
notification says so: the next dictation's first paste would replace words on the
clipboard, Review can't open while VOCO dictates, after an interruption the
person is asked to check their text first, and a muted microphone would send
only silence again. A Stop that took more than 10 seconds and ends in none of
these refuses it too, with a notification of its own: behind speech that waited
for the speech model it can take about a minute, and the microphone would open
long after the press. When VOCO ends a recording by itself, at its limit or for a
failure, the first press that comes meanwhile, or within 1.5 seconds after that,
was meant to stop it: the person may not have seen yet that it stopped. It starts
nothing, and VOCO answers it with "Dictation had already stopped". The same goes
for a dictation that ended because VOCO's window crashed while it listened
(`takes_late_stop` in `lib.rs`).

## Shortcuts

Every route ends in `admit_toggle`, which ignores a second toggle within 120 ms.
It counts each from when its press reached VOCO, so a press that both evdev and
`voco --toggle` report toggles once, also when the command waits to be told from
a repeat. A busy desktop can take longer than that to start the command, so one
that comes within 400 ms of evdev's own toggle is the same press too
(`command_repeats_evdev`). Only a command that takes 400 ms or longer to reach
VOCO still toggles again: after a press that starts, it stops that dictation,
and after one that stops, it asks for the next.
One toggle that arrives before the renderer is ready is kept and applied once
it is, unless the screen locks first. While VOCO can't read its settings none is
kept: each press is answered with the **Dictation paused** notification, so that
repairing them starts nothing. Once a dictation is starting, each press before
the microphone is live flips whether it stops as soon as it is; a Stop from the
tray or panel stays one.

| Route | When | Behaviour |
| --- | --- | --- |
| GNOME companion | GNOME 46, 48, 50 or 51 on Wayland with the companion attached | Shell grabs Super+X, Alt+D or Alt+Shift+D at every status and calls `Action('shortcut', '')`. The focused app never sees the chord. |
| Passive evdev | Wayland with Super+X, Alt+D or Alt+Shift+D | Reads keyboards in `/dev/input` and needs read access to them. A keyboard counts for a preset only when it has that chord's modifier, Shift if it names Shift, and letter; the chord matches with exactly its own modifiers held on any keyboard. The focused app also receives the chord. Evdev gives keys and no layout, so the letters are the keys that type them on a QWERTY keyboard, and either Alt key is Alt, AltGr too. |
| X11 grab | X11, any valid shortcut | A key grab on the root window and on each top-level window consumes the chord and toggles on release, so the paste keys reach the app. While a press would stop a dictation, VOCO also hears the chord through XInput's raw events when a menu, a viewer or GNOME's overview has the keyboard. |
| IBus engine | Wayland with the VOCO Dictation input source selected; on X11 the grab takes the chord first | Protocol 6. Consumes the chord in IBus-aware fields and changes no text. On a layout of another script, such as Russian, it takes the key that has the shortcut's letter or sign on a US keyboard. A number pad key is known by its place, whatever it types. So is a digit, also under Shift, unless the key there types another digit, a letter or one of `[ ] = /`. |
| GNOME keyboard shortcut | The snap on GNOME Wayland | VOCO's custom shortcut in GNOME's keyboard shortcuts runs `dbus-send` to `Toggle`, and `voco --toggle` only where that reaches no VOCO that knows the call; GNOME's repeat timing, and what follows a call that could be either, tell a held chord from a press. See [The snap](#the-snap). |
| `voco --toggle` | Any desktop binding | Connects once to the owner-only socket. The connection itself is the request. A desktop runs it again for each repeat of a held key, so outside the snap `CommandCalls` tells a repeat by what follows: a call within 150 ms of the last is one, and a call within 2 s of the last toggles 150 ms later unless a repeat follows it. A keyboard that repeats every 150 ms or more slowly, or waits 2 s or longer to start, toggles at those repeats. |

While a dictation is under way, the companion, the X11 grab, the IBus engine and,
for the snap on GNOME Wayland, a second GNOME keyboard shortcut take the shortcut
with Shift held too. A paste can hold Shift for a moment, and
a press to stop that lands there is Super+Shift+X rather than Super+X: without
this it was lost, its letter reached the app and VOCO kept recording. The rest
of the time that chord belongs to the desktop and the app.

`panel.rs` registers the bridge through GIO's C interface (`register`) rather than
gio's `register_object`, whose route in GLib never releases a call it has
answered. The companion polls 20 times a second while VOCO records, so VOCO grew
by about 2 MB for each long dictation.

The companion holds a 2.5-second lease on the exact configured accelerator and
renews it about once a second. While the lease is fresh, evdev ignores the
chord. While the IBus engine holds its 1-second lease, evdev ignores it too. The
lease ends when VOCO closes its channel to the engine, which disarms the engine
at once, and evdev takes the chord again. A request the engine doesn't answer
closes the channel too. VOCO's X11 grab stays registered beside an armed engine
and takes the chord ahead of it, so no press reaches both.
On Wayland, except for the snap's entry in GNOME's keyboard
shortcuts, a shortcut other than the three presets needs a desktop binding
that runs `voco --toggle`.

The window says that it takes the shortcut (`refresh_shortcut_heartbeat`), and
VOCO arms the IBus engine, and lets a Chromium tab start a dictation, only
within 3 seconds of that. It says so once a second while an engine or a
Chromium tab is there or a Stop from one waits for it, and otherwise every 30
seconds: VOCO's answer names the pause. When that changes, VOCO asks the window
within half a second, and every half second until it answers. A dictation that a
tab asks for sooner than that asks the window too, and waits up to a second for
the answer, so the first press counts as soon as the tab is on. VOCO looks for
an engine twice a second and asks an armed one for the shortcut 20 times a
second. The snap has neither engine nor Chromium host and looks for none, so
there the window always keeps the long pause.

Where VOCO reads no keyboard and neither the companion nor the IBus engine
takes the chord, pressing it does nothing. `shortcut_unreachable` in `lib.rs`
tells that state, and setup's last screen and Settings then say the shortcut
doesn't reach VOCO yet, with `shortcutWaitsFor` naming what it waits for:
`login` when an enabled companion only has to load at the next sign-in, as
after a fresh package install, else `setup`. A notice says it too, 20 seconds
after the start, or 5 seconds after an attached companion has gone
(`watch_for_lost_shortcut`). Both wait while the screen is locked or blank
(`wait_for_open_screen`), where GNOME has turned the companion off.
Where no companion can load, only
a desktop binding of `voco --toggle` reaches VOCO, and VOCO can't see one. So
`command_binding.rs` notes, beside the config, the first toggle that arrives by
the command, and from then on VOCO no longer reports the shortcut as
unreachable there. The command typed in a terminal leaves the same note, so the
status says that the command has reached VOCO, not that a key is bound. Reset
deletes the note. `shortcut_readiness.rs` reports that desktop's shortcut with
the route `desktop-binding`, available once the note exists. The renderer names
no keys there, since the saved shortcut isn't the key the desktop bound:
wherever it says what to press, `shortcutPresentation.ts` gives it "the key you
bind to voco --toggle". In an X11 session another shortcut helps too, so
Settings always offers **Change shortcut** there, and until that note exists a
refused grab has no route and is said to be held by something else. VOCO asks
for the keys again once a second and logs each refusal once. Keys that something
still holds 20 seconds after VOCO found them held bring one notice per launch,
unless that note exists, the snap's entry in GNOME's keyboard shortcuts has them,
or they are the default that stands in for settings VOCO can't use.

The presets are `Preset` in `lib.rs`: Super+X, the default, then Alt+D and
Alt+Shift+D, in the tray's order. The companion, GNOME's keyboard shortcuts and
the IBus engine consume only the letter of a chord, so the focused app still
sees its modifier pressed and released alone. For Alt that opens the menu bar in
Firefox, Thunderbird, LibreOffice and Electron editors, and the menu takes the
Shift+Insert pastes that follow; a lone Super opens nothing, and mutter doesn't
open the overview once it has seen the X. GNOME 46 shows each key to the input
method first, so on Wayland the IBus engine takes the X before mutter and the
companion see it, and Super+X there does open the overview (measured on GNOME
Shell 46.0). A saved shortcut is never migrated, and an invalid one resets to
`config::DEFAULT_HOTKEY`.
Shortcut status text comes from `shortcut_readiness.rs`, and what to do to
start a dictation from `shortcutPresentation.ts`, which names the tray's menu
only where `trayStart` says that menu can be opened: no companion stands in for
the tray, the desktop shows tray icons, and the compositor isn't Sway, whose own
bar shows the icon without its menu. A StatusNotifier host shows them. In an X11
session without one the tray library shows an X11 tray icon with the same menu,
and the X server says whether anything, such as MATE's panel or i3's bar, shows
those.
While Rust is asked again, the last `trayStart` holds, and Hide to tray calls
nothing ready.

## Tray and GNOME companion

The tray menu shows the status, then Open VOCO, Start dictation, Stop dictation,
Settings, Review, Change shortcut and Quit VOCO. `tray_icons.rs` writes the state
icons and 64 meter frames once, to paths that stay valid for the process
lifetime, and the meter advances every 90 ms. Each launch first removes the
icons an earlier VOCO left behind, since an exit leaves them in place. The tray
icon is an AppIndicator, which GNOME shows only through an AppIndicator
extension: Ubuntu turns one on, Debian 13 and Fedora 44 don't.

The companion loads on GNOME 46, 48, 50 and 51, the majors in its metadata, and
`voco_gnome_panel.py` reports any other as unsupported. GNOME Shell loads a copy
of the UUID in the user's data folder in place of the package's, so the helper
reports one that isn't the current version, with its folder, and leaves it to
the user to remove. Shell also loads no UUID on its `disabled-extensions` list,
where `gnome-extensions disable` and the Extensions app put it, whatever
`enabled-extensions` says. So the helper counts the companion as enabled only
when it is on the one list and not on the other, and setup takes it, and only
it, off the disabled list: through Shell's `EnableExtension` where Shell has
found the companion, and in GSettings where it hasn't yet. From GNOME 50 there is
no X11 session and no `Meta.is_wayland_compositor()`, so the companion treats a
Shell without it as Wayland. A primary click on the pill stops or opens
Settings, and other buttons, Menu and Shift+F10 open the menu; from GNOME 50 the
panel button's click gesture leaves primary presses and touches to the pill.

The companion talks to `com.sergiopesch.voco.Panel1` on the session bus at
`/com/sergiopesch/voco/Panel`. The name sits under the maintainer's own domain,
as the Snap Store requires of the snap's `dbus` slot. A VOCO or companion from
before version 19 speaks only `org.voco.Panel`, so neither reaches the other: a
companion GNOME loaded before an upgrade stays detached until the next login.
`Attach` succeeds only for the current owner of `org.gnome.Shell` and hides the
tray. When the companion calls `Detach`, or stops calling `GetState` for more
than 5 seconds, VOCO drops the lease and shows the tray again. The companion
also asks VOCO for work with `NextRequest`, which VOCO answers with pastes,
modifier checks and state changes (see [Delivery](#delivery)).
The [GNOME companion guide](../../integrations/gnome/README.md) describes the
full interface.

## Crash recovery and Review

While you dictate, each new result updates a text-only journal in
`$XDG_STATE_HOME/voco/crash-recovery`, in the snap in
`$SNAP_USER_COMMON/voco/crash-recovery`, owner-only and bounded to 256 KiB per
entry. A normal finish deletes the entry. When VOCO ends during a dictation, by a
crash, Quit VOCO or a signal, the next start moves the unfinished entry to
Review, which keeps up to five entries and evicts the oldest. An orderly exit
(`clean_exit`) closes the journal before it stops the microphone, so the
interruption that causes can't delete the entry, and deletes an entry only when
it has no words or its dictation is over. The start that moves an entry
notifies "Dictation saved in Review", once the desktop has a notification
service, and until then the popover says so when it opens. Review opens only when you ask for it. The tray menu and the GNOME panel
have it, and since a desktop may show neither, so does every page VOCO's own
window opens on (the popover, setup, Settings and the panel for unreadable
settings), while text waits there, and Settings' Help always does. The window learns only that some waits
(`has_crash_recovery`); the text leaves Rust when Review opens. It lets you copy
or discard each transcript, and never pastes or retries by itself.
If the journal can't be created, dictation continues and VOCO notifies you.

WebKit runs the window in a separate web process. If that process crashes,
VOCO loads the window again. Like any new page, the new renderer gets a new
epoch, the unfinished entry moves to Review, native capture is cancelled, the
Chromium exact-field session ends, and shortcuts wait until the renderer says it
is ready. For VOCO's own recorder, Rust remembers the microphone you chose,
and the new renderer selects it again. VOCO closes its channel to the IBus engine as soon as it sees the
crash, so a press while the window loads is taken by VOCO's own grab or evdev
and waits too, instead of reaching only the focused app. If a dictation was
running, VOCO notifies you, and names Review when it had heard words. If the
window crashes again after three reloads in five minutes, VOCO puts it away for
good, ends all of that itself, and asks you to quit and open VOCO again. The tray and
the GNOME panel say so too (`WindowClosed` in `tray.rs`), and VOCO repeats the
notification when you press the shortcut or open VOCO again. It names Review
while text waits there, whichever crash left it.

Each save of the journal reaches the disk before the next, which can take
seconds on a disk that is slow or busy, so nothing you see waits for it. The
microphone opens while the journal is still opening, and the journal keeps the
latest text until it can save it. After Stop, VOCO waits at most half a second
for the entry to be deleted. The rest goes on by itself, the next dictation's
entry comes after it, and VOCO notifies you if the entry can't be deleted.

## Configuration

Settings live in `$XDG_CONFIG_HOME/voco/config.json` with ten fields:
`hotkey` (default `Super+X`), `selectedMic`, `onboardingCompleted`,
`startAtLogin` (on until the user turns it off), `updateChannel` (`stable` or
`beta`), `automaticUpdateChecks`, `installChannel`,
`englishSpelling` (`british`, `american` or `as-recognised`, and `null`
until someone chooses, which spells British), `myWords`, the My words list,
empty until the user adds one, and `myWordsHeard`, its taught versions, each a
`heard` version and the entry or word it `writes`. A save checks the list
against the worker's rules: at most 100 entries of at most four words and 40
characters, letters and digits, each with up to three combining marks, with
single spaces, hyphens, apostrophes and full stops, and no two that match
alike. It checks the versions too: each writes an
entry or one of its words, has the same limits without full stops, matches no
entry or other version, and an entry keeps at most five. A list written into the
file by hand can break these rules in several places at once, so an entry or a
version can be removed whatever is wrong with the others, and such a list never
stops another setting from saving. A save names only the settings that changed.
The list is saved whole, so before each save the window reads the file again and
makes its change to the list it finds there: a word added by hand while the
window is open stays, even beside a shortcut VOCO can't use. The window draws only the first 100 entries
and 500 versions, as many as dictation reads, however long it is. The versions
have their own key, so an earlier VOCO still reads the file. Fields that older
files carry are ignored and dropped at the next save, while a settings update
that names an unknown field is refused. The directory is 0700 and the file
0600, written atomically. Each save writes the same settings to
`config.json.last`, keeping any that a later VOCO left there, and a start
rewrites it when it is missing or older than `config.json`. The settings load
every second while a window is open, so after a load couldn't write one of the
two, loads try again only a minute later. An earlier VOCO rewrites `config.json`
without the fields it doesn't know, so a load takes them back from that copy,
unless a Reset, by this VOCO or an earlier one, renamed the file after the copy
was saved; that copy is then deleted. Restored
taught versions that clash with the list are dropped. If the file doesn't
exist, VOCO copies `$XDG_CONFIG_HOME/voice/config.json` when present, whole or
not at all. When the file can't be read, the recovery panel offers Retry, Open and Reset, and the
copy never replaces it. Only Reset keeps a backup copy, and it deletes
`config.json.last` and the backups of earlier resets.

## Start at login

`login_start.rs` keeps one XDG autostart entry, `voco-login.desktop`, in
`$XDG_CONFIG_HOME/autostart`: present while `startAtLogin` is on and
`onboardingCompleted` is true, absent otherwise. The packages' entry runs
`/usr/bin/voco` with no arguments, with `TryExec` naming the same path, so a
session skips it once the package is removed, even with the snap's `voco` on
the `PATH`. Only the packages' `/usr/bin/voco`, even once an upgrade has
replaced its file, and the snap keep one; `login_start_available` tells the
renderer, which otherwise hides the switch and doesn't say at setup's end that
VOCO starts at login. A source build's entry would start the packaged VOCO, or
nothing.

Sway and Hyprland run no startup entries. `login_start_by_hand` names the one
VOCO runs in, by the variable it sets for the programs it starts (`SWAYSOCK`,
`HYPRLAND_INSTANCE_SIGNATURE`), unless the user's systemd says
`xdg-desktop-autostart.target` is active, as under a session manager that runs
the entries. The renderer then shows the line to add to the compositor's
configuration (`StartByHand.tsx`) in place of the switch and of setup's
"starts by itself". The entry is kept either way.

Rust brings the entry in step at startup, on a thread that takes the
configuration lock, and after every committed write. It rewrites nothing that
is already right, removes only its own file name, and touches the entry only
when it is a regular file the user owns. A patch that changes `startAtLogin`
changes the entry before the save and fails without saving when it can't, and
puts the entry back if the save then fails. Any other write, such as setup's
completion, only warns on a failure, so a broken autostart folder never blocks
setup; the next start tries again.

In the snap `XDG_CONFIG_HOME` is `$SNAP_USER_DATA/.config`, and the recipe's
`autostart: voco-login.desktop` app key tells snapd's session agent to start
the app from that entry; snapd ignores the program in `Exec` and keeps its
arguments, of which there are none. A login start is never a launcher click
(`activation.rs`): the entry isn't `VOCO.desktop` and lives in an `autostart`
folder, so VOCO stays in the tray. KDE Plasma's launchers start a program
through KIO, which names no entry: there a launcher click is told by a
startup ID at the start, or on Wayland an activation token, which VOCO then
removes from its environment, and by the systemd unit KIO gives VOCO. In Plasma
6 that is the service `app-VOCO@<32 hex digits>.service`. In Plasma 5, or with a
systemd older than 250, it is the scope `app-VOCO-<32 hex digits>.scope`, which
KIO moves VOCO into after the start, so the unit is read when the window first
asks. A login start runs in a unit named after `voco-login.desktop`. One that
finds VOCO running, as from a startup entry of the user's own, exits without
asking for the window (`started_at_login`).

## Update checks

After startup, and when you change the update channel, the renderer reuses
an answer younger than 6 hours from `update-cache.json`, which Rust reads and
writes. Otherwise it asks the GitHub releases API for the 12 newest releases,
with 15 seconds for the whole answer. A check that fails says why and what to do
in VOCO's own words, never the engine's. A file it can't read counts as no answer,
and an answer it can't write there is shown all the same. A check that gets no
answer, as when VOCO starts before the network is up, is asked again every
10 minutes until one comes. These
automatic checks happen only while `automaticUpdateChecks` is on: with **Only
when I choose**, none runs, and turning automatic checks back on checks at
once. **Check for updates** in Settings always asks. The check only tells you a
release exists. In the snap the Snap Store updates VOCO, so `store_updates`
tells the renderer to check nothing, and Settings shows only the installed version.

## Install update

`update_install.rs` owns Install update; the renderer only shows its stages.
`update_install_availability` offers it only where `/usr/bin/voco` is running
outside the snap and APT or DNF is present. `install_update` takes the version
the check found, refuses one that isn't newer than this build, and refuses
while the tray state says dictation is starting, recording or processing. One
install runs at a time, on its own thread, and reports each stage through
`voco:update-install` events: `downloading` (file, bytes and size),
`verifying`, `waiting` while a dictation holds the prompt back, `authorizing`,
`installing`, `installed`, `restarting`, `cancelled` or `failed` with the
reason.

`update_download.rs` fetches the three assets with libsoup, the HTTP client
WebKit already links, following redirects by hand (`allowed_redirect`), with a
30-second idle timeout and size limits, into `$XDG_STATE_HOME/voco/update/`.
Every ending clears that folder, and `clear_interrupted_install` clears it as
the installed VOCO starts, for an install that a quit or a crash interrupted.
`cancel_update_install` cancels the `gio::Cancellable` under a waiting read,
and counts until the password prompt: a Cancel chosen while the release is
checked, or waits for a dictation, stops the install too, and from the prompt on
it is refused. `update_verify.rs` holds what is shared with the root helper:
which package this installation takes, and the checks of the `gpgv` signature by
the release key's fingerprint, the signed manifest, the SHA-256 and the
package's identity.

`speech_stream` passes every recognition `start` through a gate in
`update_install.rs`, which remembers the open session until its `finish` or
`cancel`. After verifying, VOCO closes the gate unless the tray reports
dictation, a session started in the last 5 seconds (the renderer's report can
lag its start), or either was so in the last 3 seconds: the prompt takes the
keyboard, a paste can return before the app has read it, and the next dictation
often follows at once. Refused for any of these, it keeps the download and asks
the gate again every 250 ms (`close_when_quiet`), for at most 15 minutes: a
recording ends by itself after 10. From the password prompt until VOCO exits no
recognition starts; a failure opens the gate again, unless the package manager
had already replaced VOCO's program, which VOCO tells by comparing the program
that runs with the file at its path. The install's stages are one `Install` enum
behind that gate: idle, fetching, installing and installed. Once installed,
this VOCO starts no recognition and no other install, also when its restart
fails, and the same holds after a failure that left the new program on disk. Rust also keeps the last stage it reported,
which `update_install_status` returns, so the Updates page shows a running or
ended install when it opens again, until **Close** calls
`dismiss_update_install`. Then VOCO runs
`pkexec /usr/libexec/voco-update-helper <folder> <version>`. The helper
(`src/bin/voco-update-helper.rs`, built with the `update-helper` feature)
prints `VOCO-UPDATE` stage lines, which VOCO reads, and exits 10 when it
refuses, 11 when the package manager fails and 12 when the package manager
then reports another version; pkexec exits 126 when the prompt is dismissed and
127 when the action isn't allowed, as after a wrong password, or when it
couldn't ask. VOCO tells a missing polkit agent from the other causes by pkexec's
error output.
[Security](../security/README.md#install-update)
lists what the helper checks. After a successful install, VOCO waits for any
dictation to end, then starts a detached shell in a new session that waits up to
10 seconds for this process to exit and runs `/usr/bin/voco`, and exits. The
instance lock goes with the old process, so the new one starts rather than
presenting the old.

## The snap

`confinement.rs` knows VOCO runs as its snap when snapd names it `voco`
(`SNAP_NAME`). At a clean exit its `end_clipboard_helpers` kills the xclip
processes still in this run's snapd scope (`snap.voco.voco-<id>.scope` in
`/proc/<pid>/cgroup`), because snapd holds a store refresh back while any
process of the app lives. Strict confinement gives it no `/dev/uinput`, `/dev/input`,
IBus engine, systemd user manager or network, so the snap skips what needs
them: the virtual keyboard, passive evdev, the IBus listener, the retired
`voco-ydotoold.service` and the update check. On GNOME Wayland the companion
types for it once it asks for work; otherwise GNOME's RemoteDesktop portal does.

`portal.rs` runs one thread with a private main context for every portal
request, session and signal, so neither GNOME's answer nor the person answering
GNOME's dialog ever blocks GTK's thread. `portal_keys.rs` opens a keyboard-only
RemoteDesktop session with `persist_mode` 2. Setup's **Allow typing** opens the
first one without a restore token, which shows GNOME's dialog, and saves the
token GNOME returns in `remote-desktop-token` beside the config, owner-only;
each later Start returns a new one, which replaces it. The renderer calls
`begin_desktop_typing` when a desktop dictation starts, which opens a session
from the token in the background (8–90 ms on GNOME 50), and
`update_runtime_status` closes it when the dictation status returns to idle,
after Stop's last paste and space; the lock watch, a replaced renderer and exit
close it too. Only the chord that stopped the dictation keeps it open a little
longer, while GNOME still reports it down and its first repeat can come. GNOME
shows its orange remote-access icon while a session exists. Its Stop closes the
session, and so does GNOME's lock screen: the `Closed` signal clears it and asks
the renderer to stop, so the dictation ends as Stop does and copies the rest.
GNOME tells logind of the lock only after that, so the snap reads the lock when
its dictation has already ended. The renderer then says that the screen locked
if the session was closed under a recording less than five seconds before. A paste sends Shift, Insert
and their releases; one before the session has started waits up to 400 ms, then
typed nothing.

On GNOME 48 and later, which `gnome_has_shortcut_portal` tells by the
GlobalShortcuts portal that came with it, `open_typing` then calls
`ConnectToEIS` on the session, and `portal_eis.rs` follows the socket GNOME
returns on its own thread, with the `reis` crate's implementation of libei's
protocol: it connects as a sender, binds the seat's keyboard and waits for
GNOME to resume the device, about 10 ms. The paste keys then go out on that
socket, each with its frame, between `start_emulating` and `stop_emulating`.
Before Insert it reads the reported modifiers again, and when one other than
its own Shift is down it releases Shift and returns `HeldBack`:
`paste_transaction` keeps that `no-mutation`, as it does any failure whose
keyboard says it sent no Insert, so the text stays pending. A failure that may
have sent it is uncertain.
From GNOME 50 the same socket carries `ei_keyboard.modifiers` whenever the
seat's modifier state changes, from any keyboard, so `modifiers_held` knows
whether Shift, Control, Alt, Super or AltGr is down, and the paste's modifier
wait uses that in place of the timing of the shortcut's calls. GNOME 50 sends the first
such event as it resumes the keyboard, and VOCO types through the connection
only once it has one. GNOME 46 sends none, so there, and wherever the
connection is refused, its keyboard isn't ready within 2 s or no report has
come 300 ms after that, the session types with `NotifyKeyboardKeycode` and the
timing of the shortcut's calls says how long to wait for its keys. A session that has connected no
longer accepts those calls, so `open_typing` closes it and opens a plain one,
and the process doesn't ask again.

`gnome_shortcut.rs` keeps the snap's shortcut as VOCO's own entry in GNOME's
custom keyboard shortcuts, which `gnome_custom_shortcut.rs` reads and writes
through GSettings: GNOME's media keys daemon grabs the keys in the Shell and
runs the entry's command. `hold_shifted` lists a second entry, the same keys with
Shift, only while a dictation is under way. Nothing asks the person, so setup's last screen
calls `hold_gnome_shortcut` by itself, and `persist_config_patch` calls
`keep_in_step` before it applies a changed shortcut, from Settings, the tray
or setup: the entry is added or moved first, and GNOME's keys being taken, by
one of its window shortcuts or another custom shortcut, refuses the save.
Where GNOME's keyboard shortcuts don't hold the shortcut, as in an X11 session,
`drop_outdated` removes the entry and its note after the save, and the next
start on GNOME Wayland adds one for the new keys. The entry outlives the snap:
in a package `present` never counts it, and the start removes it once the
snap's launcher is gone, so the companion or VOCO's X11 grab gets the keys.
`shortcut_chord.rs` spells a shortcut for GTK (`<Control><Alt>d`) by its key's
X keysym and reads GNOME's keys back into VOCO's spelling; `setup` watches the
entry's keys and, once setup is complete, saves a change made in GNOME
Settings as VOCO's shortcut. `hold` notes beside the config, in
`gnome-shortcut`, that VOCO added its entry, and a start adds none after that.
Where setup is complete and neither the note nor the entry exists, an earlier
VOCO's setup finished without the shortcut or held it through GNOME's
GlobalShortcuts portal, and `add_once` adds it at that start.

The entry's command calls `Toggle` on VOCO's bus name with `dbus-send`, for
the press and for each repeat GNOME makes while the chord is held, about every
30 ms after the keyboard's repeat delay. `panel.rs` hands each call to
`note_bus_call`. GNOME reports no release of either key, so `Presses` tells a
repeat by its timing: one that comes when a held chord's first repeat would,
from 150 ms before to 250 ms after the repeat delay, is left open, and a timer
takes it for a press 280 ms later (`Repeat::hold_back`) unless another call
followed it. With a repeat delay under 400 ms (`ORDINARY_PRESS`) one within
100 ms of that delay is the repeat at once: an ordinary press lasts as long.
After a repeat, a call sooner than a first repeat could come is the
next. `note_bus_call` first asks
`portal_keys::modifiers_lifted_since`: while a dictation's typing session is
open, GNOME's keyboard connection says from GNOME 50 whether every modifier
was up since the last call, and a chord pressed after that is a new press
whatever its timing. One whose modifier stayed down is a repeat within 100 ms of
the first one's time, whatever the delay; the session outlives a dictation that
ends sooner for that (`end_after_the_chord`). A press toggles through
`eval_press_with_backend(…, "gnome_shortcut", …)` on GTK's thread, whose debounce
counts from the press itself. For a paste,
`modifiers_held` answers where GNOME reports the modifiers; elsewhere
`bus_held` keeps it waiting the repeat delay plus 400 ms after the last call,
and the paste's usual 1.5 s wait sends no keys while the chord counts as held:
keys under Super or Alt make another chord and paste nothing. Where the call
reaches no VOCO that knows it, the command runs `voco --toggle`, but not when
only the answer is late: VOCO has the call then, and a launch beside it would
make one press toggle twice. `note_command_press` treats a `voco --toggle`
within the repeat delay plus 400 ms of the last as a repeat, since each is a
snap launch that can arrive late; a paste waits as long after the last.

`voco --check-desktop-input` and `--check-panel` run apart from the VOCO the
companion works for, so they ask it with `CompanionAsking`, which answers any
caller; the portal path is ready when the token is saved. Until it is, setup
shows the portal step (`setupArea` `portal`); on other Wayland desktops, it
names the `.deb` or RPM instead. In X11 sessions the snap types as the
packages do, through its own X connection and `xclip`.

logind's session signals don't reach a snap, because `login-session-observe`
passes only the manager's, and `GetSessionByPID` is out of its reach, so
neither VOCO's process nor its display's names a session there. So the
snap binds the session it started in by `XDG_SESSION_ID`, or as the user's one
graphical login, and reads `LockedHint` and `Active` once a second instead of
following them. It never hears logind's request to lock. Where it follows a
session its window only could be in, one that logind no longer knows at a read
has ended too: logind's own word of that is lost while `login-session-observe`
is disconnected. It follows no desktop
screensaver and looks for no locker's process: confinement lets it neither
call a screensaver on the session bus nor receive its signals, nor read
another program's process.
It checks the session before the copy and before the keys on X11 too. Before
`login-session-observe` is connected, logind answers it with `AccessDenied`:
unlike a logind that doesn't answer, which leaves pasting allowed, a refusal
refuses each paste and the paste check, which names the `snap connect`
command. Until logind answers without refusing, each paste check finds out
again: it asks `snapctl` whether `login-session-observe` is connected, and logind
only once it is, so a refusal logs no AppArmor denial at each poll. So
`voco --check-desktop-input` sees the refusal, and a plug connected a moment
ago counts at once. The once-a-second read stops at its first refusal for the
same reason, and goes on once a paste check, or a look at the plug every ten
seconds, finds logind answering again. That first refusal, whichever question
logind refused, also stops a dictation as a lock does (`Locker::Unseen`): no lock
could stop it from then on. The one timer that reads every session the snap
follows says so once, however many there are, and the stop brings its own
sentence, since no screen locked. It never counts as a lock, so a later press
reaches the paste check, which names the `snap connect` command. A snap that
started without the plug has bound no session to read yet: its watch tries again
within a second of logind answering (`wait_for_logind`), whichever check asked,
and not only when its wait of up to 30 s is over. A try that logind answered
without naming a session to follow is repeated no sooner than elsewhere.

Until the store auto-connects `login-session-observe` and `audio-record`, a user
connects them. The voice test, Say it and the microphone test paste nothing, so
no paste check refuses them: `recording_access`, which each asks as it starts,
refuses one while logind refuses the snap, since no lock could stop it. In every
package it also refuses one while another login that may be VOCO's is locked, and
says so: the set of lockers isn't empty then, and only the first one that joins
it stops a recording. Before both it asks `snapctl is-connected audio-record`
(`microphone_access`): while the plug isn't connected, the recording fails before
any microphone opens and names `snap connect voco:audio-record`. A `snapctl` that
can't answer, as while snapd is stopped, refuses nothing, since snapd may be back
by then. Ubuntu's sound server shows the snap no microphone meanwhile, so the
answer still carries a reason, which the person reads where VOCO finds no default
microphone or a chosen one fails, rather than to connect one. A chosen one that
failed is given up, as after any failed capture, since native capture takes its
grant back. It asks the same before it connects to PipeWire, which settles what a
snap may record when it connects:
a connection opened before the plug was connected would record only silence
until VOCO restarted. So the snap lists no microphones until the plug is
connected, then connects, and the next recording works without a restart.
Where the list has no default microphone, `useNativeCaptureSettings` asks
`microphone_access` too: a plug taken away while VOCO runs is named as the
reason, and a chosen microphone stays chosen until the list is back.
Otherwise a start that takes the default asks again until two seconds after the
first list that failed or named none: a sound service that stops and starts
again drops its connections, then names no default for a moment. Later than
that, or at a second press, the person gets the answer at once.
In an X11 session, a snap that couldn't record when it started asks the sound
server nothing and leaves the recording to its window. WebKit lists its
microphones once, through its own PipeWire connection, so there a plug
connected after VOCO started needs a restart. Its remedy says to quit and reopen VOCO after `snap connect`, and a
plug connected since startup is refused with "Quit VOCO and open it again" until
VOCO restarts. The microphone test and the access retry, which Settings offers
where the window records, ask `recording_access` before they open a microphone.

snapd can update the snap under a running VOCO. The snap's AppArmor profile
allows changes only in the folder of the revision it was loaded for and in the one
every revision shares (`SNAP_USER_COMMON`), so the old
process still runs and reads but can't save a setting
or the restore token GNOME replaces at each session, which
the new VOCO would then ask for again. `confinement::replaced` compares the
folder it runs from (`SNAP`) with the `current` link beside it, which is read at
each question, and takes a missing link, as for a moment during an update, for no
answer. A replaced VOCO reports desktop input and the microphone as unavailable,
so each start is refused with `REPLACED_DETAIL`, and a refused save of the
settings gives it as the reason.

A dictation that was running loses no words. In virtual machines the old process
could neither paste nor copy from the update on, for a reason not yet known. So a
paste that fails carries whether the snap was updated (`InsertionError::updated`),
and the first that was ends the dictation as a lock does. While `current` is
missing nothing is known, and the next try of the same words asks again. Where
the microphone fails, no paste goes out any more, so the renderer asks the paste
status as the dictation ends, and the update's notice is the only one. The
renderer then moves the whole text into Review (`keep_crash_journal`) and says
**VOCO was updated** once, and the reopened VOCO has it: the journal and Review
are in the folder both may change (`confinement::shared_folder`). Up to 2026.0.82
VOCO kept them in its own revision's, and `Journal::adopt` moves what it left
there as VOCO starts. Where pastes still work, the dictation goes on, and
`finish_crash_journal`, which answers whether the snap was updated, has the same
said at its end.

The snap can't ask GNOME Shell about extensions, nor enable one, so
`panel_setup.rs` reports its companion active once it asks for work, and
otherwise `optional`, with `COMPANION_PAGE`, its page on extensions.gnome.org,
which Help offers; setup never asks for it.
snapd installs the snap's desktop entry as `voco_voco.desktop`, which
`activation.rs` counts as VOCO's launcher in the snap only.

## Logs

`RUST_LOG` controls stderr logging. Two opt-in logs write metadata only, with no
dictated text, audio or window titles:

- `VOCO_PERFORMANCE_LOG=1` writes `$XDG_STATE_HOME/voco/performance/performance.jsonl`
  (8 MiB, then one previous file), and the worker writes
  `$XDG_STATE_HOME/voco/stream-performance/worker.jsonl` (8 MiB, three backups).
- `VOCO_HOTKEY_TRACE=1` writes `$XDG_STATE_HOME/voco/hotkey-trace.jsonl`
  (8 MiB, then one previous file).

With both off, the renderer sends no dictation traces or delivery quality
records.

## State machines and their models

The state machines below hold their stage in one enum or union, tested beside
it. Not every lifecycle does yet: `DictationStream` keeps its own in flags.
[specs/tla](../../specs/tla/README.md) holds TLA+ models of the ones whose
cases are easy to miss, each checked with TLC by `scripts/check-specs.sh`:

| Model | Code | What TLC checks |
| --- | --- | --- |
| `DictationSession` | `dictationSession.ts`, driven by `dictationRecording.ts`, `useDictation.ts` and `App.tsx` | A Stop or a cancel asked of a session, also while it starts, never leaves it recording, and the session ends. A start asked for while it stops runs, or something the person did or was told drops it; behind the screen lock nothing records or waits to |
| `NativeCapture` | `nativeCapture.ts` | Polling starts only at activation, one report of an interruption, and a stopped capture is a complete one |
| `UpdateCheck` | `updateCheckCoordinator.ts` | "Checking" is never left on screen once every check has ended, whatever order they end in |
| `UpdateInstall` | `Install` and `Gate` in `update_install.rs` | An accepted Cancel stops the install, no recognition starts at the prompt or after, and installed is final |
| `CommandCalls` | `CommandTrain`, `admit_toggle` and `command_repeats_evdev` in `shortcut_arbitration.rs` | A held key bound to `voco --toggle` toggles once, every tap toggles, no call toggles twice, and neither does a press that another route reports within the debounce, or that evdev reads and the command reports within 400 ms |
| `ShortcutPresses` | `Presses` in `gnome_shortcut.rs` | Every press of the snap's GNOME shortcut toggles once, however soon after the last and however long it is held, also when GNOME delivers it twice; at most once more when its first repeat comes late or, unless the repeat delay is as short as an ordinary press, it is let go right after one |

A model covers the decisions of its state machine, not the code around it:
timers, IPC and the desktop are its environment, written down as assumptions in
the model.

## Design decisions

- **Tauri.** Rust holds OS authority (processes, sockets, files, D-Bus), while
  the interface stays a small web app in the system WebKitGTK.
- **Local CPU Nemotron.** Dictation works offline and needs no account or GPU.
  The worker stays loaded between recordings, so a recording starts without
  loading the model. The cost is an x86-64 floor with AVX2, FMA and F16C.
- **Paste instead of typed keys.** One Shift+Insert works across GTK, Qt,
  Chromium, Firefox, Electron and terminals, for any Unicode text. Control
  characters become spaces, so VOCO never submits a form or command.
- **VOCO's own virtual keyboard on Wayland.** A two-key uinput device in the
  app needs no daemon, socket or service, and the package's `uaccess` rule
  limits `/dev/uinput` to the user of the active local session, without a group.
- **The companion's keys on GNOME.** Typing inside the Shell needs no device to
  settle, no portal dialog and no screen-sharing indicator. CI's companion suite
  holds it within 1 ms of Mutter's RemoteDesktop API at the median and 2 ms at
  the 99th percentile. Elsewhere on Wayland VOCO's own keyboard types, or
  Hyprland's keys, or VOCO's keyboard in Sway, and in the snap GNOME's portal,
  whenever the companion isn't attached.
- **xclip through XWayland on GNOME and Cinnamon.** Both lack the wlroots
  data-control protocol, and `wl-copy`'s temporary focus surface can stall under
  focus-stealing prevention. XWayland bridges the clipboard without a focus-taking
  surface, so on either, with a `DISPLAY`, VOCO sets both selections through xclip. Keys still
  go through the companion, GNOME's portal in the snap, or VOCO's virtual
  keyboard.
- **No focus probe or per-app routing.** Each chunk goes to whatever has focus
  when it is ready. One path for every app is simpler to reason about than
  guessing a destination.
- **Explicit Review.** Recovered text may already be partly in an app, so VOCO
  never opens, pastes or retries it for you.
