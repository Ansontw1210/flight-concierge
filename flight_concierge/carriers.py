"""Carrier classification: Chinese mainland carrier/hub tagging, LCC detection, and 4-track routing.

CRITICAL REQUIREMENT:
- Chinese mainland carriers MUST be accepted (NEVER dropped) and MUST be clearly tagged!
- Taiwan's "China Airlines" (CI / 中華航空) MUST NOT be misclassified as a Chinese mainland carrier!
- Hong Kong (CX/HX/UO/HB) and Macau (NX) carriers are NOT Chinese mainland carriers.
"""

from __future__ import annotations

import re
from typing import List, Optional, Sequence, Set, Tuple

from .models import CarrierClassification


# Mainland Chinese airline IATA codes -> Traditional Chinese display name
CHINESE_MAINLAND_CARRIER_CODES = {
    "CA": "中國國際航空 (Air China)",
    "MU": "中國東方航空 (China Eastern)",
    "CZ": "中國南方航空 (China Southern)",
    "HU": "海南航空 (Hainan Airlines)",
    "3U": "四川航空 (Sichuan Airlines)",
    "MF": "廈門航空 (XiamenAir)",
    "ZH": "深圳航空 (Shenzhen Airlines)",
    "FM": "上海航空 (Shanghai Airlines)",
    "HO": "吉祥航空 (Juneyao Air)",
    "SC": "山東航空 (Shandong Airlines)",
    "GS": "天津航空 (Tianjin Airlines)",
    "JD": "首都航空 (Beijing Capital)",
    "KN": "中國聯合航空 (China United)",
    "EU": "成都航空 (Chengdu Airlines)",
    "GJ": "長龍航空 (Loong Air)",
    "PN": "西部航空 (West Air)",
    "TV": "西藏航空 (Tibet Airlines)",
    "8L": "祥鵬航空 (Lucky Air)",
    "KY": "昆明航空 (Kunming Airlines)",
    "NS": "河北航空 (Hebei Airlines)",
    "BK": "奧凱航空 (Okay Airways)",
    "G5": "華夏航空 (China Express)",
    "9C": "春秋航空 (Spring Airlines)",
    "AQ": "九元航空 (9 Air)",
    "UQ": "烏魯木齊航空 (Urumqi Air)",
    "JR": "幸福航空 (Joy Air)",
    "FU": "福州航空 (Fuzhou Airlines)",
    "GX": "北部灣航空 (GX Airlines)",
    "RY": "江西航空 (Jiangxi Air)",
    "Y8": "金鵬航空 (Suparna Airlines)",
    "DZ": "東海航空 (Donghai Airlines)",
    "QW": "青島航空 (Qingdao Airlines)",
    "LT": "龍江航空 (LongJiang Airlines)",
    "DR": "瑞麗航空 (Ruili Airlines)",
}

# Name patterns for Chinese mainland carriers (case-insensitive)
# Note: Carefully excludes "China Airlines" (Taiwan, CI)!
CHINESE_MAINLAND_NAME_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("air china", "CA"),
    ("中國國際航空", "CA"),
    ("國航", "CA"),
    ("china eastern", "MU"),
    ("中國東方航空", "MU"),
    ("東方航空", "MU"),
    ("東航", "MU"),
    ("china southern", "CZ"),
    ("中國南方航空", "CZ"),
    ("南方航空", "CZ"),
    ("南航", "CZ"),
    ("hainan airlines", "HU"),
    ("海南航空", "HU"),
    ("海航", "HU"),
    ("sichuan airlines", "3U"),
    ("四川航空", "3U"),
    ("川航", "3U"),
    ("xiamenair", "MF"),
    ("xiamen air", "MF"),
    ("xiamen airlines", "MF"),
    ("廈門航空", "MF"),
    ("廈航", "MF"),
    ("shenzhen airlines", "ZH"),
    ("深圳航空", "ZH"),
    ("深航", "ZH"),
    ("shanghai airlines", "FM"),
    ("上海航空", "FM"),
    ("上航", "FM"),
    ("juneyao", "HO"),
    ("吉祥航空", "HO"),
    ("shandong airlines", "SC"),
    ("山東航空", "SC"),
    ("tianjin airlines", "GS"),
    ("天津航空", "GS"),
    ("beijing capital airlines", "JD"),
    ("capital airlines", "JD"),
    ("首都航空", "JD"),
    ("spring airlines", "9C"),
    ("春秋航空", "9C"),
    ("china united", "KN"),
    ("中國聯合航空", "KN"),
    ("loong air", "GJ"),
    ("長龍航空", "GJ"),
    ("chengdu airlines", "EU"),
    ("成都航空", "EU"),
    ("lucky air", "8L"),
    ("祥鵬航空", "8L"),
    ("tibet airlines", "TV"),
    ("西藏航空", "TV"),
    ("west air", "PN"),
    ("西部航空", "PN"),
    ("9 air", "AQ"),
    ("九元航空", "AQ"),
)

# Explicit non-mainland Taiwan/HK/Macau carriers (guard against false positives)
NON_MAINLAND_GUARD_NAMES = (
    "china airlines",
    "中華航空",
    "華航",
    "mandarin airlines",
    "華信航空",
    "eva air",
    "長榮航空",
    "starlux",
    "星宇航空",
    "cathay pacific",
    "國泰航空",
    "hong kong airlines",
    "香港航空",
    "hk express",
    "香港快運",
    "greater bay airlines",
    "大灣區航空",
    "air macau",
    "澳門航空",
)

# Mainland China transit hub airports
MAINLAND_CHINA_AIRPORTS: Set[str] = {
    "PVG", "SHA", "PEK", "PKX", "CAN", "TFU", "CTU", "SZX", "XMN", "KMG",
    "XIY", "HGH", "NKG", "WUH", "CSX", "CKG", "TAO", "DLC", "HRB", "SHE",
    "FOC", "TSN", "NGB", "HAK", "SYX", "CGO", "TNA", "URC", "WNZ", "LHW",
    "TYN", "NNG", "KHN", "KWE", "HET", "INC", "CGQ", "SJW", "JJN", "ZUH",
}

# Low-Cost Carriers (LCC)
LCC_CARRIER_CODES = {
    "IT": "台灣虎航 (Tigerair Taiwan)",
    "MM": "樂桃航空 (Peach)",
    "TR": "酷航 (Scoot)",
    "AK": "亞洲航空 (AirAsia)",
    "D7": "亞航 X (AirAsia X)",
    "FD": "泰亞航 (Thai AirAsia)",
    "Z2": "菲亞航 (Philippines AirAsia)",
    "XJ": "泰亞航 X (Thai AirAsia X)",
    "UO": "香港快運 (HK Express)",
    "7C": "濟州航空 (Jeju Air)",
    "LJ": "真航空 (Jin Air)",
    "TW": "德威航空 (T'way Air)",
    "ZE": "易斯達航空 (Eastar Jet)",
    "RS": "首爾航空 (Air Seoul)",
    "BX": "釜山航空 (Air Busan)",
    "VJ": "越捷航空 (VietJet Air)",
    "5J": "宿霧太平洋 (Cebu Pacific)",
    "GK": "捷星日本 (Jetstar Japan)",
    "3K": "捷星亞洲 (Jetstar Asia)",
    "JQ": "捷星航空 (Jetstar)",
    "9C": "春秋航空 (Spring Airlines)",
    "SL": "泰獅航 (Thai Lion Air)",
    "DD": "皇雀航空 (Nok Air)",
    "ZG": "ZIPAIR",
    "RF": "可依航空 (Aero K)",
    "YP": "普萊米亞 (Air Premia)",
    "HB": "大灣區航空 (Greater Bay)",
    "FR": "Ryanair",
    "U2": "easyJet",
    "W6": "Wizz Air",
    "N0": "Norse Atlantic",
}

LCC_NAME_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("tigerair", "IT"),
    ("台灣虎航", "IT"),
    ("虎航", "IT"),
    ("peach", "MM"),
    ("樂桃", "MM"),
    ("scoot", "TR"),
    ("酷航", "TR"),
    ("airasia", "AK"),
    ("亞航", "AK"),
    ("亞洲航空", "AK"),
    ("hk express", "UO"),
    ("香港快運", "UO"),
    ("jeju air", "7C"),
    ("濟州航空", "7C"),
    ("jin air", "LJ"),
    ("真航空", "LJ"),
    ("t'way", "TW"),
    ("tway", "TW"),
    ("德威航空", "TW"),
    ("eastar", "ZE"),
    ("air seoul", "RS"),
    ("air busan", "BX"),
    ("釜山航空", "BX"),
    ("vietjet", "VJ"),
    ("越捷", "VJ"),
    ("cebu pacific", "5J"),
    ("宿霧太平洋", "5J"),
    ("jetstar", "GK"),
    ("捷星", "GK"),
    ("spring airlines", "9C"),
    ("春秋航空", "9C"),
    ("thai lion", "SL"),
    ("泰獅航", "SL"),
    ("nok air", "DD"),
    ("zipair", "ZG"),
    ("aero k", "RF"),
    ("greater bay", "HB"),
    ("大灣區航空", "HB"),
    ("ryanair", "FR"),
    ("easyjet", "U2"),
    ("wizz air", "W6"),
    ("norse atlantic", "N0"),
)

_FLIGHT_NUMBER_PREFIX_RE = re.compile(r"^\s*([A-Z0-9]{2})\s*\d+", re.IGNORECASE)


def extract_airline_code_from_flight_number(flight_number: str) -> Optional[str]:
    """Extract 2-char IATA carrier code from flight number like 'CA 186' or '3U8978'."""
    if not flight_number:
        return None
    m = _FLIGHT_NUMBER_PREFIX_RE.match(flight_number.strip())
    return m.group(1).upper() if m else None


def is_chinese_mainland_airline(name: str = "", code: str = "") -> Optional[str]:
    """Return canonical IATA code if airline is Chinese mainland, else None.

    Explicitly avoids misclassifying Taiwan's China Airlines (CI / 中華航空).
    Handles multi-carrier strings (e.g. 'EVA Air / Sichuan Airlines') safely.
    """
    code_u = (code or "").strip().upper()
    if code_u:
        if code_u in CHINESE_MAINLAND_CARRIER_CODES:
            return code_u
        if code_u in ("CI", "BR", "JX", "AE", "B7", "IT", "CX", "HX", "UO", "HB", "NX"):
            # Only short-circuit when no name was provided; if a name is also given,
            # still check the name (with non-mainland guard names stripped).
            if not (name or "").strip():
                return None

    low = (name or "").strip().lower()
    if not low:
        return None

    # Strip known Taiwan / HK / Macau carrier names before matching mainland patterns
    # so "China Airlines" never triggers false positives, while combined strings like
    # "China Airlines / Air China" or "EVA Air / Sichuan Airlines" still detect the CN carrier.
    cleaned = low
    for guard in NON_MAINLAND_GUARD_NAMES:
        cleaned = cleaned.replace(guard, " ")

    for pattern, matched_code in CHINESE_MAINLAND_NAME_PATTERNS:
        if pattern in cleaned:
            return matched_code
    return None


def is_lcc_airline(name: str = "", code: str = "") -> Optional[str]:
    """Return canonical IATA code if airline is an LCC, else None."""
    code_u = (code or "").strip().upper()
    if code_u in LCC_CARRIER_CODES:
        return code_u
    low = (name or "").strip().lower()
    if not low:
        return None
    for pattern, matched_code in LCC_NAME_PATTERNS:
        if pattern in low:
            return matched_code
    return None


def estimate_lcc_baggage_twd(region: str, is_round_trip: bool = True) -> int:
    """Estimate 20kg checked-baggage add-on for LCCs (TWD)."""
    if region == "europe":
        return 4800 if is_round_trip else 2400
    if region == "asia":
        return 2400 if is_round_trip else 1200
    return 3600 if is_round_trip else 1800


def detect_chinese_carrier_in_text(text: str) -> Tuple[bool, List[str]]:
    """Detect mainland Chinese carrier mentions inside free-form deal titles/summaries."""
    if not text:
        return False, []
    low = text.lower()
    found: List[str] = []

    # Strip "china airlines" before checking substrings so CI doesn't trigger false alarms
    cleaned = low.replace("china airlines", "").replace("中華航空", "")
    for pattern, code in CHINESE_MAINLAND_NAME_PATTERNS:
        if pattern in cleaned:
            label = CHINESE_MAINLAND_CARRIER_CODES[code]
            if label not in found:
                found.append(label)

    # Match mainland China transit airport IATA codes CASE-SENSITIVELY on original text
    # so common lowercase English words (especially "can") never cause false positives!
    for hub in ("PVG", "PEK", "PKX", "TFU", "CTU", "SZX", "XMN"):
        if re.search(rf"\b{hub}\b", text):
            tag = f"中國轉機 ({hub})"
            if tag not in found:
                found.append(tag)

    # Extra guard for CAN (Guangzhou): require aviation/route context so ALL-CAPS
    # headlines like "YOU CAN BOOK" never falsely match Guangzhou airport.
    if (
        re.search(r"(?:\bvia\s+CAN\b|\(CAN\)|(?:/|-)CAN\b|\bCAN(?:/|-))", text)
        or "guangzhou" in cleaned
        or "廣州" in text
    ):
        tag = "中國轉機 (CAN)"
        if tag not in found:
            found.append(tag)

    return bool(found), found


def classify_itinerary(
    airlines: Sequence[str] = (),
    airline_codes: Sequence[str] = (),
    layover_airports: Sequence[str] = (),
    stops: Optional[int] = None,
    region: str = "europe",
    is_round_trip: bool = True,
) -> CarrierClassification:
    """Classify an itinerary into 4 tracks with explicit Chinese-carrier and LCC tags.

    Tracks:
    - `cn_carrier`: uses any Chinese mainland carrier OR transits via mainland China
    - `lcc`: non-CN low-cost carrier (adds estimated 20kg baggage cost)
    - `direct`: nonstop full-service non-CN carrier
    - `non_cn_1stop`: 1+ stop full-service non-CN carrier
    - `unknown`: insufficient stop/carrier info (e.g. unverified airline calendar)
    """
    cn_found: List[str] = []
    lcc_found: List[str] = []
    seen_cn: Set[str] = set()
    seen_lcc: Set[str] = set()

    # Evaluate codes and names independently so misaligned/deduplicated lists never mask carriers
    for code in airline_codes:
        cn_code = is_chinese_mainland_airline(code=code)
        if cn_code and cn_code not in seen_cn:
            seen_cn.add(cn_code)
            cn_found.append(CHINESE_MAINLAND_CARRIER_CODES[cn_code])

        lcc_code = is_lcc_airline(code=code)
        if lcc_code and lcc_code not in seen_lcc:
            seen_lcc.add(lcc_code)
            lcc_found.append(LCC_CARRIER_CODES[lcc_code])

    for name in airlines:
        cn_code = is_chinese_mainland_airline(name=name)
        if cn_code and cn_code not in seen_cn:
            seen_cn.add(cn_code)
            cn_found.append(CHINESE_MAINLAND_CARRIER_CODES[cn_code])

        lcc_code = is_lcc_airline(name=name)
        if lcc_code and lcc_code not in seen_lcc:
            seen_lcc.add(lcc_code)
            lcc_found.append(LCC_CARRIER_CODES[lcc_code])

    hubs_found = sorted(
        {
            ap.strip().upper()
            for ap in layover_airports
            if ap and ap.strip().upper() in MAINLAND_CHINA_AIRPORTS
        }
    )

    is_cn = bool(cn_found)
    transits_cn = bool(hubs_found)
    is_lcc = bool(lcc_found)

    cn_badge = ""
    cn_notice = ""
    if is_cn and transits_cn:
        cn_badge = f"🇨🇳 陸籍航空・中國轉機 ({'/'.join(hubs_found)})"
        cn_notice = "陸籍航空且經中國大陸轉機，請確認有效台胞證與轉機入境規定。"
    elif is_cn:
        cn_badge = "🇨🇳 陸籍航空"
        cn_notice = "陸籍航空承運，若經中國大陸轉機請備妥有效台胞證。"
    elif transits_cn:
        cn_badge = f"🇨🇳 中國轉機 ({'/'.join(hubs_found)})"
        cn_notice = "經中國大陸機場轉機，請確認台胞證與行李直掛規定。"

    baggage_est = estimate_lcc_baggage_twd(region, is_round_trip=is_round_trip) if is_lcc else 0

    if is_cn or transits_cn:
        track = "cn_carrier"
    elif is_lcc:
        track = "lcc"
    elif stops == 0:
        track = "direct"
    elif stops is not None and stops >= 1:
        track = "non_cn_1stop"
    else:
        track = "unknown"

    return CarrierClassification(
        track=track,
        is_chinese_carrier=is_cn,
        transits_mainland_china=transits_cn,
        is_lcc=is_lcc,
        chinese_carriers_found=cn_found,
        mainland_hubs_found=hubs_found,
        lcc_carriers_found=lcc_found,
        cn_badge=cn_badge,
        cn_notice=cn_notice,
        baggage_estimate_twd=baggage_est,
    )
