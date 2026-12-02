"""Combined OBD dashboard in launcher-native 720 × 480 coordinates."""
from dataclasses import dataclass
import math
import time

from PIL import Image, ImageDraw
from sdk.hlauncher_sdk.obd import CompositeSnapshot
from sdk.hlauncher_sdk.theme import load_accent, PALETTE

from . import home_art as art
from .chrome import BACK_BOUNDS, render as chrome, scale_bounds
from .obd_widgets import HybridWidgets, WidgetColors, bounds, label, scaled, wordmarks

SIZE = (720, 480)
FULLSCREEN_BOUNDS = (654, 6, 710, 46)
THROTTLE_BAR = (8, 426, 424, 441)


@dataclass(frozen=True)
class Dial:
    x: int
    y: int
    radius: int
    lo: int
    hi: int

    def point(self, radius, degrees):
        angle = math.radians(degrees)
        return self.x + math.cos(angle) * radius, self.y + math.sin(angle) * radius

    def angle(self, value):
        return 135 + 270 * min(1, max(0, (value - self.lo) / (self.hi - self.lo)))


TEMPERATURES = (
    ('cvt_c', 'Transmission', 20, 120),
    ('coolant_c', 'Engine', 20, 120),
    ('intake_c', 'Intake', -20, 85),
)
RPM_DIAL = {False: Dial(188, 244, 157, 0, 8000), True: Dial(188, 224, 173, 0, 8000)}
TEMP_DIALS = {
    fullscreen: tuple(Dial(x, 114 if fullscreen else 125, 38 if fullscreen else 34, lo, hi)
                      for x, (_, _, lo, hi) in zip((435, 533, 631), TEMPERATURES))
    for fullscreen in (False, True)
}


def inside(point, box):
    return point is not None and box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


class Dashboard:
    def __init__(self, width, height):
        from ..config import Preferences
        from ..themes import Themes
        from .theme_menu import resolved_colors

        prefs = Preferences()
        self.size = width, height
        self.show_clock = prefs.data['show_clock']
        self.temperature_unit = prefs.obd_temperature_unit
        selected = Themes(prefs.path.parent).get(prefs.data['layout_theme'])
        self.colors = resolved_colors(selected, 'menu', prefs.data['tile_color']) if selected.colors else {}
        self.accent = load_accent()
        self.theme = next((name for name, value in PALETTE.items() if value == self.accent), self.accent)
        c = self.colors
        self.palette = WidgetColors(
            panel=c.get('panel', (18, 18, 24)), background=c.get('background', (9, 9, 13)),
            edge=art.blend(c['panel'], c['text'], 0.55) if c else (151, 147, 160),
            text=c.get('text', (244, 244, 247)), muted=c.get('muted', (145, 141, 156)),
            primary=c.get('accent', art.blend(art.accent(self.theme), (220, 205, 224), 0.2)),
        )
        self.widgets = HybridWidgets(self.palette, prefs.obd_accel_history_seconds, prefs.obd_battery_history_seconds)
        self.home_box = scale_bounds(BACK_BOUNDS, self.size)
        self.fullscreen_box = scale_bounds(FULLSCREEN_BOUNDS, self.size)
        self.fullscreen = False
        self.controls_visible = False
        self.touch_target = None
        self.bases = {mode: self.build_base(mode) for mode in (False, True)}
        self.header_key = None
        self.header = None
        self.needle_values: dict[str, float] = {}
        self.needle_at: float | None = None

    def build_base(self, fullscreen):
        c = self.palette
        scale = 3
        image = Image.new('RGB', scaled(SIZE, scale), c.background)
        if not self.colors and not fullscreen:
            tint = art.accent(self.theme)
            halo = Image.new('RGB', (90, 60))
            halo.putdata([art.blend(c.background, tint, 0.06 * math.exp(-((x - 24) / 37)**2 - ((y - 12) / 10)**2))
                          for y in range(60) for x in range(90)])
            image = halo.resize(image.size, Image.Resampling.BILINEAR)
        draw = ImageDraw.Draw(image)
        self.draw_dial(draw, RPM_DIAL[fullscreen], scale, large=True)
        for dial in TEMP_DIALS[fullscreen]:
            self.draw_dial(draw, dial, scale)
        self.widgets.draw_static(draw, scale)
        return image.resize(SIZE, Image.Resampling.LANCZOS)

    def draw_dial(self, draw, dial, scale, *, large=False):
        c = self.palette
        x, y, r = dial.x, dial.y, dial.radius
        draw.ellipse(scaled(bounds(x, y, r), scale), fill=c.panel, outline=c.edge,
                     width=round((1.8 if large else 1.1) * scale))
        arc = r - (12 if large else 2)
        draw.arc(scaled(bounds(x, y, arc), scale), 135, 405, fill=c.primary,
                 width=(4 if large else 2) * scale)
        for tick in range(13):
            angle = 135 + tick * 22.5
            major = tick % 2 == 0
            outer = r - (19 if large else 6)
            inner = outer - ((20 if major else 8) if large else (5 if major else 2))
            color = c.edge if major else art.blend(c.panel, c.edge, 0.57)
            draw.line(scaled((*dial.point(outer, angle), *dial.point(inner, angle)), scale), fill=color,
                      width=round((1.7 if major and large else 0.75) * scale))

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

    def draw_needle(self, draw, key, dial, value, dt, *, large=False):
        if value is None:
            self.needle_values.pop(key, None)
            return
        old = self.needle_values.get(key, value)
        alpha = 1 - math.exp(-dt / (0.025 if large else 0.06))
        value = self.needle_values[key] = old + (value - old) * alpha
        angle = dial.angle(value)
        a = dial.point(dial.radius - (9 if large else 2), angle)
        b = dial.point(dial.radius + (11 if large else 4), angle)
        draw.line((a, b), fill=(242, 237, 249) if not self.colors else self.palette.text,
                  width=10 if large else 2)

    def render_snapshot(self, snapshot: CompositeSnapshot, pressed=False, *, now=None):
        now = snapshot.monotonic if now is None else now
        dt = max(0, min(0.25, now - self.needle_at)) if self.needle_at is not None else 0.25
        self.needle_at = now
        image = self.bases[self.fullscreen].copy()
        if not self.fullscreen:
            from ..wifi_status import indicator
            wifi = indicator()
            key = wifi, time.strftime('%Y-%m-%d %H:%M'), pressed or self.touch_target == 'home'
            if key != self.header_key:
                self.header = chrome(self.theme, child=True, pressed=key[2], show_clock=self.show_clock,
                                     colors=self.colors, wifi=wifi).crop((0, 0, 720, 52))
                self.header_key = key
            image.paste(self.header, (0, 0))
        readings = snapshot.readings
        draw = ImageDraw.Draw(image)
        self.draw_gauges(draw, readings, dt)
        self.draw_throttle_and_vtec(image, draw, readings)
        self.widgets.render(image, readings, now)
        if not self.fullscreen or self.controls_visible:
            self.draw_fullscreen_button(draw)
        return image if self.size == SIZE else image.resize(self.size, Image.Resampling.LANCZOS)

    def draw_gauges(self, draw, readings, dt):
        c = self.palette
        dial = RPM_DIAL[self.fullscreen]
        rpm = readings.get('rpm')
        speed = readings.get('speed_kph')
        self.draw_needle(draw, 'rpm', dial, rpm.value if rpm is not None else None, dt, large=True)
        label(draw, (dial.x, dial.y + 7), f'{speed.value:.0f}' if speed is not None else '—',
              108 if self.fullscreen else 100, c.text if speed is not None else c.muted, weight=700, anchor='ms')
        label(draw, (dial.x + 33, dial.y + 38), 'km/h', 18, c.muted, anchor='lm')
        label(draw, (dial.x + 21, dial.y + 114), f'{rpm.value:.0f}' if rpm is not None else '—',
              36, c.text if rpm is not None else c.muted, weight=700, anchor='rs')
        label(draw, (dial.x + 35, dial.y + 104), 'rpm', 18, c.muted, anchor='lm')

        for (key, name, _, _), dial in zip(TEMPERATURES, TEMP_DIALS[self.fullscreen]):
            row = readings.get(key)
            value = row.value if row is not None else None
            shown = value * 9 / 5 + 32 if value is not None and self.temperature_unit == 'F' else value
            self.draw_needle(draw, key, dial, value, dt)
            label(draw, (dial.x, dial.y - 4), f'{shown:.0f}' if shown is not None else '—',
                  22, c.text if shown is not None else c.muted, weight=700)
            label(draw, (dial.x, dial.y + 15), f'°{self.temperature_unit}', 11, c.muted)
            label(draw, (dial.x, dial.y + dial.radius + 16), name, 13, c.text, weight=600)

    def draw_throttle_and_vtec(self, image, draw, readings):
        c = self.palette
        throttle = readings.get('pedal_percent')
        left, top, right, bottom = THROTTLE_BAR
        draw.rectangle(THROTTLE_BAR, fill=art.blend(c.background, c.panel, 0.45))
        if throttle is not None:
            fill = round((right - left + 1) * min(100, max(0, throttle.value)) / 100)
            if fill:
                draw.rectangle((left, top, left + fill - 1, bottom), fill=c.primary)
        label(draw, (60, 458), 'Throttle', 18, c.text, weight=700, anchor='lm')
        label(draw, (244, 459), '—%' if throttle is None else f'{throttle.value:.0f}%',
              18, c.muted if throttle is None else c.text, weight=700, anchor='lm')

        if (vtec := readings.get('vtec')) is not None:
            _, active, inactive = wordmarks()
            mark = active if vtec.value else inactive
            image.paste(mark, (550, 434), mark)
