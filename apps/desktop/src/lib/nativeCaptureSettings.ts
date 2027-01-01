import { invoke } from "@tauri-apps/api/core";
import { microphoneFailure } from "./plainFailure";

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

/** The recorder answers a failure in its own words; the person reads these. */
function plainly(error: unknown): never {
  throw new Error(microphoneFailure(error));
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
  const result = await invoke<unknown>("native_capture_capabilities").catch(plainly);
  if (!result || typeof result !== "object" || !("enabled" in result) ||
      typeof result.enabled !== "boolean") throw new Error("Capture backend could not be verified.");
  return result.enabled;
}

export async function listNativeCaptureSources(): Promise<NativeCaptureSourceList> {
  const result = await invoke<NativeCaptureSourceList>("native_capture_list_sources").catch(plainly);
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
  }).catch(plainly));
  if (source.selectionToken !== selectionToken) throw new Error("Native microphone selection changed.");
  return source;
}
