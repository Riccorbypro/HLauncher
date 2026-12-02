# HondaLink Probe for iPhone

Build an IPA with `./ios-hondalink/build.sh` (Xcode and Python 3 on macOS). The
result is `dist/ios-hondalink/HondaLinkProbe.ipa`. Install it with Sideloadly
and enable Developer Mode on the iPhone. Keep the probe open and the phone
unlocked for testing.

1. Pair the iPhone to the Civic's HandsFreeLink and select the iPhone as the
   active Bluetooth device. Open HondaLink Probe, select HondaLink on the
   radio and tap **Reconnect** on the iPhone if needed.
2. If the radio needs a video signal to enter HondaLink, supply HDMI from
   the Pi at 720×480 at 60 Hz with the Pi's Bluetooth disconnected from the
   radio. Watch the probe on the iPhone while tapping the Civic's screen.
   A **Radio 1** or **Radio 2** marker plus an incrementing frame counter
   proves the tap came through HondaLink. A gray **Phone** marker comes
   from a direct tap on the iPhone.
3. Swap the HDMI feed to the iPhone and look for the probe's calibration
   grid. The app uses a dedicated external canvas when UIKit exposes the
   external display scene. It selects 720×480 if iOS offers that mode
   and logs the available modes. On devices where iOS mirrors the phone
   instead, the probe screen is already visible on the phone.
4. Look for raw radio status and a parking-brake reading. If the radio
   authorizes CAN, wait for speed, RPM and coolant temperature. Dashes
   mean no value has arrived. The probe marks old CAN readings stale.
5. Open **Connection Log**, tap **Copy**, and paste it back with the
   result. Record whether the video came from the Pi or the iPhone.

The iPhone app uses the two Honda accessory protocol names from the Pi's
iAP identification trace. iOS owns Bluetooth pairing, iAP authentication
and data-session creation. The app can inspect the accessory protocols
that iOS exposes and open an EASession for either declared protocol. It
runs CommonLink within those streams, including the application handshake,
display-ready exchange, touch decoding, and receive-only vehicle
subscriptions. A radio visible only as a HandsFreeLink audio device is
insufficient. If no Honda accessory stream appears, the stock-iOS
transport is the next issue to investigate.

The Honda application identifier and its URL scheme are used because the
radio's HondaLink path expects them. The IPA has its own bundle identifier
for personal signing. No Apple CarPlay receiver is included in this probe.

## HDMI dropout test

In **HDMI Test**, choose **Show static color bars** to stop updating the HDMI
canvas while touch and vehicle data continue on the phone. If the picture
breaks up or goes blank, note the approximate time and check **Connection
Log** for a scene detach, a mode change or a transition to the background.

Start with the existing adapter and **720×480**. Then choose **640×480**
and unplug and reconnect HDMI. **Automatic** is a comparison that lets iOS
keep its selected mode. Compare the selected modes in the log since iOS may
choose the same resolution for multiple trials. The screen's maximum frame
rate in the log is a UIKit property, not a measurement of the HDMI timing.

Once the picture is stable in the foreground, swipe Home without force
quitting and check what the radio shows. The probe declares the
External Accessory background mode for HondaLink communication. iOS
independently controls whether the HDMI scene stays visible. Resume the
app and copy the log after the test.

## CarPlay viewer experiment

The **CarPlay** option opens a receiver's browser viewer in the same landscape
HDMI window. Paste the receiver's HTTPS viewer link, or an HTTP loopback link
on the iPhone if the receiver supplies one. The iPhone must trust the HTTPS
certificate. When the HDMI display is disconnected, the same viewer moves to
the phone. **Stop Viewer** returns to the HondaLink grid.

For an iCarCast test, use **This iPhone** with the iPhone joined to Wi-Fi, then
enable **Browser screen** and check whether it gives a link that opens on the
same phone and whether the stream survives switching apps. Same-device browser
access and background streaming depend on the receiver. The connection log
reports whether WebKit opened the page and whether the page has a secure
context and WebCodecs. A loaded page alone does not prove that video arrived.

The viewer does not start Apple's CarPlay session, implement the iCarCast
receiver, or transmit Civic touch events to the web viewer. The
[upstream repository](https://github.com/rPlayAI/carcast-public) publishes
documentation and release builds. The portable receiver releases are iPad
receiver-only. An external software receiver with browser output, such as
[PlayPort](https://github.com/youcci/playport), can also supply a viewer link
after it has established a session and met its accessory authentication
requirements.

### Test This iPhone

The **CarPlay → Test This iPhone** option is a 25-second experiment. Join
ordinary Wi-Fi, keep the probe open, and allow Local Network access. The
test also works as a diagnostic with HDMI disconnected.

The app starts a small RTSP listener, advertises it via Bonjour, and
looks for the iPhone's CarPlay control service. It attempts the HTTP
invitation only if that service resolves to one of this phone's own
addresses. The listener accepts only local connections and can answer
the first settings query, but stops before authentication and media.

- **No CarPlay control service discovered** means the Wi-Fi invitation
  route did not have a target under those conditions. The documented
  receiver normally runs a separate iAP2 bootstrap first.
- **Invitation returned HTTP …** records what the iPhone said to the
  request. An HTTP success alone does not prove a CarPlay session started.
- **Local RTSP callback** means the iPhone reached the app's receiver.
  That is the milestone for proceeding to pairing and decoding.

The [AllPlay protocol notes](https://github.com/UnmetDecade/AllPlay/blob/main/docs/PROTOCOL-NOTES.md)
document the invitation and the normal bootstrap. The test is a separate
implementation of the discovery and first exchange.

### Test Local USB Service

This is an on-phone test of whether the trusted USB startup protocol has a
reachable local entry point. It sends the read-only lockdown `QueryType`
request to TCP port 62078 on loopback and the phone's own Wi-Fi IPv4 address.
It can run on home Wi-Fi with the USB cable and HDMI disconnected. Check
**Connection Log** after eight seconds.

**lockdownd answered QueryType** confirms transport reachability only. Apple’s
Mac simulator still opens a trusted session and starts
`com.apple.carkit.service` through that session before CarPlay can run.
The probe does not request pairing, import pairing files, or start the service.
If the port is absent, the Mac's successful USB trace does not transfer
directly to a stock iPhone app under the conditions tested.
