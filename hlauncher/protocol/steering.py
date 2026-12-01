"""Honda 0x41 app-key observations verified on the 2014 Civic Si.

Communication.exe 0x196DE0 emits three bytes: 00, key, detail. Only detail 00
and the individually observed keys below are mapped. No release/repeat meaning
or outbound control is inferred from the detail byte.
"""
KEYS = {3: ('select', 'SOURCE'), 6: ('up', 'VOL+'), 7: ('down', 'VOL−'),
        8: ('left', 'Left'), 9: ('right', 'Right')}
MODE_LABELS = {0: 'Audio', 1: 'Smartphone/app'}


def decode_key(payload):
    if len(payload) != 3 or payload[0] != 0 or payload[2] != 0 or payload[1] not in KEYS:
        return None
    key, control = KEYS[payload[1]]
    return dict(key=key, control=control, key_code=payload[1], detail=payload[2],
                action='event', payload=payload.hex())


def mode_label(mode):
    return f'{MODE_LABELS[mode]} (raw {mode})' if mode in MODE_LABELS else f'Raw mode {mode}'
