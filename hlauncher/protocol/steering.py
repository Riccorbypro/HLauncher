"""Honda 0x41 app-key observations and Connect 1.0.0 receive mappings.

Communication.exe 0x196DE0 emits three bytes: 00, key, detail. Connect's
PComKeyManager 0xA0C9C names keys 3–9 and option 1 as a long action.
Physical MENU/Back origins remain unverified. No release/repeat timing or
outbound control is inferred.
"""
KEYS = {3: ('select', 'SOURCE'), 4: ('menu', 'Menu'), 5: ('back', 'Back'),
        6: ('up', 'VOL+'), 7: ('down', 'VOL−'),
        8: ('left', 'Left'), 9: ('right', 'Right')}
MODE_LABELS = {0: 'Audio', 1: 'Smartphone/app'}


def decode_key(payload):
    if len(payload) != 3 or payload[0] != 0 or payload[2] not in (0, 1) or payload[1] not in KEYS:
        return None
    key, control = KEYS[payload[1]]
    return dict(key=key, control=control, key_code=payload[1], detail=payload[2],
                action='long' if payload[2] == 1 else 'event', payload=payload.hex())


def mode_label(mode):
    return f'{MODE_LABELS[mode]} (raw {mode})' if mode in MODE_LABELS else f'Raw mode {mode}'
