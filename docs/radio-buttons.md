# Radio controls

HLauncher receives iAP Simple Remote and AVRCP track controls and HFP phone/voice commands from the
configured paired radio and forwards each action to one running projection app.
HDMI remains the media output. Enable Debug mode, then open Settings → System → Diagnostics → Hardware tests →
Radio buttons shows transport status, received counts, source and forwarding
results. The six Test controls test the projection side even when the radio sends
nothing. A USB or Android Auto send result confirms submission, not that the
phone performed the requested action.

The November 6 car recording established the HondaLink track path: Simple Remote
lingo 2, ContextButtonStatus command 0, with a two-byte transaction followed by
one to four button-state bytes. These were previously logged as `iap_unhandled`.
The decoder now recognizes Next (first-bank 0x08), Previous (0x10), play/pause
(0x01), and second-bank play/pause (0x01/0x02). It emits state transitions, never
repeat commands for an unchanged held mask. This command requires no iAP reply.
Unknown bits are observed without guessing phone/voice actions.

These physical events appear as source `hondalink-iap` in the same RX counts and
CarPlay forwarding results as AVRCP. Authentication, valid framing/checksum and
bounded packet length are required. A new connection or identification sequence
advances the input epoch so a lost release cannot retain an old held key.

Vehicle RX counts exclude screen tests. The receive footer separately counts
AVRCP packets, HFP commands and non-touch HondaLink frames, including messages
which do not decode to a supported button. A packet count is not a button count.
Dial/redial appear under Dial / answer and in the last-action record, but remain
rejected on HFP rather than being reinterpreted as answer or dialing a number.
Unknown HFP observations retain command names only, with destinations withheld.
AVRCP observations retain header/operation identifiers, not metadata contents.

The stock steering-mode report is Honda message C1 with payload 00 01 64 MODE.
Its raw numeric value appears in diagnostics. It is a mode report, separate
from physical key events and CAN subscriptions. HLauncher does not transmit
guessed mode-change requests.

On December 1, 2026 the owner held steering-wheel SOURCE + MENU and photographed
the factory radio alternating between audio control mode and smartphone control
mode. Both toast strings occur verbatim in the matched SD firmware. The saved
capture contains raw mode transitions at 20:14:45 UTC (1), 20:14:54 UTC (0) and
20:15:00 UTC (1), while normal CAN reception continued. Communication.exe
`0x6EDF0 → 0xB9DDC → 0xB9970` forwards/reports the mode; `0x12BF44 → 0x1651C4`
serializes `C1 00 01 64 MODE`. This is not an instruction to alter CAN settings.

The original SDK exposes a steering-mode getter/listener and steering Up, Down,
Left, Right and Enter key constants (38, 40, 37, 39, 13). Its key-action bridge
emits DOM `keydown` events, supporting smartphone/app navigation as the intended
control context. The public SDK mode enum is UNKNOWN=0, AUDIO=1, APP=2; the follow-up IPA trace below verifies
the native conversion from wire 0/1. Do not assign public SDK enum meanings
directly to the wire byte. Next/Previous media press/release
events were recorded at 20:12:39 UTC before
these toggles; their physical origin was not established. No directional/volume
key events were identified. The owner clarified that no steering keys were
pressed after changing modes, so this was not a test of VOL+/VOL− delivery,
encoding or repeat behavior. HLauncher has no complete directional
key navigation implementation yet. The later controlled test below establishes
a separate receive-only app-key decoder.

The separate HMIManager `0xDA610` steering-volume mode command belongs to
`UIVoice_VoiceOutput` and its Honda NA subclass. Its relationship to the global
SOURCE + MENU switch has not been established. Preserve this distinction when
investigating volume support. Research exports and capture timeline are saved
outside Git under `radio-research/steering-control-mode-2026-12-01` on OMV.

## Controlled Civic test and decoded app keys

The later December 1 test established the **wire** mode meanings directly:
raw 0 is factory audio control (VOL+/VOL− changed the factory volume); raw 1
is smartphone/app control (the same ordered taps sent app-key packets without
changing factory volume). These wire values differ from the public SDK enum.

The radio sends Honda message `0x41` with a three-byte payload. The matched
SD `Communication.exe` serializer at `0x196DE0` writes `00 key detail` and
sends exactly three bytes; the observed detail byte is `00`.

| Owner-identified button | Payload | Decoded app input |
| --- | --- | --- |
| VOL+ | `00 06 00` | Up |
| VOL− | `00 07 00` | Down |
| Left | `00 08 00` | Left |
| Right | `00 09 00` | Right |
| SOURCE (isolated repeated presses) | `00 03 00` | Select / SOURCE |

The four directions were verified with an ordered tap sequence in smartphone
mode. In audio mode the left/right taps produced ordinary iAP Previous/Next
press/release events. The app-key packets are individual observations; detail
`00` is not labelled press, release or repeat without additional evidence.
HLauncher emits `honda_steering_key` and displays these verified names but does
not turn them into native-volume commands or forward new actions to plugins.
The first decoder accepted only these five codes with the observed prefix/detail.
The follow-up IPA mapping below extends this to Menu, Back and long actions;
other forms remain raw candidates.

A later mixed phone/other-button sample produced raw `00 05 00` and HFP
voice-assistant activate/deactivate events. The later IPA trace identifies code 5 as Back semantically; its physical
button remains unconfirmed. The current decoder labels the semantic input Back
without claiming which physical button sent it. MENU was followed by a return to raw mode 0 without a
separate `0x41` MENU packet in that interval; INFO has no confirmed event.
Neither `ST_SW` nor `IMID_AUDIOSW` arrived during these tests. The successful
path is app input, not those raw CAN records. Full capture and test annotations
are outside Git at `radio-research/steering-live-20261201-234126` on OMV.

### Follow-up Connect IPA receive trace

Read-only analysis of HondaLink Connect 1.0.0 confirms that
`PComKeyManager::keyNotify:` (`0xA059C`) handles message `0x41`, subtype 0.
Its key dispatcher (`0xA0C9C`) names codes 3–9 as Enter, Menu, Back, Up,
Down, Left and Right. Option 1 selects `PKeyLongAction`; the observed option
0 takes `PKeyAction`. This does not establish press/release or repeat timing.
`setKeyNotification:withKeyOption:` (`0xA0FC8`) posts the key notification.
`HLVehicleAccess` (`0x65EB8`) and its web bridge (`0x504D0`) translate these
into keyboard values; bundled `honda.min.js` emits DOM `keydown`. The bundled
`key_event.html` contains a listener displaying these navigation key names.

The native `HLAppDelegate::onVehicleKeyAction:` (`0x8B948`) is an empty
handler. SDK event delivery therefore does not prove that every Connect
screen implements directional navigation. An active consumer must handle it.
The code supports application navigation, rather than changing phone volume.
Reusing the wheel buttons for either audio or app navigation explains the
switch as an inference from the code and controlled test.

`LPACommunicator` block `0xD0814` explicitly converts wire 0 to SDK AUDIO=1,
wire 1 to APP=2, and other values to UNKNOWN=0. Changed values pass through
`HLLpaCommunicator` (`0x64968`), `HLHeadUnit` (`0x78B68`) and the web bridge
(`0x4A750`), which emits event 701 and `mode` for JS `stermode` listeners.
The getter (`0x4A4B8`) returns UNKNOWN when outside on-vehicle mode.

Honda's [2014 Civic technology reference, printed page 23](https://techinfo.honda.com/rjanisis/pubs/QS/R014B2QS.pdf#page=13)
documents volume buttons doubling as menu scrolling and SOURCE as menu
selection. Searches did not locate public instructions for the specific
photographed smartphone/audio mode switch or SOURCE + MENU chord. Related
menu controls are not evidence of that exact procedure. Native exports and
research notes are outside Git on OMV at
`radio-research/steering-ipa-receive-trace-2026-12-01`.

### Can HLauncher change the mode?

No supported phone-to-radio mode setter was found in the audited SDK or stock
Civic command path. Recovered `HeadUnitCooperation` actions comprise destination,
navigation and mode getters, connection status, and navigation/phone requests.
The steering-mode API provides get/listen only. `C1 00 01 64 MODE` is outgoing
from the radio; sending its reversed/guessed form is not a verified command.
The stock C2 short-command parser accepts only types `00`, `14`, `16`, `17`,
`1E` and rejects type `64`; its consumer has no steering-mode-set branch.
IPILib ordinal 2631 (`0x41603DA0`) is a four-byte internal IPC getter using
request `0x0802`, not an exposed Bluetooth mode setter. No radio-side bridge
was implemented or tested. HLauncher currently observes the mode; use the
factory wheel controls to switch it. This is a scoped negative result, not
proof that every firmware build or another internal interface lacks a setter.


## Steering test view

Enable Debug mode and open Settings → System → Diagnostics → HondaLink →
**Steering**. Hardware tests → **Steering diagnostics** opens the same view.
It shows the live-verified audio/smartphone mode and a receive-only directional
pad (Up / VOL+, Down / VOL−, Left, Right, Enter / SOURCE), plus Menu and Back.
Menu/Back labels are SDK semantics; their physical wheel mapping is unverified.
Each tile flashes for 0.8 seconds after receipt, then returns to its per-key
count. Repeated events renew the flash. This is an arrival indicator, not a
held/released state. The latest app input shows its action, age, count and raw
`0x41` payload. Long action (option 1) is identified using the IPA decoder;
unknown options and codes remain raw observations.

The indicators replace the old selectable event list. They have no touch
callbacks and never synthesize or forward inputs. Incoming app keys are used
only by diagnostics: no navigation, volume change or plugin action is bound.
Media, unknown packets, mode changes and raw CAN candidates continue to be
captured by the existing recorder and retained in its bounded history; they
do not light app-key tiles. Connection changes clear tile state and live mode.

**Mark key test** keeps the existing test annotation sequence. A marker is an
annotation, not proof a button was pressed. **Clear view** clears displayed
history, key counts and pulses while preserving live mode and saved capture.
No new polling, subscriptions, Bluetooth replies or mode-change commands are
introduced by this display. Use the existing recording control to save events.



CarPlay explicitly subscribes to next/previous, play/pause, play, pause, stop
(pause), assistant, answer and end/reject and maps them to dongle commands.
Android Auto subscribes to the same set and submits the corresponding engine key codes. Held presses and duplicate commands within 180 ms are suppressed;
queued controls expire after one second. Releases never trigger a second action.
The pinned dongle has Siri activation only; voice deactivation clears held state.
Diagnostics distinguish plugin queueing, USB submission, failure and acknowledgement
timeout. The receiving plugin must
already be running; projection plugins stay running in the background when Settings opens.

Bluetooth's crashing AVRCP plugin remains excluded by 90-hlauncher.conf.
A separate Python process registers a basic AVRCP 1.3 target on PSM 0x17. It
accepts only the configured authenticated radio, reconnects its control channel
when the paired Bluetooth peer is connected, handles bounded single packets,
and supplies available title/artist/album/duration and play status. No browsing
channel or remote-player browsing is advertised or used. Its failure cannot
terminate bluetoothd; the input monitor restarts it. BlueALSA still owns A2DP/SCO.

Connection-audit update: outgoing AVRCP recovery now follows the authenticated,
trusted Bluetooth peer independently of hands-free state. The known AVRCP PSM
does not require BlueZ ServicesResolved, which can remain false on this radio.
Channel ownership is serialized; BlueZ loss invalidates in-flight connects.
Standard charset/battery setup reports and MTU-bounded metadata continuation are
handled. An idle bridge reports stopped; explicitly unknown active playback
remains unknown. Use scripts/check_avrcp_receiver.py for an isolated receive-path replay.

The same process opens BlueALSA's peer-specific RFCOMM dispatcher, leaving its
built-in negotiation and codec handlers alone. It handles BVRA, answer/end and
the Honda Siri extension sequence. Stock BlueALSA 4 lacks the voice capability
advertisement this radio checks. scripts/install_button_audio.sh builds pinned
BlueALSA 4.0.0 into /opt/hlauncher-deps/bluealsa-buttons; the small configuration
patch adds AG voice support, XAPL voice capability and the iPhone response name
required by the stock Honda parser. This identifies the compatibility proxy; it
does not change the Pi's Bluetooth device name. The distro binary is retained.
The build script itself does not restart services.

CarPlay, dongle Android Auto and direct USB Android Auto forward available
caller identity through Bluetooth HFP. `AT+CLCC` returns the call during ringing,
outgoing setup and active/held states, including direction, number type and the
conference flag when supplied. `AT+CLIP=1` enables caller-ID notifications;
ringing repeats every two seconds and late caller details are sent immediately.
The query returns an empty list when the call ends or its lease expires.

Names are included in optional HFP fields when supplied. The inspected Civic
firmware's `+CLIP` and `+CLCC` parsers ignore the optional name fields, so this
alone cannot guarantee a contact name on its factory screen. Phonebook support
is a separate integration. Neither a name nor a number is fabricated when the
phone or dongle omits caller identity. Dial and redial remain unsupported. The standalone microphone probe
cannot share the RFCOMM dispatcher with this control worker.

## In-car check

1. Start CarPlay, then return to Settings.
2. Open Radio buttons. Use Test Next/Previous and verify the playing track changes.
3. Press the physical track buttons. Compare counts and source with the screen test.
4. Hold the physical Talk button. Compare its voice event with Test Voice and verify
   assistant activation. Check microphone operation separately.
5. With a real incoming/active phone call, compare physical answer/end with the
   screen controls. Record whether the radio exposes the command or consumes it.

A missing physical event and a failed projection send are separate outcomes on
this page. No radio firmware, SD image, or pairing reset is required.

HondaLink profile registration is retried every two seconds after a Bluetooth
daemon restart. Losing BlueZ clears connected HondaLink sessions; the launcher
keeps running and advertises both profiles again when BlueZ returns.

## Receive-only capture

When the radio is connected, run from /opt/hlauncher:

```sh
sudo python3 scripts/capture_radio_controls.py --seconds 180
```

This saves a bounded local Bluetooth controller trace, live service logs and a
service/controller snapshot under captures/radio-controls-TIMESTAMP. It sends no
radio commands and stops its capture processes after the duration or Ctrl-C.
The files may contain phone information; they are private and ignored by Git.
The running Bluetooth stack continues its ordinary operation during capture.
Use --check to verify tools without starting a capture.

Start with HondaLink open, without needing CarPlay. Press Next, Previous, Talk
short, Talk long, Dial/Answer and End separately, noting the order and times.
Repeat track keys in Bluetooth Audio mode to establish whether routing changes
with the radio's selected source. Call-state-dependent behavior needs a later
real incoming/active call check; idle presses do not establish answer/end support.

## Phone compatibility

scripts/configure_phone_identity.py --apply persists Classic Bluetooth Class of
Device 0x00020c (smartphone) in /etc/bluetooth/main.conf and backs up the original.
It does not restart services or change pairing data. Existing service-class bits
are maintained by BlueZ; this Pi reports 0x0048020c with services registered.
The public alias remains HLauncher. HFP AG voice feature flags, the Apple XAPL
iPhone response/Siri capability and Honda Siri query handling are separate from
this classification. This is protocol compatibility, not complete iPhone emulation.

## Experimental native volume

Settings → System → Diagnostics → Hardware tests → Radio volume (experimental)
provides Volume down and Volume up. Each tap sends one AVRCP pass-through
press/release pair (`0x42` / `0x41`) to the paired head unit over its existing
control channel, with a two-second cooldown and no automatic retries. It does
not adjust the Pi mixer or phone gain. The page distinguishes radio acceptance,
rejection, unsupported commands, disconnection and a missing reply. If the
channel is closed, a tap requests an immediate connection attempt and reports
the Bluetooth prerequisite or socket error. One pending tap expires after five
seconds and is discarded on connection failure; it is never retried automatically. Acceptance
alone does not prove that the radio changed its native volume; watch the factory
volume display, including when HDMI is selected. Honda support is unverified.
