# HondaLink vehicle data tests

Enable Debug mode, then open Settings → System → Diagnostics → HondaLink →
Vehicle data. Hardware tests → HondaLink vehicle data opens the same page.

- **All signals** lists the 168 legacy HondaLink vehicle API entries. Tap a row
  to inspect it. Drag the list or use its scrollbar and arrow buttons.
- **Selected signal** shows the converted value, freshness, selected CAN source,
  raw bytes and receipt/change counts. Previous/Next moves through the entries.
- **Raw / status** shows subscription progress, raw-record counts and the latest
  authentication/decryption error.
- **GPS** shows the current coordinate pair and its age. An incomplete pair is
  reported as invalid, and a valid fix is marked stale after three seconds.
- **Start recording** saves a bounded protocol capture, including raw records
  and decoded API values, under `/var/lib/hlauncher/protocol-captures`. Record a
  short session and stop it after testing. The existing capture storage limit
  still applies. `scripts/protocol_capture.py` summarizes recorded API values.

At the first CAN-capable authenticated application connection, HLauncher sends
exactly the original Connect SDK ALL subscription: 54 message IDs, 168 API
entries, a one-second cyclic interval and three standard diagnostic presets.
It keeps this configuration for the life of that connection. Opening Vehicle,
Gauges, projection or diagnostics reads the shared cache; it does not replace
or clear the radio's configuration. The experimental i-MID audio-switch probe
is not included in this validated startup request.

Diagnostic snapshots are logged separately and never replace normal live
readings. The receiver sends diagnostic receipt acknowledgments only. Entries
named Reset, Request or Change describe flags received from the car; selecting
them does not perform that operation.

Values are converted using the native SDK bit layouts, signedness, factors and
offsets. RPM is already displayed in rpm and coolant temperature in °C;
no user conversion is needed. Outside-temperature API 77 retains its native
10-bit value with unconfirmed physical units; 1023 means unavailable in Connect.
Vehicle speed uses km/h here. Boolean entries show True/False. A value whose unit
has not been established says **unit not confirmed** in its detail view. Some
integer entries are status/enum codes rather than a physical measurement.

**Waiting** means no record for that API entry has arrived. It is distinct from
a received zero or False. **Stale** means the selected source was last received
more than five seconds ago. Alternative-source selection follows the original
SDK: the preferred source wins unless another source is over 30 seconds newer.
Disconnects clear live readings, while recordings retain the previous evidence.
The Vehicle tile retains per-radio last-known readings across disconnects and
restarts, including readings received in Gauges and full diagnostics. Missing
bytes in a partial record stay unknown; they do not become zero oil life or
False service-code flags.

The radio must advertise CAN capability during the application handshake.
Available signals depend on the car, fitted equipment and head-unit forwarding.
The complete list is an inventory to test, not a claim that every entry is
supported by every vehicle. Intake temperature exists in the underlying CAN
layout but is outside the original 168-entry ALL subscription and is not shown
as a live reading by this test. Extra diagnostic field sets,
friendly enum descriptions and Helpnet data assembly remain separate work.

The Vehicle tile receives the original SDK fields from this startup feed.
Additional fields outside those masks say **Not requested** if no saved value
exists. A requested field without a saved reading says **Not received**; that
alone does not establish that the vehicle does not support it.

The oil-life dial prefers the cluster Minder code (API 72), then the engine
code (API 42). Connect applies its code conversion to both inputs: 1–9 mean
100–20%, 10–12 mean 15/10/5%, 13–14 mean 0%, and 0/15 are unavailable.
Readings shows each source's percentage and raw code independently. Invalid
engine codes are not interpreted directly as percentages.

Maintenance always reserves summary tiles for odometer and Minder interval.
Odometer prefers F-CAN API 75, then the separate B-CAN display-odometer field
(1009). Both remain separately available in Readings. The Minder interval (70)
uses the native raw-minus-9999 conversion. Engine oil-life distance (1005) is
also shown when received. Distance, interval type/unit codes and tire pressures
remain raw where their physical units have not been established; the dashboard
does not guess miles, kilometres, days or psi. A short six-byte Minder frame
can contain oil life and service flags without containing the date-unit or
additional applied-item bits. Missing bytes stay unknown.

The stock Civic parser (`Communication.exe` `0x12E7F0`) accepts configuration
only while the connection's category is uninitialized (`0xFF`). Later settings
are rejected as Already Received (`02 01 C8`). This was verified live: the narrow
startup feed worked, but opening Vehicle and retrying the exact full native
request could not replace it. Sending the native full feed first on a fresh
connection succeeded and delivered 124 of the original 168 API fields in ACC,
including owner-confirmed 30% cluster oil life. This is not proof that every
SDK field is supported on this Civic.

The original Connect app configures its cyclic subscription at startup
(`HLLpaCommunicator.init`, `0x63D7C`); `GetVehicleInfoArray` reads its cache.
**Refresh** refreshes the Vehicle view while the cyclic feed continues. It does
not resend CAN settings or force an ECU/i-MID update. A fresh authenticated app
connection permits a new startup configuration. A settings ACK establishes
acceptance, not receipt or validity of any individual field.

The OBD gauge renderer reads RPM, coolant, pedal position and native-scaled
barometric pressure from the same one-second feed. Extra intake-temperature and
VTEC mask bits are not requested by the validated native configuration and must
remain unknown. The gauge renderer/IPC can run faster than the actual samples.
See the [OBD guide](../plugins/obd/README.md).

Projection reads the shared startup feed while a bundled worker is running.
**Follow headlights** uses the HondaLink illumination signal and is on by
default. **Use car built-in GPS** is off by default. With it on, both projection
workers can receive fresh coordinates and CarPlay can include fresh speed in
its NMEA fix. Android Auto receives speed and parking-brake state when
available. Those two readings expire independently after two seconds for
Android Auto's driving policy. A missing or stale reading keeps restrictions
in effect. The brake comes from a HondaLink radio status message with an
in-car test mapping. CarPlay parking-brake forwarding remains unverified.
[CarPlay vehicle data](../plugins/carplay/README.md#vehicle-data) ·
[Android Auto](../plugins/android-auto/README.md)

All consumers keep independent freshness checks on the shared feed. Received
timestamps establish the actual cadence; no consumer changes its interval or
masks after startup. The one-second native interval replaces the unvalidated
per-screen 100 ms reconfiguration requests.

## Verified Civic Si readings

The [2014 Civic Si compatibility record](vehicle-compatibility.md#live-telemetry-verified-on-the-2014-civic-si)
and [complete 168-entry availability inventory](vehicle-live-2014-civic-si.json)
record actual live findings from December 1, 2026. In particular, 30% cluster
oil life was continuous, while B12 appeared and disappeared with the i-MID
Maintenance info screen. Fresh raw maintenance flags changed with that screen;
HLauncher kept the same accepted full subscription. A saved display value at
boot is not proof of fresh receipt. The startup fix was installed persistently
and verified after a real Pi reboot. Evidence and raw captures remain on OMV.
