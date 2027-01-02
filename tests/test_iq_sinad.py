import math

import numpy as np
import numpy.typing as npt
import pytest
import scipy.signal
from test_fm import fm_iq

import fm
import iq_sinad

RATE = 240e3
SECONDS = 2.0
TONE_HZ = 1000.0
DEVIATION_HZ = 3000.0


def two_tones(
    ratio: float, second_hz: float, *, pl_hz: float | None = None
) -> npt.NDArray[np.complex128]:
    tones = [(TONE_HZ, DEVIATION_HZ), (second_hz, ratio * DEVIATION_HZ)]
    if pl_hz is not None:
        tones.append((pl_hz, 750.0))
    return fm_iq(tones, offset_hz=700.0, sample_rate=RATE, duration_s=SECONDS)


def expected_db(ratio: float) -> float:
    return 10 * math.log10((1 + ratio**2) / ratio**2)


# 6.99, 12.3, 20.04, 30.0 and 40.0 dB, near enough.
@pytest.mark.parametrize("ratio", [0.5, 0.25, 0.1, 0.0316, 0.01])
@pytest.mark.parametrize("second_hz", [300.0, 2000.0, 3000.0])
def test_two_tones_read_their_ratio(ratio: float, second_hz: float) -> None:
    result = iq_sinad.measure_sinad(
        two_tones(ratio, second_hz), RATE, TONE_HZ, deemphasis=False
    )
    assert result.sinad_db == pytest.approx(expected_db(ratio), abs=0.05)


@pytest.mark.parametrize("second_hz", [500.0, 2000.0, 3000.0])
def test_deemphasis_weights_the_distortion(second_hz: float) -> None:
    weight = math.sqrt(fm.deemphasis_power(np.array([second_hz]))[0])
    result = iq_sinad.measure_sinad(
        two_tones(0.1, second_hz), RATE, TONE_HZ, deemphasis=True
    )
    assert result.sinad_db == pytest.approx(expected_db(0.1 * weight), abs=0.05)


@pytest.mark.parametrize("pl_hz", [67.0, 100.0, 250.3, 254.1])
@pytest.mark.parametrize("deemphasis", [False, True])
def test_pl_makes_no_difference(pl_hz: float, *, deemphasis: bool) -> None:
    with_pl, without = (
        iq_sinad.measure_sinad(
            two_tones(0.01, 2000.0, pl_hz=pl), RATE, TONE_HZ, deemphasis=deemphasis
        ).sinad_db
        for pl in (pl_hz, None)
    )
    assert with_pl == pytest.approx(without, abs=0.1)


@pytest.mark.parametrize("sample_rate", [240e3, 250e3, 1e6])
def test_noise_of_known_power(sample_rate: float) -> None:
    # Phase noise of density N0/C makes frequency noise of f^2 N0/C.
    cn0_db = 85.0
    iq = fm_iq([(TONE_HZ, DEVIATION_HZ)], sample_rate=sample_rate, duration_s=SECONDS)
    scale = math.sqrt(10 ** (-cn0_db / 10) * sample_rate / 2)
    taps = iq_sinad.band_taps(48e3, deemphasis=False)
    f, response = scipy.signal.freqz(taps, worN=1 << 16, fs=48e3)
    power = float(np.sum(f**2 * np.abs(response) ** 2) * (f[1] - f[0]))
    expected = 10 * math.log10(1 + DEVIATION_HZ**2 / 2 / (10 ** (-cn0_db / 10) * power))
    # One record of 2 s scatters by 0.16 dB, so the mean of four by 0.08.
    readings = []
    for seed in range(4):
        noise = np.random.default_rng(seed).normal(scale=scale, size=(2, len(iq)))
        noisy = iq + noise[0] + 1j * noise[1]
        readings.append(
            iq_sinad.measure_sinad(
                noisy, sample_rate, TONE_HZ, deemphasis=False
            ).sinad_db
        )
    assert np.mean(readings) == pytest.approx(expected, abs=0.25)


def test_band_is_flat_to_its_edges_and_no_wider() -> None:
    taps = iq_sinad.band_taps(48e3, deemphasis=False)
    f, response = scipy.signal.freqz(taps, worN=1 << 16, fs=48e3)
    gain_db = 20 * np.log10(np.abs(response) + 1e-12)
    low, high = iq_sinad.BAND_HZ
    assert np.max(np.abs(gain_db[(f >= low) & (f <= high)])) < 0.01
    assert np.max(gain_db[(f <= 254.1) | (f >= 3046.0)]) < -60
    noise_bandwidth = float(np.sum(np.abs(response) ** 2) * (f[1] - f[0]))
    assert noise_bandwidth == pytest.approx(high - low, rel=0.02)


def test_short_record_is_refused() -> None:
    iq = fm_iq([(TONE_HZ, DEVIATION_HZ)], sample_rate=RATE, duration_s=0.1)
    with pytest.raises(ValueError, match="too short"):
        iq_sinad.measure_sinad(iq, RATE, TONE_HZ, deemphasis=False)
