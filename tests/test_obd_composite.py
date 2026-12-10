"""Offline contract and rendering checks for the composite OBD snapshot."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sdk.hlauncher_sdk import obd


def sample(value, at, **extra):
    return dict(value=value, monotonic=at, **extra)


def radio(at, **readings):
    return dict(connected=True, monotonic=at, readings=readings)


class CompositeOBD(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        folder = Path(directory.name)
        self.vgate = folder / 'obd-vgate.json'
        self.ble = folder / 'ble.json'
        runtime = patch.dict('os.environ', HLAUNCHER_RUNTIME_DIR=str(folder))
        runtime.start()
        self.addCleanup(runtime.stop)

    def write_vgate(self, **readings):
        self.vgate.write_text(json.dumps(dict(readings=readings)))

    def test_simultaneous_sources_preserve_zero_false_units_and_provenance(self):
        self.write_vgate(current_a=sample(0, 99), voltage_v=sample(144, 99),
                         power_kw=sample(0, 99), cvt_c=sample(65, 98))
        data = obd.composite_snapshot(self.ble, 100, vehicle=radio(99.75,
            rpm=sample(0, 99.5, interval_seconds=0.125), speed_kph=sample(0, 99.75),
            coolant_c=sample(20, 99.75), intake_c=sample(30, 99.75), vtec=sample(False, 99.75)))
        self.assertTrue(data.connected)
        self.assertEqual(data.monotonic, 100)
        self.assertEqual({key: (row.value, row.unit, row.source) for key, row in data.readings.items()}, {
            'rpm': (0, 'rpm', 'HondaLink'), 'speed_kph': (0, 'km/h', 'HondaLink'),
            'coolant_c': (20, '°C', 'HondaLink'), 'intake_c': (30, '°C', 'HondaLink'),
            'vtec': (False, 'boolean', 'HondaLink'), 'current_a': (0, 'A', 'Vgate'),
            'voltage_v': (144, 'V', 'Vgate'), 'power_kw': (0, 'kW', 'Vgate'),
            'cvt_c': (65, '°C', 'Vgate'),
        })
        self.assertIs(data.readings['vtec'].value, False)
        rpm = data.readings['rpm']
        self.assertEqual((rpm.monotonic, rpm.age_seconds, rpm.interval_seconds), (99.5, 0.5, 0.125))
        cvt = data.readings['cvt_c']
        self.assertEqual((cvt.monotonic, cvt.age_seconds, cvt.max_age_seconds), (98, 2, 5))

    def test_each_source_survives_the_other_disconnecting_or_aging_out(self):
        self.write_vgate(current_a=sample(-36, 96), cvt_c=sample(0, 95))
        honda = radio(99, rpm=sample(900, 99))
        held = obd.composite_snapshot(self.ble, 100, vehicle=honda)
        self.assertTrue(held.connected)
        self.assertEqual(set(held.readings), {'current_a'})
        unplugged = obd.composite_snapshot(self.ble, 100, vehicle=dict(honda, connected=False))
        self.assertEqual(unplugged.readings, held.readings)
        radio_only = obd.composite_snapshot(self.ble, 101, vehicle=radio(101, rpm=sample(900, 101)))
        self.assertTrue(radio_only.connected)
        self.assertEqual(set(radio_only.readings), {'rpm'})
        self.vgate.unlink()
        self.assertEqual(obd.composite_snapshot(self.ble, 101, vehicle=radio(101, rpm=sample(900, 101))), radio_only)
        self.vgate.write_text('{broken')
        self.assertEqual(obd.composite_snapshot(self.ble, 101, vehicle=radio(101, rpm=sample(900, 101))), radio_only)
        self.assertFalse(obd.composite_snapshot(self.ble, 101).connected)

    def test_fallback_is_per_field_with_legacy_arrays_and_fahrenheit(self):
        self.ble.write_text(json.dumps(dict(state='connected', monotonic=100, readings={
            'rpm': sample(950, 100), 'coolant': sample(194, 100), 'intake': sample(68, 100),
        })))
        self.write_vgate(cvt_c=sample(0, 100), current_a=sample(False, 100))
        honda = radio(100, rpm=sample(0, 99, interval_seconds=0.2), coolant_c=None,
                      intake_c=sample(29, 95), speed_kph=sample(20, 98),
                      pedal_percent=sample(50, 101), baro_native=sample(1e309, 100),
                      vtec=sample(0, 100))
        data = obd.composite_snapshot(self.ble, 100, vehicle=honda)
        self.assertEqual(data.readings['coolant_c'].value, 90)
        self.assertEqual(data.readings['coolant_c'].source, 'BLE OBD')
        self.assertEqual(data.readings['rpm'].source, 'HondaLink')
        self.assertEqual(set(data.readings), {'rpm', 'coolant_c', 'intake_c', 'vtec', 'cvt_c'})
        legacy = obd.snapshot(self.ble, 100, vehicle=honda, include_vgate=True)
        self.assertEqual(legacy, dict(connected=True, values=[0, 194, None, 68, None, False],
            sources=['HondaLink', 'BLE OBD', '', 'BLE OBD', '', 'HondaLink'],
            ages=[1, 0, None, 0, None, 0], intervals=[0.2, None, None, None, None, None],
            message='BLE OBD + HondaLink · live readings', hybrid={'cvt_c': 0}))
        self.assertNotIn('hybrid', obd.snapshot(self.ble, 100, vehicle=honda))

    def test_power_keeps_its_own_sample_and_is_never_rebuilt_from_held_fields(self):
        self.write_vgate(current_a=sample(-36.03, 96), voltage_v=sample(144, 96),
                         power_kw=sample(-5.18832, 96))
        regen = obd.composite_snapshot(self.ble, 97).readings['power_kw']
        self.assertEqual((regen.value, regen.monotonic), (-5.18832, 96))
        self.write_vgate(current_a=sample(116.45, 99), voltage_v=sample(144, 96),
                         power_kw=sample(-5.18832, 96))
        data = obd.composite_snapshot(self.ble, 100)
        self.assertEqual(data.readings['current_a'].value, 116.45)
        self.assertEqual(data.readings['power_kw'].value, -5.18832)
        self.assertEqual(data.readings['power_kw'].monotonic, 96)
        self.assertNotIn('power_kw', obd.composite_snapshot(self.ble, 101).readings)
        self.write_vgate(current_a=sample(116.45, 101), voltage_v=sample(137.6, 101))
        self.assertNotIn('power_kw', obd.composite_snapshot(self.ble, 101).readings)

    def test_combined_renderer_shows_both_sources_and_keeps_missing_values_distinct_from_zero(self):
        from hlauncher.ui.obd_dashboard import Dashboard

        self.write_vgate(voltage_v=sample(144, 99), power_kw=sample(-3.7, 99),
                         cvt_c=sample(71, 99), soc_percent=sample(0, 99))
        data = obd.composite_snapshot(self.ble, 100, vehicle=radio(100,
            coolant_c=sample(87, 100), intake_c=sample(36, 100),
            rpm=sample(3600, 100), speed_kph=sample(0, 100), pedal_percent=sample(0, 100)))
        dashboard = Dashboard(720, 480)
        dashboard.temperature_unit = 'C'
        with patch('hlauncher.ui.obd_dashboard.number') as dial_number, \
                patch('hlauncher.ui.obd_widgets.number') as widget_number, \
                patch('PIL.ImageDraw.ImageDraw.text', autospec=True) as draw_text:
            self.assertEqual(dashboard.render_snapshot(data).size, (720, 480))
        dial_values = [call.args[2] for call in dial_number.call_args_list]
        widget_values = [call.args[2] for call in widget_number.call_args_list]
        self.assertEqual(dial_values, ['0', '71', '87', '36'])
        self.assertIn('Unavailable', [call.args[2] for call in draw_text.call_args_list])
        self.assertEqual(widget_values[:3], ['−3.7', '144.0 V', '0%'])
        self.assertEqual(dashboard.needle_values['rpm'], 3600)

    def test_charge_and_the_acceleration_pair_expire_independently(self):
        self.write_vgate(soc_percent=sample(0, 96))
        vehicle = radio(100, accel_x_g=sample(-0.34, 99), accel_y_g=sample(-0.2, 99))
        data = obd.composite_snapshot(self.ble, 100, vehicle=vehicle)
        self.assertEqual((data.readings['soc_percent'].value, data.readings['soc_percent'].unit), (0, '%'))
        self.assertEqual((data.readings['accel_x_g'].unit, data.readings['accel_y_g'].monotonic), ('g', 99))
        older = obd.composite_snapshot(self.ble, 100.5, vehicle=vehicle)
        self.assertEqual(set(older.readings), {'soc_percent'})
        self.write_vgate(soc_percent=sample(100.1, 101))
        self.assertFalse(obd.composite_snapshot(self.ble, 101, vehicle=vehicle).readings)
        mixed = radio(101, accel_x_g=sample(0.1, 100), accel_y_g=sample(0.2, 101))
        self.assertFalse(obd.composite_snapshot(self.ble, 101, vehicle=mixed).readings)

    def test_throttle_expires_independently_of_carhome_pedal(self):
        self.write_vgate(throttle_percent=sample(16, 100), voltage_v=sample(144, 100))
        data = obd.composite_snapshot(self.ble, 101, vehicle=radio(101, pedal_percent=sample(0, 101)))
        throttle = data.readings['throttle_percent']
        self.assertEqual((throttle.value, throttle.unit, throttle.source), (16, '%', 'Vgate'))
        self.assertEqual(data.readings['pedal_percent'].value, 0)
        later = obd.composite_snapshot(self.ble, 103, vehicle=radio(103, pedal_percent=sample(50, 103)))
        self.assertEqual(set(later.readings), {'pedal_percent', 'voltage_v'})
        self.write_vgate(throttle_percent=sample(101, 103))
        self.assertNotIn('throttle_percent', obd.composite_snapshot(self.ble, 103).readings)

    def test_vgate_engine_fields_age_independently_and_keep_their_meaning(self):
        self.write_vgate(oil_temp_c=sample(0, 96), vtec_pressure_switch=sample(True, 95),
                         vtec_solenoid_command=sample(False, 98))
        honda = radio(100, vtec=sample(True, 100))
        data = obd.composite_snapshot(self.ble, 100, vehicle=honda)
        self.assertEqual(set(data.readings), {'oil_temp_c', 'vtec_solenoid_command', 'vtec'})
        oil = data.readings['oil_temp_c']
        self.assertEqual((oil.value, oil.unit, oil.source, oil.monotonic, oil.age_seconds), (0, '°C', 'Vgate', 96, 4))
        self.assertIs(data.readings['vtec_solenoid_command'].value, False)
        self.assertIs(data.readings['vtec'].value, True)
        self.assertEqual(data.readings['vtec'].source, 'HondaLink')
        later = obd.composite_snapshot(self.ble, 103)
        self.assertFalse(later.readings)
        self.assertEqual(obd.snapshot(self.ble, 100, vehicle=honda, include_vgate=True)['hybrid'], {})
        self.write_vgate(vtec_pressure_switch=sample(1, 100), oil_temp_c=sample(False, 100))
        self.assertFalse(obd.composite_snapshot(self.ble, 100).readings)
