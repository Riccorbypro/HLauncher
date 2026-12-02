"""Touch-first Vehicle dashboard for the 720 × 480 radio."""
from PIL import Image, ImageColor, ImageDraw
from hlauncher_sdk.fonts import font
from hlauncher.ui import home_art
from hlauncher.ui.chrome import BACK_BOUNDS, render as chrome
from hlauncher.vehicle_fields import (
    DIAGNOSTIC_FIELDS, DIAGNOSTIC_KEYS, GROUPS, MINDER_IDS, SERVICE_ITEMS,
    field_label, minder_oil_life, unit, visible,
)
from diagnostics import fault_codes, record_title

WIDTH, HEIGHT = 720, 480
TABS = ('Status', 'Diagnostics')
# Civic equipment with received indicators in the parked ACC capture. A false
# bit from a variant-only API is not evidence that this Civic has that feature.
CIVIC_INDICATORS = ('46', '39', '43', '168', '2', '162', '159', '47', '109', '22')
FALLBACK_COLORS = dict(background='#101015', panel='#1d1e25', accent='#e7a693', text='#f5f4f6', muted='#b5b4be')


def blend(low, high, fraction):
    return tuple(round(a + (b-a)*fraction) for a, b in zip(low, high))


class Dashboard:
    def __init__(self, size):
        self.size = size
        self.tab = 0
        self.page = 0
        self.view = None
        self.actions = []
        self.down = None
        self.last_point = None
        self.hidden = set()
        self.readings = {}
        self.requested = None
        self.reports = {}
        self.last_updated = 'No readings yet'
        self.link = 'Connecting to HondaLink'
        self.colors = {}
        self.layout = 'menu'
        self.oem_color = None

    def update(self, snapshot, hidden, colors, layout, *, oem_color=None):
        self.hidden = set(hidden)
        self.readings = snapshot['readings']
        requested = snapshot.get('requested_fields')
        self.requested = set(requested) if requested is not None else None
        self.last_updated = snapshot['last_updated']
        self.link = snapshot.get('link', 'Connecting to HondaLink')
        self.colors = {**FALLBACK_COLORS, **colors}
        self.oem_color = oem_color
        self.layout = layout

    def navigate(self, view=None, *, tab=None):
        if tab is not None:
            self.tab = tab
        self.view, self.page = view, 0

    def turn(self, delta):
        self.page += delta

    def touch(self, action, point=None):
        if action == 'cancel':
            self.down = self.last_point = None
            return False
        if point is not None:
            self.last_point = (point[0]*WIDTH/self.size[0], point[1]*HEIGHT/self.size[1])
        match = next((key for box, key, _ in self.actions if self.inside(box)), None)
        if action == 'down':
            self.down = match
        elif action in ('up', 'unused'):
            selected, self.down = self.down, None
            if selected is not None and match == selected:
                handler = next(fn for _, key, fn in self.actions if key == selected)
                return handler()
        return False

    def inside(self, box):
        if self.last_point is None:
            return False
        x, y = self.last_point
        return box[0] <= x < box[2] and box[1] <= y < box[3]

    def render(self):
        colors = self.colors or FALLBACK_COLORS
        self.c = {k: ImageColor.getrgb(v) if isinstance(v, str) else tuple(v) for k, v in colors.items()}
        self.c['edge'] = blend(self.c['panel'], self.c['text'], .08)
        self.c['raised'] = blend(self.c['panel'], self.c['text'], .08)
        self.actions = []
        if self.oem_color:
            self.c['accent'] = home_art.blend(home_art.accent(self.oem_color), self.c['text'], .65)
            pressed = self.down == 'home' and self.inside(BACK_BOUNDS)
            self.image = chrome(self.oem_color, child=True, pressed=pressed)
            self.d = ImageDraw.Draw(self.image)
            self.d.rectangle((0, 52, 719, 479), fill=self.c['background'])
            self.top, nav_y = 144, 96
        else:
            self.image = Image.new('RGB', (WIDTH, HEIGHT), self.c['background'])
            self.d = ImageDraw.Draw(self.image)
            bottom = self.layout in ('console', 'dock')
            self.top, nav_y = (80, 432) if bottom else (128, 68)
        self.bottom = self.top + 328
        self.header(nav_y)
        if self.view == 'guide':
            self.guide()
        elif isinstance(self.view, tuple) and self.view[0] == 'services':
            self.reported_services(self.view[1])
        elif isinstance(self.view, tuple) and self.view[0] == 'service':
            self.service_detail(self.view[1])
        elif self.view == 'warnings':
            self.fields('warnings', self.indicators(), lambda: self.navigate(), health=True)
        elif self.tab == 0:
            self.status()
        else:
            self.diagnostics()
        return self.image if self.size == self.image.size else self.image.resize(self.size, Image.Resampling.LANCZOS)

    def text(self, x, y, value, size=18, role='text', *, weight=400, width=None, anchor='lm'):
        value = str(value)
        face = font(size, weight)
        if width is not None and self.d.textlength(value, font=face) > width:
            while value and self.d.textlength(value+'…', font=face) > width:
                value = value[:-1]
            value += '…'
        self.d.text((x, y), value, fill=self.c[role], font=face, anchor=anchor)

    def panel(self, box, *, fill='panel', radius=12):
        self.d.rounded_rectangle(box, radius=radius, fill=self.c[fill], outline=self.c['edge'])

    def rule(self, x, y, right):
        self.d.line((x, y, right, y), fill=self.c['edge'])

    def hit(self, box, key, action):
        self.actions.append((box, key, action))
        return self.down == key and self.inside(box)

    def button(self, box, key, label, action, *, selected=False, size=16):
        x, y, right, bottom = box
        pressed = self.hit(box, key, action)
        if selected or pressed:
            self.panel(box, fill='raised', radius=8)
        self.text((x+right)//2, (y+bottom)//2, label, size, weight=500 if selected else 400,
                  width=right-x-12, anchor='mm')

    def chevron(self, x, y, right=True):
        delta = 4 if right else -4
        self.d.line([(x-delta, y-5), (x, y), (x-delta, y+5)], fill=self.c['muted'], width=2)

    @staticmethod
    def home():
        return 'home'

    def header(self, nav_y):
        if self.oem_color:
            self.hit(BACK_BOUNDS, 'home', self.home)
            self.text(24, 73, 'Vehicle', 26, weight=500)
            status_y = 73
        else:
            self.button((24, 12, 104, 56), 'home', '‹  Home', self.home)
            self.text(116, 34, 'Vehicle', 26, weight=500)
            status_y = 34
            self.rule(24, 60 if nav_y == 68 else 64, 696)
        if self.readings or self.reports:
            if self.link != 'Receiving vehicle data':
                self.text(696, status_y, self.link, 14, 'muted', width=300, anchor='rm')
        else:
            self.text(696, status_y, self.link, 16, 'muted', width=325, anchor='rm')
        for i, tab in enumerate(TABS):
            left = 24 + i*176
            self.button((left, nav_y, left+164, nav_y+40), ('tab', i), tab,
                        lambda i=i: self.navigate(tab=i), selected=self.tab == i, size=18)

    def has(self, key):
        return visible(key, self.hidden)

    def reading(self, key):
        return self.readings.get(key) if self.has(key) else None

    def value(self, key):
        value = self.reading(key)
        if value is None:
            return ('Not requested' if key.isdecimal() and self.requested is not None
                    and key not in self.requested else 'Not received')
        if key in ('42', '72'):
            percent = minder_oil_life(value)
            return f'{percent}% (code {value})' if percent is not None else f'Unavailable (code {value})'
        if key == '77' and value == 1023:
            return 'Unavailable'
        if isinstance(value, bool):
            result = ('On' if value else 'Off')
        elif isinstance(value, float):
            result = f'{value:.7f}'.rstrip('0').rstrip('.') if key in ('latitude', 'longitude') else f'{value:.5g}'
        else:
            result = str(value)
        suffix = unit(key)
        return result + (f' {suffix}' if suffix else '')

    def oil_life(self, box):
        left, top, right, end = box
        self.panel(box)
        value = minder_oil_life(self.reading('72'))
        if value is None:
            value = minder_oil_life(self.reading('42'))
        self.text(left+24, top+32, 'Oil life', 20, 'muted')
        self.text(left+24, top+92, f'{value}%' if value is not None else '—', 56, weight=500)
        self.d.rounded_rectangle((left+24, top+140, right-24, top+144), radius=2, fill=self.c['edge'])
        if value:
            self.d.rounded_rectangle((left+24, top+140, left+24+(right-left-48)*value/100, top+144),
                                     radius=2, fill=self.c['accent'])
        note = ''
        if value is None:
            note = 'Unavailable' if any(self.reading(k) is not None for k in ('42', '72')) else 'Not received'
        elif value <= 15:
            note = 'Oil life depleted' if value == 0 else 'Service due now' if value <= 5 else 'Service due soon'
        if note:
            self.text(left+24, top+172, note, 16, 'muted', width=right-left-48)
        codes = ''.join(code for code, ident in MINDER_IDS.items() if self.reading(str(ident)) is True)
        if codes:
            self.button((left+24, end-48, right-24, end-8), 'service-codes', f'Service {codes}  ›',
                        lambda codes=codes: self.navigate(('services', codes)), selected=True, size=16)

    def indicators(self):
        return sorted((key for key in CIVIC_INDICATORS if self.reading(key) is not None),
                      key=lambda key: self.reading(key) is not True)

    def indicator_summary(self):
        fields = self.indicators()
        active = [key for key in fields if self.reading(key) is True]
        if active:
            return f'{len(active)} indicator' + ('s on' if len(active) != 1 else ' on')
        return 'None on in received data' if fields else 'No indicator data received'

    def status(self):
        y = self.top
        oil = self.has('72') or self.has('42')
        if oil:
            self.oil_life((24, y, 248, y+232))
        left = 264 if oil else 24
        rows = []
        rpm = self.reading('44')
        if rpm is not None:
            rows.append(('Engine', 'Stopped' if rpm == 0 else self.value('44')))
        if self.reading('40') is not None:
            rows.append(('Coolant', self.value('40')))
        brake = self.reading('brake')
        if brake is not None:
            rows.append(('Parking brake', 'Engaged' if brake else 'Released'))
        self.panel((left, y, 696, y+232))
        if not rows:
            self.text(left+24, y+112, 'Waiting for vehicle readings', 19, 'muted', width=648-left)
        for i, (label, value) in enumerate(rows):
            row_y = y+48+i*64
            self.text(left+24, row_y, label, 18, 'muted')
            self.text(672, row_y, value, 22, anchor='rm')
            if i < len(rows)-1:
                self.rule(left+24, row_y+28, 672)
        if 'warnings' not in self.hidden and any(self.has(k) for k in CIVIC_INDICATORS):
            box = (24, y+248, 696, y+324)
            pressed = self.hit(box, 'indicators', lambda: self.navigate('warnings', tab=1))
            self.panel(box, fill='raised' if pressed else 'panel')
            self.text(48, y+286, 'Indicators', 18, weight=500)
            active = sum(self.reading(key) is True for key in self.indicators())
            summary = f'{active} on' if active else 'None on in received data' if self.indicators() else 'Waiting for data'
            if active and self.reading('44') == 0:
                summary += ' · engine stopped'
            self.text(652, y+286, summary, 17, 'muted', anchor='rm', width=432)
            self.chevron(676, y+288)

    def service_row(self, x, y, right, code, *, reported=False):
        box = (x, y, right, y+42)
        if self.hit(box, ('service', code), lambda: self.navigate(('service', code, self.view))):
            self.panel(box, fill='raised', radius=8)
        self.panel((x, y+4, x+38, y+38), radius=6)
        self.text(x+19, y+21, code, 21, 'accent', weight=500, anchor='mm')
        title = SERVICE_ITEMS.get(code, ('See your Honda manual',))[0]
        self.text(x+52, y+21, title, 17, width=right-x-(168 if reported else 76))
        if reported:
            self.text(right-24, y+21, 'Reported', 14, 'muted', anchor='rm')
        self.chevron(right-4, y+21)

    def reported_services(self, codes):
        self.heading(f'Service {codes}', 'Maintenance Minder', lambda: self.navigate())
        for i, code in enumerate(self.paginate(list(codes), 4)):
            self.service_row(24, self.top+64+i*48, 696, code)
        self.pager('reported-codes')

    def guide(self):
        y = self.top
        self.heading('Honda service codes', 'Shown while i-MID Maintenance info is open', lambda: self.navigate())
        reported = [code for code, ident in MINDER_IDS.items() if self.reading(str(ident)) is True]
        codes = reported + [code for code in SERVICE_ITEMS if code not in reported]
        for i, code in enumerate(self.paginate(codes, 5)):
            self.service_row(24, y+52+i*44, 696, code,
                             reported=code in reported)
        self.pager('codes')

    def service_detail(self, code):
        previous = self.view[2]
        self.heading(f'Service code {code}', 'Maintenance Minder', lambda: self.navigate(previous))
        y = self.top
        title, detail = SERVICE_ITEMS.get(code, ('Check your Honda manual',
               'The 2014 Civic Sedan manual does not list this service item. Use the manual for your model and market.'))
        self.panel((24, y+64, 696, y+284))
        self.text(44, y+98, title, 27, weight=500, width=630)
        face = font(20)
        lines = ['']
        for word in detail.split():
            joined = (lines[-1] + ' ' + word).lstrip()
            if self.d.textlength(joined, font=face) > 628:
                lines.append(word)
            else:
                lines[-1] = joined
        for i, line in enumerate(lines):
            self.text(44, y+136+i*25, line, 20)
        if code in SERVICE_ITEMS:
            self.text(44, y+264, 'Honda 2014 Civic Sedan Owner’s Manual · p. 359', 14, 'muted')

    def heading(self, title, note='', back=None):
        self.text(24, self.top+13, title, 25, weight=500, width=540)
        if note:
            self.text(24, self.top+38, note, 14, 'muted', width=540)
        if back:
            self.button((592, self.top, 696, self.top+44), 'back', '‹  Back', back, selected=True)

    def empty(self, title, note):
        self.panel((24, self.top, 696, self.bottom-4))
        self.text(48, self.top+124, title, 26, weight=500)
        self.text(48, self.top+164, note, 17, 'muted', width=624)

    def list_row(self, y, key, label, value='', *, action=None, role='muted'):
        box = (24, y, 696, y+44)
        if action:
            pressed = self.hit(box, key, action)
            if pressed:
                self.panel(box, fill='raised', radius=8)
            self.chevron(688, y+22)
        self.rule(24, y+44, 696)
        self.text(32, y+22, label, 17, width=392 if value else 630)
        self.text(664 if action else 688, y+22, value, 17, role, width=248, anchor='rm')

    def paginate(self, rows, limit):
        self.pages = max(1, (len(rows)+limit-1)//limit)
        self.page = min(max(0, self.page), self.pages-1)
        return rows[self.page*limit:(self.page+1)*limit]

    def pager(self, label):
        if self.pages < 2:
            return
        y = self.bottom-44
        for x, delta, name in ((24, -1, '‹  Previous'), (568, 1, 'Next  ›')):
            if 0 <= self.page+delta < self.pages:
                self.button((x, y, x+128, y+44), (label, delta), name, lambda delta=delta: self.turn(delta),
                            selected=True)
        self.text(360, y+22, f'{self.page+1} / {self.pages}', 15, 'muted', anchor='mm')

    def diagnostics(self):
        keys = [(kind, field) for kind, field in DIAGNOSTIC_KEYS.items() if self.has(field)]
        if isinstance(self.view, tuple):
            self.diagnostic_report(*self.view)
            return
        if not keys and not any(self.has(k) for k in CIVIC_INDICATORS):
            self.empty('Diagnostics hidden', 'Change visibility in Settings › Plugins › Vehicle')
            return
        self.heading('Diagnostics', 'Reports from the vehicle; missing reports do not mean no faults')
        entries = [('indicators', 'Warning indicators', self.indicator_summary(),
                    lambda: self.navigate('warnings'))] if any(self.has(k) for k in CIVIC_INDICATORS) else []
        for kind, field in keys:
            label = {'bc-dtc': 'Body trouble codes', 'fc-dtc': 'Powertrain trouble codes',
                     'freeze': 'Freeze frames'}[field]
            status = 'Not received'
            if kind in self.reports:
                records, total, complete = self.reports[kind]
                codes = fault_codes(kind, records)
                status = 'Receiving report'
                if complete:
                    status = ('Available' if total else 'No records') if kind == 3 else (
                        f"{len(codes)} code{'s' if len(codes) != 1 else ''} decoded" if codes else 'No codes decoded')
            entries.append((field, label, status,
                            lambda kind=kind: self.navigate((kind, 'codes' if kind != 3 else 'raw'))))
        for i, (key, label, status, action) in enumerate(entries):
            self.list_row(self.top+64+i*52, key, label, status, action=action)

    def diagnostic_report(self, kind, view):
        records, total, complete = self.reports.get(kind, ([], 0, False))
        if kind not in self.reports:
            note = 'No report received from this stream'
        elif not complete:
            note = 'Receiving report'
        else:
            note = f'{len(records)} of {total} records available'
        self.heading(DIAGNOSTIC_FIELDS[DIAGNOSTIC_KEYS[kind]], note, lambda: self.navigate())
        base = self.top+56
        if kind != 3:
            for i, (key, label) in enumerate((('codes', 'Fault codes'), ('raw', 'Report records'))):
                x = 24+i*172
                self.button((x, base, x+160, base+40), key, label, lambda key=key: self.navigate((kind, key)),
                            selected=view == key)
            base += 44
        if view == 'codes':
            items = fault_codes(kind, records)
            if not items:
                self.text(32, base+36, 'No codes decoded in this report' if kind in self.reports
                          else 'No fault report received', 19, 'muted')
            for i, (code, module) in enumerate(self.paginate(items, 3)):
                y = base+4+i*56
                self.panel((24, y, 696, y+52))
                self.text(44, y+26, code, 25, weight=500)
                self.text(676, y+26, module, 17, 'muted', anchor='rm', width=300)
        else:
            items = [(mid, raw, raw[i:i+32], i//2) for mid, raw in records
                     for i in range(0, max(1, len(raw)), 32)]
            for i, (mid, raw, chunk, offset) in enumerate(self.paginate(items, 4 if kind != 3 else 5)):
                y = base+i*44
                self.text(32, y+11, f'0x{mid:X}   {record_title(kind, mid, raw)}', 15)
                data = ' '.join(chunk[n:n+2] for n in range(0, len(chunk), 2)).upper()
                self.text(32, y+29, f'+{offset:02X}   {data}' if offset else data or 'Empty record', 15, 'muted')
                self.rule(24, y+44, 696)
        self.pager('report')

    def fields(self, group, fields, back, *, health=False):
        label = GROUPS[group][0]
        note = 'Raw values shown where units are unknown'
        if health and group == 'warnings':
            note = ('Engine stopped · some lamps may be on' if self.reading('44') == 0
                    else 'Reported indicators only; not a complete fault check')
        if not fields:
            self.text(32, self.top+100, 'No indicator data received', 20, 'muted')
        self.heading(label, note, back)
        fields = [key for key in fields if self.reading(key) is not None] + [
            key for key in fields if self.reading(key) is None]
        for i, key in enumerate(self.paginate(fields, 5)):
            value = self.value(key)
            role = 'text'
            if group in ('warnings', 'tires') and isinstance(self.reading(key), bool):
                on = self.reading(key)
                value = 'On' if on else 'Off'
                role = 'accent' if on else 'muted'
            self.list_row(self.top+52+i*44, key, field_label(key), value, role=role)
        self.pager('fields')
