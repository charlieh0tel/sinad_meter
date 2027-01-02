import math

import numpy as np
import pytest

import fm
import iq_sinad
import modulation_check
import sinad_check


@pytest.mark.parametrize("band_hz", modulation_check.NOISE_BANDS_HZ)
@pytest.mark.parametrize("sinad_db", [6.99, 12.3, 20.04])
def test_noise_has_exactly_the_sinad(
    sinad_db: float, band_hz: tuple[float, float]
) -> None:
    wave = modulation_check.noisy_tone(sinad_db, band_hz)
    audio = modulation_check.Audio("noise", wave, modulation_check.NOISE_S)
    assert audio.sinad_db(deemphasis=False) == pytest.approx(sinad_db, abs=1e-6)
    power = np.abs(np.fft.rfft(wave)) ** 2
    hz = np.fft.rfftfreq(len(wave), modulation_check.NOISE_S / len(wave))
    outside = (hz < band_hz[0]) | (hz > band_hz[1])
    assert np.sum(power[outside]) < 1e-12 * np.sum(power)


def test_set_sinad_follows_deemphasis() -> None:
    ratio = sinad_check.ratio_for(20.04)
    wave = sinad_check.two_tones(ratio, 2900.0, modulation_check.SWEEP_S)
    audio = modulation_check.Audio("2.9 kHz", wave, modulation_check.SWEEP_S)
    weight = math.sqrt(fm.deemphasis_power(np.array([2900.0]))[0])
    assert audio.sinad_db(deemphasis=True) == pytest.approx(
        sinad_check.sinad_for(ratio * weight)
    )


def test_a_clean_tone_has_infinite_sinad() -> None:
    wave = sinad_check.two_tones(0.0, 2000.0)
    audio = modulation_check.Audio("clean", wave, sinad_check.ARB_S)
    assert audio.sinad_db(deemphasis=False) == math.inf


@pytest.mark.parametrize(
    "audio",
    [
        audio
        for audio in modulation_check.audios()
        if math.isfinite(audio.sinad_db(deemphasis=False)) and not audio.pl_hz
    ],
    ids=lambda audio: audio.name,
)
def test_iq_reads_the_set_sinad(audio: modulation_check.Audio) -> None:
    rate = sinad_check.ARB_RATE
    wave = np.tile(audio.wave, round(1.0 / audio.seconds))
    iq = np.exp(2j * np.pi * np.cumsum(3000 * wave / np.max(np.abs(wave))) / rate)
    for on in (False, True):
        measured = iq_sinad.measure_sinad(iq, rate, 1000.0, deemphasis=on).sinad_db
        assert measured == pytest.approx(audio.sinad_db(deemphasis=on), abs=0.01)


def test_ratio_and_sinad_are_inverses() -> None:
    for sinad_db in sinad_check.SINADS_DB:
        ratio = sinad_check.ratio_for(sinad_db)
        assert sinad_check.sinad_for(ratio) == pytest.approx(sinad_db)
