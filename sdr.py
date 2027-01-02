#
# Receive complex baseband (I/Q) from an SDR through SoapySDR.
#
# SoapySDR's Python binding is not on PyPI: it comes from the system's
# python3-soapysdr, so it is imported only when a device is opened, and
# everything that measures I/Q takes arrays and never needs it.
#

import importlib
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Self

import numpy as np
import numpy.typing as npt

# Samples read per call to readStream.
BLOCK = 8192
# How long one readStream may wait, in microseconds.
TIMEOUT_US = 1_000_000
# Blocks thrown away after the stream starts, while the front end settles.
SETTLE_BLOCKS = 16
# How far ahead a stream of several channels is set to start, in
# nanoseconds: time for the command to reach the device.
START_DELAY_NS = 100_000_000
# How long a stopped stream must be silent to count as empty, in
# microseconds, and the most reads spent emptying it.
DRAIN_TIMEOUT_US = 20_000
MAX_DRAIN_READS = 10_000
# The clock source that is the SDR's own, with nothing to lock to.
INTERNAL_CLOCK = "internal"
# How long the SDR may take to lock to any other, and how often to look,
# in seconds.
LOCK_TIMEOUT_S = 10.0
LOCK_POLL_S = 0.2


class SdrError(RuntimeError):
    """The device refused a setting, or a stream read failed."""


@dataclass(frozen=True)
class Channel:
    """One receive channel as it is to be set up."""

    index: int
    antenna: str


@dataclass(frozen=True)
class Tuning:
    """The settings every channel shares."""

    # The RF center frequency, in Hz.
    frequency_hz: float
    sample_rate: float
    # Fixed gain, in dB: AGC is always off.
    gain_db: float


class Receiver:
    """An SDR's receive channels, opened, tuned and streaming together."""

    def __init__(
        self,
        args: str,
        channels: Sequence[Channel],
        tuning: Tuning,
        *,
        clock_source: str | None = None,
    ) -> None:
        self.args = args
        self.channels = list(channels)
        self.tuning = tuning
        self.clock_source = clock_source
        self._device: Any = None
        self._stream: Any = None

    def __enter__(self) -> Self:
        self._soapy: Any = importlib.import_module("SoapySDR")
        self._device = self._soapy.Device(self.args)
        try:
            self._configure()
        except BaseException:
            self._device = None
            raise
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._stream is not None:
            self._device.closeStream(self._stream)
            self._stream = None
        self._device = None

    def _configure(self) -> None:
        rx = self._soapy.SOAPY_SDR_RX
        device = self._device
        if self.clock_source is not None:
            device.setClockSource(self.clock_source)
            if self.clock_source != INTERNAL_CLOCK:
                self._await_lock()
        for channel in self.channels:
            device.setSampleRate(rx, channel.index, self.tuning.sample_rate)
            device.setAntenna(rx, channel.index, channel.antenna)
            device.setGainMode(rx, channel.index, False)
            device.setGain(rx, channel.index, self.tuning.gain_db)
            device.setFrequency(rx, channel.index, self.tuning.frequency_hz)
        # One stream for every capture: closing and reopening it while the
        # device still has samples to send overflows the next one.
        self._stream = device.setupStream(
            rx, self._soapy.SOAPY_SDR_CF32, [channel.index for channel in self.channels]
        )

    def _await_lock(self) -> None:
        """Waits for the SDR to lock to its reference, whether or not that
        reference is itself locked to GPS.  Raises SdrError if it does not,
        or cannot be asked."""
        deadline = time.monotonic() + LOCK_TIMEOUT_S
        while (locked := self.sensor("ref_locked")) != "true":
            if locked is None or time.monotonic() > deadline:
                raise SdrError(
                    f"not locked to the {self.clock_source} reference:"
                    f" ref_locked reads {locked}"
                )
            time.sleep(LOCK_POLL_S)

    def actual(self) -> list[dict[str, object]]:
        """What the device reports for each channel, to record with a
        measurement: the settings asked for are not what it has."""
        rx = self._soapy.SOAPY_SDR_RX
        device = self._device
        return [
            {
                "channel": channel.index,
                "antenna": device.getAntenna(rx, channel.index),
                "frequency_hz": device.getFrequency(rx, channel.index),
                "sample_rate": device.getSampleRate(rx, channel.index),
                "gain_db": device.getGain(rx, channel.index),
                "rf_hz": device.getFrequency(rx, channel.index, "RF"),
                "dsp_hz": device.getFrequency(rx, channel.index, "BB"),
                "dc_offset_tracking": device.getDCOffsetMode(rx, channel.index),
                "iq_balance_tracking": device.getIQBalanceMode(rx, channel.index),
            }
            for channel in self.channels
        ]

    def set_gain(self, gain_db: float) -> None:
        """Change every channel's gain; raises SdrError unless it took."""
        rx = self._soapy.SOAPY_SDR_RX
        for channel in self.channels:
            self._device.setGain(rx, channel.index, gain_db)
            if (actual := self._device.getGain(rx, channel.index)) != gain_db:
                raise SdrError(f"gain reads {actual} dB, not {gain_db}")

    def sensor(self, name: str) -> str | None:
        """A device sensor's reading, or None if the device has none by
        that name (logged)."""
        if name not in self._device.listSensors():
            print(f"sdr: no sensor {name!r}", file=sys.stderr)
            return None
        return str(self._device.readSensor(name))

    def capture(self, samples: int) -> list[npt.NDArray[np.complex64]]:
        """`samples` consecutive samples from every channel, taken after the
        call and once the front end settles.  Raises SdrError on any failed or short
        read: a dropped block must never be measured as if it were there."""
        stream = self._stream
        count = len(self.channels)
        scratch = [np.empty(BLOCK, np.complex64) for _ in range(count)]
        self._drain(stream, scratch)
        self._activate(stream)
        try:
            for _ in range(SETTLE_BLOCKS):
                self._read(stream, scratch, BLOCK)
            out = [np.empty(samples, np.complex64) for _ in range(count)]
            for done in range(0, samples, BLOCK):
                n = min(BLOCK, samples - done)
                self._read(stream, [buffer[done : done + n] for buffer in out], n)
            return out
        finally:
            self._device.deactivateStream(stream)

    def _drain(self, stream: Any, scratch: list[npt.NDArray[np.complex64]]) -> None:
        """Discard what the last capture left in the stopped stream: samples
        from before this one, and the overflow that stopping can cause."""
        for _ in range(MAX_DRAIN_READS):
            result = self._device.readStream(
                stream, scratch, BLOCK, timeoutUs=DRAIN_TIMEOUT_US
            )
            if result.ret == self._soapy.SOAPY_SDR_TIMEOUT:
                return
        raise SdrError("a stopped stream never emptied")

    def _activate(self, stream: Any) -> None:
        """Start the stream.  Several channels start at one set time:
        UHD refuses to start them "now", as they would not be aligned."""
        device = self._device
        if len(self.channels) == 1:
            device.activateStream(stream)
            return
        start = device.getHardwareTime() + START_DELAY_NS
        device.activateStream(stream, self._soapy.SOAPY_SDR_HAS_TIME, start)

    def _read(
        self, stream: Any, buffers: list[npt.NDArray[np.complex64]], n: int
    ) -> None:
        """Exactly n samples into each buffer, or SdrError."""
        got = 0
        while got < n:
            views = [buffer[got:n] for buffer in buffers]
            result = self._device.readStream(
                stream, views, n - got, timeoutUs=TIMEOUT_US
            )
            if result.ret <= 0:
                raise SdrError(
                    f"readStream returned {result.ret}"
                    f" ({self._soapy.SoapySDR_errToStr(result.ret)})"
                )
            got += result.ret
