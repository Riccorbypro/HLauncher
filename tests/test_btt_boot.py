"""Preserve vendor boot settings while requesting the reference RGB565 mode."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('prepare_btt', ROOT / 'scripts/prepare_btt_image.py')
btt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(btt)


class BttBoot(unittest.TestCase):
    def test_boot_environment_covers_each_service_that_loads_linux_settings(self):
        services = {
            path.stem for path in (ROOT / 'packaging').glob('*.service')
            if 'EnvironmentFile=-/etc/hlauncher.env' in path.read_text()
        }
        self.assertEqual(set(btt.BOOT_ENV_UNITS), services)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'boot').mkdir()
            (root / 'etc').mkdir()
            base = root / 'etc/hlauncher.env'
            base.write_text('HLAUNCHER_BOARD=btt-pi2\n')
            btt.boot_environment(root)
            self.assertEqual(base.read_text(), 'HLAUNCHER_BOARD=btt-pi2\n')
            boot_env = root / 'boot/hlauncher.env'
            self.assertIn('# HLAUNCHER_VGATE_AUTOCONNECT=1', boot_env.read_text())
            for unit in services:
                drop_in = root / f'etc/systemd/system/{unit}.service.d/25-btt-boot-env.conf'
                self.assertEqual(drop_in.read_text(),
                                 '[Unit]\nAfter=boot.mount\n\n[Service]\nEnvironmentFile=-/boot/hlauncher.env\n')
            boot_env.write_text('HLAUNCHER_VGATE_AUTOCONNECT=1\n')
            btt.boot_environment(root)
            self.assertEqual(boot_env.read_text(), 'HLAUNCHER_VGATE_AUTOCONNECT=1\n')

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
