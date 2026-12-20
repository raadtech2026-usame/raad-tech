"""HTTP surface of the `fleet_device` module (C3) — Phase 7.4. `vehicles_router` mounts at
`/api/v1/vehicles`, `devices_router` at `/api/v1/devices`, `device_inventory_router` at
`/api/v1/device-inventory` (ADR-0018) (`interfaces/http/api_v1.py`).

Thin controllers only (Backend LLD §16.2): parse the request DTO, call exactly one
application-service method, return the response DTO. No business logic, no repository/
SQLAlchemy access, no aggregate manipulation — every error raised by the application/domain
layers already maps to the standard `ErrorEnvelope` via the global exception handlers.
Mirrors `iam`/`organization.api.routers`'s shape exactly. `require_permission` now resolves for
real (Database Design §4.4's `role_permissions` matrix, ADR-0004) — no longer a guaranteed
`NotImplementedError` placeholder.

**`GET /vehicles` / `GET /devices` (list) — added under the Backend Stabilization phase.**
Previously deferred here for the same reason this paragraph used to give: no listing use-case/
repository method existed, and API Contracts §4.2's role column requires scope-filtering
("+RAAD in scope"), which needed `effective_org_scope` — itself pending at the time.
`ScopeResolver` (ADR-0005) is now real, and `list_vehicles`/`list_devices` now exist
(`application/services.py`) — but **neither list route is itself scope-filtered yet**, the same
system-wide, already-flagged gap every other `list_all()`-backed endpoint in this codebase
carries (CLAUDE.md's "Known gaps"). Same addition, same reasoning, as `GET /users` and
`GET /organizations`/`GET /regions`. Both routes are now also paginated/filterable/sortable per
§7/§8 (Tier 2 pagination phase), mirroring `iam`/`organization`'s identical shape exactly —
`GET /devices`'s whitelist deliberately excludes `sim_msisdn` (PII, masked in logs per
`application/queries.py`'s own docstring).

**`GET /vehicles/{vehicle_id}/device-assignment` — added under ADR-0027.** Resolves the
vehicle's active `DeviceAssignment` (reusing the existing `DeviceAssignmentResponse` schema,
previously returned only by the three write routes below), the read a device-centric vehicle
operations view (GPS + video from one selected vehicle) needs. Gated by
`fleet_device.devices.read`; see the route's own docstring and ADR-0027 for the full
scope-safety reasoning (the vehicle is resolved via the existing scoped lookup before the
assignment lookup runs). `DeviceResponse` also gained `is_online` (ADR-0027 Change 2, same ADR)
— no new route needed for that half, it rides on the existing `GET /devices`/`GET /devices/{id}`.

**Endpoints deliberately not implemented** (documented, not silently dropped):
- `DELETE /vehicles/{id}` / `DELETE /devices/{id}` (uniform-CRUD soft delete, §4 preamble) —
  neither aggregate has soft-delete behavior in the domain (Database Design §9 keeps soft
  delete and business status separate concepts); same deferral as `DELETE /users` (5.4).
- `GET /devices/{id}/status` (connectivity, online/offline) — **approved route, not yet
  implementable**: connectivity is device-plane runtime state (Phase 2 §21.1), owned by the
  JT808 service's session manager, with `devices.last_seen_at` as a durable mirror written by
  a `DeviceOnline`/`DeviceOffline` event consumer. Neither the JT808 service nor that
  consumer exists yet, so `last_seen_at` is always NULL — an endpoint would report every
  device "offline"/unknown, a misleading answer for a safety-relevant surface (flutter rule
  #6's honesty principle applies platform-wide). Implemented alongside the device-plane
  phases instead.
- **Camera registration has an application use-case but no approved endpoint** — API
  Contracts §4.2 lists no camera route, so none is exposed (routes are contract-driven, not
  capability-driven). `RegisterCameraCommand` stays reachable for the future contract
  revision or provisioning flow that documents it.
- **No `GET /device-inventory` / `GET /device-inventory/{id}`** — ADR-0018 §2 documents only
  the two `POST` routes this file implements; same contract-driven-not-capability-driven
  posture as camera registration, immediately above. A real, flagged usability gap this
  creates: RAAD staff has no way to browse in-stock inventory before allocating from it —
  `POST /device-inventory/{id}/allocate` requires already knowing an `inventory_item_id`.
  Deferred to a future ADR-0018 amendment or contract revision, not silently invented around.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from raad.core.errors.exceptions import NotFoundError, ValidationError
from raad.core.pagination import FilterCondition, OffsetPageRequest, SortSpec
from raad.core.security.permissions import Permission
from raad.core.tenancy.principal import Principal
from raad.interfaces.http.deps import (
    get_filter_conditions,
    get_offset_page_request,
    get_search_query,
    get_sort_params,
    require_permission,
)
from raad.interfaces.http.pagination import OffsetPageResponse, to_offset_page_response
from raad.modules.fleet_device.api.deps import (
    get_device_inventory_service,
    get_device_service,
    get_fleet_device_uow,
    get_vehicle_service,
)
from raad.modules.fleet_device.api.schemas import (
    AllocateDeviceInventoryItemRequest,
    AssignDeviceRequest,
    CameraResponse,
    DeviceAssignmentResponse,
    DeviceInventoryItemResponse,
    DeviceResponse,
    ReassignDeviceRequest,
    ReceiveDeviceInventoryItemRequest,
    RegisterDeviceRequest,
    RegisterVehicleRequest,
    TrackingStatusResponse,
    UpdateDeviceRequest,
    UpdateVehicleRequest,
    VehicleResponse,
)
from raad.modules.fleet_device.application.commands import (
    ActivateDeviceCommand,
    ActivateVehicleCommand,
    AllocateDeviceInventoryItemCommand,
    AssignDeviceToVehicleCommand,
    DeactivateVehicleCommand,
    MarkVehicleUnderMaintenanceCommand,
    ReactivateDeviceCommand,
    ReassignDeviceCommand,
    ReceiveDeviceInventoryItemCommand,
    RegisterDeviceCommand,
    RegisterVehicleCommand,
    RetireDeviceCommand,
    SuspendDeviceCommand,
    UnassignDeviceCommand,
    UpdateDeviceDetailsCommand,
    UpdateVehicleDetailsCommand,
)
from raad.modules.fleet_device.application.ports import FleetDeviceUnitOfWork
from raad.modules.fleet_device.application.queries import (
    DeviceAssignmentDTO,
    DeviceDTO,
    DeviceInventoryItemDTO,
    GetDeviceByIdQuery,
    GetVehicleByIdQuery,
    ListDevicesQuery,
    ListVehiclesQuery,
    VehicleDTO,
)
from raad.modules.fleet_device.application.services import (
    DeviceApplicationService,
    DeviceInventoryApplicationService,
    VehicleApplicationService,
)

vehicles_router = APIRouter()
devices_router = APIRouter()
device_inventory_router = APIRouter()


def _vehicle_dto_to_response(vehicle: VehicleDTO) -> VehicleResponse:
    return VehicleResponse(
        id=vehicle.id,
        organization_id=vehicle.organization_id,
        plate_no=vehicle.plate_no,
        label=vehicle.label,
        capacity=vehicle.capacity,
        status=vehicle.status,
        created_at=vehicle.created_at,
        updated_at=vehicle.updated_at,
        vehicle_type=vehicle.vehicle_type,
        service_mode=vehicle.service_mode,
        tracking_status=(
            TrackingStatusResponse(last_seen_at=vehicle.tracking_status.last_seen_at)
            if vehicle.tracking_status is not None
            else None
        ),
    )


def _device_dto_to_response(device: DeviceDTO) -> DeviceResponse:
    return DeviceResponse(
        id=device.id,
        organization_id=device.organization_id,
        terminal_id=device.terminal_id,
        model=device.model,
        vendor=device.vendor,
        sim_msisdn=device.sim_msisdn,
        imei=device.imei,
        iccid=device.iccid,
        serial_number=device.serial_number,
        lifecycle_state=device.lifecycle_state,
        last_seen_at=device.last_seen_at,
        is_online=device.is_online,
        created_at=device.created_at,
        updated_at=device.updated_at,
        cameras=[
            CameraResponse(
                id=camera.id,
                channel_no=camera.channel_no,
                position=camera.position,
                label=camera.label,
                video_signal=camera.video_signal,
                video_signal_reported_at=camera.video_signal_reported_at,
            )
            for camera in device.cameras
        ],
        inventory_id=device.inventory_id,
    )


def _assignment_dto_to_response(
    assignment: DeviceAssignmentDTO,
) -> DeviceAssignmentResponse:
    return DeviceAssignmentResponse(
        id=assignment.id,
        organization_id=assignment.organization_id,
        device_id=assignment.device_id,
        vehicle_id=assignment.vehicle_id,
        assigned_by=assignment.assigned_by,
        assigned_at=assignment.assigned_at,
        unassigned_at=assignment.unassigned_at,
        is_active=assignment.is_active,
    )


def _inventory_item_dto_to_response(
    item: DeviceInventoryItemDTO,
) -> DeviceInventoryItemResponse:
    return DeviceInventoryItemResponse(
        id=item.id,
        serial_number=item.serial_number,
        imei=item.imei,
        iccid=item.iccid,
        model=item.model,
        vendor=item.vendor,
        state=item.state,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


# --- Vehicles -------------------------------------------------------------------------


@vehicles_router.get(
    "",
    response_model=OffsetPageResponse[VehicleResponse],
    status_code=status.HTTP_200_OK,
    summary="List vehicles",
    description=(
        "Org Admin (+RAAD in scope) (API Contracts §4.2). Not yet scope-filtered — see this "
        "file's module docstring. Paginated/filterable/sortable per §7/§8: `?page&page_size`, "
        "`?filter[field]=value`, `?sort=field`, `?q=`."
    ),
)
async def list_vehicles(
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.vehicles.read"))
    ),
    vehicle_service: VehicleApplicationService = Depends(get_vehicle_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
    page_request: OffsetPageRequest = Depends(get_offset_page_request),
    sort: list[SortSpec] = Depends(get_sort_params),
    filters: list[FilterCondition] = Depends(get_filter_conditions),
    search: str | None = Depends(get_search_query),
) -> OffsetPageResponse[VehicleResponse]:
    page = await vehicle_service.list_vehicles(
        ListVehiclesQuery(
            page_request=page_request, sort=sort, filters=filters, search=search
        ),
        uow=uow,
    )
    return to_offset_page_response(page, _vehicle_dto_to_response)


@vehicles_router.post(
    "",
    response_model=VehicleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new vehicle",
    description=(
        "Org Admin (+RAAD in scope) (API Contracts §4.2). Authorization uses "
        "`require_permission`, resolving against the real seeded RBAC permission matrix "
        "(ADR-0004), matching `iam`/`organization`'s posture."
    ),
)
async def register_vehicle(
    body: RegisterVehicleRequest,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.vehicles.create"))
    ),
    vehicle_service: VehicleApplicationService = Depends(get_vehicle_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> VehicleResponse:
    command = RegisterVehicleCommand(
        organization_id=body.organization_id,
        plate_no=body.plate_no,
        label=body.label,
        capacity=body.capacity,
        vehicle_type=body.vehicle_type,
        service_mode=body.service_mode,
        actor=principal,
    )
    vehicle = await vehicle_service.register_vehicle(command, uow=uow)
    return _vehicle_dto_to_response(vehicle)


@vehicles_router.get(
    "/{vehicle_id}",
    response_model=VehicleResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a vehicle by id",
    description=(
        "Org Admin (+RAAD in scope) (API Contracts §4.2/§4 uniform CRUD). Authorization "
        "resolves against the real seeded RBAC permission matrix — see `register_vehicle`'s "
        "note."
    ),
)
async def get_vehicle(
    vehicle_id: str,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.vehicles.read"))
    ),
    vehicle_service: VehicleApplicationService = Depends(get_vehicle_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> VehicleResponse:
    vehicle = await vehicle_service.get_vehicle_by_id(
        GetVehicleByIdQuery(vehicle_id=vehicle_id), uow=uow
    )
    return _vehicle_dto_to_response(vehicle)


@vehicles_router.get(
    "/{vehicle_id}/device-assignment",
    response_model=DeviceAssignmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a vehicle's active device assignment",
    description=(
        "ADR-0027 — resolves the vehicle's currently active Device/MDVR assignment: the one "
        "physical source of both JT808 GPS and JT1078 video for this vehicle. Gated by "
        "`fleet_device.devices.read` (not `.vehicles.read` — the payload is device data, "
        "matching ADR-0018's own precedent). The vehicle is resolved via the existing, "
        "already-scoped vehicle lookup before the assignment lookup runs, so a nonexistent "
        "vehicle, an out-of-scope vehicle, and a vehicle with no active device assignment all "
        "404 identically — no distinguishing disclosure between them."
    ),
)
async def get_vehicle_device_assignment(
    vehicle_id: str,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.devices.read"))
    ),
    vehicle_service: VehicleApplicationService = Depends(get_vehicle_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceAssignmentResponse:
    assignment = await vehicle_service.get_active_device_assignment_for_vehicle(
        vehicle_id, uow=uow
    )
    if assignment is None:
        raise NotFoundError(f"No active device assignment for vehicle {vehicle_id}.")
    return _assignment_dto_to_response(assignment)


@vehicles_router.patch(
    "/{vehicle_id}",
    response_model=VehicleResponse,
    status_code=status.HTTP_200_OK,
    summary="Update vehicle details or status",
    description=(
        "Org Admin (+RAAD in scope) (API Contracts §4.2/§4 uniform CRUD). Supports partial "
        "updates to plate number, label, capacity, or lifecycle status. Authorization resolves "
        "against the real seeded RBAC permission matrix "
        "— see `register_vehicle`'s note."
    ),
)
async def update_vehicle(
    vehicle_id: str,
    body: UpdateVehicleRequest,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.vehicles.update"))
    ),
    vehicle_service: VehicleApplicationService = Depends(get_vehicle_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> VehicleResponse:
    detail_fields = {"plate_no", "label", "capacity", "vehicle_type", "service_mode"}
    detail_requested = bool(body.model_fields_set & detail_fields)
    if detail_requested:
        if body.status is not None:
            raise ValidationError(
                "Update vehicle details and status in separate requests.",
                details={"fields": ["status", "plate_no", "label", "capacity"]},
            )
        if "plate_no" in body.model_fields_set and body.plate_no is None:
            raise ValidationError("'plate_no' cannot be null.", details={"fields": ["plate_no"]})
        vehicle = await vehicle_service.update_vehicle_details(
            UpdateVehicleDetailsCommand(
                vehicle_id=vehicle_id,
                plate_no=body.plate_no,
                label=body.label,
                capacity=body.capacity,
                update_label="label" in body.model_fields_set,
                update_capacity="capacity" in body.model_fields_set,
                vehicle_type=body.vehicle_type,
                service_mode=body.service_mode,
                actor=principal,
            ),
            uow=uow,
        )
        return _vehicle_dto_to_response(vehicle)

    if body.status is None:
        raise ValidationError(
            "'status' must be provided.", details={"fields": ["status"]}
        )

    if body.status == "active":
        vehicle = await vehicle_service.activate_vehicle(
            ActivateVehicleCommand(vehicle_id=vehicle_id, actor=principal), uow=uow
        )
    elif body.status == "inactive":
        vehicle = await vehicle_service.deactivate_vehicle(
            DeactivateVehicleCommand(vehicle_id=vehicle_id, actor=principal), uow=uow
        )
    elif body.status == "maintenance":
        vehicle = await vehicle_service.mark_vehicle_under_maintenance(
            MarkVehicleUnderMaintenanceCommand(vehicle_id=vehicle_id, actor=principal),
            uow=uow,
        )
    else:
        raise ValidationError(
            f"Unsupported status: {body.status!r}", details={"field": "status"}
        )

    return _vehicle_dto_to_response(vehicle)


# --- Devices --------------------------------------------------------------------------


@devices_router.get(
    "",
    response_model=OffsetPageResponse[DeviceResponse],
    status_code=status.HTTP_200_OK,
    summary="List devices",
    description=(
        "Org Admin / Support (API Contracts §4.2). Not yet scope-filtered — see this file's "
        "module docstring. Paginated/filterable/sortable per §7/§8: `?page&page_size`, "
        "`?filter[field]=value`, `?sort=field`, `?q=`. `sim_msisdn` is never a whitelisted "
        "field (PII)."
    ),
)
async def list_devices(
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.devices.read"))
    ),
    device_service: DeviceApplicationService = Depends(get_device_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
    page_request: OffsetPageRequest = Depends(get_offset_page_request),
    sort: list[SortSpec] = Depends(get_sort_params),
    filters: list[FilterCondition] = Depends(get_filter_conditions),
    search: str | None = Depends(get_search_query),
) -> OffsetPageResponse[DeviceResponse]:
    page = await device_service.list_devices(
        ListDevicesQuery(
            page_request=page_request, sort=sort, filters=filters, search=search
        ),
        uow=uow,
    )
    return to_offset_page_response(page, _device_dto_to_response)


@devices_router.post(
    "",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new device",
    description=(
        "Org Admin / Support (API Contracts §4.2). Authorization resolves against the real "
        "seeded RBAC permission matrix — see `register_vehicle`'s note."
    ),
)
async def register_device(
    body: RegisterDeviceRequest,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.devices.create"))
    ),
    device_service: DeviceApplicationService = Depends(get_device_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceResponse:
    command = RegisterDeviceCommand(
        organization_id=body.organization_id,
        terminal_id=body.terminal_id,
        model=body.model,
        vendor=body.vendor,
        sim_msisdn=body.sim_msisdn,
        imei=body.imei,
        iccid=body.iccid,
        serial_number=body.serial_number,
        actor=principal,
    )
    device = await device_service.register_device(command, uow=uow)
    return _device_dto_to_response(device)


@devices_router.get(
    "/{device_id}",
    response_model=DeviceResponse,
    status_code=status.HTTP_200_OK,
    summary="Get a device by id",
    description=(
        "Org Admin / Support (API Contracts §4.2/§4 uniform CRUD). Authorization resolves "
        "against the real seeded RBAC permission matrix — see `register_vehicle`'s note."
    ),
)
async def get_device(
    device_id: str,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.devices.read"))
    ),
    device_service: DeviceApplicationService = Depends(get_device_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceResponse:
    device = await device_service.get_device_by_id(
        GetDeviceByIdQuery(device_id=device_id), uow=uow
    )
    return _device_dto_to_response(device)


@devices_router.patch(
    "/{device_id}",
    response_model=DeviceResponse,
    status_code=status.HTTP_200_OK,
    summary="Update a device's lifecycle state",
    description=(
        "Org Admin / Support (API Contracts §4.2: 'lifecycle state'). Limited to the "
        "transitions the Application layer exposes via PATCH — see `UpdateDeviceRequest`'s "
        "docstring; activation and assignment have their own approved behavioral routes. "
        "Authorization resolves against the real seeded RBAC permission matrix — see "
        "`register_vehicle`'s note."
    ),
)
async def update_device(
    device_id: str,
    body: UpdateDeviceRequest,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.devices.update"))
    ),
    device_service: DeviceApplicationService = Depends(get_device_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceResponse:
    metadata_fields = (
        body.terminal_id,
        body.model,
        body.vendor,
        body.sim_msisdn,
        body.imei,
        body.iccid,
    )

    if body.lifecycle_state is not None and any(f is not None for f in metadata_fields):
        raise ValidationError(
            "'lifecycle_state' and the metadata fields (terminal_id/model/vendor/"
            "sim_msisdn/imei/iccid) cannot be set in the same request — send two separate "
            "PATCH calls.",
            details={"field": "lifecycle_state"},
        )

    if body.lifecycle_state is not None:
        if body.lifecycle_state == "suspended":
            device = await device_service.suspend_device(
                SuspendDeviceCommand(device_id=device_id, actor=principal), uow=uow
            )
        elif body.lifecycle_state == "activated":
            device = await device_service.reactivate_device(
                ReactivateDeviceCommand(device_id=device_id, actor=principal), uow=uow
            )
        elif body.lifecycle_state == "retired":
            device = await device_service.retire_device(
                RetireDeviceCommand(device_id=device_id, actor=principal), uow=uow
            )
        else:
            raise ValidationError(
                f"Unsupported lifecycle_state: {body.lifecycle_state!r} — 'assigned' is set "
                "only via the assignment routes; initial activation is POST "
                "/devices/{id}/activate.",
                details={"field": "lifecycle_state"},
            )
    elif any(f is not None for f in metadata_fields):
        device = await device_service.update_device_details(
            UpdateDeviceDetailsCommand(
                device_id=device_id,
                terminal_id=body.terminal_id,
                model=body.model,
                vendor=body.vendor,
                sim_msisdn=body.sim_msisdn,
                imei=body.imei,
                iccid=body.iccid,
                actor=principal,
            ),
            uow=uow,
        )
    else:
        raise ValidationError(
            "At least one of 'lifecycle_state', 'terminal_id', 'model', 'vendor', "
            "'sim_msisdn', 'imei', or 'iccid' must be provided.",
            details={"fields": ["lifecycle_state"]},
        )

    return _device_dto_to_response(device)


@devices_router.post(
    "/{device_id}/activate",
    response_model=DeviceResponse,
    status_code=status.HTTP_200_OK,
    summary="Activate a registered device",
    description=(
        "Support/Org Admin — Registered→Activated (API Contracts §4.2 verbatim). "
        "Authorization resolves against the real seeded RBAC permission matrix — see "
        "`register_vehicle`'s note."
    ),
)
async def activate_device(
    device_id: str,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.devices.activate"))
    ),
    device_service: DeviceApplicationService = Depends(get_device_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceResponse:
    device = await device_service.activate_device(
        ActivateDeviceCommand(device_id=device_id, actor=principal), uow=uow
    )
    return _device_dto_to_response(device)


@devices_router.post(
    "/{device_id}/assign",
    response_model=DeviceAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Assign a device to a vehicle",
    description=(
        "Org Admin — body `{vehicle_id}` → creates the active `device_assignment` "
        "(API Contracts §4.2 verbatim; one active binding per device & per vehicle, "
        "Phase 2 §19). Authorization resolves against the real seeded RBAC permission "
        "matrix — see `register_vehicle`'s note."
    ),
)
async def assign_device(
    device_id: str,
    body: AssignDeviceRequest,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.devices.assign"))
    ),
    device_service: DeviceApplicationService = Depends(get_device_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceAssignmentResponse:
    assignment = await device_service.assign_device_to_vehicle(
        AssignDeviceToVehicleCommand(
            device_id=device_id, vehicle_id=body.vehicle_id, actor=principal
        ),
        uow=uow,
    )
    return _assignment_dto_to_response(assignment)


@devices_router.post(
    "/{device_id}/reassign",
    response_model=DeviceAssignmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Reassign a device to a different vehicle",
    description=(
        "Org Admin — closes the prior active assignment, opens a new one (API Contracts "
        "§4.2 verbatim; Phase 2 §19.2, emits `DeviceReassigned`). Authorization resolves "
        "against the real seeded RBAC permission matrix — see `register_vehicle`'s note."
    ),
)
async def reassign_device(
    device_id: str,
    body: ReassignDeviceRequest,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.devices.reassign"))
    ),
    device_service: DeviceApplicationService = Depends(get_device_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceAssignmentResponse:
    assignment = await device_service.reassign_device(
        ReassignDeviceCommand(
            device_id=device_id, new_vehicle_id=body.vehicle_id, actor=principal
        ),
        uow=uow,
    )
    return _assignment_dto_to_response(assignment)


@devices_router.post(
    "/{device_id}/unassign",
    response_model=DeviceAssignmentResponse,
    status_code=status.HTTP_200_OK,
    summary="Unassign a device from its vehicle",
    description=(
        "Org Admin (API Contracts §4.2 verbatim). Closes the active assignment; the device "
        "returns to `activated`. Authorization resolves against the real seeded RBAC "
        "permission matrix — see `register_vehicle`'s note."
    ),
)
async def unassign_device(
    device_id: str,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.devices.unassign"))
    ),
    device_service: DeviceApplicationService = Depends(get_device_service),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceAssignmentResponse:
    assignment = await device_service.unassign_device(
        UnassignDeviceCommand(device_id=device_id, actor=principal), uow=uow
    )
    return _assignment_dto_to_response(assignment)


# --- Device inventory (ADR-0018) -------------------------------------------------------


@device_inventory_router.post(
    "",
    response_model=DeviceInventoryItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Receive new device stock into the platform inventory",
    description=(
        "RAAD-only (founder/support_staff) — ADR-0018 §2. Supplier → RAAD receives new "
        "hardware into `device_inventory`, a platform-scoped pre-tenant pool (no "
        "organization_id) — not yet assigned to any Organization."
    ),
)
async def receive_device_inventory_item(
    body: ReceiveDeviceInventoryItemRequest,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.device_inventory.create"))
    ),
    device_inventory_service: DeviceInventoryApplicationService = Depends(
        get_device_inventory_service
    ),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceInventoryItemResponse:
    command = ReceiveDeviceInventoryItemCommand(
        serial_number=body.serial_number,
        imei=body.imei,
        iccid=body.iccid,
        model=body.model,
        vendor=body.vendor,
        actor=principal,
    )
    item = await device_inventory_service.receive_device_inventory_item(command, uow=uow)
    return _inventory_item_dto_to_response(item)


@device_inventory_router.post(
    "/{inventory_item_id}/allocate",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Allocate an inventory item to an Organization",
    description=(
        "RAAD-only (founder/support_staff) — ADR-0018 §2. Body `{organization_id}` only. "
        "Transitions the inventory item to `allocated` and creates the resulting `devices` "
        "row in the same transaction, via the existing `Device.register()` factory — the "
        "response is that new device, not the inventory item."
    ),
)
async def allocate_device_inventory_item(
    inventory_item_id: str,
    body: AllocateDeviceInventoryItemRequest,
    principal: Principal = Depends(
        require_permission(Permission("fleet_device.device_inventory.allocate"))
    ),
    device_inventory_service: DeviceInventoryApplicationService = Depends(
        get_device_inventory_service
    ),
    uow: FleetDeviceUnitOfWork = Depends(get_fleet_device_uow),
) -> DeviceResponse:
    command = AllocateDeviceInventoryItemCommand(
        inventory_item_id=inventory_item_id,
        organization_id=body.organization_id,
        actor=principal,
    )
    device = await device_inventory_service.allocate_device_inventory_item(command, uow=uow)
    return _device_dto_to_response(device)
