"""Realistic phone-line conditions for the eval: background noise, a narrowband phone codec, and lost packets.

Applied to the caller's audio as it streams, in memory only: nothing is written anywhere. Every effect is
seeded, so a run can be repeated exactly. 16 kHz, 16-bit little-endian mono in and out.

  noise       white, traffic (rumbling low-frequency noise), hum (mains hum with hiss), or babble (other synthetic
              voices from the fixtures, mixed together, like a crowd or a TV)
  snr_db      speech-to-noise ratio, against the speech level of the call's own recordings (20 dB: a quiet room;
              10 dB: a street; 5 dB: a market or a bus)
  phone_line  the band of an ordinary phone call: low-pass filtered at 3.4 kHz, 8 kHz, G.711 mu-law
  loss        share of 20 ms packets lost (replaced by silence), as on a weak mobile signal

Uses audioop (in the standard library up to Python 3.12; this project pins 3.11).
"""
import math
import random
import warnings
from array import array
from dataclasses import dataclass
from pathlib import Path

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop

RATE = 16_000
WIDTH = 2
PACKET_BYTES = RATE * WIDTH // 50  # 20 ms
NOISES = ("none", "white", "traffic", "hum", "babble")
FULL_SCALE = 32767


@dataclass(frozen=True)
class Conditions:
    noise: str = "none"
    snr_db: float = 10.0
    phone_line: bool = False
    loss: float = 0.0

    def __post_init__(self) -> None:
        if self.noise not in NOISES:
            raise ValueError(f"unknown noise: {self.noise}")
        if not 0.0 <= self.loss < 1.0:
            raise ValueError("loss must be between 0 and 1")

    @property
    def clean(self) -> bool:
        return self.noise == "none" and not self.phone_line and self.loss == 0.0

    def label(self) -> str:
        parts = [] if self.noise == "none" else [f"{self.noise}@{self.snr_db:g}dB"]
        if self.phone_line:
            parts.append("phone-line")
        if self.loss:
            parts.append(f"loss{self.loss:.0%}")
        return "+".join(parts) or "clean"


def speech_rms(pcm: bytes, frame_bytes: int = PACKET_BYTES, floor: int = 400) -> int:
    """Loudness of the speech only: the RMS of the 20 ms frames louder than `floor`, ignoring the pauses."""
    voiced = [pcm[i : i + frame_bytes] for i in range(0, len(pcm) - frame_bytes + 1, frame_bytes)]
    voiced = [f for f in voiced if audioop.rms(f, WIDTH) > floor]
    return audioop.rms(b"".join(voiced), WIDTH) if voiced else 0


class NoiseSource:
    """An endless, seeded noise signal at a fixed level."""

    def __init__(self, kind: str, level_rms: float, seed: int, babble: bytes = b"") -> None:
        self.kind = kind
        self.level = level_rms
        self.rng = random.Random(seed)
        self.t = 0  # samples produced so far
        self.brown = 0.0
        self.babble = babble
        if kind == "babble" and not babble:
            raise ValueError("babble needs voices")

    def take(self, n: int) -> bytes:
        """The next n samples."""
        if self.kind == "babble":
            start = (self.t * WIDTH) % len(self.babble)
            raw = (self.babble * (2 + n * WIDTH // len(self.babble)))[start : start + n * WIDTH]
            self.t += n
            return _scale_to(raw, self.level)
        samples = array("h", (self._sample() for _ in range(n)))
        return _scale_to(samples.tobytes(), self.level)

    def _sample(self) -> int:
        self.t += 1
        if self.kind == "white":
            value = self.rng.gauss(0, 1)
        elif self.kind == "traffic":  # leaky integrated white noise: energy at low frequencies
            self.brown = 0.995 * self.brown + self.rng.gauss(0, 1)
            value = self.brown
        else:  # hum: 50 Hz mains and its harmonics, with a little hiss
            phase = 2 * math.pi * 50 * self.t / RATE
            hum = math.sin(phase) + 0.5 * math.sin(3 * phase) + 0.25 * math.sin(5 * phase)
            value = hum + 0.1 * self.rng.gauss(0, 1)
        return max(-FULL_SCALE, min(FULL_SCALE, int(value * 3000)))


def _scale_to(pcm: bytes, level: float) -> bytes:
    rms = audioop.rms(pcm, WIDTH)
    return pcm if rms == 0 else audioop.mul(pcm, WIDTH, level / rms)


def babble_voices(fixtures_dir: Path, exclude: str, voices: int = 4, seconds: float = 30.0) -> bytes:
    """Several other synthetic voices from the fixtures, offset and summed: a crowd behind the caller."""
    files = sorted(p for p in fixtures_dir.glob("*/*_caller.pcm") if p.parent.name != exclude)
    if not files:
        return b""
    length = int(seconds * RATE) * WIDTH
    streams = []
    for v in range(voices):
        chosen = files[v::voices] or files
        stream = b"".join(p.read_bytes() for p in chosen)
        stream = (stream * (1 + length // max(1, len(stream))))[: length]
        shift = (v * length // voices) // WIDTH * WIDTH
        streams.append(stream[shift:] + stream[:shift])
    mixed = streams[0]
    for stream in streams[1:]:
        mixed = audioop.add(mixed, stream, WIDTH)
    return mixed


def low_pass_taps(cutoff_hz: float = 3400.0, taps: int = 63) -> list[float]:
    """A windowed-sinc (Hamming) low-pass filter for 16 kHz audio, with unity gain at 0 Hz."""
    m, fc = taps - 1, cutoff_hz / RATE
    h = [
        (2 * fc if 2 * n == m else math.sin(2 * math.pi * fc * (n - m / 2)) / (math.pi * (n - m / 2)))
        * (0.54 - 0.46 * math.cos(2 * math.pi * n / m))
        for n in range(taps)
    ]
    total = sum(h)
    return [x / total for x in h]


class Fir:
    """Streaming FIR filter. Each tap is one C-level audioop pass over the chunk, so it is fast without numpy."""

    def __init__(self, taps: list[float], gain: float = 1.0) -> None:
        self.taps = [t * gain for t in taps]
        self.history = bytes(WIDTH * (len(taps) - 1))

    def __call__(self, pcm: bytes) -> bytes:
        data = self.history + pcm
        n, last = len(pcm), len(self.taps) - 1
        out = bytes(n)
        for k, tap in enumerate(self.taps):  # y[i] = sum over k of tap[k] * x[i - k]
            start = (last - k) * WIDTH
            out = audioop.add(out, audioop.mul(data[start : start + n], WIDTH, tap), WIDTH)
        self.history = data[len(data) - last * WIDTH :]
        return out


class PhoneLine:
    """16 kHz in and out, through the 8 kHz mu-law band of a phone call."""

    def __init__(self) -> None:
        taps = low_pass_taps()
        self.before = Fir(taps)  # anti-aliasing, before keeping every other sample
        self.after = Fir(taps, gain=2.0)  # removes the images after zero-stuffing back up to 16 kHz

    def __call__(self, pcm: bytes) -> bytes:
        filtered = array("h")
        filtered.frombytes(self.before(pcm))
        narrow = filtered[::2]  # 8 kHz; the eval's chunks are a whole number of 20 ms packets, so always even
        coded = array("h")
        coded.frombytes(audioop.ulaw2lin(audioop.lin2ulaw(narrow.tobytes(), WIDTH), WIDTH))
        wide = array("h", bytes(len(coded) * 2 * WIDTH))
        wide[::2] = coded
        return self.after(wide.tobytes())


class LineSimulator:
    """Turns clean caller audio into what the guardian would hear on a real line, chunk by chunk."""

    def __init__(self, conditions: Conditions, speech_level: int, seed: int, babble: bytes = b"") -> None:
        self.c = conditions
        self.rng = random.Random(seed + 1)
        self.noise = None
        if conditions.noise != "none" and speech_level > 0:
            level = speech_level / (10 ** (conditions.snr_db / 20))
            self.noise = NoiseSource(conditions.noise, level, seed, babble)
        self.phone = PhoneLine() if conditions.phone_line else None
        self.lost_packets = 0
        self.packets = 0

    def apply(self, pcm: bytes) -> bytes:
        pcm = pcm[: len(pcm) // WIDTH * WIDTH]
        if not pcm:
            return pcm
        if self.noise is not None:
            pcm = audioop.add(pcm, self.noise.take(len(pcm) // WIDTH), WIDTH)
        if self.phone is not None:
            pcm = self.phone(pcm)
        if self.c.loss:
            out = bytearray(pcm)
            for i in range(0, len(out), PACKET_BYTES):
                self.packets += 1
                if self.rng.random() < self.c.loss:
                    self.lost_packets += 1
                    out[i : i + PACKET_BYTES] = bytes(len(out[i : i + PACKET_BYTES]))
            pcm = bytes(out)
        return pcm
