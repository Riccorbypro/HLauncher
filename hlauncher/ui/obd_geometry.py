"""Native dashboard drawing geometry and a small supersampled plot layer."""
import math

from PIL import Image, ImageDraw


def bounds(x, y, radius):
    return x - radius, y - radius, x + radius, y + radius


def scaled(coords, scale):
    return tuple(round(coord * scale) for coord in coords)


def point(center, radius, degrees):
    angle = math.radians(degrees)
    return center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)


def circle(draw, scale, center, radius, *, fill=None, outline=None, width=1):
    draw.ellipse(scaled(bounds(*center, radius), scale), fill=fill, outline=outline,
                 width=max(1, round(width * scale)))


def arc(draw, scale, center, radius, start, end, color, width=1):
    if end > start:
        draw.arc(scaled(bounds(*center, radius), scale), start, end,
                 fill=color, width=max(1, round(width * scale)))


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
