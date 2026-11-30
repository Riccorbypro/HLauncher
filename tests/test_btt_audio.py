"""Enumerated HDMI selection must not invent a card ID or select analogue audio."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from hlauncher.pipewire_worker import hdmi_card_index

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('btt_audio', ROOT / 'scripts/configure_btt_audio.py')
audio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio)


class BttAudio(unittest.TestCase):
    def card(self, root, number, identity, name):
        card = root / f'card{number}'
        (card / 'pcm0p').mkdir(parents=True)
        (card / 'id').write_text(identity)
        (card / 'pcm0p/info').write_text('name: ' + name)

    def test_first_boot_waits_for_a_late_hdmi_device(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / 'alsa.conf'
            config.write_bytes((ROOT / 'config/alsa-hdmi.conf').read_bytes())
            with patch.object(audio.time, 'monotonic', return_value=0), \
                 patch.object(audio.time, 'sleep', side_effect=lambda _: self.card(root, 3, 'LateCard', 'HDMI PCM')) as wait:
                self.assertEqual(audio.configure_when_ready(config, root, 1), 'plughw:CARD=LateCard,DEV=0')
            wait.assert_called_once_with(.5)

    def test_first_boot_wait_is_bounded_and_preserves_config_when_absent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / 'alsa.conf'
            config.write_bytes((ROOT / 'config/alsa-hdmi.conf').read_bytes())
            original = config.read_bytes()
            with patch.object(audio.time, 'monotonic', side_effect=[0, 1]), \
                 patch.object(audio.time, 'sleep') as wait, self.assertRaises(RuntimeError):
                audio.configure_when_ready(config, root, 1)
            wait.assert_not_called()
            self.assertEqual(config.read_bytes(), original)

    def test_only_enumerated_hdmi_slave_changes_and_voice_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.card(root, 0, 'Analogue', 'Headphone')
            self.card(root, 2, 'ActualCardID', 'HDMI PCM')
            config = root / 'alsa.conf'
            config.write_bytes((ROOT / 'config/alsa-hdmi.conf').read_bytes())
            original = config.read_text()
            expected = 'plughw:CARD=ActualCardID,DEV=0'
            self.assertEqual(audio.configure(config, root), expected)
            self.assertEqual(config.read_text(), original.replace('hdmi:CARD=vc4hdmi0,DEV=0', expected))
            self.assertEqual(hdmi_card_index(root, config), 2)
            self.assertEqual(audio.configure(config, root), expected)

    def test_raspberry_pi_private_route_still_resolves_its_actual_card(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.card(root, 1, 'vc4hdmi0', 'HDMI PCM')
            config = root / 'alsa.conf'
            config.write_bytes((ROOT / 'config/alsa-hdmi.conf').read_bytes())
            self.assertEqual(hdmi_card_index(root, config), 1)

    def test_missing_or_ambiguous_hdmi_never_changes_configuration(self):
        for count in (0, 2):
            with self.subTest(hdmi_cards=count), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                self.card(root, 0, 'Analogue', 'Headphone')
                for number in range(count):
                    self.card(root, number + 1, f'Actual{number}', 'HDMI PCM')
                config = root / 'alsa.conf'
                config.write_bytes((ROOT / 'config/alsa-hdmi.conf').read_bytes())
                original = config.read_bytes()
                with self.assertRaises(RuntimeError):
                    audio.configure(config, root)
                self.assertEqual(config.read_bytes(), original)
