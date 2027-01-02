#
# Phase 2 item 1 of TEST_PLAN.md: the SDR's operating point on Setup A.
#
# The SMB100A's unmodulated carrier is swept in level at a fixed SDR gain,
# then the gain is raised at the highest level until the SDR overloads.
# The result is the range of levels, between noise and overload, that
# later runs stay in.
#

import argparse
import csv
import math
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import numpy as np
import numpy.typing as npt
from ee_instruments import rs_smb100a

import sdr
import setup_a
from coupler_check import tone_power_dbfs

FREQUENCIES_HZ = (146.52e6, 927e6)
TUNING_OFFSET_HZ = 250e3
SAMPLE_RATE = 1e6
SAMPLES = 1 << 17
GAIN_DB = 50.0
# The SMB100A's levels: about -82 to -47 dBm at RX2.
LEVELS_DBM = tuple(float(level) for level in range(-40, -4, 5))
# The gains tried at the highest level, until this many of them overload.
GAINS_DB = tuple(float(gain) for gain in range(40, 66, 2))
OVERLOADED_POINTS = 3
# The carrier's band: wide enough for a free-running source at 927 MHz.
HALF_WIDTH_HZ = 5e3
# The channel that noise is stated in.
CHANNEL_HZ = 16e3
# Where the noise is measured: this far from the carrier, clear of DC.
NOISE_OFFSETS_HZ = (30e3, 150e3)
# An I or Q sample at least this far up the scale is clipped.
CLIP_LEVEL = 0.999
# A larger peak than this, of full scale, is taken as overload.  Clipping
# alone misses it: a B210 was 13 dB noisier at a peak of 0.80, and when
# saturated could peak at 0.98.
MAX_PEAK = 0.6


@dataclass(frozen=True)
class Point:
    """One capture's measurements, with the settings it was taken at."""

    frequency_hz: float
    source_dbm: float
    gain_db: float
    carrier_dbfs: float
    # The noise, as if it filled CHANNEL_HZ evenly.
    noise_dbfs: float
    # The largest I or Q sample, of full scale, and the share clipped.
    peak: float
    clipped: float

    @property
    def cnr_db(self) -> float:
        return self.carrier_dbfs - self.noise_dbfs

    @property
    def overloaded(self) -> bool:
        return self.peak > MAX_PEAK


def analyze(
    iq: npt.NDArray[np.complexfloating],
    *,
    frequency_hz: float,
    source_dbm: float,
    gain_db: float,
) -> Point:
    low, high = NOISE_OFFSETS_HZ
    center, half = (low + high) / 2, (high - low) / 2
    noise = sum(
        10 ** (tone_power_dbfs(iq, SAMPLE_RATE, TUNING_OFFSET_HZ + side, half) / 10)
        for side in (-center, center)
    )
    parts = np.maximum(np.abs(iq.real), np.abs(iq.imag))
    return Point(
        frequency_hz=frequency_hz,
        source_dbm=source_dbm,
        gain_db=gain_db,
        carrier_dbfs=tone_power_dbfs(iq, SAMPLE_RATE, TUNING_OFFSET_HZ, HALF_WIDTH_HZ),
        noise_dbfs=10 * math.log10(noise * CHANNEL_HZ / (4 * half)),
        peak=float(np.max(parts)),
        clipped=float(np.mean(parts >= CLIP_LEVEL)),
    )


def sweep_at(
    gen: rs_smb100a.RhodeSchwarzSMB100A, frequency_hz: float, sdr_args: str
) -> list[Point]:
    """The level sweep, then the gain sweep, at one frequency."""
    points: list[Point] = []
    with sdr.Receiver(
        sdr_args,
        [sdr.Channel(0, "RX2")],
        sdr.Tuning(frequency_hz - TUNING_OFFSET_HZ, SAMPLE_RATE, GAIN_DB),
        clock_source=setup_a.SDR_CLOCK,
    ) as rx:
        if (locked := rx.sensor("ref_locked")) != "true":
            raise setup_a.BenchError(f"SDR ref_locked reads {locked}")
        print("SDR:", rx.actual())

        def measure(source_dbm: float, gain_db: float) -> Point:
            [iq] = rx.capture(SAMPLES)
            point = analyze(
                iq, frequency_hz=frequency_hz, source_dbm=source_dbm, gain_db=gain_db
            )
            points.append(point)
            show(point)
            return point

        gen.set_output(False)
        gen.set_frequency(frequency_hz)
        measure(-math.inf, GAIN_DB)
        setup_a.set_level(gen, LEVELS_DBM[0])
        gen.set_output(True)
        for level in LEVELS_DBM:
            setup_a.set_level(gen, level)
            measure(level, GAIN_DB)
        overloaded = 0
        for gain in GAINS_DB:
            rx.set_gain(gain)
            overloaded += measure(LEVELS_DBM[-1], gain).overloaded
            if overloaded == OVERLOADED_POINTS:
                break
        gen.set_output(False)
    return points


def sweep(sdr_args: str) -> list[Point]:
    with setup_a.generator() as gen:
        return [
            point
            for frequency_hz in FREQUENCIES_HZ
            for point in sweep_at(gen, frequency_hz, sdr_args)
        ]


def show(point: Point) -> None:
    print(
        f"{point.frequency_hz / 1e6:7.2f} MHz  source {point.source_dbm:6.1f} dBm"
        f"  gain {point.gain_db:4.1f} dB  carrier {point.carrier_dbfs:6.1f} dBFS"
        f"  C/N {point.cnr_db:5.1f} dB  peak {point.peak:.3f}"
        f"  clipped {point.clipped:.1%}{'  OVERLOAD' if point.overloaded else ''}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sweep Setup A's carrier level and the SDR's gain."
    )
    parser.add_argument("output", type=Path, help="CSV file to write")
    parser.add_argument("--sdr", default=setup_a.SDR_ARGS, help="SoapySDR device args")
    args = parser.parse_args()
    points = sweep(args.sdr)
    with args.output.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, [field.name for field in fields(Point)])
        writer.writeheader()
        writer.writerows(asdict(point) for point in points)
    return 0


if __name__ == "__main__":
    sys.exit(main())
