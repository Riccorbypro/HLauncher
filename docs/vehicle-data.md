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

## Local inventory test branch

This branch enables **all firmware IDs** by default for the next authenticated
connection. It requests the original 54 native IDs plus the 43 remaining IDs in
the matched SD firmware's B-CAN table: **97 distinct IDs**, including all 12
unnamed table entries. Original masks, one-second interval and three diagnostic
presets are preserved. Extra IDs use eight-byte full masks; actual DLC and
availability are established only by received records. The initial combined
97-ID list was rejected live with settings byte `0xCA`.
SD firmware `Communication.exe` at `0xC3DD8` rejects an explicit list above
70 entries (return 10). The inventory request therefore uses two normal
sections (54 native + 43 extra) and three diagnostic sections, sent as three
payloads of 685, 610 and 21 bytes. This split request was accepted live on
December 1, 2026 (`02 00 C0`). The initial sample contained 36 normal IDs: the
previous 32 plus `0x0AF87013`, `0x12F81013`, `0x12F95A50` and `0x12F95F57`.
These are raw additions, not newly decoded API fields. Recording reported zero
dropped events, and touch events continued to arrive; touch latency was not
measured against a native-feed baseline.

Open **Firmware** on this page for all 97 IDs, including never-received rows.
Tap an entry for raw bytes, actual DLC, age, stale status, receipt and change
counts. Firmware names are labels, not confirmed bit decoders. The existing
**All signals** page supplies decoded SDK values where known. Values are
session-local; missing records are never substituted with zero or old data.

**All firmware IDs: On/Off** saves `vehicle_firmware_probe`. Changes apply only
at the next application connection or reboot. Switching it off restores the
live-verified, byte-exact original 54-ID request. Opening pages or pressing
Refresh never reconfigures an active connection: this radio accepts settings
only once per authenticated connection. There is no automatic retry with an
alternative request if the expanded request is rejected; turn the option off
and reconnect to return to the native feed.

Inventory testing starts the existing bounded protocol recorder before
authentication, even when debug logging is off. Every received CAN batch logs
raw records and known decoded values under `/var/lib/hlauncher/protocol-captures`.
The recorder rotates at 8 MiB per file / 64 MiB total; retrieve captures promptly
before they rotate. Explicitly stopping recording keeps it stopped until Start recording is pressed
or HLauncher restarts. Captures may contain VIN/GPS.
No extra per-frame disk I/O is added to the radio callback; the existing bounded
background recording queue is used.

At one-second intervals, 43 extra eight-byte records add at most 559 bytes per
normal batch before padding, encryption and transport framing, **if each ID is
emitted once per cycle**. Alias IDs can share firmware receive bits. This estimate
is not a measured throughput limit or a touch-latency guarantee. Radio processing,
Bluetooth fragmentation, diagnostic traffic and logging overhead still need a
live A/B comparison against the native feed. Do not increase the test feed to
10 Hz. The temporary 55-ID audio-switch test was accepted but emitted no
`0x12F95757` records; accepting a request does not establish live availability.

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
The debug signal inventory retains each source's raw code independently. Invalid
engine codes are not interpreted directly as percentages.

Vehicle's Status tab shows oil life and received engine, coolant and parking-
brake readings, plus a compact indicator summary. Missing operating readings
are omitted. Raw odometer, interval, fuel and distance values remain in the
Debug signal inventory, where unknown physical units are not guessed.

Service codes are a secondary link below oil life, visible only while active
flags are received. On the tested Civic these flags depend on the i-MID
Maintenance info screen being open. A cleared flag is not a service-clearance
claim. The oil-life percentage remains independently available. See the
[live test evidence](vehicle-compatibility.md#b12-depends-on-the-i-mid-maintenance-screen-in-this-test).

Diagnostics contains received Civic indicator states and the existing body,
powertrain and freeze-frame reports. Missing reports are distinct from empty
reports; neither missing indicators nor engine-stopped lamps establish overall
vehicle health. The complete raw signal inventory remains in Debug mode.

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
Vehicle updates automatically from that cache and has no Refresh button.
Opening the page does not resend CAN settings or force an ECU/i-MID update. A fresh authenticated app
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
