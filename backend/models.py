from datetime import date
import re
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Minutes = Annotated[int, Field(ge=1, le=720)]
Priority = Literal["low", "medium", "high"]


def concrete_title(value: str) -> str:
    if not re.search(r"[^\W_]", value) or re.fullmatch(r"<[^<>]+>|\[(?:task|milestone|title)[^\]]*\]|(?:task|milestone|step|title)\s*\d*", value, re.IGNORECASE):
        raise ValueError("Give the step a concrete title.")
    return value


PlanTitle = Annotated[Title, AfterValidator(concrete_title)]


class Profile(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    language: Literal[
        "Hinglish", "Hindi", "English", "Gujarati", "Marathi", "Bengali",
        "Tamil", "Telugu", "Kannada", "Malayalam", "Punjabi", "Odia",
    ] = "Hinglish"
    timezone: str = Field(max_length=80)
    daily_minutes: Minutes
    rest_days: list[Annotated[int, Field(ge=0, le=6)]] = Field(max_length=7)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Enter an IANA timezone such as Asia/Kolkata.") from None
        return value


class Goal(BaseModel):
    title: Title
    description: str = Field(default="", max_length=1000)
    start_date: date
    due_date: date
    daily_minutes: Minutes
    priority: Priority = "medium"
    status: Literal["active", "completed"] = "active"

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.due_date < self.start_date:
            raise ValueError("The deadline must be on or after the start date.")
        return self


class Task(BaseModel):
    goal_id: UUID
    title: Title
    scheduled_date: date
    estimated_minutes: Minutes
    priority: Priority = "medium"
    status: Literal["pending", "completed"] = "pending"
    depends_on_task_id: UUID | None = None


class TaskDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: PlanTitle
    estimated_minutes: Annotated[int, Field(strict=True, ge=1, le=720)]
    priority: Priority


class PlanTask(TaskDraft):
    scheduled_date: date


class Milestone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: PlanTitle
    due_date: date
    estimated_minutes: Annotated[int, Field(strict=True, ge=0, le=5040)]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    milestones: list[Milestone] = Field(min_length=1, max_length=4)
    tasks: list[PlanTask] = Field(min_length=1, max_length=14)


class Approval(BaseModel):
    id: UUID
    goal: Goal
    plan: Plan
