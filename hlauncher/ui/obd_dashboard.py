"""Combined OBD dashboard in launcher-native 720 × 480 coordinates."""
import math
import time

from PIL import Image, ImageDraw
from sdk.hlauncher_sdk.obd import CompositeSnapshot
from sdk.hlauncher_sdk.theme import PALETTE, load_accent

from . import home_art as art
from .chrome import BACK_BOUNDS, render as chrome, scale_bounds
from .obd_digits import number, slanted_label
from .obd_dials import (
    TEMP_DIALS, draw_tach_face, draw_tach_needle, draw_temp_face, draw_temp_needle,
    position_overlay, tach_labels,
)
from .obd_geometry import scaled
from .obd_palette import accent_rgb, dashboard_palette
from .obd_widgets import HybridWidgets


SIZE = (720, 480)
FULLSCREEN_BOUNDS = (654, 6, 710, 46)


def inside(point, box):
    return point is not None and box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def percent(reading):
    return min(100, max(0, round(reading.value))) if reading is not None else 0


class Dashboard:
    def __init__(self, width, height):
        from ..config import Preferences
        from ..themes import Themes
        from .theme_menu import resolved_colors

        prefs = Preferences()
        self.size = width, height
        self.show_clock = prefs.data['show_clock']
        self.temperature_unit = prefs.obd_temperature_unit
        self.style = prefs.obd_dashboard_style
        selected = Themes(prefs.path.parent).get(prefs.data['layout_theme'])
        self.colors = resolved_colors(selected, 'menu', prefs.data['tile_color']) if selected.colors else {}
        self.accent = load_accent()
        self.theme = next((name for name, value in PALETTE.items() if value == self.accent), self.accent)
        accent = self.colors['accent'] if self.colors else accent_rgb(self.accent)
        self.palette = dashboard_palette(self.style, accent)
        self.background = self.colors.get('background', (9, 9, 13))
        self.widgets = HybridWidgets(self.palette, prefs.obd_accel_history_seconds, prefs.obd_battery_history_seconds)
        self.home_box = scale_bounds(BACK_BOUNDS, self.size)
        self.fullscreen_box = scale_bounds(FULLSCREEN_BOUNDS, self.size)
        self.fullscreen = False
        self.controls_visible = False
        self.touch_target = None
        self.base = self.build_base()
        self.tach_labels = tach_labels(self.style)
        self.header_key = None
        self.header = None
        self.needle_values: dict[str, float] = {}
        self.needle_at: float | None = None

    def build_base(self):
        scale = 3
        image = Image.new('RGB', scaled(SIZE, scale), self.background)
        if not self.colors:
            tint = art.accent(self.theme)
            halo = Image.new('RGB', (90, 60))
            halo.putdata([art.blend(self.background, tint,
                                    0.06 * math.exp(-((x - 24) / 37)**2 - ((y - 12) / 10)**2))
                          for y in range(60) for x in range(90)])
            image = halo.resize(image.size, Image.Resampling.BILINEAR)
        draw = ImageDraw.Draw(image)
        draw_tach_face(draw, scale, self.palette)
        for dial in TEMP_DIALS:
            draw_temp_face(draw, scale, dial, self.palette)
        self.widgets.draw_static(draw, scale)
        image = image.resize(SIZE, Image.Resampling.LANCZOS)
        for dial in TEMP_DIALS:
            slanted_label(image, (dial.x, dial.y + 51), dial.label, 12, self.palette.text, lean=0.075)
        slanted_label(image, (253, 290), 'km/h', 14, self.palette.muted, anchor='rm')
        return image

    def touch(self, action, point, now=None):
        if action == 'cancel':
            self.touch_target = None
        elif action == 'down':
            if self.fullscreen:
                self.touch_target = ('minimize' if self.controls_visible and inside(point, self.fullscreen_box)
                                     else 'reveal')
            elif inside(point, self.fullscreen_box):
                self.touch_target = 'expand'
            elif inside(point, self.home_box):
                self.touch_target = 'home'
            else:
                self.touch_target = None
        elif action in ('move', 'up', 'unused'):
            target = self.touch_target
            if target in ('home', 'expand', 'minimize'):
                box = self.home_box if target == 'home' else self.fullscreen_box
                if not inside(point, box):
                    self.touch_target = target = None
            if action != 'move':
                self.touch_target = None
                if target in ('expand', 'minimize'):
                    self.fullscreen = target == 'expand'
                    self.controls_visible = False
                elif target == 'reveal':
                    self.controls_visible = not self.controls_visible
                return target
        return None

    def draw_fullscreen_button(self, draw):
        x, y, right, bottom = FULLSCREEN_BOUNDS
        c = self.palette
        pressed = self.touch_target in ('expand', 'minimize')
        draw.rounded_rectangle(FULLSCREEN_BOUNDS, radius=5,
                               fill=art.blend(c.panel, c.edge, 0.22) if pressed else c.panel,
                               outline=c.primary if pressed else c.edge, width=1)
        left, top, right, bottom = x + 17, y + 10, right - 17, bottom - 10
        for cx, cy, sx, sy in ((left, top, 1, 1), (right, top, -1, 1),
                              (left, bottom, 1, -1), (right, bottom, -1, -1)):
            if self.fullscreen:
                cx, cy, sx, sy = cx + 6 * sx, cy + 6 * sy, -sx, -sy
            draw.line([(cx + sx * 6, cy), (cx, cy), (cx, cy + sy * 6)], fill=c.text, width=2)

    def eased(self, key, value, dt, response):
        if value is None:
            self.needle_values.pop(key, None)
            return None
        old = self.needle_values.get(key, value)
        shown = old + (value - old) * (1 - math.exp(-dt / response))
        self.needle_values[key] = shown
        return shown

    def render_snapshot(self, snapshot: CompositeSnapshot, pressed=False, *, now=None):
        now = snapshot.monotonic if now is None else now
        dt = max(0, min(0.25, now - self.needle_at)) if self.needle_at is not None else 0.25
        self.needle_at = now
        image = self.base.copy()
        if not self.fullscreen:
            from ..wifi_status import indicator
            wifi = indicator()
            key = wifi, time.strftime('%Y-%m-%d %H:%M'), pressed or self.touch_target == 'home'
            if key != self.header_key:
                self.header = chrome(self.theme, child=True, pressed=key[2], show_clock=self.show_clock,
                                     colors=self.colors, wifi=wifi).crop((0, 0, 720, 52))
                self.header_key = key
            image.paste(self.header, (0, 0))
        else:
            image.paste(self.background, (0, 0, 720, 52))

        readings = snapshot.readings
        pedal = percent(readings.get('pedal_percent'))
        throttle = percent(readings.get('throttle_percent'))
        if pedal or throttle:
            origin, overlay = position_overlay(pedal, throttle, self.palette.pedal)
            image.paste(overlay, origin, overlay)
        self.draw_gauges(image, readings, dt)
        self.widgets.render(image, readings, now)
        if not self.fullscreen or self.controls_visible:
            self.draw_fullscreen_button(ImageDraw.Draw(image))
        return image if self.size == SIZE else image.resize(self.size, Image.Resampling.LANCZOS)

    def draw_gauges(self, image, readings, dt):
        c = self.palette
        draw = ImageDraw.Draw(image)
        rpm = readings.get('rpm')
        draw_tach_needle(image, self.eased('rpm', rpm.value if rpm is not None else None, dt, 0.025), self.style)
        origin, tach_numbers = self.tach_labels
        image.paste(tach_numbers, origin, tach_numbers)

        speed = readings.get('speed_kph')
        text = f'{speed.value:.0f}' if speed is not None else '—'
        number(image, (253, 243), text, 54, c.text if speed is not None else c.muted,
               anchor='rm', lean=0.17, segmented=True)

        for dial in TEMP_DIALS:
            row = readings.get(dial.key)
            value = row.value if row is not None else None
            shown = value * 9 / 5 + 32 if value is not None and self.temperature_unit == 'F' else value
            needle = self.eased(dial.key, value, dt, 0.06)
            draw_temp_needle(draw, dial, needle)
            number(image, (dial.x, dial.y - 2), f'{shown:.0f}' if shown is not None else '—',
                   18, c.text if shown is not None else c.muted, lean=0.11)
            slanted_label(image, (dial.x, dial.y + 16), f'°{self.temperature_unit}', 10, c.muted, weight=600)
