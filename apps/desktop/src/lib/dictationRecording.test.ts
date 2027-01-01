// Execute the production lifecycle factory with deterministic IPC. This proves
// Start/Stop ordering and cleanup, not physical delivery or microphone capture.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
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
  const queue = ref<{ session: string; finish(): Promise<{ undelivered: string; uncertain?: boolean }>; stopTyping?(): void; cancel(): void } | null>(null);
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
  const log = vi.fn(async (_reason: string) => {});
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
    logDictationFailure: log,
    setStatus: vi.fn(),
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
    recordingAccess: vi.fn(async () => ({ ...microphone })),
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
    pasteStatus, captureSelection, copy, unread, trace, setError, notify, log, microphone, processor,
  };
}

const journalCalls = (name: string) => ipc.mock.calls
  .filter(([command]) => command === name)
  .map(([, args]) => (args as { id: string }).id);
const journalDeletions = () => journalCalls("finish_crash_journal");

// A native recording with an open crash journal, stopped through a fixture queue.
async function journaledRecording(h: ReturnType<typeof harness>, finish: () => Promise<{ undelivered: string }>, trigger?: string) {
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  await h.startRecording(trigger);
  expect(h.current.current.phase).toBe("recording");
  h.queue.current?.cancel();
  h.queue.current = { session: "stream", finish: vi.fn(finish), cancel: vi.fn() };
}

it.each([
  { change: { enabled: false }, title: "Dictation could not start", notice: "Desktop dictation is unavailable. Complete desktop input setup before recording." },
  { change: { available: false, detail: "Sign out and back in once after installing VOCO." }, title: "Dictation setup incomplete", notice: "Sign out and back in once after installing VOCO." },
  // The snap updated under a running VOCO has its setup still.
  { change: { available: false, detail: "VOCO was updated. Quit VOCO and open it again.", updated: true }, title: "Dictation could not start", notice: "VOCO was updated. Quit VOCO and open it again." },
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
  expect(h.env.recordingAccess).not.toHaveBeenCalled();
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
  vi.mocked(h.env.recordingAccess).mockRejectedValueOnce(new Error("no snapctl"));
  await h.startRecording();
  // The fixture reaches source selection, past the check.
  expect(h.captureSelection).toHaveBeenCalledOnce();
});

it("names the snap service that isn't answering where the microphone it hides can't open", async () => {
  const h = harness();
  const silent = "Your system's snap service isn't answering, so VOCO can't use the microphone. Restart the computer, then try again.";
  vi.mocked(h.env.recordingAccess).mockResolvedValue({ allowed: true, detail: silent });
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockRejectedValue("Source not in catalog");
  const loseNativeCaptureSource = vi.fn();
  Object.assign(h.env.useStore.getState(), {
    captureBackendMode: "native", nativeCaptureSource: { selectionToken: "fixture-source" }, loseNativeCaptureSource,
  });
  await h.startRecording();
  expect(h.notify.mock.calls).toEqual([["Microphone could not start", silent]]);
  // The log still gets the capture's own words.
  expect(h.log.mock.calls).toEqual([["Source not in catalog"]]);
  // The recorder took its grant back with the failure. Kept, the choice would
  // fail the next dictation too, with snapd back.
  expect(loseNativeCaptureSource).toHaveBeenCalledOnce();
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
  // In plain words: recognition's own ones go to the log.
  expect(h.log.mock.calls).toEqual([["read-only filesystem"]]);
  expect(h.setError).toHaveBeenLastCalledWith("Speech recognition stopped unexpectedly. Start again.");
  expect(interrupted()).toHaveLength(1);
  expect(interrupted()[0]![1]).toBe("Nothing was typed. Speech recognition stopped unexpectedly. Start again.");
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
    appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.125]));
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
  expect(h.setError).toHaveBeenLastCalledWith("Speech recognition stopped unexpectedly. Start again.");
});

it.each([
  ["onboarding:test", "Voice test paused: Speech recognition stopped unexpectedly. Start again."],
  ["words:check", "VOCO couldn't check that: Speech recognition stopped unexpectedly. Start again."],
])("says in plain words why recognition failed in setup and Say it: %s", async (trigger, words) => {
  const h = harness();
  failing.add("speech_stream");
  await nativeRecording(h, trigger);
  await vi.waitFor(() => expect(h.setError).toHaveBeenLastCalledWith(words));
});

it("says why recognition ended a dictation that went to Review too", async () => {
  const h = harness();
  await journaledRecording(h, () => Promise.reject(new RecognitionFailure(new Error("worker response timed out"), "rest of the words", false)));
  h.copy.mockRejectedValue(new Error("No clipboard"));
  await h.stopRecording();
  expect(journalCalls("keep_crash_journal")).toHaveLength(1);
  expect(journalDeletions()).toEqual([]);
  expect(h.notify.mock.calls.map(([title]) => title)).toEqual(["Dictation saved in Review", "Dictation interrupted"]);
  expect(h.setError).toHaveBeenLastCalledWith("Speech recognition stopped unexpectedly. Start again.");
  expect(h.current.current.phase).toBe("idle");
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
  await h.cancelRecording("The microphone was disconnected or stopped working. Check its connection, then try again.");
  expect(h.current.current.phase).toBe("idle");
  expect(h.setError).toHaveBeenLastCalledWith("The microphone was disconnected or stopped working. Check its connection, then try again.");
  // Without this, the next shortcut press would start a new recording
  // while the user still expects it to stop this one.
  expect(h.notify).toHaveBeenLastCalledWith("Dictation interrupted", "Nothing was typed. The microphone was disconnected or stopped working. Check its connection, then try again.");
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

it.each([
  { trigger: undefined, said: "notice", status: "idle" },
  { trigger: "onboarding:test", said: "error", status: "idle" },
  // Say it can miss so short a start, and then only the error status tells it.
  { trigger: "words:check", said: "error", status: "error" },
])("says why a start was cancelled where it was asked ($trigger)", async ({ trigger, said, status }) => {
  const h = harness(), beginning = deferred<NativeCaptureSession>();
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockReturnValue(beginning.promise);
  const starting = h.startRecording(trigger);
  await vi.waitFor(() => expect(h.env.beginNativeCapture).toHaveBeenCalledOnce());
  await h.cancelRecording("The screen locked.");
  beginning.resolve({ descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn() } as unknown as NativeCaptureSession);
  await starting;
  const reasons = (calls: unknown[][]) => calls.map(([reason]) => reason).filter(Boolean);
  expect(reasons(vi.mocked(h.state.setCaptureNotice).mock.calls)).toEqual(said === "notice" ? ["The screen locked."] : []);
  expect(reasons(h.setError.mock.calls)).toEqual(said === "error" ? ["The screen locked."] : []);
  expect(h.env.setStatus).toHaveBeenLastCalledWith(status);
  expect(h.notify).not.toHaveBeenCalled();
});

it("says some words may be missing only when words were recognized, and why either way", async () => {
  const h = harness();
  await journaledRecording(h, async () => ({ undelivered: "" }));
  h.state.transcript = "Recognized fixture words";
  await h.cancelRecording("Native microphone capture interrupted");
  expect(h.notify).toHaveBeenLastCalledWith("Dictation interrupted", "Some words may be missing. Check your text field before starting again. Native microphone capture interrupted.");
  const quiet = harness();
  await journaledRecording(quiet, async () => ({ undelivered: "" }));
  await quiet.cancelRecording("Native microphone capture interrupted");
  expect(quiet.notify).toHaveBeenLastCalledWith("Dictation interrupted", "Nothing was typed. Native microphone capture interrupted.");
});

// Starts a native recording and returns what the recorder reports to.
async function nativeRecording(h: ReturnType<typeof harness>, trigger?: string) {
  await journaledRecording(h, async () => ({ undelivered: "" }), trigger);
  return vi.mocked(h.env.beginNativeCapture).mock.lastCall![0];
}

it.each([
  ["stream-failed", "The microphone was disconnected or stopped working. Check its connection, then try again."],
  ["audio-server-disconnected", "VOCO can't reach your system's sound server. Try again in a moment. If that doesn't help, sign out and back in."],
  ["capture-duration-deficit", "Some of the microphone's audio was lost. Try again. If it happens again, close busy programs."],
  ["computer-slept", "Your computer went to sleep, so VOCO stopped listening. Start again."],
  ["Native microphone stopped delivering audio", "The microphone sent no audio. Check its connection and your sound settings, then try again."],
  ["a-reason-added-later", "VOCO couldn't record from the microphone. Try again. If it happens again, choose a microphone in Settings."],
])("says in plain words why the recorder ended a dictation: %s", async (reason, words) => {
  const h = harness();
  (await nativeRecording(h)).onInterrupted(reason);
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
  expect(h.notify).toHaveBeenLastCalledWith("Dictation interrupted", `Nothing was typed. ${words}`);
  expect(h.setError).toHaveBeenLastCalledWith(words);
  expect(h.log.mock.calls).toEqual([[reason]]);
});

it("says in plain words why the voice test's recorder failed", async () => {
  const h = harness();
  (await nativeRecording(h, "onboarding:test")).onInterrupted("source-removed");
  await vi.waitFor(() => expect(h.current.current.phase).toBe("error"));
  expect(h.setError).toHaveBeenLastCalledWith("The microphone was disconnected or stopped working. Check its connection, then try again.");
});

it("says in plain words why the recorder couldn't start, and passes on what was written for the person", async () => {
  for (const [reason, words] of [
    ["source-suspended-at-start", "Your system has paused the microphone. Check your sound settings, then try again."],
    ["Native capture start timed out", "The microphone sent no audio. Check its connection and your sound settings, then try again."],
    ["The sound server couldn't provide the required audio format (16-bit stereo at 44,100 Hz). Try another input in Settings.", "The sound server couldn't provide the required audio format (16-bit stereo at 44,100 Hz). Try another input in Settings."],
  ] as const) {
    const h = harness();
    h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
    vi.mocked(h.env.beginNativeCapture).mockRejectedValue(reason);
    await h.startRecording();
    expect(h.current.current.phase).toBe("error");
    expect(h.notify).toHaveBeenLastCalledWith("Microphone could not start", words);
    expect(h.setError).toHaveBeenLastCalledWith(words);
    expect(h.log.mock.calls).toEqual(reason === words ? [] : [[reason]]);
  }
});

const stoppedAtLimit = ["Dictation stopped", "VOCO listens for at most 10 minutes at a time. Start again to carry on."];

it("says why a dictation ended when it reaches the time limit, once", async () => {
  const h = harness();
  const capture = await nativeRecording(h);
  // The last block and the recorder's receipt report the same limit.
  capture.onLimit();
  capture.onLimit();
  // Nobody asked for this Stop, so a press that comes meanwhile was meant as one.
  expect(h.current.current.phase).toBe("ending");
  h.current.current = session.requestToggle(h.current.current).state;
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
  expect(h.notify.mock.calls).toEqual([stoppedAtLimit]);
  expect(h.queue.current).toBeNull();
  expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(false);
});

it.each([
  { verified: true, notices: [stoppedAtLimit] },
  // Nobody made the Stop that the first notice asks for, so the limit still says that the recording ended.
  { verified: false, notices: [["Dictation won't be typed", expect.any(String)], stoppedAtLimit] },
])("says so where the window records too, verified or not: $verified", async ({ verified, notices }) => {
  vi.useFakeTimers();
  try {
    const h = harness();
    vi.mocked(h.env.connectWorklet).mockResolvedValue(verified);
    h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
    vi.mocked(h.env.ensureAudioContext).mockResolvedValue({ sampleRate: 16000, createMediaStreamSource: () => ({}) } as unknown as AudioContext);
    const track = Object.assign(new EventTarget(), { readyState: "live", muted: false, stop: vi.fn() });
    vi.mocked(h.env.openTracedMicrophoneStream).mockResolvedValue({ getTracks: () => [track], getAudioTracks: () => [track] } as unknown as MediaStream);
    await h.startRecording();
    expect(h.current.current.phase).toBe("recording");
    appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.125]));
    for (let second = 0; second < 601; second++) {
      (h.env.captureHealthRef.current as { samplesReceived?(): void } | null)?.samplesReceived?.();
      await vi.advanceTimersByTimeAsync(1000);
    }
    expect(h.current.current.phase).toBe("idle");
    expect(h.notify.mock.calls).toEqual(notices);
  } finally {
    vi.useRealTimers();
  }
});

it("a voice test that reaches the limit ends in VOCO's own window, without a notification", async () => {
  const h = harness();
  (await nativeRecording(h, "onboarding:test")).onLimit();
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
  expect(h.notify).not.toHaveBeenCalled();
});

const heardNothing = "Your microphone sent only silence. Check in your sound settings that it isn't muted or turned down to zero, then try again.";

afterEach(() => { vi.restoreAllMocks(); });

// Lets this long pass for a recording, which hears this all the while.
function listen(h: ReturnType<typeof harness>, seconds: number, samples = new Float32Array(16000 * seconds)) {
  appendAudioSamples(h.env.audioBufferRef.current, samples);
  const clock = performance.now.bind(performance);
  vi.spyOn(performance, "now").mockImplementation(() => clock() + seconds * 1000);
}

// A finished recording of this many seconds, all at one sample value, or of a
// microphone that sent none.
async function finishedRecording(h: ReturnType<typeof harness>, seconds: number, sample: number | null, words = "", trigger?: string) {
  await journaledRecording(h, async () => ({ undelivered: "" }), trigger);
  listen(h, seconds, new Float32Array(sample === null ? 0 : 16000 * seconds).fill(sample ?? 0));
  h.state.transcript = words;
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
}

it("says that the microphone sent only silence, as a muted one does", async () => {
  const h = harness();
  await finishedRecording(h, 2, 0);
  expect(h.notify.mock.calls).toEqual([["VOCO heard nothing", heardNothing]]);
  expect(h.setError).toHaveBeenLastCalledWith(heardNothing);
});

it("says that the microphone sent nothing at all, as one with a sound server that hangs does", async () => {
  const h = harness(), words = "The microphone sent no audio. Check its connection and your sound settings, then try again.";
  await finishedRecording(h, 2, null);
  expect(h.notify.mock.calls).toEqual([["VOCO heard nothing", words]]);
  expect(h.setError).toHaveBeenLastCalledWith(words);
});

it("says only that when a silent microphone reaches the time limit", async () => {
  const h = harness();
  const capture = await nativeRecording(h);
  listen(h, 2);
  capture.onLimit();
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
  expect(h.notify.mock.calls).toEqual([["VOCO heard nothing", heardNothing]]);
});

it("refuses the next dictation a press asked for when this one heard only silence, and says so", async () => {
  const h = harness(), finished = deferred<{ undelivered: string }>();
  await journaledRecording(h, () => finished.promise);
  listen(h, 2);
  const stopping = h.stopRecording();
  h.current.current = session.requestToggle(h.current.current).state;
  finished.resolve({ undelivered: "" });
  await stopping;
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("VOCO heard nothing", heardNothing + NOT_STARTED);
  expect(h.setError).toHaveBeenLastCalledWith(heardNothing);
  expect(h.current.current).toMatchObject({ phase: "idle", queuedAction: null });
});

it("says so in setup's voice test, without a notification", async () => {
  const h = harness();
  await finishedRecording(h, 2, 0, "", "onboarding:test");
  expect(h.notify).not.toHaveBeenCalled();
  expect(h.setError).toHaveBeenLastCalledWith(heardNothing);
});

it.each([
  { case: "the quietest sound a microphone gives", seconds: 2, sample: 1 / 32768, words: "" },
  { case: "words", seconds: 2, sample: 0, words: "Typed fixture." },
  { case: "a shortcut pressed twice", seconds: 0.5, sample: 0, words: "" },
  { case: "a shortcut pressed twice before any sound came", seconds: 0.5, sample: null, words: "" },
  { case: "Say it, which has its own answer", seconds: 2, sample: 0, words: "", trigger: "words:check" },
])("says nothing about silence after $case", async ({ seconds, sample, words, trigger }) => {
  const h = harness();
  await finishedRecording(h, seconds, sample, words, trigger);
  expect(h.notify).not.toHaveBeenCalled();
  expect(h.setError).not.toHaveBeenCalledWith(expect.any(String));
});

it.each([
  ["NotAllowedError", "The request is not allowed by the user agent or the platform in the current context.",
    "Microphone access denied. Check system permissions, then try recording again."],
  ["NotFoundError", "The object can not be found here.", "No microphone found. Connect a microphone, then try recording again."],
  // What WebKitGTK answers with no microphone connected, however plainly it is asked. It is no DOMException.
  ["OverconstrainedError", "Invalid constraint", "No microphone found. Connect a microphone, then try recording again."],
  ["NotReadableError", "Could not start audio source",
    "Microphone could not be read; it may be busy. Close other programs that use the microphone, or choose another one in Settings."],
  // An error no name tells apart, in a sentence of the browser engine's.
  ["OperationError", "The operation failed for an operation-specific reason.",
    "VOCO couldn't record from the microphone. Try again. If it happens again, choose a microphone in Settings."],
])("notifies in the words VOCO's window shows when the window can't open the microphone: %s", async (name, browserWords, words) => {
  const h = harness();
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  vi.mocked(h.env.ensureAudioContext).mockResolvedValue({ sampleRate: 44100 } as AudioContext);
  vi.mocked(h.env.openTracedMicrophoneStream).mockRejectedValue(
    name === "OverconstrainedError" ? { name, message: browserWords, constraint: "" } : new DOMException(browserWords, name));
  await h.startRecording();
  expect(h.setError).toHaveBeenLastCalledWith(words);
  expect(h.notify.mock.calls).toEqual([["Microphone could not start", words]]);
  expect(h.log.mock.calls).toEqual([[`${name}: ${browserWords}`]]);
});

it("blames the browser's text field, not the microphone, when the field can't be used", async () => {
  const h = harness();
  h.env.captureSelectionRef.current = () => ({ backend: "webkit" });
  const answer = ipc.getMockImplementation()!;
  ipc.mockImplementation(async (command: string, args?: { request?: object }) => {
    if (command === "start_browser_field") throw "Browser trigger is stale or already used.";
    return answer(command, args);
  });
  const words = "VOCO couldn't use the text field in your browser. Click in the field, then start again.";
  await h.startRecording("browser:test");
  expect(h.env.openTracedMicrophoneStream).not.toHaveBeenCalled();
  expect(h.setError).toHaveBeenLastCalledWith(words);
  expect(h.notify.mock.calls).toEqual([["Dictation could not start", words]]);
  expect(h.log.mock.calls).toEqual([["Browser trigger is stale or already used."]]);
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
  await vi.waitFor(() => expect(h.notify).toHaveBeenCalled());
  expect(h.setError).not.toHaveBeenCalled();
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Crash recovery unavailable", "Dictation continues, but your words can't be recovered if VOCO closes before you stop.", true);
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
  await h.startRecording();
  expect(h.current.current.phase).toBe("recording");
  expect(h.notify).toHaveBeenCalledOnce();
  h.unmount();
  expect(journalDeletions()).toEqual([]);
});

// Holds a journal command open, as a disk with a backlog does, until told.
function slowDisk(command: string) {
  const held = deferred(), answer = ipc.getMockImplementation()!;
  ipc.mockImplementation(async (name: string, args?: object) => {
    if (name === command) await held.promise;
    return answer(name, args);
  });
  return held;
}

it("opens the microphone while the disk still opens the crash checkpoint, and deletes one that opened late", async () => {
  const h = harness(), disk = slowDisk("begin_crash_journal");
  await journaledRecording(h, async () => ({ undelivered: "" }));
  expect(h.env.beginNativeCapture).toHaveBeenCalledOnce();
  expect(journalCalls("begin_crash_journal")).toHaveLength(1);
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
  expect(journalDeletions()).toEqual([]);
  disk.resolve();
  await vi.waitFor(() => expect(journalDeletions()).toEqual(journalCalls("begin_crash_journal")));
  expect(h.notify).not.toHaveBeenCalled();
});

it.each(["still open", "over"])("says once that a checkpoint can't be opened, unless the dictation is over: %s", async (dictation) => {
  const h = harness(), disk = slowDisk("begin_crash_journal");
  await journaledRecording(h, async () => ({ undelivered: "" }));
  if (dictation === "over") await h.stopRecording();
  failing.add("begin_crash_journal");
  disk.resolve();
  await vi.waitFor(() => expect(h.notify).toHaveBeenCalledTimes(dictation === "over" ? 0 : 1));
  await h.stopRecording();
  await new Promise(resolve => setTimeout(resolve));
  expect(h.notify).toHaveBeenCalledTimes(dictation === "over" ? 0 : 1);
  expect(h.current.current.phase).toBe("idle");
});

it("takes the next dictation while the disk still deletes the last checkpoint, which ends first", async () => {
  const h = harness(), disk = slowDisk("finish_crash_journal");
  await journaledRecording(h, async () => ({ undelivered: "" }));
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
  await journaledRecording(h, async () => ({ undelivered: "" }));
  const [first] = journalCalls("begin_crash_journal");
  expect(journalCalls("begin_crash_journal")).toEqual([first]);
  // That dictation's checkpoint replaces a text that can't be deleted.
  failing.add("finish_crash_journal");
  disk.resolve();
  await vi.waitFor(() => expect(journalCalls("begin_crash_journal")).toHaveLength(2));
  expect(new Set(journalDeletions())).toEqual(new Set([first]));
  expect(h.notify).not.toHaveBeenCalled();
});

it("starts the dictation that a press during Stop asked for before a slow disk is done", async () => {
  const h = harness(), disk = slowDisk("finish_crash_journal");
  await journaledRecording(h, async () => ({ undelivered: "" }));
  const stopping = h.stopRecording();
  h.current.current = session.requestToggle(h.current.current).state;
  await stopping;
  expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(true);
  expect(h.notify).not.toHaveBeenCalled();
  disk.resolve();
});

it("reports a checkpoint that turns out not to be deletable once VOCO is ready again", async () => {
  const h = harness(), disk = slowDisk("finish_crash_journal");
  await journaledRecording(h, async () => ({ undelivered: "" }));
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
  expect(h.notify).not.toHaveBeenCalled();
  failing.add("finish_crash_journal");
  disk.resolve();
  await vi.waitFor(() => expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation interrupted", expect.stringContaining("could not be deleted")));
});

it.each(["it finds no desktop input", "it is the voice test", "its own can't be opened"])(
  "reports a checkpoint that can't be deleted after a start that replaces none: %s", async (start) => {
  const h = harness(), disk = slowDisk("finish_crash_journal");
  await journaledRecording(h, async () => ({ undelivered: "" }));
  await h.stopRecording();
  if (start.includes("input")) h.pasteStatus.mockResolvedValue({ ...await h.pasteStatus(), available: false });
  if (start.includes("own")) failing.add("begin_crash_journal");
  await h.startRecording(start.includes("test") ? "onboarding:test" : undefined);
  const failures = () => h.notify.mock.calls.filter(([, body]) => String(body).includes("could not be deleted"));
  expect(failures()).toEqual([]);
  failing.add("finish_crash_journal");
  disk.resolve();
  await vi.waitFor(() => expect(failures()).toHaveLength(1));
  await h.stopRecording();
  await new Promise(resolve => setTimeout(resolve));
  expect(failures()).toHaveLength(1);
});

it("names a checkpoint that can't be deleted once, however long the second try takes", async () => {
  const h = harness();
  await journaledRecording(h, async () => ({ undelivered: "" }));
  failing.add("finish_crash_journal");
  const disk = deferred(), answer = ipc.getMockImplementation()!;
  ipc.mockImplementation(async (name: string, args?: object) => {
    if (journalDeletions().length > 1) await disk.promise;
    return answer(name, args);
  });
  await h.stopRecording();
  expect(journalDeletions()).toHaveLength(2);
  expect(h.notify).toHaveBeenCalledExactlyOnceWith("Dictation interrupted", expect.stringContaining("could not be deleted"));
  disk.resolve();
  await new Promise(resolve => setTimeout(resolve));
  expect(h.notify).toHaveBeenCalledOnce();
});

it("ends a dictation the snap was updated under as done, and says to reopen VOCO", async () => {
  const h = harness();
  // Where no notification shows it, the popover says it.
  h.notify.mockRejectedValue("desktop_notification_request_failed");
  await journaledRecording(h, async () => ({ undelivered: "" }));
  const answer = ipc.getMockImplementation()!;
  ipc.mockImplementation(async (command: string, args?: { request?: object }) => command === "finish_crash_journal" ? true : answer(command, args));
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
  expect(h.notify.mock.calls).toEqual([["VOCO was updated", "Quit VOCO and open it again."]]);
  expect(h.state.setCaptureNotice).toHaveBeenLastCalledWith("VOCO was updated. Quit VOCO and open it again.");
  // The checkpoint is deleted, so the next start has none to try again.
  await h.startRecording();
  expect(journalDeletions()).toHaveLength(1);
});

it("says once to reopen an updated VOCO, however long the disk takes to delete its checkpoint", async () => {
  const h = harness();
  await journaledRecording(h, async () => ({ undelivered: "" }));
  const answer = ipc.getMockImplementation()!;
  ipc.mockImplementation(async (command: string, args?: { request?: object }) => command === "finish_crash_journal" ? true : answer(command, args));
  const disk = slowDisk("finish_crash_journal");
  await h.stopRecording();
  expect(h.current.current.phase).toBe("idle");
  // The next start tries the same checkpoint again while the first try runs.
  await h.startRecording();
  expect(journalDeletions()).toHaveLength(2);
  disk.resolve();
  const updated = () => h.notify.mock.calls.filter(([title]) => title === "VOCO was updated");
  await vi.waitFor(() => expect(updated()).toHaveLength(1));
  await new Promise(resolve => setTimeout(resolve));
  expect(updated()).toHaveLength(1);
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
    ["the first words", "Some words may be missing. Check your text field before starting again. Recognition stopped responding."],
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
    `VOCO couldn't paste or copy it. Open VOCO and choose Review to copy it.${NOT_STARTED}`);
  expect(h.current.current).toMatchObject({ phase: "idle", queuedAction: null });
});

it("refuses the next dictation a press asked for when the Stop took long, so no microphone opens long after a press", async () => {
  // As when what was said waited for the speech model.
  vi.useFakeTimers();
  try {
    for (const [seconds, started] of [[9, true], [11, false]] as const) {
      const h = harness(), finished = deferred<{ undelivered: string }>();
      h.recordingWith(() => finished.promise);
      const stopping = h.stopRecording();
      h.current.current = session.requestToggle(h.current.current).state;
      await vi.advanceTimersByTimeAsync(seconds * 1000);
      finished.resolve({ undelivered: "" });
      await stopping;
      expect(h.current.current.phase).toBe("idle");
      expect(h.notify.mock.calls).toEqual(started ? [] : [["Dictation finished", `It took longer than usual.${NOT_STARTED}`]]);
      expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(started);
    }
    // Nobody pressed, so there is nothing to answer.
    const quiet = harness();
    quiet.recordingWith(async () => { await vi.advanceTimersByTimeAsync(30_000); return { undelivered: "" }; });
    await quiet.stopRecording();
    expect(quiet.notify).not.toHaveBeenCalled();
  } finally {
    vi.useRealTimers();
  }
});

it("refuses a press once when the Stop took long and the microphone sent only silence", async () => {
  vi.useFakeTimers();
  try {
    const h = harness(), finished = deferred<{ undelivered: string }>();
    await journaledRecording(h, () => finished.promise);
    listen(h, 2);
    const stopping = h.stopRecording();
    h.current.current = session.requestToggle(h.current.current).state;
    await vi.advanceTimersByTimeAsync(11_000);
    finished.resolve({ undelivered: "" });
    await stopping;
    expect(h.notify.mock.calls).toEqual([["VOCO heard nothing", heardNothing + NOT_STARTED]]);
    expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(false);
  } finally {
    vi.useRealTimers();
  }
});

it("refuses a press once when the Stop took long and no app has taken the last words", async () => {
  // As when what was said waited for the speech model and then for a busy app.
  vi.useFakeTimers();
  try {
    for (const undelivered of ["", " and the rest."]) {
      const h = harness(), finished = deferred<{ undelivered: string }>();
      h.recordingWith(() => finished.promise);
      h.copy.mockResolvedValue(true);
      h.unread.mockResolvedValue(true);
      const stopping = h.stopRecording();
      h.current.current = session.requestToggle(h.current.current).state;
      await vi.advanceTimersByTimeAsync(11_000);
      finished.resolve({ undelivered });
      await stopping;
      expect(h.notify.mock.calls).toEqual([["Dictation copied to clipboard", expect.stringMatching(/press the shortcut again once they are in the app\.$/)]]);
      expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(false);
    }
  } finally {
    vi.useRealTimers();
  }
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
  const ending = h.cancelRecording("The microphone was disconnected or stopped working. Check its connection, then try again.");
  expect(h.current.current.phase).toBe("ending");
  h.current.current = session.requestToggle(h.current.current).state;
  held.resolve();
  await ending;
  expect(h.notify).toHaveBeenCalledWith("Dictation interrupted", expect.stringContaining("The microphone was disconnected"));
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
  await vi.waitFor(() => expect(kept.state.setCaptureNotice).toHaveBeenLastCalledWith("Dictation saved in Review. VOCO couldn't paste or copy it. Open VOCO and choose Review to copy it."));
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
  { failure: "recognition", error: "Speech recognition stopped unexpectedly." },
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
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("Fixture words.", "stream");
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
  // Here the words wait for a menu to close or an app to open, and no app is asked for anything.
  await speak(async () => ({ outcome: "dispatched" }));
  for (const [heldBack, notice] of [
    ["shell", "GNOME has the keyboard while one of its menus or dialogs, or the overview, is open. Close it and VOCO types your words, or copies them if you stop."],
    ["menu", "An open menu has the keyboard. Close it and VOCO types your words, or copies them if you stop."],
    // The last window closed: nothing was copied that the person could paste.
    ["no-app", "Your words wait, because no app has the keyboard. Open an app or click in a text field and VOCO types them, or copies them if you stop."],
  ]) {
    const said = h.notify.mock.calls.length;
    for (let n = 0; n < 2; n++) {
      await speak(() => Promise.reject({ outcome: "no-mutation", message: "A menu is open.", clipboardChanged: false, heldBack }));
      expect(h.notify.mock.calls.slice(said)).toEqual([["VOCO is waiting to type", notice]]);
    }
    await speak(async () => ({ outcome: "dispatched" }));
  }
});

it.each(["unread", "shell", "menu", "no-app"])("says only that it copied the words where they first wait at Stop: %s", async (heldBack) => {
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
  vi.mocked(h.env.pasteDesktopText).mockRejectedValue({ outcome: "no-mutation", message: "Nobody read it.", clipboardChanged: false, heldBack });
  await h.startRecording();
  h.env.dictationStreamRef.current!.enqueue!();
  await h.stopRecording();
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("Nobody took this.", expect.any(String));
  expect(h.notify.mock.calls.map(([title]) => title)).toEqual(["Dictation copied to clipboard"]);
});

// A live dictation whose pastes all fail once the snap was updated under VOCO:
// it hears `heard`, and `last` as the microphone closes.
async function updatedUnder(h: ReturnType<typeof harness>, failure: object, heard: string, last: string) {
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  vi.mocked(h.env.enqueueDesktopPhrase).mockImplementation(() => h.env.dictationStreamRef.current!.enqueue!());
  ipc.mockReset().mockImplementation(async (command: string, args?: { request?: { op?: string } }) => {
    if (failing.has(command)) throw new Error("read-only filesystem");
    if (command === "get_crash_journal_epoch") return 1;
    if (command === "finish_crash_journal") return true;
    const op = args?.request?.op;
    if (command === "speech_stream") return { ...args?.request, mode: "append-only", text: op === "push" ? heard : op === "finish" ? last : null };
  });
  vi.mocked(h.env.pasteDesktopText).mockRejectedValue({ message: "Pasting on Wayland requires: xclip.", clipboardChanged: false, updated: true, ...failure });
  await h.startRecording();
  h.env.dictationStreamRef.current!.pushAudio!(new Float32Array(1600), 16000);
}

it.each([
  ["no-mutation", {}],
  // Words that wait for an app, as on X11, would otherwise say so as well.
  ["no-mutation", { heldBack: "no-app" }],
  ["uncertain", {}],
])("stops listening and keeps every word in Review once the snap was updated under it: %s %o", async (outcome, heldBack) => {
  // VOCO went on listening in silence, and each word up to the person's own
  // Stop was neither typed nor copied nor saved.
  const h = harness();
  h.copy.mockRejectedValue(new Error("Copying dictation requires xclip."));
  await updatedUnder(h, { outcome, ...heldBack }, "These words came after", "These words came after the update.");
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"), 3000);
  expect(h.env.teardownAudioGraph).toHaveBeenCalledOnce();
  expect(journalCalls("keep_crash_journal")).toHaveLength(1);
  expect(ipc).toHaveBeenCalledWith("update_crash_journal", expect.objectContaining({ text: "These words came after the update." }));
  expect(h.notify.mock.calls).toEqual([["VOCO was updated",
    "It stopped listening and kept your words. Quit VOCO, open it again and choose Review to copy them."]]);
});

it("copies the words after an update of the snap where Review can't keep them", async () => {
  const h = harness();
  failing.add("keep_crash_journal");
  await updatedUnder(h, { outcome: "no-mutation" }, "These words came after", "These words came after the update.");
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"), 3000);
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("These words came after the update.", expect.any(String));
  expect(h.notify.mock.calls.map(([title]) => title)).toEqual(["Dictation copied to clipboard", "VOCO was updated"]);
});

it("says that an updated VOCO stopped listening also where its words still went out", async () => {
  const h = harness();
  await updatedUnder(h, { outcome: "no-mutation" }, "These words came after", "These words came after.");
  await vi.waitFor(() => expect(h.env.pasteDesktopText).toHaveBeenCalled());
  vi.mocked(h.env.pasteDesktopText).mockResolvedValue({ outcome: "dispatched" } as never);
  await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"), 3000);
  expect(h.notify.mock.calls).toEqual([["VOCO was updated", "It stopped listening. Quit VOCO and open it again."]]);
});

const interrupted = ["Dictation interrupted", "Some words may be missing. Check your text field before starting again. The microphone was disconnected or stopped working. Check its connection, then try again."];
const lastWords = ["Dictation copied to clipboard", "VOCO didn't type your last words. Press Shift+Insert or Ctrl+V to paste them."];

// A native recording whose words, as it ends, are these, and what its recorder reports to.
async function unfinishedRecording(h: ReturnType<typeof harness>, undelivered: string) {
  const capture = await nativeRecording(h);
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.125]));
  h.state.transcript = "The first words and the rest";
  const queue = h.queue.current!, released = h.env.nativeCaptureRef.current!.cancel;
  vi.mocked(queue.finish).mockResolvedValue({ undelivered });
  queue.stopTyping = vi.fn();
  return { capture, queue, released };
}

it("copies the words heard before the microphone failed, or keeps them in Review, and types none", async () => {
  for (const [copy, words, saved] of [
    [async () => false, " and the rest", lastWords],
    // An app still has to take the paste before them.
    [async () => true, " and the rest", ["Dictation copied to clipboard", expect.stringContaining("If the app is busy, wait: they appear once it responds.")]],
    [async () => { throw new Error("No clipboard"); }, " and the rest", ["Dictation saved in Review", "VOCO couldn't paste or copy it. Open VOCO and choose Review to copy it."]],
    [async () => false, "", null],
  ] as const) {
    const h = harness();
    ipc.mockClear();
    const { capture, queue } = await unfinishedRecording(h, words);
    h.copy.mockImplementation(copy);
    capture.onInterrupted("stream-failed");
    // Before anything else can be recognized.
    expect(queue.stopTyping).toHaveBeenCalledOnce();
    await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
    const kept = saved?.[0] === "Dictation saved in Review";
    expect(h.copy.mock.calls).toEqual(words ? [[words, "stream"]] : []);
    expect(h.env.pasteDesktopText).not.toHaveBeenCalled();
    expect(h.notify.mock.calls).toEqual([...(saved ? [saved] : []), interrupted]);
    expect(journalCalls("keep_crash_journal")).toHaveLength(kept ? 1 : 0);
    expect(journalDeletions()).toHaveLength(kept ? 0 : 1);
  }
});

// A live dictation with its own stream, which hears one of these texts each time
// the person speaks, and the last as it ends.
async function liveDictation(h: ReturnType<typeof harness>, ...texts: string[]) {
  h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
  vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
    descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
  } as unknown as NativeCaptureSession);
  vi.mocked(h.env.enqueueDesktopPhrase).mockImplementation(() => h.env.dictationStreamRef.current!.enqueue!());
  const answer = ipc.getMockImplementation()!;
  ipc.mockImplementation(async (command: string, args?: { request?: { op?: string } }) => {
    const op = args?.request?.op;
    return op === "push" || op === "finish" ? { ...args?.request, mode: "append-only", text: texts.shift() } : answer(command, args);
  });
  await h.startRecording();
  h.state.transcript = "What VOCO heard";
  appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([0.125]));
  return {
    speak: () => h.env.dictationStreamRef.current!.pushAudio!(new Float32Array(1600), 16000),
    loseMicrophone: () => vi.mocked(h.env.beginNativeCapture).mock.lastCall![0].onInterrupted("stream-failed"),
  };
}

it("copies every word since VOCO stopped typing, or keeps them in Review, when the microphone then fails", async () => {
  const stopped = ["VOCO stopped typing", "It's still listening. When you stop, VOCO copies the rest of your words to the clipboard."];
  const waits = ["VOCO is waiting to type", expect.any(String)];
  const perhaps = ["Dictation copied to clipboard", "Some words may already be in the app, so check it first. Then press Shift+Insert or Ctrl+V to paste the rest."];
  const review = ["Dictation saved in Review", "VOCO couldn't paste or copy it. Open VOCO and choose Review to copy it."];
  for (const [failure, copies, notices] of [
    [{ outcome: "uncertain" }, true, [stopped, perhaps]],
    [{ outcome: "rejected" }, true, [stopped, lastWords]],
    [{ outcome: "uncertain" }, false, [stopped, review]],
    // Words that wait for an app or for GNOME Shell are no others.
    [{ outcome: "no-mutation", heldBack: "no-app" }, true, [waits, lastWords]],
    [{ outcome: "no-mutation", heldBack: "shell" }, true, [waits, lastWords]],
  ] as const) {
    const h = harness();
    ipc.mockClear();
    if (!copies) h.copy.mockRejectedValue(new Error("No clipboard"));
    const { speak, loseMicrophone } = await liveDictation(h, "One two", "One two three", "One two three four", "One two three four five.");
    const paste = vi.mocked(h.env.pasteDesktopText);
    speak();
    await vi.waitFor(() => expect(h.trace).toHaveBeenCalledWith("dictation_desktop_live_prefix_dispatched", null));
    paste.mockRejectedValue({ message: "Interrupted.", clipboardChanged: false, ...failure });
    speak();
    await vi.waitFor(() => expect(h.notify.mock.calls).toEqual([notices[0]]));
    speak();
    await vi.waitFor(() => expect(h.env.setTranscript).toHaveBeenCalledWith("One two three four"));
    const tries = paste.mock.calls.length;
    loseMicrophone();
    await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
    // The first paste held its last letter back.
    expect(paste.mock.calls[0]![0]).toBe("One tw");
    expect(h.copy.mock.calls).toEqual([["o three four five.", expect.any(String)]]);
    expect(paste.mock.calls.length).toBe(tries);
    expect(h.notify.mock.calls).toEqual([...notices, interrupted]);
    expect(ipc).toHaveBeenCalledWith("update_crash_journal", expect.objectContaining({ text: "One two three four five." }));
    expect(journalCalls("keep_crash_journal")).toHaveLength(copies ? 0 : 1);
  }
});

it("says only that VOCO was updated where the microphone fails as the snap is updated under it", async () => {
  const kept = ["VOCO was updated", "It stopped listening and kept your words. Quit VOCO, open it again and choose Review to copy them."];
  const over = ["VOCO was updated", "It stopped listening. Quit VOCO and open it again."];
  const failed = { outcome: "no-mutation", message: "Pasting on Wayland requires: xclip.", clipboardChanged: false, updated: true };
  for (const [order, notices] of [
    // The failed paste ends the dictation, and its recorder then confirms no end.
    ["update first", [kept]],
    ["paste in flight", [kept]],
    // No paste has failed, and none goes out any more to say so.
    ["microphone first", [kept]],
    ["no Review", [lastWords, over]],
    ["no words", [over]],
  ] as const) {
    const h = harness();
    ipc.mockClear();
    failing.clear();
    if (order === "no Review") failing.add("keep_crash_journal");
    const answer = ipc.getMockImplementation()!;
    ipc.mockImplementation(async (command: string, args?: object) => command === "finish_crash_journal" || answer(command, args));
    const words = order === "no words" ? ["", ""] : ["These words came", "These words came after the update."];
    const { speak, loseMicrophone } = await liveDictation(h, ...words);
    const paste = vi.mocked(h.env.pasteDesktopText);
    if (order === "update first") {
      vi.mocked(h.env.teardownAudioGraph).mockRejectedValue(new AudioCaptureFlushError());
      // Nor does VOCO say that it copies the words where the worker takes long.
      const late = ipc.getMockImplementation()!;
      ipc.mockImplementation(async (command: string, args?: { request?: { op?: string } }) => {
        if (args?.request?.op === "finish") await new Promise(done => setTimeout(done, 700));
        return late(command, args);
      });
      paste.mockRejectedValue(failed);
    }
    const inFlight = deferred<never>();
    if (order === "paste in flight") paste.mockReturnValue(inFlight.promise);
    speak();
    if (order === "no words") {
      // Nor does VOCO say that it heard nothing.
      clearAudioCaptureBuffer(h.env.audioBufferRef.current);
      h.state.transcript = "";
      await new Promise(done => setTimeout(done, 1000));
    } else await vi.waitFor(() => expect(paste).toHaveBeenCalled());
    if (order !== "update first") loseMicrophone();
    if (order === "paste in flight") inFlight.reject(failed as never);
    else vi.mocked(h.env.getDesktopPasteStatus).mockResolvedValue({ enabled: true, available: false, streamingEnabled: false, detail: "VOCO was updated.", updated: true });
    await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"), 3000);
    expect(h.notify.mock.calls, order).toEqual(notices);
    expect(journalCalls("keep_crash_journal")).toHaveLength(order === "no words" ? 0 : 1);
    expect(h.copy).toHaveBeenCalledTimes(order === "no Review" ? 1 : 0);
  }
});

it("copies what came before the end of a recording that Stop couldn't confirm, and lets go of the microphone", async () => {
  const h = harness();
  const { queue, released } = await unfinishedRecording(h, " and the rest");
  vi.mocked(h.env.teardownAudioGraph).mockRejectedValue(new AudioCaptureFlushError());
  await h.stopRecording();
  expect(queue.stopTyping).toHaveBeenCalledOnce();
  expect(h.env.enqueueDesktopPhrase).toHaveBeenCalledOnce();
  // Rust refuses the next capture until one whose Stop failed is cancelled.
  expect(released).toHaveBeenCalledOnce();
  expect(h.env.nativeCaptureRef.current).toBeNull();
  expect(h.copy.mock.calls).toEqual([[" and the rest", "stream"]]);
  expect(h.notify.mock.calls).toEqual([lastWords, ["Dictation interrupted", expect.stringContaining("The end of this recording could not be confirmed.")]]);
});

it("ends a dictation whose microphone went with the screen as one that the screen lock stopped", async () => {
  // logind takes the sound card as another login comes to the front, and VOCO
  // hears of the two in either order.
  for (const [lockedAfterMs, told] of [[-20, [lastWords]], [20, [lastWords]], [null, [lastWords, interrupted]]] as const) {
    const h = harness();
    const { capture, released } = await unfinishedRecording(h, " and the rest");
    if (lockedAfterMs !== null && lockedAfterMs < 0) {
      // The lock's own Stop, which then finds no microphone.
      vi.mocked(h.env.teardownAudioGraph).mockImplementation(async () => { capture.onInterrupted("stream-failed"); throw new AudioCaptureFlushError(); });
      expect(h.noteScreenLock()).toBe(false);
      await h.stopRecording();
      expect(released).toHaveBeenCalledOnce();
    } else {
      capture.onInterrupted("stream-failed");
      if (lockedAfterMs !== null) {
        await new Promise(done => setTimeout(done, lockedAfterMs));
        // The lock stopped nothing itself, and still says why VOCO stopped.
        expect(h.noteScreenLock()).toBe(true);
      }
      await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
    }
    expect(h.copy.mock.calls).toEqual([[" and the rest", "stream"]]);
    expect(h.notify.mock.calls).toEqual(told);
    expect(h.noteScreenLock()).toBe(false);
  }
});

it("puts the words before the reason where only letting go of the microphone took long", async () => {
  // As with a sound server that hangs: VOCO gives it three seconds to answer.
  vi.useFakeTimers();
  try {
    const h = harness();
    const { capture, queue } = await unfinishedRecording(h, "");
    vi.mocked(h.env.teardownAudioGraph).mockImplementation(async () => { await new Promise(done => setTimeout(done, 3000)); throw new AudioCaptureFlushError(); });
    vi.mocked(queue.finish).mockImplementation(async () => { await new Promise(done => setTimeout(done, 300)); return { undelivered: " and the rest" }; });
    capture.onInterrupted("stream-failed");
    await vi.advanceTimersByTimeAsync(4000);
    expect(h.current.current.phase).toBe("idle");
    expect(h.notify.mock.calls).toEqual([lastWords, interrupted]);
  } finally {
    vi.useRealTimers();
  }
});

it("takes a screen lock that is reported twice as one", async () => {
  // logind asks for a lock, and then the screen is locked or another login in front.
  vi.useFakeTimers();
  try {
    for (const first of ["lock", "microphone"]) {
      const h = harness(), words = deferred<{ undelivered: string }>();
      const { capture, queue } = await unfinishedRecording(h, "");
      vi.mocked(queue.finish).mockReturnValue(words.promise);
      if (first === "lock") expect(h.noteScreenLock()).toBe(false);
      capture.onInterrupted("stream-failed");
      // What returns true here says "Dictation stopped".
      if (first === "microphone") expect(h.noteScreenLock()).toBe(true);
      for (const laterMs of [150, 900]) {
        await vi.advanceTimersByTimeAsync(laterMs);
        expect(h.noteScreenLock()).toBe(false);
      }
      words.resolve({ undelivered: " and the rest" });
      await vi.advanceTimersByTimeAsync(600);
      expect(h.current.current.phase).toBe("idle");
      expect(h.notify.mock.calls).toEqual([lastWords]);
    }
  } finally {
    vi.useRealTimers();
  }
});

it("says that the microphone failed while the speech model still loads, and copies what it heard once that has loaded", async () => {
  const reason = "The microphone was disconnected or stopped working. Check its connection, then try again.";
  const told = ["Dictation interrupted", `${reason} VOCO is still working on what you had said, and copies any words it hasn't typed to the clipboard.`];
  for (const { heard = 0.125, lockedAfterMs, text, loads = true, notices } of [
    { text: "Kept.", notices: [told, lastWords] },
    // The screen lock is the reason, and says so itself.
    { lockedAfterMs: 200, text: "Kept.", notices: [lastWords] },
    // A press asked for the next dictation meanwhile, which would start long after it.
    { text: "", notices: [told, ["Dictation finished", `It took longer than usual.${NOT_STARTED}`]] },
    // Silence has no words to wait for.
    { heard: 0, text: "", notices: [["Dictation interrupted", `Nothing was typed. ${reason}`]] },
    { text: "", loads: false, notices: [told, ["Dictation interrupted", `Nothing was typed. The speech model is still loading. Wait a minute, then start again.${NOT_STARTED}`]] },
  ]) {
    vi.useFakeTimers();
    try {
      const h = harness(), loaded = deferred();
      ipc.mockImplementation(async (command: string, args?: { request?: { op?: string } }) => {
        if (command === "get_crash_journal_epoch") return 1;
        if (args?.request?.op === "start") await loaded.promise;
        return { ...args?.request, mode: "append-only", text: args?.request?.op === "finish" ? text : null };
      });
      h.env.captureSelectionRef.current = () => ({ backend: "native", selectionToken: "fixture-source" });
      vi.mocked(h.env.beginNativeCapture).mockResolvedValue({
        descriptor: {}, cancel: vi.fn(async () => {}), startDelivery: vi.fn(),
      } as unknown as NativeCaptureSession);
      vi.mocked(h.env.enqueueDesktopPhrase).mockImplementation(() => h.env.dictationStreamRef.current!.enqueue!());
      await h.startRecording();
      appendAudioSamples(h.env.audioBufferRef.current, new Float32Array([heard]));
      await vi.advanceTimersByTimeAsync(1000);
      vi.mocked(h.env.beginNativeCapture).mock.lastCall![0].onInterrupted("stream-failed");
      if (lockedAfterMs !== undefined) {
        await vi.advanceTimersByTimeAsync(lockedAfterMs);
        expect(h.noteScreenLock()).toBe(true);
      }
      await vi.advanceTimersByTimeAsync(3000);
      // Nothing is typed once the model has loaded, so nothing says that it is.
      expect(h.notify.mock.calls).toEqual(lockedAfterMs === undefined ? notices.slice(0, 1) : []);
      expect(h.current.current.phase).toBe(heard ? "ending" : "idle");
      if (!heard) continue;
      for (let press = 0; press < 2 && !text; press++) h.current.current = session.requestToggle(h.current.current).state;
      if (loads) { await vi.advanceTimersByTimeAsync(36_000); loaded.resolve(); }
      await vi.advanceTimersByTimeAsync(60_000);
      expect(h.current.current.phase).toBe("idle");
      expect(h.env.pasteDesktopText).not.toHaveBeenCalled();
      expect(h.copy.mock.calls.map(([words]) => words)).toEqual(text ? [text] : []);
      expect(h.notify.mock.calls).toEqual(notices);
      expect(session.consumeQueuedStart(h.current.current).shouldStart).toBe(false);
      if (loads && lockedAfterMs === undefined) expect(h.setError).toHaveBeenLastCalledWith(reason);
    } finally {
      vi.useRealTimers();
    }
  }
});

it("copies nothing of a voice test when the microphone fails", async () => {
  const h = harness();
  const capture = await nativeRecording(h, "onboarding:test");
  vi.mocked(h.queue.current!.finish).mockResolvedValue({ undelivered: " and the rest" });
  capture.onInterrupted("stream-failed");
  await vi.waitFor(() => expect(h.current.current.phase).toBe("error"));
  expect(h.copy).not.toHaveBeenCalled();
});

it("says in the popover where the words that waited are when the desktop shows no notifications", async () => {
  for (const [copies, notice] of [
    [true, "Dictation copied to clipboard. No app has taken your last words yet."],
    [false, "Dictation saved in Review. VOCO couldn't paste or copy it."],
  ] as const) {
    const h = harness();
    h.notify.mockRejectedValue("desktop_notification_request_failed");
    const { capture } = await unfinishedRecording(h, " and the rest");
    if (copies) h.copy.mockResolvedValue(true); else h.copy.mockRejectedValue(new Error("No clipboard"));
    capture.onInterrupted("stream-failed");
    await vi.waitFor(() => expect(h.current.current.phase).toBe("idle"));
    await new Promise(resolve => setTimeout(resolve));
    expect(h.state.setCaptureNotice).toHaveBeenLastCalledWith(expect.stringContaining(notice));
  }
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
  await vi.waitFor(() => expect(kept.state.setCaptureNotice).toHaveBeenLastCalledWith("Dictation saved in Review. VOCO couldn't paste or copy it. Open VOCO and choose Review to copy it."));
});

it("keeps in the popover why VOCO ended a dictation, or that it took long, when the desktop shows no notifications", async () => {
  const copied = "Dictation copied to clipboard. VOCO couldn't paste into the focused app. Press Shift+Insert or Ctrl+V to paste it.";
  const atLock = `Dictation stopped. ${STOPPED_AT_LOCK}`;
  const unserved = () => {
    const h = harness();
    h.notify.mockRejectedValue("desktop_notification_request_failed");
    return h;
  };
  const notice = (h: ReturnType<typeof harness>) => h.state.setCaptureNotice.mock.lastCall?.[0];

  // The limit, and where its last words went. The next dictation starts afresh.
  const limit = unserved();
  await journaledRecording(limit, async () => ({ undelivered: "Fixture words." }));
  vi.mocked(limit.env.beginNativeCapture).mock.lastCall![0].onLimit();
  await vi.waitFor(() => expect(notice(limit)).toBe(`${stoppedAtLimit.join(". ")} ${copied}`));
  await journaledRecording(limit, async () => ({ undelivered: "Fixture words." }));
  expect(notice(limit)).toBeNull();
  await limit.stopRecording();
  await vi.waitFor(() => expect(notice(limit)).toBe(copied));

  // The lock's Stop, whether its last words are copied or it fails.
  for (const [finish, expected] of [
    [async () => ({ undelivered: "Fixture words." }), `${atLock} ${copied}`],
    [async () => { throw new Error("Recognition stopped responding."); }, atLock],
  ] as const) {
    const lock = unserved();
    lock.recordingWith(finish);
    lock.say("Dictation stopped", STOPPED_AT_LOCK);
    await lock.stopRecording();
    await vi.waitFor(() => expect(notice(lock)).toBe(expected));
  }

  // Text of a dictation that stays on the disk.
  const text = unserved(), disk = slowDisk("finish_crash_journal");
  await journaledRecording(text, async () => ({ undelivered: "" }));
  await text.stopRecording();
  failing.add("finish_crash_journal");
  disk.resolve();
  await vi.waitFor(() => expect(notice(text)).toMatch(/^Dictation interrupted\. .*could not be deleted/));

  // A press that VOCO took too long to answer.
  vi.useFakeTimers();
  try {
    const slow = unserved();
    slow.recordingWith(async () => { await vi.advanceTimersByTimeAsync(11_000); return { undelivered: "" }; });
    const stopping = slow.stopRecording();
    slow.current.current = session.requestToggle(slow.current.current).state;
    await stopping;
    await vi.advanceTimersByTimeAsync(0);
    expect(notice(slow)).toBe(`Dictation finished. It took longer than usual.${NOT_STARTED}`);
  } finally {
    vi.useRealTimers();
  }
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
  { failure: "recognition", error: "stopped unexpectedly" },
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
  expect(h.copy).toHaveBeenCalledExactlyOnceWith("Fixture words.", "stream");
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
  expect(h.notify).toHaveBeenLastCalledWith("Dictation saved in Review", expect.stringContaining("choose Review"));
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
