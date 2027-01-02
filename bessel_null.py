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
from collections.abc import Generator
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
# Carrier, and the deviations the plan uses there.
DEVIATIONS_HZ = ((146.52e6, (3000.0, 5000.0)), (927e6, (1500.0, 2500.0)))
# The deviation's steps, as fractions of the nominal.
STEPS = tuple(float(step) for step in np.linspace(-0.01, 0.01, 11))
SAMPLES = 1 << 18
# The lines fitted in the I/Q: the carrier and this many either side.
SIDE_LINES = 6

# The SSA finds the carrier in the wide span, as the two instruments' own
# references may differ by parts in 10^7, and measures it in the narrow.
FIND_SPAN_HZ = 5000.0
SPAN_HZ = 500.0
RBW_HZ = 30.0
REFERENCE_DBM = -20.0
ATTENUATION_DB = 10
# The carrier is the trace's largest point this close to where it was
# found unmodulated.
CARRIER_HALF_HZ = 10.0
# With RF off the SSA must read no more than this: 20 dB under the carrier
# 0.1 % off the null.
MAX_LEAKAGE_DBM = -100.0
# The unmodulated carrier at the SSA: 12 dB under LEVEL_DBM, nominal, and
# up to this much from that by cable loss.  Further off, it was not found.
CARRIER_DBM = -22.0
CARRIER_TOLERANCE_DB = 10.0
# How far the fitted scale may be from 1.
SCALE_TOLERANCE = 0.02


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
    index_set: npt.NDArray[np.float64], amplitude: npt.NDArray[np.float64]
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
    start = NULL_INDEX / float(index_set[np.argmin(amplitude)]) - 1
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
    iq: npt.NDArray[np.complexfloating], sample_rate: float, tone_hz: float
) -> float:
    """The index of modulation by one tone, fitted to the carrier's and
    SIDE_LINES sidebands' powers either side: amplitudes have a kink at the
    null, which stops the fit.  Good near NULL_INDEX."""
    steps = fm.discriminate(iq, sample_rate)
    carrier_hz = float(np.average(steps, weights=np.hanning(len(steps))))
    window = np.hanning(len(iq))
    seconds = np.arange(len(iq)) / sample_rate
    orders = np.arange(-SIDE_LINES, SIDE_LINES + 1)
    lines = np.array(
        [
            abs(
                np.vdot(
                    np.exp(2j * np.pi * (carrier_hz + order * tone_hz) * seconds),
                    iq * window,
                )
            )
            for order in orders
        ]
    ) / np.sum(window)

    def model(
        order: npt.NDArray[np.int_], index: float, scale: float
    ) -> npt.NDArray[np.float64]:
        amplitude = np.asarray(scipy.special.jv(order, index), np.float64)
        return scale * amplitude**2

    values, _ = scipy.optimize.curve_fit(
        model, orders, lines**2, p0=(NULL_INDEX, float(np.sum(lines**2)))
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
    ssa: siglent_ssa3000x.SiglentSSA3000X, center_hz: float, span_hz: float
) -> None:
    ssa.set_sweep(
        Sweep(
            frequency=CenterSpan(center_hz=center_hz, span_hz=span_hz),
            reference_level_dBm=REFERENCE_DBM,
            detector=Detector.POSITIVE_PEAK,
            attenuation_dB=ATTENUATION_DB,
            resolution_bandwidth_hz=RBW_HZ,
            video_bandwidth_hz=RBW_HZ,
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


def measure_null(
    gen: rs_smb100a.RhodeSchwarzSMB100A,
    ssa: siglent_ssa3000x.SiglentSSA3000X,
    rx: sdr.Receiver,
    frequency_hz: float,
    nominal_hz: float,
) -> None:
    tone_hz = round(nominal_hz / NULL_INDEX, 1)
    gen.set_fm(rate_hz=tone_hz, deviation_hz=0.0)
    tune_analyzer(ssa, frequency_hz, FIND_SPAN_HZ)
    found_hz, _ = read_carrier(ssa, frequency_hz, FIND_SPAN_HZ / 2)
    tune_analyzer(ssa, found_hz, SPAN_HZ)
    carrier_hz, unmodulated_dbm = read_carrier(ssa, found_hz, SPAN_HZ / 2)
    if abs(unmodulated_dbm - CARRIER_DBM) > CARRIER_TOLERANCE_DB:
        raise setup_a.BenchError(
            f"SSA reads the carrier at {unmodulated_dbm:.1f} dBm, not {CARRIER_DBM}"
        )
    print(
        f"{frequency_hz / 1e6:g} MHz, {nominal_hz:g} Hz by {gen.fm().rate_hz} Hz:"
        f" unmodulated {unmodulated_dbm:.2f} dBm at {carrier_hz - frequency_hz:+.1f} Hz"
    )
    set_hz, levels_db, iq_errors = [], [], []
    for step in STEPS:
        gen.set_fm(rate_hz=tone_hz, deviation_hz=round(nominal_hz * (1 + step), 1))
        deviation_hz = gen.fm().deviation_hz
        _, dbm = read_carrier(ssa, carrier_hz, CARRIER_HALF_HZ)
        [iq] = rx.capture(SAMPLES)
        if (peak := float(np.max(np.abs(iq.view(np.float32))))) > level_sweep.MAX_PEAK:
            raise setup_a.BenchError(f"peak {peak:.2f} of full scale: overload")
        index = line_index(iq, level_sweep.SAMPLE_RATE, tone_hz)
        set_hz.append(deviation_hz)
        levels_db.append(dbm - unmodulated_dbm)
        iq_errors.append(index * tone_hz / deviation_hz - 1)
        print(
            f"  set {deviation_hz:7.1f} Hz  carrier {levels_db[-1]:6.2f} dB"
            f"  I/Q {iq_errors[-1]:+.3%}"
        )
    fit = fit_null(np.array(set_hz) / tone_hz, 10 ** (np.array(levels_db) / 20))
    spread = float(np.std(iq_errors, ddof=1))
    print(
        f"  SSA null: deviation {fit.error:+.3%} +/- {fit.uncertainty:.3%} of that"
        f" set, scale {fit.scale:.4f}, floor {fit.floor:.1e}\n"
        f"  I/Q lines: {float(np.mean(iq_errors)):+.3%}, spread {spread:.3%}"
    )


def run(sdr_args: str) -> None:
    with setup_a.generator() as gen, analyzer() as ssa:
        try:
            for frequency_hz, deviations_hz in DEVIATIONS_HZ:
                tuning = sdr.Tuning(
                    frequency_hz - level_sweep.TUNING_OFFSET_HZ,
                    level_sweep.SAMPLE_RATE,
                    level_sweep.GAIN_DB,
                )
                with sdr.Receiver(
                    sdr_args,
                    [sdr.Channel(0, "RX2")],
                    tuning,
                    clock_source=setup_a.SDR_CLOCK,
                ) as rx:
                    gen.set_frequency(frequency_hz)
                    setup_a.set_level(gen, LEVEL_DBM)
                    tune_analyzer(ssa, frequency_hz, FIND_SPAN_HZ)
                    # With the SDR receiving, as it will be.
                    rx.capture(SAMPLES)
                    _, leakage_dbm = read_carrier(ssa, frequency_hz, FIND_SPAN_HZ / 2)
                    print(f"{frequency_hz / 1e6:g} MHz, RF off: {leakage_dbm:.1f} dBm")
                    if leakage_dbm > MAX_LEAKAGE_DBM:
                        raise setup_a.BenchError("too much signal with RF off")
                    gen.set_output(True)
                    for nominal_hz in deviations_hz:
                        measure_null(gen, ssa, rx, frequency_hz, nominal_hz)
                    gen.set_output(False)
        finally:
            gen.set_output(False)
            gen.set_fm_off()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Measure the SMB100A's FM deviation by Bessel nulls."
    )
    parser.add_argument("--sdr", default=setup_a.SDR_ARGS, help="SoapySDR device args")
    run(parser.parse_args().sdr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
