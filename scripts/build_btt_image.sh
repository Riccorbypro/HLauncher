#!/bin/bash
# Build an unsigned BTT Pi 2 test image from the official, pristine vendor image.
set -euo pipefail
[[ $# == 3 && $EUID == 0 && $(uname -s) == Linux ]] || {
  echo 'Usage: sudo bash scripts/build_btt_image.sh BASE.img NEW_OUTPUT.img COUNTRY'; exit 2;
}
base=$(realpath "$1")
output=$(realpath -ms "$2")
country=$3
pending="$output.incomplete"
base_sha=5c6ed59db697e381c9d89a4639d567e929a4942849dbcce8b78bda617f9901fe
for target in "$output" "$pending" "$output.sha256"; do
  [[ ! -e $target && ! -L $target ]] || { echo "Output already exists: $target"; exit 1; }
done
[[ -f $base && $country =~ ^[A-Z]{2}$ ]]
printf '%s  %s\n' "$base_sha" "$base" | sha256sum -c
source_root=$(cd -- "$(dirname -- "$0")/.." && pwd)
for tool in losetup sfdisk e2fsck resize2fs fsck.fat mount chroot python3 systemctl tar cmp sha256sum; do command -v "$tool" >/dev/null; done
work=$(mktemp -d /opt/hlauncher-btt-build.XXXXXX)
loop=''
registered=false
mkdir "$work/root"
mkdir -p "$work/root/boot"
cleanup() {
  for path in dev/pts dev proc sys run boot ''; do
    if mountpoint -q "$work/root/$path"; then umount "$work/root/$path" || return 1; fi
  done
  if [[ -n $loop ]]; then losetup -d "$loop"; loop=''; fi
  if $registered; then
    echo -1 > /proc/sys/fs/binfmt_misc/hlauncher-aarch64
    registered=false
  fi
}
trap cleanup EXIT
if [[ $(uname -m) != aarch64 ]]; then
  [[ -x ${HLAUNCHER_QEMU_AARCH64:-} && -w /proc/sys/fs/binfmt_misc/register &&
     ! -e /proc/sys/fs/binfmt_misc/hlauncher-aarch64 ]] || {
    echo 'Use ARM64 Linux, or set HLAUNCHER_QEMU_AARCH64 to a static QEMU interpreter.'; exit 1;
  }
  python3 - "$HLAUNCHER_QEMU_AARCH64" <<'PY'
from pathlib import Path
import sys
magic = r'\x7f\x45\x4c\x46\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xb7\x00'
mask = r'\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\xff\xff\xfe\xff\xff\xff'
Path('/proc/sys/fs/binfmt_misc/register').write_text(
    ':hlauncher-aarch64:M::' + magic + ':' + mask + ':' + str(Path(sys.argv[1]).resolve()) + ':F\n')
PY
  registered=true
fi
(set -o noclobber; : > "$pending")
cp --reflink=auto -- "$base" "$pending"
# Preserve the vendor bootloader region and boot partition. The published base
# is one sector shorter than its final partition; extending this COPY also fixes
# that geometry without changing the checksum-verified original.
truncate -s 8G "$pending"
python3 - "$pending" <<'PY'
import json
from pathlib import Path
import subprocess
import sys
path = Path(sys.argv[1])
table = json.loads(subprocess.check_output(['sfdisk', '--json', str(path)]))['partitiontable']
parts = table['partitions']
if table['label'] != 'dos' or len(parts) != 2 or parts[1]['type'] != '83':
    raise SystemExit('Expected the BTT boot + ext4 root image')
subprocess.run(['sfdisk', '--no-reread', '--no-tell-kernel', '-N', '2', str(path)],
               input=f"start={parts[1]['start']}, size={path.stat().st_size // 512 - parts[1]['start']}\n",
               text=True, check=True)
PY
loop=$(losetup --find --show --partscan "$pending")
echo "Offline build root: $work/root; loop image: $loop"
fsck.fat -a "${loop}p1" || [[ $? == 1 ]]
fsck.fat -n "${loop}p1"
e2fsck -pf "${loop}p2" || [[ $? == 1 ]]
resize2fs "${loop}p2"
mount "${loop}p2" "$work/root"
python3 "$source_root/scripts/check_base_image.py" "$work/root"
mount "${loop}p1" "$work/root/boot"
mount -t tmpfs tmpfs "$work/root/dev"
for spec in 'null 1 3' 'zero 1 5' 'random 1 8' 'urandom 1 9' 'tty 5 0'; do
  read -r name major minor <<< "$spec"
  mknod -m 666 "$work/root/dev/$name" c "$major" "$minor"
done
mkdir -p "$work/root/dev/pts" "$work/root/dev/shm"
ln -s /proc/self/fd "$work/root/dev/fd"
mount -t devpts devpts "$work/root/dev/pts"
mount -t proc proc "$work/root/proc"
mount -t tmpfs tmpfs "$work/root/run"
mount --bind /sys "$work/root/sys"
mount -o remount,bind,ro "$work/root/sys"
# Never bind the host's /run or block devices into this chroot.
policy="$work/root/usr/sbin/policy-rc.d"
if [[ -e $policy ]]; then cp -a "$policy" "$work/policy-rc.d"; fi
printf '#!/bin/sh\nexit 101\n' > "$policy"; chmod 755 "$policy"
cp -a "$work/root/etc/resolv.conf" "$work/resolv.conf"
rm -f "$work/root/etc/resolv.conf"
cp -L /etc/resolv.conf "$work/root/etc/resolv.conf"
mkdir -p "$work/root/tmp/hlauncher-source"
tar -C "$source_root" --mode='u+rw,go-w' --exclude=node_modules --exclude=__pycache__ --exclude=.dependency-cache \
  -cf - hlauncher sdk plugins examples bluetooth scripts packaging config docs tests third_party native firmware \
  LICENSE NOTICE README.md THIRD_PARTY_NOTICES.md hlauncher.env.example | tar -C "$work/root/tmp/hlauncher-source" -xf -
chroot "$work/root" /usr/bin/env DEBIAN_FRONTEND=noninteractive SYSTEMD_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 \
  HLAUNCHER_BOARD=btt-pi2 HLAUNCHER_BUILD_JOBS="${HLAUNCHER_BUILD_JOBS:-2}" /bin/bash /tmp/hlauncher-source/scripts/install.sh
chroot "$work/root" /usr/bin/env DEBIAN_FRONTEND=noninteractive SYSTEMD_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 \
  HLAUNCHER_BUILD_JOBS="${HLAUNCHER_BUILD_JOBS:-2}" HLAUNCHER_ANDROID_AUTO_TESTS="${HLAUNCHER_ANDROID_AUTO_TESTS:-OFF}" \
  /bin/bash /tmp/hlauncher-source/scripts/install_android_auto.sh
chroot "$work/root" /usr/bin/env DEBIAN_FRONTEND=noninteractive SYSTEMD_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 \
  /usr/bin/apt-get install -y --no-install-recommends ffmpeg dnsmasq-base
chroot "$work/root" update-alternatives --set regulatory.db /lib/firmware/regulatory.db-upstream
chroot "$work/root" /usr/sbin/dnsmasq --test
chroot "$work/root" /usr/bin/env PYTHONDONTWRITEBYTECODE=1 \
  /usr/bin/python3 /opt/hlauncher/scripts/check_picture.py
chroot "$work/root" /usr/bin/env PYTHONDONTWRITEBYTECODE=1 \
  HLAUNCHER_RUNTIME_DIR=/run/hlauncher-test /bin/bash -ec '
    cd /opt/hlauncher
    python3 scripts/fetch_dependencies.py --check
    python3 -m unittest discover -s tests -p "test_btt*.py" -v
    python3 -m unittest discover -s tests -p "test_hdmi*.py"
    if [[ -f tests/test_carhome.py ]]; then
      python3 -m unittest discover -s tests -p "test_carhome.py" -v
    fi
    python3 -m unittest discover -s tests -p "test_boot.py"
  '
python3 "$source_root/scripts/prepare_btt_image.py" --root "$work/root" --country "$country"
chown -R 0:0 "$work/root/opt/hlauncher" "$work/root/opt/hlauncher-deps"
chmod -R go-w "$work/root/opt/hlauncher" "$work/root/opt/hlauncher-deps"
chroot "$work/root" apt-get clean
rm -rf "$work/root/tmp/hlauncher-source"
rm -f "$work/root/etc/resolv.conf"
cp -a "$work/resolv.conf" "$work/root/etc/resolv.conf"
if [[ -e $work/policy-rc.d ]]; then cp -a "$work/policy-rc.d" "$policy"; else rm "$policy"; fi
python3 "$source_root/scripts/verify_carhome_pi2_image.py" "$work/root" "$source_root" "$base_sha" "$country"
sync
umount "$work/root/boot"
for path in dev/pts dev proc sys run ''; do umount "$work/root/$path"; done
e2fsck -fn "${loop}p2"
fsck.fat -n "${loop}p1"
cmp --bytes=$((16777216 - 512)) "$base" "$pending" 512 512
cleanup
trap - EXIT
mv --no-clobber -- "$pending" "$output"
[[ ! -e $pending ]]
(cd "$(dirname "$output")"; sha256sum "$(basename "$output")" > "$(basename "$output").sha256")
echo "Built unsigned BTT test image: $output. Physical boot and radio checks remain pending."
