#
# Phase 2 item 4 of TEST_PLAN.md: the SMB100A's actual deviation on
# external FM from the 33512B, by Bessel nulls, its response at 67 Hz, and
# the noise and distortion on a 1 kHz tone at the deviations in use.
#

import argparse
import math
import sys
from collections.abc import Generator
from contextlib import contextmanager

import numpy as np
import numpy.typing as npt
import scipy.special
from ee_instruments import config, keysight_33500b, rs_smb100a
from ee_instruments.function_generator import Function, Load, Waveform

import bessel_null
import fm
import setup_a

CHANNEL = 1
# The drive that gives the deviation set, and the limits it is held to.
DRIVE_V_PEAK = 1.0
LIMIT_V = 1.001
# At a PL tone: a sweep narrow enough to leave out the SDR and SMB100A's
# own line at 72 Hz, and a capture long enough to.
PL_HZ = 67.0
PL_NULLS = tuple(
    bessel_null.Null(
        tone_hz=PL_HZ,
        index=float(zero),
        span_hz=100.0,
        rbw_hz=3.0,
        carrier_half_hz=2.0,
        samples=1 << 20,
    )
    for zero in scipy.special.jn_zeros(0, 3)[1:]
)
PL_CARRIER_HZ = 146.52e6
# The residual on a tone: everything in the band but the tone.
BAND_HZ = (300.0, 3000.0)
TONE_HALF_HZ = 10.0
RESIDUAL_SAMPLES = 3 << 20
HARMONICS = (2, 3)


@contextmanager
def drive() -> Generator[keysight_33500b.Channel, None, None]:
    """The 33512B's output into MOD EXT, its voltage limited, reset before
    and after.  Raises BenchError, changing nothing, if an output is on:
    someone may be using it."""
    resource = config.Config.load().optional_string("keysight_33500b", "resource")
    if resource is None:
        raise setup_a.BenchError("no [keysight_33500b] resource in the config")
    with keysight_33500b.Keysight33500B.at(resource) as awg:
        channels = [awg.channel(channel=number) for number in keysight_33500b.CHANNELS]
        if any(channel.output() for channel in channels):
            raise setup_a.BenchError("a 33512B output is on: in use?")
        output = awg.channel(channel=CHANNEL)
        try:
            awg.reset()
            set_tone(output, fm.REFERENCE_TONE_HZ)
            limit = f"SOUR{CHANNEL}:VOLT:LIM"
            awg.set(
                f"{limit}:HIGH {LIMIT_V}", f"{limit}:LOW {-LIMIT_V}", f"{limit}:STAT ON"
            )
            output.set_output(True)
            yield output
        finally:
            awg.reset()
            states = ["ON" if channel.output() else "off" for channel in channels]
            print(f"33512B left reset, outputs {', '.join(states)}")


def set_tone(output: keysight_33500b.Channel, tone_hz: float) -> None:
    output.set_waveform(
        Waveform(
            function=Function.SINE,
            load=Load.HIGH_IMPEDANCE,
            frequency_hz=tone_hz,
            amplitude=2 * DRIVE_V_PEAK,
        )
    )


def external_fm(output: keysight_33500b.Channel) -> bessel_null.Modulate:
    """FM from `output`, whose drive stays the same: the SMB100A's setting
    steps the deviation, as it does with internal FM."""

    def modulate(
        gen: rs_smb100a.RhodeSchwarzSMB100A, tone_hz: float, deviation_hz: float
    ) -> float:
        set_tone(output, tone_hz)
        gen.set_external_fm(deviation_hz=deviation_hz)
        return gen.fm().deviation_hz

    return modulate


def fm_sources(output: keysight_33500b.Channel) -> dict[str, bessel_null.Modulate]:
    return {"internal": bessel_null.internal_fm, "external": external_fm(output)}


def report_residual(
    iq: npt.NDArray[np.complexfloating],
    sample_rate: float,
    tone_hz: float,
    set_hz: float,
) -> None:
    """Prints the tone's deviation and what else is in BAND_HZ."""
    audio = fm.measure_audio_spectrum(iq, sample_rate, resolution_hz=1.0)

    def line(hz: float) -> float:
        return audio.rms_hz(hz - TONE_HALF_HZ, hz + TONE_HALF_HZ, deemphasis=False)

    low, high = BAND_HZ
    residual = math.hypot(
        audio.rms_hz(low, tone_hz - TONE_HALF_HZ, deemphasis=False),
        audio.rms_hz(tone_hz + TONE_HALF_HZ, high, deemphasis=False),
    )
    deviation_hz = line(tone_hz) * math.sqrt(2)
    harmonics = ", ".join(
        f"{20 * math.log10(line(n * tone_hz) / line(tone_hz)):.1f} dB"
        for n in HARMONICS
    )
    print(
        f"  {tone_hz:g} Hz at {set_hz:g} Hz set: deviation"
        f" {deviation_hz / set_hz - 1:+.3%},"
        f" residual {residual:.3f} Hz rms,"
        f" SINAD limit {fm.sinad_limit_db(deviation_hz, residual):.1f} dB,"
        f" harmonics {harmonics}"
    )


def run(sdr_args: str) -> None:
    with setup_a.generator() as gen, bessel_null.analyzer() as ssa, drive() as output:
        sources = fm_sources(output)
        for frequency_hz, nulls in bessel_null.NULLS:
            with bessel_null.receiving(gen, ssa, frequency_hz, sdr_args) as rx:
                for null in nulls:
                    bessel_null.measure_null(
                        gen, ssa, rx, frequency_hz, null, sources["external"]
                    )
                for name, modulate in sources.items():
                    print(f"{frequency_hz / 1e6:g} MHz, {name} FM:")
                    for null in nulls:
                        set_hz = modulate(
                            gen, fm.REFERENCE_TONE_HZ, round(null.deviation_hz)
                        )
                        iq, rate = bessel_null.capture_channel(rx, RESIDUAL_SAMPLES)
                        report_residual(iq, rate, fm.REFERENCE_TONE_HZ, set_hz)


def run_pl(sdr_args: str) -> None:
    with setup_a.generator() as gen, bessel_null.analyzer() as ssa, drive() as output:
        sources = fm_sources(output)
        with bessel_null.receiving(gen, ssa, PL_CARRIER_HZ, sdr_args) as rx:
            for name, modulate in sources.items():
                print(f"{name} FM:")
                for null in PL_NULLS:
                    bessel_null.measure_null(
                        gen, ssa, rx, PL_CARRIER_HZ, null, modulate
                    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Measure the SMB100A's external FM from the 33512B."
    )
    parser.add_argument("--sdr", default=setup_a.SDR_ARGS, help="SoapySDR device args")
    parser.add_argument(
        "--pl", action="store_true", help=f"the response at {PL_HZ:g} Hz instead"
    )
    args = parser.parse_args()
    (run_pl if args.pl else run)(args.sdr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
