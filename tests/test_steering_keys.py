"""Real Civic steering sequences decode as app-key events, never volume writes."""
import unittest
from hlauncher.protocol.steering import decode_key
from hlauncher.protocol.session import StartProbe,packet
from hlauncher.protocol.frames import frame
from hlauncher.steering_diagnostics import SteeringDiagnostics


class SteeringKeyTests(unittest.TestCase):
    def test_observed_ordered_buttons_and_source_packets(self):
        for raw,key,control in [('000600','up','VOL+'),('000700','down','VOL−'),
                                ('000800','left','Left'),('000900','right','Right'),('000300','select','SOURCE')]:
            value=decode_key(bytes.fromhex(raw))
            self.assertEqual((value['key'],value['control'],value['action']), (key,control,'event'))
            self.assertEqual(value['payload'],raw)
        for raw in ('','0006','00060000','010600','000602','000a00','000200'):
            self.assertIsNone(decode_key(bytes.fromhex(raw)))

    def test_ipa_navigation_keys_and_long_actions_keep_raw_bytes(self):
        for code, key in ((3, 'select'), (4, 'menu'), (5, 'back'), (6, 'up'),
                          (7, 'down'), (8, 'left'), (9, 'right')):
            for detail in (0, 1):
                body = bytes((0, code, detail))
                decoded = decode_key(body)
                self.assertEqual(decoded['key'], key)
                self.assertEqual(decoded['action'], 'long' if detail else 'event')
                self.assertEqual(decoded['payload'], body.hex())

    def test_authenticated_wire_decode_is_fragment_safe_and_adds_no_application_reply(self):
        raw=packet(bytes.fromhex('004200220101')+frame(0x41,bytes.fromhex('000600')))
        for width in (1,3,len(raw)):
            probe=StartProbe();probe.authenticated=True
            probe.sessions={257:(1,'jp.co.honda.rd.dispaudio.app.generals')}
            events=[];replies=[]
            for pos in range(0,len(raw),width):
                e,r=probe.feed(raw[pos:pos+width]);events.extend(e);replies.extend(r)
            keys=[e for e in events if e['state']=='honda_steering_key']
            self.assertEqual(len(keys),1)
            self.assertEqual((keys[0]['key'],keys[0]['action']), ('up','event'))
            self.assertEqual(replies,[packet(bytes.fromhex('000200220042'))])

    def test_decoded_history_does_not_duplicate_raw_and_keeps_unknown_flags_raw(self):
        view=SteeringDiagnostics();view.observe(dict(state='honda_steering_mode',mode=1))
        view.observe(dict(state='honda_frame',message=0x41,payload='000600'))
        view.observe(dict(state='honda_steering_key',**decode_key(bytes.fromhex('000600'))))
        view.observe(dict(state='honda_frame',message=0x41,payload='000602'))
        data=view.snapshot()
        self.assertEqual(data['inputs'],1)
        self.assertEqual(len(data['events']),3)
        self.assertEqual(data['events'][0]['source'],'Raw candidate')
        self.assertEqual(data['events'][1]['raw'],'000600')
        self.assertEqual(data['events'][1]['mode'],1)
