#
# Phase 2 items 5 and 6 of TEST_PLAN.md: peak deviation, its sign and the
# carrier's offset, by our demodulator, against the nulled SMB100A.
#

import argparse
import sys

import numpy as np
from ee_instruments import keysight_33500b, rs_smb100a
from ee_instruments.function_generator import Function, Load, Waveform

import bessel_null
import external_fm
import fm
import level_sweep
import sdr
import setup_a

# The plan's, for wide and narrow channels.
AUDIO_BANDWIDTHS_HZ = (15e3, 7.5e3)
BLOCK_S = 0.1
SAMPLES = 2 << 20
# cos x + cos(2x) / 2 peaks at +1.5 and -0.75, so at 1 V peak the cosines
# are 2/3 and 1/3 V, and the other peak is half the deviation set.
ASYMMETRIC_V_PEAK = (2 / 3, 1 / 3)
ASYMMETRY = 0.5
COSINE_DEG = 90
STEPS_HZ = (0.0, 1000.0, -1000.0, 0.0)
REPEATS = 3


def show_peaks(rx: sdr.Receiver, positive_hz: float, negative_hz: float) -> None:
    """Prints the peaks' errors against those expected, at each bandwidth,
    by the median and the largest block."""
    iq, rate = bessel_null.capture_channel(rx, SAMPLES)
    for bandwidth_hz in AUDIO_BANDWIDTHS_HZ:
        peaks = fm.measure_block_peaks(
            iq, rate, audio_bandwidth_hz=bandwidth_hz, block_s=BLOCK_S
        )
        sides = (
            ("+", peaks.positive_hz, positive_hz),
            ("-", peaks.negative_hz, negative_hz),
        )
        shown = "   ".join(
            f"{sign}peak {np.median(peak):7.1f} Hz,"
            f" median {np.median(peak) / hz - 1:+.2%}"
            f" largest {np.max(peak) / hz - 1:+.2%}"
            for sign, peak, hz in sides
        )
        print(f"    {bandwidth_hz / 1e3:4g} kHz audio: {shown}")


def set_asymmetric(output: keysight_33500b.Channel) -> None:
    """A 1 kHz cosine and its second harmonic, phase locked, added up in
    the 33512B to 1 V peak: the higher peak is the positive one."""
    awg = output.generator
    other = awg.channel(channel=2)
    for harmonic, (channel, volts) in enumerate(
        zip((output, other), ASYMMETRIC_V_PEAK, strict=True), start=1
    ):
        channel.set_waveform(
            Waveform(
                function=Function.SINE,
                load=Load.HIGH_IMPEDANCE,
                frequency_hz=harmonic * fm.REFERENCE_TONE_HZ,
                amplitude=2 * volts,
            )
        )
        awg.set(f"SOUR{channel.channel}:PHAS {COSINE_DEG}")
    awg.set("SOUR1:COMB:FEED CH2")
    awg.synchronize_phases()


def set_polarity(output: keysight_33500b.Channel, polarity: str) -> None:
    output.generator.set(f"OUTP{output.channel}:POL {polarity}")


def measure_offsets(
    gen: rs_smb100a.RhodeSchwarzSMB100A, rx: sdr.Receiver, frequency_hz: float
) -> None:
    """Steps the carrier and prints each step's offset from the first."""
    start_hz = None
    for step_hz in STEPS_HZ:
        gen.set_frequency(frequency_hz + step_hz)
        readings = np.array(
            [
                fm.measure_deviation(
                    *bessel_null.capture_channel(rx, level_sweep.SAMPLES * 8),
                    audio_bandwidth_hz=AUDIO_BANDWIDTHS_HZ[0],
                ).offset_hz
                for _ in range(REPEATS)
            ]
        )
        mean_hz = float(np.mean(readings))
        if start_hz is None:
            start_hz = mean_hz
            print(f"    at 0 Hz reads {start_hz:+.3f} Hz")
        print(
            f"    step {step_hz:+6.0f} Hz reads {mean_hz - start_hz:+9.3f} Hz,"
            f" {REPEATS} readings within {np.ptp(readings):.3f} Hz"
        )
    gen.set_frequency(frequency_hz)


def run(sdr_args: str, clock_source: str, *, external_reference: bool) -> None:
    with (
        setup_a.generator(external_reference=external_reference) as gen,
        bessel_null.analyzer() as ssa,
        external_fm.drive() as output,
    ):
        for frequency_hz, nulls in bessel_null.NULLS:
            with bessel_null.receiving(
                gen, ssa, frequency_hz, sdr_args, clock_source
            ) as rx:
                for name, tone_hz in (("no FM", None), ("FM", nulls[-1].tone_hz)):
                    if tone_hz is not None:
                        bessel_null.internal_fm(
                            gen, tone_hz, round(nulls[-1].deviation_hz)
                        )
                    print(f"  offset, {name}:")
                    measure_offsets(gen, rx, frequency_hz)
                for null in nulls:
                    set_hz = bessel_null.internal_fm(
                        gen, null.tone_hz, round(null.deviation_hz)
                    )
                    print(f"  internal FM, {set_hz:g} Hz by {null.tone_hz} Hz:")
                    show_peaks(rx, set_hz, set_hz)
                set_asymmetric(output)
                for null in nulls:
                    set_hz = round(null.deviation_hz)
                    gen.set_external_fm(deviation_hz=set_hz)
                    for polarity, peaks in (
                        ("NORM", (set_hz, ASYMMETRY * set_hz)),
                        ("INV", (ASYMMETRY * set_hz, set_hz)),
                    ):
                        set_polarity(output, polarity)
                        print(f"  asymmetric, {set_hz:g} Hz, polarity {polarity}:")
                        show_peaks(rx, *peaks)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check our deviation and offset against the SMB100A."
    )
    parser.add_argument("--sdr", default=setup_a.SDR_ARGS, help="SoapySDR device args")
    parser.add_argument(
        "--clock",
        default=setup_a.SDR_CLOCK,
        choices=(setup_a.SDR_CLOCK, setup_a.SDR_GPS_CLOCK),
        help="the SDR's reference: the GPS module's for offset",
    )
    setup_a.add_reference_option(parser)
    args = parser.parse_args()
    run(args.sdr, args.clock, external_reference=args.external_reference)
    return 0


if __name__ == "__main__":
    sys.exit(main())
