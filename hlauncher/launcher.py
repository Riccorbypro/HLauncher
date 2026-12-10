"""Built-in launcher/settings UI and the sole owner of the radio display."""

import math
import time
import subprocess
from sdk.hlauncher_sdk.fonts import font as ui_font
from . import __version__
from .debug_tools import InputMonitor, ToneTest
from . import config
from .diagnostics import Diagnostics
from .audio_settings import AudioSettings, EQ_BANDS, EQ_GAIN_LIMIT
from .audio import AudioBroker
from .catalog import discover
from .config import Preferences
from .colors import PictureSettings, DEFAULTS, LIMITS
from .display import Framebuffer
from .plugin_host import PluginHost, PluginParkingRequired
from .projection import PROJECTIONS
from .touch import pixels, for_viewport


class Launcher:
    def __init__(
        self,
        event=lambda **kw: None,
        framebuffer=None,
        preferences=None,
        manifests=None,
        independent_audio=False,
        protocol_diagnostics=None,
    ):
        self.event = event
        from .ui.update_notification import NotificationDisplay
        from .startup_updates import StartupCheck
        self.startup_check = StartupCheck()
        self.update_notification = None
        self.notification_pressed = None
        self.touch_active = False
        self.fb = NotificationDisplay(framebuffer or Framebuffer(event))
        self.fb.open()
        self.prefs = preferences or Preferences()
        from .themes import Themes
        self.themes = Themes(self.prefs.path.parent)
        self.theme_menu_pages = {}
        self.audio_settings = AudioSettings(self.prefs.path.with_name('audio.json'))
        self.audio_notice = ''
        self.audio_checked = 0
        self.picture = PictureSettings(self.prefs.path.with_name('picture.json'))
        self.picture_values = dict(self.picture.values)
        self.apply_picture()
        self.picture_drag = None
        self.picture_dirty = False
        self.picture_saved = self.picture_checked = 0
        self.picture_sliders = []
        self.hdmi_range_original = None
        self.hdmi_range_label = "Automatic"
        from .hdmi_calibration import HDMISettings
        self.hdmi_settings=HDMISettings(self.prefs.path.with_name('hdmi-output.json'))
        self.hdmi_range_selected=None
        self.hdmi_output={}
        self.hdmi_test_exact=True
        self.hdmi_test_inset=False
        self.plugin_manager = None
        self.plugin_stamp = None
        if manifests is None:
            from .plugins import PluginStore
            from .ui.plugins import Manager
            self.plugin_store = PluginStore(self.prefs.path.parent)
            try:
                self.plugin_store.park_legacy()
            except OSError as exc:
                self.event(state='plugin_migration_failed', error=str(exc))
            self.plugin_manager = Manager(self, self.plugin_store)
            self.manifests = discover(event)
            self.manifests.update(self.plugin_store.manifests(event))
        else:
            self.manifests = manifests
        self.home_swipe = None
        self.home_slide = 0.0
        self.home_settle = None
        from .ui.home_edit import Editor
        self.home_editor = Editor(self)
        self.plugin_home_pressed = False
        self.camera_frame = None
        self.audio = AudioBroker(event, independent=independent_audio)
        self.host = PluginHost(
            self.manifests, self.fb.w, self.fb.h, event, self.home, self.audio,
            background_allowed=self.prefs.background_enabled, state_dir=self.prefs.path.parent,
        )
        self.diagnostics = Diagnostics()
        from .protocol_diagnostics import ProtocolDiagnostics
        self.protocols = protocol_diagnostics or ProtocolDiagnostics(
            self.prefs.path.parent/'protocol-captures', vehicle_path=self.prefs.path.parent/'vehicle-last-known.json')
        from .obd import ObdManager, vgate_enabled
        self.vgate_obd = ObdManager(event, hybrid=True) if vgate_enabled() else None
        if self.vgate_obd:
            self.vgate_obd.start()
        self.host.parking_state = self.protocols.plugin_parking_state
        self.host.parking_required = self.park_plugin
        self.host.refresh_vehicle = self.refresh_vehicle
        self.vehicle_refresh_serial = 0
        self.vehicle_refresh_at = float('-inf')
        self.host.projection_night_mode = self.projection_night_mode
        self.steering_marker_index = 0
        self.protocol_page = 0
        self.integration_tab = 'Display'
        self.request_hondalink_display_test = None
        self.vehicle_frame_id = None
        self.vehicle_data_tab = 0
        self.vehicle_signal_id = 44
        self.protocol_marker_index = 0
        self.protocol_redraw = 0
        from .voice_audio import VoiceAudio
        self.voice_audio=VoiceAudio(self.prefs.path.with_name('voice-audio.json'))
        self.inputs = InputMonitor(event, config.RADIO_ADDRESS)
        self.inputs.start()
        self.tone_test = ToneTest(self.audio.playback)
        self.debug_touch = {}
        self.debug_redraw = 0
        self.diagnostic_page = 0
        self.diagnostic_revision = -1
        self.storage_info = dict(protected=False, available=False, message='Checking storage layout')
        self.storage_checked = 0
        self.setup_list_page = 0
        self.mode = "home" if self.prefs.safety_notice_accepted else "safety_notice"
        self.locked_plugin = None
        self.parked_backdrop = None
        self.parked_screen_locked = False
        self.parked_page_visible = False
        self.parked_overlay_at = None
        self.parked_title_pressed_at = self.parked_title_tapped_at = None
        self.parking_redraw = 0
        self.page = 0
        self.settings_page = 0
        self.actions = []
        self.press = None
        self.pressed_box = None
        self.last_xy = None
        self.banner = ""
        self.last_status = None
        self.has_frame = False
        self.started = False
        self.pending_default = False
        self.last_frame_at = 0
        self.projection_auto_launch_pending = self.prefs.data['projection_auto_launch']
        self.projection_devices_open = False
        self.projection_devices_index = 0
        self.projection_device_key = None
        self.projection_device_notice = ''
        from .wifi_status import indicator
        self.header_wifi = indicator()
        self.wifi_checked = time.monotonic()
        self.draw()

    def font(self, size):
        return ui_font(size + 2 if size >= 18 else size, 600 if size >= 18 else 400)

    def setup_page(self, restart=False):
        if not self.prefs.safety_notice_accepted:
            self.safety_notice()
            return
        from .onboarding import Onboarding
        self.tone_test.stop()
        self.host.deactivate()
        self.setup_can_exit = bool(self.prefs.data['setup_complete'] and self.mode in ('settings','system_settings'))
        self.wizard = Onboarding(self.prefs, {
            key: value for key, value in self.manifests.items() if value.bundled and key != 'obd'
        })
        if restart:
            if self.prefs.data['setup_complete']:self.wizard.save(setup_step=0)
            else:self.wizard.restart()
        self.mode = 'onboarding'
        self.setup_list_page = 0
        self.press = None
        self.draw()

    def exit_setup(self):
        if getattr(self,'setup_can_exit',False):
            self.system_settings()

    def setup_action(self, function, *args):
        try:
            function(*args)
            self.banner = ''
        except (ValueError, OSError) as exc:
            self.banner = str(exc)[:70]
        self.draw()

    def setup_next(self, delta):
        self.setup_list_page = 0
        self.setup_action(self.wizard.move, delta)

    def setup_finish(self, protect=False):
        try:
            self.wizard.finish()
        except (OSError, ValueError) as exc:
            self.banner = str(exc)[:70]; self.draw(); return
        for plugin_id, manifest in self.manifests.items():
            if not self.prefs.enabled(manifest): self.host.stop(plugin_id)
        self.event(state='setup_completed')
        if protect:
            self.storage_confirm(True)
        else:
            self.home('Setup complete. Storage protection is available in System settings.')
            self.pending_default = not getattr(self,'setup_can_exit',False)

    def system_settings(self):
        self.tone_test.stop()
        self.diagnostics.stop()
        self.host.deactivate()
        self.mode = 'system_settings'
        self.press = None
        self.banner = ''
        self.draw()

    def appearance_settings(self):
        self.host.deactivate()
        self.mode='appearance_settings'
        self.press=None
        self.banner=''
        self.draw()

    def vehicle_model(self):
        from .vehicle_models import selected_model
        return selected_model(self.prefs.data['vehicle_model'], self.protocols.vehicle_vin())

    def vehicle_icon(self):
        from .vehicle_models import icon_for_model
        return icon_for_model(self.vehicle_model())

    def vehicle_model_settings(self):
        self.host.deactivate()
        self.mode = 'vehicle_model_settings'
        self.press = None
        self.banner = ''
        self.draw()

    def set_vehicle_model(self, selection):
        from .vehicle_models import MODELS, normalize_vin, model_from_vin
        if selection not in ('auto', *MODELS):
            raise ValueError('Unknown vehicle model')
        vin = normalize_vin(self.protocols.vehicle_vin())
        changes = dict(vehicle_model=(model_from_vin(vin) or 'auto') if selection == 'auto' else selection,
                       vehicle_model_vin=vin)
        if not self.save_vehicle_model(changes):
            self.banner = 'Could not save Vehicle Model'
        else:
            self.banner = ''
        self.draw()

    def save_vehicle_model(self, changes):
        previous = {key: self.prefs.data[key] for key in changes}
        self.prefs.data.update(changes)
        try:
            self.prefs.save(force=tuple(changes))
        except OSError as exc:
            self.prefs.data.update(previous)
            self.event(state='vehicle_model_save_failed', error=str(exc))
            return False
        return True

    def sync_vehicle_model(self):
        from .vehicle_models import normalize_vin, model_from_vin
        vin = normalize_vin(self.protocols.vehicle_vin(live=True))
        if vin is None or vin == self.prefs.data['vehicle_model_vin']:
            return
        # A saved override belongs to this VIN. Only a new VIN replaces it.
        if self.save_vehicle_model(dict(vehicle_model=model_from_vin(vin) or 'auto', vehicle_model_vin=vin)):
            if self.mode in ('home', 'appearance_settings', 'vehicle_model_settings'):
                self.draw()

    @property
    def layout_theme(self):
        return self.themes.get(self.prefs.data['layout_theme'])

    def themes_page(self):
        self.themes.reload()
        self.theme_preview_screen = 'home'
        self.preview_theme(self.layout_theme.id)

    def move_theme_preview(self, direction):
        choices = tuple(self.themes.choices)
        index = choices.index(self.theme_preview.id)
        self.preview_theme(choices[(index + direction) % len(choices)])

    def set_theme_preview_screen(self, screen):
        self.theme_preview_screen = screen
        self.press = self.pressed_box = None
        self.draw()

    def preview_theme(self, identifier):
        self.theme_preview = self.themes.get(identifier)
        self.theme_preview_color = None
        self.resume_theme_preview()

    def resume_theme_preview(self):
        self.mode = 'theme_preview'
        self.press = self.pressed_box = None
        self.banner = ''
        self.draw()

    def preview_colors(self):
        if self.theme_preview.supports_color_selection:
            self.mode = 'preview_colors'
            self.press = self.pressed_box = None
            self.banner = ''
            self.draw()

    def select_theme(self):
        changes = {'layout_theme': self.theme_preview.id}
        if self.theme_preview.supports_color_selection and self.theme_preview_color is not None:
            changes.update(config.tile_color_values(self.theme_preview_color))
        previous = {key: self.prefs.data[key] for key in changes}
        self.prefs.data.update(changes)
        try:
            self.prefs.save(force=changes)
        except OSError:
            self.prefs.data.update(previous)
            self.banner = 'Could not save the theme'
            self.draw()
            return
        self.theme_menu_pages.clear()
        self.appearance_settings()

    def startup_settings(self):
        self.host.deactivate()
        self.mode='startup_settings'
        self.press=None
        self.banner=''
        self.draw()

    def updates_page(self):
        self.host.deactivate()
        self.mode = 'updates'
        self.press = None
        self.banner = ''
        self.draw()

    def update_settings_page(self):
        self.mode = 'update_settings'
        self.press = None
        self.banner = ''
        self.draw()

    def update_options_page(self):
        self.mode = 'update_options'
        self.press = None
        self.banner = ''
        self.draw()

    def toggle_startup_updates(self):
        key = 'startup_update_checks'
        previous = self.prefs.data[key]
        self.prefs.data[key] = not previous
        try:
            self.prefs.save(force={key})
        except OSError:
            self.prefs.data[key] = previous
            self.banner = 'Could not save startup check preference'
        self.draw()

    def refresh_update_notification(self):
        allowed = self.protocols.parked_for_setup()
        self.notification_update_allowed = allowed
        self.fb.notification(self.update_notification, self.notification_pressed, allow_update=allowed)

    def dismiss_update_notification(self, review=False):
        if review and not self.protocols.parked_for_setup():
            self.notification_pressed = None
            self.refresh_update_notification()
            return
        self.update_notification = None
        self.notification_pressed = None
        self.fb.notification()
        self.press = self.pressed_box = None
        if review:
            # Normal navigation/draw enforces the existing parking gate.
            self.updates_page()

    def notification_touch(self, action, point):
        from .ui.update_notification import LATER, UPDATE
        from .ui.chrome import scale_bounds
        inside = None
        for box in (LATER, UPDATE):
            if box == UPDATE and not self.protocols.parked_for_setup():
                continue
            left, top, right, bottom = scale_bounds(box, (self.fb.w, self.fb.h))
            if point and left <= point[0] < right and top <= point[1] < bottom:
                inside = box
                break
        if action == 'down':
            self.notification_pressed = inside
            self.refresh_update_notification()
        elif action == 'move' and inside != self.notification_pressed:
            self.notification_pressed = None
            self.refresh_update_notification()
        elif action in ('up', 'unused'):
            pressed = self.notification_pressed
            self.notification_pressed = None
            if pressed and (inside == pressed or point is None):
                self.dismiss_update_notification(review=pressed == UPDATE)
            else:
                self.refresh_update_notification()

    def release_notes_page(self):
        from .update_client import status
        self.release_notes_info = status(self.prefs.path.parent)
        self.update_notes_index = 0
        self.mode = 'update_notes'
        self.press = None
        self.draw()

    def release_notes_move(self, delta):
        self.update_notes_index = max(0,self.update_notes_index+delta)
        self.press = None
        self.draw()

    def toggle_beta_updates(self):
        previous = self.prefs.data['include_beta_updates']
        self.prefs.data['include_beta_updates'] = not previous
        try:
            self.prefs.save(force={'include_beta_updates'})
            self.banner = ''
        except OSError:
            self.prefs.data['include_beta_updates'] = previous
            self.banner = 'Could not save the beta preference'
        self.draw()

    def development_branches_page(self):
        if not self.prefs.data['include_beta_updates']:
            return
        self.mode = 'development_branches'
        self.press = None
        self.draw()

    def toggle_source_updates(self):
        previous=self.prefs.data.get('source_updates',False)
        self.prefs.data['source_updates']=not previous
        try:
            self.prefs.save(force={'source_updates'})
        except OSError:
            self.prefs.data['source_updates']=previous
            self.banner='Could not save source testing preference'
            self.draw()
            return
        self.update_request('check')
        self.draw()

    def select_development_branch(self, branch):
        from .development_builds import branch_name
        previous = self.prefs.data['development_branch']
        try:
            self.prefs.data['development_branch'] = branch_name(branch)
            self.prefs.save(force={'development_branch'})
        except (OSError, ValueError):
            self.prefs.data['development_branch'] = previous
            self.banner = 'Could not save the selected branch'
            self.draw()
            return
        self.updates_page()
        self.update_request('check')

    def install_update(self, target=None):
        from .update_client import offered_plugin_api, status
        offer = status(self.prefs.path.parent)
        self.confirm_update_version = target or offer.get('available')
        self.confirm_update_branch = offer.get('available_branch') if self.confirm_update_version == offer.get('available') else None
        self.confirm_update_commit = offer.get('available_commit') if self.confirm_update_branch else None
        self.confirm_update_source = offer.get('available_channel')=='source' and self.confirm_update_version==offer.get('available')
        self.confirm_stable_return = (offer.get('stable_return') is True
                                      and self.confirm_update_version == offer.get('stable_available'))
        api = offered_plugin_api(self.confirm_update_version)
        self.update_incompatible_plugins = [
            manifest.name for manifest in self.manifests.values()
            if api is not None and manifest.revision and manifest.api_version != api
        ]
        self.mode = 'update_confirm'
        self.press = None
        self.draw()

    def confirm_update(self):
        from .update_client import status
        offer = status(self.prefs.path.parent)
        self.updates_page()
        if not self.confirm_update_version or self.confirm_update_version not in (
                offer.get('available'), offer.get('stable_available')):
            self.banner = 'The update offer changed. Check for updates again.'
            self.draw()
            return
        self.update_request('install', self.confirm_update_version if offer.get('available_channel') else None)

    def update_request(self, operation, target=None):
        from .update_client import request, request_channel
        try:
            if operation == 'check' or target is not None:
                request_channel(operation, target)
            else:
                request(operation,self.prefs.path.parent)
            self.banner = 'Requested'
        except FileExistsError:self.banner = 'An update operation is already queued'
        except (OSError,ValueError,subprocess.TimeoutExpired):self.banner = 'Could not request the update operation'
        self.draw()

    def toggle_clock(self):
        before=self.prefs.data['show_clock']
        self.prefs.data['show_clock']=not before
        try:self.prefs.save()
        except OSError:
            self.prefs.data['show_clock']=before
            raise
        self.draw()

    def toggle_debug(self):
        before = self.prefs.data['debug_mode']
        self.prefs.data['debug_mode'] = not before
        try: self.prefs.save()
        except OSError:
            self.prefs.data['debug_mode'] = before
            raise
        if not self.prefs.data['debug_mode']:
            self.protocols.stop()
        self.draw()

    def recovery_page(self):
        self.recovery_return = {
            'safety_notice': self.safety_notice,
            'onboarding': self.setup_resume,
            'updates': self.updates_page,
        }.get(self.mode, self.system_settings)
        self.host.deactivate()
        self.mode = 'recovery_settings'
        self.press = None
        self.draw()

    def setup_resume(self):
        self.mode='onboarding'
        self.press=None
        self.banner=''
        self.draw()

    def network_resume(self):
        self.mode='recovery_settings'
        self.press=None
        self.banner=''
        self.draw()

    def wifi_power_page(self):
        self.host.deactivate()
        self.mode = 'wifi_power_settings'
        self.press = None
        self.banner = ''
        self.draw()

    def set_wifi_power(self, mode):
        self.request_wifi_setting('wifi_power', mode=mode)

    def set_wifi_boot(self, enabled):
        self.request_wifi_setting('wifi_boot', enabled=enabled)

    def request_wifi_setting(self, operation, **values):
        from .recovery import request_job
        try:
            request_job(operation, **values)
            self.banner = ''
        except FileExistsError:
            self.banner = 'A setup operation is already queued'
        except (OSError, ValueError):
            self.banner = 'Could not request the Wi-Fi setting'
        self.draw()

    def ssh_settings(self):
        self.ssh_return=self.hotspot_page if self.mode=='hotspot_settings' else self.network_resume
        self.host.deactivate()
        self.mode='ssh_settings';self.press=None;self.banner='';self.draw()

    def set_ssh(self,enabled):
        from .recovery import request_job
        try:
            request_job('ssh',enabled=enabled)
            self.banner=''
        except FileExistsError:self.banner='A setup operation is already queued'
        except (OSError,ValueError):self.banner='Could not request the SSH setting'
        self.draw()

    def hotspot_page(self):
        self.mode='hotspot_settings'
        self.press=None
        self.banner=''
        self.draw()

    def maintenance(self, operation):
        from .recovery import request_job
        try:
            request_job(operation)
            self.banner = ''
        except FileExistsError: self.banner = 'A setup operation is already queued.'
        except (OSError, ValueError): self.banner = 'Could not request the setup operation.'
        self.draw()

    def storage_confirm(self, enabled):
        self.host.deactivate()
        self.storage_target = enabled
        self.mode = 'storage_confirm'
        self.press = None
        self.draw()

    def setup_more(self, total):
        self.setup_list_page = (self.setup_list_page+1)%total
        self.draw()

    def enabled(self):
        return [m for m in self.manifests.values() if self.prefs.enabled(m)]

    def refresh_plugins(self):
        if not self.plugin_manager:
            return
        try:
            info = self.plugin_store.index.stat()
            stamp = (info.st_ino, info.st_mtime_ns, info.st_size)
        except OSError:
            stamp = None
        if stamp == self.plugin_stamp:
            return
        self.plugin_stamp = stamp
        current = self.plugin_store.manifests(self.event)
        for plugin_id, old in list(self.manifests.items()):
            if old.bundled:
                continue
            new = current.get(plugin_id)
            if old == new:
                continue
            was_active = self.host.active == plugin_id
            self.host.stop(plugin_id)
            del self.manifests[plugin_id]
            if was_active:
                self.home('Plugin changed. Open it again from Home.')
        self.manifests.update(current)
        if self.mode in ('home', 'plugins_settings', 'plugin_detail'):
            if self.mode == 'plugin_detail' and self.settings_plugin_id not in self.manifests:
                self.plugin_settings()
            else:
                self.draw()

    def legacy_plugin_notice(self):
        self.banner = 'Older plugins were saved. Use plugins list over SSH to review and reinstall them.'
        self.draw()

    def launch(self, app_id):
        if app_id not in (
            "com.honda.hondalink.connect",
            "com.honda.hondalink.launcher",
        ):
            return False
        self.start()
        return True

    def start(self):
        if not self.started:
            self.show_start_page()
            self.started = True

    def safety_notice(self, message=''):
        if self.mode != 'safety_notice':
            getattr(self, 'list_offsets', {}).pop('safety_notice', None)
        self.mode = 'safety_notice'
        self.pending_default = False
        self.press = None
        self.banner = message
        self.draw()

    def accept_safety_notice(self):
        view = self.scroll_view
        if (self.mode != 'safety_notice' or not view or view['key'] != 'safety_notice'
                or view['offset'] < view['maximum'] or not self.protocols.parked_for_setup()):
            self.draw()
            return
        try:
            self.prefs.accept_safety_notice()
        except OSError:
            self.safety_notice('Could not save your choice. Try again.')
            return
        self.show_start_page()

    def show_start_page(self):
        if not self.prefs.safety_notice_accepted:
            self.safety_notice()
        elif not self.prefs.data['setup_complete']:
            self.banner = ''
            self.setup_page()
        else:
            self.home()
            self.pending_default = True

    def home(self, message=""):
        if not self.prefs.safety_notice_accepted:
            self.safety_notice()
            return
        if hasattr(self, 'wizard') and not self.prefs.data['setup_complete']:
            self.setup_page()
            return
        self.diagnostics.stop()
        self.tone_test.stop()
        self.restore_hdmi_range()
        self.host.deactivate()
        self.mode = "home"
        self.locked_plugin = None
        self.camera_frame = None
        self.home_swipe = None
        self.home_slide = 0.0
        self.home_settle = None
        self.home_editor.reset()
        self.plugin_home_pressed = False
        self.press = None
        self.has_frame = False
        self.pending_default = False
        self.banner = message
        self.draw()
        self.event(state="launcher_home", message=message)

    def settings(self):
        self.projection_auto_launch_pending = False
        self.diagnostics.stop()
        self.host.deactivate()
        self.mode = "settings"
        self.settings_page = 0
        self.banner = ""
        self.press = None
        self.draw()

    def dismiss_home_notice(self):
        self.banner = ''
        self.draw()

    def about_settings(self):
        self.mode = 'about_settings'
        self.press = None
        self.draw()

    def legal_info(self):
        self.mode = 'legal_info'
        self.press = None
        self.draw()

    def audio_coming_soon(self):
        self.mode = 'audio_coming_soon'
        self.press = None
        self.draw()

    def safety_agreement(self):
        getattr(self, 'list_offsets', {}).pop('safety_agreement', None)
        self.mode = 'safety_agreement'
        self.press = None
        self.draw()

    def audio_page(self):
        self.projection_auto_launch_pending = False
        self.audio_return=self.settings if self.mode=='settings' else self.home
        self.tone_test.stop()
        self.host.deactivate()
        self.audio_settings.refresh()
        self.mode = 'audio_settings'
        self.audio_bank = 0
        self.audio_selected_bands = {0: 'b50', 1: 'b1k', 2: 'b8k'}
        self.audio_presets_open = False
        self.audio_swipe = None
        self.audio_confirm_save = None
        self.press = None
        self.audio_notice = ''
        self.draw()

    def change_audio(self, **changes):
        try:
            self.audio_settings.save(**changes)
            self.audio.playback.settings = self.audio_settings
            self.audio_notice = 'Saved'
        except (OSError, ValueError, RuntimeError) as exc:
            self.audio_notice = str(exc)[:72]
        self.draw()

    def adjust_eq(self, key, delta):
        if key in EQ_BANDS:
            bands = dict(self.audio_settings.values['bands'])
            gain = bands[key]
            if gain > EQ_GAIN_LIMIT:
                bands[key] = gain + min(0, delta)
            elif gain < -EQ_GAIN_LIMIT:
                bands[key] = gain + max(0, delta)
            else:
                bands[key] = max(-EQ_GAIN_LIMIT, min(EQ_GAIN_LIMIT, gain + delta))
            self.change_audio(bands=bands)
        else:
            self.change_audio(**{key: max(-12, min(12, self.audio_settings.values[key]+delta))})

    def plugin_settings(self):
        self.host.deactivate()
        self.mode = 'plugins_settings'
        self.press = None
        self.draw()

    def plugin_detail(self, plugin_id=None):
        if plugin_id in PROJECTIONS:
            self.projection_settings_page()
            return
        if plugin_id is not None:self.settings_plugin_id=plugin_id
        if getattr(self,'settings_plugin_id',None) not in self.manifests:
            self.plugin_settings()
            return
        self.host.deactivate()
        self.mode='plugin_detail'
        self.vehicle_field_group = None
        self.press=None
        self.banner=''
        self.draw()

    def vehicle_fields_page(self, group):
        self.vehicle_field_group = group
        self.press = None
        self.banner = ''
        self.draw()

    def toggle_vehicle_field(self, key):
        try:
            self.prefs.toggle_vehicle_field(key)
            self.banner = ''
        except OSError:
            self.banner = 'Could not save Vehicle settings'
        self.draw()

    def adapter_branding_page(self):
        self.host.deactivate()
        self.mode='adapter_branding'
        self.press=None
        self.banner=''
        self.draw()

    def projection_page(self):
        self.host.deactivate()
        self.mode = 'phone_projection'
        self.press = None
        self.banner = ''
        self.projection_devices_open = False
        self.draw()

    def open_projection_devices(self):
        self.mode = 'phone_projection'
        self.projection_devices_open = True
        self.projection_devices_index = 0
        self.projection_device_key = None
        self.projection_device_notice = ''
        self.banner = ''
        self.press = self.pressed_box = None
        self.draw()

    def close_projection_devices(self):
        self.projection_devices_open = False
        self.press = self.pressed_box = None
        self.draw()

    def change_projection_devices_page(self, delta):
        self.projection_devices_index += delta
        self.press = self.pressed_box = None
        self.draw()

    def select_projection_device(self, key):
        try:
            self.request_projection_phone(key)
            self.projection_device_key = key
            self.projection_device_notice = 'Connection requested'
        except (OSError, ValueError) as exc:
            self.projection_device_key = None
            self.projection_device_notice = str(exc)
        self.press = self.pressed_box = None
        self.draw()

    def projection_settings_page(self):
        self.projection_auto_launch_pending = False
        if self.mode in ('phone_projection', 'plugin'):
            self.projection_settings_return = self.projection_page
        elif self.mode not in ('projection_settings', 'adapter_info', 'adapter_branding', 'projection_phones', 'projection_phone'):
            self.projection_settings_return = self.plugin_settings
        self.host.deactivate()
        self.mode = 'projection_settings'
        self.press = None
        self.draw()

    def projection_phones_page(self):
        self.host.deactivate()
        self.mode = 'projection_phones'
        self.press = None
        self.draw()

    def projection_phone_page(self, key):
        self.projection_phone_id = key
        self.banner = ''
        self.mode = 'projection_phone'
        self.press = None
        self.draw()

    def favorite_projection_phone(self):
        key = getattr(self, 'projection_phone_id', None)
        try:
            self.host.set_favorite_phone(None if self.host.projection_phones.favorite == key else key)
            self.banner = 'Favorite saved for the next dongle startup' if self.host.projection_phones.favorite else 'Favorite cleared'
        except (OSError, ValueError) as exc:
            self.banner = str(exc) if isinstance(exc, ValueError) else 'Could not save favorite phone'
        self.draw()

    def connect_projection_phone(self):
        try:
            self.request_projection_phone(self.projection_phone_id)
            self.banner = 'Connection requested'
        except (OSError, ValueError) as exc:
            self.banner = str(exc)
        self.draw()

    def request_projection_phone(self, key):
        request = self.host.connect_phone(key)
        self.projection_phone_request = (key, request, time.monotonic()+45)
        worker = self.host.workers.get('carplay')
        self.projection_phone_session = (worker, getattr(worker, 'metrics', {}).get('phone_session', 0))

    def start_projection(self, engine):
        self.projection_auto_native = False
        self.event(state='projection_route_selected', engine=engine, monotonic_ms=round(time.monotonic()*1000))
        self.open_plugin(engine, projection_engine=True)

    def adapter_info_page(self):
        self.host.deactivate()
        self.mode = 'adapter_info'
        self.press = None
        self.draw()

    def toggle_carplay_fps(self):
        fps = 60 if self.prefs.carplay_fps == 30 else 30
        try:
            self.prefs.set_carplay_fps(fps)
        except OSError as exc:
            self.banner = 'Could not save CarPlay frame rate'
            self.event(state='settings_save_failed', error=str(exc))
        else:
            reconnecting = 'carplay' in self.host.workers
            self.host.stop('carplay')
            self.projection_checked = 0
            self.banner = 'CarPlay will reconnect' if reconnecting else 'Saved'
        self.draw()

    def toggle_auto_night(self, plugin_id):
        enabled = not self.prefs.auto_night(plugin_id)
        try:
            self.prefs.set_auto_night(plugin_id, enabled)
        except OSError as exc:
            self.banner = 'Could not save display setting'
            self.event(state='settings_save_failed', error=str(exc))
        else:
            self.host.sync_projection_appearance(plugin_id)
            self.banner = 'Night mode follows the lights' if enabled else 'Day mode'
        self.draw()

    def toggle_projection_auto_launch(self):
        enabled = not self.prefs.data['projection_auto_launch']
        try:
            self.prefs.set_projection_auto_launch(enabled)
        except OSError as exc:
            self.banner = 'Could not save auto-launch setting'
            self.event(state='settings_save_failed', error=str(exc))
        else:
            self.projection_auto_launch_pending = enabled
            self.banner = ''
        self.draw()

    def auto_launch_projection(self):
        if (not self.projection_auto_launch_pending or not self.prefs.data['projection_auto_launch']
                or not self.prefs.safety_notice_accepted or not self.prefs.data['setup_complete']
                or self.pending_default or self.mode != 'home' or self.home_editor.editing
                or self.press is not None):
            return
        connected = next((ident for ident, worker in self.host.workers.items()
            if ident in PROJECTIONS and ident in self.manifests and self.prefs.enabled(self.manifests[ident])
            and (getattr(worker, 'video_available', False)
                 or getattr(worker, 'metrics', {}).get('phone_connected') is True)), None)
        if connected:
            # Once used or cancelled, returning Home cannot steal focus again.
            self.projection_auto_launch_pending = False
            self.open_plugin(connected, projection_engine=True)

    def projection_night_mode(self, plugin_id):
        return self.prefs.auto_night(plugin_id) and self.protocols.illumination_night_mode()

    def toggle_car_gps(self, plugin_id):
        try:
            self.prefs.set_car_gps(plugin_id, not self.prefs.car_gps(plugin_id))
        except OSError as exc:
            self.banner = 'Could not save GPS setting'
            self.event(state='settings_save_failed', error=str(exc))
        else:
            if plugin_id in self.host.workers:
                self.host.stop(plugin_id)
                self.host.request_projection(plugin_id)
            self.banner = 'GPS setting saved'
        self.draw()

    def apply_adapter_branding(self):
        manifest=self.manifests.get('carplay')
        if not manifest or not self.prefs.enabled(manifest):
            self.banner='Enable the CarPlay plugin first'
        else:
            try:
                self.host.request_branding()
                self.banner=''
            except (OSError,ValueError) as exc:self.banner=str(exc)[:100]
        self.draw()

    def system_diagnostics(self):
        if not self.prefs.data['debug_mode']:
            self.system_settings()
            return
        self.tone_test.stop()
        self.host.deactivate()
        self.mode = 'diagnostics'
        self.press = None
        self.diagnostic_page = 0
        self.diagnostic_revision = -1
        self.diagnostics.start()
        self.draw()

    def diagnostics_menu(self):
        if not self.prefs.data['debug_mode']:
            self.system_settings()
            return
        self.diagnostics.stop()
        self.mode = 'diagnostics_menu'
        self.press = self.pressed_box = None
        self.draw()

    def open_parking_status(self):
        self.parking_status_return_mode = self.mode
        self.mode = 'parking_status'
        self.press = self.pressed_box = None
        self.draw()

    def close_parking_status(self):
        self.mode = self.parking_status_return_mode
        self.parked_title_pressed_at = self.parked_title_tapped_at = None
        self.draw()

    def debug_tools(self, page='menu'):
        if not self.prefs.data['debug_mode']: return
        self.tone_test.stop()
        self.host.deactivate()
        self.mode = 'debug_'+page
        self.press = self.pressed_box = None
        self.debug_touch = {}
        self.draw()

    def protocol_tests(self):
        if not self.prefs.data['debug_mode']: return
        self.tone_test.stop()
        self.host.deactivate()
        self.mode = 'protocol_tests'
        self.press = self.pressed_box = None
        self.draw()

    def protocol_tab(self, page):
        self.protocol_page = page
        self.draw()

    def clear_steering_test(self):
        self.protocols.clear_steering()
        self.draw()

    def mark_steering_test(self):
        labels = ('Mode via SOURCE + MENU', 'VOL− held', 'Release', 'VOL+ held',
                  'Release', 'SOURCE', 'Left', 'Right', 'MENU', 'Test complete')
        self.protocols.marker('Steering: ' + labels[self.steering_marker_index % len(labels)])
        self.steering_marker_index += 1
        self.draw()

    def set_integration_tab(self, tab):
        self.integration_tab = tab
        self.draw()

    def mark_integration_test(self, tab):
        self.protocols.marker('HondaLink integration: ' + tab)
        self.draw()

    def test_hondalink_display(self, action):
        if not self.prefs.data['debug_mode'] or self.mode != 'protocol_tests' or self.protocol_page != 4:
            return
        if self.request_hondalink_display_test:
            self.request_hondalink_display_test(action)
        else:
            self.protocols.observe(dict(state='honda_display_test_result', action=action,
                                       status='Radio transport unavailable'))
        self.draw()

    def refresh_vehicle(self):
        from .protocol.vehicle_can import VEHICLE_REFRESH_INTERVAL

        now = time.monotonic()
        if (self.host.active == 'vehicle' and self.protocols.plugin_parking_state()['safely_parked']
                and now - self.vehicle_refresh_at >= VEHICLE_REFRESH_INTERVAL):
            self.vehicle_refresh_serial += 1
            self.vehicle_refresh_at = now

    def vehicle_tab(self, tab):
        self.vehicle_data_tab = tab
        self.draw()

    def vehicle_frame_select(self, ident=None):
        self.vehicle_frame_id = ident
        self.draw()

    def toggle_vehicle_firmware_probe(self):
        if not self.prefs.data['debug_mode']:
            return
        self.prefs.data['vehicle_firmware_probe'] = not self.prefs.data.get('vehicle_firmware_probe', False)
        self.prefs.save()
        self.draw()

    def vehicle_select(self, api_id):
        self.vehicle_signal_id = max(1,min(168,api_id))
        self.vehicle_data_tab = 1
        self.draw()

    def toggle_protocol_capture(self):
        if not self.prefs.data['debug_mode']: return
        if self.protocols.snapshot()['recording']:self.protocols.stop()
        else:self.protocols.start()
        self.draw()

    def mark_protocol_step(self):
        labels = ('Connection test','Next / previous test','Siri test','Incoming call test',
                  'Outgoing call test','Call ended','Vehicle controls test','Test complete')
        self.protocols.marker(labels[self.protocol_marker_index % len(labels)])
        self.protocol_marker_index += 1
        self.draw()

    def toggle_voice_output(self):
        try:
            self.voice_audio.save('hdmi' if self.voice_audio.output=='sco' else 'sco')
            self.event(state='projection_voice_output',output=self.voice_audio.output)
            self.protocols.marker('Voice output: '+self.voice_audio.output.upper())
        except OSError as exc:self.event(state='projection_voice_output_error',error=str(exc))
        self.draw()

    def shutdown_page(self):
        self.tone_test.stop()
        self.diagnostics.stop()
        self.shutdown_return = self.system_diagnostics if self.mode in ('diagnostics','protocol_tests') or self.mode.startswith('debug_') else self.system_settings
        self.shutdown_action = 'poweroff'
        self.mode = 'shutdown_confirm'
        self.press = self.pressed_box = None
        self.banner = ''
        self.draw()

    def shutdown_pi(self):
        self.request_power_action('poweroff')

    def restart_pi(self):
        self.request_power_action('reboot')

    def request_power_action(self, action):
        self.tone_test.stop()
        self.shutdown_action = action
        self.mode = 'shutdown_pending'
        self.banner = ''
        self.draw()
        try:
            subprocess.run(['systemctl',action,'--no-block'], check=True,
                           capture_output=True, text=True, timeout=3)
            self.event(state='system_'+action+'_requested')
        except (OSError, subprocess.SubprocessError) as exc:
            self.mode = 'shutdown_confirm'
            self.banner = ('Restart' if action=='reboot' else 'Shutdown')+' failed; Pi is still running.'
            self.event(state='system_'+action+'_failed', error=str(exc))
            self.draw()

    def diagnostic_export_page(self):
        if not hasattr(self, 'diagnostic_exporter'):
            from .diagnostic_export import Exporter
            self.diagnostic_exporter = Exporter(self.prefs.path.parent)
        self.mode = 'diagnostic_export'
        self.press = self.pressed_box = None
        self.banner = ''
        self.diagnostic_export_revision = -1
        info, _ = self.diagnostic_exporter.snapshot()
        if info['phase'] in ('idle','choose'):self.diagnostic_exporter.refresh()
        self.draw()

    def refresh_export_drives(self):
        self.diagnostic_exporter.refresh()
        self.draw()

    def export_diagnostics(self, token):
        if not self.protocols.parked_for_setup():
            self.draw()
            return
        runtime = self.diagnostic_runtime()
        runtime['projection'] = {ident:dict(worker.metrics) for ident,worker in self.host.workers.items() if ident in PROJECTIONS}
        self.diagnostic_exporter.export(token, runtime)
        self.draw()

    def diagnostic_runtime(self):
        playback = self.audio.playback
        with playback.condition:
            streams = len(playback.streams)
            queued = sum(stream.queued for stream in playback.streams.values())
            dropped = sum(stream.dropped for stream in playback.streams.values())
            levels={str(key):dict(source_peak=getattr(stream,'source_peak',0),
                source_full_scale_samples=getattr(stream,'source_full_scale_samples',0),
                converted_peak=getattr(stream,'converted_peak',0)) for key,stream in playback.streams.items()}
        return dict(inputs=dict(status=self.inputs.status, volume=self.inputs.volume_status, transports=dict(self.inputs.control_status), buttons=self.inputs.buttons, results=dict(getattr(self.host,'button_results',{})), recent=list(self.inputs.history)), version=__version__, session=dict(self.host.session),
                    display=dict(width=self.fb.w,height=self.fb.h,
                                 backend='DRM' if getattr(self.fb,'kms',None) else 'Framebuffer'),
                    audio=dict(route=playback.route,device=playback.device,pipewire=playback.settings.values['pipewire'],
                               rate=48000,channels=2,processing_format='float32',hdmi_requested_format='S32_LE',
                               resampler='libsoxr VHQ 28-bit linear phase',streams=streams,queued_bytes=queued,
                               dropped_bytes=dropped,written_bytes=playback.written,failures=playback.failures,
                               peak=getattr(playback,'peak',0),clip_samples=getattr(playback,'clip_samples',0),stream_levels=levels),
                    protocols=self.protocols.snapshot(),
                    plugins=[self.manifests[key].name for key in self.host.workers],
                    plugin_status={key:dict(status=worker.status,background=not worker.active,
                                           received_frames=worker.frames_received)
                                   for key,worker in self.host.workers.items()})

    def diagnostic_tab(self, index):
        self.diagnostic_page=index
        self.press=None
        self.draw()

    def change_diagnostic_page(self):
        self.diagnostic_page = 1 - self.diagnostic_page
        self.draw()

    def tile_colors(self):
        if not self.layout_theme.supports_color_selection:
            return
        self.host.deactivate()
        self.mode = 'tile_colors'
        self.press = None
        self.banner = ''
        self.draw()

    def custom_color(self):
        from .ui.color_picker import Picker
        if self.mode == 'preview_colors':
            self.custom_color_return = self.preview_colors
            staged = self.theme_preview_color
        else:
            self.custom_color_return = self.setup_resume if self.mode == 'onboarding' else self.tile_colors
            staged = None
        self.color_picker = Picker(staged if staged and staged.startswith('#') else self.prefs.data['custom_color'])
        self.host.deactivate()
        self.mode='custom_color'
        self.press=self.pressed_box=None
        self.banner=''
        self.draw()

    def cancel_custom_color(self):
        self.custom_color_return()

    def save_custom_color(self):
        if self.custom_color_return == self.preview_colors:
            self.theme_preview_color = self.color_picker.hex
            self.preview_colors()
            return
        try:self.prefs.set_tile_color(self.color_picker.hex)
        except (OSError,ValueError):
            self.banner='Could not save custom color'
            self.draw()
            return
        self.custom_color_return()

    def picker_key(self, key):
        self.color_picker.key(key)
        self.draw()

    def set_tile_color(self, name):
        if self.mode == 'preview_colors':
            self.theme_preview_color = name
            self.draw()
            return
        try:
            self.prefs.set_tile_color(name)
            self.banner = ''
        except OSError as exc:
            self.banner = 'Could not save tile color'
            self.event(state='settings_save_failed', error=str(exc))
        self.draw()

    def color_settings(self):
        self.restore_hdmi_range()
        self.host.deactivate()
        self.picture.refresh()
        self.picture_values = dict(self.picture.values)
        self.apply_picture()
        self.mode = 'colors'
        self.press = self.picture_drag = None
        self.banner = ''
        self.draw()

    def restore_hdmi_range(self):
        if self.hdmi_range_original is not None:
            from .hdmi_calibration import broadcast_rgb
            try:
                broadcast_rgb(getattr(self.fb,'kms',None), self.hdmi_range_original)
                self.event(state='hdmi_range_restored', value=self.hdmi_range_original)
                self.hdmi_range_original = None
            except (OSError, RuntimeError) as exc:
                self.event(state='hdmi_range_failed', error=str(exc))

    def capture_hdmi_status(self,error=''):
        from .hdmi_calibration import output_status
        from .setup_state import atomic_json
        try:
            self.hdmi_output=output_status(getattr(self.fb,'kms',None))
            self.hdmi_output['test_bits']=32 if self.hdmi_test_exact and getattr(self.fb,'kms',None) is not None else 16
            self.hdmi_output.update(error=error,saved_range=self.hdmi_settings.value,
                                    preview_range=self.hdmi_range_selected,
                                    requested_buffer='XRGB8888' if self.hdmi_test_exact else 'RGB565',
                                    test_levels='inset' if self.hdmi_test_inset else 'standard')
            atomic_json(self.prefs.path.with_name('hdmi-diagnostics.json'),self.hdmi_output)
            self.event(state='hdmi_output_status',**self.hdmi_output)
        except (OSError,RuntimeError) as exc:self.event(state='hdmi_diagnostics_failed',error=str(exc))

    def hdmi_calibration(self):
        from .hdmi_calibration import broadcast_rgb,RANGES
        self.host.deactivate()
        self.mode='hdmi_test';self.banner=''
        self.hdmi_test_exact=True;self.hdmi_test_inset=False
        try:
            if self.hdmi_range_original is None:
                self.hdmi_range_original=broadcast_rgb(getattr(self.fb,'kms',None))
            self.hdmi_range_selected=broadcast_rgb(getattr(self.fb,'kms',None))
            self.hdmi_range_label=RANGES[self.hdmi_range_selected]
        except (OSError,RuntimeError) as exc:
            self.hdmi_range_selected=None;self.banner=str(exc)
        self.capture_hdmi_status(self.banner)
        self.draw()

    def toggle_hdmi_test(self,control):
        # Diagnostic source changes only: never saved or applied to video/UI.
        if control=='buffer':self.hdmi_test_exact=not self.hdmi_test_exact
        elif control=='levels':self.hdmi_test_inset=not self.hdmi_test_inset
        else:raise ValueError('Unknown HDMI test control')
        self.capture_hdmi_status()
        self.draw()

    def set_hdmi_range(self, value):
        from .hdmi_calibration import broadcast_rgb,RANGES
        error=''
        try:
            if self.hdmi_range_original is None:raise RuntimeError('HDMI range control is unavailable')
            actual=broadcast_rgb(getattr(self.fb,'kms',None),value)
            self.hdmi_range_selected=actual;self.hdmi_range_label=RANGES[actual]
            self.banner='Preview only · Save to keep this range'
            self.event(state='hdmi_range_test',value=actual)
        except (OSError,RuntimeError) as exc:self.banner=error=str(exc)
        self.capture_hdmi_status(error)
        self.draw()

    def save_hdmi_range(self):
        from .hdmi_calibration import broadcast_rgb
        try:
            if self.hdmi_range_selected is None:raise RuntimeError('Choose an available HDMI range first')
            actual=broadcast_rgb(getattr(self.fb,'kms',None))
            if actual!=self.hdmi_range_selected:raise RuntimeError('HDMI range changed; select it again')
            self.hdmi_settings.save(actual)
            self.hdmi_range_original=actual
            self.capture_hdmi_status()
            self.color_settings()
            self.banner='HDMI range saved';self.draw()
        except (OSError,RuntimeError,ValueError) as exc:self.banner=str(exc);self.draw()

    def apply_picture(self):
        if hasattr(self.fb, 'set_picture'):
            self.fb.set_picture(self.picture_values)

    def save_picture(self):
        if not self.picture_dirty:
            return
        try:
            self.picture.save(self.picture_values)
            self.picture_dirty = False
            self.picture_saved = time.monotonic()
            self.event(state='display_picture_saved', **self.picture_values)
        except OSError as exc:
            self.banner = 'Could not save picture settings'
            self.event(state='settings_save_failed', error=str(exc))
            self.picture_saved = time.monotonic()

    def reset_picture(self):
        self.picture_values = dict(DEFAULTS)
        self.apply_picture()
        self.picture_dirty = True
        self.save_picture()
        self.draw()

    def color_touch(self, action, point):
        if action == 'down' and point:
            for key, box in self.picture_sliders:
                if box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]:
                    self.picture_drag = (key, box)
                    self.press = None
                    break
        if self.picture_drag:
            key, box = self.picture_drag
            if point:
                low, high = LIMITS[key]
                value = round(low + max(0,min(1,(point[0]-box[0])/(box[2]-box[0]))) * (high-low))
                if value != self.picture_values[key]:
                    self.picture_values[key] = value
                    self.apply_picture()
                    self.picture_dirty = True
                    self.draw()
            if action in ('up', 'unused'):
                self.picture_drag = None
                self.save_picture()
            return True
        return False

    def open_plugin(self, plugin_id, *, projection_engine=False):
        self.projection_auto_launch_pending = False
        if not self.prefs.safety_notice_accepted:
            self.safety_notice()
            return
        if plugin_id not in self.manifests or not self.prefs.enabled(self.manifests[plugin_id]):
            self.home("Plugin unavailable")
            return
        if plugin_id in PROJECTIONS and not projection_engine:
            connected = next((ident for ident, worker in self.host.workers.items()
                              if ident in PROJECTIONS and (getattr(worker, 'video_available', False)
                                  or getattr(worker, 'metrics', {}).get('phone_connected') is True)), None)
            if connected:
                self.open_plugin(connected, projection_engine=True)
            else:
                self.projection_page()
            return
        if (self.manifests[plugin_id].requires_parked
                and not self.protocols.plugin_parking_state()['safely_parked']):
            self.park_plugin(plugin_id)
            return
        try:
            self.locked_plugin = None
            self.mode = "plugin"
            self.camera_frame = None
            self.plugin_home_pressed = False
            self.has_frame = False
            self.press = None
            self.last_status = None
            self.host.activate(plugin_id)
            self.draw()
        except PluginParkingRequired:
            self.park_plugin(plugin_id)
        except (OSError, ValueError) as exc:
            self.event(state="plugin_launch_failed", plugin=plugin_id, error=str(exc))
            self.home(str(exc)[:120] if self.manifests[plugin_id].revision and isinstance(exc, ValueError)
                      else "Could not start " + self.manifests[plugin_id].name)

    def toggle_plugin(self, plugin_id):
        manifest = self.manifests[plugin_id]
        enabled = not self.prefs.enabled(manifest)
        try:
            self.prefs.set_enabled(manifest, enabled)
            if not enabled:
                self.host.stop(plugin_id)
            self.banner = ""
            self.event(
                state="plugin_enabled_changed", plugin=plugin_id, enabled=enabled
            )
        except OSError as exc:
            self.banner = "Could not save settings"
            self.event(state="settings_save_failed", error=str(exc))
        self.draw()

    def toggle_background(self, plugin_id):
        manifest = self.manifests[plugin_id]
        try:
            self.prefs.set_background(manifest, not self.prefs.background_enabled(manifest))
            self.host.background_changed(plugin_id)
            self.banner = ''
        except (OSError, ValueError) as exc:
            self.banner = 'Could not save background setting'
            self.event(state='settings_save_failed', error=str(exc))
        self.draw()

    def cycle_obd_dashboard_style(self):
        try:
            self.prefs.cycle_obd_dashboard_style()
            self.banner = ''
        except OSError as exc:
            self.banner = 'Could not save dashboard style'
            self.event(state='settings_save_failed', error=str(exc))
        self.draw()

    def toggle_obd_temperature_unit(self):
        unit = 'F' if self.prefs.obd_temperature_unit == 'C' else 'C'
        try:
            self.prefs.set_obd_temperature_unit(unit)
            self.banner = ''
        except OSError as exc:
            self.banner = 'Could not save temperature units'
            self.event(state='settings_save_failed', error=str(exc))
        self.draw()

    def cycle_obd_accel_history(self):
        self._cycle_obd_history('accel')

    def cycle_obd_battery_history(self):
        self._cycle_obd_history('battery')

    def _cycle_obd_history(self, kind):
        try:
            self.prefs.cycle_obd_history(kind)
            self.banner = ''
        except OSError as exc:
            self.banner = 'Could not save OBD history'
            self.event(state='settings_save_failed', error=str(exc))
        self.draw()

    def cycle_default(self):
        choices = [None] + [m.id for m in self.home_manifests() if m.id != 'obd']
        old = self.prefs.data["default_plugin"]
        if old in PROJECTIONS and old not in choices:
            old = next((ident for ident in choices if ident in PROJECTIONS), old)
        next_id = (
            choices[(choices.index(old) + 1) % len(choices)] if old in choices else None
        )
        try:
            self.prefs.set_default(next_id)
            self.banner = ""
        except OSError as exc:
            self.banner = "Could not save settings"
            self.event(state="settings_save_failed", error=str(exc))
        self.draw()

    def park_plugin(self, plugin_id):
        self.host.deactivate()
        self.mode = 'parked_plugin'
        self.locked_plugin = plugin_id
        self.press = self.pressed_box = None
        self.has_frame = False
        self.camera_frame = None
        self.draw()

    @property
    def parked_only_screen(self):
        if self.mode == 'home':
            return self.home_editor.editing
        return self.mode not in ('plugin', 'phone_projection', 'shutdown_pending', 'parking_status')

    def sync_parked_screen(self):
        # Pending plugins reopen on tick, after the host has finished stopping
        # the previous worker. Until then every input stays on the lock screen.
        locked = self.mode == 'parked_plugin' or (
            self.parked_only_screen and not self.protocols.parked_for_setup())
        if locked == self.parked_screen_locked:
            return False
        self.parked_screen_locked = locked
        self.parked_title_pressed_at = self.parked_title_tapped_at = None
        self.press = self.pressed_box = self.last_xy = None
        self.picture_drag = None
        self.list_drag = None
        self.home_editor.gesture = None
        if self.mode == 'custom_color':
            self.color_picker.drag = None
        self.parked_overlay_at = None
        if locked:
            from .ui.pages import parked_backdrop

            self.parked_backdrop = parked_backdrop(self)
            self.tone_test.stop()
            # Cancel input immediately, but leave the current page visible during a brief
            # telemetry gap. Movement, brake release or disconnect shows the overlay at once.
            if (self.mode != 'parked_plugin' and self.parked_page_visible
                    and self.protocols.parked_setup_refresh_pending()):
                self.parked_overlay_at = time.monotonic() + 1
        else:
            self.parked_backdrop = None
        return True

    def parked_overlay_due(self):
        return self.parked_overlay_at is not None and (
            time.monotonic() >= self.parked_overlay_at
            or not self.protocols.parked_setup_refresh_pending()
        )

    def draw(self):
        began = time.monotonic()
        try:
            self._draw()
        finally:
            elapsed = time.monotonic()-began
            if (elapsed >= .1 and any(ident in self.host.workers for ident in PROJECTIONS)
                    and began-getattr(self, 'slow_draw_logged', 0) >= 1):
                self.slow_draw_logged = began
                self.event(state='projection_ui_slow_draw', mode=self.mode, duration_ms=round(elapsed*1000),
                           monotonic_ms=round(began*1000))

    def _draw(self):
        previous_view=getattr(self,'scroll_view',None)
        self.scroll_view=None
        try:
            self.draw_page()
        finally:
            # Keep position during redraws, but forget a list once it is left.
            # Compare list keys too: tabs/subsections can share the same mode.
            if previous_view and (not self.scroll_view or previous_view['key']!=self.scroll_view['key']):
                self.list_offsets.pop(previous_view['key'],None)
                self.list_drag=None

    def draw_page(self):
        self.sync_parked_screen()
        if self.parked_screen_locked:
            if self.parked_overlay_at is not None and not self.parked_overlay_due():
                self.actions = []
                return
            self.parked_overlay_at = None
            self.parked_page_visible = False
            from .ui.pages import parked_only
            parked_only(self)
            return
        self.parked_page_visible = self.parked_only_screen
        if self.mode == "safety_notice":
            from .ui.onboarding import draw_safety_notice
            draw_safety_notice(self)
            return
        if self.mode == "home":
            from .ui.home import draw_launcher
            draw_launcher(self)
            return
        if self.mode == "settings":
            from .ui.settings import draw_launcher
            draw_launcher(self)
            return
        if self.mode == "update_notes":
            from .ui.release_notes import draw_launcher
            draw_launcher(self)
            return
        if self.mode == 'diagnostic_export':
            from .ui.diagnostic_export import draw_launcher
            draw_launcher(self)
            return
        if self.mode == 'plugin_manager':
            self.plugin_manager.draw()
            return
        if self.mode in ('updates', 'update_confirm', 'development_branches', 'update_settings', 'update_options'):
            from .ui.updates import draw_launcher
            draw_launcher(self)
            return
        if self.mode == "onboarding":
            from .ui.onboarding import draw_launcher
            draw_launcher(self)
            return
        if self.mode == "audio_settings":
            from .ui import audio
            audio.draw_launcher(self)
            return
        if self.mode == "plugin" and self.host.active in ('carplay','android-auto'):
            if not self.has_frame:
                from .ui.projection import draw_launcher
                draw_launcher(self)
            return
        from .ui import pages,diagnostics
        if self.mode=='custom_color':
            from .ui.color_picker import draw_launcher
            draw_launcher(self)
        elif self.mode in pages.PAGES:pages.PAGES[self.mode](self)
        elif self.mode=='diagnostics_menu':diagnostics.menu(self)
        elif self.mode=='parking_status':diagnostics.parking_status(self)
        elif self.mode=='diagnostics':diagnostics.system(self)
        elif self.mode=='protocol_tests':diagnostics.protocols(self)
        elif self.mode.startswith('debug_'):diagnostics.hardware(self)
        elif self.mode=='plugin':
            if self.camera_frame is not None and self.has_frame:
                self.draw_camera()
            elif not self.has_frame:
                pages.waiting(self)

    def draw_camera(self):
        from .ui.plugin_overlay import camera_header
        from .wifi_status import indicator
        header = camera_header(self.prefs.data['tile_color'], self.fb.w, self.fb.h,
                               show_clock=self.prefs.data['show_clock'],
                               pressed=self.plugin_home_pressed, clock=time.strftime('%-I:%M'),
                               wifi=indicator())
        self.fb.blit(header + self.camera_frame)

    def input_tab(self, index):
        self.debug_input_page=index
        self.press=None
        self.draw()

    def test_radio_button(self, name):
        self.inputs.offer(name,'trigger','screen')

    def projection_tile(self):
        order = (self.host.active,) + tuple(ident for ident in ('carplay', 'android-auto') if ident != self.host.active)
        for ident in order:
            if ident not in PROJECTIONS:
                continue
            metrics = getattr(self.host.workers.get(ident), 'metrics', {})
            if metrics.get('phone_connected') is not True:
                continue
            protocol = 'Android Auto' if ident == 'android-auto' else metrics.get('adapter_info', {}).get('protocol')
            if protocol == 'CarPlay':
                return 'CarPlay', 'carplay'
            if protocol == 'Android Auto':
                return 'Android Auto', 'android-auto'
        return 'Phone Projection', 'phone-projection'

    def home_manifests(self):
        from dataclasses import replace
        entries = sorted(self.enabled(), key=lambda m: (not m.bundled, m.id != 'carplay', m.name.casefold()))
        result = []
        projection = False
        for manifest in entries:
            if manifest.id in PROJECTIONS:
                if projection:
                    continue
                projection = True
                manifest = replace(manifest, name='Phone Projection', icon=None)
            result.append(manifest)
        return result

    def home_pages(self):
        return self.home_editor.pages(m.id for m in self.home_manifests())

    def change_page(self, delta):
        self.home_slide = 0.0
        self.home_settle = None
        self.page = (self.page + delta) % len(self.home_pages())
        self.draw()

    def swipe_home(self, action, point):
        if self.mode != 'home' or self.banner or self.home_editor.dialog():
            self.home_swipe = None
            self.home_slide = 0.0
            self.home_settle = None
            return False
        count = len(self.home_pages())
        if action == 'down':
            self.home_swipe = point if count > 1 else None
        elif self.home_swipe and action in ('move', 'up', 'unused'):
            end = point or self.last_xy or self.home_swipe
            dx = (end[0] - self.home_swipe[0]) / self.fb.w
            dy = (end[1] - self.home_swipe[1]) / self.fb.h
            horizontal = abs(dx) >= .025 and abs(dx) >= 1.5 * abs(dy)
            target = self.page + (1 if dx < 0 else -1)
            available = 0 <= target < count
            if action == 'move' and (horizontal or self.home_slide):
                self.press = self.pressed_box = None
                self.home_slide = dx if available else dx * .25
                self.draw()
                return True
            if action in ('up', 'unused'):
                self.home_swipe = None
                if self.home_slide or horizontal:
                    self.press = self.pressed_box = None
                    self.home_slide = dx if available else dx * .25
                    if horizontal and abs(dx) >= .10 and available:
                        self.home_slide += target - self.page
                        self.page = target
                    self.home_settle = (time.monotonic(), self.home_slide)
                    self.draw()
                    return True
        return False

    def tick_home_slide(self, now):
        if self.home_settle is None:
            return
        started, offset = self.home_settle
        progress = min(6, int((now - started) * 30)) / 6
        next_offset = offset * (1 - progress) ** 3
        redraw = round(next_offset * 720) != round(self.home_slide * 720)
        self.home_slide = next_offset
        if progress == 1:
            self.home_settle = None
        if redraw and self.mode == 'home':
            self.draw()

    def change_settings_page(self, delta):
        count = math.ceil(len(self.manifests) / 3)
        self.settings_page = (self.settings_page + delta) % max(1, count)
        self.draw()

    def update(self, touch):
        if self.sync_parked_screen() or self.parked_overlay_due():
            self.draw()
        touch = for_viewport(touch, self.fb.w, self.fb.h)
        primary = touch.get("contacts", [])
        primary = primary[0] if primary else {"action": "unused", "has_position": False}
        point = pixels(primary, self.fb.w, self.fb.h)
        if point:
            self.last_xy = point
        action = primary["action"]
        self.touch_active = any(c.get('action') in ('down', 'move') for c in touch.get('contacts', []))
        if self.update_notification:
            self.notification_touch(action, point)
            return
        if self.mode == 'parking_status':
            self.update_buttons(action, point)
            return
        if self.parked_screen_locked:
            if self.parked_overlay_at is None and self.parked_title_touch(action, point):
                return
            self.update_buttons(action, point)
            return
        if self.mode == 'home' and self.home_settle is not None:
            if action != 'down':
                return
            self.home_slide = 0.0
            self.home_settle = None
            self.draw()
        if self.mode == 'home' and self.home_editor.touch(action, point):
            return
        if self.swipe_home(action, point):
            return
        if self.mode=='audio_settings':
            from .ui.audio import touch as audio_touch
            if audio_touch(self,action,point):return
        from .ui.scroll_list import touch as scroll_touch
        if scroll_touch(self,action,point or self.last_xy):return
        if self.mode=='custom_color':
            from .ui.color_picker import touch
            if touch(self,action,point or self.last_xy):return
        if self.mode == 'colors' and self.color_touch(action, point or self.last_xy):
            return
        # External plugins retain a launcher-owned way back to Home.
        if self.mode == "plugin" and self.has_frame:
            manifest = self.manifests.get(self.host.active)
            if manifest and manifest.revision:
                from .ui.plugin_overlay import back_box, camera_top
                camera = 'camera' in manifest.permissions
                x0, y0, x1, y1 = back_box(self.fb.w, self.fb.h, camera=camera)
                inside = point and x0 <= point[0] < x1 and y0 <= point[1] < y1
                if action == 'down' and inside:
                    self.plugin_home_pressed = True
                    if camera:
                        self.draw()
                if self.plugin_home_pressed:
                    if action in ('up', 'unused'):
                        self.plugin_home_pressed = False
                        if inside or (self.last_xy and x0 <= self.last_xy[0] < x1 and y0 <= self.last_xy[1] < y1):
                            self.home()
                        elif camera:
                            self.draw()
                    return
                if camera and action == 'down' and point and point[1] < camera_top(self.fb.h):
                    return
            self.host.touch(touch)
            return
        if not self.update_buttons(action, point) and self.mode == "plugin":
            self.host.touch(touch)

    def parked_title_touch(self, action, point):
        from .ui.chrome import scale_bounds
        from .ui.pages import PARKED_TITLE_BOUNDS

        left, top, right, bottom = scale_bounds(PARKED_TITLE_BOUNDS, (self.fb.w, self.fb.h))
        inside = point is not None and left <= point[0] <= right and top <= point[1] <= bottom
        now = time.monotonic()
        if action == 'down':
            self.parked_title_pressed_at = now if inside else None
            if not inside:
                self.parked_title_tapped_at = None
            return inside
        pressed_at = self.parked_title_pressed_at
        if pressed_at is None:
            return False
        if action == 'move' and (point is None or inside):
            return True
        self.parked_title_pressed_at = None
        previous_tap = self.parked_title_tapped_at
        self.parked_title_tapped_at = None
        if action == 'up' and (point is None or inside) and now - pressed_at <= .35:
            if previous_tap is not None and pressed_at - previous_tap <= .6:
                self.open_parking_status()
            else:
                self.parked_title_tapped_at = now
        return True

    def update_buttons(self, action, point):
        if action == "down":
            self.press = point
            self.pressed_box = next((box for box, _ in self.actions if point and
                box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]), None)
            if self.pressed_box is not None:
                self.draw()
        elif action == "move" and self.pressed_box is not None:
            box = self.pressed_box
            if point and not (box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]):
                self.press = self.pressed_box = None
                self.draw()
        elif action in ("up", "unused"):
            box = self.pressed_box if self.press is not None else None
            callback = next((fn for bounds, fn in self.actions if bounds == box), None)
            self.press = self.pressed_box = None
            if callback is not None:
                callback()
                return True
            if box is not None:
                self.draw()
        return False

    def session_changed(self, **values):
        self.host.session_changed(**values)
        if 'connected' in values:
            self.inputs.steering_mode=None
            self.inputs.control_epochs['hondalink-iap'] += 1
        if values.get("connected") is False:
            self.press = self.pressed_box = None
            if self.mode not in ('parking_status', 'parked_plugin') and self.host.active not in PROJECTIONS and not self.pending_default:
                self.home()

    def tick(self):
        self.sync_vehicle_model()
        if self.plugin_manager:
            self.plugin_manager.tick()
            if time.monotonic() - getattr(self, 'plugin_checked', 0) > 1:
                self.plugin_checked = time.monotonic()
                self.refresh_plugins()
        now = time.monotonic()
        if getattr(self, 'vgate_obd', None):
            sample = getattr(self.protocols, 'last_carhome_data_at', None)
            ready = sample is not None and 0 <= now - sample < 5
            self.vgate_obd.tick({'connected': ready, 'authenticated': ready})
        if self.mode == 'parked_plugin' and self.protocols.plugin_parking_state()['safely_parked']:
            self.open_plugin(self.locked_plugin)
        if self.sync_parked_screen() or self.parked_overlay_due():
            self.draw()
        if not self.parked_screen_locked:
            self.home_editor.tick(now)
        self.tick_home_slide(now)
        if now - getattr(self, 'wifi_checked', 0) >= 2:
            from .wifi_status import indicator
            self.wifi_checked = now
            wifi = indicator()
            if wifi != getattr(self, 'header_wifi', None):
                self.header_wifi = wifi
                if self.mode != 'shutdown_pending' and (self.mode != 'plugin' or not self.has_frame):
                    self.draw()
                elif self.mode == 'plugin' and self.has_frame and self.camera_frame is not None:
                    self.draw_camera()
        if (self.update_notification and self.protocols.parked_for_setup() != self.notification_update_allowed):
            self.notification_pressed = None
            self.refresh_update_notification()
        self.startup_check.tick(self, now)
        if (self.startup_check.pending and not self.update_notification and not self.touch_active
                and self.press is None and self.mode not in ('safety_notice', 'onboarding', 'shutdown_pending',
                                                            'updates', 'update_confirm', 'update_settings', 'update_options', 'hdmi_test')):
            from .startup_updates import newer_offer
            from .update_client import status
            candidate = newer_offer(status(self.prefs.path.parent), self.prefs.data)
            self.startup_check.pending = None
            if candidate:
                self.update_notification = candidate
                self.refresh_update_notification()
        waiting_projection = (self.mode == "plugin" and self.host.active in ('carplay','android-auto')
                              and not self.has_frame)
        if (self.mode not in ("plugin","shutdown_pending") or waiting_projection) and time.strftime('%Y-%m-%d %H:%M') != getattr(self, 'home_clock', None):
            self.draw()
        # Storage inspection runs off the renderer thread and never delays Bluetooth.
        if time.monotonic()-self.storage_checked > 5:
            self.storage_checked = time.monotonic()
            import threading
            def inspect_storage():
                from .storage import status
                self.storage_info = status()
            threading.Thread(target=inspect_storage,daemon=True).start()
        if self.mode in ('onboarding','system_settings','recovery_settings','hotspot_settings','wifi_power_settings','storage_confirm','updates','update_settings','update_options','development_branches','update_notes','adapter_branding','adapter_info','phone_projection','projection_phones','projection_phone','ssh_settings'):
            if time.monotonic()-getattr(self,'setup_redraw',0)>1:
                self.setup_redraw=time.monotonic()
                if self.mode=='updates' and self.banner=='Requested':self.banner=''
                self.draw()
        # A debug toggle from the recovery site takes effect without restarting.
        if time.monotonic()-getattr(self,'debug_checked',0)>1:
            self.debug_checked=time.monotonic()
            self.prefs.data['debug_mode'] = Preferences(self.prefs.path).data['debug_mode']
            if not self.prefs.data['debug_mode'] and (self.mode.startswith('debug_') or self.mode in ('protocol_tests','diagnostics','diagnostics_menu')):
                self.protocols.stop(); self.system_settings()
        for button in self.inputs.drain():
            self.host.button(button)
        if self.mode == 'audio_settings' and time.monotonic()-self.audio_checked > .5:
            self.audio_checked = time.monotonic()
            if self.audio_settings.refresh():self.draw()
        self.tone_test.tick()
        if now - getattr(self, 'audio_process_checked', 0) >= 1:
            self.audio_process_checked = now
            if hasattr(self.audio.playback, 'check'):
                self.audio.playback.check()
        previous_projection_tile = self.projection_tile()
        self.host.tick()
        if self.mode == 'home' and self.projection_tile() != previous_projection_tile:
            self.draw()
        if self.mode == 'phone_projection':
            carplay = self.host.workers.get('carplay')
            attempt = getattr(carplay, 'metrics', {}).get('phone_connection', {})
            request = getattr(self, 'projection_phone_request', None)
            baseline = getattr(self, 'projection_phone_session', None)
            new_session = (baseline and baseline[0] is carplay
                and getattr(carplay, 'metrics', {}).get('phone_session', 0) > baseline[1])
            selected_session = (request and request[0] == self.projection_device_key
                and (new_session or (attempt.get('request_id') == request[1]
                                     and attempt.get('result') in ('connected', 'session_active')))
                and (getattr(carplay, 'video_available', False)
                     or getattr(carplay, 'metrics', {}).get('phone_connected') is True))
            if (self.projection_devices_open and self.projection_device_key is not None
                    and (self.projection_device_key in self.host.projection_phones.live or selected_session)):
                self.projection_devices_open = False
            connected = next((ident for ident, worker in self.host.workers.items()
                if ident in PROJECTIONS and (getattr(worker, 'video_available', False)
                    or getattr(worker, 'metrics', {}).get('phone_connected') is True)), None)
            if connected and not self.projection_devices_open:
                self.open_plugin(connected, projection_engine=True)
        if now - getattr(self, 'projection_appearance_checked', 0) >= .1:
            self.projection_appearance_checked = now
            self.host.sync_projection_appearance()
            carplay = self.host.workers.get('carplay')
            self.host.sync_projection_gps(self.protocols.projection_gps(),
                                          self.protocols.projection_gps(include_speed=True)
                                          if getattr(carplay, 'car_gps', False) else None)
            if any(ident in self.host.workers for ident in PROJECTIONS):
                self.host.sync_projection_vehicle(self.protocols.projection_vehicle_state())
        if self.host.active == 'vehicle' and now-getattr(self, 'vehicle_dashboard_sent', 0) >= .25:
            from .ui.theme_menu import resolved_colors

            self.vehicle_dashboard_sent = now
            theme = self.layout_theme
            layout = theme.layouts.get('vehicle', 'menu')
            color = self.prefs.data['tile_color']
            oem_color = color if theme.id == 'oem' else None
            colors = resolved_colors(theme, layout, color) if theme.colors else {}
            snapshot, revision, reports = self.protocols.vehicle_plugin_snapshot(now)
            from .protocol.vehicle_can import VEHICLE_REFRESH_INTERVAL
            snapshot['refreshing'] = now - self.vehicle_refresh_at < VEHICLE_REFRESH_INTERVAL
            self.host.vehicle_dashboard(snapshot, revision, reports, colors,
                                        layout, self.prefs.data['vehicle_hidden'], oem_color=oem_color)
        if self.host.active=='obd' and time.monotonic()-getattr(self,'vehicle_gauge_sent',0)>=1/30:
            self.vehicle_gauge_sent=time.monotonic()
            self.host.vehicle_gauges(self.protocols.gauge_snapshot())
        if time.monotonic()-getattr(self,'projection_checked',0)>1:
            self.projection_checked=time.monotonic()
            if (self.prefs.safety_notice_accepted and self.prefs.data['setup_complete']
                    and not self.pending_default and self.mode not in ('onboarding','shutdown_pending')):
                from .projection import carplay_adapter_present, direct_android_devices
                devices = direct_android_devices()
                if devices:
                    self.projection_usb_last_seen = time.monotonic()
                previous = getattr(self, 'projection_usb_devices', set())
                self.projection_usb_devices = devices
                active_session = any(getattr(worker, 'video_available', False)
                    or getattr(worker, 'metrics', {}).get('phone_connected') is True
                    for ident, worker in self.host.workers.items() if ident in PROJECTIONS)
                native = self.manifests.get('android-auto')
                dongle = self.manifests.get('carplay')
                try:
                    if (devices-previous and native and self.prefs.enabled(native)
                            and not active_session and not self.host.projection_request
                            and 'android-auto' not in self.host.workers):
                        self.event(state='projection_usb_fallback', reason='direct_android_usb_arrival',
                                   monotonic_ms=round(time.monotonic()*1000))
                        self.projection_auto_native = True
                        self.projection_auto_native_deadline = time.monotonic()+30
                        foreground = (self.mode == 'plugin' and self.host.active in PROJECTIONS or
                                      self.mode == 'phone_projection' and not self.projection_devices_open)
                        self.host.request_projection('android-auto', foreground)
                        if self.host.active == 'android-auto':
                            self.mode = 'plugin'
                            self.has_frame = False
                            self.last_status = None
                    elif (getattr(self, 'projection_auto_native', False) and not active_session
                          and ((not devices and time.monotonic()-getattr(self, 'projection_usb_last_seen', 0) > 8)
                               or time.monotonic() > self.projection_auto_native_deadline)):
                        foreground = self.host.active == 'android-auto'
                        self.host.stop('android-auto')
                        self.projection_auto_native = False
                        self.event(state='projection_usb_fallback_ended', reason='no_session',
                                   monotonic_ms=round(time.monotonic()*1000))
                        if foreground:
                            self.projection_page()
                    elif dongle and self.prefs.enabled(dongle) and (self.host.branding.pending or carplay_adapter_present()):
                        self.host.ensure_background_carplay()
                except (OSError, ValueError) as exc:
                    self.event(state='projection_background_failed', error=str(exc))
        now = time.monotonic()
        if self.mode in ('debug_inputs','debug_audio','debug_volume') and now-self.debug_redraw >= .05:
            self.debug_redraw = now
            self.draw()
        if self.mode == 'diagnostic_export':
            _, revision = self.diagnostic_exporter.snapshot()
            if revision != self.diagnostic_export_revision:self.draw()
        if self.mode == 'diagnostics':
            _, revision, _ = self.diagnostics.snapshot()
            if revision != self.diagnostic_revision:self.draw()
        if self.mode == 'protocol_tests' and now-self.protocol_redraw>.25:
            self.protocol_redraw=now
            self.draw()
        parking_visible = self.mode == 'parking_status' or (
            self.parked_screen_locked and self.parked_overlay_at is None
        )
        if parking_visible and now - self.parking_redraw >= .5:
            self.parking_redraw = now
            self.draw()
        if self.picture_dirty and now-self.picture_saved > .1:
            self.save_picture()
        elif not self.picture_dirty and self.picture_drag is None and now-self.picture_checked > .2:
            self.picture_checked = now
            if self.picture.refresh():
                self.picture_values = dict(self.picture.values)
                self.apply_picture()
                if self.mode != 'plugin':self.draw()
        if (self.mode != 'parking_status' and self.pending_default
                and self.prefs.safety_notice_accepted and self.prefs.data['setup_complete']):
            self.pending_default = False
            plugin_id = self.prefs.data["default_plugin"]
            if plugin_id != 'obd' and plugin_id in self.manifests and self.prefs.enabled(
                self.manifests[plugin_id]
            ):
                self.open_plugin(plugin_id, projection_engine=plugin_id in PROJECTIONS)
        self.auto_launch_projection()
        if self.mode != "plugin":
            return
        worker=self.host.workers.get(self.host.active)
        projection_cleared=(self.host.active in ('carplay','android-auto') and self.has_frame
                            and worker is not None and not worker.video_available)
        if projection_cleared:self.has_frame=False
        try:
            frame = self.host.frame()
        except (OSError, ValueError, RuntimeError) as exc:
            plugin_id = self.host.active
            if plugin_id:
                self.host.failed(plugin_id, exc)
            return
        if frame is not None:
            manifest = self.manifests.get(self.host.active)
            self.has_frame = True
            if manifest and not manifest.bundled and 'camera' in manifest.permissions:
                self.camera_frame = frame
                self.draw_camera()
            else:
                if manifest and manifest.revision:
                    from .ui.plugin_overlay import overlay
                    frame = overlay(frame, self.fb.w, self.fb.h)
                self.fb.blit(frame)
            self.last_frame_at = time.monotonic()
        else:
            status = self.host.status()
            if status != self.last_status or projection_cleared:
                self.last_status = status
                # A disconnect/error replaces stale CarPlay pixels with a waiting page.
                worker = self.host.workers.get(self.host.active)
                if worker is not None and not worker.video_available:
                    self.has_frame = False
                    self.draw()

    def close(self):
        self.inputs.close()
        self.tone_test.stop()
        self.diagnostics.stop()
        self.host.close()
        if getattr(self, 'vgate_obd', None):
            self.vgate_obd.close()
        self.protocols.close()
        if hasattr(self.audio.playback,'close'):self.audio.playback.close()
        self.fb.close()
