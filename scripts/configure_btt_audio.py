#!/usr/bin/env python3
"""Select one enumerated HDMI playback device in a BTT image's private ALSA file."""
import argparse
from pathlib import Path
import re
import time


def hdmi_pcm(asound: Path) -> str:
    """Fail closed when HDMI is absent/ambiguous; never choose an analogue card."""
    found = []
    for card in sorted(asound.glob('card[0-9]*')):
        identity = (card / 'id').read_text().strip()
        if not re.fullmatch(r'[A-Za-z0-9_-]+', identity):
            continue
        for playback in sorted(card.glob('pcm[0-9]*p')):
            info = (playback / 'info').read_text()
            if 'hdmi' not in (identity + '\n' + info).lower():
                continue
            device = re.fullmatch(r'pcm([0-9]+)p', playback.name)
            if device:
                found.append(f'plughw:CARD={identity},DEV={device[1]}')
    if len(found) != 1:
        raise RuntimeError(f'Expected one HDMI playback endpoint, found {len(found)}; inspect aplay -l and -L')
    return found[0]


def configure(config: Path, asound: Path) -> str:
    pcm = hdmi_pcm(asound)
    text = config.read_text()
    # Change only the private HDMI slave, leaving the separate HFP voice path.
    updated, count = re.subn(r'(?m)^(\s*pcm ")((?:hdmi|plughw|hw):CARD=[^"\n]+)(")$',
                            lambda match: match[1] + pcm + match[3], text, count=1)
    if count != 1:
        raise RuntimeError('Private HDMI slave was not found; configuration unchanged')
    config.write_text(updated)
    return pcm


def configure_when_ready(config: Path, asound: Path, wait_seconds: float) -> str:
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            return configure(config, asound)
        except (OSError, RuntimeError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(.5)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asound', type=Path, default=Path('/proc/asound'))
    parser.add_argument('--config', type=Path, default=Path('/opt/hlauncher/config/alsa-hdmi.conf'))
    parser.add_argument('--wait-seconds', type=float, default=0)
    args = parser.parse_args()
    if not 0 <= args.wait_seconds <= 30:
        parser.error('--wait-seconds must be between 0 and 30')
    pcm = configure_when_ready(args.config, args.asound, args.wait_seconds)
    print('BTT HDMI PCM:', pcm, flush=True)
