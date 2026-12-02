# HDMI Color Bars 0.3

Standalone diagnostic app, application ID `dev.hlauncher.hdmibars`. No permissions,
Bluetooth, audio, Android Auto, network access, or background service.

Uses the same external-display selection, Android Presentation window and TextureView
approach as Direct Lab. It draws an eight-color 720x480 pattern instead of decoding
Android Auto video. Requests an advertised 720x480 display mode. Android/Samsung
controls the final physical mode and logical canvas; no privileged override is applied.
Phone screen reports the dimensions; external screen contains only bars.

Stop Direct Lab first. Connect HDMI, select Samsung Screen mirroring, open HDMI Color
Bars. Leave it open for the test. Report whether bars appear and send the phone's
reported dimensions. Does not start the HondaLink handshake: use the radio's ordinary
HDMI source to test independently of that handshake.

Build: `./build-apk.sh /absolute/path/HDMI-Color-Bars.apk` (Android SDK 36.1, JDK).
GPL-3.0-only; see ../LICENSE and ../NOTICE. These are also included as APK assets.

## Diagnostic report (0.2)

Install as an update over 0.1. With HDMI connected and the radio showing black, tap
**Save diagnostic file** to save a text file using Android's document picker, or
**Share diagnostic file** to send it directly. Repeat on the working TV and send
both reports; device names/product identifiers/build fingerprint may appear.

Captures all public displays, complete Android display descriptions, supported/current
mode IDs, refresh and alternative refresh rates, logical/app density and dimensions,
rotation, flags/state, HDR and wide-color capabilities, product info when exposed,
window mode requests, surface lifecycle, frame post/update counts, color-bar texture
pixel samples, reconnect history, and caught app errors/uncaught exceptions.

Events persist across app restarts in private app files (two ~2 MiB segments). Export
includes current snapshot plus retained events. Rendering readback proves only local
texture contents. The app does not capture other apps, require storage permissions,
collect Bluetooth information, or upload anything automatically.

Unavailable to an ordinary app: radio rejection reason, raw EDID, measured HDMI wire
format/timings, pixel clock/sync polarity, actual wire color depth/encoding, HDCP status,
system display/driver logs and private Samsung display policy. For deeper investigation,
ADB `dumpsys display`, `dumpsys SurfaceFlinger`, and a system bug report may be needed.
This app does not silently request privileged permissions or claim to dump that data.

## Output-mode comparison (0.3)

Buttons request 1280x720, 640x480, or 720x480 (closest advertised refresh to 60 Hz),
or clear the preference with Auto. Only advertised resolutions can be selected.
Start with **Try 1280x720 at ~60 Hz** on the radio. Wait at least three seconds,
check the requested versus actual reported mode, and export the diagnostic file.
Then try 640x480 and compare. Samsung may ignore requests; the UI and report show
that explicitly. No unsupported 1080p/4K mode is forced onto the radio.

Mode changes retain the existing Presentation window to avoid mode-reset/recreate
loops. External display reconnects recreate it and reapply the selected resolution.
The pattern itself remains 720x480 and scales to the output canvas.
