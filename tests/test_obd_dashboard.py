"""Presentation checks for the combined OBD screen."""
import math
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

    def test_each_saved_style_renders_a_distinct_dashboard(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        with TemporaryDirectory() as folder, patch('hlauncher.config.STATE_DIR', Path(folder)):
            path = Path(folder) / 'settings.json'
            faces = []
            for style in ('instrument', 'flat', 'sport'):
                with self.subTest(style=style):
                    path.write_text(json.dumps({'obd_dashboard_style': style}))
                    dashboard = Dashboard(720, 480)
                    self.assertEqual(dashboard.style, style)
                    image = dashboard.render_snapshot(snapshot(1, speed_kph=sample(67, 1),
                                                                rpm=sample(3600, 1)))
                    self.assertEqual(image.size, (720, 480))
                    faces.append(image.crop((10, 74, 382, 445)).tobytes())
            self.assertEqual(len(set(faces)), 3)

    def test_sport_glow_and_pedal_follow_the_accent(self):
        from hlauncher.ui.obd_palette import (
            BLUE_MARKERS, COOL_GLOW, WARM_GLOW, accent_rgb, dashboard_palette,
        )

        blue = dashboard_palette('sport', accent_rgb('Blue'))
        self.assertEqual((blue.major, blue.minor), BLUE_MARKERS['sport'])
        self.assertEqual(blue.glow, WARM_GLOW)

        green = dashboard_palette('sport', accent_rgb('Green'))
        red = dashboard_palette('sport', accent_rgb('Red'))
        self.assertEqual((green.glow, red.glow), (COOL_GLOW, COOL_GLOW))
        self.assertGreater(green.pedal[1], max(green.pedal[0], green.pedal[2]))
        self.assertNotEqual(green.major, blue.major)
        custom = dashboard_palette('flat', accent_rgb('#bb7833'))
        self.assertNotEqual(custom.pedal, blue.pedal)

    def test_pedal_and_throttle_fill_separately_and_clear_when_missing(self):
        dashboard = Dashboard(720, 480)
        empty = dashboard.render_snapshot(snapshot(1))
        idle = dashboard.render_snapshot(snapshot(2, pedal_percent=sample(0, 2),
                                                  throttle_percent=sample(16, 2)))
        pedal_only = dashboard.render_snapshot(snapshot(3, pedal_percent=sample(50, 3)))

        from hlauncher.ui.obd_palette import THROTTLE
        # A point within each lower arc, including the short idle throttle fill.
        pedal_point, throttle_point = (136, 415), (133, 400)
        self.assertEqual(idle.getpixel(pedal_point), empty.getpixel(pedal_point))
        self.assertLess(math.dist(idle.getpixel(throttle_point), THROTTLE), 24)
        self.assertLess(math.dist(pedal_only.getpixel(pedal_point), dashboard.palette.pedal), 24)
        self.assertEqual(pedal_only.getpixel(throttle_point), empty.getpixel(throttle_point))

    def test_tachometer_arc_and_major_ticks_turn_red_only_past_6800(self):
        dashboard = Dashboard(720, 480)
        image = dashboard.render_snapshot(snapshot(1))
        from hlauncher.ui.obd_palette import REDLINE
        self.assertLess(math.dist(image.getpixel((347, 288)), REDLINE), 24)  # 7000 RPM
        self.assertLess(math.dist(image.getpixel((367, 271)), REDLINE), 24)  # 6800 RPM
        self.assertLess(math.dist(image.getpixel((338, 199)), dashboard.palette.major), 24)  # 6000 RPM

    def test_ima_uses_opposite_sides_of_zero_and_no_fill_for_missing(self):
        dashboard = Dashboard(720, 480)
        missing = dashboard.render_snapshot(snapshot(1))
        regen = dashboard.render_snapshot(snapshot(1, power_kw=sample(-3.7, 1)))
        boost = dashboard.render_snapshot(snapshot(1, power_kw=sample(5, 1)))
        zero = dashboard.render_snapshot(snapshot(1, power_kw=sample(0, 1)))
        left, right = (582, 287), (613, 287)
        self.assertEqual(regen.getpixel(left), (73, 201, 121))
        self.assertNotEqual(boost.getpixel(right), missing.getpixel(right))
        self.assertEqual(regen.getpixel(right), missing.getpixel(right))
        self.assertEqual(boost.getpixel(left), missing.getpixel(left))
        self.assertEqual(zero.getpixel(left), missing.getpixel(left))
        self.assertEqual(zero.getpixel(right), missing.getpixel(right))
