import { CAPTURE_TAIL_UNCONFIRMED } from "./audioCaptureFlush";
import { errorMessage } from "./dictationRecovery";

// What VOCO's own recorder calls each failure (native_capture_pulse.c,
// native_capture/ and nativeCapture.ts), under what it means to the person.
// The log keeps the recorder's own words.
const MICROPHONE_FAILURES: Record<string, string[]> = {
  "The microphone was disconnected or stopped working. Check its connection, then try again.": [
    "source-removed", "source-missing", "source-moved", "source-identity-changed", "stream-failed", "stream-terminated",
    // The sound server refuses to describe a source that is gone.
    "source-recheck-failed",
    "Source not in catalog", "Selected source disappeared", "Selected source became stale; select it again",
  ],
  // Also told where a start takes the system's default microphone.
  "The microphone list changed. Choose Refresh devices in Settings, then try again.": ["Source selection is stale"],
  "Your system has paused the microphone. Check your sound settings, then try again.": ["source-suspended", "source-suspended-at-start"],
  "The microphone sent no audio. Check its connection and your sound settings, then try again.": [
    "capture-first-audio-timeout", "startup-timeout", "uncork-failed",
    "Native startup deadline exceeded", "Native capture start timed out", "Native microphone stopped delivering audio",
  ],
  "Your computer went to sleep, so VOCO stopped listening. Start again.": ["computer-slept"],
  "Some of the microphone's audio was lost. Try again. If it happens again, close busy programs.": [
    "capture-duration-deficit", "capture-queue-overflow", "server-overflow", "audio-hole", "readable-failed", "peek-failed",
    "drop-failed", "invalid-block-extent", "Renderer drain lease expired",
  ],
  "VOCO can't reach your system's sound server. Try again in a moment. If that doesn't help, sign out and back in.": [
    "audio-server-disconnected", "server-connect-failed", "server-info-failed", "server-identity-changed",
    "subscription-failed", "source-list-failed", "mainloop-failed",
    "Default source look-up unavailable", "Source enumeration unavailable",
  ],
  "VOCO couldn't find PipeWire's PulseAudio service. Check that pipewire-pulse is installed and running, then try again.": [
    "Existing per-user Pulse socket unavailable", "Pulse socket identity is invalid",
    "Native capture requires a PipeWire source identity; check that PipeWire and its Pulse compatibility service are running",
  ],
  [CAPTURE_TAIL_UNCONFIRMED]: [
    "cork-failed", "timing-barrier-failed", "stop-timeout", "stopped-before-ready",
    "Native stop boundary was not acknowledged", "Native capture tail unconfirmed", "Native capture stop/drain deadline exceeded",
  ],
};
const MICROPHONE_FAILED = "VOCO couldn't record from the microphone. Try again. If it happens again, choose a microphone in Settings.";

/** A failure's message where it was written for a person, which ends as a
 * sentence does. The recorder's codes and internal errors never do. */
function written(message: string): string | null {
  return /[.!?…]$/.test(message) ? message : null;
}

/** What a person reads when VOCO's own recorder or its microphone list fails. */
export function microphoneFailure(error: unknown): string {
  const message = errorMessage(error);
  return written(message)
    ?? Object.entries(MICROPHONE_FAILURES).find(([, reasons]) => reasons.includes(message))?.[0]
    ?? MICROPHONE_FAILED;
}

/** What a person reads when the browser engine, by its name for the error, opens
 * no microphone for VOCO's window. With none connected WebKitGTK refuses even a
 * request without constraints as an OverconstrainedError. */
export function windowMicrophoneFailure(name: string): string {
  switch (name) {
    case "NotAllowedError": return "Microphone access denied. Check system permissions, then try recording again.";
    case "NotFoundError":
    case "OverconstrainedError": return "No microphone found. Connect a microphone, then try recording again.";
    case "NotReadableError": return "Microphone could not be read; it may be busy. Close other programs that use the microphone, or choose another one in Settings.";
    default: return MICROPHONE_FAILED;
  }
}

/** What a person reads when recognition fails. Rust words the speech worker's
 * failures (speech_stream.rs), so only the window's own checks need words here:
 * those Rust has for a session that broke off. */
export function recognitionFailure(error: unknown): string {
  return written(errorMessage(error)) ?? "Speech recognition stopped unexpectedly. Start again.";
}
