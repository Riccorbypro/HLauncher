"""Cached dial artwork and three swipeable pages of KTuner telemetry."""
import math
from PIL import Image, ImageDraw
import numpy as np
from hlauncher_sdk.fonts import font
from hlauncher_sdk.theme import load_accent

# key, label, unit, low, high, decimal places
PAGES = (
    ('Engine', (
        ('rpm', 'Engine RPM', 'rpm', 0, 8000, 0),
        ('map_kpa', 'Manifold pressure', 'kPa abs', 0, 120, 1),
        ('throttle_pct', 'Throttle plate', '%', 0, 100, 1),
        ('coolant_c', 'Coolant', '°C', -20, 120, 0),
        ('intake_c', 'Intake air', '°C', -20, 100, 0),
        ('battery_v', 'Battery', 'V', 8, 16, 1),
    )),
    ('Drive & mixture', (
        ('speed_kph', 'Vehicle speed', 'km/h', 0, 240, 0),
        ('ignition_deg', 'Ignition advance', '°', -20, 60, 1),
        ('gear', 'Reported gear', '', 0, 6, 0),
        ('lambda', 'Wideband lambda', 'λ', 0.6, 2, 3),
        ('afr_gasoline', 'Gasoline AFR', 'AFR', 9, 30, 2),
    )),
    ('Fuel & knock', (
        ('stft_pct', 'Short-term trim', '%', -30, 30, 1),
        ('ltft_pct', 'Long-term trim', '%', -30, 30, 1),
        ('knock_retard_deg', 'Knock retard', '°', 0, 20, 1),
        ('knock_control', 'Knock control', 'ratio', 0, 1.5, 3),
    )),
)
TEXT = '#f3f3f3'
MUTED = '#9a9fa7'


def point(cx, cy, radius, degrees):
    angle = math.radians(degrees)
    return cx + radius * math.cos(angle), cy + radius * math.sin(angle)


def encode(image):
    rgb = np.asarray(image, dtype=np.uint16)
    packed = ((rgb[:, :, 0] >> 3) << 11) | ((rgb[:, :, 1] >> 2) << 5) | (rgb[:, :, 2] >> 3)
    return packed.astype('<u2').tobytes()


class Dashboard:
    def __init__(self, width, height):
        self.width, self.height = width, height
        self.accent = load_accent()
        self.page = 0
        self.start = None
        self.last = None
        self.pointer = None
        self.layouts = []
        self.bases = []
        for title, fields in PAGES:
            centers = [(x, y, 72) for y in (145, 346) for x in (120, 360, 600)]
            if len(fields) == 4:
                centers = [(x, y, 76) for y in (145, 346) for x in (215, 505)]
            self.layouts.append(centers)
            image = Image.new('RGB', (720, 480), '#090b0e')
            draw = ImageDraw.Draw(image)
            draw.line((0, 50, 720, 50), fill='#282c32')
            draw.line([(25, 16), (15, 25), (25, 34)], fill=TEXT, width=3)
            draw.text((37, 25), 'Back', font=font(19), fill=TEXT, anchor='lm')
            draw.text((112, 25), 'KTuner', font=font(25, 700), fill=TEXT, anchor='lm')
            for field, (cx, cy, radius) in zip(fields, centers):
                draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), fill='#11151a')
                bounds = (cx-radius+3, cy-radius+3, cx+radius-3, cy+radius-3)
                draw.arc(bounds, 135, 405, fill='#454b55', width=3)
                for tick in range(19):
                    angle = 135 + 270 * tick / 18
                    major = tick % 3 == 0
                    draw.line((*point(cx, cy, radius-9, angle),
                               *point(cx, cy, radius-(18 if major else 13), angle)),
                              fill='#b1b6be' if major else '#515863', width=2 if major else 1)
                draw.text((cx, cy+radius+16), field[1], font=font(18), fill=TEXT, anchor='mm')
            draw.line((16, 448, 704, 448), fill='#282c32')
            draw.line([(34, 457), (27, 464), (34, 471)], fill=MUTED, width=2)
            draw.line([(686, 457), (693, 464), (686, 471)], fill=MUTED, width=2)
            draw.text((76, 464), title, font=font(16), fill=MUTED, anchor='lm')
            self.bases.append(image)

    def touch(self, contact):
        action = contact.get('action')
        if action == 'down' and self.pointer is None:
            self.pointer = contact.get('id', 0)
            if contact.get('x_px') is not None:
                self.start = self.last = (contact['x_px'] * 720 / self.width,
                                          contact['y_px'] * 480 / self.height)
            return None
        if self.pointer is None or contact.get('id', 0) != self.pointer:
            return None
        if contact.get('x_px') is not None:
            self.last = (contact['x_px'] * 720 / self.width,
                         contact['y_px'] * 480 / self.height)
        if action != 'up':
            return None
        start, end = self.start, self.last
        self.cancel()
        if start is None or end is None:
            return None
        dx, dy = end[0] - start[0], end[1] - start[1]
        if abs(dx) > 55 and abs(dx) > abs(dy) * 1.3:
            self.page = (self.page + (1 if dx < 0 else -1)) % len(PAGES)
            return 'page'
        if math.hypot(dx, dy) < 25:
            if start[0] < 98 and start[1] < 50 and end[0] < 98 and end[1] < 50:
                return 'home'
            if start[1] > 448 and end[1] > 448:
                if end[0] < 65:
                    self.page = (self.page - 1) % len(PAGES)
                elif end[0] > 655:
                    self.page = (self.page + 1) % len(PAGES)
                else:
                    return None
                return 'page'
        return None

    def cancel(self):
        self.start = self.last = self.pointer = None

    def render(self, values, status, hz):
        image = self.bases[self.page].copy()
        draw = ImageDraw.Draw(image)
        connected = bool(values)
        label = f'USB  {hz:.0f} Hz' if status == 'Connected' else status[:38]
        draw.text((702, 25), label, font=font(17), fill=self.accent if connected else MUTED, anchor='rm')
        for field, (cx, cy, radius) in zip(PAGES[self.page][1], self.layouts[self.page]):
            key, _, unit, low, high, digits = field
            value = values.get(key) if connected else None
            if value is not None:
                fraction = max(0, min(1, (value-low) / (high-low)))
                angle = 135 + 270 * fraction
                draw.line((*point(cx, cy, radius-6, angle), *point(cx, cy, radius+2, angle)),
                          fill=self.accent, width=6)
                text = f'{value:.{digits}f}'
            else:
                text = '—'
            draw.text((cx, cy-7), text, font=font(34 if len(text) < 6 else 28, 700),
                      fill=TEXT if value is not None else MUTED, anchor='mm')
            draw.text((cx, cy+25), unit, font=font(17), fill=MUTED, anchor='mm')
        for page in range(len(PAGES)):
            x = 568 + page * 25
            draw.ellipse((x-4, 460, x+4, 468), fill=self.accent if page == self.page else '#434953')
        if (self.width, self.height) != (720, 480):
            image = image.resize((self.width, self.height), Image.Resampling.BILINEAR)
        return image
