import { expect, it } from "vitest";
import { microphoneFailure } from "@/lib/plainFailure";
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
