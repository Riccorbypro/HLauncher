# BTT Pi 2 and CarHome test build

The two feature branches began at upstream `develop` commit
`c87cab18ff7bdea1a91e5ce74d336df8980ca5cf`. Read the
[BTT Pi 2 guide](btt-pi2.md) and [CarHome guide](carhome.md) for setup,
supported inputs and hardware checks.

## Rebuild

On Linux, check out the desired commit on `custom-carhome-pi2-build` and
obtain the checksum-verified BTT base from the board guide. Set
`HLAUNCHER_QEMU_AARCH64` on x86-64 and replace `ZA` with your country.

```bash
sudo env HLAUNCHER_QEMU_AARCH64=/path/to/qemu-aarch64-static HLAUNCHER_BUILD_JOBS=8 \
  bash scripts/build_carhome_pi2_image.sh /images/CB2_Debian12_minimal_kernel6.1_20250821.img \
  /images/HLauncher-carhome-btt-pi2.img ZA
```

The builder extracts the exact checked-out Git commit, then builds in a
private mount namespace from the pristine vendor image. It runs the
ARM64 runtime checks, the native Android Auto USB test and Python
fixtures, verifies both filesystems and the vendor bootloader region,
and emits the image and its SHA-256. The manifest inside the image
records the source commit, vendor input checksum and resolved package
versions. Debian package repositories and filesystem timestamps can
change the output bytes between builds.

This is a fresh-install test image. Follow the normal first-run setup.
Capability scanning, SSH access and Wi-Fi begin disabled. The
independent feature branches can each be reviewed against upstream
`develop`.

## Refresh after an upstream change

1. On the fork's `main` page, use **Sync fork** to refresh stable. Fetch
   both remotes in your checkout with `git fetch upstream` and
   `git fetch origin`, where `origin` is your fork.
2. Check out and fast-forward each feature branch from its fork
   counterpart. Merge the same `upstream/develop` into
   `btt-pi2-support` and `carhome-support`. Test and push each branch to
   `origin`. Make ongoing CR-Z changes on `carhome-support`.
3. Fast-forward your local `custom-carhome-pi2-build` from the fork.
   Merge both feature branches, rerun the host checks and build a fresh
   image. Push the combined branch to `origin` after validation.
