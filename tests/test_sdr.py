import sys
from types import SimpleNamespace
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

import sdr

TIMEOUT, OVERFLOW = -1, -4
HAS_TIME = 4
TUNING = sdr.Tuning(frequency_hz=100e6, sample_rate=1e6, gain_db=50.0)
SAMPLES = 3 * sdr.BLOCK + 5


class FakeDevice:
    """A device whose every capture leaves `leftover` results behind."""

    def __init__(self) -> None:
        self.leftover: list[int] = []
        self.queue: list[int] = []
        self.fail_at: int | None = None
        self.active = False
        self.reads = 0
        self.starts: list[tuple[int, int]] = []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("set"):
            return lambda *args: "stream"
        raise AttributeError(name)

    def getHardwareTime(self) -> int:
        return 1000

    def activateStream(self, stream: str, flags: int = 0, time_ns: int = 0) -> None:
        self.active = True
        self.starts.append((flags, time_ns))

    def deactivateStream(self, stream: str) -> None:
        self.active = False
        self.queue = list(self.leftover)

    def closeStream(self, stream: str) -> None:
        assert not self.active

    def readStream(
        self,
        stream: str,
        buffers: list[npt.NDArray[np.complex64]],
        n: int,
        timeoutUs: int,
    ) -> SimpleNamespace:
        if self.queue:
            ret, value = self.queue.pop(0), -1
        elif not self.active:
            ret, value = TIMEOUT, 0
        else:
            self.reads += 1
            # Short reads, as a real device gives.
            ret, value = min(n, 3000), 1
            if self.reads == self.fail_at:
                ret = OVERFLOW
        for buffer in buffers:
            buffer[: max(ret, 0)] = value
        return SimpleNamespace(ret=ret)


@pytest.fixture
def device(monkeypatch: pytest.MonkeyPatch) -> FakeDevice:
    fake = FakeDevice()
    soapy = SimpleNamespace(
        Device=lambda args: fake,
        SOAPY_SDR_RX=1,
        SOAPY_SDR_CF32="CF32",
        SOAPY_SDR_TIMEOUT=TIMEOUT,
        SOAPY_SDR_HAS_TIME=HAS_TIME,
        SoapySDR_errToStr=str,
    )
    monkeypatch.setitem(sys.modules, "SoapySDR", soapy)
    return fake


def receiver(channels: int) -> sdr.Receiver:
    return sdr.Receiver("", [sdr.Channel(i, "RX2") for i in range(channels)], TUNING)


def test_leftovers_are_not_measured(device: FakeDevice) -> None:
    device.leftover = [100, OVERFLOW, 200]
    with receiver(2) as rx:
        for _ in range(2):
            captured = rx.capture(SAMPLES)
            assert [len(iq) for iq in captured] == [SAMPLES, SAMPLES]
            assert all(np.all(iq == 1) for iq in captured)


def test_overflow_in_a_capture_raises(device: FakeDevice) -> None:
    # Past the settling reads, three to a block.
    device.fail_at = 3 * sdr.SETTLE_BLOCKS + 2
    with receiver(1) as rx, pytest.raises(sdr.SdrError):
        rx.capture(SAMPLES)


@pytest.mark.parametrize(
    ("channels", "start"), [(1, (0, 0)), (2, (HAS_TIME, 1000 + sdr.START_DELAY_NS))]
)
def test_several_channels_start_at_a_set_time(
    device: FakeDevice, channels: int, start: tuple[int, int]
) -> None:
    with receiver(channels) as rx:
        rx.capture(SAMPLES)
    assert device.starts == [start]


@pytest.mark.parametrize("readings", [["true"], ["false", "false", "true"]])
def test_waits_for_lock_to_a_reference(
    device: FakeDevice, monkeypatch: pytest.MonkeyPatch, readings: list[str]
) -> None:
    monkeypatch.setattr(sdr, "LOCK_POLL_S", 0.0)
    monkeypatch.setattr(device, "listSensors", lambda: ["ref_locked"], raising=False)
    monkeypatch.setattr(device, "readSensor", lambda _: readings.pop(0), raising=False)
    with sdr.Receiver("", [sdr.Channel(0, "RX2")], TUNING, clock_source="gpsdo"):
        assert not readings


@pytest.mark.parametrize("sensors", [[], ["ref_locked"]])
def test_no_lock_is_refused(
    device: FakeDevice, monkeypatch: pytest.MonkeyPatch, sensors: list[str]
) -> None:
    monkeypatch.setattr(sdr, "LOCK_TIMEOUT_S", 0.0)
    monkeypatch.setattr(sdr, "LOCK_POLL_S", 0.0)
    monkeypatch.setattr(device, "listSensors", lambda: sensors, raising=False)
    monkeypatch.setattr(device, "readSensor", lambda _: "false", raising=False)
    receiver = sdr.Receiver("", [sdr.Channel(0, "RX2")], TUNING, clock_source="gpsdo")
    with pytest.raises(sdr.SdrError, match="not locked"), receiver:
        pass
