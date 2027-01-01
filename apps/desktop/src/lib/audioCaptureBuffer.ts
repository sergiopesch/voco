export interface AudioCaptureBuffer {
  chunks: Float32Array[];
  chunkStartSamples: number[];
  /** Every sample of the recording, kept or released. */
  sampleCount: number;
  onlySilence: boolean;
}

export function createAudioCaptureBuffer(): AudioCaptureBuffer {
  return {
    chunks: [],
    chunkStartSamples: [],
    sampleCount: 0,
    onlySilence: true,
  };
}

export function clearAudioCaptureBuffer(buffer: AudioCaptureBuffer): void {
  buffer.chunks = [];
  buffer.chunkStartSamples = [];
  buffer.sampleCount = 0;
  buffer.onlySilence = true;
}

/** Whether every sample was exactly zero, as a muted microphone's are. One that
 * hears a room, however quiet, never keeps to zero. */
export function heldOnlySilence(buffer: AudioCaptureBuffer): boolean {
  return buffer.onlySilence;
}

/** Lets go of the samples before this one, a whole chunk at a time. */
export function releaseAudioSamplesBefore(buffer: AudioCaptureBuffer, sample: number): void {
  const released = findFirstChunkEndingAfter(buffer, sample);
  if (released === 0) return;
  buffer.chunks.splice(0, released);
  buffer.chunkStartSamples.splice(0, released);
}

export function appendAudioSamples(
  buffer: AudioCaptureBuffer,
  samples: Float32Array,
): void {
  if (samples.length === 0) {
    return;
  }

  buffer.chunkStartSamples.push(buffer.sampleCount);
  buffer.chunks.push(samples);
  buffer.sampleCount += samples.length;
  buffer.onlySilence &&= samples.every((sample) => sample === 0);
}

export function appendAudioSamplesUpTo(
  buffer: AudioCaptureBuffer,
  samples: Float32Array,
  maxSampleCount: number,
): { appendedSampleCount: number; reachedLimit: boolean } {
  const safeMaximum = Math.max(0, Math.floor(maxSampleCount));
  const remainingSamples = Math.max(0, safeMaximum - buffer.sampleCount);
  const appendSamples =
    samples.length <= remainingSamples
      ? samples
      : samples.subarray(0, remainingSamples);
  appendAudioSamples(buffer, appendSamples);
  return {
    appendedSampleCount: appendSamples.length,
    reachedLimit: buffer.sampleCount >= safeMaximum,
  };
}

export function collectAudioSamplesRange(
  buffer: AudioCaptureBuffer,
  startSample: number,
  maxSamples: number,
): Float32Array {
  const safeStart = Math.min(
    buffer.sampleCount,
    Math.max(0, Math.floor(startSample)),
  );
  const targetLength = Math.min(
    buffer.sampleCount - safeStart,
    Math.max(0, Math.floor(maxSamples)),
  );
  if (targetLength === 0) {
    return new Float32Array();
  }

  const result = new Float32Array(targetLength);
  const rangeEnd = safeStart + targetLength;
  let chunkIndex = findFirstChunkEndingAfter(buffer, safeStart);
  let targetOffset = 0;

  for (; chunkIndex < buffer.chunks.length; chunkIndex += 1) {
    const chunk = buffer.chunks[chunkIndex];
    if (!chunk) {
      continue;
    }
    const chunkStart = buffer.chunkStartSamples[chunkIndex] ?? 0;
    const chunkEnd = chunkStart + chunk.length;
    if (chunkStart >= rangeEnd) {
      break;
    }

    const copyStart = Math.max(safeStart, chunkStart);
    const copyEnd = Math.min(rangeEnd, chunkEnd);
    result.set(
      chunk.subarray(copyStart - chunkStart, copyEnd - chunkStart),
      targetOffset,
    );
    targetOffset += copyEnd - copyStart;
  }

  return result;
}

function findFirstChunkEndingAfter(
  buffer: AudioCaptureBuffer,
  sample: number,
): number {
  let low = 0;
  let high = buffer.chunks.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    const chunk = buffer.chunks[middle];
    const chunkStart = buffer.chunkStartSamples[middle] ?? 0;
    if (chunk && chunkStart + chunk.length <= sample) {
      low = middle + 1;
    } else {
      high = middle;
    }
  }
  return low;
}
