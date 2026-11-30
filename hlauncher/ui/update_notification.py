"""Launcher-owned modal composited over live plugin frames without pausing peers."""
from PIL import Image, ImageDraw
from sdk.hlauncher_sdk.fonts import font
from ..display import encode
from .chrome import scale_bounds

PANEL = (72, 126, 648, 354)
LATER = (96, 278, 350, 330)
UPDATE = (370, 278, 624, 330)


class NotificationDisplay:
    """Retain the clean frame so dismiss works even when a plugin is static.

    Video composition copies only cached RGB565 panel rows; it never decodes,
    rescales or re-renders plugin video or the modal on each incoming frame.
    """
    def __init__(self, display):
        self.display = display
        self.source = None
        self.panel = None
        self.raw_panel = None

    def __getattr__(self, name):
        return getattr(self.display, name)

    def image(self, image):
        self.source = ('image', image)
        if self.panel is not None:
            image = image.copy()
            image.paste(self.panel, self.bounds[:2])
        self.display.image(image)

    def blit(self, raw):
        self.source = ('blit', raw)
        if self.raw_panel is not None:
            raw = bytearray(raw)
            left, top, right, bottom = self.bounds
            width = (right-left)*2
            for row in range(bottom-top):
                offset = ((top+row)*self.w+left)*2
                raw[offset:offset+width] = self.raw_panel[row*width:(row+1)*width]
        self.display.blit(raw)

    def refresh(self):
        if self.source:
            method, source = self.source
            getattr(self, method)(source)

    def notification(self, version=None, pressed=None, *, allow_update=True):
        self.panel = self.raw_panel = None
        if version:
            image = Image.new('RGB', (720, 480))
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle(PANEL, radius=10, fill='#202126', outline='#969aa3', width=2)
            draw.text((96, 150), 'HLauncher update available', font=font(28, 600), fill='#ffffff')
            label = str(version)
            while label and draw.textlength(label, font=font(24)) > 520:
                label = label[:-1]
            draw.text((96, 194), label + ('…' if label != str(version) else ''), font=font(24), fill='#ffffff')
            draw.text((96, 236), 'Review in Software updates.' if allow_update else 'Park safely to review this update.', font=font(18), fill='#c2c5cc')
            for box, title in ((LATER, 'Later'), (UPDATE, 'Update')):
                disabled = box == UPDATE and not allow_update
                draw.rounded_rectangle(box, radius=6, fill='#484c55' if box == pressed else '#30333a',
                                       outline='#50545c' if disabled else '#ffffff' if box == UPDATE else '#777d88', width=2)
                draw.text(((box[0]+box[2])//2, (box[1]+box[3])//2), title,
                          font=font(22), fill='#707680' if disabled else '#ffffff', anchor='mm')
            self.bounds = scale_bounds(PANEL, (self.w, self.h))
            left, top, right, bottom = self.bounds
            self.panel = image.resize((self.w, self.h)).crop((left, top, right, bottom))
            self.raw_panel = encode(self.panel)
        self.refresh()
