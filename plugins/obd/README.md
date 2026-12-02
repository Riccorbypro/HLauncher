# OBD Gauges

Open **OBD Gauges** from Home. The combined dashboard shows speed (km/h)
inside the RPM dial, accelerator-pedal position (**Throttle**), the VTEC
indicator, and Transmission, Engine and Intake temperature dials. The
accelerometer shows a fading XY trail without numeric values. The adjacent
panels show signed IMA power, pack voltage and battery state of charge (SOC)
with its sample history. There is no battery-temperature dial.

Back returns to HLauncher. The top-right button enters fullscreen. Tap
anywhere in fullscreen to reveal or hide its exit button, then tap the button
to restore the header. The display uses the launcher's 720 × 480 reference
coordinates and scales to the output resolution. Leaving OBD closes its
foreground worker. The launcher-owned telemetry connections can stay open.

In **Settings → Plugins → OBD Gauges**, tap a row to cycle its options:

- **Choose Temperature Unit** applies °C or °F to all three dials (default °C).
- **Accelerometer history** defaults to 15 s. Select 5, 10, 15, 20 or 30 s.
- **Battery history** defaults to Auto, four times the accelerometer duration
  (60 s by default). Select 15, 30, 60, 90, 120 or 180 s to override it.

## Telemetry

The dashboard uses the existing read-only composite feed. Missing, invalid or
stale current readings show a dash or an unavailable label. Zero is a real
reading. Historical data ages out by sample timestamp, and the lines break
across missing data. Readouts show the actual value even if a gauge or graph
reaches its display limit.

- **HondaLink or Pioneer CarHome** contributes speed, RPM, engine coolant,
  intake, accelerator pedal, VTEC and acceleration when available. The
  **Throttle** label refers to pedal demand (native API 167), not throttle-plate
  angle. The native feed is established at radio session startup. Opening OBD
  does not reconfigure it.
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
  from current and voltage in the same reply. The VTEC wordmark uses the
  radio's VTEC status and is hidden when that reading is unavailable.
  The Vgate pressure-switch and solenoid flags are separate diagnostics and
  do not substitute for confirmed VTEC status.
- **Battery SOC** uses the standard read-only Mode 01 PID 5B, and only an ECU
  that advertises it in PID 40 can supply the reading. SOC has been observed
  over Vgate in the car. This dashboard's PID 5B path has only been tested
  offline. The graph is blank in the absence of samples. Voltage is still
  shown independently, and no charge estimate is made from voltage.
  The graph has a 40–75% display window. The numeric percentage is not clipped.
  [CR-Z SOC parameter](https://pelican.clutch.engineering/cars/honda/cr-z/parameters)
- The optional Mode 01 oil temperature and both Vgate VTEC flags remain
  available to SDK consumers but are not displayed here.

Set **HLAUNCHER_VGATE_AUTOCONNECT=1** in the launcher environment to enable the
Vgate reader. Once CarHome is active, HLauncher uses the saved adapter or saves
a single detected iCar. If several are detected, join the Pi hotspot and
choose **Support → Vgate Bluetooth** with Debug mode enabled. Close other OBD
apps before connecting.

## Freshness and SDK

The host handoff expires after one second without a heartbeat. Individual
radio readings expire after five seconds, except speed at two seconds and
acceleration at 1.5 seconds. Radio samples clear on disconnect or session
close. Vgate readings expire independently five seconds after their last
valid sample. The dashboard targets 30 FPS. RPM and temperature needles ease
toward received readings, with 25 ms and 60 ms response constants
respectively. No values are extrapolated.

**hlauncher_sdk.obd.composite_snapshot()** returns fresh readings by name,
unit, source and monotonic sample time, with age, age limit and interval when
available. The legacy **snapshot()** still supplies the original six-gauge
lists, with temperatures in °F and optional legacy hybrid values.

## Artwork and verification

The VTEC vector is exported from the approved Figma instance, and the IMA
vector is the supplied straight-edge wordmark. Their raster copies preserve
transparency and render at their 139 × 19 and 74 × 12 dashboard slots without
requiring an SVG library on the Pi. The sources and runtime PNGs are in
**hlauncher/ui/assets/obd/**.

Run **python3 -m unittest discover -s tests -p 'test_obd*.py'**,
**python3 -m unittest discover -s tests -p test_vgate.py**, and
**python3 scripts/check_obd.py** for the offline renderer, freshness, CAN
fixture, BLE parsing and real worker lifecycle checks. These do not verify
this PID 5B path or the display's refresh rate on the target hardware.
