import { expect, it } from "vitest";
import { microphoneFailure, recognitionFailure } from "@/lib/plainFailure";
import recorder from "../../src-tauri/native/native_capture_pulse.c?raw";
import worker from "../../src-tauri/src/native_capture/mod.rs?raw";
import backend from "../../src-tauri/src/native_capture/pulse.rs?raw";
import renderer from "./nativeCapture.ts?raw";

const reasons = [...recorder.matchAll(/\bfail\(\w+, ?"([^"]+)"/g)].map((match) => match[1]!);
const generic = microphoneFailure("a reason nobody has met");

it("never shows a person the recorder's own name for a failure", () => {
  // One written in another way would pass unseen.
  expect(reasons).toHaveLength([...recorder.matchAll(/\bfail\(\w+,/g)].length);
  for (const reason of ["source-removed", "stream-failed", "computer-slept"]) expect(reasons).toContain(reason);
  expect(reasons.filter((reason) => microphoneFailure(reason) === reason)).toEqual([
    "VOCO couldn't verify the selected microphone. Choose it again in Settings.",
    "The sound server couldn't provide the required audio format (16-bit stereo at 44,100 Hz). Try another input in Settings.",
  ]);
  for (const reason of reasons) {
    // What happened, then what to do, each a sentence.
    expect(microphoneFailure(reason), reason).toMatch(/^[A-Z].*\. [A-Z].*\.$/);
    // One that doesn't fit the shim's vc_status.error would be no failure at all.
    expect(new TextEncoder().encode(reason).length, reason).toBeLessThan(128);
  }
});

it("says what each of the recorder's failures means, except those a person can do nothing particular about", () => {
  expect(reasons.filter((reason) => microphoneFailure(reason) === generic).sort()).toEqual([
    "operation-capacity-exceeded", "operation-create-failed", "record-connect-failed",
    "source-list-limit", "source-text-limit", "stream-create-failed",
  ]);
});

it.each([
  // The window's own five seconds for a start begin before Rust's, so they are the ones that run out.
  { names: ["startup-timeout", "Native startup deadline exceeded", "Native capture start timed out"], words: "The microphone sent no audio." },
  // The sound server refuses to describe a source that is gone.
  { names: ["source-removed", "source-recheck-failed", "Selected source disappeared"], words: "The microphone was disconnected or stopped working." },
  { names: ["audio-server-disconnected", "Source enumeration unavailable"], words: "VOCO can't reach your system's sound server." },
  // Sound may work in every other app, as in a Sway session without pipewire-pulse.
  { names: ["Existing per-user Pulse socket unavailable", "Pulse socket identity is invalid", "Native capture requires a PipeWire source identity; check that PipeWire and its Pulse compatibility service are running"],
    words: "VOCO couldn't find PipeWire's PulseAudio service." },
  { names: ["Source selection is stale"], words: "The microphone list changed." },
])("knows failures by the names native capture gives them: $words", ({ names, words }) => {
  for (const name of names) {
    expect([recorder, worker, backend, renderer].join()).toContain(`"${name}"`);
    expect(microphoneFailure(name)).toContain(words);
  }
});

it("says what a recognition failure means, and passes on what was written for the person", () => {
  expect(recognitionFailure(new Error("Unexpected recognizer response"))).toBe("Speech recognition stopped unexpectedly. Start again.");
  const behind = "Recognition fell more than three seconds behind, so VOCO stopped transcribing.";
  expect(recognitionFailure(new Error(behind))).toBe(behind);
});
