"""KTunerFlash V1.2 FTDI transport and the verified Windows OBD field decoder."""
from contextlib import contextmanager
from dataclasses import dataclass
from array import array
import fcntl
import os
from pathlib import Path
import select
import struct
import termios
import time

def find_ktuners(serial):
    matches = []
    for tty in sorted(Path("/sys/class/tty").glob("ttyUSB*")):
        port = tty.resolve()
        for usb in port.parents:
            vendor = usb / "idVendor"
            if not vendor.is_file():
                continue
            if (vendor.read_text().strip(), (usb / "idProduct").read_text().strip()) != (
                "0403", "6001"
            ):
                break
            product = usb / "product"
            usb_serial = usb / "serial"
            if not product.is_file() or product.read_text().strip() != "KTuner Flash v1.2":
                break
            if serial and (not usb_serial.is_file() or usb_serial.read_text().strip() != serial):
                break
            latency = next(
                (parent / "latency_timer" for parent in port.parents
                 if (parent / "latency_timer").is_file()),
                None,
            )
            matches.append((Path("/dev") / tty.name, latency))
            break
    return matches


def set_lines(fd, request, bits):
    fcntl.ioctl(fd, request, array("i", [bits]))


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    tag: int
    offset: int
    fmt: str
    divisor: float
    bias: float
    unit: str
    digits: int = 1


# Offsets start at the two-byte 26xx identifier, following the 62 marker.
FIELDS = (
    Field('rpm', 'Engine RPM', 0x2610, 8, 'H', 4, 0, 'rpm', 0),
    Field('map_kpa', 'Manifold pressure', 0x2610, 50, 'H', 76, 0, 'kPa abs', 2),
    Field('coolant_c', 'Coolant temperature', 0x2610, 13, 'B', 1, -40, 'C'),
    Field('intake_c', 'Intake temperature', 0x2610, 15, 'B', 1, -40, 'C'),
    Field('battery_v', 'Battery voltage', 0x2610, 24, 'B', 10, 0, 'V'),
    Field('speed_kph', 'Vehicle speed', 0x2610, 20, 'B', 1, 0, 'km/h'),
    Field('throttle_pct', 'Throttle plate', 0x2612, 10, 'H', 200, 0, '%', 2),
    Field('ignition_deg', 'Ignition advance', 0x2610, 23, 'B', 2, -64, 'deg'),
    Field('gear', 'Reported gear', 0x2612, 46, 'B', 1, 0, '', 0),
    Field('lambda', 'Wideband lambda', 0x2611, 10, 'H', 32768, 0, '', 4),
    Field('stft_pct', 'Short-term trim B1', 0x2611, 12, 'B', 1.28, -100, '%', 2),
    Field('ltft_pct', 'Long-term trim B1', 0x2611, 13, 'B', 1.28, -100, '%', 2),
    Field('knock_retard_deg', 'Knock retard', 0x2662, 10, 'B', 2, 0, 'deg'),
    Field('knock_control', 'Knock control', 0x2662, 12, 'B', 128, 0, 'ratio', 4),
)


def find_group(payload, tag):
    """Mirror FindIn's primary F0 mask and the 2612 fallback mask."""
    needle = tag.to_bytes(2, 'big')
    masks = (0xF0, 0x3F) if tag == 0x2612 else (0xF0,)
    for mask in masks:
        start = 0
        while True:
            index = payload.find(needle, start)
            if index < 0:
                break
            if index + 2 < len(payload) and payload[index + 2] & mask == mask:
                return index
            start = index + 1
    return None


def decode(frame):
    if len(frame) < 6 or frame[0] != 0xB0:
        raise ValueError('missing B0 packet header')
    if int.from_bytes(frame[1:3], 'little') != len(frame) - 3:
        raise ValueError('packet length mismatch')
    payload = frame[3:]
    if not payload.startswith(b'\x62\x26\x10'):
        raise ValueError('unsupported telemetry layout (expected 62 26 10)')
    groups = {tag: find_group(payload, tag) for tag in (0x2610, 0x2611, 0x2612)}
    # Knock getters search for 62 26 62, then read byte +11/+13.
    knock = payload.find(b'\x62\x26\x62')
    groups[0x2662] = knock + 1 if knock >= 0 else None
    values = {}
    for field in FIELDS:
        base = groups[field.tag]
        value = None
        if base is not None:
            offset = base + field.offset
            size = struct.calcsize('>' + field.fmt)
            if offset + size <= len(payload):
                raw = struct.unpack_from('>' + field.fmt, payload, offset)[0]
                # Windows switches MAP to calibration-specific handling for 4B01.
                # Missing/zero oxygen and trim bytes trigger alternate bank paths.
                if not ((field.key == 'map_kpa' and raw in (0, 0x4B01)) or
                        (field.key in ('lambda', 'stft_pct', 'ltft_pct') and raw == 0)):
                    value = raw / field.divisor + field.bias
        values[field.key] = value
    values['afr_gasoline'] = values['lambda'] * 14.7 if values['lambda'] is not None else None
    return values


@contextmanager
def serial_port(device, latency):
    fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    previous = None
    old_latency = None
    try:
        fcntl.ioctl(fd, termios.TIOCEXCL)
        previous = termios.tcgetattr(fd)
        attrs = termios.tcgetattr(fd)
        attrs[:6] = [0, 0, termios.CS8 | termios.CREAD | termios.CLOCAL, 0,
                     termios.B1000000, termios.B1000000]
        attrs[6][termios.VMIN] = 1
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
        if latency is not None:
            old_latency = latency.read_text().strip()
            latency.write_text('1\n')
        set_lines(fd, termios.TIOCMBIC, termios.TIOCM_DTR | termios.TIOCM_RTS)
        time.sleep(0.08)
        termios.tcflush(fd, termios.TCIFLUSH)
        os.write(fd, b'VV')
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            if select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
                if not os.read(fd, 4096):
                    raise OSError('USB device disconnected')
        yield fd
    finally:
        try:
            if old_latency is not None:
                try:
                    latency.write_text(old_latency + '\n')
                except OSError:
                    pass
            if previous is not None:
                try:
                    termios.tcsetattr(fd, termios.TCSANOW, previous)
                except (OSError, termios.error):
                    pass
        finally:
            os.close(fd)


class PacketReader:
    """Retain partial/queued UART bytes across reads and request timeouts."""
    def __init__(self, fd):
        self.fd = fd
        self.buffer = bytearray()
        self.discarded = 0

    def extract(self):
        while self.buffer:
            marker = self.buffer.find(b'\xb0')
            if marker < 0:
                self.discarded += len(self.buffer)
                self.buffer.clear()
                return None
            self.discarded += marker
            del self.buffer[:marker]
            if len(self.buffer) < 3:
                return None
            length = int.from_bytes(self.buffer[1:3], 'little')
            if not 3 <= length <= 4093:
                del self.buffer[0]
                self.discarded += 1
                continue
            if len(self.buffer) < 6:
                return None
            if self.buffer[3:6] != b'\x62\x26\x10':
                del self.buffer[0]
                self.discarded += 1
                continue
            if len(self.buffer) < length + 3:
                return None
            frame = bytes(self.buffer[:length+3])
            del self.buffer[:length+3]
            return frame
        return None

    def poll(self, timeout=0.15):
        frame = self.extract()
        if frame is not None:
            return frame
        if os.write(self.fd, b'\xb0') != 1:
            raise OSError('live request was not written')
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(0, deadline - time.monotonic())
            if not select.select([self.fd], [], [], remaining)[0]:
                break
            chunk = os.read(self.fd, 4096)
            if not chunk:
                raise OSError('USB device disconnected')
            self.buffer.extend(chunk)
            frame = self.extract()
            if frame is not None:
                return frame
        raise TimeoutError(f'telemetry timeout ({len(self.buffer)} partial bytes)')


def poll(fd, timeout=0.8):
    return PacketReader(fd).poll(timeout)
