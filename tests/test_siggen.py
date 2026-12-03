import argparse
from collections.abc import Collection, Iterable
from typing import cast

import pytest
import pyvisa
from ee_instruments import scpi
from pyvisa.constants import StatusCode

import auto_sinad
import siggen
import siggen_hp8663a
import siggen_rs_smb100a

# The adapters only use the resource manager when opened, which these
# tests never do.
UNUSED_RESOURCE_MANAGER = cast(pyvisa.ResourceManager, None)


class RecordingSigGen:
    def __init__(self, fail_on: Collection[str] = ()) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.fail_on = fail_on

    def _record(self, *call: object) -> None:
        self.calls.append(call)
        if call[0] in self.fail_on:
            raise RuntimeError(f"{call[0]} failed")

    def open(self) -> None:
        self._record("open")

    def close(self) -> None:
        self._record("close")

    def set_frequency(self, frequency_Hz: float) -> None:
        self._record("set_frequency", frequency_Hz)

    def set_fm(self, rate_Hz: float, deviation_Hz: float) -> None:
        self._record("set_fm", rate_Hz, deviation_Hz)

    def set_power(self, power_dBm: float) -> None:
        self._record("set_power", power_dBm)

    def set_output(self, on: bool) -> None:
        self._record("set_output", on)


def test_opened_turns_output_off_when_the_block_raises() -> None:
    gen = RecordingSigGen()
    with pytest.raises(ValueError), siggen.opened(gen):
        gen.set_output(True)
        raise ValueError
    assert gen.calls == [
        ("open",),
        ("set_output", True),
        ("set_output", False),
        ("close",),
    ]


def test_opened_closes_even_if_turning_output_off_fails() -> None:
    gen = RecordingSigGen(fail_on=("set_output",))
    with pytest.raises(RuntimeError), siggen.opened(gen):
        pass
    assert gen.calls[-1] == ("close",)


class FakeHPDriver:
    def __init__(self) -> None:
        self.sent_levels: list[float | None] = []
        self.power_dBm: float | None = None

    def set_power(self, power_dBm: float) -> None:
        self.power_dBm = power_dBm

    def set_output(self, on: bool) -> None:
        if on:
            self.sent_levels.append(self.power_dBm)


def test_hp8663a_applies_power_while_output_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gen = siggen_hp8663a.HP8663A(UNUSED_RESOURCE_MANAGER, "unused")
    driver = FakeHPDriver()
    monkeypatch.setattr(gen, "driver", driver)
    gen.set_power(-120)
    assert driver.sent_levels == []
    gen.set_output(True)
    gen.set_power(-110)
    assert driver.sent_levels == [-120, -110]


class FakeSCPI:
    """
    A SCPI instrument that takes every setting, except those it refuses.

    It implements ee_instruments.scpi.Resource, so a query arrives as a
    write of the header with "?" and then a read.  The driver checks
    *OPC? and the error queue after each batch of settings.  Setting a
    header in `refuse` queues its error.  A read with no query pending
    times out, as the driver's flush on open expects.
    """

    def __init__(
        self,
        overrides: dict[str, str] | None = None,
        refuse: dict[str, str] | None = None,
    ) -> None:
        self.settings: dict[str, str] = {}
        # Commands without a value, such as *RST, in the order sent.
        self.commands: list[str] = []
        self.overrides = overrides or {}
        self.refuse = refuse or {}
        self.errors: list[str] = []
        self.answer: str | None = None
        self.timeout = 10e3
        self.read_termination = "\n"
        self.write_termination = "\n"

    def write(self, message: str) -> int:
        if message.endswith("?"):
            self.answer = self._answer(message.removesuffix("?"))
        elif " " in message:
            (header, value) = message.split(" ")
            self.settings[header] = value
            if header in self.refuse:
                self.errors.append(self.refuse[header])
        else:
            self.commands.append(message)
        return len(message)

    def _answer(self, header: str) -> str:
        if header == "*OPC":
            return "1"
        if header == "SYST:ERR":
            return self.errors.pop(0) if self.errors else '0,"No error"'
        if header in self.overrides:
            return self.overrides[header]
        return {"ON": "1"}.get(self.settings[header], self.settings[header])

    def read(self) -> str:
        if self.answer is None:
            raise pyvisa.errors.VisaIOError(StatusCode.error_timeout)
        (answer, self.answer) = (self.answer, None)
        return answer

    def write_raw(self, message: bytes) -> int:
        return self.write(message.decode())

    def read_bytes(self, count: int) -> bytes:
        return self.read().encode()[:count]

    def clear(self) -> None:
        self.answer = None

    def close(self) -> None:
        pass


def make_rs_smb100a(inst: FakeSCPI) -> siggen_rs_smb100a.RhodeSchwarzSMB100A:
    gen = siggen_rs_smb100a.RhodeSchwarzSMB100A(UNUSED_RESOURCE_MANAGER, "unused")
    gen.driver.inst = inst
    return gen


def test_rs_smb100a_sets_internal_fm() -> None:
    inst = FakeSCPI()
    make_rs_smb100a(inst).set_fm(1000.0, 3000.0)
    assert inst.settings == {
        ":FM:SOUR": "INTernal",
        ":LFO:FREQ": "1000.0",
        ":FM:DEV": "3000.0",
        ":FM:STAT": "ON",
    }


def test_rs_smb100a_refuses_fm_it_did_not_take() -> None:
    # As when the deviation is clipped to the carrier's limit.
    inst = FakeSCPI(overrides={":FM:DEV": "+2.000000E+03"})
    with pytest.raises(scpi.SettingsMismatch, match="FM"):
        make_rs_smb100a(inst).set_fm(1000.0, 3000.0)


def test_rs_smb100a_raises_on_fm_it_refused() -> None:
    # As when the deviation exceeds what the carrier allows.
    inst = FakeSCPI(refuse={":FM:DEV": '-222,"Data out of range"'})
    with pytest.raises(scpi.ScpiError, match="out of range"):
        make_rs_smb100a(inst).set_fm(1000.0, 3000.0)


class FakeResourceManager:
    def __init__(self, inst: FakeSCPI) -> None:
        self.inst = inst

    def open_resource(self, resource_name: str, **kwargs: object) -> FakeSCPI:
        return self.inst


# As a 2015 answers: a string in double quotes, short forms, SCPI numbers.
KEITHLEY_ANSWERS = {
    ":SENS:FUNC": '"DIST"',
    ":SENS:DIST:SFIL": "NONE",
    ":SENS:DIST:TYPE": "SINAD",
    ":UNIT:DIST": "DB",
    ":SENS:DIST:LCO": "+2.00000E+02",
    ":SENS:DIST:HCO": "+4.00000E+03",
    ":SENS:DIST:FREQ": "+1.00012E+03",
}


def test_open_keithley_measures_sinad_in_the_passband() -> None:
    inst = FakeSCPI(overrides=KEITHLEY_ANSWERS)
    meter = auto_sinad._open_keithley(
        cast(pyvisa.ResourceManager, FakeResourceManager(inst)),
        "unused",
        200.0,
        4000.0,
    )
    assert inst.commands == ["*CLS", "*RST"]
    assert inst.settings == {
        ":SENS:FUNC": "'DISTortion'",
        ":SENS:DIST:TYPE": "SINAD",
        ":UNIT:DIST": "DB",
        ":SENS:DIST:SFIL": "NONE",
        ":SENS:DIST:RANG:AUTO": "ON",
        ":SENS:DIST:FREQ:AUTO": "ON",
        ":SENS:DIST:LCO": "200.0",
        ":SENS:DIST:LCO:STAT": "ON",
        ":SENS:DIST:HCO": "4000.0",
        ":SENS:DIST:HCO:STAT": "ON",
    }
    assert meter.fundamental_hz() == 1000.12


def test_open_keithley_refuses_a_cutoff_it_clipped() -> None:
    inst = FakeSCPI(overrides=KEITHLEY_ANSWERS | {":SENS:DIST:LCO": "+2.50000E+01"})
    with pytest.raises(scpi.SettingsMismatch, match="LCO"):
        auto_sinad._open_keithley(
            cast(pyvisa.ResourceManager, FakeResourceManager(inst)),
            "unused",
            25.5,
            4000.0,
        )


def test_open_keithley_refuses_a_function_it_did_not_take() -> None:
    inst = FakeSCPI(overrides=KEITHLEY_ANSWERS | {":SENS:FUNC": '"VOLT:AC"'})
    with pytest.raises(scpi.SettingsMismatch, match="SENS:FUNC"):
        auto_sinad._open_keithley(
            cast(pyvisa.ResourceManager, FakeResourceManager(inst)),
            "unused",
            200.0,
            4000.0,
        )


def test_open_keithley_raises_on_a_cutoff_it_refused() -> None:
    inst = FakeSCPI(refuse={":SENS:DIST:LCO": '-222,"Parameter data out of range"'})
    with pytest.raises(scpi.ScpiError, match="out of range"):
        auto_sinad._open_keithley(
            cast(pyvisa.ResourceManager, FakeResourceManager(inst)),
            "unused",
            200.0,
            4000.0,
        )


class FakeHPInst:
    """
    An HP-IB instrument answering MS and serial polls as told.

    It implements ee_instruments.scpi.Resource and PolledResource; the
    driver sends its program codes as raw bytes.
    """

    def __init__(self, status_bytes: Iterable[int]) -> None:
        self.sent: list[str] = []
        self.status_bytes = list(status_bytes)
        self.timeout = 10e3
        self.read_termination = "\n"
        self.write_termination = "\n"

    def write(self, message: str) -> int:
        return self.write_raw(message.encode())

    def write_raw(self, message: bytes) -> int:
        self.sent.append(message.decode())
        return len(message)

    def read(self) -> str:
        return "00,000,0\r\n"

    def read_bytes(self, count: int) -> bytes:
        return self.read().encode()[:count]

    def read_stb(self) -> int:
        return self.status_bytes.pop(0)

    def clear(self) -> None:
        pass

    def close(self) -> None:
        pass


def make_hp8663a(inst: FakeHPInst) -> siggen_hp8663a.HP8663A:
    gen = siggen_hp8663a.HP8663A(UNUSED_RESOURCE_MANAGER, "unused")
    gen.driver.inst = inst
    return gen


def test_hp8663a_sets_internal_fm() -> None:
    inst = FakeHPInst([0, 0])
    make_hp8663a(inst).set_fm(1000.0, 3000.0)
    assert inst.sent == ["MS\n", "FM3KZMF1000HZ\n", "MS\n"]


def test_hp8663a_refuses_fm_it_rejected() -> None:
    # An entry error left from before is cleared, not blamed on this entry.
    inst = FakeHPInst([2, 2])
    with pytest.raises(ValueError, match="rejected"):
        make_hp8663a(inst).set_fm(1000.0, 30e3)


def fm_args(**kwargs: object) -> argparse.Namespace:
    defaults = {
        "modulation_from_front_panel": False,
        "mod_rate": None,
        "deviation": None,
    }
    return argparse.Namespace(**(defaults | kwargs))


def test_fm_settings_default_to_the_tia_test_modulation() -> None:
    assert auto_sinad._fm_settings(fm_args()) == (1000.0, 3000.0)


def test_fm_settings_from_front_panel_are_none() -> None:
    assert auto_sinad._fm_settings(fm_args(modulation_from_front_panel=True)) == (
        None,
        None,
    )


def test_fm_settings_reject_deviation_with_front_panel() -> None:
    with pytest.raises(ValueError):
        auto_sinad._fm_settings(
            fm_args(modulation_from_front_panel=True, deviation=1500.0)
        )
