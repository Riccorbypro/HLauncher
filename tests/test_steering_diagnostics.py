"""Mode reports, media keys and unverified packets stay distinct and bounded."""
from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import unittest
from unittest.mock import patch

from hlauncher.steering_diagnostics import SteeringDiagnostics
from hlauncher.protocol_diagnostics import ProtocolDiagnostics
from hlauncher.ui.controls import Page
from hlauncher.ui.steering import draw
from hlauncher.protocol.steering import decode_key


class SteeringTests(unittest.TestCase):
    def test_mode_changes_contextualize_keys_without_guessing_sdk_enum_values(self):
        view = SteeringDiagnostics()
        view.observe(dict(state='honda_steering_mode',mode=0,monotonic=10))
        view.observe(dict(state='honda_steering_mode',mode=0,monotonic=11))
        view.observe(dict(state='iap_remote_button',button='next',action='down',monotonic=12))
        view.observe(dict(state='honda_steering_mode',mode=1,monotonic=13))
        view.observe(dict(state='iap_remote_button',button='next',action='up',monotonic=14))
        data = view.snapshot(20)
        self.assertEqual((data['mode'],data['mode_reports'],data['mode_changes'],data['inputs']), (1,3,1,2))
        self.assertEqual(data['mode_age'],7)
        self.assertEqual([(e['label'],e['mode']) for e in data['events'] if e['source']=='iAP media'],
                         [('next / up',1),('next / down',0)])
        self.assertTrue(any('Smartphone/app (raw 1)' in e['label'] for e in data['events']))

    def test_unknown_candidates_never_become_buttons_or_fill_with_can_and_touch(self):
        view = SteeringDiagnostics()
        for message,payload in ((0xC1,'00010126'),(0x44,'2601'),(0x7E,'aa')):
            view.observe(dict(state='honda_frame',message=message,payload=payload,monotonic=10))
        for _ in range(200):
            for message,payload in ((0xC1,'0002'+'aa'*40),(0x43,'00'*14),(0x61,'10100000000000'),(0x51,'0100')):
                view.observe(dict(state='honda_frame',message=message,payload=payload))
        data=view.snapshot()
        self.assertEqual(len(data['events']),3)
        self.assertTrue(all(e['source']=='Raw candidate' for e in data['events']))
        self.assertEqual(data['inputs'],0)
        for i in range(100):view.observe(dict(state='honda_frame',message=0x44,payload=f'{i:02x}'))
        self.assertEqual(len(view.snapshot()['events']),48)

    def test_raw_can_first_value_and_changes_are_visible_without_polling_or_key_mapping(self):
        view=SteeringDiagnostics()
        for value in ('0000','0000','0100'):
            view.observe(dict(state='honda_can_data',records=[dict(can_id=0x12f8eb50,data=value)],monotonic=10))
        data=view.snapshot(11)
        self.assertEqual((data['can'][0]['samples'],data['can'][0]['changes']), (3,1))
        self.assertEqual(len(data['events']),2)
        self.assertEqual(data['events'][0]['raw'],'0100')
        self.assertEqual(data['inputs'],0)
        view.observe(dict(state='closed',uuid='test-cafe'))
        self.assertIsNone(view.snapshot()['mode'])
        self.assertEqual(view.snapshot()['can'],[])
        self.assertFalse(view.snapshot()['connected'])

    def test_screen_tests_and_duplicate_media_forwarding_are_excluded(self):
        view=SteeringDiagnostics()
        view.observe(dict(state='radio_button',button='next',action='down',source='screen'))
        view.observe(dict(state='iap_remote_button',button='next',action='down'))
        view.observe(dict(state='radio_button',button='next',action='down',source='hondalink-iap'))
        view.observe(dict(state='radio_button',button='previous',action='up',source='avrcp'))
        self.assertEqual(view.snapshot()['inputs'],2)
        self.assertEqual([e['source'] for e in view.snapshot()['events']], ['avrcp','iAP media'])

    def test_clear_view_keeps_recording_and_captured_values(self):
        with tempfile.TemporaryDirectory() as folder:
            monitor=ProtocolDiagnostics(folder,min_free=0,vehicle_path=Path(folder)/'vehicle.json')
            monitor.start()
            monitor.observe(dict(state='honda_steering_mode',session=1,mode=1))
            monitor.observe(dict(state='iap_remote_button',button='next',action='down'))
            monitor.observe(dict(state='honda_steering_key', **decode_key(bytes.fromhex('000401'))))
            monitor.clear_steering()
            state=monitor.snapshot()
            self.assertTrue(state['recording'])
            self.assertEqual(state['steering']['events'],[])
            self.assertEqual(state['steering']['keys'],{})
            self.assertEqual(state['steering']['mode'],1)
            monitor.close()
            events=[json.loads(line) for p in Path(folder).glob('protocol-*.jsonl') for line in p.read_text().splitlines()]
            self.assertTrue(any(e['state']=='iap_remote_button' for e in events))
            self.assertTrue(any(e['state']=='honda_steering_mode' for e in events))
            keys = [e for e in events if e['state'] == 'honda_steering_key']
            self.assertEqual([(e['key'], e['action'], e['payload']) for e in keys],
                             [('menu', 'long', '000401')])

    def test_full_diagnostic_navigation_and_marker_clear_actions(self):
        from hlauncher.config import Preferences
        from hlauncher.launcher import Launcher
        from test_architecture import Display, parked_radio
        with tempfile.TemporaryDirectory() as folder, parked_radio:
            prefs=Preferences(Path(folder)/'settings.json')
            prefs.data['debug_mode']=True
            prefs.save()
            ui=Launcher(framebuffer=Display(),preferences=prefs,manifests={})
            try:
                ui.protocol_tests()
                ui.protocol_tab(5)
                self.assertEqual(ui.fb.last.size,(720,480))
                ui.protocols.observe(dict(state='honda_steering_mode',mode=1))
                ui.mark_steering_test()
                self.assertEqual(ui.protocols.snapshot()['last_marker'],'Steering: Mode via SOURCE + MENU')
                ui.clear_steering_test()
                self.assertEqual(ui.protocols.snapshot()['steering']['events'],[])
                self.assertEqual(ui.protocols.snapshot()['steering']['mode'],1)
                for tab in range(6):
                    ui.protocol_tab(tab)
                    self.assertGreaterEqual(len(ui.actions),7)
            finally:
                ui.close()

    def test_key_pulses_expire_counts_persist_and_tiles_cannot_send(self):
        view = SteeringDiagnostics()
        ui = SimpleNamespace()
        page = Page('Steering test', None, 'Red', (720, 480))
        actions = list(page.actions)
        draw(ui, page, dict(steering=view.snapshot(10)))
        for at, raw in ((10, '000600'), (10.2, '000601'), (10.3, '000500')):
            view.observe(dict(state='honda_steering_key', monotonic=at,
                              **decode_key(bytes.fromhex(raw))))
        data = view.snapshot(10.4)
        self.assertEqual(data['keys']['up']['count'], 2)
        self.assertEqual(data['keys']['up']['action'], 'long')
        self.assertEqual(data['keys']['back']['raw'], '000500')
        with patch.object(page.draw, 'rounded_rectangle', wraps=page.draw.rounded_rectangle) as rect:
            draw(ui, page, dict(steering=data))
            self.assertEqual(sum(c.kwargs.get('width') == 3 for c in rect.call_args_list), 2)
        with patch.object(page.draw, 'rounded_rectangle', wraps=page.draw.rounded_rectangle) as rect:
            draw(ui, page, dict(steering=view.snapshot(12)))
            self.assertFalse(any(c.kwargs.get('width') == 3 for c in rect.call_args_list))
        self.assertEqual(page.actions, actions)
        self.assertEqual(view.snapshot(12)['keys']['up']['count'], 2)
        view.reset(False, 12)
        self.assertEqual(view.snapshot(12)['keys'], {})
        view.observe(dict(state='honda_steering_key', monotonic=13,
                          **decode_key(bytes.fromhex('000400'))))
        view.clear()
        self.assertEqual(view.snapshot(13)['keys'], {})
