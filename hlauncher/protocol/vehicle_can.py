"""Read-only HondaLink subscriptions: no CAN writes, resets or actuator commands."""
import base64
import hashlib
from itertools import combinations
from os import getenv
from pathlib import Path
import time
from .vehicle_signals import SUBSCRIPTIONS, SESSION_PREFIX, MESSAGES, record_signals, ALIASES, GAUGE_API_IDS, EXTRA_SIGNALS, signal_subscriptions, BY_MESSAGE
from .aes import decrypt as decrypt_body
from .carhome_scan import BootScan, native_scan_plan
from .firmware_bcan import FRAMES, BY_ID as FIRMWARE_BCAN

HONDALINK = 'jp.co.honda.rd.dispaudio.app.hondalink'
GENERAL = 'jp.co.honda.rd.dispaudio.app.generals'
CARHOME = 'jp.pioneer.mbg.cargateway.carhome'
CARHOME_CORE_API_IDS = (37, 44, 152)
CARHOME_CORE_CAN_IDS = frozenset((0x158, 0x12F85050))
CARHOME_TEMPERATURE_API_IDS = (40, 1002)
CARHOME_SCAN_FLAG = 'HLAUNCHER_CARHOME_CAN_SCAN'
CARHOME_ALL_STARTUP_FLAG = 'HLAUNCHER_CARHOME_ALL_STARTUP'

# Stock Civic Diag.exe reads eight bytes for IMID_AUDIOSW (0x12F95757).
# Keep the raw probe out of the recovered SDK inventory and the gauge feed.
IMID_AUDIO_SWITCH_ID = 0x12F95757
IMID_AUDIO_SWITCH = dict(message_id=IMID_AUDIO_SWITCH_ID, can_type=0,
                         length=8, mask='ffffffffffffffff')
ILLUMINATION_ID = 0x12F85450
ILLUMINATION_API_IDS = (5, 6)
ILLUMINATION_SUBSCRIPTION = next(row for row in SUBSCRIPTIONS if row['message_id'] == ILLUMINATION_ID)
CARHOME_CAN_PROBE_SOURCES = {row['message_id']: row for row in SUBSCRIPTIONS if row['can_type'] in (0, 1)}
DRIVING_API_IDS = (152,)
VEHICLE_REFRESH_INTERVAL = 3
PARKING_DIAGNOSTIC_API_IDS = (78, 79, 80, 95, 99, 100, 101)
GPS_IDS = (0x99F00003, 0x99F00004)
GPS_SUBSCRIPTIONS = tuple(row for row in SUBSCRIPTIONS if row['message_id'] in GPS_IDS)
VIN_ID = 0x99F00007
VIN_SUBSCRIPTION = next(row for row in SUBSCRIPTIONS if row['message_id'] == VIN_ID)

SCOPE_GROUPS = (('gauges', GAUGE_API_IDS), ('illumination', ILLUMINATION_API_IDS),
                ('driving', DRIVING_API_IDS), ('gps', ()), ('parking', PARKING_DIAGNOSTIC_API_IDS),
                ('identity', ()))
SCOPED_API_IDS = {'off': ()}
for count in range(1, len(SCOPE_GROUPS) + 1):
    for groups in combinations(SCOPE_GROUPS, count):
        SCOPED_API_IDS['_'.join(name for name, _ in groups)] = tuple(
            api for _, ids in groups for api in ids)
SCOPED_API_IDS['vehicle'] = tuple(range(1, 169)) + tuple(row['api_id'] for row in EXTRA_SIGNALS)
SCOPES = (*SCOPED_API_IDS, 'diagnostics', 'firmware')
DIAGNOSTIC_SCOPES = ('diagnostics', 'vehicle', 'firmware')


def merge_carhome_probe(rows, api_ids, probes):
    combined = {row['message_id']: row for row in rows}
    decoded = set(api_ids)
    for row in probes:
        mid = row['message_id']
        mask = int(row['mask'], 16)
        if mid in combined:
            mask |= int(combined[mid]['mask'], 16)
        combined[mid] = dict(row, mask=mask.to_bytes(row['length'], 'big').hex())
        for info, source in BY_MESSAGE.get(mid, ()):
            needed = ((1 << source['bits']) - 1) << source['trailing_offset']
            if mask & needed == needed:
                decoded.add(info['api_id'])
    return tuple(combined.values()), (*api_ids, *sorted(decoded.difference(api_ids)))


def diagnostic_subscriptions():
    return (*SUBSCRIPTIONS, IMID_AUDIO_SWITCH)


def subscription_rows(scope, *, standard=False):
    if scope == 'firmware':
        native = {row['message_id'] for row in SUBSCRIPTIONS}
        return (*SUBSCRIPTIONS, *(dict(message_id=mid, can_type=0, length=8,
                                      mask='ffffffffffffffff')
                                 for mid, _, _ in FRAMES if mid not in native))
    if scope == 'diagnostics':
        return diagnostic_subscriptions()
    if scope == 'vehicle':
        if standard:
            return SUBSCRIPTIONS
        # Preserve every original mask and alternate source. Add only fields
        # present on Vehicle whose native layouts extend the SDK ALL inventory.
        rows = {row['message_id']: row for row in SUBSCRIPTIONS}
        for extra in signal_subscriptions(info['api_id'] for info in EXTRA_SIGNALS):
            original = rows.get(extra['message_id'])
            if original:
                mask = int(original['mask'], 16) | int(extra['mask'], 16)
                extra = dict(extra, mask=mask.to_bytes(extra['length'], 'big').hex())
            rows[extra['message_id']] = extra
        return tuple(rows[mid] for mid in sorted(rows))
    # Preserve the known full illumination mask, even in mixed subscriptions.
    api_ids = tuple(api for api in SCOPED_API_IDS[scope] if api not in ILLUMINATION_API_IDS)
    rows = signal_subscriptions(api_ids)
    if 'illumination' in scope:
        rows = (*rows, ILLUMINATION_SUBSCRIPTION)
    if 'identity' in scope:
        rows = (*rows, VIN_SUBSCRIPTION)
    return (*rows, *GPS_SUBSCRIPTIONS) if 'gps' in scope else rows


def decode_gps_pair(records):
    """Return decimal degrees from a complete HondaLink normal-data batch."""
    pair = {}
    for record in records:
        ident = record['can_id']
        if ident not in GPS_IDS:
            continue
        if ident in pair or record['dlc'] != 4 or len(record['data']) != 8:
            return None
        pair[ident] = int.from_bytes(bytes.fromhex(record['data']), 'big', signed=True)
    if len(pair) != 2:
        return None
    lat, lon = (pair[ident] for ident in GPS_IDS)
    if abs(lat) > 324000000 or abs(lon) > 648000000:
        return None
    return lat / 3600000, lon / 3600000


def subscription_ticks(scope):
    return 1 if 'gauges' in scope or 'driving' in scope else 10


def subscription_payloads(scope='diagnostics', *, standard=False):
    if scope=='off':return (bytes.fromhex('0200000a0100'),)
    rows=subscription_rows(scope, standard=standard)
    normal = serialize_setting(0, ((r['message_id'], r['can_type'], r['mask']) for r in rows))
    ticks = subscription_ticks(scope)
    if scope not in DIAGNOSTIC_SCOPES:
        return (bytes((2, 0, 0, ticks, 1, 1)) + normal,)
    # Communication.exe 0xC3DD8 rejects a single explicit list over 70 IDs
    # (return 10 -> settings 0xCA). Keep native and research sections separate.
    settings = ([serialize_setting(0, ((r['message_id'], r['can_type'], r['mask'])
                                       for r in section))
                 for section in (rows[:len(SUBSCRIPTIONS)], rows[len(SUBSCRIPTIONS):])]
                if scope == 'firmware' else [normal])
    for data_type in (1, 2, 3):
        settings.append(bytes((data_type, 0, 0, 0, 0)))
    header = bytes((2, 0, 0, ticks, 1, len(settings)))
    # The native serializer sends the normal list and diagnostic settings separately.
    return (*(header + section for section in settings[:-3]), header + b''.join(settings[-3:]))


def serialize_setting(data_type, rows):
    rows = tuple(rows)
    result = bytearray((data_type, len(rows)))
    for mid, selector, mask_hex in rows:
        mask = bytes.fromhex(mask_hex)
        result.extend(mid.to_bytes(4, 'big'))
        result.extend((selector, len(mask)))
        result.extend(mask)
    return bytes(result)


def subscription_payload():
    """First payload; live callers must send both subscription_payloads()."""
    return subscription_payloads()[0]


def session_key(seed_ascii, device_info):
    try:
        seed = base64.b64decode(seed_ascii, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError('Invalid HondaLink authentication seed') from exc
    if len(seed_ascii) != 8 or not seed or not device_info:
        raise ValueError('Missing HondaLink session identity/seed')
    # Fixed application protocol prefix, not an Apple account credential.
    return hashlib.md5(SESSION_PREFIX+seed+device_info).digest()


def decode_records(payload, key=None, api_ids=None):
    """Validate complete collection before exposing data. key=None is offline only."""
    if len(payload) < 15 or payload[:2] != b'\x00\x02':
        raise ValueError('Invalid CAN data header')
    data_type = payload[11]
    if data_type not in (0, 1, 2, 3):
        raise ValueError('Unsupported CAN data category')
    size = int.from_bytes(payload[12:15], 'big')
    if size != len(payload)-15:
        raise ValueError('Invalid CAN body size')
    body = decrypt_body(payload[15:], key) if key is not None else payload[15:]
    if len(body) < 2:raise ValueError('Missing CAN record count')
    count = int.from_bytes(body[:2], 'big')
    if count > (len(body)-2)//5:raise ValueError('Invalid CAN record count')
    records = []
    offset = 2
    for _ in range(count):
        if offset+5 > len(body):raise ValueError('Truncated CAN record header')
        mid = int.from_bytes(body[offset:offset+4], 'big')
        length = body[offset+4]
        offset += 5
        if offset+length > len(body):raise ValueError('Truncated CAN record data')
        raw = body[offset:offset+length]
        offset += length
        layout = MESSAGES.get(mid)
        values = record_signals(mid, raw, api_ids) if data_type == 0 else {}
        fields = {alias: values[str(api_id)] for api_id, alias in ALIASES.items() if str(api_id) in values}
        firmware = FIRMWARE_BCAN.get(mid) if data_type == 0 else None
        records.append(dict(can_id=mid, can_class=({'B-CAN':0, 'F-CAN':1, 'OTHER':2}[layout['canType']] if layout else 0 if firmware else None),
            data_type=data_type, name=layout['name'] if layout else firmware[1] if firmware else 'Unknown message',
            dlc=length, data=raw.hex(), fields=fields, signals=values,
            api_ids=list(api_ids) if api_ids is not None else None))
    if offset != len(body):raise ValueError('Trailing CAN record data')
    return records


class VehicleSubscription:
    """Configure the native ALL feed once per authenticated app connection.

    Stock Civic OnRecvCANSetting (0x12E7F0) rejects later configurations as
    Already Received. Consumers must read the cache rather than replace the
    startup subscription. A closed/new app session permits a fresh request.
    """
    def __init__(self):
        self.requests = {}
        self.keys = {}
        self.carhome_scan = None
        self.carhome_scan_failed = False

    def scan_call(self, action, events, *args):
        if self.carhome_scan_failed:
            return None
        try:
            result = getattr(self.carhome_scan, action)(*args)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.carhome_scan_failed = True
            events.append(dict(state='carhome_can_scan_error', error=str(exc)))
            return None
        return result

    def select_carhome_scan(self, rows, events):
        if self.carhome_scan_failed:
            return None
        if self.carhome_scan is None:
            from ..config import STATE_DIR
            try:
                boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
                if not boot_id:
                    raise ValueError('Missing Linux boot identity')
                masks = native_scan_plan(rows, CARHOME_CAN_PROBE_SOURCES)
                sizes = {mid: CARHOME_CAN_PROBE_SOURCES[mid]['length'] for mid in masks}
                self.carhome_scan = BootScan(STATE_DIR / 'carhome-can-scan.json',
                    STATE_DIR / 'carhome-can-inventory.json', boot_id, tuple(row['message_id'] for row in rows),
                    masks, sizes)
            except (OSError, ValueError) as exc:
                self.carhome_scan_failed = True
                events.append(dict(state='carhome_can_scan_error', error=str(exc)))
                return None
        return self.scan_call('select', events)

    def clear(self, session=None):
        if session is None:self.requests.clear();self.keys.clear()
        else:self.requests.pop(session, None);self.keys.pop(session, None)

    def authorize(self, sid, seed, device_info):
        # Native SDK ignores duplicate finish seeds once configured.
        if sid not in self.keys:self.keys[sid] = session_key(seed, device_info)

    def needs_request(self, sid, scope, now, *, refresh=False, protocol=None):
        if sid not in self.keys:
            return False
        previous = self.requests.get(sid)
        if previous is None:
            return protocol != CARHOME or scope != 'off'
        if previous['protocol'] != CARHOME:
            return False
        age = now - previous['at']
        if (previous['scope'] == 'off') != (scope == 'off'):
            return age >= .35
        # Keep the accepted Pioneer feed across UI scope changes.
        return (age >= .35 and previous['carhome_profile'] in ('all_startup', 'startup', 'auto_scan')
                and previous['status'] == 'rejected')

    def carhome_rows(self, scope, previous, events):
        if scope == 'off':
            return (), (), 'off', None
        rows = subscription_rows('driving')
        api_ids = CARHOME_CORE_API_IDS
        if previous and previous['carhome_profile'] in ('startup', 'auto_scan') and previous['status'] == 'rejected':
            return rows, api_ids, 'core', None
        rows = (*rows, *signal_subscriptions(CARHOME_TEMPERATURE_API_IDS), ILLUMINATION_SUBSCRIPTION)
        api_ids = (*api_ids, *CARHOME_TEMPERATURE_API_IDS, *ILLUMINATION_API_IDS)
        all_rejected = (previous and previous['carhome_profile'] == 'all_startup'
                        and previous['status'] == 'rejected')
        if getenv(CARHOME_ALL_STARTUP_FLAG) == '1' and not all_rejected:
            rows, api_ids = merge_carhome_probe(rows, api_ids, CARHOME_CAN_PROBE_SOURCES.values())
            return rows, api_ids, 'all_startup', None
        if getenv(CARHOME_SCAN_FLAG) == '1':
            scan = self.select_carhome_scan(rows, events)
            if scan is not None:
                known_ids, candidate_ids = scan
                probes = tuple(CARHOME_CAN_PROBE_SOURCES[mid] for mid in (*known_ids, *candidate_ids))
                rows, api_ids = merge_carhome_probe(rows, api_ids, probes)
                return rows, api_ids, 'auto_scan', scan
        return rows, api_ids, 'startup', None

    def request(self, sid, send, events, replies, now=None, protocol=None, scope='diagnostics', *, refresh=False):
        carhome = protocol == CARHOME
        # Keep Civic's native/firmware startup selection off the Pioneer channel.
        if not carhome:
            scope = 'firmware' if scope == 'firmware' else 'vehicle'
        elif scope == 'firmware':
            scope = 'vehicle'
        at=time.monotonic() if now is None else now
        if not self.needs_request(sid, scope, at, refresh=refresh, protocol=protocol):
            return
        previous = self.requests.get(sid)
        standard = not carhome
        if carhome:
            rows, api_ids, profile, scan = self.carhome_rows(scope, previous, events)
            cycle = 10 if profile == 'off' else 1
            if profile == 'off':
                payloads = subscription_payloads('off')
            else:
                normal = serialize_setting(0, ((r['message_id'], r['can_type'], r['mask']) for r in rows))
                payloads = (bytes((2, 0, 0, cycle, 1, 1)) + normal,)
        else:
            rows = subscription_rows(scope, standard=standard)
            api_ids = tuple(range(1, 169))
            cycle = subscription_ticks(scope)
            payloads=subscription_payloads(scope, standard=standard)
        request = self.requests[sid] = dict(at=at,scope=scope,api_ids=api_ids,
            previous_api_ids=None,can_ids={r['message_id'] for r in rows},
            status='pending', protocol=protocol, transport_status='pending', transactions=[], acks={},
            standard=standard)
        if carhome:
            request['carhome_profile'] = profile
        for index, payload in enumerate(payloads):
            send(sid, 0xc2, payload, events, replies, 'honda_can_subscription_queued')
            events[-1].update(can_ids=[r['message_id'] for r in rows], cycle=cycle,
                interval_seconds=cycle/10,scope=scope,api_ids=api_ids,
                can_classes=sorted({r['can_type'] for r in rows}),api_count=168 if api_ids is None else len(api_ids),
                settings_count=payloads[0][5], standard=standard,
                part=index+1, parts=len(payloads), receive_only=True, status='pending', protocol=protocol,
                authorization_session=sid, transport_status='pending')
            if carhome:
                events[-1]['carhome_profile'] = profile
                if scan is not None:
                    known_ids, candidate_ids = scan
                    events[-1].update(probe_can_ids=list(candidate_ids), previous_verified_can_ids=list(known_ids))
            request['transactions'].append(events[-1]['transaction'])
        request['transaction'] = request['transactions'][0]

    def transport_ack(self, transaction, status, command):
        if command != 0x43:return []
        for sid, request in self.requests.items():
            if transaction not in request['transactions'] or transaction in request['acks']:continue
            request['acks'][transaction] = status
            request['transport_status'] = ('rejected' if any(request['acks'].values()) else
                'acknowledged' if len(request['acks']) == len(request['transactions']) else 'partial')
            return [dict(state='honda_can_subscription_transport_ack', session=sid,
                protocol=request['protocol'], transaction=transaction,
                transport_status=request['transport_status'], transport_code=status,
                status=request['status'], settings_accepted=request['status']=='accepted')]
        return []

    def observe(self, sid, message, payload, events, send=None, replies=None):
        if message != 0xc1:return
        request = self.requests.get(sid)
        candidate = payload[:1] == b'\x02' or payload[:2] == b'\x00\x02'
        if request is None:
            if candidate:events.append(dict(state='honda_can_unrequested', session=sid,
                bytes=len(payload), preview=payload[:64].hex()))
            return
        if len(payload) == 3 and payload[0] == 2:
            request['status'] = 'accepted' if payload[1] == 0 else 'rejected'
            events.append(dict(state='honda_can_subscription_response', session=sid,
                status=request['status'],scope=request['scope'], result_code=payload[1], settings_info=payload[2], payload=payload.hex()))
            if request.get('carhome_profile') == 'auto_scan':
                self.scan_call('reply', events, payload[1], payload[2])
        elif payload[:2] == b'\x00\x02':
            if request['scope']=='off':return
            carhome = request['protocol'] == CARHOME
            if carhome and (len(payload) < 15 or payload[11] != 0):
                return
            try:
                # Never fall back to guessed plaintext on a live session.
                allowed=request['api_ids']
                if carhome and request['status'] != 'accepted':
                    allowed = CARHOME_CORE_API_IDS
                elif request['scope'] in DIAGNOSTIC_SCOPES and request['status']=='pending':
                    allowed=request['previous_api_ids']
                    if request['scope'] == 'vehicle':
                        # A previous mask may still be active until acceptance.
                        # Never decode extension bits from a standard-mask frame.
                        allowed = range(1, 169) if allowed is None else allowed
                        allowed = tuple(api for api in request['api_ids'] if api in allowed)
                records = decode_records(payload, self.keys[sid], allowed)
                if carhome:
                    active_ids = request['can_ids'] if request['status'] == 'accepted' else CARHOME_CORE_CAN_IDS
                    records = [r for r in records if r['can_id'] in active_ids]
                elif request['scope'] not in DIAGNOSTIC_SCOPES:
                    records=[r for r in records if r['data_type']==0 and r['can_id'] in request['can_ids']]
            except ValueError as exc:
                events.append(dict(state='honda_can_data_invalid', session=sid,
                    error=str(exc), bytes=len(payload), preview=payload[:64].hex()))
                return
            if request.get('carhome_profile') == 'auto_scan' and request['status'] == 'accepted':
                self.scan_call('samples', events, records)
            request['received'] = True
            if payload[11] == 0 and records:
                request['normal_received'] = True
                if any(record['signals'] for record in records):
                    request['signals_received'] = True
                if any(0 <= record['signals'].get('152', -1) <= 400 for record in records):
                    request['speed_received'] = True
            events.append(dict(state='honda_can_data', session=sid, sequence=payload[2], scope=request['scope'],
                data_type=payload[11], vehicle_date=int.from_bytes(payload[3:7],'big'),
                vehicle_time=int.from_bytes(payload[7:11],'big'), header=payload[3:11].hex(),
                records=records, protocol=request['protocol'], settings_status=request['status'],
                transport_status=request['transport_status']))
            # Normal cyclic frames need no application ACK; completed diagnostics do.
            if payload[11] != 0 and send is not None and request['scope'] in DIAGNOSTIC_SCOPES:
                send(sid, 0xc2, bytes((1,payload[2],1)), events, replies, 'honda_can_receipt_sent')

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        events = []
        for sid, request in self.requests.items():
            if request['scope']=='off':continue
            if now-request['at'] >= 10 and not request.get('timeout_reported') and not request.get('normal_received'):
                request['timeout_reported'] = True
                phase = ('accepted_no_data' if request['status']=='accepted' else
                    'settings_rejected' if request['status']=='rejected' else
                    'transport_rejected' if request['transport_status']=='rejected' else
                    'no_settings_response' if request['transport_status']=='acknowledged' else 'no_transport_ack')
                events.append(dict(state='honda_can_subscription_timeout', session=sid,
                    status=request['status'], seconds=10, reason='No normal CAN data received',
                    retry=self.needs_request(sid, request['scope'], now), phase=phase, protocol=request['protocol'],
                    transaction=request['transaction'], transport_status=request['transport_status']))
        return events
