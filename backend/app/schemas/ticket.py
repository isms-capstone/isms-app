from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.schemas.categorization import CategoryFields
from app.schemas.worklog import WorklogCreate


class TicketCreate(CategoryFields):
    model_config = ConfigDict(extra='forbid')
    save_as_draft: bool = False
    created_for_user_id: int | None = Field(default=None, ge=1)
    subject: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=20000)
    channel: Literal['line_oa', 'line_group', 'line_personal', 'portal', 'email', 'phone', 'face_to_face', 'other'] | None = None
    organization_id: int | None = Field(default=None, ge=1)
    contact_id: int | None = Field(default=None, ge=1)
    # CAP-01: the agent types who reported it; matched to or added as a contact
    # of the chosen organisation when contact_id is not given.
    reporter_name: str | None = Field(default=None, max_length=255)
    department_id: int | None = Field(default=None, ge=1)
    course_or_exam_id: int | None = Field(default=None, ge=1)
    product_instance_id: int | None = Field(default=None, ge=1)
    module_id: int | None = Field(default=None, ge=1)
    category_id: int | None = Field(default=None, ge=1)
    symptom_id: int | None = Field(default=None, ge=1)
    service_stage_id: int | None = Field(default=None, ge=1)
    ticket_type_id: int | None = Field(default=None, ge=1)
    reported_at: datetime | None = None
    similarity_feedback_id: int | None = Field(default=None, ge=1)
    # ADO-01/CAP-04: seconds from the user's first input on the capture form to saving.
    capture_seconds: int | None = Field(default=None, ge=0, le=86400)

    @field_validator('subject', 'description')
    @classmethod
    def trim_text(cls, value):
        return value.strip() or None if value is not None else None

    @field_validator('reported_at')
    @classmethod
    def timezone_required(cls, value):
        if value is not None and value.utcoffset() is None:
            raise ValueError('reported_at must include a timezone offset')
        return value

class TicketDetailsUpdate(BaseModel):
    """Update editable business details of a NEW ticket."""
    model_config = ConfigDict(extra='forbid')

    subject: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=20000)

    channel: Literal[
        'line_oa',
        'line_group',
        'line_personal',
        'portal',
        'email',
        'phone',
        'face_to_face',
        'other',
    ] | None = None

    organization_id: int | None = Field(default=None, ge=1)
    contact_id: int | None = Field(default=None, ge=1)
    department_id: int | None = Field(default=None, ge=1)
    course_or_exam_id: int | None = Field(default=None, ge=1)
    product_instance_id: int | None = Field(default=None, ge=1)
    module_id: int | None = Field(default=None, ge=1)
    category_id: int | None = Field(default=None, ge=1)
    symptom_id: int | None = Field(default=None, ge=1)
    service_stage_id: int | None = Field(default=None, ge=1)
    ticket_type_id: int | None = Field(default=None, ge=1)

    environment: str | None = Field(default=None, max_length=100)
    browser_device: str | None = Field(default=None, max_length=255)
    source_url: str | None = Field(default=None, max_length=2048)
    exam_or_course_context: str | None = Field(default=None, max_length=20000)

    @field_validator('subject', 'description', 'environment',
                     'browser_device', 'source_url',
                     'exam_or_course_context')
    @classmethod
    def trim_text(cls, value):
        return value.strip() or None if value is not None else None

class DraftFieldUpdate(BaseModel):
    """Explicit one-field edit for CAP-06; no autosave or status changes."""
    model_config = ConfigDict(extra='forbid')
    field: Literal['subject', 'description', 'channel', 'organization_id', 'contact_id',
                   'department_id', 'course_or_exam_id', 'product_instance_id', 'module_id',
                   'category_id', 'symptom_id', 'service_stage_id', 'ticket_type_id']
    value: str | int | None


class ReportedTimeUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reported_at: datetime

    @field_validator('reported_at')
    @classmethod
    def timezone_required(cls, value):
        if value.utcoffset() is None:
            raise ValueError('reported_at must include a timezone offset')
        return value

class TicketFollowUp(BaseModel):
    model_config = ConfigDict(extra='forbid')
    subject: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=20000)
    channel: Literal['line_oa', 'line_group', 'line_personal', 'portal', 'email', 'phone', 'face_to_face', 'other'] | None = None

    @field_validator('subject', 'description')
    @classmethod
    def trim_text(cls, value):
        return value.strip() or None if value is not None else None


class TicketResolve(BaseModel):
    model_config = ConfigDict(extra='forbid')

    root_cause_code_id: int = Field(ge=1)
    resolution_code_id: int = Field(ge=1)
    resolution_detail: str = Field(min_length=1, max_length=20000)

    @field_validator('resolution_detail')
    @classmethod
    def trim_resolution_detail(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError('resolution_detail must not be blank')
        return value


class SlaMetric(BaseModel):
    target_seconds: int
    elapsed_seconds: int
    remaining_seconds: int
    finished: bool
    breached: bool


class SlaMeasurement(BaseModel):
    first_response: SlaMetric
    resolution: SlaMetric
    paused: bool
    remaining_seconds: int | None
    remaining_ratio: float | None
    breached: bool


class TicketOut(BaseModel):
    team_id: int | None = None
    # Display names for the case page; only filled by GET /tickets/{id}.
    labels: dict[str, str | None] | None = None
    sla: SlaMeasurement | None = None
    sla_breached: bool = False
    sla_breach_reason: str | None = None
    pending_customer_reason: str | None = None
    source_url: str | None = None
    browser_device: str | None = None
    exam_or_course_context: str | None = None
    model_config = ConfigDict(from_attributes=True)
    id: int
    ticket_no: str | None
    status: str
    subject: str | None
    description: str | None
    channel: str | None
    organization_id: int | None
    contact_id: int | None
    department_id: int | None
    course_or_exam_id: int | None
    product_instance_id: int | None
    module_id: int | None
    category_id: int | None
    symptom_id: int | None
    service_stage_id: int | None
    ticket_type_id: int | None
    owner_id: int | None
    assignee_id: int | None
    created_by_id: int
    master_ticket_id: int | None = None
    reported_at: datetime
    created_at: datetime
    sla_policy_id: int | None
    is_exam_window: bool
    severity: str | None
    impact_scope: str | None = None
    severity_overridden_reason: str | None = None
    root_cause_detail: str | None = None
    current_tier: int | None
    root_cause_code_id: int | None
    resolution_code_id: int | None
    resolution_detail: str | None
    resolved_at: datetime | None

    @field_validator('reported_at', 'created_at')
    @classmethod
    def utc_offset(cls, value):
        from datetime import timezone
        return value.replace(tzinfo=timezone.utc) if value.utcoffset() is None else value
