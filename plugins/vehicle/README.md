# Vehicle

Vehicle is installed and enabled by default. Open it from Home. It uses the
active HLauncher theme and reads vehicle data from the shared legacy HondaLink
session. Vehicle requires both the parking brake and a fresh
zero-speed reading. If either is lost, the worker closes and the shared parking
screen offers Home or reopens Vehicle once both are confirmed.

- **Status** is a single-screen report: oil life, received engine state, coolant
  temperature, parking-brake state and a compact warning-indicator summary.
  Missing operating readings are omitted. Oil life prefers the cluster source,
  with the original HondaLink code conversion and engine-source fallback.
- **Diagnostics** contains the received Civic warning indicators, body and
  powertrain trouble-code reports, and freeze frames. Known fault-code fields
  are decoded; original report records remain available for inspection.
  Missing reports never count as a fault-free result. Indicator details list
  only received readings from equipment known on the tested Civic. The stopped
  engine context is shown because lamps may be on in ACC.

Service codes appear as a small link below oil life only while their flags are
reported. On the tested Civic, **B12** arrives while i-MID **Maintenance info**
is open, then clears when that screen closes. Cleared flags do not establish
that no service is due. Tap the button below the percentage for the reported codes’ meanings, then
tap an individual item for its full description.
Definitions come from the 2014 Civic Sedan Owner’s Manual, page 359, for i-MID
models; consult your model's manual for other codes.

The overview follows the [2014 Civic Si live evidence](../../docs/vehicle-compatibility.md#live-telemetry-verified-on-the-2014-civic-si).
It omits unverified equipment, unavailable tire-pressure panels, and raw
mileage/fuel/interval figures whose physical units remain unconfirmed.
The full signal inventory is still available in Debug mode under
**Settings → System → Diagnostics → HondaLink → Vehicle data**.
Vehicle has two tabs and no Refresh button; it updates from the shared cyclic
feed automatically. Opening the page does not reconfigure that feed.

UI polish used [unslop by Damir Sokolovsky (@heydamir)](https://heydamir.design/unslop),
CC BY 4.0, while retaining HLauncher's radio theme and navigation.

Open **Settings → Plugins → Vehicle** to choose the groups and individual fields
visible in the plugin. Only the concise status fields and diagnostic reports
are shown here; the full signal inventory remains in Debug mode. Visibility
settings affect the display only and preserve incoming readings and saved data.

Vehicle keeps the latest value received for each signal and the latest reports
per module in `/var/lib/hlauncher/vehicle-last-known.json`. Gauges, radio status
and full diagnostics also populate this cache, which can be viewed after a
disconnect or reboot. It writes on the first reading, every
30 seconds during use, and when closing the session normally. The cache retains
the most recent sample time even though the dashboard does not display it.

The subscription starts once per authenticated HondaLink connection, at a
one-second interval with the standard diagnostic presets. Vehicle reads that
shared feed and the retained cache. The request cannot make a module produce
unavailable data or prove a missing warning is off. Forwarding depends on the
radio, vehicle equipment and operating conditions.
