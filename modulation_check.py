#
# Phase 3 of TEST_PLAN.md: SINAD and deviation from I/Q against the SSA's
# modulation analyzer and the Keithley 2015, on the same signal, for two
# tones, PL, and noise whose SINAD is known exactly.
#

import argparse
import math
import sys
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from ee_instruments import (
    config,
    keithley_2015,
    scpi,
    siglent_ssa3000x_base,
    siglent_ssa3000x_modulation,
    siglent_ssa3000x_sinad,
)

import auto_sinad
import bessel_null
import external_fm
import fm
import iq_pl
import iq_sinad
import level_sweep
import sdr
import setup_a
import sinad_check

# The carrier, and the deviations the plan uses there.
DEVIATIONS_HZ = {146.52e6: (3000.0, 5000.0), 927e6: (1500.0, 2500.0)}
SECOND_HZ = 2000.0
# Noise is lines at every multiple of 1 / NOISE_S in a band, in random
# phase, but near the tone: it repeats, so its power is known exactly.
NOISE_S = 0.1
NOISE_POINTS = 25000
NOISE_BANDS_HZ = ((350.0, 1500.0), (350.0, 2950.0))
NOISE_SINADS_DB = (12.3, 20.04)
TONE_CLEAR_HZ = 50.0
# Seeds tried for the noise with the lowest peak, which leaves the tone the
# most deviation.
NOISE_SEEDS = 50
IF_BANDWIDTH_HZ = 60e3
LOW_PASS_HZ = 3000.0
SAMPLES = 4 << 20


@dataclass(frozen=True)
class Audio:
    """What the 33512B plays."""

    name: str
    sinad_db: float
    wave: npt.NDArray[np.float64]
    seconds: float
    pl_hz: float | None = None
    # The SSA's captures: more for noise, as each is only 20 ms.
    captures: int = 2


def noisy_tone(
    sinad_db: float, band_hz: tuple[float, float]
) -> npt.NDArray[np.float64]:
    """1 kHz in noise over band_hz that gives exactly the SINAD."""
    t = np.arange(NOISE_POINTS) * NOISE_S / NOISE_POINTS
    low, high = band_hz
    lines = (
        np.arange(math.ceil(low * NOISE_S), math.floor(high * NOISE_S) + 1) / NOISE_S
    )
    lines = lines[np.abs(lines - fm.REFERENCE_TONE_HZ) >= TONE_CLEAR_HZ]
    # Each line's amplitude against the tone's.
    amplitude = sinad_check.ratio_for(sinad_db) / math.sqrt(len(lines))
    tone = np.sin(2 * np.pi * fm.REFERENCE_TONE_HZ * t)
    angles = 2 * np.pi * np.outer(lines, t)
    waves = (
        tone
        + amplitude
        * np.sum(
            np.sin(
                angles
                + np.random.default_rng(seed).uniform(0, 2 * np.pi, (len(lines), 1))
            ),
            axis=0,
        )
        for seed in range(NOISE_SEEDS)
    )
    return min(waves, key=lambda wave: float(np.max(np.abs(wave))))


def audios() -> list[Audio]:
    def tones(name: str, sinad_db: float, pl_hz: float | None = None) -> Audio:
        ratio = sinad_check.ratio_for(sinad_db) if math.isfinite(sinad_db) else 0.0
        wave = sinad_check.two_tones(ratio, SECOND_HZ)
        return Audio(name, sinad_db, wave, sinad_check.ARB_S, pl_hz)

    return [
        tones("1 kHz alone", math.inf),
        *(tones("with 2 kHz", sinad_db) for sinad_db in sinad_check.SINADS_DB),
        *(
            tones(f"PL {pl_hz:g}", sinad_check.PL_SINAD_DB, pl_hz)
            for pl_hz in sinad_check.PL_TONES_HZ
        ),
        *(
            Audio(
                f"noise to {band[1]:g} Hz",
                sinad_db,
                noisy_tone(sinad_db, band),
                NOISE_S,
                captures=6,
            )
            for band in NOISE_BANDS_HZ
            for sinad_db in NOISE_SINADS_DB
        ),
    ]


@contextmanager
def modulation_analyzer() -> Generator[
    siglent_ssa3000x_modulation.SiglentModulation, None, None
]:
    """The SSA in modulation mode, preset before, and after back in spectrum
    mode, preset and sweeping.  One change of mode each way."""
    resource = config.Config.load().optional_string("siglent_ssa3000x", "resource")
    if resource is None:
        raise setup_a.BenchError("no [siglent_ssa3000x] resource in the config")
    mode = siglent_ssa3000x_base.AnalyzerMode
    with siglent_ssa3000x_base.SiglentAnalyzer.at(resource) as ssa:
        if (found := ssa.mode()) is not mode.SPECTRUM:
            raise setup_a.BenchError(f"the SSA is in {found} mode: in use?")
        ssa.preset()
    try:
        with siglent_ssa3000x_base.SiglentAnalyzer.at(resource) as ssa:
            ssa.select_mode(mode=mode.MODULATION)
        with siglent_ssa3000x_modulation.SiglentModulation.at(resource) as analyzer:
            yield analyzer
    finally:
        with siglent_ssa3000x_base.SiglentAnalyzer.at(resource) as ssa:
            ssa.select_mode(mode=mode.SPECTRUM)
            ssa.preset()
            ssa.set(siglent_ssa3000x_base.CONTINUOUS.command(True))
            print(f"SSA left preset, in {ssa.mode().name} mode")


def compare(
    rx: sdr.Receiver,
    ssa: siglent_ssa3000x_modulation.SiglentModulation,
    meter: keithley_2015.Keithley2015,
    frequency_hz: float,
    audio: Audio,
) -> None:
    iq = bessel_null.capture(rx, SAMPLES)
    ours = iq_sinad.measure_sinad(
        iq, level_sweep.SAMPLE_RATE, fm.REFERENCE_TONE_HZ, deemphasis=False
    )
    peaks = fm.measure_block_peaks(
        iq, level_sweep.SAMPLE_RATE, audio_bandwidth_hz=7.5e3, block_s=0.1
    )
    peak_hz = np.median(peaks.positive_hz + peaks.negative_hz) / 2
    pl = iq_pl.measure_pl(iq, level_sweep.SAMPLE_RATE)
    theirs = siglent_ssa3000x_sinad.measure_sinad(
        ssa,
        siglent_ssa3000x_modulation.Demodulation(
            modulation=siglent_ssa3000x_modulation.Modulation.FM,
            center_hz=frequency_hz,
            if_bandwidth_hz=IF_BANDWIDTH_HZ,
            low_pass_hz=LOW_PASS_HZ,
        ),
        tone_hz=fm.REFERENCE_TONE_HZ,
        captures=audio.captures,
    )
    readings = [
        value
        for _ in range(sinad_check.READINGS)
        if (value := meter.read_value()) is not None
    ]
    meter_db = f"{np.median(readings):6.2f}" if readings else "  none"
    shown = f"{pl.frequency_hz:.2f} Hz {pl.deviation_hz:.0f}" if pl else "-"
    ctcss = theirs.ctcss
    ssa_pl = f"{ctcss.frequency_hz:.1f} Hz {ctcss.deviation_hz:.0f}" if ctcss else "-"
    print(
        f"  {audio.name:17s} set {audio.sinad_db:6.2f} | SINAD I/Q {ours.sinad_db:6.2f}"
        f"  SSA {theirs.sinad_dB:6.2f}  2015 {meter_db} | peak I/Q {peak_hz:6.0f}"
        f"  SSA {theirs.amount:6.0f} | PL I/Q {shown}  SSA {ssa_pl}",
        flush=True,
    )


def run(sdr_args: str, frequency_hz: float) -> None:
    resource = config.Config.load().optional_string("keithley_2015", "resource")
    if resource is None:
        raise setup_a.BenchError("no [keithley_2015] resource in the config")
    with (
        setup_a.generator() as gen,
        external_fm.drive() as output,
        closing(
            auto_sinad.open_keithley(
                scpi.resource_manager(resource), resource, None, None
            )
        ) as meter,
        modulation_analyzer() as ssa,
    ):
        try:
            with bessel_null.receiving(gen, None, frequency_hz, sdr_args) as rx:
                for deviation_hz in DEVIATIONS_HZ[frequency_hz]:
                    gen.set_external_fm(deviation_hz=deviation_hz)
                    print(f"{frequency_hz / 1e6:g} MHz, {deviation_hz:g} Hz set:")
                    for audio in audios():
                        share = 1 - sinad_check.PL_SHARE if audio.pl_hz else 1.0
                        sinad_check.set_pl(output, None)
                        sinad_check.play(
                            output,
                            audio.wave,
                            audio.seconds,
                            share * external_fm.DRIVE_V_PEAK,
                        )
                        sinad_check.set_pl(output, audio.pl_hz)
                        compare(rx, ssa, meter, frequency_hz, audio)
        finally:
            meter.reset()
            print("2015 left reset")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare SINAD and deviation from I/Q with the SSA and the 2015."
    )
    parser.add_argument(
        "mhz", type=float, choices=[hz / 1e6 for hz in DEVIATIONS_HZ], help="carrier"
    )
    parser.add_argument("--sdr", default=setup_a.SDR_ARGS, help="SoapySDR device args")
    args = parser.parse_args()
    run(args.sdr, args.mhz * 1e6)
    return 0


if __name__ == "__main__":
    sys.exit(main())
