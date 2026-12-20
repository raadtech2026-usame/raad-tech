"""HTTP request/response DTOs for `fleet_device` (Backend LLD §16; API Contracts §4.2).
Pydantic models are transport-only — the boundary at which JSON becomes/comes-from the
application layer's plain-dataclass commands/DTOs. No business logic lives here; routers do
that translation (`routers.py`), never the schemas themselves. Mirrors
`iam`/`organization.api.schemas`'s shape exactly.

`status`/`lifecycle_state`/`position` are transported as the approved lower-case snake_case
strings (Database Design §5), matching `fleet_device.domain.value_objects`' enum values
one-for-one — no case-folding translation is needed.

`organization_id` appears in the register requests following `iam.CreateUserRequest`'s
precedent; constraining an Org Admin to their own organization is the pending tenant/scope
authorization layer's job (`require_permission` + `effective_org_scope`), not a schema rule.
"""

from __future__ import annotations

from datetime import datetime

from typing import Literal

from pydantic import BaseModel, Field

# --- Vehicle ------------------------------------------------------------------------------


class TrackingStatusResponse(BaseModel):
    """The only device-derived data `VehicleResponse` ever carries (Device Domain Overhaul
    architecture review) — no `device_id`/`terminal_id`/hardware identifier, by construction.
    See `application/queries.TrackingStatusDTO`'s own docstring for why this is `last_seen_at`
    only, no derived `is_connected` boolean."""

    last_seen_at: datetime | None


class VehicleResponse(BaseModel):
    id: str
    organization_id: str
    plate_no: str
    label: str | None
    capacity: int | None
    status: str
    created_at: datetime
    updated_at: datetime
    #: ADR-0070: `school_bus`/`minibus`/`van`/`car`, and how the vehicle earns:
    #: `monthly_students` (Parent Invoices) or `daily_fare` (a fixed fare every working day).
    vehicle_type: str = "school_bus"
    service_mode: str = "monthly_students"
    #: `None` on `GET /vehicles` (list) and whenever no active device is assigned; populated
    #: only on `GET /vehicles/{id}` — see `VehicleApplicationService.get_vehicle_by_id`'s
    #: docstring for why (avoids an N+1 device lookup per list page).
    tracking_status: TrackingStatusResponse | None = None


class RegisterVehicleRequest(BaseModel):
    organization_id: str
    plate_no: str
    label: str | None = None
    capacity: int | None = None
    vehicle_type: str | None = Field(default=None, pattern="^(school_bus|minibus|van|car)$")
    service_mode: str | None = Field(default=None, pattern="^(monthly_students|daily_fare)$")


class UpdateVehicleRequest(BaseModel):
    """Partial update, limited to the transitions the Application layer actually exposes
    (`VehicleApplicationService` has `activate_vehicle`/`deactivate_vehicle`/
    `mark_vehicle_under_maintenance`, no generic field-editing use-case) — `status`
    (`"active"`/`"inactive"`/`"maintenance"`, mapped to the matching command). At least one
    field must be given."""

    status: str | None = None
    plate_no: str | None = None
    label: str | None = None
    capacity: int | None = None
    vehicle_type: str | None = Field(default=None, pattern="^(school_bus|minibus|van|car)$")
    service_mode: str | None = Field(default=None, pattern="^(monthly_students|daily_fare)$")


# --- Device -------------------------------------------------------------------------------


class CameraResponse(BaseModel):
    id: str
    channel_no: int
    position: str
    label: str | None
    #: ADR-0046 §1: `present`/`absent`/`unknown`, from the terminal's own video-signal-loss
    #: report. `absent` = no camera connected on this channel (or its cable is cut).
    video_signal: Literal["present", "absent", "unknown"] = "unknown"
    video_signal_reported_at: datetime | None = None


class DeviceResponse(BaseModel):
    id: str
    organization_id: str
    terminal_id: str
    model: str | None
    vendor: str | None
    sim_msisdn: str | None
    imei: str | None
    iccid: str | None
    serial_number: str | None
    lifecycle_state: str
    last_seen_at: datetime | None
    #: ADR-0027 Change 2: mirrors `Device.is_online` (ADR-0020) — read directly, never a second
    #: source of truth.
    is_online: bool
    created_at: datetime
    updated_at: datetime
    cameras: list[CameraResponse]
    #: ADR-0018: set only for a device created via `POST /device-inventory/{id}/allocate`.
    inventory_id: str | None = None


class RegisterDeviceRequest(BaseModel):
    organization_id: str
    terminal_id: str
    model: str | None = None
    vendor: str | None = None
    sim_msisdn: str | None = None
    imei: str | None = None
    iccid: str | None = None
    serial_number: str | None = None


class UpdateDeviceRequest(BaseModel):
    """Partial update, two independent branches — a request uses exactly one, never both.

    **Lifecycle branch:** `lifecycle_state` ∈ `"activated"` (Suspended→Activated, i.e.
    reactivate), `"suspended"`, `"retired"` — the safe, event-driven "delete" for a device
    (Phase 2 §19.2 has no hard-delete edge; `retired` is terminal). `Registered→Activated` has
    its own approved behavioral route (`POST /devices/{id}/activate`, API Contracts §4.2), and
    `"assigned"` is never set directly — only via the assignment routes.

    **Metadata branch:** `terminal_id`/`model`/`vendor`/`sim_msisdn`/`imei`/`iccid` — a device
    correction, most importantly `terminal_id` (a mis-entered/incorrectly-padded JT/T 808
    identity), which is why this must go through the application service rather than a direct
    field write: see `UpdateDeviceDetailsCommand`'s own docstring for exactly why. `None` for
    any of these means "leave unchanged," the same convention `UpdateCameraRequest` already
    uses — to clear `model`/`vendor`, pass `""`.

    At least one field, from either branch, must be given."""

    lifecycle_state: str | None = None
    terminal_id: str | None = None
    model: str | None = None
    vendor: str | None = None
    sim_msisdn: str | None = None
    imei: str | None = None
    iccid: str | None = None


# --- Device ↔ Vehicle assignment ----------------------------------------------------------


class AssignDeviceRequest(BaseModel):
    """API Contracts §4.2: `POST /devices/{id}/assign` — body `{vehicle_id}`."""

    vehicle_id: str


class ReassignDeviceRequest(BaseModel):
    """API Contracts §4.2: `POST /devices/{id}/reassign` — closes prior, opens new
    (Phase 2 §19)."""

    vehicle_id: str


class DeviceAssignmentResponse(BaseModel):
    id: str
    organization_id: str
    device_id: str
    vehicle_id: str
    assigned_by: str | None
    assigned_at: datetime
    unassigned_at: datetime | None
    is_active: bool


# --- Device inventory (ADR-0018) -----------------------------------------------------------


class DeviceInventoryItemResponse(BaseModel):
    id: str
    serial_number: str
    imei: str | None
    iccid: str | None
    model: str | None
    vendor: str | None
    state: str
    created_at: datetime
    updated_at: datetime


class ReceiveDeviceInventoryItemRequest(BaseModel):
    """ADR-0018 §2: `POST /device-inventory`."""

    serial_number: str
    imei: str | None = None
    iccid: str | None = None
    model: str | None = None
    vendor: str | None = None


class AllocateDeviceInventoryItemRequest(BaseModel):
    """ADR-0018 §2: `POST /device-inventory/{id}/allocate` — body `{organization_id}` only."""

    organization_id: str
