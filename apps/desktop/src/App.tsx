import { useCallback, useEffect, useRef, useState } from "react";
import { getVersion } from "@tauri-apps/api/app";
import {
  LogicalSize,
  PhysicalPosition,
  PhysicalSize,
} from "@tauri-apps/api/dpi";
import { availableMonitors, currentMonitor, cursorPosition, getCurrentWindow } from "@tauri-apps/api/window";
import { useStore } from "@/store/useStore";
import { errorMessage } from "@/lib/dictationRecovery";
import {
  getConfig,
  getAccountName,
  beginRuntimeStatusSession,
  getRuntimeDiagnostics,
  hasPendingHotkeyToggle,
  fixWindowSize,
  hideStatusOverlay,
  openExternalUrl,
  openConfigDirectory,
  presentWindow,
  reloadConfigFromDisk,
  resetConfigToDefaults,
  saveConfigPatch,
  setWindowClickThrough,
  showNotification,
  unshownNotices,
  forgetUnshownNotices,
  syncRuntimeStatus,
  syncPanelLevel,
  releaseBrowserRecording,
  traceHotkeyEvent,
  takeLauncherActivation,
  storeUpdates,
  loginStartAvailable,
  loginStartByHand,
  type LoginStartByHand,
} from "@/lib/tauri";
import {
  checkForUpdates,
  readCachedUpdateState,
  writeCachedUpdateState,
} from "@/lib/updates";
import { DEFAULT_HOTKEY, DIAGNOSTICS_TIMEOUT_MS, DiagnosticsRequestGate, sameJsonValue, shortcutPresentation, startLaunchDiagnostics, unknownShortcut, withTimeout } from "@/lib/shortcutPresentation";
import { UNANSWERED_CHECK_RETRY_MS, UpdateCheckCoordinator } from "@/lib/updateCheckCoordinator";
import { createPanelLevelSender } from "@/lib/audioLevel";
import { useGlobalShortcut } from "@/hooks/useGlobalShortcut";
import { useDictation } from "@/hooks/useDictation";
import { useNativeCaptureSettings } from "@/hooks/useNativeCaptureSettings";
import { ControlPanel, type PanelSection } from "@/components/ControlPanel";
import { CrashReview } from "@/components/CrashReview";
import { StatusMark } from "@/components/StatusMark";
import vocoBrandImage from "../../../assets/voco-symbol-ui.png";
import { ConfigRecoveryPanel } from "@/components/ConfigRecoveryPanel";
import { probeMicrophoneAccess } from "@/lib/audioInput";
import { MicrophoneRefresh, queryMicrophonePermission, microphoneAccessFailure } from "@/lib/microphoneRefresh";
import {
  deriveCursorSetupState,
  deriveNativeMicrophoneReady,
  deriveStatusLabel,
} from "@/lib/dictationPresentation";
import { defaultNativeSource } from "@/lib/nativeCaptureSettings";
import { ALREADY_STOPPED, canStopOnboardingTest, cancelsPendingStart, isBrowserTrigger, LOCK_AFTER_CLOSE_MS, STOPPED_AT_LOCK, type DictationTriggerAction } from "@/lib/dictationTrigger";
import { shouldApplyConfigSnapshot } from "@/lib/configSnapshot";
import { hasCrashRecovery } from "@/lib/crashRecovery";
import { monitorAt, panelMinimum, placePanel, placeTrayPopover, type PhysicalMonitorBounds } from "@/lib/popoverPlacement";
import { showInteractiveWindow, WindowRemapFocusGuard, isWaylandSession } from "@/lib/windowRemap";
import {
  canToggleDictationWithPermission,
  isDictationActive,
} from "@/lib/activityMode";
import type {
  AppConfig,
  AudioDeviceOption,
  ConfigPatch,
  ConfigSnapshot,
  RuntimeDiagnostics,
} from "@/types";

const PANEL_SIZE = new LogicalSize(1040, 760);

function getCaptureSelection() {
  const state = useStore.getState();
  if (state.captureBackendMode === "pending") throw new Error("Capture backend has not been verified. Retry capture setup in Microphone settings.");
  return state.captureBackendMode === "native"
    ? { backend: "native" as const, selectionToken: state.nativeCaptureSource?.selectionToken ?? null }
    : { backend: "webkit" as const };
}
const PANEL_MIN_SIZE = new LogicalSize(760, 560);
// How long a size VOCO asked for takes to settle, and Rust holds the window at it on X11
// (SETTLING in window_size.rs). The sizes the window passes through meanwhile are VOCO's
// doing, never the person's choice.
const PANEL_SETTLING_MS = 1000;
// Dictation never maps a transcript window over the destination.
const POPOVER_SIZE = new LogicalSize(420, 380);

type ResizeDirection =
  | "East"
  | "North"
  | "NorthEast"
  | "NorthWest"
  | "South"
  | "SouthEast"
  | "SouthWest"
  | "West";

/** The work area VOCO's window is shown in, in device pixels. In an X11 session
 * it is that of the pointer's monitor: the hidden window waits beyond the top left
 * corner, so its own monitor is the one there, whichever the person uses. Wayland
 * says nothing of the pointer, so there it is the window's monitor's, or the first
 * monitor's when the window is on none. The session stays unknown while the
 * settings can't be loaded; tao then names the origin for the pointer on Wayland,
 * as GTK names the monitor there for a hidden window. */
async function shownWorkArea(sessionType: string | null): Promise<PhysicalMonitorBounds> {
  const monitors = await availableMonitors().catch(() => []);
  const pointer = isWaylandSession(sessionType) ? null : await cursorPosition().catch(() => null);
  const monitor = (pointer && monitorAt(pointer, monitors)) ??
    await currentMonitor().catch(() => null) ?? monitors[0];
  const scaleFactor = monitor?.scaleFactor ??
    await getCurrentWindow().scaleFactor().catch(() => window.devicePixelRatio || 1);
  const workArea = monitor?.workArea;
  return {
    x: workArea?.position.x ?? monitor?.position.x ?? 0,
    y: workArea?.position.y ?? monitor?.position.y ?? 0,
    width: workArea?.size.width ?? monitor?.size.width ?? window.screen.availWidth * scaleFactor,
    height: workArea?.size.height ?? monitor?.size.height ?? window.screen.availHeight * scaleFactor,
    scaleFactor,
  };
}

/** A placement's size as the window is asked for it: in logical pixels, with
 * the scale of the monitor it was placed on. tao divides device pixels by the
 * window's own scale. A hidden Wayland window keeps the one of the monitor it
 * was last on, while GTK names the monitor at the layout's origin. */
function windowSize(placed: { width: number; height: number }, on: PhysicalMonitorBounds): LogicalSize {
  return new PhysicalSize(placed.width, placed.height).toLogical(on.scaleFactor);
}

function cleanupDeferredListener(
  registration: Promise<() => void>,
  label: string,
): () => void {
  let disposed = false;
  let unlisten: (() => void) | null = null;
  void registration
    .then((cleanup) => {
      if (disposed) {
        cleanup();
      } else {
        unlisten = cleanup;
      }
    })
    .catch((error) => {
      console.warn(`Failed to register ${label}:`, error);
    });

  return () => {
    disposed = true;
    unlisten?.();
    unlisten = null;
  };
}


function ResizeHandles() {
  const startResize =
    (direction: ResizeDirection) =>
    (event: React.PointerEvent<HTMLButtonElement>) => {
      if (event.button !== 0) {
        return;
      }

      event.preventDefault();
      void getCurrentWindow().startResizeDragging(direction).catch(() => {});
    };

  const zones: Array<{ direction: ResizeDirection; label: string }> = [
    { direction: "North", label: "Resize from top edge" },
    { direction: "South", label: "Resize from bottom edge" },
    { direction: "West", label: "Resize from left edge" },
    { direction: "East", label: "Resize from right edge" },
    { direction: "NorthWest", label: "Resize from top left corner" },
    { direction: "NorthEast", label: "Resize from top right corner" },
    { direction: "SouthWest", label: "Resize from bottom left corner" },
    { direction: "SouthEast", label: "Resize from bottom right corner" },
  ];

  return (
    <div className="voco-resize-zones" aria-hidden="true">
      {zones.map(({ direction, label }) => (
        <button
          key={direction}
          className={`voco-resize-zone voco-resize-zone--${direction.toLowerCase()}`}
          type="button"
          tabIndex={-1}
          aria-label={label}
          onPointerDown={startResize(direction)}
        />
      ))}
    </div>
  );
}

/** On X11, how long the popover stays open once the focus has left it, unless the focus comes back. */
const POPOVER_FOCUS_RETURN_MS = 150;
/** How long the popover stays open before what it says counts as read. */
const NOTICES_READ_MS = 5_000;

/** A start that is still looking for its microphone. A Stop or a second press
 * cancels it; `stopped` is true of the Stop. */
interface StartRequest {
  cancelled: boolean;
  stopped?: boolean;
  triggerId?: string;
}

export function App() {
  const nativeMicrophone = useNativeCaptureSettings();
  const status = useStore((state) => state.status);
  const error = useStore((state) => state.error);
  const captureNotice = useStore((state) => state.captureNotice);
  const surface = useStore((state) => state.surface);
  const selectedDeviceId = useStore((state) => state.selectedDeviceId);
  const availableDevices = useStore((state) => state.availableDevices);
  const microphonePermission = useStore((state) => state.microphonePermission);
  const microphoneReady = useStore((state) => state.microphoneReady);
  const nativeCaptureSourceLost = useStore((state) => state.nativeCaptureSourceLost);
  const nativeMicrophoneReady = deriveNativeMicrophoneReady({
    mode: nativeMicrophone.mode,
    selected: Boolean(nativeMicrophone.selected),
    lost: nativeCaptureSourceLost,
    microphoneReady,
    defaultAvailable: Boolean(defaultNativeSource(nativeMicrophone.sources)),
  });
  const config = useStore((state) => state.config);
  const setConfig = useStore((state) => state.setConfig);
  const setError = useStore((state) => state.setError);
  const setStatus = useStore((state) => state.setStatus);
  const setSurface = useStore((state) => state.setSurface);
  const setAvailableDevices = useStore((state) => state.setAvailableDevices);
  const setMicrophonePermission = useStore((state) => state.setMicrophonePermission);
  const setMicrophoneReadyState = useStore((state) => state.setMicrophoneReady);
  const updateState = useStore((state) => state.updateState);
  const setUpdateState = useStore((state) => state.setUpdateState);
  const [updateCheckCoordinator] = useState(
    () =>
      new UpdateCheckCoordinator({
        getCurrentChannel: () =>
          useStore.getState().config?.updateChannel ?? null,
        getUpdateState: () => useStore.getState().updateState,
        setUpdateState: (state) => useStore.getState().setUpdateState(state),
        readCachedState: readCachedUpdateState,
        checkForUpdates,
        writeCachedState: writeCachedUpdateState,
        showNotification,
      }),
  );
  const {
    dictationSessionId,
    prepareAudioEngine,
    primeRecordingStream,
    cursorDeliveryState,
    dictationInProgress,
    takeQueuedStart,
    takeLateStop,
    discardRecovery,
    finishOnboardingTest,
    toggle,
    say,
    onHotkeyPressed,
  } = useDictation({ getCaptureSelection });
  const [testPreparing, setTestPreparing] = useState(false);
  const startRequestRef = useRef<StartRequest | null>(null);
  const [activationRequest, setActivationRequest] = useState(0);
  const onboardingHandoffRef = useRef(false);
  const [initComplete, setInitComplete] = useState(false);
  // Null until known; the snap's store updates VOCO, so it never checks.
  const [updatesByStore, setUpdatesByStore] = useState<boolean | null>(null);
  useEffect(() => {
    void storeUpdates().then(setUpdatesByStore, () => setUpdatesByStore(false));
  }, []);
  // Whether this VOCO can start at login; a source build can't.
  const [canStartAtLogin, setCanStartAtLogin] = useState(false);
  useEffect(() => {
    void loginStartAvailable().then(setCanStartAtLogin, () => setCanStartAtLogin(false));
  }, []);
  // Sway or Hyprland, where VOCO's login entry starts nothing.
  const [startByHand, setStartByHand] = useState<LoginStartByHand | null>(null);
  useEffect(() => {
    void loginStartByHand().then(setStartByHand, () => setStartByHand(null));
  }, []);
  const [runtimeDiagnostics, setRuntimeDiagnostics] = useState<RuntimeDiagnostics | null>(null);
  const [runtimeDiagnosticsFailed, setRuntimeDiagnosticsFailed] = useState(false);
  const [runtimeStatusEpoch, setRuntimeStatusEpoch] = useState<number | null>(null);
  const [settingsError, setSettingsError] = useState<string | null>(null);
  const clearSettingsError = useCallback(() => setSettingsError(null), []);
  const [startupConfigError, setStartupConfigError] = useState<string | null>(null);
  const [settingsRequest, setSettingsRequest] = useState<{
    section: PanelSection;
    id: number;
  }>({ section: "General", id: 0 });
  // Whether words wait in Review, so VOCO's window offers it where the desktop
  // shows no menu of VOCO's. Asked as a window opens: only a dictation, which
  // needs it hidden, and Review itself change the answer.
  const [reviewWaiting, setReviewWaiting] = useState(false);
  useEffect(() => {
    if (surface === "hidden" || surface === "review") return;
    let current = true;
    void hasCrashRecovery().then(waiting => { if (current) setReviewWaiting(waiting === true); }, () => {});
    return () => { current = false; };
  }, [surface]);
  // What no notification could say. A popover that closes sooner than anyone can
  // read it, as on X11 when it loses the focus as it opens, hasn't said it.
  const [lateNotices, setLateNotices] = useState<string[]>([]);
  useEffect(() => {
    if (surface !== "popover") return;
    let open = true;
    let read: ReturnType<typeof setTimeout> | undefined;
    void unshownNotices().then(notices => {
      if (!open || !notices?.length) return;
      setLateNotices(notices);
      read = setTimeout(() => void forgetUnshownNotices(notices).catch(() => {}), NOTICES_READ_MS);
    }, () => {});
    return () => {
      open = false;
      clearTimeout(read);
      setLateNotices([]);
    };
  }, [surface]);
  const [closeRequestId, setCloseRequestId] = useState(0);
  const [soundCheckStops, setSoundCheckStops] = useState(0);
  const [soundCheckOpen, setSoundCheckOpen] = useState(false);
  const draftsDirtyRef = useRef(false);
  const shortcutCaptureRef = useRef(false);
  const shortcutCaptureReleasedAtRef = useRef(Number.NEGATIVE_INFINITY);
  /** When GNOME last ended a dictation by closing the snap's typing session. */
  const typingClosedAtRef = useRef(Number.NEGATIVE_INFINITY);
  const handleDraftStateChange = useCallback((dirty: boolean) => {
    draftsDirtyRef.current = dirty;
  }, []);
  const handleShortcutCaptureChange = useCallback((active: boolean) => {
    const wasCapturing = shortcutCaptureRef.current;
    shortcutCaptureRef.current = active;
    if (wasCapturing && !active) shortcutCaptureReleasedAtRef.current = performance.now();
  }, []);
  const appStartMsRef = useRef(performance.now());
  const initStartedRef = useRef(false);
  const appMountedLoggedRef = useRef(false);
  const panelSizeRef = useRef<LogicalSize>(PANEL_SIZE);
  // The smallest the window can be made on the screen it was last shown on.
  const panelMinimumRef = useRef<{ width: number; height: number }>(PANEL_MIN_SIZE);
  // Until when the window's resizes are VOCO's own (performance.now()).
  const panelSettlesAtRef = useRef(0);
  const configSaveQueueRef = useRef<Promise<void>>(Promise.resolve());
  const configSavePendingCountRef = useRef(0);
  const configSaveRequestVersionRef = useRef(0);
  const surfaceSyncQueueRef = useRef<Promise<void>>(Promise.resolve());
  const surfaceSyncVersionRef = useRef(0);
  const runtimeSessionTypeRef = useRef<string | null>(null);
  const remapFocusGuardRef = useRef(new WindowRemapFocusGuard());
  const panelRequestVersionRef = useRef(0);
  const lastConfigRevisionRef = useRef(-1);
  const diagnosticsGateRef = useRef(new DiagnosticsRequestGate());
  const diagnosticsInFlightRef = useRef(false);
  const diagnosticsAttemptRef = useRef<Promise<void>>(Promise.resolve());
  const runtimeDiagnosticsLoadedRef = useRef(false);
  const diagnosticsExpiryRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const runtimeStatusRevisionRef = useRef(0);
  const microphoneRefreshRef = useRef(new MicrophoneRefresh());
  const applyAuthoritativeConfig = useCallback(
    (snapshot: ConfigSnapshot): boolean => {
      if (
        !shouldApplyConfigSnapshot(
          lastConfigRevisionRef.current,
          snapshot.revision,
        )
      ) {
        return false;
      }
      lastConfigRevisionRef.current = snapshot.revision;
      if (useStore.getState().config?.onboardingCompleted === false && snapshot.config.onboardingCompleted) {
        onboardingHandoffRef.current = true;
      }
      setConfig(snapshot.config);
      return true;
    },
    [setConfig],
  );
  const dismissInteractiveSurface = useCallback((): boolean => {
    const state = useStore.getState();
    const currentSurface = state.surface;
    // The voice test and a Say it check finish before their window hides.
    if ((currentSurface === "onboarding" || state.dictationPurpose === "words") &&
        (startRequestRef.current || isDictationActive(state.status))) return false;
    if (draftsDirtyRef.current && (currentSurface === "settings" || currentSurface === "onboarding")) {
      setCloseRequestId((request) => request + 1);
      return false;
    }
    panelRequestVersionRef.current += 1;
    surfaceSyncVersionRef.current += 1;
    remapFocusGuardRef.current.invalidate();
    // With the popover's focus changes, the trace says what closed a window
    // that closes as it opens (#204).
    if (currentSurface !== "hidden") void traceHotkeyEvent("interactive_surface_dismissed").catch(() => {});
    setSurface("hidden");
    return true;
  }, [setSurface]);
  const handleSurfaceChange = useCallback(
    (nextSurface: "hidden" | "onboarding" | "settings" | "popover" | "review") => {
      if (nextSurface === "hidden") {
        dismissInteractiveSurface();
      } else {
        setSurface(nextSurface);
      }
    },
    [dismissInteractiveSurface, setSurface],
  );
  // Text goes to whichever app has focus, so the desktop input helpers are the
  // only delivery setup. IBus and the GNOME panel companion never gate it.
  const desktopInputReady = config !== null &&
    Boolean(runtimeDiagnostics?.desktopPaste?.enabled &&
      (runtimeDiagnostics.desktopInput?.available ?? runtimeDiagnostics.desktopPaste.available));
  const cursorRequired = config !== null && !desktopInputReady;
  const cursorSetupState = deriveCursorSetupState({
    desktopInputReady,
    diagnosticsLoaded: runtimeDiagnostics !== null,
    diagnosticsFailed: runtimeDiagnosticsFailed,
  });
  // Only an unreadable startup config pauses dictation. A failed save keeps the
  // previous config in force: Rust restores the old shortcut and emits no snapshot.
  const runtimeConfigurationError = startupConfigError !== null;
  const canHandleHotkey =
    initComplete && config !== null && !runtimeConfigurationError;
  const handleToggleRequest = useCallback(async (triggerId?: string, action?: DictationTriggerAction, stopSession?: string, detail?: string) => {
    // A queued panel Stop must not cross into another capture or renderer.
    if (stopSession !== undefined) {
      if (triggerId !== "tray:stop" || action !== "stop" || runtimeStatusEpoch === null ||
          stopSession !== `${runtimeStatusEpoch}:${dictationSessionId}`) return false;
      return toggle(triggerId, action, dictationSessionId);
    }
    // The lock ends the sound check as it ends a recording.
    if (triggerId === "session:locked") setSoundCheckStops((stops) => stops + 1);
    const rejectBrowserStart = () => {
      if (action === "start" && isBrowserTrigger(triggerId)) {
        void releaseBrowserRecording(triggerId).catch(() => {});
      }
    };
    // A lost tab must be able to end its own capture even while the user edits
    // shortcuts. The session admission in toggle rejects every stale token.
    if (action === "stop" && isBrowserTrigger(triggerId)) {
      if (startRequestRef.current && cancelsPendingStart(startRequestRef.current.triggerId, triggerId, action)) {
        startRequestRef.current.cancelled = startRequestRef.current.stopped = true;
      } else {
        toggle(triggerId, action);
      }
      return true;
    }
    if (shortcutCaptureRef.current || performance.now() - shortcutCaptureReleasedAtRef.current < 350) { rejectBrowserStart(); return false; }
    // Stop (or a second toggle) must cancel admission while device setup awaits,
    // and a third toggle asks for the start again. Duplicate explicit starts
    // leave the original request in control.
    if (startRequestRef.current) {
      if (cancelsPendingStart(startRequestRef.current.triggerId, triggerId, action)) {
        startRequestRef.current.stopped = action === "stop";
        startRequestRef.current.cancelled = action === "stop" || !startRequestRef.current.cancelled;
      }
      rejectBrowserStart();
      return true;
    }
    const currentState = useStore.getState();
    // The lock's Stop keeps its own id: it cancels a start in flight, where a
    // person's waits for the microphone to open.
    const locked = triggerId === "session:locked";
    const sayStopped = () => say("Dictation stopped", detail ?? STOPPED_AT_LOCK);
    // The window shows what the voice test or Say it heard. Where no locked
    // screen says why it ended, the lock's own `detail` does.
    if (currentState.surface === "onboarding" && currentState.dictationPurpose === "onboarding" && isDictationActive(currentState.status)) {
      if (!canStopOnboardingTest(triggerId)) {
        rejectBrowserStart();
        return true;
      }
      toggle(locked ? triggerId : "onboarding:test", "stop", undefined, detail);
      if (detail) sayStopped();
      return true;
    }
    // The shortcut ends a Say it check the way it ends dictation.
    if (currentState.dictationPurpose === "words" && isDictationActive(currentState.status)) {
      if (!canStopOnboardingTest(triggerId)) {
        rejectBrowserStart();
        return true;
      }
      toggle(locked ? triggerId : "words:check", "stop", undefined, detail);
      if (detail) sayStopped();
      return true;
    }
    const currentSurface = currentState.surface;
    if (currentSurface === "popover" && action !== "stop" && !isWaylandSession(runtimeSessionTypeRef.current)) {
      // On X11 whatever starts a dictation takes the focus from the popover: a
      // grabbed key, its menu, a click in the browser. That closes it, so it
      // isn't in the way, though the start comes while the popover still waits
      // for its focus, or as a short press gives it back. Hidden first, the
      // window returns the keyboard to the app in front.
      dismissInteractiveSurface();
      await hideStatusOverlay().catch(() => {});
    } else if (currentSurface !== "hidden" && action !== "stop") {
      rejectBrowserStart();
      if (!dismissInteractiveSurface()) {
        // The window asks what to do with it, perhaps behind the app in front.
        if (draftsDirtyRef.current) {
          await showNotification("Unsaved shortcut", "Save or discard it in VOCO's window, then start dictation again.").catch(() => {});
        }
        return true;
      }
      await hideStatusOverlay().catch(() => {});
      await showNotification(
        "VOCO hidden",
        "Click where you want the text, then start dictation again.",
      ).catch(() => {});
      return true;
    }

    // Start publishes "starting" only after its checks, so a dictation the
    // session has begun counts here too: a Stop that comes in that moment, as
    // the screen lock's does, is queued for it and never dropped.
    const dictationActive = isDictationActive(currentState.status) || dictationInProgress();
    // GNOME's lock closed the typing session first, which ended the dictation,
    // so what is left for the lock is to say why.
    const endedAtLock = triggerId === "session:locked" && performance.now() - typingClosedAtRef.current < LOCK_AFTER_CLOSE_MS;
    if (triggerId === "session:locked") typingClosedAtRef.current = Number.NEGATIVE_INFINITY;
    if (!dictationActive && action === "stop") {
      if (endedAtLock) sayStopped();
      return true;
    }
    // Before VOCO looks for a microphone: finding none would answer a start.
    // The tray's menu says Start dictation, and offers it once VOCO has stopped.
    if (action !== "stop" && takeLateStop() && triggerId !== "tray:start") {
      rejectBrowserStart();
      await showNotification(ALREADY_STOPPED.title, ALREADY_STOPPED.body).catch(() => {});
      return true;
    }
    const captureState = useStore.getState();
    if (!dictationActive && captureState.captureBackendMode !== "webkit") {
      const request: StartRequest = { cancelled: false, triggerId };
      startRequestRef.current = request;
      try {
        await nativeMicrophone.ensureDefault(false, () => request.cancelled);
      } catch (cause) {
        rejectBrowserStart();
        // A second press takes back a start that showed nothing, so it gets the
        // reason too. A Stop, such as the lock's, wants none.
        if (request.stopped) return true;
        const message = errorMessage(cause);
        setError(message);
        await showNotification("Microphone setup required", message).catch(() => {});
        return true;
      } finally { startRequestRef.current = null; }
      // Do not start from a stale request after an interactive panel opened.
      if (request.cancelled || useStore.getState().surface !== "hidden") { rejectBrowserStart(); return true; }
    }
    if (
      captureState.captureBackendMode === "webkit" && !dictationActive &&
      !canToggleDictationWithPermission(
        currentState.status,
        useStore.getState().microphonePermission,
      )
    ) {
      rejectBrowserStart();
      await showNotification(
        "Microphone access is blocked",
        "Open VOCO Settings and choose Retry microphone access, then start again.",
      ).catch(() => {});
      return true;
    }
    const stopped = toggle(triggerId, action, undefined, detail);
    if (triggerId === "typing:closed" && stopped) typingClosedAtRef.current = performance.now();
    if (triggerId === "session:locked" && (stopped || endedAtLock)) sayStopped();
    return true;
  }, [dictationInProgress, dictationSessionId, dismissInteractiveSurface, nativeMicrophone.ensureDefault, runtimeStatusEpoch, say, setError, takeLateStop, toggle]);
  const handleStartTest = useCallback(async () => {
    const state = useStore.getState();
    if (startRequestRef.current || isDictationActive(state.status) || state.surface !== "onboarding") return;
    const request = { cancelled: false, triggerId: "onboarding:test" };
    startRequestRef.current = request;
    setTestPreparing(true);
    setError(null);
    try {
      if (state.dictationPurpose === "onboarding") discardRecovery();
      await nativeMicrophone.ensureDefault();
      if (request.cancelled || useStore.getState().surface !== "onboarding") return;
      toggle("onboarding:test", "start");
    } catch (cause) {
      if (!request.cancelled) setError(errorMessage(cause));
    } finally {
      startRequestRef.current = null;
      setTestPreparing(false);
    }
  }, [discardRecovery, nativeMicrophone.ensureDefault, setError, toggle]);

  // Say it, in setup's words step or Settings: resolves to why it couldn't
  // start, or null once the check is starting.
  const handleStartWordsCheck = useCallback(async (current: () => boolean): Promise<string | null> => {
    const state = useStore.getState();
    if (startRequestRef.current || isDictationActive(state.status)) return "VOCO is already listening.";
    if (state.surface !== "onboarding" && state.surface !== "settings") return "Open My words to check a word.";
    const request = { cancelled: false, triggerId: "words:check" };
    startRequestRef.current = request;
    try {
      await nativeMicrophone.ensureDefault();
      const surface = useStore.getState().surface;
      if (request.cancelled || !current() || (surface !== "onboarding" && surface !== "settings")) return "The check was cancelled.";
      return toggle("words:check", "start") ? null : "VOCO couldn't start listening. Try again.";
    } catch (cause) {
      return request.cancelled ? "The check was cancelled." : errorMessage(cause);
    } finally {
      startRequestRef.current = null;
    }
  }, [nativeMicrophone.ensureDefault, toggle]);
  const handleStopWordsCheck = useCallback(() => { toggle("words:check", "stop"); }, [toggle]);
  // Setup offers the account's name as the first word VOCO should know.
  const [accountName, setAccountName] = useState<string | null>(null);
  useEffect(() => {
    if (surface !== "onboarding") return;
    let current = true;
    void getAccountName().then(name => { if (current) setAccountName(typeof name === "string" && name.trim() ? name : null); }).catch(() => {});
    return () => { current = false; };
  }, [surface]);

  const prepareNotifiedRef = useRef(false);
  const handlePrepareDictation = useCallback(async () => {
    if (isDictationActive(useStore.getState().status)) return;
    if (!dismissInteractiveSurface()) return;
    await hideStatusOverlay().catch(() => {});
    // Once per launch, naming the shortcut only when it is verified to work.
    const hotkey = useStore.getState().config?.hotkey ?? DEFAULT_HOTKEY;
    const { ready } = shortcutPresentation(hotkey, runtimeDiagnostics?.shortcut, runtimeDiagnostics?.desktopInput);
    if (!ready || prepareNotifiedRef.current) return;
    prepareNotifiedRef.current = true;
    await showNotification("Ready to try dictation", ready).catch(() => {});
  }, [dismissInteractiveSurface, runtimeDiagnostics]);

  useGlobalShortcut(
    handleToggleRequest,
    () => {
      return canHandleHotkey;
    },
    canHandleHotkey,
    appStartMsRef.current,
    onHotkeyPressed,
  );

  useEffect(() => {
    if (appMountedLoggedRef.current) {
      return;
    }

    appMountedLoggedRef.current = true;
    traceHotkeyEvent("frontend_app_mounted").catch(() => {});
  }, []);

  useEffect(() => {
    return cleanupDeferredListener(
      getCurrentWindow().listen<ConfigSnapshot>("voco:config-changed", (event) => {
        applyAuthoritativeConfig(event.payload);
      }),
      "configuration listener",
    );
  }, [applyAuthoritativeConfig]);


  useEffect(() => {
    const controller = microphoneRefreshRef.current;
    controller.activate();
    const unsubscribe = useStore.subscribe((state, previous) => {
      if (state.selectedDeviceId !== previous.selectedDeviceId || state.status !== previous.status) {
        controller.invalidateRetry();
      }
    });
    return () => { unsubscribe(); controller.dispose(); };
  }, []);

  const refreshDevices = useCallback(async () => {
    if (useStore.getState().captureBackendMode !== "webkit") {
      await nativeMicrophone.refresh();
      return;
    }
    const current = microphoneRefreshRef.current.beginRefresh();
    // Permission support is advisory: panel refresh waits only for enumeration.
    void queryMicrophonePermission().then((permission) => {
      if (!current()) return;
      if (permission === "granted" || permission === "denied") setMicrophonePermission(permission);
      else if (permission === "prompt") setMicrophonePermission("unknown");
    });
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      if (!current()) return;
      const options: AudioDeviceOption[] = devices
        .filter((device) => device.kind === "audioinput")
        .map((device, index) => ({ deviceId: device.deviceId, label: device.label || `Microphone ${index + 1}` }));
      setAvailableDevices(options);
    } catch (error) {
      if (current()) console.warn("Failed to enumerate audio devices:", error);
    }
  }, [setAvailableDevices, setMicrophonePermission, nativeMicrophone.refresh]);

  // Listening for devices starts the browser engine's own monitor of them, which
  // blocks this page for as long as a sound server that is there doesn't answer.
  // With VOCO's own recorder that server has listed its microphones first.
  const [listensForDevices, setListensForDevices] = useState(false);
  useEffect(() => {
    if (nativeMicrophone.mode === "webkit" || nativeMicrophone.sources) setListensForDevices(true);
  }, [nativeMicrophone.mode, nativeMicrophone.sources]);
  useEffect(() => {
    const mediaDevices = navigator.mediaDevices;
    if (!listensForDevices || !mediaDevices?.addEventListener) return;
    const refresh = () => { void refreshDevices().catch(() => {}); };
    mediaDevices.addEventListener("devicechange", refresh);
    return () => mediaDevices.removeEventListener("devicechange", refresh);
  }, [listensForDevices, refreshDevices]);

  const requestMicrophoneAccess = useCallback(async (): Promise<boolean> => {
    if (useStore.getState().captureBackendMode !== "webkit") return false;
    const controller = microphoneRefreshRef.current;
    const current = controller.beginRetry();
    const deviceId = useStore.getState().selectedDeviceId;
    const inactive = () => {
      const state = useStore.getState();
      return current() && !isDictationActive(state.status) && state.selectedDeviceId === deviceId;
    };
    if (!inactive()) return false;
    try {
      await probeMicrophoneAccess(deviceId);
      if (!inactive()) return false;
      setError(null);
      setMicrophonePermission("granted");
      setMicrophoneReadyState(true);
      setStatus("idle");
      void refreshDevices();
      return true;
    } catch (error) {
      if (!inactive()) return false;
      const failure = microphoneAccessFailure(error);
      if (failure.denied) setMicrophonePermission("denied");
      setMicrophoneReadyState(false);
      setStatus("error");
      setError(failure.message);
      return false;
    }
  }, [refreshDevices, setError, setMicrophonePermission, setMicrophoneReadyState, setStatus]);

  const invalidateShortcutDiagnostics = useCallback(() => {
    diagnosticsGateRef.current.invalidate();
    if (diagnosticsExpiryRef.current !== null) clearTimeout(diagnosticsExpiryRef.current);
    setRuntimeDiagnostics((current) => {
      if (!current) return null;
      const shortcut = unknownShortcut(useStore.getState().config?.hotkey ?? "", current.shortcut);
      return sameJsonValue(current.shortcut, shortcut) ? current : { ...current, shortcut };
    });
  }, []);

  const requestRuntimeDiagnostics = useCallback(async () => {
    const isCurrent = diagnosticsGateRef.current.begin();
    const hotkey = useStore.getState().config?.hotkey;
    const revision = lastConfigRevisionRef.current;
    const saveVersion = configSaveRequestVersionRef.current;
    diagnosticsInFlightRef.current = true;
    try {
      // A stalled observer must neither block opening Settings nor accumulate requests.
      const request = Promise.resolve().then(getRuntimeDiagnostics).finally(() => {
        diagnosticsInFlightRef.current = false;
      });
      const diagnostics = await withTimeout(request, DIAGNOSTICS_TIMEOUT_MS);
      if (!isCurrent()) return;
      if (!diagnostics || revision !== lastConfigRevisionRef.current ||
          saveVersion !== configSaveRequestVersionRef.current ||
          configSavePendingCountRef.current > 0 || hotkey !== useStore.getState().config?.hotkey) {
        invalidateShortcutDiagnostics();
        return;
      }
      runtimeSessionTypeRef.current = diagnostics.sessionType;
      if (!runtimeDiagnosticsLoadedRef.current) {
        runtimeDiagnosticsLoadedRef.current = true;
        setRuntimeDiagnosticsFailed(false);
      }
      // The poll repeats every second. Keeping the current object when nothing
      // changed spares a panel re-render; the expiry is re-armed either way.
      setRuntimeDiagnostics((current) => current && sameJsonValue(current, diagnostics) ? current : diagnostics);
      if (diagnosticsExpiryRef.current !== null) clearTimeout(diagnosticsExpiryRef.current);
      diagnosticsExpiryRef.current = setTimeout(invalidateShortcutDiagnostics, 2000);
    } catch (error) {
      if (isCurrent()) invalidateShortcutDiagnostics();
      console.warn("Failed to load runtime diagnostics:", error);
    }
  }, [invalidateShortcutDiagnostics]);

  const refreshRuntimeDiagnostics = useCallback((): Promise<void> => {
    if (diagnosticsInFlightRef.current || configSavePendingCountRef.current > 0) return Promise.resolve();
    diagnosticsAttemptRef.current = requestRuntimeDiagnostics();
    return diagnosticsAttemptRef.current;
  }, [requestRuntimeDiagnostics]);

  // The launch check joins a request already in flight instead of skipping it.
  // A refresh skipped while a config save is pending still counts as a failed
  // attempt, so setup is reported conservatively and retried once. Opening a
  // surface must not wait.
  const settleLaunchDiagnostics = useCallback(
    () => diagnosticsInFlightRef.current ? diagnosticsAttemptRef.current : refreshRuntimeDiagnostics(),
    [refreshRuntimeDiagnostics],
  );

  useEffect(() => {
    diagnosticsGateRef.current.activate();
    return () => {
      diagnosticsGateRef.current.dispose();
      if (diagnosticsExpiryRef.current !== null) clearTimeout(diagnosticsExpiryRef.current);
    };
  }, []);

  useEffect(() => {
    invalidateShortcutDiagnostics();
    if (surface === "hidden" || !config) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      await refreshRuntimeDiagnostics();
      if (!cancelled) timer = setTimeout(() => { void poll(); }, 1000);
    };
    void poll();
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
      invalidateShortcutDiagnostics();
    };
  }, [surface, config, invalidateShortcutDiagnostics, refreshRuntimeDiagnostics]);

  // Once the loaded config commits, launch checks desktop input alongside microphone
  // preparation, so the tray shows initializing rather than setup needed while
  // diagnostics load. This must follow the poll effect, whose leading invalidation
  // would discard the request.
  const configLoaded = config !== null;
  useEffect(() => {
    if (!configLoaded) return;
    return startLaunchDiagnostics(
      settleLaunchDiagnostics,
      () => runtimeDiagnosticsLoadedRef.current,
      () => setRuntimeDiagnosticsFailed(true),
    );
  }, [configLoaded, settleLaunchDiagnostics]);

  const refreshAuthoritativeConfig = useCallback(async (toChange = false) => {
    const snapshot = await getConfig(toChange);
    applyAuthoritativeConfig(snapshot);
    return snapshot.config;
  }, [applyAuthoritativeConfig]);

  const refreshPanelState = useCallback(async () => {
    const results = await Promise.allSettled([
      refreshAuthoritativeConfig(),
      refreshDevices(),
      refreshRuntimeDiagnostics(),
    ]);
    for (const result of results) {
      if (result.status === "rejected") {
        console.warn("Failed to refresh VOCO panel state:", result.reason);
      }
    }
  }, [refreshAuthoritativeConfig, refreshDevices, refreshRuntimeDiagnostics]);

  const openSettings = useCallback(async (section: PanelSection = "General") => {
    const requestVersion = panelRequestVersionRef.current + 1;
    panelRequestVersionRef.current = requestVersion;
    if (isDictationActive(useStore.getState().status) || dictationInProgress()) {
      return;
    }
    await refreshPanelState();
    if (
      panelRequestVersionRef.current !== requestVersion ||
      isDictationActive(useStore.getState().status) || dictationInProgress()
    ) {
      return;
    }
    setSettingsRequest((current) => ({
      section,
      id: current.id + 1,
    }));
    setSurface("settings");
  }, [dictationInProgress, refreshPanelState, setSurface]);

  const showPopover = useCallback(
    async () => {
      const requestVersion = panelRequestVersionRef.current + 1;
      panelRequestVersionRef.current = requestVersion;
      const state = useStore.getState();
      if (draftsDirtyRef.current && (state.surface === "settings" || state.surface === "onboarding")) {
        setCloseRequestId((request) => request + 1);
        return;
      }
      if (isDictationActive(state.status) || dictationInProgress()) {
        return;
      }
      await refreshPanelState();
      const latestState = useStore.getState();
      if (
        panelRequestVersionRef.current !== requestVersion ||
        isDictationActive(latestState.status) || dictationInProgress()
      ) {
        return;
      }
      setSurface("popover");
    },
    [dictationInProgress, refreshPanelState, setSurface],
  );

  const applyConfigPatch = useCallback(
    (patch: ConfigPatch): Promise<void> => {
      const requestVersion = configSaveRequestVersionRef.current + 1;
      configSaveRequestVersionRef.current = requestVersion;
      invalidateShortcutDiagnostics();
      configSavePendingCountRef.current += 1;
      const operation = configSaveQueueRef.current.then(async () => {
        try {
          // The file may have changed since this window read it, as by hand.
          const changes = typeof patch === "function" ? patch(await refreshAuthoritativeConfig(true)) : patch;
          const authoritativeSnapshot = await saveConfigPatch(changes);
          applyAuthoritativeConfig(authoritativeSnapshot);
          if (configSaveRequestVersionRef.current === requestVersion) {
            setSettingsError(null);
          }
        } catch (error) {
          if (configSaveRequestVersionRef.current === requestVersion) {
            setSettingsError(
              `Failed to save settings: ${error instanceof Error ? error.message : String(error)}`,
            );
          }
          throw error;
        }
      }).finally(() => {
        configSavePendingCountRef.current = Math.max(
          0,
          configSavePendingCountRef.current - 1,
        );
      });
      configSaveQueueRef.current = operation.catch(() => {});
      return operation;
    },
    [applyAuthoritativeConfig, invalidateShortcutDiagnostics, refreshAuthoritativeConfig],
  );

  const retryConfigLoad = useCallback(async () => {
    await reloadConfigFromDisk();
    window.location.reload();
  }, []);

  const resetConfig = useCallback(async () => {
    await resetConfigToDefaults();
    window.location.reload();
  }, []);

  useEffect(() => {
    let disposed = false;
    void beginRuntimeStatusSession()
      .then((epoch) => {
        if (disposed) {
          return;
        }
        runtimeStatusRevisionRef.current = 0;
        setRuntimeStatusEpoch(epoch);
      })
      .catch((error) => {
        console.warn("Failed to begin VOCO runtime status session:", error);
      });
    return () => {
      disposed = true;
    };
  }, []);

  const runUpdateCheck = useCallback(
    (
      channel: AppConfig["updateChannel"],
      currentVersionOverride?: string,
      force = false,
    ) => updateCheckCoordinator.run(channel, currentVersionOverride, force),
    [updateCheckCoordinator],
  );

  const retryCaptureSetup = useCallback(async () => {
    const loadedConfig = useStore.getState().config;
    if (!loadedConfig) throw new Error("Load the application configuration before capture setup.");
    try {
      await nativeMicrophone.initialize();
      const appVersion = await getVersion();
      // A retry of capture setup keeps an update result already shown: the
      // automatic check ran once and won't run again for the same channel.
      if (useStore.getState().updateState.currentVersion !== appVersion) {
        setUpdateState({ status: "idle", currentVersion: appVersion, latestRelease: null, lastCheckedAt: null, error: null });
      }
      if (loadedConfig.onboardingCompleted && (await hasPendingHotkeyToggle().catch(() => false))) {
        void primeRecordingStream();
      }
      traceHotkeyEvent("frontend_audio_prepare_started").catch(() => {});
      await prepareAudioEngine();
      traceHotkeyEvent("frontend_audio_prepare_done").catch(() => {});
      const state = useStore.getState();
      if (state.status === "error" && state.error?.startsWith("Failed to initialize:")) {
        state.setError(null);
        state.setStatus("idle");
      }
      setInitComplete(true);
      traceHotkeyEvent("frontend_init_complete").catch(() => {});
      await refreshDevices();
      await refreshRuntimeDiagnostics();
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : String(cause);
      setStatus("error");
      setError(`Failed to initialize: ${message}`);
      throw cause;
    }
  }, [nativeMicrophone.initialize, prepareAudioEngine, primeRecordingStream, refreshDevices,
    refreshRuntimeDiagnostics, setError, setStatus, setUpdateState]);

  useEffect(() => {
    if (initStartedRef.current) {
      return;
    }
    initStartedRef.current = true;

    async function init() {
      let loadedConfig: AppConfig | null = null;
      try {
        traceHotkeyEvent("frontend_init_started").catch(() => {});
        traceHotkeyEvent("frontend_config_load_started").catch(() => {});
        const loadedSnapshot = await getConfig();
        traceHotkeyEvent("frontend_config_loaded").catch(() => {});
        const snapshotApplied = applyAuthoritativeConfig(loadedSnapshot);
        loadedConfig = snapshotApplied
          ? loadedSnapshot.config
          : useStore.getState().config ?? loadedSnapshot.config;
        setStartupConfigError(null);
        await retryCaptureSetup();
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        if (loadedConfig === null) {
          setStartupConfigError(message);
          setSurface("settings");
        }
        setStatus("error");
        setError(`Failed to initialize: ${message}`);
      } finally {
        setInitComplete(true);
      }
    }
    void init();
  }, [applyAuthoritativeConfig, retryCaptureSetup, setError, setStatus, setSurface]);

  // The automatic check at startup is this effect's first run, once init
  // completes; later runs follow a change of channel.
  useEffect(() => {
    if (!initComplete || updatesByStore !== false || !config?.updateChannel || !config.automaticUpdateChecks) {
      return;
    }
    if (updateCheckCoordinator.lastCheckedChannel === config.updateChannel) {
      return;
    }

    void runUpdateCheck(config.updateChannel);
  }, [config?.automaticUpdateChecks, config?.updateChannel, initComplete, runUpdateCheck, updateCheckCoordinator, updatesByStore]);

  // A check gets no answer where VOCO starts with the session and the network
  // comes later. Left at that, VOCO said nothing of a new release until its
  // next start, which fails alike.
  useEffect(() => {
    if (updateState.status !== "error" || updatesByStore !== false || !config?.updateChannel || !config.automaticUpdateChecks ||
        updateCheckCoordinator.lastCheckedChannel !== null) {
      return;
    }
    const channel = config.updateChannel;
    const retry = setTimeout(() => { void runUpdateCheck(channel); }, UNANSWERED_CHECK_RETRY_MS);
    return () => clearTimeout(retry);
  }, [config?.automaticUpdateChecks, config?.updateChannel, runUpdateCheck, updateCheckCoordinator, updateState, updatesByStore]);

  useEffect(() => {
    if (runtimeStatusEpoch === null || status !== "recording") return;
    // Capture events drive the panel even when WebKit's hidden-window timers
    // are throttled. Do not subscribe the whole App to audio frames. VOCO's own
    // recorder takes the level with its reads (nativeCapture.ts).
    if (useStore.getState().captureBackendMode === "native") return;
    const sendLevel = createPanelLevelSender((level) => syncPanelLevel(runtimeStatusEpoch, level));
    return useStore.subscribe((state) => {
      if (state.status === "recording") sendLevel(state.audioLevel);
    });
  }, [runtimeStatusEpoch, status]);

  useEffect(() => {
    if (runtimeStatusEpoch === null) {
      return;
    }
    runtimeStatusRevisionRef.current += 1;
    void syncRuntimeStatus({
      epoch: runtimeStatusEpoch,
      revision: runtimeStatusRevisionRef.current,
      runtimeInitialized: initComplete,
      configurationError: runtimeConfigurationError,
      microphoneReady,
      microphonePermission,
      nativeMicrophoneReady,
      dictationStatus: status,
      dictationSessionId,
      soundCheckOpen,
      cursorDelivery: cursorDeliveryState,
      cursorRequired,
      cursorSetupState,
    }).catch((error) => {
      console.warn("Failed to synchronize VOCO runtime status:", error);
    });
  }, [
    dictationSessionId,
    cursorRequired,
    cursorDeliveryState,
    cursorSetupState,
    initComplete,
    microphonePermission,
    microphoneReady,
    nativeMicrophoneReady,
    runtimeConfigurationError,
    runtimeStatusEpoch,
    soundCheckOpen,
    status,
  ]);

  // A press while the last words went out asked for the next dictation. It
  // starts here, after the effect above, so Rust hears that the last one ended
  // first: in the snap that closes the typing session a start opens.
  useEffect(() => {
    if (status === "idle" && takeQueuedStart()) void handleToggleRequest();
  }, [handleToggleRequest, status, takeQueuedStart]);

  useEffect(() => {
    const currentWindow = getCurrentWindow();
    const syncVersion = surfaceSyncVersionRef.current + 1;
    surfaceSyncVersionRef.current = syncVersion;
    remapFocusGuardRef.current.invalidate();
    const requestedAt = performance.now();

    async function syncWindowSurface() {
      const isCurrentRequest = () =>
        surfaceSyncVersionRef.current === syncVersion &&
        useStore.getState().surface === surface;
      // From the request until the window calls returned, queue included.
      const traceShown = () => {
        if (!isCurrentRequest()) return;
        void traceHotkeyEvent("interactive_surface_shown", {
          durationMs: Math.round(performance.now() - requestedAt),
        }).catch(() => {});
      };
      if (!isCurrentRequest()) {
        return;
      }
      if (surface === "hidden") {
        await currentWindow.setAlwaysOnTop(true).catch(() => {});
        await currentWindow.setSkipTaskbar(true).catch(() => {});
        await currentWindow.setResizable(false).catch(() => {});
        await currentWindow.setMinSize(null).catch(() => {});
        await setWindowClickThrough(true).catch(() => {});
        if (!isCurrentRequest()) {
          return;
        }
        const hidden = await hideStatusOverlay().then(() => true, () => false);
        if (hidden && isCurrentRequest() && onboardingHandoffRef.current) {
          onboardingHandoffRef.current = false;
          void traceHotkeyEvent("onboarding_handoff_hidden").catch(() => {});
        }
        return;
      }

      if (surface === "popover") {
        await setWindowClickThrough(false).catch(() => {});
        await currentWindow.setAlwaysOnTop(true).catch(() => {});
        await currentWindow.setSkipTaskbar(false).catch(() => {});
        await currentWindow.setResizable(false).catch(() => {});
        await currentWindow.setMinSize(null).catch(() => {});
        if (!isCurrentRequest()) {
          return;
        }
        const workArea = await shownWorkArea(runtimeSessionTypeRef.current);
        const placement = placeTrayPopover(
          workArea,
          { width: POPOVER_SIZE.width, height: POPOVER_SIZE.height },
        );
        if (!isCurrentRequest()) return;
        await showInteractiveWindow({
          request: syncVersion,
          wayland: isWaylandSession(runtimeSessionTypeRef.current),
          guard: remapFocusGuardRef.current,
          isCurrent: isCurrentRequest,
          hide: () => currentWindow.hide(),
          // Rust keeps the window at this size while the popover shows (window_size.rs):
          // on X11 the resize alone can be lost to the move that follows it.
          resize: async () => {
            await fixWindowSize(placement.width, placement.height, "while-shown").catch(() => {});
            await currentWindow.setSize(windowSize(placement, workArea));
          },
          position: () => currentWindow.setPosition(new PhysicalPosition(placement.x, placement.y)).catch(() => {}),
          show: () => currentWindow.show(),
          focus: () => presentWindow(),
          isFocused: () => currentWindow.isFocused(),
        });
        traceShown();
        return;
      }

      // The size the person left Settings at, read before VOCO changes the window: made
      // resizable, the popover's window first grows to Settings' minimum, and that size was
      // remembered as if the person had chosen it, now and then.
      const wanted = panelSizeRef.current;
      panelSettlesAtRef.current = performance.now() + PANEL_SETTLING_MS;
      await setWindowClickThrough(false).catch(() => {});
      await currentWindow.setAlwaysOnTop(false).catch(() => {});
      await currentWindow.setSkipTaskbar(false).catch(() => {});
      const workArea = await shownWorkArea(runtimeSessionTypeRef.current);
      const smallest = panelMinimum(workArea, PANEL_MIN_SIZE);
      panelMinimumRef.current = smallest;
      await currentWindow.setMinSize(new LogicalSize(smallest.width, smallest.height)).catch(() => {});
      await currentWindow.setResizable(true).catch(() => {});
      if (!isCurrentRequest()) {
        return;
      }
      // The place comes from the size asked for, never from the window's own centre():
      // on X11 that reads the size the window still has, the popover's or the hidden one's.
      const panel = placePanel(workArea, wanted, smallest);
      if (!isCurrentRequest()) return;
      await showInteractiveWindow({
        request: syncVersion,
        wayland: isWaylandSession(runtimeSessionTypeRef.current),
        guard: remapFocusGuardRef.current,
        isCurrent: isCurrentRequest,
        hide: () => currentWindow.hide(),
        // Rust keeps the window at this size while the resize settles (window_size.rs):
        // on X11 the move that follows can make GTK ask for Settings' minimum instead.
        resize: async () => {
          panelSettlesAtRef.current = performance.now() + PANEL_SETTLING_MS;
          await fixWindowSize(panel.width, panel.height, "while-settling").catch(() => {});
          await currentWindow.setSize(windowSize(panel, workArea));
        },
        position: () => currentWindow.setPosition(new PhysicalPosition(panel.x, panel.y)).catch(() => {}),
        show: () => currentWindow.show(),
        focus: () => presentWindow(),
        isFocused: () => currentWindow.isFocused(),
      });
      traceShown();
    }

    const operation = surfaceSyncQueueRef.current.then(syncWindowSurface);
    surfaceSyncQueueRef.current = operation.catch(() => {});
  }, [surface, activationRequest]);

  useEffect(() => {
    if (surface !== "settings" && surface !== "onboarding" && surface !== "review") {
      return;
    }

    const currentWindow = getCurrentWindow();
    return cleanupDeferredListener(
      currentWindow.onResized(({ payload }) => {
        // A size the window passes through while VOCO's own resize settles is nobody's choice.
        if (performance.now() < panelSettlesAtRef.current) return;
        const version = surfaceSyncVersionRef.current;
        void currentWindow.scaleFactor().then((scaleFactor) => {
          if (version !== surfaceSyncVersionRef.current || useStore.getState().surface !== surface) return;
          const logicalSize = payload.toLogical(scaleFactor);
          if (
            logicalSize.width >= panelMinimumRef.current.width &&
            logicalSize.height >= panelMinimumRef.current.height
          ) {
            panelSizeRef.current = new LogicalSize(
              Math.round(logicalSize.width),
              Math.round(logicalSize.height),
            );
          }
        });
      }),
      "window resize listener",
    );
  }, [surface]);

  useEffect(() => {
    return cleanupDeferredListener(
      getCurrentWindow().onCloseRequested((event) => {
        event.preventDefault();
        dismissInteractiveSurface();
      }),
      "window close listener",
    );
  }, [dismissInteractiveSurface]);

  useEffect(() => {
    return cleanupDeferredListener(
      getCurrentWindow().listen("voco:open-settings", () => {
        void openSettings();
      }),
      "settings event listener",
    );
  }, [openSettings]);

  // From VOCO's menus and from its own window.
  const openReview = useCallback(() => {
    const state = useStore.getState();
    if (startRequestRef.current || isDictationActive(state.status) || dictationInProgress()) return;
    if (!dismissInteractiveSurface()) return;
    setSurface("review");
    setActivationRequest(value => value + 1);
  }, [dictationInProgress, dismissInteractiveSurface, setSurface]);

  useEffect(() => {
    return cleanupDeferredListener(getCurrentWindow().listen("voco:open-review", openReview), "review event listener");
  }, [openReview]);

  useEffect(() => {
    if (!initComplete) return;
    let alive = true;
    const activate = async () => {
      if (!(await takeLauncherActivation().catch(() => false)) || !alive) return;
      const state = useStore.getState();
      if (startRequestRef.current || isDictationActive(state.status) || dictationInProgress()) {
        void traceHotkeyEvent("launcher_activation_preserved_capture").catch(() => {});
        return;
      }
      if (state.surface === "hidden") setSurface(state.config?.onboardingCompleted ? "popover" : "onboarding");
      // A popover about to close because the click took its focus now stays.
      surfaceSyncVersionRef.current += 1;
      setActivationRequest(value => value + 1);
      void traceHotkeyEvent("launcher_activation_presented").catch(() => {});
    };
    const cleanup = cleanupDeferredListener(getCurrentWindow().listen("voco:activate", () => {
      void activate();
    }).then(unlisten => { if (alive) void activate(); return unlisten; }), "launcher activation listener");
    return () => { alive = false; cleanup(); };
  }, [dictationInProgress, initComplete, setSurface]);

  useEffect(() => {
    return cleanupDeferredListener(
      getCurrentWindow().listen("voco:open-hotkey-settings", () => {
        void openSettings("Hotkeys");
      }),
      "hotkey settings event listener",
    );
  }, [openSettings]);

  useEffect(() => {
    return cleanupDeferredListener(
      getCurrentWindow().listen("voco:show-popover", () => {
        void showPopover();
      }),
      "tray popover show listener",
    );
  }, [showPopover]);

  useEffect(() => {
    if (surface !== "popover") {
      return;
    }

    const currentWindow = getCurrentWindow();
    let closing: ReturnType<typeof setTimeout> | null = null;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        dismissInteractiveSurface();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    const cleanupFocusListener = cleanupDeferredListener(
      currentWindow.onFocusChanged(({ payload: focused }) => {
        void traceHotkeyEvent(focused ? "popover_focus_gained" : "popover_focus_lost").catch(() => {});
        if (!isWaylandSession(runtimeSessionTypeRef.current)) {
          // X11 can report the focus lost and gained again within some 25 ms
          // while a window that was just shown settles: a launcher start's
          // popover closed about 70 ms after it opened (#204). How long after
          // the request that happens depends on how fast the computer shows
          // the window, so what counts is whether the focus comes back. It
          // doesn't when the person clicks elsewhere, however soon they do,
          // and no other loss is reported after that one.
          if (closing !== null) {
            clearTimeout(closing);
            closing = null;
            if (focused) void traceHotkeyEvent("popover_focus_loss_ignored").catch(() => {});
          }
          if (focused) return;
          const version = surfaceSyncVersionRef.current;
          closing = setTimeout(() => {
            closing = null;
            // Asked for again meanwhile, VOCO is presenting the popover anew.
            if (version === surfaceSyncVersionRef.current) dismissInteractiveSurface();
          }, POPOVER_FOCUS_RETURN_MS);
          return;
        }
        const version = surfaceSyncVersionRef.current;
        void remapFocusGuardRef.current.shouldDismiss(() => currentWindow.isFocused()).then((dismiss) => {
          if (dismiss && version === surfaceSyncVersionRef.current && useStore.getState().surface === "popover") dismissInteractiveSurface();
        });
      }),
      "popover focus listener",
    );

    return () => {
      window.removeEventListener("keydown", onKeyDown);
      cleanupFocusListener();
      if (closing !== null) clearTimeout(closing);
    };
  }, [dismissInteractiveSurface, surface]);

  const statusLabel = deriveStatusLabel({
    configurationError: runtimeConfigurationError,
    cursorRequired,
    cursorSetupState,
    dictationStatus: status,
    microphonePermission,
    microphoneReady,
    nativeMicrophoneReady,
  });

  if (surface === "review") return <>
    <CrashReview onClose={dismissInteractiveSurface} onOpenSettings={() => void openSettings()} />
    <ResizeHandles />
  </>;

  if (!config) {
    if (startupConfigError) {
      return (
        <>
          <ConfigRecoveryPanel
            error={startupConfigError}
            onRetry={retryConfigLoad}
            onOpenDirectory={openConfigDirectory}
            onReset={resetConfig}
            onOpenReview={reviewWaiting ? openReview : undefined}
          />
          <ResizeHandles />
        </>
      );
    }
    return <main className="voco-panel" data-surface="onboarding"><section className="voco-panel__shell voco-opening">
      <img src={vocoBrandImage} alt="" /><h1>VOCO</h1><p role="status"><StatusMark state="working" />Opening VOCO…</p>
    </section></main>;
  }

  if (surface === "hidden") return null;

  return (
    <>
      <ControlPanel
        nativeMicrophone={{ ...nativeMicrophone, initialize: retryCaptureSetup }}
        onStartTest={() => void handleStartTest()}
        onStopTest={() => toggle("onboarding:test", "stop")}
        onFinishTest={finishOnboardingTest}
        onStartWordsCheck={handleStartWordsCheck}
        onStopWordsCheck={handleStopWordsCheck}
        accountName={accountName}
        testPreparing={testPreparing || !initComplete}
        surface={surface}
        config={config}
        // Each of setup's saves says where it was made why it failed; only a
        // recording's failure stands in the way of its voice test.
        errorMessage={surface === "onboarding" ? error : error ?? settingsError}
        onClearSaveError={clearSettingsError}
        statusLabel={statusLabel}
        updateState={updateState}
        runtimeDiagnostics={runtimeDiagnostics}
        dictationStatus={status}
        captureNotice={captureNotice}
        lateNotices={lateNotices}
        onPrepareDictation={() => void handlePrepareDictation()}
        onDraftStateChange={handleDraftStateChange}
        onShortcutCaptureChange={handleShortcutCaptureChange}
        closeRequestId={closeRequestId}
        soundCheckStops={soundCheckStops}
        onSoundCheckChange={setSoundCheckOpen}
        requestedSection={settingsRequest.section}
        requestedSectionRequestId={settingsRequest.id}
        selectedDeviceId={selectedDeviceId}
        availableDevices={availableDevices}
        microphonePermission={microphonePermission}
        onSurfaceChange={handleSurfaceChange}
        onConfigChange={applyConfigPatch}
        onRefreshDevices={refreshDevices}
        onRequestMicrophoneAccess={requestMicrophoneAccess}
        updatesByStore={updatesByStore === true}
        loginStartAvailable={canStartAtLogin}
        loginStartByHand={startByHand}
        onCheckForUpdates={() => runUpdateCheck(config.updateChannel, undefined, true)}
        onOpenReleasePage={(url) => openExternalUrl(url)}
        onRefreshRuntimeDiagnostics={refreshRuntimeDiagnostics}
        onOpenSettings={openSettings}
        reviewWaiting={reviewWaiting}
        onOpenReview={openReview}
      />
      {surface === "settings" || surface === "onboarding" ? <ResizeHandles /> : null}
    </>
  );
}
