# Test plan: FM transmitter measurements from I/Q

This plan covers what sinad_meter will measure from an SDR's I/Q, how
each result is checked, and what each check is compared against.
Nothing past the synthetic tests of `fm.py` is built yet, so the
targets are proposals to be confirmed or revised by the first runs.
Figures marked [ee] were measured on this bench by the ee-instruments
session; those marked [check] are from memory and need confirming.

## What is measured

For an amateur FM transmitter, wide (about 2 m, +/-5 kHz maximum
deviation) or narrow (about 33 cm, +/-2.5 kHz):

- carrier offset, and how it drifts: over hours for a repeater's
  free-running oscillator, and from key-up for a mobile's or a
  handheld's crystal as it warms;
- positive and negative peak deviation, CTCSS (PL) tone included, with
  a stated audio bandwidth and detector (see "Peak deviation");
- the PL tone's frequency and deviation;
- SINAD, (S+N+D)/(N+D), of the test tone, PL removed, with 750 us
  de-emphasis on or off, always reported.

Measurements take complex samples and a sample rate and know nothing of
the SDR.  Capture is through SoapySDR, so that no one SDR is assumed.
The first is a USRP B210.

## Frequency reference

Carrier offset is measured with the SDR on a GPS-disciplined 10 MHz:
the B210's own GPS module, fitted since 2027-01-01, on the bench and in
the field.  SINAD and deviation are measured on the SDR's internal
clock, which adds less noise (Phase 2 item 2) and is accurate enough
for both.  With the module fitted nothing goes to REF IN: Ettus does
not support an external reference then.  A transmitter under test never
shares the SDR's reference: a repeater's oscillator is free running, and a
mobile or handheld has whatever crystal it was built with.  So the
offset reported is the transmitter's own, against GPS, and no better
than the SDR's reference.

On the bench the SMB100A stands in for a transmitter, so it always
runs on its internal reference and is never cabled to the house
standard.  No test locks the source and the SDR to one reference:
that is coherent detection, which makes the offset zero by
construction and cancels close-in noise that a real measurement sees.
The same goes for the B210 receiving its own transmission, which
shares one clock: that is a functional check only, and no offset,
residual FM or SINAD is taken from it.

## Principles

- **Two references that do not share a failure**, or the result is
  labeled as checked against one.  A generator's setting is not a
  reference until the generator is checked.  The references table says
  which check is good to which tolerance.
- **Synthetic first.**  Every behavior gets a test on synthetic I/Q
  with an exact answer before it is tried on hardware, and every
  hardware finding that surprises us becomes a synthetic test.
- **Show invariance, not just agreement.**  A clean signal's result
  should not change with the channel filter's width, the tuning offset,
  the sample rate, the input level (between the noise and clipping) or
  the capture length.  Each is swept at least once.
- **Recable as little as possible.**  One standing cabling (Setup A)
  serves every test up to radios; everything else is switched in
  software.  Within it, runs are grouped so that the SSA changes mode
  once.
- **Record everything that affects the answer** (see "Records").

## References

| Quantity | Reference | Good to | Not good for |
| --- | --- | --- | --- |
| Deviation, single tone | Carrier null seen by the SSA in spectrum mode (fully independent) | About 0.1%, fitted as below | |
| Deviation, single tone | Bessel fit of line levels in an FFT of our I/Q | About 0.1% | Shares the SDR's filter, DC spike, image and clock; independent of the demodulator only |
| Deviation, single tone | SSA modulation analyzer, 3 kHz low-pass | -0.1 to -0.3% [ee] | At a 10 kHz low-pass it reads +0.7 to +1.1%, and 1 to 3% low with PL [ee] |
| Deviation | SMB100A internal FM setting | -0.01 to +0.09%, by our nulls | External FM, which is 0.4 to 0.6% low |
| Deviation sign | A known carrier step, and an asymmetric waveform (see Phase 1) | Exact | |
| Carrier offset, steps | The SMB100A stepped +/-1 kHz on its own oscillator: the difference is exact to its ppm error times the step, about 1 mHz | Arithmetic, tuning readback and sign | Absolute offset |
| Carrier offset, absolute | Later (Phase 7): the TinyGTC, a counter on its own GPS, reading the SMB100A's internal 10 MHz | To its resolution over the gate | Until then, absolute offset is checked against one reference only, and labeled so |
| Carrier offset | SSA | Size only | Its sign is unreliable and the driver does not print it [ee] |
| SINAD, two tones | The ratio r, set digitally in one 33512B arb | Exact in r; 0.1 dB in SINAD only 16.4 dB or more above the measured floor | |
| SINAD, two tones | Keithley 2015 on the audio | 0.02 dB on harmonics [ee]; specified 1.5 dB | Non-harmonic tones (18.93 for 20.04 at 1.5 kHz [ee]); PL on (31 to 71 dB on a clean tone [ee]); sees the audio only, not the modulator or the SDR |
| SINAD | SSA `modulation-sinad` (ee-instruments after PR 564) | About 0.05 dB on two tones, with and without PL [ee] | Noise: up to 0.35 dB high [ee]; above about 35 dB (its floor with the SMB100A is 41) |
| PL frequency | Set frequency (crystal derived) | Exact | The SSA: a 20 ms capture holds 1.3 periods of 67 Hz |
| De-emphasis | 750 us response, computed | Exact | |

### Finding a null

Step the deviation through the zero (about +/-1% in 0.1% steps), read
the carrier's level with an RBW well under the tone, and fit the
carrier's amplitude, signed, as a straight line through zero (slope
1.248 per unit of relative error).  Report the crossing and its
uncertainty.  The null's depth alone is weak: 40 dB down places the
deviation only to 0.8%.

| Deviation | Tone (first zero, 2.4048) |
| --- | --- |
| 5 kHz | 2079.2 Hz |
| 3 kHz | 1247.5 Hz |
| 2.5 kHz | 1039.6 Hz |
| 1.5 kHz | 623.8 Hz |

For MOD EXT's response at PL frequencies, a 67.0 Hz tone nulls at
369.8 Hz (5.5201 x 67) and 579.8 Hz (8.6537 x 67) of deviation.

## Bench

### Setup A: the standing cabling

Serves Phases 2 and 3: the SMB100A or the B210's transmitter as the
source, the SSA and the B210's receiver as the receivers.  S1 is the
bench's one resistive splitter (ZFRSC-42, 6 dB between any two ports,
so its ports are interchangeable; cabled as drawn: S from the
SMB100A's pad, 1 to the SSA, 2 to S2's IN).
S2 is a Mini-Circuits ZFDC-20-4-S+ directional coupler (1 to 1000 MHz,
19.5 +/-0.5 dB coupling, 0.4 dB main-line loss, 27 dB directivity
typical, 23 dB above 500 MHz, 2 W maximum), cabled by role: S1 into
IN, OUT to the RX pad, CPL to the TX pad.  On the ZFDC-20-4-S+ that is
IN = port 3, OUT = port 1, CPL = port 2; a ZEDC-15-2B numbers them
IN = 1, OUT = 2, CPL = 3, so never cable by number.  The SMB100A
reaches RX2 on the main line and TX/RX only through the coupling; the
B210's transmitter enters at CPL, reaching S1 through the coupling
and RX2 only through the isolation (coupling plus directivity, 46.5 dB,
42.5 dB above 500 MHz).

The pads are stacked: three 10 dB pads for the 30 dB RX pad, a 6 dB TX
pad, and a standing 6 dB pad between the SMB100A's RF OUT and S1.  The
TX pad and the coupling are shared by the two paths through TX/RX (the
SMB100A into it, the B210 out of it to the SSA), so they trade the
B210's margin at the SSA against TX/RX's margin under -15 dBm; the
pad on the SMB100A's side is the one that buys both.  With the 6 dB
pad there, a TX pad of T dB puts at most -17.5 - T dBm into TX/RX
from the SMB100A's maximum, and the gate needs the B210 at T - 1.5 dBm
or more: since pads of 1 to 10 dB are on hand, T can be picked once
from the B210's measured output, and then stays.  It also gives S1
a steady match whether the SMB100A's output is on or off.

![Setup A: the standing cabling](images/setup_a.svg)

Red levels are with the SMB100A as the source at -10 dBm; purple ones
with the B210 transmitting at +10 dBm on TX/RX.  The B210 reaches the
SSA and the SMB100A's output, and the SMB100A reaches the B210's
TX/RX port as well as RX2.  The B210 transmits on channel B's TX/RX and
receives on channel A's RX2 (proposed), so both work at once.

Levels are through the network only, and nominal: pad tolerance and
mismatch leave the absolute level at RX2 known to about 1 dB until each
path is calibrated once, before cabling, and the calibration recorded.
Nulls are ratios through a linear network, so they are unaffected.
S1's 6 dB holds only with all three of its ports terminated: when the
B210 transmits, the SMB100A (through its pad) stays connected with its
output off.

Own receive reaches RX2 two ways: through the coupler's isolation, and
by what S1 reflects back into IN running down the main line.  Together
they come to roughly -66 to -72 dBm with the B210 at +10 dBm, and the
B210's on-board leakage from TX to RX may be larger than either.  So
own receive is a functional check only: measure its level once, with
and without the cable to TX/RX, and never use it as a pass limit.

Control: each instrument as in the site's `instruments.toml`, the 2015
on GPIB through the E5810A.

| Path | Setting | Level |
| --- | --- | --- |
| SMB100A to SSA | -10 dBm | -22 dBm |
| SMB100A to B210 RX2 | -10 dBm | -52.4 dBm |
| SMB100A to B210 TX/RX | -10 dBm | -47.5 dBm |
| B210 TX to SSA | +10 dBm | -21.5 dBm |
| B210 TX to its own RX2 | +10 dBm | roughly -66 to -72 dBm; measured, not assumed |
| B210 TX to SMB100A RF OUT | +10 dBm | -27.5 dBm |
| SMB100A at its level limit | -5 dBm | -17 dBm at the SSA, -47.4 dBm at RX2, -42.5 dBm at TX/RX |
| B210 TX at maximum | +20 dBm | -11.5 dBm at the SSA, -17.5 dBm at RF OUT |
| SMB100A with no limit | +14 dBm, its maximum [ee]: must never happen | -28.4 dBm at RX2, **-23.5 dBm at TX/RX** |

Proposed, to be confirmed against the actual parts before cabling:

- **Never more than -15 dBm into the SDR**, at RX2 or TX/RX, whether
  or not the B210 is streaming: TX/RX can also be selected as a receive
  input.  With the SMB100A at its maximum, +14 dBm [ee], RX2 gets
  -28.4 dBm and TX/RX -23.5 dBm: about 8 dB under the limit, nominal,
  and about 7.5 dB at the coupling's tolerance.  That margin is for a
  mistake, not for use: the SMB100A's level limit
  (`:SOUR:POW:LIM:AMPL`) is set at -5 dBm at the start of every
  session, before its output is turned on, and read back with
  `:SOUR:POW:LIM:AMPL?`.  A level above the limit queues -221, "Pep
  value greater than defined limit", yet `:POW?` answers the level
  asked for [ee], and that the output is really held at the limit is
  not measured: check the error queue, and treat that error as a stop.
  The limit survives a preset [ee], so at the end, after `OUTP OFF`,
  restore it to its default, 14 dBm.
- **Cabling check at first power**, before any level above -40 dBm:
  the SMB100A at -40 dBm, read RX2 and then TX/RX as a receive input,
  at the same gain.  TX/RX reads about 5 dB above RX2 (-77.5 against
  -82.4 dBm).  About 40 dB above means OUT and CPL are swapped: stop,
  since with the coupler backwards the SMB100A's maximum would put
  -4.4 dBm into TX/RX.  Record each pad's value in the same check; TX/RX
  has only the one 6 dB pad.
- The B210 needs +1.5 dBm for the modulation analyzer's -30 dBm
  minimum, and +4.5 dBm to pass the gate below.  Before Phase 3, measure
  its output against TX gain at each test frequency, on the SSA in
  spectrum mode, read at the carrier (the coupler is specified only to
  1000 MHz, so harmonics reach the SSA at an unknown level).  FM is
  constant envelope, so the waveform can run near full scale: check the
  spectrum for clipping.  No TX pad at all is never used.
- The B210's transmitter starts at minimum gain, and its output is
  uncalibrated: read its level on the SSA **in spectrum mode**, before
  the one change to modulation mode.  Phase 3 item 5 is gated on the
  SSA reading at least -27 dBm at the carrier from the B210 at the
  waveform's peak scaling, 3 dB over the minimum.  It goes only into
  this network, never an antenna.
- Only one source at a time: the other is off, which for the SMB100A
  is `OUTP OFF`, not a low level, and for the B210 its TX stream
  stopped.
- MOD EXT is AC coupled and high impedance; 1 V peak gives the set
  deviation, for the sum of the 33512B's channels 1 and 2.  Both
  channels are set for a high-impedance load (`OUTP:LOAD INF`) and
  channel 1's voltage limit at +/-1 V (`SOUR1:VOLT:LIM` [check that it
  covers the combined signal]).  The 2015's front input is banana
  jacks: use a BNC adapter, and keep the 2015 connected whenever
  external FM is nulled, since its loading is part of the drive.
- The B210's GPS module has its antenna, and its REF IN is left empty.
  So are the SMB100A's REF IN and REF OUT: it runs on its own
  oscillator.  `ref_locked` says that the B210 is locked to the module,
  and `gps_locked` that the module is locked to GPS: offset needs both.
  The SSA's reference is not connected, so its frequency readings run
  free.
- The B210's USB ground joins the bench's grounds: look for residual FM
  at 60 and 120 Hz.  A 300 Hz high-pass hides it in SINAD, but not in
  peak deviation.

What still needs recabling: radios (Setup C), a repeater (Setup D) and a
second SDR (Setup B, one cable).  An HP
8662A or 8663A in place of the SMB100A would also change the audio
side: their FM inputs are about 1000 and 600 ohm, so the 33512B's
50 ohm output loses 5% and 8% of its voltage there.

### Setup B: a second SDR

Setup A with the second SDR on the 30 dB pad in place of the B210's
receiver: one cable moved.

### Setup C: radios

Only after Phase 3 passes.  The radio's power, the power attenuator's
rating and duty cycle, and the level at the SDR are written down, and
the user says yes before anything is connected: 50 W is +47 dBm, and
the first attenuator takes the full power, not a ZFRSC-42.  Audio in
from the 33512B through an attenuator.

### Setup D: a repeater

In the field, at the repeater: the B210's GPS module with its antenna in
the open, and the repeater's transmitter through a sampling
port or a directional coupler, then attenuators rated for continuous
full power, to about -50 dBm at RX2.  The levels are written down and
the user says yes before anything is connected.

### Bench rules (the user's)

Ask before using any instrument, even to read; never scan the network;
preset each instrument at the start and restore it at the end; leave
the 53230A alone; change the SSA's mode only through the driver, which
waits between changes (two changes without a pause crash it until its
power is removed); no sudo without asking.  Keep addresses and serial
numbers out of the repository.

## Before any bench run

1. Move the ee-instruments pin past PR 564 (the SSA's waveform readout
   droop), as its own change.
2. The venv is made from the system Python, pinned, so the system
   SoapySDR bindings import.
3. External FM: ee-instruments PR 565 adds `set_external_fm()` to the
   signal generator base class.  Move the pin past it once merged.
4. The SINAD audio band-pass, decided 2027-01-01: flat from 300 to 3000
   Hz inclusive, and gone by 254.1 Hz, the highest PL tone here.

## Phase 1: synthetic I/Q (in CI)

Done (`fm.py`, `tests/test_fm.py`): offset and peak deviation from 1.5
to 5 kHz, offsets, part periods, peaks between samples, a PL tone under
a test tone, a tone outside the band.  Worst error 0.066%.

Done (`iq_pl.py`, `tests/test_iq_pl.py`): item 5.  Frequency within 0.03
Hz and deviation within 0.1% on clean I/Q.

Done (`iq_sinad.py`, `tests/test_iq_sinad.py`): items 4, 6 and 7, and
the SINAD part of item 8.  The band-pass alone takes the PL out, up to
254.1 Hz, on audio decimated to about 48 kHz, so nothing is subtracted.
Where noise sets the SINAD, `sinad.measure()` scatters by 0.16 dB (one
sigma) over a 2 s record and 0.08 dB over 8 s, with no bias seen: to
compare within 0.1 dB, captures must be longer or averaged.

To do, each with an exact answer:

1. **Synthesis checked without our demodulator.**  FFT line levels of
   the synthetic I/Q equal J_n(beta) within 0.01 dB.  The same test
   runs on every waveform the B210 transmits.
2. **Sign.**  1 kHz plus a phase-locked 2 kHz gives unequal, known
   positive and negative peaks; each reads within 0.1% on its own
   side.
3. **Shift, channel filter and decimation.**  Tuned off by more than
   half the channel filter's full width plus 20 kHz, results equal to
   the untuned ones within 0.01%.  Unchanged within 0.05% as the full
   width goes 30 to 100 kHz at 5 kHz deviation; at Carson's width the
   error is shown to exceed 0.5%, so the test can see distortion.
4. **PL removed.**  PL at 67.0, 100.0 and 250.3 Hz and 750 Hz deviation
   under 1 kHz at 3 kHz: SINAD equal to PL off within 0.1 dB at 40 dB.
   That needs 44 dB of rejection at 250.3 Hz with de-emphasis off and
   54 dB with it on (57 dB at 67 Hz), while passing 300 Hz: about 2400
   taps at 48 kHz, so decimate the audio first, or fit the PL tone and
   subtract it.
5. **PL measured.**  With 2 s or more of capture: frequency within
   0.1 Hz, deviation within 1%.  67.0 and 69.3 Hz, and 250.3 and
   254.1 Hz, each identified correctly, with the other one absent.
6. **SINAD from I/Q.**  A second tone at ratio r reads
   10 log10((1 + r^2) / r^2) within 0.05 dB from 6 to 40 dB, de-emphasis
   off, reusing `sinad.measure()`; with a floor of known power n, it
   reads (1 + r^2 + n) / (r^2 + n).
7. **De-emphasis.**  750 us: 2 kHz reads 5.88 dB under 1 kHz, 3 kHz
   9.37 dB; the SINAD with a harmonic matches the computed weighting.
8. **Noise of known power.**  White noise at a stated C/N above
   threshold: SINAD within 0.2 dB of the value computed from the real
   filters, the integral of |H(f)|^2 f^2 including the discriminator's
   response.  The bias noise puts on the peak is measured and stated.
9. **Faults.**  A gap of dropped samples, a clipped ADC and a key-up
   transient are each discarded with a message on stderr, or reported,
   never returned as a plausible number.

### Peak deviation

Decided 2027-01-01.  The audio bandwidth for peaks is 15 kHz on wide
channels and 7.5 kHz on narrow ones.  The detector takes the peak of
each 100 ms block: the reading is the median block, with the largest
reported beside it.  Both are stated with every reading.  Noise adds to
a peak, so the median reads high under noise, and the largest also
grows with the record's length: length invariance is claimed for clean
signals only.  Phase 2 item 5 has the figures behind this.

## Phase 2: Setup A, SSA in spectrum mode

Every run that needs the SSA's spectrum, in one block.  The B210
receives throughout, and its captures (a few seconds each) are kept:
small ones, scrubbed, as regression fixtures; large ones in `work/`.
Each capture records the sample rate, center frequency, gain and
driver, as read back, and the source's settings.

At 146.52 and 927 MHz unless stated.  Never at a multiple of 10 MHz:
harmonics of the house reference reach the SDR there (found at 90 to
150 MHz), within a fraction of a hertz of their nominal frequency.  The
one at 100 MHz comes and goes, and at its strongest is only 41 dB below
the SMB100A at -10 dBm.


1. **SDR operating point.**  AGC off, gain fixed and stated; the
   actual sample rate and the actual RF and DSP tuning read back and
   used; DC offset and I/Q balance tracking recorded on or off; REF
   locked.  Level swept from -80 dBm to -47.4 dBm (the most the level
   limit allows at RX2), then the gain raised until the SDR overloads,
   which shows the overload detector works and gives the window between
   noise and overload that later runs stay in.

   Done 2027-01-01 (`level_sweep.py`), RX2 at 1 MS/s, DC offset
   tracking on, I/Q balance tracking off.  **Later runs: gain 50 dB, the
   SMB100A at -10 dBm, and no I or Q sample over 0.6 of full scale.**
   There the peak is 0.36 at 146.52 MHz and 0.20 at 927 MHz, and the
   carrier is 71 and 66 dB over the noise in 16 kHz, measured 30 to
   150 kHz away.  Overload begins before full scale: at 927 MHz the
   noise rose 13 dB at a peak of 0.80.
2. **Residual FM.**  Unmodulated carrier: the residual in each audio
   band, and the best SINAD it allows at 1.5, 2.5, 3 and 5 kHz.  This
   floor belongs to the SMB100A and the SDR together, on independent
   references.  Look for lines at 60 and 120 Hz from the USB ground.
   Later SINAD targets hold only 16.4 dB or more above it.  Fix the SMB100A's FM
   mode (normal or low noise [check]) now and record it.

   Done 2027-01-01 (`residual_fm.py`), two runs of 6 s captures, FM off
   and FM on at zero deviation in both modes.  The worst reading of
   each, 300 to 3000 Hz, de-emphasis off:

   | Carrier | Residual | SINAD limit at 1.5 / 2.5 / 3 / 5 kHz | Highest SINAD target |
   | --- | --- | --- | --- |
   | 146.52 MHz | 1.3 Hz rms | 58 / 63 / 64 / 69 dB | 42 / 46 / 48 / 52 dB |
   | 927 MHz | 8.0 Hz rms | 42 / 47 / 48 / 53 dB | 26 / 30 / 32 / 36 dB |

   It varied by about 25% between captures, more than any difference
   between the modes, so **the mode is normal**, the preset.  There is
   no line at 60 or 120 Hz.  There are lines at multiples of 36.3 Hz,
   steady to 1%, the largest 0.23 Hz rms at 146.52 MHz and 1.44 at 927:
   they grow with the carrier, as does the whole residual, so they come
   from a reference or a synthesizer, in the SMB100A or the SDR.  Most
   are under 300 Hz.  Not measured: the noise that external FM adds at a
   set deviation, so check the residual again there.

   **Most of this is the B210's reference.**  Found later the same day,
   at 927 MHz without FM, by switching the B210's clock in software:

   | B210's clock | 300 to 3000 Hz | Lines | Offset | 10 ms peaks in 15 kHz |
   | --- | --- | --- | --- | --- |
   | House 10 MHz | 7.4 and 8.2 Hz rms | 36.3 Hz and multiples | Steps of 7.8 Hz | 23 Hz, 1 in 8 over twice that |
   | Internal | 0.84 Hz rms | None of these | No steps | 18 Hz, none over 27 Hz |

   The steps are the B210's: the SSA, reading the same carrier, saw
   none.  At 146.52 MHz they are 1.2 Hz, the same 8 parts in 10^9.

   Two more references in its place, the same evening:

   | B210's clock | 300 to 3000 Hz | Steps | Lines |
   | --- | --- | --- | --- |
   | A second house 10 MHz | 12.0 to 13.2 Hz rms, steady | None in 60 s | 60, 180, 300 Hz |
   | GPS module, locked to GPS | 2.0 to 2.3 Hz rms | None in 50 s | 2 and 4 kHz, 0.7 and 0.3 Hz rms |

   So the house feeds, as they reached the B210, brought most of the
   noise and all of the steps, not the B210's lock.  Their level was not
   measured, so this does not say that the standards are at fault.
   **Later runs: the internal clock, and the GPS module for offset.**
3. **SMB100A internal FM, nulled.**  First, with the SMB100A's RF off
   and the B210 open as it will run, its TX stream stopped, read the
   SSA at the carrier: the B210's TX LO leakage must be at least 20 dB
   under the smallest fitted point (about -80 dBm for a 0.1% step at
   -22 dBm), or the TX LO is tuned well away.  Then each deviation in the table, by
   the SSA and by the Bessel fit of the I/Q.  This gives the
   generator's actual deviation for the rest of the plan.

   Done 2027-01-01 (`bessel_null.py`) at the carriers Phase 3 uses each
   deviation on, 11 steps of 0.2%.  The actual deviation against that
   set, over two runs or more:

   | Carrier | Set | SSA null | I/Q lines |
   | --- | --- | --- | --- |
   | 146.52 MHz | 3 kHz | +0.02% | +0.02% |
   | 146.52 MHz | 5 kHz | +0.09% | +0.09% |
   | 927 MHz | 1.5 kHz | -0.00% | -0.01% |
   | 927 MHz | 2.5 kHz | +0.01% | +0.01% |

   The two agree, and each repeats, within 0.01%.  With RF off the SSA
   read no more than -108 dBm.  Not nulled: 2.5 kHz at 146.52 MHz, 3 and
   5 kHz at 927 MHz.
4. **SMB100A external FM, nulled.**  The same with a 33512B sine into
   MOD EXT, at each deviation setting used in Phase 3, and the higher
   zeros with 67.0 Hz for MOD EXT's low-frequency response.

   Done 2027-01-01 (`external_fm.py`, and with `--pl`), two runs, the
   33512B's drive fixed at 1 V peak and the SMB100A's setting stepped.
   The actual deviation against that set:

   | Carrier | Deviation by tone | SSA null | I/Q lines |
   | --- | --- | --- | --- |
   | 146.52 MHz | 369.8 Hz by 67.0 Hz | -0.56% | -0.58% |
   | 146.52 MHz | 579.8 Hz by 67.0 Hz | -0.56% | -0.58% |
   | 146.52 MHz | 3 kHz by 1247.5 Hz | -0.47% | -0.44% |
   | 146.52 MHz | 5 kHz by 2079.2 Hz | -0.40% | -0.37% |
   | 927 MHz | 1.5 kHz by 623.7 Hz | -0.48% | -0.46% |
   | 927 MHz | 2.5 kHz by 1039.6 Hz | -0.47% | -0.45% |

   These repeat within 0.01%.  So **external FM is 0.4 to 0.6% low**,
   the drive's own error included, and MOD EXT at 67 Hz is within 0.1%
   of 1 kHz: flat enough for PL deviation to 1%.  Internal FM at 67 Hz
   reads -0.01%, so the method is not the cause.  The two columns differ
   by up to 0.03%, which a third harmonic as seen here, 66 dB down, is
   enough to cause by simulation.

   Everything but the tone in 300 to 3000 Hz, de-emphasis off, a 1 kHz
   tone on external FM, the worse of two runs:

   | Carrier | Deviation | Residual | SINAD limit | Highest SINAD target |
   | --- | --- | --- | --- | --- |
   | 146.52 MHz | 3 kHz | 2.8 Hz rms | 57 dB | 41 dB |
   | 146.52 MHz | 5 kHz | 4.4 Hz rms | 58 dB | 41 dB |
   | 927 MHz | 1.5 kHz | 7.0 Hz rms | 43 dB | 27 dB |
   | 927 MHz | 2.5 kHz | 7.2 Hz rms | 47 dB | 31 dB |

   At 146.52 MHz the limit is now the second harmonic, 59 dB down: on
   internal FM it is 84 dB or more.  It is the SMB100A's external FM: the
   33512B's 1 kHz alone reads 78 dB SINAD on the 2015 (Phase 3).
5. **Deviation and sign from I/Q.**  Each deviation within 0.5% of the
   null, then the asymmetric waveform of Phase 1 item 2 on the bench.
   The direction from a known carrier step: the SMB100A at +1 kHz reads
   +1 kHz.

   Run 2027-01-01 (`iq_deviation.py`), B210 on its internal clock, the
   median of the peaks of 100 ms blocks against the SMB100A's internal
   FM setting, the worse side:

   | Carrier | Deviation | 7.5 kHz audio | 15 kHz audio |
   | --- | --- | --- | --- |
   | 146.52 MHz | 3 kHz | +0.10% | +0.25% |
   | 146.52 MHz | 5 kHz | +0.14% | +0.24% |
   | 927 MHz | 1.5 kHz | +0.34% | +0.97% |
   | 927 MHz | 2.5 kHz | +0.22% | +0.54% |

   So 7.5 kHz passes everywhere, and 15 kHz at 146.52 MHz only: the
   rest is noise, which adds to a peak.  On the house 10 MHz 927 MHz
   reads up to +0.8% and +1.2%, and its largest block +4.5%.

   Repeated 2027-01-02 with the channel filter: 7.5 kHz audio is +0.10 to
   +0.35% on the internal clock, as before, and up to +0.63% at 927 MHz on
   the GPS module, so deviation is read on the internal clock.

   Signs are right: a 1 kHz cosine and half as much 2 kHz put the higher
   peak on the positive side, and on the negative with the 33512B's
   output inverted.  The higher peak is within 0.6% of that set.  The
   lower reads 2.3 to 4.3% high.  Most of that is in the waveform: its
   2 kHz arrives 2.6 degrees from where it was set, by the I/Q, which
   raises that peak by 2.3%.  Where the phase shifts, in the 33512B or
   the SMB100A, is not known.
6. **Offset.**  The SMB100A stepped +/-1 kHz reads +/-1 kHz within
   0.1 Hz of its own starting offset, with whole periods of the tone or
   the Hann mean.  Repeated readings agree within 0.1 Hz, with and
   without modulation, and a log over several hours shows drift is
   tracked.  The absolute offset is recorded but checked against the
   house standard only, until Phase 7.

   Run 2027-01-01, but **not met** then.  The direction is right, and at
   146.52 MHz steps of 1 kHz read within 0.34 Hz; at 927 MHz within 2.7
   Hz on the B210's internal clock and 7 Hz on the house 10 MHz, by its
   steps (item 2).  The SMB100A itself wanders several Hz in a minute at
   927 MHz, as the SSA also saw, so 0.1 Hz cannot be shown with it on
   its own oscillator.

   **Met 2027-01-02 with the SMB100A on a rubidium 10 MHz**, the B210 on
   its GPS module and the channel filter in place, with and without FM,
   the worst of two runs:

   | Carrier | 1 kHz steps, error at most | Three readings within | Back at the start |
   | --- | --- | --- | --- |
   | 146.52 MHz | 0.013 Hz | 0.018 Hz | 0.009 Hz |
   | 927 MHz | 0.08 Hz | 0.10 Hz | 0.07 Hz |

   On the B210's internal clock the steps are within 0.05 and 0.12 Hz.
   FM on or off moves the offset 0.01 Hz at 146.52 MHz and 0.07 Hz at 927.
   The rubidium reads 2 to 3 parts in 10^10 low by the GPS module, whose
   lock to GPS was not read in this run.  The B210's internal clock makes
   the same carrier read 2.83 parts in 10^6 high.

   The SMB100A did lock to it: the carrier moved by 1.23 parts in 10^7 at
   both frequencies, and back.  The rubidium adds no noise: 300 to 3000 Hz
   residual FM is 0.78 to 0.79 Hz rms at 927 MHz and 0.24 to 0.25 at
   146.52, on either reference.  The first run selected the reference by a wrapper
   outside the repository, the second by `iq_deviation.py --clock gpsdo
   --external-reference`; `residual_fm.py` takes the option too.
   They stop if the SMB100A reports the reference missing, but it cannot
   report lock: the carrier's shift shows that.  The log over hours has not
   been run.
7. **GPSDO.**  The SMB100A's offset read through the B210's GPS
   module, from a cold start until it settles, to show how soon the
   B210 can be trusted in the field.

   Run 2027-01-01.  The module had no fix at 23:22 and was locked at
   23:24; when it was powered was not noted, so the time from cold is
   still to be measured.  Over the next
   8 minutes the offset at 927 MHz stayed within 15 Hz, 1.6 parts in
   10^8, the first reading aside, the SMB100A's own drift included.
   The module was still steering its oscillator at the end, by its
   status.  The same carrier read -82 to -98 Hz on the two house
   standards and -88 to -103 on the module, so all three agree to about
   2 parts in 10^8.
8. **Invariance.**  Channel filter full width 30 to 100 kHz; tuning
   offset from (width/2 + 20 kHz) to 200 kHz; two sample rates; level
   across the window from item 1; capture length.
9. **Overruns.**  Induce one by loading the host: the block is dropped
   and reported.
10. **B210 transmit, checked.**  Synthesized waveforms (whole periods of
   every tone, peak about 0.7 of full scale, TX LO offset): the SSA's
   spectrum matches J_n(beta) and nulls where predicted.  Own receive
   reads them as a functional check only: it shares a clock, so it is
   coherent.

## Phase 3: Setup A, SSA in modulation mode

One mode change, then every run that needs the modulation analyzer.
The SMB100A on external FM.  The 33512B: 1 kHz and the distortion tone
in one arb on channel 1 (phase locked, exact ratio, amplitude corrected
for the arb's peak scaling), PL or noise on channel 2, summed by
`SOUR1:COMB:FEED CH2`.  The second tone is a harmonic, 2 or 3 kHz, so
the 2015 applies.

Checked early, 2027-01-02, with the SSA still in spectrum mode
(`sinad_check.py`): one run, B210 on its internal clock, 2 s captures,
at 146.52 MHz with 3 kHz deviation and 927 MHz with 2.5 kHz.  Both
tones are one arb, so their ratio is exact.  The worst error against the
set SINAD of 6.99, 12.3, 20.04 and 30.46 dB, over both carriers:

| Second tone | I/Q | I/Q, de-emphasis on | 2015 |
| --- | --- | --- | --- |
| 2 kHz | 0.01 dB | 0.01 dB | 0.01 dB |
| 3 kHz | 0.14 dB | 0.15 dB | 0.02 dB |
| 1.5 kHz | 0.01 dB | 0.02 dB | 1.8 dB: not a harmonic |

The 0.14 dB is at 30.46 dB; to 20.04 dB it is 0.03.  External FM's own
third harmonic, 66 dB down, can do that: it adds to the second tone,
where the other figures have noise only.  With 1 kHz alone the I/Q reads
58.3 dB at 146.52 MHz and 57.7 dB at 927 MHz.

PL at 67.0, 100.0 and 250.3 Hz changes the I/Q's SINAD by 0.01 dB at
most, and reads its frequency exactly and its deviation 0.6 to 0.7% low,
as external FM is.  The 2015 falls to 11 to 13 dB with PL on, as
expected.

Run with the SSA in modulation mode, 2027-01-02 (`modulation_check.py`):
146.52 MHz at 3 and 5 kHz deviation, 927 MHz at 1.5 and 2.5 kHz.  The
worst error against the set SINAD:

| Signal | I/Q | SSA | 2015 |
| --- | --- | --- | --- |
| 1 and 2 kHz, 6.99 to 30.46 dB | 0.01 dB | 0.11 dB | 0.01 dB |
| The same at 20.04 dB with PL | 0.01 dB | 0.02 dB | Not valid |
| Noise, 12.30 and 20.04 dB | 0.01 dB | 1.1 dB high | 0.7 dB low, mean of 8 |

- The noise is lines 10 Hz apart in random phase, from 350 Hz to 1.5 or
  2.95 kHz, so its power is known exactly.  The SSA's scatter on it is its
  20 ms captures, six to a reading; here it was 0 to 1.1 dB high, more
  than the 0.35 dB of the references table.  Single readings of the 2015
  spread over 1.4 to 3.4 dB.
- The first noise runs played it at 50 kSa/s, where the signal received
  was 0.5 dB down by 3 kHz, and the I/Q read 0.15 dB high on noise to
  2.95 kHz.  At 250 kSa/s it is flat within about 0.02 dB and the I/Q
  reads right.  The I/Q and 2015 figures in the table are at 250 kSa/s;
  the SSA's are from the first runs, its 1.1 dB on noise to 1.5 kHz.
- Peak deviation: the SSA reads 0.2 to 0.8% under the I/Q on tones, and
  up to 6% under on noise, whose peaks its short captures miss.  PL
  deviation agrees within 6 Hz, and PL frequency exactly.
- De-emphasis, 1 kHz with a second tone at 400, 500, 700, 1500, 2000,
  2500 and 2900 Hz: within 0.014 dB of computed, on and off.
- **Near 927 MHz the SDR receives bursts that are not the bench's**: with
  the SMB100A's RF off, 6 in 30 s, 1 to 15 ms long, most about 100 kHz
  wide, from 926.3 to 926.8 MHz; none in 15 s at 146.52 MHz.  Their
  source and way in are not known.  One reached 0.93 of full scale and
  the capture was refused; the scripts now take such a capture again, up
  to three times, and say so.

**Those runs had no channel filter**, and a repeat without the SSA showed
the need: of 76 readings at both carriers, one at 927 MHz was 0.2 dB for
20.04, with no warning.  Another, saved, read 16.3 dB: a 15 ms burst 200
kHz below the carrier, 2.45 times its level, had taken the discriminator.
The same samples through a 50 kHz channel filter read 20.05 dB.

Repeated the same day with that filter and a check that the level is
steady within 2% (`modulation_check.py --no-ssa`): all 72 readings with a
set SINAD are within 0.014 dB of it, and 0.02 dB with de-emphasis on.
Three captures, all at 927 MHz, were dropped for a level that varied by
2.2 to 5.0%, and taken again.  A steady signal in the channel under 2% of
the carrier still passes unseen.  Phase 2's deviation and offset were
repeated with the filter, and the residual FM in part.

Of this phase, only item 5, the B210's transmitter, is left.

1. **SINAD at 146.52 MHz.**  Two tones from 6.99 to 30.46 dB, and noise to
   1.5 and 3 kHz, with the audio bands matched across instruments first.
   Against the set ratio, corrected for the floor: 0.1 dB.  Against the
   2015 and the SSA: as the references table allows.
2. **By deviation:** 146.52 MHz at 3 and 5 kHz, and 927 MHz at 1.5 and
   2.5 kHz.  Compare with the ee-instruments figures, set 20.04 dB:
   146.52 MHz with PL 100.0 Hz, 2015 20.01, SSA 20.03; 927 MHz with PL
   250.3 Hz, SSA 20.04.
3. **PL** on channel 2 at 67.0, 100.0 and 250.3 Hz: SINAD the same on
   and off within 0.1 dB, against the set ratio and the SSA (the 2015
   is not a reference with PL on).  PL frequency and deviation
   reported; deviation within 1% only once item 4 of Phase 2 has shown
   MOD EXT flat there.
4. **De-emphasis on**: tone sweep 300 Hz to 3 kHz against the computed
   response, within 0.2 dB.  This checks the generator's flatness as
   much as our filter, so it is compared with the same sweep
   de-emphasis off.
5. **B210 transmit into the SSA's modulation analyzer** and
   `modulation-sinad`: the same synthesized waveforms as Phase 2 item 10.
   Files hold whole cycles of every tone: 250.3 Hz with 1 kHz needs
   10 s.

## Phase 4: Setup B, a second SDR

Through SoapySDR, only the device string changes.  Repeat Phase 2 items
1, 2, 5 and 8 and Phase 3 item 1.  Results agree with the B210's within
the larger of the two SDRs' Phase 2 item 2 floors.  An RTL dongle's
clock (up to about 50 ppm, 7 kHz at 146 MHz) makes offset meaningless
unless corrected; deviation scales with its sample-rate error, which is
measured from a known tone.

## Phase 5: Setup C, radios

Wide and narrow; PL on and off; de-emphasis on and off; the power
attenuator's time limit observed.  Offset is logged from key-up to the
end of each transmission, so a crystal's warm-up drift shows, and the
time since key-up is reported with every offset.

## Phase 6: Setup D, a repeater

A repeater transmits for long periods, at full power, with a
free-running, high-quality oscillator, and is measured where it is,
with the B210's GPS module.  Its RF comes from a
sampling port or a directional coupler, so the coupling, the
attenuation and its continuous rating are worked out and the user says
yes before anything is connected.  Measured: offset logged over hours,
with the time and, if known, the temperature; deviation, PL and SINAD
as for radios.  The repeater's receiver could be driven by the
SMB100A at the same time, to measure through the repeater; that is a
later decision, since it involves its duplexer.

## Phase 7: later cross-checks

- **Absolute offset, by the TinyGTC**, a counter disciplined by its own
  GPS, independent of the house standard: the SMB100A's REF OUT, its
  internal 10 MHz, into input A; the carrier is off by the same
  fraction, so this needs no RF path [check that REF OUT follows the
  internal oscillator, the SMB100A's frequency resolution, and the
  levels against the TinyGTC's inputs].  The SDR's reading agrees
  within 0.1 Hz, singly and logged over hours.  Input B on the house
  10 MHz would check the house standard against a second GPS receiver,
  if wanted.  ee-instruments drives it (`tiny_gtc`); its phase and
  frequency measurement is described at
  https://www.tinydevices.org/wiki/pmwiki.php?n=TinyGTC.PhaseFreqMes.

## Records

Each run writes one JSON file: the time; sinad_meter's and
ee-instruments' revisions; the setup and cabling as stated by the user,
with each pad's value and rating; each instrument's identity, firmware
and settings as read back, the SMB100A's FM mode and level limit
included; the SDR's driver, gain, actual sample rate and tuning,
reference and lock, tracking loops; every result with its bandwidth,
detector and de-emphasis; every message from stderr.  Serial numbers
and addresses stay in `work/`, not in the repository.

## Open questions

1. The house 10 MHz: not used by the SDR since its GPS module was
   fitted.
2. Which machine the SDR is on: shack, over USB 3.
3. The SINAD audio band-pass: decided.
4. Peak deviation's bandwidth and detector: decided (see "Peak
   deviation").
5. Pads on hand: 1 to 10 dB.  Setup A needs 30 dB for the RX pad (any
   stack), 6 dB for the TX pad and 6 dB on the SMB100A's side (5 to
   7 dB works there), plus adapters from the ZFDC-20-4-S+'s SMA to the
   bench's coax and a banana-to-BNC adapter for the 2015.  How many of
   each value, to be confirmed.
6. DCS as well as CTCSS: later.
7. How harmonics of the house 10 MHz reach the SDR (Phase 2): avoided
   by frequency for now.  With the house 10 MHz off the B210, to be
   checked again.
8. The repeater: where its RF can be sampled, at what coupling and
   power, and whether its receiver is tested too.
