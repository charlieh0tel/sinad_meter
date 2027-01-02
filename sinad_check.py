#
# A first check of SINAD and PL from I/Q on the bench: two tones from the
# 33512B at ratios known exactly, through the SMB100A's external FM, with
# the Keithley 2015 on the same audio.
#

import argparse
import math
import sys
from contextlib import closing

import numpy as np
from ee_instruments import config, keithley_2015, keysight_33500b, rs_smb100a, scpi
from ee_instruments.function_generator import Function, Load, Waveform

import auto_sinad
import bessel_null
import external_fm
import fm
import iq_pl
import iq_sinad
import level_sweep
import sdr
import setup_a

# The carriers, and the deviation the whole of the audio's 1 V peak gives.
CARRIERS = ((146.52e6, 3000.0), (927e6, 2500.0))
SINADS_DB = (6.99, 12.3, 20.04, 30.46)
# The 2015 reads only harmonics of the tone right.
SECONDS_HZ = (3000.0, 2000.0, 1500.0)
# One waveform holds whole periods of every tone.
ARB_S = 2e-3
ARB_POINTS = 500
ARB_NAME = "TWOTONE"
PL_TONES_HZ = (67.0, 100.0, 250.3)
PL_SHARE = 0.2
PL_SINAD_DB = 20.04
SAMPLES = 2 << 20
READINGS = 3


def ratio_for(sinad_db: float) -> float:
    """The second tone's amplitude over the first's that gives a SINAD."""
    return 1 / math.sqrt(10 ** (sinad_db / 10) - 1)


def sinad_for(ratio: float) -> float:
    return 10 * math.log10(1 + 1 / ratio**2) if ratio else math.inf


def set_two_tones(
    output: keysight_33500b.Channel, ratio: float, second_hz: float, peak_v: float
) -> float:
    """Plays 1 kHz and a second tone as one waveform that reaches peak_v,
    and returns the 1 kHz tone's own peak in volts."""
    t = np.arange(ARB_POINTS) * ARB_S / ARB_POINTS
    wave = np.sin(2 * np.pi * fm.REFERENCE_TONE_HZ * t) + ratio * np.sin(
        2 * np.pi * second_hz * t
    )
    scale = float(np.max(np.abs(wave)))
    awg, source = output.generator, f"SOUR{output.channel}"
    # The waveform playing cannot be replaced: play a sine meanwhile.
    awg.set(
        f"{source}:FUNC SIN",
        f"{source}:DATA:VOL:CLE",
        f"{source}:DATA:ARB {ARB_NAME},"
        + ",".join(f"{value:.6f}" for value in wave / scale),
        f'{source}:FUNC:ARB "{ARB_NAME}"',
        f"{source}:FUNC:ARB:SRAT {ARB_POINTS / ARB_S}",
        f"{source}:FUNC ARB",
        f"{source}:VOLT {2 * peak_v}",
    )
    return peak_v / scale


def set_pl(output: keysight_33500b.Channel, pl_hz: float | None) -> None:
    """Adds a PL tone from channel 2 to `output`, or takes it out."""
    awg, source = output.generator, f"SOUR{output.channel}"
    if pl_hz is None:
        awg.set(f"{source}:COMB:FEED NONE")
        return
    awg.channel(channel=2).set_waveform(
        Waveform(
            function=Function.SINE,
            load=Load.HIGH_IMPEDANCE,
            frequency_hz=pl_hz,
            amplitude=2 * PL_SHARE * external_fm.DRIVE_V_PEAK,
        )
    )
    awg.set(f"{source}:COMB:FEED CH2")


def show(
    rx: sdr.Receiver,
    meter: keithley_2015.Keithley2015,
    label: str,
    ratio: float,
    second_hz: float,
) -> None:
    iq = bessel_null.capture(rx, SAMPLES)
    plain, weighted = (
        iq_sinad.measure_sinad(
            iq, level_sweep.SAMPLE_RATE, fm.REFERENCE_TONE_HZ, deemphasis=on
        ).sinad_db
        for on in (False, True)
    )
    weight = math.sqrt(fm.deemphasis_power(np.array([second_hz]))[0])
    readings = [
        value for _ in range(READINGS) if (value := meter.read_value()) is not None
    ]
    shown = f"{np.median(readings):6.2f}" if readings else "no reading"
    pl = iq_pl.measure_pl(iq, level_sweep.SAMPLE_RATE)
    pl_shown = (
        f"  PL {pl.frequency_hz:.2f} Hz at {pl.deviation_hz:.1f} Hz" if pl else ""
    )
    print(
        f"  {label:22s} set {sinad_for(ratio):6.2f}  I/Q {plain:6.2f}"
        f"  2015 {shown}  |  de-emphasis: set {sinad_for(ratio * weight):6.2f}"
        f"  I/Q {weighted:6.2f}{pl_shown}"
    )


def check_carrier(
    gen: rs_smb100a.RhodeSchwarzSMB100A,
    output: keysight_33500b.Channel,
    meter: keithley_2015.Keithley2015,
    rx: sdr.Receiver,
    deviation_hz: float,
) -> None:
    gen.set_external_fm(deviation_hz=deviation_hz)
    set_pl(output, None)
    set_two_tones(output, 0.0, fm.REFERENCE_TONE_HZ, external_fm.DRIVE_V_PEAK)
    show(rx, meter, "1 kHz alone", 0.0, fm.REFERENCE_TONE_HZ)
    for second_hz in SECONDS_HZ:
        for sinad_db in SINADS_DB:
            ratio = ratio_for(sinad_db)
            set_two_tones(output, ratio, second_hz, external_fm.DRIVE_V_PEAK)
            show(rx, meter, f"with {second_hz:g} Hz", ratio, second_hz)
    ratio = ratio_for(PL_SINAD_DB)
    set_two_tones(
        output, ratio, SECONDS_HZ[0], (1 - PL_SHARE) * external_fm.DRIVE_V_PEAK
    )
    for pl_hz in (None, *PL_TONES_HZ):
        set_pl(output, pl_hz)
        show(rx, meter, f"PL {pl_hz or 'off'}", ratio, SECONDS_HZ[0])


def run(sdr_args: str) -> None:
    resource = config.Config.load().optional_string("keithley_2015", "resource")
    if resource is None:
        raise setup_a.BenchError("no [keithley_2015] resource in the config")
    with (
        setup_a.generator() as gen,
        bessel_null.analyzer() as ssa,
        external_fm.drive() as output,
        closing(
            auto_sinad.open_keithley(
                scpi.resource_manager(resource), resource, None, None
            )
        ) as meter,
    ):
        try:
            for frequency_hz, deviation_hz in CARRIERS:
                with bessel_null.receiving(gen, ssa, frequency_hz, sdr_args) as rx:
                    check_carrier(gen, output, meter, rx, deviation_hz)
        finally:
            meter.reset()
            print("2015 left reset")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check SINAD and PL from I/Q against known tones and the 2015."
    )
    parser.add_argument("--sdr", default=setup_a.SDR_ARGS, help="SoapySDR device args")
    run(parser.parse_args().sdr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
