#
# What every run on Setup A (TEST_PLAN.md, Bench) shares: the SMB100A
# made safe for the SDR before its RF is turned on, and put back after.
#

from collections.abc import Generator
from contextlib import contextmanager

from ee_instruments import config, rs_smb100a

# The SMB100A's level limit for a session, and its default, restored.
LIMIT_DBM = -5.0
DEFAULT_LIMIT_DBM = 14.0
LIMIT = ":SOUR:POW:LIM:AMPL"
# From the SMB100A's output to the SDR's RX2, nominal.
RX2_LOSS_DB = 42.4
SDR_ARGS = "driver=uhd,type=b200"
# The SDR's own clock adds the least noise; the GPS module's is for carrier
# offset.  With the module fitted "external" is not to be used.
SDR_CLOCK = "internal"
SDR_GPS_CLOCK = "gpsdo"


class BenchError(RuntimeError):
    """The bench is not as the run needs it: stop."""


def set_level(gen: rs_smb100a.RhodeSchwarzSMB100A, level_dbm: float) -> None:
    """Set the level, raising BenchError unless it took.  Over the limit
    the SMB100A reads back the level asked for, so that is refused here."""
    if level_dbm > LIMIT_DBM:
        raise BenchError(f"level {level_dbm} dBm is over the limit, {LIMIT_DBM} dBm")
    gen.set_power(level_dbm)
    if (actual := gen.power_dBm()) != level_dbm:
        raise BenchError(f"level reads {actual} dBm, not {level_dbm}")


@contextmanager
def generator() -> Generator[rs_smb100a.RhodeSchwarzSMB100A, None, None]:
    """The SMB100A, preset, RF off and its level limit set.  Afterwards RF
    is off and the frequency, level and limit are as found or default.

    Raises BenchError, changing nothing, if its RF is on: someone may be
    using it."""
    resource = config.Config.load().optional_string("rs_smb100a", "resource")
    if resource is None:
        raise BenchError("no [rs_smb100a] resource in the config")
    with rs_smb100a.RhodeSchwarzSMB100A.at(resource) as gen:
        if gen.output():
            raise BenchError("the SMB100A's RF is on: in use?")
        frequency_hz, level_dbm = gen.frequency_hz(), gen.power_dBm()
        print(f"SMB100A as found: {frequency_hz} Hz, {level_dbm} dBm, RF off")
        try:
            gen.preset()
            gen.set_output(False)
            gen.set(f"{LIMIT} {LIMIT_DBM}")
            if (limit := float(gen.query(f"{LIMIT}?"))) != LIMIT_DBM:
                raise BenchError(f"level limit reads {limit} dBm, not {LIMIT_DBM}")
            yield gen
        finally:
            gen.set_output(False)
            gen.set(f"{LIMIT} {DEFAULT_LIMIT_DBM}")
            gen.set_frequency(frequency_hz)
            gen.set_power(level_dbm)
            print(
                f"SMB100A left: {gen.frequency_hz()} Hz, {gen.power_dBm()} dBm,"
                f" RF {'ON' if gen.output() else 'off'},"
                f" limit {gen.query(f'{LIMIT}?')} dBm"
            )
