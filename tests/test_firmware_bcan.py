"""Expanded test feed must preserve the native masks and unknown raw records."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from hlauncher.bootstrap import BootstrapLauncher
from hlauncher.config import Preferences
from hlauncher.event_log import EventLog
from hlauncher.protocol.firmware_bcan import FRAMES
from hlauncher.protocol.vehicle_can import subscription_payloads, subscription_rows, decode_records
from hlauncher.protocol.vehicle_signals import SUBSCRIPTIONS
from hlauncher.vehicle_protocol import VehicleTraffic
from hlauncher.ui.controls import Page
from hlauncher.ui.vehicle_data import firmware_frames
import test_vehicle_can as native
from test_vehicle_can import incoming, can_data


class FirmwareBCAN(unittest.TestCase):
    def test_complete_inventory_preserves_native_masks_and_one_second_interval(self):
        self.assertEqual(len(FRAMES), 58)
        self.assertEqual(sum(name == 'Unnamed' for _, _, name in FRAMES), 12)
        rows = subscription_rows('firmware', standard=True)
        self.assertEqual(len(rows), 97)
        self.assertEqual(rows[:54], SUBSCRIPTIONS)
        self.assertEqual(len({r['message_id'] for r in rows}), 97)
        self.assertTrue({mid for mid, _, _ in FRAMES}.issubset({r['message_id'] for r in rows}))
        normal, extra, diagnostic = subscription_payloads('firmware', standard=True)
        self.assertEqual(normal[:8], bytes.fromhex('0200000a01050036'))
        self.assertEqual(normal[8:], subscription_payloads('vehicle', standard=True)[0][8:])
        self.assertEqual(extra[:8], bytes.fromhex('0200000a0105002b'))
        self.assertEqual(diagnostic[6:], subscription_payloads('vehicle', standard=True)[1][6:])
        self.assertEqual([len(p) for p in (normal, extra, diagnostic)], [685, 610, 21])

    def test_expanded_feed_is_sent_once_and_never_changes_with_ui(self):
        helper = native.VehicleCAN()
        probe = helper.probe()
        probe.vehicle_scope = lambda: 'firmware'
        events, _ = helper.authenticate(probe)
        queued = [e for e in events if e['state'] == 'honda_can_subscription_queued']
        self.assertEqual((len(queued), len(queued[0]['can_ids'])), (3, 97))
        self.assertEqual((queued[0]['scope'], queued[0]['interval_seconds']), ('firmware', 1))
        probe.vehicle_scope = lambda: 'vehicle'
        self.assertEqual(probe.sync_vehicle_scope(refresh=1), ([], []))
        probe.feed(incoming(257, 0xc1, bytes.fromhex('0200c0')))
        key = probe.vehicle_subscription.keys[257]
        events, _ = probe.feed(incoming(257, 0xc1, can_data([(0x12f8eb50, b'\x01\x00')], key=key)))
        record = next(e for e in events if e['state'] == 'honda_can_data')['records'][0]
        self.assertEqual((record['name'], record['data'], record['signals']), ('ST_SW', '0100', {}))

    def test_unknown_values_stay_raw_and_cache_counts_changes(self):
        cache = VehicleTraffic()
        for at, data in ((10, b'\0'), (11, b'\1'), (12, b'\1')):
            records = decode_records(can_data([(0x0ef97b51, data)]))
            self.assertEqual((records[0]['name'], records[0]['can_class'], records[0]['signals']), ('Unnamed', 0, {}))
            cache.observe_can(dict(state='honda_can_data', session=1, monotonic=at, records=records))
        row, = cache.snapshot_can_records(20)
        self.assertEqual((row['data'], row['dlc'], row['samples'], row['changes'], row['stale']), ('01', 1, 3, 1, True))

    def test_test_branch_defaults_and_opt_out_survive_restart_before_ui(self):
        with tempfile.TemporaryDirectory() as folder:
            prefs = Preferences(Path(folder)/'settings.json')
            self.assertTrue(prefs.data['vehicle_firmware_probe'])
            bootstrap = BootstrapLauncher.__new__(BootstrapLauncher)
            bootstrap.ui = None
            bootstrap.vehicle_preferences = prefs
            self.assertEqual(bootstrap.vehicle_scope(), 'firmware')
            prefs.data['vehicle_firmware_probe'] = False
            prefs.save()
            bootstrap.vehicle_preferences = Preferences(prefs.path)
            self.assertEqual(bootstrap.vehicle_scope(), 'identity')

    def test_recording_starts_before_ui_even_without_debug_logging(self):
        with tempfile.TemporaryDirectory() as folder:
            prefs = Preferences(Path(folder)/'settings.json')
            prefs.save()
            recorder = SimpleNamespace(recording=False, start=Mock(), stop=Mock())
            log = EventLog(recorder, prefs, Path(folder)/'logs')
            try:
                recorder.start.assert_called_once()
                self.assertFalse(log.debug)
                prefs.data['vehicle_firmware_probe'] = False
                prefs.save()
                recorder.recording = True
                log.refresh(force=True)
                recorder.stop.assert_called_once()
            finally:
                log.close()

    def test_inventory_shows_never_received_rows_and_stale_raw_detail(self):
        ui = SimpleNamespace(prefs=SimpleNamespace(data={'vehicle_firmware_probe': True}),
                             vehicle_frame_id=None, list_offsets={}, press=None, pressed_box=None,
                             toggle_vehicle_firmware_probe=Mock(), vehicle_frame_select=Mock(), mode='protocol_tests')
        page = Page('Vehicle data', None, 'Red', (720, 480))
        snapshot = dict(vehicle_subscription=dict(scope='firmware', can_ids=[r['message_id'] for r in subscription_rows('firmware', standard=True)]),
                        vehicle_can_records=[])
        with patch('hlauncher.ui.vehicle_data.draw_rows') as draw:
            firmware_frames(ui, page, snapshot)
            rows = draw.call_args.args[2]
            self.assertEqual(len(rows), 97)
            self.assertEqual(sum('Unnamed' in row.title for row in rows), 12)
            self.assertTrue(all(row.value == 'Waiting' for row in rows))
        firmware_frames(ui, page, snapshot)  # Exercise the real themed row renderer too.
        ui.vehicle_frame_id = 0x12f8eb50
        snapshot['vehicle_can_records'] = [dict(can_id=0x12f8eb50, data_type=0, data='0100',dlc=2,
                                                samples=3, changes=1, age_seconds=8, stale=True)]
        with patch.object(page, 'text', wraps=page.text) as text:
            firmware_frames(ui, page, snapshot)
            labels = [str(c.args[1]) for c in text.call_args_list]
            self.assertIn('01 00', labels)
            self.assertTrue(any('Stale' in x and '3 RX / 1 changes' in x for x in labels))


if __name__ == '__main__':
    unittest.main()
