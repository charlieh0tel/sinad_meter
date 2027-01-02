#
# Phase 2 item 3 of TEST_PLAN.md: the SMB100A's actual FM deviation, from
# the carrier's first Bessel null.
#
# The deviation is stepped through the null.  At each step the SSA reads
# the carrier, and the SDR captures I/Q whose lines are fitted by Bessel
# functions: two measurements of the same signal, neither using our
# demodulator.
#

import argparse
import math
import sys
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import scipy.optimize
import scipy.special
from ee_instruments import (
    config,
    rs_smb100a,
    siglent_ssa3000x,
    siglent_ssa3000x_base,
)
from ee_instruments.spectrum_analyzer import CenterSpan, Detector, Sweep

import fm
import level_sweep
import sdr
import setup_a

LEVEL_DBM = -10.0
# The first zero of J0: the index of modulation at the null.
NULL_INDEX = float(scipy.special.jn_zeros(0, 1)[0])
# The deviation's steps, as fractions of the nominal.
STEPS = tuple(float(step) for step in np.linspace(-0.01, 0.01, 11))
# The lines fitted in the I/Q: the carrier and, either side, this many
# more than the index of modulation.
EXTRA_LINES = 4

# The SSA finds the carrier in the wide span, as the two instruments' own
# references may differ by parts in 10^7, and measures it in the narrow.
FIND_SPAN_HZ = 5000.0
FIND_RBW_HZ = 30.0
REFERENCE_DBM = -20.0
ATTENUATION_DB = 10
# With RF off the SSA must read no more than this: 20 dB under the carrier
# 0.1 % off the null.
MAX_LEAKAGE_DBM = -100.0
CAPTURE_TRIES = 3
# The bench's carriers are strong enough that their level stays within 0.4 %;
# a burst 200 kHz away at 2.5 times the carrier left 8 % in the channel.
MAX_LEVEL_VARIATION = 0.02
# The unmodulated carrier at the SSA: 12 dB under LEVEL_DBM, nominal, and
# up to this much from that by cable loss.  Further off, it was not found.
CARRIER_DBM = -22.0
CARRIER_TOLERANCE_DB = 10.0
# How far the fitted scale may be from 1.
SCALE_TOLERANCE = 0.02


@dataclass(frozen=True)
class Null:
    """A null of the carrier to step through, and how finely to look."""

    tone_hz: float
    # The zero of J0, as an index of modulation.
    index: float = NULL_INDEX
    span_hz: float = 500.0
    rbw_hz: float = 30.0
    # The carrier is the trace's largest point this close to where it was
    # found unmodulated.
    carrier_half_hz: float = 10.0
    samples: int = 1 << 18

    @property
    def deviation_hz(self) -> float:
        return self.index * self.tone_hz


def first_null(deviation_hz: float) -> Null:
    """The first null, by the tone that puts it at a deviation."""
    return Null(tone_hz=round(deviation_hz / NULL_INDEX, 1))


# Carrier, and the deviations the plan uses there.
NULLS = (
    (146.52e6, (first_null(3000.0), first_null(5000.0))),
    (927e6, (first_null(1500.0), first_null(2500.0))),
)

# Sets FM by a tone at a rate and deviation, returning the deviation set.
Modulate = Callable[[rs_smb100a.RhodeSchwarzSMB100A, float, float], float]


@dataclass(frozen=True)
class NullFit:
    # Actual deviation over that set, less one, and its standard error.
    error: float
    uncertainty: float
    # The carrier's amplitude against theory, which should be 1.
    scale: float
    # What is left at the null, relative to the unmodulated carrier.
    floor: float


def fit_null(
    index_set: npt.NDArray[np.float64],
    amplitude: npt.NDArray[np.float64],
    null_index: float = NULL_INDEX,
) -> NullFit:
    """Fits J0 to a carrier's amplitude, relative to the unmodulated one,
    at each index of modulation set.  The fit is to power, which needs no
    sign, and has a constant for what does not null.

    Raises BenchError if the amplitudes do not follow J0."""

    def model(
        index: npt.NDArray[np.float64], error: float, scale: float, floor: float
    ) -> npt.NDArray[np.float64]:
        carrier = np.asarray(scipy.special.j0(index * (1 + error)), np.float64)
        return scale**2 * carrier**2 + floor

    # Start from the lowest point.  The weights make the amplitudes, not
    # the powers, equally uncertain.
    start = null_index / float(index_set[np.argmin(amplitude)]) - 1
    try:
        values, covariance = scipy.optimize.curve_fit(
            model, index_set, amplitude**2, p0=(start, 1.0, 0.0), sigma=amplitude
        )
    except RuntimeError as error:  # It did not converge.
        raise setup_a.BenchError(f"no null in the carrier: {error}") from error
    if not (np.all(np.isfinite(covariance)) and abs(values[1] - 1) <= SCALE_TOLERANCE):
        raise setup_a.BenchError(f"no null in the carrier: scale {values[1]:.3f}")
    return NullFit(
        error=float(values[0]),
        uncertainty=math.sqrt(float(covariance[0, 0])),
        scale=float(values[1]),
        floor=math.sqrt(max(float(values[2]), 0.0)),
    )


def line_index(
    iq: npt.NDArray[np.complexfloating],
    sample_rate: float,
    tone_hz: float,
    near: float = NULL_INDEX,
) -> float:
    """The index of modulation by one tone, known to be near `near`, fitted
    to the powers of the carrier and its sidebands: amplitudes have a kink
    at the null, which stops the fit."""
    steps = fm.discriminate(iq, sample_rate)
    carrier_hz = float(np.average(steps, weights=np.hanning(len(steps))))
    window = np.hanning(len(iq))
    radians = 2 * np.pi * np.arange(len(iq)) / sample_rate
    at_dc = iq * window * np.exp(-1j * carrier_hz * radians)
    # Each line is brought to DC from the one before: one exponential for
    # all of them, where one each takes most of a run's time.
    side_lines = math.ceil(near) + EXTRA_LINES
    orders = np.arange(-side_lines, side_lines + 1)
    step = np.exp(-1j * tone_hz * radians)
    shifted = at_dc * np.conj(step) ** side_lines
    found = []
    for _ in orders:
        found.append(abs(np.sum(shifted)))
        shifted *= step
    lines = np.array(found) / np.sum(window)

    def model(
        order: npt.NDArray[np.int_], index: float, scale: float
    ) -> npt.NDArray[np.float64]:
        amplitude = np.asarray(scipy.special.jv(order, index), np.float64)
        return scale * amplitude**2

    values, _ = scipy.optimize.curve_fit(
        model, orders, lines**2, p0=(near, float(np.sum(lines**2)))
    )
    return float(values[0])


@contextmanager
def analyzer() -> Generator[siglent_ssa3000x.SiglentSSA3000X, None, None]:
    """The SSA, preset before and after, and left sweeping."""
    resource = config.Config.load().optional_string("siglent_ssa3000x", "resource")
    if resource is None:
        raise setup_a.BenchError("no [siglent_ssa3000x] resource in the config")
    with siglent_ssa3000x.SiglentSSA3000X.at(resource) as ssa:
        try:
            ssa.preset()
            yield ssa
        finally:
            ssa.preset()
            ssa.set(siglent_ssa3000x_base.CONTINUOUS.command(True))
            print("SSA left preset")


def tune_analyzer(
    ssa: siglent_ssa3000x.SiglentSSA3000X,
    center_hz: float,
    span_hz: float,
    rbw_hz: float,
) -> None:
    ssa.set_sweep(
        Sweep(
            frequency=CenterSpan(center_hz=center_hz, span_hz=span_hz),
            reference_level_dBm=REFERENCE_DBM,
            detector=Detector.POSITIVE_PEAK,
            attenuation_dB=ATTENUATION_DB,
            resolution_bandwidth_hz=rbw_hz,
            video_bandwidth_hz=rbw_hz,
        )
    )


def read_carrier(
    ssa: siglent_ssa3000x.SiglentSSA3000X, near_hz: float, half_hz: float
) -> tuple[float, float]:
    """The largest point of a new sweep within half_hz of near_hz, as its
    frequency and level in dBm."""
    ssa.take_sweep()
    trace = ssa.trace()
    return max(
        (
            (hz, dbm)
            for hz, dbm in zip(trace.frequencies_hz, trace.amplitudes, strict=True)
            if abs(hz - near_hz) <= half_hz
        ),
        key=lambda point: point[1],
    )


def find_carrier(
    ssa: siglent_ssa3000x.SiglentSSA3000X, frequency_hz: float
) -> tuple[float, float]:
    """The carrier's frequency and level, looked for near frequency_hz."""
    tune_analyzer(ssa, frequency_hz, FIND_SPAN_HZ, FIND_RBW_HZ)
    return read_carrier(ssa, frequency_hz, FIND_SPAN_HZ / 2)


def capture(rx: sdr.Receiver, samples: int) -> npt.NDArray[np.complex64]:
    """I/Q from the one channel, which did not overload the SDR.  Bursts from
    elsewhere do at times near 927 MHz, so an overload is captured again,
    CAPTURE_TRIES in all."""
    for _ in range(CAPTURE_TRIES):
        [iq] = rx.capture(samples)
        peak = float(np.max(np.abs(iq.view(np.float32))))
        if peak <= level_sweep.MAX_PEAK:
            return iq
        print(f"capture dropped: peak {peak:.2f} of full scale", file=sys.stderr)
    raise setup_a.BenchError(f"overload in all of {CAPTURE_TRIES} captures")


def capture_channel(
    rx: sdr.Receiver, samples: int
) -> tuple[npt.NDArray[np.complex128], float]:
    """The carrier's channel, at 0 Hz, and its sample rate.  A capture with
    another signal in the channel is reported and taken again, as capture()
    does for an overload."""
    for _ in range(CAPTURE_TRIES):
        iq, rate = fm.select_channel(
            capture(rx, samples), level_sweep.SAMPLE_RATE, level_sweep.TUNING_OFFSET_HZ
        )
        if (variation := fm.level_variation(iq)) <= MAX_LEVEL_VARIATION:
            return iq, rate
        print(
            f"capture dropped: level varies {variation:.1%}, another signal?",
            file=sys.stderr,
        )
    raise setup_a.BenchError(f"level unsteady in all of {CAPTURE_TRIES} captures")


def measure_null(
    gen: rs_smb100a.RhodeSchwarzSMB100A,
    ssa: siglent_ssa3000x.SiglentSSA3000X,
    rx: sdr.Receiver,
    frequency_hz: float,
    null: Null,
    modulate: Modulate,
) -> NullFit:
    tone_hz = null.tone_hz
    modulate(gen, tone_hz, 0.0)
    found_hz, _ = find_carrier(ssa, frequency_hz)
    tune_analyzer(ssa, found_hz, null.span_hz, null.rbw_hz)
    carrier_hz, unmodulated_dbm = read_carrier(ssa, found_hz, null.span_hz / 2)
    if abs(unmodulated_dbm - CARRIER_DBM) > CARRIER_TOLERANCE_DB:
        raise setup_a.BenchError(
            f"SSA reads the carrier at {unmodulated_dbm:.1f} dBm, not {CARRIER_DBM}"
        )
    print(
        f"{frequency_hz / 1e6:g} MHz, {null.deviation_hz:.1f} Hz by {tone_hz} Hz:"
        f" unmodulated {unmodulated_dbm:.2f} dBm at {carrier_hz - frequency_hz:+.1f} Hz"
    )

    def iq_error(deviation_hz: float) -> float:
        iq = capture(rx, null.samples)
        index = line_index(iq, level_sweep.SAMPLE_RATE, tone_hz, null.index)
        return index * tone_hz / deviation_hz - 1

    # The steps are centered on the null, by a first look with the SDR.
    center_hz = null.deviation_hz / (
        1 + iq_error(modulate(gen, tone_hz, round(null.deviation_hz, 1)))
    )
    set_hz, levels_db, iq_errors = [], [], []
    for step in STEPS:
        deviation_hz = modulate(gen, tone_hz, round(center_hz * (1 + step), 1))
        _, dbm = read_carrier(ssa, carrier_hz, null.carrier_half_hz)
        set_hz.append(deviation_hz)
        levels_db.append(dbm - unmodulated_dbm)
        iq_errors.append(iq_error(deviation_hz))
        print(
            f"  set {deviation_hz:7.1f} Hz  carrier {levels_db[-1]:6.2f} dB"
            f"  I/Q {iq_errors[-1]:+.3%}"
        )
    fit = fit_null(
        np.array(set_hz) / tone_hz, 10 ** (np.array(levels_db) / 20), null.index
    )
    spread = float(np.std(iq_errors, ddof=1))
    print(
        f"  SSA null: deviation {fit.error:+.3%} +/- {fit.uncertainty:.3%} of that"
        f" set, scale {fit.scale:.4f}, floor {fit.floor:.1e}\n"
        f"  I/Q lines: {float(np.mean(iq_errors)):+.3%}, spread {spread:.3%}"
    )
    return fit


@contextmanager
def receiving(
    gen: rs_smb100a.RhodeSchwarzSMB100A,
    ssa: siglent_ssa3000x.SiglentSSA3000X | None,
    frequency_hz: float,
    sdr_args: str,
    clock_source: str = setup_a.SDR_CLOCK,
) -> Generator[sdr.Receiver, None, None]:
    """The SDR receiving the SMB100A, whose RF is on only meanwhile, once
    the SSA has shown that nothing else is at frequency_hz.  With no SSA, as
    when it is not in spectrum mode, that is not checked."""
    tuning = sdr.Tuning(
        frequency_hz - level_sweep.TUNING_OFFSET_HZ,
        level_sweep.SAMPLE_RATE,
        level_sweep.GAIN_DB,
    )
    with sdr.Receiver(
        sdr_args, [sdr.Channel(0, "RX2")], tuning, clock_source=clock_source
    ) as rx:
        gen.set_frequency(frequency_hz)
        setup_a.set_level(gen, LEVEL_DBM)
        # With the SDR receiving, as it will be.
        rx.capture(level_sweep.SAMPLES)
        if ssa is None:
            print(f"{frequency_hz / 1e6:g} MHz, RF off: not checked")
        else:
            _, leakage_dbm = find_carrier(ssa, frequency_hz)
            print(f"{frequency_hz / 1e6:g} MHz, RF off: {leakage_dbm:.1f} dBm")
            if leakage_dbm > MAX_LEAKAGE_DBM:
                raise setup_a.BenchError("too much signal with RF off")
        try:
            gen.set_output(True)
            yield rx
        finally:
            gen.set_output(False)
            gen.set_fm_off()


def internal_fm(
    gen: rs_smb100a.RhodeSchwarzSMB100A, tone_hz: float, deviation_hz: float
) -> float:
    gen.set_fm(rate_hz=tone_hz, deviation_hz=deviation_hz)
    return gen.fm().deviation_hz


def run(sdr_args: str, plan: Sequence[tuple[float, Sequence[Null]]]) -> None:
    with setup_a.generator() as gen, analyzer() as ssa:
        for frequency_hz, nulls in plan:
            with receiving(gen, ssa, frequency_hz, sdr_args) as rx:
                for null in nulls:
                    measure_null(gen, ssa, rx, frequency_hz, null, internal_fm)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Measure the SMB100A's FM deviation by Bessel nulls."
    )
    parser.add_argument("--sdr", default=setup_a.SDR_ARGS, help="SoapySDR device args")
    run(parser.parse_args().sdr, NULLS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
