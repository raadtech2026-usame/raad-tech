"""`/me/*` self-service routes for the mobile app (ADR-0061).

Self-scoped like ADR-0023's `/me` routes: `Depends(get_current_user)` only, no permission, and
no parameter that names a parent, driver, staff member or student. The one path id a route
takes (`trip_id`, an unavailability id) is checked for ownership in the service and answers
404 when it is someone else's.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, time
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field

from raad.core.di.container import Container
from raad.core.tenancy.principal import Principal
from raad.interfaces.http.deps import get_container, get_current_user
from raad.modules.transport_ops.api.deps import get_transport_ops_uow
from raad.modules.transport_ops.application.ports import TransportOpsUnitOfWork
from raad.modules.transport_ops.application.self_service import (
    DriverEnrollChildInput,
    SelfServiceApplicationService,
)

me_transport_router = APIRouter()


def get_self_service(container: Container = Depends(get_container)) -> SelfServiceApplicationService:
    return container.resolve(SelfServiceApplicationService)


# ---- wire shapes ------------------------------------------------------------------------------


class MyVehicleResponse(BaseModel):
    id: str
    plate_no: str
    label: str | None = None


class MyTripStudentResponse(BaseModel):
    student_id: str
    full_name: str


class MyTripResponse(BaseModel):
    id: str
    trip_type: str
    status: str
    scheduled_date: date
    planned_departure: time | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    cancelled_reason: str | None = None
    route_id: str
    route_name: str | None = None
    vehicle: MyVehicleResponse | None = None
    is_cover: bool = False
    students: list[MyTripStudentResponse] = Field(default_factory=list)


class MyStopResponse(BaseModel):
    id: str
    name: str
    latitude: float
    longitude: float
    sequence_no: int


class MyCrewMemberResponse(BaseModel):
    full_name: str
    role_name: str | None = None
    is_me: bool
    is_substitute: bool


class MyPassengerResponse(BaseModel):
    student_id: str
    full_name: str
    pickup_stop_name: str | None = None
    dropoff_stop_name: str | None = None


class MyTripDetailResponse(BaseModel):
    trip: MyTripResponse
    stops: list[MyStopResponse]
    crew: list[MyCrewMemberResponse]
    passengers: list[MyPassengerResponse]


class MyAttendanceRecordResponse(BaseModel):
    id: str
    trip_id: str
    student_id: str
    vehicle_id: str | None = None
    route_id: str | None = None
    attendance_date: date
    status: str
    marked_at: datetime
    notes: str | None = None


class RecordAttendanceRequest(BaseModel):
    student_id: str
    status: str = "present"
    notes: str | None = None


class ReportStudentAbsenceRequest(BaseModel):
    attendance_date: date | None = None
    trip_id: str | None = None
    notes: str | None = None


class DriverAssignStudentStopRequest(BaseModel):
    student_id: str
    route_id: str
    latitude: float
    longitude: float
    stop_name: str | None = None
    geofence_radius_m: int = 500


class DriverAssignStudentStopResponse(BaseModel):
    stop_id: str
    stop_name: str
    route_id: str
    student_id: str
    latitude: float
    longitude: float
    geofence_radius_m: int
    assignment_id: str
    status: str


class DriverRouteOptionResponse(BaseModel):
    id: str
    name: str
    stop_count: int = 0
    stops: list[MyStopResponse] = Field(default_factory=list)


class DriverStudentOptionResponse(BaseModel):
    id: str
    full_name: str
    current_route_name: str | None = None
    current_stop_name: str | None = None
    vehicle_id: str | None = None
    vehicle_label: str | None = None
    parent_id: str | None = None
    parent_name: str | None = None
    parent_phone: str | None = None


class DriverParentLookupChildResponse(BaseModel):
    student_id: str
    full_name: str
    status: str
    vehicle_id: str | None = None
    vehicle_plate_no: str | None = None
    vehicle_label: str | None = None


class DriverParentLookupResponse(BaseModel):
    found: bool
    parent_id: str | None = None
    full_name: str | None = None
    phone: str | None = None
    alternate_phone: str | None = None
    address: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    existing_vehicle_ids: list[str] = Field(default_factory=list)
    existing_vehicle_labels: list[str] = Field(default_factory=list)
    children: list[DriverParentLookupChildResponse] = Field(default_factory=list)


class DriverEnrollChildRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=200)
    external_ref: str | None = Field(default=None, max_length=64)
    date_of_birth: date | None = None
    gender: Literal["male", "female", "other"] | None = None
    notes: str | None = Field(default=None, max_length=500)
    relationship: str | None = Field(default=None, max_length=40)
    is_primary: bool = False


class DriverEnrollStudentsRequest(BaseModel):
    vehicle_id: str | None = None
    route_id: str | None = None
    pickup_stop_id: str | None = None
    dropoff_stop_id: str | None = None
    existing_parent_id: str | None = None
    parent_full_name: str | None = Field(default=None, max_length=200)
    parent_email: str | None = None
    parent_phone: str | None = Field(default=None, max_length=32)
    parent_alternate_phone: str | None = Field(default=None, max_length=32)
    parent_address: str | None = Field(default=None, max_length=255)
    parent_emergency_contact_name: str | None = Field(default=None, max_length=200)
    parent_emergency_contact_phone: str | None = Field(default=None, max_length=32)
    parent_notes: str | None = Field(default=None, max_length=500)
    children: list[DriverEnrollChildRequest] = Field(..., min_length=1)
    note: str | None = Field(default=None, max_length=500)


class DriverRosterChangeItemResponse(BaseModel):
    id: str
    action_type: str
    approval_status: str
    vehicle_id: str
    vehicle_plate_no: str | None = None
    vehicle_label: str | None = None
    previous_vehicle_id: str | None = None
    student_id: str
    student_name: str
    parent_id: str | None = None
    parent_name: str | None = None
    parent_phone: str | None = None
    created_new_student: bool
    created_new_parent: bool
    note: str | None = None
    review_note: str | None = None
    created_at: datetime
    reviewed_at: datetime | None = None


class DriverEnrollStudentsResponse(BaseModel):
    parent_id: str
    parent_name: str
    created_new_parent: bool
    vehicle_id: str
    students: list[MyTripStudentResponse]
    changes: list[DriverRosterChangeItemResponse]


class DriverTransferCandidateResponse(BaseModel):
    student_id: str
    full_name: str
    status: str
    current_vehicle_id: str | None = None
    current_vehicle_label: str | None = None
    current_route_name: str | None = None
    parent_id: str | None = None
    parent_name: str | None = None
    parent_phone: str | None = None
    sibling_count: int = 0


class DriverTransferStudentRequest(BaseModel):
    student_id: str
    vehicle_id: str | None = None
    route_id: str | None = None
    pickup_stop_id: str | None = None
    dropoff_stop_id: str | None = None
    note: str | None = Field(default=None, max_length=500)


class DriverRemoveStudentRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class MyCrewResponse(BaseModel):
    vehicle: MyVehicleResponse
    members: list[MyCrewMemberResponse]


class MyDocumentResponse(BaseModel):
    id: str
    type_name: str
    number: str | None = None
    issued_on: date | None = None
    expires_on: date | None = None
    status: str
    days_left: int | None = None


class MyComplianceGapResponse(BaseModel):
    type_name: str
    reason: str
    expired_on: date | None = None
    blocks: bool


class MyComplianceExpiringResponse(BaseModel):
    type_name: str
    expires_on: date


class MyComplianceResponse(BaseModel):
    status: str
    is_blocked: bool
    gaps: list[MyComplianceGapResponse]
    expiring: list[MyComplianceExpiringResponse]


class MyDocumentsResponse(BaseModel):
    documents: list[MyDocumentResponse]
    compliance: MyComplianceResponse | None = None


class MyUnavailabilityResponse(BaseModel):
    id: str
    starts_on: date
    ends_on: date
    reason: str
    note: str | None = None
    is_withdrawn: bool
    is_covered: bool


class ReportUnavailabilityRequest(BaseModel):
    starts_on: date
    ends_on: date
    reason: Literal["sick", "personal", "training", "other"]
    note: str | None = Field(default=None, max_length=500)


class MyIncidentResponse(BaseModel):
    id: str
    category: str
    severity: str
    status: str
    occurred_at: datetime
    title: str
    description: str | None = None
    trip_id: str | None = None
    created_at: datetime
    closed_at: datetime | None = None


class ReportIncidentRequest(BaseModel):
    category: Literal[
        "accident",
        "breakdown",
        "medical",
        "behaviour",
        "near_miss",
        "delay",
        "student_left_behind",
        "other",
    ]
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    occurred_at: datetime | None = None
    trip_id: str | None = None


class CreateMyTripRequest(BaseModel):
    route_id: str
    trip_type: Literal["morning", "afternoon"] = "morning"
    scheduled_date: date | None = None
    vehicle_id: str | None = None


# ---- trips ------------------------------------------------------------------------------------


@me_transport_router.post(
    "/trips",
    response_model=MyTripResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and schedule a new trip by the calling driver",
    description="Allows a driver to schedule a morning or afternoon trip on a route.",
)
async def create_my_trip(
    body: CreateMyTripRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> MyTripResponse:
    trip = await service.create_my_trip(
        principal,
        route_id=body.route_id,
        trip_type=body.trip_type,
        scheduled_date=body.scheduled_date,
        vehicle_id=body.vehicle_id,
        uow=uow,
    )
    return MyTripResponse.model_validate(asdict(trip))


class PlanMyWeekRequest(BaseModel):
    route_id: str
    days: list[date] = Field(min_length=1, max_length=31)
    trip_types: list[str] = Field(default_factory=lambda: ["morning"], min_length=1, max_length=2)


@me_transport_router.post(
    "/trips/plan",
    summary="Plan several days of trips in one go (driver)",
    description=(
        "Each day and period is checked under the same rules the office plans under: not in the "
        "past, not on a closed day, one trip per bus and period, and the driver's blocking "
        "documents. The ones that pass are created; the rest come back with the reason."
    ),
)
async def plan_my_week(
    body: PlanMyWeekRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> dict:
    return await service.plan_my_week(
        principal,
        route_id=body.route_id,
        days=body.days,
        trip_types=body.trip_types,
        uow=uow,
    )


@me_transport_router.get(
    "/trips",
    response_model=list[MyTripResponse],
    summary="The caller's own trips (driver) or their children's trips (parent)",
    description=(
        "ADR-0061. Driver: trips they drive, default today to 7 days ahead. Parent: trips on "
        "each child's assigned bus and route, default 30 days back to 7 days ahead, each with "
        "the caller's own children who ride it. 404 for any other role."
    ),
)
async def list_my_trips(
    from_: date | None = Query(default=None, alias="from"),
    to: date | None = Query(default=None),
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[MyTripResponse]:
    trips = await service.my_trips(principal, start=from_, end=to, uow=uow)
    return [MyTripResponse.model_validate(asdict(t)) for t in trips]


@me_transport_router.get(
    "/trips/{trip_id}",
    response_model=MyTripDetailResponse,
    summary="One of the calling driver's own trips: stops, crew and passengers",
    description="ADR-0061. 404 when the trip is not the caller's own.",
)
async def get_my_trip(
    trip_id: str,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> MyTripDetailResponse:
    detail = await service.my_trip_detail(principal, trip_id, uow=uow)
    return MyTripDetailResponse.model_validate(asdict(detail))


# ---- student attendance & stop assignment -----------------------------------------------------


@me_transport_router.get(
    "/trips/{trip_id}/attendance",
    response_model=list[MyAttendanceRecordResponse],
    summary="List attendance marked for students on this trip",
)
async def get_my_trip_attendance(
    trip_id: str,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[MyAttendanceRecordResponse]:
    records = await service.get_trip_attendance(principal, trip_id, uow=uow)
    return [MyAttendanceRecordResponse.model_validate(asdict(r)) for r in records]


@me_transport_router.post(
    "/trips/{trip_id}/attendance",
    response_model=MyAttendanceRecordResponse,
    summary="Record or update student attendance for this trip",
)
async def record_my_trip_attendance(
    trip_id: str,
    body: RecordAttendanceRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> MyAttendanceRecordResponse:
    record = await service.record_trip_attendance(
        principal,
        trip_id,
        student_id=body.student_id,
        status=body.status,
        notes=body.notes,
        uow=uow,
    )
    return MyAttendanceRecordResponse.model_validate(asdict(record))


@me_transport_router.post(
    "/students/{student_id}/absence",
    response_model=list[MyAttendanceRecordResponse],
    summary="Report student absence for today (or a specific trip) by parent",
)
async def report_student_absence(
    student_id: str,
    body: ReportStudentAbsenceRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[MyAttendanceRecordResponse]:
    records = await service.report_student_absence(
        principal,
        student_id=student_id,
        attendance_date=body.attendance_date,
        trip_id=body.trip_id,
        notes=body.notes,
        uow=uow,
    )
    return [MyAttendanceRecordResponse.model_validate(asdict(r)) for r in records]


class ChooseMyStopRequest(BaseModel):
    stop_id: str | None = None
    route_id: str | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    stop_name: str | None = Field(default=None, max_length=160)


@me_transport_router.get(
    "/students/{student_id}/stop-options",
    summary="Where the caller's own child can be picked up (parent)",
    description=(
        "The shared stops of the child's route, by name and order: never another family's "
        "pickup point and never coordinates. Routes to choose from when the child has none."
    ),
)
async def my_student_stop_options(
    student_id: str,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> dict:
    return await service.my_student_stop_options(principal, student_id, uow=uow)


@me_transport_router.get(
    "/students/{student_id}/route-stops",
    summary="Where the caller's own child's bus passes (parent)",
    description="Shared stops with coordinates, plus the child's own pickup. Never another family's.",
)
async def my_student_route_stops(
    student_id: str,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[dict]:
    return await service.my_student_route_stops(principal, student_id, uow=uow)


@me_transport_router.put(
    "/students/{student_id}/stop",
    summary="Choose where the caller's own child is picked up (parent)",
    description=(
        "Either `stop_id` (a shared stop) or `latitude`+`longitude` (a new private stop at the "
        "phone's location). The bus's driver is told."
    ),
)
async def choose_my_student_stop(
    student_id: str,
    body: ChooseMyStopRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> dict:
    return await service.choose_my_student_stop(
        principal,
        student_id,
        stop_id=body.stop_id,
        route_id=body.route_id,
        latitude=body.latitude,
        longitude=body.longitude,
        stop_name=body.stop_name,
        uow=uow,
    )


@me_transport_router.post(
    "/assign-student-stop",
    response_model=DriverAssignStudentStopResponse,
    summary="Capture student stop via GPS (500m radius) and assign student to route",
)
async def driver_assign_student_stop(
    body: DriverAssignStudentStopRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> DriverAssignStudentStopResponse:
    result = await service.assign_student_stop(
        principal,
        student_id=body.student_id,
        route_id=body.route_id,
        latitude=body.latitude,
        longitude=body.longitude,
        stop_name=body.stop_name,
        geofence_radius_m=body.geofence_radius_m,
        uow=uow,
    )
    return DriverAssignStudentStopResponse.model_validate(result)


@me_transport_router.get(
    "/routes",
    response_model=list[DriverRouteOptionResponse],
    summary="List routes assigned to the driver's bus",
)
async def driver_list_routes(
    vehicle_id: str | None = Query(
        None, description="Limit routes to one of the driver's assigned buses"
    ),
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[DriverRouteOptionResponse]:
    routes = await service.my_routes(
        principal,
        vehicle_id=vehicle_id,
        uow=uow,
    )
    return [DriverRouteOptionResponse.model_validate(r) for r in routes]


@me_transport_router.get(
    "/driver-students",
    response_model=list[DriverStudentOptionResponse],
    summary="List students in organization for driver stop assignment",
)
@me_transport_router.get(
    "/students",
    response_model=list[DriverStudentOptionResponse],
    summary="List students in organization for driver stop assignment (alias)",
)
async def driver_list_students(
    vehicle_id: str | None = Query(None, description="Optional vehicle ID to filter students"),
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[DriverStudentOptionResponse]:
    students = await service.my_students(principal, vehicle_id=vehicle_id, uow=uow)
    return [DriverStudentOptionResponse.model_validate(s) for s in students]


# ---- crew, documents --------------------------------------------------------------------------


@me_transport_router.get(
    "/crew",
    response_model=list[MyCrewResponse],
    summary="Who works on the calling driver's buses on a day",
)
async def list_my_crew(
    day: date | None = Query(default=None, alias="date"),
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[MyCrewResponse]:
    crews = await service.my_crew(principal, day=day, uow=uow)
    return [MyCrewResponse.model_validate(asdict(c)) for c in crews]


@me_transport_router.get(
    "/documents",
    response_model=MyDocumentsResponse,
    summary="The calling driver's own documents and compliance status",
)
async def get_my_documents(
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> MyDocumentsResponse:
    result = await service.my_documents(principal, uow=uow)
    return MyDocumentsResponse.model_validate(asdict(result))


# ---- unavailability ---------------------------------------------------------------------------


@me_transport_router.get(
    "/unavailability",
    response_model=list[MyUnavailabilityResponse],
    summary="The calling driver's own recorded unavailability",
)
async def list_my_unavailability(
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[MyUnavailabilityResponse]:
    items = await service.my_unavailability(principal, uow=uow)
    return [MyUnavailabilityResponse.model_validate(asdict(i)) for i in items]


@me_transport_router.post(
    "/unavailability",
    response_model=MyUnavailabilityResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Report the calling driver's own unavailability",
    description=(
        "ADR-0061/ADR-0053: a stated fact, not a request. Nothing is reassigned; the daily "
        "board shows the gap and the office is told."
    ),
)
async def report_my_unavailability(
    body: ReportUnavailabilityRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> MyUnavailabilityResponse:
    item = await service.report_unavailability(
        principal,
        starts_on=body.starts_on,
        ends_on=body.ends_on,
        reason=body.reason,
        note=body.note,
        uow=uow,
    )
    return MyUnavailabilityResponse.model_validate(asdict(item))


@me_transport_router.delete(
    "/unavailability/{unavailability_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Withdraw the calling driver's own unavailability",
    description="409 once a substitute has been arranged. 404 when it is not the caller's own.",
)
async def withdraw_my_unavailability(
    unavailability_id: str,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> Response:
    await service.withdraw_my_unavailability(principal, unavailability_id, uow=uow)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- incidents --------------------------------------------------------------------------------


@me_transport_router.get(
    "/incidents",
    response_model=list[MyIncidentResponse],
    summary="The incidents the calling driver reported, and their status",
)
async def list_my_incidents(
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[MyIncidentResponse]:
    incidents = await service.my_incidents(principal, uow=uow)
    return [MyIncidentResponse.model_validate(asdict(i)) for i in incidents]


@me_transport_router.post(
    "/incidents",
    response_model=MyIncidentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Report an incident as the calling driver",
    description="ADR-0061. A named trip must be the caller's own (404 otherwise).",
)
async def report_my_incident(
    body: ReportIncidentRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> MyIncidentResponse:
    incident = await service.report_incident(
        principal,
        category=body.category,
        severity=body.severity,
        occurred_at=body.occurred_at,
        title=body.title,
        description=body.description,
        trip_id=body.trip_id,
        uow=uow,
    )
    return MyIncidentResponse.model_validate(asdict(incident))


# ---- driver bus student management (Web & Mobile, self-scoped to driver's assigned bus) ------


@me_transport_router.get(
    "/driver-vehicles",
    response_model=list[MyVehicleResponse],
    summary="List buses assigned to the calling driver",
)
async def list_my_driver_vehicles(
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[MyVehicleResponse]:
    items = await service.driver_my_vehicles(principal, uow=uow)
    return [MyVehicleResponse.model_validate(asdict(v)) for v in items]


@me_transport_router.get(
    "/driver-transfer-target-vehicles",
    response_model=list[MyVehicleResponse],
    summary="List organization buses as transfer destinations without exposing their rosters",
)
async def list_driver_transfer_target_vehicles(
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[MyVehicleResponse]:
    items = await service.driver_transfer_target_vehicles(principal, uow=uow)
    return [MyVehicleResponse.model_validate(asdict(v)) for v in items]


@me_transport_router.get(
    "/driver-parents/lookup",
    response_model=DriverParentLookupResponse,
    summary="Check whether a parent phone number already exists in this organization",
)
async def lookup_driver_parent_by_phone(
    phone: str = Query(..., min_length=4, max_length=32),
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> DriverParentLookupResponse:
    result = await service.driver_lookup_parent_by_phone(principal, phone=phone, uow=uow)
    return DriverParentLookupResponse.model_validate(asdict(result))


@me_transport_router.post(
    "/driver-students",
    response_model=DriverEnrollStudentsResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Driver enrolls student(s) (with existing or new parent, no fees) onto their bus",
)
async def driver_enroll_students(
    body: DriverEnrollStudentsRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> DriverEnrollStudentsResponse:
    result = await service.driver_enroll_students(
        principal,
        vehicle_id=body.vehicle_id,
        route_id=body.route_id,
        pickup_stop_id=body.pickup_stop_id,
        dropoff_stop_id=body.dropoff_stop_id,
        existing_parent_id=body.existing_parent_id,
        parent_full_name=body.parent_full_name,
        parent_email=body.parent_email,
        parent_phone=body.parent_phone,
        parent_alternate_phone=body.parent_alternate_phone,
        parent_address=body.parent_address,
        parent_emergency_contact_name=body.parent_emergency_contact_name,
        parent_emergency_contact_phone=body.parent_emergency_contact_phone,
        parent_notes=body.parent_notes,
        children=[
            DriverEnrollChildInput(
                full_name=c.full_name,
                external_ref=c.external_ref,
                date_of_birth=c.date_of_birth,
                gender=c.gender,
                notes=c.notes,
                relationship=c.relationship,
                is_primary=c.is_primary,
            )
            for c in body.children
        ],
        note=body.note,
        uow=uow,
    )
    return DriverEnrollStudentsResponse.model_validate(asdict(result))


@me_transport_router.get(
    "/driver-students/transfer-candidates",
    response_model=list[DriverTransferCandidateResponse],
    summary="Search organization students eligible to transfer onto the driver's bus",
)
async def search_driver_transfer_candidates(
    search: str = Query(..., min_length=2, max_length=120),
    vehicle_id: str | None = Query(default=None),
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[DriverTransferCandidateResponse]:
    items = await service.driver_search_transfer_candidates(
        principal, search=search, target_vehicle_id=vehicle_id, uow=uow
    )
    return [DriverTransferCandidateResponse.model_validate(asdict(i)) for i in items]


@me_transport_router.post(
    "/driver-students/transfer",
    response_model=list[DriverRosterChangeItemResponse],
    summary="Transfer a student (and siblings in the same family) onto the driver's bus",
)
async def driver_transfer_student(
    body: DriverTransferStudentRequest,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[DriverRosterChangeItemResponse]:
    items = await service.driver_transfer_student(
        principal,
        student_id=body.student_id,
        vehicle_id=body.vehicle_id,
        route_id=body.route_id,
        pickup_stop_id=body.pickup_stop_id,
        dropoff_stop_id=body.dropoff_stop_id,
        note=body.note,
        uow=uow,
    )
    return [DriverRosterChangeItemResponse.model_validate(asdict(i)) for i in items]


@me_transport_router.post(
    "/driver-students/{student_id}/remove",
    response_model=DriverRosterChangeItemResponse,
    summary="Remove a student from the driver's assigned bus",
)
async def driver_remove_student(
    student_id: str,
    body: DriverRemoveStudentRequest | None = None,
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> DriverRosterChangeItemResponse:
    item = await service.driver_remove_student(
        principal,
        student_id=student_id,
        note=body.note if body else None,
        uow=uow,
    )
    return DriverRosterChangeItemResponse.model_validate(asdict(item))


@me_transport_router.get(
    "/driver-roster-changes",
    response_model=list[DriverRosterChangeItemResponse],
    summary="List the calling driver's submitted student changes and approval status",
)
async def list_my_driver_roster_changes(
    principal: Principal = Depends(get_current_user),
    service: SelfServiceApplicationService = Depends(get_self_service),
    uow: TransportOpsUnitOfWork = Depends(get_transport_ops_uow),
) -> list[DriverRosterChangeItemResponse]:
    items = await service.driver_my_roster_changes(principal, uow=uow)
    return [DriverRosterChangeItemResponse.model_validate(asdict(i)) for i in items]


__all__ = ["me_transport_router"]
