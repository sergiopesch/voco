---
paths:
  - "apps/desktop/src-tauri/src/native_capture_commands.rs"
  - "apps/desktop/src-tauri/src/native_capture/**"
  - "apps/desktop/src-tauri/native/**"
  - "apps/desktop/public/audio-processor.js"
  - "apps/desktop/src/lib/{audio,capture,nativeCapture,primedStream,desktopCaptureTail,microphoneRefresh}*.ts"
  - "apps/desktop/src/hooks/{useDictation,useNativeCaptureSettings}.ts"
  - "apps/desktop/src/components/NativeMicrophoneSettings*.tsx"
  - "scripts/*native-capture*"
---

# Capture

Recording from the microphone, by VOCO's own recorder or the window's.

## Which recorder

- Capture is VOCO's own recorder, native Pulse/PipeWire, wherever it can record
  from the sound server: in every Wayland session, and in an X11 session whose
  sound server is PipeWire's PulseAudio service.
  - An X11 session asks once, at startup and off the main thread, whether the
    server's sources carry the PipeWire serial native capture records by
    (`native_capture_commands.rs`), again every 200 ms for at most 3 s while no
    server lists a source. PulseAudio itself gives none, so there, and where
    nothing answers in time, the window records through a WebKit AudioWorklet,
    as every X11 session's did before.
  - A snap that couldn't record as it started asks nothing, and its window
    records. `VOCO_WINDOW_CAPTURE=1` names the window's capture for an X11
    session and `VOCO_DEV_NATIVE_CAPTURE=1` VOCO's own, without asking.
  - Never move a session to the window's capture to fix something else: in
    WebKitGTK 2.52 its capture pipeline can crash the web process when a stream
    stops while the pipeline's thread is stalled, which the page can't prevent;
    where WebKit records through its Pulse source it follows the system's
    default microphone by itself, and opened a stopped capture again once the
    default had changed, a recording stream that stayed open until VOCO quit;
    and the page's audio context keeps a playback stream, and with it the sound
    card, running while VOCO is idle.

## Continuity

- Native Pulse ticks drain ready transport events within bounded work and time.
  Pulse's playback overflow callback doesn't report recording drops, so keep the
  bounded duration-deficit guard and the complete-reference waveform tests;
  healthy local ACKs alone don't prove source continuity.
- Audio from the unverified ScriptProcessor fallback never enters automatic
  delivery.

## Which microphone

- Select the default microphone automatically only on an explicit Start test,
  Say it or recording when no microphone is chosen. No idle recording, and no
  silent device switching during capture.
  - With native capture each of those starts reads the system's default again
    (`defaultSourceStep`): the one VOCO took for an earlier start is nobody's
    choice, and kept past a change of the default it left a headset that became
    the default later unheard until VOCO quit.
  - Each read asks a connection to the sound server made for it
    (`default_lookup`), never the capture worker's own, which lasts: PipeWire's
    Pulse server answers each connection from that connection's copy of the
    default, and PipeWire sends a change of it to no connection that exists
    while another client is connecting. The worker's connection then named the
    earlier default until the default changed again, and every dictation
    recorded that microphone. Its answer stands only where no other connection
    opens.
  - A microphone the person chose stays until VOCO quits or it disappears.
  - Where the window captures, a shortcut pressed while VOCO launches opens the
    microphone stream ahead of its start: a start that fails before its capture
    closes that stream, and one that no start took within 5 s is closed
    (`primedStream.ts`).
  - Where the window captures, the default is the sound server's default source:
    VOCO asks for its label (`default_microphone_label`) and opens the WebKit
    device of that label, since WebKit left to itself opens the first device it
    lists, whichever the system's default is. Where WebKit lists no device of
    that label, as for a virtual source, WebKit chooses.
  - The trace says only whether the default was found, never its label.

## The window's recorder

- Where the window captures, every microphone request asks WebKit for 44.1 kHz
  (`CAPTURE_SAMPLE_RATE` in `audioInput.ts`), the rate its audio graph runs at
  and the one its Pulse source gives unasked. Asked for no rate, WebKit names
  none to its capture source, and the PipeWire source of PipeWire 1.4, which
  Debian 13 ships, then settles on 1 Hz: the stream opens and carries silence,
  and VOCO recognizes nothing. The rate is only ever `ideal`, and each fallback
  keeps it: only the last resort, after a microphone refused it too, asks for a
  microphone and nothing else.
- Where the window captures, no microphone stream is stopped within 250 ms of
  its start. `stopMicrophoneStream` in `audioInput.ts` is the only code that
  stops one, and lint refuses any other.
  - GStreamer's base source leaves the end of a flush to its streaming thread,
    which carries it out when it next reads (`pending_unlock_stop`), with no
    lock against a flush that comes in between. A stop at the moment of the
    start lands there: it sets the PipeWire source flushing, the streaming
    thread clears that and waits for a buffer its stopped stream never gives,
    and WebKit's main thread waits for that thread. The window then answers
    nothing until VOCO is quit, and one microphone stream stays open.
  - WebKit names its microphones only once one has been opened, so with none
    chosen the first start of a page opens the one WebKit chooses, and stopped
    it at once: about one start in a hundred hung there. That stream now asks
    for the rate like every other.
  - A stream to stop sooner, that one or a cancelled start's, stays open,
    unread, until it is 250 ms old, while the default microphone opens beside
    it.

## The capture audit

- The developer capture audit needs all three flags (`VOCO_DEV_NATIVE_CAPTURE`,
  `VOCO_DEBUG_CAPTURE_AUDIO`, `VOCO_DEBUG_NATIVE_CAPTURE`) and completed private
  bundles; wait for their COMMIT receipts before ending an audited test process.
