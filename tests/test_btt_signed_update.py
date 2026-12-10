"""In-place BTT migration and local upload using real files and signatures."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from hlauncher import channel_updates, update_service, updater
from scripts import btt_signed_update as btt
from scripts.package_release import contract


@unittest.skipUnless(shutil.which('openssl'), 'OpenSSL is required for signature tests')
class BttSignedUpdate(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.root = self.folder / 'pi'
        self.app = self.root / 'opt/hlauncher'
        self.runtime = self.root / 'opt/hlauncher-deps'
        self.state = self.root / 'var/lib/hlauncher'
        self.system_contract = contract(btt.SOURCE)
        self.systemctl = Mock()
        self.key = self.folder / 'owner.pem'
        self.public = self.folder / 'owner.pub'
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'Ed25519', '-out', str(self.key)], check=True)
        subprocess.run(['openssl', 'pkey', '-in', str(self.key), '-pubout', '-out', str(self.public)], check=True)
        self.write('etc/os-release', 'VERSION_CODENAME=bookworm')
        self.write('etc/hlauncher-build.json', '{"board":"btt-pi2"}')
        self.write('boot/hlauncher.env', 'HLAUNCHER_CARHOME_CAN_SCAN=1')
        self.write('var/lib/hlauncher/radio.json', 'radio identity')
        self.write('var/lib/hlauncher/carhome-can-scan.json', 'CAN history')
        self.write('var/lib/hlauncher/obd/vgate.json', 'Vgate selection')
        self.write('var/lib/bluetooth/adapter/radio/info', 'radio bond')
        self.write('var/lib/bluetooth/adapter/vgate/info', 'Vgate bond')
        self.write('etc/NetworkManager/system-connections/hotspot.nmconnection', 'hotspot settings')
        self.write('opt/hlauncher/hlauncher/__init__.py', '__version__ = "0.2.11"\n')
        self.write('opt/hlauncher/hlauncher/channel_updates.py', '# original channel module')
        self.write('opt/hlauncher/scripts/check.py', '# runtime check')
        self.write('opt/hlauncher/build/hlauncher-pw-input', '')
        self.write('opt/hlauncher/plugins/carplay/runtime/usb/node_modules/usb/package.json', '{}')
        self.write('opt/hlauncher-deps/bin/hlauncher-android-auto', '')
        self.write('opt/hlauncher-deps/bluealsa-buttons/bin/bluealsa', '')
        self.protected = {
            path: path.read_bytes() for folder in ('var/lib', 'boot', 'etc/NetworkManager')
            for path in (self.root / folder).rglob('*') if path.is_file()
        }

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def enroll(self):
        btt.provision(self.root, self.public, self.system_contract, self.systemctl)

    def make_package(self, key):
        build = self.folder / 'build'
        shutil.copytree(self.app, build)
        for pattern in ('packaging/hlauncher-updater.service', 'packaging/*.conf', 'scripts/install*.sh',
                        'scripts/configure_phone_identity.py', 'hlauncher/updater.py',
                        'hlauncher/update_service.py', 'scripts/trim_runtime.py'):
            for path in btt.SOURCE.glob(pattern):
                target = build / path.relative_to(btt.SOURCE)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        return btt.package(build, self.runtime, '0.2.1001', key, self.folder / 'output', 'a' * 40)

    def test_migration_resumes_after_one_path_switch(self):
        original_exchange = btt.exchange

        def interrupted(live, slot):
            if live.name == 'hlauncher-deps':
                raise OSError('simulated interruption')
            original_exchange(live, slot)

        with patch.object(btt, 'exchange', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'interruption'):
                self.enroll()
        self.assertTrue(self.app.is_symlink())
        self.assertTrue((self.runtime / 'bin/hlauncher-android-auto').is_file())
        self.assertFalse((self.root / btt.TRUST / 'config.json').exists())
        self.enroll()
        self.assertTrue(self.runtime.is_symlink())
        self.assertEqual(updater.Installer(btt.settings(self.root, self.system_contract)).current(), '0.2.11')
        self.assertEqual((self.root / btt.BACKUP / 'app/hlauncher/channel_updates.py').read_text(),
                         '# original channel module')
        self.assertEqual({path: path.read_bytes() for path in self.protected}, self.protected)
        self.enroll()

    def test_owner_signed_local_import_and_rollback_preserve_state(self):
        self.enroll()
        bundle = self.make_package(self.key)
        config = btt.settings(self.root, self.system_contract)
        self.assertEqual(btt.package_contract(self.public, bundle.parent / 'hlauncher-release.json',
                                              bundle.parent / 'hlauncher-release.sig'), self.system_contract)
        installer = updater.Installer(config, run=Mock(return_value=Mock(returncode=0)), health=Mock())
        service = update_service.Service(config, self.state, installer=installer)
        inbox = installer.root / 'inbox'
        inbox.mkdir()
        shutil.copyfile(bundle, inbox / 'local-update.hlu')
        service.import_local()
        self.assertEqual(installer.status(), {'current': '0.2.1001', 'previous': '0.2.11'})
        self.assertIn('0.2.1001', (self.app / 'hlauncher/__init__.py').read_text())
        installer.rollback()
        self.assertEqual(installer.status(), {'current': '0.2.11', 'previous': '0.2.1001'})
        self.assertEqual({path: path.read_bytes() for path in self.protected}, self.protected)

    def test_local_import_rejects_a_different_signing_key(self):
        self.enroll()
        other = self.folder / 'different.pem'
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'Ed25519', '-out', str(other)], check=True)
        bundle = self.make_package(other)
        config = btt.settings(self.root, self.system_contract)
        installer = updater.Installer(config, run=Mock(return_value=Mock(returncode=0)), health=Mock())
        service = update_service.Service(config, self.state, installer=installer)
        inbox = installer.root / 'inbox'
        inbox.mkdir()
        shutil.copyfile(bundle, inbox / 'local-update.hlu')
        with self.assertRaises(subprocess.CalledProcessError):
            service.import_local()
        self.assertEqual(installer.status(), {'current': '0.2.11', 'previous': None})

    def test_owner_local_only_mode_does_not_offer_online_or_unsigned_updates(self):
        self.enroll()
        config = btt.settings(self.root, self.system_contract)
        fetch = Mock(side_effect=AssertionError('The network should not be used'))
        service = channel_updates.ChannelService(config, self.state, fetch=fetch)
        service.check()
        status = updater.read(self.state / 'update-status.json')
        self.assertIn('Local update', status['message'])
        with self.assertRaisesRegex(ValueError, 'signed local updates only'):
            service.install_version('0.2.1001')
        fetch.assert_not_called()
