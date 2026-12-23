import datetime as dt
from typing import Optional
from pydantic import BaseModel, Field, field_validator


MOST = 1e12  # a trillion naira: past this it's a typing mistake


class GoalIn(BaseModel):
    """Used to create a goal and to replace its details."""
    name: str = Field(min_length=1, max_length=60)
    target: float = Field(ge=1, le=MOST, allow_inf_nan=False)
    deadline: Optional[dt.date] = None

    @field_validator("name")
    @classmethod
    def tidy_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Give your goal a name")
        return value


class GoalEntryIn(BaseModel):
    amount: float = Field(ge=-MOST, le=MOST, allow_inf_nan=False)
    date: dt.date

    @field_validator("amount")
    @classmethod
    def not_zero(cls, value: float) -> float:
        if round(value, 2) == 0:
            raise ValueError("Enter an amount")
        return round(value, 2)


class GoalEntry(BaseModel):
    id: int
    amount: float
    date: dt.date

    class Config:
        from_attributes = True


class Goal(BaseModel):
    id: int
    name: str
    target: float
    deadline: Optional[dt.date]
    saved: float
    entries: list[GoalEntry]  # newest first
