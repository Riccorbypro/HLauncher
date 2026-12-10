"""Native-size IMA, state-of-charge, and acceleration widgets."""
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path

from PIL import Image, ImageDraw
from sdk.hlauncher_sdk.fonts import font
from sdk.hlauncher_sdk.obd import ACCEL_FIELDS, Reading

from .home_art import blend
from .obd_digits import number
from .obd_geometry import PlotLayer, arc, bounds, circle, point, scaled
from .obd_palette import DashboardPalette, PAPER

ASSETS = Path(__file__).parent / 'assets' / 'obd'
ACCEL_CENTER = (456, 339)
ACCEL_RADIUS = 77
ACCEL_SCALE_G = 0.75
IMA_BAR = (544, 283, 692, 290)
IMA_ZERO = 599
IMA_REGEN_LIMIT_KW = 9
IMA_BOOST_LIMIT_KW = 15
REGEN = (73, 201, 121)
CHART = (571, 367, 697, 410)


@dataclass(frozen=True)
class Sample:
    at: float
    value: tuple[float, ...]
    starts_run: bool


class History:
    """Append actual source samples once and break the line across outages."""

    def __init__(self, seconds: int):
        self.seconds = seconds
        self.samples: deque[Sample] = deque()
        self._last_at: float | None = None
        self._interrupted = True

    def update(self, now: float, reading: Reading | None, *values: float):
        if reading is None:
            self._interrupted = True
        elif self._last_at is None or reading.monotonic > self._last_at:
            sampled = reading.monotonic
            gap = self._last_at is None or sampled - self._last_at >= reading.max_age_seconds
            self.samples.append(Sample(sampled, values, gap or self._interrupted))
            self._last_at = sampled
            self._interrupted = False
        while self.samples and now - self.samples[0].at >= self.seconds:
            self.samples.popleft()

    def runs(self):
        run = []
        for sample in self.samples:
            if sample.starts_run and run:
                yield run
                run = []
            run.append(sample)
        if run:
            yield run


def acceleration_point(x_g: float, y_g: float) -> tuple[float, float]:
    """Positive axes point right and up. Clamp radially, preserving direction."""
    scale = (ACCEL_RADIUS - 8) / max(ACCEL_SCALE_G, math.hypot(x_g, y_g))
    return ACCEL_CENTER[0] + x_g * scale, ACCEL_CENTER[1] - y_g * scale


def label(draw, xy, text, size, fill, *, weight=400, anchor='mm'):
    draw.text(xy, text, font=font(size, weight), fill=fill, anchor=anchor)


@lru_cache(maxsize=1)
def ima_wordmark():
    with Image.open(ASSETS / 'ima.png') as logo:
        return logo.convert('RGBA')


def _contour(top, bottom, right, cut, corner):
    """Panels share a cutout concentric with the acceleration gauge."""
    cx, cy = ACCEL_CENTER
    path = [(cx + math.sqrt(max(0, cut**2 - (y - cy)**2)), y)
            for y in range(bottom, top - 1, -1)]
    for yy, angles in ((top + corner, range(-90, 1, 5)), (bottom - corner, range(0, 91, 5))):
        path.extend((right - corner + corner * math.cos(math.radians(angle)),
                     yy + corner * math.sin(math.radians(angle))) for angle in angles)
    return path


def _stroke(draw, scale, path, ink, width):
    draw.line([scaled(p, scale) for p in path], fill=ink,
              width=max(1, round(width * scale)), joint='curve')


class HybridWidgets:
    def __init__(self, colors: DashboardPalette, acceleration_seconds: int, battery_seconds: int):
        self.colors = colors
        self.acceleration = History(acceleration_seconds)
        self.charge = History(battery_seconds)

    def draw_static(self, draw, scale):
        c = self.colors
        for top, bottom in ((255, 312), (321, 418)):
            path = _contour(top, bottom, 706, 85, 10)
            draw.polygon([scaled(p, scale) for p in path], fill=c.background)
            _stroke(draw, scale, path + [path[0]], c.edge, 1.15)
            if c.style != 'flat':
                inset = _contour(top + 2, bottom - 2, 704, 87, 8)
                _stroke(draw, scale, inset + [inset[0]], blend(c.background, c.track, 0.70), 0.65)

        center = ACCEL_CENTER
        x, y = center
        circle(draw, scale, center, ACCEL_RADIUS, fill=c.panel, outline=c.edge, width=1.1)
        if c.style == 'instrument':
            circle(draw, scale, center, 74.5, outline=blend(c.panel, c.edge, 0.50), width=0.8)
            arc(draw, scale, center, 76, 208, 327, blend(c.edge, PAPER, 0.38), 0.8)
        elif c.style == 'sport':
            for r in range(74, 57, -1):
                fill = blend(c.panel, c.tone, 0.25 * math.exp(-((r - 73) / 7)**2))
                circle(draw, scale, center, r, fill=fill)
            arc(draw, scale, center, 75, 195, 417, c.edge, 1.1)

        grid = blend(c.panel, c.track, 0.53)
        for radius in (25, 49):
            circle(draw, scale, center, radius, outline=grid, width=0.85)
        axis = blend(c.panel, c.edge, 0.49)
        _stroke(draw, scale, ((x - 69, y), (x + 69, y)), axis, 1)
        _stroke(draw, scale, ((x, y - 69), (x, y + 69)), axis, 1)
        for angle in range(0, 360, 45):
            major = angle % 90 == 0
            if not major and c.style == 'flat':
                continue
            marks = (point(center, 69 if major else 70, angle), point(center, 72, angle))
            _stroke(draw, scale, marks, c.major if major else c.minor, 1.2 if major else 0.8)

    @property
    def numeral_lean(self):
        return {'instrument': 0.12, 'flat': 0.10, 'sport': 0.15}[self.colors.style]

    def render(self, image, readings, now):
        pen = ImageDraw.Draw(image)
        x, y = (readings.get(key) for key in ACCEL_FIELDS)
        if x is not None and y is not None:
            self.acceleration.update(now, x, x.value, y.value)
        else:
            self.acceleration.update(now, None)
        soc = readings.get('soc_percent')
        if soc is not None:
            self.charge.update(now, soc, soc.value)
        else:
            self.charge.update(now, None)
        self.draw_acceleration(image, pen, now, available=x is not None and y is not None)
        self.draw_power(image, pen, readings.get('power_kw'))
        self.draw_charge(image, pen, now, readings.get('voltage_v'), soc)

    def draw_acceleration(self, image, pen, now, *, available: bool):
        c = self.colors
        cx, cy = ACCEL_CENTER
        if self.acceleration.samples:
            plot = PlotLayer(bounds(cx, cy, ACCEL_RADIUS + 2))
            for run in self.acceleration.runs():
                previous = None
                for sample in run:
                    x, y = acceleration_point(*sample.value)
                    fade = max(0, 1 - (now - sample.at) / self.acceleration.seconds)
                    color = (*c.highlight, round(210 * fade))
                    point = plot.point(x, y)
                    if previous is not None:
                        plot.draw.line((previous, point), fill=color, width=2 * plot.scale)
                    elif len(run) == 1:
                        plot.dot(x, y, 1, color)
                    previous = point
            if available:
                x, y = acceleration_point(*self.acceleration.samples[-1].value)
                for radius, color in ((8, (*c.primary, 110)), (5, c.highlight), (3, c.text)):
                    plot.dot(x, y, radius, color)
            plot.paste(image)
        label(pen, (cx + 65, cy - 9), 'X', 10, c.muted, weight=700)
        label(pen, (cx + 10, cy - 64), 'Y', 10, c.muted, weight=700)
        if not available:
            label(pen, (cx, cy + 16), 'Unavailable', 11, c.muted)

    def draw_power(self, image, pen, power):
        c = self.colors
        value = power.value if power is not None else None
        sign = '−' if value is not None and value < 0 else '+' if value else ''
        reading = '—' if value is None else f'{sign}{abs(value):.1f}'
        number(image, (572, 273), reading, 18, c.text if power is not None else c.muted,
               anchor='rs', lean=self.numeral_lean)
        label(pen, (579, 273), 'kW', 14, c.muted, weight=600, anchor='ls')
        ima = ima_wordmark()
        image.paste(ima, (619, 263), ima)

        left, top, right, bottom = IMA_BAR
        pen.rectangle(IMA_BAR, fill=c.grid)
        if value is not None and value < 0:
            end = IMA_ZERO - round((IMA_ZERO - left) * min(1, -value / IMA_REGEN_LIMIT_KW))
            if end < IMA_ZERO:
                pen.rectangle((end, top, IMA_ZERO - 1, bottom), fill=REGEN)
        elif value is not None and value > 0:
            end = IMA_ZERO + round((right - IMA_ZERO) * min(1, value / IMA_BOOST_LIMIT_KW))
            if end > IMA_ZERO:
                pen.rectangle((IMA_ZERO + 1, top, end, bottom), fill=c.primary)
        pen.line((IMA_ZERO, top - 2, IMA_ZERO, bottom + 3), fill=c.edge)
        label(pen, (left, 302), 'REGEN', 10, c.muted, weight=600, anchor='lm')
        label(pen, (right, 302), 'BOOST', 10, c.muted, weight=600, anchor='rm')

    def draw_charge(self, image, pen, now, voltage, soc):
        c = self.colors
        number(image, (571, 349), '— V' if voltage is None else f'{voltage.value:.1f} V', 11,
               c.text if voltage is not None else c.muted, anchor='ls', lean=self.numeral_lean)
        number(image, (693, 349), '—%' if soc is None else f'{soc.value:.0f}%', 18,
               c.text if soc is not None else c.muted, anchor='rs', lean=self.numeral_lean)
        left, top, right, bottom = CHART
        for level, y in (('75%', top), ('40%', bottom)):
            number(image, (left - 3, y), level, 8, c.muted, anchor='rm', lean=self.numeral_lean)
            pen.line((left, y, right, y), fill=c.grid)
        middle = (top + bottom) // 2
        pen.line((left, middle, right, middle), fill=c.grid)
        if not self.charge.samples:
            label(pen, ((left + right) // 2, middle + 4), 'SOC unavailable', 10, c.muted)
            return
        plot = PlotLayer((left - 3, top - 3, right + 4, bottom + 4))
        for run in self.charge.runs():
            points = [(right - (right - left) * (now - sample.at) / self.charge.seconds,
                       bottom - (bottom - top) * min(1, max(0, (sample.value[0] - 40) / 35)))
                      for sample in run]
            coordinates = [plot.point(*point) for point in points]
            if len(points) > 1:
                plot.draw.polygon([*coordinates, plot.point(points[-1][0], bottom),
                                   plot.point(points[0][0], bottom)], fill=(*c.highlight, 42))
                plot.draw.line(coordinates, fill=c.highlight, width=2 * plot.scale, joint='curve')
            else:
                plot.dot(*points[0], 1, c.highlight)
        if soc is not None:
            latest = self.charge.samples[-1]
            if latest.at == soc.monotonic:
                plot.dot(*points[-1], 2.5, c.text)
        plot.paste(image)
