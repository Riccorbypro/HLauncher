#!/usr/bin/env python3
"""Provision or package owner-signed local updates for an Armbian BTT Pi 2."""

import argparse
import ast
from contextlib import contextmanager
import ctypes
import fcntl
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from hlauncher import updater

PLATFORM = 'btt-pi2-arm64-bookworm-v1'
UNIT = 'hlauncher-updater.service'
RUNTIME = ('bin', 'lib', 'lib64', 'share', 'bluealsa-buttons')
LAYOUT = {'hlauncher': 'app', 'hlauncher-deps': 'runtime'}
TRUST = Path('etc/hlauncher-updater')
STORE = Path('persist/hlauncher')
BACKUP = Path('opt/.hlauncher-before-signed-updates')


def settings(root, contract):
    return dict(root=str(root / STORE), public_key=str(root / TRUST / 'release.pub'),
                platform=PLATFORM, system_contract=contract, local_only=True,
                release_units=False)


def metadata(version, contract, size=1, unpacked_size=1, checksum='0' * 64):
    updater.version(version)
    return dict(format=updater.FORMAT, updater=updater.FORMAT, state_schema=updater.SCHEMA,
                platform=PLATFORM, system_contract=contract, version=version,
                # The v1 updater requires this legacy manifest name. The .hlu
                # member itself is package.tar.xz and platform validation is separate.
                archive=f'HLauncher-{version}-pi4-arm64.tar.xz',
                size=size, unpacked_size=unpacked_size, sha256=checksum)


def installed_version(app):
    tree = ast.parse((app / 'hlauncher/__init__.py').read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == '__version__' for target in node.targets
        ):
            value = ast.literal_eval(node.value)
            updater.version(value)
            return value
    raise ValueError('The installed HLauncher version could not be read')


def write_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        pending = Path(output.name)
        try:
            output.write(data)
            output.flush()
            os.fchmod(output.fileno(), 0o644)
            os.fsync(output.fileno())
            os.replace(pending, path)
            updater.sync_dir(path.parent)
        finally:
            pending.unlink(missing_ok=True)


@contextmanager
def migration_lock(root):
    lock_path = root / 'run/lock/hlauncher-btt-migration.lock'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def validate_public_key(path):
    result = subprocess.run(['openssl', 'pkey', '-pubin', '-in', str(path), '-text', '-noout'],
                            check=True, capture_output=True, text=True, timeout=10)
    if 'ED25519 Public-Key' not in result.stdout:
        raise ValueError('Supply an Ed25519 public key')


def check_runtime(app, runtime):
    for path in (
        app / 'scripts/check.py', app / 'hlauncher/channel_updates.py',
        app / 'build/hlauncher-pw-input',
        app / 'plugins/carplay/runtime/usb/node_modules/usb/package.json',
        runtime / 'bin/hlauncher-android-auto', runtime / 'bluealsa-buttons/bin/bluealsa',
    ):
        if not path.is_file():
            raise ValueError(f'Missing built runtime component: {path}')


def preflight(root, config):
    if updater.read(root / 'etc/hlauncher-build.json').get('board') != 'btt-pi2':
        raise ValueError('Expected a BTT Pi 2 image with its build manifest')
    if 'VERSION_CODENAME=bookworm' not in (root / 'etc/os-release').read_text():
        raise ValueError('Expected the BTT Bookworm image')
    config_path = root / TRUST / 'config.json'
    current = updater.read(config_path)
    if os.path.lexists(config_path) and (config_path.is_symlink() or current != config):
        raise ValueError('An updater with different settings is already installed')
    if (root / 'var/lib/hlauncher/update-request.json').exists():
        raise ValueError('An application update is already queued')
    for name, target in LAYOUT.items():
        path = root / 'opt' / name
        slot = root / BACKUP / target
        expected = root / STORE / 'current' / target
        if path.is_symlink():
            if path.readlink() != expected or not path.is_dir() or not slot.is_dir() or slot.is_symlink():
                raise ValueError(f'Unexpected existing installation or migration backup: {path}')
        elif not path.is_dir() or path.is_mount() or (
            os.path.lexists(slot) and (not slot.is_symlink() or slot.readlink() != expected)
        ):
            raise ValueError(f'Unexpected existing installation or migration backup: {path}')
    check_runtime(root / 'opt/hlauncher', root / 'opt/hlauncher-deps')
    return current


def package_contract(key, manifest, signature):
    validate_public_key(key)
    updater.verify_signature(manifest, signature, key)
    item = updater.read(manifest)
    contract = item.get('system_contract', '')
    if not re.fullmatch('[0-9a-f]{64}', contract):
        raise ValueError('Invalid BTT updater contract')
    updater.validate_manifest(item, settings(Path('/'), contract))
    return contract


def exchange(left, right):
    """Atomically swap a live directory with a symlink on the same filesystem."""
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(-100, os.fsencode(left), -100, os.fsencode(right), 2):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), left)
    updater.sync_dir(left.parent)
    updater.sync_dir(right.parent)


def seed(root, config):
    store = root / STORE
    app = root / 'opt/hlauncher'
    runtime = root / 'opt/hlauncher-deps'
    version = installed_version(app)
    releases = store / 'releases'
    target = releases / version
    releases.mkdir(parents=True, exist_ok=True)
    info = metadata(version, config['system_contract']) | {'local_seed': True}
    if not target.exists():
        with tempfile.TemporaryDirectory(prefix='.seed-', dir=store) as work:
            staged = Path(work) / 'release'
            staged.mkdir()
            shutil.copytree(app, staged / 'app', symlinks=True,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.before-c73c25a'))
            (staged / 'runtime').mkdir()
            for name in RUNTIME:
                if (runtime / name).is_dir():
                    shutil.copytree(runtime / name, staged / 'runtime' / name, symlinks=True)
            shutil.copyfile(SOURCE / 'hlauncher/channel_updates.py', staged / 'app/hlauncher/channel_updates.py')
            check_runtime(staged / 'app', staged / 'runtime')
            updater.atomic(staged / 'release.json', info)
            os.sync()
            staged.rename(target)
            updater.sync_dir(releases)
    if updater.read(target / 'release.json') != info:
        raise ValueError('An unrelated versioned application is already staged')
    check_runtime(target / 'app', target / 'runtime')
    updater.switch(store, version)
    updater.atomic(store / 'installed.json', dict(current=version, previous=None))
    return version


def provision(root, key, contract, run=subprocess.run, *, check_only=False):
    validate_public_key(key)
    config = settings(root, contract)
    with migration_lock(root):
        existing = preflight(root, config)
        enrolled = root / TRUST / 'release.pub'
        if os.path.lexists(enrolled) and (enrolled.is_symlink() or enrolled.read_bytes() != key.read_bytes()):
            raise ValueError('A different owner signing key is already installed')
        if check_only:
            return
        if not existing:
            seed(root, config)
            backup = root / BACKUP
            backup.mkdir(mode=0o700, parents=True, exist_ok=True)
            for name, target in LAYOUT.items():
                live = root / 'opt' / name
                slot = backup / target
                if live.is_symlink():
                    continue
                if not os.path.lexists(slot):
                    slot.symlink_to(root / STORE / 'current' / target)
                exchange(live, slot)
            for name in ('updater.py', 'update_service.py'):
                write_file(root / 'usr/lib/hlauncher-updater' / name, (SOURCE / 'hlauncher' / name).read_bytes())
            write_file(root / 'etc/systemd/system' / UNIT, (SOURCE / 'packaging' / UNIT).read_bytes())
            write_file(enrolled, key.read_bytes())
            updater.atomic(root / TRUST / 'config.json', config)
        run(['systemctl', 'daemon-reload'], check=True, timeout=30)
        run(['systemctl', 'enable', '--now', UNIT], check=True, timeout=60)
        run(['systemctl', 'is-active', UNIT], check=True, timeout=15)


def package(app, runtime, version, key, output, commit):
    from scripts.package_release import archive_tree, check_bundled_plugins, contract, local_container, public_key

    check_runtime(app, runtime)
    check_bundled_plugins(app)
    system_contract = contract(SOURCE)
    if contract(app) != system_contract:
        raise ValueError('The built app does not match this updater system contract')
    if (app / 'hlauncher/channel_updates.py').read_bytes() != (SOURCE / 'hlauncher/channel_updates.py').read_bytes():
        raise ValueError('The built app needs the BTT local-update policy')
    if not re.fullmatch('[0-9a-f]{40}', commit):
        raise ValueError('Supply the full upstream source commit')
    output.mkdir(parents=True, exist_ok=False)
    pub = output / 'release.pub'
    public_key(key, pub)
    with tempfile.TemporaryDirectory(prefix='btt-package-', dir=output) as work:
        work = Path(work)
        staged_app = work / 'app'
        shutil.copytree(app, staged_app, symlinks=True)
        (staged_app / 'hlauncher/__init__.py').write_text(f'__version__ = {version!r}\n')
        updater.atomic(staged_app / 'build-info.json', dict(version=version, base_commit=commit, platform=PLATFORM))
        staged_runtime = work / 'runtime'
        staged_runtime.mkdir()
        for name in RUNTIME:
            if (runtime / name).is_dir():
                (staged_runtime / name).mkdir()
                shutil.copytree(runtime / name, staged_runtime / name, symlinks=True, dirs_exist_ok=True)
        archive = work / 'package.tar.xz'
        unpacked_size = archive_tree(archive, [('app', staged_app), ('runtime', staged_runtime)])
        info = metadata(version, system_contract, size=archive.stat().st_size,
                        unpacked_size=unpacked_size, checksum=updater.sha256(archive)) | {'base_commit': commit}
        updater.validate_manifest(info, settings(Path('/'), system_contract))
        manifest = output / 'hlauncher-release.json'
        signature = output / 'hlauncher-release.sig'
        updater.atomic(manifest, info)
        subprocess.run(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', str(key),
                        '-in', str(manifest), '-out', str(signature)], check=True, timeout=30)
        updater.verify_signature(manifest, signature, pub)
        bundle = local_container(output, version, archive)
    result = output / f'HLauncher-BTT-Pi2-{version}-local-update.hlu'
    bundle.rename(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    enroll = commands.add_parser('provision')
    enroll.add_argument('--public-key', required=True, type=Path)
    enroll.add_argument('--manifest', required=True, type=Path)
    enroll.add_argument('--signature', required=True, type=Path)
    enroll.add_argument('--check', action='store_true')
    build = commands.add_parser('package')
    for name in ('app', 'runtime', 'key', 'output'):
        build.add_argument('--' + name, required=True, type=Path)
    build.add_argument('--version', required=True)
    build.add_argument('--commit', required=True)
    args = parser.parse_args()
    if args.command == 'package':
        print(package(args.app, args.runtime, args.version, args.key, args.output, args.commit))
    else:
        if os.geteuid() != 0 or platform.machine() != 'aarch64':
            parser.error('Run with sudo on the ARM64 BTT Pi 2')
        contract = package_contract(args.public_key, args.manifest, args.signature)
        provision(Path('/'), args.public_key, contract, check_only=args.check)
        print('Migration preflight passed' if args.check else 'Owner-signed local updater is active')


if __name__ == '__main__':
    main()
