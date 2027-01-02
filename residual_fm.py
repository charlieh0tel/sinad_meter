#
# Phase 2 item 2 of TEST_PLAN.md: the residual FM of the SMB100A and the
# SDR together, on an unmodulated carrier, and the SINAD it allows.
#

import argparse
import sys
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from ee_instruments import rs_smb100a

import bessel_null
import fm
import level_sweep
import sdr
import setup_a

LEVEL_DBM = -10.0
SECONDS = 6.0
RESOLUTION_HZ = 1.0
BANDS_HZ = ((300.0, 3000.0), (50.0, 3000.0), (50.0, 10000.0))
DEVIATIONS_HZ = (1500.0, 2500.0, 3000.0, 5000.0)
# Lines are looked for from 20 Hz to the top band's edge, and reported if
# this far over the spectrum around them.
LINE_RANGE_HZ = (20.0, 10000.0)
LINE_OVER_DB = 15.0
LINES_SHOWN = 8
# The width of the spectrum around a line that it is compared with.
AROUND_HZ = 41
FM_MODE = ":FM:MODE"


@dataclass(frozen=True)
class Setup:
    """A state of the SMB100A's modulator: FM on, in a mode, at no
    deviation, or off if `mode` is None."""

    name: str
    mode: str | None


SETUPS = (
    Setup("FM off", None),
    Setup("FM on, normal", "NORM"),
    Setup("FM on, low noise", "LNO"),
)


def lines(audio: fm.AudioSpectrum) -> list[tuple[float, float]]:
    """The spectrum's discrete lines, as frequency and RMS deviation, the
    largest first."""
    f, density = audio.frequencies_hz, audio.density
    low, high = LINE_RANGE_HZ
    first, last = np.searchsorted(f, (low, high))
    found = []
    for k in range(int(first), int(last)):
        around = density[max(1, k - AROUND_HZ // 2) : k + AROUND_HZ // 2 + 1]
        is_peak = density[k] == np.max(density[k - 2 : k + 3])
        if is_peak and density[k] > 10 ** (LINE_OVER_DB / 10) * np.median(around):
            rms = audio.rms_hz(
                f[k] - 2 * RESOLUTION_HZ, f[k] + 2 * RESOLUTION_HZ, deemphasis=False
            )
            found.append((float(f[k]), rms))
    return sorted(found, key=lambda line: -line[1])


def report(iq: npt.NDArray[np.complexfloating], sample_rate: float) -> None:
    audio = fm.measure_audio_spectrum(iq, sample_rate, resolution_hz=RESOLUTION_HZ)
    halves = [
        fm.measure_audio_spectrum(half, sample_rate, resolution_hz=RESOLUTION_HZ)
        for half in np.array_split(iq, 2)
    ]
    for low, high in BANDS_HZ:
        for deemphasis in (False, True):
            rms = audio.rms_hz(low, high, deemphasis=deemphasis)
            each = [half.rms_hz(low, high, deemphasis=deemphasis) for half in halves]
            limits = "  ".join(
                f"{deviation / 1e3:g}k {fm.sinad_limit_db(deviation, rms):.1f}"
                for deviation in DEVIATIONS_HZ
            )
            print(
                f"  {low:4.0f}-{high:5.0f} Hz  de-emph {'on ' if deemphasis else 'off'}"
                f"  {rms:6.3f} Hz rms (halves {each[0]:.3f}, {each[1]:.3f})"
                f"  SINAD limit dB: {limits}"
            )
    shown = ", ".join(
        f"{hz:.0f} Hz {rms:.3f}" for hz, rms in lines(audio)[:LINES_SHOWN]
    )
    print(f"  lines, Hz rms: {shown or 'none'}")


def set_modulator(gen: rs_smb100a.RhodeSchwarzSMB100A, setup: Setup) -> None:
    gen.set_fm_off()
    if setup.mode is None:
        return
    gen.set(f"{FM_MODE} {setup.mode}")
    if (mode := gen.query(f"{FM_MODE}?")) != setup.mode:
        raise setup_a.BenchError(f"FM mode reads {mode}, not {setup.mode}")
    gen.set_fm(rate_hz=fm.REFERENCE_TONE_HZ, deviation_hz=0.0)


def run(sdr_args: str, *, external_reference: bool) -> None:
    offset_hz = level_sweep.TUNING_OFFSET_HZ
    with setup_a.generator(external_reference=external_reference) as gen:
        found_mode = gen.query(f"{FM_MODE}?")
        try:
            for frequency_hz in level_sweep.FREQUENCIES_HZ:
                tuning = sdr.Tuning(
                    frequency_hz - offset_hz,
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
                    gen.set_output(True)
                    for setup in SETUPS:
                        set_modulator(gen, setup)
                        iq, rate = bessel_null.capture_channel(
                            rx, round(SECONDS * level_sweep.SAMPLE_RATE)
                        )
                        print(f"{frequency_hz / 1e6:g} MHz, {setup.name}:")
                        report(iq, rate)
                    gen.set_output(False)
        finally:
            gen.set_output(False)
            gen.set_fm_off()
            gen.set(f"{FM_MODE} {found_mode}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Measure the residual FM of the SMB100A and the SDR."
    )
    parser.add_argument("--sdr", default=setup_a.SDR_ARGS, help="SoapySDR device args")
    setup_a.add_reference_option(parser)
    args = parser.parse_args()
    run(args.sdr, external_reference=args.external_reference)
    return 0


if __name__ == "__main__":
    sys.exit(main())
