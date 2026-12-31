import { CAPTURE_TAIL_UNCONFIRMED } from "@/lib/audioCaptureFlush";

/** Why the voice test failed; its audio is not kept. */
export interface DictationRecovery {
  reason: string;
}

/** Both capture paths stop a recording normally after this long. */
export const MAX_RECORDING_SECONDS = 600;

// Cap source capture independently of device rate, including unusually high-rate devices.
export const MAX_CAPTURE_SAMPLES = 32 * 1024 * 1024; // 128 MiB of Float32 source audio.

export function captureSampleLimit(sampleRate: number, maximumSeconds = MAX_RECORDING_SECONDS): number {
  return Math.min(Math.floor(sampleRate * maximumSeconds), MAX_CAPTURE_SAMPLES);
}

export function errorMessage(error: unknown): string {
  if (typeof error === "object" && error !== null && "message" in error) {
    return String(error.message);
  }
  return String(error);
}

/** Ends a message with exactly one terminator so text can follow it. */
export function sentence(message: string): string {
  const text = message.trim().replace(/\.+$/, "");
  if (!text) return "";
  return /[!?…]$/.test(text) ? text : `${text}.`;
}

/** What went wrong with VOCO's own recorder, for the person, by the names it
 * has in native_capture_pulse.c, native_capture/ and nativeCapture.ts. */
const NATIVE_CAPTURE_FAILURES: ReadonlyArray<readonly [string, readonly string[]]> = [
  ["The microphone disconnected or changed. Check its connection, then try again.", [
    "source-removed", "source-missing", "source-moved", "source-identity-changed", "stream-failed", "stream-terminated",
    "Selected source disappeared", "Selected source became stale; select it again", "Source not in catalog",
    "Native microphone selection is not acknowledged",
  ]],
  ["The microphone stopped sending audio. Check its connection and your sound settings, then try again.", [
    "capture-first-audio-timeout", "capture-duration-deficit", "source-suspended", "source-suspended-at-start",
    "Native microphone stopped delivering audio",
  ]],
  ["VOCO couldn't keep up with the microphone, so some audio was lost. Close busy programs, then try again.", [
    "audio-hole", "server-overflow", "capture-queue-overflow", "Renderer drain lease expired",
  ]],
  ["The sound server stopped or restarted. Check that sound works in other apps, then try again.", [
    "audio-server-disconnected", "server-identity-changed", "server-connect-failed",
    "Existing per-user Pulse socket unavailable", "Pulse socket identity is invalid",
  ]],
  ["The microphone didn't start in time. Check its connection and your sound settings, then try again.", [
    "startup-timeout", "Native startup deadline exceeded",
  ]],
  [CAPTURE_TAIL_UNCONFIRMED, [
    "stop-timeout", "cork-failed", "timing-barrier-failed", "Native stop boundary was not acknowledged",
    "Native capture tail unconfirmed", "Native capture stop/drain deadline exceeded",
  ]],
];

/** A native capture failure as a sentence that says what to do. The recorder's
 * own names stay in the log, and what it already says as a sentence stands. */
export function nativeCaptureProblem(error: unknown): string {
  const failure = errorMessage(error);
  if (failure.endsWith(".")) return failure;
  return NATIVE_CAPTURE_FAILURES.find(([, names]) => names.includes(failure))?.[0]
    ?? "VOCO couldn't use the microphone. Try again. If that doesn't help, quit VOCO and open it again.";
}
