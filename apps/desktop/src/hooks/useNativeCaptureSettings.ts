import { useCallback, useEffect, useRef, useState } from "react";
import { useStore } from "@/store/useStore";
import { isDictationActive } from "@/lib/activityMode";
import { errorMessage } from "@/lib/dictationRecovery";
import { forgetUnshownNotices, microphoneAccess, showNotification, type MicrophoneAccess } from "@/lib/tauri";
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
/** Once the person has chosen a microphone again, the popover needn't ask for it. */
const forgetReplacedChoice = () => void forgetUnshownNotices([`Microphone changed. ${CHOICE_REPLACED}`]).catch(() => {});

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
  /** `givenUp` ends the wait for a default microphone with the last answer. */
  ensureDefault: (replaceChoice?: boolean, givenUp?: () => boolean) => Promise<void>;
}

/** Why a list has no default microphone, or couldn't be read (null), where the
 * snap's microphone permission is the reason, or snapd, which alone knows of it
 * and doesn't answer: the list is then empty, however many are connected. */
async function hiddenBecause(list: NativeCaptureSourceList | null): Promise<MicrophoneAccess | null> {
  if (defaultNativeSource(list)) return null;
  const access = await microphoneAccess().catch(() => null);
  return access?.detail ? access : null;
}

/** How long a start waits for a default microphone that has just gone, asking
 * again every `DEFAULT_GAP_MS`. */
const DEFAULT_WAIT_MS = 2_000;
const DEFAULT_GAP_MS = 200;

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
  // When VOCO asked for the first list that named no default microphone, or
  // that it couldn't read, since one last named it; null while the last one did.
  const noDefaultSince = useRef<number | null>(null);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; request.current += 1; };
  }, []);

  // A page that replaces another, as after a crash of the window, starts with
  // no microphone chosen. Its first list names the one the person had chosen,
  // and the page selects it again. One that is gone is a lost choice like any
  // other. From then on the store knows.
  const adopted = useRef(false);
  const adoptChoice = useCallback(async (list: NativeCaptureSourceList, id: number) => {
    const token = adopted.current ? null : list.chosenSelectionToken;
    const listed = list.sources.some((source) => source.selectionToken === token);
    const source = token && listed ? await selectNativeCaptureSource(token, true) : null;
    if (!mounted.current || request.current !== id) return;
    adopted.current = true;
    if (source) useStore.getState().setNativeCaptureSource(source, true);
    else if (token) useStore.getState().loseNativeCaptureSource(true);
  }, []);

  const listSources = useCallback(async () => {
    const asked = performance.now();
    const list = listNativeCaptureSources();
    const named = await list.then((next) => defaultNativeSource(next) !== null, () => false);
    noDefaultSince.current = named ? null : noDefaultSince.current ?? asked;
    return list;
  }, []);

  // The microphones for a start that takes the system's default one. A sound
  // service that stops and starts again hangs up, then names no default, or no
  // microphone at all, for a moment, so one that has just lost its default is
  // asked again. Nothing shows the person that VOCO waits. So where there has
  // been none for longer the answer comes at once, as it does once they give up.
  const listAwaitingDefault = useCallback(async (givenUp: () => boolean) => {
    for (;;) {
      const list = listSources();
      await list.catch(() => {});
      const since = noDefaultSince.current;
      if (since === null || performance.now() - since >= DEFAULT_WAIT_MS || (await hiddenBecause(null))?.allowed === false) return list;
      await new Promise((resolve) => setTimeout(resolve, DEFAULT_GAP_MS));
      if (givenUp()) return list;
    }
  }, [listSources]);

  const refresh = useCallback(async () => {
    const state = useStore.getState();
    if (state.captureBackendMode !== "native" || ["recording", "processing"].includes(state.status)) return;
    // That start lists the microphones itself. A list from here, as each time
    // the devices change, would take over from it and refuse it.
    if (takingDefault.current > 0) return;
    const id = ++request.current;
    setBusy(true);
    try {
      const next = await listSources();
      const hidden = await hiddenBecause(next);
      if (!mounted.current || request.current !== id) return;
      setSources(next);
      // A chosen microphone isn't gone, and is still the choice once the
      // permission, or snapd, is back.
      if (hidden) return setError(hidden.detail!);
      await adoptChoice(next, id);
      if (!mounted.current || request.current !== id) return;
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
  }, [adoptChoice, listSources]);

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
      useStore.getState().setNativeCaptureSource(source, true);
      forgetReplacedChoice();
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
  const ensureDefault = useCallback(async (replaceChoice = false, givenUp: () => boolean = () => false) => {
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
      const next = await listAwaitingDefault(givenUp);
      assertCurrent();
      setSources(next);
      const hidden = await hiddenBecause(next);
      assertCurrent();
      if (hidden?.allowed === false) throw new Error(hidden.detail!);
      if (replaceChoice) adopted.current = true;
      // A list that hides the microphones can't say that the chosen one is gone.
      if (!hidden) await adoptChoice(next, id);
      assertCurrent();
      if (useStore.getState().nativeCaptureSourceChosen && !replaceChoice) {
        setError(null);
        return;
      }
      const held = useStore.getState().nativeCaptureSource;
      const step = defaultSourceStep(next, held);
      if (step.kind === "unavailable") throw new Error(hidden?.detail ?? "No default microphone is available. Connect a microphone or choose one in Microphone settings.");
      // The one VOCO holds is selected again only when "System default" was
      // chosen over it: it is then nobody's choice, for Rust as well.
      const source = step.kind === "take" ? step.source : useStore.getState().nativeCaptureSourceChosen ? held : null;
      if (source) {
        // A change must never leave the previous grant looking like the new one.
        if (held) useStore.getState().setNativeCaptureSource(null);
        const selection = await selectNativeCaptureSource(source.selectionToken, false);
        assertCurrent();
        const replacesChoice = useStore.getState().nativeCaptureSourceLost && !replaceChoice;
        useStore.getState().setNativeCaptureSource(selection);
        // The chosen microphone failed or went away, and nobody asked for
        // another. Said here, where that happens, whatever the start becomes.
        if (replacesChoice) void showNotification("Microphone changed", CHOICE_REPLACED, true).catch(() => {});
      }
      setError(null);
    } finally {
      takingDefault.current -= 1;
      if (mounted.current && request.current === id) setBusy(false);
    }
  }, [adoptChoice, listAwaitingDefault]);

  const followDefault = useCallback(async () => {
    const state = useStore.getState();
    if (state.captureBackendMode !== "native" || isDictationActive(state.status)) return false;
    try {
      await ensureDefault(true);
      forgetReplacedChoice();
      return true;
    } catch (cause) {
      if (mounted.current) setError(errorMessage(cause));
      return false;
    }
  }, [ensureDefault]);

  return { mode, sources, selected, chosen, busy, error, initialize, refresh, select, followDefault, ensureDefault };
}
