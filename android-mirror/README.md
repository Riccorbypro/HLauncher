# HondaLink Headunit

Experimental Android companion for the HDMI-equipped HondaLink radio in the 2014 Civic. It launches Open Headunit's Android Auto projection on the external display and sends HondaLink radio touch to the **entire external display**, regardless of the foreground app there. The phone can show the companion or other apps independently.

Requires Android 11+, a phone/adapter supporting a separate display, and Open Headunit (tested for discovery/launch with 4.1.0-beta2). Use Samsung DeX for an independent screen. Android still treats HDMI as a second monitor; the goal is a fullscreen projection occupying that monitor, without mirroring phone apps.

## Install and use

1. Install `HondaLink-Headunit-0.6.apk` over the previous APK. It uses the same package and debug signing key. Bluetooth selection is retained.
2. Unplug/reconnect HDMI after updating so Samsung renegotiates its display mode. This build leaves the negotiated HDMI signal unchanged and removes the old 480p / 3:2 window requests.
3. Complete Open Headunit onboarding and permissions once; configure Self Mode. For Android Auto versions requiring it, start Android Auto's developer headunit server. In OHU, enable its fullscreen/system-bar-hiding option and disable unwanted floating controls. The companion can request a fullscreen DeX task; OHU controls its own decoded video layout and internal bars.
4. Enable **HLauncher Radio Touch** in Android Accessibility settings. Sideloaded installs may require **Settings → Apps → HondaLink Headunit → overflow → Allow restricted settings**. If Android retains stale service state after updating, toggle the touch service off/on once. This version performs one- and two-contact gestures. It does **not** retrieve app/window content or filter Android hardware/media/call keys.
5. Pair HandsFreeLink and allow Nearby devices in the companion. Opening the companion automatically starts HDMI and the listener for the saved radio. For first-time selection, use **Connect selected radio**. HDMI can start even without a paired radio.
6. Keep DeX enabled and open HondaLink on the radio. **Show Android Auto on HDMI** reopens the projection using the fullscreen request. If Samsung has kept an old saved window placement, maximise the OHU window once using its title-bar control, then use this button again.
7. Try radio touch before calibrating. The default mapping covers the full selected display. Use **Calibrate radio touch on HDMI** only if it is offset. The app stores full-display calibration separately from old phone/window mappings; recalibrate once if needed.

Opening other phone apps does not stop HDMI or touch. RadioService owns the Bluetooth sockets and display listener; the system-bound Accessibility service sends gestures to the selected HDMI display. Use **Stop HDMI and HondaLink session** or the notification's Stop action to end the session. Unplugging HDMI disconnects only the OHU session this app started. Force-stop, disabling Accessibility, shutdown or OEM battery restrictions can interrupt it.

## Fullscreen and HDMI timing

Launches use `ActivityOptions.setLaunchBounds(new Rect(0,0,0,0))`, Samsung's documented fullscreen request, for both the HDMI launchpad and OHU. The launchpad also declares Samsung's fullscreen launch metadata. Non-empty bounds previously requested a freeform DeX window; those bounds are removed.

This build does not request physical 720×480 or constrain the app to a 3:2 window. Fullscreen now takes priority over the earlier aspect-ratio experiment. Samsung/adapter/display negotiate the signal; forcing a low mode can be incompatible with DeX. The log reports the current HDMI dimensions. If the display still reports “Monitor or TV can't display Samsung DeX,” check DeX's supported display resolution and the adapter/display compatibility; the companion cannot change the radio's HDMI capabilities or suppress Samsung's warning.

Primary references:
- [Samsung fullscreen launch bounds](https://developer.samsung.com/samsung-dex/modify-optional.html)
- [Samsung external-display troubleshooting](https://www.samsung.com/us/support/troubleshoot/TSG10001535/)

Samsung ultimately controls placement of another app's task. The public fullscreen request is used; there is no hidden API, root, global display-setting change or forced modification of OHU. Physical S21 FE/DeX fullscreen behavior still needs a device test. OHU's own aspect-fit/video margins may require changing its Video Fit or fullscreen setting separately.

## Touch behavior

- Radio touch targets **every app and desktop/system control on the selected external display**, not just the OHU projection activity.
- No activity/window identity checks, visible-aperture checks or black mask remain. App switches do not pause touch. The service does not inspect accessibility window content.
- Each gesture is pinned to an external display ID and geometry generation, then sent using `GestureDescription.Builder.setDisplayId()`. There is no fallback to display 0. Disconnecting/replacing/resizing HDMI cancels an in-progress gesture.
- Calibration captures a single radio contact for setup. Outside calibration, both five-byte Honda contact slots retain their own trajectories, start times and releases; Android replays one or two simultaneous gesture strokes on HDMI. Pinch, two-finger gestures, taps, swipes and long presses dispatch after all contacts lift. Live dragging is not implemented. No orphan move or remaining pinch finger becomes an extra tap.
- Android can still decline/cancel injected gestures on protected system surfaces. Such declines appear in the log; successful calibration alone does not prove normal gesture injection works.

The HDMI display intentionally shows whichever app/system window is there. This follows the requested display-wide control behavior; the old projection-only guard is removed.

## OHU integration and diagnostics

The installed package is `com.andrerinas.headunitrevived`, while activity classes/actions use `com.andrerinas.openheadunit`. The app discovers the exported projection activity and automation receiver independently. After opening projection, it queries OHU state and reuses a connected session; otherwise requests self-mode with `no_ui=true`.

- **HondaLink ready / iAP proof verified**: radio handshake milestones.
- **Radio gestures received / Android gestures delivered**: completed radio inputs versus accepted Android dispatches.
- **Radio touch enabled across HDMI display … regardless of app**: display target available; independent of OHU window recognition.
- **Android declined/cancelled the gesture**: platform rejected/interrupted dispatch.
- **Requested self-mode** means the command was sent, not that AA connected.

`adb logcat -s HLauncherMirror` shows milestones without raw packets. The Honda wire protocol was preserved from the build that reached readiness and received touch on the user's radio.

## Version 0.6: distinguish DeX canvas from native HDMI output

The owner's diagnostics report a **720×480@60 display mode** with **1600×900 logical/app size**, and list 720×480, 1280×720, 720×576 and 640×480 modes. This is evidence of different Android mode and app-canvas sizes; it does not establish a 1600×900-only HDMI sink. The iPhone's successful output through the same adapter further argues against assuming a defective adapter. A physical output photo and/or HDMI analyser is still required to identify downstream scaling.

**Show / close native HDMI colour grid** opens an Android `Presentation`, not another external Activity task. It shows coloured borders, a grid and a touch marker, and reports native grid size alongside Android's logical size and mode. This is a diagnostic only; it does not host Open Headunit. Use the same button to close it, or choose Show Android Auto on HDMI. The service closes it when stopped, and Presentation handles display removal. It is deliberately independent of whether OHU is connected. For a controlled comparison, try the grid with DeX enabled and then in Connected display's screen-mirroring mode; it can replace the mirror with its own display content while visible. Whether Samsung permits that path at 720×480 is a device test, not an emulator conclusion.

**Test HDMI sound (long left / right / stereo)** now sends five seconds of PCM16 stereo at the selected supported rate. It starts with a second of silence to give the receiver a lock interval, then separate left, right and stereo tones with fades, respecting system volume. The log records default media volume/max/mute, audio mode, SCO state, accepted sample count, playback frames, underruns and Android's reported route. It does not silently increase volume. Routing to type 9 plus a moving playback head does not prove the radio heard audio. The former half-second quiet test was insufficient to rule out lock delay or volume as causes of silence.

The owner's current screenshot says the OHU profile was **refused because external configuration is off**. Enable that option in OHU and apply the profile before evaluating its fullscreen/video-fit/audio settings. Select HDMI / Display device in the **DeX display's control centre → Media output**, not just the phone's Sound settings. The new tone remains independent of OHU and tests only the companion's track.

An app-private virtual display was considered and rejected for this touch architecture: Android 16 AccessibilityManagerService excludes private app-owned virtual displays from its input-filter display list. Creating one would lose the current AccessibilityService gesture path; it is not a seamless substitute for a renderer integrated with the companion. A separate public-own-content feasibility test could create a virtual display, but Android rejected launching the other app on it with a SecurityException. That experiment is not part of the shipping implementation or normal regression suite.

## Version 0.5: display/audio setup and radio controls

Open **Display, audio and touch setup** in the companion for these tools:

- **Apply OHU fullscreen / Fill / media audio profile**: first enable **Allow external configuration** in Open Headunit. The companion imports only 12 supported settings: immersive-with-notch mode (3), Fill video (0), four zero insets, floating button off, audio sink on, separate streams off, and media/guidance/system streams set to STREAM_MUSIC (3). OHU must confirm an applied-settings count; a refused request is reported without a false success. Successful application reconnects AA. This changes OHU-owned bars/margins and audio-stream policy, not Samsung-owned window decorations or HDMI wire timing. Fill can distort an image if the negotiated video aspect differs from the canvas, but does not crop away controls.
- **Test HDMI sound**: plays a bounded channel-identification signal using this app's AudioTrack, explicitly preferring an advertised HDMI endpoint, PCM16 stereo at 48 kHz (44.1/32 kHz fallback if needed). No speaker fallback is requested. The actual test-track route is logged. This cannot establish or force OHU's audio route.
- **HDMI audio routing help**: choose **HDMI / Display device** in Samsung Media output or DeX audio output. Keep HandsFreeLink **Calls** enabled for native HFP voice/call controls. A normal app cannot select the output device for another app's AudioTrack. Call audio routing remains Android's responsibility.
- **Show display and audio diagnostics**: logs Android version, current/advertised display modes, and Android output-audio endpoints. Display.Mode/real-size reports are Android's view of its external display; no HDMI analyser or raw receiver EDID is available to the companion.
- **Touch fit for bars on Honda 720×480 panel**: an explicit optional preset for the hypothesis that the radio aspect-fits the whole HDMI image into its 3:2 panel. For a 1600×900 signal, this maps the picture's normalized vertical range 0.078125–0.921875 to HDMI 0–899. It corrects coordinates only, not the video or timing. Use only if the bars are caused by panel aspect-fitting; it can overcorrect bars added inside OHU. **Reset touch to full HDMI signal** reverses the preset; measured two-target calibration is available. The calibration screen now has a blue edge frame/background so outside bars are easier to identify.

HLauncher's confirmed Simple Remote ContextButtonStatus mapping is ported: play/pause 0x01, next 0x08, previous 0x10, play 0x100, pause 0x200. Banks are little-endian after the transaction field, authenticated only, with down/up edges and no ACK. Down edges forward once through OHU's exported RemoteControlReceiver raw-key interface. A 180 ms duplicate bound matches HLauncher's ButtonGate. Unknown bits are logged and never guessed as call/voice commands. Turn off **Forward HondaLink iAP media buttons** if native AVRCP and iAP both deliver a press and cause double-skips.

Android remains responsible for AVRCP media and HFP voice/answer/hangup/dial. No replacement AVRCP/HFP service, accessibility key filter, call permission or competing MediaSession is installed. The companion does not claim to repair native HFP call handling. Dial/redial destinations are never invented. The iAP fallback is specifically for controls the radio sends over HondaLink, not an interception of phone Bluetooth controls.

## Hardware findings and remaining boundaries

The Pi builder forces `video=HDMI-A-1:720x480@60D`; the prior Civic test documents this as known-good. The 2026-11-10 radio audio audit records CTA LPCM support for two channels at 32/44.1/48 kHz, 16-bit. This differs from Android's reported 1600×900 DeX canvas. It does not by itself establish that the Kinhaly B0DKTBFX7Q adapter is faulty, or tell whether bars come from DeX, OHU or downstream scaling. There are no radio picture/aspect controls according to the owner. A photo of the output plus the new mode/audio diagnostics is needed to distinguish those cases. No hardware purchase is prescribed from the listing alone.

The companion cannot guarantee suppression of Samsung's compatibility warning or permanent removal of its caption bar from a separately installed app. OHU's immersive profile and Samsung's fullscreen request are the supported controls used here. Guaranteeing an app-owned borderless renderer and selecting its PCM output directly would require integrating/modifying the projection receiver; it is not accomplished by this companion APK.

Validation: two-contact replay and iAP media parsing/forwarding have automated coverage. The upstream 4.1.0-beta2 debug APK imported all 12 profile settings with zero skips in a disposable emulator after the test enabled its opt-in; before opt-in it correctly refused the request. Native HFP controls, actual HDMI sound, Samsung caption behavior and physical pinch-to-map zoom remain device tests. No live call was placed during testing.

## Build and verify

Requires a JDK, SDK Platform 36.1, Build Tools 36.1.0 and an existing Android debug keystore. Override defaults using `ANDROID_HOME`, `ANDROID_MIRROR_PLATFORM`, `ANDROID_MIRROR_BUILD_TOOLS` or `ANDROID_MIRROR_KEYSTORE`.

```sh
./build-apk.sh '/Volumes/Files/Honda Radio Research/output/HondaLink-Headunit-0.6.apk'
bash tests/run.sh
```

The replay tests cover iAP proof, HondaLink startup, fragmented touch/relaunch, authenticated iAP media masks/edges without invented ACKs, orphan/invalid touch rejection, staggered pinch contacts and independent finger releases, component detection, display-only routing, disconnect/resize rejection and calibrated coordinate mapping.

On a disposable emulator without real OHU installed:

```sh
bash tests/device/run.sh emulator-5580 '/Volumes/Files/Honda Radio Research/output/HondaLink-Headunit-0.6.apk'
```

Tests automatic startup, empty fullscreen launch bounds, the real applicationId/namespace split, self-mode no_ui, touch to OHU while another phone app is foreground, two simultaneous Android MotionEvent pointers, an OHU raw-key command, touch to a separate external test app and the display edge, profile values, native Presentation radio input and cleanup. Fixtures bypass Bluetooth and implement no Android Auto decoding. This does not establish Samsung/HDMI hardware or full AA compatibility. Display/accessibility settings are restored and fixtures removed on exit.

HLauncher and its HondaLink integration are based on reverse-engineering work by Evan Horsley (evy0311). See [NOTICE](../NOTICE) and [LICENSE](../LICENSE).
