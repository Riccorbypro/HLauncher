# Owner-signed BTT Pi 2 updates

An existing BTT Bookworm installation can be enrolled over owner SSH. The
bootstrap installs the stable updater, a public key, and an initial application
version on the existing writable filesystem. It keeps a copy of the original
application and native runtime and leaves the boot partition, Wi-Fi profiles,
Bluetooth bonds, HLauncher settings, and CAN history in place.

The owner holds the Ed25519 private key on the build machine. Back it up
privately. The bootstrap includes the public key and signed release metadata.
The BTT updater verifies the package signature, platform, system contract, and
payload digest. It uses the local file upload and keeps the previous application
version available for restore.

## Install the first signed update

1. On the radio, enable **SSH access** and start **Setup hotspot** under
   **Settings → System → Wi-Fi**. Join that hotspot from your computer.
2. Open PowerShell in the extracted kit. Run
   `.\Install-BttUpdater.ps1 -CheckOnly` for a preflight, then run
   `.\Install-BttUpdater.ps1` to enrol the Pi. The SSH and sudo prompts use
   the Pi's owner account.
3. Open [the hotspot setup page](http://192.168.4.1/). Under **Local update**,
   select the signed BTT .hlu and confirm. Keep the Pi powered while it
   verifies the package and restarts HLauncher. If the hotspot disconnects
   during restart, rejoin it before checking the result.
4. Verify the installed version under **Settings → System → Software updates**.
   **Recovery → Restore and restart** restores the previous application.
   You can turn SSH off again after enrolment. Future signed packages only
   need the browser upload.

## Build another local update

On the build machine, stage the built app and runtime directories from a
clean BTT image that matches the enrolled system contract. The runtime contains
the installed bin, lib, lib64, share, and bluealsa-buttons directories that
exist in that build. Keep owner data outside the staging directories.
Use a version higher than the last installed version. This command writes to a
new output directory.

```bash
python3 scripts/btt_signed_update.py package \
  --app /build/btt/app --runtime /build/btt/runtime \
  --key "$HOME/.local/share/hlauncher-signing/btt-pi2-ed25519.pem" \
  --commit FULL_SOURCE_COMMIT --version 0.2.1002 --output /build/btt-update-0.2.1002
```

The resulting HLauncher-BTT-Pi2 local update can be carried to the car offline.
A change to the stable updater, provisioned system services, or base OS
requires a separate system migration or image. This bootstrap uses
/persist/hlauncher on the BTT image's existing writable root filesystem.
