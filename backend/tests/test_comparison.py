import pytest

from app.comparison import build_comparison
from app.providers import normalize

route = dict(type="search_flights", origin="MEL", destination="HND", currency="AUD",
             adults=2, departure="2027-04-10", return_date="2027-04-13")
stay = dict(type="search_hotels", destination="Tokyo", check_in="2027-04-11",
            check_out="2027-04-13", currency="AUD", rooms=1, adults=2)


def comparison(limit=1500, basis="per_person", scope="both", room=stay, **extra):
    observations = [
        dict(query=route, status="ok", results=[
            dict(price=cost, legs=[dict(arrival="2027-04-11 05:00")]) for cost in (2780, 2700, 4500)]),
        dict(query=room, status="ok", results=[
            dict(name="A", nightly=100, price=220),
            dict(name="B", nightly=150),
            dict(name="C", price=None),
            dict(name="D", price=4100)]),
    ]
    return build_comparison(dict(observations=observations, decision=dict(scope=scope),
                                 last_budget=dict(currency="AUD", amount=limit, basis=basis), **extra))


def test_budget_applies_to_combination_and_party():
    data = comparison()
    assert data["limit"] == 3000
    assert [f["price"] for f in data["flights"]] == [2700, 2780]
    assert [h["price"] for h in data["hotels"]] == [220, 300]
    assert data["hotels"][1]["estimated"]
    assert data["pairs"] == [{"flight": 0, "hotel": 0, "total": 2920},
                             {"flight": 0, "hotel": 1, "total": 3000},
                             {"flight": 1, "hotel": 0, "total": 3000}]


@pytest.mark.parametrize("change", [dict(currency="JPY"), dict(adults=1),
                                    dict(check_in="2027-04-10"), dict(check_out="2027-04-14")])
def test_no_combining_incompatible_stays(change):
    data = comparison(room={**stay, **change})
    assert data["pairs"] == [] and data["cheapest"] is None


def test_no_pair_over_budget_or_missing():
    data = comparison(2900, "total")
    assert data["pairs"] == [] and data["cheapest"] == 2920
    assert comparison(scope="flight")["hotels"] == []
    assert comparison(scope="accommodation")["flights"] == []


def test_mcp_media_and_transfers():
    hotel = normalize("google_hotels", {"properties": [
        {"name": "Sample", "images": [{"thumbnail": "https://example.org/pic"}, {"thumbnail": "http://bad"}],
         "total_rate": {"extracted_lowest": 300}, "overall_rating": 4.2} ]})[0]
    assert hotel["images"] == ["https://example.org/pic"] and hotel["price"] == 300
    flight = normalize("google_flights", {"other_flights": [
        {"price": 2800, "total_duration": 700, "layovers": [{"id": "SIN", "duration": 90}],
         "flights": [{"departure_airport": {"id": "MEL"}, "arrival_airport": {"id": "SIN"},
                      "duration": 300, "flight_number": "TEST 001"}]}]})[0]
    assert flight["legs"][0]["number"] == "TEST 001"
    assert flight["layovers"] == [{"airport": "SIN", "minutes": 90}]


def test_saved_generic_reply_and_new_reply_show_same_actual_pair():
    from app.comparison import describe, display_reply
    board = comparison(3000, "total")
    board["flights"][0]["legs"] = [
        dict(airline="Example", origin="MEL", destination="SIN"),
        dict(origin="SIN", destination="HND")]
    reply = {"text": "Compare flight and accommodation options for your trip.", "comparison": board}
    summary = display_reply(reply)
    assert summary == describe(board, {})
    assert "AUD 2,920" in summary and "AUD 80 left" in summary
    assert "Example MEL → SIN → HND" in summary and "AUD 2,700" in summary
    assert "A · 2 nights · AUD 220" in summary
    assert display_reply({"text": "An older message"}) == "An older message"


def test_paris_per_person_budget_in_saved_and_new_replies():
    from app.comparison import describe, display_reply
    board = comparison(500000)
    board.update(currency="JPY", limit=1000000, cheapest=396538)
    board["budget"].update(currency="JPY")
    board["flights"][0]["price"] = 314635
    board["hotels"][0]["price"] = 81903
    board["pairs"][0]["total"] = 396538
    caption = describe(board, {})
    assert "¥198,269 per person" in caption and "¥301,731" in caption
    assert "¥500,000 per-person budget" in caption and "1,000,000" not in caption
    for previous in ("Compare flight and accommodation options for your trip.",
                     "Lowest combined price for 2 adults is ¥396,538, with ¥603,462 left."):
        assert display_reply(dict(text=previous, comparison=board)) == caption
