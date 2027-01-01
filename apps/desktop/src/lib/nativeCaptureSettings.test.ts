import { describe, expect, it, vi } from "vitest";
const ipc = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({ invoke: ipc }));
import { defaultSourceStep, listNativeCaptureSources, selectNativeCaptureSource, type NativeCaptureSource, type NativeCaptureSourceList } from "@/lib/nativeCaptureSettings";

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

describe("the microphone list", () => {
  // Every start asks for it first, and Settings shows it.
  it("says in a sentence why it can't be read", async () => {
    ipc.mockRejectedValueOnce("Existing per-user Pulse socket unavailable");
    await expect(listNativeCaptureSources()).rejects.toThrow(
      "VOCO couldn't find PipeWire's PulseAudio service. Check that pipewire-pulse is installed and running, then try again.");
    ipc.mockRejectedValueOnce("source-list-failed");
    await expect(listNativeCaptureSources()).rejects.toThrow("VOCO couldn't use the microphone. Try again.");
  });

  // Settings selects from it, and so does a start that takes the system default.
  it("says in a sentence why a microphone can't be selected", async () => {
    ipc.mockRejectedValueOnce("Source selection is stale");
    await expect(selectNativeCaptureSource("token-headset")).rejects.toThrow(
      "The microphone list changed. Choose Refresh devices in Settings, then try again.");
    ipc.mockRejectedValueOnce("Native capture command deadline exceeded");
    await expect(selectNativeCaptureSource("token-headset")).rejects.toThrow("VOCO couldn't use the microphone. Try again.");
    ipc.mockResolvedValueOnce(headset);
    await expect(selectNativeCaptureSource("token-headset")).resolves.toBe(headset);
  });
});
