from collections.abc import Iterator
from types import SimpleNamespace

import pytest

import setup_a


class FakeGenerator:
    """Records what it is set to; `limit_sticks` False ignores the limit."""

    def __init__(self) -> None:
        self.on = False
        self.hz, self.dbm, self.limit = 927.5e6, -20.0, 14.0
        self.limit_sticks = True
        self.writes = 0

    def __enter__(self) -> "FakeGenerator":
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def output(self) -> bool:
        return self.on

    def set_output(self, on: bool) -> None:
        self.writes += 1
        self.on = on

    def preset(self) -> None:
        self.writes += 1
        self.hz, self.dbm = 1e9, -30.0

    def frequency_hz(self) -> float:
        return self.hz

    def set_frequency(self, hz: float) -> None:
        self.hz = hz

    def power_dBm(self) -> float:
        return self.dbm

    def set_power(self, dbm: float) -> None:
        self.dbm = dbm

    def set(self, command: str) -> None:
        if self.limit_sticks:
            self.limit = float(command.split()[1])

    def query(self, command: str) -> str:
        return str(self.limit)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGenerator]:
    gen = FakeGenerator()
    monkeypatch.setattr(
        "setup_a.config.Config.load",
        lambda: SimpleNamespace(optional_string=lambda section, key: "resource"),
    )
    monkeypatch.setattr(
        "setup_a.rs_smb100a.RhodeSchwarzSMB100A.at", lambda resource: gen
    )
    yield gen


def test_is_limited_in_use_and_restored_after(fake: FakeGenerator) -> None:
    with setup_a.generator() as gen:
        assert fake.limit == setup_a.LIMIT_DBM
        setup_a.set_level(gen, -5.0)
        gen.set_output(True)
    assert (fake.on, fake.hz, fake.dbm, fake.limit) == (False, 927.5e6, -20.0, 14.0)


def test_rf_goes_off_when_a_run_fails(fake: FakeGenerator) -> None:
    with pytest.raises(ZeroDivisionError), setup_a.generator() as gen:
        gen.set_output(True)
        raise ZeroDivisionError
    assert (fake.on, fake.limit) == (False, 14.0)


def test_a_generator_in_use_is_left_alone(fake: FakeGenerator) -> None:
    fake.on = True
    with pytest.raises(setup_a.BenchError, match="in use"), setup_a.generator():
        pass
    assert fake.on
    assert fake.writes == 0


def test_a_limit_that_does_not_take_stops_the_run(fake: FakeGenerator) -> None:
    fake.limit_sticks = False
    with pytest.raises(setup_a.BenchError, match="limit reads"), setup_a.generator():
        pass


def test_a_level_over_the_limit_is_refused(fake: FakeGenerator) -> None:
    with (
        setup_a.generator() as gen,
        pytest.raises(setup_a.BenchError, match="over the limit"),
    ):
        setup_a.set_level(gen, -4.0)
