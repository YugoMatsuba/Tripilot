"""Price only current provider results. The model never authors inventory."""
from datetime import date
from decimal import Decimal
from math import isfinite


def money(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value > 0:
        return Decimal(str(value))
    return None


def candidates(observations, kind, currency, adults):
    rows = []
    seen = set()
    for obs in observations:
        q = obs["query"]
        if (q["type"] != kind or obs["status"] != "ok"
                or q["currency"] != currency or q["adults"] != adults):
            continue
        for result in obs["results"]:
            price = money(result.get("price"))
            item = {**result, "query": q}
            if kind == "search_hotels":
                if not result.get("name"):
                    continue
                nights = (date.fromisoformat(q["check_out"]) - date.fromisoformat(q["check_in"])).days
                item.update(nights=nights, estimated=price is None)
                nightly = money(result.get("nightly"))
                if not price and nightly:
                    price = nightly * nights
                key = (result["name"], q["check_in"], q["check_out"])
            else:
                if not result.get("legs"):
                    continue
                key = (str(result["legs"]), q["return_date"])
            if price and (key, price) not in seen:
                seen.add((key, price))
                rows.append({**item, "price": price})
    return sorted(rows, key=lambda row: row["price"])


def compatible(flight, hotel):
    q, stay = flight["query"], hotel["query"]
    arrival = (flight["legs"][-1].get("arrival") or q["departure"])[:10]
    return stay["check_in"] == arrival and (
        not q["return_date"] or stay["check_out"] == q["return_date"])


def build_comparison(state):
    observations = [o for o in state["observations"] if o["query"]["type"] in
                    ("search_flights", "search_hotels")]
    if not observations:
        return None
    decision = state["decision"]
    budget = state.get("last_budget")
    scope = decision.get("scope", "both")
    adults = observations[-1]["query"]["adults"]
    currency = budget["currency"] if budget else observations[-1]["query"]["currency"]
    cap = money(budget["amount"]) if budget else None
    if budget and budget["basis"] == "per_person":
        cap *= adults
    flights = candidates(observations, "search_flights", currency, adults)
    hotels = candidates(observations, "search_hotels", currency, adults)
    if scope == "flight":
        hotels = []
    elif scope == "accommodation":
        flights = []

    # A combined quote requires matching stay dates and a single currency and party.
    pairs = sorted((f["price"] + h["price"], i, j)
                   for i, f in enumerate(flights) for j, h in enumerate(hotels)
                   if compatible(f, h))
    cheapest = pairs[0][0] if pairs else None
    if scope != "both" and (flights or hotels):
        cheapest = (flights or hotels)[0]["price"]

    valid = [(cost, i, j) for cost, i, j in pairs if cap is None or cost <= cap]
    if valid:
        flight_ids = sorted({i for _, i, _ in valid})[:8]
        hotel_ids = sorted({j for _, i, j in valid})[:8]
        # Keep the cheapest compatible option for every visible flight.
        for i in flight_ids:
            j = next(j for _, fi, j in valid if fi == i)
            if j not in hotel_ids:
                hotel_ids.append(j)
        links = [dict(flight=flight_ids.index(i), hotel=hotel_ids.index(j), total=float(cost))
                 for cost, i, j in valid if i in flight_ids and j in hotel_ids]
        flights = [flights[i] for i in flight_ids]
        hotels = [hotels[j] for j in hotel_ids]
    else:
        links = []
        flights = [f for f in flights if cap is None or f["price"] <= cap][:8]
        hotels = [h for h in hotels if cap is None or h["price"] <= cap][:8]

    statuses = {}
    for obs in observations:
        if obs["status"] not in ("duplicate", "skipped"):
            statuses[obs["query"]["type"]] = obs["status"]
    return dict(scope=scope, currency=currency, adults=adults, budget=budget,
                limit=float(cap) if cap else None, statuses=statuses,
                cheapest=float(cheapest) if cheapest else None,
                flights=[{**f, "price": float(f["price"])} for f in flights],
                hotels=[{**h, "price": float(h["price"])} for h in hotels], pairs=links)


def price_label(currency, amount):
    formatted = f"{amount:,.2f}".rstrip("0").rstrip(".")
    return f"¥{formatted}" if currency == "JPY" else f"{currency} {formatted}"


def clarification(board):
    """A comparison is ready only when the requested selection can be priced."""
    if not board:
        return None
    scope = board["scope"]
    key = {"flight": "flights", "accommodation": "hotels", "both": "pairs"}[scope]
    if board[key]:
        return None
    label = {"flight": "flight", "accommodation": "stay", "both": "flight and stay"}[scope]
    budget = board.get("budget")
    if budget and board["cheapest"] is not None and board["cheapest"] > board["limit"]:
        each = budget["basis"] == "per_person"
        unit = "per person" if each else "total"
        lowest = Decimal(str(board["cheapest"])) / (board["adults"] if each else 1)
        currency = board["currency"]
        cost = price_label(currency, lowest)
        cap = price_label(currency, budget["amount"])
        return (f"The lowest {label} price I found was {cost} {unit}, above your "
                f"{cap} {unit} budget. Should I keep that budget and try nearby dates, "
                "or would you like to change the budget?")
    for category, noun in (("flight", "flight"), ("accommodation", "accommodation")):
        if scope not in (category, "both"):
            continue
        status = board["statuses"].get("search_flights" if category == "flight" else "search_hotels")
        if status in ("timeout", "unavailable"):
            reason = "timed out" if status == "timeout" else "failed"
            return (f"The {noun} search {reason}, so I couldn't verify availability. "
                    "Would you like me to retry with the same details?")
        if status == "empty":
            return f"I found no {noun} matches for those dates. Which other dates could work?"
    if scope == "both" and board["flights"] and board["hotels"]:
        return ("The available stays don't match the flight dates. "
                "Should I adjust the stay to match your arrival and return?")
    return (f"I couldn't verify a {label} price for your request. "
            "Should I retry the same search or check different dates?")


def lowest_option(board):
    """Summarize an actual matched pair, including when the client only shows text."""
    def price(amount):
        return price_label(board["currency"], amount)

    pair = board["pairs"][0] if board["pairs"] else None
    lines = []
    adults = board["adults"]
    budget = board.get("budget")
    each = budget and budget["basis"] == "per_person"
    total = pair["total"] if pair else board["cheapest"]
    if each:
        share = Decimal(str(total)) / adults
        remaining = Decimal(str(budget["amount"])) - share
        lines.append(f'Lowest option averages {price(share)} per person, leaving '
                     f'{price(remaining)} of your {price(budget["amount"])} per-person budget.')
    elif pair:
        left = price(board["limit"] - total) if board["limit"] else None
        lines.append(f'Lowest combined price for {adults} adult{"s" if adults != 1 else ""} is '
                     + price(total) + (f", with {left} left." if left else "."))
    def quote(amount):
        if each:
            return f'{price(Decimal(str(amount)) / adults)} per person on average'
        return price(amount)

    if board["flights"] and (pair or board["scope"] == "flight"):
        flight = board["flights"][pair["flight"] if pair else 0]
        legs = flight["legs"]
        route = " → ".join(code for code in [legs[0].get("origin"),
                            *(leg.get("destination") for leg in legs)] if code)
        airline = legs[0].get("airline") or "Flight"
        lines.append(f'{airline} {route} · {quote(flight["price"])}')
    if board["hotels"] and (pair or board["scope"] == "accommodation"):
        hotel = board["hotels"][pair["hotel"] if pair else 0]
        cost = ("≈ " if hotel.get("estimated") else "") + quote(hotel["price"])
        lines.append(f'{hotel["name"]} · {hotel["nights"]} night{"s" if hotel["nights"] != 1 else ""} · {cost}')
    return "\n".join(lines)


def display_reply(reply):
    """Upgrade generic captions on previously saved results without rewriting history."""
    text = reply["text"]
    board = reply.get("comparison")
    if board and (board.get("budget") or {}).get("basis") == "per_person" and (
        text.startswith("Lowest combined price for ") or
        text.startswith("[Simulated search] Lowest combined price for ")
    ):
        prefix = "[Simulated search] " if reply.get("simulated") else ""
        return prefix + lowest_option(board)
    if board and board.get("pairs"):
        return text.replace("Compare flight and accommodation options for your trip.", lowest_option(board), 1)
    return text


def describe(board, preferences):
    """Keep the visible headline consistent with the options the server priced."""
    scope = board["scope"]
    labels = {"both": "flight and accommodation", "flight": "flight",
              "accommodation": "accommodation"}
    limits = board["limit"]
    if board["cheapest"] is None:
        text = f"I couldn't verify a complete {labels[scope]} price for these dates."
    elif limits and board["cheapest"] > limits:
        text = f"The lowest {labels[scope]} total I found exceeds your budget."
    else:
        text = lowest_option(board)
    if preferences.get("currency", {}).get("source") == "assumed":
        text += f' I assumed {board["currency"]} for this search.'
    if "timeout" in board["statuses"].values():
        text += " A search timed out, so availability is unknown."
    elif "unavailable" in board["statuses"].values():
        text += " A provider lookup failed, so availability is unknown."
    return text
