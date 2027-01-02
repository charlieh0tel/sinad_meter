from typing import cast

import numpy as np
import numpy.typing as npt
import pytest
import scipy.special

import bessel_null
import level_sweep
import sdr
import setup_a

RATE = 1e6


@pytest.mark.parametrize("error", [-0.004, 0.0, 0.0013])
@pytest.mark.parametrize("floor_db", [-90.0, -55.0])
def test_null_is_found_whatever_the_floor(error: float, floor_db: float) -> None:
    index = bessel_null.NULL_INDEX * (1 + np.array(bessel_null.STEPS))
    floor = 10 ** (floor_db / 20)
    amplitude = np.hypot(0.99 * scipy.special.j0(index * (1 + error)), floor)
    noise = np.random.default_rng(1).normal(scale=1e-3, size=len(index))
    fit = bessel_null.fit_null(index, amplitude * (1 + noise))
    assert fit.error == pytest.approx(error, abs=5e-5)
    assert fit.scale == pytest.approx(0.99, rel=3e-3)
    assert fit.uncertainty < 5e-5


def test_null_with_next_to_no_floor() -> None:
    # The SSA's readings at 146.52 MHz, 5 kHz by 2079.2 Hz.
    levels_db = np.array(
        [
            *(-38.80, -40.99, -43.80, -48.19, -57.48, -59.82),
            *(-48.92, -44.33, -41.35, -39.13, -37.35),
        ]
    )
    index = 5000 * (1 + np.array(bessel_null.STEPS)) / 2079.2
    fit = bessel_null.fit_null(index, 10 ** (levels_db / 20))
    assert fit.error == pytest.approx(9e-4, abs=5e-5)


def test_noise_is_not_a_null() -> None:
    index = bessel_null.NULL_INDEX * (1 + np.array(bessel_null.STEPS))
    amplitude = np.random.default_rng(1).uniform(0.05, 0.3, size=len(index))
    with pytest.raises(setup_a.BenchError, match="no null"):
        bessel_null.fit_null(index, amplitude)


@pytest.mark.parametrize("off", [0.99, 1.0, 1.01])
@pytest.mark.parametrize(
    ("tone_hz", "near"), [(623.8, 2.4048), (2079.2, 2.4048), (67.0, 8.6537)]
)
def test_index_from_the_lines(off: float, tone_hz: float, near: float) -> None:
    index = off * near
    t = np.arange(1 << 18) / RATE
    phase = 2 * np.pi * 250_013.7 * t + index * np.sin(2 * np.pi * tone_hz * t + 1.0)
    noise = np.random.default_rng(1).normal(scale=1e-3, size=(2, len(t)))
    iq = 0.3 * np.exp(1j * phase) + noise[0] + 1j * noise[1]
    measured = bessel_null.line_index(iq, RATE, tone_hz, near)
    assert measured == pytest.approx(index, rel=2e-4)


class FakeReceiver:
    """Gives captures of these peaks, in turn."""

    def __init__(self, *peaks: float) -> None:
        self.peaks = list(peaks)

    def capture(self, samples: int) -> list[npt.NDArray[np.complex64]]:
        return [np.full(samples, self.peaks.pop(0), np.complex64)]


def test_an_overloaded_capture_is_taken_again(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rx = cast(sdr.Receiver, FakeReceiver(0.93, 0.2))
    assert bessel_null.capture(rx, 10)[0] == pytest.approx(0.2)
    assert "peak 0.93" in capsys.readouterr().err


def test_a_lasting_overload_is_refused() -> None:
    rx = cast(sdr.Receiver, FakeReceiver(*[0.93] * bessel_null.CAPTURE_TRIES))
    with pytest.raises(setup_a.BenchError, match="overload"):
        bessel_null.capture(rx, 10)


def carrier(other: float) -> npt.NDArray[np.complex64]:
    """A carrier where the bench tunes it, and another signal 5 kHz off."""
    t = np.arange(1 << 16) / level_sweep.SAMPLE_RATE
    at = 2j * np.pi * level_sweep.TUNING_OFFSET_HZ * t
    iq = 0.2 * np.exp(at) * (1 + other * np.exp(2j * np.pi * 5e3 * t))
    return iq.astype(np.complex64)


class RecordedReceiver:
    def __init__(self, *captures: npt.NDArray[np.complex64]) -> None:
        self.captures = list(captures)

    def capture(self, samples: int) -> list[npt.NDArray[np.complex64]]:
        return [self.captures.pop(0)[:samples]]


def test_another_signal_in_the_channel_is_reported_and_taken_again(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rx = cast(sdr.Receiver, RecordedReceiver(carrier(0.1), carrier(0.0)))
    iq, _ = bessel_null.capture_channel(rx, 1 << 16)
    assert np.abs(iq) == pytest.approx(0.2, rel=1e-3)
    assert "another signal" in capsys.readouterr().err


def test_a_lasting_signal_in_the_channel_is_refused() -> None:
    rx = cast(
        sdr.Receiver,
        RecordedReceiver(*[carrier(0.1)] * bessel_null.CAPTURE_TRIES),
    )
    with pytest.raises(setup_a.BenchError, match="unsteady"):
        bessel_null.capture_channel(rx, 1 << 16)
