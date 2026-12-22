"""Use explicit product requests to narrow the model's available search tools."""
import re

from pydantic import model_validator

from .schema import Ask, Decision, Finish, Flight, Hotel, Respond

FLIGHTS = re.compile(r"\b(?:flights?|airfares?|airlines?|fly|flying|plane tickets?)\b", re.I)
STAYS = re.compile(r"\b(?:accomm?odations?|hotels?|hostels?|lodging|resorts?|places? to stay|stays)\b", re.I)
EXCLUDE = re.compile(r"(?:\b(?:no|without|exclude|skip|except|not)|don['’]t need)\s+(?:any |a |the )?$", re.I)


def requested_scope(text, previous=None):
    categories = set()
    excluded = set()
    for name, pattern in (("flight", FLIGHTS), ("accommodation", STAYS)):
        for match in pattern.finditer(text):
            target = excluded if EXCLUDE.search(text[:match.start()]) else categories
            target.add(name)
    if len(categories) == 2:
        return "both"
    if len(categories) == 1:
        category = categories.pop()
        if previous and previous != category and re.search(r"\b(?:also|add|too|as well)\b", text, re.I):
            return "both"
        return category
    if len(excluded) == 1:
        return "flight" if "accommodation" in excluded else "accommodation"
    if previous and re.search(r"\b(?:for both|both of us|both ways|both adults)\b", text, re.I):
        return previous
    if excluded or re.search(r"\bboth\b", text, re.I):
        return None
    return previous


class FlightDecision(Decision):
    action: Flight | Ask | Respond | Finish

    @model_validator(mode="after")
    def relevant_question(self):
        if isinstance(self.action, Ask) and re.search(
            r"\b(?:hotels?|accomm?odation|rooms?|lodging|check[- ]?out)\b", self.action.question, re.I
        ):
            raise ValueError("Ask only for missing flight details")
        return self


class StayDecision(Decision):
    action: Hotel | Ask | Respond | Finish

    @model_validator(mode="after")
    def relevant_question(self):
        if isinstance(self.action, Ask) and re.search(
            r"\b(?:flights?|airports?|airlines?|flying from|departure city|origin city|airfare)\b",
            self.action.question, re.I
        ):
            raise ValueError("Ask only for missing accommodation details")
        return self


def decision_schema(scope):
    return {"flight": FlightDecision, "accommodation": StayDecision}.get(scope, Decision)


# A pair of dates can also be a flexible departure window.
ONE_WAY = re.compile(r"\b(?:one[\s‐‑–-]?way|outbound only|no return|single ticket)\b", re.I)
RETURN = re.compile(r"\b(?:round[\s‐‑–-]?trip|return(?:ing)?|there and back|both ways)\b", re.I)
AMOUNT = re.compile(
    r"(?:[¥￥$€£]|\b(?:JPY|USD|AUD|EUR|GBP|CAD|budget(?: of)?|under))\s*\d"
    r"|\d[\d,.]*\s*(?:yen|円|JPY|USD|AUD|EUR|GBP|CAD|dollars?|euros?|budget)\b", re.I)
GROUP = re.compile(r"\b(?:[2-9]|\d{2,}|two|three|four|five|six|seven|eight|nine|ten)\s+"
                   r"(?:adults?|people|travell?ers?|passengers?)\b|\b(?:two of us|both of us)\b", re.I)


def fare_terms(text, scope, previous):
    if scope != "flight":
        return dict(fare_type=None, flight_basis=None, fare_question=None, confirm_basis=False)
    fare = previous.get("fare_type")
    basis = previous.get("flight_basis")
    pending = previous.get("fare_question")
    short = text.strip(" .!?").casefold()
    if pending and short in ("both", "both of us", "together", "everyone", "shared"):
        basis = "total"
    if ONE_WAY.search(text):
        fare = "one_way"
    elif RETURN.search(text):
        fare = "round_trip"
    if re.search(r"\b(?:per (?:person|adult|passenger|travell?er)|each person|each|pp)\b", text, re.I):
        basis = "per_person"
    elif re.search(r"\b(?:total|altogether|combined|for (?:both|everyone|all))\b", text, re.I):
        basis = "total"
    question = None
    confirm_basis = not basis and bool(GROUP.search(text) or previous.get("confirm_basis"))
    answered = fare != previous.get("fare_type") or basis != previous.get("flight_basis")
    # Let the model handle interruptions ("why?"), delegation and free-form replies.
    if AMOUNT.search(text) or (pending and answered):
        questions = []
        if not fare:
            questions.append("Is your flight budget for a round trip or one way?")
        if confirm_basis:
            questions.append("Is that amount per person or for everyone together?")
        if questions:
            question = " ".join(questions)
    return dict(fare_type=fare, flight_basis=basis, fare_question=question, confirm_basis=confirm_basis)
