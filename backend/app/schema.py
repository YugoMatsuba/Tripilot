from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Text = Annotated[str, Field(min_length=1)]
Code = Annotated[str, Field(pattern="^[A-Z]{3}$")]
Count = Annotated[int, Field(gt=0, strict=True)]


class SearchError(ValueError):
    """Only these safe categories may enter the model context."""
    reasons = {
        "rejected": "The search provider reported an error",
        "format": "The response did not contain readable search results",
        "rooms": "Only one room per hotel search is supported",
    }

    def __init__(self, code):
        self.reason = self.reasons[code]
        super().__init__(self.reason)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Flight(Model):
    type: Literal["search_flights"]
    origin: Code
    destination: Code
    departure: date
    return_date: date | None
    adults: Count
    currency: Code

    @model_validator(mode="after")
    def validate_trip(self):
        if self.departure < date.today():
            raise ValueError("Departure is in the past. Resolve an omitted year to the next occurrence.")
        if self.origin == self.destination or (
            self.return_date and self.return_date < self.departure
        ):
            raise ValueError("Invalid route or dates")
        return self


class Hotel(Model):
    type: Literal["search_hotels"]
    destination: Text
    check_in: date
    check_out: date
    adults: Count
    rooms: Count
    currency: Code

    @model_validator(mode="after")
    def validate_stay(self):
        if self.check_in < date.today():
            raise ValueError("Check-in is in the past. Resolve an omitted year to the next occurrence.")
        if self.check_out <= self.check_in or self.rooms > self.adults:
            raise ValueError("Invalid stay or occupancy")
        return self


class Ask(Model):
    type: Literal["ask_user"]
    question: Text


class Budget(Model):
    amount: float = Field(gt=0, allow_inf_nan=False)
    currency: Code
    basis: Literal["total", "per_person"]


class Finish(Model):
    type: Literal["finish"]
    reply: Text
    scope: Literal["both", "flight", "accommodation"] = "both"
    budget: Budget | None = None


class Respond(Model):
    type: Literal["respond"]
    reply: Text


class Preference(Model):
    key: Literal["origin", "destination", "departure", "return_date", "duration",
                 "travelers", "rooms", "budget", "budget_basis", "currency",
                 "flexible_dates", "nearby_airports", "connections", "interests"]
    value: Text | None
    source: Literal["confirmed", "assumed"]


class StateUpdate(Model):
    goal: Text | None = None
    objective: Text | None = None
    preferences: list[Preference] = Field(default_factory=list)


# Nested anyOf keeps the root an object for structured model output.
class Decision(Model):
    state_update: StateUpdate | None = None
    action: Flight | Hotel | Ask | Respond | Finish


class DirectAnswer(Respond):
    reply: Text = Field(pattern=r"^[^?？]+$")


class Explanation(Model):
    action: DirectAnswer


class Message(Model):
    text: Text = Field(max_length=4000)


class Response(Model):
    status: Literal["needs_input", "complete"]
    text: str
    comparison: dict | None = None
    simulated: bool
