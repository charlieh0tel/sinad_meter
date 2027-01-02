import numpy as np
import numpy.typing as npt
import pytest

import coupler_check as cc

RATE = cc.SAMPLE_RATE
N = cc.SAMPLES


def tone(dbfs: float, hz: float = cc.TUNING_OFFSET_HZ) -> npt.NDArray[np.complex128]:
    t = np.arange(N) / RATE
    amplitude: float = 10 ** (dbfs / 20)
    return np.asarray(amplitude * np.exp(2j * np.pi * hz * t), np.complex128)


def noise(dbfs_total: float, seed: int = 1) -> npt.NDArray[np.complex128]:
    rng = np.random.default_rng(seed)
    z = rng.standard_normal(N) + 1j * rng.standard_normal(N)
    scale: float = 10 ** (dbfs_total / 20) / np.sqrt(2)
    return np.asarray(z * scale, np.complex128)


@pytest.mark.parametrize("level", [0.0, -20.0, -63.5])
def test_tone_power_is_its_level(level: float) -> None:
    assert cc.measure(tone(level)) == pytest.approx(level, abs=0.05)


def test_off_frequency_tone_is_excluded() -> None:
    assert cc.measure(tone(0.0, hz=-200e3)) < -100


def test_noise_power_scales_with_band() -> None:
    # White noise of total power P: 2 * half-width / rate of it in band.
    expected = -30.0 + 10 * np.log10(2 * cc.HALF_WIDTH_HZ / RATE)
    assert cc.measure(noise(-30.0)) == pytest.approx(expected, abs=0.5)


def reading(on: float, off: float = -100.0) -> cc.Reading:
    return cc.Reading(on_dbfs=on, off_dbfs=off, peak=0.1)


@pytest.mark.parametrize(
    ("rx2", "txrx", "expected"),
    [
        (reading(-40.0), reading(-35.1), cc.Verdict.PASS),
        (reading(-40.0), reading(-40.0), cc.Verdict.PASS),
        # Backwards: TX/RX about 43 dB above RX2.
        (reading(-95.0, -120.0), reading(-52.0), cc.Verdict.SWAPPED),
        (reading(-40.0), reading(-3.0), cc.Verdict.SWAPPED),
        (reading(-40.0), reading(-15.0), cc.Verdict.UNEXPECTED),
        (reading(-40.0), reading(-60.0), cc.Verdict.UNEXPECTED),
        (reading(-99.0), reading(-98.0), cc.Verdict.NO_SIGNAL),
        (reading(-95.0), reading(-90.0), cc.Verdict.NO_SIGNAL),
    ],
)
def test_verdict(rx2: cc.Reading, txrx: cc.Reading, expected: cc.Verdict) -> None:
    assert cc.verdict(rx2, txrx) is expected


def test_rx2_in_the_noise_is_no_signal() -> None:
    # Backwards with RX2 lost in the noise: not judged, but still a stop.
    assert cc.verdict(reading(-98.0, -99.0), reading(-52.0)) is cc.Verdict.NO_SIGNAL
