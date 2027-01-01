import { describe, expect, it, vi } from "vitest";
import {
  defaultSourceStep, listNativeCaptureSources, selectNativeCaptureSource,
  type NativeCaptureSource, type NativeCaptureSourceList,
} from "@/lib/nativeCaptureSettings";

const invoke = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({ invoke }));

const builtIn: NativeCaptureSource = {
  selectionToken: "token-built-in", name: "built-in", label: "Digital Microphone", index: 1, objectSerial: "59", isMonitor: false,
};
const headset: NativeCaptureSource = {
  selectionToken: "token-headset", name: "headset", label: "Headset Microphone", index: 2, objectSerial: "58", isMonitor: false,
};
const monitor: NativeCaptureSource = {
  selectionToken: "token-monitor", name: "speaker.monitor", label: "Monitor of Speaker", index: 3, objectSerial: "57", isMonitor: true,
};

function list(defaultSelectionToken: string | null, sources = [builtIn, headset, monitor]): NativeCaptureSourceList {
  return { revision: "1", sources, defaultSelectionToken };
}

describe("the microphone of a start with none chosen", () => {
  it("is the system default when VOCO holds none yet", () => {
    expect(defaultSourceStep(list("token-built-in"), null)).toEqual({ kind: "take", source: builtIn });
  });

  it("stays the one VOCO holds while that is still the system default", () => {
    expect(defaultSourceStep(list("token-built-in"), builtIn)).toEqual({ kind: "keep" });
  });

  // The fault this guards: VOCO kept the default of its first dictation until
  // it quit, so a headset that became the default later was never recorded.
  it("is the headset once the system default moved to it, not the one an earlier start took", () => {
    expect(defaultSourceStep(list("token-headset"), builtIn)).toEqual({ kind: "take", source: headset });
  });

  it("is the new default when the one VOCO held is gone", () => {
    expect(defaultSourceStep(list("token-built-in", [builtIn, monitor]), headset)).toEqual({ kind: "take", source: builtIn });
  });

  it("is none while the system's default can't be recorded, whatever VOCO holds", () => {
    expect(defaultSourceStep(list(null), builtIn)).toEqual({ kind: "unavailable" });
    expect(defaultSourceStep(list("token-monitor"), builtIn)).toEqual({ kind: "unavailable" });
    expect(defaultSourceStep(list("token-built-in", [{ ...builtIn, objectSerial: null }, headset]), headset)).toEqual({ kind: "unavailable" });
  });
});

describe("a microphone list or choice the recorder refuses", () => {
  // Settings shows both, and every start asks for the list first.
  it("says in plain words what happened and what to do", async () => {
    invoke.mockRejectedValueOnce("source-list-failed").mockRejectedValueOnce("Source selection is stale");
    await expect(listNativeCaptureSources()).rejects.toThrow(
      /^VOCO can't reach your system's sound server\. Try again in a moment\. If that doesn't help, sign out and back in\.$/);
    await expect(selectNativeCaptureSource("token-headset", true)).rejects.toThrow(
      /^The microphone list changed\. Choose Refresh devices in Settings, then try again\.$/);
    invoke.mockResolvedValueOnce(headset);
    await expect(selectNativeCaptureSource("token-headset", true)).resolves.toBe(headset);
  });
});
