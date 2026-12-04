"""Boot ordering, asynchronous reconnect policy and graphics isolation."""
import importlib.util
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('radio_reconnect',ROOT/'bluetooth/reconnect.py')
reconnect=importlib.util.module_from_spec(spec);spec.loader.exec_module(reconnect)


class Boot(unittest.TestCase):
    def test_default_hostname_survives_overlay_reinitialization_and_preserves_custom_name(self):
        from hlauncher.firstboot import default_hostname
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'etc').mkdir()
            hostname=root/'etc/hostname';hosts=root/'etc/hosts'
            hostname.write_text('raspberrypi\n')
            hosts.write_text('127.0.0.1 localhost\n127.0.1.1 raspberrypi\n::1 localhost\n')
            calls=[]
            def run(args,**kwargs):
                calls.append(args);hostname.write_text(args[-1]+'\n')
            default_hostname(root,run)
            self.assertEqual(hostname.read_text(),'hlauncher\n')
            self.assertIn('127.0.1.1 hlauncher',hosts.read_text())
            self.assertIn('127.0.0.1 localhost',hosts.read_text())
            default_hostname(root,run)
            self.assertEqual(len(calls),1)
            hostname.write_text('my-car\n')
            default_hostname(root,run)
            self.assertEqual(hostname.read_text(),'my-car\n')
            self.assertEqual(len(calls),1)

    def test_reconnect_attempts_immediately_when_profiles_arrive_and_bounds_retries(self):
        now=[0];p=reconnect.ReconnectPolicy(lambda:now[0]);device={'Paired':True}
        controller={'Powered':True,'UUIDs':[]}
        self.assertFalse(p.ready('radio',controller,device))
        controller['UUIDs']=list(reconnect.REQUIRED)
        self.assertTrue(p.ready('radio',controller,device))
        p.begin();self.assertFalse(p.ready('radio',controller,device))
        p.complete(False);now[0]=1.99;self.assertFalse(p.ready('radio',controller,device))
        now[0]=2;self.assertTrue(p.ready('radio',controller,device))
        for _ in range(10):p.begin();p.complete(False)
        self.assertEqual(p.backoff,30)
        self.assertFalse(p.ready('radio',controller,{'Paired':False}))
        device['Connected']=True;self.assertFalse(p.ready('radio',controller,device))
        device['Connected']=False;self.assertTrue(p.ready('radio',controller,device))
        p.begin();self.assertTrue(p.ready('new-radio',controller,device))

    def test_link_without_hondalink_gets_three_spaced_followup_attempts(self):
        now = [0]
        policy = reconnect.ReconnectPolicy(lambda: now[0])
        controller = {'Powered': True, 'UUIDs': reconnect.REQUIRED}
        device = {'Paired': True, 'Connected': True}
        self.assertFalse(policy.ready('radio', controller, device, False))
        for before, due in ((7.99, 8), (15.99, 16), (31.99, 32)):
            now[0] = before
            self.assertFalse(policy.ready('radio', controller, device, False))
            now[0] = due
            self.assertTrue(policy.ready('radio', controller, device, False))
            self.assertIsNone(policy.followup_profile(device))
            attempt = policy.begin()
            self.assertFalse(policy.ready('radio', controller, device, False))
            policy.complete(True, attempt)
        now[0] = 120
        self.assertFalse(policy.ready('radio', controller, device, False))
        device['Connected'] = False
        self.assertTrue(policy.ready('radio', controller, device, False))

    def test_first_partial_connection_retry_targets_the_advertised_hands_free_profile(self):
        now = [0]
        policy = reconnect.ReconnectPolicy(lambda: now[0])
        controller = {'Powered': True, 'UUIDs': reconnect.REQUIRED}
        handsfree = '0000111e-0000-1000-8000-00805f9b34fb'
        device = {'Paired': True, 'Connected': False, 'UUIDs': [handsfree.upper()]}
        self.assertTrue(policy.ready('radio', controller, device))
        self.assertIsNone(policy.followup_profile(device))
        policy.complete(True, policy.begin())

        device['Connected'] = True
        self.assertFalse(policy.ready('radio', controller, device, False))
        now[0] = 2.99
        self.assertFalse(policy.ready('radio', controller, device, False))
        now[0] = 3
        self.assertFalse(policy.ready('radio', controller, device, None))
        self.assertTrue(policy.ready('radio', controller, device, False))
        self.assertEqual(policy.followup_profile(device), handsfree)
        policy.complete(False, policy.begin())
        now[0] = 11
        self.assertTrue(policy.ready('radio', controller, device, False))
        self.assertIsNone(policy.followup_profile(device))

    def test_open_app_transport_skips_the_hands_free_retry(self):
        now = [0]
        policy = reconnect.ReconnectPolicy(lambda: now[0])
        controller = {'Powered': True, 'UUIDs': reconnect.REQUIRED}
        device = {'Paired': True, 'Connected': True,
                  'UUIDs': ['0000111e-0000-1000-8000-00805f9b34fb']}
        self.assertFalse(policy.ready('radio', controller, device, False))
        now[0] = 3
        self.assertFalse(policy.ready('radio', controller, device, True))
        now[0] = 10
        self.assertFalse(policy.ready('radio', controller, device, False))

    def test_open_hondalink_stops_retries_for_the_current_link(self):
        now = [0]
        policy = reconnect.ReconnectPolicy(lambda: now[0])
        controller = {'Powered': True, 'UUIDs': reconnect.REQUIRED}
        device = {'Paired': True, 'Connected': True}
        self.assertFalse(policy.ready('radio', controller, device, None))
        now[0] = 9
        self.assertFalse(policy.ready('radio', controller, device, None))
        self.assertFalse(policy.ready('radio', controller, device, True))
        now[0] = 30
        self.assertFalse(policy.ready('radio', controller, device, False))
        self.assertFalse(policy.ready('radio', controller, dict(device, Connected=False, Blocked=True)))
        self.assertTrue(policy.ready('radio', controller, dict(device, Connected=False)))

    def test_stale_or_malformed_hondalink_status_does_not_trigger_a_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'connection.json'
            self.assertIsNone(reconnect.hondalink_connected(path, 10))
            cases = (
                ('{"connected": false, "monotonic": 8}', False),
                ('{"connected": true, "monotonic": 9}', True),
                ('{"connected": false, "monotonic": 4}', None),
                ('{"connected": false, "monotonic": 11}', None),
                ('{"connected": "false", "monotonic": 9}', None),
                ('{"connected": false, "monotonic": "8"}', None),
                ('{', None),
            )
            for content, expected in cases:
                with self.subTest(content=content):
                    path.write_text(content)
                    self.assertIs(reconnect.hondalink_connected(path, 10), expected)

    def test_old_reply_cannot_complete_a_new_connection_attempt(self):
        policy = reconnect.ReconnectPolicy(lambda: 0)
        controller = {'Powered': True, 'UUIDs': reconnect.REQUIRED}
        device = {'Paired': True}
        self.assertTrue(policy.ready('radio-a', controller, device))
        previous = policy.begin()
        self.assertTrue(policy.ready('radio-b', controller, device))
        current = policy.begin()
        policy.complete(True, previous)
        self.assertIs(policy.attempt, current)


    def test_preferences_do_not_load_the_graphics_stack(self):
        result=subprocess.run([sys.executable,'-c',
            'from hlauncher.config import Preferences; import sys; '
            'assert not any(n=="PIL" or n.startswith("PIL.") or n=="numpy" for n in sys.modules)'],
            cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    @unittest.skipUnless(hasattr(socket,'AF_UNIX'),'Unix notification socket')
    def test_notify_marks_profile_readiness(self):
        from hlauncher.boot import notify_ready
        with tempfile.TemporaryDirectory() as d:
            path=str(Path(d)/'notify')
            with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as server:
                server.bind(path);server.settimeout(1)
                with patch.dict(os.environ,{'NOTIFY_SOCKET':path}):notify_ready()
                self.assertIn(b'READY=1',server.recv(1024))

    def test_display_preparation_does_not_block_bluetooth_thread(self):
        from hlauncher.bootstrap import BootstrapLauncher
        entered=threading.Event();release=threading.Event()
        launcher=BootstrapLauncher(lambda **kw:None,SimpleNamespace(close=lambda:None),state=SimpleNamespace())
        def show():entered.set();release.wait(2)
        with patch.object(launcher,'show_pairing',side_effect=show):
            launcher.prepare()
            try:
                self.assertTrue(entered.wait(1))
                self.assertTrue(launcher.preparing.is_alive())
                launcher.closing=True
            finally:release.set();launcher.close()

    def test_hondalink_certificate_reply_waits_for_background_result(self):
        from concurrent.futures import Future
        from hlauncher.protocol.session import StartProbe, packet

        complete = Future()
        executor = SimpleNamespace(submit=lambda operation: complete)
        parser = StartProbe(auth_executor=executor)
        parser.identification = True
        _, replies = parser.feed(packet(bytes.fromhex('0015800002000000') + b'fixture'))
        self.assertEqual(replies, [])
        self.assertEqual(parser.poll_auth(), ([], []))
        complete.set_result((bytes(20), 7, 1))
        events, replies = parser.poll_auth()
        self.assertEqual(events[0]['state'], 'iap_signature_challenge_sent')
        self.assertEqual(len(replies), 2)
        self.assertEqual(parser.poll_auth(), ([], []))

    def test_home_art_can_be_prepared_without_starting_the_launcher(self):
        from hlauncher.bootstrap import BootstrapLauncher
        from hlauncher.setup_state import SetupState
        from hlauncher.ui import home_art
        with tempfile.TemporaryDirectory() as d:
            state=SetupState(Path(d))
            launcher=BootstrapLauncher(lambda **kw:None,SimpleNamespace(close=lambda:None),state)
            from hlauncher.ui.home import tile_image
            tile_image.cache_clear()
            home_art.reflection.cache_clear()
            home_art.glyph.cache_clear()
            launcher.prewarm_home()
            self.assertIsNone(launcher.ui)
            self.assertGreater(home_art.glyph.cache_info().currsize,0)
            self.assertEqual(type(launcher.inputs).__name__,'QuietInputs')
            launcher.close()

    def test_maintenance_waits_for_profile_readiness_without_blocking_pairing(self):
        main=(ROOT/'packaging/hlauncher.service').read_text()
        pairing=(ROOT/'packaging/hlauncher-pairing.service').read_text()
        maintenance=(ROOT/'packaging/hlauncher-firstboot.service').read_text()
        self.assertIn('Type=notify',main)
        self.assertNotIn('ExecStartPre=',main)
        self.assertNotIn('hlauncher-firstboot.service',pairing)
        self.assertIn('After=local-fs.target hlauncher.service',maintenance)
        audio=(ROOT/'packaging/hlauncher-audio.service').read_text()
        self.assertIn('Type=dbus\nBusName=org.bluealsa',audio)
