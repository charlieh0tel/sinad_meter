import math

import numpy as np
import pytest

import modulation_check
import sinad_check


@pytest.mark.parametrize("band_hz", modulation_check.NOISE_BANDS_HZ)
@pytest.mark.parametrize("sinad_db", [6.99, 12.3, 20.04])
def test_noise_has_exactly_the_sinad(
    sinad_db: float, band_hz: tuple[float, float]
) -> None:
    wave = modulation_check.noisy_tone(sinad_db, band_hz)
    power = np.abs(np.fft.rfft(wave)) ** 2
    tone = power[round(1000 * modulation_check.NOISE_S)]
    total = float(np.sum(power))
    assert 10 * math.log10(total / (total - tone)) == pytest.approx(sinad_db, abs=1e-6)
    hz = np.fft.rfftfreq(len(wave), modulation_check.NOISE_S / len(wave))
    outside = (hz < band_hz[0]) | (hz > band_hz[1])
    assert np.sum(power[outside]) < 1e-12 * total


def test_ratio_and_sinad_are_inverses() -> None:
    for sinad_db in sinad_check.SINADS_DB:
        ratio = sinad_check.ratio_for(sinad_db)
        assert sinad_check.sinad_for(ratio) == pytest.approx(sinad_db)
