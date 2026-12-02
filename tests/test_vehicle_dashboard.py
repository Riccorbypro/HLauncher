"""Sparse and partial telemetry must stay honest in the concise Vehicle UI."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from hlauncher.vehicle_fields import minder_oil_life

ROOT = Path(__file__).resolve().parents[1]


class VehicleDashboard(unittest.TestCase):
    def setUp(self):
        with patch.object(sys, 'path', [str(ROOT/'plugins/vehicle'), str(ROOT/'sdk'), *sys.path]):
            from dashboard import Dashboard
        self.dashboard = Dashboard((720, 480))

    def labels(self, readings, tab):
        dashboard = self.dashboard
        dashboard.navigate(tab=tab)
        dashboard.update(dict(readings=readings, last_updated='Just now', link='Receiving vehicle data'),
                         [], {}, 'menu', oem_color='Red')
        with patch.object(dashboard, 'text', wraps=dashboard.text) as text:
            dashboard.render()
        return [str(call.args[2]) for call in text.call_args_list]

    def test_status_has_only_received_operating_values_and_no_refresh(self):
        labels = self.labels({'72': 8, '44': 0, '40': 16, 'brake': True,
                              '75': 224568, '70': 0, '61': 82, '144': 220}, 0)
        for text in ('30%', 'Stopped', '16 °C', 'Engaged', 'Status', 'Diagnostics'):
            self.assertIn(text, labels)
        for text in ('Refresh', 'Maintenance', 'Readings', 'Tires', 'Service',
                     'Odometer (raw)', 'Minder interval (raw)', '224,568', '82', '220',
                     'Remaining oil life', 'Vehicle status'):
            self.assertNotIn(text, labels)
        self.assertNotIn('refresh', [key for _, key, _ in self.dashboard.actions])
        labels = self.labels({'40': 0}, 0)
        self.assertIn('0 °C', labels)
        self.assertNotIn('Engine', labels)
        self.assertNotIn('Parking brake', labels)

    def test_missing_warnings_do_not_become_a_clear_health_report(self):
        labels = self.labels({}, 0)
        self.assertIn('Waiting for data', labels)
        labels = self.labels({'46': False, '3': True}, 0)
        self.assertIn('None on in received data', labels)
        self.assertNotIn('No active warnings reported', labels)
        self.assertNotIn('1 indicator on', labels)  # Variant-only ACC field.
        self.assertIn('1 on', self.labels({'46': True}, 0))

    def test_service_codes_only_appear_while_reported(self):
        from hlauncher.vehicle_fields import MINDER_IDS
        closed = dict.fromkeys(map(str, MINDER_IDS.values()), False)
        closed['72'] = 8
        self.assertNotIn('service-codes', [key for _, key, _ in self.dashboard.actions])
        labels = self.labels(closed, 0)
        self.assertFalse(any('Service' in text or 'codes reported' in text for text in labels))
        opened = {**closed, **{str(MINDER_IDS[k]): True for k in 'B12'}}
        self.assertIn('Service B12  ›', self.labels(opened, 0))
        box = next(box for box, key, _ in self.dashboard.actions if key == 'service-codes')
        self.assertGreater(box[1], self.dashboard.top+144)
        self.assertGreaterEqual(box[0], 24)
        self.assertLessEqual(box[2], 248)
        point = ((box[0]+box[2])//2, (box[1]+box[3])//2)
        self.dashboard.touch('down', point)
        self.dashboard.touch('up', point)
        self.assertEqual(self.dashboard.view, ('services', 'B12'))
        with patch.object(self.dashboard, 'text', wraps=self.dashboard.text) as text:
            self.dashboard.render()
        meanings = [str(call.args[2]) for call in text.call_args_list]
        for label in ('Service B12', 'Oil, filter and inspections',
                      'Tire rotation', 'Air filters and drive belt'):
            self.assertIn(label, meanings)
        self.assertNotIn('Transmission fluid', meanings)
        next(fn for _, key, fn in self.dashboard.actions if key == ('service', 'B'))()
        self.assertEqual(self.dashboard.view, ('service', 'B', ('services', 'B12')))
        self.assertNotIn('Service B12  ›', self.labels(closed, 0))

    def test_indicator_details_only_include_received_civic_equipment(self):
        self.dashboard.update(dict(readings={'39': True, '44': 0, '46': False, '3': False},
                                   last_updated='Now'), [], {}, 'menu')
        self.dashboard.navigate('warnings', tab=1)
        with patch.object(self.dashboard, 'text', wraps=self.dashboard.text) as text:
            self.dashboard.render()
        labels = [str(call.args[2]) for call in text.call_args_list]
        self.assertIn('Engine stopped · some lamps may be on', labels)
        self.assertIn('Charging system', labels)
        self.assertIn('Check engine', labels)
        self.assertNotIn('Not received', labels)
        self.assertEqual(self.dashboard.indicators(), ['39', '46'])

    def test_hidden_fields_and_groups_remain_hidden(self):
        self.dashboard.update(dict(readings={'72': 8, '40': 16, 'brake': True, '39': True},
                                   last_updated='Now'), ['maintenance', 'warnings', '40', 'brake'], {}, 'menu')
        with patch.object(self.dashboard, 'text', wraps=self.dashboard.text) as text:
            self.dashboard.render()
        labels = [str(call.args[2]) for call in text.call_args_list]
        for label in ('Oil life', 'Coolant', 'Parking brake', 'Indicators'):
            self.assertNotIn(label, labels)

    def test_diagnostics_preserves_fault_reports_and_missing_state(self):
        self.assertIn('Not received', self.labels({}, 1))
        self.dashboard.reports[2] = ([(0x400, '0133000000')], 1, True)
        self.assertIn('1 code decoded', self.labels({}, 1))
        self.dashboard.navigate((2, 'codes'), tab=1)
        with patch.object(self.dashboard, 'text', wraps=self.dashboard.text) as text:
            self.dashboard.render()
        self.assertIn('P0133', [str(call.args[2]) for call in text.call_args_list])

    def test_cluster_minder_code_supplies_oil_life_without_engine_source(self):
        # Synthetic inputs; conversions verified against the original ARM routine.
        self.assertIn('15%', self.labels({'72': 10}, 0))
        self.assertIn('Service due soon', self.labels({'72': 10}, 0))
        self.assertIn('20%', self.labels({'72': 9, '42': 0}, 0))
        self.assertIn('5%', self.labels({'72': 0, '42': 12}, 0))
        self.assertIn('Unavailable', self.labels({'72': 15}, 0))
        self.assertIn('0%', self.labels({'72': 14}, 0))

    def test_all_cluster_oil_life_codes_match_original_connect_conversion(self):
        self.assertEqual([minder_oil_life(code) for code in range(16)],
                         [None, 100, 90, 80, 70, 60, 50, 40, 30, 20, 15, 10, 5, 0, 0, None])
        for invalid in (None, True, False, -1, 16, '10', 10.0):
            self.assertIsNone(minder_oil_life(invalid))


    def test_engine_oil_life_is_a_code(self):
        self.assertIn('100%', self.labels({'42': 1}, 0))
        self.assertIn('Unavailable', self.labels({'42': 35}, 0))
        self.assertIn('Not received', self.labels({}, 0))

    def test_field_values_distinguish_no_request_no_receipt_and_unavailable(self):
        dashboard = self.dashboard
        dashboard.update(dict(readings={'42': 10, '72': 12, '77': 1023},
                              requested_fields=['42', '72', '77', '75'], last_updated='Just now'),
                         [], {}, 'menu')
        self.assertEqual(dashboard.value('42'), '15% (code 10)')
        self.assertEqual(dashboard.value('72'), '5% (code 12)')
        self.assertEqual(dashboard.value('75'), 'Not received')
        self.assertEqual(dashboard.value('1009'), 'Not requested')
        self.assertEqual(dashboard.value('77'), 'Unavailable')
        dashboard.readings['42'] = 35
        self.assertEqual(dashboard.value('42'), 'Unavailable (code 35)')
        dashboard.readings['77'] = 123
        self.assertEqual(dashboard.value('77'), '123')  # Native code, not verified Celsius.
