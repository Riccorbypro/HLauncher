"""Independent USB acquisition process. Stdout carries bounded IPC records."""
from collections import deque
import json
import signal
import sys
import termios
import threading
import time
from transport import PacketReader, decode, find_ktuners, serial_port


def run():
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    errors = 0
    next_log = 0

    def publish(values, status, received=0, hz=0):
        print(json.dumps(dict(values=values, status=status, received=received,
                              hz=hz, errors=errors), separators=(',', ':')), flush=True)

    while not stop.is_set():
        try:
            devices = find_ktuners(None)
            if len(devices) != 1:
                publish({}, 'Connect one KTuner USB device')
                stop.wait(1)
                continue
            with serial_port(*devices[0]) as fd:
                reader = PacketReader(fd)
                times = deque(maxlen=100)
                last_received = 0
                waiting = False
                while not stop.is_set():
                    try:
                        values = decode(reader.poll())
                        now = time.monotonic()
                        times.append(now)
                        hz = (len(times)-1) / (times[-1]-times[0]) if len(times) > 1 else 0
                        publish(values, 'Connected', now, hz)
                        last_received = now
                        waiting = False
                    except (TimeoutError, ValueError) as exc:
                        errors += 1
                        now = time.monotonic()
                        if now >= next_log:
                            print(f'KTuner receive: {exc}; errors={errors}; '
                                  f'resync_bytes={reader.discarded}', file=sys.stderr, flush=True)
                            next_log = now + 2
                        if not waiting and now-last_received >= 1:
                            publish({}, 'Waiting for KTuner data')
                            waiting = True
                        stop.wait(0.002)
        except (OSError, termios.error) as exc:
            errors += 1
            print(f'KTuner USB disconnected: {exc}', file=sys.stderr, flush=True)
            publish({}, f'USB: {getattr(exc, "strerror", None) or str(exc)}')
            stop.wait(.3)


if __name__ == '__main__':
    try:
        run()
    except (BrokenPipeError, KeyboardInterrupt):
        pass
