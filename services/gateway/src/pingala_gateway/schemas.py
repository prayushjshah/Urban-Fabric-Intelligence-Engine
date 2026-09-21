"""Request bodies of the public API (contracts/public-api.openapi.yaml)."""

from __future__ import annotations

from typing import Any, Literal

from pingala_common.schemas import require_ups
from pydantic import BaseModel, Field, field_validator, model_validator

ExportFormat = Literal["3dm", "ifc", "dxf", "gltf", "obj", "geojson", "pdf_book", "xlsx"]
MAX_INT64 = 2**63 - 1


#: UPS ``DesignMode`` (RFC-0018).
DesignMode = Literal["explore", "comply"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    units: Literal["metric", "imperial"] = "metric"
    #: RFC-0018: new projects start in Explore (the statutory code is a baseline)
    mode: DesignMode = "explore"


#: UPS ``Confidentiality`` (RFC-0003).
Confidentiality = Literal["standard", "restricted"]


class ProjectUpdate(BaseModel):
    """Project settings. ``confidentiality: restricted`` marks a client agreement that limits
    retention: the project's briefs are re-marked and their stored readings lose free text.
    ``mode`` (RFC-0018) sets how new designs treat the statutory code; designs already made keep
    their own mode and labels."""

    confidentiality: Confidentiality | None = None
    mode: DesignMode | None = None

    @model_validator(mode="after")
    def _something(self) -> ProjectUpdate:
        if self.confidentiality is None and self.mode is None:
            raise ValueError("Send confidentiality or mode.")
        return self


class BriefCreate(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    language: str = Field(default="en", max_length=16, pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
    reference_sample_ids: list[str] = Field(default_factory=list, max_length=20)
    user_limits: dict[str, Any] | None = None
    #: Default: the project's setting. A brief can be restricted in a standard project, never
    #: the other way round.
    confidentiality: Confidentiality | None = None

    @field_validator("user_limits")
    @classmethod
    def _limits(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            require_ups("UserLimits", value, "limits")
        return value


class RoadInput(BaseModel):
    """An adjacent road the designer knows about (passed to the site processor unchanged)."""

    model_config = {"extra": "allow"}

    width_m: float = Field(gt=0, le=200)


class SiteGeometry(BaseModel):
    geometry: dict[str, Any]
    crs: str | None = Field(default=None, max_length=64)
    units: str | None = Field(default=None, max_length=8)
    adjacent_roads: list[RoadInput] | None = Field(default=None, max_length=20)


class ConstraintsRequest(BaseModel):
    code_pack: Literal["dcpr", "udcpr", "gdcr", "generic"]
    zone: str | None = Field(default=None, max_length=64)
    #: Code-pack inputs (e.g. DCPR ``area_type``, ``road_width_m``); see ``GET /v1/codepacks``.
    inputs: dict[str, str | float | int | bool | None] = Field(default_factory=dict, max_length=40)
    user_limits: dict[str, Any] | None = None
    #: W2a: the project's brief; its uses (deterministic rule reading, no model) set the code's
    #: zone where no land use is mapped around the site
    brief_id: str | None = Field(default=None, max_length=64)

    @field_validator("user_limits")
    @classmethod
    def _limits(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            require_ups("UserLimits", value, "limits")
        return value


class IntentCreate(BaseModel):
    brief_id: str = Field(min_length=1)
    site_id: str = Field(min_length=1)


class EditFollowUp(BaseModel):
    """The earlier chat request and the question it got (the designer is answering it in their
    own words). ``turn_id`` names the edit turn that asked (its options go along as context), or
    the undone edit the designer is saying more about."""

    request: str = Field(min_length=1, max_length=2_000)
    question: str = Field(min_length=1, max_length=500)
    turn_id: str | None = Field(default=None, min_length=1, max_length=26)


class EditChoice(BaseModel):
    """The designer picked one of the options an edit turn offered."""

    turn_id: str = Field(min_length=1, max_length=26)
    option_id: str = Field(min_length=1, max_length=32)


class IntentEdit(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=2_000)
    patch: list[dict[str, Any]] | None = None
    follow_up: EditFollowUp | None = None
    choice: EditChoice | None = None

    @model_validator(mode="after")
    def _one_of(self) -> IntentEdit:
        kinds = sum(x is not None for x in (self.text, self.patch, self.choice))
        if kinds != 1:
            raise ValueError("send one of 'text', 'patch' or 'choice'")
        if self.follow_up is not None and self.text is None:
            raise ValueError("'follow_up' goes with 'text'")
        return self


class EditFeedbackRequest(BaseModel):
    """What happened to a chat edit: ``undone`` (Undo) and/or an explicit thumbs up/down."""

    outcome: Literal["undone"] | None = None
    rating: Literal["up", "down"] | None = None

    @model_validator(mode="after")
    def _something(self) -> EditFeedbackRequest:
        if self.outcome is None and self.rating is None:
            raise ValueError("send 'outcome' or 'rating'")
        return self


class GenerationCreate(BaseModel):
    intent_id: str = Field(min_length=1)
    n_variants: int = Field(default=1, ge=1, le=50)
    seed: int | None = Field(default=None, ge=0, le=MAX_INT64)
    locks: list[dict[str, Any]] = Field(default_factory=list)
    #: ``seeds``: n variants of the intent with consecutive seeds (default); ``options``: a scored
    #: options study over intent-bounded parameter ranges, best first (US4).
    strategy: Literal["seeds", "options"] = "seeds"

    @field_validator("locks")
    @classmethod
    def _locks(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for lock in value:
            require_ups("Lock", lock, "lock")
        return value


class ExportCreate(BaseModel):
    formats: list[ExportFormat] = Field(min_length=1)
    allow_violations: bool = False

    @field_validator("formats")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class SearchFilters(BaseModel):
    region: str | None = None
    climate: str | None = None
    style: str | None = None
    era: str | None = None


class PrecedentSearch(BaseModel):
    query: str | None = Field(default=None, max_length=2_000)
    filters: SearchFilters = Field(default_factory=SearchFilters)
    k: int = Field(default=20, ge=1, le=100)
    #: ``["metrics"]`` adds each match's full metric set (UPS 1.3.0, RFC-0004).
    include: list[Literal["metrics"]] = Field(default_factory=list, max_length=1)


class FingerprintCreate(BaseModel):
    geometry: dict[str, Any]

    @field_validator("geometry")
    @classmethod
    def _polygon(cls, value: dict[str, Any]) -> dict[str, Any]:
        require_ups("Polygon", value, "area boundary")
        return value


class ShareLinkCreate(BaseModel):
    permission: Literal["view", "view_comment", "view_export"] = "view"
    expires_in_days: int = Field(default=30, ge=1, le=365)


class DevTokenRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    name: str | None = Field(default=None, max_length=200)
    org: str = Field(default="Dev Studio", min_length=1, max_length=200)
    role: Literal["owner", "editor", "viewer"] = "owner"
    #: Development only: organisation capabilities granted on sign-in (feature 002).
    capabilities: list[Literal["validator", "senior_validator", "data_admin"]] = Field(
        default_factory=list, max_length=3
    )
