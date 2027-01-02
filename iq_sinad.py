#
# SINAD of an FM signal's test tone, from complex baseband (I/Q).
#

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import scipy.signal

import fm
import sinad

# The audio band: flat over all of it, so the third harmonic of 1 kHz
# counts in full, and gone by 254 Hz, below which are the PL tones.
BAND_HZ = (300.0, 3000.0)
TRANSITION_HZ = 46.0
ATTENUATION_DB = 70.0
# The audio is low-passed to this before its sample rate is reduced, by a
# whole number, to no less than AUDIO_RATE_HZ.
LOWPASS_HZ = 7.5e3
AUDIO_RATE_HZ = 48e3
# Points the filter's response is given at across the band, and how finely
# its design grid divides the transition.
BAND_POINTS = 256
GRID_PER_TRANSITION = 16


@dataclass(frozen=True)
class Sinad:
    """(S+N+D)/(N+D) in dB, and what it was measured with."""

    sinad_db: float
    deemphasis: bool
    band_hz: tuple[float, float] = BAND_HZ


def band_taps(audio_rate: float, *, deemphasis: bool) -> npt.NDArray[np.float64]:
    """A linear-phase band-pass over BAND_HZ.  With de-emphasis its gain
    follows that curve, and is 1 at fm.REFERENCE_TONE_HZ."""
    nyquist = audio_rate / 2
    low, high = BAND_HZ
    numtaps, beta = scipy.signal.kaiserord(ATTENUATION_DB, TRANSITION_HZ / nyquist)
    # Odd, so the filter delays by a whole number of samples.
    numtaps |= 1
    # It steps in the middle of each transition, which the window widens to
    # the whole transition, leaving the band flat to its edges.
    below, above = low - TRANSITION_HZ / 2, high + TRANSITION_HZ / 2
    band = np.linspace(below, above, BAND_POINTS)
    gain = np.sqrt(fm.deemphasis_power(band)) if deemphasis else np.ones_like(band)
    grid = GRID_PER_TRANSITION * nyquist / TRANSITION_HZ
    taps: npt.NDArray[np.float64] = scipy.signal.firwin2(
        numtaps,
        [0.0, below, *band, above, nyquist],
        [0.0, 0.0, *gain, 0.0, 0.0],
        nfreqs=2 ** math.ceil(math.log2(max(grid, numtaps))) + 1,
        window=("kaiser", beta),
        fs=audio_rate,
    )
    return taps


def measure_sinad(
    iq: npt.NDArray[np.complexfloating],
    sample_rate: float,
    tone_hz: float,
    *,
    deemphasis: bool,
) -> Sinad:
    """
    Measures the SINAD of an FM signal's test tone.

    Everything in BAND_HZ but the tone is noise and distortion.  A PL tone
    is under the band, and the filter takes it out.

    Only outputs that see a full set of samples are used, so about 0.1 s
    of the record is lost to the filters.  Where noise sets the SINAD, a
    reading scatters by 0.16 dB (one sigma) over 2 s, and by 0.08 over 8 s.

    Raises ValueError if the record is too short for them, or the sample
    rate is under sixteen times LOWPASS_HZ.
    """
    _, audio = fm.demodulate(iq, sample_rate, LOWPASS_HZ)
    step = int(sample_rate // AUDIO_RATE_HZ)
    audio = audio[::step]
    audio_rate = sample_rate / step
    taps = band_taps(audio_rate, deemphasis=deemphasis)
    if len(audio) < 2 * len(taps):
        raise ValueError(
            f"{len(iq)} samples is too short for the {len(taps)}-tap audio band-pass"
        )
    banded = scipy.signal.oaconvolve(audio, taps, mode="valid")
    sinad_db, _ = sinad.measure(banded, audio_rate, tone_hz)
    return Sinad(sinad_db=sinad_db, deemphasis=deemphasis)
