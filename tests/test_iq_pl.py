import math

import numpy as np
import pytest
from test_fm import fm_iq

import iq_pl

RATE = 240e3
TEST_TONE = (1000.0, 3000.0)


@pytest.mark.parametrize("pl_hz", [67.0, 69.3, 100.0, 250.3, 254.1])
@pytest.mark.parametrize("deviation_hz", [300.0, 750.0])
def test_pl_under_a_test_tone(pl_hz: float, deviation_hz: float) -> None:
    iq = fm_iq([TEST_TONE, (pl_hz, deviation_hz)], offset_hz=700.0, duration_s=2.0)
    pl = iq_pl.measure_pl(iq, RATE)
    assert pl is not None
    assert pl.frequency_hz == pytest.approx(pl_hz, abs=0.03)
    assert pl.deviation_hz == pytest.approx(deviation_hz, rel=1e-3)
    assert pl.nearest_hz == pl_hz


def test_pl_off_its_frequency_reads_what_it_is() -> None:
    pl = iq_pl.measure_pl(fm_iq([TEST_TONE, (100.4, 600.0)], duration_s=2.0), RATE)
    assert pl is not None
    assert pl.frequency_hz == pytest.approx(100.4, abs=0.03)
    assert pl.nearest_hz == 100.0


# Nothing there, hum, and the test tone alone.
@pytest.mark.parametrize("tones", [[], [(120.0, 50.0)], [TEST_TONE]])
def test_no_pl_is_none(tones: list[tuple[float, float]]) -> None:
    assert iq_pl.measure_pl(fm_iq(tones, duration_s=2.0), RATE) is None


def test_pl_in_noise() -> None:
    iq = fm_iq([TEST_TONE, (67.0, 750.0)], duration_s=2.0)
    scale = math.sqrt(10 ** (-75.0 / 10) * RATE / 2)
    noise = np.random.default_rng(1).normal(scale=scale, size=(2, len(iq)))
    pl = iq_pl.measure_pl(iq + noise[0] + 1j * noise[1], RATE)
    assert pl is not None
    assert pl.frequency_hz == pytest.approx(67.0, abs=0.1)
    assert pl.deviation_hz == pytest.approx(750.0, rel=0.01)


def test_the_tones_are_the_standard_fifty() -> None:
    assert len(iq_pl.TONES_HZ) == 50
    assert list(iq_pl.TONES_HZ) == sorted(set(iq_pl.TONES_HZ))


def test_short_record_is_refused() -> None:
    with pytest.raises(ValueError, match="too short"):
        iq_pl.measure_pl(fm_iq([TEST_TONE], duration_s=1.0), RATE)
