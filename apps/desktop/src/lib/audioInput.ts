import { defaultMicrophoneLabel, recordingAccess } from "@/lib/tauri";

const LABEL_PREFIX = "label:";

export type AudioInputFallbackStage =
  | "none"
  | "minimal-constraints"
  | "default-device";

export interface OpenMicrophoneStreamResult {
  fallbackStage: AudioInputFallbackStage;
  selectedDeviceConfigured: boolean;
  /** No microphone was chosen, and the system's default one was opened by its label. */
  systemDefaultResolved: boolean;
  stream: MediaStream;
}

/** How old a microphone stream is before VOCO stops it. A stop at the moment
 * of the start can hang WebKit for good. GStreamer's base source leaves the
 * end of a flush to its streaming thread, which carries it out when it next
 * reads (`pending_unlock_stop` in gstbasesrc.c), with no lock against a new
 * flush in between. A stop that lands there sets the PipeWire source flushing,
 * the streaming thread then clears it, and waits for a buffer its stopped
 * stream never gives, while WebKit's main thread waits for that thread. The
 * window answers nothing from then on, and one microphone stream stays open.
 * The streaming thread clears that flush within a moment of the start, so a
 * stream this old is past it. */
export const MICROPHONE_STOP_MIN_AGE_MS = 250;

const streamStartedAt = new WeakMap<MediaStream, number>();

/** Every microphone request, so each stream's start is known. */
async function requestMicrophone(audio: MediaTrackConstraints | true): Promise<MediaStream> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio });
  streamStartedAt.set(stream, performance.now());
  return stream;
}

/** The only way VOCO stops a microphone stream: at once when the stream is
 * `MICROPHONE_STOP_MIN_AGE_MS` old, and otherwise when it is. The caller is
 * done with the stream either way. */
export function stopMicrophoneStream(stream: MediaStream | null | undefined): void {
  if (!stream) return;
  const stop = () => stream.getTracks().forEach((track) => track.stop());
  const startedAt = streamStartedAt.get(stream);
  const wait = startedAt === undefined ? 0 : MICROPHONE_STOP_MIN_AGE_MS - (performance.now() - startedAt);
  if (wait > 0) {
    setTimeout(stop, wait);
  } else {
    stop();
  }
}

interface AudioInputDeviceCandidate {
  deviceId: string;
  kind: MediaDeviceKind;
  label: string;
}

export function chooseAudioInputDeviceId(
  preferredDeviceId: string | null,
  devices: AudioInputDeviceCandidate[],
): string | null {
  if (!preferredDeviceId) {
    return null;
  }

  const audioInputs = devices.filter((device) => device.kind === "audioinput");
  const exactDevice = audioInputs.find((device) => device.deviceId === preferredDeviceId);
  if (exactDevice) {
    return exactDevice.deviceId;
  }

  const labelPreference = preferredDeviceId.startsWith(LABEL_PREFIX)
    ? preferredDeviceId.slice(LABEL_PREFIX.length).trim()
    : preferredDeviceId.trim();
  if (!labelPreference) {
    return preferredDeviceId;
  }

  const normalizedLabelPreference = labelPreference.toLocaleLowerCase();
  const exactLabel = audioInputs.find(
    (device) => device.label.toLocaleLowerCase() === normalizedLabelPreference,
  );
  if (exactLabel) {
    return exactLabel.deviceId;
  }

  const partialLabel = audioInputs.find((device) =>
    device.label.toLocaleLowerCase().includes(normalizedLabelPreference),
  );
  if (partialLabel) {
    return partialLabel.deviceId;
  }

  return preferredDeviceId;
}

async function resolvePreferredAudioInputDeviceId(
  preferredDeviceId: string | null,
): Promise<string | null> {
  if (!preferredDeviceId) {
    return null;
  }

  const devices = await navigator.mediaDevices.enumerateDevices().catch(() => []);
  let resolvedDeviceId = chooseAudioInputDeviceId(preferredDeviceId, devices);
  if (
    resolvedDeviceId !== preferredDeviceId ||
    !preferredDeviceId.startsWith(LABEL_PREFIX) ||
    devices.some((device) => device.kind === "audioinput" && device.label)
  ) {
    return resolvedDeviceId;
  }

  stopMicrophoneStream(await requestMicrophone(buildMinimalAudioConstraints(null)).catch(() => null));

  const refreshedDevices = await navigator.mediaDevices.enumerateDevices().catch(() => []);
  resolvedDeviceId = chooseAudioInputDeviceId(preferredDeviceId, refreshedDevices);
  return resolvedDeviceId;
}

/** The listed microphone whose label is the system default's, compared
 * without case. Null when the list has none: WebKit then chooses. */
export function chooseDefaultAudioInputDeviceId(
  defaultLabel: string,
  devices: AudioInputDeviceCandidate[],
): string | null {
  const wanted = defaultLabel.trim().toLocaleLowerCase();
  if (!wanted) {
    return null;
  }
  return devices.find(
    (device) => device.kind === "audioinput" && device.label.trim().toLocaleLowerCase() === wanted,
  )?.deviceId ?? null;
}

/** With no microphone chosen, the system's default one. Left to itself, WebKit
 * opens the first device it lists, whichever the system's default is. Null
 * when VOCO can't learn the default or WebKit doesn't list it. */
async function resolveDefaultAudioInputDeviceId(): Promise<string | null> {
  const defaultLabel = await defaultMicrophoneLabel().catch(() => null);
  if (!defaultLabel) {
    return null;
  }
  let devices = await navigator.mediaDevices.enumerateDevices().catch(() => []);
  if (!devices.some((device) => device.kind === "audioinput" && device.label)) {
    // WebKit names its devices only once a microphone has been opened: the one
    // it chooses, asked for the rate like every other, and closed when it is
    // old enough to stop.
    stopMicrophoneStream(await requestMicrophone(buildMinimalAudioConstraints(null)).catch(() => null));
    devices = await navigator.mediaDevices.enumerateDevices().catch(() => []);
  }
  return chooseDefaultAudioInputDeviceId(defaultLabel, devices);
}

/** The rate every microphone stream asks for. Asked for none, WebKit names none
 * to its capture source, and the PipeWire source of PipeWire 1.4, which
 * Debian 13 ships, then settles on 1 Hz: a stream that opens and carries
 * silence. 44.1 kHz is the rate WebKit's audio graph runs at, and the one its
 * Pulse source gives unasked. Only ever `ideal`, which can't fail a request. */
const CAPTURE_SAMPLE_RATE: ConstrainULong = { ideal: 44100 };

export function buildAudioConstraints(deviceId: string | null): MediaTrackConstraints {
  return {
    deviceId: deviceId ? { exact: deviceId } : undefined,
    sampleRate: CAPTURE_SAMPLE_RATE,
    channelCount: { ideal: 1 },
    echoCancellation: { ideal: false },
    noiseSuppression: { ideal: false },
    autoGainControl: { ideal: false },
  };
}

function buildMinimalAudioConstraints(deviceId: string | null): MediaTrackConstraints {
  return {
    deviceId: deviceId ? { exact: deviceId } : undefined,
    sampleRate: CAPTURE_SAMPLE_RATE,
  };
}

function isConstraintFailure(error: unknown): boolean {
  const name =
    typeof error === "object" && error !== null && "name" in error
      ? String((error as { name?: unknown }).name)
      : "";
  return (
    name === "OverconstrainedError" ||
    name === "ConstraintNotSatisfiedError" ||
    name === "NotFoundError"
  );
}

/** VOCO's own refusal of the microphone, whose message says what to do instead. */
export class MicrophoneRefused extends Error {}

/** For the microphone test and the access retry. The snap opens no microphone
 * it can't use, or that no lock could close, and says what to do instead;
 * dictation checks the same itself. */
export async function openMicrophoneStream(deviceId: string | null): Promise<MediaStream> {
  const access = await recordingAccess().catch(() => null);
  if (access?.allowed === false) throw new MicrophoneRefused(access.detail ?? "Microphone access is blocked.");
  return openMicrophoneStreamWithDiagnostics(deviceId).then((result) => result.stream);
}

export async function openMicrophoneStreamWithDiagnostics(
  deviceId: string | null,
): Promise<OpenMicrophoneStreamResult> {
  const resolvedDeviceId = deviceId
    ? await resolvePreferredAudioInputDeviceId(deviceId)
    : await resolveDefaultAudioInputDeviceId();
  const selectedDeviceConfigured = Boolean(deviceId);
  const systemDefaultResolved = !deviceId && resolvedDeviceId !== null;
  try {
    const stream = await requestMicrophone(buildAudioConstraints(resolvedDeviceId));
    return { fallbackStage: "none", selectedDeviceConfigured, systemDefaultResolved, stream };
  } catch (error) {
    if (!isConstraintFailure(error)) {
      throw error;
    }
  }

  try {
    const stream = await requestMicrophone(buildMinimalAudioConstraints(resolvedDeviceId));
    return {
      fallbackStage: "minimal-constraints",
      selectedDeviceConfigured,
      systemDefaultResolved,
      stream,
    };
  } catch (error) {
    if (!isConstraintFailure(error)) {
      throw error;
    }
  }

  // Whichever microphone WebKit chooses, still with the rate where the asks
  // above named a microphone. The plainest ask of all is the last resort: it
  // is the one Debian 13 answers with silence.
  if (resolvedDeviceId) {
    try {
      const stream = await requestMicrophone(buildMinimalAudioConstraints(null));
      return {
        fallbackStage: "default-device",
        selectedDeviceConfigured,
        systemDefaultResolved: false,
        stream,
      };
    } catch (error) {
      if (!isConstraintFailure(error)) {
        throw error;
      }
    }
  }

  const stream = await requestMicrophone(true);
  return {
    fallbackStage: "default-device",
    selectedDeviceConfigured,
    systemDefaultResolved: false,
    stream,
  };
}

export async function probeMicrophoneAccess(deviceId: string | null): Promise<void> {
  stopMicrophoneStream(await openMicrophoneStream(deviceId));
}
