import { useCallback, useEffect, useRef, useState } from "react";
import { useStore } from "@/store/useStore";
import { isDictationActive } from "@/lib/activityMode";
import { errorMessage } from "@/lib/dictationRecovery";
import { microphoneAccess, showNotification } from "@/lib/tauri";
import {
  defaultNativeSource,
  defaultSourceStep,
  listNativeCaptureSources,
  nativeCaptureEnabled,
  selectNativeCaptureSource,
  type CaptureBackendMode,
  type NativeCaptureSource,
  type NativeCaptureSourceList,
} from "@/lib/nativeCaptureSettings";

/** True of a microphone that was unplugged, and of one whose sound server
 * restarted, which may be the system default itself. */
const CHOICE_REPLACED = "VOCO lost its connection to the microphone you chose and is using the system default. To go back to yours, choose it again in Settings.";

export interface NativeMicrophoneControls {
  mode: CaptureBackendMode;
  sources: NativeCaptureSourceList | null;
  selected: NativeCaptureSource | null;
  /** The person picked `selected`; otherwise it is the system default a start took. */
  chosen: boolean;
  busy: boolean;
  error: string | null;
  initialize: () => Promise<void>;
  refresh: () => Promise<void>;
  select: (token: string) => Promise<boolean>;
  /** Go back from a chosen microphone to the system default. */
  followDefault: () => Promise<boolean>;
  ensureDefault: (replaceChoice?: boolean) => Promise<void>;
}

/** Why a list has no default microphone, where the snap's microphone permission
 * is the reason: without it the list is empty, however many are connected. */
async function refusedPermission(list: NativeCaptureSourceList): Promise<string | null> {
  if (defaultNativeSource(list)) return null;
  const access = await microphoneAccess().catch(() => null);
  return access?.allowed === false ? access.detail ?? null : null;
}

/** How long a start looks for a default microphone, asking again every
 * `DEFAULT_GAP_MS`. */
const DEFAULT_WAIT_MS = 2_000;
const DEFAULT_GAP_MS = 200;

/** The microphones for a start that takes the system's default one. A sound
 * service that has just restarted has no default, or no microphone at all, for
 * a moment, so one that names none is asked again. */
async function listAwaitingDefault(): Promise<NativeCaptureSourceList> {
  const waitUntil = performance.now() + DEFAULT_WAIT_MS;
  let list = await listNativeCaptureSources();
  if (await refusedPermission(list)) return list;
  while (!defaultNativeSource(list) && performance.now() < waitUntil) {
    await new Promise((resolve) => setTimeout(resolve, DEFAULT_GAP_MS));
    list = await listNativeCaptureSources();
  }
  return list;
}

export function useNativeCaptureSettings(): NativeMicrophoneControls {
  const mode = useStore((state) => state.captureBackendMode);
  const selected = useStore((state) => state.nativeCaptureSource);
  const chosen = useStore((state) => state.nativeCaptureSourceChosen);
  const [sources, setSources] = useState<NativeCaptureSourceList | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);
  const request = useRef(0);
  // How many starts are taking the system's default microphone right now.
  const takingDefault = useRef(0);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; request.current += 1; };
  }, []);

  const refresh = useCallback(async () => {
    const state = useStore.getState();
    if (state.captureBackendMode !== "native" || ["recording", "processing"].includes(state.status)) return;
    // That start lists the microphones itself. A list from here, as each time
    // the devices change, would take over from it and refuse it.
    if (takingDefault.current > 0) return;
    const id = ++request.current;
    setBusy(true);
    try {
      const next = await listNativeCaptureSources();
      const refused = await refusedPermission(next);
      if (!mounted.current || request.current !== id) return;
      setSources(next);
      // A chosen microphone isn't gone, and is still the choice once the
      // permission is back.
      if (refused) return setError(refused);
      const { nativeCaptureSource: previous, nativeCaptureSourceChosen: wasChosen } = useStore.getState();
      const gone = previous && !next.sources.some((source) => source.selectionToken === previous.selectionToken);
      if (gone && wasChosen) {
        useStore.getState().loseNativeCaptureSource();
        setError("The microphone list changed. Choose a microphone again.");
      } else {
        // A default VOCO took itself asks nothing of the person when it goes:
        // the next start takes the system default as it is then.
        if (gone) useStore.getState().setNativeCaptureSource(null);
        setError(null);
      }
    } catch (cause) {
      if (!mounted.current || request.current !== id) return;
      setSources(null);
      useStore.getState().loseNativeCaptureSource();
      setError(errorMessage(cause));
    } finally {
      if (mounted.current && request.current === id) setBusy(false);
    }
  }, []);

  const initialize = useCallback(async () => {
    const id = ++request.current;
    setBusy(true);
    try {
      const enabled = await nativeCaptureEnabled();
      if (!mounted.current || request.current !== id) return;
      useStore.getState().setCaptureBackendMode(enabled ? "native" : "webkit");
      setError(null);
      setBusy(false);
      if (enabled) await refresh();
    } catch (cause) {
      if (!mounted.current || request.current !== id) return;
      useStore.getState().setCaptureBackendMode("pending");
      setError(errorMessage(cause));
      setBusy(false);
      throw cause;
    }
  }, [refresh]);

  const select = useCallback(async (token: string) => {
    const state = useStore.getState();
    if (state.captureBackendMode !== "native" || isDictationActive(state.status)) return false;
    const id = ++request.current;
    setBusy(true);
    // A change must never leave the previous grant looking like the new choice.
    state.setNativeCaptureSource(null);
    try {
      const source = await selectNativeCaptureSource(token);
      if (!mounted.current || request.current !== id) return false;
      useStore.getState().setNativeCaptureSource(source, true);
      setError(null);
      return true;
    } catch (cause) {
      if (mounted.current && request.current === id) setError(errorMessage(cause));
      return false;
    } finally {
      if (mounted.current && request.current === id) setBusy(false);
    }
  }, []);

  // A recording, voice test or Say it with no microphone chosen uses the system
  // default as it is at that start. The one VOCO took for an earlier start is
  // not a choice: kept past a change of the default, a headset that became the
  // default after VOCO's first dictation was never heard until VOCO restarted.
  const ensureDefault = useCallback(async (replaceChoice = false) => {
    const state = useStore.getState();
    if (state.captureBackendMode === "pending") throw new Error("Microphone setup is still loading. Please try again.");
    if (state.captureBackendMode !== "native" || (state.nativeCaptureSourceChosen && !replaceChoice)) return;
    const id = ++request.current;
    const assertCurrent = () => {
      if (!mounted.current || request.current !== id) throw new Error("Microphone selection changed. Please start again.");
    };
    setBusy(true);
    takingDefault.current += 1;
    try {
      const next = await listAwaitingDefault();
      assertCurrent();
      setSources(next);
      const held = useStore.getState().nativeCaptureSource;
      const step = defaultSourceStep(next, held);
      if (step.kind === "unavailable") {
        const refused = await refusedPermission(next);
        assertCurrent();
        throw new Error(refused ?? "No default microphone is available. Connect a microphone or choose one in Microphone settings.");
      }
      if (step.kind === "keep") {
        // Only "System default" chosen over a picked microphone changes anything here.
        if (useStore.getState().nativeCaptureSourceChosen) useStore.getState().setNativeCaptureSource(held);
      } else {
        // A change must never leave the previous grant looking like the new one.
        if (held) useStore.getState().setNativeCaptureSource(null);
        const selection = await selectNativeCaptureSource(step.source.selectionToken);
        assertCurrent();
        const replacesChoice = useStore.getState().nativeCaptureSourceLost && !replaceChoice;
        useStore.getState().setNativeCaptureSource(selection);
        // The chosen microphone failed or went away, and nobody asked for
        // another. Said here, where that happens, whatever the start becomes.
        if (replacesChoice) void showNotification("Microphone changed", CHOICE_REPLACED).catch(() => {});
      }
      setError(null);
    } finally {
      takingDefault.current -= 1;
      if (mounted.current && request.current === id) setBusy(false);
    }
  }, []);

  const followDefault = useCallback(async () => {
    const state = useStore.getState();
    if (state.captureBackendMode !== "native" || isDictationActive(state.status)) return false;
    try {
      await ensureDefault(true);
      return true;
    } catch (cause) {
      if (mounted.current) setError(errorMessage(cause));
      return false;
    }
  }, [ensureDefault]);

  return { mode, sources, selected, chosen, busy, error, initialize, refresh, select, followDefault, ensureDefault };
}
