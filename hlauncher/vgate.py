"""Read-only CR-Z IMA and CVT requests confirmed through Vgate iCar BLE."""
from dataclasses import dataclass
import re


SERVICE = 'e7810a71-73ae-499d-8c15-faa9aef0c3f2'
UART = 'bef8d6c9-9c21-4c9e-b632-bd58c1009f9f'
SETUP = ('ATD','ATE0','ATL0','ATS0','ATH1','ATSP7','ATCP18','ATCAF1','ATCFC1','ATAT1','ATST96')
CVT_POLL_SECONDS = 3
FRAME = re.compile(r'([0-9A-F]{8})((?:[0-9A-F]{2}){1,8})')


@dataclass(frozen=True)
class Read:
    address: int
    did: int
    size: int

    @property
    def rx(self):
        return f'18DAF1{self.address:02X}'

    @property
    def setup(self):
        destination = f'DA{self.address:02X}F1'
        return ('ATSH' + destination, 'ATCRA' + self.rx, 'ATFCSH18' + destination,
                'ATFCSD30000A', 'ATFCSM1')

    @property
    def command(self):
        return f'22{self.did:04X}'


BATTERY = Read(0x03, 0x2010, 36)
CVT = Read(0x0E, 0x2301, 36)
COMMANDS = frozenset((*SETUP, *BATTERY.setup, BATTERY.command, *CVT.setup, CVT.command))


def packets(reply, responder):
    """Reassemble bounded ISO-TP from 29-bit ELM output."""
    result = []
    pending = bytearray()
    remaining = sequence = 0
    for line in reply.upper().replace('>', '').splitlines():
        text = ''.join(line.split())
        if not text or text in {'NODATA', 'OK'}:
            continue
        match = FRAME.fullmatch(text)
        if not match:
            return ()
        if match[1] != responder:
            continue
        frame = bytes.fromhex(match[2])
        kind, length = divmod(frame[0], 16)
        if kind == 0 and not remaining and 0 < length < len(frame):
            result.append(frame[1:1 + length])
        elif kind == 1 and not remaining and len(frame) == 8:
            size = length * 256 + frame[1]
            if not 7 < size <= 64:
                return ()
            pending = bytearray(frame[2:])
            remaining, sequence = size - len(pending), 1
        elif kind == 2 and remaining and length == sequence and len(frame) > 1:
            chunk = frame[1:1 + remaining]
            if len(chunk) < remaining and len(frame) != 8:
                return ()
            pending.extend(chunk)
            remaining -= len(chunk)
            sequence = (sequence + 1) % 16
            if not remaining:
                result.append(bytes(pending))
        else:
            return ()
    return () if remaining else result


def readings(spec, reply):
    echo = b'\x62' + spec.did.to_bytes(2, 'big')
    data = {packet[3:] for packet in packets(reply, spec.rx) if packet.startswith(echo)}
    if len(data) != 1:
        return {}
    (raw,) = data
    if len(raw) != spec.size:
        return {}
    if spec == BATTERY:
        current = int.from_bytes(raw[4:6], 'big', signed=True) * 0.01
        voltage = int.from_bytes(raw[34:36], 'big', signed=True) * 0.05
        result = {'current_a': round(current, 2)}
        if 50 <= voltage <= 250:
            result.update(voltage_v=round(voltage, 2), power_kw=round(current * voltage / 1000, 6))
        return result
    temperature = raw[26] - 40
    return {'cvt_c': temperature} if -40 <= temperature <= 170 else {}


class Reader:
    def __init__(self, adapter):
        self.adapter = adapter
        self.selected = None

    async def configure(self, commands):
        for command in commands:
            lines = [line.strip().upper() for line in
                     (await self.adapter.command(command)).replace('>', '').splitlines() if line.strip()]
            if not lines or lines[-1] != 'OK' or any(line not in (command, 'OK') for line in lines):
                raise RuntimeError(f'Vgate rejected {command}')

    async def read(self, spec):
        if spec != self.selected:
            await self.configure(spec.setup)
            self.selected = spec
        return readings(spec, await self.adapter.command(spec.command))
