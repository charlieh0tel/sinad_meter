# Software SINAD meter

This is a software SINAD meter.  It display both the audio waveform
and the SINAD for the current acquisition window and a filtered SINAD
value as text.

![Image](images/running-on-portaudio.png)
![Image](images/running-on-pydwf-on-ad3.png)

In this video, the synthesizer ramps up power into the receiver and
the SINAD subsequently increases:

[![Watch the meter running](https://img.youtube.com/vi/gy6IAjbTO2o/maxresdefault.jpg)](https://youtu.be/gy6IAjbTO2o)

## Performance

The results match reasonably to a Keithley 2015 THD Multimeter.

![Image](data/sinad_tk981_sn30900133_hp8663a.png)
![Image](data/sinad_tk981_sn30900133_rssmb100a.png)

Note that the plotting script annotates the graph with the standard
12 dB SINAD point.

## Synthesizer Control

If you have an HP 8663A or an R&S SMB100A, the program can
automatically do a SINAD sweep.  This is how the graphs above were
created.  Other HP 8662/8663 models probably work with
`-G hp8663a --modulation-from-front-panel`, kept within their own
frequency range: the FM codes and frequency limits are the 8663A's.

The sweep sets the carrier (`--frequency`, required) and, where the
generator supports it, the TIA-603 test modulation: 1 kHz FM at 3 kHz
deviation by default (`--mod-rate`, `--deviation`; use 1500 Hz for
12.5 kHz channels).  `--modulation-from-front-panel` leaves modulation
as set by hand instead.  The CSV records which was used.  FM on the
HP 8663A follows its manual but has not yet been tried on an
instrument.

### Adding a signal generator

A signal generator is a plain class; it does not import anything from
here.  [`examples/print_siggen.py`](examples/print_siggen.py) is a
complete one that drives no hardware, and the members required are
listed in [`siggen.py`](siggen.py).  There are two ways to use one
without changing this repository.

For a single file:

```
uv run ./auto_sinad.py --siggen-plugin my_siggen.py:MySigGen -G mysiggen ...
```

For a package, declare an entry point in its `pyproject.toml`:

```toml
[project.entry-points."sinad_meter.siggens"]
mysiggen = "my_siggens.mysiggen:MySigGen"
```

and run with it installed for that run only:

```
uv run --with ../my-siggens ./auto_sinad.py -G mysiggen ...
```

An installed plugin that fails to load, lacks a required member, or
takes the name of a built-in generator is reported with a `note:` and
skipped, so the other generators stay usable.  The same problems with a
`--siggen-plugin` file stop the program with an error, since that file
was asked for by name.

## Receiver Audio Acquisition

For acquisition the code supports:
- bog-standard audio capture devices that PortAudio can talk to
- Digilent devices supported by pydwf (but only AD3 is known to work)

A PortAudio device is chosen with `-d`, by index or name; `--list-devices`
lists them.  On a PipeWire desktop with no input (the sound card's profile
Off, as when nothing is plugged into a jack), opening the ALSA `default` or
`pipewire` device crashes PortAudio.  The device is tried first in a child
process, so this stops with an error naming it rather than a segfault.
Use the card's hardware device or `sysdefault`, which bypass PipeWire.


## Running

Dependencies are managed with [uv](https://docs.astral.sh/uv/), including
the instrument drivers, which come from
[ee-instruments](https://github.com/charlieh0tel/ee-instruments) pinned
to a commit in `pyproject.toml`.

The environment is created on demand, so there is nothing to install
first:

```
uv run ./sinad_meter.py
```

`uv run` works for the other scripts here too, e.g. `uv run ./auto_sinad.py`.

## Contributing

Lint and formatting are checked on commit by a git hook run with
[prek](https://github.com/j178/prek), which is pinned in `uv.lock` like
everything else.  Install the hook once per clone:

```
uv run --frozen prek install
```

The hook, the tests, and any other tool run through uv, as
`uv run --frozen …`.  Don't install anything into `.venv` by hand: uv
rebuilds it from the lockfile and will drop it.  To try another Python
version, use `uv run --isolated --python 3.X pytest`, which leaves
`.venv` alone.

It mainly has been tested on Linux.  It appears to run on Windoze fine.

73 DE AI6KG<br />
Christopher Hoover<br />
Mountain View, California

