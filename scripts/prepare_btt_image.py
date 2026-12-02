#!/usr/bin/env python3
"""Configure a mounted, offline BTT image; no running services or physical disks."""
import argparse
from pathlib import Path
import re
import subprocess


BOOT_ENV = """# HLauncher overrides for this BTT Pi 2 image.
# Uncomment or add NAME=value settings, save as plain text, and reboot the Pi.
# Settings here take priority over /etc/hlauncher.env.
#
# HLAUNCHER_VGATE_AUTOCONNECT=1
# HLAUNCHER_CARHOME_ALL_STARTUP=0
# HLAUNCHER_CARHOME_CAN_SCAN=1
"""
BOOT_ENV_UNITS = (
    'hlauncher', 'hlauncher-connect', 'hlauncher-firstboot', 'hlauncher-pairing', 'hlauncher-recovery',
)
BOOT_ENV_DROP_IN = '25-btt-boot-env.conf'
BOOT_ENV_UNIT = '[Unit]\nAfter=boot.mount\n\n[Service]\nEnvironmentFile=-/boot/hlauncher.env\n'


def boot_environment(root: Path) -> None:
    """Expose optional settings on FAT while leaving Linux defaults in place."""
    settings = root / 'boot/hlauncher.env'
    if not settings.exists():
        settings.write_text(BOOT_ENV, encoding='ascii')
    for unit in BOOT_ENV_UNITS:
        directory = root / f'etc/systemd/system/{unit}.service.d'
        directory.mkdir(parents=True, exist_ok=True)
        (directory / BOOT_ENV_DROP_IN).write_text(BOOT_ENV_UNIT, encoding='ascii')


def boot_config(text: str) -> str:
    token = 'video=HDMI-A-1:720x480-16@60D'
    lines = text.splitlines()
    for key, addition in (('extraargs', token), ('overlays', 'hdmi')):
        matches = [i for i, line in enumerate(lines) if line.startswith(key + '=')]
        if len(matches) > 1:
            raise ValueError('Multiple active ' + key + ' lines')
        if not matches:
            lines.append(key + '=' + addition)
            continue
        at = matches[0]
        words = lines[at].split('=', 1)[1].split()
        if key == 'extraargs' and any(word.startswith('video=HDMI-A-1:') and word != token for word in words):
            raise ValueError('Conflicting HDMI boot mode; preserve and resolve it before building')
        if key == 'overlays' and any(word.startswith(('dsi', 'tft')) for word in words):
            raise ValueError('Conflicting display overlay')
        if addition not in words:
            lines[at] += ' ' + addition
    return '\n'.join(lines) + '\n'


def prepare(root: Path, country: str) -> None:
    root = root.resolve()
    if root == Path('/') or not root.is_mount() or not re.fullmatch('[A-Z]{2}', country):
        raise ValueError('Use an offline mounted root and two-letter country')
    if 'BOARD=bigtreetech-cb2' not in (root / 'etc/armbian-release').read_text():
        raise ValueError('Expected BTT shared Pi 2/CB2 image')
    boot = root / 'boot/armbianEnv.txt'
    boot.write_text(boot_config(boot.read_text()))
    (root / 'etc/hostname').write_text('hlauncher\n')
    hosts = root / 'etc/hosts'
    hosts.write_text(re.sub(r'(?m)^(127\.0\.1\.1\s+).*$', r'\1hlauncher', hosts.read_text()))
    (root / 'etc/machine-id').write_text('')
    (root / 'var/lib/systemd/random-seed').unlink(missing_ok=True)
    dbus_id = root / 'var/lib/dbus/machine-id'
    dbus_id.unlink(missing_ok=True)
    dbus_id.symlink_to('/etc/machine-id')
    for path in (root / 'etc/ssh').glob('ssh_host_*'):
        path.unlink()
    # Use upstream's managed first-boot account, not Armbian's interactive wizard.
    (root / 'root/.not_logged_in_yet').unlink(missing_ok=True)
    subprocess.run(['usermod', '--root', str(root), '--password', '!', 'root'], check=True)
    # usermod saves the previous factory credential in this backup.
    (root / 'etc/shadow-').unlink(missing_ok=True)
    (root / 'etc/hlauncher-ssh-managed').write_text('1\n')
    ssh = root / 'etc/ssh/sshd_config.d'
    ssh.mkdir(parents=True, exist_ok=True)
    (ssh / '00-hlauncher.conf').write_text('PermitRootLogin no\nAllowUsers hlauncher\n')
    ssh_unit = root / 'etc/systemd/system/ssh.service.d'
    ssh_unit.mkdir(parents=True, exist_ok=True)
    (ssh_unit / '90-hlauncher.conf').write_text(
        (root / 'opt/hlauncher/packaging/90-hlauncher-ssh.conf').read_text()
        .replace('/persist/state', '/var/lib/hlauncher'))
    (root / 'etc/hlauncher.env').write_text(
        'HLAUNCHER_RADIO_ADDRESS=00:00:00:00:00:00\nHLAUNCHER_LOG_DIR=/var/log/hlauncher\n'
        'HLAUNCHER_BOARD=btt-pi2\nHLAUNCHER_WIFI_COUNTRY=' + country + '\n')
    boot_environment(root)
    (root / 'etc/modprobe.d/hlauncher-country.conf').write_text('options cfg80211 ieee80211_regdom=' + country + '\n')
    dns = root / 'etc/NetworkManager/dnsmasq-shared.d'
    dns.mkdir(parents=True, exist_ok=True)
    (dns / '90-hlauncher.conf').write_bytes((root / 'opt/hlauncher/packaging/hlauncher-hotspot-dns.conf').read_bytes())
    unit = root / 'etc/systemd/system/hlauncher-btt-audio.service'
    unit.write_text('[Unit]\nDescription=Select the enumerated BTT HDMI PCM\nAfter=sound.target\n'
                    '[Service]\nType=oneshot\nRemainAfterExit=yes\nTimeoutStartSec=35\n'
                    'ExecStart=/usr/bin/python3 /opt/hlauncher/scripts/configure_btt_audio.py --wait-seconds 20\n')
    dropin = root / 'etc/systemd/system/hlauncher.service.d'
    dropin.mkdir(parents=True, exist_ok=True)
    (dropin / '20-btt-audio.conf').write_text('[Unit]\nWants=hlauncher-btt-audio.service\nAfter=hlauncher-btt-audio.service\n')
    for service in ('hlauncher', 'hlauncher-audio', 'hlauncher-connect', 'hlauncher-pairing',
                    'hlauncher-recovery', 'hlauncher-firstboot'):
        subprocess.run(['systemctl', '--root', str(root), 'enable', service + '.service'], check=True)
    # No /persist layout or Raspberry Pi initramfs: storage protection and signed
    # Pi 4 image updates remain unavailable rather than pretending compatibility.
    for service in ('hlauncher-grow.service', 'hlauncher-updater.service', 'ssh.service', 'ssh.socket'):
        subprocess.run(['systemctl', '--root', str(root), 'disable', service], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--country', required=True)
    args = parser.parse_args()
    prepare(args.root, args.country)
