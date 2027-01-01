// Execute the production lifecycle factory with deterministic IPC. This proves
// Start/Stop ordering and cleanup, not physical delivery or microphone capture.
import { beforeEach, expect, it, vi } from "vitest";
const ipc = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({ invoke: ipc }));
import {
  appendAudioSamples,
  clearAudioCaptureBuffer,
  createAudioCaptureBuffer,
} from "@/lib/audioCaptureBuffer";
import { AudioCaptureFlushError } from "@/lib/audioCaptureFlush";
import { RecognitionFailure } from "@/lib/dictationStream";
import * as session from "@/lib/dictationSession";
import {
  createDictationRecording,
  type DictationRecordingEnv,
} from "@/lib/dictationRecording";
import type { NativeCaptureSession } from "@/lib/nativeCapture";
import type { DictationPurpose } from "@/store/useStore";
import captureShim from "../../src-tauri/native/native_capture_pulse.c?raw";
import captureWorker from "../../src-tauri/src/native_capture/mod.rs?raw";
import captureBackend from "../../src-tauri/src/native_capture/pulse.rs?raw";
import captureRenderer from "./nativeCapture.ts?raw";

// Commands that reject in the current test; every other command succeeds.
const failing = new Set<string>();
beforeEach(() => {
  failing.clear();
  ipc.mockReset().mockImplementation(async (command: string, args?: { request?: object }) => {
    if (failing.has(command)) throw new Error("read-only filesystem");
    if (command === "get_crash_journal_epoch") return 1;
    if (command === "speech_stream") return { ...args?.request, mode: "append-only", text: null };
  });
});

function deferred<T = void>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function harness() {
  const ref = <T>(current: T) => ({ current });
  const noop = vi.fn();
  const current = ref(session.createDictationSessionState());
  const cancelled = ref<string | null>(null);
  const queue = ref<{ session: string; finish(): Promise<{ undelivered: string; uncertain?: boolean }>; cancel(): void } | null>(null);
  const pasteSession = ref(false);
  const state = {
    config: { hotkey: "Alt+D" },
    recovery: null as unknown, transcript: "", setCaptureNotice: vi.fn(),
    setSurface: vi.fn(),
    setRecovery: vi.fn((value: unknown) => { state.recovery = value; }),
    selectedDeviceId: null as string | null,
    dictationPurpose: "cursor" as DictationPurpose,
    setDictationPurpose: vi.fn((purpose: DictationPurpose) => { state.dictationPurpose = purpose; }),
    setOnboardingTestPassed: vi.fn(),
  };
  const status = { detail: "Desktop input is ready.", enabled: true, available: true, streamingEnabled: true };
  const pasteStatus = vi.fn(async () => ({ ...status }));
  // Startup ends at source selection unless a test picks a capture backend,
  // so no microphone is opened.
  const captureSelection = vi.fn(() => ({ backend: "native" as const, selectionToken: "" }));
  // Whether the dictation's last paste is in front of the copy, and whether no
  // app has taken that paste when nothing is left to copy.
  const copy = vi.fn(async (_text: string, _session?: string) => false);
  const unread = vi.fn(async (_session: string) => false);
  const trace = vi.fn(async (_event: string) => {});
  const setError = vi.fn();
  const notify = vi.fn(async (_summary: string, _body: string) => {});
  const microphone: { allowed: boolean; detail?: string } = { allowed: true };
  const processor: { problem: string | null } = { problem: null };
  const audioBuffer = createAudioCaptureBuffer();
  const env = {
    sessionRef: current,
    disposedRef: ref(false),
    cancelledRef: cancelled,
    browserDeliveryRef: ref(null),
    dictationStreamRef: queue,
    desktopPasteSessionRef: pasteSession,
    desktopStreamedSampleCountRef: ref(0),
    activeTriggerIdRef: ref<string | undefined>(undefined),
    nativeCaptureRef: ref(null),
    captureDescriptorRef: ref(null),
    captureSelectionRef: ref(captureSelection),
    firstHotkeyPressMsRef: ref<number | null>(null),
    debugNativeCaptureEnabledRef: ref(false),
    audioBufferRef: ref(audioBuffer),
    lifecycleEpochRef: ref(0),
    audioContextRef: ref(null),
    primedStreamRef: ref(null),
    primedStreamPromiseRef: ref(null),
    captureHealthRef: ref(null),
    workletFlushRef: ref(null),
    streamRef: ref(null),
    sourceRef: ref(null),
    primedDeviceIdRef: ref(null),
    useStore: { getState: () => state },
    getDesktopPasteStatus: pasteStatus,
    pasteDesktopText: vi.fn(async () => ({ outcome: "dispatched" })),
    copyDesktopText: copy,
    desktopPasteUnread: unread,
    traceDictationEvent: trace,
    showNotification: notify,
    setStatus: noop,
    setTranscript: noop,
    setError,
    setMicrophoneReadyState: vi.fn(),
    clearTranscript: vi.fn(() => { state.transcript = ""; }),
    resetAudioLevel: vi.fn(),
    updateAudioLevel: noop,
    clearCapturedAudio: vi.fn(() => clearAudioCaptureBuffer(audioBuffer)),
    setCursorDelivery: noop,
    recordingSampleRate: () => 16000,
    appendRecordingSamples: () => 0,
    enqueueDesktopPhrase: vi.fn(),
    teardownAudioGraph: vi.fn(async () => 16000),
    disconnectAudioGraph: noop,
    ensureAudioContext: vi.fn(async () => ({}) as AudioContext),
    openTracedMicrophoneStream: vi.fn(async () => ({ getTracks: () => [] }) as unknown as MediaStream),
    connectWorklet: vi.fn(async () => true),
    connectScriptProcessor: noop,
    traceDesktopPasteMetrics: noop,
    performanceLogMayBeOn: () => true,
    debugNativeCaptureEnabled: vi.fn(async () => false),
    beginNativeCapture: vi.fn(),
    releaseBrowserRecording: vi.fn(async () => {}),
    microphoneAccess: vi.fn(async () => ({ ...microphone })),
    speechProcessorProblem: vi.fn(async () => processor.problem),
  } as unknown as DictationRecordingEnv;
  const recording = createDictationRecording(env);
  // Puts the harness in a live desktop recording that Stop can finish.
  const recordingWith = (finish: () => Promise<{ undelivered: string; uncertain?: boolean }>) => {
    pasteSession.current = true;
    current.current = session.markRecording(session.startSession(current.current));
    queue.current = { session: "stream", finish: vi.fn(finish), cancel: vi.fn() };
  };
  return {
    ...recording,
    env,
    unmount: recording.dispose,
    recordingWith,
    state, current, cancelled, queue, pasteSession, status,
    pasteStatus, captureSelection, copy, unread, trace, setError, notify, microphone, processor,
  };
}

const journalCalls = (name: string) => ipc.mock.calls
  .filter(([command]) => command === name)
  .map(([, args]) => (args as { id: string }).id);
const journalDeletions = () => journalCalls("finish_crash_journal");

// A native recording with an open crash journal, stopped through a fixture queue.
async function journaledRecording(h: ReturnType<typeof harness>, finish: () => Promise<{ undelivered: string }>) {
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  await h.startRecording();
  expect(h.current.current.phase).toBe("recording");
  h.queue.current?.cancel();
  h.queue.current = { session: "stream", finish: vi.fn(finish), cancel: vi.fn() };
}

it.each([
  { change: { enabled: false }, title: "Dictation could not start", notice: "Desktop dictation is unavailable. Complete desktop input setup before recording." },
  { change: { available: false, detail: "Sign out and back in once after installing VOCO." }, title: "Dictation setup incomplete", notice: "Sign out and back in once after installing VOCO." },
  { change: { streamingEnabled: false }, title: "Dictation could not start", notice: "Streaming dictation is disabled in the desktop environment." },
])("explains missing desktop input before capture without an error screen: $notice", async ({ change, title, notice }) => {
  const h = harness();
  Object.assign(h.status, change);
  await h.startRecording();
  expect(h.captureSelection).not.toHaveBeenCalled();
  expect(h.current.current.phase).toBe("idle");
  expect(h.state.setCaptureNotice).toHaveBeenCalledWith(notice);
  expect(h.notify).toHaveBeenCalledExactlyOnceWith(title, notice);
  expect(h.setError).toHaveBeenCalledWith(null);
  expect(h.env.setMicrophoneReadyState).not.toHaveBeenCalled();
});

it("reaches source selection from input readiness alone, with no destination binding", async () => {
  const h = harness();
  await h.startRecording();
  expect(h.pasteStatus).toHaveBeenCalledOnce();
  expect(h.pasteSession.current).toBe(true);
  expect(h.trace).toHaveBeenCalledWith("dictation_desktop_paste_session_started");
  // The fixture stops at source selection, after every destination check.
  expect(h.captureSelection).toHaveBeenCalledOnce();
  expect(h.setError).toHaveBeenLastCalledWith("Choose a microphone in Microphone settings.");
});

it("closes a microphone stream opened ahead of a start that the start never took", async () => {
  // The start is refused before it reaches the microphone.
  const h = harness();
  const stop = vi.fn();
  h.env.primedStreamRef.current = { getTracks: () => [{ stop }] } as unknown as MediaStream;
  Object.assign(h.microphone, { allowed: false, detail: "Microphone access is blocked." });
  await h.startRecording();
  expect(h.env.openTracedMicrophoneStream).not.toHaveBeenCalled();
  expect(stop).toHaveBeenCalledOnce();
  expect(h.env.primedStreamRef.current).toBeNull();
});

it.each(["cursor", "onboarding:test"])("names the snap's microphone connection before opening a microphone (%s)", async (trigger) => {
  const h = harness();
  const detail = "The VOCO snap can't use the microphone yet. Run snap connect voco:audio-record, then try again.";
  Object.assign(h.microphone, { allowed: false, detail });
  await h.startRecording(trigger === "cursor" ? undefined : trigger);
  expect(h.captureSelection).not.toHaveBeenCalled();
  expect(h.env.beginNativeCapture).not.toHaveBeenCalled();
  expect(h.env.openTracedMicrophoneStream).not.toHaveBeenCalled();
  expect(h.current.current.phase).toBe("error");
  expect(h.setError).toHaveBeenLastCalledWith(detail);
  expect(h.notify).toHaveBeenCalledWith("Microphone could not start", detail);
});

it.each([
  { trigger: undefined, notified: true },
  { trigger: "onboarding:test", notified: true },
  { trigger: "words:check", notified: false },
])("names a processor the speech runtime can't use before anything records ($trigger)", async ({ trigger, notified }) => {
  const h = harness();
  const problem = "VOCO's speech recognition needs a processor with AVX2, FMA and F16C; this one lacks F16C. In a virtual machine, pass the host CPU through.";
  h.processor.problem = problem;
  await h.startRecording(trigger);
  expect(h.pasteStatus).not.toHaveBeenCalled();
  expect(h.env.microphoneAccess).not.toHaveBeenCalled();
  expect(h.captureSelection).not.toHaveBeenCalled();
  expect(ipc.mock.calls.some(([command]) => command === "speech_stream")).toBe(false);
  expect(h.current.current.phase).toBe("error");
  expect(h.setError).toHaveBeenLastCalledWith(problem);
  // Say it says why in its own window.
  expect(h.notify.mock.calls).toEqual(notified ? [["Processor not supported", problem]] : []);
  // The answer serves the next start too.
  await h.startRecording(trigger);
  expect(h.env.speechProcessorProblem).toHaveBeenCalledOnce();
});

it("asks about the processor once and records when it can", async () => {
  const h = harness();
  await h.startRecording();
  await h.startRecording();
  expect(h.env.speechProcessorProblem).toHaveBeenCalledOnce();
  expect(h.captureSelection).toHaveBeenCalledTimes(2);
});

it("records when the processor check can't answer, and asks again next time", async () => {
  const h = harness();
  vi.mocked(h.env.speechProcessorProblem).mockRejectedValueOnce(new Error("no answer"));
  await h.startRecording();
  expect(h.captureSelection).toHaveBeenCalledOnce();
  await h.startRecording();
  expect(h.env.speechProcessorProblem).toHaveBeenCalledTimes(2);
});

it("leaves the microphone to the capture when its access check can't answer", async () => {
  const h = harness();
  vi.mocked(h.env.microphoneAccess).mockRejectedValueOnce(new Error("no snapctl"));
  await h.startRecording();
  // The fixture reaches source selection, past the check.
  expect(h.captureSelection).toHaveBeenCalledOnce();
});

it("ends the dictation at a live recognition failure and notifies once", async () => {
  const h = harness();
  failing.add("speech_stream");
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  const interrupted = () => h.notify.mock.calls.filter(([title]) => title === "Dictation interrupted");
  await h.startRecording();
  // Nothing more will be recognized, so VOCO doesn't go on showing that it
  // listens until someone presses Stop (#353).
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
  expect(h.setError).toHaveBeenLastCalledWith("read-only filesystem.");
  expect(interrupted()).toHaveLength(1);
  expect(interrupted()[0]![1]).toBe("Nothing was typed. read-only filesystem.");
  // A Stop pressed after it finds nothing to stop.
  await h.stopRecording();
  expect(interrupted()).toHaveLength(1);
  // Live failures notify instead of setting a notice the popover cannot show.
  expect(h.state.setCaptureNotice.mock.calls.every(([notice]) => notice === null)).toBe(true);
});

it("says once that the words wait while the worker loads the speech model, and types them after", async () => {
  vi.useFakeTimers();
  try {
    const h = harness();
    const loaded = deferred();
    const answer = ipc.getMockImplementation()!;
    ipc.mockImplementation(async (command: string, args?: { request?: { op?: string } }) => {
      if (command === "speech_stream" && args?.request?.op === "start") await loaded.promise;
      if (command === "speech_stream" && args?.request?.op === "finish") return { ...args.request, mode: "append-only", text: "Kept." };
      return answer(command, args);
    });
    h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
    vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
      descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
    } as unknown as NativeCaptureSession);
    vi.mocked(h.env.enqueueDesktopPhrase).mockImplementation(() => h.env.dictationStreamRef.current!.enqueue!());
    await h.startRecording();
    await vi.advanceTimersByTimeAsync(3500);
    expect(h.notify.mock.calls).toEqual([["Speech model is loading", "VOCO keeps what you say and types it once the model has loaded. Stay in your text field."]]);
    expect(h.current.current.phase).toBe("recording");
    const stopped = h.stopRecording();
    await vi.advanceTimersByTimeAsync(5000);
    loaded.resolve();
    await vi.advanceTimersByTimeAsync(1000);
    await stopped;
    expect(vi.mocked(h.env.pasteDesktopText).mock.calls.map(([text]) => text)).toEqual(["Kept.", " "]);
    expect(h.notify).toHaveBeenCalledOnce();
    expect(h.current.current.phase).toBe("idle");
  } finally {
    vi.useRealTimers();
  }
});

it.each(["onboarding:test", "words:check"])("says so for a recording that only VOCO's window shows too (%s)", async (trigger) => {
  vi.useFakeTimers();
  try {
    const h = harness();
    ipc.mockImplementation(async (command: string) => command === "speech_stream" ? new Promise(() => {}) : undefined);
    h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
    vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
      descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
    } as unknown as NativeCaptureSession);
    await h.startRecording(trigger);
    await vi.advanceTimersByTimeAsync(3500);
    expect(h.notify.mock.calls).toEqual([["Speech model is loading", "VOCO keeps what you say and shows it once the model has loaded."]]);
  } finally {
    vi.useRealTimers();
  }
});

it("gives a failed voice test one piece of advice, the failure's own", async () => {
  const h = harness();
  const reason = "The speech model is still loading. Wait a minute, then start again.";
  let answered = false;
  ipc.mockImplementation(async (command: string, args?: { request?: { op?: string } }) => {
    if (command !== "speech_stream") return undefined;
    if (args?.request?.op === "start") { answered = true; throw new Error(reason); }
    return { ...args?.request, mode: "append-only", text: null };
  });
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  await h.startRecording("onboarding:test");
  await vi.waitFor(() => expect(answered && h.setError.mock.calls.length).toBeTruthy());
  // Setup itself says to finish the test, and offers Test again after that.
  expect(h.setError).toHaveBeenLastCalledWith(`Voice test paused: ${reason}`);
  await h.stopRecording();
  expect(h.setError).toHaveBeenLastCalledWith(`Voice test stopped: ${reason}`);
});

it("copies the words a recognition failure left untyped, then reports the interruption", async () => {
  const h = harness();
  h.recordingWith(() => Promise.reject(new RecognitionFailure(new Error("worker response timed out"), "rest of the words", false)));
  await h.stopRecording();
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("rest of the words", "stream");
  expect(h.notify).toHaveBeenCalledWith("Dictation copied to clipboard", expect.stringContaining("Shift+Insert"));
  expect(h.notify.mock.calls.filter(([title]) => title === "Dictation interrupted")).toHaveLength(1);
  expect(h.queue.current).toBeNull();
  expect(h.current.current.phase).toBe("idle");
  expect(h.setError).toHaveBeenLastCalledWith("worker response timed out.");
});

it("copies nothing when a recognition failure left every recognized word typed", async () => {
  const h = harness();
  h.recordingWith(() => Promise.reject(new RecognitionFailure(new Error("worker response timed out"), " ", false)));
  await h.stopRecording();
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.notify.mock.calls.map(([title]) => title)).toEqual(["Dictation interrupted"]);
  expect(h.current.current.phase).toBe("idle");
});

it("notifies an unverified desktop recording once, at start", async () => {
  const h = harness();
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(h.env.ensureAudioContext).mockResolvedValue({
    sampleRate: 16000, createMediaStreamSource: vi.fn(() => ({})),
  } as unknown as AudioContext);
  vi.mocked(h.env.openTracedMicrophoneStream).mockResolvedValue({
    getTracks: () => [], getAudioTracks: () => [],
  } as unknown as MediaStream);
  vi.mocked(h.env.connectWorklet).mockResolvedValue(false);
  await h.startRecording();
  expect(h.current.current.phase).toBe("recording");
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation won't be typed",
    "VOCO can't confirm it is receiving all of your audio, so it won't type this recording. Stop and try again.");
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.125, -0.25]));
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
  expect(h.setError).toHaveBeenLastCalledWith("VOCO couldn't confirm it received all of your audio, so it didn't type this recording. Try again.");
  expect(h.notify).toHaveBeenCalledOnce();
});

it("keeps the start notice as the only one when Stop cannot flush unverified audio", async () => {
  const h = harness();
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(h.env.ensureAudioContext).mockResolvedValue({
    sampleRate: 16000, createMediaStreamSource: vi.fn(() => ({})),
  } as unknown as AudioContext);
  vi.mocked(h.env.openTracedMicrophoneStream).mockResolvedValue({
    getTracks: () => [], getAudioTracks: () => [],
  } as unknown as MediaStream);
  vi.mocked(h.env.connectWorklet).mockResolvedValue(false);
  vi.mocked(h.env.teardownAudioGraph).mockRejectedValue(new AudioCaptureFlushError());
  await h.startRecording();
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.125, -0.25]));
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
  expect(h.setError).toHaveBeenLastCalledWith("VOCO couldn't confirm it received all of your audio, so it didn't type this recording. Try again.");
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation won't be typed", expect.any(String));
});

it("still notifies when an interruption ends a noticed session before Stop", async () => {
  const h = harness();
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(h.env.ensureAudioContext).mockResolvedValue({
    sampleRate: 16000, createMediaStreamSource: vi.fn(() => ({})),
  } as unknown as AudioContext);
  vi.mocked(h.env.openTracedMicrophoneStream).mockResolvedValue({
    getTracks: () => [], getAudioTracks: () => [],
  } as unknown as MediaStream);
  vi.mocked(h.env.connectWorklet).mockResolvedValue(false);
  await h.startRecording();
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation won't be typed", expect.any(String));
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.125, -0.25]));
  await h.cancelRecording("The microphone disconnected or stopped capturing audio.");
  expect(h.current.current.phase).toBe("idle");
  expect(h.setError).toHaveBeenLastCalledWith("The microphone disconnected or stopped capturing audio.");
  // Without this, the next shortcut press would start a new recording
  // while the user still expects it to stop this one.
  expect(h.notify).toHaveBeenLastCalledWith("Dictation interrupted", "Nothing was typed. The microphone disconnected or stopped capturing audio.");
  expect(h.notify).toHaveBeenCalledTimes(2);
});

it("runs a Stop queued during startup once the recording is live", async () => {
  const h = harness(), beginning = deferred<NativeCaptureSession>();
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockReturnValue(beginning.promise);
  const starting = h.startRecording();
  await vi.waitFor(() => expect(h.env.beginNativeCapture).toHaveBeenCalledOnce());
  expect(h.current.current.phase).toBe("starting");
  // As useDictation.toggle does for a toggle that arrives during startup.
  h.current.current = session.requestToggle(h.current.current).state;
  beginning.resolve({ descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn() } as unknown as NativeCaptureSession);
  await starting;
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
  expect(h.trace).toHaveBeenCalledWith("dictation_recording_stopped");
  expect(h.env.teardownAudioGraph).toHaveBeenCalledOnce();
  expect(h.queue.current).toBeNull();
});

it("says some words may be missing only when words were recognized", async () => {
  const h = harness();
  await journaledRecording(h, async () => ({ undelivered: "" }));
  h.state.transcript = "Recognized fixture words";
  await h.cancelRecording("Native microphone capture interrupted");
  expect(h.notify).toHaveBeenLastCalledWith("Dictation interrupted", "Some words may be missing. Check your text field before starting again.");
  const quiet = harness();
  await journaledRecording(quiet, async () => ({ undelivered: "" }));
  await quiet.cancelRecording("Native microphone capture interrupted");
  expect(quiet.notify).toHaveBeenLastCalledWith("Dictation interrupted", "Nothing was typed. Native microphone capture interrupted.");
});

// A native recording that failed for this reason, while it ran or as it started.
async function failedNativeCapture(reason: string, when: "running" | "starting") {
  const h = harness();
  let interrupt!: (reason: string) => void;
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockImplementation(async (options) => {
    if (when === "starting") throw reason;
    interrupt = options.onInterrupted;
    return { descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn() } as unknown as NativeCaptureSession;
  });
  vi.mocked(h.env.teardownAudioGraph).mockRejectedValue(new AudioCaptureFlushError());
  await h.startRecording();
  if (when === "running") {
    interrupt(reason);
    await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
  }
  expect(h.notify).toHaveBeenCalledOnce();
  return { h, title: h.notify.mock.calls[0]![0], body: h.notify.mock.calls[0]![1] };
}

it.each([
  { reasons: ["source-removed", "source-missing", "source-moved", "source-identity-changed", "stream-failed", "stream-terminated", "source-recheck-failed", "Selected source disappeared"],
    sentence: "The microphone disconnected or changed. Check its connection, then try again." },
  { reasons: ["capture-first-audio-timeout", "capture-duration-deficit", "source-suspended", "source-suspended-at-start", "Native microphone stopped delivering audio"],
    sentence: "The microphone stopped sending audio. Check its connection and your sound settings, then try again." },
  { reasons: ["audio-hole", "server-overflow", "capture-queue-overflow", "Renderer drain lease expired"],
    sentence: "VOCO couldn't keep up with the microphone, so some audio was lost. Close busy programs, then try again." },
  { reasons: ["audio-server-disconnected", "server-identity-changed", "server-connect-failed", "Source enumeration unavailable"],
    sentence: "The sound server stopped or restarted. Check that sound works in other apps, then try again." },
  { reasons: ["Existing per-user Pulse socket unavailable", "Pulse socket identity is invalid"],
    sentence: "VOCO couldn't find PipeWire's PulseAudio service. Check that pipewire-pulse is installed and running, then try again." },
  { reasons: ["startup-timeout", "Native startup deadline exceeded", "Native capture start timed out"],
    sentence: "The microphone didn't start in time. Check its connection and your sound settings, then try again." },
  { reasons: ["stop-timeout", "cork-failed", "timing-barrier-failed", "Native stop boundary was not acknowledged", "Native capture stop/drain deadline exceeded"],
    sentence: "The end of this recording could not be confirmed, so VOCO did not finish it. Try again." },
  { reasons: ["operation-capacity-exceeded", "No active native capture"],
    sentence: "VOCO couldn't use the microphone. Try again. If that doesn't help, quit VOCO and open it again." },
])("says what happened to the microphone and what to do: $sentence", async ({ reasons, sentence }) => {
  for (const reason of reasons) {
    // Each is a failure native capture really has, named as it names it.
    expect([captureShim, captureWorker, captureBackend, captureRenderer].join()).toContain(`"${reason}"`);
    const running = await failedNativeCapture(reason, "running");
    expect([running.title, running.body]).toEqual(["Dictation interrupted", `Nothing was typed. ${sentence}`]);
    expect(running.h.setError).toHaveBeenLastCalledWith(sentence);
    const starting = await failedNativeCapture(reason, "starting");
    expect([starting.title, starting.body]).toEqual(["Microphone could not start", sentence]);
    expect(starting.h.setError).toHaveBeenLastCalledWith(sentence);
  }
});

it("never shows a code of the native recorder, whichever of its failures it reports", async () => {
  const failures = [...captureShim.matchAll(/fail\((?:p|data), ?"([^"]+)"\)/g)].map(match => match[1]!);
  expect(new Set(failures).size).toBeGreaterThan(30);
  for (const failure of new Set(failures)) {
    // One that doesn't fit the shim's vc_status.error would be no failure at all.
    expect(new TextEncoder().encode(failure).length, failure).toBeLessThan(128);
    for (const when of ["running", "starting"] as const) {
      const { body } = await failedNativeCapture(failure, when);
      const said = body.replace("Nothing was typed. ", "");
      // What happened, then what to do, each a sentence.
      expect(said, failure).toMatch(/^[A-Z].*\. [A-Z].*\.$/);
      // A failure the recorder puts as a sentence itself is shown as it is.
      if (/^[A-Z].*\.$/.test(failure)) expect(said).toBe(failure);
      else expect(said).not.toContain(failure);
    }
  }
});

it("does not query desktop input for an explicit browser recording", async () => {
  const h = harness();
  await h.startRecording("browser:test");
  expect(h.captureSelection).toHaveBeenCalledOnce();
  expect(h.pasteStatus).not.toHaveBeenCalled();
});

it("records without a crash checkpoint when the journal cannot open, notifying once per launch", async () => {
  const h = harness();
  failing.add("begin_crash_journal");
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  await h.startRecording();
  expect(ipc).toHaveBeenCalledWith("begin_crash_journal", expect.anything());
  expect(h.current.current.phase).toBe("recording");
  expect(h.queue.current).not.toBeNull();
  expect(h.setError).not.toHaveBeenCalled();
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Crash recovery unavailable", "Dictation continues, but VOCO can't recover it if VOCO exits unexpectedly.");
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
  await h.startRecording();
  expect(h.current.current.phase).toBe("recording");
  expect(h.notify).toHaveBeenCalledOnce();
  h.unmount();
  expect(journalDeletions()).toEqual([]);
});

it("a checkpoint that still cannot be deleted does not block the next Start", async () => {
  const h = harness();
  failing.add("finish_crash_journal");
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(h.env.ensureAudioContext).mockRejectedValue(new Error("fixture capture fails"));
  await h.startRecording();
  expect(h.setError).toHaveBeenLastCalledWith(expect.stringContaining("could not be deleted"));
  const [first] = journalDeletions();
  await h.startRecording();
  expect(h.env.ensureAudioContext).toHaveBeenCalledTimes(2);
  // The old checkpoint is retried once before the new recording opens its own.
  const deletions = journalDeletions();
  expect(deletions).toHaveLength(3);
  expect(deletions.slice(0, 2)).toEqual([first, first]);
  expect(deletions[2]).not.toBe(first);
});

it.each(["capture-error", "captured-prefix", "cancelled"])("prioritizes journal cleanup failure during startup: %s", async scenario => {
  const h = harness();
  failing.add("finish_crash_journal");
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(h.env.ensureAudioContext).mockImplementation(async () => {
    if (scenario === "captured-prefix") appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.1]));
    if (scenario === "cancelled") h.cancelled.current = "Fixture startup cancelled.";
    throw new Error("Fixture microphone failed.");
  });
  await h.startRecording();
  expect(h.setError).toHaveBeenLastCalledWith(expect.stringContaining("could not be deleted"));
  expect(h.notify).toHaveBeenLastCalledWith("Dictation interrupted", expect.stringContaining("could not be deleted"));
  expect(h.current.current.phase).toBe("idle");
  expect(h.state.recovery).toBeNull();
  expect(h.env.audioBufferRef.current.sampleCount).toBe(0);
});

it.each([
  { kind: "cancellation", frames: 3 },
  { kind: "failure", frames: 3 },
  { kind: "cancellation", frames: 0 },
])("$kind during WebKit startup clears $frames received samples on controlled exit", async ({ kind, frames }) => {
  const h = harness(), connecting = deferred();
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(h.env.ensureAudioContext).mockResolvedValue({
    sampleRate: 16000, createMediaStreamSource: vi.fn(() => ({})),
  } as unknown as AudioContext);
  vi.mocked(h.env.connectWorklet).mockImplementation(async () => {
    await connecting.promise;
    return true;
  });
  const retained = new Float32Array([0.125, -0.25, 0.5]).subarray(0, frames);
  vi.mocked(h.env.teardownAudioGraph).mockImplementation(async () => {
    // A connected worklet can flush its first retained prefix during teardown,
    // even though cancellation arrived before Listening was published.
    appendAudioSamples(h.env.audioBufferRef.current, retained);
    return 16000;
  });
  const starting = h.startRecording();
  await vi.waitFor(() => expect(h.env.connectWorklet).toHaveBeenCalledOnce());
  expect(h.env.setMicrophoneReadyState).toHaveBeenCalledExactlyOnceWith(true);
  vi.mocked(h.env.resetAudioLevel).mockClear();
  if (kind === "cancellation") {
    await h.cancelRecording("Recording cancelled.");
    connecting.resolve();
  } else {
    connecting.reject(new Error("Audio graph initialization failed"));
  }
  await starting;
  expect(h.env.resetAudioLevel).toHaveBeenCalledOnce();
  expect(vi.mocked(h.env.setMicrophoneReadyState).mock.calls).toEqual(
    kind === "failure" ? [[true], [false]] : [[true]],
  );
  expect(h.state.recovery).toBeNull();
  expect(h.env.audioBufferRef.current.chunks).toEqual([]);
  expect(h.current.current.phase).toBe("idle");
  expect(h.env.audioBufferRef.current.sampleCount).toBe(0);
  expect(h.queue.current).toBeNull();
  expect(h.env.pasteDesktopText).not.toHaveBeenCalled();
});

it("successful cursor Stop clears text and audio without opening Review or touching the clipboard", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: "" }));
  h.state.transcript = "Completed fixture dictation.";
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.1, 0.2]));
  await h.stopRecording();
  expect(h.state.transcript).toBe("");
  expect(h.env.audioBufferRef.current.sampleCount).toBe(0);
  expect(h.state.setSurface).not.toHaveBeenCalled();
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.notify).not.toHaveBeenCalled();
});

it("pastes one space on its own after a finished sentence, outside the stream's accounting", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: "", uncertain: false, complete: true, text: "He had never been father, lover, husband, friend." }));
  await h.stopRecording();
  // No correlation, so no delivery record: the quality report still reconciles.
  expect(vi.mocked(h.env.pasteDesktopText).mock.calls).toEqual([[" "]]);
  expect(h.trace).toHaveBeenCalledWith("dictation_desktop_stop_space_dispatched");
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.notify).not.toHaveBeenCalled();
  expect(h.current.current.phase).toBe("idle");
});

it("pastes no Stop space without a whole finished sentence, in a browser field or a local test", async () => {
  for (const [label, finish] of [
    ["no sentence end", { undelivered: "", uncertain: false, complete: true, text: "Go do you hear" }],
    ["words left", { undelivered: " and the rest.", uncertain: false, complete: false, text: "Typed words" }],
    ["uncertain", { undelivered: "One two.", uncertain: true, complete: false, text: "" }],
    ["incomplete", { undelivered: "", uncertain: false, complete: false, text: "Cancelled words." }],
  ] as const) {
    const h = harness();
    h.recordingWith(async () => finish);
    await h.stopRecording();
    expect(vi.mocked(h.env.pasteDesktopText).mock.calls.filter(call => call[0] === " "), label).toEqual([]);
  }
  const browser = harness();
  browser.recordingWith(async () => ({ undelivered: "", uncertain: false, complete: true, text: "Typed in a page." }));
  browser.env.browserDeliveryRef.current = { cancel: vi.fn(async () => {}) } as never;
  await browser.stopRecording();
  expect(browser.env.pasteDesktopText).not.toHaveBeenCalled();
  const local = harness();
  local.recordingWith(async () => ({ undelivered: "", uncertain: false, complete: true, text: "Voice test words." }));
  local.pasteSession.current = false;
  await local.stopRecording();
  expect(local.env.pasteDesktopText).not.toHaveBeenCalled();
});

it("says nothing and copies nothing when the Stop space can't be pasted", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: "", uncertain: false, complete: true, text: "Go do you hear?" }));
  vi.mocked(h.env.pasteDesktopText).mockRejectedValue({ outcome: "no-mutation", message: "Release the keyboard modifiers.", clipboardChanged: false });
  await h.stopRecording();
  expect(h.trace).toHaveBeenCalledWith("dictation_desktop_stop_space_failed");
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.notify).not.toHaveBeenCalled();
  expect(h.setError).not.toHaveBeenCalled();
  expect(h.current.current.phase).toBe("idle");
});

it("copies words the focused app did not take to the clipboard as a handled Stop", async () => {
  const h = harness(), finished = deferred<{ undelivered: string }>();
  h.recordingWith(() => finished.promise);
  h.state.transcript = "Typed words and the rest.";
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.1]));
  const stopping = h.stopRecording();
  // Deferred text is still being retried; nothing is copied before finish.
  await vi.waitFor(() => expect(h.queue.current!.finish).toHaveBeenCalledOnce());
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.current.current.phase).toBe("stopping");
  finished.resolve({ undelivered: " and the rest." });
  await stopping;
  // The joining space stays, so pasting after "Typed words" keeps them apart.
  expect(h.copy).toHaveBeenCalledExactlyOnceWith(" and the rest.", "stream");
  expect(h.trace).toHaveBeenCalledWith("dictation_desktop_remainder_copied");
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation copied to clipboard", "VOCO couldn't paste into the focused app. Press Shift+Insert or Ctrl+V to paste it.");
  expect(h.env.pasteDesktopText).not.toHaveBeenCalled();
  expect(h.current.current.phase).toBe("idle");
  expect(h.state.recovery).toBeNull();
  expect(h.state.transcript).toBe("");
  expect(h.env.audioBufferRef.current.sampleCount).toBe(0);
  expect(h.state.setSurface).not.toHaveBeenCalled();
  expect(h.setError).not.toHaveBeenCalled();
});

it("refuses the next dictation a press asked for while the words it would replace go to the clipboard", async () => {
  for (const [uncertain, first] of [
    [false, "VOCO couldn't paste into the focused app. Press Shift+Insert or Ctrl+V to paste it."],
    [true, "Some words may already be in the app, so check it first. Then press Shift+Insert or Ctrl+V to paste the rest."],
  ] as const) {
    const h = harness(), finished = deferred<{ undelivered: string; uncertain: boolean }>();
    h.recordingWith(() => finished.promise);
    const stopping = h.stopRecording();
    h.current.current = session.requestToggle(h.current.current).state;
    finished.resolve({ undelivered: "and the rest.", uncertain });
    await stopping;
    expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation copied to clipboard",
      `${first} VOCO hasn't started the next dictation, which would replace these words: paste them, then press the shortcut again.`);
    expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(false);
  }
});

it("refuses the next dictation a press asked for while no app has taken the last words, and has nobody paste into a busy app", async () => {
  for (const undelivered of ["", " and the rest."]) {
    const h = harness(), finished = deferred<{ undelivered: string }>();
    h.recordingWith(() => finished.promise);
    h.copy.mockResolvedValue(true);
    h.unread.mockResolvedValue(true);
    const stopping = h.stopRecording();
    h.current.current = session.requestToggle(h.current.current).state;
    finished.resolve({ undelivered });
    await stopping;
    expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation copied to clipboard",
      "No app has taken your last words yet. If the app is busy, wait: they appear once it responds. If they don't, or you weren't in a text field, click in one and press Shift+Insert or Ctrl+V. VOCO hasn't started the next dictation, which would replace these words: press the shortcut again once they are in the app.");
    expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(false);
  }
});

const NOT_STARTED = " VOCO hasn't started the next dictation: press the shortcut again when you're ready.";

it("refuses the next dictation a press asked for when the Stop is interrupted, and says so", async () => {
  // Listening again would belie a notice that VOCO stopped and to check first.
  for (const [transcript, body] of [
    ["", "Nothing was typed. Recognition stopped responding."],
    ["the first words", "Some words may be missing. Check your text field before starting again."],
  ] as const) {
    const h = harness(), held = deferred();
    h.state.transcript = transcript;
    h.recordingWith(async () => { await held.promise; throw new Error("Recognition stopped responding."); });
    const stopping = h.stopRecording();
    h.current.current = session.requestToggle(h.current.current).state;
    held.resolve();
    await stopping;
    expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation interrupted", body + NOT_STARTED);
    expect(h.current.current).toMatchObject({ phase: "idle", queuedAction: null });
  }
});

it("refuses the next dictation a press asked for when the words go to Review, which can't open meanwhile", async () => {
  const h = harness(), finished = deferred<{ undelivered: string }>();
  await journaledRecording(h, () => finished.promise);
  h.copy.mockRejectedValue({ outcome: "no-mutation", message: "Clipboard helper is unavailable.", clipboardChanged: false });
  const stopping = h.stopRecording();
  h.current.current = session.requestToggle(h.current.current).state;
  finished.resolve({ undelivered: "Uncopied fixture words." });
  await stopping;
  expect(h.notify).toHaveBeenLastCalledWith("Dictation saved in Review",
    `VOCO couldn't paste or copy it. Choose Review in VOCO's menu to copy it.${NOT_STARTED}`);
  expect(h.current.current).toMatchObject({ phase: "idle", queuedAction: null });
});

it("starts the next dictation a press asked for after a Stop with nothing new to tell", async () => {
  const typed = harness();
  typed.recordingWith(async () => ({ undelivered: "" }));
  // Told at its start that this recording won't be typed, and to stop and try
  // again, the person did just that.
  const noticed = harness();
  noticed.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(noticed.env.ensureAudioContext).mockResolvedValue({
    sampleRate: 16000, createMediaStreamSource: vi.fn(() => ({})),
  } as unknown as AudioContext);
  vi.mocked(noticed.env.openTracedMicrophoneStream).mockResolvedValue({
    getTracks: () => [], getAudioTracks: () => [],
  } as unknown as MediaStream);
  vi.mocked(noticed.env.connectWorklet).mockResolvedValue(false);
  await noticed.startRecording();
  appendAudioSamples(noticed.env.audioBufferRef.current, new Float32Array([0.125, -0.25]));
  for (const [h, told] of [[typed, 0], [noticed, 1]] as const) {
    const stopping = h.stopRecording();
    h.current.current = session.requestToggle(h.current.current).state;
    await stopping;
    expect(h.current.current.phase).toBe("idle");
    expect(h.notify).toHaveBeenCalledTimes(told);
    expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(true);
  }
});

it("starts nothing for a press that comes as VOCO ends a dictation by itself", async () => {
  // The person hasn't heard yet that the microphone stopped: their press is
  // the Stop of the dictation that is ending.
  const h = harness(), held = deferred();
  h.recordingWith(async () => { await held.promise; return { undelivered: "" }; });
  const ending = h.cancelRecording("The microphone disconnected or stopped capturing audio.");
  expect(h.current.current.phase).toBe("ending");
  h.current.current = session.requestToggle(h.current.current).state;
  held.resolve();
  await ending;
  expect(h.notify).toHaveBeenCalledWith("Dictation interrupted", expect.stringContaining("The microphone disconnected"));
  expect(h.current.current.phase).toBe("idle");
  expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(false);
});

it("does not replace the clipboard for a remainder with no words", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: " " }));
  await h.stopRecording();
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.notify).not.toHaveBeenCalled();
  expect(h.current.current.phase).toBe("idle");
});

it("asks the user to check the app first when a chunk may already be there", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: "Maybe typed.", uncertain: true }));
  await h.stopRecording();
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("Maybe typed.", "stream");
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation copied to clipboard", expect.stringContaining("Some words may already be in the app"));
});

it("says once for each wait that it waits to type while no app takes the last words", async () => {
  const h = harness();
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  let packets = 0;
  ipc.mockImplementation(async (command: string, args?: { request?: { op?: string } }) => {
    if (command === "get_crash_journal_epoch") return 1;
    if (command === "speech_stream") return { ...args?.request, mode: "append-only", text: args?.request?.op === "push" ? "word ".repeat(++packets) : null };
  });
  await h.startRecording();
  const tries = vi.mocked(h.env.pasteDesktopText);
  const speak = async (paste: () => Promise<unknown>) => {
    tries.mockReset().mockImplementation(paste as never);
    h.env.dictationStreamRef.current!.pushAudio!(new Float32Array(1600), 16000);
    await vi.waitFor(() => expect(tries).toHaveBeenCalledOnce());
    await new Promise((done) => setTimeout(done));
  };
  const unread = () => Promise.reject({ outcome: "no-mutation", message: "Nobody read it.", clipboardChanged: false, heldBack: "unread" });
  const waits = (times: number) => expect(h.notify.mock.calls).toEqual(Array(times).fill(["VOCO is waiting to type",
    "No app has taken your last words yet. If the app is busy, wait: they appear once it responds. If they don't, or you weren't in a text field, click in one and press Shift+Insert or Ctrl+V. VOCO then types the rest, or copies it all if you stop."]));
  for (const once of [1, 1, 1]) { await speak(unread); waits(once); }
  // The app took them, and the rest went out. A later wait is another one.
  await speak(async () => ({ outcome: "dispatched" })); waits(1);
  for (const twice of [2, 2]) { await speak(unread); waits(twice); }
});

it("says only that it copied the words where they first wait at Stop", async () => {
  const h = harness();
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  ipc.mockImplementation(async (command: string, args?: { request?: { op?: string } }) => {
    if (command === "get_crash_journal_epoch") return 1;
    if (command === "speech_stream") return { ...args?.request, mode: "append-only", text: args?.request?.op === "finish" ? "Nobody took this." : null };
  });
  h.copy.mockResolvedValue(true);
  vi.mocked(h.env.pasteDesktopText).mockRejectedValue({ outcome: "no-mutation", message: "Nobody read it.", clipboardChanged: false, heldBack: "unread" });
  await h.startRecording();
  h.env.dictationStreamRef.current!.enqueue!();
  await h.stopRecording();
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("Nobody took this.", expect.any(String));
  expect(h.notify.mock.calls.map(([title]) => title)).toEqual(["Dictation copied to clipboard"]);
});

it("copies the words no app has taken with the rest, and says they may still appear", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: " and the rest." }));
  h.copy.mockResolvedValue(true);
  await h.stopRecording();
  expect(h.copy).toHaveBeenCalledExactlyOnceWith(" and the rest.", "stream");
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation copied to clipboard",
    "No app has taken your last words yet. If the app is busy, wait: they appear once it responds. If they don't, or you weren't in a text field, click in one and press Shift+Insert or Ctrl+V. Until then, a new dictation replaces them.");
  expect(h.unread).not.toHaveBeenCalled();
});

it("says when no app took the last words, and pastes no space over them", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: "", uncertain: false, complete: true, text: "Nobody took this." }));
  h.unread.mockResolvedValue(true);
  await h.stopRecording();
  expect(h.unread).toHaveBeenCalledExactlyOnceWith("stream");
  // They are still on the clipboard, which a copy or the space would replace.
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.env.pasteDesktopText).not.toHaveBeenCalled();
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation copied to clipboard",
    "No app has taken your last words yet. If the app is busy, wait: they appear once it responds. If they don't, or you weren't in a text field, click in one and press Shift+Insert or Ctrl+V. Until then, a new dictation replaces them.");
  expect(h.trace).toHaveBeenCalledWith("dictation_desktop_remainder_copied");
  expect(h.current.current.phase).toBe("idle");
});

it("asks about unread words only after a desktop paste, and a failed answer changes nothing", async () => {
  const words = { undelivered: "", uncertain: false, complete: true, text: "Typed." };
  const browser = harness();
  browser.recordingWith(async () => words);
  browser.env.browserDeliveryRef.current = { cancel: vi.fn(async () => {}) } as never;
  await browser.stopRecording();
  expect(browser.unread).not.toHaveBeenCalled();
  const h = harness();
  h.recordingWith(async () => words);
  h.unread.mockRejectedValue(new Error("No answer"));
  await h.stopRecording();
  expect(vi.mocked(h.env.pasteDesktopText).mock.calls).toEqual([[" "]]);
  expect(h.notify).not.toHaveBeenCalled();
});

it("keeps the dictation in Review when the Stop clipboard copy fails", async () => {
  const h = harness();
  await journaledRecording(h, async () => ({ undelivered: "Uncopied fixture words." }));
  h.copy.mockRejectedValue({ outcome: "no-mutation", message: "Clipboard helper is unavailable.", clipboardChanged: false });
  await h.stopRecording();
  expect(h.copy).toHaveBeenCalledOnce();
  expect(journalCalls("keep_crash_journal")).toEqual(journalCalls("begin_crash_journal"));
  expect(journalDeletions()).toEqual([]);
  expect(h.trace).toHaveBeenCalledWith("dictation_desktop_remainder_kept");
  expect(h.notify).toHaveBeenLastCalledWith("Dictation saved in Review", expect.stringContaining("Review in VOCO's menu"));
  expect(h.setError).not.toHaveBeenCalledWith(expect.any(String));
  expect(h.state.recovery).toBeNull();
  expect(h.current.current.phase).toBe("idle");
  // The kept session is not deleted when the next dictation starts.
  await h.startRecording();
  expect(journalDeletions()).toEqual([]);
});

it("takes the interrupted path when neither the clipboard nor Review can keep the words", async () => {
  const h = harness();
  await journaledRecording(h, async () => ({ undelivered: "Uncopied fixture words." }));
  h.state.transcript = "Uncopied fixture words.";
  failing.add("keep_crash_journal");
  h.copy.mockRejectedValue({ outcome: "no-mutation", message: "Clipboard helper is unavailable.", clipboardChanged: false });
  await h.stopRecording();
  expect(h.trace).not.toHaveBeenCalledWith("dictation_desktop_remainder_copied");
  expect(h.trace).not.toHaveBeenCalledWith("dictation_desktop_remainder_kept");
  expect(h.notify).toHaveBeenLastCalledWith("Dictation interrupted", expect.stringContaining("Some words may be missing"));
  expect(h.setError).toHaveBeenCalledWith("VOCO couldn't paste, copy or save this dictation.");
  expect(h.state.transcript).toBe("");
  expect(h.state.recovery).toBeNull();
  expect(h.current.current.phase).toBe("idle");
});

it("copies the rest when a browser field stops taking text, releasing its lease", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: " the rest.", uncertain: true }));
  h.pasteSession.current = false;
  const browser = { cancel: vi.fn(async () => {}) };
  (h.env.browserDeliveryRef as { current: unknown }).current = browser;
  await h.stopRecording();
  expect(browser.cancel).toHaveBeenCalled();
  expect(h.copy).toHaveBeenCalledExactlyOnceWith(" the rest.", "stream");
  expect(h.trace).toHaveBeenCalledWith("dictation_desktop_remainder_copied");
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation copied to clipboard", expect.stringContaining("Some words may already be in the app"));
  expect(h.env.browserDeliveryRef.current).toBeNull();
  expect(h.current.current.phase).toBe("idle");
});

it("ends cleanly when a browser field took every word, even if it changed afterwards", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: "" }));
  h.pasteSession.current = false;
  // A second check of the field would now fail: focus moved after the last receipt.
  const browser = {
    finish: vi.fn(async () => { throw new Error("The browser field didn't confirm the exact text. Check the field."); }),
    cancel: vi.fn(async () => {}),
  };
  (h.env.browserDeliveryRef as { current: unknown }).current = browser;
  await h.stopRecording();
  expect(browser.finish).not.toHaveBeenCalled();
  expect(browser.cancel).toHaveBeenCalledOnce();
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.notify).not.toHaveBeenCalled();
  expect(h.setError).not.toHaveBeenCalledWith(expect.any(String));
  expect(h.trace).toHaveBeenCalledWith("dictation_stop_to_idle", expect.anything());
  expect(h.current.current.phase).toBe("idle");
});

it("never uses the clipboard outside a desktop paste session", async () => {
  const h = harness();
  h.recordingWith(async () => ({ undelivered: "Fixture words." }));
  h.pasteSession.current = false;
  await h.stopRecording();
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.current.current.phase).toBe("idle");
});

it("controlled recognition failure clears private content and permits the next recording without Review", async () => {
  const h = harness();
  h.recordingWith(async () => { throw new Error("Recognition stopped responding."); });
  h.state.transcript = "Partly delivered fixture.";
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.1]));
  await h.stopRecording();
  expect(h.state.transcript).toBe("");
  expect(h.state.recovery).toBeNull();
  expect(h.env.audioBufferRef.current.sampleCount).toBe(0);
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.notify).toHaveBeenCalledWith("Dictation interrupted", expect.stringContaining("Some words may be missing"));
  expect(h.trace).toHaveBeenCalledWith("dictation_interrupted");
  await h.startRecording();
  expect(h.captureSelection).toHaveBeenCalledOnce();
});

it("onboarding retains its successful test text and does not create a cursor result", () => {
  const h = harness();
  h.state.dictationPurpose = "onboarding";
  h.state.transcript = "Voice test fixture.";
  h.finalizeIdleState();
  expect(h.state.transcript).toBe("Voice test fixture.");
  expect(h.state.setOnboardingTestPassed).toHaveBeenCalledWith(true);
});

it("a Say it check records for VOCO's window only, as recognized", async () => {
  const h = harness();
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  await h.startRecording("words:check");
  expect(h.current.current.phase).toBe("recording");
  expect(h.state.dictationPurpose).toBe("words");
  // No paste prerequisites, crash journal or setup test result belong to a check.
  expect(h.pasteStatus).not.toHaveBeenCalled();
  expect(journalCalls("begin_crash_journal")).toEqual([]);
  expect(h.state.setOnboardingTestPassed).not.toHaveBeenCalled();
  await vi.waitFor(() => expect(ipc.mock.calls.some(([command, args]) => command === "speech_stream"
    && (args as { request: { op: string; words_check?: boolean } }).request.op === "start")).toBe(true));
  const start = ipc.mock.calls.map(([, args]) => (args as { request?: { op: string; words_check?: boolean } })?.request)
    .find(request => request?.op === "start");
  expect(start?.words_check).toBe(true);
  // Its words stay for the check to read.
  h.state.transcript = "Shivon.";
  h.finalizeIdleState();
  expect(h.state.transcript).toBe("Shivon.");
  expect(h.env.pasteDesktopText).not.toHaveBeenCalled();
  expect(h.copy).not.toHaveBeenCalled();
});

it("an interrupted check fails where it was asked, without a notification or Review", async () => {
  const h = harness();
  h.state.dictationPurpose = "words";
  h.recordingWith(async () => { throw new Error("Recognition stopped responding."); });
  h.pasteSession.current = false;
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.1]));
  await h.stopRecording();
  expect(h.current.current.phase).toBe("error");
  expect(h.env.setStatus).toHaveBeenLastCalledWith("error");
  expect(h.setError).toHaveBeenLastCalledWith("Recognition stopped responding.");
  expect(h.state.setSurface).not.toHaveBeenCalled();
  expect(h.state.recovery).toBeNull();
  expect(h.notify).not.toHaveBeenCalled();
  expect(h.copy).not.toHaveBeenCalled();
  expect(h.env.audioBufferRef.current.sampleCount).toBe(0);
});

it.each(["cursor", "words", "onboarding"] as const)("an interrupted %s recording cancels its native capture, so the next one can begin", async (purpose) => {
  const h = harness();
  h.state.dictationPurpose = purpose;
  const cancel = vi.fn(async () => {});
  h.env.nativeCaptureRef.current = { cancel } as unknown as NonNullable<typeof h.env.nativeCaptureRef.current>;
  h.recordingWith(async () => { throw new Error("Recognition stopped responding."); });
  if (purpose !== "cursor") h.pasteSession.current = false;
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.1]));
  await h.stopRecording();
  expect(cancel).toHaveBeenCalledOnce();
  expect(h.env.nativeCaptureRef.current).toBeNull();
});

it("handled unmount resets cursor store content and state", () => {
  const h = harness();
  h.state.transcript = "Synthetic in-flight text.";
  h.state.recovery = { reason: "Voice test stopped." };
  h.current.current = session.markRecording(session.startSession(h.current.current));
  h.unmount();
  expect(h.state.transcript).toBe("");
  expect(h.state.recovery).toBeNull();
  expect(h.current.current.phase).toBe("idle");
  expect(h.env.setStatus).toHaveBeenCalledWith("idle");
});
