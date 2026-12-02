"""Passive, bounded steering-test observations; unknown bytes are never keys."""
from collections import deque
import time
from .protocol.steering import decode_key, mode_label

CAN_CANDIDATES = {0x12F95757: 'IMID_AUDIOSW', 0x12F8EB50: 'ST_SW'}


class SteeringDiagnostics:
    def __init__(self):
        self.events = deque(maxlen=48)
        self.sequence = 0
        self.mode = None
        self.mode_at = None
        self.mode_reports = self.mode_changes = self.inputs = 0
        self.can = {}
        self.keys = {}
        self.connected = False

    def reset(self, connected=False, at=None):
        self.mode = self.mode_at = None
        self.can.clear()
        self.keys.clear()
        self.connected = connected
        # Keep history for offline inspection, but explicitly end its connection.
        self.add('Connection opened' if connected else 'Connection closed', 'link', '', at)

    def add(self, label, source, raw, at=None):
        self.sequence += 1
        self.events.appendleft(dict(sequence=self.sequence, label=label, source=source,
                                    raw=str(raw)[:128], mode=self.mode,
                                    at=time.monotonic() if at is None else at))

    def clear(self):
        # This clears the test view only, never recorded evidence or live mode.
        self.events.clear()
        self.keys.clear()
        self.mode_reports = self.mode_changes = self.inputs = 0

    def observe(self, event):
        state = event.get('state')
        at = event.get('monotonic', time.monotonic())
        if state in ('connected', 'closed', 'released') and str(event.get('uuid', '')).endswith('cafe'):
            self.reset(state == 'connected', at)
        elif state == 'iap_remote_reset':
            self.reset(self.connected, at)
        elif state == 'honda_steering_mode':
            self.mode_reports += 1
            self.mode_changes += int(self.mode is not None and self.mode != event['mode'])
            self.mode, self.mode_at = event['mode'], at
            self.add('Mode: ' + mode_label(self.mode), 'HondaLink C1', f'00 01 64 {self.mode:02X}', at)
        elif state == 'honda_steering_key':
            self.inputs += 1
            key = event['key']
            self.keys[key] = dict(key=key, control=event['control'], action=event['action'],
                                  raw=event['payload'].upper(), at=at,
                                  count=self.keys.get(key, {}).get('count', 0)+1)
            self.add(f"{key.capitalize()} ({event['control']}) / {event['action']}",
                     'Honda app key', event['payload'].upper(), at)
        elif state == 'iap_remote_button':
            self.inputs += 1
            self.add(f"{event['button'].replace('_', ' ')} / {event['action']}", 'iAP media', '', at)
        elif state == 'iap_remote_buttons' and event.get('unsupported_mask'):
            self.add('Unmapped remote mask', 'iAP raw', f"{event['mask']:08X}", at)
        elif state == 'radio_button' and event.get('source') in ('avrcp', 'hfp', 'hfp-command'):
            self.inputs += 1
            self.add(f"{str(event.get('button', '')).replace('_', ' ')} / {event.get('action', '')}",
                     event['source'], '', at)
        elif state == 'honda_frame':
            raw = event.get('payload', '')
            message = event.get('message')
            # Separate original-operation observations from high-rate CAN/touch.
            operation = message == 0xC1 and len(raw) == 8 and raw[:4] == '0001' and raw[4:6] != '64'
            unknown_short = (isinstance(message, int) and
                             message not in (0xC1, 0x43, 0xB1, 0x01, 0x09, 0x11, 0x51, 0x61, 0x62)
                             and len(raw) <= 128)
            if message == 0x41:
                try:
                    if decode_key(bytes.fromhex(raw)) is not None:
                        return  # The separate decoded event supplies this observation once.
                except ValueError:
                    pass
            if operation or unknown_short:
                self.add(f'Unmapped Honda 0x{message:02X}', 'Raw candidate', raw.upper(), at)
        elif state == 'honda_can_data' and event.get('data_type', 0) == 0:
            for record in event.get('records', ()):
                mid = record['can_id']
                if mid not in CAN_CANDIDATES or record.get('data_type', 0) != 0:
                    continue
                old = self.can.get(mid)
                raw = record['data']
                self.can[mid] = dict(can_id=mid, name=CAN_CANDIDATES[mid], raw=raw.upper(),
                                     samples=(old['samples'] if old else 0)+1,
                                     changes=(old['changes'] if old else 0)+int(old is not None and old['raw'] != raw.upper()),
                                     at=at)
                if old is None or old['raw'] != raw.upper():
                    self.add(f'Raw CAN {CAN_CANDIDATES[mid]}', f'0x{mid:08X}', raw.upper(), at)
        elif state == 'protocol_marker' and str(event.get('label', '')).startswith('Steering:'):
            self.add(event['label'], 'Test marker', '', at)

    def snapshot(self, now=None):
        now = time.monotonic() if now is None else now
        def aged(row):
            return dict(row, age_seconds=max(0, now-row['at']))
        return dict(connected=self.connected, mode=self.mode,
                    mode_age=None if self.mode_at is None else max(0, now-self.mode_at),
                    mode_reports=self.mode_reports, mode_changes=self.mode_changes, inputs=self.inputs,
                    events=[aged(row) for row in self.events],
                    keys={key: aged(row) for key, row in self.keys.items()},
                    can=[aged(row) for row in self.can.values()])
