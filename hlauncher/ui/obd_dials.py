"""The tachometer and temperature instruments for the OBD dashboard."""
from dataclasses import dataclass
from functools import lru_cache
import math

from PIL import Image, ImageDraw

from .home_art import blend
from .obd_digits import number, slanted_label
from .obd_palette import DashboardPalette, NEEDLE, PAPER, REDLINE, THROTTLE
from .obd_geometry import PlotLayer, arc, bounds, circle, point, scaled


START = 135
SWEEP = 270
END = START + SWEEP
RPM_MAX = 8000
RPM_REDLINE = 6800
TACH_CENTER = (196, 258)
TACH_SCALE = 1.18
TACH_RADIUS = 184
INPUT_START, INPUT_END = 59, 121
INPUT_RADII = (143 * TACH_SCALE, 133 * TACH_SCALE)
INPUT_TRACK = (35, 35, 54)
PEDAL_WIDTH = 3 * TACH_SCALE


def dial_angle(value, lo, hi):
    return START + SWEEP * min(1, max(0, (value - lo) / (hi - lo)))


def bar(draw, scale, center, angle, inner, outer, inner_width, outer_width, color, *, beveled=False):
    """Draw a radial, optionally chamfered taper."""
    theta = math.radians(angle)
    u = math.cos(theta), math.sin(theta)
    v = -u[1], u[0]

    def coord(radius, side):
        return scaled((center[0] + radius * u[0] + side * v[0],
                       center[1] + radius * u[1] + side * v[1]), scale)

    a, b = inner_width / 2, outer_width / 2
    if beveled:
        bevel = min((outer - inner) / 4, outer_width * 0.26)
        path = [coord(inner, -a + bevel), coord(inner + bevel, -a),
                coord(outer - bevel, -b), coord(outer, -b + bevel),
                coord(outer, b - bevel), coord(outer - bevel, b),
                coord(inner + bevel, a), coord(inner, a - bevel)]
    else:
        path = [coord(inner, -a), coord(outer, -b), coord(outer, b), coord(inner, a)]
    draw.polygon(path, fill=color)


def tach_bar(draw, scale, angle, inner, outer, inner_width, outer_width, color, *, beveled=False):
    bar(draw, scale, TACH_CENTER, angle, inner * TACH_SCALE, outer * TACH_SCALE,
        inner_width * TACH_SCALE, outer_width * TACH_SCALE, color, beveled=beveled)


def tach_arc(draw, scale, radius, start, end, color, width=1):
    arc(draw, scale, TACH_CENTER, radius * TACH_SCALE, start, end, color, width * TACH_SCALE)


def tach_circle(draw, scale, radius, **paint):
    circle(draw, scale, TACH_CENTER, radius * TACH_SCALE, **paint)


def _tach_ticks(draw, scale, c):
    for rpm in range(0, RPM_MAX + 1, 100):
        angle = dial_angle(rpm, 0, RPM_MAX)
        major = rpm % 1000 == 0
        half = rpm % 1000 == 500
        red = rpm >= RPM_REDLINE
        ink = REDLINE if red else c.major if major else c.minor
        if c.style == 'instrument':
            if major:
                tach_bar(draw, scale, angle, 125, 149, 3.8, 6.8, ink, beveled=True)
                tach_bar(draw, scale, angle, 134, 148, 1.2, 2.1, blend(ink, PAPER, 0.46), beveled=True)
            else:
                tach_bar(draw, scale, angle, 137 if half else 140, 148,
                         1.7 if half else 1.05, 3 if half else 1.7, ink, beveled=True)
        elif c.style == 'flat':
            tach_bar(draw, scale, angle, 125 if major else 138 if half else 142, 146,
                     2 if major else 0.8, 3.8 if major else 1.55 if half else 1.1, ink)
        else:
            tach_bar(draw, scale, angle, 123 if major else 134 if half else 139, 147,
                     2.7 if major else 1.1, 7.5 if major else 3 if half else 2, ink, beveled=True)
            if major:
                tach_bar(draw, scale, angle, 143, 149, 2.5, 5, blend(ink, PAPER, 0.25), beveled=True)


def draw_tach_face(draw, scale, c: DashboardPalette):
    machined = c.style != 'flat'
    tach_circle(draw, scale, 156, fill=c.face,
                outline=(95, 96, 121) if machined else (66, 66, 86), width=1.15)
    if machined:
        tach_circle(draw, scale, 153, outline=(30, 32, 50), width=2)
        tach_arc(draw, scale, 154, 218, 327, (132, 133, 163), 0.75)
        tach_arc(draw, scale, 154, 21, 158, (32, 33, 51), 0.8)
    if c.glow is not None:
        for r in range(152, 74, -1):
            inner = 0.34 * math.exp(-((r - 84) / 15) ** 2)
            outer = 0.13 * math.exp(-((r - 147) / 8) ** 2)
            tach_circle(draw, scale, r, fill=blend(blend(c.face, c.glow, inner), c.tone, outer))

    rim_radius = {'instrument': 150, 'flat': 152, 'sport': 151}[c.style]
    redline = dial_angle(RPM_REDLINE, 0, RPM_MAX)
    tach_arc(draw, scale, rim_radius, START, redline, c.dial_arc, 1.2)
    tach_arc(draw, scale, rim_radius, redline, END, REDLINE, 1.55)
    _tach_ticks(draw, scale, c)
    for radius in INPUT_RADII:
        arc(draw, scale, TACH_CENTER, radius, INPUT_START, INPUT_END, INPUT_TRACK, PEDAL_WIDTH)

    if c.style == 'instrument':
        tach_circle(draw, scale, 75, fill=(14, 16, 27),
                    outline=blend(c.tone, (142, 145, 173), 0.48), width=1.3)
        tach_circle(draw, scale, 71, fill=(10, 11, 18), outline=blend((27, 28, 41), c.tone, 0.24))
    elif c.style == 'flat':
        pod = blend((16, 16, 25), c.panel, 0.5)
        tach_circle(draw, scale, 76, fill=pod, outline=blend(pod, c.edge, 0.58), width=0.85)
    elif c.glow is not None:
        glow = c.glow
        tach_circle(draw, scale, 78, fill=blend((15, 14, 25), glow, 0.35),
                    outline=blend(glow, (235, 192, 220), 0.10), width=1.7)
        tach_arc(draw, scale, 78, 26, 151, blend(glow, (246, 215, 240), 0.21), 2.1)
        tach_circle(draw, scale, 73, fill=(11, 11, 21), outline=blend((23, 23, 38), glow, 0.48), width=1.1)


@lru_cache(maxsize=8)
def tach_labels(style: str):
    """Keep dial labels above the moving needle, including when it crosses a digit."""
    left, top, right, bottom = bounds(*TACH_CENTER, TACH_RADIUS)
    layer = Image.new('RGBA', (right - left, bottom - top))
    center = TACH_RADIUS, TACH_RADIUS
    radius, height, lean = {
        'instrument': (110, 21, 0.12), 'flat': (108, 20, 0.10), 'sport': (108, 22, 0.15),
    }[style]
    for index in range(9):
        xy = point(center, radius * TACH_SCALE, dial_angle(index * 1000, 0, RPM_MAX))
        number(layer, xy, str(index), height, PAPER, lean=lean)
    slanted_label(layer, (center[0], center[1] + 118), '×1000 r/min', 13,
                  (193, 192, 217), weight=650)
    return (left, top), layer


@lru_cache(maxsize=48)
def _needle_overlay(angle, style):
    root = {'instrument': 75, 'flat': 76, 'sport': 78}[style]
    tip = {'instrument': 144, 'flat': 143, 'sport': 145}[style]
    ax, ay = point(TACH_CENTER, root * TACH_SCALE, angle)
    bx, by = point(TACH_CENTER, (tip + 2) * TACH_SCALE, angle)
    plot = PlotLayer((math.floor(min(ax, bx)) - 7, math.floor(min(ay, by)) - 7,
                      math.ceil(max(ax, bx)) + 8, math.ceil(max(ay, by)) + 8))
    center = TACH_CENTER[0] - plot.origin[0], TACH_CENTER[1] - plot.origin[1]
    for end, start_width, end_width, color in (
        (tip + 2, 8, 4.8, (11, 9, 16)), (tip, 6.6, 2.7, NEEDLE),
        (tip - 1, 1.9, 0.95, (255, 183, 136)),
    ):
        bar(plot.draw, plot.scale, center, angle, root * TACH_SCALE, end * TACH_SCALE,
            start_width * TACH_SCALE, end_width * TACH_SCALE, color, beveled=True)
    return plot.origin, plot.layer.resize(plot.size, Image.Resampling.LANCZOS)


def draw_tach_needle(image, rpm, style):
    if rpm is not None:
        angle = round(dial_angle(rpm, 0, RPM_MAX) * 4) / 4
        origin, overlay = _needle_overlay(angle, style)
        image.paste(overlay, origin, overlay)


@lru_cache(maxsize=16)
def position_overlay(pedal: int, throttle: int, pedal_color):
    """Only span the lower arcs so a new sample does not re-render the entire face."""
    x, y = TACH_CENTER
    radius = INPUT_RADII[0]
    extent = math.ceil(radius * math.cos(math.radians(INPUT_START)))
    top = y + math.floor(INPUT_RADII[1] * math.sin(math.radians(INPUT_START))) - 5
    plot = PlotLayer((x - extent - 5, top, x + extent + 6, y + math.ceil(radius) + 4))
    center = x - plot.origin[0], y - plot.origin[1]
    for track, value, color in zip(INPUT_RADII, (pedal, throttle), (pedal_color, THROTTLE)):
        start = INPUT_END - (INPUT_END - INPUT_START) * value / 100
        arc(plot.draw, plot.scale, center, track, start, INPUT_END, color, PEDAL_WIDTH)
    return plot.origin, plot.layer.resize(plot.size, Image.Resampling.LANCZOS)


@dataclass(frozen=True)
class TempDial:
    key: str
    label: str
    x: int
    lo: int
    hi: int
    y: int = 160
    radius: int = 35

    @property
    def center(self):
        return self.x, self.y


TEMP_DIALS = (
    TempDial('cvt_c', 'Transmission', 445, 20, 120),
    TempDial('coolant_c', 'Engine', 543, 20, 120),
    TempDial('intake_c', 'Intake', 641, -20, 85),
)


def draw_temp_face(draw, scale, dial: TempDial, c):
    center = dial.center
    circle(draw, scale, center, 35, fill=c.panel, outline=c.edge, width=1.15)
    if c.style == 'instrument':
        circle(draw, scale, center, 32.9, outline=blend(c.panel, c.edge, 0.49), width=0.8)
        arc(draw, scale, center, 34, 210, 328, blend(c.edge, PAPER, 0.42), 0.8)
    elif c.style == 'sport':
        for radius in range(33, 22, -1):
            fill = blend(c.panel, c.tone, 0.25 * math.exp(-((radius - 30) / 3.7) ** 2))
            circle(draw, scale, center, radius, fill=fill)
        arc(draw, scale, center, 34, 206, 404, c.edge)
    arc(draw, scale, center, 31, START, END, c.track, 1.7)
    for step in range(17):
        angle = START + SWEEP * step / 16
        major = step % 4 == 0
        start = point(center, 26.3 if major else 28.5, angle)
        end = point(center, 30.4, angle)
        width = 1.55 if major and c.style != 'flat' else 1 if major else 0.65
        draw.line([scaled(start, scale), scaled(end, scale)], fill=c.major if major else c.minor,
                  width=max(1, round(width * scale)))


def draw_temp_needle(draw, dial, value):
    if value is None:
        return
    angle = dial_angle(value, dial.lo, dial.hi)
    draw.line((point(dial.center, 28, angle), point(dial.center, 35, angle)), fill=NEEDLE, width=2)
