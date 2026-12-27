"""Google Flights `tfs` protobuf deep-link builder.

Supports:
- Proper multi-byte varint encoding (fixes RomeWatch's single-byte overflow limitation)
- Round-trip (1), One-way (2), Multi-city / Open-jaw / Ex-Hub 4-leg (3)
- Cabin classes: economy (1), premium_economy (2), business (3), first (4)
- Optional nonstop / max-stops filter per leg
- Airport codes (3-letter IATA) and Freebase area MIDs (e.g. /m/02j9z for Europe)
"""

from __future__ import annotations

import base64
from typing import Optional, Sequence, Tuple


CABIN_TO_TFS_ENUM = {
    "economy": 1,
    "premium_economy": 2,
    "business": 3,
    "first": 4,
}


def _encode_varint(value: int) -> bytes:
    if value < 0:
        raise ValueError(f"Protobuf varint must be non-negative, got {value}")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _encode_field(field_number: int, value: int | str | bytes) -> bytes:
    if isinstance(value, str):
        value = value.encode("utf-8")
    if isinstance(value, bytes):
        tag = _encode_varint((field_number << 3) | 2)
        return tag + _encode_varint(len(value)) + value
    tag = _encode_varint((field_number << 3) | 0)
    return tag + _encode_varint(int(value))


def _encode_place(code: str) -> bytes:
    code = code.strip()
    if code.startswith("/m/") or code.startswith("/g/"):
        # Freebase MID (region/city)
        return _encode_field(1, 2) + _encode_field(2, code)
    # Standard 3-letter IATA airport code
    return _encode_field(1, 1) + _encode_field(2, code.upper())


def build_google_flights_url(
    segments: Sequence[Tuple[str, str, str]],
    *,
    cabin: str = "economy",
    trip_type: Optional[int] = None,
    direct_only: bool = False,
    adults: int = 1,
    currency: str = "TWD",
    hl: str = "zh-TW",
    gl: str = "tw",
) -> str:
    """Build a Google Flights deep link with encoded `tfs` protobuf payload.

    Args:
        segments: Sequence of (depart_date_iso, origin_iata, dest_iata) tuples.
        cabin: 'economy' | 'premium_economy' | 'business' | 'first'.
        trip_type: 1=round-trip, 2=one-way, 3=multi-city. Auto-inferred if None.
        direct_only: If True, adds nonstop filter (stops=0) to each leg.
        adults: Number of adult passengers (default 1).
        currency: Currency code (default 'TWD').
        hl: Interface language (default 'zh-TW').
        gl: Country code (default 'tw').
    """
    if not segments:
        raise ValueError("segments must contain at least one (date, origin, dest) tuple")

    if trip_type is None:
        if len(segments) == 1:
            trip_type = 2
        elif (
            len(segments) == 2
            and segments[0][1].upper() == segments[1][2].upper()
            and segments[0][2].upper() == segments[1][1].upper()
        ):
            trip_type = 1
        else:
            trip_type = 3

    cabin_enum = CABIN_TO_TFS_ENUM.get(cabin.lower(), 1)

    raw = _encode_field(1, 28) + _encode_field(2, 2)
    for depart_date, origin, dest in segments:
        leg = _encode_field(2, str(depart_date))
        if direct_only:
            leg += _encode_field(5, 0)
        leg += _encode_field(13, _encode_place(origin))
        leg += _encode_field(14, _encode_place(dest))
        raw += _encode_field(3, leg)

    for _ in range(max(1, int(adults))):
        raw += _encode_field(8, 1)

    raw += _encode_field(9, cabin_enum)
    raw += _encode_field(19, int(trip_type))

    tfs = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"https://www.google.com/travel/flights/search?hl={hl}&gl={gl}&curr={currency}&tfs={tfs}"


def build_round_trip_url(
    origin: str,
    destination: str,
    depart_date: str,
    return_date: str,
    *,
    cabin: str = "economy",
    direct_only: bool = False,
    currency: str = "TWD",
) -> str:
    return build_google_flights_url(
        [(depart_date, origin, destination), (return_date, destination, origin)],
        cabin=cabin,
        trip_type=1,
        direct_only=direct_only,
        currency=currency,
    )


def build_one_way_url(
    origin: str,
    destination: str,
    depart_date: str,
    *,
    cabin: str = "economy",
    direct_only: bool = False,
    currency: str = "TWD",
) -> str:
    return build_google_flights_url(
        [(depart_date, origin, destination)],
        cabin=cabin,
        trip_type=2,
        direct_only=direct_only,
        currency=currency,
    )


def build_open_jaw_url(
    origin: str,
    dest_out: str,
    origin_back: str,
    dest_back: str,
    depart_date: str,
    return_date: str,
    *,
    cabin: str = "economy",
    currency: str = "TWD",
) -> str:
    return build_google_flights_url(
        [(depart_date, origin, dest_out), (return_date, origin_back, dest_back)],
        cabin=cabin,
        trip_type=3,
        currency=currency,
    )


def build_ex_hub_4leg_url(
    hub: str,
    destination: str,
    leg1_date: str,
    leg2_date: str,
    leg3_date: str,
    leg4_date: str,
    *,
    cabin: str = "economy",
    currency: str = "TWD",
) -> str:
    """Build a 4-leg Ex-Hub Taipei stopover deep link:
    HUB->TPE (leg1), TPE->DEST (leg2), DEST->TPE (leg3), TPE->HUB (leg4).
    """
    return build_google_flights_url(
        [
            (leg1_date, hub, "TPE"),
            (leg2_date, "TPE", destination),
            (leg3_date, destination, "TPE"),
            (leg4_date, "TPE", hub),
        ],
        cabin=cabin,
        trip_type=3,
        currency=currency,
    )
