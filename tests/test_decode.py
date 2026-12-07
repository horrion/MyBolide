import pytest

from mybolide.decode import decode_frame

from tests.support import parse_one

# Wilhelm TEL/0xA2 example: fix, 37°51'21.4" S, 145°02'29.7" E, 46 m.
MK4_GPS = "7F14C8A201003751214101450229700046000002124F"


def _values(hex_text: str) -> dict[str, float]:
    return {signal.name: signal.value for signal in decode_frame(parse_one(hex_text))}


def test_fixture_signals():
    assert _values("8005BF1841197A") == {"speed_kmh": 130, "rpm": 2500}
    assert _values("8004BF110329") == {"ignition": 2}
    assert _values("8006BF1917370000") == {"ambient_c": 23, "coolant_c": 55}
    assert _values("800ABF17FA340C001F32CC01") == {"odometer_km": 799994}
    assert _values("8006BF1902630041") == {"ambient_c": 2, "coolant_c": 99}


def test_invalid_speed_is_omitted():
    assert _values("8005BF18FF19C4") == {"rpm": 2500}


def test_ignition_levels():
    assert _values("8004BF11002A")["ignition"] == 0
    assert _values("8004BF11012B")["ignition"] == 1
    assert _values("8004BF110329")["ignition"] == 2
    assert _values("8004BF11072D")["ignition"] == 3


def test_negative_temperatures():
    assert _values("8006BF190AE200C8") == {"ambient_c": 10, "coolant_c": -30}
    assert _values("8006BF19F63700E1") == {"ambient_c": -10, "coolant_c": 55}


def test_coolant_extension():
    assert _values("8006BF190A7F0550")["coolant_c"] == 132
    assert _values("8006BF190A7F80D5")["coolant_c"] == 255


def test_non_ike_frame_has_no_signals():
    assert decode_frame(parse_one("50046832111F")) == []


def test_mk4_telematics_coordinates():
    values = _values(MK4_GPS)
    assert values["lat_deg"] == pytest.approx(-(37 + 51 / 60 + 21.4 / 3600))
    assert values["lon_deg"] == pytest.approx(145 + 2 / 60 + 29.7 / 3600)
    assert values["altitude_m"] == 46.0


def test_mk4_coordinates_without_a_fix_are_ignored():
    # Same layout as the Wilhelm example, but GPS fix byte 00.
    assert _values("7F14C8A200003751214101450229700046000002124E") == {}


def test_mk4_coordinates_reject_bad_bcd():
    assert _values("7F14C8A20100375121A10145022970004600000212AF") == {}


def test_extended_sensors_frame_reports_fuel_in_litres():
    # 80 0A BF 13 00 00 00 00 00 00 47 61, fuel byte 0x47.
    values = {
        signal.name: signal.value
        for signal in decode_frame(parse_one("800ABF130000000000004761"), tank_litres=255)
    }
    assert values == {"fuel_l": 71.0}
    values = {
        signal.name: signal.value
        for signal in decode_frame(parse_one("800ABF130000000000004761"), tank_litres=63)
    }
    assert values["fuel_l"] == 71 * 63 / 255


def test_short_sensors_frame_has_no_fuel_reading():
    assert decode_frame(parse_one("8006BF1303000029")) == []
