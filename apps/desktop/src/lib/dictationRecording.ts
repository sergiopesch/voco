import { CrashJournal, CrashJournalCleanupError } from "@/lib/crashRecovery";
import {
  collectAudioSamplesRange,
  heldOnlySilence,
  type AudioCaptureBuffer,
} from "@/lib/audioCaptureBuffer";
import { AudioCaptureFlushError } from "@/lib/audioCaptureFlush";
import { stopMicrophoneStream } from "@/lib/audioInput";
import { visualAudioLevels } from "@/lib/audioLevel";
import { DictationStream, RecognitionFailure, endsSentence } from "@/lib/dictationStream";
import {
  createCaptureDescriptor,
  type CaptureDescriptor,
  type CaptureSelection,
} from "@/lib/captureDescriptor";
import { monitorCaptureHealth } from "@/lib/captureHealth";
import { errorMessage,MAX_RECORDING_SECONDS,sentence } from "@/lib/dictationRecovery";
import {
  consumeQueuedStop,
  dropQueuedStart,
  failSession,
  finishSessionIdle,
  markRecording,
  requestStop as requestSessionStop,
  startSession,
  type DictationSessionState,
} from "@/lib/dictationSession";
import { isBrowserTrigger, isLocalTrigger } from "@/lib/dictationTrigger";
import { beginNativeCapture,type NativeCaptureSession } from "@/lib/nativeCapture";
import { microphoneFailure,recognitionFailure,windowMicrophoneFailure } from "@/lib/plainFailure";
import type { HotkeyTraceFields,MicrophoneAccess,pasteDesktopText } from "@/lib/tauri";
import type { useStore as appStore } from "@/store/useStore";
import type { CursorDeliveryState,DesktopPasteStatus,DictationStatus } from "@/types";
import { BrowserStreamDelivery } from "./browserStreamDelivery";
import type { Ref } from "./desktopCaptureTail";

/** Unverified capture is never typed; Stop explains that with this sentence. */
const UNVERIFIED_CAPTURE_REASON = "VOCO couldn't confirm it received all of your audio, so it didn't type this recording. Try again.";
// A busy app still has the keys to come, so a paste there would type the words
// twice: only where nothing took the keys does the person paste them, or where the
// app responds without them, as foot does on KDE Plasma after it lost the focus.
const UNREAD_COPY = "No app has taken your last words yet. If the app is busy, wait: they appear once it responds. If they don't, or you weren't in a text field, click in one and press Shift+Insert or Ctrl+V.";
const SHELL_HAS_KEYBOARD = "GNOME has the keyboard while one of its menus or dialogs, or the overview, is open. Close it and VOCO types your words, or copies them if you stop.";
const NO_APP_HAS_KEYBOARD = "Your words wait, because no app has the keyboard. Open an app or click in a text field and VOCO types them, or copies them if you stop.";
const MENU_HAS_KEYBOARD = "An open menu has the keyboard. Close it and VOCO types your words, or copies them if you stop.";
// Once the microphone is gone VOCO types nothing more (`endCapture`).
const NOT_TYPED_COPY = "VOCO didn't type your last words. Press Shift+Insert or Ctrl+V to paste them.";
const STILL_RECOGNIZING = "VOCO is still working on what you had said, and copies any words it hasn't typed to the clipboard.";
const SAVED_IN_REVIEW = "VOCO couldn't paste or copy it. Open VOCO and choose Review to copy it.";
const KEPT_AT_UPDATE = "It stopped listening and kept your words. Quit VOCO, open it again and choose Review to copy them.";

/** A press while a Stop finishes asks for the next dictation. A Stop takes less
 * than a second as a rule, but about a minute when its speech waited for the
 * speech model. One longer than this starts nothing: VOCO would open the
 * microphone long after the press, when the person no longer expects it. */
const QUEUED_START_LIMIT_MS = 10_000;

const STOPPED_AT_LIMIT = `VOCO listens for at most ${MAX_RECORDING_SECONDS / 60} minutes at a time. Start again to carry on.`;

const HEARD_ONLY_SILENCE = "Your microphone sent only silence. Check in your sound settings that it isn't muted or turned down to zero, then try again.";
// What a recording that VOCO ends for this says too (`plainFailure.ts`).
const HEARD_NO_SOUND = "The microphone sent no audio. Check its connection and your sound settings, then try again.";

const BROWSER_FIELD_REFUSED = "VOCO couldn't use the text field in your browser. Click in the field, then start again.";

/** As another person's login or a text console comes to the front, the login
 * takes its sound card away in the same moment, and VOCO hears of the two in
 * either order. A lock this soon after the microphone failed is why it did. */
const LOCK_AFTER_FAILURE_MS = 500;

type CaptureAdmission = "pending" | "automatic" | "manual-review";

/** The longest VOCO waits for a disk to delete a finished dictation's checkpoint. */
const JOURNAL_FINISH_MS = 500;

/**
 * Owns Start, Stop and Cancel, including delivery hand-off and fail-closed
 * recovery. Created once per mount; env is refs plus functions
 * that read .current.
 */
export interface DictationRecordingEnv {
  sessionRef: Ref<DictationSessionState>;
  disposedRef: Ref<boolean>;
  cancelledRef: Ref<string | null>;
  browserDeliveryRef: Ref<BrowserStreamDelivery | null>;
  dictationStreamRef: Ref<{
    cancel(): void;
    readonly session: string;
    finish(): Promise<{ undelivered: string; uncertain?: boolean; complete?: boolean; text?: string }>;
    pushAudio?(samples: Float32Array, sampleRate: number): void;
    enqueue?(): void;
    stopTyping?(): void;
  } | null>;
  desktopPasteSessionRef: Ref<boolean>;
  desktopStreamedSampleCountRef: Ref<number>;
  activeTriggerIdRef: Ref<string | undefined>;
  nativeCaptureRef: Ref<NativeCaptureSession | null>;
  captureDescriptorRef: Ref<CaptureDescriptor | null>;
  captureSelectionRef: Ref<(() => CaptureSelection) | undefined>;
  firstHotkeyPressMsRef: Ref<number | null>;
  debugNativeCaptureEnabledRef: Ref<boolean>;
  audioBufferRef: Ref<AudioCaptureBuffer>;
  lifecycleEpochRef: Ref<number>;
  audioContextRef: Ref<AudioContext | null>;
  primedStreamRef: Ref<MediaStream | null>;
  primedStreamPromiseRef: Ref<Promise<MediaStream> | null>;
  captureHealthRef: Ref<{ dispose(): void } | null>;
  workletFlushRef: Ref<{ cancel(): void } | null>;
  streamRef: Ref<MediaStream | null>;
  sourceRef: Ref<MediaStreamAudioSourceNode | null>;
  primedDeviceIdRef: Ref<string | null>;
  // Store and native helpers are injected so tests can substitute them.
  useStore: Pick<typeof appStore, "getState">;
  getDesktopPasteStatus: () => Promise<DesktopPasteStatus>;
  pasteDesktopText: typeof pasteDesktopText;
  copyDesktopText: (text: string, session?: string) => Promise<boolean>;
  desktopPasteUnread: (session: string) => Promise<boolean>;
  /** The snap opens its typing session with GNOME (portal_keys.rs). */
  beginDesktopTyping?: () => Promise<void>;
  traceDictationEvent: (event: string, fields?: HotkeyTraceFields | null) => Promise<void>;
  showNotification: (title: string, body: string, lasts?: boolean) => Promise<void>;
  logDictationFailure: (reason: string) => Promise<void>;
  setStatus: (status: DictationStatus) => void;
  setTranscript: (text: string) => void;
  setError: (error: string | null) => void;
  setMicrophoneReadyState: (ready: boolean) => void;
  clearTranscript: () => void;
  resetAudioLevel: () => void;
  updateAudioLevel: (...levels: number[]) => void;
  clearCapturedAudio: () => void;
  setCursorDelivery: (state: CursorDeliveryState) => void;
  recordingSampleRate: () => number;
  appendRecordingSamples: (samples: Float32Array) => number;
  enqueueDesktopPhrase: (end: number) => void;
  teardownAudioGraph: () => Promise<number>;
  disconnectAudioGraph: () => void;
  ensureAudioContext: () => Promise<AudioContext>;
  openTracedMicrophoneStream: (deviceId: string | null) => Promise<MediaStream>;
  connectWorklet: (audioContext: AudioContext, source: MediaStreamAudioSourceNode) => Promise<boolean>;
  connectScriptProcessor: (audioContext: AudioContext, source: MediaStreamAudioSourceNode) => void;
  traceDesktopPasteMetrics: (result: Awaited<ReturnType<typeof pasteDesktopText>>) => void;
  /** False only once Rust reports that the performance log is off. */
  performanceLogMayBeOn: () => boolean;
  debugNativeCaptureEnabled: () => Promise<boolean>;
  beginNativeCapture: typeof beginNativeCapture;
  releaseBrowserRecording: (triggerId: string) => Promise<void>;
  recordingAccess: () => Promise<MicrophoneAccess>;
  speechProcessorProblem: () => Promise<string | null>;
}

export function createDictationRecording(env: DictationRecordingEnv) {
  const {
    sessionRef,
    disposedRef,
    cancelledRef,
    browserDeliveryRef,
    dictationStreamRef,
    desktopPasteSessionRef,
    desktopStreamedSampleCountRef,
    activeTriggerIdRef,
    nativeCaptureRef,
    captureDescriptorRef,
    captureSelectionRef,
    firstHotkeyPressMsRef,
    debugNativeCaptureEnabledRef,
    audioBufferRef,
    lifecycleEpochRef,
    audioContextRef,
    primedStreamRef,
    primedStreamPromiseRef,
    captureHealthRef,
    workletFlushRef,
    streamRef,
    sourceRef,
    primedDeviceIdRef,
    useStore,
    getDesktopPasteStatus,
    pasteDesktopText,
    copyDesktopText,
    desktopPasteUnread,
    beginDesktopTyping,
    traceDictationEvent,
    showNotification,
    logDictationFailure,
    setStatus,
    setTranscript,
    setError,
    setMicrophoneReadyState,
    clearTranscript,
    resetAudioLevel,
    updateAudioLevel,
    clearCapturedAudio,
    setCursorDelivery,
    recordingSampleRate,
    appendRecordingSamples,
    enqueueDesktopPhrase,
    teardownAudioGraph,
    disconnectAudioGraph,
    ensureAudioContext,
    openTracedMicrophoneStream,
    connectWorklet,
    connectScriptProcessor,
    traceDesktopPasteMetrics,
    performanceLogMayBeOn,
    debugNativeCaptureEnabled,
    beginNativeCapture,
    releaseBrowserRecording,
    recordingAccess,
    speechProcessorProblem,
  } = env;

  // One controller lives for the whole launch, so these limit repeat notifications.
  let crashRecoveryUnavailableNotified = false;
  let interruptionNotifiedSession: number | null = null;
  /** The dictation whose paste failed after the snap was updated under VOCO. */
  let updatedSession: number | null = null;
  /** What no notification could say about this session. */
  let unshown: { sessionId: number; text: string } | null = null;
  // The processor doesn't change while VOCO runs: one answer serves every start.
  let processorProblem: string | null | undefined;
  let journal: CrashJournal | null = null;
  let journalCleanup: Promise<void> = Promise.resolve();
  /** Whether the latest start opened a checkpoint, which replaces the one before. */
  let journalOpened: Promise<boolean> = Promise.resolve(false);
  /** The checkpoint whose failed deletion a notification has named. */
  let journalTold: CrashJournal | null = null;
  // Start, Stop and the stream callbacks share these across recordings.
  let captureGeneration = 0;
  let recordingStartedAtMs: number | null = null;
  let stopRequestedAtMs: number | null = null;
  let initialHotkeyLatencyLogged = false;
  /** Why the microphone ended this dictation, and when. */
  let captureFailure: { reason: string; atMs: number } | null = null;
  /** When the screen locked during this recording or its end, and what waits
   * for that. */
  let screenLockedAtMs = Number.POSITIVE_INFINITY;
  let onScreenLock: () => void = () => {};
  /** Deletes the checkpoint. VOCO isn't ready for the next dictation until this
   * returns, so on a slow disk the rest goes on alone and reports for itself. */
  async function finishJournal(alone = false) {
    const owned = journal;
    if (!owned) return;
    const stopped = updatedSession === sessionRef.current.sessionId ? "It stopped listening. " : "";
    let timer: ReturnType<typeof setTimeout> | undefined;
    const finished = owned.finish().finally(() => {
      clearTimeout(timer);
      if (owned.cleanupComplete && journal === owned) journal = null;
      if (owned.updated && journalTold !== owned) {
        journalTold = owned;
        say("VOCO was updated", stopped + "Quit VOCO and open it again.");
      }
    });
    const cleanup = finished.catch(() => {});
    journalCleanup = cleanup;
    void finished.catch(async failure => {
      if (!(failure instanceof CrashJournalCleanupError)) return;
      if (alone) {
        // A later try answers for this one, and the next checkpoint, once it's
        // open, has replaced the text.
        if (journalCleanup !== cleanup || journalTold === owned || (journal !== owned && await journalOpened)) return;
        say("Dictation interrupted", failure.message);
      }
      journalTold = owned;
    });
    await Promise.race([finished, new Promise<void>(resolve => {
      timer = setTimeout(() => { alone = true; resolve(); }, JOURNAL_FINISH_MS);
    })]);
  }
  async function keepJournal() {
    const owned = journal;
    if (!owned || !(await owned.keep())) return false;
    if (journal === owned) journal = null;
    return true;
  }

  /** What the person reads for a failure. The log gets the failure's own words
   * where these are others, or nobody could say later which one it was. */
  function told(error: unknown, words: (error: unknown) => string, own = errorMessage(error)): string {
    const message = words(error);
    if (message !== own) void logDictationFailure(own).catch(() => {});
    return message;
  }

  /** Copies the words no app took, for the person to paste. Returns what to tell
   * them, or null where the copy failed. */
  async function copyRest(words: string, stream: string, uncertain = false): Promise<string | null> {
    try {
      const unread = await copyDesktopText(words, stream);
      return uncertain
        ? "Some words may already be in the app, so check it first. Then press Shift+Insert or Ctrl+V to paste the rest."
        : unread ? UNREAD_COPY : captureFailure ? NOT_TYPED_COPY : "VOCO couldn't paste into the focused app. Press Shift+Insert or Ctrl+V to paste it.";
    } catch {
      return null;
    }
  }

  /** The microphone failed. The person still wants the words that VOCO heard
   * until then, so a dictation ends like a Stop, except that VOCO types nothing
   * more: the microphone also goes as the screen does, and then the keys would
   * go to a login screen or a text console. Nothing marks a gap in that audio,
   * which a lost second or a sleep leaves (native_capture_pulse.c), so the
   * report says that words may be missing. Returns false for a recording that
   * isn't a dictation, or whose audio was never verified. */
  function endCapture(reason: string): boolean {
    const queue = dictationStreamRef.current;
    if (!queue || cancelledRef.current || useStore.getState().dictationPurpose !== "cursor") return false;
    captureFailure ??= { reason, atMs: performance.now() };
    queue.stopTyping?.();
    return true;
  }

  /** Whether the microphone that ended this dictation went with the screen. */
  function lostWithScreen(): boolean {
    return captureFailure !== null && screenLockedAtMs < captureFailure.atMs + LOCK_AFTER_FAILURE_MS;
  }

  /** Waits until the screen locks, for as long after this moment as a lock can
   * still be why the microphone failed. */
  function lockMayStillCome(sinceMs: number) {
    return new Promise<void>(resolve => {
      if (lostWithScreen()) { resolve(); return; }
      onScreenLock = resolve;
      setTimeout(resolve, sinceMs + LOCK_AFTER_FAILURE_MS - performance.now());
    });
  }

  /** Notes the screen lock, and returns whether the microphone had just ended a
   * dictation for it, which a lock otherwise stops itself. Rust can pass one
   * lock on twice, as it is asked for and as it comes, and the first counts. */
  function noteScreenLock(): boolean {
    if (screenLockedAtMs !== Number.POSITIVE_INFINITY) return false;
    screenLockedAtMs = performance.now();
    onScreenLock();
    return sessionRef.current.phase !== "idle" && lostWithScreen();
  }

  function isCurrentSession(sessionId: number): boolean {
    return !disposedRef.current && sessionRef.current.sessionId === sessionId;
  }

  function assertOutputAllowed(sessionId = sessionRef.current.sessionId) {
    if (!isCurrentSession(sessionId)) {
      throw new Error("Recording session is no longer active.");
    }
    if (cancelledRef.current) throw new Error(cancelledRef.current);
  }

  function releaseRecordingOrigin(triggerId = activeTriggerIdRef.current) {
    if (!isBrowserTrigger(triggerId)) return;
    if (activeTriggerIdRef.current === triggerId) activeTriggerIdRef.current = undefined;
    void releaseBrowserRecording(triggerId).catch(() => {});
  }

  /** A stream opened ahead of a start is for that start alone: when a
   * recording ends, one that no start took is closed, so no microphone
   * stream stays open while VOCO is idle. */
  function releasePrimedStream() {
    stopMicrophoneStream(primedStreamRef.current);
    primedStreamRef.current = null;
  }

  /** Refuses the start that waits for this Stop. A Stop that ends in a notice
   * asks the person to see to their words or their microphone first, which VOCO
   * listening again would belie, and one that took long gets to the press too
   * late (QUEUED_START_LIMIT_MS). Returns what the notice adds, so that the
   * press is answered. */
  function refuseQueuedStart(next = ": press the shortcut again when you're ready.") {
    if (sessionRef.current.queuedAction !== "start") return "";
    sessionRef.current = dropQueuedStart(sessionRef.current);
    return ` VOCO hasn't started the next dictation${next}`;
  }

  function interruptRecording(reason: string) {
    if (disposedRef.current) return;
    releasePrimedStream();
    void browserDeliveryRef.current?.cancel();
    releaseRecordingOrigin();
    // Whatever the recording was for, an interruption ends its native capture:
    // Rust refuses the next one until a capture whose Stop failed is cancelled.
    const native = nativeCaptureRef.current;
    nativeCaptureRef.current = null;
    void native?.cancel().catch(() => {});
    const current = useStore.getState();
    if (current.dictationPurpose === "cursor") {
      // A live notification already covered the Stop it asked for. The error
      // slot keeps the reason, which every other notice ends with: what to do
      // next depends on it.
      const alreadyNotified = interruptionNotifiedSession === sessionRef.current.sessionId;
      interruptionNotifiedSession = null;
      // Typed text is part of the transcript: without one nothing is missing.
      const typedNothing = !current.transcript;
      const body = reason === new CrashJournalCleanupError().message ? reason
        : alreadyNotified ? null
        : reason === UNVERIFIED_CAPTURE_REASON ? reason
        : `${typedNothing ? "Nothing was typed." : "Some words may be missing. Check your text field before starting again."} ${sentence(reason)}`;
      // Asked live to stop and try again, the person did: that start goes on.
      const notStarted = body ? refuseQueuedStart() : "";
      dictationStreamRef.current = null;
      clearCapturedAudio();
      clearTranscript();
      current.setRecovery(null);
      clearNotice();
      current.setSurface("hidden");
      sessionRef.current = finishSessionIdle(sessionRef.current);
      setStatus("idle");
      setError(reason);
      setCursorDelivery("inactive");
      traceDictationEvent("dictation_interrupted").catch(() => {});
      if (body) void showNotification("Dictation interrupted", body + notStarted).catch(() => {});
      return;
    }
    if (current.dictationPurpose === "words") {
      // Say it records anew each time, and says what went wrong where it was
      // asked, in setup or Settings.
      clearCapturedAudio();
      sessionRef.current = failSession(sessionRef.current);
      setStatus("error");
      setError(reason);
      return;
    }
    traceDictationEvent("dictation_recovery_retained", {
      trackSampleRate: recordingSampleRate(),
      durationMs: Math.round(audioBufferRef.current.sampleCount / (recordingSampleRate()) * 1000),
    }).catch(() => {});
    // Nothing retries a failed voice test's audio; Test again records anew.
    clearCapturedAudio();
    useStore.getState().setRecovery({ reason });
    sessionRef.current = failSession(sessionRef.current);
    setStatus("error");
    setError(reason);
    useStore.getState().setSurface("onboarding");
  }

  function finalizeIdleState() {
    if (disposedRef.current) return;
    releasePrimedStream();
    void browserDeliveryRef.current?.cancel();
    const completed = useStore.getState();
    if (completed.dictationPurpose === "onboarding") {
      completed.setOnboardingTestPassed(!completed.recovery && Boolean(completed.transcript.trim()) && completed.transcript !== "(no speech detected)");
    } else if (completed.dictationPurpose !== "words") {
      // A check's words stay until it has read them.
      clearTranscript();
    }
    releaseRecordingOrigin();
    nativeCaptureRef.current = null;
    clearCapturedAudio();
    if (stopRequestedAtMs !== null) {
      traceDictationEvent("dictation_stop_to_idle", {
        durationMs: Math.round(performance.now() - stopRequestedAtMs),
      }).catch(() => {});
      stopRequestedAtMs = null;
    }

    sessionRef.current = finishSessionIdle(sessionRef.current);
    activeTriggerIdRef.current = undefined;
    setStatus("idle");
    setCursorDelivery("inactive");
  }

  /** Notifies, and where the desktop shows no notifications, as Sway and
   * Hyprland without a notification service, leaves the notice in the popover
   * until the next dictation. For what stays true once this one has ended and
   * nothing else says, as where its words are. Why VOCO ended it and where its
   * words went are two notices, and the popover then keeps both. It can't open
   * while VOCO still works on the words, so `later` is what remains true. */
  function say(title: string, body: string, later = body) {
    const { sessionId } = sessionRef.current;
    void showNotification(title, body).catch(() => {
      if (sessionRef.current.sessionId !== sessionId) return;
      const before = unshown?.sessionId === sessionId ? `${unshown.text} ` : "";
      unshown = { sessionId, text: `${before}${title}. ${later}` };
      clearNotice();
    });
  }

  /** Takes an earlier notice from the popover, but never what no notification
   * could say about this dictation: nobody has read that yet. */
  function clearNotice() {
    useStore.getState().setCaptureNotice(unshown?.sessionId === sessionRef.current.sessionId ? unshown.text : null);
  }

  async function startRecording(triggerId?: string) {
    const phase = sessionRef.current.phase;
    if (phase !== "idle" && phase !== "error") {
      return;
    }

    useStore.getState().setRecovery(null);
    const onboardingTest = triggerId === "onboarding:test";
    // The voice test and Say it show their words in VOCO's window only.
    const localTest = isLocalTrigger(triggerId);
    // A notice from an earlier attempt must not outlive the next start.
    if (!localTest) useStore.getState().setCaptureNotice(null);
    useStore.getState().setDictationPurpose(onboardingTest ? "onboarding" : localTest ? "words" : "cursor");
    if (onboardingTest) useStore.getState().setOnboardingTestPassed(false);
    activeTriggerIdRef.current = triggerId;
    desktopPasteSessionRef.current = false;
    dictationStreamRef.current?.cancel();
    dictationStreamRef.current = null;
    void browserDeliveryRef.current?.cancel();
    browserDeliveryRef.current = null;
    desktopStreamedSampleCountRef.current = 0;
    cancelledRef.current = null;
    captureFailure = null;
    screenLockedAtMs = Number.POSITIVE_INFINITY;
    sessionRef.current = startSession(sessionRef.current);
    const startingSessionId = sessionRef.current.sessionId;
    traceDictationEvent("recording_state_requested").catch(() => {});
    let nativeAttempt: { generation: number; selectionToken: string } | null = null;
    let webkitCaptureAttempted = false;
    let destinationSetupFailure = false;
    const invalidateNativeSelection = () => {
      if (!nativeAttempt || !isCurrentSession(startingSessionId) ||
          captureGeneration !== nativeAttempt.generation) return;
      const state = useStore.getState();
      if (state.captureBackendMode === "native" &&
          state.nativeCaptureSource?.selectionToken === nativeAttempt.selectionToken) {
        state.loseNativeCaptureSource?.();
      }
    };

    let startFailureTitle = "Dictation could not start";
    try {
      // A previous checkpoint that could not be deleted is retried here but
      // never holds up a new dictation, whose own checkpoint replaces its text.
      void finishJournal(true).catch(() => {});
      journal = null;
      journalOpened = Promise.resolve(false);
      // The speech runtime can't run on such a processor, so nothing records
      // and the reason replaces a recognizer failure. No answer, no refusal.
      if (processorProblem === undefined) processorProblem = await speechProcessorProblem().catch(() => undefined);
      assertOutputAllowed(startingSessionId);
      if (processorProblem) {
        startFailureTitle = "Processor not supported";
        throw new Error(processorProblem);
      }
      if (!localTest && !isBrowserTrigger(triggerId) && useStore.getState().config) {
        const paste = await getDesktopPasteStatus();
        assertOutputAllowed(startingSessionId);
        // The only desktop prerequisites; each paste goes to whatever has focus.
        if (!paste.enabled) {
          destinationSetupFailure = true;
          throw new Error("Desktop dictation is unavailable. Complete desktop input setup before recording.");
        }
        if (!paste.available) {
          startFailureTitle = paste.updated ? "Dictation could not start" : "Dictation setup incomplete";
          destinationSetupFailure = true;
          traceDictationEvent("dictation_desktop_paste_unavailable").catch(() => {});
          throw new Error(paste.detail);
        }
        if (!paste.streamingEnabled) {
          destinationSetupFailure = true;
          throw new Error("Streaming dictation is disabled in the desktop environment.");
        }
        desktopPasteSessionRef.current = true;
        // The snap opens its typing session with GNOME now, well before the
        // first words; returning to idle closes it.
        void beginDesktopTyping?.().catch(() => {});
        traceDictationEvent("dictation_desktop_paste_session_started").catch(() => {});
      }
      if (!localTest && !isBrowserTrigger(triggerId) && !desktopPasteSessionRef.current) {
        destinationSetupFailure = true;
        throw new Error("Desktop dictation is unavailable. Complete desktop input setup before recording.");
      }
      clearTranscript();
      setStatus("starting");
      startFailureTitle = "Microphone could not start";
      // The snap opens no microphone until its audio-record plug is connected,
      // nor while no lock could stop the recording. Any other answer, or none,
      // leaves the capture to report its own failure.
      const access = await recordingAccess().catch(() => null);
      assertOutputAllowed(startingSessionId);
      if (access?.allowed === false) throw new Error(access.detail ?? "Microphone access is blocked.");
      const captureSelection = captureSelectionRef.current?.() ?? { backend: "webkit" as const };
      let captureAdmission: CaptureAdmission = "pending";
      if (captureSelection.backend === "native" && !captureSelection.selectionToken) {
        throw new Error("Choose a microphone in Microphone settings.");
      }
      resetAudioLevel();
      clearCapturedAudio();
      recordingStartedAtMs = null;
      stopRequestedAtMs = null;
      setCursorDelivery("inactive");
      captureGeneration += 1;
      const generation = captureGeneration;
      let audioContext: AudioContext | null = null;
      debugNativeCaptureEnabledRef.current = false;
      // Field admission must not start capture or revoke an approved microphone,
      // and a field that can't be used is no fault of the microphone.
      if (isBrowserTrigger(triggerId)) {
        startFailureTitle = "Dictation could not start";
        const delivery = new BrowserStreamDelivery(() => isCurrentSession(startingSessionId) && !cancelledRef.current);
        browserDeliveryRef.current = delivery;
        await delivery.start(startingSessionId, triggerId).catch((error: unknown) => { throw new Error(told(error, () => BROWSER_FIELD_REFUSED)); });
        assertOutputAllowed(startingSessionId);
        setCursorDelivery("owned");
        startFailureTitle = "Microphone could not start";
      }
      if (!localTest) {
        const owned = new CrashJournal(crypto.randomUUID());
        journal = owned;
        // The disk can take seconds to open it, and the first words are spoken
        // by then, so the microphone doesn't wait for it.
        journalOpened = owned.begin(journalCleanup).then(() => true, () => {
          // Crash protection is optional: dictate without a checkpoint.
          if (journal === owned) journal = null;
          const { phase } = sessionRef.current;
          if (!isCurrentSession(startingSessionId) || cancelledRef.current || (phase !== "starting" && phase !== "recording")) return false;
          if (!crashRecoveryUnavailableNotified) {
            crashRecoveryUnavailableNotified = true;
            void showNotification("Crash recovery unavailable", "Dictation continues, but your words can't be recovered if VOCO closes before you stop.", true).catch(() => {});
          }
          return false;
        });
      }
      if (captureSelection.backend === "native") {
        nativeAttempt = { generation, selectionToken: captureSelection.selectionToken! };
        debugNativeCaptureEnabledRef.current = await debugNativeCaptureEnabled().catch(() => false);
        assertOutputAllowed(startingSessionId);
        const native = await beginNativeCapture({
          sessionId: startingSessionId, generation, selectionToken: captureSelection.selectionToken!,
          onSamples: (samples) => {
            if (!isCurrentSession(startingSessionId) || captureDescriptorRef.current?.generation !== generation) return 0;
            const accepted = appendRecordingSamples(samples);
            updateAudioLevel(...visualAudioLevels(samples));
            return accepted;
          },
          onInterrupted: (reason) => {
            invalidateNativeSelection();
            if (isCurrentSession(startingSessionId) && captureGeneration === generation) {
              void cancelRecording(told(reason, microphoneFailure));
            }
          },
          onLimit: () => { if (isCurrentSession(startingSessionId)) void stopAtLimit(); },
        }).catch((error: unknown) => { throw new Error(told(error, failure => access?.detail ?? microphoneFailure(failure))); });
        if (!isCurrentSession(startingSessionId) || cancelledRef.current) {
          await native.cancel().catch(() => {});
          assertOutputAllowed(startingSessionId);
        }
        nativeCaptureRef.current = native;
        captureDescriptorRef.current = native.descriptor;
        captureAdmission = "automatic";
      } else {
        webkitCaptureAttempted = true;
        nativeCaptureRef.current = null;
        audioContext = await ensureAudioContext();
        assertOutputAllowed(startingSessionId);
        captureDescriptorRef.current = createCaptureDescriptor({
          backend: "webkit", sessionId: startingSessionId, generation,
          sourceSampleRate: audioContext.sampleRate, sourceChannels: 1, deliveredChannels: 1,
          sourceIdentity: null, conversion: "webaudio-mono",
        });
      }
      assertOutputAllowed(startingSessionId);
      if (captureSelection.backend === "webkit") {
        const deviceId = useStore.getState().selectedDeviceId;
        let stream = primedStreamRef.current;
        if (stream && (primedDeviceIdRef.current !== deviceId || stream.getAudioTracks().some((track) => track.readyState === "ended"))) {
          stopMicrophoneStream(stream);
          stream = null;
          primedStreamRef.current = null;
        }
        if (stream) {
          primedStreamRef.current = null;
        } else if (primedStreamPromiseRef.current && primedDeviceIdRef.current === deviceId) {
          stream = await primedStreamPromiseRef.current.catch(() => null);
          primedStreamRef.current = null;
        }
        if (!stream) {
          stream = await openTracedMicrophoneStream(deviceId);
        }

        if (disposedRef.current || cancelledRef.current || sessionRef.current.sessionId !== startingSessionId) {
          stopMicrophoneStream(stream);
          assertOutputAllowed(startingSessionId);
        }
        streamRef.current = stream;
        setMicrophoneReadyState(true);
        console.info("Recording started");
        recordingStartedAtMs = performance.now();
        if (
          firstHotkeyPressMsRef.current !== null &&
          !initialHotkeyLatencyLogged
        ) {
          initialHotkeyLatencyLogged = true;
          console.info(
            `[timing] first hotkey press -> recording starts: ${Math.round(
              performance.now() - firstHotkeyPressMsRef.current,
            )}ms`,
          );
        }

        traceDictationEvent("recording_audio_context_ready").catch(() => {});

        const source = audioContext!.createMediaStreamSource(stream);
        sourceRef.current = source;
        traceDictationEvent("recording_media_source_created").catch(() => {});

        // The legacy fallback cannot prove a complete recording, so it is never typed.
        const workletOk = await connectWorklet(audioContext!, source);
        assertOutputAllowed(startingSessionId);
        captureAdmission = workletOk ? "automatic" : "manual-review";
        if (!workletOk) {
          // The popover cannot open during dictation, so notify instead.
          if (!localTest) {
            interruptionNotifiedSession = startingSessionId;
            void showNotification("Dictation won't be typed", "VOCO can't confirm it is receiving all of your audio, so it won't type this recording. Stop and try again.").catch(() => {});
          }
          connectScriptProcessor(audioContext!, source);
          traceDictationEvent("recording_script_processor_connected").catch(() => {});
        } else {
          traceDictationEvent("recording_worklet_connected").catch(() => {});
        }

        captureHealthRef.current = monitorCaptureHealth({
          stream,
          onInterrupted: (reason) => {
            traceDictationEvent("dictation_capture_health_interrupted").catch(() => {});
            void cancelRecording(reason);
          },
          onDurationLimit: () => { void stopAtLimit(); },
        });
      } else {
        setMicrophoneReadyState(true);
        recordingStartedAtMs = performance.now();
      }

      sessionRef.current = markRecording(sessionRef.current);
      if (captureAdmission === "automatic") {
        const rate = recordingSampleRate();
        let firstPhraseDispatched = false;
        let waitNotified = false;
        dictationStreamRef.current = new DictationStream(async (text, correlation) => {
          assertOutputAllowed(startingSessionId);
          // Setup and Say it exercise recognition without owning or mutating another app.
          if (localTest) return;
          const browser = browserDeliveryRef.current;
          if (browser) {
            await browser.append(text);
            return;
          }
          const started = performance.now();
          traceDictationEvent("dictation_desktop_paste_requested").catch(() => {});
          const result = await pasteDesktopText(text, correlation);
          if (result.outcome !== "dispatched") throw new Error("Desktop phrase paste was not dispatched.");
          // Words go out again, so another wait is worth saying again.
          waitNotified = false;
          // The old queue still records its actual native outcome, but a late
          // completion must not update a replacement session's UI or timings.
          if (!isCurrentSession(startingSessionId) || cancelledRef.current) return;
          traceDesktopPasteMetrics(result);
          traceDictationEvent("dictation_desktop_paste_dispatched", { durationMs: Math.round(performance.now() - started) }).catch(() => {});
          if (!firstPhraseDispatched && recordingStartedAtMs !== null) {
            firstPhraseDispatched = true;
            traceDictationEvent("dictation_desktop_first_phrase_dispatched", { durationMs: Math.round(performance.now() - recordingStartedAtMs) }).catch(() => {});
          }
        }, (text) => {
          if (!isCurrentSession(startingSessionId)) return;
          setTranscript(text);
          journal?.update(text);
        }, (error, kind) => {
          if (!isCurrentSession(startingSessionId) || cancelledRef.current) return;
          traceDictationEvent("dictation_desktop_stream_failed").catch(() => {});
          // The reason may say what to do itself, and setup's own line and button
          // say to finish the test and test again.
          if (onboardingTest) setError(`Voice test paused: ${told(error, recognitionFailure)}`);
          else if (localTest) setError(`VOCO couldn't check that: ${told(error, recognitionFailure)}`);
          else if (sessionRef.current.phase === "recording") {
            if (kind === "delivery") {
              // A delivery failure stops typing; healthy recognition runs through Stop.
              void showNotification("VOCO stopped typing", "It's still listening. When you stop, VOCO copies the rest of your words to the clipboard.").catch(() => {});
            } else {
              // Nothing more will be recognized, so VOCO never shows that it is
              // listening: the dictation ends here, as at Stop, which types
              // what was already recognized and then reports the interruption.
              void endRecording();
            }
          }
        }, (event, durationMs) => {
          if (!isCurrentSession(startingSessionId) || cancelledRef.current) return;
          // Once the microphone has failed, VOCO neither hears nor types more.
          if (event === "loading" && !captureFailure) {
            // Listening with no words coming would look broken, and a dictation's
            // words go to whatever has the keyboard once they do.
            void showNotification("Speech model is loading", localTest
              ? "VOCO keeps what you say and shows it once the model has loaded."
              : "VOCO keeps what you say and types it once the model has loaded. Stay in your text field.").catch(() => {});
          }
          if (localTest) return;
          if (event === "updated") {
            // Nothing VOCO hears from now on would be typed, so it ends the
            // dictation as a lock does, and keeps the words where a restart finds
            // them. The failed paste's own event follows.
            updatedSession = startingSessionId;
            void endRecording();
            return;
          }
          const waits = event === "unread" || event === "shell" || event === "no-app" || event === "menu";
          if (waits && !waitNotified && sessionRef.current.phase === "recording") {
            // The app is busy, nothing that takes text has the keyboard, or GNOME
            // itself or an open menu has it. Stop says itself where the words went.
            waitNotified = true;
            void showNotification("VOCO is waiting to type", event === "shell" ? SHELL_HAS_KEYBOARD
              : event === "no-app" ? NO_APP_HAS_KEYBOARD
              : event === "menu" ? MENU_HAS_KEYBOARD
              : `${UNREAD_COPY} VOCO then types the rest, or copies it all if you stop.`).catch(() => {});
          }
          const name = event === "appended" ? "dictation_desktop_live_prefix_dispatched"
            : event === "deferred" || waits ? "dictation_desktop_paste_deferred"
            : event === "loading" ? "dictation_speech_model_loading"
            : `dictation_desktop_snapshot_${event}`;
          traceDictationEvent(name, durationMs === undefined ? null : { durationMs }).catch(() => {});
        }, startingSessionId, !localTest && performanceLogMayBeOn(), localTest && !onboardingTest, !localTest && !browserDeliveryRef.current);
        // Audio can arrive while the worklet is starting. Keep planner offsets
        // aligned with the complete retained source, including that prefix.
        const prefix = collectAudioSamplesRange(audioBufferRef.current, 0, audioBufferRef.current.sampleCount);
        dictationStreamRef.current?.pushAudio?.(prefix, rate);
        desktopStreamedSampleCountRef.current = prefix.length;
        traceDictationEvent("dictation_desktop_stream_started").catch(() => {});
      }
      nativeCaptureRef.current?.startDelivery();
      setStatus("recording");
      traceDictationEvent("recording_state_active").catch(() => {});

      const queuedStop = consumeQueuedStop(sessionRef.current);
      sessionRef.current = queuedStop.state;
      if (queuedStop.shouldStop) {
        void stopRecording();
      }
    } catch (err) {
      if (!isCurrentSession(startingSessionId)) return;
      // A start that failed before its capture took the stream opened for it.
      releasePrimedStream();
      if (!cancelledRef.current) invalidateNativeSelection();
      await teardownAudioGraph().catch(() => {});
      void browserDeliveryRef.current?.cancel();
      if (!isCurrentSession(startingSessionId)) return;
      releaseRecordingOrigin(triggerId);
      // Invalidate a failed WebKit capture before retained audio takes the
      // recovery path. Cancellation and pre-capture destination rejection do
      // not revoke readiness; native selection invalidation is guarded above.
      if (webkitCaptureAttempted && !cancelledRef.current) setMicrophoneReadyState(false);
      resetAudioLevel();
      let cleanupFailure: unknown = null;
      await finishJournal().catch(failure => { cleanupFailure = failure; });
      if (cleanupFailure) {
        interruptRecording(errorMessage(cleanupFailure));
        return;
      }
      // Teardown can flush a WebKit prefix even when cancellation or failure
      // happened before Listening. Retention belongs to the received samples,
      // not the backend or interruption reason.
      if (audioBufferRef.current.sampleCount > 0) {
        interruptRecording(cancelledRef.current ?? `Microphone startup failed: ${errorMessage(err)}`);
        return;
      }
      if (cancelledRef.current) {
        finalizeIdleState();
        useStore.getState().setCaptureNotice(cancelledRef.current);
        return;
      }
      if (destinationSetupFailure) {
        finalizeIdleState();
        setError(null);
        useStore.getState().setCaptureNotice(errorMessage(err));
        void showNotification(startFailureTitle, errorMessage(err)).catch(() => {});
        return;
      }
      setStatus("error");
      sessionRef.current = failSession(sessionRef.current);
      // An error with a name of its own is the browser engine's, whose message
      // says neither what happened nor what to do. Not all are DOMExceptions.
      const name = String((err as { name?: unknown } | null)?.name ?? "Error");
      const message = name === "Error" ? errorMessage(err)
        : told(err, () => windowMicrophoneFailure(name), `${name}: ${errorMessage(err)}`);
      setError(message);
      // A Say it check says why where it was asked.
      if (!localTest || onboardingTest) void showNotification(startFailureTitle, message).catch(() => {});
    }
  }

  /** The person's Stop. A press that comes before it is done is for the next
   * dictation (`requestToggle`). */
  function stopRecording() {
    return finishRecording("stopping");
  }

  /** VOCO ends the recording by itself: its limit, a failure or a cancel. */
  function endRecording() {
    return finishRecording("ending");
  }

  async function finishRecording(phase: "stopping" | "ending") {
    if (sessionRef.current.phase !== "recording") return;
    const stoppingSessionId = sessionRef.current.sessionId;
    sessionRef.current = requestSessionStop(sessionRef.current, phase);
    traceDictationEvent("dictation_recording_stopped").catch(() => {});
    stopRequestedAtMs = performance.now();
    if (recordingStartedAtMs !== null) {
      traceDictationEvent("dictation_recording_duration", {
        durationMs: Math.round(stopRequestedAtMs - recordingStartedAtMs),
      }).catch(() => {});
    }
    setStatus("processing");
    try {
      try {
        const sampleRate = await teardownAudioGraph();
        if (!isCurrentSession(stoppingSessionId)) return;
        traceDictationEvent("dictation_audio_teardown_completed", {
          trackSampleRate: sampleRate,
          durationMs: Math.round(audioBufferRef.current.sampleCount / sampleRate * 1000),
        }).catch(() => {});
      } catch (error) {
        if (!(error instanceof AudioCaptureFlushError) || !isCurrentSession(stoppingSessionId)) throw error;
        if (!endCapture(error.message)) {
          // Without a stream queue the capture was never verified, so nothing was typed.
          cancelledRef.current ??= dictationStreamRef.current ? error.message : UNVERIFIED_CAPTURE_REASON;
          dictationStreamRef.current?.cancel();
          useStore.getState().setCaptureNotice(cancelledRef.current);
          throw error;
        }
        // Rust refuses the next capture until one whose Stop failed is cancelled.
        void nativeCaptureRef.current?.cancel().catch(() => {});
        nativeCaptureRef.current = null;
      }
      assertOutputAllowed(stoppingSessionId);
      resetAudioLevel();
      const queue = dictationStreamRef.current;
      if (!queue) {
        await finishJournal();
        // Unverified capture is never typed.
        if (audioBufferRef.current.sampleCount) {
          interruptRecording(UNVERIFIED_CAPTURE_REASON);
        } else {
          finalizeIdleState();
        }
        return;
      }
      const started = performance.now();
      // Silence that the microphone's failure ended has no words to wait for.
      if (captureFailure && heldOnlySilence(audioBufferRef.current)) queue.cancel();
      else enqueueDesktopPhrase(audioBufferRef.current.sampleCount);
      // A recognition failure ends the dictation like a Stop: what was
      // recognized before it and isn't typed is copied or kept below, and only
      // then is the interruption reported.
      const finishing = queue.finish().then(
        (result) => ({ ...result, failure: null as RecognitionFailure | null }),
        (error: unknown) => {
          if (!(error instanceof RecognitionFailure)) throw error;
          return { undelivered: error.undelivered, uncertain: error.uncertain, complete: false, text: "", failure: error as RecognitionFailure | null };
        });
      // A paste that fails says that the snap was updated under VOCO, but none
      // goes out once the microphone has failed, and one in flight can wait
      // seconds for a menu to close.
      const noteUpdate = async () => {
        if ((await getDesktopPasteStatus().catch(() => null))?.updated) updatedSession = stoppingSessionId;
      };
      // The worker mostly answers sooner, but can take a minute, as while the
      // speech model loads, and the person would go on talking to a microphone
      // that has failed.
      let toldFailure: string | null = null;
      if (captureFailure) {
        const finished = await Promise.race([finishing.then(() => true), lockMayStillCome(started).then(noteUpdate).then(() => false)]);
        assertOutputAllowed(stoppingSessionId);
        if (!finished && !lostWithScreen() && updatedSession !== stoppingSessionId) {
          toldFailure = sentence(captureFailure.reason);
          traceDictationEvent("dictation_interrupted").catch(() => {});
          say("Dictation interrupted", `${toldFailure} ${STILL_RECOGNIZING}`, toldFailure);
        }
      }
      const { undelivered, uncertain, complete, text, failure } = await finishing;
      if (captureFailure) await noteUpdate();
      assertOutputAllowed(stoppingSessionId);
      const browser = browserDeliveryRef.current;
      browserDeliveryRef.current = null;
      // Every append already had its exact receipt, so Stop only releases the
      // lease, as a desktop paste is never checked again. A field that stopped
      // taking text is handled like a failed paste: the rest is copied below.
      void browser?.cancel();
      if (!failure) {
        traceDictationEvent("dictation_desktop_stream_flush_completed", { durationMs: Math.round(performance.now() - started) }).catch(() => {});
        if (stopRequestedAtMs !== null) traceDictationEvent("dictation_stop_to_final_transcript", { durationMs: Math.round(performance.now() - stopRequestedAtMs) }).catch(() => {});
      }
      dictationStreamRef.current = null;
      let lastUnread = false;
      let copiedNotice: string | null = null;
      if (undelivered.trim() && (desktopPasteSessionRef.current || browser)) {
        // Text the app did not take (or may not have taken) is never replayed;
        // the clipboard lets the user paste it themselves, and Review keeps
        // the dictation when even the copy fails. The copy keeps its joining
        // space, so pasting it after the words that arrived keeps them apart.
        // A VOCO the snap was updated under goes to Review first, which the next
        // one shows too: its copy would fail, or end as it quits.
        const updated = updatedSession === stoppingSessionId;
        const kept = updated && await keepJournal();
        if (!kept) copiedNotice = await copyRest(undelivered, queue.session, uncertain);
        assertOutputAllowed(stoppingSessionId);
        if (!copiedNotice) {
          if (!kept && !(await keepJournal())) throw new Error("VOCO couldn't paste, copy or save this dictation.");
          assertOutputAllowed(stoppingSessionId);
          traceDictationEvent("dictation_desktop_remainder_kept").catch(() => {});
          clearNotice();
          if (updated) {
            // No press starts a dictation before the restart, and one notice says
            // why this one ended, whatever else failed.
            say("VOCO was updated", KEPT_AT_UPDATE + refuseQueuedStart("."));
            finalizeIdleState();
            return;
          }
          say("Dictation saved in Review", SAVED_IN_REVIEW + refuseQueuedStart());
        }
      } else if (desktopPasteSessionRef.current && !browser && await desktopPasteUnread(queue.session).catch(() => false)) {
        // Every word went out, but nobody took the last ones, which for a short
        // dictation is all of it. They are still on the clipboard, and the
        // space below would replace them.
        assertOutputAllowed(stoppingSessionId);
        lastUnread = true;
        copiedNotice = UNREAD_COPY;
      }
      if (copiedNotice) {
        traceDictationEvent("dictation_desktop_remainder_copied").catch(() => {});
        clearNotice();
        // The next dictation's first paste would replace the copy.
        const unread = copiedNotice === UNREAD_COPY;
        const notStarted = refuseQueuedStart(unread
          ? ", which would replace these words: press the shortcut again once they are in the app."
          : ", which would replace these words: paste them, then press the shortcut again.");
        // One the person starts while they wait does so too, as VOCO can't tell
        // a busy app from keys that went nowhere.
        say("Dictation copied to clipboard",
          copiedNotice + (notStarted || (unread ? " Until then, a new dictation replaces them." : "")));
      }
      // A recognition failure is reported only now that the words recognized
      // before it are typed, copied or in Review.
      if (failure) {
        queue.cancel();
        throw new Error(told(failure, recognitionFailure));
      }
      // So is a microphone that failed, unless it went with the screen: then the
      // lock ended the dictation, and VOCO says so. After an update of the snap
      // `finishJournal` says what ended it.
      if (captureFailure) {
        if (!toldFailure && updatedSession !== stoppingSessionId) {
          await lockMayStillCome(captureFailure.atMs);
          assertOutputAllowed(stoppingSessionId);
          if (!lostWithScreen()) throw new Error(captureFailure.reason);
        }
        clearNotice();
      }
      // A desktop dictation that typed all of a finished sentence gets one space
      // after it, pasted on its own as the address bar keeps it, so the next
      // dictation or typing starts apart. Its paste reaches no hypothesis, and
      // a failure loses no words, so it only leaves a trace.
      if (complete && !lastUnread && text && endsSentence(text) && desktopPasteSessionRef.current && !browser && !cancelledRef.current) {
        const spaced = await pasteDesktopText(" ").then(result => result.outcome === "dispatched", () => false);
        assertOutputAllowed(stoppingSessionId);
        if (spaced) traceDictationEvent("dictation_desktop_stop_space_dispatched").catch(() => {});
        else traceDictationEvent("dictation_desktop_stop_space_failed").catch(() => {});
      }
      // The dictation completed, so a missed checkpoint no longer matters;
      // checkpoint text that could not be deleted still takes the recovery path.
      await finishJournal().catch(failure => { if (failure instanceof CrashJournalCleanupError) throw failure; });
      // Silence is valid audio, so a muted microphone interrupts nothing, and
      // one that sends nothing at all only after five seconds. After a second or
      // more of either alone, the person would wait for words in vain.
      // Say it has its own answer to a check that heard nothing.
      const { dictationPurpose } = useStore.getState();
      const silent = dictationPurpose === "words" || toldFailure || updatedSession === stoppingSessionId ? null : heardNothing(stopRequestedAtMs);
      const tellsSilence = silent !== null && dictationPurpose === "cursor";
      const tookLong = stopRequestedAtMs !== null && performance.now() - stopRequestedAtMs > QUEUED_START_LIMIT_MS;
      const notStarted = tellsSilence || tookLong ? refuseQueuedStart() : "";
      finalizeIdleState();
      // VOCO's window says why once the dictation is over, as for any interruption.
      const why = toldFailure ?? silent;
      if (why) setError(why);
      // One notice, however many reasons refuse the press.
      if (tellsSilence) void showNotification("VOCO heard nothing", silent + notStarted).catch(() => {});
      else if (notStarted) say("Dictation finished", "It took longer than usual." + notStarted);
    } catch (error) {
      if (!isCurrentSession(stoppingSessionId)) return;
      dictationStreamRef.current?.cancel();
      void browserDeliveryRef.current?.cancel();
      resetAudioLevel();
      let cleanupFailure: unknown = null;
      await finishJournal().catch(failure => { cleanupFailure = failure; });
      traceDictationEvent("dictation_desktop_stream_failed").catch(() => {});
      interruptRecording(cleanupFailure ? errorMessage(cleanupFailure) : cancelledRef.current ?? (useStore.getState().dictationPurpose === "onboarding"
        ? `Voice test stopped: ${sentence(errorMessage(error))}`
        : sentence(errorMessage(error))));
    }
  }

  /** Why a recording of a second or more until then brought no words, where its
   * microphone is the reason. The clock says how long it was: a microphone that
   * sent nothing has no samples to count. */
  function heardNothing(untilMs: number | null): string | null {
    if (recordingStartedAtMs === null || untilMs === null || untilMs - recordingStartedAtMs < 1000) return null;
    const audio = audioBufferRef.current;
    if (useStore.getState().transcript.trim() || !heldOnlySilence(audio)) return null;
    return audio.sampleCount ? HEARD_ONLY_SILENCE : HEARD_NO_SOUND;
  }

  /** A capture at its limit ends the dictation. Nobody pressed Stop, and the
   * person may still be talking, so VOCO says why. Where it heard only silence
   * the end itself says so, and to start again would only repeat that. */
  async function stopAtLimit() {
    if (sessionRef.current.phase === "recording" && useStore.getState().dictationPurpose === "cursor" && !heardNothing(performance.now())) {
      say("Dictation stopped", STOPPED_AT_LIMIT);
    }
    await endRecording();
  }

  async function cancelRecording(reason: string) {
    const { phase } = sessionRef.current;
    if (phase === "idle" || phase === "error" || cancelledRef.current) return;
    if (!endCapture(reason)) {
      cancelledRef.current = reason;
      dictationStreamRef.current?.cancel();
      void browserDeliveryRef.current?.cancel();
    }
    // The session now ends without the Stop a live notice asked for, so the
    // interruption still notifies.
    if (interruptionNotifiedSession === sessionRef.current.sessionId) interruptionNotifiedSession = null;
    captureHealthRef.current?.dispose();
    captureHealthRef.current = null;
    if (sessionRef.current.phase === "recording") {
      await endRecording();
    }
  }


  function dispose() {
    disposedRef.current = true;
    dictationStreamRef.current?.cancel();
    void browserDeliveryRef.current?.cancel();
    releaseRecordingOrigin();
    lifecycleEpochRef.current += 1;
    sessionRef.current = {
      ...finishSessionIdle(sessionRef.current),
      sessionId: sessionRef.current.sessionId + 1,
    };
    captureHealthRef.current?.dispose();
    captureHealthRef.current = null;
    workletFlushRef.current?.cancel();
    workletFlushRef.current = null;
    disconnectAudioGraph();
    const native = nativeCaptureRef.current;
    nativeCaptureRef.current = null;
    void native?.cancel().catch(() => {});
    stopMicrophoneStream(primedStreamRef.current);
    primedStreamRef.current = null;
    primedStreamPromiseRef.current = null;
    void audioContextRef.current?.close().catch(() => {});
    audioContextRef.current = null;
    clearCapturedAudio();
    void finishJournal().catch(() => {});
    const state = useStore.getState();
    if (state.dictationPurpose !== "onboarding") {
      clearTranscript();
      state.setRecovery(null);
      state.setCaptureNotice(null);
      setStatus("idle");
      setError(null);
    }
  }

  return {
    startRecording,
    stopRecording,
    stopAtLimit,
    cancelRecording,
    noteScreenLock,
    finalizeIdleState,
    isCurrentSession,
    releaseRecordingOrigin,
    say,
    dispose,
  };
}
