"""Simulated libdrm properties; no DRM devices or display threads are opened."""

import ctypes as C
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from hlauncher.drm import Connector, KMSDisplay
from hlauncher.hdmi_calibration import Property, broadcast_rgb, output_status
from hlauncher.launcher import Launcher


class Enum(C.Structure):
    _fields_ = [('value', C.c_uint64), ('name', C.c_char * 32)]


class SimulatedDRM:
    def __init__(self, name, enums, current=0):
        self.enums = (Enum * len(enums))(*(Enum(value, label) for label, value in enums))
        self.property = Property(id=7, name=name, count_enums=len(enums),
                                 enums=C.cast(self.enums, C.c_void_p))
        self.ids = (C.c_uint32 * 1)(7)
        self.values = (C.c_uint64 * 1)(current)
        self.connector = Connector(count_props=1, props=self.ids, prop_values=self.values)
        self.lib = SimpleNamespace(
            drmModeGetConnector=Mock(return_value=C.pointer(self.connector)),
            drmModeFreeConnector=Mock(),
            drmModeGetProperty=Mock(return_value=C.pointer(self.property)),
            drmModeFreeProperty=Mock(),
            drmSetClientCap=Mock(return_value=0),
            drmModeAtomicAlloc=Mock(return_value=123),
            drmModeAtomicAddProperty=Mock(side_effect=self.stage),
            drmModeAtomicCommit=Mock(side_effect=self.write),
            drmModeAtomicFree=Mock(),
        )
        self.kms = SimpleNamespace(lib=self.lib, fd=3, connector=C.c_uint32(42),
                                   io_lock=threading.RLock())
        self.staged = None

    def stage(self, request, connector, prop, value):
        self.staged = value
        return 0

    def write(self, fd, request, flags, user):
        self.values[0] = self.staged
        return 0


PROPERTIES = [
    (b'Broadcast RGB', [(b'Automatic', 0), (b'Full', 1), (b'Limited 16:235', 2)], (0, 1, 2)),
    (b'quant_range', [(b'default', 0), (b'limit', 1), (b'full', 2)], (0, 2, 1)),
]


class HDMIRange(unittest.TestCase):
    def test_both_mappings_read_write_and_restore_semantic_values(self):
        for name, enums, native_values in PROPERTIES:
            for semantic, native in enumerate(native_values):
                with self.subTest(property=name, range=semantic):
                    drm = SimulatedDRM(name, enums, native)
                    self.assertEqual(broadcast_rgb(drm.kms), semantic)
                    self.assertEqual(broadcast_rgb(drm.kms, 1), 1)
                    drm.lib.drmModeAtomicAddProperty.assert_called_once_with(123, 42, 7, native_values[1])
                    drm.lib.drmModeAtomicCommit.assert_called_once_with(3, 123, 0x400, None)
                    self.assertEqual(broadcast_rgb(drm.kms), 1)
                    broadcast_rgb(drm.kms, semantic)
                    self.assertEqual(drm.values[0], native)
                    self.assertEqual(drm.lib.drmModeFreeProperty.call_count, 6)
                    self.assertEqual(drm.lib.drmModeFreeConnector.call_count, 6)

    def test_enum_metadata_determines_values_instead_of_enum_order(self):
        drm = SimulatedDRM(b'quant_range', [(b'full', 12), (b'default', 10), (b'limit', 11)], 11)
        self.assertEqual(broadcast_rgb(drm.kms, 1), 1)
        self.assertEqual(drm.values[0], 12)
        self.assertEqual(broadcast_rgb(drm.kms), 1)

    def test_unsupported_properties_or_values_do_not_write_and_release_resources(self):
        for name, enums, current in [
            (b'other', PROPERTIES[0][1], 0),
            (b'quant_range', [], 0),
            (b'quant_range', [(b'default', 0), (b'full', 2)], 0),
            (b'quant_range', PROPERTIES[1][1], 99),
            (b'quant_range', [(b'default', 0), (b'full', 1), (b'limit', 1)], 0),
        ]:
            with self.subTest(property=name, enums=enums, current=current):
                drm = SimulatedDRM(name, enums, current)
                with self.assertRaises(RuntimeError):
                    broadcast_rgb(drm.kms, 2)
                drm.lib.drmModeAtomicAlloc.assert_not_called()
                drm.lib.drmModeFreeProperty.assert_called_once()
                drm.lib.drmModeFreeConnector.assert_called_once()
                with patch('hlauncher.hdmi_calibration.native_color_status', return_value=dict(available=False)):
                    self.assertEqual(output_status(drm.kms)['range'], 'Unavailable')

    def test_invalid_request_and_failed_write_release_resources(self):
        drm = SimulatedDRM(*PROPERTIES[1][:2])
        for value in (3, True, '1'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                broadcast_rgb(drm.kms, value)
        drm.lib.drmModeGetConnector.assert_not_called()
        drm.lib.drmModeAtomicCommit.side_effect = None
        drm.lib.drmModeAtomicCommit.return_value = -1
        with self.assertRaises(OSError):
            broadcast_rgb(drm.kms, 2)
        drm.lib.drmModeFreeProperty.assert_called_once()
        drm.lib.drmModeFreeConnector.assert_called_once()
        drm.lib.drmModeAtomicFree.assert_called_once_with(123)

    def test_failed_or_missing_native_readback_is_not_success(self):
        for name, enums, values in PROPERTIES:
            for reported in (values[2], 99):
                with self.subTest(property=name, readback=reported):
                    drm = SimulatedDRM(name, enums, values[2])
                    def write(*args):
                        drm.values[0] = reported
                        return 0
                    drm.lib.drmModeAtomicCommit.side_effect = write
                    with self.assertRaisesRegex(RuntimeError, 'readback'):
                        broadcast_rgb(drm.kms, 1)
                    self.assertEqual(drm.values[0], reported)
                    drm.lib.drmModeAtomicFree.assert_called_once_with(123)
                    self.assertEqual(drm.lib.drmModeFreeConnector.call_count, 2)

    def test_diagnostics_use_the_same_semantic_range_mapping(self):
        for name, enums, values in PROPERTIES:
            for semantic, native in enumerate(values):
                with self.subTest(property=name, range=semantic):
                    drm = SimulatedDRM(name, enums, native)
                    with patch('hlauncher.hdmi_calibration.native_color_status', return_value=dict(available=False)):
                        status = output_status(drm.kms)
                    self.assertEqual(status['range'], ['Automatic', 'Full', 'Limited'][semantic])
                    self.assertEqual(status['connector'], 42)
                    drm.lib.drmModeAtomicAlloc.assert_not_called()

    def test_range_change_holds_scanout_lock_through_write_and_readback(self):
        drm = SimulatedDRM(*PROPERTIES[1][:2])
        lock = Mock()
        lock.__enter__ = Mock()
        lock.__exit__ = Mock(return_value=False)
        drm.kms.io_lock = lock
        def assert_locked(*args):
            lock.__enter__.assert_called_once()
            lock.__exit__.assert_not_called()
        drm.lib.drmModeGetConnector.side_effect = lambda *args: (assert_locked(), C.pointer(drm.connector))[1]
        original_write = drm.write
        def write(*args):
            assert_locked()
            return original_write(*args)
        drm.lib.drmModeAtomicCommit.side_effect = write
        self.assertEqual(broadcast_rgb(drm.kms, 1), 1)
        lock.__exit__.assert_called_once()

    def test_calibration_labels_readback_and_restoration_use_semantics(self):
        for name, enums, native_values in PROPERTIES:
            with self.subTest(property=name):
                drm = SimulatedDRM(name, enums, native_values[2])
                ui = SimpleNamespace(fb=SimpleNamespace(kms=drm.kms),
                                     host=SimpleNamespace(deactivate=Mock()),
                                     hdmi_range_original=None, draw=Mock(), event=Mock(),
                                     capture_hdmi_status=Mock())
                Launcher.hdmi_calibration(ui)
                self.assertEqual(ui.hdmi_range_original, 2)
                self.assertEqual(ui.hdmi_range_label, 'Limited')
                for semantic, label in enumerate(['Automatic', 'Full', 'Limited']):
                    Launcher.set_hdmi_range(ui, semantic)
                    self.assertEqual(ui.hdmi_range_label, label)
                    self.assertIn('Preview only', ui.banner)
                    self.assertEqual(drm.values[0], native_values[semantic])
                Launcher.set_hdmi_range(ui, 1)
                Launcher.restore_hdmi_range(ui)
                self.assertEqual(drm.values[0], native_values[2])
                self.assertIsNone(ui.hdmi_range_original)

    def test_startup_range_readback_and_unsupported_control_are_nonfatal(self):
        for name, enums, native_values in PROPERTIES + [(b'other', [], (0, 1, 2))]:
            with self.subTest(property=name):
                drm = SimulatedDRM(name, enums)
                events = Mock()
                def connect(display):
                    display.fd, display.connector, display.card = 3, C.c_uint32(42), '/dev/dri/simulated'
                with patch('hlauncher.drm.library', return_value=drm.lib), \
                     patch.object(KMSDisplay, 'connect', connect), \
                     patch.object(KMSDisplay, 'allocate', return_value={'fb': 1}), \
                     patch.object(KMSDisplay, 'set_crtc'), \
                     patch('hlauncher.drm.threading.Thread'), \
                     patch('hlauncher.hdmi_calibration.startup_range', return_value='limited'):
                    KMSDisplay(720, 480, events)
                states = [call.kwargs['state'] for call in events.call_args_list]
                self.assertIn('display_backend', states)
                if name == b'other':
                    self.assertIn('hdmi_rgb_range_failed', states)
                    drm.lib.drmModeAtomicAlloc.assert_not_called()
                    ui = SimpleNamespace(fb=SimpleNamespace(kms=drm.kms),
                                         host=SimpleNamespace(deactivate=Mock()),
                                         hdmi_range_original=None, draw=Mock(), event=Mock(),
                                         capture_hdmi_status=Mock())
                    Launcher.hdmi_calibration(ui)
                    self.assertIn('unavailable', ui.banner)
                    Launcher.set_hdmi_range(ui, 1)
                    self.assertIsNone(ui.hdmi_range_original)
                    Launcher.restore_hdmi_range(ui)
                else:
                    events.assert_any_call(state='hdmi_rgb_range', mode='limited', value=2)
                    self.assertEqual(drm.values[0], native_values[2])
