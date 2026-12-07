"""Decode the iBus broadcasts that are worth graphing.

Everything else is kept as a raw frame and is not turned into a signal.
Formulas follow published reconstructions, checked against captured frames:

- Speed and RPM: byte * 2 km/h and byte * 100 rpm. Speed 0xFF is invalid.
- Temperature: signed Celsius. Coolant 0x7F is an escape for values above 126.
  A Rover 75 / MG ZT capture of the same IKE family,
  ``80 06 BF 19 02 63 00 41``, is outside 2 C and coolant 99 C.
- Odometer: first three payload bytes, little-endian kilometres.
- Ignition: bit 0 accessory, bit 1 run, bit 2 starter. The stored value is the
  highest active position: 0 off, 1 accessory, 2 run, 3 start.
- Fuel: extended sensors broadcast, byte 7, 0 empty through 255 full. Litres
  are that fraction of ``tank_litres``. Clusters from before about 2000 omit
  the byte, and those frames stay raw.
- MK4 navigation telematics coordinates (command 0xA2 from nav 0x7F): BCD
  latitude, longitude, and altitude. Frames without a GPS fix are ignored.
"""

from __future__ import annotations

from dataclasses import dataclass

from mybolide.parser import Frame

IKE = 0x80
NAV = 0x7F
TELEMATICS_COORDINATES = 0xA2


@dataclass(frozen=True, slots=True)
class Signal:
    name: str
    value: float


@dataclass(frozen=True, slots=True)
class LinearField:
    command: int
    name: str
    index: int
    scale: float
    bias: float = 0.0
    invalid: int | None = None


LINEAR_FIELDS: tuple[LinearField, ...] = (
    LinearField(0x18, "speed_kmh", 0, 2.0, invalid=0xFF),
    LinearField(0x18, "rpm", 1, 100.0),
)


def decode_frame(frame: Frame, *, tank_litres: float = 63.0) -> list[Signal]:
    if frame.command is None:
        return []
    if frame.source == NAV and frame.command == TELEMATICS_COORDINATES:
        return _telematics_coordinates(frame.payload)
    if frame.source != IKE:
        return []
    signals: list[Signal] = []
    payload = frame.payload
    for field in LINEAR_FIELDS:
        if frame.command != field.command or field.index >= len(payload):
            continue
        raw = payload[field.index]
        if field.invalid is not None and raw == field.invalid:
            continue
        signals.append(Signal(field.name, raw * field.scale + field.bias))
    if frame.command == 0x19:
        signals.extend(_temperature(payload))
    elif frame.command == 0x17:
        signals.extend(_odometer(payload))
    elif frame.command == 0x11:
        signals.extend(_ignition(payload))
    elif frame.command == 0x13:
        signals.extend(_fuel(payload, tank_litres))
    return signals


def _telematics_coordinates(payload: bytes) -> list[Signal]:
    """MK4 Telematics Coordinates. Wilhelm TEL/0xA2."""
    if len(payload) < 13:
        return []
    if payload[0] != 0x01:
        # No fix: coordinates may be stale zeros. Keep the raw frame only.
        return []
    latitude = _bcd_coordinate(payload[1:6])
    longitude = _bcd_coordinate(payload[6:11])
    altitude = _bcd_int(payload[11:13])
    if latitude is None or longitude is None or altitude is None:
        return []
    return [
        Signal("lat_deg", latitude),
        Signal("lon_deg", longitude),
        Signal("altitude_m", float(altitude)),
    ]


def _bcd_coordinate(data: bytes) -> float | None:
    """Five bytes: degrees (2), minutes, seconds, tenths+hemisphere."""
    if len(data) != 5:
        return None
    degrees = _bcd_int(data[0:2])
    minutes = _bcd_int(data[2:3])
    seconds = _bcd_int(data[3:4])
    if degrees is None or minutes is None or seconds is None:
        return None
    tenths = (data[4] >> 4) & 0x0F
    hemisphere = data[4] & 0x0F
    if tenths > 9 or hemisphere not in (0, 1):
        return None
    if minutes > 59 or seconds > 59:
        return None
    decimal = degrees + minutes / 60.0 + (seconds + tenths / 10.0) / 3600.0
    if hemisphere == 1:
        decimal = -decimal
    return decimal


def _bcd_int(data: bytes) -> int | None:
    value = 0
    for byte in data:
        high = (byte >> 4) & 0x0F
        low = byte & 0x0F
        if high > 9 or low > 9:
            return None
        value = value * 100 + high * 10 + low
    return value


def _temperature(payload: bytes) -> list[Signal]:
    if len(payload) < 2:
        return []
    ambient = _signed(payload[0])
    coolant_byte = payload[1]
    extension = payload[2] if len(payload) > 2 else 0
    if coolant_byte == 0x7F:
        if extension & 0x80:
            coolant = 0xFF
        else:
            coolant = 0x7F + extension
    else:
        coolant = _signed(coolant_byte)
    return [
        Signal("ambient_c", float(ambient)),
        Signal("coolant_c", float(coolant)),
    ]


def _fuel(payload: bytes, tank_litres: float) -> list[Signal]:
    if len(payload) < 7:
        return []
    litres = payload[6] * tank_litres / 255.0
    return [Signal("fuel_l", litres)]


def _odometer(payload: bytes) -> list[Signal]:
    if len(payload) < 3:
        return []
    kilometres = payload[0] | (payload[1] << 8) | (payload[2] << 16)
    return [Signal("odometer_km", float(kilometres))]


def _ignition(payload: bytes) -> list[Signal]:
    if not payload:
        return []
    status = payload[0]
    if status & 0x04:
        level = 3
    elif status & 0x02:
        level = 2
    elif status & 0x01:
        level = 1
    else:
        level = 0
    return [Signal("ignition", float(level))]


def _signed(value: int) -> int:
    return value - 256 if value > 127 else value
