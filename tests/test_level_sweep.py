import numpy as np
import numpy.typing as npt
import pytest

import level_sweep as ls
import setup_a


def carrier_in_noise(
    carrier_dbfs: float, channel_noise_dbfs: float
) -> npt.NDArray[np.complex128]:
    rng = np.random.default_rng(1)
    t = np.arange(ls.SAMPLES) / ls.SAMPLE_RATE
    total = 10 ** (channel_noise_dbfs / 10) * ls.SAMPLE_RATE / ls.CHANNEL_HZ
    noise = rng.normal(scale=np.sqrt(total / 2), size=(2, ls.SAMPLES))
    tone = 10 ** (carrier_dbfs / 20) * np.exp(2j * np.pi * ls.TUNING_OFFSET_HZ * t)
    return np.asarray(tone + noise[0] + 1j * noise[1], np.complex128)


def analyze(iq: npt.NDArray[np.complex128]) -> ls.Point:
    return ls.analyze(iq, frequency_hz=146.52e6, source_dbm=-20.0, gain_db=50.0)


@pytest.mark.parametrize("carrier", [-10.0, -40.0])
def test_carrier_and_noise_are_what_was_made(carrier: float) -> None:
    point = analyze(carrier_in_noise(carrier, -80.0))
    assert point.carrier_dbfs == pytest.approx(carrier, abs=0.05)
    assert point.noise_dbfs == pytest.approx(-80.0, abs=0.2)
    assert point.clipped == 0
    assert not point.overloaded


def test_overload_is_flagged_short_of_full_scale() -> None:
    point = analyze(carrier_in_noise(-2.0, -80.0))
    assert point.clipped == 0
    assert point.overloaded


def test_clipping_is_counted() -> None:
    iq = carrier_in_noise(3.0, -80.0)
    clipped = np.clip(iq.real, -1, 1) + 1j * np.clip(iq.imag, -1, 1)
    point = analyze(np.asarray(clipped, np.complex128))
    # Each of I and Q is over full scale for half of a period at +3 dBFS.
    assert point.clipped == pytest.approx(1.0, abs=0.01)
    assert point.peak == pytest.approx(1.0)


def test_every_level_is_within_the_limit() -> None:
    assert max(ls.LEVELS_DBM) <= setup_a.LIMIT_DBM
