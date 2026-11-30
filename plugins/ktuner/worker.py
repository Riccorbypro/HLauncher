"""Foreground gauges with acquisition isolated from Pillow's Python runtime."""
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

from hlauncher_sdk import Client
from gauges import Dashboard, encode


class Telemetry:
    def __init__(self):
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.sequence = 0
        self.values = {}
        self.status = 'Connecting to KTuner'
        self.received = 0
        self.hz = 0
        self.errors = 0
        self.process = None
        self.thread = threading.Thread(target=self.run, name='ktuner-ipc', daemon=True)
        self.thread.start()

    def publish(self, record):
        with self.lock:
            if record['values']:
                self.values = record['values']
            self.status = record['status']
            self.received = record.get('received', 0)
            self.hz = record.get('hz', 0)
            self.errors = record.get('errors', 0)
            self.sequence += 1

    def snapshot(self):
        with self.lock:
            return self.sequence, self.values, self.status, self.hz

    def run(self):
        while not self.stop.is_set():
            process = subprocess.Popen([sys.executable, str(Path(__file__).with_name('reader.py'))],
                                       stdout=subprocess.PIPE, text=True, bufsize=1, close_fds=True)
            self.process = process
            try:
                if self.stop.is_set():
                    process.terminate()
                for line in process.stdout:
                    if self.stop.is_set():
                        break
                    self.publish(json.loads(line))
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.stdout.close()
            if not self.stop.is_set():
                self.publish(dict(values={}, status='Waiting for KTuner data'))
                self.stop.wait(.3)

    def close(self):
        self.stop.set()
        process = self.process
        if process is not None and process.poll() is None:
            process.terminate()
        self.thread.join(timeout=3)


def main():
    client = Client()
    dashboard = Dashboard(client.width, client.height)
    source = None
    active = False
    shown = None
    heartbeat = 0
    frames = 0
    try:
        while True:
            while message := client.receive(0):
                kind = message['type']
                if kind == 'host.activate':
                    active = True
                    shown = None
                    if source is None:
                        source = Telemetry()
                    client.status('KTuner gauges', video_available=True)
                elif kind in ('host.deactivate', 'host.stop'):
                    return
                elif kind == 'touch.cancel':
                    dashboard.cancel()
                elif kind == 'touch' and active:
                    for contact in message.get('contacts', []):
                        action = dashboard.touch(contact)
                        if action == 'home':
                            client.home()
                            return
                        if action == 'page':
                            shown = None
            if active and source is not None:
                sequence, values, status, hz = source.snapshot()
                key = (sequence, dashboard.page, status)
                if key != shown and client.free:
                    if client.present(encode(dashboard.render(values, status, hz))):
                        shown = key
                        frames += 1
            now = time.monotonic()
            if now-heartbeat >= 2:
                client.send(type='health', metrics=dict(frames=frames, page=dashboard.page,
                            usb_hz=source.snapshot()[3] if source else 0))
                heartbeat = now
            time.sleep(0.001)
    except (EOFError, BrokenPipeError, ConnectionResetError):
        pass
    finally:
        if source is not None:
            source.close()
        client.close()


if __name__ == '__main__':
    main()
