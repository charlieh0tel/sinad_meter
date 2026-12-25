import argparse
import importlib
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

import source

# How sounddevice fails on a machine with PortAudio but no audio host: it
# defines PortAudioError, then raises it while starting PortAudio at the
# end of its own import.
FAILING_SOUNDDEVICE = """
class PortAudioError(Exception):
    pass

raise {error}("Error initializing PortAudio: PulseAudio_Initialize: "
              "Can't connect to server")
"""


@pytest.fixture
def import_with_sounddevice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str], None]:
    """Imports source_portaudio fresh, with a sounddevice that raises error."""

    def run(error: str) -> None:
        (tmp_path / "sounddevice.py").write_text(
            FAILING_SOUNDDEVICE.format(error=error)
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        for name in ("sounddevice", "source_portaudio"):
            monkeypatch.delitem(sys.modules, name, raising=False)
        importlib.import_module("source_portaudio")

    return run


def test_portaudio_that_cannot_start_is_unusable(
    import_with_sounddevice: Callable[[str], None],
) -> None:
    with pytest.raises(source.UnusableBackendError, match="PortAudio could not start"):
        import_with_sounddevice("PortAudioError")


def test_other_import_errors_propagate(
    import_with_sounddevice: Callable[[str], None],
) -> None:
    with pytest.raises(ValueError):
        import_with_sounddevice("ValueError")


# A sounddevice that imports, for testing source_portaudio without an
# audio host: CI's runner has PortAudio but no server for it to reach.
# Opening a stream is an error, since the tests are of what comes first.
WORKING_SOUNDDEVICE = """
class PortAudioError(Exception):
    pass

class CallbackFlags:
    pass

def query_devices():
    return []

def InputStream(**kwargs):
    raise AssertionError("InputStream opened")
"""

# The device probe runs in a real child process; these stand in for what
# PortAudio does there.
CRASH = "import os, signal; os.kill(os.getpid(), signal.SIGSEGV)"


@pytest.fixture
def portaudio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """source_portaudio, imported fresh with WORKING_SOUNDDEVICE."""
    (tmp_path / "sounddevice.py").write_text(WORKING_SOUNDDEVICE)
    monkeypatch.syspath_prepend(str(tmp_path))
    for name in ("sounddevice", "source_portaudio"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    # The real module may be registered already; this copy is not to be.
    monkeypatch.setattr(source.SOURCE_REGISTRY, "register", lambda item: item)
    return importlib.import_module("source_portaudio")


def test_a_device_that_crashes_portaudio_is_refused(
    portaudio: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(portaudio, "_PROBE", CRASH)
    with pytest.raises(RuntimeError, match=r"'default' crashed PortAudio \(SIGSEGV\)"):
        portaudio._check_device_opens("default", 48_000.0)


def test_a_device_that_fails_cleanly_is_left_to_the_open(
    portaudio: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(portaudio, "_PROBE", "raise SystemExit(1)")
    portaudio._check_device_opens(99, 48_000.0)


def test_a_probe_that_cannot_finish_is_noted_not_passed(
    portaudio: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(portaudio, "_PROBE", "import time; time.sleep(30)")
    monkeypatch.setattr(portaudio, "PROBE_TIMEOUT_S", 0.5)
    portaudio._check_device_opens(0, 48_000.0)
    assert "could not check that device 0 opens" in capsys.readouterr().err


def test_the_source_does_not_open_a_device_that_crashes(
    portaudio: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(portaudio, "_PROBE", CRASH)
    args = argparse.Namespace(
        device="pipewire", sample_frequency=48_000.0, record_length=0.25
    )
    with pytest.raises(RuntimeError, match="crashed PortAudio"):
        portaudio.PortAudioSource(args)
    assert "failed to open sound device" in capsys.readouterr().err
