"""Fixture checks for the CR-Z live-data decoder and dashboard freshness."""
import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from hlauncher import obd_service, vgate
from sdk.hlauncher_sdk.obd import composite_snapshot, vgate_values


# First response in the OBDb 2015 DA10.10.222612 fixture at dfa7ed1a5c49.
VTEC_CAPTURE = '\r'.join((
    '18DAF1101039622612FFFFC0',
    '18DAF11021001E3F30180000',
    '18DAF11022224F01B101B01E',
    '18DAF110234B01B003020100',
    '18DAF1102428000000000000',
    '18DAF1102500000000000000',
    '18DAF1102600000000010001',
    '18DAF1102700000002D1006D',
    '18DAF1102886F95555555555',
)) + '\r>'


def reply(read, data, rx=None):
    rx = rx or read.rx
    message = b'\x62' + read.did.to_bytes(2, 'big') + data
    frames = [bytes((0x10, len(message))) + message[:6]]
    frames.extend(bytes((0x21+index,)) + message[offset:offset+7]
                  for index, offset in enumerate(range(6, len(message), 7)))
    return '\r'.join(rx + frame.hex() for frame in frames) + '\r>'


class VgateReadings(unittest.TestCase):
    def test_2015_vtec_capture_distinguishes_switch_feedback_from_solenoid_command(self):
        self.assertEqual(vgate.readings(vgate.VTEC, VTEC_CAPTURE),
                         {'vtec_pressure_switch': True, 'vtec_solenoid_command': False})
        changed = VTEC_CAPTURE.replace('234B01B003020100', '234B01B003010100')
        self.assertEqual(vgate.readings(vgate.VTEC, changed),
                         {'vtec_pressure_switch': False, 'vtec_solenoid_command': True})
        for malformed in (VTEC_CAPTURE.replace('18DAF110', '18DAF111'),
                          VTEC_CAPTURE.replace('622612', '622613'),
                          VTEC_CAPTURE.replace('1039', '1038'),
                          VTEC_CAPTURE.rsplit('\r', 2)[0]):
            with self.subTest(reply=malformed):
                self.assertEqual(vgate.readings(vgate.VTEC, malformed), {})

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
    async def test_oil_requires_an_advertising_ecu_and_valid_reply_from_that_ecu(self):
        commands = []
        for bitmap, replies, expected in (
            ('18DAF11006414000000000', [], {}),
            ('18DAF110054140000010', [], {}),
            ('18DAF11006414000000010', ['18DAF11103415C8C', '18DAF11004415C2800', '18DAF11003415C28'],
             {'oil_temp_c': 0}),
        ):
            with self.subTest(bitmap=bitmap):
                commands.clear()
                samples = iter(replies)

                async def command(text):
                    commands.append(text)
                    if text == '0140':
                        return bitmap + '\r>'
                    if text == '015C':
                        return next(samples, 'NO DATA') + '\r>'
                    if text == '222612':
                        return 'NO DATA\r>'
                    return 'OK\r>'

                reader = vgate.Reader(SimpleNamespace(command=command))
                engine = obd_service.VgateEngineReadings(reader)
                self.assertEqual(await engine.poll(0, budget=0.1), {})
                self.assertEqual(commands, [])
                readings = [await engine.poll(now, budget=0.5) for now in range(12)]
                self.assertEqual([row for row in readings if row], [expected] if expected else [])
                self.assertEqual(commands.count('015C'), len(replies))
                self.assertLessEqual(set(commands), vgate.COMMANDS)

    async def test_soc_uses_an_advertising_ecu_and_preserves_zero(self):
        commands = []
        replies = iter(('18DAF11103415BFF', '18DAF11004415B0000', '18DAF11003415B00',
                        '18DAF11003415B80'))

        async def command(text):
            commands.append(text)
            if text == '0140':
                return '18DAF11006414000000020\r>'
            if text == '015B':
                return next(replies, 'NO DATA') + '\r>'
            if text == '222612':
                return 'NO DATA\r>'
            return 'OK\r>'

        optional = obd_service.VgateEngineReadings(vgate.Reader(SimpleNamespace(command=command)))
        results = [await optional.poll(now, budget=0.5) for now in range(14)]
        self.assertEqual(commands.count('0140'), 1)
        self.assertIn({'soc_percent': 0}, results)
        self.assertIn({'soc_percent': 128 * 100 / 255}, results)
        self.assertNotIn({'soc_percent': 100}, results)
        self.assertNotIn('015C', commands)

    async def test_absolute_throttle_requires_pid_00_support_from_the_replying_ecu(self):
        commands = []
        replies = iter(('18DAF111034111FF', '18DAF1100441112900', '18DAF11003411129',
                        '18DAF11003411100'))

        async def command(text):
            commands.append(text)
            if text == '0100':
                return '18DAF11006410000008000\r>'
            if text == '0111':
                return next(replies, 'NO DATA') + '\r>'
            if text == '0140':
                return '18DAF11006414000000000\r>'
            if text == '222612':
                return 'NO DATA\r>'
            return 'OK\r>'

        optional = obd_service.VgateEngineReadings(vgate.Reader(SimpleNamespace(command=command)))
        results = [await optional.poll(now, budget=0.5) for now in range(20)]
        self.assertEqual([row for row in results if row],
                         [{'throttle_percent': 41 * 100 / 255}, {'throttle_percent': 0}])
        self.assertEqual(commands.count('0100'), 1)
        self.assertEqual(commands.count('0140'), 1)
        self.assertLessEqual(set(commands), vgate.COMMANDS)

    async def test_hybrid_elm_allows_only_the_exact_new_engine_queries_and_routes(self):
        writes = []
        tx = SimpleNamespace(properties=['write'])

        async def write(_char, data, **_kwargs):
            writes.append(data)
            elm.notify(None, b'OK\r>')

        elm = obd_service.Elm(SimpleNamespace(write_gatt_char=write), tx, None, hybrid=True)
        for text in ('0100', '0111', '0140', '015B', '015C', '222612', 'ATSHDA10F1', 'ATSHDB33F1'):
            self.assertEqual(await elm.command(text), 'OK\r>')
        for text in ('010C', '014C', '015A', '222613', '2E2612', 'ATSHDA11F1', '04'):
            with self.subTest(command=text), self.assertRaises(ValueError):
                await elm.command(text)
        self.assertEqual(len(writes), 8)

    async def test_slow_optional_checks_finish_before_primary_reads_resume(self):
        battery = bytearray(vgate.BATTERY.size)
        battery[34:36] = (2880).to_bytes(2, 'big')
        cvt = bytearray(vgate.CVT.size)
        cvt[26] = 105
        commands = []
        now = [12]
        published = []
        completed = []
        wait = asyncio.sleep

        async def command(text):
            commands.append(text)
            if text == vgate.BATTERY.command:
                return reply(vgate.BATTERY, battery)
            if text == vgate.CVT.command:
                return reply(vgate.CVT, cvt)
            if text == '222612':
                await wait(.65)  # Longer than the former optional deadline.
                completed.append(text)
                return 'NO DATA\r>'
            if text == '0140':
                return '18DAF11006414000000010\r>'
            if text == '015C':
                return '18DAF11003415C8C\r>'
            return 'OK\r>'

        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ', HLAUNCHER_RUNTIME_DIR=folder):
            source = Path(folder) / 'obd-vgate.json'
            with patch.object(obd_service, 'VGATE_READINGS', source), \
                    patch.object(obd_service, 'time', SimpleNamespace(monotonic=lambda: now[0])):
                service = obd_service.Service()
                service.status_path = Path(folder) / 'obd-status.json'
                service.client = SimpleNamespace(is_connected=True)

                async def next_sample(_):
                    published.append(obd_service.read_json(source)['readings'])
                    now[0] += 0.7
                    if len(published) == 22:
                        service.client.is_connected = False

                with patch.object(obd_service.asyncio, 'sleep', next_sample):
                    await service.vgate_poll(SimpleNamespace(command=command))
                snapshot = composite_snapshot(now=now[0], allow_ble=False)
        self.assertEqual(commands.count('222612'), 3)
        self.assertEqual(completed, ['222612'] * 3)
        self.assertEqual(commands.count(vgate.BATTERY.command), len(published))
        self.assertGreaterEqual(commands.count(vgate.CVT.command), 4)
        self.assertTrue(all('power_kw' in batch and 'cvt_c' in batch for batch in published))
        self.assertEqual(snapshot.readings['oil_temp_c'].value, 100)
        self.assertNotIn('vtec_solenoid_command', snapshot.readings)
        self.assertLessEqual(set(commands), vgate.COMMANDS)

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
                with patch.object(obd_service.asyncio, 'sleep', next_sample):
                    await service.vgate_poll(SimpleNamespace(command=command))
                last = published[-1]['power_kw']['monotonic']
                composite = composite_snapshot(now=last + 4, allow_ble=False)
        self.assertEqual(published[0], published[1])
        self.assertEqual(published[1]['power_kw']['value'], 0)
        for key, expected in (('current_a', 0), ('voltage_v', 144), ('power_kw', 0)):
            row = composite.readings[key]
            self.assertEqual((row.value, row.monotonic), (expected, last))
            self.assertAlmostEqual(row.age_seconds, 4)
        self.assertLessEqual(set(commands), vgate.COMMANDS)
