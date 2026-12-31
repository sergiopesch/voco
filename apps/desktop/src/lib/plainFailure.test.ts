import { expect, it } from "vitest";
import { microphoneFailure, recognitionFailure } from "@/lib/plainFailure";
import recorder from "../../src-tauri/native/native_capture_pulse.c?raw";

const reasons = [...recorder.matchAll(/\bfail\(\w+, ?"([^"]+)"/g)].map((match) => match[1]!);
const generic = microphoneFailure("a reason nobody has met");

it("never shows a person the recorder's own name for a failure", () => {
  expect(reasons).toContain("source-removed");
  expect(reasons.filter((reason) => microphoneFailure(reason) === reason)).toEqual([
    "VOCO couldn't verify the selected microphone. Choose it again in Settings.",
    "The sound server couldn't provide the required audio format (16-bit stereo at 44,100 Hz).",
  ]);
});

it("says what each of the recorder's failures means, except those a person can do nothing particular about", () => {
  expect(reasons.filter((reason) => microphoneFailure(reason) === generic).sort()).toEqual([
    "operation-capacity-exceeded", "operation-create-failed", "record-connect-failed",
    "source-list-limit", "source-text-limit", "stream-create-failed",
  ]);
});

it("says what a recognition failure means, and passes on what was written for the person", () => {
  expect(["worker response timed out", "worker warm-up timed out", "worker spawn failed", "worker closed output"].map(recognitionFailure)).toEqual([
    "Speech recognition stopped answering. Closing busy programs can help.",
    "Speech recognition took too long to start. Closing busy programs can help.",
    "VOCO couldn't start its speech recognition. If it happens again, install VOCO again.",
    "Speech recognition stopped unexpectedly. If it happens again, restart VOCO.",
  ]);
  const behind = "Recognition fell more than three seconds behind, so VOCO stopped transcribing.";
  expect(recognitionFailure(new Error(behind))).toBe(behind);
});
