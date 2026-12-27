"""Tests for Google Flights `tfs` protobuf deep-link builder."""

import base64
import pytest

from flight_concierge.tfs import (
    _encode_varint,
    build_ex_hub_4leg_url,
    build_google_flights_url,
    build_one_way_url,
    build_open_jaw_url,
    build_round_trip_url,
)


def _decode_tfs(url: str) -> bytes:
    assert "https://www.google.com/travel/flights/search?" in url
    tfs = url.split("tfs=", 1)[1].split("&", 1)[0]
    padded = tfs + "=" * ((4 - len(tfs) % 4) % 4)
    return base64.urlsafe_b64decode(padded)


def test_varint_handles_multi_byte_values():
    assert _encode_varint(0) == b"\x00"
    assert _encode_varint(127) == b"\x7f"
    assert _encode_varint(128) == b"\x80\x01"
    assert _encode_varint(152) == b"\x98\x01"
    assert _encode_varint(300) == b"\xac\x02"
    with pytest.raises(ValueError):
        _encode_varint(-1)


def test_round_trip_and_cabin_classes():
    url_econ = build_round_trip_url("TPE", "FCO", "2027-04-10", "2027-04-22", cabin="economy")
    url_pe = build_round_trip_url("TPE", "FCO", "2027-04-10", "2027-04-22", cabin="premium_economy")
    url_biz = build_round_trip_url("TPE", "FCO", "2027-04-10", "2027-04-22", cabin="business")
    url_first = build_round_trip_url("TPE", "FCO", "2027-04-10", "2027-04-22", cabin="first")

    b_econ = _decode_tfs(url_econ)
    b_pe = _decode_tfs(url_pe)
    b_biz = _decode_tfs(url_biz)
    b_first = _decode_tfs(url_first)

    assert b"TPE" in b_econ and b"FCO" in b_econ and b"2027-04-10" in b_econ
    # Field 9 (tag = 0x48 = 72) encodes cabin enum 1,2,3,4
    assert b"\x48\x01" in b_econ
    assert b"\x48\x02" in b_pe
    assert b"\x48\x03" in b_biz
    assert b"\x48\x04" in b_first
    # Field 19 (tag = 0x98 0x01) trip_type = 1 (round-trip)
    assert b"\x98\x01\x01" in b_econ


def test_one_way_open_jaw_and_exhub_4leg_urls():
    ow = _decode_tfs(build_one_way_url("TPE", "HKG", "2027-03-10", direct_only=True))
    assert b"\x98\x01\x02" in ow  # one-way
    assert b"\x28\x00" in ow  # field 5 = 0 nonstop

    oj = _decode_tfs(build_open_jaw_url("TPE", "MXP", "FCO", "TPE", "2027-05-01", "2027-05-14"))
    assert b"\x98\x01\x03" in oj  # multi-city
    assert b"MXP" in oj and b"FCO" in oj

    four_leg = _decode_tfs(
        build_ex_hub_4leg_url(
            "HKG", "MXP", "2027-06-01", "2027-06-03", "2027-06-15", "2027-07-10", cabin="business"
        )
    )
    assert b"\x98\x01\x03" in four_leg
    assert b"\x48\x03" in four_leg  # business
    assert b"HKG" in four_leg and b"MXP" in four_leg and b"2027-07-10" in four_leg


def test_empty_segments_raises():
    with pytest.raises(ValueError):
        build_google_flights_url([])
