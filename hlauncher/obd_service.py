"""Isolated BLE ELM327 reader. Never changes adapter power, pairing or profiles."""
import asyncio
import json
import logging
from logging.handlers import RotatingFileHandler
import re
import signal
import time
from .config import STATE_DIR, LOG_DIR
from . import vgate
from .obd import VGATE_RADIO, VGATE_READINGS, VGATE_STATUS, atomic_json, read_json, vgate_enabled

log = logging.getLogger('obd')
FOLDER = STATE_DIR/'obd'
# Known serial-over-GATT layouts. Unknown layouts are reported, never guessed.
UARTS = [
    ('0000ffe0-0000-1000-8000-00805f9b34fb','0000ffe1-0000-1000-8000-00805f9b34fb','0000ffe1-0000-1000-8000-00805f9b34fb'),
    ('6e400001-b5a3-f393-e0a9-e50e24dcca9e','6e400002-b5a3-f393-e0a9-e50e24dcca9e','6e400003-b5a3-f393-e0a9-e50e24dcca9e'),
    ('0000fff0-0000-1000-8000-00805f9b34fb','0000fff2-0000-1000-8000-00805f9b34fb','0000fff1-0000-1000-8000-00805f9b34fb'),
]
PIDS = {'coolant':0x05, 'oil':0x5c, 'ltft':0x07, 'maf':0x10, 'rpm':0x0c}


def response_bytes(reply, pid):
    """Headers off, one ECU response per line; choose the first matching ECU."""
    for line in re.split(r'[\r\n>]', reply.upper()):
        compact = re.sub(r'\s+', '', line)
        if not re.fullmatch(r'[0-9A-F]+',compact) or len(compact)%2:
            continue
        data = bytes.fromhex(compact)
        if data[:2] == bytes((0x41,pid)):
            return data[2:]
    return None


def decode_pid(pid, data):
    if not data:return None
    if pid in (0x05,0x5c):return (data[0]-40)*9/5+32
    if pid == 0x07:return (data[0]-128)*100/128
    if pid == 0x10 and len(data)>=2:return (data[0]*256+data[1])/100
    if pid == 0x0c and len(data)>=2:return int.from_bytes(data[:2],'big')/4
    return None


def supported_pids(base, data):
    if data is None or len(data)<4:return set()
    bits = int.from_bytes(data[:4],'big')
    return {base+i for i in range(1,33) if bits & (1 << (32-i))}


class VgateEngineReadings:
    """Start at most one optional query when the primary polling gap permits."""

    MIN_BUDGET_SECONDS = 0.3
    POLL_SECONDS = {'vtec': 2, 'oil': 3, 'soc': 2, 'throttle': 1}
    MODE01_FIELDS = {'oil': (0x40, vgate.OIL_TEMPERATURE_PID, 'oil_temp_c'),
                     'soc': (0x40, vgate.BATTERY_SOC_PID, 'soc_percent'),
                     'throttle': (0x00, vgate.ABSOLUTE_THROTTLE_PID, 'throttle_percent')}
    MAX_MISSES = 3

    def __init__(self, reader: vgate.Reader):
        self.reader = reader
        self.next_at = dict.fromkeys(self.POLL_SECONDS, 0)
        self.misses = dict.fromkeys(self.POLL_SECONDS, 0)
        self.mode01_support: dict[int, dict[str, set[int]]] = {}

    async def poll(self, now: float, budget: float) -> dict[str, int | float | bool]:
        if budget < self.MIN_BUDGET_SECONDS:
            return {}
        field = min(self.next_at, key=self.next_at.get, default=None)
        if field is None or now < self.next_at[field]:
            return {}
        self.next_at[field] = now + self.POLL_SECONDS[field]
        try:
            # A cancelled ELM request can still own the next prompt. Finish
            # this transaction before switching routes. If the adapter-level
            # command times out, let the service disconnect the session.
            samples = await self._read(field)
        except RuntimeError as exc:
            self.reader.selected = None
            log.debug('Vgate %s check failed: %s', field, exc)
            samples = None
        if samples is not None:
            self.misses[field] = 0
            return samples
        self.misses[field] += 1
        if self.misses[field] >= self.MAX_MISSES:
            del self.next_at[field]
        return {}

    async def _read(self, field):
        if field == 'vtec':
            return await self.reader.read(vgate.VTEC) or None
        support_pid, pid, name = self.MODE01_FIELDS[field]
        if support_pid not in self.mode01_support:
            bitmaps = await self.reader.read_mode01(support_pid)
            if not bitmaps:
                return None
            supported = {ecu: supported_pids(support_pid, bitmap) for ecu, bitmap in bitmaps.items()}
            self.mode01_support[support_pid] = supported
            for key, (group, candidate, _) in self.MODE01_FIELDS.items():
                if group == support_pid and not any(candidate in pids for pids in supported.values()):
                    self.next_at.pop(key, None)
            return {}
        supported = self.mode01_support[support_pid]
        replies = await self.reader.read_mode01(pid)
        values = {payload[0] for ecu, payload in replies.items() if pid in supported.get(ecu, ())}
        if len(values) != 1:
            return None
        (raw,) = values
        return {name: raw - 40 if field == 'oil' else raw * 100 / 255}


def radio_ready(now=None, path=None):
    now = time.monotonic() if now is None else now
    state = read_json(path or FOLDER/'radio.json')
    age = now-state.get('monotonic',0)
    return bool(state.get('ready') and 0 <= age < 3)


def select_uart(services, *, hybrid=False):
    layouts = ((vgate.SERVICE, vgate.UART, vgate.UART),) if hybrid else UARTS
    for service, tx_uuid, rx_uuid in layouts:
        entry = next((s for s in services if s.uuid.lower()==service),None)
        if entry is None:continue
        tx = next((c for c in entry.characteristics if c.uuid.lower()==tx_uuid),None)
        rx = next((c for c in entry.characteristics if c.uuid.lower()==rx_uuid),None)
        if tx and rx and {'write','write-without-response'}.intersection(tx.properties) and {'notify','indicate'}.intersection(rx.properties):
            return tx,rx
    raise RuntimeError('Unsupported BLE serial layout; see OBD log for service UUIDs')


class Elm:
    def __init__(self, client, tx, rx, *, hybrid=False):
        self.client,self.tx,self.rx = client,tx,rx
        self.hybrid = hybrid
        self.buffer = bytearray()
        self.prompt = asyncio.Event()

    def notify(self, sender, data):
        if len(self.buffer)+len(data)>16384:
            self.buffer.clear()
            self.buffer.extend(b'BUFFER ERROR>')
            self.prompt.set()
            return
        self.buffer.extend(data)
        if b'>' in self.buffer:self.prompt.set()

    async def command(self, command, timeout=3):
        # Explicit allowlist: adapter setup + read-only current-data requests.
        allowed = (command in vgate.COMMANDS if self.hybrid else
                   command in ('ATI','ATE0','ATL0','ATS0','ATH0','ATSP0') or bool(re.fullmatch(r'01[0-9A-F]{2}',command)))
        if not allowed:
            raise ValueError('OBD command not allowed')
        self.buffer.clear(); self.prompt.clear()
        payload=(command+'\r').encode('ascii')
        for offset in range(0,len(payload),20):
            await asyncio.wait_for(self.client.write_gatt_char(self.tx,payload[offset:offset+20],
                response='write' in self.tx.properties),2)
        await asyncio.wait_for(self.prompt.wait(),timeout)
        reply=self.buffer.decode('ascii','replace')
        log.debug('%s -> %s',command,repr(reply))
        return reply


class Service:
    def __init__(self):
        self.hybrid = vgate_enabled()
        self.radio_path = VGATE_RADIO if self.hybrid else None
        self.status_path = VGATE_STATUS if self.hybrid else FOLDER/'status.json'
        self.config_path = FOLDER/('config-vgate.json' if self.hybrid else 'config.json')
        self.auto_paused = False
        self.state = dict(state='disconnected',message='No OBD dongle connected',devices=[],readings={},supported=[])
        self.devices = {}
        self.names = {}
        self.operation = None
        self.ready_since = None
        self.last_command = 0
        self.retry_at = self.last_publish = 0
        self.target = read_json(self.config_path).get('target')
        self.client = None
        self.scan_requested = False
        self.browsing = False

    def publish(self, **fields):
        if fields.get('state') and fields['state'] != self.state.get('state'):
            log.info('%s: %s',fields['state'],fields.get('message',''))
        self.state.update(fields)
        self.state['monotonic'] = time.monotonic()
        self.state['target'] = self.target
        atomic_json(self.status_path,self.state)

    def save_target(self, target):
        atomic_json(self.config_path,dict(target=target))
        self.target = target

    async def stop_operation(self):
        if self.operation:
            self.operation.cancel()
            try:await self.operation
            except (asyncio.CancelledError,Exception):pass
            self.operation = None

    async def scan(self, *, automatic=False):
        from bleak import BleakScanner
        self.publish(state='scanning',message='Scanning for BLE dongles…',readings={})
        radio_address=read_json(self.radio_path or FOLDER/'radio.json').get('radio_address')
        def found(device, advertisement):
            if device.address.upper()==radio_address:return
            if self.hybrid:
                name = (advertisement.local_name or device.name or '').strip().lower()
                if name != 'ios-vlink' and vgate.SERVICE not in {item.lower() for item in advertisement.service_uuids}:
                    return
            self.devices[device.address.upper()] = device
            self.names[device.address.upper()] = advertisement.local_name or device.name or 'Unnamed BLE device'
        scanner=BleakScanner(detection_callback=found,adapter='hci0')
        async with scanner:
            await asyncio.sleep(4)
        rows=[dict(address=d.address.upper(),name=self.names.get(d.address.upper()) or d.name or 'Unnamed BLE device') for d in self.devices.values()]
        rows.sort(key=lambda row:(not any(word in row['name'].lower() for word in ('obd','elm','vlink','veepeak')),row['name']))
        self.publish(state='disconnected',message='Select your adapter' if rows else 'No BLE devices found',devices=rows)
        if automatic:
            if len(rows) == 1:
                self.save_target(rows[0]['address'])
            elif len(rows) > 1:
                self.browsing = True
            else:
                self.retry_at = time.monotonic() + 20
        log.info('Discovery complete: %d devices',len(rows))

    async def connect(self):
        from bleak import BleakClient, BleakScanner
        try:
            self.publish(state='connecting',message='Connecting to OBD dongle…',readings={},supported=[])
            device = self.devices.get(self.target)
            if device is None:
                # A bounded, LE-only rediscovery, only after the radio is healthy.
                device = await BleakScanner.find_device_by_address(self.target,timeout=4,adapter='hci0')
            if device is None:raise RuntimeError('Saved dongle not found')
            self.client=BleakClient(device,adapter='hci0',timeout=8)
            await asyncio.wait_for(self.client.connect(),10)
            services = self.client.services
            log.info('GATT services: %s',[(s.uuid,[(c.uuid,c.properties) for c in s.characteristics]) for s in services])
            tx,rx = select_uart(services, hybrid=self.hybrid)
            elm=Elm(self.client,tx,rx, hybrid=self.hybrid)
            await asyncio.wait_for(self.client.start_notify(rx,elm.notify),3)
            self.publish(state='initializing',message='Checking the adapter and vehicle…',device_name=device.name or self.target)
            if self.hybrid:
                await self.vgate_poll(elm)
                raise RuntimeError('OBD dongle disconnected')
            identity = await elm.command('ATI')
            if not any(x in identity.upper() for x in ('ELM','STN','OBD')):
                raise RuntimeError('Device did not identify as an ELM-compatible adapter')
            for command in ('ATE0','ATL0','ATS0','ATH0','ATSP0'):
                reply = await elm.command(command)
                if 'OK' not in reply.upper():raise RuntimeError('Adapter rejected '+command)
            support = set()
            for base in (0x00,0x20,0x40):
                if base and base not in support:break
                reply=await elm.command(f'01{base:02X}',timeout=12 if base==0 else 3)
                payload=response_bytes(reply,base)
                if payload is None:raise RuntimeError('No vehicle response; check ignition and OBD connection')
                support |= supported_pids(base,payload)
            names=[name for name,pid in PIDS.items() if pid in support]
            self.publish(state='connected',message=f'Connected to {device.name or self.target} · live data',supported=names,readings={},adapter_identity=identity.strip('>\r\n '))
            log.info('Connected; supported gauge PIDs: %s',names)
            readings={}
            failures=0
            while self.client.is_connected:
                for name in names:
                    pid=PIDS[name]
                    reply=await elm.command(f'01{pid:02X}')
                    value=decode_pid(pid,response_bytes(reply,pid))
                    if value is None:
                        readings.pop(name,None);failures+=1
                    else:
                        failures=0
                        readings[name]=dict(value=value,monotonic=time.monotonic())
                    self.publish(readings=dict(readings))
                    if failures>=4:raise RuntimeError('Vehicle stopped returning gauge data')
                    await asyncio.sleep(.15)
                await asyncio.sleep(.4 if names else 1)
            raise RuntimeError('OBD dongle disconnected')
        except Exception:
            if self.hybrid:
                self.devices.pop(self.target, None)
            raise
        finally:
            if self.client:
                try:await asyncio.wait_for(self.client.disconnect(),2)
                except Exception:log.warning('BLE disconnect timed out or failed',exc_info=True)
                self.client=None

    async def vgate_poll(self, adapter):
        reader = vgate.Reader(adapter)
        await reader.configure(vgate.SETUP)
        engine = VgateEngineReadings(reader)
        readings = read_json(VGATE_READINGS).get('readings', {})
        if not isinstance(readings, dict):
            readings = {}
        next_cvt = failures = 0
        while self.client.is_connected:
            started = time.monotonic()
            result = await reader.read(vgate.BATTERY)
            failures = 0 if result else failures + 1
            sampled = time.monotonic()
            readings.update({key: dict(value=value, monotonic=sampled) for key, value in result.items()})
            if started >= next_cvt:
                result = await reader.read(vgate.CVT)
                sampled = time.monotonic()
                readings.update({key: dict(value=value, monotonic=sampled) for key, value in result.items()})
                next_cvt = started + vgate.CVT_POLL_SECONDS
            atomic_json(VGATE_READINGS, dict(readings=readings))
            self.publish(state='connected', message='Vgate live readings')
            if failures >= 4:
                raise RuntimeError('No usable IMA battery replies')
            now = time.monotonic()
            next_ima = started + vgate.IMA_POLL_SECONDS
            deadline = min(next_cvt, next_ima - vgate.MIN_POLL_GAP_SECONDS)
            result = await engine.poll(now, deadline - now)
            if result:
                sampled = time.monotonic()
                readings.update({key: dict(value=value, monotonic=sampled) for key, value in result.items()})
                atomic_json(VGATE_READINGS, dict(readings=readings))
            await asyncio.sleep(max(vgate.MIN_POLL_GAP_SECONDS, next_ima - time.monotonic()))

    async def run(self):
        self.publish()
        while True:
            now=time.monotonic()
            ready=radio_ready(now, self.radio_path) if self.hybrid else radio_ready(now)
            if not ready:
                self.ready_since=None
                await self.stop_operation()
                self.scan_requested=False
                self.browsing=False
                if self.state['state'] != 'paused':
                    self.publish(state='paused',message='Waiting for radio connection · radio has priority',readings={})
            elif self.ready_since is None:
                self.ready_since=now
            command=read_json(FOLDER/'command.json')
            if command.get('id',0)>self.last_command:
                self.last_command=command['id']
                if abs(time.time()-command.get('time',0))<15:
                    action=command.get('action')
                    if action=='disconnect':
                        if self.hybrid:
                            self.auto_paused = True
                        else:
                            self.save_target(None)
                        await self.stop_operation()
                        self.publish(state='disconnected',message='OBD dongle disconnected',readings={})
                    elif action=='scan' and ready:
                        await self.stop_operation()
                        self.devices.clear()
                        self.scan_requested=True
                        self.browsing=True
                    elif action=='connect' and ready:
                        address=command.get('address','').upper()
                        if (re.fullmatch(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}',address)
                                and address != read_json(self.radio_path or FOLDER/'radio.json').get('radio_address')
                                and (not self.hybrid or address in self.devices)):
                            self.save_target(address)
                            self.auto_paused = False
                            await self.stop_operation()
                            self.scan_requested=False
                            self.browsing=False
                            self.retry_at=0
            if self.operation and self.operation.done():
                try:self.operation.result()
                except asyncio.CancelledError:pass
                except Exception as exc:
                    log.exception('OBD operation failed')
                    self.publish(state='error',message=str(exc)[:140],readings={})
                    self.retry_at=now+30
                self.operation=None
            if ready and self.ready_since is not None and now-self.ready_since>=5 and self.operation is None:
                if self.scan_requested:
                    self.scan_requested=False
                    self.operation=asyncio.create_task(self.scan())
                elif self.target and not self.browsing and not self.auto_paused and now>=self.retry_at:
                    self.operation=asyncio.create_task(self.connect())
                elif self.hybrid and not self.target and not self.browsing and not self.auto_paused and now>=self.retry_at:
                    self.devices.clear()
                    self.operation=asyncio.create_task(self.scan(automatic=True))
                elif self.state['state']=='paused':
                    self.publish(state='disconnected',message='Ready · tap Scan')
            if now-self.last_publish>=1:
                self.publish();self.last_publish=now
            await asyncio.sleep(.2)


async def main():
    LOG_DIR.mkdir(parents=True,exist_ok=True)
    handler=RotatingFileHandler(LOG_DIR/'obd-ble.log',maxBytes=2*1024*1024,backupCount=2)
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    from sdk.hlauncher_sdk.logging import DebugFilter
    handler.addFilter(DebugFilter())
    log.addHandler(handler);log.setLevel(logging.DEBUG)
    service=Service()
    task=asyncio.current_task()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM,task.cancel)
    try:
        import bleak
        await service.run()
    finally:
        await service.stop_operation()


if __name__=='__main__':
    try:asyncio.run(main())
    except asyncio.CancelledError:pass
