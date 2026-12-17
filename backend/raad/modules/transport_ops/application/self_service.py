"""Mobile self-service for parents and drivers (ADR-0061).

Every method takes a `Principal` as its only identity input, the same structural rule
ADR-0023 set for `/me`: there is no parent, driver, staff or student id for a caller to
supply, so there is nothing to override. A caller with no matching `Parent`/`Driver` record
gets `NotFoundError` (404), never a 403 that would confirm what exists.

Reads are composed from this module's own repositories. The only data from elsewhere is the
bus's plate and label, asked for through `VehicleSummaryPort` (`.claude/rules/backend.md` #3).
Writes delegate to the services that already own the rule: unavailability to
`DailyOperationsApplicationService`, incidents to `IncidentApplicationService`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from datetime import date, datetime, time, timedelta, timezone

from raad.core.errors.exceptions import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    RuleViolationError,
    ValidationError,
)
from raad.core.ids.generator import UlidGenerator
from raad.core.pagination import OffsetPageRequest
from raad.core.tenancy.principal import Principal, Role
from raad.core.time.clock import Clock
from raad.modules.transport_ops.application.commands import RecordUnavailabilityCommand
from raad.modules.transport_ops.application.compliance import (
    planning_compliance_warnings,
    compliance_to_dto,
    load_compliance_index,
)
from raad.modules.transport_ops.application.incident_services import (
    IncidentApplicationService,
    RecordIncidentCommand,
)
from raad.modules.transport_ops.application.import_services import normalize_somali_phone
from raad.modules.transport_ops.application.operations_services import (
    DailyOperationsApplicationService,
)
from raad.modules.transport_ops.application.ports import (
    TransportOpsUnitOfWork,
    UserProvisioningPort,
    VehicleSummary,
    VehicleSummaryPort,
)
from raad.modules.transport_ops.application.queries import StaffComplianceDTO
from raad.modules.transport_ops.application.staff_services import DEFAULT_ALERT_LEAD_DAYS
from raad.modules.transport_ops.application.validators import (
    ensure_pickup_and_dropoff_stops_exist,
    ensure_route_exists,
)
from raad.modules.transport_ops.domain.entities import (
    Driver,
    DriverRosterChange,
    Incident,
    Parent,
    StaffUnavailability,
    Student,
    StudentAssignment,
    StudentParent,
    Trip,
)
from raad.modules.transport_ops.domain.events import student_absence_reported, student_stop_chosen
from raad.modules.transport_ops.domain.value_objects import (
    DriverRosterActionType,
    DriverRosterChangeId,
    Gender,
    OrganizationId,
    ParentId,
    PhoneNumber,
    RouteId,
    StaffAssignmentKind,
    StaffUnavailabilityId,
    StopId,
    StudentAssignmentId,
    StudentAssignmentStatus,
    StudentId,
    TransportStaffId,
    TripStatus,
    TripId,
    TripType,
    UserId,
    VehicleId,
)

#: The longest window one call may ask for. A term is about three months.
MAX_TRIP_WINDOW_DAYS = 92
#: A driver reports days off; anything longer is a conversation with the office.
MAX_SELF_REPORTED_DAYS = 31


_MOGADISHU = timezone(timedelta(hours=3))  # Somalia has no daylight saving


@dataclass(frozen=True)
class MyStopDTO:
    id: str
    name: str
    latitude: float
    longitude: float
    sequence_no: int


@dataclass(frozen=True)
class MyTripStudentDTO:
    student_id: str
    full_name: str


@dataclass(frozen=True)
class MyAttendanceDTO:
    id: str
    trip_id: str
    student_id: str
    vehicle_id: str | None
    route_id: str | None
    attendance_date: date
    status: str
    marked_at: datetime
    notes: str | None = None


@dataclass(frozen=True)
class MyTripDTO:
    """One trip as its driver, or as a parent whose child rides it, sees it."""

    id: str
    trip_type: str
    status: str
    scheduled_date: date
    planned_departure: time | None
    started_at: datetime | None
    ended_at: datetime | None
    cancelled_reason: str | None
    route_id: str
    route_name: str | None
    vehicle: VehicleSummary | None
    #: Driver only: this trip normally belongs to another driver.
    is_cover: bool = False
    #: Parent only: which of the caller's own children ride it.
    students: list[MyTripStudentDTO] = field(default_factory=list)


@dataclass(frozen=True)
class MyCrewMemberDTO:
    full_name: str
    role_name: str | None
    is_me: bool
    is_substitute: bool


@dataclass(frozen=True)
class MyPassengerDTO:
    student_id: str
    full_name: str
    pickup_stop_name: str | None
    dropoff_stop_name: str | None


@dataclass(frozen=True)
class MyTripDetailDTO:
    trip: MyTripDTO
    stops: list[MyStopDTO]
    crew: list[MyCrewMemberDTO]
    passengers: list[MyPassengerDTO]


@dataclass(frozen=True)
class MyCrewDTO:
    vehicle: VehicleSummary
    members: list[MyCrewMemberDTO]


@dataclass(frozen=True)
class MyDocumentDTO:
    id: str
    type_name: str
    number: str | None
    issued_on: date | None
    expires_on: date | None
    status: str
    days_left: int | None


@dataclass(frozen=True)
class MyDocumentsDTO:
    documents: list[MyDocumentDTO]
    compliance: StaffComplianceDTO | None


@dataclass(frozen=True)
class MyUnavailabilityDTO:
    id: str
    starts_on: date
    ends_on: date
    reason: str
    note: str | None
    is_withdrawn: bool
    is_covered: bool


@dataclass(frozen=True)
class MyIncidentDTO:
    """What the reporter sees of their own report. The office's resolution, notes and the
    people it names stay Org Admin only (ADR-0056 §5)."""

    id: str
    category: str
    severity: str
    status: str
    occurred_at: datetime
    title: str
    description: str | None
    trip_id: str | None
    created_at: datetime
    closed_at: datetime | None


@dataclass(frozen=True)
class DriverParentLookupChildDTO:
    student_id: str
    full_name: str
    status: str
    vehicle_id: str | None = None
    vehicle_plate_no: str | None = None
    vehicle_label: str | None = None


@dataclass(frozen=True)
class DriverParentLookupDTO:
    found: bool
    parent_id: str | None = None
    full_name: str | None = None
    phone: str | None = None
    alternate_phone: str | None = None
    address: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    existing_vehicle_ids: list[str] = field(default_factory=list)
    existing_vehicle_labels: list[str] = field(default_factory=list)
    children: list[DriverParentLookupChildDTO] = field(default_factory=list)


@dataclass(frozen=True)
class DriverEnrollChildInput:
    full_name: str
    external_ref: str | None = None
    date_of_birth: date | None = None
    gender: str | None = None
    notes: str | None = None
    relationship: str | None = None
    is_primary: bool = False


@dataclass(frozen=True)
class DriverRosterChangeItemDTO:
    id: str
    action_type: str
    approval_status: str
    vehicle_id: str
    vehicle_plate_no: str | None
    vehicle_label: str | None
    previous_vehicle_id: str | None
    student_id: str
    student_name: str
    parent_id: str | None
    parent_name: str | None
    parent_phone: str | None
    created_new_student: bool
    created_new_parent: bool
    note: str | None
    review_note: str | None
    created_at: datetime
    reviewed_at: datetime | None


@dataclass(frozen=True)
class DriverEnrollResultDTO:
    parent_id: str
    parent_name: str
    created_new_parent: bool
    vehicle_id: str
    students: list[MyTripStudentDTO]
    changes: list[DriverRosterChangeItemDTO]


@dataclass(frozen=True)
class DriverTransferCandidateDTO:
    student_id: str
    full_name: str
    status: str
    current_vehicle_id: str | None
    current_vehicle_label: str | None
    current_route_name: str | None
    parent_id: str | None
    parent_name: str | None
    parent_phone: str | None
    sibling_count: int = 0


class SelfServiceApplicationService:
    def __init__(
        self,
        *,
        clock: Clock,
        vehicles: VehicleSummaryPort,
        operations: DailyOperationsApplicationService,
        incidents: IncidentApplicationService,
        user_provisioning: UserProvisioningPort | None = None,
    ) -> None:
        self._clock = clock
        self._vehicles = vehicles
        self._operations = operations
        self._incidents = incidents
        self._user_provisioning = user_provisioning

    def _today(self) -> date:
        return self._clock.now().astimezone(_MOGADISHU).date()

    # ---- identity -------------------------------------------------------------------------

    @staticmethod
    async def _driver(uow: TransportOpsUnitOfWork, principal: Principal) -> Driver:
        driver = (
            await uow.drivers.get_by_user_id(UserId(principal.user_id))
            if principal.role == Role.DRIVER
            else None
        )
        if driver is None:
            raise NotFoundError("No Driver profile is linked to this account.")
        return driver

    def _window(
        self, start: date | None, end: date | None, *, default_back: int, default_forward: int
    ) -> tuple[date, date]:
        today = self._today()
        start = start or today - timedelta(days=default_back)
        end = end or max(start, today + timedelta(days=default_forward))
        if end < start:
            raise ValidationError("'to' must not be before 'from'.")
        if (end - start).days > MAX_TRIP_WINDOW_DAYS:
            raise ValidationError(f"At most {MAX_TRIP_WINDOW_DAYS} days may be requested at once.")
        return start, end

    # ---- trips ----------------------------------------------------------------------------

    async def my_trips(
        self,
        principal: Principal,
        *,
        start: date | None = None,
        end: date | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> list[MyTripDTO]:
        """A driver's own trips, or the trips a parent's children ride. Oldest first."""
        if principal.role == Role.DRIVER:
            start, end = self._window(start, end, default_back=0, default_forward=7)
            async with uow:
                driver = await self._driver(uow, principal)
                allowed_vehicle_ids = await self._driver_vehicle_ids(uow, driver)
                trips = [
                    t for t in await uow.trips.list_between(start, end)
                    if t.driver_id == driver.id
                    and t.vehicle_id is not None
                    and str(t.vehicle_id) in allowed_vehicle_ids
                ]
                covers = await self._cover_trip_ids(uow, trips, driver)
                routes = await self._route_names(uow, trips)
            vehicles = await self._vehicle_summaries(trips, str(driver.organization_id))
            return [
                self._trip_dto(t, routes, vehicles, is_cover=str(t.id) in covers)
                for t in sorted(trips, key=_trip_order)
            ]
        if principal.role == Role.PARENT:
            start, end = self._window(start, end, default_back=30, default_forward=7)
            async with uow:
                parent = await uow.parents.get_by_user_id(UserId(principal.user_id))
                if parent is None or not _is_active_parent(parent):
                    raise NotFoundError("No Parent profile is linked to this account.")
                links = await uow.student_parents.list_by_parent(parent.id)
                students = await uow.students.list_by_ids([str(l.student_id) for l in links])
                riders: dict[str, list[MyTripStudentDTO]] = {}
                trips_by_id: dict[str, Trip] = {}
                for student in sorted(students, key=lambda s: s.full_name):
                    assignment = await uow.student_assignments.active_assignment_for_student(
                        student.id
                    )
                    if assignment is None or assignment.vehicle_id is None:
                        continue
                    # Before the child was assigned, that bus's trips were not the child's.
                    first_day = max(start, assignment.assigned_at.date())
                    if first_day > end:
                        continue
                    for trip in await uow.trips.list_between(
                        first_day, end, vehicle_id=assignment.vehicle_id
                    ):
                        if trip.route_id != assignment.route_id:
                            continue
                        trips_by_id[str(trip.id)] = trip
                        riders.setdefault(str(trip.id), []).append(
                            MyTripStudentDTO(str(student.id), student.full_name)
                        )
                trips = list(trips_by_id.values())
                routes = await self._route_names(uow, trips)
            vehicles = await self._vehicle_summaries(trips, str(parent.organization_id))
            return [
                self._trip_dto(t, routes, vehicles, students=riders[str(t.id)])
                for t in sorted(trips, key=_trip_order)
            ]
        raise NotFoundError("No Parent or Driver profile is linked to this account.")

    async def my_trip_detail(
        self, principal: Principal, trip_id: str, *, uow: TransportOpsUnitOfWork
    ) -> MyTripDetailDTO:
        """Driver only, own trip only: the stops, the crew that day and who rides."""
        async with uow:
            driver = await self._driver(uow, principal)
            trip = await uow.trips.get(TripId(trip_id))
            allowed_vehicle_ids = await self._driver_vehicle_ids(uow, driver)
            if (
                trip is None
                or trip.driver_id != driver.id
                or trip.vehicle_id is None
                or str(trip.vehicle_id) not in allowed_vehicle_ids
            ):
                raise NotFoundError(f"Trip {trip_id} not found.")

            route = await uow.routes.get(trip.route_id)
            stops = sorted(route.stops, key=lambda s: s.sequence_no) if route is not None else []
            stop_names = {str(s.id): s.name for s in stops}
            covers = await self._cover_trip_ids(uow, [trip], driver)
            crew = await self._crew_members(
                uow, trip.scheduled_date, [str(trip.vehicle_id)], str(driver.staff_id)
            )
            assignments = await uow.student_assignments.list_active_for_route_vehicle(
                trip.route_id, trip.vehicle_id
            )
            students = {
                str(s.id): s
                for s in await uow.students.list_by_ids([str(a.student_id) for a in assignments])
            }
            passengers = sorted(
                (
                    MyPassengerDTO(
                        student_id=str(a.student_id),
                        full_name=students[str(a.student_id)].full_name,
                        pickup_stop_name=stop_names.get(str(a.pickup_stop_id)),
                        dropoff_stop_name=stop_names.get(str(a.dropoff_stop_id)),
                    )
                    for a in assignments
                    if str(a.student_id) in students
                ),
                key=lambda p: p.full_name,
            )
            routes = {str(trip.route_id): route.name} if route is not None else {}
        vehicles = await self._vehicle_summaries([trip], str(driver.organization_id))
        return MyTripDetailDTO(
            trip=self._trip_dto(trip, routes, vehicles, is_cover=str(trip.id) in covers),
            stops=[
                MyStopDTO(str(s.id), s.name, s.latitude, s.longitude, s.sequence_no) for s in stops
            ],
            crew=crew.get(str(trip.vehicle_id), []),
            passengers=passengers,
        )

    async def create_my_trip(
        self,
        principal: Principal,
        *,
        route_id: str,
        trip_type: str = "morning",
        scheduled_date: date | None = None,
        vehicle_id: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> MyTripDTO:
        async with uow:
            driver = await self._driver(uow, principal)
            route = await uow.routes.get(RouteId(route_id))
            if route is None or str(route.organization_id) != str(driver.organization_id):
                raise NotFoundError(f"Route {route_id} not found.")

            target_date = scheduled_date or self._today()
            resolved_vehicle_id = await self._vehicle_for_my_trip(uow, driver, route, vehicle_id)
            ttype = TripType.MORNING if str(trip_type).lower() == "morning" else TripType.AFTERNOON
            # Reads first, before any add() (autoflush orders INSERTs by class, not by key).
            problem = await self._planning_problem(
                uow, driver, resolved_vehicle_id, target_date, ttype
            )
            if problem is not None:
                raise problem

            trip_id = TripId(UlidGenerator().new_id())
            trip = Trip.schedule(
                id=trip_id,
                organization_id=driver.organization_id,
                vehicle_id=VehicleId(resolved_vehicle_id),
                driver_id=driver.id,
                driver_organization_id=driver.organization_id,
                route_id=route.id,
                route_organization_id=route.organization_id,
                trip_type=ttype,
                scheduled_date=target_date,
                clock=self._clock,
                actor_id=principal.user_id,
            )
            uow.trips.add(trip)
            uow.record_events(trip.pull_domain_events())
            await uow.commit()

            routes = {str(route.id): route.name}
            vehicles = await self._vehicle_summaries(
                [trip], str(driver.organization_id)
            )
            return self._trip_dto(trip, routes, vehicles)

    async def _vehicle_for_my_trip(
        self, uow: TransportOpsUnitOfWork, driver, route, vehicle_id: str | None
    ) -> str:
        # A route belongs to one explicit bus. Trip type describes the run and does not
        # determine which routes are available to that bus.
        allowed_vehicle_ids = sorted(await self._driver_vehicle_ids(uow, driver))
        route_vehicle_id = str(route.vehicle_id) if route.vehicle_id is not None else None
        if route_vehicle_id is None:
            raise ValidationError(
                "This route has no bus assigned. Ask the organization admin to assign one."
            )
        if vehicle_id and vehicle_id != route_vehicle_id:
            raise AuthorizationError("This route is assigned to a different bus.")
        resolved = vehicle_id or route_vehicle_id
        if resolved not in allowed_vehicle_ids:
            raise AuthorizationError("Driver may only create trips on buses they are assigned to.")
        return resolved

    async def _planning_problem(
        self,
        uow: TransportOpsUnitOfWork,
        driver,
        vehicle_id: str,
        day: date,
        trip_type: TripType,
        *,
        existing: list[Trip] | None = None,
        closed: bool | None = None,
    ) -> Exception | None:
        """The same rules the office plans under (ADR-0052/0059): no trip in the past, none on a
        closed day, none where the bus already has one that period (a cancelled one stands: a
        cancellation is a decision), and none for a driver whose blocking documents lapsed."""
        if day < self._today():
            return ValidationError("A trip cannot be planned for a day that has passed.")
        if closed is None:
            closed = bool(await uow.closures.list_overlapping(day, day))
        if closed:
            return ConflictError("The organization is closed that day.")
        trips = existing if existing is not None else await uow.trips.list_between(
            day, day, vehicle_id=VehicleId(vehicle_id)
        )
        for t in trips:
            if t.scheduled_date == day and str(t.vehicle_id) == vehicle_id and t.trip_type == trip_type:
                return ConflictError("This bus already has a trip for that day and period.")
        try:
            await planning_compliance_warnings(uow, driver.staff_id, day, refuse_blocked=True)
        except Exception as error:  # RuleViolationError: a blocking document is missing/expired
            return error
        return None

    async def plan_my_week(
        self,
        principal: Principal,
        *,
        route_id: str,
        days: list[date],
        trip_types: list[str],
        uow: TransportOpsUnitOfWork,
    ) -> dict[str, list[dict[str, str]]]:
        """Plan several days in one go. Each (day, period) is judged on its own: the ones that
        are fine are created, the rest come back with the reason, nothing is silently dropped."""
        async with uow:
            driver = await self._driver(uow, principal)
            route = await uow.routes.get(RouteId(route_id))
            if route is None or str(route.organization_id) != str(driver.organization_id):
                raise NotFoundError(f"Route {route_id} not found.")
            if not days or not trip_types or len(days) > 31:
                raise ValidationError("Choose between 1 and 31 days and at least one period.")
            vehicle_id = await self._vehicle_for_my_trip(uow, driver, route, None)
            wanted = sorted(set(days))
            types = [
                TripType.MORNING if str(t).lower() == "morning" else TripType.AFTERNOON
                for t in dict.fromkeys(trip_types)
            ]
            existing = await uow.trips.list_between(
                wanted[0], wanted[-1], vehicle_id=VehicleId(vehicle_id)
            )
            closures = await uow.closures.list_overlapping(wanted[0], wanted[-1])
            plan: list[tuple[date, TripType]] = []
            skipped: list[dict[str, str]] = []
            for day in wanted:
                closed = any(c.covers(day) for c in closures)
                for ttype in types:
                    problem = await self._planning_problem(
                        uow, driver, vehicle_id, day, ttype, existing=existing, closed=closed
                    )
                    if problem is None:
                        plan.append((day, ttype))
                    else:
                        skipped.append(
                            {"date": day.isoformat(), "trip_type": ttype.value, "reason": str(problem)}
                        )
            created: list[dict[str, str]] = []
            for day, ttype in plan:
                trip = Trip.schedule(
                    id=TripId(UlidGenerator().new_id()),
                    organization_id=driver.organization_id,
                    vehicle_id=VehicleId(vehicle_id),
                    driver_id=driver.id,
                    driver_organization_id=driver.organization_id,
                    route_id=route.id,
                    route_organization_id=route.organization_id,
                    trip_type=ttype,
                    scheduled_date=day,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.trips.add(trip)
                uow.record_events(trip.pull_domain_events())
                created.append({"date": day.isoformat(), "trip_type": ttype.value, "id": str(trip.id)})
            if created:
                await uow.commit()
            return {"created": created, "skipped": skipped}

    # ---- crew -----------------------------------------------------------------------------

    async def my_crew(
        self, principal: Principal, *, day: date | None = None, uow: TransportOpsUnitOfWork
    ) -> list[MyCrewDTO]:
        """Who works on the driver's buses on `day`: the buses they drive a trip on, and the
        buses they are assigned to."""
        day = day or self._today()
        async with uow:
            driver = await self._driver(uow, principal)
            staff_id = str(driver.staff_id)
            vehicle_ids = {
                str(t.vehicle_id)
                for t in await uow.trips.list_between(day, day)
                if t.driver_id == driver.id
            }
            vehicle_ids |= {
                str(a.vehicle_id)
                for a in await uow.staff_assignments.list_between(day, day)
                if str(a.staff_id) == staff_id
            }
            crew = await self._crew_members(uow, day, sorted(vehicle_ids), staff_id)
        summaries = await self._vehicles.summaries(
            sorted(vehicle_ids), organization_id=str(driver.organization_id)
        )
        return [
            MyCrewDTO(vehicle=summaries[vehicle_id], members=crew.get(vehicle_id, []))
            for vehicle_id in sorted(vehicle_ids)
            if vehicle_id in summaries
        ]

    async def _crew_members(
        self, uow: TransportOpsUnitOfWork, day: date, vehicle_ids: list[str], my_staff_id: str
    ) -> dict[str, list[MyCrewMemberDTO]]:
        wanted = set(vehicle_ids)
        assignments = [
            a
            for a in await uow.staff_assignments.list_between(day, day)
            if str(a.vehicle_id) in wanted
        ]
        people = {
            str(s.id): s
            for s in await uow.staff.list_by_ids(sorted({str(a.staff_id) for a in assignments}))
        }
        role_names: dict[str, str] = {}
        for role_id in {a.role_id for a in assignments if a.role_id is not None}:
            role = await uow.staff_roles.get(role_id)
            if role is not None:
                role_names[str(role_id)] = role.name
        result: dict[str, list[MyCrewMemberDTO]] = {}
        for a in assignments:
            person = people.get(str(a.staff_id))
            if person is None:
                continue
            result.setdefault(str(a.vehicle_id), []).append(
                MyCrewMemberDTO(
                    full_name=person.full_name,
                    role_name=role_names.get(str(a.role_id)) if a.role_id else None,
                    is_me=str(a.staff_id) == my_staff_id,
                    is_substitute=a.kind is StaffAssignmentKind.TEMPORARY,
                )
            )
        for members in result.values():
            members.sort(key=lambda m: (not m.is_me, m.full_name))
        return result

    # ---- documents ------------------------------------------------------------------------

    async def my_documents(
        self, principal: Principal, *, uow: TransportOpsUnitOfWork
    ) -> MyDocumentsDTO:
        today = self._today()
        async with uow:
            driver = await self._driver(uow, principal)
            person = await uow.staff.get(driver.staff_id)
            if person is None:
                raise NotFoundError("No staff record is linked to this account.")
            documents = [
                d
                for d in await uow.staff_documents.list_for_staff(person.id)
                if d.replaced_by_id is None
            ]
            types = {
                str(t.id): t
                for t in await uow.staff_document_types.list_by_ids(
                    sorted({str(d.type_id) for d in documents})
                )
            }
            compliance = (await load_compliance_index(uow, [person])).of(person, today)
        items = []
        for d in documents:
            doc_type = types.get(str(d.type_id))
            lead = doc_type.alert_lead_days if doc_type else DEFAULT_ALERT_LEAD_DAYS
            items.append(
                MyDocumentDTO(
                    id=str(d.id),
                    type_name=doc_type.name if doc_type else "Document",
                    number=d.number,
                    issued_on=d.issued_on,
                    expires_on=d.expires_on,
                    status=d.status(today, lead).value,
                    days_left=d.days_left(today),
                )
            )
        items.sort(key=lambda i: (i.expires_on is None, i.expires_on or today, i.type_name))
        return MyDocumentsDTO(
            documents=items,
            compliance=compliance_to_dto(compliance) if compliance is not None else None,
        )

    # ---- unavailability -------------------------------------------------------------------

    async def my_unavailability(
        self, principal: Principal, *, uow: TransportOpsUnitOfWork
    ) -> list[MyUnavailabilityDTO]:
        async with uow:
            driver = await self._driver(uow, principal)
            items = await uow.unavailability.list_for_staff(driver.staff_id)
            return [await self._unavailability_dto(uow, item) for item in items]

    async def report_unavailability(
        self,
        principal: Principal,
        *,
        starts_on: date,
        ends_on: date,
        reason: str,
        note: str | None,
        uow: TransportOpsUnitOfWork,
    ) -> MyUnavailabilityDTO:
        """The driver states a fact about their own days (ADR-0053 §1: no request, no approval).
        Nothing is reassigned; the daily board and the uncovered-trip alerts show the gap."""
        if starts_on < self._today():
            raise ValidationError("An unavailability cannot start in the past.")
        if ends_on < starts_on:
            raise ValidationError("The last day must not be before the first day.")
        if (ends_on - starts_on).days >= MAX_SELF_REPORTED_DAYS:
            raise ValidationError(
                f"At most {MAX_SELF_REPORTED_DAYS} days can be reported from the app."
            )
        async with uow:
            driver = await self._driver(uow, principal)
            staff_id = driver.staff_id
            overlapping = await uow.unavailability.list_overlapping(
                starts_on, ends_on, staff_id=staff_id
            )
        if overlapping:
            raise RuleViolationError("These days overlap an unavailability already recorded.")
        created = await self._operations.record_unavailability(
            RecordUnavailabilityCommand(
                staff_id=str(staff_id),
                starts_on=starts_on,
                ends_on=ends_on,
                reason=reason,
                note=note,
                actor=principal,
            ),
            uow=uow,
        )
        return MyUnavailabilityDTO(
            id=created.id,
            starts_on=created.starts_on,
            ends_on=created.ends_on,
            reason=created.reason,
            note=created.note,
            is_withdrawn=False,
            is_covered=False,
        )

    async def withdraw_my_unavailability(
        self, principal: Principal, unavailability_id: str, *, uow: TransportOpsUnitOfWork
    ) -> None:
        """Only before the office has arranged cover: withdrawing would undo their work."""
        async with uow:
            driver = await self._driver(uow, principal)
            item = await uow.unavailability.get(StaffUnavailabilityId(unavailability_id))
            if item is None or item.staff_id != driver.staff_id:
                raise NotFoundError(f"Unavailability {unavailability_id} not found.")
            if item.withdrawn_at is not None:
                return
            if any(c.withdrawn_at is None for c in await uow.covers.list_for_unavailability(item.id)):
                raise RuleViolationError(
                    "A substitute has already been arranged. Contact the office to change this."
                )
        await self._operations.withdraw_unavailability(unavailability_id, actor=principal, uow=uow)

    @staticmethod
    async def _unavailability_dto(
        uow: TransportOpsUnitOfWork, item: StaffUnavailability
    ) -> MyUnavailabilityDTO:
        return MyUnavailabilityDTO(
            id=str(item.id),
            starts_on=item.starts_on,
            ends_on=item.ends_on,
            reason=item.reason.value,
            note=item.note,
            is_withdrawn=item.withdrawn_at is not None,
            is_covered=any(
                c.withdrawn_at is None for c in await uow.covers.list_for_unavailability(item.id)
            ),
        )

    # ---- incidents ------------------------------------------------------------------------

    async def my_incidents(
        self, principal: Principal, *, uow: TransportOpsUnitOfWork
    ) -> list[MyIncidentDTO]:
        async with uow:
            driver = await self._driver(uow, principal)
            incidents = await uow.incidents.list_reported_by(str(driver.staff_id))
            return [_incident_dto(i) for i in incidents]

    async def report_incident(
        self,
        principal: Principal,
        *,
        category: str,
        severity: str,
        occurred_at: datetime | None,
        title: str,
        description: str | None,
        trip_id: str | None,
        uow: TransportOpsUnitOfWork,
    ) -> MyIncidentDTO:
        """Records an incident in the office's log with the driver as its reporter. A trip may
        be named only if it is the driver's own; it supplies the bus and the route."""
        async with uow:
            driver = await self._driver(uow, principal)
            if trip_id is not None:
                trip = await uow.trips.get(TripId(trip_id))
                if trip is None or trip.driver_id != driver.id:
                    raise NotFoundError(f"Trip {trip_id} not found.")
            organization_id = str(driver.organization_id)
            staff_id = str(driver.staff_id)
        occurred_at = occurred_at or self._clock.now()
        if occurred_at.tzinfo is not None and occurred_at > self._clock.now() + timedelta(minutes=5):
            raise ValidationError("An incident cannot be in the future.")
        created = await self._incidents.record(
            RecordIncidentCommand(
                organization_id=organization_id,
                category=category,
                severity=severity,
                occurred_at=occurred_at,
                title=title,
                description=description,
                trip_id=trip_id,
                staff_ids=(staff_id,),
                reported_by_staff_id=staff_id,
                actor=principal,
            ),
            uow=uow,
        )
        return MyIncidentDTO(
            id=created.id,
            category=created.category,
            severity=created.severity,
            status=created.status,
            occurred_at=created.occurred_at,
            title=created.title,
            description=created.description,
            trip_id=created.trip_id,
            created_at=created.created_at,
            closed_at=created.closed_at,
        )

    # ---- notification recipients (used by `notifications`' subscribers) --------------------

    async def driver_user_id_for_trip(
        self, trip_id: str, *, uow: TransportOpsUnitOfWork
    ) -> tuple[Trip | None, str | None]:
        """The trip and its driver's login, for telling a driver their trip was cancelled."""
        async with uow:
            trip = await uow.trips.get(TripId(trip_id))
            if trip is None:
                return None, None
            driver = await uow.drivers.get(trip.driver_id)
            return trip, (str(driver.user_id) if driver is not None else None)

    async def user_id_for_staff(self, staff_id: str, *, uow: TransportOpsUnitOfWork) -> str | None:
        """The login of a staff member who has driver access, else `None` (only drivers log in)."""
        async with uow:
            driver = await uow.drivers.get_by_staff_id(TransportStaffId(staff_id))
            return str(driver.user_id) if driver is not None else None

    # ---- student attendance & stop assignment ---------------------------------------------

    async def get_trip_attendance(
        self, principal: Principal, trip_id: str, *, uow: TransportOpsUnitOfWork
    ) -> list[MyAttendanceDTO]:
        async with uow:
            trip = await uow.trips.get(TripId(trip_id))
            if trip is None:
                raise NotFoundError(f"Trip {trip_id} not found.")

            if principal.role == Role.PARENT:
                parent = await uow.parents.get_by_user_id(UserId(principal.user_id))
                if parent is None or not _is_active_parent(parent):
                    raise NotFoundError("No Parent profile is linked to this account.")
            else:
                driver = await self._driver(uow, principal)
                if trip.driver_id != driver.id:
                    raise NotFoundError(f"Trip {trip_id} not found.")

            records = await uow.attendances.list_for_trip(trip_id)
            if principal.role == Role.PARENT:
                own = {str(l.student_id) for l in await uow.student_parents.list_by_parent(parent.id)}
                records = [r for r in records if r.student_id in own]
            return [
                MyAttendanceDTO(
                    id=r.id,
                    trip_id=r.trip_id,
                    student_id=r.student_id,
                    vehicle_id=r.vehicle_id,
                    route_id=r.route_id,
                    attendance_date=r.attendance_date,
                    status=r.status,
                    marked_at=r.marked_at,
                    notes=r.notes,
                )
                for r in records
            ]

    async def record_trip_attendance(
        self,
        principal: Principal,
        trip_id: str,
        *,
        student_id: str,
        status: str = "present",
        notes: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> MyAttendanceDTO:
        async with uow:
            trip = await uow.trips.get(TripId(trip_id))
            if trip is None:
                raise NotFoundError(f"Trip {trip_id} not found.")

            if principal.role == Role.PARENT:
                parent = await uow.parents.get_by_user_id(UserId(principal.user_id))
                if parent is None or not _is_active_parent(parent):
                    raise NotFoundError("No Parent profile is linked to this account.")
                links = await uow.student_parents.list_by_parent(parent.id)
                child_student_ids = {str(l.student_id) for l in links}
                if student_id not in child_student_ids:
                    raise NotFoundError(f"Student {student_id} is not linked to this parent.")
                student = await uow.students.get(StudentId(student_id))
                if student is None or str(student.organization_id) != str(parent.organization_id):
                    raise NotFoundError(f"Student {student_id} not found.")
                org_id = str(parent.organization_id)
            else:
                driver = await self._driver(uow, principal)
                if trip.driver_id != driver.id:
                    raise NotFoundError(f"Trip {trip_id} not found.")
                student = await uow.students.get(StudentId(student_id))
                if student is None or str(student.organization_id) != str(driver.organization_id):
                    raise NotFoundError(f"Student {student_id} not found.")
                org_id = str(driver.organization_id)

            record = await uow.attendances.record_attendance(
                id=UlidGenerator().new_id(),
                organization_id=org_id,
                trip_id=str(trip.id),
                student_id=str(student.id),
                vehicle_id=str(trip.vehicle_id) if trip.vehicle_id else None,
                route_id=str(trip.route_id) if trip.route_id else None,
                attendance_date=trip.scheduled_date,
                status=status,
                marked_by_user_id=principal.user_id,
                marked_at=self._clock.now(),
                notes=notes,
            )
            await uow.commit()
            return MyAttendanceDTO(
                id=record.id,
                trip_id=record.trip_id,
                student_id=record.student_id,
                vehicle_id=record.vehicle_id,
                route_id=record.route_id,
                attendance_date=record.attendance_date,
                status=record.status,
                marked_at=record.marked_at,
                notes=record.notes,
            )

    async def report_student_absence(
        self,
        principal: Principal,
        student_id: str,
        *,
        attendance_date: date | None = None,
        trip_id: str | None = None,
        notes: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> list[MyAttendanceDTO]:
        """Allows a parent to mark their child absent ('Yaa la soo marin') for today's trip(s)."""
        # The family lives in Mogadishu: "today" must not flip at 21:00 UTC.
        target_date = attendance_date or self._clock.now().astimezone(_MOGADISHU).date()
        async with uow:
            parent = await uow.parents.get_by_user_id(UserId(principal.user_id))
            if parent is None or not _is_active_parent(parent):
                raise NotFoundError("No Parent profile is linked to this account.")
            links = await uow.student_parents.list_by_parent(parent.id)
            child_student_ids = {str(l.student_id) for l in links}
            if student_id not in child_student_ids:
                raise NotFoundError(f"Student {student_id} is not linked to this parent.")

            student = await uow.students.get(StudentId(student_id))
            if student is None or str(student.organization_id) != str(parent.organization_id):
                raise NotFoundError(f"Student {student_id} not found.")

            assignment = await uow.student_assignments.active_assignment_for_student(
                StudentId(student_id)
            )
            if assignment is None:
                raise ValidationError("This child has no bus yet, so there is no trip to skip.")

            def _rides(t: Trip) -> bool:
                if assignment.vehicle_id and str(t.vehicle_id) == str(assignment.vehicle_id):
                    return True
                return bool(assignment.route_id and str(t.route_id) == str(assignment.route_id))

            if trip_id:
                trip = await uow.trips.get(TripId(trip_id))
                # A trip id from the client is only a hint: it must be this child's own bus.
                if trip is None or not _rides(trip):
                    raise NotFoundError(f"Trip {trip_id} not found.")
                candidates = [trip]
            else:
                # Only this child's own bus. Never "every trip in the organization".
                candidates = [t for t in await uow.trips.list_between(target_date, target_date) if _rides(t)]
            target_trips = [
                t
                for t in candidates
                if t.status in (TripStatus.SCHEDULED, TripStatus.IN_PROGRESS, TripStatus.INTERRUPTED)
            ]
            if not target_trips:
                raise ValidationError("There is no trip left today for this child.")

            absence_notes = notes or "Waalidka ayaa xaqiijiyay maqnaansho (Yaa la soo marin)"
            results: list[MyAttendanceDTO] = []
            for t in target_trips:
                existing = await uow.attendances.get_for_trip_student(
                    str(t.id), str(student.id), target_date
                )
                if existing is not None and existing.status == "present":
                    raise ConflictError("Your child is already marked as on the bus.")
                rec = await uow.attendances.record_attendance(
                    id=UlidGenerator().new_id(),
                    organization_id=str(parent.organization_id),
                    trip_id=str(t.id),
                    student_id=str(student.id),
                    vehicle_id=str(t.vehicle_id) if t.vehicle_id else (str(assignment.vehicle_id) if assignment else None),
                    route_id=str(t.route_id) if t.route_id else (str(assignment.route_id) if assignment else None),
                    attendance_date=target_date,
                    status="absent",
                    marked_by_user_id=principal.user_id,
                    marked_at=self._clock.now(),
                    notes=absence_notes,
                )
                uow.record_events(
                    [
                        student_absence_reported(
                            trip_id=str(t.id),
                            organization_id=str(parent.organization_id),
                            student_id=str(student.id),
                            vehicle_id=str(t.vehicle_id) if t.vehicle_id else None,
                            attendance_date=target_date.isoformat(),
                            occurred_at=self._clock.now(),
                            actor_id=principal.user_id,
                        )
                    ]
                )
                results.append(
                    MyAttendanceDTO(
                        id=rec.id,
                        trip_id=rec.trip_id,
                        student_id=rec.student_id,
                        vehicle_id=rec.vehicle_id,
                        route_id=rec.route_id,
                        attendance_date=rec.attendance_date,
                        status=rec.status,
                        marked_at=rec.marked_at,
                        notes=rec.notes,
                    )
                )
            await uow.commit()
            return results

    async def absence_notice_context(
        self, trip_id: str, student_id: str, *, uow: TransportOpsUnitOfWork
    ) -> tuple[Trip | None, str | None, str | None]:
        """The trip, its driver's login and the child's name, for telling the driver."""
        async with uow:
            trip = await uow.trips.get(TripId(trip_id))
            if trip is None:
                return None, None, None
            driver = await uow.drivers.get(trip.driver_id)
            student = await uow.students.get(StudentId(student_id))
            return (
                trip,
                str(driver.user_id) if driver is not None else None,
                student.full_name if student is not None else None,
            )

    # ---- a parent chooses where their child is picked up ----------------------------------------

    async def my_student_stop_options(
        self, principal: Principal, student_id: str, *, uow: TransportOpsUnitOfWork
    ) -> dict[str, Any]:
        """Where this child can be picked up: the shared stops of their route (names and order,
        never another family's home stop, never coordinates), and the routes to pick from when the
        child has none yet."""
        async with uow:
            parent, student = await self._own_child(uow, principal, student_id)
            assignment = await uow.student_assignments.active_assignment_for_student(student.id)
            route = (
                await uow.routes.get(assignment.route_id)
                if assignment is not None and assignment.route_id is not None
                else None
            )
            options: dict[str, Any] = {
                "student_id": str(student.id),
                "route_id": str(route.id) if route else None,
                "route_name": route.name if route else None,
                "current_stop_id": str(assignment.pickup_stop_id)
                if assignment is not None and assignment.pickup_stop_id
                else None,
                "stops": [],
                "routes": [],
            }
            if route is not None:
                options["stops"] = [
                    {"id": str(s.id), "name": s.name, "sequence_no": s.sequence_no}
                    for s in sorted(route.stops, key=lambda x: x.sequence_no)
                    if not s.is_home or str(s.id) == options["current_stop_id"]
                ]
            else:
                options["routes"] = [
                    {"id": str(r.id), "name": r.name}
                    for r in await uow.routes.list_all()
                    if r.vehicle_id is not None
                ]
            return options

    async def my_student_route_stops(
        self, principal: Principal, student_id: str, *, uow: TransportOpsUnitOfWork
    ) -> list[dict[str, Any]]:
        """Where the child's bus passes, for the parent's map: the route's shared stops plus the
        child's own pickup point. Another family's home stop is never included (ADR-0067 §4)."""
        async with uow:
            _, student = await self._own_child(uow, principal, student_id)
            assignment = await uow.student_assignments.active_assignment_for_student(student.id)
            if assignment is None or assignment.route_id is None:
                return []
            route = await uow.routes.get(assignment.route_id)
            if route is None:
                return []
            own = str(assignment.pickup_stop_id) if assignment.pickup_stop_id else None
            return [
                {
                    "id": str(s.id),
                    "name": s.name,
                    "sequence_no": s.sequence_no,
                    "latitude": s.latitude,
                    "longitude": s.longitude,
                    "is_mine": str(s.id) == own,
                }
                for s in sorted(route.stops, key=lambda x: x.sequence_no)
                if not s.is_home or str(s.id) == own
            ]

    async def choose_my_student_stop(
        self,
        principal: Principal,
        student_id: str,
        *,
        stop_id: str | None = None,
        route_id: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        stop_name: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> dict[str, Any]:
        """Either an existing shared stop, or a new private one at the phone's location."""
        if (stop_id is None) == (latitude is None or longitude is None):
            raise ValidationError("Choose a stop, or share your location, not both and not neither.")
        async with uow:
            parent, student = await self._own_child(uow, principal, student_id)
            assignment = await uow.student_assignments.active_assignment_for_student(student.id)
            rid = (
                str(assignment.route_id)
                if assignment is not None and assignment.route_id is not None
                else route_id
            )
            if rid is None:
                raise ValidationError("Choose a route first.")
            route = await uow.routes.get(RouteId(rid))
            if route is None or str(route.organization_id) != str(student.organization_id):
                raise NotFoundError("Route not found.")
            if route.vehicle_id is None:
                raise ValidationError("This route has no bus yet.")
            if stop_id is not None:
                stop = next((s for s in route.stops if str(s.id) == stop_id), None)
                # A home stop of another family is indistinguishable from a missing one.
                if stop is None or (
                    stop.is_home
                    and not (assignment is not None and str(assignment.pickup_stop_id) == stop_id)
                ):
                    raise NotFoundError("Stop not found.")
                is_new = False
            else:
                name = (stop_name or "").strip() or f"Guriga {student.full_name}"
                stop = route.add_stop(
                    id=StopId(UlidGenerator().new_id()),
                    name=name[:160],
                    latitude=latitude,
                    longitude=longitude,
                    sequence_no=max([x.sequence_no for x in route.stops], default=0) + 1,
                    geofence_radius_m=150,
                    is_home=True,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.record_events(route.pull_domain_events())
                uow.routes.flush_tracked_changes()
                await uow._session.flush()
                is_new = True
            if assignment is not None and assignment.status == StudentAssignmentStatus.ACTIVE:
                assignment.route_id = route.id
                assignment.pickup_stop_id = stop.id
                assignment.dropoff_stop_id = stop.id
                assignment.updated_at = self._clock.now()
            else:
                assignment = StudentAssignment.assign(
                    id=StudentAssignmentId(UlidGenerator().new_id()),
                    organization_id=student.organization_id,
                    student_id=student.id,
                    student_organization_id=student.organization_id,
                    route_id=route.id,
                    route_organization_id=route.organization_id,
                    pickup_stop_id=stop.id,
                    dropoff_stop_id=stop.id,
                    vehicle_id=route.vehicle_id,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.student_assignments.add(assignment)
                uow.record_events(assignment.pull_domain_events())
            uow.record_events(
                [
                    student_stop_chosen(
                        student_id=str(student.id),
                        organization_id=str(student.organization_id),
                        route_id=str(route.id),
                        stop_id=str(stop.id),
                        vehicle_id=str(route.vehicle_id),
                        is_new_stop=is_new,
                        occurred_at=self._clock.now(),
                        actor_id=principal.user_id,
                    )
                ]
            )
            await uow.commit()
            return {"student_id": str(student.id), "route_id": str(route.id), "stop_id": str(stop.id), "stop_name": stop.name}

    async def _own_child(self, uow: TransportOpsUnitOfWork, principal: Principal, student_id: str):
        parent = await uow.parents.get_by_user_id(UserId(principal.user_id))
        if parent is None or not _is_active_parent(parent):
            raise NotFoundError("No Parent profile is linked to this account.")
        links = await uow.student_parents.list_by_parent(parent.id)
        if student_id not in {str(l.student_id) for l in links}:
            raise NotFoundError(f"Student {student_id} is not linked to this parent.")
        student = await uow.students.get(StudentId(student_id))
        if student is None or str(student.organization_id) != str(parent.organization_id):
            raise NotFoundError(f"Student {student_id} not found.")
        return parent, student

    async def stop_notice_context(
        self, student_id: str, vehicle_id: str | None, *, uow: TransportOpsUnitOfWork
    ) -> tuple[str | None, list[str]]:
        """The child's name and the logins of the drivers on that bus today, to tell them."""
        async with uow:
            student = await uow.students.get(StudentId(student_id))
            if student is None or vehicle_id is None:
                return None, []
            today = self._today()
            crew = await uow.staff_assignments.list_between(
                today, today, vehicle_id=VehicleId(vehicle_id)
            )
            drivers = await uow.drivers.list_by_staff_ids([str(c.staff_id) for c in crew])
            return student.full_name, [str(d.user_id) for d in drivers if d.user_id]

    async def assign_student_stop(
        self,
        principal: Principal,
        *,
        student_id: str,
        route_id: str,
        latitude: float,
        longitude: float,
        stop_name: str | None = None,
        geofence_radius_m: int = 500,
        uow: TransportOpsUnitOfWork,
    ) -> dict[str, Any]:
        if principal.role not in (Role.DRIVER, Role.ORG_ADMIN):
            # A parent chooses their own child's stop through `choose_my_student_stop`.
            raise AuthorizationError("Only a driver or the organization admin may place a stop.")
        async with uow:
            driver = None
            if principal.role == Role.DRIVER:
                driver = await uow.drivers.get_by_user_id(UserId(principal.user_id))
            org_id = str(driver.organization_id) if driver else principal.org_id

            student = await uow.students.get(StudentId(student_id))
            if student is None or (org_id and str(student.organization_id) != str(org_id)):
                raise NotFoundError(f"Student {student_id} not found.")
            route = await uow.routes.get(RouteId(route_id))
            if route is None or (org_id and str(route.organization_id) != str(org_id)):
                raise NotFoundError(f"Route {route_id} not found.")

            name = (
                stop_name.strip()
                if stop_name and stop_name.strip()
                else f"Guriga {student.full_name}"
            )
            seq = max([s.sequence_no for s in route.stops], default=0) + 1
            stop_id = StopId(UlidGenerator().new_id())
            stop = route.add_stop(
                id=stop_id,
                name=name,
                latitude=latitude,
                longitude=longitude,
                sequence_no=seq,
                geofence_radius_m=geofence_radius_m or 500,
                is_home=True,
                clock=self._clock,
                actor_id=principal.user_id,
            )
            uow.record_events(route.pull_domain_events())
            # Flush the new Stop row to the database NOW so the StudentAssignment
            # FK (pickup_stop_id / dropoff_stop_id → stops.id) can resolve.
            # flush_tracked_changes() is only called inside commit(); we need the
            # stop to exist in the DB *before* we insert/update the assignment row.
            uow.routes.flush_tracked_changes()
            await uow._session.flush()

            # Find active assignment or create new
            existing = await uow.student_assignments.active_assignment_for_student(student.id)
            vehicle_id = None
            if existing and existing.vehicle_id:
                vehicle_id = existing.vehicle_id
            elif driver is not None:
                trips = await uow.trips.list_between(self._today(), self._today())
                my_trips = [t for t in trips if t.driver_id == driver.id]
                if my_trips and my_trips[0].vehicle_id:
                    vehicle_id = my_trips[0].vehicle_id

            if existing is not None and existing.status == StudentAssignmentStatus.ACTIVE:
                existing.route_id = route.id
                existing.pickup_stop_id = stop.id
                existing.dropoff_stop_id = stop.id
                if vehicle_id:
                    existing.vehicle_id = vehicle_id
                existing.updated_at = self._clock.now()
                assignment = existing
            else:
                assignment = StudentAssignment.assign(
                    id=StudentAssignmentId(UlidGenerator().new_id()),
                    organization_id=student.organization_id,
                    student_id=student.id,
                    student_organization_id=student.organization_id,
                    route_id=route.id,
                    route_organization_id=route.organization_id,
                    pickup_stop_id=stop.id,
                    dropoff_stop_id=stop.id,
                    vehicle_id=vehicle_id,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.student_assignments.add(assignment)
                uow.record_events(assignment.pull_domain_events())

            # Auto-assign any siblings sharing the same parent(s)
            parent_links = await uow.student_parents.list_by_student(student.id)
            parent_ids = [l.parent_id for l in parent_links]
            if parent_ids:
                all_family_links = await uow.student_parents.list_by_parents(parent_ids)
                sibling_student_ids = {
                    l.student_id for l in all_family_links if l.student_id != student.id
                }
                for sib_id in sibling_student_ids:
                    sib_assignment = await uow.student_assignments.active_assignment_for_student(sib_id)
                    if sib_assignment is not None and sib_assignment.status == StudentAssignmentStatus.ACTIVE:
                        sib_assignment.route_id = route.id
                        sib_assignment.pickup_stop_id = stop.id
                        sib_assignment.dropoff_stop_id = stop.id
                        if vehicle_id:
                            sib_assignment.vehicle_id = vehicle_id
                        sib_assignment.updated_at = self._clock.now()
                    elif sib_assignment is None:
                        sib_student = await uow.students.get(sib_id)
                        if sib_student and str(sib_student.organization_id) == str(student.organization_id):
                            new_sib_assignment = StudentAssignment.assign(
                                id=StudentAssignmentId(UlidGenerator().new_id()),
                                organization_id=student.organization_id,
                                student_id=sib_student.id,
                                student_organization_id=sib_student.organization_id,
                                route_id=route.id,
                                route_organization_id=route.organization_id,
                                pickup_stop_id=stop.id,
                                dropoff_stop_id=stop.id,
                                vehicle_id=vehicle_id,
                                clock=self._clock,
                                actor_id=principal.user_id,
                            )
                            uow.student_assignments.add(new_sib_assignment)
                            uow.record_events(new_sib_assignment.pull_domain_events())

            await uow.commit()

            return {
                "stop_id": str(stop.id),
                "stop_name": stop.name,
                "route_id": str(route.id),
                "student_id": str(student.id),
                "latitude": stop.latitude,
                "longitude": stop.longitude,
                "geofence_radius_m": stop.geofence_radius_m or 500,
                "assignment_id": str(assignment.id),
                "status": assignment.status.value,
            }

    async def my_routes(
        self,
        principal: Principal,
        *,
        vehicle_id: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> list[dict[str, Any]]:
        async with uow:
            routes = await uow.routes.list_all()
            allowed_route_ids: set[str] | None = None
            if principal.role == Role.DRIVER:
                driver = await self._driver(uow, principal)
                assigned_vehicle_ids = await self._driver_vehicle_ids(uow, driver)
                if vehicle_id is not None and vehicle_id not in assigned_vehicle_ids:
                    raise AuthorizationError(
                        "Driver may only view routes assigned to their bus."
                    )
                vehicle_ids = {vehicle_id} if vehicle_id else assigned_vehicle_ids
                allowed_route_ids = {
                    str(route.id)
                    for route in routes
                    if route.vehicle_id is not None
                    and str(route.vehicle_id) in vehicle_ids
                    and route.status.value == "active"
                }
            return [
                {
                    "id": str(r.id),
                    "name": r.name,
                    "stop_count": len(r.stops),
                    "stops": [
                        {
                            "id": str(st.id),
                            "name": st.name,
                            "latitude": st.latitude,
                            "longitude": st.longitude,
                            "sequence_no": st.sequence_no,
                        }
                        for st in sorted(r.stops, key=lambda s: s.sequence_no)
                    ],
                }
                for r in sorted(routes, key=lambda x: x.name)
                if allowed_route_ids is None or str(r.id) in allowed_route_ids
            ]

    async def my_students(
        self,
        principal: Principal,
        *,
        vehicle_id: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> list[dict[str, Any]]:
        async with uow:
            today = self._today()
            target_vehicle_ids: set[str] = set()
            org_id: str | None = principal.org_id
            driver: Driver | None = None
            if principal.role == Role.DRIVER:
                driver = await self._driver(uow, principal)
                org_id = str(driver.organization_id)
                allowed_ids = await self._driver_vehicle_ids(uow, driver)
                if vehicle_id:
                    if vehicle_id not in allowed_ids:
                        raise AuthorizationError(
                            "Driver may only view students on buses they are assigned to."
                        )
                    target_vehicle_ids.add(vehicle_id)
                else:
                    target_vehicle_ids.update(allowed_ids)
            elif vehicle_id:
                target_vehicle_ids.add(vehicle_id)

            inferred_vehicle_by_assignment: dict[str, str] = {}
            if target_vehicle_ids:
                assignments = await uow.student_assignments.list_active_for_vehicles(
                    [VehicleId(v) for v in target_vehicle_ids]
                )
                seen_asg_ids = {str(a.id) for a in assignments}
                route_to_vehicle = await self._routes_for_vehicles(
                    uow, target_vehicle_ids, driver=driver, assignments=assignments, today=today
                )
                if route_to_vehicle and hasattr(
                    uow.student_assignments, "list_active_for_route_vehicle"
                ):
                    for rid, vid in route_to_vehicle.items():
                        for ra in await uow.student_assignments.list_active_for_route_vehicle(
                            RouteId(rid), VehicleId(vid)
                        ):
                            if str(ra.id) in seen_asg_ids:
                                continue
                            seen_asg_ids.add(str(ra.id))
                            if ra.vehicle_id is None:
                                inferred_vehicle_by_assignment[str(ra.id)] = vid
                            assignments.append(ra)
            elif principal.role != Role.DRIVER:
                assignments = [
                    a for a in await uow.student_assignments.list_all()
                    if a.status.value == "active"
                ]
            else:
                assignments = []

            routes = {str(r.id): r for r in await uow.routes.list_all()}
            student_ids = [str(a.student_id) for a in assignments]
            students = {
                str(s.id): s
                for s in await uow.students.list_by_ids(student_ids)
            }
            parent_links = (
                await uow.student_parents.list_by_students([StudentId(sid) for sid in students])
                if students
                else []
            )
            parent_ids = list({str(l.parent_id) for l in parent_links})
            parents = (
                {str(p.id): p for p in await uow.parents.list_by_ids(parent_ids)}
                if parent_ids
                else {}
            )
            primary_parent_by_student: dict[str, Parent] = {}
            for link in parent_links:
                sid = str(link.student_id)
                par = parents.get(str(link.parent_id))
                if par is None:
                    continue
                if sid not in primary_parent_by_student or link.is_primary:
                    primary_parent_by_student[sid] = par

            v_summaries: dict[str, VehicleSummary] = {}
            vids = list(
                {
                    vid
                    for a in assignments
                    if (
                        vid := (
                            str(a.vehicle_id)
                            if a.vehicle_id
                            else inferred_vehicle_by_assignment.get(str(a.id))
                        )
                    )
                }
            )
            if vids and org_id:
                v_summaries = await self._vehicles.summaries(vids, organization_id=org_id)

            seen_students: set[str] = set()
            result = []
            for a in assignments:
                sid = str(a.student_id)
                if sid in seen_students:
                    continue
                s = students.get(sid)
                if s is None:
                    continue
                seen_students.add(sid)
                route_name = None
                stop_name = None
                if a.route_id:
                    route = routes.get(str(a.route_id))
                    if route:
                        route_name = route.name
                        if a.pickup_stop_id:
                            for st in route.stops:
                                if st.id == a.pickup_stop_id:
                                    stop_name = st.name
                                    break
                vid = (
                    str(a.vehicle_id)
                    if a.vehicle_id
                    else inferred_vehicle_by_assignment.get(str(a.id))
                )
                veh = v_summaries.get(vid) if vid else None
                par = primary_parent_by_student.get(sid)
                result.append({
                    "id": str(s.id),
                    "full_name": s.full_name,
                    "current_route_name": route_name,
                    "current_stop_name": stop_name,
                    "vehicle_id": vid,
                    "vehicle_label": (
                        f"{veh.label} ({veh.plate_no})"
                        if veh and veh.label
                        else (veh.plate_no if veh else None)
                    ),
                    "parent_id": str(par.id) if par else None,
                    "parent_name": par.full_name if par else None,
                    "parent_phone": str(par.phone) if par and par.phone else None,
                })
            result.sort(key=lambda x: x["full_name"])
            return result

    async def _routes_for_vehicles(
        self,
        uow: TransportOpsUnitOfWork,
        vehicle_ids: set[str],
        *,
        driver: Driver | None,
        assignments: list[StudentAssignment],
        today: date,
    ) -> dict[str, str]:
        """Collects {route_id: vehicle_id} operated by `vehicle_ids` so route-only
        student assignments (`vehicle_id IS NULL`) still surface on the driver's bus roster."""
        route_to_vehicle: dict[str, str] = {}
        for a in assignments:
            if a.route_id and a.vehicle_id and str(a.vehicle_id) in vehicle_ids:
                route_to_vehicle.setdefault(str(a.route_id), str(a.vehicle_id))
        if driver is not None and driver.staff_id:
            for sa in await uow.staff_assignments.list_for(staff_id=driver.staff_id):
                if (
                    sa.vehicle_id
                    and str(sa.vehicle_id) in vehicle_ids
                    and sa.route_id
                    and sa.starts_on <= today
                    and (sa.ends_on is None or sa.ends_on >= today)
                ):
                    route_to_vehicle.setdefault(str(sa.route_id), str(sa.vehicle_id))
        timetable_repo = getattr(uow, "timetable", None)
        if timetable_repo is not None:
            for entry in await timetable_repo.list_all():
                if (
                    entry.is_active
                    and entry.route_id
                    and entry.vehicle_id
                    and str(entry.vehicle_id) in vehicle_ids
                    and entry.valid_from <= today
                    and (entry.valid_until is None or entry.valid_until >= today)
                ):
                    route_to_vehicle.setdefault(str(entry.route_id), str(entry.vehicle_id))
        trips = await uow.trips.list_between(today - timedelta(days=90), today + timedelta(days=30))
        for t in trips:
            if t.route_id and t.vehicle_id and str(t.vehicle_id) in vehicle_ids:
                route_to_vehicle.setdefault(str(t.route_id), str(t.vehicle_id))
        return route_to_vehicle

    # ---- driver bus student management (Web & Mobile) -------------------------------------

    async def _driver_vehicle_ids(
        self, uow: TransportOpsUnitOfWork, driver: Driver
    ) -> set[str]:
        """Return the driver's one active bus, never buses inferred from old trips.

        Staff assignments are authoritative; active cover or timetable assignment is a fallback
        for deployments that predate the staff assignment link. Trip history is deliberately not
        an ownership source because it made old cover buses appear in the driver's portal.
        """
        today = self._today()
        vehicle_ids: set[str] = set()
        staff_assignments = (
            await uow.staff_assignments.list_for(staff_id=driver.staff_id)
            if driver.staff_id
            else []
        )
        for sa in staff_assignments:
            if sa.vehicle_id and sa.starts_on <= today and (sa.ends_on is None or sa.ends_on >= today):
                vehicle_ids.add(str(sa.vehicle_id))
        if vehicle_ids:
            return {sorted(vehicle_ids)[-1]}
        if driver.staff_id:
            covers_repo = getattr(uow, "covers", None)
            if covers_repo is not None:
                for cov in await covers_repo.list_overlapping(today, today):
                    if (
                        cov.withdrawn_at is None
                        and cov.substitute_staff_id == driver.staff_id
                        and cov.vehicle_id
                    ):
                        vehicle_ids.add(str(cov.vehicle_id))
        timetable_repo = getattr(uow, "timetable", None)
        if timetable_repo is not None:
            for entry in await timetable_repo.list_all():
                if (
                    entry.default_driver_id == driver.id
                    and entry.is_active
                    and entry.valid_from <= today
                    and (entry.valid_until is None or entry.valid_until >= today)
                    and entry.vehicle_id
                ):
                    vehicle_ids.add(str(entry.vehicle_id))
        return {sorted(vehicle_ids)[-1]} if vehicle_ids else set()

    async def _select_target_vehicle_id(
        self,
        uow: TransportOpsUnitOfWork,
        driver: Driver,
        requested_vehicle_id: str | None,
    ) -> VehicleId:
        allowed = await self._driver_vehicle_ids(uow, driver)
        if not allowed:
            raise ValidationError(
                "Driver has no assigned bus. Ask an Organization Admin to assign a bus first.",
                details={"field": "vehicle_id"},
            )
        if requested_vehicle_id:
            if requested_vehicle_id not in allowed:
                raise AuthorizationError(
                    "Driver may only manage students on buses they are assigned to."
                )
            return VehicleId(requested_vehicle_id)
        if len(allowed) == 1:
            return VehicleId(next(iter(allowed)))
        raise ValidationError(
            "Select which assigned bus this action applies to.",
            details={"field": "vehicle_id"},
        )

    async def driver_my_vehicles(
        self, principal: Principal, *, uow: TransportOpsUnitOfWork
    ) -> list[VehicleSummary]:
        async with uow:
            driver = await self._driver(uow, principal)
            allowed = sorted(await self._driver_vehicle_ids(uow, driver))
            org_id = str(driver.organization_id)
        if not allowed:
            return []
        summaries = await self._vehicles.summaries(allowed, organization_id=org_id)
        return [summaries[vid] for vid in allowed if vid in summaries]

    async def driver_transfer_target_vehicles(
        self, principal: Principal, *, uow: TransportOpsUnitOfWork
    ) -> list[VehicleSummary]:
        """Return bus labels in the driver's own organization for transfer destinations only."""
        async with uow:
            driver = await self._driver(uow, principal)
            org_id = str(driver.organization_id)
        return await self._vehicles.organization_summaries(organization_id=org_id)

    async def driver_lookup_parent_by_phone(
        self, principal: Principal, *, phone: str, uow: TransportOpsUnitOfWork
    ) -> DriverParentLookupDTO:
        normalized_str, err = normalize_somali_phone(phone)
        if err:
            raise ValidationError(err, details={"field": "phone"})
        if not normalized_str:
            raise ValidationError("Phone number is required.", details={"field": "phone"})
        normalized = str(PhoneNumber(normalized_str))
        async with uow:
            driver = await self._driver(uow, principal)
            allowed_vehicle_ids = await self._driver_vehicle_ids(uow, driver)
            parent = await uow.parents.get_by_phone(normalized)
            if parent is None:
                return DriverParentLookupDTO(found=False)
            links = await uow.student_parents.list_by_parent(parent.id)
            student_ids = [str(l.student_id) for l in links]
            students = {
                str(s.id): s
                for s in await uow.students.list_by_ids(student_ids)
            }
            active_by_student: dict[str, StudentAssignment] = {}
            vids: set[str] = set()
            for sid in students:
                asg = await uow.student_assignments.active_assignment_for_student(StudentId(sid))
                if (
                    asg is not None
                    and asg.vehicle_id is not None
                    and str(asg.vehicle_id) in allowed_vehicle_ids
                ):
                    active_by_student[sid] = asg
                    vids.add(str(asg.vehicle_id))
            org_id = str(parent.organization_id)

        vehicles = (
            await self._vehicles.summaries(sorted(vids), organization_id=org_id)
            if vids
            else {}
        )
        children: list[DriverParentLookupChildDTO] = []
        veh_labels: list[str] = []
        seen_vids: set[str] = set()
        for sid, stu in sorted(students.items(), key=lambda kv: kv[1].full_name):
            asg = active_by_student.get(sid)
            if asg is None:
                continue
            vid = str(asg.vehicle_id) if asg and asg.vehicle_id else None
            veh = vehicles.get(vid) if vid else None
            if vid and vid not in seen_vids:
                seen_vids.add(vid)
                if veh:
                    veh_labels.append(
                        f"{veh.label} ({veh.plate_no})" if veh.label else veh.plate_no
                    )
            children.append(
                DriverParentLookupChildDTO(
                    student_id=sid,
                    full_name=stu.full_name,
                    status=stu.status.value,
                    vehicle_id=vid,
                    vehicle_plate_no=veh.plate_no if veh else None,
                    vehicle_label=veh.label if veh else None,
                )
            )
        return DriverParentLookupDTO(
            found=True,
            parent_id=str(parent.id),
            full_name=parent.full_name,
            phone=str(parent.phone) if parent.phone else None,
            alternate_phone=str(parent.alternate_phone) if parent.alternate_phone else None,
            address=parent.address,
            emergency_contact_name=parent.emergency_contact_name,
            emergency_contact_phone=(
                str(parent.emergency_contact_phone) if parent.emergency_contact_phone else None
            ),
            existing_vehicle_ids=sorted(seen_vids),
            existing_vehicle_labels=veh_labels,
            children=children,
        )

    async def driver_enroll_students(
        self,
        principal: Principal,
        *,
        vehicle_id: str | None,
        route_id: str | None,
        pickup_stop_id: str | None,
        dropoff_stop_id: str | None,
        existing_parent_id: str | None,
        parent_full_name: str | None,
        parent_email: str | None,
        parent_phone: str | None,
        parent_alternate_phone: str | None,
        parent_address: str | None,
        parent_emergency_contact_name: str | None,
        parent_emergency_contact_phone: str | None,
        parent_notes: str | None,
        children: list[DriverEnrollChildInput],
        note: str | None,
        uow: TransportOpsUnitOfWork,
    ) -> DriverEnrollResultDTO:
        if not children:
            raise ValidationError(
                "At least one student is required.", details={"field": "children"}
            )
        if route_id and ((pickup_stop_id is None) != (dropoff_stop_id is None)):
            raise ValidationError(
                "Provide both pickup_stop_id and dropoff_stop_id, or omit both.",
                details={"fields": ["pickup_stop_id", "dropoff_stop_id"]},
            )

        id_gen = UlidGenerator()
        clean_phone: str | None = None
        if parent_phone and parent_phone.strip():
            norm_phone, phone_err = normalize_somali_phone(parent_phone)
            if phone_err:
                raise ValidationError(phone_err, details={"field": "parent_phone"})
            clean_phone = str(PhoneNumber(norm_phone)) if norm_phone else None
        clean_alt_phone: str | None = None
        if parent_alternate_phone and parent_alternate_phone.strip():
            norm_alt, alt_err = normalize_somali_phone(parent_alternate_phone)
            if alt_err:
                raise ValidationError(alt_err, details={"field": "parent_alternate_phone"})
            clean_alt_phone = str(PhoneNumber(norm_alt)) if norm_alt else None
        clean_emerg_phone: str | None = None
        if parent_emergency_contact_phone and parent_emergency_contact_phone.strip():
            norm_emerg, emerg_err = normalize_somali_phone(parent_emergency_contact_phone)
            if emerg_err:
                raise ValidationError(emerg_err, details={"field": "parent_emergency_contact_phone"})
            clean_emerg_phone = str(PhoneNumber(norm_emerg)) if norm_emerg else None
        clean_email = parent_email.strip() if parent_email and parent_email.strip() else None

        # Pre-check driver + existing parent before provisioning IAM user so we don't orphan a user.
        created_new_parent = False
        provisioned_user_id: str | None = None
        async with uow:
            driver = await self._driver(uow, principal)
            target_vehicle_id = await self._select_target_vehicle_id(uow, driver, vehicle_id)
            parent: Parent | None = None
            if existing_parent_id:
                parent = await uow.parents.get(ParentId(existing_parent_id))
                if parent is None:
                    raise NotFoundError(f"Parent {existing_parent_id} not found.")
            elif clean_phone:
                parent = await uow.parents.get_by_phone(clean_phone)

            if parent is None:
                if not parent_full_name or not parent_full_name.strip():
                    raise ValidationError(
                        "Parent full name is required when registering a new parent.",
                        details={"field": "parent_full_name"},
                    )
                if not clean_phone and not clean_email:
                    raise ValidationError(
                        "Parent phone or email is required to create the parent profile.",
                        details={"field": "parent_phone"},
                    )
                if self._user_provisioning is None:
                    raise RuntimeError("UserProvisioningPort is not configured on SelfServiceApplicationService.")
                driver_org_id = str(driver.organization_id)
            else:
                driver_org_id = str(driver.organization_id)

        if parent is None:
            provisioned_user_id, _ = await self._user_provisioning.create_user_with_temporary_password(  # type: ignore[union-attr]
                organization_id=driver_org_id,
                role=Role.PARENT,
                email=clean_email,
                phone=clean_phone,
                full_name=parent_full_name.strip(),  # type: ignore[union-attr]
                actor=principal,
            )
            created_new_parent = True

        async with uow:
            driver = await self._driver(uow, principal)
            target_vehicle_id = await self._select_target_vehicle_id(uow, driver, vehicle_id)
            route = await ensure_route_exists(uow, RouteId(route_id)) if route_id else None
            if route is not None and pickup_stop_id and dropoff_stop_id:
                ensure_pickup_and_dropoff_stops_exist(
                    route, StopId(pickup_stop_id), StopId(dropoff_stop_id)
                )

            events = []
            if created_new_parent:
                assert provisioned_user_id is not None
                parent = Parent.register(
                    id=ParentId(id_gen.new_id()),
                    organization_id=driver.organization_id,
                    user_id=UserId(provisioned_user_id),
                    full_name=parent_full_name.strip(),  # type: ignore[union-attr]
                    phone=PhoneNumber(clean_phone) if clean_phone else None,
                    alternate_phone=(
                        PhoneNumber(clean_alt_phone)
                        if clean_alt_phone
                        else None
                    ),
                    address=parent_address,
                    emergency_contact_name=parent_emergency_contact_name,
                    emergency_contact_phone=(
                        PhoneNumber(clean_emerg_phone)
                        if clean_emerg_phone
                        else None
                    ),
                    notes=parent_notes,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.parents.add(parent)
                events += parent.pull_domain_events()
            else:
                if existing_parent_id:
                    parent = await uow.parents.get(ParentId(existing_parent_id))
                elif clean_phone:
                    parent = await uow.parents.get_by_phone(clean_phone)
                if parent is None:
                    raise NotFoundError("Parent not found.")
                # Hal Qoys = Hal Bas: move any existing children of this parent on another bus.
                existing_links = await uow.student_parents.list_by_parent(parent.id)
                for link in existing_links:
                    sib_asg = await uow.student_assignments.active_assignment_for_student(
                        link.student_id
                    )
                    if sib_asg is None or sib_asg.vehicle_id == target_vehicle_id:
                        continue
                    prev_vid = sib_asg.vehicle_id
                    sib_asg.transfer(clock=self._clock, actor_id=principal.user_id)
                    events += sib_asg.pull_domain_events()
                    moved_asg = StudentAssignment.assign(
                        id=StudentAssignmentId(id_gen.new_id()),
                        organization_id=driver.organization_id,
                        student_id=link.student_id,
                        student_organization_id=driver.organization_id,
                        route_id=route.id if route else sib_asg.route_id,
                        route_organization_id=route.organization_id if route else driver.organization_id,
                        pickup_stop_id=StopId(pickup_stop_id) if pickup_stop_id else sib_asg.pickup_stop_id,
                        dropoff_stop_id=StopId(dropoff_stop_id) if dropoff_stop_id else sib_asg.dropoff_stop_id,
                        vehicle_id=target_vehicle_id,
                        clock=self._clock,
                        actor_id=principal.user_id,
                    )
                    uow.student_assignments.add(moved_asg)
                    events += moved_asg.pull_domain_events()
                    sib_change = DriverRosterChange.record(
                        id=DriverRosterChangeId(id_gen.new_id()),
                        organization_id=driver.organization_id,
                        driver_id=driver.id,
                        vehicle_id=target_vehicle_id,
                        previous_vehicle_id=prev_vid,
                        action_type=DriverRosterActionType.TRANSFER_TO_BUS,
                        student_id=link.student_id,
                        parent_id=parent.id,
                        student_assignment_id=moved_asg.id,
                        previous_assignment_id=sib_asg.id,
                        route_id=moved_asg.route_id,
                        pickup_stop_id=moved_asg.pickup_stop_id,
                        dropoff_stop_id=moved_asg.dropoff_stop_id,
                        created_new_student=False,
                        created_new_parent=False,
                        note=note or "Walaal la wareejiyay (Hal Qoys = Hal Bas)",
                        clock=self._clock,
                        actor_id=principal.user_id,
                    )
                    uow.driver_roster_changes.add(sib_change)
                    events += sib_change.pull_domain_events()

            enrolled_students: list[MyTripStudentDTO] = []
            recorded_changes: list[DriverRosterChange] = []
            student_names: dict[str, str] = {}
            for child in children:
                student = Student.enroll(
                    id=StudentId(id_gen.new_id()),
                    organization_id=driver.organization_id,
                    full_name=child.full_name.strip(),
                    external_ref=child.external_ref,
                    date_of_birth=child.date_of_birth,
                    gender=Gender(child.gender) if child.gender else None,
                    notes=child.notes,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.students.add(student)
                events += student.pull_domain_events()
                student_names[str(student.id)] = student.full_name

                link = StudentParent.link(
                    student_id=student.id,
                    student_organization_id=student.organization_id,
                    parent_id=parent.id,
                    parent_organization_id=parent.organization_id,
                    relationship=child.relationship,
                    is_primary=child.is_primary,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.student_parents.add(link)
                events += link.pull_domain_events()

                assignment = StudentAssignment.assign(
                    id=StudentAssignmentId(id_gen.new_id()),
                    organization_id=driver.organization_id,
                    student_id=student.id,
                    student_organization_id=student.organization_id,
                    route_id=route.id if route else None,
                    route_organization_id=route.organization_id if route else None,
                    pickup_stop_id=StopId(pickup_stop_id) if pickup_stop_id else None,
                    dropoff_stop_id=StopId(dropoff_stop_id) if dropoff_stop_id else None,
                    vehicle_id=target_vehicle_id,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.student_assignments.add(assignment)
                events += assignment.pull_domain_events()

                change = DriverRosterChange.record(
                    id=DriverRosterChangeId(id_gen.new_id()),
                    organization_id=driver.organization_id,
                    driver_id=driver.id,
                    vehicle_id=target_vehicle_id,
                    action_type=(
                        DriverRosterActionType.ENROLL_WITH_NEW_PARENT
                        if created_new_parent
                        else DriverRosterActionType.ENROLL_UNDER_EXISTING_PARENT
                    ),
                    student_id=student.id,
                    parent_id=parent.id,
                    student_assignment_id=assignment.id,
                    route_id=route.id if route else None,
                    pickup_stop_id=StopId(pickup_stop_id) if pickup_stop_id else None,
                    dropoff_stop_id=StopId(dropoff_stop_id) if dropoff_stop_id else None,
                    created_new_student=True,
                    created_new_parent=created_new_parent,
                    note=note,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.driver_roster_changes.add(change)
                events += change.pull_domain_events()
                recorded_changes.append(change)
                enrolled_students.append(MyTripStudentDTO(str(student.id), student.full_name))

            uow.record_events(events)
            await uow.commit()

        summaries = await self._vehicles.summaries(
            [str(target_vehicle_id)], organization_id=str(parent.organization_id)
        )
        veh = summaries.get(str(target_vehicle_id))
        return DriverEnrollResultDTO(
            parent_id=str(parent.id),
            parent_name=parent.full_name,
            created_new_parent=created_new_parent,
            vehicle_id=str(target_vehicle_id),
            students=enrolled_students,
            changes=[
                DriverRosterChangeItemDTO(
                    id=str(c.id),
                    action_type=c.action_type.value,
                    approval_status=c.approval_status.value,
                    vehicle_id=str(c.vehicle_id),
                    vehicle_plate_no=veh.plate_no if veh else None,
                    vehicle_label=veh.label if veh else None,
                    previous_vehicle_id=None,
                    student_id=str(c.student_id),
                    student_name=student_names.get(str(c.student_id), str(c.student_id)),
                    parent_id=str(parent.id),
                    parent_name=parent.full_name,
                    parent_phone=str(parent.phone) if parent.phone else None,
                    created_new_student=c.created_new_student,
                    created_new_parent=c.created_new_parent,
                    note=c.note,
                    review_note=c.review_note,
                    created_at=c.created_at,
                    reviewed_at=c.reviewed_at,
                )
                for c in recorded_changes
            ],
        )

    async def driver_search_transfer_candidates(
        self,
        principal: Principal,
        *,
        search: str,
        target_vehicle_id: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> list[DriverTransferCandidateDTO]:
        q = search.strip()
        if len(q) < 2:
            return []
        async with uow:
            driver = await self._driver(uow, principal)
            allowed_vids = await self._driver_vehicle_ids(uow, driver)
            source_vehicle_id = target_vehicle_id or (next(iter(allowed_vids)) if allowed_vids else None)
            if source_vehicle_id not in allowed_vids:
                raise AuthorizationError("Driver may only transfer students from their own bus.")
            page = await uow.students.list_page(
                OffsetPageRequest(page=1, page_size=25),
                sort=[],
                filters=[],
                search=q,
            )
            students = [s for s in page.data if s.status.value == "active"]
            if not students:
                return []
            student_ids = [s.id for s in students]
            links = await uow.student_parents.list_by_students(student_ids)
            parent_ids = list({l.parent_id for l in links})
            parents = (
                {str(p.id): p for p in await uow.parents.list_by_ids([str(pid) for pid in parent_ids])}
                if parent_ids
                else {}
            )
            primary_parent_by_student: dict[str, Parent] = {}
            for l in links:
                sid = str(l.student_id)
                par = parents.get(str(l.parent_id))
                if par and (sid not in primary_parent_by_student or l.is_primary):
                    primary_parent_by_student[sid] = par

            routes = {str(r.id): r.name for r in await uow.routes.list_all()}
            active_by_student: dict[str, StudentAssignment] = {}
            vids: set[str] = set()
            for s in students:
                asg = await uow.student_assignments.active_assignment_for_student(s.id)
                if asg is not None:
                    active_by_student[str(s.id)] = asg
                    if asg.vehicle_id:
                        vids.add(str(asg.vehicle_id))
            students = [
                s for s in students
                if (assignment := active_by_student.get(str(s.id))) is not None
                and str(assignment.vehicle_id) == source_vehicle_id
            ]
            org_id = str(driver.organization_id)

        vehicles = (
            await self._vehicles.summaries(sorted(vids), organization_id=org_id)
            if vids
            else {}
        )
        out: list[DriverTransferCandidateDTO] = []
        for s in students:
            sid = str(s.id)
            asg = active_by_student.get(sid)
            cur_vid = str(asg.vehicle_id) if asg and asg.vehicle_id else None
            veh = vehicles.get(cur_vid) if cur_vid else None
            par = primary_parent_by_student.get(sid)
            out.append(
                DriverTransferCandidateDTO(
                    student_id=sid,
                    full_name=s.full_name,
                    status=s.status.value,
                    current_vehicle_id=cur_vid,
                    current_vehicle_label=(
                        f"{veh.label} ({veh.plate_no})"
                        if veh and veh.label
                        else (veh.plate_no if veh else None)
                    ),
                    current_route_name=routes.get(str(asg.route_id)) if asg and asg.route_id else None,
                    parent_id=str(par.id) if par else None,
                    parent_name=par.full_name if par else None,
                    parent_phone=str(par.phone) if par and par.phone else None,
                    sibling_count=0,
                )
            )
        return out

    async def driver_transfer_student(
        self,
        principal: Principal,
        *,
        student_id: str,
        vehicle_id: str | None = None,
        route_id: str | None = None,
        pickup_stop_id: str | None = None,
        dropoff_stop_id: str | None = None,
        note: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> list[DriverRosterChangeItemDTO]:
        if route_id and ((pickup_stop_id is None) != (dropoff_stop_id is None)):
            raise ValidationError(
                "Provide both pickup_stop_id and dropoff_stop_id, or omit both.",
                details={"fields": ["pickup_stop_id", "dropoff_stop_id"]},
            )
        id_gen = UlidGenerator()
        async with uow:
            driver = await self._driver(uow, principal)
            allowed_source_ids = await self._driver_vehicle_ids(uow, driver)
            primary_student = await uow.students.get(StudentId(student_id))
            if primary_student is None:
                raise NotFoundError(f"Student {student_id} not found.")
            source_assignment = await uow.student_assignments.active_assignment_for_student(
                primary_student.id
            )
            if (
                source_assignment is None
                or source_assignment.vehicle_id is None
                or str(source_assignment.vehicle_id) not in allowed_source_ids
            ):
                raise AuthorizationError("Driver may only transfer students from their own bus.")
            if not vehicle_id or vehicle_id == str(source_assignment.vehicle_id):
                raise ValidationError("Choose a different destination bus.", details={"field": "vehicle_id"})
            target_vehicle_id = VehicleId(vehicle_id)
            target_summaries = await self._vehicles.summaries(
                [vehicle_id], organization_id=str(driver.organization_id)
            )
            if vehicle_id not in target_summaries:
                raise NotFoundError("Destination bus not found.")
            route = await ensure_route_exists(uow, RouteId(route_id)) if route_id else None
            if route is not None and pickup_stop_id and dropoff_stop_id:
                ensure_pickup_and_dropoff_stops_exist(
                    route, StopId(pickup_stop_id), StopId(dropoff_stop_id)
                )

            links = await uow.student_parents.list_by_student(primary_student.id)
            parent_ids = [l.parent_id for l in links]
            target_student_ids: list[StudentId] = [primary_student.id]

            students_map = {
                str(s.id): s
                for s in await uow.students.list_by_ids([str(sid) for sid in target_student_ids])
            }
            parents_map = (
                {str(p.id): p for p in await uow.parents.list_by_ids([str(pid) for pid in parent_ids])}
                if parent_ids
                else {}
            )
            primary_parent = parents_map.get(str(parent_ids[0])) if parent_ids else None

            events = []
            changes: list[DriverRosterChange] = []
            for sid in target_student_ids:
                stu = students_map.get(str(sid))
                if stu is None:
                    continue
                existing = await uow.student_assignments.active_assignment_for_student(sid)
                if existing is not None and existing.vehicle_id == target_vehicle_id and route is None:
                    continue
                prev_vid = existing.vehicle_id if existing else None
                prev_asg_id = existing.id if existing else None
                next_route_id = route.id if route else None
                next_pickup = (
                    StopId(pickup_stop_id)
                    if pickup_stop_id
                    else (existing.pickup_stop_id if existing else None)
                )
                next_dropoff = (
                    StopId(dropoff_stop_id)
                    if dropoff_stop_id
                    else (existing.dropoff_stop_id if existing else None)
                )
                if existing is not None:
                    existing.transfer(clock=self._clock, actor_id=principal.user_id)
                    events += existing.pull_domain_events()
                    # The database allows only one active assignment per student. Persist the
                    # old row's status change before adding its replacement, or SQLAlchemy may
                    # INSERT the new active row first and violate that partial unique index.
                    await uow.flush_pending_changes()

                new_asg = StudentAssignment.assign(
                    id=StudentAssignmentId(id_gen.new_id()),
                    organization_id=driver.organization_id,
                    student_id=sid,
                    student_organization_id=stu.organization_id,
                    route_id=next_route_id,
                    route_organization_id=driver.organization_id if next_route_id else None,
                    pickup_stop_id=next_pickup,
                    dropoff_stop_id=next_dropoff,
                    vehicle_id=target_vehicle_id,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.student_assignments.add(new_asg)
                events += new_asg.pull_domain_events()

                change = DriverRosterChange.record(
                    id=DriverRosterChangeId(id_gen.new_id()),
                    organization_id=driver.organization_id,
                    driver_id=driver.id,
                    vehicle_id=target_vehicle_id,
                    previous_vehicle_id=prev_vid,
                    action_type=DriverRosterActionType.TRANSFER_TO_BUS,
                    student_id=sid,
                    parent_id=primary_parent.id if primary_parent else None,
                    student_assignment_id=new_asg.id,
                    previous_assignment_id=prev_asg_id,
                    route_id=next_route_id,
                    pickup_stop_id=next_pickup,
                    dropoff_stop_id=next_dropoff,
                    created_new_student=False,
                    created_new_parent=False,
                    note=note,
                    clock=self._clock,
                    actor_id=principal.user_id,
                )
                uow.driver_roster_changes.add(change)
                events += change.pull_domain_events()
                changes.append(change)

            if not changes:
                raise ValidationError("Student is already assigned to this bus.")

            uow.record_events(events)
            await uow.commit()
            org_id = str(driver.organization_id)

        summaries = await self._vehicles.summaries([str(target_vehicle_id)], organization_id=org_id)
        veh = summaries.get(str(target_vehicle_id))
        return [
            DriverRosterChangeItemDTO(
                id=str(c.id),
                action_type=c.action_type.value,
                approval_status=c.approval_status.value,
                vehicle_id=str(c.vehicle_id),
                vehicle_plate_no=veh.plate_no if veh else None,
                vehicle_label=veh.label if veh else None,
                previous_vehicle_id=str(c.previous_vehicle_id) if c.previous_vehicle_id else None,
                student_id=str(c.student_id),
                student_name=students_map[str(c.student_id)].full_name,
                parent_id=str(primary_parent.id) if primary_parent else None,
                parent_name=primary_parent.full_name if primary_parent else None,
                parent_phone=str(primary_parent.phone) if primary_parent and primary_parent.phone else None,
                created_new_student=False,
                created_new_parent=False,
                note=c.note,
                review_note=c.review_note,
                created_at=c.created_at,
                reviewed_at=c.reviewed_at,
            )
            for c in changes
        ]

    async def driver_remove_student(
        self,
        principal: Principal,
        *,
        student_id: str,
        note: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> DriverRosterChangeItemDTO:
        id_gen = UlidGenerator()
        async with uow:
            driver = await self._driver(uow, principal)
            allowed_vids = await self._driver_vehicle_ids(uow, driver)
            student = await uow.students.get(StudentId(student_id))
            if student is None:
                raise NotFoundError(f"Student {student_id} not found.")
            existing = await uow.student_assignments.active_assignment_for_student(student.id)
            if existing is None or existing.vehicle_id is None:
                raise NotFoundError("Student is not actively assigned to any bus.")
            if str(existing.vehicle_id) not in allowed_vids:
                raise AuthorizationError(
                    "Driver may only remove students assigned to their own bus."
                )

            links = await uow.student_parents.list_by_student(student.id)
            primary_parent: Parent | None = None
            if links:
                primary_link = next((l for l in links if l.is_primary), links[0])
                primary_parent = await uow.parents.get(primary_link.parent_id)

            prev_vid = existing.vehicle_id
            existing.remove(clock=self._clock, actor_id=principal.user_id)
            change = DriverRosterChange.record(
                id=DriverRosterChangeId(id_gen.new_id()),
                organization_id=driver.organization_id,
                driver_id=driver.id,
                vehicle_id=prev_vid,
                previous_vehicle_id=prev_vid,
                action_type=DriverRosterActionType.REMOVE_FROM_BUS,
                student_id=student.id,
                parent_id=primary_parent.id if primary_parent else None,
                student_assignment_id=None,
                previous_assignment_id=existing.id,
                route_id=existing.route_id,
                pickup_stop_id=existing.pickup_stop_id,
                dropoff_stop_id=existing.dropoff_stop_id,
                created_new_student=False,
                created_new_parent=False,
                note=note,
                clock=self._clock,
                actor_id=principal.user_id,
            )
            uow.driver_roster_changes.add(change)
            uow.record_events(
                list(existing.pull_domain_events()) + list(change.pull_domain_events())
            )
            await uow.commit()
            org_id = str(driver.organization_id)

        summaries = await self._vehicles.summaries([str(prev_vid)], organization_id=org_id)
        veh = summaries.get(str(prev_vid))
        return DriverRosterChangeItemDTO(
            id=str(change.id),
            action_type=change.action_type.value,
            approval_status=change.approval_status.value,
            vehicle_id=str(change.vehicle_id),
            vehicle_plate_no=veh.plate_no if veh else None,
            vehicle_label=veh.label if veh else None,
            previous_vehicle_id=str(prev_vid),
            student_id=str(student.id),
            student_name=student.full_name,
            parent_id=str(primary_parent.id) if primary_parent else None,
            parent_name=primary_parent.full_name if primary_parent else None,
            parent_phone=str(primary_parent.phone) if primary_parent and primary_parent.phone else None,
            created_new_student=False,
            created_new_parent=False,
            note=change.note,
            review_note=change.review_note,
            created_at=change.created_at,
            reviewed_at=change.reviewed_at,
        )

    async def driver_my_roster_changes(
        self, principal: Principal, *, uow: TransportOpsUnitOfWork
    ) -> list[DriverRosterChangeItemDTO]:
        async with uow:
            driver = await self._driver(uow, principal)
            changes = await uow.driver_roster_changes.list_filtered(driver_id=driver.id)
            if not changes:
                return []
            students = {
                str(s.id): s
                for s in await uow.students.list_by_ids([str(c.student_id) for c in changes])
            }
            pids = list({str(c.parent_id) for c in changes if c.parent_id is not None})
            parents = (
                {str(p.id): p for p in await uow.parents.list_by_ids(pids)}
                if pids
                else {}
            )
            vids = list({str(c.vehicle_id) for c in changes})
            org_id = str(driver.organization_id)

        vehicles = (
            await self._vehicles.summaries(vids, organization_id=org_id)
            if vids
            else {}
        )
        out: list[DriverRosterChangeItemDTO] = []
        for c in changes:
            stu = students.get(str(c.student_id))
            par = parents.get(str(c.parent_id)) if c.parent_id else None
            veh = vehicles.get(str(c.vehicle_id))
            out.append(
                DriverRosterChangeItemDTO(
                    id=str(c.id),
                    action_type=c.action_type.value,
                    approval_status=c.approval_status.value,
                    vehicle_id=str(c.vehicle_id),
                    vehicle_plate_no=veh.plate_no if veh else None,
                    vehicle_label=veh.label if veh else None,
                    previous_vehicle_id=(
                        str(c.previous_vehicle_id) if c.previous_vehicle_id else None
                    ),
                    student_id=str(c.student_id),
                    student_name=stu.full_name if stu else str(c.student_id),
                    parent_id=str(c.parent_id) if c.parent_id else None,
                    parent_name=par.full_name if par else None,
                    parent_phone=str(par.phone) if par and par.phone else None,
                    created_new_student=c.created_new_student,
                    created_new_parent=c.created_new_parent,
                    note=c.note,
                    review_note=c.review_note,
                    created_at=c.created_at,
                    reviewed_at=c.reviewed_at,
                )
            )
        return out

    # ---- helpers --------------------------------------------------------------------------

    @staticmethod
    async def _route_names(uow: TransportOpsUnitOfWork, trips: list[Trip]) -> dict[str, str]:
        names: dict[str, str] = {}
        for route_id in {t.route_id for t in trips}:
            route = await uow.routes.get(route_id)
            if route is not None:
                names[str(route_id)] = route.name
        return names

    @staticmethod
    async def _cover_trip_ids(
        uow: TransportOpsUnitOfWork, trips: list[Trip], driver: Driver
    ) -> set[str]:
        """Trips whose timetable names another driver: the caller is standing in."""
        entries: dict[str, object] = {}
        covering: set[str] = set()
        for trip in trips:
            if trip.timetable_entry_id is None:
                continue
            key = str(trip.timetable_entry_id)
            if key not in entries:
                entries[key] = await uow.timetable.get(trip.timetable_entry_id)
            entry = entries[key]
            if entry is not None and entry.default_driver_id != driver.id:  # type: ignore[attr-defined]
                covering.add(str(trip.id))
        return covering

    async def _vehicle_summaries(
        self, trips: list[Trip], organization_id: str
    ) -> dict[str, VehicleSummary]:
        ids = sorted({str(t.vehicle_id) for t in trips})
        return await self._vehicles.summaries(ids, organization_id=organization_id) if ids else {}

    @staticmethod
    def _trip_dto(
        trip: Trip,
        routes: dict[str, str],
        vehicles: dict[str, VehicleSummary],
        *,
        is_cover: bool = False,
        students: list[MyTripStudentDTO] | None = None,
    ) -> MyTripDTO:
        return MyTripDTO(
            id=str(trip.id),
            trip_type=trip.trip_type.value,
            status=trip.status.value,
            scheduled_date=trip.scheduled_date,
            planned_departure=trip.planned_departure,
            started_at=trip.started_at,
            ended_at=trip.ended_at,
            cancelled_reason=trip.cancelled_reason,
            route_id=str(trip.route_id),
            route_name=routes.get(str(trip.route_id)),
            vehicle=vehicles.get(str(trip.vehicle_id)),
            is_cover=is_cover,
            students=students or [],
        )


def _is_active_parent(parent: Parent) -> bool:
    """Treat older application fakes without a status field as active; real records always have it."""
    status = getattr(parent, "status", None)
    return getattr(status, "value", status if status is not None else "active") == "active"


def _trip_order(trip: Trip) -> tuple:
    return (
        trip.scheduled_date,
        0 if trip.trip_type.value == "morning" else 1,
        trip.planned_departure or time.min,
        str(trip.id),
    )


def _incident_dto(incident: Incident) -> MyIncidentDTO:
    return MyIncidentDTO(
        id=str(incident.id),
        category=incident.category.value,
        severity=incident.severity.value,
        status=incident.status.value,
        occurred_at=incident.occurred_at,
        title=incident.title,
        description=incident.description,
        trip_id=str(incident.trip_id) if incident.trip_id else None,
        created_at=incident.created_at,
        closed_at=incident.closed_at,
    )


__all__ = [
    "DriverEnrollChildInput",
    "DriverEnrollResultDTO",
    "DriverParentLookupChildDTO",
    "DriverParentLookupDTO",
    "DriverRosterChangeItemDTO",
    "DriverTransferCandidateDTO",
    "MAX_SELF_REPORTED_DAYS",
    "MAX_TRIP_WINDOW_DAYS",
    "MyCrewDTO",
    "MyCrewMemberDTO",
    "MyDocumentDTO",
    "MyDocumentsDTO",
    "MyIncidentDTO",
    "MyPassengerDTO",
    "MyStopDTO",
    "MyTripDTO",
    "MyTripDetailDTO",
    "MyTripStudentDTO",
    "MyAttendanceDTO",
    "MyUnavailabilityDTO",
    "SelfServiceApplicationService",
]
