import { useCallback, useEffect, useRef, useState } from "react";
import { useStore } from "@/store/useStore";
import { isDictationActive } from "@/lib/activityMode";
import { errorMessage } from "@/lib/dictationRecovery";
import {
  defaultSourceStep,
  listNativeCaptureSources,
  nativeCaptureEnabled,
  selectNativeCaptureSource,
  type CaptureBackendMode,
  type NativeCaptureSource,
  type NativeCaptureSourceList,
} from "@/lib/nativeCaptureSettings";

const CHOOSE_AGAIN = "The microphone list changed. Choose a microphone again.";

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

export function useNativeCaptureSettings(): NativeMicrophoneControls {
  const mode = useStore((state) => state.captureBackendMode);
  const selected = useStore((state) => state.nativeCaptureSource);
  const chosen = useStore((state) => state.nativeCaptureSourceChosen);
  const [sources, setSources] = useState<NativeCaptureSourceList | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);
  const request = useRef(0);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; request.current += 1; };
  }, []);

  // A page that replaces another, as after a crash of the window, starts with
  // no microphone chosen. Its first list says which one the person had chosen,
  // and the page selects it again, or learns that it is gone. From then on the
  // store knows.
  const adopted = useRef(false);
  const adoptChoice = useCallback(async (list: NativeCaptureSourceList, id: number): Promise<"none" | "taken" | "gone"> => {
    const token = adopted.current ? null : list.chosenSelectionToken;
    const listed = list.sources.some((source) => source.selectionToken === token);
    const source = token && listed ? await selectNativeCaptureSource(token, true) : null;
    if (!mounted.current || request.current !== id) return "none";
    // One that is gone waits for the next start, which stops once and says so:
    // the list alone says it only in Settings.
    if (source || !token) adopted.current = true;
    if (source) useStore.getState().setNativeCaptureSource(source, true);
    return source ? "taken" : token ? "gone" : "none";
  }, []);

  const refresh = useCallback(async () => {
    const state = useStore.getState();
    if (state.captureBackendMode !== "native" || ["recording", "processing"].includes(state.status)) return;
    const id = ++request.current;
    setBusy(true);
    try {
      const next = await listNativeCaptureSources();
      if (!mounted.current || request.current !== id) return;
      setSources(next);
      const adoption = await adoptChoice(next, id);
      if (!mounted.current || request.current !== id) return;
      const { nativeCaptureSource: previous, nativeCaptureSourceChosen: wasChosen } = useStore.getState();
      const gone = previous && !next.sources.some((source) => source.selectionToken === previous.selectionToken);
      if (adoption === "gone" || (gone && wasChosen)) {
        useStore.getState().loseNativeCaptureSource();
        setError(CHOOSE_AGAIN);
      } else {
        // A default VOCO took itself asks nothing of the person when it goes:
        // the next start takes the system default as it is then.
        if (gone) useStore.getState().setNativeCaptureSource(null);
        setError(null);
      }
    } catch (cause) {
      if (!mounted.current || request.current !== id) return;
      setSources(null);
      useStore.getState().setNativeCaptureSource(null);
      setError(errorMessage(cause));
    } finally {
      if (mounted.current && request.current === id) setBusy(false);
    }
  }, [adoptChoice]);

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
      const source = await selectNativeCaptureSource(token, true);
      if (!mounted.current || request.current !== id) return false;
      adopted.current = true;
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
    try {
      const next = await listNativeCaptureSources();
      assertCurrent();
      setSources(next);
      if (replaceChoice) adopted.current = true;
      const adoption = await adoptChoice(next, id);
      assertCurrent();
      if (adoption === "gone") {
        adopted.current = true;
        useStore.getState().loseNativeCaptureSource();
        throw new Error(CHOOSE_AGAIN);
      }
      if (adoption === "taken") {
        setError(null);
        return;
      }
      const held = useStore.getState().nativeCaptureSource;
      const step = defaultSourceStep(next, held);
      if (step.kind === "unavailable") throw new Error("No default microphone is available. Connect a microphone or choose one in Microphone settings.");
      // The one VOCO holds is selected again only when "System default" was
      // chosen over it: it is then nobody's choice, for Rust as well.
      const source = step.kind === "take" ? step.source : useStore.getState().nativeCaptureSourceChosen ? held : null;
      if (source) {
        // A change must never leave the previous grant looking like the new one.
        if (held) useStore.getState().setNativeCaptureSource(null);
        const selection = await selectNativeCaptureSource(source.selectionToken, false);
        assertCurrent();
        useStore.getState().setNativeCaptureSource(selection);
      }
      setError(null);
    } finally {
      if (mounted.current && request.current === id) setBusy(false);
    }
  }, [adoptChoice]);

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
