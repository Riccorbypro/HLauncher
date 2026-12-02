# HondaLink Drive for iPhone

A personal, sideloaded driving interface for the Civic's working HondaLink iAP
and HDMI path. This is a separate app from HondaLink Probe. It does not establish
an Apple CarPlay session or embed the separate Apple Maps application.

The deployment target is iOS 26.0. The initial build uses the installed iOS 26.1
SDK and is intended for the owner's iPhone 16 Pro on iOS 27; that device/OS has
not been tested by the build tools.

## Install and connect

1. Sideload `HondaLinkDrive-0.4.0.ipa` with Sideloadly using your own identity.
   The archive's ad hoc signature is for build integrity; Sideloadly supplies
   the device's provisioning and signature. Enable Developer Mode if needed.
2. Force quit HondaLink Probe and other HondaLink test apps so they do not
   compete for the same accessory streams. Open **HondaLink Drive** manually;
   Drive registers the radio's Connect and Launcher URL schemes. If Probe or an
   official Honda app remains installed with a matching scheme, iOS may deliver
   the launch to that app even when it is force-quit. For an unambiguous launch
   test, keep Drive as the only installed handler for those Honda schemes.
3. Pair the iPhone with HandsFreeLink and make it the active Bluetooth phone.
   Connect the HDMI adapter, select HondaLink on the radio, and open Drive with
   the phone unlocked for the initial connection. See Background operation for
   app-switching behavior. Use **Connection → Reconnect HondaLink** if needed.
4. Allow location from the Connection or Destinations tab. Allow Apple Music
   access if you want its supported playback fallback.
5. Enter a place/address in Destinations and press Search. Choose a result;
   the route appears on the radio. Choose **Go** to follow it. A selected place
   can be saved as Home or Work and subsequently selected from the radio.
   Alternatively, copy a destination link/address from Apple Maps and use
   **Destinations → Paste**. Links with destination coordinates or addresses work;
   opaque short links without readable destination data require copying the
   address instead. Drive calculates a new route, not a mirror of an active
   Apple Maps route or its selected alternate.

## Radio interface

The dock shows the phone's reported battery percentage and a battery glyph with
a lightning indicator while charging or connected at full charge. Unknown
battery telemetry shows a dash. Connection/debug labels stay on the phone's
Connection screen rather than in the dock.

- Apps shows Maps and Music. Swipe right for Dashboard, or use the dock's bottom
  button. Dashboard shows the map and compact music pane side by side.
- The app grid starts at the top left. Home pages follow a one-finger horizontal
  drag in the phone preview and through HondaLink touch. Release commits by
  distance or flick velocity; a short/cancelled drag springs back. Dock/app taps
  animate opening and closing from the corresponding icon or dashboard widget.
  Full-screen Maps retains pan/pinch. Reduce Motion uses quieter transitions.
- Opening Maps or Music uses the entire area to the right of the dock.
- Maps supports location, search results, driving routes, estimated remaining
  time/distance, maneuver text, pan, pinch zoom, zoom buttons and recentering.
  Routing/search require Internet access. Travel estimates are estimates, not
  live traffic recalculations every second. No spoken navigation is implemented.
- Music shows reported title, artist, album, artwork and progress, with previous,
  play/pause and next controls. It does not start its own audio session, record
  the microphone, or implement calls. Existing phone Bluetooth routing remains
  in control of calls and audio.
  When there is no current media item, both music cards remain blank with
  inactive controls; they show no placeholder song, artwork, timing or prompts.

The visual polish follows [unslop by Damir Sokolovsky (@heydamir)](https://heydamir.design/unslop),
CC BY 4.0. The CarPlay-style organization, native SF type and icons are retained;
chrome uses neutral cabin surfaces and color comes from maps, icons and artwork.

## HondaLink app-not-installed compatibility test (0.3.2)

The radio's traced iAP RequestApplicationLaunch path requests Connect or Launcher.
Drive now declares **both** `com.honda.hondalink.connect` and
`com.honda.hondalink.launcher` URL schemes. Both cold-scene and existing-scene
launches log the requested scheme and check accessory sessions. CommonLink still
identifies as Connect, with the same working Probe wire replies. No raw iAP
acknowledgment is forged: iOS controls Bluetooth/iAP and installed-app lookup.

This addresses a missing launch registration; it is not yet proven to fix the
radio's “required HondaLink apps” error. The exact failed request needs a physical
retest. Reinstalling the same Drive app updates URL registration. Keep Drive open
and unlocked, reconnect HDMI/Bluetooth, select HondaLink, and tap Reconnect if
necessary. Other installed apps claiming either scheme can make routing ambiguous.

## Display experiments and motion (0.4.0)

This test build includes the motion improvements and opt-in display experiments.
The experiments are off by default; use Connection → Display experiments to
compare the options. Actual background HDMI visibility and sustained frame rate
still require testing on the iPhone, HDMI adapter and radio.

Connection → Display experiments provides three reversible choices:

- **iOS 27 display registration:** opt into Apple's documented external scene
  accessory registration. The current Mac has the iOS 26.1 SDK, so a guarded
  Objective-C runtime bridge calls the public `UISceneAccessory` factory and
  `UIViewController.registerSceneAccessory:` APIs on iOS 27. It checks all needed
  selectors, retains the registration and supports unregistering. No private
  selectors are used. Runtime absence leaves the standard display path intact.
- **Retain HDMI window on exit:** preserve the actual existing window and canvas
  when iOS disconnects the external scene, to test whether app cleanup contributes
  to losing output. Retaining an object does not prove iOS will keep it visible.
  A display-disconnect notification releases it, and reconnect replaces it.
- **Dark phone screen:** a black phone interface that keeps Drive foregrounded,
  with automatic sleep disabled as before. Tap to return. It neither locks the
  iPhone nor permits switching to another app while preserving the scene.

Both experiments start off after relaunch. Test normal, registration only,
retention only and both switches. For each, confirm visible clock/music/map
updates and touch on HDMI before Home, after Home, after switching to Spotify,
after returning to Drive, and after lock/unlock. Then unplug/reconnect HDMI.
A retained reference, enabled registration or callback heartbeat does not count
as a successful visible background test. These physical tests have not run.

Motion work replaces full-page `drawHierarchy` bitmap captures on every app
launch/first drag with resident live page surfaces. A UIKit snapshot is needed
only when the same map or music view appears in both outgoing and incoming
presentations. Drag/settling defers whole-canvas telemetry refreshes; radio touch
is delivered immediately without publishing a global UI update for every packet.
The phone's connection table coalesces refreshes. Dock taps can interrupt a
transition; page geometry is laid out before hit testing new input. Animation
settling uses a 60 FPS preference and shorter ease-out durations.

A steady **60 FPS** is the target, constrained by iOS and the actual HDMI adapter
and radio. The app requests a 60 FPS animation cadence; mode selection remains
720×480 or aspect fit, with bounded, spaced mode requests to avoid repeated rapid
renegotiation. UIKit exposes screen maximum FPS, not an arbitrary refresh-rate
selector. The motion sampler runs on the associated display only during drags
and transitions. Logs distinguish reported display capability, callback cadence,
late callback intervals and transition preparation cost. These are not a physical
HDMI signal measurement or proof of 60 unique rendered frames each second.

Investigated alternatives: an unattached legacy `UIWindow` is unsuitable for
modern UIKit (the SDK specifies that a window with no scene is not displayed).
AVPlayer/Picture in Picture are media presentation paths, not a drop-in home for
an interactive UIKit/MapKit dashboard. The independent Pi renderer remains the
strongest architectural fallback for allowing normal phone use: keep the Pi in
charge of HDMI/HondaLink and make the phone a companion for destinations/media.
That would need an explicit companion protocol and playback integration; no Pi
implementation has been changed in this work.

References: [external display registration](https://developer.apple.com/documentation/uikit/presenting-content-on-a-connected-display),
[display link timing](https://developer.apple.com/documentation/quartzcore/cadisplaylink/preferredframeraterange),
[ProMotion timing limits](https://developer.apple.com/documentation/quartzcore/optimizing-iphone-and-ipad-apps-to-support-promotion-displays).

## Background operation

Switching away from the phone scene does not close accessory streams, hide the
external window or clear the current route. The app declares External Accessory
background communication and retains those sessions. Returning to the phone
checks existing sessions rather than forcing a reconnect. The current page is
saved for restoration.

During active navigation, Core Location background updates are enabled with the
system's visible location indicator. They stop when navigation ends, location
permission is withdrawn, or the route reports arrival. No background audio loop
or unrelated location session is used to keep the process alive.

These changes preserve app-owned state; iOS still controls process suspension,
scene availability and physical HDMI output. The owner's iPhone 16 Pro / iOS 27.0.1 log from 0.3.0 shows
backgrounding at 10:35:27 PM followed by external scene disconnection at
10:35:28 PM. Retaining accessory sessions did not keep HDMI content visible.
The new display experiments above have not been physically tested. The app cannot guarantee that iOS will keep that external scene
visible. Test Home/app-switch/lock/resume on the actual adapter and radio before
relying on uninterrupted external output. In iOS 27, apps linked with the 27 SDK
must also adopt Apple's new external scene-accessory registration; the current
build uses the installed 26.1 SDK and its existing scene integration.

References: [background location](https://developer.apple.com/documentation/corelocation/cllocationmanager/allowsbackgroundlocationupdates),
[external-display lifecycle](https://developer.apple.com/documentation/uikit/presenting-content-on-a-connected-display).

## Parked search and the native keyboard

With fresh positive parking evidence, tapping Search on the radio opens a native
UIKit text-field popup and the **iPhone's** system keyboard. This follows the
owner's chosen fallback: the iPhone HDMI scene does not expose a native system
keyboard that can be operated by radio touches through the public APIs. No
custom radio keyboard or synthetic system keyboard taps are used.

The radio must be connected and its parking-brake-engaged report must be less
than five seconds old. A fresh reported vehicle speed of 1 km/h or more, or a
recent accurate iPhone GPS fix reporting movement, blocks the popup. Missing,
released or expired brake evidence always requires phone input. No manual
"pretend parked" override is included in the IPA.

The condition is checked again at submission and during an open popup. Losing
parking confirmation dismisses the popup and retains the draft. A search cannot
remain queued while parking is unknown. When not parked, the radio directs the
user to enter the destination deliberately in the phone's Destinations tab;
that ordinary phone input remains available. Leaving the search page also
closes its popup.

## Display behavior

The logical interface is 720×480 (3:2). Before creating the external window,
Drive prefers an advertised 720×480 mode, then another 3:2 mode. Otherwise it
keeps the negotiated mode and fits the canvas with black bars. The same fit
transform maps radio touch coordinates; touches in black bars are ignored.

Mode changes are monitored, with debounced, bounded correction rather than
continuous mode switching. The selected resolution is read back and logged.
The app disables overscan compensation. UIKit exposes supported modes, not
arbitrary HDMI timings or a guaranteed physical refresh rate. This cannot
guarantee a fix for cable/adapter/iOS signal dropouts. iOS also controls external
scene behavior when the phone locks or the app backgrounds.

## Apple Music, Spotify and Now Playing

The drawer has separate Maps, Apple Music, Spotify and Now Playing icons, aligned
from the top left. With one app page, there are no page dots. Dashboard does not
count as an app page. Each music app opens its own full right-hand pane.
Now Playing opens the music provider reporting active playback; when neither is
playing, it returns to the last selected provider. The dashboard follows active
playback. It does not mix tracks or artwork between the two music apps.

Apple Music uses Apple's public system Music player with explicit music-library
permission. Spotify uses the official Spotify iOS App Remote SDK v5.0.1 for live
track, artist, album, artwork, position and playback controls. Its reported skip
restrictions are respected. There is no private MediaRemote bridge in this build.
A blank/unavailable player remains blank, with disabled controls.

### Spotify connection troubleshooting (0.3.2)

The setup action now distinguishes authorization, connecting, connected and
reconnect states. Authorization approval alone does not prove a live player
connection. Callback handling defers connection until the phone scene is active,
avoids duplicate connection attempts and accepts callback scene/process recreation.
Transient live connection failures get two bounded retries without opening Spotify
or starting a song. Background/old transport callbacks cannot clear a new session.

If authorization returns an error, Connection shows the error name (for example
`unknown_error`); if the local player connection fails, it shows SDK/underlying
error domain and code. The session-only connection log records these stages, and
its export includes Spotify status regardless of the selected music provider.
Tokens, callback URLs and raw error descriptions are excluded. Logs remain in
memory, as requested by the owner.

After sideloading, open Drive → Connection → Spotify. Disconnect and connect once
if the old authorization is invalid. Play music in Spotify and return to Drive;
keep Drive foregrounded while testing its HDMI Spotify page. If still blank,
record the exact detail text beneath the Spotify action. Actual account/device
validation is still required; lifecycle tests use an injected SDK transport.

### Set up Spotify later, without rebuilding

1. Create an application in the [Spotify developer dashboard](https://developer.spotify.com/dashboard).
2. Register **hondalinkdrive://spotify-callback** as the exact redirect URI.
   Enable the iOS SDK and register the installed bundle ID. The app's Client ID
   popup shows its actual bundle identifier (sideload signing can change it).
3. Follow Spotify's current development-mode account/allowed-user requirements
   for your dashboard app. Install Spotify on the iPhone and sign into that account.
4. In Drive → Connection → Spotify Client ID, paste the **public Client ID**.
   Never enter or embed the Client Secret. The ID is stored locally.
5. Tap **Connect Spotify**, approve in Spotify and return to Drive. This explicit
   connection action can resume the user's last song, as required by App Remote's
   authorization method. No song is started by ordinary app launch/reconnection.
6. Play a song in Spotify, return to Drive, and open Spotify or Now Playing.
   Verify artwork, pause/resume, skip and provider switching on the actual phone.

Access tokens are stored in the device Keychain, never in preferences or logs.
Disconnect removes the token. Callback acceptance requires the registered redirect destination and a recent
user-initiated authorization attempt. The short-lived pending request (Client ID
and expiry only) survives process recreation; tokens remain in the Keychain. Expired/rejected
tokens require Connect again. No developer account or Client ID is bundled.

Spotify recommends disconnecting App Remote in the background and reconnecting
on return. This build follows that lifecycle: backgrounding does not stop Spotify
playback or close HDMI/accessory sessions, but live Spotify metadata and control
can be unavailable until Drive is active again. No continuous background Spotify
connection is promised. The actual authorization and playback path remains
untested until a Client ID and allowed account are supplied.

References: [iOS SDK setup](https://developer.spotify.com/documentation/ios/getting-started),
[App Remote lifecycle](https://developer.spotify.com/documentation/ios/concepts/application-lifecycle).

## HondaLink transport and data

`Accessory.swift`, `HondaLink.swift` and `Vehicle.swift` preserve the working
probe's ExternalAccessory sessions, CommonLink handshake/framing, authenticated
display-ready exchange, touch decoder and encrypted read-only vehicle decoding.
Only the advertised app display name changes to HondaLink Drive. The Connect
identifier, protocol names and wire replies are retained.

The General stream owns UI touches. Two radio contacts become pan/pinch or
button actions; no private UIKit touch injection is used. Disconnect, session
close, focus loss and HDMI changes cancel held controls. Speed/RPM/coolant and
fresh parking-brake status remain available under Connection → Diagnostics.
No vehicle writes, Bluetooth re-pairing, call handling or microphone changes
are added.

## Build and verify

Open `HondaLinkDrive.xcodeproj` in Xcode. Choose the HondaLinkDrive scheme and
your iPhone, then select your team under Signing & Capabilities. The project
includes the native Swift sources, Info.plist, generated vehicle data and app
icons, and a shared scheme. The command-line build remains available. Xcode resolves the official Spotify
Swift package at exactly 5.0.1. For the CLI build, extract that official release
and set `SPOTIFY_SDK_ROOT` to its root; the default is the copy under
`/Volumes/Files/Honda Radio Research/radio-research/spotify-ios-sdk/ios-sdk-5.0.1`.
The SDK is linked and embedded into the IPA. It is not copied into source control.

Keep the project within this checkout: the vehicle-generation step uses the
adjacent HLauncher protocol definitions. The accompanying source archive keeps
that layout. iOS 27 on-device debugging may need the corresponding Xcode/device
support even though the app's deployment target is iOS 26.

Keep source in this HLauncher checkout and generated artifacts on mounted OMV:

```sh
bash ios-hondalink-drive/test.sh
bash ios-hondalink-drive/build.sh '/Volumes/Files/Honda Radio Research/test-images/YOUR-NEW-BUILD'
bash ios-hondalink-drive/preview.sh '/Volumes/Files/Honda Radio Research/test-images/YOUR-NEW-BUILD/previews'
```

The device build checks the plist, compiles ARM64 with iOS 26 minimum, generates
the read-only signal table from HLauncher's SDK definitions, signs ad hoc,
verifies that signature, checks the zip and writes a SHA-256 checksum.

The test script exercises real framing at every split boundary, checksum
recovery, handshake/touch gating, contact cancellation, pinch release, encrypted
CAN records and fitted coordinate transforms. The Catalyst preview harness uses
the actual UIKit/MapKit views and button actions, saving screenshots and UI
interaction results. It is a rendering/test harness, not a simulated successful
HondaLink connection or system music session.

Before relying on the device build, verify actual radio touches in all panes,
HDMI reconnects and mode changes, two-finger map gestures, GPS/routing, music
metadata/control from each desired app, and lock/background/resume behavior.
Connection → View connection log → Copy captures diagnostic evidence.

API references: [external displays](https://developer.apple.com/documentation/uikit/presenting-content-on-a-connected-display),
[screen modes](https://developer.apple.com/documentation/uikit/uiscreen/currentmode),
[MapKit directions](https://developer.apple.com/documentation/mapkit/mkdirections),
[system Music player](https://developer.apple.com/documentation/mediaplayer/mpmusicplayercontroller),
[Now Playing publishing](https://developer.apple.com/documentation/mediaplayer/mpnowplayinginfocenter),
[MediaRemote ABI declarations](https://github.com/theos/headers/blob/master/MediaRemote/MediaRemote.h).
