"""Colors for the three OBD faces, derived from the launcher accent."""
from colorsys import hls_to_rgb, rgb_to_hls
from dataclasses import dataclass
from functools import lru_cache
import math

from sdk.hlauncher_sdk.palette import PALETTE, normalize_color

from .home_art import blend


RGB = tuple[int, int, int]
PAPER = (245, 246, 252)
THROTTLE = (216, 61, 77)
NEEDLE = (255, 104, 71)
REDLINE = (243, 67, 81)
BLUE_PEDAL = (116, 95, 234)
WARM_GLOW = (186, 34, 77)
COOL_GLOW = (39, 90, 218)
BLUE_MARKERS = {
    'instrument': ((106, 144, 243), (56, 77, 150)),
    'flat': ((180, 183, 219), (112, 105, 162)),
    'sport': ((111, 155, 253), (65, 100, 210)),
}


def accent_rgb(accent: str) -> RGB:
    value = normalize_color(PALETTE.get(accent, accent))
    return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))


def hls(rgb: RGB) -> tuple[float, float, float]:
    return rgb_to_hls(*(channel / 255 for channel in rgb))


def rgb(hue: float, lightness: float, saturation: float) -> RGB:
    return tuple(round(255 * channel) for channel in hls_to_rgb(hue, lightness, saturation))


BLUE = accent_rgb('Blue')


def marker_colors(style: str, accent: RGB) -> tuple[RGB, RGB]:
    reference = BLUE_MARKERS[style]
    if accent == BLUE:
        return reference
    blue_hue, _, blue_sat = hls(BLUE)
    hue, _, sat = hls(accent)
    # Keep the blue mockup's hue offset near blue, and taper it at distant hues.
    closeness = 0.25 + 0.75 * (0.5 + 0.5 * math.cos(math.tau * (hue - blue_hue)))
    colors = []
    for color in reference:
        ref_hue, light, ref_sat = hls(color)
        offset = (ref_hue - blue_hue + 0.5) % 1 - 0.5
        colors.append(rgb((hue + offset * closeness) % 1, light, ref_sat * min(1, sat / blue_sat)))
    return tuple(colors)


def pedal_color(accent: RGB) -> RGB:
    if accent == BLUE:
        return BLUE_PEDAL
    hue, _, saturation = hls(accent)
    _, lightness, blue_saturation = hls(BLUE_PEDAL)
    return rgb(hue, lightness, min(saturation, blue_saturation))


_GLOW_ANCHORS = sorted((hls(accent_rgb(name))[0], color) for name, color in (
    ('Green', COOL_GLOW), ('Blue', WARM_GLOW), ('Red', COOL_GLOW),
))
_GLOW_ANCHORS.append((_GLOW_ANCHORS[0][0] + 1, _GLOW_ANCHORS[0][1]))


def sport_glow(accent: RGB) -> RGB:
    """Interpolate between the approved contrast pairs around the hue wheel."""
    hue, _, saturation = hls(accent)
    if hue < _GLOW_ANCHORS[0][0]:
        hue += 1
    for (start, first), (end, second) in zip(_GLOW_ANCHORS, _GLOW_ANCHORS[1:]):
        if start <= hue <= end:
            progress = (hue - start) / (end - start)
            t = progress * progress * (3 - 2 * progress)
            ah, al, asat = hls(first)
            bh, bl, bsat = hls(second)
            contrast = (ah + ((bh - ah + 0.5) % 1 - 0.5) * t) % 1
            strength = 0.30 + 0.70 * min(1, saturation / 0.64)
            return rgb(contrast, al + (bl - al) * t, (asat + (bsat - asat) * t) * strength)
    return COOL_GLOW


@dataclass(frozen=True)
class DashboardPalette:
    style: str
    tone: RGB
    pedal: RGB
    major: RGB
    minor: RGB
    panel: RGB
    background: RGB
    edge: RGB
    track: RGB
    primary: RGB
    text: RGB
    muted: RGB
    face: RGB
    dial_arc: RGB
    glow: RGB | None

    @property
    def grid(self) -> RGB:
        return blend(self.background, self.edge, 0.28)

    @property
    def highlight(self) -> RGB:
        return blend(self.primary, self.text, 0.45)


@lru_cache(maxsize=24)
def dashboard_palette(style: str, accent: RGB) -> DashboardPalette:
    peak = max(accent)
    tone = tuple(round(220 * channel / peak) for channel in accent) if peak else (85, 85, 85)
    major, minor = marker_colors(style, accent)
    if style == 'instrument':
        face = blend((16, 18, 28), tone, 0.09)
        return DashboardPalette(
            style, tone, pedal_color(accent), major, minor,
            panel=blend((15, 19, 32), tone, 0.10), background=blend((13, 16, 27), tone, 0.05),
            edge=blend((111, 119, 141), tone, 0.30), track=blend((53, 61, 86), tone, 0.38),
            primary=blend(tone, (213, 224, 248), 0.24), text=(235, 240, 254),
            muted=blend(tone, (190, 203, 228), 0.80), face=face, dial_arc=blend(face, tone, 0.68),
            glow=None,
        )
    if style == 'flat':
        if accent == BLUE:
            return DashboardPalette(
                style, tone, pedal_color(accent), major, minor,
                panel=(17, 17, 26), background=(15, 15, 24), edge=(73, 69, 103),
                track=(61, 52, 101), primary=(108, 89, 192), text=(234, 231, 250),
                muted=(174, 165, 207), face=(17, 17, 24), dial_arc=(91, 77, 170), glow=None,
            )
        face = blend((16, 16, 24), tone, 0.035)
        edge = blend((63, 61, 77), tone, 0.28)
        return DashboardPalette(
            style, tone, pedal_color(accent), major, minor,
            panel=face, background=blend((15, 15, 23), tone, 0.03), edge=edge,
            track=blend((53, 51, 68), tone, 0.24), primary=blend(tone, (199, 206, 231), 0.20),
            text=(234, 231, 250), muted=blend(tone, (180, 183, 209), 0.82),
            face=face, dial_arc=blend(edge, tone, 0.52), glow=None,
        )
    face = blend((17, 16, 29), tone, 0.10)
    return DashboardPalette(
        style, tone, pedal_color(accent), major, minor,
        panel=blend((19, 18, 29), tone, 0.09), background=blend((16, 15, 23), tone, 0.05),
        edge=blend((61, 58, 81), tone, 0.49), track=blend((46, 43, 63), tone, 0.30),
        primary=blend(tone, (205, 209, 244), 0.22), text=(243, 242, 254),
        muted=blend(tone, (205, 210, 232), 0.79), face=face, dial_arc=blend(face, tone, 0.72),
        glow=sport_glow(accent),
    )
