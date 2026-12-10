"""Original CR-Z-inspired numeral outlines for the OBD dial and readouts."""
from functools import lru_cache
import math

from PIL import Image, ImageDraw
from sdk.hlauncher_sdk.fonts import font


SUPERSAMPLE = 3

# Squared dial numerals. Additional contours in each numeral cut out counters.
OUTLINES = {
    '0': (43, [[(8,0),(35,0),(43,8),(43,51),(35,60),(8,60),(0,52),(0,8)],
               [(11,9),(9,12),(9,48),(12,51),(31,51),(34,48),(34,12),(31,9)]]),
    '1': (27, [[(12,0),(25,0),(25,60),(15,60),(15,11),(5,16),(2,9)]]),
    '2': (44, [[(7,0),(36,0),(44,8),(44,23),(38,32),(10,46),(10,51),(44,51),(44,60),
                (0,60),(0,43),(6,36),(34,22),(34,12),(31,9),(11,9),(3,14),(0,8)]]),
    '3': (43, [[(7,0),(35,0),(43,8),(43,23),(37,29),(43,35),(43,52),(35,60),(7,60),(0,53),
                (5,47),(11,51),(31,51),(34,48),(34,36),(31,34),(13,34),(13,25),
                (31,25),(34,22),(34,12),(31,9),(11,9),(5,13),(0,7)]]),
    '4': (47, [[(24,0),(36,0),(36,37),(46,37),(46,46),(36,46),(36,60),(26,60),(26,46),(0,46),(0,37)],
               [(26,13),(10,37),(26,37)]]),
    '5': (43, [[(2,0),(42,0),(42,9),(11,9),(10,24),(34,24),(43,32),(43,52),(35,60),(7,60),
                (0,54),(5,47),(11,51),(31,51),(34,48),(34,36),(31,33),(0,33)]]),
    '6': (43, [[(11,0),(34,0),(42,7),(37,13),(30,9),(14,9),(9,14),(9,24),(35,24),
                (43,32),(43,52),(35,60),(8,60),(0,52),(0,12)],
               [(9,33),(9,48),(12,51),(31,51),(34,48),(34,36),(31,33)]]),
    '7': (45, [[(0,0),(45,0),(45,8),(20,60),(9,60),(34,9),(0,9)]]),
    '8': (44, [[(8,0),(36,0),(43,8),(43,22),(37,29),(44,36),(44,52),(36,60),(8,60),(0,52),
                (0,36),(7,29),(1,22),(1,8)],
               [(12,9),(10,12),(10,21),(13,25),(31,25),(34,21),(34,12),(31,9)],
               [(12,34),(9,37),(9,48),(12,51),(32,51),(35,48),(35,37),(32,34)]]),
    '9': (43, [[(8,0),(35,0),(43,8),(43,48),(32,60),(8,60),(0,53),(5,47),(12,51),
                (28,51),(34,46),(34,36),(8,36),(0,28),(0,8)],
               [(12,9),(9,12),(9,24),(12,27),(34,27),(34,12),(31,9)]]),
}

OUTLINES.update({
    '−': (27,[[(0,26),(27,26),(27,33),(0,33)]]),
    '+': (32,[[(12,14),(20,14),(20,26),(32,26),(32,34),(20,34),(20,46),
               (12,46),(12,34),(0,34),(0,26),(12,26)]]),
    '.': (10,[[(0,50),(10,50),(10,60),(0,60)]]),
    '%': (49,[[(4,0),(16,0),(20,4),(20,19),(16,23),(4,23),(0,19),(0,4)],
               [(6,5),(5,7),(5,16),(7,18),(13,18),(15,16),(15,7),(13,5)],
               [(5,60),(37,0),(44,0),(12,60)],
               [(33,37),(45,37),(49,41),(49,56),(45,60),(33,60),(29,56),(29,41)],
               [(35,42),(34,44),(34,53),(36,55),(42,55),(44,53),(44,44),(42,42)]]),
    'V': (44,[[(0,0),(10,0),(22,47),(34,0),(44,0),(28,60),(16,60)]]),
    ' ': (9,[]),
})
OUTLINES['-'] = OUTLINES['−']
OUTLINES['—'] = (33, [[(0, 27), (33, 27), (33, 33), (0, 33)]])

# The speed-only digits have rounded terminals and lightly visible segment seams.
SPEED_DIGITS = ('ABCDEF','BC','ABDEG','ABCDG','BCFG',
                'ACDFG','ACDEFG','ABC','ABCDEFG','ABCDFG')
DIGIT_WIDTH = 43
DIGIT_HEIGHT = 60
DIGIT_PITCH = 49

# Swept outer corner used in both exposed horizontal caps and vertical stems.
UPPER_LEFT_CAP = ((.15,9.45),(.40,7.2),(1.5,4.8),(3.6,2.65),(6.6,1.08),(10.5,.38))


def flip_x(points):
    return [(DIGIT_WIDTH-x,y) for x,y in points]


def flip_y(points):
    return [(x,DIGIT_HEIGHT-y) for x,y in points]


def horizontal_bar(left_stem, right_stem):
    # A bar without a neighboring stem ends in a short, rounded cap.
    left = [(10.5,9.45),(10.5,.38)] if left_stem else list(UPPER_LEFT_CAP)
    right = [(32.5,.38),(32.5,9.45)] if right_stem else flip_x(reversed(UPPER_LEFT_CAP))
    return [*left,*right]


def upper_stem(corner_connected):
    head = UPPER_LEFT_CAP if corner_connected else (
        (.15,9.45),(.40,7.2),(1.5,4.8),(3.6,2.65),(6.6,1.08),(8.7,.45),
        (9.7,.8),(10.5,2.05),
    )
    return [*head,(10.5,10.2),(10.5,30.12),(.15,30.12)]


@lru_cache(maxsize=10)
def _digit_strokes(number):
    active = SPEED_DIGITS[number]
    shapes = {
        'A': horizontal_bar('F' in active,'B' in active),
        'B': flip_x(upper_stem('A' in active)),
        'C': flip_x(flip_y(upper_stem('D' in active))),
        'D': flip_y(horizontal_bar('E' in active,'C' in active)),
        'E': flip_y(upper_stem('D' in active)),
        'F': upper_stem('A' in active),
        'G': [(0.25 if 'E' in active or 'F' in active else 1.8,30),
              (10.5,25.52),(32.5,25.52),(42.75 if 'B' in active or 'C' in active else 41.2,30),
              (32.5,34.48),(10.5,34.48)],
    }
    joins = []
    if 'A' in active:
        if 'F' in active:
            joins.append([(10.5,.6),(10.5,9.35)])
        if 'B' in active:
            joins.append([(32.5,.6),(32.5,9.35)])
    if 'D' in active:
        if 'E' in active:
            joins.append([(10.5,50.65),(10.5,59.4)])
        if 'C' in active:
            joins.append([(32.5,50.65),(32.5,59.4)])
    for upper,lower,mirror in (('F','E',False),('B','C',True)):
        both = upper in active and lower in active
        for stem, join_y in ((upper,25.8),(lower,34.2)):
            if stem in active and ('G' in active or both):
                edge = [(.62,30),(10.25,join_y)]
                joins.append(flip_x(edge) if mirror else edge)
    return [shapes[segment] for segment in active], joins


@lru_cache(maxsize=256)
def number_mask(text: str, height: int, lean: float, segmented: bool) -> Image.Image:
    """Rasterize one numeric run, preserving the physical ink bounds for alignment."""
    ink, cutouts, seams = [], [], []
    offset = 0
    scale = height / DIGIT_HEIGHT
    for char in text:
        if segmented and char.isascii() and char.isdigit():
            shapes, joins = _digit_strokes(int(char))
            width = DIGIT_PITCH
            holes = ()
        else:
            width, outlines = OUTLINES[char]
            solid = (0, 2, 3) if char == '%' else (0,)
            shapes = [shape for i, shape in enumerate(outlines) if i in solid]
            holes = [shape for i, shape in enumerate(outlines) if i not in solid]
            joins = ()
            width += 4

        def place(path):
            return [((offset + x + lean * (DIGIT_HEIGHT - y)) * scale, y * scale) for x, y in path]

        ink.extend(map(place, shapes))
        cutouts.extend(map(place, holes))
        seams.extend(map(place, joins))
        offset += width

    points = [point for shape in ink for point in shape]
    x0, y0 = (math.floor(min(p[i] for p in points)) - 1 for i in (0, 1))
    x1, y1 = (math.ceil(max(p[i] for p in points)) + 2 for i in (0, 1))
    size = x1 - x0, y1 - y0
    mask = Image.new('L', tuple(length * SUPERSAMPLE for length in size))
    pen = ImageDraw.Draw(mask)

    def local(path):
        return [(round((x - x0) * SUPERSAMPLE), round((y - y0) * SUPERSAMPLE)) for x, y in path]

    for path in ink:
        pen.polygon(local(path), fill=255)
    for path in cutouts:
        pen.polygon(local(path), fill=0)
    for path in seams:
        pen.line(local(path), fill=192, width=1)

    mask = mask.resize(size, Image.Resampling.LANCZOS)
    return mask.crop(mask.getbbox())


@lru_cache(maxsize=64)
def label_mask(text: str, size: int, weight: int, lean: float) -> Image.Image:
    face = font(size * SUPERSAMPLE, weight)
    left, top, right, bottom = face.getbbox(text)
    mask = Image.new('L', (right - left + 6, bottom - top + 6))
    ImageDraw.Draw(mask).text((3 - left, 3 - top), text, font=face, fill=255)
    if lean:
        shift = round(mask.height * lean)
        mask = mask.transform((mask.width + shift, mask.height), Image.Transform.AFFINE,
                              (1, lean, -shift, 0, 1, 0), Image.Resampling.BICUBIC)
    out = mask.resize(tuple(math.ceil(n / SUPERSAMPLE) for n in mask.size), Image.Resampling.LANCZOS)
    return out.crop(out.getbbox())


def _paint(image, xy, mask, color, anchor):
    x, y = xy
    if anchor[0] == 'r':
        x -= mask.width - 1
    elif anchor[0] == 'm':
        x -= mask.width / 2
    if anchor[1] == 's':
        y -= mask.height - 1
    elif anchor[1] == 'm':
        y -= mask.height / 2
    left, top = round(x), round(y)
    image.paste(color, (left, top, left + mask.width, top + mask.height), mask)


def number(image, xy, text, height, color, *, anchor='mm', lean=0.12, segmented=False):
    _paint(image, xy, number_mask(text, height, lean, segmented), color, anchor)


def slanted_label(image, xy, text, size, color, *, weight=650, anchor='mm', lean=0.11):
    _paint(image, xy, label_mask(text, size, weight, lean), color, anchor)
