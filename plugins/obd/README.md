# OBD Gauges

Open **OBD Gauges** from the Home screen. In **Settings → Plugins → OBD Gauges**,
tap **Choose Temperature Unit** to switch coolant and intake air temperatures
between °C and °F. Celsius is the default.

The renderer supports engine RPM, coolant temperature (°F or °C), accelerator pedal position (%),
intake air temperature (°F or °C), barometric pressure (native units), and VTEC ON/OFF.
Missing, unsupported or stale readings show a dash; received zero remains zero.
All six use HondaLink. Barometric pressure units still need vehicle verification.

## CR-Z Hybrid view

Open **Hybrid** to see IMA current, pack voltage, calculated IMA power and
CVT fluid temperature alongside CarHome coolant and intake temperatures.
IMA power uses current and voltage from the same reply. Positive power is
assist and negative power is regen. A Vgate value stays visible for five
seconds after its last valid sample, then shows a dash.

Set `HLAUNCHER_VGATE_AUTOCONNECT=1` in `/etc/hlauncher.env` to enable the
read-only Vgate iCar BLE reader. Once CarHome is active, HLauncher uses the
saved adapter or saves a single detected iCar. If several are detected,
join the Pi hotspot and choose **Support → Vgate Bluetooth** with Debug
mode enabled. Close other OBD apps before connecting.

The gauge feed requests six displayed fields across CAN IDs 0x17C, 0x320,
0x324, 0x454, 0x12F85050 and 0x12F85150, with signal-specific masks. While
the dashboard is open, the launcher also requests its existing driving feed
for vehicle speed and combines these with its VIN identity subscription and
requests from other active consumers.

Gauge mode targets a 100 ms interval (10 Hz). The requested interval does not
establish the radio's achieved rate; received timestamps remain the evidence.
Gauge snapshots are handed off at up to 30 Hz only on this page.
The renderer targets 30 FPS. RPM eases toward received targets with a 25 ms response constant; other
needles use 60 ms; displayed numbers remain the latest actual sample. There is
no extrapolation. Missing/stale readings are cleared immediately.

Coolant and intake temperature arrive in °C. RPM needs no
further conversion. Accelerator pedal position uses native API 167, scaled to percent; this is
pedal position, not throttle-plate angle. Barometric pressure uses the native
SDK scaling with unconfirmed units.
VTEC uses ENG_VTEC_STATUS as a boolean. Intake and VTEC extend the original
168-entry API using its underlying CAN layouts. The renderer receives a small
read-only in-memory snapshot over existing local IPC.

The host handoff expires after one second without a heartbeat. Individual
HondaLink samples expire after five seconds and clear on disconnect/session
close. Vehicle speed uses the driving feed's two-second freshness window.
An older diagnostic snapshot never replaces a normal live gauge value.

`hlauncher_sdk.obd.composite_snapshot()` returns fresh readings by field name.
Each reading includes its value, unit, source, sample timestamp, age and age
limit. Available HondaLink sample intervals are included. Temperatures use °C
and vehicle speed uses km/h. HondaLink takes priority per compatible field over
optional generic BLE OBD. The bundled dashboard uses HondaLink and Vgate.
`snapshot()` still supplies lists for the six original gauges in dial order,
with temperatures in °F and an optional `hybrid` dictionary.

The Vgate reader checks for three additional named readings when there is time
between IMA and CVT polls. They are available through `composite_snapshot()`
and expire five seconds after each last valid sample.

- `oil_temp_c` requires an ECU to advertise PID `5C` in its Mode 01 PID `40`
  bitmap and then return a valid `5C` reply. The value is in °C.
- `vtec_pressure_switch` is switch feedback and `vtec_solenoid_command` is
  the ECU's solenoid command. Both come from service `22`, DID `2612`, at
  physical ECU `0x10`. The 2015 fixture shows switch on and command off.
  [OBDb raw fixture](https://github.com/OBDb/Honda-CR-Z/blob/dfa7ed1a5c491d2b026177987a952cfe82eb4bae/tests/test_cases/2015/commands/DA10.10.222612%7Cf%3D2013-.yaml)
  [Pelican parameter catalog](https://pelican.clutch.engineering/cars/honda/cr-z/parameters)

The VTEC fixture has been replayed offline. Support for these engine readings
on this CR-Z remains to be checked in the car.

## Display

Six complete circle dials, white Roboto readouts and units inside, labels below,
and a theme-colored marker on black. The title, live-count, source captions and
update footer are hidden to give the dials more space. Tap the top-right expand
button for fullscreen. Fullscreen hides the header and minimize button. Tap the
screen to show or hide the minimize button; press that button to restore the
smaller gauges, header and Back button. There is no timed auto-hide.
 Display ranges are 0–8,000 rpm, 40–260 °F coolant, 0–100% accelerator pedal,
−40–200 °F intake and 0–800 native barometric pressure. These are presentation
ranges, not diagnostic limits; numbers are not clamped to the dial range.
The gauge worker closes when leaving; the launcher-owned connection can remain
available for reopening. Back returns to HLauncher. Radio control and audio
remain owned by the launcher.

## Verification

`python3 -m unittest discover -s tests -p test_obd.py` exercises parsing, freshness,
radio-loss cancellation and a complete simulated BLE/ELM exchange. This does not
replace testing the user's actual dongle and vehicle. `scripts/check_obd.py`
checks isolated rendering and Back/close behavior without any adapter connection.
