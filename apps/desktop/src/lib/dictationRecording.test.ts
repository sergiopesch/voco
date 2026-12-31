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
import { STOPPED_AT_LOCK } from "@/lib/dictationTrigger";
import {
  createDictationRecording,
  type DictationRecordingEnv,
} from "@/lib/dictationRecording";
import type { NativeCaptureSession } from "@/lib/nativeCapture";
import type { DictationPurpose } from "@/store/useStore";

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
  const queue = ref<{ finish(): Promise<{ undelivered: string; uncertain?: boolean }>; cancel(): void } | null>(null);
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
  const copy = vi.fn(async (_text: string) => {});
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
    enqueueDesktopPhrase: noop,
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
    queue.current = { finish: vi.fn(finish), cancel: vi.fn() };
  };
  return {
    ...recording,
    env,
    unmount: recording.dispose,
    recordingWith,
    state, current, cancelled, queue, pasteSession, status,
    pasteStatus, captureSelection, copy, trace, setError, notify, microphone, processor,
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
  h.queue.current = { finish: vi.fn(finish), cancel: vi.fn() };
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

it("copies the words a recognition failure left untyped, then reports the interruption", async () => {
  const h = harness();
  h.recordingWith(() => Promise.reject(new RecognitionFailure(new Error("worker response timed out"), "rest of the words", false)));
  await h.stopRecording();
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("rest of the words");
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

const LIMIT_NOTICE = ["Dictation stopped at its limit", "One dictation runs for up to 10 minutes. Start another to go on."];

// Starts a recording from VOCO's own recorder and returns what it calls once
// the capture reaches its limit.
async function recordingToLimit(h: ReturnType<typeof harness>, finish: () => Promise<{ undelivered: string }>, triggerId?: string) {
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  await h.startRecording(triggerId);
  expect(h.current.current.phase).toBe("recording");
  h.queue.current?.cancel();
  h.queue.current = { finish: vi.fn(finish), cancel: vi.fn() };
  return vi.mocked(h.env.beginNativeCapture).mock.calls[0]![0].onLimit;
}

// The same from the window's recorder, whose time runs on fake timers while
// audio keeps arriving.
async function windowRecording(h: ReturnType<typeof harness>) {
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(h.env.ensureAudioContext).mockResolvedValue({
    sampleRate: 16000, createMediaStreamSource: vi.fn(() => ({})),
  } as unknown as AudioContext);
  const track = Object.assign(new EventTarget(), { readyState: "live", muted: false, stop: vi.fn() });
  vi.mocked(h.env.openTracedMicrophoneStream).mockResolvedValue({
    getTracks: () => [track], getAudioTracks: () => [track],
  } as unknown as MediaStream);
  await h.startRecording();
  const health = h.env.captureHealthRef.current as unknown as { samplesReceived(): void };
  return (seconds: number) => {
    for (let second = 0; second < seconds; second += 1) { health.samplesReceived(); vi.advanceTimersByTime(1000); }
  };
}

it("says that a dictation ended because it reached its limit", async () => {
  const h = harness();
  const limit = await recordingToLimit(h, async () => ({ undelivered: "" }));
  limit();
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
  expect(h.notify.mock.calls).toEqual([LIMIT_NOTICE]);
  // The person's own Stop needs no notice.
  await recordingToLimit(h, async () => ({ undelivered: "" }));
  await h.stopRecording();
  expect(h.notify).toHaveBeenCalledOnce();
});

it("says so too when the window records and its time is up", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "performance"] });
  try {
    const h = harness();
    const listen = await windowRecording(h);
    listen(599);
    expect(h.current.current.phase).toBe("recording");
    expect(h.notify).not.toHaveBeenCalled();
    listen(1);
    await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
    expect(h.notify.mock.calls).toEqual([LIMIT_NOTICE]);
  } finally { vi.useRealTimers(); }
});

it("sends one notice for a dictation at its limit, the one that tells more", async () => {
  // Words the app didn't take are on the clipboard.
  const copied = harness();
  (await recordingToLimit(copied, async () => ({ undelivered: " and the rest" })))();
  await vi.waitFor(() => expect(copied.current.current.phase).toBe("idle"));
  expect(copied.notify.mock.calls.map(([title]) => title)).toEqual(["Dictation copied to clipboard"]);
  // Words are missing.
  const failed = harness();
  const limit = await recordingToLimit(failed, async () => { throw new Error("The speech model stopped."); });
  failed.state.transcript = "Typed words";
  limit();
  await vi.waitFor(() => expect(failed.current.current.phase).toBe("idle"));
  expect(failed.notify.mock.calls.map(([title]) => title)).toEqual(["Dictation interrupted"]);
});

it("says nothing about the limit of a voice test or a Say it check", async () => {
  for (const trigger of ["onboarding:test", "words:check"]) {
    const h = harness();
    (await recordingToLimit(h, async () => ({ undelivered: "" }), trigger))();
    await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
    expect(h.notify, trigger).not.toHaveBeenCalled();
  }
});

it("says that an unverified recording ended at its limit, though its start said it won't be typed", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "performance"] });
  try {
    const h = harness();
    vi.mocked(h.env.connectWorklet).mockResolvedValue(false);
    const listen = await windowRecording(h);
    appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.125, -0.25]));
    listen(600);
    await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
    // Without this, the press meant as Stop would start another recording.
    expect(h.notify.mock.calls.map(([title]) => title)).toEqual(["Dictation won't be typed", "Dictation interrupted"]);
  } finally { vi.useRealTimers(); }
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
  expect(h.copy).toHaveBeenCalledExactlyOnceWith(" and the rest.");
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
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("Maybe typed.");
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation copied to clipboard", expect.stringContaining("Some words may already be in the app"));
});

it("says in the popover where the words are when the desktop shows no notifications", async () => {
  // Sway and Hyprland often run no notification service, so every notice fails.
  const copied = "Dictation copied to clipboard. VOCO couldn't paste into the focused app. Press Shift+Insert or Ctrl+V to paste it.";
  const h = harness();
  h.notify.mockRejectedValue("desktop_notification_request_failed");
  h.recordingWith(async () => ({ undelivered: "Fixture words." }));
  await h.stopRecording();
  expect(h.notify).toHaveBeenCalledOnce();
  await vi.waitFor(() => expect(h.state.setCaptureNotice).toHaveBeenLastCalledWith(copied));

  const kept = harness();
  kept.notify.mockRejectedValue("desktop_notification_request_failed");
  await journaledRecording(kept, async () => ({ undelivered: "Uncopied fixture words." }));
  kept.copy.mockRejectedValue({ outcome: "no-mutation", message: "Clipboard helper is unavailable.", clipboardChanged: false });
  await kept.stopRecording();
  await vi.waitFor(() => expect(kept.state.setCaptureNotice).toHaveBeenLastCalledWith("Dictation saved in Review. VOCO couldn't paste or copy it. Choose Review in VOCO's menu to copy it."));
});

it("leaves the popover alone when the notification was shown, or another dictation began first", async () => {
  const shown = harness();
  shown.recordingWith(async () => ({ undelivered: "Fixture words." }));
  await shown.stopRecording();
  await new Promise(resolve => setTimeout(resolve));
  expect(shown.state.setCaptureNotice.mock.calls).toEqual([[null]]);

  const later = harness(), answer = deferred();
  later.notify.mockReturnValue(answer.promise);
  later.recordingWith(async () => ({ undelivered: "Fixture words." }));
  await later.stopRecording();
  later.current.current = session.startSession(later.current.current);
  answer.reject(new Error("desktop_notification_request_failed"));
  await new Promise(resolve => setTimeout(resolve));
  expect(later.state.setCaptureNotice.mock.calls).toEqual([[null]]);
});

it.each([
  { failure: "recognition", error: "worker response timed out." },
  { failure: "checkpoint cleanup", error: "could not be deleted" },
])("keeps saying the words are copied when the Stop then ends in an interruption: $failure", async ({ failure, error }) => {
  // The notice fails at once, before the interruption is recorded.
  const h = harness();
  h.notify.mockRejectedValue("desktop_notification_request_failed");
  await journaledRecording(h, async () => {
    if (failure === "recognition") throw new RecognitionFailure(new Error("worker response timed out"), "Fixture words.", false);
    return { undelivered: "Fixture words." };
  });
  if (failure === "checkpoint cleanup") failing.add("finish_crash_journal");
  await h.stopRecording();
  await new Promise(resolve => setTimeout(resolve));
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("Fixture words.");
  expect(h.setError).toHaveBeenLastCalledWith(expect.stringContaining(error));
  expect(h.state.setCaptureNotice).toHaveBeenLastCalledWith("Dictation copied to clipboard. VOCO couldn't paste into the focused app. Press Shift+Insert or Ctrl+V to paste it.");
});

it("says once that the lock stopped a start that had already received audio", async () => {
  // The error slot gives the lock as the reason, so the notice goes.
  const h = harness();
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(h.env.ensureAudioContext).mockImplementation(async () => {
    appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.1]));
    h.cancelled.current = STOPPED_AT_LOCK;
    Object.assign(h.state, { captureNotice: STOPPED_AT_LOCK });
    throw new Error("Fixture start cancelled.");
  });
  await h.startRecording();
  expect(h.setError).toHaveBeenLastCalledWith(STOPPED_AT_LOCK);
  // One clears the last dictation's notice at Start, the other this one's.
  expect(h.state.setCaptureNotice.mock.calls).toEqual([[null], [null]]);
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
  expect(h.copy).toHaveBeenCalledExactlyOnceWith(" the rest.");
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
