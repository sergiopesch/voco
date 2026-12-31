import { invoke } from "@tauri-apps/api/core";
import { errorMessage } from "@/lib/dictationRecovery";

export type CaptureBackendMode = "pending" | "webkit" | "native";

export interface NativeCaptureSource {
  selectionToken: string;
  name: string;
  label: string;
  index: number;
  objectSerial: string | null;
  isMonitor: boolean;
}

export interface NativeCaptureSourceList {
  revision: string;
  sources: NativeCaptureSource[];
  defaultSelectionToken: string | null;
  /** The microphone the person chose, which Rust remembers for a page that
   * replaces another. No source has the token once that microphone is gone. */
  chosenSelectionToken?: string | null;
}

/** The system default microphone, if it is one VOCO can record from. */
export function defaultNativeSource(list: NativeCaptureSourceList | null): NativeCaptureSource | null {
  return list?.sources.find((source) =>
    source.selectionToken === list.defaultSelectionToken && source.objectSerial && !source.isMonitor) ?? null;
}

/** What a start with no microphone chosen does about the one VOCO holds: keep
 * it while it is still the system default, take the default that replaced it,
 * or stop because the system has no default VOCO can record from. */
export type DefaultSourceStep =
  | { kind: "keep" }
  | { kind: "take"; source: NativeCaptureSource }
  | { kind: "unavailable" };

export function defaultSourceStep(
  list: NativeCaptureSourceList,
  held: NativeCaptureSource | null,
): DefaultSourceStep {
  const source = defaultNativeSource(list);
  if (!source) return { kind: "unavailable" };
  return held?.selectionToken === source.selectionToken ? { kind: "keep" } : { kind: "take", source };
}

const DISCONNECTED = "The microphone disconnected or stopped capturing audio.";
const NO_AUDIO = "The microphone sent no audio.";
const SERVER_STOPPED = "The sound server stopped or restarted.";
const AUDIO_MISSED = "VOCO missed part of the audio.";
const CAPTURE_REASONS: Record<string, string> = {
  "source-removed": DISCONNECTED,
  "source-missing": DISCONNECTED,
  "source-moved": DISCONNECTED,
  "source-suspended": DISCONNECTED,
  "source-suspended-at-start": DISCONNECTED,
  "source-identity-changed": DISCONNECTED,
  "stream-failed": DISCONNECTED,
  "stream-terminated": DISCONNECTED,
  "capture-first-audio-timeout": NO_AUDIO,
  "startup-timeout": NO_AUDIO,
  "audio-server-disconnected": SERVER_STOPPED,
  "server-identity-changed": SERVER_STOPPED,
  "audio-hole": AUDIO_MISSED,
  "capture-duration-deficit": AUDIO_MISSED,
  "capture-queue-overflow": AUDIO_MISSED,
  "server-overflow": AUDIO_MISSED,
};

/** Why the recorder failed, as a person reads it. native_capture_pulse.c names
 * its failures with short codes, such as source-removed, which only the log
 * keeps; any other message is already a sentence and stays. */
export function captureReason(reason: string): string {
  if (!/^[a-z]+(-[a-z]+)+$/.test(reason)) return reason;
  return CAPTURE_REASONS[reason] ?? "VOCO couldn't use the microphone.";
}

function checkedSource(value: unknown): NativeCaptureSource {
  if (!value || typeof value !== "object") throw new Error("Invalid native microphone response.");
  const source = value as NativeCaptureSource;
  if (typeof source.selectionToken !== "string" || !source.selectionToken ||
      typeof source.name !== "string" || !source.name || typeof source.label !== "string" ||
      !Number.isSafeInteger(source.index) || source.index < 0 ||
      (source.objectSerial !== null && typeof source.objectSerial !== "string") ||
      typeof source.isMonitor !== "boolean") {
    throw new Error("Invalid native microphone identity.");
  }
  return source;
}

export async function nativeCaptureEnabled(): Promise<boolean> {
  const result = await invoke<unknown>("native_capture_capabilities");
  if (!result || typeof result !== "object" || !("enabled" in result) ||
      typeof result.enabled !== "boolean") throw new Error("Capture backend could not be verified.");
  return result.enabled;
}

export async function listNativeCaptureSources(): Promise<NativeCaptureSourceList> {
  const result = await invoke<NativeCaptureSourceList>("native_capture_list_sources")
    .catch((error) => { throw new Error(captureReason(errorMessage(error)), { cause: error }); });
  if (!result || typeof result.revision !== "string" || !Array.isArray(result.sources) ||
      result.sources.length > 256 ||
      (result.defaultSelectionToken !== null && typeof result.defaultSelectionToken !== "string") ||
      (result.chosenSelectionToken != null && typeof result.chosenSelectionToken !== "string")) {
    throw new Error("Invalid native microphone list.");
  }
  const sources = result.sources.map(checkedSource);
  if (new Set(sources.map((source) => source.selectionToken)).size !== sources.length ||
      (result.defaultSelectionToken !== null &&
       !sources.some((source) => source.selectionToken === result.defaultSelectionToken))) {
    throw new Error("Native microphone list contains conflicting identities.");
  }
  return { ...result, sources };
}

/** `chosen` says whether the person picked it, or a start took the default. */
export async function selectNativeCaptureSource(selectionToken: string, chosen: boolean): Promise<NativeCaptureSource> {
  const source = checkedSource(await invoke<unknown>("native_capture_select_source", {
    selectionToken,
    acknowledged: true,
    chosen,
  }));
  if (source.selectionToken !== selectionToken) throw new Error("Native microphone selection changed.");
  return source;
}
