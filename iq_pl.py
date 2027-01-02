#
# The PL (CTCSS) tone of an FM signal, from complex baseband (I/Q).
#

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import scipy.signal

import fm

TONES_HZ = (
    *(67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5),
    *(94.8, 97.4, 100.0, 103.5, 107.2, 110.9, 114.8, 118.8, 123.0, 127.3),
    *(131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2, 165.5, 167.9),
    *(171.3, 173.8, 177.3, 179.9, 183.5, 186.2, 189.9, 192.8, 196.6, 199.5),
    *(203.5, 206.5, 210.7, 218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1),
)
# Where the tone is looked for, and at what spacing.
SEARCH_HZ = (64.0, 258.0)
SPACING_HZ = 0.02
# Less deviation than this is no PL tone: hum, or a voice's low end.  PL is
# commonly 500 to 800 Hz on wide channels, and half that on narrow ones.
MIN_DEVIATION_HZ = 100.0
# The shortest audio that tells the closest tones, 2.3 Hz apart, from one
# another, in seconds.
MIN_S = 1.5


@dataclass(frozen=True)
class Pl:
    """A PL tone as measured, and the standard tone nearest to it."""

    frequency_hz: float
    deviation_hz: float
    nearest_hz: float


def measure_pl(iq: npt.NDArray[np.complexfloating], sample_rate: float) -> Pl | None:
    """
    Measures the strongest tone in SEARCH_HZ, or returns None if it deviates
    the carrier by less than MIN_DEVIATION_HZ.

    Raises ValueError if the record holds less than MIN_S of audio, or the
    sample rate is under sixteen times fm.AUDIO_LOWPASS_HZ.
    """
    audio, audio_rate = fm.audio(iq, sample_rate)
    if len(audio) < MIN_S * audio_rate:
        raise ValueError(
            f"{len(audio) / audio_rate:.2f} s of audio is too short for a PL tone:"
            f" it takes {MIN_S} s"
        )
    window = np.hanning(len(audio))
    low, high = SEARCH_HZ
    frequencies = np.linspace(low, high, round((high - low) / SPACING_HZ) + 1)
    spectrum = scipy.signal.zoom_fft(
        audio * window, [low, high], m=len(frequencies), fs=audio_rate, endpoint=True
    )
    deviation = 2 * np.abs(spectrum) / np.sum(window)
    peak = int(np.argmax(deviation))
    if deviation[peak] < MIN_DEVIATION_HZ:
        return None
    frequency_hz = float(frequencies[peak])
    return Pl(
        frequency_hz=frequency_hz,
        deviation_hz=float(deviation[peak]),
        nearest_hz=min(TONES_HZ, key=lambda tone: abs(tone - frequency_hz)),
    )
