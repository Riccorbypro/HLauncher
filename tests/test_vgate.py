"""Fixture checks for the CR-Z live-data decoder and dashboard freshness."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from hlauncher import obd_service, vgate
from sdk.hlauncher_sdk.obd import composite_snapshot, vgate_values


def reply(read, data, rx=None):
    rx = rx or read.rx
    message = b'\x62' + read.did.to_bytes(2, 'big') + data
    frames = [bytes((0x10, len(message))) + message[:6]]
    frames.extend(bytes((0x21+index,)) + message[offset:offset+7]
                  for index, offset in enumerate(range(6, len(message), 7)))
    return '\r'.join(rx + frame.hex() for frame in frames) + '\r>'


class VgateReadings(unittest.TestCase):
    def test_battery_power_uses_current_and_voltage_from_one_validated_reply(self):
        read = vgate.BATTERY
        data = bytearray(read.size)
        data[4:6] = bytes.fromhex('f1ed')
        data[34:36] = (2880).to_bytes(2, 'big')
        self.assertEqual(vgate.readings(read, reply(read, data)),
                         {'current_a':-36.03, 'voltage_v':144, 'power_kw':-5.18832})
        data[34:36] = b'\0\0'
        self.assertEqual(vgate.readings(read, reply(read, data)), {'current_a':-36.03})
        data[4:6] = (11645).to_bytes(2, 'big', signed=True)
        data[34:36] = (2752).to_bytes(2, 'big')
        self.assertEqual(vgate.readings(read, reply(read, data)),
                         {'current_a':116.45, 'voltage_v':137.6, 'power_kw':16.02352})

    def test_requires_complete_isotp_from_the_selected_ecu(self):
        read = vgate.CVT
        data = bytearray(read.size)
        data[26] = 105
        valid = reply(read, data)
        self.assertEqual(vgate.readings(read, valid), {'cvt_c':65})
        self.assertEqual(vgate.readings(read, reply(read, data, '18DAF11D')), {})
        self.assertEqual(vgate.readings(read, valid.split('\r', 2)[0]), {})
        self.assertEqual(vgate.readings(read, valid.replace('18DAF10E21', '18DAF10E22')), {})
        self.assertEqual(vgate.readings(read, reply(read, data[:-1])), {})

    def test_last_valid_value_expires_at_five_seconds_even_when_reconnecting(self):
        state = {'state':'connecting', 'readings':{
            'current_a':{'value':0, 'monotonic':12},
            'cvt_c':{'value':65, 'monotonic':11},
        }}
        self.assertEqual(vgate_values(state, 15), {'current_a':0,'cvt_c':65})
        self.assertEqual(vgate_values(state, 16), {'current_a':0})
        self.assertEqual(vgate_values(state, 17), {})


class VgatePolling(unittest.IsolatedAsyncioTestCase):
    async def test_a_missed_reply_keeps_its_previous_sample_and_timestamp(self):
        raw = bytearray(vgate.BATTERY.size)
        raw[34:36] = (2880).to_bytes(2, 'big')
        responses = iter((reply(vgate.BATTERY, raw), 'NO DATA\r>'))
        commands = []
        async def command(text):
            commands.append(text)
            if text == vgate.BATTERY.command:
                return next(responses)
            if text == vgate.CVT.command:
                return 'NO DATA\r>'
            return 'OK\r>'

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/'obd-vgate.json'
            with patch.dict('os.environ', HLAUNCHER_VGATE_AUTOCONNECT='1', HLAUNCHER_RUNTIME_DIR=folder), \
                    patch.object(obd_service, 'VGATE_READINGS', source), \
                    patch.object(obd_service, 'VGATE_STATUS', Path(folder)/'status.json'):
                service = obd_service.Service()
                service.client = SimpleNamespace(is_connected=True)
                published = []
                async def next_sample(_):
                    published.append(obd_service.read_json(source)['readings'])
                    if len(published) == 2:
                        service.client.is_connected = False
                with patch.object(obd_service, 'asyncio', SimpleNamespace(sleep=next_sample)):
                    await service.vgate_poll(SimpleNamespace(command=command))
                last = published[-1]['power_kw']['monotonic']
                composite = composite_snapshot(now=last + 4, allow_ble=False)
        self.assertEqual(published[0], published[1])
        self.assertEqual(published[1]['power_kw']['value'], 0)
        for key, expected in (('current_a', 0), ('voltage_v', 144), ('power_kw', 0)):
            row = composite.readings[key]
            self.assertEqual((row.value, row.monotonic, row.age_seconds), (expected, last, 4))
        self.assertLessEqual(set(commands), vgate.COMMANDS)
