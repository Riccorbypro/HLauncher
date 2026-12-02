"""Receive-only app-key indicators; tiles never generate input or commands."""
from ..protocol.steering import mode_label

# A short pulse denotes receipt, not a held state: no release packet is known.
PULSE_SECONDS = 0.8
KEY_TILES = (
    ('up', 'Up · VOL+', (136, 216, 244, 258)),
    ('left', 'Left', (24, 263, 132, 305)),
    ('select', 'Enter · SOURCE', (136, 263, 244, 305)),
    ('right', 'Right', (248, 263, 356, 305)),
    ('down', 'Down · VOL−', (136, 310, 244, 352)),
    ('menu', 'Menu', (388, 216, 536, 258)),
    ('back', 'Back', (548, 216, 696, 258)),
)


def draw(ui, page, snapshot):
    data = snapshot['steering']
    mode = data['mode']
    status = mode_label(mode) if mode is not None else 'No steering mode reported'
    if not data['connected']:
        status += ' · disconnected'
    page.text((24, 166), page.fit(status, 672, 22), 22, fill='#efedf6')
    page.text((24, 194), 'Received inputs only · flashes on receipt; does not indicate a held key', 14)
    keys = data['keys']
    for key, title, box in KEY_TILES:
        row = keys.get(key)
        active = row is not None and row['age_seconds'] < PULSE_SECONDS
        page.panel(box)
        if active:
            page.draw.rounded_rectangle(box, radius=6, fill='#343e32', outline=page.accent, width=3)
        x, y, r, b = box
        page.text(((x+r)//2, y+5), title, 13, '#efedf6', 'mt')
        detail = f"{row['count']} received" if row else 'Waiting'
        if active:
            detail = 'LONG' if row['action'] == 'long' else 'RECEIVED'
        page.text(((x+r)//2, y+24), detail, 11, '#efedf6' if active else '#c2c0cc', 'mt')

    latest = min(keys.values(), key=lambda row: row['age_seconds'], default=None)
    if latest:
        name = 'Enter' if latest['key'] == 'select' else latest['key'].capitalize()
        page.text((388, 271), f"Last: {name} · {latest['action']}", 17, '#efedf6')
        page.text((388, 295), f"{latest['age_seconds']:.1f}s ago · {latest['count']} received", 14)
        page.text((388, 317), '0x41: ' + latest['raw'], 14)
    else:
        page.text((388, 274), 'Waiting for app keys', 17)
        page.text((388, 299), 'Use smartphone control mode.', 14)
    page.text((388, 339), 'Menu / Back: physical mapping unverified', 12)
