"""Presentation checks for the combined OBD screen."""
import unittest

from PIL import ImageChops

from hlauncher.ui.obd_dashboard import Dashboard
from hlauncher.ui.obd_widgets import acceleration_point
from sdk.hlauncher_sdk.obd import CompositeSnapshot, Reading


def snapshot(now, **readings):
    return CompositeSnapshot(now, readings, bool(readings))


def sample(value, at, age_limit=1.5):
    return Reading(value, '', 'test', at, 0, age_limit)


class CombinedDashboard(unittest.TestCase):
    def test_acceleration_axes_and_radial_clipping(self):
        cx, cy = acceleration_point(0, 0)
        x, y = acceleration_point(-0.5, -0.5)
        self.assertLess(x, cx)
        self.assertGreater(y, cy)
        extreme = acceleration_point(-2, -2)
        self.assertAlmostEqual(extreme[0] - cx, -(extreme[1] - cy))
        self.assertEqual(extreme, acceleration_point(-10, -10))

    def test_trail_uses_sample_timestamps_and_expires_without_faking_a_dot(self):
        dashboard = Dashboard(720, 480)
        dashboard.fullscreen = True
        empty = dashboard.render_snapshot(snapshot(0))
        first = dict(accel_x_g=sample(0, 1), accel_y_g=sample(0, 1))
        second = dict(accel_x_g=sample(-0.5, 2), accel_y_g=sample(-0.5, 2))
        dashboard.render_snapshot(snapshot(1, **first))
        current = dashboard.render_snapshot(snapshot(2, **second))
        row = dashboard.widgets.acceleration
        same = dashboard.render_snapshot(snapshot(2.1, **second))
        self.assertEqual(len(row.samples), 2)
        xy = tuple(round(coordinate) for coordinate in acceleration_point(-0.5, -0.5))
        self.assertEqual(current.getpixel(xy), dashboard.palette.text)
        self.assertIsNotNone(ImageChops.difference(current, same).getbbox())
        held = dashboard.render_snapshot(snapshot(15.5))
        self.assertNotEqual(held.getpixel(xy), dashboard.palette.text)
        self.assertIsNotNone(ImageChops.difference(held, empty).getbbox())
        expired = dashboard.render_snapshot(snapshot(17))
        self.assertFalse(row.samples)
        self.assertIsNone(ImageChops.difference(expired, empty).getbbox())

    def test_charge_history_uses_custom_duration_and_does_not_connect_an_outage(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        with TemporaryDirectory() as folder, patch('hlauncher.config.STATE_DIR', Path(folder)):
            (Path(folder) / 'settings.json').write_text(json.dumps({
                'obd_accel_history': 30, 'obd_battery_history': 15,
            }))
            dashboard = Dashboard(720, 480)
        self.assertEqual(dashboard.widgets.acceleration.seconds, 30)
        chart = dashboard.widgets.charge
        self.assertEqual(chart.seconds, 15)
        dashboard.render_snapshot(snapshot(1, soc_percent=sample(75, 1, age_limit=5)))
        dashboard.render_snapshot(snapshot(3, soc_percent=sample(61, 3, age_limit=5)))
        dashboard.render_snapshot(snapshot(8))
        dashboard.render_snapshot(snapshot(9, soc_percent=sample(40, 9, age_limit=5)))
        self.assertEqual([[s.value[0] for s in run] for run in chart.runs()], [[75, 61], [40]])
        dashboard.render_snapshot(snapshot(16))
        self.assertEqual([s.at for s in chart.samples], [3, 9])

    def test_vtec_switch_and_solenoid_are_not_vehicle_vtec_status(self):
        dashboard = Dashboard(720, 480)
        missing = dashboard.render_snapshot(snapshot(1))
        flags = dashboard.render_snapshot(snapshot(1, vtec_pressure_switch=sample(True, 1),
                                                    vtec_solenoid_command=sample(False, 1)))
        off = dashboard.render_snapshot(snapshot(1, vtec=sample(False, 1)))
        on = dashboard.render_snapshot(snapshot(1, vtec=sample(True, 1)))
        slot = (533, 431, 692, 456)
        background = dashboard.bases[False].crop(slot)
        self.assertIsNone(ImageChops.difference(missing.crop(slot), background).getbbox())
        self.assertIsNone(ImageChops.difference(missing, flags).getbbox())
        self.assertIsNotNone(ImageChops.difference(missing.crop(slot), off.crop(slot)).getbbox())
        self.assertIsNotNone(ImageChops.difference(off.crop(slot), on.crop(slot)).getbbox())

    def test_ima_uses_opposite_sides_of_zero_and_no_fill_for_missing(self):
        dashboard = Dashboard(720, 480)
        missing = dashboard.render_snapshot(snapshot(1))
        regen = dashboard.render_snapshot(snapshot(1, power_kw=sample(-3.7, 1)))
        boost = dashboard.render_snapshot(snapshot(1, power_kw=sample(5, 1)))
        zero = dashboard.render_snapshot(snapshot(1, power_kw=sample(0, 1)))
        left, right = (573, 259), (604, 259)
        self.assertEqual(regen.getpixel(left), (73, 201, 121))
        self.assertNotEqual(boost.getpixel(right), missing.getpixel(right))
        self.assertEqual(regen.getpixel(right), missing.getpixel(right))
        self.assertEqual(boost.getpixel(left), missing.getpixel(left))
        self.assertEqual(zero.getpixel(left), missing.getpixel(left))
        self.assertEqual(zero.getpixel(right), missing.getpixel(right))
