"""Tests for Chinese mainland carrier tagging, LCC detection, and 4-track classification."""

from flight_concierge.carriers import (
    classify_itinerary,
    detect_chinese_carrier_in_text,
    extract_airline_code_from_flight_number,
    is_chinese_mainland_airline,
)


def test_chinese_mainland_carriers_detected_by_code_and_name():
    for code, name in [
        ("CA", "Air China"),
        ("MU", "China Eastern"),
        ("CZ", "China Southern"),
        ("HU", "Hainan Airlines"),
        ("3U", "Sichuan Airlines"),
        ("MF", "XiamenAir"),
        ("HO", "Juneyao Air"),
        ("ZH", "Shenzhen Airlines"),
        ("9C", "Spring Airlines"),
        ("", "中國國際航空"),
        ("", "東方航空"),
        ("", "南方航空"),
    ]:
        assert is_chinese_mainland_airline(name=name, code=code) is not None, f"Failed for {code}/{name}"


def test_taiwan_and_hk_carriers_not_misclassified_as_mainland_china():
    # Critical: "China Airlines" (CI) is Taiwan, NOT mainland China!
    for code, name in [
        ("CI", "China Airlines"),
        ("", "China Airlines"),
        ("", "中華航空"),
        ("BR", "EVA Air"),
        ("JX", "STARLUX Airlines"),
        ("CX", "Cathay Pacific"),
        ("HX", "Hong Kong Airlines"),
        ("UO", "HK Express"),
        ("NX", "Air Macau"),
        ("IT", "Tigerair Taiwan"),
    ]:
        assert is_chinese_mainland_airline(name=name, code=code) is None, f"False positive on {code}/{name}"


def test_four_track_classification_and_badges():
    # Track 1: Direct non-CN
    c_direct = classify_itinerary(airlines=["China Airlines"], airline_codes=["CI"], stops=0, region="europe")
    assert c_direct.track == "direct"
    assert not c_direct.is_chinese_carrier
    assert not c_direct.transits_mainland_china
    assert c_direct.cn_badge == ""
    assert c_direct.baggage_estimate_twd == 0

    # Track 2: Non-CN 1-stop (e.g., EVA via BKK or Cathay via HKG)
    c_non_cn = classify_itinerary(
        airlines=["Cathay Pacific"], airline_codes=["CX"], layover_airports=["HKG"], stops=1, region="europe"
    )
    assert c_non_cn.track == "non_cn_1stop"
    assert not c_non_cn.is_chinese_carrier
    assert not c_non_cn.transits_mainland_china
    assert c_non_cn.cn_badge == ""

    # Track 3: Chinese mainland carrier + mainland transit hub
    c_cn = classify_itinerary(
        airlines=["China Eastern"], airline_codes=["MU"], layover_airports=["PVG"], stops=1, region="europe"
    )
    assert c_cn.track == "cn_carrier"
    assert c_cn.is_chinese_carrier
    assert c_cn.transits_mainland_china
    assert "陸籍" in c_cn.cn_badge and "PVG" in c_cn.cn_badge
    assert "台胞證" in c_cn.cn_notice

    # Non-CN carrier transiting via mainland China hub -> still tagged!
    c_hub_only = classify_itinerary(
        airlines=["Lufthansa"], airline_codes=["LH"], layover_airports=["PEK"], stops=1, region="europe"
    )
    assert c_hub_only.track == "cn_carrier"
    assert not c_hub_only.is_chinese_carrier
    assert c_hub_only.transits_mainland_china
    assert "PEK" in c_hub_only.cn_badge

    # Track 4: LCC with automatic baggage estimation
    c_lcc = classify_itinerary(
        airlines=["Scoot"], airline_codes=["TR"], layover_airports=["SIN"], stops=1, region="europe", is_round_trip=True
    )
    assert c_lcc.track == "lcc"
    assert c_lcc.is_lcc
    assert c_lcc.baggage_estimate_twd == 4800

    # Asia LCC one-way baggage estimate
    c_lcc_asia = classify_itinerary(
        airlines=["Peach"], airline_codes=["MM"], stops=0, region="asia", is_round_trip=False
    )
    assert c_lcc_asia.track == "lcc"
    assert c_lcc_asia.baggage_estimate_twd == 1200


def test_chinese_lcc_gets_both_cn_track_and_lcc_baggage():
    c = classify_itinerary(
        airlines=["Spring Airlines"], airline_codes=["9C"], layover_airports=["PVG"], stops=1, region="asia"
    )
    assert c.track == "cn_carrier"
    assert c.is_chinese_carrier
    assert c.is_lcc
    assert c.baggage_estimate_twd == 2400
    assert "陸籍" in c.cn_badge


def test_flight_number_prefix_and_free_text_detection():
    assert extract_airline_code_from_flight_number("CA 186") == "CA"
    assert extract_airline_code_from_flight_number("3U8978") == "3U"
    assert extract_airline_code_from_flight_number("") is None

    is_cn_1, labels_1 = detect_chinese_carrier_in_text("Error Fare: TPE-FCO Business on Air China via PEK $1100")
    assert is_cn_1 and any("CA" in x or "中國國際" in x for x in labels_1)

    is_cn_2, _ = detect_chinese_carrier_in_text("China Airlines TPE-FCO nonstop deal NT$27,000")
    assert not is_cn_2
