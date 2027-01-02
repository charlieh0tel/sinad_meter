#
# Phase 3 of TEST_PLAN.md: SINAD and deviation from I/Q against the SSA's
# modulation analyzer and the Keithley 2015, on the same signal, for two
# tones, PL, and noise whose SINAD is known exactly, with de-emphasis off
# and on.
#

import argparse
import math
import sys
from collections.abc import Generator
from contextlib import closing, contextmanager, nullcontext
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
NOISE_BANDS_HZ = ((350.0, 1500.0), (350.0, 2950.0))
NOISE_SINADS_DB = (12.3, 20.04)
TONE_CLEAR_HZ = 50.0
# Second tones across the audio band, for de-emphasis; one waveform holds
# whole periods of each.
SWEEP_HZ = (400.0, 500.0, 700.0, 1500.0, 2000.0, 2500.0, 2900.0)
SWEEP_SINAD_DB = 20.04
SWEEP_S = 10e-3
# The 2015's readings of noise, which scatter by over 1 dB.
NOISE_READINGS = 8
# Seeds tried for the noise with the lowest peak, which leaves the tone the
# most deviation.
NOISE_SEEDS = 50
IF_BANDWIDTH_HZ = 60e3
LOW_PASS_HZ = 3000.0
SAMPLES = 4 << 20
# Less than this of the tone's power is the arithmetic's rounding.
ROUNDING = 1e-20


@dataclass(frozen=True)
class Audio:
    """What the 33512B plays."""

    name: str
    wave: npt.NDArray[np.float64]
    seconds: float
    pl_hz: float | None = None
    # The SSA's captures: more for noise, as each is only 20 ms; with 0 it
    # does not read this one.
    captures: int = 2
    readings: int = sinad_check.READINGS

    def sinad_db(self, *, deemphasis: bool) -> float:
        """The SINAD of the waveform itself, infinite for a clean tone."""
        power = np.abs(np.fft.rfft(self.wave)) ** 2
        if deemphasis:
            hz = np.fft.rfftfreq(len(self.wave), self.seconds / len(self.wave))
            power *= fm.deemphasis_power(hz)
        tone = round(fm.REFERENCE_TONE_HZ * self.seconds)
        rest = float(np.sum(np.delete(power, tone)) / power[tone])
        return 10 * math.log10(1 + 1 / rest) if rest > ROUNDING else math.inf


def noisy_tone(
    sinad_db: float, band_hz: tuple[float, float]
) -> npt.NDArray[np.float64]:
    """1 kHz in noise over band_hz that gives exactly the SINAD."""
    points = round(NOISE_S * sinad_check.ARB_RATE)
    low, high = band_hz
    lines = np.arange(math.ceil(low * NOISE_S), math.floor(high * NOISE_S) + 1)
    tone = round(fm.REFERENCE_TONE_HZ * NOISE_S)
    lines = lines[np.abs(lines - tone) >= TONE_CLEAR_HZ * NOISE_S]
    # Each line's amplitude against the tone's.
    amplitude = sinad_check.ratio_for(sinad_db) / math.sqrt(len(lines))

    def wave(seed: int) -> npt.NDArray[np.float64]:
        phases = np.random.default_rng(seed).uniform(0, 2 * np.pi, len(lines))
        # A sine of amplitude 1 is -0.5j in each of its bins.
        spectrum = np.zeros(points // 2 + 1, np.complex128)
        spectrum[tone] = -0.5j
        spectrum[lines] = -0.5j * amplitude * np.exp(1j * phases)
        return np.fft.irfft(spectrum, points, norm="forward")

    return min(
        map(wave, range(NOISE_SEEDS)), key=lambda each: float(np.max(np.abs(each)))
    )


def audios() -> list[Audio]:
    def tones(name: str, sinad_db: float, pl_hz: float | None = None) -> Audio:
        ratio = sinad_check.ratio_for(sinad_db) if math.isfinite(sinad_db) else 0.0
        wave = sinad_check.two_tones(ratio, SECOND_HZ)
        return Audio(name, wave, sinad_check.ARB_S, pl_hz)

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
                noisy_tone(sinad_db, band),
                NOISE_S,
                captures=6,
                readings=NOISE_READINGS,
            )
            for band in NOISE_BANDS_HZ
            for sinad_db in NOISE_SINADS_DB
        ),
        *(
            Audio(
                f"with {second_hz:g} Hz",
                sinad_check.two_tones(
                    sinad_check.ratio_for(SWEEP_SINAD_DB), second_hz, SWEEP_S
                ),
                SWEEP_S,
                captures=0,
            )
            for second_hz in SWEEP_HZ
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


def read_ssa(
    ssa: siglent_ssa3000x_modulation.SiglentModulation,
    frequency_hz: float,
    captures: int,
) -> str:
    found = siglent_ssa3000x_sinad.measure_sinad(
        ssa,
        siglent_ssa3000x_modulation.Demodulation(
            modulation=siglent_ssa3000x_modulation.Modulation.FM,
            center_hz=frequency_hz,
            if_bandwidth_hz=IF_BANDWIDTH_HZ,
            low_pass_hz=LOW_PASS_HZ,
        ),
        tone_hz=fm.REFERENCE_TONE_HZ,
        captures=captures,
    )
    pl = found.ctcss
    pl_shown = f"  PL {pl.frequency_hz:.1f} Hz {pl.deviation_hz:.0f}" if pl else ""
    return f"{found.sinad_dB:6.2f}  peak {found.amount:5.0f}{pl_shown}"


def compare(
    rx: sdr.Receiver,
    ssa: siglent_ssa3000x_modulation.SiglentModulation | None,
    meter: keithley_2015.Keithley2015,
    frequency_hz: float,
    audio: Audio,
) -> None:
    iq = bessel_null.capture(rx, SAMPLES)
    sinads = "  ".join(
        f"{label} set {audio.sinad_db(deemphasis=on):6.2f} I/Q {measured.sinad_db:7.3f}"
        for label, on in (("flat", False), ("de-emphasis", True))
        for measured in [
            iq_sinad.measure_sinad(
                iq, level_sweep.SAMPLE_RATE, fm.REFERENCE_TONE_HZ, deemphasis=on
            )
        ]
    )
    peaks = fm.measure_block_peaks(
        iq, level_sweep.SAMPLE_RATE, audio_bandwidth_hz=7.5e3, block_s=0.1
    )
    peak_hz = np.median(peaks.positive_hz + peaks.negative_hz) / 2
    pl = iq_pl.measure_pl(iq, level_sweep.SAMPLE_RATE)
    pl_shown = f"  PL {pl.frequency_hz:.2f} Hz {pl.deviation_hz:.0f}" if pl else ""
    theirs = (
        read_ssa(ssa, frequency_hz, audio.captures)
        if ssa and audio.captures
        else "not read"
    )
    readings = [
        value
        for _ in range(audio.readings)
        if (value := meter.read_value()) is not None
    ]
    meter_db = (
        f"{np.mean(readings):6.2f} ({min(readings):.2f} to {max(readings):.2f})"
        if readings
        else "no reading"
    )
    print(
        f"  {audio.name:16s} {sinads}  peak {peak_hz:5.0f}{pl_shown}"
        f" | SSA {theirs} | 2015 {meter_db}",
        flush=True,
    )


def run(sdr_args: str, frequency_hz: float, *, use_ssa: bool) -> None:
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
        modulation_analyzer() if use_ssa else nullcontext() as ssa,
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
    parser.add_argument(
        "--no-ssa",
        action="store_true",
        help="leave the SSA alone: faster, with no change of its mode",
    )
    args = parser.parse_args()
    run(args.sdr, args.mhz * 1e6, use_ssa=not args.no_ssa)
    return 0


if __name__ == "__main__":
    sys.exit(main())
