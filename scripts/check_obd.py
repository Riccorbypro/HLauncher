"""Exercise gauge rendering, frame leases and Home through a real plugin process."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
runtime = tempfile.TemporaryDirectory()
os.environ.update(HLAUNCHER_RUNTIME_DIR=runtime.name, HLAUNCHER_STATE_DIR=runtime.name,
                  HLAUNCHER_LOG_DIR=str(Path(runtime.name) / 'logs'))
from hlauncher.catalog import Manifest
from hlauncher.plugin_host import PluginHost
from hlauncher.audio import AudioBroker
manifest=Manifest.load(ROOT/'plugins/obd',bundled=True)
home=[]
host=PluginHost({'obd':manifest},720,480,lambda **v:None,home.append,AudioBroker(lambda **v:None))
frames=0
saw_combined = False
try:
    at = time.monotonic()
    (Path(runtime.name) / 'obd-vgate.json').write_text(json.dumps({'readings': {
        key: dict(value=value, monotonic=at) for key, value in (
            ('cvt_c', 71), ('voltage_v', 146.2), ('power_kw', -3.7), ('soc_percent', 49))
    }}))
    host.activate('obd')
    start=time.monotonic();end=start+2.7;sent=0
    while time.monotonic()<end:
        now=time.monotonic()
        if now-sent>=.1:
            sent=now
            host.vehicle_gauges(dict(connected=True,monotonic=now,readings={
                'coolant_c':dict(value=20,monotonic=now,interval_seconds=1),
                'rpm':dict(value=800 if now-start<1 else 1200,monotonic=now,interval_seconds=1),
                'pedal_percent':dict(value=70,monotonic=now),
                'intake_c':dict(value=30,monotonic=now),'baro_native':dict(value=760,monotonic=now),
                'vtec':dict(value=True,monotonic=now),
                'speed_kph':dict(value=67,monotonic=now),
                'accel_x_g':dict(value=0,monotonic=now),
                'accel_y_g':dict(value=0,monotonic=now)}))
        host.tick()
        if (frame:=host.frame()) is not None:
            assert len(frame)==720*480*2
            frames+=1
            regen_offset = (259 * 720 + 574) * 2
            dot_offset = (311 * 720 + 447) * 2
            regen = int.from_bytes(frame[regen_offset:regen_offset + 2], 'little')
            dot = int.from_bytes(frame[dot_offset:dot_offset + 2], 'little')
            saw_combined |= 49 <= ((regen >> 5) & 63) <= 51 and (dot >> 11) >= 29
        time.sleep(.005)
    assert frames>=15, f'Too few frames: {frames}'
    assert saw_combined, 'No frame rendered both Vgate regen and the centered CarHome acceleration dot'
    metrics=host.workers['obd'].metrics
    assert metrics['gauge_values'][:5]==[1200,68,70,86,760],metrics
    assert metrics['gauge_values'][5] is True,metrics
    assert metrics['gauge_sources']==['HondaLink']*6,metrics
    host.touch({'contacts':[{'action':'down','x_px':60,'y_px':30}]})
    host.touch({'contacts':[{'action':'up','x_px':None,'y_px':None}]})
    end=time.monotonic()+2
    while time.monotonic()<end and not home:
        host.tick();time.sleep(.01)
    assert home and host.active is None
    # In the actual launcher home() deactivates the host too; the control handler
    # already deactivated it before invoking this callback.
    assert 'obd' not in host.workers
    print(f'PASS: {frames} gauge frames, both sources rendered, Home handled, foreground-only worker closed')
finally:
    host.close()
    runtime.cleanup()
