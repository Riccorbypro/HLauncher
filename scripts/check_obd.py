"""Exercise each saved OBD style and Home through a real 720 × 480 worker."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def pixel565(frame, x, y):
    offset = (y * 720 + x) * 2
    return int.from_bytes(frame[offset:offset + 2], 'little')


def check_style(host, home, folder, style):
    (folder / 'settings.json').write_text(json.dumps({'obd_dashboard_style': style, 'tile_color': 'Blue'}))
    at = time.monotonic()
    (folder / 'obd-vgate.json').write_text(json.dumps({'readings': {
        key: dict(value=value, monotonic=at) for key, value in (
            ('cvt_c', 71), ('voltage_v', 146.2), ('power_kw', -3.7), ('soc_percent', 49),
            ('throttle_percent', 38))
    }}))

    frames = 0
    saw_combined = saw_position_rings = False
    host.activate('obd')
    start = time.monotonic()
    next_sample = start
    while time.monotonic() - start < 2.7:
        now = time.monotonic()
        if now >= next_sample:
            next_sample = now + 0.1
            host.vehicle_gauges(dict(connected=True, monotonic=now, readings={
                key: dict(value=value, monotonic=now) for key, value in (
                    ('coolant_c', 20), ('rpm', 1200), ('pedal_percent', 70), ('intake_c', 30),
                    ('baro_native', 760), ('vtec', True), ('speed_kph', 67),
                    ('accel_x_g', 0), ('accel_y_g', 0))
            }))
        host.tick()
        if (frame := host.frame()) is not None:
            assert len(frame) == 720 * 480 * 2
            frames += 1
            regen = pixel565(frame, 582, 287)
            dot = pixel565(frame, 456, 339)
            saw_combined |= 49 <= ((regen >> 5) & 63) <= 51 and (dot >> 11) >= 28
            pedal = pixel565(frame, 139, 415)
            throttle = pixel565(frame, 133, 400)
            saw_position_rings |= (27 <= pedal & 31 <= 30 and 13 <= pedal >> 11 <= 16
                                   and 23 <= throttle >> 11 <= 29 and 12 <= (throttle >> 5) & 63 <= 18)
        time.sleep(0.005)
    assert frames >= 15, (style, 'Too few frames', frames)
    assert saw_combined, (style, 'No frame rendered both Vgate regen and CarHome acceleration')
    assert saw_position_rings, (style, 'No frame rendered both CarHome pedal and Vgate throttle')
    metrics = host.workers['obd'].metrics
    assert metrics['dashboard_style'] == style, metrics
    assert metrics['gauge_values'] == [1200, 68, 70, 86, 760, True], metrics
    assert metrics['gauge_values'][5] is True, metrics
    assert metrics['gauge_sources'] == ['HondaLink'] * 6, metrics

    # Exercise actual foreground navigation and confirm that the worker exits.
    home.clear()
    host.touch({'contacts': [{'action': 'down', 'x_px': 60, 'y_px': 30}]})
    host.touch({'contacts': [{'action': 'up', 'x_px': None, 'y_px': None}]})
    end = time.monotonic() + 2
    while time.monotonic() < end and not home:
        host.tick()
        time.sleep(0.01)
    assert home and host.active is None and 'obd' not in host.workers, style
    print(f'PASS: {style}, {frames} frames, combined readings rendered, Home closed the worker')


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        os.environ.update(HLAUNCHER_RUNTIME_DIR=tmp, HLAUNCHER_STATE_DIR=tmp, HLAUNCHER_LOG_DIR=str(folder / 'logs'))
        from hlauncher.audio import AudioBroker
        from hlauncher.catalog import Manifest
        from hlauncher.config import OBD_DASHBOARD_STYLES
        from hlauncher.plugin_host import PluginHost

        manifest = Manifest.load(ROOT / 'plugins/obd', bundled=True)
        home = []
        host = PluginHost({'obd': manifest}, 720, 480, lambda **v: None, home.append,
                          AudioBroker(lambda **v: None))
        try:
            for style in OBD_DASHBOARD_STYLES:
                check_style(host, home, folder, style)
        finally:
            host.close()


if __name__ == '__main__':
    main()
