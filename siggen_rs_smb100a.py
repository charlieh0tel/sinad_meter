import pyvisa
from ee_instruments import rs_smb100a, scpi

import siggen


class RhodeSchwarzSMB100A:
    api_version = siggen.API_VERSION
    name = "rssmb100a"
    pretty_name = "R&S SMB100A"
    default_resource = "TCPIP::rssmb100a180609.local::INSTR"

    def __init__(
        self, resource_manager: pyvisa.ResourceManager, resource_name: str
    ) -> None:
        self.driver = rs_smb100a.RhodeSchwarzSMB100A(resource_manager, resource_name)

    def open(self) -> None:
        self.driver.open()

    def close(self) -> None:
        self.driver.close()

    def set_frequency(self, frequency_Hz: float) -> None:
        self.driver.set_frequency(frequency_Hz)

    def set_fm(self, rate_Hz: float, deviation_Hz: float) -> None:
        self.driver.set_fm(rate_hz=rate_Hz, deviation_hz=deviation_Hz)
        # The driver reads nothing back, and the generator may clip a
        # deviation beyond the carrier's limit without queuing an error.
        expected = rs_smb100a.FmState(
            on=True,
            source=rs_smb100a.FmSource.INTERNAL,
            rate_hz=rate_Hz,
            deviation_hz=deviation_Hz,
        )
        if (actual := self.driver.fm()) != expected:
            mismatch = scpi.Mismatch("FM", str(expected), str(actual))
            raise scpi.SettingsMismatch(self.driver.resource_name, [str(mismatch)])

    def set_power(self, power_dBm: float) -> None:
        self.driver.set_power(power_dBm)

    def set_output(self, on: bool) -> None:
        self.driver.set_output(on)


siggen.register(RhodeSchwarzSMB100A)
