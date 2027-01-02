import math

import numpy as np
import numpy.typing as npt
import pytest

import fm

RATE = 250e3
SECONDS = 4.0


def signal(
    tones: dict[float, float], *, offset_hz: float = 40e3, cn0_db: float | None = None
) -> npt.NDArray[np.complex128]:
    """FM by `tones`, peak deviation by frequency, and noise at C/N0."""
    t = np.arange(round(RATE * SECONDS)) / RATE
    phase = 2 * np.pi * offset_hz * t
    for hz, deviation in tones.items():
        phase = phase + deviation / hz * np.sin(2 * np.pi * hz * t)
    iq = np.exp(1j * phase)
    if cn0_db is not None:
        scale = math.sqrt(10 ** (-cn0_db / 10) * RATE / 2)
        noise = np.random.default_rng(1).normal(scale=scale, size=(2, len(t)))
        iq = iq + noise[0] + 1j * noise[1]
    return np.asarray(iq, np.complex128)


def spectrum(iq: npt.NDArray[np.complex128]) -> fm.AudioSpectrum:
    return fm.measure_audio_spectrum(iq, RATE, resolution_hz=2.0)


def test_tone_reads_its_rms_deviation() -> None:
    audio = spectrum(signal({1000.0: 3000.0}))
    expected = 3000 / math.sqrt(2)
    for deemphasis in (False, True):
        rms = audio.rms_hz(300, 3000, deemphasis=deemphasis)
        assert rms == pytest.approx(expected, rel=1e-3)


def test_hum_counts_only_in_a_band_that_holds_it() -> None:
    audio = spectrum(signal({60.0: 5.0, 1500.0: 2.0}))
    both = math.hypot(5.0, 2.0) / math.sqrt(2)
    assert audio.rms_hz(50, 3000, deemphasis=False) == pytest.approx(both, rel=2e-3)
    assert audio.rms_hz(300, 3000, deemphasis=False) == pytest.approx(
        2 / math.sqrt(2), rel=2e-3
    )


@pytest.mark.parametrize(("tone", "gain_db"), [(2000.0, -5.88), (3000.0, -9.37)])
def test_deemphasis_is_relative_to_1_khz(tone: float, gain_db: float) -> None:
    gain = fm.deemphasis_power(np.array([tone]))
    assert 10 * math.log10(gain[0]) == pytest.approx(gain_db, abs=0.01)


def test_white_noise_gives_its_triangular_spectrum() -> None:
    # Phase noise of density N0/C makes frequency noise of f^2 N0/C.
    cn0_db = 90.0
    low, high = 300.0, 3000.0
    expected = math.sqrt(10 ** (-cn0_db / 10) * (high**3 - low**3) / 3)
    audio = spectrum(signal({}, cn0_db=cn0_db))
    assert audio.rms_hz(low, high, deemphasis=False) == pytest.approx(
        expected, rel=0.03
    )


def test_sinad_limit() -> None:
    # Equal tone and residual powers, then a residual 60 dB down.
    assert fm.sinad_limit_db(math.sqrt(2), 1.0) == pytest.approx(3.0103, abs=1e-4)
    assert fm.sinad_limit_db(3000.0, 2.1213) == pytest.approx(60.0, abs=0.01)


def test_short_record_is_refused() -> None:
    with pytest.raises(ValueError, match="shorter"):
        fm.measure_audio_spectrum(np.ones(100, complex), RATE, resolution_hz=2.0)
