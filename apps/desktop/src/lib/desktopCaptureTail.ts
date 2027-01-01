import {
  appendAudioSamplesUpTo,
  collectAudioSamplesRange,
  releaseAudioSamplesBefore,
  type AudioCaptureBuffer,
} from "@/lib/audioCaptureBuffer";
import { captureSampleLimit, MAX_RECORDING_SECONDS } from "@/lib/dictationRecovery";
import { AudioCaptureFlushError } from "@/lib/audioCaptureFlush";
import type { NativeCaptureSession } from "@/lib/nativeCapture";
import type { NativeCaptureTerminalOutcome } from "@/lib/nativeCaptureAudit";

export type Ref<T> = { current: T };

export interface DictationStreamInput {
  pushAudio(samples: Float32Array, sampleRate: number): void;
  enqueue(): void;
}

export interface DesktopCaptureTailEnv {
  audioBufferRef: Ref<AudioCaptureBuffer>;
  dictationStreamRef: Ref<DictationStreamInput | null>;
  desktopStreamedSampleCountRef: Ref<number>;
  isRecording: () => boolean;
  captureHealthRef: Ref<{ samplesReceived(): void; dispose(): void } | null>;
  nativeCaptureRef: Ref<NativeCaptureSession | null>;
  cancelledRef: Ref<string | null>;
  /** The capture audit compares the whole recording at the end. */
  keepsWholeRecording: () => boolean;
  recordingSampleRate: () => number;
  stopAtLimit: () => void;
  persistNativeRetainedSource: (
    native: NativeCaptureSession,
    outcome: NativeCaptureTerminalOutcome,
  ) => void;
  flushCaptureSamples: () => Promise<void>;
  disconnectAudioGraph: () => void;
  traceDictationEvent: (
    event: string,
    fields?: { durationMs?: number },
  ) => Promise<void>;
  maxAudioSeconds?: number;
  collectAudioSamplesRange?: typeof collectAudioSamplesRange;
}

/**
 * Append-only capture accounting and Stop-tail forwarding.
 * Live samples go to the queue during recording; Stop forwards only the
 * retained tail that live delivery has not already offered.
 */
export function createDesktopCaptureTail(env: DesktopCaptureTailEnv) {
  const maxAudioSeconds = env.maxAudioSeconds ?? MAX_RECORDING_SECONDS;
  const collectRange = env.collectAudioSamplesRange ?? collectAudioSamplesRange;

  function enqueueDesktopPhrase(end: number) {
    const queue = env.dictationStreamRef.current;
    if (!queue) return;
    const start = env.desktopStreamedSampleCountRef.current;
    // Stop drains capture after the recording phase has ended. Forward only the
    // retained tail that live delivery has not already offered to the recognizer.
    if (end > start) {
      queue.pushAudio(
        collectRange(env.audioBufferRef.current, start, end - start),
        env.recordingSampleRate(),
      );
      env.desktopStreamedSampleCountRef.current = end;
    }
    queue.enqueue();
    env.traceDictationEvent("dictation_desktop_phrase_queued", {
      durationMs: Math.round((end - start) / env.recordingSampleRate() * 1000),
    }).catch(() => {});
  }

  function appendRecordingSamples(samples: Float32Array): number {
    const sampleRate = env.recordingSampleRate();
    env.captureHealthRef.current?.samplesReceived();
    const maxSamples = captureSampleLimit(sampleRate, maxAudioSeconds);
    const appendResult = appendAudioSamplesUpTo(
      env.audioBufferRef.current,
      samples,
      maxSamples,
    );
    // The production worker owns streaming boundaries. Live samples reach the
    // queue only while recording; Stop forwards its drained tail at finalization.
    const queue = env.dictationStreamRef.current;
    if (queue && env.isRecording()) {
      const accepted = samples.subarray(0, appendResult.appendedSampleCount);
      queue.pushAudio(accepted, sampleRate);
      env.desktopStreamedSampleCountRef.current += accepted.length;
      // Nothing reads what the queue has: ten minutes of it took 100 MB.
      if (!env.keepsWholeRecording())
        releaseAudioSamplesBefore(env.audioBufferRef.current, env.desktopStreamedSampleCountRef.current);
    }

    if (env.isRecording() && appendResult.reachedLimit) {
      env.traceDictationEvent("dictation_recording_limit_reached", {
        durationMs: maxAudioSeconds * 1000,
      }).catch(() => {});
      env.stopAtLimit();
    }
    return appendResult.appendedSampleCount;
  }

  async function teardownAudioGraph() {
    const rate = env.recordingSampleRate();
    const native = env.nativeCaptureRef.current;
    if (native) {
      try { await native.stopAndDrain(); }
      catch {
        env.persistNativeRetainedSource(native, "interrupted");
        throw new AudioCaptureFlushError();
      }
      env.persistNativeRetainedSource(native, env.cancelledRef.current ? "cancelled" : "healthy-stop");
      return rate;
    }
    env.captureHealthRef.current?.dispose();
    env.captureHealthRef.current = null;
    try {
      await env.flushCaptureSamples();
    } finally {
      env.disconnectAudioGraph();
    }
    return rate;
  }

  return { enqueueDesktopPhrase, appendRecordingSamples, teardownAudioGraph };
}
