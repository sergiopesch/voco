import { MAX_RECORDING_SECONDS } from "@/lib/dictationRecovery";

/** Capture liveness is independent of signal loudness: silence is valid audio. */
export interface CaptureHealthOptions {
  stream: Pick<MediaStream, "getAudioTracks">;
  onInterrupted: (reason: string) => void;
  onDurationLimit: () => void;
  now?: () => number;
  maximumDurationMs?: number;
  sampleTimeoutMs?: number;
  muteTimeoutMs?: number;
}

export function monitorCaptureHealth({
  stream,
  onInterrupted,
  onDurationLimit,
  now = () => performance.now(),
  maximumDurationMs = MAX_RECORDING_SECONDS * 1000,
  sampleTimeoutMs = 5_000,
  muteTimeoutMs = 3_000,
}: CaptureHealthOptions): { samplesReceived: () => void; dispose: () => void } {
  const startedAt = now();
  let lastSampleAt = startedAt;
  let disposed = false;
  const tracks = stream.getAudioTracks();
  const mutedSince = new Map<MediaStreamTrack, number>();
  const listeners: Array<() => void> = [];
  let timer: ReturnType<typeof setInterval> | null = null;

  function dispose() {
    if (disposed) return;
    disposed = true;
    if (timer !== null) clearInterval(timer);
    for (const remove of listeners) remove();
    mutedSince.clear();
  }

  function interrupt(reason: string) {
    if (disposed) return;
    dispose();
    onInterrupted(reason);
  }

  for (const track of tracks) {
    if (track.muted) mutedSince.set(track, startedAt);
    const ended = () => interrupt("The microphone was disconnected or stopped working. Check its connection, then try again.");
    const mute = () => mutedSince.set(track, now());
    const unmute = () => mutedSince.delete(track);
    track.addEventListener("ended", ended);
    track.addEventListener("mute", mute);
    track.addEventListener("unmute", unmute);
    listeners.push(() => {
      track.removeEventListener("ended", ended);
      track.removeEventListener("mute", mute);
      track.removeEventListener("unmute", unmute);
    });
  }

  timer = setInterval(() => {
    if (disposed) return;
    const current = now();
    if (tracks.length === 0 || tracks.some((track) => track.readyState === "ended")) {
      interrupt("The microphone was disconnected or stopped working. Check its connection, then try again.");
    } else if ([...mutedSince.values()].some((since) => current - since >= muteTimeoutMs)) {
      interrupt("Your system has muted the microphone. Check your sound settings, then try again.");
    } else if (current - lastSampleAt >= sampleTimeoutMs) {
      interrupt("The microphone sent no audio. Check its connection and your sound settings, then try again.");
    } else if (current - startedAt >= maximumDurationMs) {
      dispose();
      onDurationLimit();
    }
  }, 250);

  return {
    samplesReceived() { if (!disposed) lastSampleAt = now(); },
    dispose,
  };
}
