# OBD Gauges

Open **OBD Gauges** from Home. The tachometer shows segmented speed (km/h)
inside a 0–8,000 RPM scale, with a redline at 6,800 RPM. Below the speed
display, the outer accent-colored arc shows the accelerator pedal position
and the inner red arc shows absolute throttle position. The display also
shows Transmission, Engine and Intake temperatures, a fading XY acceleration
trail, signed IMA power, pack voltage and battery state of charge (SOC) history.

Back returns to HLauncher. The top-right button enters fullscreen. Tap
anywhere in fullscreen to reveal or hide its exit button, then tap the button
to restore the header. The display uses the launcher's 720 × 480 reference
coordinates and scales to the output resolution. Leaving OBD closes its
foreground worker. The launcher-owned telemetry connections can stay open.

In **Settings → Plugins → OBD Gauges**, tap a row to cycle its options:

- **Dashboard style** cycles through **Instrument pod**, **Flat HLauncher**
  and **Sport backlight**. Instrument pod is the default. All three follow
  the launcher accent. Sport pairs the accent with a contrasting center glow.
- **Choose Temperature Unit** applies °C or °F to all three dials (default °C).
- **Accelerometer history** defaults to 15 s. Select 5, 10, 15, 20 or 30 s.
- **Battery history** defaults to Auto, four times the accelerometer duration
  (60 s by default). Select 15, 30, 60, 90, 120 or 180 s to override it.

## Telemetry

The dashboard uses the read-only composite feed. Each position ring fills
from its own fresh sample. A reading of zero or an unavailable reading leaves
its track unfilled. Other unavailable values show a dash or an unavailable
label. Historical data ages out by sample timestamp, and the lines break
across missing data. Numeric readouts show the actual value when a gauge
or graph reaches its display limit.

- **HondaLink or Pioneer CarHome** contributes speed, RPM, engine coolant,
  intake, accelerator pedal (native API 167), VTEC and acceleration when
  available. The radio establishes its native feed at session startup.
- **VSA acceleration** uses both axes and clear error status from the same
  CarHome 0x91 report. In the December 2 capture, all 2,060 paired samples had
  clear status. Longitudinal output tracked the speed derivative with reversed
  sign (correlation −0.92), and lateral output tracked speed × yaw rate
  (correlation +0.96). Turn-indicator examples established the lateral sign.
  The SDK-scaled values are converted from m/s² to g. Right turns move the dot
  left, and acceleration moves it down. One axis alone is never displayed.
- **Vgate iCar BLE** contributes CVT fluid temperature, pack voltage and
  IMA power. Positive power is assist and fills the theme-colored right side.
  Negative power is regen and fills the green left side. Power is calculated
  from current and voltage in the same reply.
- **Absolute throttle position** uses Vgate's read-only Mode 01 PID 11.
  The reader accepts it from an ECU that advertises it in PID 00 and uses
  the reported percentage directly. [CR-Z throttle parameter](https://pelican.clutch.engineering/cars/honda/cr-z/parameters)
- **Battery SOC** uses the standard read-only Mode 01 PID 5B, and only an ECU
  that advertises it in PID 40 can supply the reading. SOC has been observed
  over Vgate in the car. This dashboard's PID 5B path has only been tested
  offline. The graph is blank in the absence of samples. Voltage is still
  shown independently, and no charge estimate is made from voltage.
  The graph has a 40–75% display window. The numeric percentage is not clipped.
  [CR-Z SOC parameter](https://pelican.clutch.engineering/cars/honda/cr-z/parameters)
- SDK consumers can still read available VTEC status, Vgate VTEC diagnostics
  and Mode 01 oil temperature.

Set **HLAUNCHER_VGATE_AUTOCONNECT=1** in the launcher environment to enable the
Vgate reader. Once CarHome is active, HLauncher uses the saved adapter or saves
a single detected iCar. If several are detected, join the Pi hotspot and
choose **Support → Vgate Bluetooth** with Debug mode enabled. Close other OBD
apps before connecting.

## Freshness and SDK

The host handoff expires after one second without a heartbeat. Individual
radio readings expire after five seconds, except speed at two seconds and
acceleration at 1.5 seconds. Radio samples clear on disconnect or session
close. Vgate throttle expires after three seconds. Other Vgate readings
expire independently five seconds after their last valid sample. The dashboard
targets 30 FPS. RPM and temperature needles ease
toward received readings, with 25 ms and 60 ms response constants
respectively. No values are extrapolated.

**hlauncher_sdk.obd.composite_snapshot()** returns fresh readings by name,
unit, source and monotonic sample time, with age, age limit and interval when
available. The legacy **snapshot()** still supplies the original six-gauge
lists, with temperatures in °F and optional legacy hybrid values.

## Artwork and verification

The straight-edge IMA wordmark renders from the bundled transparent raster
in **hlauncher/ui/assets/obd/**. The instrument faces and numerals are drawn
at runtime with the same display library as the launcher.

Run **python3 -m unittest discover -s tests -p 'test_obd*.py'**,
**python3 -m unittest discover -s tests -p test_vgate.py**, and
**python3 scripts/check_obd.py** for the offline renderer, freshness, CAN
fixture, BLE parsing and real worker lifecycle checks across all three styles. Live PID 11 and PID 5B
validation and display refresh measurements depend on the target hardware.
