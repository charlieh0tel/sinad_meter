#
# Setup A's first-power check (TEST_PLAN.md, Bench): is S2, the
# directional coupler, cabled the right way round?
#
# The SMB100A at -40 dBm reaches RX2 on the coupler's main line and TX/RX
# through its coupling, so with the pads of Setup A TX/RX reads about
# 5 dB above RX2.  With OUT and CPL swapped it reads about 43 dB above,
# and the SMB100A's maximum would then put -4.4 dBm into TX/RX: so this
# runs before anything else, at a level that is safe either way.
#

import argparse
import math
import sys
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
import numpy.typing as npt
from ee_instruments import config, rs_smb100a

import sdr

# The source's level for the check, in dBm: safe into either port even
# with the coupler backwards (-58.4 dBm at TX/RX).
LEVEL_DBM = -40.0
# The SMB100A's level limit for the session, and its default, restored.
LIMIT_DBM = -5.0
DEFAULT_LIMIT_DBM = 14.0
# Not a multiple of 10 MHz: harmonics of the house reference reach the SDR
# there, and come and go.
FREQUENCY_HZ = 146.52e6
# The SDR is tuned this far below the carrier, off its DC and LO leakage.
TUNING_OFFSET_HZ = 250e3
SAMPLE_RATE = 1e6
GAIN_DB = 50.0
SAMPLES = 1 << 16
# Half the band a tone's power is summed over: wide enough for the
# SMB100A's free-running offset, which is some parts per million.
HALF_WIDTH_HZ = 2e3
# TX/RX over RX2, in dB, nominal for Setup A cabled right, and for OUT
# and CPL swapped.
EXPECTED_DB = 4.9
SWAPPED_DB = 43.1
# How far from EXPECTED_DB a reading still passes: the two channels'
# gains and the pads' tolerances are not calibrated yet.
TOLERANCE_DB = 8.0
# Each port's tone must be this far over the same band with RF off, or
# the reading is not the SMB100A's.
MIN_SNR_DB = 15.0
# Samples past this magnitude of full scale count as near clipping.
CLIP_MAGNITUDE = 0.7


class Verdict(StrEnum):
    PASS = "pass"
    SWAPPED = "swapped: stop"
    UNEXPECTED = "unexpected: stop"
    NO_SIGNAL = "no signal: stop"


def tone_power_dbfs(
    iq: npt.NDArray[np.complexfloating],
    sample_rate: float,
    frequency_hz: float,
    half_width_hz: float,
) -> float:
    """
    Returns the power of the signal within `half_width_hz` of
    `frequency_hz` (baseband, may be negative), in dB relative to a
    full-scale complex tone.

    A Hann window keeps a strong tone's leakage out of a band far from it;
    its noise bandwidth is undone, so the sum is the band's power, a tone
    or noise alike.
    """
    n = len(iq)
    window = np.hanning(n)
    spectrum = np.fft.fftshift(np.fft.fft(iq * window))
    bins = np.fft.fftshift(np.fft.fftfreq(n, 1 / sample_rate))
    in_band = np.abs(bins - frequency_hz) <= half_width_hz
    power = float(np.sum(np.abs(spectrum[in_band]) ** 2))
    # A full-scale tone, exp(j w t), puts n * sum(window^2) in its bins.
    full_scale = n * float(np.sum(window**2))
    return 10 * math.log10(max(power, sys.float_info.min) / full_scale)


@dataclass(frozen=True)
class Reading:
    """One port's tone, with RF on and off."""

    on_dbfs: float
    off_dbfs: float
    peak: float

    @property
    def snr_db(self) -> float:
        return self.on_dbfs - self.off_dbfs


def verdict(rx2: Reading, txrx: Reading) -> Verdict:
    """What the two ports' readings say of the coupler's direction."""
    if rx2.snr_db < MIN_SNR_DB or txrx.snr_db < MIN_SNR_DB:
        return Verdict.NO_SIGNAL
    delta = txrx.on_dbfs - rx2.on_dbfs
    if abs(delta - EXPECTED_DB) <= TOLERANCE_DB:
        return Verdict.PASS
    if abs(delta - SWAPPED_DB) <= TOLERANCE_DB:
        return Verdict.SWAPPED
    return Verdict.UNEXPECTED


def measure(iq: npt.NDArray[np.complexfloating]) -> float:
    return tone_power_dbfs(iq, SAMPLE_RATE, TUNING_OFFSET_HZ, HALF_WIDTH_HZ)


def run(sdr_args: str) -> int:
    resource = config.Config.load().optional_string("rs_smb100a", "resource")
    if resource is None:
        print("coupler_check: no [rs_smb100a] resource in the config", file=sys.stderr)
        return 2
    channels = [sdr.Channel(0, "RX2"), sdr.Channel(1, "TX/RX")]
    tuning = sdr.Tuning(FREQUENCY_HZ - TUNING_OFFSET_HZ, SAMPLE_RATE, GAIN_DB)
    with (
        rs_smb100a.RhodeSchwarzSMB100A.at(resource) as gen,
        sdr.Receiver(sdr_args, channels, tuning, clock_source="external") as rx,
    ):
        found_hz, found_dbm = gen.frequency_hz(), gen.power_dBm()
        found_output = gen.output()
        print(
            "SMB100A as found:",
            gen.identity(),
            "f",
            found_hz,
            "p",
            found_dbm,
            "out",
            found_output,
            "limit",
            gen.query(":SOUR:POW:LIM:AMPL?"),
            "errors",
            gen.errors(),
        )
        if found_output:
            print(
                "coupler_check: the SMB100A's RF is on: in use? stop", file=sys.stderr
            )
            return 2
        print("B210 ref_locked:", rx.sensor("ref_locked"))
        print("B210 actual:", rx.actual())
        try:
            gen.preset()
            gen.set_output(False)
            gen.set(f":SOUR:POW:LIM:AMPL {LIMIT_DBM}")
            limit = float(gen.query(":SOUR:POW:LIM:AMPL?"))
            if limit != LIMIT_DBM:
                print(
                    f"coupler_check: level limit reads {limit}: stop", file=sys.stderr
                )
                return 2
            gen.set_frequency(FREQUENCY_HZ)
            gen.set_power(LEVEL_DBM)
            if (errors := gen.errors()) or gen.power_dBm() != LEVEL_DBM:
                print(f"coupler_check: level not set ({errors}): stop", file=sys.stderr)
                return 2
            off = rx.capture(SAMPLES)
            gen.set_output(True)
            try:
                on = rx.capture(SAMPLES)
            finally:
                gen.set_output(False)
            if errors := gen.errors():
                print(f"coupler_check: SMB100A errors {errors}: stop", file=sys.stderr)
                return 2
        finally:
            gen.set_output(False)
            gen.set(f":SOUR:POW:LIM:AMPL {DEFAULT_LIMIT_DBM}")
            gen.set_frequency(found_hz)
            gen.set_power(found_dbm)
            print(
                "SMB100A left: f",
                gen.frequency_hz(),
                "p",
                gen.power_dBm(),
                "out",
                gen.output(),
                "limit",
                gen.query(":SOUR:POW:LIM:AMPL?"),
            )
    rx2, txrx = (
        Reading(measure(a), measure(b), float(np.max(np.abs(a))))
        for a, b in zip(on, off, strict=True)
    )
    for name, reading in (("RX2", rx2), ("TX/RX", txrx)):
        print(
            f"{name}: {reading.on_dbfs:.1f} dBFS on, {reading.off_dbfs:.1f} off,"
            f" SNR {reading.snr_db:.1f} dB, peak {reading.peak:.3f} of full scale"
        )
        if reading.peak > CLIP_MAGNITUDE:
            print(f"coupler_check: {name} near clipping", file=sys.stderr)
    result = verdict(rx2, txrx)
    print(
        f"TX/RX - RX2 = {txrx.on_dbfs - rx2.on_dbfs:.1f} dB"
        f" (expected {EXPECTED_DB}, swapped {SWAPPED_DB}): {result}"
    )
    return 0 if result is Verdict.PASS else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check Setup A's coupler direction at -40 dBm."
    )
    parser.add_argument(
        "--sdr", default="driver=uhd,type=b200", help="SoapySDR device args"
    )
    return run(parser.parse_args().sdr)


if __name__ == "__main__":
    sys.exit(main())
