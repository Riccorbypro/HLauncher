# Vehicle compatibility

HLauncher is expected to work on factory Honda radios that have an HDMI input
for the front display and use the legacy **HondaLink Connect** phone-app protocol.
Honda called this integration **HondaLink Next Generation**. The compatibility
research points to a shared protocol across those radios. Compatibility cannot
be guaranteed. Verify compatibility with your own vehicle and head unit, since
factory equipment varies by trim, model year, and market. See the
[protocol notes](protocol.md) and [Honda's HDMI/HondaLink service article][honda-hdmi].

Acura radios with equivalent HDMI and Bluetooth app integration are expected to
be adaptable. HLauncher currently identifies itself to the radio as a HondaLink
app. Acura support will need changes to present the app identity the radio expects,
such as **AcuraLink Navigation** on the ILX Premium, followed by an in-car test.
See [Acura's original HDMI and Bluetooth connection instructions (PDF)][acuralink-navigation].

## Tested and working

| Model year | Vehicle | Market | Radio |
| --- | --- | --- | --- |
| 2014 | Honda Civic Si | US | Original HDMI-equipped HondaLink Display Audio |

## Live telemetry verified on the 2014 Civic Si

On December 1, 2026, the US 2014 Civic Si's original HDMI Display Audio radio
forwarded **124 of the original 168 SDK API fields** in a parked ACC test.
The [complete field inventory](vehicle-live-2014-civic-si.json) records every
received field, its selected source and sample value, plus all 44 entries not
received in that snapshot. These are actual received values, not synthetic
fixtures. A received zero/false field does not prove the car has the named
feature, establish an enum's meaning, or validate a sensor's physical reading.
The 44 absent entries are **not received in this test**, not declared unsupported.

Representative received values:

| Field | Observed value | Interpretation / limit |
| --- | --- | --- |
| Cluster oil life | Native code 8 → **30%** | Owner confirmed against i-MID; API 72, `0x12F96750` |
| Maintenance service codes | **B12** with i-MID Maintenance info open | Bits clear again on leaving that screen; see below |
| Maintenance interval | 0 | Native raw-minus-9999 conversion; physical units not established |
| Maintenance type / unit | 1 / 2 | Native enum codes |
| Odometer | 224568 | F-CAN API 75; raw distance units unconfirmed |
| Trip A / range | 316 / 220 | Raw values; distance units unconfirmed |
| Coolant | 16 °C | Converted by original SDK layout |
| RPM / speed / pedal | 0 rpm / 0 km/h / 0% | Genuine received zero values during the stopped-engine test |
| Steering angle | 15° | Native-scaled value; no calibration experiment performed |
| Atmospheric pressure | 91.4 | Native scaling; physical unit not verified |
| Fuel level | 82 | Native value; not labeled as percent or volume |
| Average fuel efficiency | 14.7 | Native value; unit code 1 not interpreted here |
| Ignition cycles | 15989 | Radio-generated counter |
| Illumination / cancel | False / False | Received flags; illumination decoding has separate in-car validation |
| Parking brake | Engaged | General radio status plus received native brake fields |
| VIN / head-unit identity | Received | Identifiers omitted from this document |
| GPS coordinate records | Received | Record receipt alone does not establish a valid fix |

The inventory also includes the received fuel-history, brake/VSA, airbag,
seat-belt, shift-status, wiper/turn-signal, gyro and warning fields. Some names
span other vehicle variants; their raw bits are recorded without assuming
this Si has the corresponding equipment. Warning flags observed with the
engine stopped are not diagnostic conclusions about vehicle faults.

### Startup configuration and persistence

The radio accepted a narrow startup request, then rejected replacement full
requests as **Already Received** (`02 01 C8`). Even a byte-for-byte original
request failed when sent after that initial narrow configuration. Sending the
original **54-message ALL request first**, with all original masks and the
three diagnostic presets at a one-second interval, was accepted (`02 00 C0`)
and delivered the full observed feed. Screen changes and Refresh must read
that feed's cache instead of replacing its configuration.

Commit `328e469` on `fix/native-all-startup` implements this behavior. Its two
runtime files were installed persistently on the test Pi's existing
`10179.61478.17641` app release, without backups at the owner's instruction.
This was a local hotfix, not a new signed release. The original release
metadata remains intact; `/persist/state/native-all-startup-hotfix.json`
records the modified-file hashes and source commit. A subsequent signed
update may replace these files normally.

A real Pi reboot verified both installed file hashes, absence of the temporary
`/run` experiment override, the exact original payload hashes, successful
initial settings acceptance and 32 normal record IDs. The new boot recorded
114 fresh maintenance frames by the verification snapshot, showing 30% oil
life while the i-MID screen remained closed. Debug recording remained enabled
and began before HondaLink authentication. The normal one-second interval
replaces the unvalidated per-screen 10 Hz requests; the renderer/IPC rate is
not the vehicle sample rate. No updater contract or stored-state schema changed.

### B12 depends on the i-MID maintenance screen in this test

The live capture recorded this closed/open/closed sequence without changing
HLauncher's subscription:

| i-MID Maintenance info screen | Received `0x12F96750` bytes | Decoded result |
| --- | --- | --- |
| Closed | `82270f800030` | Oil life 30%; all service-code flags false |
| Open | `82270f858030` | Oil life 30%; **B12** |
| Closed again | `82270f800030` | Oil life 30%; all service-code flags false |

The six-byte frame contains all B/1/2 bits; the original subscription requests
them. Thus the code disappearance is a fresh received-data change, not missing
mask bits or a truncated service-code field. The earlier observation that B12
appeared after boot was retained dashboard state: that boot still had the old
narrow feed and had received no fresh maintenance record. After installing the
fix and rebooting, fresh records confirmed the screen-closed zero flags.

This identifies context-dependent reporting upstream of HLauncher, but does
not distinguish cluster emission from radio/controller gating. The original
Connect app reads these flags from its native cache. The SD firmware has an
internal lower-controller frame-read request, already used by acquisition;
no independent usable HondaLink command was established for forcing upcoming
codes while this screen is closed. Do not infer a car-side transmit rule from
the original app's separate ≤15% reminder-notification threshold.

### Missing or unrequested readings

The independent engine oil-life source (`0x454`, API 42) did not arrive, while
cluster oil life worked. The date-unit field (API 71) is beyond the received
six-byte maintenance frame. Outside temperature, individual tire pressures and
other absent fields are enumerated in the inventory without a support claim.
HLauncher extension fields above API 168 were not requested in this validated
configuration and must not be called unsupported on this evidence.

Raw captures, full native/firmware exports, deployment logs and verification
reports remain outside Git at:
`/Volumes/Files/Honda Radio Research/radio-research/vehicle-data-delivery-2026-12-01`.
The inventory includes relative evidence filenames and SHA-256 hashes for
reproduction. Raw captures and private vehicle identifiers are not bundled in
the repository. See also [vehicle-data behavior](vehicle-data.md).

## Likely supported, pending an HLauncher test

| Model years | Vehicle | Market | Factory radio or trim | Sources |
| --- | --- | --- | --- | --- |
| 2014–2015 | Honda Civic sedan and coupe | US | EX, EX-L and Si with HDMI Display Audio. Includes the 2015 SE sedan with HDMI Display Audio. | [Honda service article][honda-hdmi], [2015 Civic launch][civic-2015], [2015 audio guide][civic-2015-audio] |
| 2014–2015 | Honda Civic Hybrid | US | Hybrid and Hybrid with Leather with HDMI Display Audio. | [Honda service article][honda-hdmi], [2015 Hybrid specs][civic-hybrid] |
| 2014–2015 | Honda Civic Natural Gas | US | Factory HDMI Display Audio. | [2014 reference guide][civic-cng-2014], [2015 brochure][civic-cng-2015] |
| 2015–2016 | Honda CR-V | US | EX, EX-L and Touring. | [Honda service article][honda-hdmi] |
| 2016 | Honda CR-Z | US | LX, EX and EX-L Navi with HDMI Display Audio. | [Specs][crz-specs], [audio guide][crz-audio] |
| 2015–2017 | Honda Fit | US | EX and EX-L, including EX-L with navigation. | [Honda service article][honda-hdmi], [2017 specs][fit-2017] |
| 2016–2018 | Honda HR-V | US | EX and EX-L Navi. | [Honda service article][honda-hdmi], [2018 specs][hrv-2018] |

## Acura candidate requiring software changes

| Model years | Vehicle | Market | Factory radio or trim | Sources |
| --- | --- | --- | --- | --- |
| 2016–2018 | Acura ILX | US | Premium Package with the HDMI port for tethered AcuraLink Navigation. | [2016 press kit][ilx-2016], [2017 audio guide][ilx-2017], [2018 audio guide][ilx-2018] |

[Report your hardware setup](https://github.com/evy0311/HLauncher/issues/new?template=compatibility.yml)
with your market, model year, trim, radio, and what worked. Working, partial,
and unsuccessful setups are welcome.

[honda-hdmi]: https://static.nhtsa.gov/odi/tsbs/2018/MC-10149645-9999.pdf
[civic-2015]: https://hondanews.com/en-US/honda-automobiles/releases/release-4040e16443614f429f28abb6349c44d9-style-substance-and-performance-come-together-as-honda-civic-returns-for-2015-with-new-high-value-special-edition-sedan
[civic-2015-audio]: https://owners.honda.com/utility/download?path=%2Fstatic%2Fpdfs%2F2015%2FCivic+Sedan%2F2015_Civic_Audio_Operation.pdf
[civic-hybrid]: https://hondanews.com/en-US/honda-automobiles/releases/release-effec58ddd6f42d094e10221f4b2e60e-2015-honda-civic-hybrid-specifications-features
[civic-cng-2014]: https://techinfo.honda.com/rjanisis/pubs/QS/R014B2QS.pdf
[civic-cng-2015]: https://automobiles.honda.com/images/2015/civic-natural-gas/downloads/2015-civic-natural-gas-brochure.pdf
[crz-specs]: https://hondanews.com/en-US/releases/release-21b90b8424924c90a2627ed7d08aa499-2016-cr-z-specifications-features
[crz-audio]: https://owners.honda.com/utility/download?path=%2Fstatic%2Fpdfs%2F2016%2FCR-Z%2F2016_CR-Z_Audio_and_Connectivity.pdf
[fit-2017]: https://hondanews.com/en-US/honda-automobiles/releases/release-fea96a3372434702bc0a28a591f8f3aa-2017-honda-fit-specifications-and-features
[hrv-2018]: https://hondanews.com/en-US/honda-automobiles/releases/release-f3a08c7338dc4ae9a1093787d5e3f3ad-2018-hr-v-specifications-features
[acuralink-navigation]: https://www.acura.ca/Content/acura.ca/0e505ec6-8709-4881-a18d-0c89407ed5f8/GenericContent_FFH/AcuraLink_Job%20Aid_Final_EN.pdf#page=2
[ilx-2016]: https://acuranews.com/en-US/releases/release-81698aa263284cb7a904125201f2b161-2016-acura-ilx-overview
[ilx-2017]: https://owners.acura.com/utility/download?path=%2Fstatic%2Fpdfs%2F2017%2FILX%2F2017_ILX_All_Audio_Connections.pdf
[ilx-2018]: https://owners.acura.com/utility/download?path=%2Fstatic%2Fpdfs%2F2018%2FILX%2F2018_ILX_Audio_Connections.pdf
