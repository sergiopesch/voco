"""TEST ONLY: the stress conditions of the December benchmark, from fixed seeds.

Every condition is a function of one utterance's audio (16 kHz mono float32)
and its position in the corpus, so a rerun gives the same samples. Nothing here
is a recording of a room, a microphone or a background: it is synthetic.
"""
import hashlib
import subprocess

import numpy as np

RATE = 16000


def generator(*parts):
    digest = hashlib.sha256(":".join(str(part) for part in parts).encode()).digest()
    return np.random.default_rng(int.from_bytes(digest[:8], "little"))


def rms(audio):
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64)))) or 1e-12


def pink(count, rng):
    spectrum = np.fft.rfft(rng.standard_normal(count))
    frequency = np.fft.rfftfreq(count, 1 / RATE)
    frequency[0] = frequency[1]
    noise = np.fft.irfft(spectrum / np.sqrt(frequency), count)
    return noise / rms(noise)


def at_snr(audio, noise, snr_db):
    """SNR against the utterance's overall RMS, pauses included."""
    return (audio + noise * (rms(audio) / (rms(noise) * 10 ** (snr_db / 20)))).astype(np.float32)


def babble(index, count, load, total):
    """Six other corpus utterances, fixed by position, tiled to the length and summed."""
    mixed = np.zeros(count, dtype=np.float64)
    for k in range(1, 7):
        other = load((index + 37 * k + 1) % total)
        mixed += np.resize(other, count)
    return mixed / rms(mixed)


def sox(audio, *effect, rate_out=RATE):
    done = subprocess.run(["sox", "-t", "f32", "-r", str(RATE), "-c", "1", "-", "-t", "f32", "-r", str(rate_out), "-",
                           *effect], input=np.ascontiguousarray(audio, dtype="<f4").tobytes(),
                          capture_output=True, check=True)
    return np.frombuffer(done.stdout, dtype="<f4").copy()


def reverberate(audio, rt60):
    """A synthetic room: a direct path, then exponentially decaying noise that
    falls 60 dB in `rt60` seconds, 3 dB below the direct path in energy."""
    rng = generator("reverb", rt60)
    count = int(rt60 * RATE)
    tail = rng.standard_normal(count) * np.exp(-6.908 * np.arange(count) / count)
    tail *= np.sqrt(10 ** (-3 / 10) / np.sum(tail ** 2))
    response = np.concatenate([[1.0], np.zeros(31), tail])  # the tail starts 2 ms after the direct path
    size = 1 << int(np.ceil(np.log2(len(audio) + len(response))))
    wet = np.fft.irfft(np.fft.rfft(audio, size) * np.fft.rfft(response, size), size)[:len(audio) + len(response) - 1]
    return (wet * (rms(audio) / rms(wet))).astype(np.float32)


def apply(condition, audio, entry_id, index, load, total):
    """(audio, sample rate, time scale) for a named condition; '' is the clean audio."""
    kind, _, value = condition.partition("=")
    if not condition:
        return audio, RATE, 1.0
    if kind == "pink":
        return at_snr(audio, pink(len(audio), generator("pink", entry_id)), float(value)), RATE, 1.0
    if kind == "babble":
        return at_snr(audio, babble(index, len(audio), load, total), float(value)), RATE, 1.0
    if kind == "gain":
        return (audio * 10 ** (float(value) / 20)).astype(np.float32), RATE, 1.0
    if kind == "clip":
        return np.clip(audio * 10 ** (float(value) / 20), -1.0, 1.0).astype(np.float32), RATE, 1.0
    if kind == "tempo":
        return sox(audio, "tempo", "-s", value), RATE, 1 / float(value)
    if kind == "reverb":
        return reverberate(audio, float(value)), RATE, 1.0
    if kind == "rate":
        return sox(audio, "rate", "-v", rate_out=int(value)), int(value), 1.0
    raise ValueError(f"unknown condition {condition}")


def nonspeech(seconds=60):
    """Clips with no speech in them: the right transcript of each is empty."""
    count = seconds * RATE
    clips = {"silence": np.zeros(count, dtype=np.float32)}
    for level in (-60, -40, -20):
        clips[f"pink{level}dBFS"] = (pink(count, generator("nonspeech", level)) * 10 ** (level / 20)).astype(np.float32)
    rng = generator("clicks")
    floor = pink(count, rng) * 10 ** (-60 / 20)
    burst = rng.standard_normal(80) * np.exp(-np.arange(80) / 16) * 10 ** (-20 / 20)  # 5 ms
    for start in np.sort(rng.integers(0, count - 80, size=4 * seconds)):
        floor[start:start + 80] += burst
    clips["keyclicks"] = floor.astype(np.float32)
    return clips
