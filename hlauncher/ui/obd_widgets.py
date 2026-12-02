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

ASSETS = Path(__file__).parent / 'assets' / 'obd'
ACCEL_CENTER = (447, 311)
ACCEL_RADIUS = 77
ACCEL_SCALE_G = 0.75
IMA_BAR = (535, 255, 683, 262)
IMA_ZERO = 590
IMA_REGEN_LIMIT_KW = 9
IMA_BOOST_LIMIT_KW = 15
REGEN = (73, 201, 121)
CHART = (562, 339, 688, 382)


@dataclass(frozen=True)
class WidgetColors:
    panel: tuple[int, int, int]
    background: tuple[int, int, int]
    edge: tuple[int, int, int]
    text: tuple[int, int, int]
    muted: tuple[int, int, int]
    primary: tuple[int, int, int]

    @property
    def grid(self):
        return blend(self.background, self.edge, 0.28)

    @property
    def highlight(self):
        return blend(self.primary, self.text, 0.45)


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


class PlotLayer:
    """Supersample only the moving plot, keeping the 30 FPS frame small."""

    scale = 2

    def __init__(self, box):
        left, top, right, bottom = box
        self.origin = left, top
        self.size = right - left, bottom - top
        self.layer = Image.new('RGBA', scaled(self.size, self.scale))
        self.draw = ImageDraw.Draw(self.layer)

    def point(self, x, y):
        return scaled((x - self.origin[0], y - self.origin[1]), self.scale)

    def dot(self, x, y, radius, color):
        self.draw.ellipse(bounds(*self.point(x, y), radius * self.scale), fill=color)

    def paste(self, image):
        layer = self.layer.resize(self.size, Image.Resampling.LANCZOS)
        image.paste(layer, self.origin, layer)


def acceleration_point(x_g: float, y_g: float) -> tuple[float, float]:
    """Positive axes point right and up. Clamp radially, preserving direction."""
    scale = (ACCEL_RADIUS - 8) / max(ACCEL_SCALE_G, math.hypot(x_g, y_g))
    return ACCEL_CENTER[0] + x_g * scale, ACCEL_CENTER[1] - y_g * scale


def bounds(x, y, radius):
    return x - radius, y - radius, x + radius, y + radius


def scaled(coords, scale):
    return tuple(round(coord * scale) for coord in coords)


def label(draw, xy, text, size, fill, *, weight=400, anchor='mm'):
    draw.text(xy, text, font=font(size, weight), fill=fill, anchor=anchor)


@lru_cache(maxsize=1)
def wordmarks():
    with Image.open(ASSETS / 'ima.png') as f:
        ima = f.convert('RGBA')
    with Image.open(ASSETS / 'vtec.png') as f:
        vtec = f.convert('RGBA')
    off = vtec.convert('L').point(lambda value: round(35 + 0.47 * value))
    muted = Image.merge('RGBA', (off, off, off, vtec.getchannel('A')))
    return ima, vtec, muted


def _contour(draw, top, bottom, fill, edge, scale):
    """Panels share a cutout concentric with the acceleration gauge."""
    cx, cy = ACCEL_CENTER
    radius, corner, right = ACCEL_RADIUS + 8, 10, 697
    path = [(cx + math.sqrt(radius**2 - (y - cy)**2), y) for y in range(bottom, top - 1, -1)]
    for yy, angles in ((top + corner, range(-90, 1, 5)), (bottom - corner, range(0, 91, 5))):
        path.extend((right - corner + corner * math.cos(math.radians(angle)),
                     yy + corner * math.sin(math.radians(angle))) for angle in angles)
    path = [scaled(xy, scale) for xy in path]
    draw.polygon(path, fill=fill)
    draw.line(path + [path[0]], fill=edge, width=scale, joint='curve')


class HybridWidgets:
    def __init__(self, colors: WidgetColors, acceleration_seconds: int, battery_seconds: int):
        self.colors = colors
        self.acceleration = History(acceleration_seconds)
        self.charge = History(battery_seconds)

    def draw_static(self, draw, scale):
        c = self.colors
        panel_fill = blend(c.background, c.panel, 0.4)
        for top, bottom in ((227, 284), (293, 390)):
            _contour(draw, top, bottom, panel_fill, blend(c.background, c.edge, 0.42), scale)

        x, y = ACCEL_CENTER
        r = ACCEL_RADIUS
        draw.ellipse(scaled(bounds(x, y, r), scale), fill=c.panel,
                     outline=blend(c.background, c.edge, 0.7), width=round(1.4 * scale))
        for radius in (26, 51):
            draw.ellipse(scaled(bounds(x, y, radius), scale), outline=c.grid, width=scale)
        axis = blend(c.background, c.edge, 0.42)
        draw.line(scaled((x - r + 6, y, x + r - 6, y), scale), fill=axis, width=scale)
        draw.line(scaled((x, y - r + 6, x, y + r - 6), scale), fill=axis, width=scale)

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
        label(pen, (563, 245), reading, 24, c.text if power is not None else c.muted,
              weight=700, anchor='rs')
        label(pen, (570, 245), 'kW', 14, c.muted, weight=600, anchor='ls')
        ima, _, _ = wordmarks()
        image.paste(ima, (610, 235), ima)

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
        label(pen, (left, 274), 'REGEN', 10, c.muted, weight=600, anchor='lm')
        label(pen, (right, 274), 'BOOST', 10, c.muted, weight=600, anchor='rm')

    def draw_charge(self, image, pen, now, voltage, soc):
        c = self.colors
        label(pen, (562, 321), '— V' if voltage is None else f'{voltage.value:.1f} V', 14,
              c.text if voltage is not None else c.muted, weight=700, anchor='ls')
        label(pen, (684, 321), '—%' if soc is None else f'{soc.value:.0f}%', 24,
              c.text if soc is not None else c.muted, weight=700, anchor='rs')
        left, top, right, bottom = CHART
        for level, y in (('75%', top), ('40%', bottom)):
            label(pen, (left - 3, y), level, 10, c.muted, anchor='rm')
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
