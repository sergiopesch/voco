import { describe, expect, it } from "vitest";
import {
  appendAudioSamples,
  appendAudioSamplesUpTo,
  clearAudioCaptureBuffer,
  collectAudioSamplesRange,
  createAudioCaptureBuffer,
  heldOnlySilence,
  releaseAudioSamplesBefore,
} from "@/lib/audioCaptureBuffer";

function values(samples: Float32Array): number[] {
  return Array.from(samples);
}

describe("audio capture buffer", () => {
  it("tracks appended sample count without storing empty chunks", () => {
    const buffer = createAudioCaptureBuffer();

    appendAudioSamples(buffer, new Float32Array());
    appendAudioSamples(buffer, new Float32Array([1, 2]));
    appendAudioSamples(buffer, new Float32Array([3]));

    expect(buffer.sampleCount).toBe(3);
    expect(buffer.chunks).toHaveLength(2);
    expect(buffer.chunkStartSamples).toEqual([0, 2]);
  });

  it("collects an anchored bounded range without dropping its oldest samples", () => {
    const buffer = createAudioCaptureBuffer();
    appendAudioSamples(buffer, new Float32Array([1, 2, 3]));
    appendAudioSamples(buffer, new Float32Array([4]));
    appendAudioSamples(buffer, new Float32Array([5, 6, 7, 8]));

    expect(values(collectAudioSamplesRange(buffer, 2, 4))).toEqual([3, 4, 5, 6]);
    expect(values(collectAudioSamplesRange(buffer, 6, 20))).toEqual([7, 8]);
    expect(values(collectAudioSamplesRange(buffer, -4, 2))).toEqual([1, 2]);
    expect(values(collectAudioSamplesRange(buffer, 20, 2))).toEqual([]);
  });

  it("retains a two-minute 48 kHz AudioWorklet session", () => {
    const sampleRate = 48_000;
    const totalSamples = sampleRate * 120;
    const workletBatchSize = 2_048;
    const buffer = createAudioCaptureBuffer();

    for (let offset = 0; offset < totalSamples; offset += workletBatchSize) {
      const chunk = new Float32Array(
        Math.min(workletBatchSize, totalSamples - offset),
      );
      if (offset === 0) {
        chunk[0] = 0.25;
      }
      if (offset + chunk.length === totalSamples) {
        chunk[chunk.length - 1] = -0.25;
      }
      appendAudioSamples(buffer, chunk);
    }

    expect(buffer.sampleCount).toBe(totalSamples);
    expect(collectAudioSamplesRange(buffer, 0, sampleRate * 20)).toHaveLength(
      sampleRate * 20,
    );

    const fullSession = collectAudioSamplesRange(buffer, 0, totalSamples);
    expect(fullSession).toHaveLength(totalSamples);
    expect(fullSession[0]).toBe(0.25);
    expect(fullSession[fullSession.length - 1]).toBe(-0.25);
  });

  it("clears without replacing the buffer object", () => {
    const buffer = createAudioCaptureBuffer();
    appendAudioSamples(buffer, new Float32Array([1, 2, 3]));

    clearAudioCaptureBuffer(buffer);

    expect(buffer.sampleCount).toBe(0);
    expect(buffer.chunks).toEqual([]);
    expect(buffer.chunkStartSamples).toEqual([]);
  });

  it("finds a late anchored range across many long-session chunks", () => {
    const buffer = createAudioCaptureBuffer();
    for (let index = 0; index < 20_000; index += 1) {
      appendAudioSamples(buffer, new Float32Array([index, index + 0.5]));
    }

    expect(values(collectAudioSamplesRange(buffer, 39_994, 6))).toEqual([
      19_997,
      19_997.5,
      19_998,
      19_998.5,
      19_999,
      19_999.5,
    ]);
  });

  it("keeps its count and what comes after a release, a whole chunk at a time", () => {
    const buffer = createAudioCaptureBuffer();
    for (const chunk of [[1, 2, 3], [4, 5], [6, 7, 8]]) appendAudioSamples(buffer, new Float32Array(chunk));
    releaseAudioSamplesBefore(buffer, 4);
    expect(buffer.chunks.map(values)).toEqual([[4, 5], [6, 7, 8]]);
    releaseAudioSamplesBefore(buffer, 5);
    expect(buffer.chunks.map(values)).toEqual([[6, 7, 8]]);
    expect(buffer.sampleCount).toBe(8);
    expect(values(collectAudioSamplesRange(buffer, 5, 20))).toEqual([6, 7, 8]);
    releaseAudioSamplesBefore(buffer, 8);
    appendAudioSamples(buffer, new Float32Array([9, 10]));
    expect(buffer.chunks).toHaveLength(1);
    expect(values(collectAudioSamplesRange(buffer, 9, 1))).toEqual([10]);
  });

  it("knows whether a recording was only silence after letting go of its sound", () => {
    const buffer = createAudioCaptureBuffer();
    appendAudioSamples(buffer, new Float32Array(4));
    releaseAudioSamplesBefore(buffer, 4);
    expect(heldOnlySilence(buffer)).toBe(true);
    appendAudioSamples(buffer, new Float32Array([0, 1e-9]));
    releaseAudioSamplesBefore(buffer, 6);
    appendAudioSamples(buffer, new Float32Array(4));
    expect(heldOnlySilence(buffer)).toBe(false);
    clearAudioCaptureBuffer(buffer);
    expect(heldOnlySilence(buffer)).toBe(true);
  });

  it("caps an append exactly at the session sample limit", () => {
    const buffer = createAudioCaptureBuffer();
    appendAudioSamples(buffer, new Float32Array([1, 2, 3]));

    expect(
      appendAudioSamplesUpTo(
        buffer,
        new Float32Array([4, 5, 6, 7]),
        5,
      ),
    ).toEqual({ appendedSampleCount: 2, reachedLimit: true });
    expect(values(collectAudioSamplesRange(buffer, 0, 10))).toEqual([1, 2, 3, 4, 5]);
  });
});
