from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def _require_non_blank(value: str | None, field_name: str) -> None:
    if value is not None and not value.strip():
        raise ValueError(f"{field_name} must not be blank")


class EventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    revision: int = Field(ge=1, strict=True)
    operation: Literal["upsert", "withdraw"]
    supplier: str | None = None
    visibility: Literal["operations", "finance"] | None = None
    excerpt: str | None = None

    @model_validator(mode="after")
    def validate_event_shape(self) -> "EventRequest":
        for field_name in ("event_id", "document_id", "supplier", "excerpt"):
            _require_non_blank(getattr(self, field_name), field_name)

        supplied_fields = self.model_fields_set
        if self.operation == "upsert":
            missing = [
                field_name
                for field_name in ("supplier", "visibility", "excerpt")
                if getattr(self, field_name) is None
            ]
            if missing:
                raise ValueError(f"upsert requires: {', '.join(missing)}")
        else:
            forbidden = supplied_fields.intersection({"supplier", "visibility", "excerpt"})
            if forbidden:
                raise ValueError(f"withdraw must omit: {', '.join(sorted(forbidden))}")
        return self

    def canonical_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude_none=True)


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier: str = Field(min_length=1)
    question: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_non_blank_fields(self) -> "AnswerRequest":
        _require_non_blank(self.supplier, "supplier")
        _require_non_blank(self.question, "question")
        return self


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    revision: int
    line: str


class AnswerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["answered", "insufficient_evidence", "conflicting_evidence"]
    net_days: int | None
    citations: list[Citation]
