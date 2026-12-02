# Honda CR-Z and Pioneer CarHome

Pair `HLauncher` from the radio while parked, then open **Apps**. The
`Honda HFT` name is recognized during normal enrollment before Bluetooth
service discovery finishes. HLauncher saves the radio after app
authentication. The Pioneer launcher ID and advertised CarHome channel
select this path automatically.

The initial HondaLink session opens CarHome. After the app authentication
exchange, CarHome carries the touchscreen and radio status, including the
parking brake. The standard radio procedure for pairing, safety
acknowledgment and first-run setup still applies.

The startup subscription reads four ordinary CAN sources for speed,
RPM/Eco, temperatures and illumination. If the radio rejects the
subscription, HLauncher retries once with the two core sources. The
Android Auto plugin checks for already attached phones when it starts
and rescans when reopened. HLauncher continues to exclude hubs and
Carlinkit adapters from the AOA probe.

CarHome uses normal read-only data frames. The Civic Vehicle dashboard's
CRM, diagnostic snapshot, GPS and identity subscriptions are outside this
profile. Display and parking status use the radio's normal app exchange.
Opening or closing Apps keeps the Bluetooth bond and restarts only the
necessary app exchange.

## All-at-once startup trial

Set `HLAUNCHER_CARHOME_ALL_STARTUP=1` in `/etc/hlauncher.env` to try one
normal-data request for all 49 ordinary B-CAN and F-CAN messages from
the native SDK list. The request excludes the five virtual records and
unions in the CR-Z's startup masks, including intake-air temperature.
After acceptance, page changes use the same feed. The existing scan
ledger stays available. An explicit rejection tries the previous
startup profile and then its existing two-core-ID fallback if needed.
Remove the all-startup setting to select the previous strategy directly.
The all-at-once profile needs a physical CR-Z test.

## Optional capability scan

Set `HLAUNCHER_CARHOME_CAN_SCAN=1` in `/etc/hlauncher.env` to opt in.
Scan selection runs only on authenticated CarHome sessions. Each Linux
boot that reaches the subscription tries up to eight catalog candidates
alongside the four startup sources and any previously verified sources.
A candidate needs both acceptance and a normal-data sample. Rejected
batches are split on subsequent boots. A reconnect on the same boot
reuses its selection.

The ledger and readable inventory live in HLauncher's state directory
(usually `/var/lib/hlauncher`) as `carhome-can-scan.json` and
`carhome-can-inventory.json`. Remove the environment setting to resume the
standard startup profile.

## Verification

The earlier BTT Pi 2 trials exercised Apps, touchscreen, wired Android
Auto and selected CAN data on one CR-Z. The capability inventory contained
19 working IDs across seven connected boots before the eight-candidate
update. This branch includes synthetic tests for session ownership and
subscriptions, plus a native USB discovery test. Recheck cold pairing,
Apps relaunch, touch, wired Android Auto with the phone already connected,
headlight transitions and reconnect in the vehicle after a fresh build.
