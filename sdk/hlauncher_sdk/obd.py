"""Read-only composite snapshots for HondaLink, Vgate and optional generic BLE OBD."""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import time

KEYS = ('rpm', 'coolant', 'pedal_percent', 'intake', 'baro_native', 'vtec')
GAUGE_FIELDS = ('rpm', 'coolant_c', 'pedal_percent', 'intake_c', 'baro_native', 'vtec')
VGATE_FIELDS = ('current_a', 'voltage_v', 'power_kw', 'cvt_c')
VGATE_ENGINE_FIELDS = ('oil_temp_c', 'vtec_pressure_switch', 'vtec_solenoid_command', 'throttle_percent')
ACCEL_FIELDS = ('accel_x_g', 'accel_y_g')
AGE_LIMITS = {'speed_kph': 2, 'throttle_percent': 3, **dict.fromkeys(ACCEL_FIELDS, 1.5)}
VGATE_HOLD_SECONDS = 5
UNITS = {
    'rpm': 'rpm', 'coolant_c': '°C', 'pedal_percent': '%', 'intake_c': '°C',
    'baro_native': 'native', 'vtec': 'boolean', 'speed_kph': 'km/h',
    'current_a': 'A', 'voltage_v': 'V', 'power_kw': 'kW', 'cvt_c': '°C', 'soc_percent': '%',
    'throttle_percent': '%',
    **dict.fromkeys(ACCEL_FIELDS, 'g'),
    'oil_temp_c': '°C', 'vtec_pressure_switch': 'boolean', 'vtec_solenoid_command': 'boolean',
}


@dataclass(frozen=True)
class Reading:
    value: int | float | bool
    unit: str
    source: str
    monotonic: float
    age_seconds: float
    max_age_seconds: float
    interval_seconds: float | None = None


@dataclass(frozen=True)
class CompositeSnapshot:
    """A point-in-time map of fresh fields. Missing fields are absent from readings."""

    monotonic: float
    readings: dict[str, Reading]
    _gauges_connected: bool

    @property
    def connected(self) -> bool:
        """Whether a gauge source is connected or fresh readings are available."""
        return self._gauges_connected or bool(self.readings)

    def gauge_values(self) -> list[int | float | bool | None]:
        """Values in the original six-dial order and units."""
        values = []
        for field in GAUGE_FIELDS:
            row = self.readings.get(field)
            if row is None:
                values.append(None)
            elif field in ('coolant_c', 'intake_c'):
                values.append(row.value * 9 / 5 + 32)
            else:
                values.append(row.value)
        return values

    def legacy_gauges(self) -> dict:
        rows = [self.readings.get(key) for key in GAUGE_FIELDS]
        sources = [row.source if row else '' for row in rows]
        names = ' + '.join(sorted(set(filter(None, sources))))
        return dict(connected=self._gauges_connected, values=self.gauge_values(), sources=sources,
                    ages=[row.age_seconds if row else None for row in rows],
                    intervals=[row.interval_seconds if row else None for row in rows],
                    message=f'{names} · live readings' if names else 'Waiting for HondaLink or a BLE OBD adapter')


def finite(value: object) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _read_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text())
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _vgate_state() -> dict:
    return _read_state(Path(os.environ.get('HLAUNCHER_RUNTIME_DIR', '/run/hlauncher')) / 'obd-vgate.json')


def _age(now, sampled, limit) -> float | None:
    if not finite(sampled):
        return None
    age = now - sampled
    return age if 0 <= age < limit else None


def _samples(state, now, source, fields, *, hold=5) -> dict[str, Reading]:
    rows = state.get('readings')
    if not isinstance(rows, dict):
        return {}
    samples = {}
    for name, field in fields:
        row = rows.get(name)
        if not isinstance(row, dict):
            continue
        value, sampled = row.get('value'), row.get('monotonic')
        max_age = AGE_LIMITS.get(field, hold)
        age = _age(now, sampled, max_age)
        if age is None:
            continue
        if field == 'vtec':
            if type(value) is not bool and not (finite(value) and value in (0, 1)):
                continue
            value = bool(value)
        elif UNITS[field] == 'boolean':
            if type(value) is not bool:
                continue
        elif not finite(value):
            continue
        if field == 'speed_kph' and not 0 <= value <= 400:
            continue
        if field in ('soc_percent', 'throttle_percent') and not 0 <= value <= 100:
            continue
        if name in ('coolant', 'intake'):
            value = (value - 32) * 5 / 9
        interval = row.get('interval_seconds') if source == 'HondaLink' else None
        samples[field] = Reading(value, UNITS[field], source, sampled, age, max_age,
                                 interval if finite(interval) and interval > 0 else None)
    return samples


def _vgate_samples(state, now) -> dict[str, Reading]:
    # The reader publishes power only for a validated same-reply current/voltage
    # pair. It ages independently, including through later current-only replies.
    fields = (*VGATE_FIELDS, *VGATE_ENGINE_FIELDS, 'soc_percent')
    return _samples(state, now, 'Vgate', zip(fields, fields), hold=VGATE_HOLD_SECONDS)


def composite_snapshot(path=None, now=None, *, vehicle=None, allow_ble=True,
                       include_vgate=True) -> CompositeSnapshot:
    """Collect source samples once, preferring HondaLink over BLE per shared field.

    ``path`` points to the optional generic BLE status file. ``vehicle`` is the
    latest HondaLink/CarHome IPC packet. Vgate contributes its own held readings.
    """
    ble = {}
    if allow_ble:
        status = Path(path) if path else Path(os.environ.get('HLAUNCHER_STATE_DIR', '/var/lib/hlauncher')) / 'obd/status.json'
        ble = _read_state(status)
    vgate = _vgate_state() if include_vgate else {}
    now = time.monotonic() if now is None else now
    vehicle = vehicle if isinstance(vehicle, dict) else {}
    ble_connected = ble.get('state') == 'connected' and _age(now, ble.get('monotonic'), 4) is not None
    radio_connected = vehicle.get('connected') is True and _age(now, vehicle.get('monotonic'), 1) is not None
    readings = _vgate_samples(vgate, now)
    if ble_connected:
        readings.update(_samples(ble, now, 'BLE OBD', zip(KEYS, GAUGE_FIELDS)))
    if radio_connected:
        fields = (*GAUGE_FIELDS, 'speed_kph', *ACCEL_FIELDS)
        readings.update(_samples(vehicle, now, 'HondaLink', zip(fields, fields)))
        x, y = (readings.get(key) for key in ACCEL_FIELDS)
        if x is None or y is None or x.monotonic != y.monotonic:
            for key in ACCEL_FIELDS:
                readings.pop(key, None)
    return CompositeSnapshot(now, readings, radio_connected or ble_connected)


def snapshot(path=None, now=None, *, vehicle=None, allow_ble=True, include_vgate=False):
    """Compatibility view with the original lists and optional Hybrid dict."""
    data = composite_snapshot(path, now, vehicle=vehicle, allow_ble=allow_ble, include_vgate=include_vgate)
    result = data.legacy_gauges()
    if include_vgate:
        result['hybrid'] = {key: data.readings[key].value for key in VGATE_FIELDS if key in data.readings}
    return result


def vgate_readings(now):
    return vgate_values(_vgate_state(), now)


def vgate_values(state, now):
    """Show the last successful sample through short gaps or reconnects."""
    if not isinstance(state, dict):
        return {}
    return {key: row.value for key, row in _vgate_samples(state, now).items() if key in VGATE_FIELDS}
