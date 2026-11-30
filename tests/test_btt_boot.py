"""Preserve vendor boot settings while requesting the reference RGB565 mode."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('prepare_btt', ROOT / 'scripts/prepare_btt_image.py')
btt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(btt)


class BttBoot(unittest.TestCase):
    def test_boot_recipe_preserves_device_tree_arguments_and_other_overlays(self):
        original = 'fdtfile=board-specific.dtb\nextraargs=cma=256M quiet\noverlays=hdmi i2c1\n'
        result = btt.boot_config(original)
        self.assertEqual(result, original.replace('extraargs=cma=256M quiet',
                         'extraargs=cma=256M quiet video=HDMI-A-1:720x480-16@60D'))
        self.assertEqual(btt.boot_config(result), result)

    def test_conflicting_modes_and_display_overlays_are_rejected(self):
        for text in ('extraargs=video=HDMI-A-1:800x600@60D\n', 'overlays=dsi\n',
                     'extraargs=quiet\nextraargs=cma=256M\n'):
            with self.subTest(config=text), self.assertRaises(ValueError):
                btt.boot_config(text)
