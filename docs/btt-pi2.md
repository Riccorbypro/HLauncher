# BTT Pi 2 setup and image build

BTT Pi 2 uses a Rockchip display controller and the BTT Pi 2/CB2 Debian 12
ARM64 image. The board port covers the RGB565 framebuffer, DRM range controls,
HDMI audio selection and first-run services.

## Build a test image

Download `CB2_Debian12_minimal_kernel6.1_20250821.img.xz` from
[BTT V3.0.2](https://github.com/bigtreetech/CB2/releases/tag/V3.0.2).
Decompress it and verify the `.img` SHA-256:

```text
5c6ed59db697e381c9d89a4639d567e929a4942849dbcce8b78bda617f9901fe
```

Build on ARM64 Linux or on x86-64 with a static `qemu-aarch64` and mounted
`binfmt_misc`. Install util-linux, e2fsprogs, dosfstools and Python 3 on the
build host. Use a new output filename in a directory with at least 8 GiB free.
Set `HLAUNCHER_QEMU_AARCH64` to the static interpreter on x86-64 and replace
`ZA` with your two-letter Wi-Fi country. Omit the variable on ARM64.

```bash
sudo env HLAUNCHER_QEMU_AARCH64=/path/to/qemu-aarch64-static HLAUNCHER_BUILD_JOBS=4 \
  unshare --mount --propagation private bash scripts/build_btt_image.sh \
  /images/CB2_Debian12_minimal_kernel6.1_20250821.img /images/HLauncher-btt-pi2.img ZA
```

The builder retains the vendor bootloader and shared `bigtreetech-cb2`
device tree, builds the native dependencies in the offline Bookworm root,
and runs fixture checks in ARM64 userspace. It verifies both filesystems and
writes the image and its SHA-256 file. A failed build retains the
`.incomplete` image for inspection. Use a fresh output name when retrying.

The BTT test image uses a writable root filesystem. Shut down before cutting
power. Raspberry Pi storage protection and signed Pi 4 image updates require
the Pi 4 image layout. Wi-Fi and SSH start off. See [onboarding](onboarding.md)
for pairing, recovery and explicit owner SSH activation.

## Edit settings from Windows

Open `hlauncher.env` on the card’s FAT boot volume. To enable automatic
Vgate connection on a CarHome build, remove the leading `#` from
`HLAUNCHER_VGATE_AUTOCONNECT=1`. Save the file as plain text under the
same name and reboot the Pi. The five HLauncher services that use the
environment read `/etc/hlauncher.env` first and `/boot/hlauncher.env`
second. A setting in the boot file takes precedence. Keep private
settings in the Linux file.

## Install on an existing BTT Bookworm system

Use the BTT minimal Bookworm ARM64 system. Keep the vendor device tree and
`hdmi` overlay. Append `video=HDMI-A-1:720x480-16@60D` to the existing
`extraargs` in `/boot/armbianEnv.txt`. The `-16` requests RGB565 at boot.
The 720×480 mode is the reference mode. Verify the radio's full visible picture.

```bash
sudo env HLAUNCHER_BOARD=btt-pi2 bash scripts/install.sh
sudo bash scripts/install_android_auto.sh
sudo python3 /opt/hlauncher/scripts/configure_btt_audio.py
```

The audio helper selects a single enumerated HDMI endpoint for the private
`hlauncher_hdmi` ALSA route. If the board reports multiple HDMI endpoints,
identify the correct card and device with `aplay -l`, then update the
private HDMI slave PCM in `/opt/hlauncher/config/alsa-hdmi.conf`. The source
installer leaves service activation to the steps in [onboarding](onboarding.md).
Set `HLAUNCHER_BOARD=btt-pi2` in `/etc/hlauncher.env` for board-specific Wi-Fi setup.

## Verify on hardware

- Check `/proc/cmdline`, `/proc/fb` and `fbset -s` for 16 bpp and RGB565
  (`rgba 5/11,6/5,5/0,0/0`). Check `HDMI-A-1` under `/sys/class/drm`
  and run `sudo python3 /opt/hlauncher/scripts/check.py --display` locally.
- Check `journalctl -u hlauncher-btt-audio` and test HDMI sound on the radio.
- Verify the visible picture and range preview, touch alignment, Bluetooth
  pairing and reconnect, and USB projection with the target radio while parked.

Host tests live in `tests/test_btt_audio.py`, `tests/test_btt_boot.py`,
`tests/test_hdmi_calibration.py` and `tests/test_hdmi_range.py`.
