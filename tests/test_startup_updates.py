"""Startup update lifecycle and live-plugin modal/parking integration."""
import json
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image
from hlauncher.config import Preferences
from hlauncher.display import encode
from hlauncher.startup_updates import StartupCheck, newer_offer
from hlauncher.ui.update_notification import NotificationDisplay
from tools.desktop_simulator.runtime import Simulator, Display


class StartupUpdates(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.prefs = Preferences(self.folder/'settings.json')
        self.prefs.accept_safety_notice()
        self.prefs.data['setup_complete'] = True
        self.ui = SimpleNamespace(prefs=self.prefs, started=True, header_wifi=('disconnected', 0))
        self.check = StartupCheck()

    def report(self, **changes):
        info = dict(phase='available', current='1.0.0', available='1.1.0',
                    available_channel='stable', checked_at=time.time())
        info.update(changes)
        (self.folder/'update-status.json').write_text(json.dumps(info))
        return info

    def run_check(self, request):
        with patch('hlauncher.update_client.request_channel', side_effect=request) as sender:
            self.ui.header_wifi = ('connected', 4)
            self.check.tick(self.ui, 10)
            self.check.worker.join(2)
            self.check.tick(self.ui, 11)
        return sender

    def test_waits_for_ready_and_wifi_then_checks_only_once(self):
        with patch('hlauncher.update_client.request_channel') as sender:
            self.check.tick(self.ui, 1)
            self.ui.header_wifi = ('connected', 4)
            self.ui.started = False
            self.check.tick(self.ui, 2)
            sender.assert_not_called()
        self.ui.started = True
        sender = self.run_check(lambda *_: self.report())
        sender.assert_called_once_with('check')
        self.assertEqual(self.check.pending, '1.1.0')
        self.check.pending = None
        for wifi in ('disconnected', 'connected', 'connected'):
            self.ui.header_wifi = (wifi, 0)
            self.check.tick(self.ui, 30)
        sender.assert_called_once()
        self.assertIsNone(self.check.pending)

    def test_check_is_nonblocking_and_old_offer_is_ignored(self):
        self.report(checked_at=0)
        release = threading.Event()
        self.addCleanup(release.set)
        with patch('hlauncher.update_client.request_channel', side_effect=lambda *_:release.wait(2)):
            self.ui.header_wifi = ('connected', 4)
            began = time.monotonic()
            self.check.tick(self.ui, 1)
            self.assertLess(time.monotonic()-began, .2)
            self.check.tick(self.ui, 2)
            self.assertIsNone(self.check.pending)
            release.set()
            self.check.worker.join(2)
            self.check.tick(self.ui, 3)
            self.assertIsNone(self.check.pending)
            self.check.tick(self.ui, 182)
            self.assertTrue(self.check.done)

    def test_failed_unavailable_and_no_update_are_silent(self):
        for outcome in ('error', 'unavailable', 'idle', 'exception'):
            with self.subTest(outcome=outcome):
                self.check = StartupCheck()
                def request(*_):
                    if outcome == 'exception':raise OSError('offline')
                    self.report(phase=outcome)
                self.run_check(request)
                self.assertIsNone(self.check.pending)
                self.check.tick(self.ui, 200)
                self.assertTrue(self.check.done)

    def test_channel_branch_source_and_newness_filtering(self):
        prefs = self.prefs.data
        info = self.report(available='10000.0.2', available_channel='development',
                           available_branch='feature/test', stable_available='1.1.0')
        self.assertEqual(newer_offer(info, prefs), '1.1.0')
        prefs['include_beta_updates'] = True
        self.assertEqual(newer_offer(info, prefs), '1.1.0')
        prefs['development_branch'] = 'feature/test'
        self.assertEqual(newer_offer(info, prefs), '10000.0.2')
        info['available_channel'] = 'source'
        self.assertEqual(newer_offer(info, prefs), '1.1.0')
        prefs['source_updates'] = True
        self.assertEqual(newer_offer(info, prefs), '10000.0.2')
        for candidate in ('1.0.0', '0.9.0', 'invalid', None):
            self.assertIsNone(newer_offer(dict(phase='available',current='1.0.0',available=candidate),prefs))

    def test_disable_persists_and_does_not_disable_manual_checks(self):
        sim = Simulator(self.folder/'sim')
        self.addCleanup(sim.close)
        ui = sim.ui
        ui.toggle_startup_updates()
        self.assertFalse(Preferences(ui.prefs.path).data['startup_update_checks'])
        ui.started = True
        with patch('hlauncher.update_client.request_channel') as sender:
            ui.startup_check.tick(ui, 1)
            sender.assert_not_called()
        ui.updates_page()
        ui.update_request('check')
        self.assertTrue(any(e.get('operation') == 'check' for e in sim.events))
        self.assertEqual(ui.mode, 'updates')

    def test_cached_modal_tracks_live_video_and_restores_latest_clean_frame(self):
        display = Display()
        fb = NotificationDisplay(display)
        first = encode(Image.new('RGB', (720,480), '#003000'))
        second = encode(Image.new('RGB', (720,480), '#300000'))
        fb.blit(first)
        fb.notification('1.1.0')
        fb.blit(second)
        self.assertEqual(display.last.getpixel((0,0)), (49,0,0))
        self.assertNotEqual(display.last.getpixel((100,160)), (49,0,0))
        fb.notification()
        self.assertEqual(display.last.tobytes(), Image.frombytes('RGB',(720,480),second,'raw','BGR;16').tobytes())


class NotificationIntegration(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sim = Simulator(self.folder)
        self.addCleanup(self.sim.close)
        self.ui = self.sim.ui
        self.sim.set_state(dict(phone='carplay'))
        self.ui.projection_page()
        self.sim.tick()
        self.assertEqual(self.ui.mode, 'plugin')
        self.worker = self.ui.host.workers['carplay']

    def show(self):
        self.ui.update_notification = '0.2.13'
        self.ui.refresh_update_notification()

    def tap(self, x, y):
        self.sim.touch('down', x, y)
        self.sim.touch('up', x, y)

    def test_real_startup_delays_until_touch_finishes_and_never_repeats(self):
        def report(*_):
            (self.folder/'update-status.json').write_text(json.dumps(dict(
                phase='available', current='0.2.12', available='0.2.13',
                available_channel='stable', checked_at=time.time())))
        self.ui.started = True
        self.ui.touch_active = True
        with patch('hlauncher.update_client.request_channel', side_effect=report) as sender:
            self.sim.tick()
            self.ui.startup_check.worker.join(2)
            self.sim.tick()
            self.assertIsNone(self.ui.update_notification)
            self.ui.touch_active = False
            self.sim.tick()
            self.assertEqual(self.ui.update_notification, '0.2.13')
            self.tap(210, 300)
            self.sim.set_state(dict(wifi=False))
            self.sim.set_state(dict(wifi=True))
            self.ui.session_changed(connected=False)
            self.ui.session_changed(connected=True)
            self.sim.tick()
            sender.assert_called_once_with('check')
            self.assertIsNone(self.ui.update_notification)
        self.assertIs(self.ui.host.workers['carplay'], self.worker)

    def test_later_preserves_worker_and_consumes_all_plugin_touches(self):
        self.show()
        with patch.object(self.ui.host, 'touch') as touch, patch.object(self.ui.host, 'deactivate') as deactivate:
            self.tap(40, 80)
            self.assertTrue(self.ui.update_notification)
            self.worker.dirty = True
            self.sim.tick()
            self.tap(210, 300)
            self.assertIsNone(self.ui.update_notification)
            touch.assert_not_called()
            deactivate.assert_not_called()
        self.assertIs(self.ui.host.workers['carplay'], self.worker)
        self.assertEqual(self.ui.mode, 'plugin')
        self.assertEqual(self.ui.host.active, 'carplay')

    def test_recovery_contains_only_recovery_actions(self):
        self.sim.set_update('available')
        self.ui.updates_page()
        self.tap(520, 420)
        self.assertEqual(self.ui.mode, 'update_options')
        # Back, restore previous version, and local update file; no repeated
        # check or release-notes actions from the normal review flow.
        self.assertEqual(len(self.ui.actions), 3)
        self.assertIn(self.ui.recovery_page, [action for _, action in self.ui.actions])
        self.assertNotIn(self.ui.release_notes_page, [action for _, action in self.ui.actions])

    def test_update_settings_navigation_toggle_and_parking_gate(self):
        self.ui.updates_page()
        self.tap(180, 420)
        self.assertEqual(self.ui.mode, 'update_settings')
        self.tap(180, 156)
        self.assertFalse(Preferences(self.ui.prefs.path).data['startup_update_checks'])
        self.sim.set_state(dict(brake=False, speed=10))
        self.assertTrue(self.ui.parked_screen_locked)
        self.tap(180, 220)
        self.assertFalse(self.ui.prefs.data['include_beta_updates'])

    def test_update_reviews_without_install_and_preserves_confirmation(self):
        self.sim.set_update('available')
        self.show()
        with patch.object(self.ui, 'update_request') as request:
            self.tap(500, 300)
            self.assertEqual(self.ui.mode, 'updates')
            self.assertIsNone(self.ui.update_notification)
            request.assert_not_called()
            self.ui.install_update()
            self.assertEqual(self.ui.mode, 'update_confirm')
            request.assert_not_called()

    def test_parking_gate_disables_update_but_later_always_works(self):
        self.show()
        self.sim.set_state(dict(brake=False, speed=10))
        self.assertFalse(self.ui.notification_update_allowed)
        with patch.object(self.ui, 'updates_page') as navigate, patch.object(self.ui, 'update_request') as request:
            self.tap(500, 300)
            self.assertTrue(self.ui.update_notification)
            self.ui.dismiss_update_notification(review=True)
            self.assertTrue(self.ui.update_notification)
            navigate.assert_not_called()
            request.assert_not_called()
            self.tap(210, 300)
        self.assertIsNone(self.ui.update_notification)
        self.assertIs(self.ui.host.workers['carplay'], self.worker)
        self.assertEqual(self.ui.mode, 'plugin')

    def test_parking_changes_between_press_and_release_and_reenables_when_parked(self):
        self.show()
        self.sim.touch('down', 500, 300)
        self.sim.set_state(dict(brake=False, speed=10))
        self.sim.touch('up', 500, 300)
        self.assertTrue(self.ui.update_notification)
        self.sim.set_state(dict(brake=True, speed=0))
        self.assertTrue(self.ui.notification_update_allowed)
        self.tap(500, 300)
        self.assertEqual(self.ui.mode, 'updates')
        self.sim.set_state(dict(brake=False, speed=10))
        self.assertTrue(self.ui.parked_screen_locked)
