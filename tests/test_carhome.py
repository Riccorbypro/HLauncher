"""Synthetic CarHome handshake and receive-only subscription checks."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from hlauncher.protocol import session
from hlauncher.protocol.carhome_scan import BootScan
from hlauncher.protocol.vehicle_can import (
    CARHOME, CARHOME_CAN_PROBE_SOURCES, GENERAL, HONDALINK, ILLUMINATION_ID, VehicleSubscription,
)
from hlauncher.protocol_diagnostics import ProtocolDiagnostics
from hlauncher.setup_state import SetupState
from hlauncher.vehicle_protocol import VehicleTraffic
from test_vehicle_can import can_data, incoming


class CarHomeSession(unittest.TestCase):
    def launch(self, app_id):
        launches = []
        probe = session.StartProbe(launch_app=lambda name: launches.append(name) or True,
                                   vehicle_scope=lambda: 'driving')
        probe.authenticated = probe.startup_ready = True
        probe.tokens = [b'\0\4' + bytes((index,)) + name.encode() + b'\0'
                        for index, name in enumerate((CARHOME, HONDALINK), 1)]
        events, _ = probe.feed(session.packet(b'\0\x64\0\x01\0\x02\0' + app_id.encode() + b'\0'))
        self.assertEqual(launches, ['com.honda.hondalink.launcher'])
        self.assertEqual(probe.active_app, app_id)
        return probe, events

    @staticmethod
    def ack(probe, transaction, command):
        return probe.feed(session.packet(b'\0\x41' + transaction.to_bytes(2, 'big') + bytes((0, command))))

    def find(self, events, name):
        return next(event for event in events if event['state'] == name)

    def bootstrap(self, app_id):
        probe, events = self.launch(app_id)
        opened = self.find(events, 'iap_data_session_open_requested')
        self.assertEqual(opened['protocol'], HONDALINK)
        self.ack(probe, opened['transaction'], 0x3f)
        events, _ = probe.feed(incoming(opened['session'], 1, b'\0\x10\0\1\0\0'))
        mark = self.find(events, 'honda_session_start_notification_sent')
        events, _ = self.ack(probe, mark['transaction'], 0x43)
        return probe, opened['session'], events

    def test_pioneer_bootstraps_then_accepts_touch_and_brake_on_carhome(self):
        probe, bootstrap, events = self.bootstrap(session.CRZ_LAUNCHER)
        opened = self.find(events, 'iap_data_session_open_requested')
        self.assertEqual(opened['protocol'], CARHOME)
        sid = opened['session']
        events, _ = self.ack(probe, opened['transaction'], 0x3f)
        self.assertEqual(self.find(events, 'iap_carhome_auth_begin_sent')['session'], sid)

        events, _ = probe.feed(incoming(sid, 0x43, bytes(4)))
        self.assertFalse(any(e['state'] == 'honda_touch_candidate' for e in events))
        events, _ = probe.feed(incoming(sid, 1, b'\0\x10\0\1\0\0'))
        mark = self.find(events, 'iap_carhome_session_start_notification_sent')
        events, _ = self.ack(probe, mark['transaction'], 0x43)
        identifier = self.find(events, 'general_app_identifier_notification_sent')
        self.assertEqual(bytes.fromhex(identifier['payload']), b'\1' + session.CRZ_LAUNCHER.encode() + b'\0')

        finish = b'\x01\x01AQIDBAUG\x08EN'
        for channel in (sid, bootstrap):
            events, _ = probe.feed(incoming(channel, 0xB1, finish))
            self.assertFalse(any(e['state'] == 'honda_authentication_result_received' for e in events))
        with patch.object(session, 'pi_honda_device_info', return_value=b'\x02\x03\x04\x05\x06\x07'):
            probe.feed(incoming(sid, 0xB1, b'\0'))
        events, _ = probe.feed(incoming(sid, 0xB1, finish))
        request = self.find(events, 'honda_can_subscription_queued')
        self.assertEqual((request['session'], request['settings_count'], request['parts']), (sid, 1, 1))
        self.assertIn(ILLUMINATION_ID, request['can_ids'])
        self.assertEqual(set(probe.vehicle_subscription.keys), {sid})
        events, _ = probe.feed(incoming(sid, 0x43, bytes(4)))
        self.assertEqual(self.find(events, 'honda_touch_candidate')['session'], sid)
        events, _ = probe.feed(incoming(sid, 0x61, b'\x10\x10' + bytes(5)))
        status = VehicleTraffic().observe(self.find(events, 'honda_frame'))
        self.assertIs(self.find(status, 'honda_radio_status')['parking_brake_engaged'], True)

        probe.feed(incoming(sid, 0xB3, b'\0'))
        self.assertFalse(probe.vehicle_subscription.keys)
        events = []
        probe.start_app_sessions(events, [])
        self.assertEqual(self.find(events, 'iap_carhome_auth_begin_sent')['session'], sid)
        probe.close_session(sid)
        self.assertIsNone(probe.carhome_honda_session)

    def test_civic_launch_never_opens_carhome_even_if_advertised(self):
        probe, _, events = self.bootstrap('com.honda.hondalink.launcher')
        self.assertFalse(any(e['state'] == 'iap_data_session_open_requested' for e in events))
        self.assertIsNone(probe.carhome_honda_session)

    def test_honda_hft_admission_still_requires_enrollment_and_verification(self):
        with tempfile.TemporaryDirectory() as folder:
            now = [0]
            state = SetupState(Path(folder), clock=lambda: now[0])
            radio = '02:00:00:00:00:01'
            properties = dict(Alias='Honda HFT', UUIDs=[])
            self.assertTrue(state.admit(radio, properties))
            self.assertIsNone(state.peer)
            self.assertFalse(state.admit('02:00:00:00:00:02', properties))
            now[0] = 301
            self.assertFalse(state.admit(radio, properties))


class CarHomeCAN(unittest.TestCase):
    @staticmethod
    def request(feed, protocol, scope='vehicle', at=0):
        events, payloads = [], []

        def send(sid, message, payload, events, replies, label):
            payloads.append(payload)
            events.append(dict(state=label, transaction=len(payloads)))

        feed.request(1, send, events, [], now=at, protocol=protocol, scope=scope)
        return events, payloads

    def test_carhome_rejects_diagnostic_and_unsubscribed_records(self):
        feed = VehicleSubscription()
        feed.keys[1] = None
        with patch.dict('os.environ', clear=True):
            events, payloads = self.request(feed, CARHOME)
        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0][5:8], b'\1\0\4')
        self.assertEqual(set(events[0]['can_ids']), {0x158, 0x12F85050, 0x324, ILLUMINATION_ID})
        feed.observe(1, 0xC1, b'\x02\0\0', [])
        received = []
        rows = [(0x158, bytes(8)), (0x99F00007, bytes(8))]
        feed.observe(1, 0xC1, can_data(rows, 1), received)
        self.assertEqual(received, [])
        feed.observe(1, 0xC1, can_data(rows), received)
        self.assertEqual([r['can_id'] for r in received[0]['records']], [0x158])

    def test_scan_is_opt_in_and_scoped_to_carhome(self):
        for protocol, value, expected in ((CARHOME, '0', False), (CARHOME, '1', True), (GENERAL, '1', False)):
            with self.subTest(protocol=protocol, enabled=value):
                feed = VehicleSubscription()
                feed.keys[1] = None
                with patch.dict('os.environ', HLAUNCHER_CARHOME_CAN_SCAN=value):
                    with patch.object(feed, 'select_carhome_scan', return_value=((), ())) as select:
                        events, payloads = self.request(feed, protocol)
                self.assertEqual(select.called, expected)
                self.assertEqual(len(payloads), 1 if protocol == CARHOME else 2)
                if expected:
                    self.assertEqual(events[0]['carhome_profile'], 'auto_scan')
                    _, stop = self.request(feed, CARHOME, 'off', at=1)
                    self.assertEqual(stop, [b'\2\0\0\n\1\0'])

    def test_all_startup_includes_ordinary_can_and_intake_without_touching_scan(self):
        feed = VehicleSubscription()
        feed.keys[1] = None
        with patch.dict('os.environ', HLAUNCHER_CARHOME_ALL_STARTUP='1', HLAUNCHER_CARHOME_CAN_SCAN='1'):
            with patch.object(feed, 'select_carhome_scan') as scan:
                events, payloads = self.request(feed, CARHOME, 'firmware')
                self.assertEqual(len(payloads), 1)
                payload, = payloads
                self.assertEqual(payload[5:8], bytes((1, 0, 49)))
                masks = {}
                offset = 8
                while offset < len(payload):
                    mid = int.from_bytes(payload[offset:offset+4], 'big')
                    bus, size = payload[offset+4:offset+6]
                    self.assertIn(bus, (0, 1))
                    masks[mid] = int.from_bytes(payload[offset+6:offset+6+size], 'big')
                    offset += 6 + size
                self.assertEqual(set(masks), set(CARHOME_CAN_PROBE_SOURCES))
                self.assertEqual(masks[0x324] & (0xff << 48), 0xff << 48)
                self.assertIn(1002, events[0]['api_ids'])
                self.assertEqual(events[0]['carhome_profile'], 'all_startup')
                feed.observe(1, 0xc1, b'\2\0\xc0', [])
                self.assertEqual(self.request(feed, CARHOME, 'driving', at=1), ([], []))
                scan.assert_not_called()

    def test_rejected_all_request_reuses_the_previous_profile(self):
        feed = VehicleSubscription()
        feed.keys[1] = None
        feed.carhome_scan = Mock()
        with patch.dict('os.environ', HLAUNCHER_CARHOME_ALL_STARTUP='1', HLAUNCHER_CARHOME_CAN_SCAN='1'):
            with patch.object(feed, 'select_carhome_scan', return_value=((), (0x294,))) as scan:
                self.request(feed, CARHOME)
                feed.observe(1, 0xc1, b'\2\1\xca', [])
                events, _ = self.request(feed, CARHOME, at=1)
                self.assertEqual(events[0]['carhome_profile'], 'auto_scan')
                self.assertEqual(set(events[0]['can_ids']), {0x158, 0x12F85050, 0x324, ILLUMINATION_ID, 0x294})
                scan.assert_called_once()
                feed.observe(1, 0xc1, b'\2\1\xca', [])
                events, _ = self.request(feed, CARHOME, at=2)
                self.assertEqual(events[0]['carhome_profile'], 'core')
                self.assertEqual(set(events[0]['can_ids']), {0x158, 0x12F85050})

    def test_vehicle_menu_uses_accepted_carhome_readings_from_startup_subscription(self):
        feed = VehicleSubscription()
        feed.authorize(1, b'AQIDBAUG', b'\x02\x03\x04\x05\x06\x07')
        feed.carhome_scan = Mock()
        feed.carhome_scan.select.return_value = ((0x294, 0x305, 0x12F96150), ())
        folder = self.enterContext(tempfile.TemporaryDirectory())
        with patch.dict('os.environ', HLAUNCHER_CARHOME_CAN_SCAN='1'):
            diagnostics = ProtocolDiagnostics(folder, vehicle_path=Path(folder) / 'vehicle.json')
            self.addCleanup(diagnostics.close)
            diagnostics.observe(dict(state='connected', uuid='cafe', device='test-radio'))
            events, _ = self.request(feed, CARHOME, scope='driving')
            for event in events:
                diagnostics.observe(event)

            # The radio leaves the startup request active when the Vehicle page opens.
            self.assertEqual(self.request(feed, CARHOME, scope='vehicle', at=1), ([], []))
            records = [(0x294, bytes.fromhex('2000000000001000')),
                       (0x305, bytes.fromhex('00100000000000')),
                       (0x12F96150, bytes.fromhex('00640000000000'))]
            events = []
            feed.observe(1, 0xc1, b'\x02\x00\xc0', events)
            feed.observe(1, 0xc1, can_data(records, key=feed.keys[1]), events)
            for event in events:
                diagnostics.observe(event)
            debug = {row['api_id']: row['value'] for row in diagnostics.snapshot()['vehicle_signals']
                     if row['received']}
            self.assertIs(debug[68], True)
            self.assertIs(debug[85], False)
            self.assertEqual(debug[163], 0)
            self.assertIn(87, debug)
            self.assertIn(51, debug)

            display, _, reports = diagnostics.vehicle_plugin_snapshot(time.monotonic())
            self.assertEqual(display['link'], 'Receiving vehicle data')
            for key in (68, 85, 87, 51, 163):
                with self.subTest(api_id=key):
                    self.assertEqual(display['readings'][str(key)], debug[key])
            self.assertEqual(reports, {})

            diagnostics.observe(dict(state='closed', uuid='cafe'))
            display, _, _ = diagnostics.vehicle_plugin_snapshot(time.monotonic())
            self.assertEqual(display['link'], 'Radio disconnected')
            self.assertIs(display['readings']['68'], True)

    def test_rejected_startup_profile_falls_back_to_two_core_sources_once(self):
        feed = VehicleSubscription()
        feed.keys[1] = None
        with patch.dict('os.environ', HLAUNCHER_CARHOME_CAN_SCAN='0'):
            self.request(feed, CARHOME)
            feed.observe(1, 0xc1, b'\2\1\0', [])
            events, _ = self.request(feed, CARHOME, at=1)
            self.assertEqual(set(events[0]['can_ids']), {0x158, 0x12F85050})
            feed.observe(1, 0xc1, b'\2\1\0', [])
            self.assertEqual(self.request(feed, CARHOME, at=2), ([], []))

    def test_ledger_keeps_one_batch_per_boot_and_splits_a_rejection(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'scan.json'
            catalog = dict.fromkeys(range(1, 13), 0xff)

            def scan(boot):
                return BootScan(path, None, boot, [100], catalog, dict.fromkeys(catalog, 1))

            first = scan('one')
            self.assertEqual(first.select(), ((), tuple(range(1, 9))))
            first.reply(1, 0)
            self.assertEqual(scan('one').select(), first.select())
            second = scan('two')
            self.assertEqual(second.select(), ((), (1, 2, 3, 4)))
            second.reply(0, 0)
            second.samples([dict(can_id=2, data='8a')])
            self.assertEqual(scan('three').select(), ((2,), (5, 6, 7, 8)))
            self.assertEqual(json.loads(path.read_bytes())['verified'], [2])
