#
# FM measurements from complex baseband (I/Q) samples.
#
# Everything here takes samples and their rate only, and knows nothing of
# the SDR, so recordings and synthetic I/Q are measured the same way as a
# live receiver.
#

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import scipy.signal

# The audio low-pass for peak deviation: stopband attenuation, which for a
# Kaiser-window design is also the passband ripple.  70 dB is 0.03 %,
# leaving room under the 0.1 % that a tone's peak is held to.
ATTENUATION_DB = 70.0
# Its transition band, as a fraction of the cutoff.
TRANSITION_FRACTION = 0.2
# Points on its passband, where it undoes the discriminator's droop.
PASSBAND_POINTS = 64
# How much finer than firwin2's default its frequency grid is: at the
# default, the step at the band's edge falls between grid points and the
# passband droops 0.5 % at its edge for some widths.
GRID_OVERSAMPLING = 8
# The most audio bandwidth a sample rate takes, as a fraction of it: a
# tone at a sixteenth of the rate has 16 samples a period, and its peak
# is found between them to 0.06 % (at a tenth, 0.35 %).
MAX_BANDWIDTH_FRACTION = 1 / 16
# Land mobile de-emphasis, and the tone its gain is stated relative to.
DEEMPHASIS_S = 750e-6
REFERENCE_TONE_HZ = 1000.0
# What select_channel() passes flat, the transition either side of that, and
# the least sample rate it gives: enough for 15 kHz of audio.
CHANNEL_WIDTH_HZ = 50e3
CHANNEL_TRANSITION_HZ = 15e3
CHANNEL_RATE_HZ = 240e3
# What audio() keeps, and the least sample rate it gives.
AUDIO_LOWPASS_HZ = 7.5e3
AUDIO_RATE_HZ = 48e3


def select_channel(
    iq: npt.NDArray[np.complexfloating],
    sample_rate: float,
    center_hz: float,
    *,
    width_hz: float = CHANNEL_WIDTH_HZ,
) -> tuple[npt.NDArray[np.complex128], float]:
    """
    The I/Q of one channel, center_hz moved to 0 Hz, and its sample rate:
    the one given over a whole number, and no less than CHANNEL_RATE_HZ
    unless that one is.

    A discriminator follows the strongest signal it is given, wherever that
    is, so anything else received must be taken out before it.  The channel
    is flat over width_hz and ATTENUATION_DB down CHANNEL_TRANSITION_HZ
    past its edges.  A signal inside it stays: level_variation() shows one.

    Raises ValueError if the channel does not fit in the sample rate, or
    the record is shorter than the filter.
    """
    edge = width_hz / 2 + CHANNEL_TRANSITION_HZ
    if abs(center_hz) + edge > sample_rate / 2:
        raise ValueError(
            f"a {width_hz} Hz channel at {center_hz} Hz does not fit in"
            f" {sample_rate} Hz"
        )
    numtaps, beta = scipy.signal.kaiserord(
        ATTENUATION_DB, CHANNEL_TRANSITION_HZ / (sample_rate / 2)
    )
    numtaps |= 1
    if len(iq) < numtaps:
        raise ValueError(
            f"{len(iq)} samples is too short for the {numtaps}-tap channel filter"
        )
    taps = scipy.signal.firwin(
        numtaps,
        (width_hz + CHANNEL_TRANSITION_HZ) / 2,
        window=("kaiser", beta),
        fs=sample_rate,
    )
    step = max(1, int(sample_rate // CHANNEL_RATE_HZ))
    shifted = iq * np.exp(-2j * np.pi * center_hz / sample_rate * np.arange(len(iq)))
    channel = scipy.signal.oaconvolve(shifted, taps, mode="valid")[::step]
    return np.asarray(channel, np.complex128), sample_rate / step


def level_variation(iq: npt.NDArray[np.complexfloating]) -> float:
    """
    The furthest the level goes from its median, as a fraction of it.

    FM leaves a carrier's level steady, so this is noise or another signal:
    one a tenth of the carrier's amplitude makes it 0.1.
    """
    level = np.abs(iq)
    median = float(np.median(level))
    return float(np.max(np.abs(level - median))) / median


def discriminate(
    iq: npt.NDArray[np.complexfloating], sample_rate: float
) -> npt.NDArray[np.float64]:
    """
    Returns the instantaneous frequency, in Hz, between consecutive samples.

    The phase step from each sample to the next, scaled by the sample rate,
    so deviation needs no calibration: only flat filters before this and an
    accurate sample clock.  The result is one sample shorter than iq.  A
    step is taken to be less than half a turn, so the deviation and offset
    together must stay below half the sample rate.

    Each step is the mean frequency over its interval, so a tone of f Hz
    comes out scaled by sinc(f / sample_rate), as sin(x) / x: 0.7 % low
    for 3 kHz at 48 kHz.  measure_deviation() corrects for it.
    """
    steps = np.angle(iq[1:] * np.conj(iq[:-1]))
    frequency: npt.NDArray[np.float64] = steps * (sample_rate / (2 * np.pi))
    return frequency


def _lowpass_taps(sample_rate: float, cutoff_hz: float) -> npt.NDArray[np.float64]:
    nyquist = sample_rate / 2
    width = TRANSITION_FRACTION * cutoff_hz
    most = MAX_BANDWIDTH_FRACTION * sample_rate
    if not 0 < cutoff_hz <= most:
        raise ValueError(
            f"audio bandwidth {cutoff_hz} Hz does not fit: at {sample_rate} Hz"
            f" it is at most {most} Hz, a sixteenth of the rate"
        )
    numtaps, beta = scipy.signal.kaiserord(ATTENUATION_DB, width / nyquist)
    # Odd, so the filter delays by a whole number of samples.
    numtaps |= 1
    # The inverse of the discriminator's sinc droop, stepping to nothing
    # in the middle of the transition band: the window widens the step to
    # the whole band, and leaves the passband flat to its edge.
    edge = cutoff_hz + width / 2
    passband = np.linspace(0.0, edge, PASSBAND_POINTS)
    taps: npt.NDArray[np.float64] = scipy.signal.firwin2(
        numtaps,
        [*passband, edge, nyquist],
        [*(1 / np.sinc(passband / sample_rate)), 0.0, 0.0],
        nfreqs=GRID_OVERSAMPLING * 2 ** math.ceil(math.log2(numtaps)) + 1,
        window=("kaiser", beta),
        fs=sample_rate,
    )
    return taps


def _peak(audio: npt.NDArray[np.float64]) -> float:
    """
    The largest value audio reaches, between samples as well as on them:
    the vertex of the parabola through the largest sample and its
    neighbors, within 0.06 % of a tone's peak at up to a sixteenth of the
    sample rate.  At either end of the record there is no parabola, and
    the sample is taken as it is.
    """
    k = int(np.argmax(audio))
    if not 0 < k < len(audio) - 1:
        return float(audio[k])
    before, at, after = audio[k - 1 : k + 2]
    curvature = before - 2 * at + after
    if curvature >= 0:
        return float(at)
    return float(at - (after - before) ** 2 / (8 * curvature))


@dataclass(frozen=True)
class Deviation:
    """
    An FM signal's carrier offset and peak deviation.

    The peaks are measured from the offset, each as a magnitude, after an
    audio low-pass of audio_bandwidth_hz, and held over the whole record:
    a tone below the audio bandwidth reads within 0.1 % of its deviation.
    Noise in the audio band adds to the peaks.
    """

    offset_hz: float
    peak_positive_hz: float
    peak_negative_hz: float
    audio_bandwidth_hz: float


def demodulate(
    iq: npt.NDArray[np.complexfloating], sample_rate: float, audio_bandwidth_hz: float
) -> tuple[float, npt.NDArray[np.float64]]:
    """The carrier's offset, and the frequency about it, low-passed."""
    frequency = discriminate(iq, sample_rate)
    offset = float(np.average(frequency, weights=np.hanning(len(frequency))))
    taps = _lowpass_taps(sample_rate, audio_bandwidth_hz)
    if len(frequency) < len(taps):
        raise ValueError(
            f"{len(iq)} samples is too short for the {len(taps)}-tap audio"
            f" low-pass at {sample_rate} Hz"
        )
    audio = scipy.signal.oaconvolve(frequency - offset, taps, mode="valid")
    return offset, audio


def audio(
    iq: npt.NDArray[np.complexfloating], sample_rate: float
) -> tuple[npt.NDArray[np.float64], float]:
    """The demodulated audio up to AUDIO_LOWPASS_HZ, and its sample rate:
    the I/Q's over a whole number, and no less than AUDIO_RATE_HZ."""
    _, demodulated = demodulate(iq, sample_rate, AUDIO_LOWPASS_HZ)
    step = int(sample_rate // AUDIO_RATE_HZ)
    return demodulated[::step], sample_rate / step


def measure_deviation(
    iq: npt.NDArray[np.complexfloating],
    sample_rate: float,
    *,
    audio_bandwidth_hz: float,
) -> Deviation:
    """
    Measures carrier offset and peak deviation.

    The offset is the mean instantaneous frequency, weighted by a Hann
    window.  A plain mean would take in the part period of each tone that
    a record seldom holds whole, up to deviation / (2 pi tone T) over T
    seconds: 10 Hz for 2 kHz at 61 Hz over 0.5 s, shifting both peaks by
    that.  The window's leakage falls as the cube of the periods held: a
    tone with ten periods in the record adds up to 0.03 % of its
    deviation, one with twenty 0.004 %.

    Only outputs of the low-pass that see a full set of samples are used,
    so the record must be longer than the filter; the filter start-up is
    discarded rather than measured.

    Raises ValueError if the audio bandwidth is more than a sixteenth of
    the sample rate, or the record is too short for the filter.
    """
    offset, audio = demodulate(iq, sample_rate, audio_bandwidth_hz)
    return Deviation(
        offset_hz=offset,
        peak_positive_hz=_peak(audio),
        peak_negative_hz=_peak(-audio),
        audio_bandwidth_hz=audio_bandwidth_hz,
    )


@dataclass(frozen=True)
class BlockPeaks:
    """Peak deviation, each block's measured from the record's offset."""

    positive_hz: npt.NDArray[np.float64]
    negative_hz: npt.NDArray[np.float64]


def measure_block_peaks(
    iq: npt.NDArray[np.complexfloating],
    sample_rate: float,
    *,
    audio_bandwidth_hz: float,
    block_s: float,
) -> BlockPeaks:
    """
    Measures peak deviation in consecutive blocks, as measure_deviation()
    does over the whole record.  The largest block is a peak hold; the
    median does not grow with the record's length under noise.  What is
    left over at the end, short of a block, is not used.

    Raises ValueError as measure_deviation() does, and if the record holds
    no whole block.
    """
    _, audio = demodulate(iq, sample_rate, audio_bandwidth_hz)
    size = round(block_s * sample_rate)
    count = len(audio) // size
    if count == 0:
        raise ValueError(f"{len(iq)} samples hold no block of {block_s} s")
    blocks = audio[: count * size].reshape(count, size)
    return BlockPeaks(
        positive_hz=np.array([_peak(block) for block in blocks]),
        negative_hz=np.array([_peak(-block) for block in blocks]),
    )


@dataclass(frozen=True)
class AudioSpectrum:
    """The power spectral density of an FM signal's instantaneous
    frequency, in Hz^2 per Hz, free of the discriminator's droop."""

    frequencies_hz: npt.NDArray[np.float64]
    density: npt.NDArray[np.float64]

    def rms_hz(self, low_hz: float, high_hz: float, *, deemphasis: bool) -> float:
        """The RMS deviation from low_hz to high_hz.  With de-emphasis it
        is relative to REFERENCE_TONE_HZ, which passes unchanged."""
        f = self.frequencies_hz
        band = (f >= low_hz) & (f <= high_hz)
        density = self.density[band]
        if deemphasis:
            density = density * deemphasis_power(f[band])
        return math.sqrt(float(np.sum(density)) * float(f[1] - f[0]))


def deemphasis_power(
    frequency_hz: npt.NDArray[np.float64],
) -> npt.NDArray[np.float64]:
    """The de-emphasis filter's power gain, 1 at REFERENCE_TONE_HZ."""
    corner = 2 * np.pi * DEEMPHASIS_S
    gain: npt.NDArray[np.float64] = (1 + (corner * REFERENCE_TONE_HZ) ** 2) / (
        1 + (corner * frequency_hz) ** 2
    )
    return gain


def measure_audio_spectrum(
    iq: npt.NDArray[np.complexfloating], sample_rate: float, *, resolution_hz: float
) -> AudioSpectrum:
    """
    Measures the spectrum of a signal's instantaneous frequency.

    Averaged over Hann windows of 1 / resolution_hz seconds, half
    overlapped, each less its mean, so the carrier's offset and slow drift
    are left out.  Good from about three times resolution_hz up.

    The signal is not filtered first, so its noise over the whole of
    sample_rate must be well under the carrier, or clicks add to it.

    Raises ValueError if the record is shorter than one window.
    """
    frequency = discriminate(iq, sample_rate)
    window = round(sample_rate / resolution_hz)
    if len(frequency) < window:
        raise ValueError(f"{len(iq)} samples is shorter than a {window}-sample window")
    frequencies, density = scipy.signal.welch(frequency, sample_rate, nperseg=window)
    return AudioSpectrum(frequencies, density / np.sinc(frequencies / sample_rate) ** 2)


def sinad_limit_db(deviation_hz: float, residual_rms_hz: float) -> float:
    """The SINAD, (S+N+D)/(N+D), that a residual allows a clean tone of
    the given peak deviation."""
    return 10 * math.log10(1 + deviation_hz**2 / 2 / residual_rms_hz**2)
