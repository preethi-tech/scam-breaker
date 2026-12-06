"""The eval's simulated phone-line conditions do what they claim: the right noise level, a real narrowband line,
the right share of lost packets, and the same result every time."""
import math
import warnings
from array import array

import pytest

from scripts.call_conditions import Conditions, LineSimulator, NoiseSource, speech_rms

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop

RATE = 16_000


def tone(freq: float, seconds: float, amplitude: int = 8000) -> bytes:
    n = int(RATE * seconds)
    return array("h", (int(amplitude * math.sin(2 * math.pi * freq * i / RATE)) for i in range(n))).tobytes()


@pytest.mark.parametrize("kind", ["white", "traffic", "hum"])
@pytest.mark.parametrize("snr", [20, 10, 5])
def test_noise_is_mixed_at_the_requested_speech_to_noise_ratio(kind, snr):
    speech = tone(300, 1.0)
    level = speech_rms(speech)
    line = LineSimulator(Conditions(kind, snr), level, seed=7)
    noise_only = line.noise.take(RATE)
    measured = 20 * math.log10(level / audioop.rms(noise_only, 2))
    assert abs(measured - snr) < 0.5


def test_babble_needs_voices():
    with pytest.raises(ValueError):
        NoiseSource("babble", 100, seed=1)


def test_the_phone_line_removes_everything_above_four_kilohertz():
    high = tone(6000, 0.5)
    low = tone(1000, 0.5)
    line = LineSimulator(Conditions(phone_line=True), speech_level=0, seed=1)
    assert audioop.rms(line.apply(high)[4000:], 2) < 0.1 * audioop.rms(high, 2), "6 kHz is gone"
    line = LineSimulator(Conditions(phone_line=True), speech_level=0, seed=1)
    assert audioop.rms(line.apply(low)[4000:], 2) > 0.7 * audioop.rms(low, 2), "1 kHz speech survives"


def test_packet_loss_drops_about_the_requested_share_of_20_ms_packets():
    line = LineSimulator(Conditions(loss=0.1), speech_level=0, seed=3)
    for _ in range(200):
        assert len(line.apply(tone(300, 0.1))) == RATE // 10 * 2, "chunk length is kept"
    assert line.packets == 1000 and 70 <= line.lost_packets <= 130


def test_conditions_are_repeatable_and_labelled():
    speech = tone(300, 0.5)
    c = Conditions("white", 10, phone_line=True, loss=0.02)
    a = LineSimulator(c, speech_rms(speech), seed=5).apply(speech)
    b = LineSimulator(c, speech_rms(speech), seed=5).apply(speech)
    assert a == b
    assert c.label() == "white@10dB+phone-line+loss2%" and Conditions().label() == "clean"
    with pytest.raises(ValueError):
        Conditions("rain")
