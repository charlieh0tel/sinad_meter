import math

import numpy as np
import numpy.typing as npt
import pytest

import fm
import iq_sinad

RATE = 1e6
CENTER_HZ = 250e3
SECONDS = 1.0


def signal(
    deviation_hz: float, tone_hz: float, *, center_hz: float = CENTER_HZ
) -> npt.NDArray[np.complex128]:
    t = np.arange(round(SECONDS * RATE)) / RATE
    phase = deviation_hz / tone_hz * np.sin(2 * np.pi * tone_hz * t)
    return np.exp(1j * (2 * np.pi * center_hz * t + phase))


def test_a_stronger_burst_nearby_does_not_change_sinad() -> None:
    # As one did near 927 MHz: 200 kHz below the carrier, 2.5 times its level.
    t = np.arange(round(SECONDS * RATE)) / RATE
    distortion = 0.1
    phase = 1.5 * (
        np.sin(2 * np.pi * 1e3 * t) + distortion / 2 * np.sin(2 * np.pi * 2e3 * t)
    )
    iq = np.exp(1j * (2 * np.pi * CENTER_HZ * t + phase))
    burst = (t > 0.5) & (t < 0.515)
    iq += 2.5 * burst * signal(30e3, 7e3, center_hz=CENTER_HZ - 200e3)
    expected = 10 * math.log10(1 + 1 / distortion**2)

    def sinad_db(iq: npt.NDArray[np.complex128], rate: float) -> float:
        return iq_sinad.measure_sinad(iq, rate, 1e3, deemphasis=False).sinad_db

    assert sinad_db(iq, RATE) < expected - 3
    assert sinad_db(*fm.select_channel(iq, RATE, CENTER_HZ)) == pytest.approx(
        expected, abs=0.01
    )


@pytest.mark.parametrize("width_hz", [30e3, 50e3, 100e3])
@pytest.mark.parametrize("carrier_off_hz", [0.0, 2.5e3])
def test_deviation_and_offset_do_not_depend_on_the_channel(
    width_hz: float, carrier_off_hz: float
) -> None:
    iq = signal(5e3, 1e3, center_hz=CENTER_HZ + carrier_off_hz)
    channel, rate = fm.select_channel(iq, RATE, CENTER_HZ, width_hz=width_hz)
    found = fm.measure_deviation(channel, rate, audio_bandwidth_hz=7.5e3)
    assert found.offset_hz == pytest.approx(carrier_off_hz, abs=0.1)
    assert found.peak_positive_hz == pytest.approx(5e3, rel=5e-4)
    assert found.peak_negative_hz == pytest.approx(5e3, rel=5e-4)


def test_a_channel_too_narrow_for_the_signal_shows() -> None:
    channel, rate = fm.select_channel(signal(5e3, 3e3), RATE, CENTER_HZ, width_hz=2e3)
    found = fm.measure_deviation(channel, rate, audio_bandwidth_hz=7.5e3)
    assert abs(found.peak_positive_hz / 5e3 - 1) > 5e-3


def test_the_rate_serves_15_khz_of_audio() -> None:
    channel, rate = fm.select_channel(signal(5e3, 1e3), RATE, CENTER_HZ)
    assert rate == RATE / 4
    fm.measure_deviation(channel, rate, audio_bandwidth_hz=15e3)


@pytest.mark.parametrize("other", [0.02, 0.1, 0.5])
def test_level_variation_is_the_other_signals_level(other: float) -> None:
    iq = signal(3e3, 1e3)
    assert fm.level_variation(iq) < 1e-9
    burst = slice(500_000, 515_000)
    iq[burst] += other * signal(0.0, 1e3, center_hz=CENTER_HZ + 4e3)[burst]
    assert fm.level_variation(iq) == pytest.approx(other, rel=0.01)


def test_a_channel_outside_the_samples_is_refused() -> None:
    with pytest.raises(ValueError, match="does not fit"):
        fm.select_channel(signal(3e3, 1e3), RATE, 470e3)


def test_a_record_shorter_than_the_channel_filter_is_refused() -> None:
    with pytest.raises(ValueError, match="too short"):
        fm.select_channel(signal(3e3, 1e3)[:100], RATE, CENTER_HZ)
