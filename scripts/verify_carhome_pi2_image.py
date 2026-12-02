"""Verify installed CarHome image contents and record the exact build inputs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

# The verifier must leave the committed source snapshot intact.
sys.dont_write_bytecode = True
from prepare_btt_image import BOOT_ENV, BOOT_ENV_DROP_IN, BOOT_ENV_UNIT, BOOT_ENV_UNITS


def sha256(path):
    with path.open('rb') as data:
        return hashlib.file_digest(data, 'sha256').hexdigest()


def require(condition, error):
    if not condition:
        raise ValueError(error)


def verify(root, source, base_sha, country):
    root = root.resolve()
    require(root != Path('/') and root.is_mount() and (root / 'boot').is_mount(),
            'Expected a mounted offline BTT image')
    commit = os.environ.get('HLAUNCHER_BUILD_COMMIT', '')
    require(re.fullmatch('[0-9a-f]{40}', commit), 'Build from a committed source snapshot')
    app = root / 'opt/hlauncher'
    count = 0
    for installed in app.iterdir():
        original = source / installed.name
        if not original.exists():
            continue
        for path in original.rglob('*') if original.is_dir() else (original,):
            if path.is_file():
                target = app / path.relative_to(source)
                require(target.is_file() and sha256(target) == sha256(path),
                        f'Installed source mismatch: {path.relative_to(source)}')
                count += 1
    require((app / 'hlauncher/protocol/carhome_scan.py').is_file(), 'Missing CarHome source')
    require((root / 'etc/machine-id').read_bytes() == b'', 'Machine identity was initialized')
    root_entry = next(line for line in (root / 'etc/shadow').read_text().splitlines() if line.startswith('root:'))
    require(root_entry.split(':')[1] == '!', 'Factory root password was not cleared')
    for directory in ('var/lib/hlauncher', 'var/lib/bluetooth', 'etc/NetworkManager/system-connections'):
        path = root / directory
        require(not path.exists() or not any(path.iterdir()), f'Pre-existing state in {directory}')
    for pattern in ('etc/ssh/ssh_host_*', 'root/.ssh/authorized_keys*', 'home/*/.ssh/authorized_keys*',
                    'etc/shadow-', 'etc/hlauncher-ssh-autostart', 'etc/systemd/system/*.wants/ssh.*',
                    'etc/systemd/system/*diagnostic-access*', 'boot/HLAUNCHER-CRZ-*',
                    'boot/HLAUNCHER-SETUP.txt'):
        require(not any(root.glob(pattern)), f'Development access or prior state: {pattern}')
    ssh_gate = root / 'etc/systemd/system/ssh.service.d/90-hlauncher.conf'
    require('ConditionPathExists=/var/lib/hlauncher/ssh-enabled' in ssh_gate.read_text(),
            'Owner SSH opt-in gate missing')
    env = (root / 'etc/hlauncher.env').read_text().splitlines()
    require(not any(line.startswith('HLAUNCHER_CARHOME_CAN_SCAN=') for line in env),
            'Capability scanning must start disabled')
    boot_env = root / 'boot/hlauncher.env'
    require(boot_env.read_text(encoding='ascii') == BOOT_ENV, 'Expected a fresh boot settings template')
    for unit in BOOT_ENV_UNITS:
        drop_in = root / f'etc/systemd/system/{unit}.service.d' / BOOT_ENV_DROP_IN
        require(drop_in.read_text(encoding='ascii') == BOOT_ENV_UNIT, f'Missing boot settings for {unit}')
    boot = (root / 'boot/armbianEnv.txt').read_text()
    require('fdtfile=rockchip/rk3566-bigtreetech-cb2.dtb' in boot and
            'video=HDMI-A-1:720x480-16@60D' in boot, 'Unexpected BTT boot configuration')

    binaries = {}
    for relative in ('opt/hlauncher-deps/bin/hlauncher-android-auto',
                     'opt/hlauncher-deps/lib/libaasdk.so',
                     'opt/hlauncher-deps/bluealsa-buttons/bin/bluealsa', 'usr/bin/ffmpeg'):
        path = root / relative
        with path.open('rb') as binary:
            header = binary.read(20)
        require(header[:6] == b'\x7fELF\x02\x01' and header[18:20] == b'\xb7\0',
                f'Expected ARM64 ELF: {relative}')
        binaries[relative] = sha256(path)

    packages = subprocess.check_output(['chroot', str(root), 'dpkg-query', '-W',
                                        '-f=${binary:Package} ${Version}\n'], text=True).splitlines()
    manifest = dict(source_commit=commit, source_files_verified=count, vendor_base_sha256=base_sha,
                    board='btt-pi2', wifi_country=country, native_sha256=binaries,
                    boot_environment='/boot/hlauncher.env',
                    carhome_startup_profile=('all-ordinary-can' if 'HLAUNCHER_CARHOME_ALL_STARTUP=1' in env
                                             else 'standard-carhome'),
                    packages=sorted(packages), physical_board_verified=False)
    data = json.dumps(manifest, indent=2) + '\n'
    (root / 'etc/hlauncher-build.json').write_text(data)
    (root / 'boot/HLAUNCHER-BUILD.txt').write_text(data)
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('source', type=Path)
    parser.add_argument('base_sha')
    parser.add_argument('country')
    args = parser.parse_args()
    print(verify(args.root, args.source, args.base_sha, args.country), end='')
