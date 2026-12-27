"""Tests for zero-quota airline airTRFX fare calendar scraper."""

from datetime import date

from flight_concierge.airtrfx_scraper import parse_airtrfx_html


SAMPLE_AIRTRFX_HTML = """
<table>
  <tr><td>來回 / 經濟艙</td><td>2027/02/15 - 2027/02/28</td><td>TWD 29,000</td></tr>
  <tr><td>來回 / 經濟艙</td><td>2027/04/10 - 2027/04/22</td><td>TWD 31,200</td></tr>
  <tr><td>來回 / 豪華經濟艙</td><td>2027/09/05 - 2027/09/18</td><td>TWD 48,800</td></tr>
  <tr><td>來回 / 商務艙</td><td>2027/10/01 - 2027/10/14</td><td>TWD 86,500</td></tr>
  <tr><td>單程 / 經濟艙</td><td>2027/05/01 - 2027/05/12</td><td>TWD 18,000</td></tr>
</table>
"""


def test_airtrfx_parses_all_cabins_and_enforces_2027_03_floor():
    offers = parse_airtrfx_html(
        SAMPLE_AIRTRFX_HTML,
        airline="China Airlines (中華航空)",
        airline_code="CI",
        origin="TPE",
        destination="FCO",
        url="https://flights.china-airlines.com/zh-tw/flights-from-taipei-to-rome",
        min_depart_date=date(2027, 3, 1),
        today=date(2026, 12, 27),
    )
    # 2027/02/15 filtered out (< 2027-03-01); 單程 filtered out -> 3 valid offers
    assert len(offers) == 3
    by_cabin = {o.cabin: o for o in offers}
    assert set(by_cabin.keys()) == {"economy", "premium_economy", "business"}
    assert by_cabin["economy"].price_twd == 31200
    assert by_cabin["economy"].horizon_window == "window_a_0_6m"
    assert by_cabin["premium_economy"].price_twd == 48800
    assert by_cabin["premium_economy"].horizon_window == "window_b_6_11m"
    assert by_cabin["business"].price_twd == 86500
    # China Airlines must NEVER be tagged as Chinese mainland carrier
    assert all(not o.is_chinese_carrier for o in offers)
