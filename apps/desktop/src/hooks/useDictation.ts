import {
  clearAudioCaptureBuffer,
  collectAudioSamplesRange,
  createAudioCaptureBuffer,
} from "@/lib/audioCaptureBuffer";
import { AudioCaptureFlushError,CAPTURE_INPUT_INTERRUPTED,createAudioCaptureFlush } from "@/lib/audioCaptureFlush";
import { openMicrophoneStreamWithDiagnostics, stopMicrophoneStream } from "@/lib/audioInput";
import {
  calculateVisualAudioLevelFromSamples,
} from "@/lib/audioLevel";
import { BrowserStreamDelivery } from "@/lib/browserStreamDelivery";
import { retainedSampleRate,type CaptureDescriptor,type CaptureSelection } from "@/lib/captureDescriptor";
import { monitorCaptureHealth } from "@/lib/captureHealth";
import { isDictationActive } from "@/lib/activityMode";
import { createDesktopCaptureTail } from "@/lib/desktopCaptureTail";
import { createDictationRecording } from "@/lib/dictationRecording";
import {
  consumeLateStop,
  consumeQueuedStart,
  createDictationSessionState,
  dropQueuedStart,
  requestToggle as requestSessionToggle,
} from "@/lib/dictationSession";
import { admitsDictationTrigger,isBrowserTrigger,STOPPED_AT_LOCK,type DictationTriggerAction } from "@/lib/dictationTrigger";
import { beginNativeCapture,type NativeCaptureSession } from "@/lib/nativeCapture";
import { encodeNativeRetainedSource,type NativeCaptureTerminalOutcome } from "@/lib/nativeCaptureAudit";
import type { HotkeyTraceFields } from "@/lib/tauri";
import {
  beginDesktopTyping,
  copyDesktopText,
  desktopPasteUnread,
  debugNativeCaptureEnabled,
  getDesktopPasteStatus,
  getDiagnosticLogging,
  logDictationFailure,
  recordingAccess,
  pasteDesktopText,
  releaseBrowserRecording,
  saveDebugNativeRetainedSource,
  showNotification,
  speechProcessorProblem,
  traceHotkeyEvent
} from "@/lib/tauri";
import { expirePrimedStream } from "@/lib/primedStream";
import { useStore } from "@/store/useStore";
import type { CursorDeliveryState } from "@/types";
import { useCallback,useEffect,useRef,useState } from "react";
import { DictationStream } from '../lib/dictationStream';

const AUDIO_LEVEL_ATTACK = 0.68;
const AUDIO_LEVEL_RELEASE = 0.24;
const AUDIO_LEVEL_FLOOR = 0.01;

export function useDictation(options: { getCaptureSelection?: () => CaptureSelection } = {}) {
  const captureSelectionRef = useRef(options.getCaptureSelection);
  captureSelectionRef.current = options.getCaptureSelection;
  const setStatus = useStore((state) => state.setStatus);
  const setTranscript = useStore((state) => state.setTranscript);
  const setError = useStore((state) => state.setError);
  const setAudioLevel = useStore((state) => state.setAudioLevel);
  const setMicrophoneReadyState = useStore((state) => state.setMicrophoneReady);
  const clearTranscript = useStore((state) => state.clearTranscript);
  const disposedRef = useRef(false);
  const lifecycleEpochRef = useRef(0);
  const cancelledRef = useRef<string | null>(null);
  const captureHealthRef = useRef<ReturnType<typeof monitorCaptureHealth> | null>(null);
  const [cursorDeliveryState, setCursorDeliveryState] =
    useState<CursorDeliveryState>("inactive");

  const captureDescriptorRef = useRef<CaptureDescriptor | null>(null);
  const nativeCaptureRef = useRef<NativeCaptureSession | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const workletRef = useRef<AudioWorkletNode | null>(null);
  const workletFlushRef = useRef<ReturnType<typeof createAudioCaptureFlush> | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const silentSinkRef = useRef<GainNode | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const primedStreamRef = useRef<MediaStream | null>(null);
  const primedDeviceIdRef = useRef<string | null>(null);
  const primedStreamPromiseRef = useRef<Promise<MediaStream> | null>(null);
  const audioBufferRef = useRef(createAudioCaptureBuffer());
  const sessionRef = useRef(createDictationSessionState());
  const workletModuleLoadedRef = useRef(false);
  const smoothedAudioLevelRef = useRef(0);
  const firstHotkeyPressMsRef = useRef<number | null>(null);
  const initialHotkeyPressLoggedRef = useRef(false);
  const browserDeliveryRef = useRef<BrowserStreamDelivery | null>(null);
  const activeTriggerIdRef = useRef<string | undefined>(undefined);
  const desktopPasteSessionRef = useRef(false);
  const dictationStreamRef = useRef<DictationStream | null>(null);
  const desktopStreamedSampleCountRef = useRef(0);
  const debugNativeCaptureEnabledRef = useRef(false);
  // Until Rust answers, send everything: a dropped trace costs less than a missing one.
  const diagnosticLoggingRef = useRef({ trace: true, performance: true });

  function traceDictationEvent(
    event: string,
    fields: HotkeyTraceFields | null = null,
  ): Promise<void> {
    if (!diagnosticLoggingRef.current.trace) return Promise.resolve();
    const sessionId = sessionRef.current.sessionId;
    if (sessionId <= 0) {
      return traceHotkeyEvent(event, fields);
    }

    return traceHotkeyEvent(event, {
      ...(fields ?? {}),
      dictationSessionId: sessionId,
    });
  }

  const ensureAudioContext = useCallback(async () => {
    if (!audioContextRef.current || audioContextRef.current.state === "closed") {
      audioContextRef.current = new AudioContext({
        latencyHint: "interactive",
      });
      workletModuleLoadedRef.current = false;
    }

    if (audioContextRef.current.state === "suspended") {
      await audioContextRef.current.resume().catch(() => {});
    }

    return audioContextRef.current;
  }, []);

  const ensureWorkletModuleLoaded = useCallback(
    async (audioContext: AudioContext) => {
      if (workletModuleLoadedRef.current) {
        return;
      }

      await audioContext.audioWorklet.addModule("/audio-processor.js");
      if (!disposedRef.current && audioContextRef.current === audioContext) workletModuleLoadedRef.current = true;
    },
    [],
  );

  const prepareAudioEngine = useCallback(async () => {
    if (captureSelectionRef.current?.().backend === "native") return;
    const audioContext = await ensureAudioContext();
    await ensureWorkletModuleLoaded(audioContext).catch(() => {});
  }, [ensureAudioContext, ensureWorkletModuleLoaded]);

  const openTracedMicrophoneStream = useCallback(async (deviceId: string | null) => {
    const lifecycleEpoch = lifecycleEpochRef.current;
    traceDictationEvent("recording_get_user_media_started").catch(() => {});
    const result = await openMicrophoneStreamWithDiagnostics(deviceId);
    if (disposedRef.current || lifecycleEpochRef.current !== lifecycleEpoch || deviceId !== useStore.getState().selectedDeviceId) {
      return result.stream;
    }
    if (result.fallbackStage === "minimal-constraints") {
      traceDictationEvent("recording_get_user_media_constraints_fallback", {
        selectedDeviceConfigured: result.selectedDeviceConfigured,
      }).catch(() => {});
    } else if (result.fallbackStage === "default-device") {
      traceDictationEvent("recording_get_user_media_default_fallback", {
        selectedDeviceConfigured: result.selectedDeviceConfigured,
      }).catch(() => {});
    }
    traceDictationEvent("recording_get_user_media_done", {
      selectedDeviceConfigured: result.selectedDeviceConfigured,
      systemDefaultResolved: result.systemDefaultResolved,
    }).catch(() => {});
    if (result.fallbackStage === "default-device" && result.selectedDeviceConfigured) {
      const notice = "Your selected microphone is unavailable. VOCO is using the system default microphone for this recording.";
      useStore.getState().setCaptureNotice(notice);
      void showNotification("Microphone changed", notice).catch(() => {});
    } else {
      useStore.getState().setCaptureNotice(null);
    }
    return result.stream;
  }, []);

  const primeRecordingStream = useCallback(async () => {
    if (captureSelectionRef.current?.().backend === "native") return;
    if (streamRef.current || primedStreamRef.current || primedStreamPromiseRef.current) {
      return;
    }

    const deviceId = useStore.getState().selectedDeviceId;
    const lifecycleEpoch = lifecycleEpochRef.current;
    primedDeviceIdRef.current = deviceId;
    const promise = openTracedMicrophoneStream(deviceId)
      .then((stream) => {
        if (disposedRef.current || lifecycleEpochRef.current !== lifecycleEpoch || useStore.getState().selectedDeviceId !== deviceId) {
          stopMicrophoneStream(stream);
          throw new Error("Primed microphone selection is no longer current.");
        }
        primedStreamRef.current = stream;
        setMicrophoneReadyState(true);
        expirePrimedStream(stream, primedStreamRef, () => sessionRef.current.phase);
        return stream;
      })
      .finally(() => {
        if (primedStreamPromiseRef.current === promise) primedStreamPromiseRef.current = null;
      });

    primedStreamPromiseRef.current = promise;
    await promise.catch(() => {});
  }, [openTracedMicrophoneStream, setMicrophoneReadyState]);

  const updateAudioLevel = useCallback(
    (...rawLevels: number[]) => {
      for (const rawLevel of rawLevels) {
        const clamped = Math.min(1, Math.max(0, rawLevel));
        const previous = smoothedAudioLevelRef.current;
        const blend =
          clamped >= previous ? AUDIO_LEVEL_ATTACK : AUDIO_LEVEL_RELEASE;
        const next = previous + (clamped - previous) * blend;
        smoothedAudioLevelRef.current = next < AUDIO_LEVEL_FLOOR ? 0 : next;
      }
      setAudioLevel(smoothedAudioLevelRef.current);
    },
    [setAudioLevel],
  );

  const resetAudioLevel = useCallback(() => {
    smoothedAudioLevelRef.current = 0;
    setAudioLevel(0);
  }, [setAudioLevel]);

  function recordingSampleRate(): number {
    return retainedSampleRate(captureDescriptorRef.current, audioBufferRef.current.sampleCount);
  }

  function clearCapturedAudio(): void {
    clearAudioCaptureBuffer(audioBufferRef.current);
  }

  function traceDesktopPasteMetrics(result: Awaited<ReturnType<typeof pasteDesktopText>>) {
    const metrics = result.pasteMetrics;
    if (!metrics) return;
    for (const [name, durationMs] of [
      ["dictation_desktop_paste_preflight_completed", metrics.preflightMs],
      ["dictation_desktop_modifier_wait_completed", metrics.modifierWaitMs],
      ["dictation_desktop_clipboard_write_completed", metrics.clipboardMs],
      ["dictation_desktop_keyboard_dispatch_completed", metrics.keyboardMs],
    ] as const) traceDictationEvent(name, { durationMs }).catch(() => {});
  }

  const recordingRef = useRef<ReturnType<typeof createDictationRecording> | null>(null);
  const desktopCaptureRef = useRef<ReturnType<typeof createDesktopCaptureTail> | null>(null);
  if (desktopCaptureRef.current === null) {
    desktopCaptureRef.current = createDesktopCaptureTail({
      audioBufferRef,
      dictationStreamRef,
      desktopStreamedSampleCountRef,
      isRecording: () => sessionRef.current.phase === "recording",
      captureHealthRef,
      nativeCaptureRef,
      cancelledRef,
      keepsWholeRecording: () => debugNativeCaptureEnabledRef.current,
      recordingSampleRate,
      stopAtLimit: () => { void recordingRef.current?.stopAtLimit(); },
      persistNativeRetainedSource,
      flushCaptureSamples,
      disconnectAudioGraph,
      traceDictationEvent,
    });
  }
  const desktopCapture = desktopCaptureRef.current;

  function enqueueDesktopPhrase(end: number) {
    desktopCapture.enqueueDesktopPhrase(end);
  }

  function appendRecordingSamples(samples: Float32Array): number {
    return desktopCapture.appendRecordingSamples(samples);
  }

  const connectSilentSink = useCallback(
    (audioContext: AudioContext, sourceNode: AudioNode) => {
      const silentSink = audioContext.createGain();
      silentSink.gain.value = 0;
      sourceNode.connect(silentSink);
      silentSink.connect(audioContext.destination);
      silentSinkRef.current = silentSink;
    },
    [],
  );

  const connectWorklet = async (
    audioContext: AudioContext,
    source: MediaStreamAudioSourceNode,
  ): Promise<boolean> => {
    let worklet: AudioWorkletNode | null = null;
    const sourceSessionId = sessionRef.current.sessionId;
    try {
      await ensureWorkletModuleLoaded(audioContext);
      if (!isCurrentSession(sourceSessionId)) return false;
      const createdWorklet = new AudioWorkletNode(
        audioContext,
        "audio-capture-processor",
      );
      worklet = createdWorklet;
      let inputInterrupted = false;
      const interruptInput = () => {
        if (inputInterrupted) return;
        inputInterrupted = true;
        traceDictationEvent("dictation_capture_input_gap").catch(() => {});
        useStore.getState().setCaptureNotice(CAPTURE_INPUT_INTERRUPTED);
        void cancelRecording(CAPTURE_INPUT_INTERRUPTED);
      };
      createdWorklet.port.onmessage = (e) => {
        // Ignore audio from a replaced node or an earlier recording.
        if (workletRef.current !== createdWorklet || sessionRef.current.sessionId !== sourceSessionId) return;
        if (e.data.type === "samples") {
          // The meter reads these batches too, so every capture path shares audioLevel.ts.
          const samples = e.data.data as Float32Array;
          appendRecordingSamples(samples);
          updateAudioLevel(calculateVisualAudioLevelFromSamples(samples));
        } else if (e.data.type === "capture-interrupted") {
          // The producer reports the gap before its buffered prefix. Invalidate
          // automatic output before accepting those final received samples.
          interruptInput();
        } else if (e.data.type === "flushed") {
          if (e.data.complete === true && !inputInterrupted) {
            workletFlushRef.current?.acknowledge();
          } else if (e.data.complete === false || inputInterrupted) {
            interruptInput();
            workletFlushRef.current?.cancel(CAPTURE_INPUT_INTERRUPTED);
          } else {
            workletFlushRef.current?.cancel();
          }
        }
      };
      workletRef.current = createdWorklet;
      source.connect(createdWorklet);
      connectSilentSink(audioContext, createdWorklet);
      return true;
    } catch {
      if (worklet) {
        if (workletRef.current === worklet) {
          workletRef.current = null;
        }
        worklet.port.onmessage = null;
        worklet.port.close();
        worklet.disconnect();
        try {
          source.disconnect(worklet);
        } catch {
          // The source may not have connected before initialization failed.
        }
      }
      return false;
    }
  };

  const connectScriptProcessor = (
    audioContext: AudioContext,
    source: MediaStreamAudioSourceNode,
  ) => {
    const processor = audioContext.createScriptProcessor(4096, 1, 1);
    const sourceSessionId = sessionRef.current.sessionId;
    processor.onaudioprocess = (e) => {
      // Ignore audio from a replaced node or an earlier recording.
      if (processorRef.current !== processor || sessionRef.current.sessionId !== sourceSessionId) return;
      const input = e.inputBuffer.getChannelData(0);
      appendRecordingSamples(new Float32Array(input));
      updateAudioLevel(calculateVisualAudioLevelFromSamples(input));
    };
    processorRef.current = processor;
    source.connect(processor);
    connectSilentSink(audioContext, processor);
  };

  async function flushCaptureSamples() {
    const worklet = workletRef.current;
    if (!worklet) {
      // ScriptProcessor has no input flush acknowledgment. Waiting for callbacks
      // cannot prove completeness: delayed dispatch can overwrite queued buffers.
      if (processorRef.current) throw new AudioCaptureFlushError();
      return;
    }

    const flush = createAudioCaptureFlush();
    workletFlushRef.current = flush;
    try {
      try {
        worklet.port.postMessage({ type: "flush" });
      } catch {
        flush.cancel();
      }
      await flush.completion;
    } finally {
      if (workletFlushRef.current === flush) workletFlushRef.current = null;
    }
  }

  function persistNativeRetainedSource(native: NativeCaptureSession, outcome: NativeCaptureTerminalOutcome) {
    if (!debugNativeCaptureEnabledRef.current ||
        !isCurrentSession(native.identity.sessionId) ||
        captureDescriptorRef.current?.generation !== native.identity.generation) return;
    debugNativeCaptureEnabledRef.current = false;
    try {
      const samples = collectAudioSamplesRange(audioBufferRef.current, 0, audioBufferRef.current.sampleCount);
      const packet = encodeNativeRetainedSource(samples, native.identity, native.descriptor, outcome);
      void saveDebugNativeRetainedSource(packet).then(path => {
        if (path) console.info(`Native retained-source evidence saved: ${path}`);
      }).catch(error => console.warn("Native retained-source evidence was not saved:", error));
    } catch (error) {
      console.warn("Native retained-source evidence could not be captured:", error);
    }
  }

  async function teardownAudioGraph() {
    return desktopCapture.teardownAudioGraph();
  }

  function disconnectAudioGraph() {
    const worklet = workletRef.current;
    const processor = processorRef.current;
    const sink = silentSinkRef.current;
    const source = sourceRef.current;
    const stream = streamRef.current;
    workletRef.current = null;
    processorRef.current = null;
    silentSinkRef.current = null;
    sourceRef.current = null;
    streamRef.current = null;
    if (worklet) {
      worklet.port.onmessage = null;
      try { worklet.port.close(); } catch { /* The browser may already have closed the port. */ }
    }
    if (processor) processor.onaudioprocess = null;
    for (const node of [worklet, processor, sink, source]) {
      try { node?.disconnect(); } catch { /* Continue releasing the rest of the capture graph. */ }
    }
    stopMicrophoneStream(stream);
  }

  if (recordingRef.current === null) {
    recordingRef.current = createDictationRecording({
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
      setCursorDelivery: setCursorDeliveryState,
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
      performanceLogMayBeOn: () => diagnosticLoggingRef.current.performance,
      debugNativeCaptureEnabled,
      beginNativeCapture,
      releaseBrowserRecording,
      recordingAccess,
      speechProcessorProblem,
    });
  }
  const recording = recordingRef.current;
  const startRecording = recording.startRecording.bind(recording);
  const stopRecording = recording.stopRecording.bind(recording);
  const cancelRecording = recording.cancelRecording.bind(recording);
  function finalizeIdleState() {
    recording.finalizeIdleState();
  }
  function releaseRecordingOrigin(triggerId = activeTriggerIdRef.current) {
    recording.releaseRecordingOrigin(triggerId);
  }
  function isCurrentSession(sessionId: number): boolean {
    return recording.isCurrentSession(sessionId);
  }

  // Start publishes "starting" only after its checks; until then only the
  // session knows a dictation began, or that one waits for the last to end.
  const dictationInProgress = useCallback(() => {
    const { phase, queuedAction } = sessionRef.current;
    return (phase !== "idle" && phase !== "error") || queuedAction === "start";
  }, []);

  /** Whether a press asked for the next dictation while the last one stopped,
   * and that one is over now. The caller starts it, once for each press. */
  const takeQueuedStart = useCallback(() => {
    const queued = consumeQueuedStart(sessionRef.current);
    sessionRef.current = queued.state;
    return queued.shouldStart;
  }, []);

  /** Whether this press was the Stop of a dictation that VOCO ends, or has just
   * ended, by itself. The caller then starts nothing, and says so. */
  const takeLateStop = useCallback(() => {
    const late = consumeLateStop(sessionRef.current);
    sessionRef.current = late.state;
    return late.wasStop;
  }, []);

  function discardRecovery() {
    if (dictationInProgress()) return;
    const native = nativeCaptureRef.current;
    nativeCaptureRef.current = null;
    void native?.cancel().catch(() => {});
    clearCapturedAudio();
    useStore.getState().setRecovery(null);
    useStore.getState().setCaptureNotice(null);
    clearTranscript();
    cancelledRef.current = null;
    finalizeIdleState();
  }

  useEffect(() => {
    disposedRef.current = false;
    lifecycleEpochRef.current += 1;
    void getDiagnosticLogging().then((logging) => {
      if (typeof logging?.trace === "boolean" && typeof logging.performance === "boolean") {
        diagnosticLoggingRef.current = logging;
      }
    }).catch(() => {});
    return () => {
      recordingRef.current?.dispose();
    };
  }, []);

  const toggle = useCallback((triggerId?: string, action?: DictationTriggerAction, expectedSessionId?: number, detail = STOPPED_AT_LOCK) => {
    if (expectedSessionId !== undefined && expectedSessionId !== sessionRef.current.sessionId) return false;
    const endedForLock = triggerId === "session:locked" && recording.noteScreenLock();
    if (!admitsDictationTrigger(sessionRef.current.phase, activeTriggerIdRef.current, triggerId, action)) {
      void traceDictationEvent(action === "start" ? "dictation_trigger_start_rejected" : "dictation_trigger_stop_rejected").catch(() => {});
      if (action === "start" && triggerId !== activeTriggerIdRef.current) releaseRecordingOrigin(triggerId);
      // The screen lock, or a Stop from VOCO's own menus: nothing may start after it.
      if (action === "stop" && !isBrowserTrigger(triggerId)) sessionRef.current = dropQueuedStart(sessionRef.current);
      return endedForLock;
    }
    // The screen locked while a start was in flight. Nothing may record behind
    // the lock, so that start is cancelled where it stands, before its typing
    // session and its microphone if they aren't open yet. A Stop from the
    // person is queued instead, and runs once the recording is live.
    if (triggerId === "session:locked" && sessionRef.current.phase === "starting") {
      void traceDictationEvent("dictation_trigger_stop_admitted").catch(() => {});
      void cancelRecording(detail);
      return true;
    }
    // Admission is authorization/phase validation, not proof capture or teardown completed.
    void traceDictationEvent(action === "start" ? "dictation_trigger_start_admitted" : action === "stop" ? "dictation_trigger_stop_admitted" : "dictation_trigger_toggle_admitted").catch(() => {});
    const toggleRequest = requestSessionToggle(sessionRef.current, action === "stop");
    sessionRef.current = toggleRequest.state;

    switch (toggleRequest.action) {
      case "start":
        void startRecording(triggerId);
        return sessionRef.current.phase === "starting";
      case "stop":
        void stopRecording();
        return true;
      case "none":
        return false;
    }
  }, []);

  const finishOnboardingTest = useCallback(async () => {
    // After the voice test, setup's Say it checks or a dictation from the
    // shortcut may have recorded since; the test's result stands once they have
    // finished, whatever they heard.
    if (useStore.getState().dictationPurpose !== "onboarding") {
      return !isDictationActive(useStore.getState().status) && useStore.getState().onboardingTestPassed;
    }
    if (sessionRef.current.phase === "recording") {
      sessionRef.current = requestSessionToggle(sessionRef.current).state;
      await stopRecording();
    }
    return useStore.getState().status === "idle" && useStore.getState().onboardingTestPassed;
  }, []);

  /** Says something about this dictation that the popover keeps where the
   * desktop shows no notifications. */
  const say = useCallback((title: string, body: string) => recordingRef.current?.say(title, body), []);

  const onHotkeyPressed = useCallback(() => {
    if (initialHotkeyPressLoggedRef.current) {
      return;
    }

    initialHotkeyPressLoggedRef.current = true;
    firstHotkeyPressMsRef.current = performance.now();
    console.info("Hotkey pressed: initial trigger.");
  }, []);

  return {
    dictationSessionId: sessionRef.current.sessionId,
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
  };
}
