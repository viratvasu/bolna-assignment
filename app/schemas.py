from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, computed_field, model_validator

from app.config import settings
from app.constants import (
    BIGINT_MAX,
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    MAX_RANGE,
    NIL_UUID,
    EventType,
)


class HasEventType(BaseModel):
    """event_type is sent and stored as a number; responses also show its name."""

    event_type: EventType  # unknown numbers are rejected with 422

    @computed_field
    @property
    def event_type_name(self) -> str:
        return self.event_type.name.lower()  # e.g. 1 -> "api_call"


# ---- Request bodies ----


class Event(HasEventType):
    event_id: UUID  # chosen by the client, so retries are idempotent
    ts: AwareDatetime  # must carry a timezone
    quantity: int = Field(default=1, ge=0, le=BIGINT_MAX)


class EventBatch(BaseModel):
    events: list[Event] = Field(min_length=1, max_length=settings.max_batch_size)


# ---- Query parameters ----


class TimeRange(BaseModel):
    from_: AwareDatetime = Field(alias="from")
    to: AwareDatetime

    @model_validator(mode="after")
    def check_range(self):
        if not self.from_ < self.to <= self.from_ + MAX_RANGE:
            raise ValueError(f"need from < to, at most {MAX_RANGE.days} days apart")
        return self


class UsageQuery(TimeRange):
    event_type: EventType | None = None
    after_id: UUID = NIL_UUID
    limit: int = Field(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)


class SummaryQuery(TimeRange):
    bucket: Literal["hour", "day"] = "day"


# ---- Responses ----


class IngestResult(BaseModel):
    received: int
    inserted: int  # lower than received when some event_ids already existed


class UsagePage(BaseModel):
    events: list[Event]
    # Pass both back as from / after_id to get the next page. None on the last page.
    next_from: datetime | None
    next_after_id: UUID | None


class SummaryRow(HasEventType):
    bucket: datetime
    quantity: int
    events: int
