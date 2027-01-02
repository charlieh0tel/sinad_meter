import numpy as np
import numpy.typing as npt
import pytest

import fm

SAMPLE_RATE = 240e3
# Whole periods of every tone used below, so the offset is exact.
DURATION_S = 0.5
WIDE_AUDIO_HZ = 15e3


def fm_iq(
    tones: list[tuple[float, float]],
    *,
    offset_hz: float = 0.0,
    sample_rate: float = SAMPLE_RATE,
    duration_s: float = DURATION_S,
    phase_rad: float = 0.0,
) -> npt.NDArray[np.complex128]:
    """
    Unit-amplitude FM at offset_hz, each (tone Hz, deviation Hz) a cosine
    in frequency: all peak together at t = 0 and at every common period.

    The phase is the exact integral of the frequency, so the answers are
    known: deviation dev at tone fm is a phase of (dev / fm) sin(2 pi fm t).
    There is one sample more than duration_s holds, so the steps between
    samples span duration_s exactly.  phase_rad starts every tone there
    instead, so the peaks fall between samples.
    """
    t = np.arange(round(sample_rate * duration_s) + 1) / sample_rate
    phase = 2 * np.pi * offset_hz * t
    for tone_hz, deviation_hz in tones:
        phase += (deviation_hz / tone_hz) * np.sin(2 * np.pi * tone_hz * t + phase_rad)
    iq: npt.NDArray[np.complex128] = np.exp(1j * phase)
    return iq


def test_discriminate_gives_a_steady_carrier_its_frequency() -> None:
    frequency = fm.discriminate(fm_iq([], offset_hz=1234.5), SAMPLE_RATE)
    assert len(frequency) == round(SAMPLE_RATE * DURATION_S)
    np.testing.assert_allclose(frequency, 1234.5, rtol=1e-9)


def test_discriminate_is_independent_of_amplitude() -> None:
    iq = fm_iq([(1e3, 3e3)])
    np.testing.assert_allclose(
        fm.discriminate(0.001 * iq, SAMPLE_RATE),
        fm.discriminate(iq, SAMPLE_RATE),
        atol=1e-6,
    )


@pytest.mark.parametrize("deviation_hz", [1.5e3, 2.5e3, 3e3, 5e3])
def test_each_deviation_reads_within_a_tenth_of_a_percent(
    deviation_hz: float,
) -> None:
    result = fm.measure_deviation(
        fm_iq([(1e3, deviation_hz)]), SAMPLE_RATE, audio_bandwidth_hz=WIDE_AUDIO_HZ
    )
    assert result.peak_positive_hz == pytest.approx(deviation_hz, rel=1e-3)
    assert result.peak_negative_hz == pytest.approx(deviation_hz, rel=1e-3)
    assert result.offset_hz == pytest.approx(0.0, abs=1e-6)
    assert result.audio_bandwidth_hz == WIDE_AUDIO_HZ


@pytest.mark.parametrize("offset_hz", [-2500.0, 123.4, 4000.0])
def test_offset_is_the_mean_and_the_peaks_are_measured_from_it(
    offset_hz: float,
) -> None:
    result = fm.measure_deviation(
        fm_iq([(1e3, 3e3)], offset_hz=offset_hz),
        SAMPLE_RATE,
        audio_bandwidth_hz=WIDE_AUDIO_HZ,
    )
    assert result.offset_hz == pytest.approx(offset_hz, abs=1e-6)
    assert result.peak_positive_hz == pytest.approx(3e3, rel=1e-3)
    assert result.peak_negative_hz == pytest.approx(3e3, rel=1e-3)


def test_offset_over_part_of_a_period_stays_within_its_bound() -> None:
    # 0.5 s plus a quarter period of the 1 kHz tone: the mean then holds
    # a part period, bounded by deviation / (2 pi tone T).
    duration_s = DURATION_S + 0.25e-3
    result = fm.measure_deviation(
        fm_iq([(1e3, 3e3)], offset_hz=500.0, duration_s=duration_s),
        SAMPLE_RATE,
        audio_bandwidth_hz=WIDE_AUDIO_HZ,
    )
    bound = 3e3 / (2 * np.pi * 1e3 * duration_s)
    assert abs(result.offset_hz - 500.0) <= bound


def test_a_pl_tone_adds_to_the_peak_deviation() -> None:
    # 1 kHz is an odd multiple of 200 Hz, so the two reach their positive
    # peaks together every 5 ms and their negative ones 2.5 ms later.
    result = fm.measure_deviation(
        fm_iq([(1e3, 3e3), (200.0, 500.0)]),
        SAMPLE_RATE,
        audio_bandwidth_hz=WIDE_AUDIO_HZ,
    )
    assert result.peak_positive_hz == pytest.approx(3.5e3, rel=1e-3)
    assert result.peak_negative_hz == pytest.approx(3.5e3, rel=1e-3)


def test_a_tone_above_the_audio_bandwidth_is_left_out() -> None:
    result = fm.measure_deviation(
        fm_iq([(1e3, 3e3), (20e3, 1e3)]),
        SAMPLE_RATE,
        audio_bandwidth_hz=WIDE_AUDIO_HZ,
    )
    assert result.peak_positive_hz == pytest.approx(3e3, rel=1e-3)
    assert result.peak_negative_hz == pytest.approx(3e3, rel=1e-3)


@pytest.mark.parametrize("audio_bandwidth_hz", [0.0, -1.0, 15.1e3, 120e3])
def test_an_audio_bandwidth_that_does_not_fit_is_refused(
    audio_bandwidth_hz: float,
) -> None:
    with pytest.raises(ValueError, match="does not fit"):
        fm.measure_deviation(
            fm_iq([(1e3, 3e3)]), SAMPLE_RATE, audio_bandwidth_hz=audio_bandwidth_hz
        )


def test_a_record_shorter_than_the_filter_is_refused() -> None:
    with pytest.raises(ValueError, match="too short"):
        fm.measure_deviation(
            fm_iq([(1e3, 3e3)], duration_s=1e-3),
            SAMPLE_RATE,
            audio_bandwidth_hz=WIDE_AUDIO_HZ,
        )


@pytest.mark.parametrize("tone_hz", [300.0, 3e3, 10e3, WIDE_AUDIO_HZ])
def test_the_audio_low_pass_is_flat_to_its_edge(tone_hz: float) -> None:
    result = fm.measure_deviation(
        fm_iq([(tone_hz, 2e3)]), SAMPLE_RATE, audio_bandwidth_hz=WIDE_AUDIO_HZ
    )
    assert result.peak_positive_hz == pytest.approx(2e3, rel=1e-3)
    assert result.peak_negative_hz == pytest.approx(2e3, rel=1e-3)


@pytest.mark.parametrize("sample_rate", [48e3, 240e3])
@pytest.mark.parametrize("tone_hz", [67.0, 3e3])
def test_peaks_between_samples_over_part_periods_read_true(
    sample_rate: float, tone_hz: float
) -> None:
    # 0.4871 s holds no whole number of periods of either tone, and the
    # phase puts the peaks between samples: the offset must not take in
    # the part period, nor the peaks miss what falls between samples or
    # the discriminator's droop at 3 kHz (0.7 % at 48 kHz).  3 kHz is the
    # most audio bandwidth 48 kHz takes.
    result = fm.measure_deviation(
        fm_iq(
            [(tone_hz, 2e3)],
            sample_rate=sample_rate,
            duration_s=0.4871,
            phase_rad=1.0,
        ),
        sample_rate,
        audio_bandwidth_hz=3e3,
    )
    assert result.offset_hz == pytest.approx(0.0, abs=0.2)
    assert result.peak_positive_hz == pytest.approx(2e3, rel=1e-3)
    assert result.peak_negative_hz == pytest.approx(2e3, rel=1e-3)


def test_signs_of_an_asymmetric_waveform() -> None:
    # cos x + cos(2x) / 2 peaks at +1.5 and -0.75.
    for sign in (1, -1):
        iq = fm_iq([(1000.0, sign * 2000.0), (2000.0, sign * 1000.0)], offset_hz=500.0)
        result = fm.measure_deviation(iq, SAMPLE_RATE, audio_bandwidth_hz=WIDE_AUDIO_HZ)
        peaks = (result.peak_positive_hz, result.peak_negative_hz)[::sign]
        assert peaks == pytest.approx((3000.0, 1500.0), rel=1e-3)


def test_block_peaks_show_a_burst_in_its_own_block_only() -> None:
    iq = fm_iq([(1000.0, 3000.0)])
    # A phase step at 0.25 s, in the third block of 0.1 s.
    iq[len(iq) // 2 :] *= np.exp(1j)
    peaks = fm.measure_block_peaks(
        iq, SAMPLE_RATE, audio_bandwidth_hz=WIDE_AUDIO_HZ, block_s=0.1
    )
    assert len(peaks.positive_hz) == 4
    assert np.max(peaks.positive_hz) > 4000
    for side in (peaks.positive_hz, peaks.negative_hz):
        assert np.median(side) == pytest.approx(3000.0, rel=1e-3)


def test_no_whole_block_is_refused() -> None:
    with pytest.raises(ValueError, match="no block"):
        fm.measure_block_peaks(
            fm_iq([]), SAMPLE_RATE, audio_bandwidth_hz=WIDE_AUDIO_HZ, block_s=1.0
        )
