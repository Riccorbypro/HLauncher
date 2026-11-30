"""One background startup check; notification presentation stays on the UI thread."""
import threading
import time

from . import update_client
from .updater import version


def eligible_offer(info, prefs):
    """Share the Software updates screen's channel/branch preference filtering."""
    available = info.get('available')
    channel = info.get('available_channel')
    if (channel in ('beta', 'development', 'source') and not prefs['include_beta_updates']
            or channel in ('development', 'source') and info.get('available_branch') != prefs['development_branch']
            or channel == 'source' and not prefs.get('source_updates', False)):
        return info.get('stable_available')
    return available


def newer_offer(info, prefs):
    if info.get('phase') != 'available':
        return None
    candidate = eligible_offer(info, prefs)
    try:
        # A return to stable or an older branch build remains a manual choice.
        if version(candidate) > version(info.get('current')):
            return candidate
    except (ValueError, TypeError):
        pass
    return None


class StartupCheck:
    def __init__(self):
        self.attempted = False
        self.worker = None
        self.started_at = None
        self.deadline = 0
        self.next_read = 0
        self.failed = False
        self.done = False
        self.pending = None

    def tick(self, ui, now):
        if not ui.prefs.data['startup_update_checks']:
            self.pending = None
            return
        if not self.attempted:
            if (not ui.started or not ui.prefs.safety_notice_accepted
                    or not ui.prefs.data['setup_complete'] or ui.header_wifi[0] != 'connected'):
                return
            if now < self.next_read:
                return
            self.next_read = now + 1
            if update_client.status(ui.prefs.path.parent).get('phase') in ('checking', 'downloading', 'installing'):
                return
            self.attempted = True
            self.next_read = 0
            self.started_at = time.time()
            self.deadline = now + 180
            def request():
                try:
                    update_client.request_channel('check')
                except Exception:
                    # Startup must stay silent, including unavailable updater images.
                    self.failed = True
            self.worker = threading.Thread(target=request, name='startup-update-check', daemon=True)
            self.worker.start()
            return
        if self.done or self.failed or now > self.deadline:
            self.done = True
            return
        if self.worker.is_alive() or now < self.next_read:
            return
        self.next_read = now + 1
        info = update_client.status(ui.prefs.path.parent)
        checked = info.get('checked_at')
        if isinstance(checked, (int, float)) and checked >= self.started_at:
            self.done = True
            self.pending = newer_offer(info, ui.prefs.data)
