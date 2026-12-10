"""Read-only CR-Z IMA, CVT and engine requests over Vgate iCar BLE."""
from dataclasses import dataclass
import re


SERVICE = 'e7810a71-73ae-499d-8c15-faa9aef0c3f2'
UART = 'bef8d6c9-9c21-4c9e-b632-bd58c1009f9f'
SETUP = ('ATD','ATE0','ATL0','ATS0','ATH1','ATSP7','ATCP18','ATCAF1','ATCFC1','ATAT1','ATST96')
IMA_POLL_SECONDS = 0.7
MIN_POLL_GAP_SECONDS = 0.12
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
VTEC = Read(0x10, 0x2612, 54)
ABSOLUTE_THROTTLE_PID = 0x11
BATTERY_SOC_PID = 0x5B
OIL_TEMPERATURE_PID = 0x5C
MODE01_PID_SIZES = {
    0x00: 4, 0x40: 4, ABSOLUTE_THROTTLE_PID: 1, BATTERY_SOC_PID: 1, OIL_TEMPERATURE_PID: 1,
}
MODE01_SETUP = ('ATSHDB33F1', 'ATCRA', 'ATFCSM0')
COMMANDS = frozenset((*SETUP, *MODE01_SETUP, *(f'01{pid:02X}' for pid in MODE01_PID_SIZES),
                      *(command for read in (BATTERY, CVT, VTEC) for command in (*read.setup, read.command))))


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
    if spec == CVT:
        temperature = raw[26] - 40
        return {'cvt_c': temperature} if -40 <= temperature <= 170 else {}
    if spec == VTEC:
        # OBDb's 2015 2612 fixture numbers bits MSB-first after the DID echo.
        flags = raw[21]
        return {'vtec_pressure_switch': bool(flags & 0x02), 'vtec_solenoid_command': bool(flags & 0x01)}
    return {}


def mode01_pid_payloads(pid: int, reply: str) -> dict[str, bytes]:
    """Decode exact-length, unambiguous Mode 01 replies by responding ECU."""
    size = MODE01_PID_SIZES[pid]
    responders = {match[1] for line in reply.upper().replace('>', '').splitlines()
                  if (match := FRAME.fullmatch(''.join(line.split()))) and match[1].startswith('18DAF1')}
    echo = bytes((0x41, pid))
    result = {}
    for responder in responders:
        replies = {packet[2:] for packet in packets(reply, responder) if packet.startswith(echo)}
        if len(replies) == 1:
            (payload,) = replies
            if len(payload) == size:
                result[responder] = payload
    return result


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

    async def select(self, setup):
        if setup != self.selected:
            self.selected = None
            await self.configure(setup)
            self.selected = setup

    async def read(self, spec):
        await self.select(spec.setup)
        return readings(spec, await self.adapter.command(spec.command))

    async def read_mode01(self, pid: int) -> dict[str, bytes]:
        if pid not in MODE01_PID_SIZES:
            raise ValueError('Vgate Mode 01 PID not allowed')
        await self.select(MODE01_SETUP)
        return mode01_pid_payloads(pid, await self.adapter.command(f'01{pid:02X}'))
