"""Transport Operations application services (Backend LLD §4.1/§4.3). Thin, orchestration-only
handlers — business rules stay inside the `Student` aggregate (`modules/transport_ops/domain`);
this service only: loads the aggregate via the repository bound to `TransportOpsUnitOfWork`,
invokes domain behavior, records the resulting `DomainEvent`s, commits, and returns a DTO — the
exact skeleton the LLD's §4.3 "transaction & event ordering" steps describe, identical to
`organization.application.services`.

**Documentation conflict resolved before implementing (Phase 10.2):** the task's own
instructions asked for `UpdateStudentCommand` while also saying "reuse only the completed
Student Domain" — Phase 10.1's `Student` had no field-update method. Confirmed with the user:
added one small, additive `Student.update_details` domain method (`domain/entities.py`'s Phase
10.2 addendum) rather than mutating `full_name`/`external_ref` directly from here, which would
either bypass or duplicate that class's own validation.

**No approved document names any Student use-case or application-service method** (Backend LLD
§5.2 has no `Student` skeleton; re-confirmed this phase). Method names below mirror `Student`'s
own domain method names 1:1, the same relationship `OrganizationApplicationService` has to
`Organization`.

**Phase 10.6 addition: `ParentApplicationService`.** Split from `StudentApplicationService` by
aggregate, not folded into one service — matching `fleet_device`'s
`VehicleApplicationService`/`DeviceApplicationService` split (by natural API grouping,
`.claude/rules/api.md` #2: `/students` and `/parents` both route to this module but are
distinct resource prefixes) rather than `organization`'s split-by-API-grouping-within-one-file
convention, since `Student`/`Parent` are two unrelated aggregates with no shared use-case, the
same reasoning that keeps `VehicleApplicationService` and `DeviceApplicationService` separate
classes.

**Phase 10.7 addition: `StudentParentApplicationService`.** A third, separate service — not
folded into `StudentApplicationService` or `ParentApplicationService` — for the same by-natural-
API-grouping reason as above (`/students/{id}/parents` and `/parents/{id}/students` are their
own nested-resource surface, `api/routers.py`'s Phase 10.7 addendum). No `id_generator`
dependency, unlike the other two services: `StudentParent` has no surrogate id to mint
(composite-keyed by `student_id`+`parent_id`, both already supplied by the caller,
`domain/entities.py`).

**Phase 10.8 addition: `DriverApplicationService`.** A fourth, separate service, split out for
the same by-natural-API-grouping reason as `ParentApplicationService` — `/drivers` is its own
resource prefix (`api/routers.py`'s Phase 10.8 addendum), a distinct aggregate with no shared
use-case with `Student`/`Parent`/`StudentParent`. Mirrors `ParentApplicationService`'s exact
shape (register/update/activate/disable + get/list), including the `id_generator` dependency
(`Driver` has a surrogate `id`, unlike `StudentParent`).

**Phase 11 addition: `RouteApplicationService`.** A fifth, separate service — `/routes` is its
own resource prefix. `create_route` runs `ensure_route_name_available` before the aggregate
factory (mirroring `VehicleApplicationService.register_vehicle`'s `ensure_plate_no_available`
pre-check exactly). `add_stop_to_route`/`remove_stop_from_route`/`move_stop` all load the whole
`Route` aggregate (its `Stop` children ride along, `domain/repositories.py`'s Phase 11
addendum) and delegate the actual mutation to `Route`'s own methods — this service performs no
child-entity logic itself, matching `DeviceApplicationService.register_camera`'s identical
"load aggregate, call its method, commit" shape.

**Phase 12 addition: `TripApplicationService`.** A sixth, separate service — `/trips` is its
own resource prefix. `schedule_trip` runs `ensure_driver_exists`/`ensure_route_exists` before
the aggregate factory (mirroring `create_route`'s pre-check placement), passing the loaded
`Driver`/`Route`'s own `organization_id` into `Trip.schedule` for its cross-organization check.
`start_trip` and `resume_trip` both run `ensure_vehicle_has_no_active_trip` immediately before
calling the aggregate's own `start`/`resume` method — `resume_trip` needs this guard too, not
just `start_trip`: the DB partial unique index only covers `status='in_progress'`, so while a
trip sits `INTERRUPTED` a *different* trip could legally become the vehicle's active one in the
meantime, and resuming the first would otherwise silently create two in-progress trips for one
vehicle. `interrupt_trip`/`resume_trip` have no approved HTTP route this phase (`api/routers.py`'s
module docstring) but are fully implemented and unit-tested, mirroring
`remove_stop_from_route`/`move_stop`'s identical "use-case exists, no approved endpoint yet"
posture.

**Phase 13 addition: `StudentAssignmentApplicationService`.** A seventh, separate service —
`/student-assignments` is its own resource prefix. `assign_student_to_route` runs
`ensure_student_exists`/`ensure_route_exists` (both reused as-is from Phase 12/10.7 — no new
existence-check function needed for either), then `ensure_pickup_and_dropoff_stops_exist` against
the just-loaded `Route`, then `ensure_student_has_no_active_assignment`, before calling the
aggregate factory — the same ordering discipline (cheap/independent checks before the
I/O-dependent uniqueness guard) `RouteApplicationService.create_route` already establishes.
`remove_student_assignment`/`transfer_student_assignment`/`graduate_student_assignment`/
`disable_student_assignment` all mirror `StudentApplicationService`'s four identically-shaped
status methods exactly — load, call the one matching domain method, commit.

**Finance UI cleanup addition (2026-09-12): `ensure_family_vehicle_consistency`.** Added right
after `ensure_student_has_no_active_assignment`, before the aggregate factory — RAAD's
one-family-one-vehicle rule (every child of the same Parent rides the same bus) had no
enforcement anywhere until now; the Parent Invoice Vehicle filter (`school_erp`) reads a family's
one vehicle, and a family that could split across buses would make that filter's own semantics
ambiguous. See `validators.py`'s own docstring for the full reasoning.

**Family/Parent transportation correction (2026-09-12), superseding the paragraph above's own
framing.** A validator alone only rejects a *conflicting* second assignment — it does nothing to
give the admin one place to set a family's Vehicle/Route/Stops in the first place, so the actual
workflow still asked an admin to open each Student separately. RAAD's business model is that
**Parent/family, not Student, is the transportation unit**: `register_parent_with_children`
below now accepts the family's route/stops/vehicle directly (optional — a parent can still be
registered with no transportation yet) and assigns every listed child to it, identically, inside
the same transaction that creates them. `ParentApplicationService.set_family_transportation` is
the one place to assign it for the first time on an existing parent, or change it later — it
ends every linked child's current active `StudentAssignment` and recreates it against the new
route/stops/vehicle, for every child, atomically. Because both paths only ever assign one shared
route/stops/vehicle to every child of a Parent in one call, a family split across two buses is no
longer just rejected (`ensure_family_vehicle_consistency`, kept as a defense-in-depth safety net
over the older, still-reachable `assign_student_to_route` single-student endpoint) — there is
simply no path left that assigns one child without assigning all of that Parent's children the
same way.
"""

from __future__ import annotations

from dataclasses import replace
import re
from datetime import timedelta

from raad.core.errors.exceptions import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from raad.core.ids.generator import IdGenerator
from raad.core.pagination import OffsetPage
from raad.core.tenancy.principal import Principal, Role
from raad.core.time.clock import Clock
from raad.modules.transport_ops.application.commands import (
    ActivateDriverCommand,
    ActivateParentCommand,
    ActivateRouteCommand,
    ActivateStudentCommand,
    AddStopToRouteCommand,
    AssignRouteVehicleCommand,
    AssignStudentToRouteCommand,
    CancelTripCommand,
    ChangeTripDriverCommand,
    CreateRouteCommand,
    DisableDriverCommand,
    DisableParentCommand,
    DisableRouteCommand,
    DisableStudentAssignmentCommand,
    DisableStudentCommand,
    EndTripCommand,
    EnrollStudentCommand,
    GraduateStudentAssignmentCommand,
    GraduateStudentCommand,
    GrantParentVideoLiveAccessCommand,
    GrantParentVideoPlaybackAccessCommand,
    InterruptTripCommand,
    LinkParentToStudentCommand,
    MoveStopCommand,
    RegisterDriverCommand,
    RegisterParentCommand,
    RegisterParentWithChildrenCommand,
    RemoveStopFromRouteCommand,
    RemoveStudentAssignmentCommand,
    ResumeTripCommand,
    RevokeParentVideoLiveAccessCommand,
    RevokeParentVideoPlaybackAccessCommand,
    ScheduleTripCommand,
    SetFamilyTransportationCommand,
    StartTripCommand,
    TransferStudentAssignmentCommand,
    TransferStudentCommand,
    UnlinkParentFromStudentCommand,
    UpdateDriverCommand,
    UpdateParentCommand,
    UpdateRouteCommand,
    UpdateStudentCommand,
)
from raad.modules.transport_ops.application.compliance import planning_compliance_warnings
from raad.modules.transport_ops.application.import_services import normalize_somali_phone
from raad.modules.transport_ops.application.ports import (
    LinkedUserSummary,
    StudentBillingPort,
    TransportOpsUnitOfWork,
    UserProvisioningPort,
    VehicleServiceModePort,
    VehicleSummaryPort,
)
from raad.modules.transport_ops.application.queries import (
    DriverDTO,
    DriverSummaryDTO,
    GetActiveTripForVehicleQuery,
    GetDriverByIdQuery,
    GetParentByIdQuery,
    GetRouteByIdQuery,
    GetStudentAssignmentByIdQuery,
    GetStudentByIdQuery,
    GetTripByIdQuery,
    ListDriversQuery,
    ListParentsForStudentQuery,
    ListParentsQuery,
    ListRoutesQuery,
    ListStopsForRouteQuery,
    ListStudentAssignmentsQuery,
    ListStudentsForParentQuery,
    ListStudentsQuery,
    ListTripsQuery,
    ParentDTO,
    ParentForStudentDTO,
    ParentSummaryDTO,
    RouteDTO,
    RouteSummaryDTO,
    StopDTO,
    StudentAssignmentDTO,
    StudentAssignmentSummaryDTO,
    StudentDTO,
    StudentForParentDTO,
    StudentParentDTO,
    StudentSummaryDTO,
    TripDTO,
    TripSummaryDTO,
    driver_to_dto,
    driver_to_summary_dto,
    parent_for_student_to_dto,
    parent_to_dto,
    parent_to_summary_dto,
    route_to_dto,
    route_to_summary_dto,
    stop_to_dto,
    student_assignment_to_dto,
    student_assignment_to_summary_dto,
    student_for_parent_to_dto,
    student_parent_to_dto,
    student_to_dto,
    student_to_summary_dto,
    trip_to_dto,
    trip_to_summary_dto,
)
from raad.modules.transport_ops.application.validators import (
    ensure_driver_exists,
    ensure_family_vehicle_consistency,
    ensure_link_exists,
    ensure_link_not_duplicate,
    ensure_parent_exists,
    ensure_pickup_and_dropoff_stops_exist,
    ensure_route_exists,
    ensure_route_name_available,
    ensure_student_exists,
    ensure_student_has_no_active_assignment,
    ensure_vehicle_has_no_active_trip,
)
from raad.modules.transport_ops.domain.entities import (
    Driver,
    Parent,
    Route,
    Student,
    StudentAssignment,
    StudentParent,
    TransportStaff,
    Trip,
)
from raad.modules.transport_ops.domain.value_objects import (
    StudentStatus,
    ParentStatus,
    DriverId,
    Gender,
    OrganizationId,
    ParentId,
    PhoneNumber,
    RouteId,
    StopId,
    StudentAssignmentId,
    StudentId,
    TransportStaffId,
    TransportStaffRoleId,
    TripId,
    TripStatus,
    TripType,
    UserId,
    VehicleId,
)


def _enforce_own_organization(*, actor: Principal, organization_id: str) -> None:
    """ADR-0021: the authorization-layer half of tenant-scope enforcement, mirroring
    `iam.application.services._enforce_creation_scope`'s identical shape/reasoning. Every
    creation command in this module carries a client-supplied `organization_id`
    (`application/commands.py`) — the repository-layer fix (`infra/repositories.py`'s ADR-0021
    addition) already makes any cross-aggregate reference this module loads (`Driver`, `Route`,
    `Student`, `Parent`) come back `None`/`NotFoundError` when it belongs to another
    organization, so `Trip.schedule`/`StudentAssignment.assign`'s own domain-level
    cross-organization checks (`domain/entities.py`) already transitively force
    `command.organization_id` to match a tenant-scoped caller's own org for those two commands.
    `EnrollStudentCommand`/`CreateRouteCommand` have no such cross-aggregate reference to
    transitively check against at all — without this function an `org_admin` could set
    `organization_id` to any other organization's id and create a brand-new `Student`/`Route`
    directly inside it, a write-side IDOR the repository fix alone cannot close.
    `RegisterParentCommand`/`RegisterDriverCommand` already get a redundant, transitive check
    via a different path — both provision an `iam.User` first (`UserProvisioningPort` →
    `IamUserProvisioningAdapter` → `iam`'s own `UserApplicationService.
    create_user_with_temporary_password`, which itself calls `iam.application.services.
    _enforce_creation_scope`) before the `Parent`/`Driver` aggregate is ever created — but this
    module's own authorization posture should not silently depend on a different module's
    internal implementation detail staying exactly as it is today, so this function is applied
    here too. Applied uniformly to every creation command in this module as the defense-in-depth
    `.claude/rules/security.md` #2 requires — "enforced at both the repository layer and the
    authorization layer, never only one." Only `org_admin` (tenant-scoped) is restricted, the
    same early-return `iam`'s own function uses: `role_permissions` (migrations `5437a5d1651b`/
    `c4d9a2e6f813`) grants every `transport_ops.*.create`/`.schedule` permission held by a
    tenant-scoped role to `org_admin` alone — `driver`/`parent` hold none, so no other tenant
    role is ever in a position to trip this check."""
    if actor.role is not Role.ORG_ADMIN:
        return
    if organization_id != actor.org_id:
        raise AuthorizationError(
            "org_admin may only create or schedule transport_ops resources within their own "
            "organization."
        )


class StudentApplicationService:
    """Student lifecycle use-cases: enroll, update, transfer, graduate, activate, disable, and
    the `GetStudentByIdQuery`/`ListStudentsQuery` read paths."""

    def __init__(self, *, clock: Clock, id_generator: IdGenerator) -> None:
        self._clock = clock
        self._id_generator = id_generator

    async def enroll_student(
        self, command: EnrollStudentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentDTO:
        _enforce_own_organization(
            actor=command.actor, organization_id=command.organization_id
        )
        async with uow:
            student = Student.enroll(
                id=StudentId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                full_name=command.full_name,
                external_ref=command.external_ref,
                date_of_birth=command.date_of_birth,
                gender=Gender(command.gender) if command.gender else None,
                notes=command.notes,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.students.add(student)
            uow.record_events(student.pull_domain_events())
            await uow.commit()
            return student_to_dto(student)

    async def update_student(
        self, command: UpdateStudentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentDTO:
        async with uow:
            student = await self._get_student_or_raise(uow, command.student_id)
            student.update_details(
                full_name=command.full_name,
                external_ref=command.external_ref,
                date_of_birth=command.date_of_birth,
                gender=Gender(command.gender) if command.gender else None,
                notes=command.notes,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(student.pull_domain_events())
            await uow.commit()
            return student_to_dto(student)

    async def transfer_student(
        self, command: TransferStudentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentDTO:
        async with uow:
            student = await self._get_student_or_raise(uow, command.student_id)
            student.transfer(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(student.pull_domain_events())
            await uow.commit()
            return student_to_dto(student)

    async def graduate_student(
        self, command: GraduateStudentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentDTO:
        async with uow:
            student = await self._get_student_or_raise(uow, command.student_id)
            student.graduate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(student.pull_domain_events())
            await uow.commit()
            return student_to_dto(student)

    async def activate_student(
        self, command: ActivateStudentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentDTO:
        async with uow:
            student = await self._get_student_or_raise(uow, command.student_id)
            student.activate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(student.pull_domain_events())
            await uow.commit()
            return student_to_dto(student)

    async def disable_student(
        self, command: DisableStudentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentDTO:
        async with uow:
            student = await self._get_student_or_raise(uow, command.student_id)
            student.disable(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(student.pull_domain_events())
            await uow.commit()
            return student_to_dto(student)

    async def get_student_by_id(
        self, query: GetStudentByIdQuery, *, uow: TransportOpsUnitOfWork
    ) -> StudentDTO:
        async with uow:
            student = await self._get_student_or_raise(uow, query.student_id)
            return student_to_dto(student)

    async def list_students(
        self, query: ListStudentsQuery, *, uow: TransportOpsUnitOfWork
    ) -> OffsetPage[StudentSummaryDTO]:
        """Backs `GET /students`'s paginated/filtered/sorted contract (API Contracts §7/§8)."""
        async with uow:
            page = await uow.students.list_page(
                query.page_request,
                sort=query.sort,
                filters=query.filters,
                search=query.search,
            )
            return OffsetPage(
                data=[student_to_summary_dto(student) for student in page.data],
                total=page.total,
                page=page.page,
                page_size=page.page_size,
            )

    async def list_students_by_ids(
        self, student_ids: list[str], *, uow: TransportOpsUnitOfWork
    ) -> list[StudentDTO]:
        """Report Center re-design (2026-09-11) — the bulk read a roster-shaped report needs:
        many `Student` rows in one call, mirroring `ParentApplicationService.list_parents_by_ids`
        (ADR-0041 §1) exactly, the same "the one legal repository call, on this module's own
        behalf" reasoning."""
        async with uow:
            students = await uow.students.list_by_ids(student_ids)
            return [student_to_dto(student) for student in students]

    @staticmethod
    async def _get_student_or_raise(
        uow: TransportOpsUnitOfWork, student_id: str
    ) -> Student:
        student = await uow.students.get(StudentId(student_id))
        if student is None:
            raise NotFoundError(f"Student {student_id} not found.")
        return student


class ParentApplicationService:
    """Parent lifecycle use-cases: register, update, activate, disable, and the
    `GetParentByIdQuery`/`ListParentsQuery` read paths."""

    def __init__(
        self,
        *,
        clock: Clock,
        id_generator: IdGenerator,
        user_provisioning: UserProvisioningPort,
        student_billing: StudentBillingPort | None = None,
    ) -> None:
        self._clock = clock
        self._id_generator = id_generator
        self._user_provisioning = user_provisioning
        self._student_billing = student_billing

    async def register_parent(
        self, command: RegisterParentCommand, *, uow: TransportOpsUnitOfWork
    ) -> tuple[ParentDTO, str]:
        """ADR-0003 (accepted): provisions the login-capable `iam.User` (role=parent) first —
        that call commits its own, independent `iam` Unit of Work and is real/durable the
        moment it returns — then creates the `Parent` profile referencing it, committing this
        module's own Unit of Work. Returns the generated one-time temporary password alongside
        the DTO, for hand-off, exactly once.

        Accepted, bounded gap (ADR-0003's Failure Handling): if `Parent` creation fails *after*
        `User` creation succeeded, the `User` is left orphaned (role=parent, no linked
        `Parent`) rather than being automatically compensated — evaluated and deliberately
        deferred at implementation time per that ADR's own "both viable, evaluate later"
        framing, not silently dropped."""
        _enforce_own_organization(
            actor=command.actor, organization_id=command.organization_id
        )
        user_id, temporary_password = (
            await self._user_provisioning.create_user_with_temporary_password(
                organization_id=command.organization_id,
                role=Role.PARENT,
                email=command.email,
                phone=command.phone,
                full_name=command.full_name,
                actor=command.actor,
            )
        )
        async with uow:
            parent = Parent.register(
                id=ParentId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                user_id=UserId(user_id),
                full_name=command.full_name,
                phone=PhoneNumber(command.phone) if command.phone else None,
                alternate_phone=(
                    PhoneNumber(command.alternate_phone) if command.alternate_phone else None
                ),
                address=command.address,
                emergency_contact_name=command.emergency_contact_name,
                emergency_contact_phone=(
                    PhoneNumber(command.emergency_contact_phone)
                    if command.emergency_contact_phone
                    else None
                ),
                notes=command.notes,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.parents.add(parent)
            uow.record_events(parent.pull_domain_events())
            await uow.commit()
            return parent_to_dto(parent), temporary_password

    async def register_parent_with_children(
        self,
        command: RegisterParentWithChildrenCommand,
        *,
        uow: TransportOpsUnitOfWork,
    ) -> tuple[ParentDTO, list[StudentDTO], str]:
        """ADR-0041 §2 — the primary "Add Parent -> add children -> Save" registration flow.
        Identical IAM-provisioning step to `register_parent` above (its own, independently
        committed transaction — ADR-0003, unavoidable across the module boundary), then **one**
        `TransportOpsUnitOfWork` transaction creates the `Parent`, every child `Student`, and
        every `StudentParent` link together: if any child fails validation, the whole
        transaction rolls back — no orphan `Parent`, no orphan `Student`, no partial link set.

        Same accepted, bounded gap as `register_parent`: a `Parent`+children failure after the
        `User` was already created leaves that `User` orphaned, not a new gap this introduces.

        **Family transportation.** When `command.route_id` is given, every child created below
        is assigned to that exact same route/stops/vehicle — one `ensure_route_exists`/
        `ensure_pickup_and_dropoff_stops_exist` check for the whole family, not one per child,
        since they all share the identical values by construction (see module docstring's
        2026-09-12 addition)."""
        _enforce_own_organization(
            actor=command.actor, organization_id=command.organization_id
        )
        if command.route_id is not None and (
            command.pickup_stop_id is None or command.dropoff_stop_id is None
        ):
            raise ValidationError(
                "Family transportation requires 'route_id', 'pickup_stop_id', and "
                "'dropoff_stop_id' together.",
                details={"fields": ["route_id", "pickup_stop_id", "dropoff_stop_id"]},
            )
        user_id, temporary_password = (
            await self._user_provisioning.create_user_with_temporary_password(
                organization_id=command.organization_id,
                role=Role.PARENT,
                email=command.email,
                phone=command.phone,
                full_name=command.full_name,
                actor=command.actor,
            )
        )
        async with uow:
            parent = Parent.register(
                id=ParentId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                user_id=UserId(user_id),
                full_name=command.full_name,
                phone=PhoneNumber(command.phone) if command.phone else None,
                alternate_phone=(
                    PhoneNumber(command.alternate_phone) if command.alternate_phone else None
                ),
                address=command.address,
                emergency_contact_name=command.emergency_contact_name,
                emergency_contact_phone=(
                    PhoneNumber(command.emergency_contact_phone)
                    if command.emergency_contact_phone
                    else None
                ),
                notes=command.notes,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.parents.add(parent)
            events = list(parent.pull_domain_events())

            family_route: Route | None = None
            family_vehicle_id = VehicleId(command.vehicle_id) if command.vehicle_id else None
            if command.route_id is not None:
                family_route = await ensure_route_exists(uow, RouteId(command.route_id))
                ensure_pickup_and_dropoff_stops_exist(
                    family_route,
                    StopId(command.pickup_stop_id),
                    StopId(command.dropoff_stop_id),
                )

            student_dtos: list[StudentDTO] = []
            for child in command.children:
                student = Student.enroll(
                    id=StudentId(self._id_generator.new_id()),
                    organization_id=OrganizationId(command.organization_id),
                    full_name=child.full_name,
                    external_ref=child.external_ref,
                    date_of_birth=child.date_of_birth,
                    gender=Gender(child.gender) if child.gender else None,
                    notes=child.notes,
                    clock=self._clock,
                    actor_id=command.actor.user_id,
                )
                uow.students.add(student)
                events += student.pull_domain_events()

                link = StudentParent.link(
                    student_id=student.id,
                    student_organization_id=student.organization_id,
                    parent_id=parent.id,
                    parent_organization_id=parent.organization_id,
                    relationship=child.relationship,
                    is_primary=child.is_primary,
                    clock=self._clock,
                    actor_id=command.actor.user_id,
                )
                uow.student_parents.add(link)
                events += link.pull_domain_events()

                if family_route is not None or family_vehicle_id is not None:
                    assignment = StudentAssignment.assign(
                        id=StudentAssignmentId(self._id_generator.new_id()),
                        organization_id=OrganizationId(command.organization_id),
                        student_id=student.id,
                        student_organization_id=student.organization_id,
                        route_id=family_route.id if family_route is not None else None,
                        route_organization_id=(
                            family_route.organization_id if family_route is not None else None
                        ),
                        pickup_stop_id=(
                            StopId(command.pickup_stop_id)
                            if family_route is not None and command.pickup_stop_id
                            else None
                        ),
                        dropoff_stop_id=(
                            StopId(command.dropoff_stop_id)
                            if family_route is not None and command.dropoff_stop_id
                            else None
                        ),
                        vehicle_id=family_vehicle_id,
                        clock=self._clock,
                        actor_id=command.actor.user_id,
                    )
                    uow.student_assignments.add(assignment)
                    events += assignment.pull_domain_events()

                student_dtos.append(student_to_dto(student))

            uow.record_events(events)
            await uow.commit()
            return parent_to_dto(parent), student_dtos, temporary_password

    async def update_parent(
        self, command: UpdateParentCommand, *, uow: TransportOpsUnitOfWork
    ) -> ParentDTO:
        async with uow:
            parent = await self._get_parent_or_raise(uow, command.parent_id)
            parent.update_details(
                full_name=command.full_name,
                phone=PhoneNumber(command.phone) if command.phone else None,
                alternate_phone=(
                    PhoneNumber(command.alternate_phone) if command.alternate_phone else None
                ),
                address=command.address,
                emergency_contact_name=command.emergency_contact_name,
                emergency_contact_phone=(
                    PhoneNumber(command.emergency_contact_phone)
                    if command.emergency_contact_phone
                    else None
                ),
                notes=command.notes,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(parent.pull_domain_events())
            await uow.commit()
            return parent_to_dto(parent)

    async def set_family_transportation(
        self, command: SetFamilyTransportationCommand, *, uow: TransportOpsUnitOfWork
    ) -> list[StudentAssignmentDTO]:
        """2026-09-12 business-model correction — the one place a family's Vehicle/Route/Stops
        is assigned or changed, per RAAD's "one Parent/family = one bus" rule (module docstring's
        Family/Parent transportation correction). Validates the route/stops once, then for every
        Student currently linked to this Parent (`student_parents.list_by_parent`): ends that
        child's current active `StudentAssignment` if one exists (`StudentAssignment.remove` —
        an admin correction, not a real-world transfer/graduation, mirroring `assign_student_to_
        route`'s own "a new assignment, not a status flip" precedent for the analogous single-
        student case) and creates a fresh one against the new route/stops/vehicle — all in one
        transaction, so the family can never be left split across two buses mid-change. A Parent
        with no linked children yet is a legal no-op (nothing to assign); running this again once
        children exist re-syncs every one of them, including any added after the last run."""
        async with uow:
            parent = await self._get_parent_or_raise(uow, command.parent_id)
            if parent.status.value != "active":
                raise ConflictError("Reactivate this parent before changing family transportation.")
            route = None
            if command.route_id:
                route = await ensure_route_exists(uow, RouteId(command.route_id))
                if command.pickup_stop_id and command.dropoff_stop_id:
                    ensure_pickup_and_dropoff_stops_exist(
                        route, StopId(command.pickup_stop_id), StopId(command.dropoff_stop_id)
                    )
            new_vehicle_id = (
                VehicleId(command.vehicle_id) if command.vehicle_id is not None else None
            )
            links = await uow.student_parents.list_by_parent(parent.id)
            events = []
            assignments: list[StudentAssignment] = []

            if new_vehicle_id is None and route is None:
                # Removal from transportation: end existing active assignments without creating blank ones
                for link in links:
                    student = await uow.students.get(link.student_id)
                    if student is None:
                        continue
                    existing = await uow.student_assignments.active_assignment_for_student(
                        student.id
                    )
                    if existing is not None:
                        existing.remove(clock=self._clock, actor_id=command.actor.user_id)
                        events += existing.pull_domain_events()
                uow.record_events(events)
                await uow.commit()
                return []

            for link in links:
                student = await uow.students.get(link.student_id)
                if student is None:
                    # Soft-deleted student — same skip `list_students_for_parent` already
                    # applies for an orphaned link.
                    continue
                existing = await uow.student_assignments.active_assignment_for_student(
                    student.id
                )
                if existing is not None:
                    existing.remove(clock=self._clock, actor_id=command.actor.user_id)
                    events += existing.pull_domain_events()
                assignment = StudentAssignment.assign(
                    id=StudentAssignmentId(self._id_generator.new_id()),
                    organization_id=parent.organization_id,
                    student_id=student.id,
                    student_organization_id=student.organization_id,
                    route_id=route.id if route is not None else None,
                    route_organization_id=route.organization_id if route is not None else None,
                    pickup_stop_id=(
                        StopId(command.pickup_stop_id)
                        if route is not None and command.pickup_stop_id
                        else None
                    ),
                    dropoff_stop_id=(
                        StopId(command.dropoff_stop_id)
                        if route is not None and command.dropoff_stop_id
                        else None
                    ),
                    vehicle_id=new_vehicle_id,
                    clock=self._clock,
                    actor_id=command.actor.user_id,
                )
                uow.student_assignments.add(assignment)
                events += assignment.pull_domain_events()
                assignments.append(assignment)
            uow.record_events(events)
            await uow.commit()
            return [student_assignment_to_dto(assignment) for assignment in assignments]

    async def activate_parent(
        self, command: ActivateParentCommand, *, uow: TransportOpsUnitOfWork
    ) -> ParentDTO:
        user_id: str | None = None
        async with uow:
            parent = await self._get_parent_or_raise(uow, command.parent_id)
            was_inactive = parent.status.value == "inactive"
            parent.activate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(parent.pull_domain_events())
            await uow.commit()
            result = parent_to_dto(parent)
            if was_inactive:
                user_id = str(parent.user_id)
        if user_id is not None:
            await self._user_provisioning.activate_user(user_id=user_id, actor=command.actor)
            if self._student_billing is not None:
                await self._student_billing.set_parent_billing_profile_active(
                    parent_id=command.parent_id, is_active=True, actor=command.actor
                )
        return result

    async def disable_parent(
        self, command: DisableParentCommand, *, uow: TransportOpsUnitOfWork
    ) -> ParentDTO:
        parent_user_id: str
        async with uow:
            parent = await self._get_parent_or_raise(uow, command.parent_id)
            parent_user_id = str(parent.user_id)
            parent.revoke_video_live_access(clock=self._clock, actor_id=command.actor.user_id)
            parent.revoke_video_playback_access(clock=self._clock, actor_id=command.actor.user_id)
            parent.disable(clock=self._clock, actor_id=command.actor.user_id)
            events = list(parent.pull_domain_events())
            for link in await uow.student_parents.list_by_parent(parent.id):
                student = await uow.students.get(link.student_id)
                if student is None:
                    continue
                # ADR-0066: a child who still has another active parent keeps their seat.
                guardians = await uow.parents.list_by_ids(
                    [
                        str(other.parent_id)
                        for other in await uow.student_parents.list_by_student(student.id)
                        if other.parent_id != parent.id
                    ]
                )
                if any(other.status == ParentStatus.ACTIVE for other in guardians):
                    continue
                assignment = await uow.student_assignments.active_assignment_for_student(
                    student.id
                )
                if assignment is not None:
                    assignment.remove(clock=self._clock, actor_id=command.actor.user_id)
                    events += assignment.pull_domain_events()
                # A graduated or transferred child keeps that record.
                if student.status == StudentStatus.ACTIVE:
                    student.disable(clock=self._clock, actor_id=command.actor.user_id)
                    events += student.pull_domain_events()

            uow.record_events(events)
            await uow.commit()
            result = parent_to_dto(parent)

        # These modules own separate transaction boundaries. Each operation is idempotent so a
        # repeated deactivation can finish a partially completed cross-module cascade safely.
        await self._user_provisioning.disable_user(
            user_id=parent_user_id, actor=command.actor
        )
        if self._student_billing is not None:
            await self._student_billing.set_parent_billing_profile_active(
                parent_id=command.parent_id, is_active=False, actor=command.actor
            )
        return result

    async def grant_parent_video_live_access(
        self, command: GrantParentVideoLiveAccessCommand, *, uow: TransportOpsUnitOfWork
    ) -> ParentDTO:
        """ADR-0026 §2. `uow.parents.get` is already tenant-scoped (ADR-0021) - an org_admin
        from another organization gets `NotFoundError` here, the same protection
        `activate_parent`/`disable_parent` already rely on with no separate check."""
        async with uow:
            parent = await self._get_parent_or_raise(uow, command.parent_id)
            parent.grant_video_live_access(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(parent.pull_domain_events())
            await uow.commit()
            return parent_to_dto(parent)

    async def revoke_parent_video_live_access(
        self, command: RevokeParentVideoLiveAccessCommand, *, uow: TransportOpsUnitOfWork
    ) -> ParentDTO:
        async with uow:
            parent = await self._get_parent_or_raise(uow, command.parent_id)
            parent.revoke_video_live_access(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(parent.pull_domain_events())
            await uow.commit()
            return parent_to_dto(parent)

    async def grant_parent_video_playback_access(
        self, command: GrantParentVideoPlaybackAccessCommand, *, uow: TransportOpsUnitOfWork
    ) -> ParentDTO:
        async with uow:
            parent = await self._get_parent_or_raise(uow, command.parent_id)
            parent.grant_video_playback_access(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(parent.pull_domain_events())
            await uow.commit()
            return parent_to_dto(parent)

    async def revoke_parent_video_playback_access(
        self, command: RevokeParentVideoPlaybackAccessCommand, *, uow: TransportOpsUnitOfWork
    ) -> ParentDTO:
        async with uow:
            parent = await self._get_parent_or_raise(uow, command.parent_id)
            parent.revoke_video_playback_access(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(parent.pull_domain_events())
            await uow.commit()
            return parent_to_dto(parent)

    async def get_parent_by_id(
        self, query: GetParentByIdQuery, *, uow: TransportOpsUnitOfWork
    ) -> ParentDTO:
        async with uow:
            parent = await self._get_parent_or_raise(uow, query.parent_id)
            return parent_to_dto(parent)

    async def find_active_parents_by_phone(
        self, phone: str, *, uow: TransportOpsUnitOfWork
    ) -> list[ParentDTO]:
        """Active parents (in the caller's organization) owning this exact phone number."""
        async with uow:
            parents = await uow.parents.list_by_phone(phone)
            return [parent_to_dto(p) for p in parents if p.status.value == "active"]

    async def get_parent_by_user_id(
        self, user_id: str, *, uow: TransportOpsUnitOfWork
    ) -> ParentDTO | None:
        """Resolves an authenticated `Principal.user_id` to this module's own `Parent`
        aggregate — added under the Backend Stabilization phase for CR-1 enforcement
        (`interfaces/http/deps.parent_access_guard`), which starts from a JWT principal, not a
        `Parent` id. Returns `None` rather than raising — "this authenticated user has no
        `Parent` profile" is an expected, non-exceptional outcome for non-parent callers."""
        async with uow:
            parent = await uow.parents.get_by_user_id(UserId(user_id))
            return parent_to_dto(parent) if parent is not None else None

    async def list_parents_by_ids(
        self, parent_ids: list[str], *, uow: TransportOpsUnitOfWork
    ) -> list[ParentDTO]:
        """ADR-0041 §1 — the bulk read the Parent Invoice read model needs: many `Parent`
        rows in one call, for `school_erp.ParentFinanceApplicationService` to compose (never a
        cross-module DB read — this is the application-layer method that does the one legal
        repository call, `ParentRepository.list_by_ids`, on this module's own behalf)."""
        async with uow:
            parents = await uow.parents.list_by_ids(parent_ids)
            return [parent_to_dto(parent) for parent in parents]

    async def list_parents(
        self, query: ListParentsQuery, *, uow: TransportOpsUnitOfWork
    ) -> OffsetPage[ParentSummaryDTO]:
        """Backs `GET /parents`'s paginated/filtered/sorted contract (API Contracts §7/§8)."""
        async with uow:
            page = await uow.parents.list_page(
                query.page_request,
                sort=query.sort,
                filters=query.filters,
                search=query.search,
            )
            return OffsetPage(
                data=[parent_to_summary_dto(parent) for parent in page.data],
                total=page.total,
                page=page.page,
                page_size=page.page_size,
            )

    @staticmethod
    async def _get_parent_or_raise(
        uow: TransportOpsUnitOfWork, parent_id: str
    ) -> Parent:
        parent = await uow.parents.get(ParentId(parent_id))
        if parent is None:
            raise NotFoundError(f"Parent {parent_id} not found.")
        return parent


class StudentParentApplicationService:
    """Parent<->Student relationship (link) use-cases (Phase 10.7): link, unlink, and the two
    "list X for Y" read paths. See module docstring for why this is its own service rather than
    folded into `StudentApplicationService`/`ParentApplicationService`."""

    def __init__(self, *, clock: Clock) -> None:
        self._clock = clock

    async def link_parent_to_student(
        self, command: LinkParentToStudentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentParentDTO:
        async with uow:
            student = await ensure_student_exists(uow, StudentId(command.student_id))
            parent = await ensure_parent_exists(uow, ParentId(command.parent_id))
            await ensure_link_not_duplicate(uow, student.id, parent.id)
            link = StudentParent.link(
                student_id=student.id,
                student_organization_id=student.organization_id,
                parent_id=parent.id,
                parent_organization_id=parent.organization_id,
                relationship=command.relationship,
                is_primary=command.is_primary,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.student_parents.add(link)
            uow.record_events(link.pull_domain_events())
            await uow.commit()
            return student_parent_to_dto(link)

    async def unlink_parent_from_student(
        self, command: UnlinkParentFromStudentCommand, *, uow: TransportOpsUnitOfWork
    ) -> None:
        async with uow:
            student = await ensure_student_exists(uow, StudentId(command.student_id))
            link = await ensure_link_exists(
                uow, student.id, ParentId(command.parent_id)
            )
            link.unlink(
                organization_id=student.organization_id,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            await uow.student_parents.remove(link)
            uow.record_events(link.pull_domain_events())
            await uow.commit()

    async def list_parents_for_student(
        self, query: ListParentsForStudentQuery, *, uow: TransportOpsUnitOfWork
    ) -> list[ParentForStudentDTO]:
        async with uow:
            student = await ensure_student_exists(uow, StudentId(query.student_id))
            links = await uow.student_parents.list_by_student(student.id)
            parents = {
                str(p.id): p
                for p in await uow.parents.list_by_ids([str(l.parent_id) for l in links])
            }
            result: list[ParentForStudentDTO] = []
            for link in links:
                parent = parents.get(str(link.parent_id))
                if parent is None:
                    continue
                result.append(parent_for_student_to_dto(parent, link))
            return result

    async def list_students_for_parent(
        self, query: ListStudentsForParentQuery, *, uow: TransportOpsUnitOfWork
    ) -> list[StudentForParentDTO]:
        async with uow:
            parent = await ensure_parent_exists(uow, ParentId(query.parent_id))
            links = await uow.student_parents.list_by_parent(parent.id)
            students = {
                str(s.id): s
                for s in await uow.students.list_by_ids([str(l.student_id) for l in links])
            }
            result: list[StudentForParentDTO] = []
            for link in links:
                student = students.get(str(link.student_id))
                if student is None:
                    continue
                result.append(student_for_parent_to_dto(student, link))
            return result

    async def list_links_for_students(
        self, student_ids: list[str], *, uow: TransportOpsUnitOfWork
    ) -> list[StudentParentDTO]:
        """ADR-0041 §1 — the bulk `student_id -> parent_id` resolution the Parent Invoice read
        model needs, one call for many students at once (`StudentParentRepository.
        list_by_students`), for `school_erp.ParentFinanceApplicationService` to compose."""
        async with uow:
            links = await uow.student_parents.list_by_students(
                [StudentId(sid) for sid in student_ids]
            )
            return [student_parent_to_dto(link) for link in links]


def _normalize_transport_phone(raw: str | None) -> str | None:
    """Normalizes Somali or international E.164 phone strings for driver/staff profiles."""
    if raw is None:
        return None
    cleaned = re.sub(r"[\s().-]", "", raw.strip())
    if not cleaned:
        return None
    if re.fullmatch(r"\+[1-9]\d{1,14}", cleaned) and not cleaned.startswith("+252"):
        return cleaned
    normalized, error = normalize_somali_phone(cleaned)
    if error:
        raise ValidationError(error, details={"field": "phone"})
    return normalized


class DriverApplicationService:
    """Driver lifecycle use-cases: register, update, activate, disable, and the
    `GetDriverByIdQuery`/`ListDriversQuery` read paths. Mirrors `ParentApplicationService`'s
    exact shape — both aggregates share the identical "profile linked to an `iam.User` login,
    flat active/inactive status" structure (Database Design §6.1/§6.3)."""

    def __init__(
        self,
        *,
        clock: Clock,
        id_generator: IdGenerator,
        user_provisioning: UserProvisioningPort,
        vehicles: VehicleSummaryPort | None = None,
    ) -> None:
        self._clock = clock
        self._id_generator = id_generator
        self._user_provisioning = user_provisioning
        self._vehicles = vehicles

    async def register_driver(
        self, command: RegisterDriverCommand, *, uow: TransportOpsUnitOfWork
    ) -> tuple[DriverDTO, str]:
        """ADR-0003 Extension (accepted): mirrors `ParentApplicationService.register_parent`'s
        identical provision-then-create sequence and the same accepted, bounded orphan-`User`
        gap on partial failure."""
        _enforce_own_organization(
            actor=command.actor, organization_id=command.organization_id
        )
        normalized_phone = _normalize_transport_phone(command.phone)
        cleaned_email = command.email.strip() if command.email else None
        if cleaned_email == "":
            cleaned_email = None
        user_id, temporary_password = (
            await self._user_provisioning.create_user_with_temporary_password(
                organization_id=command.organization_id,
                role=Role.DRIVER,
                email=cleaned_email,
                phone=normalized_phone,
                full_name=command.full_name,
                actor=command.actor,
            )
        )
        async with uow:
            # ADR-0049 §3: every driver is a staff member first. The staff record holds the
            # name and phone RAAD shows; it is created in the same transaction as the driver.
            staff = TransportStaff.register(
                id=TransportStaffId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                full_name=command.full_name,
                phone=PhoneNumber(normalized_phone) if normalized_phone else None,
                role_id=await self._driver_role_id(uow, command.organization_id),
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.staff.add(staff)
            uow.record_events(staff.pull_domain_events())
            driver = Driver.register(
                id=DriverId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                user_id=UserId(user_id),
                license_no=command.license_no,
                staff_id=staff.id,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.drivers.add(driver)
            uow.record_events(driver.pull_domain_events())
            await uow.commit()
            return await self._hydrate_single_driver(driver, uow=uow), temporary_password

    async def update_driver(
        self, command: UpdateDriverCommand, *, uow: TransportOpsUnitOfWork
    ) -> DriverDTO:
        normalized_phone = (
            _normalize_transport_phone(command.phone) if command.update_phone else None
        )
        cleaned_name: str | None = None
        if command.full_name is not None:
            cleaned_name = command.full_name.strip()
            if not cleaned_name:
                raise ValidationError(
                    "Full name is required.", details={"field": "full_name"}
                )
        cleaned_email: str | None = None
        if command.update_email and command.email is not None:
            cleaned_email = command.email.strip() or None

        temporary_password: str | None = None
        async with uow:
            driver = await self._get_driver_or_raise(uow, command.driver_id)
            staff = await uow.staff.get(driver.staff_id)
            linked_users = await self._user_provisioning.get_users_by_ids(
                [str(driver.user_id)]
            )
            linked_user = linked_users.get(str(driver.user_id))

            if command.license_no is not None:
                driver.update_details(
                    license_no=command.license_no.strip(),
                    clock=self._clock,
                    actor_id=command.actor.user_id,
                )

            staff_updates: dict[str, object] = {}
            if cleaned_name is not None:
                staff_updates["full_name"] = cleaned_name
            if command.update_phone:
                staff_updates["phone"] = (
                    PhoneNumber(normalized_phone) if normalized_phone else None
                )
            if staff is not None and staff_updates:
                staff.update_profile(
                    clock=self._clock,
                    actor_id=command.actor.user_id,
                    **staff_updates,
                )

            if linked_user is not None and linked_user.role != Role.DRIVER:
                # Never overwrite a non-driver account (e.g. an org_admin linked by mistake).
                if command.update_phone or command.update_email:
                    target_name = cleaned_name or (
                        staff.full_name if staff is not None else linked_user.full_name
                    )
                    target_phone = (
                        normalized_phone
                        if command.update_phone
                        else (str(staff.phone) if staff and staff.phone else None)
                    )
                    target_email = cleaned_email if command.update_email else None
                    if target_phone is None and target_email is None:
                        raise ValidationError(
                            "A phone number or email is required to provision a driver login."
                        )
                    new_user_id, temporary_password = (
                        await self._user_provisioning.create_user_with_temporary_password(
                            organization_id=str(driver.organization_id),
                            role=Role.DRIVER,
                            email=target_email,
                            phone=target_phone,
                            full_name=target_name,
                            actor=command.actor,
                        )
                    )
                    driver.rebind_user(
                        UserId(new_user_id),
                        clock=self._clock,
                        actor_id=command.actor.user_id,
                    )
            elif (
                cleaned_name is not None
                or command.update_phone
                or command.update_email
            ):
                await self._user_provisioning.update_user_profile(
                    user_id=str(driver.user_id),
                    full_name=cleaned_name,
                    phone=normalized_phone,
                    update_phone=command.update_phone,
                    email=cleaned_email,
                    update_email=command.update_email,
                    raise_on_conflict=True,
                    expected_role=Role.DRIVER,
                    actor=command.actor,
                )

            uow.record_events(driver.pull_domain_events())
            if staff is not None:
                uow.record_events(staff.pull_domain_events())
            await uow.commit()
            return await self._hydrate_single_driver(
                driver, uow=uow, temporary_password=temporary_password
            )

    async def activate_driver(
        self, command: ActivateDriverCommand, *, uow: TransportOpsUnitOfWork
    ) -> DriverDTO:
        async with uow:
            driver = await self._get_driver_or_raise(uow, command.driver_id)
            driver.activate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(driver.pull_domain_events())
            await uow.commit()
            return await self._hydrate_single_driver(driver, uow=uow)

    async def disable_driver(
        self, command: DisableDriverCommand, *, uow: TransportOpsUnitOfWork
    ) -> DriverDTO:
        async with uow:
            driver = await self._get_driver_or_raise(uow, command.driver_id)
            driver.disable(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(driver.pull_domain_events())
            await uow.commit()
            return await self._hydrate_single_driver(driver, uow=uow)

    async def get_driver_by_id(
        self, query: GetDriverByIdQuery, *, uow: TransportOpsUnitOfWork
    ) -> DriverDTO:
        async with uow:
            driver = await self._get_driver_or_raise(uow, query.driver_id)
            return await self._hydrate_single_driver(driver, uow=uow)

    async def get_driver_by_user_id(
        self, user_id: str, *, uow: TransportOpsUnitOfWork
    ) -> DriverDTO | None:
        """Resolves an authenticated `Principal.user_id` to this module's own `Driver`
        aggregate — ADR-0023's `/me/driver-profile`. Mirrors `ParentApplicationService.
        get_parent_by_user_id` exactly: returns `None` rather than raising, since "this
        authenticated user has no `Driver` profile" is an expected, non-exceptional outcome for
        a non-driver caller."""
        async with uow:
            driver = await uow.drivers.get_by_user_id(UserId(user_id))
            return driver_to_dto(driver) if driver is not None else None

    async def list_drivers(
        self, query: ListDriversQuery, *, uow: TransportOpsUnitOfWork
    ) -> OffsetPage[DriverSummaryDTO]:
        """Backs `GET /drivers`'s paginated/filtered/sorted contract (API Contracts §7/§8)."""
        async with uow:
            page = await uow.drivers.list_page(
                query.page_request,
                sort=query.sort,
                filters=query.filters,
                search=query.search,
            )
            staff_by_id, users_by_id, vehicle_by_staff = await self._load_driver_context(
                page.data, uow=uow
            )
            dtos: list[DriverSummaryDTO] = []
            for driver in page.data:
                staff_rec = staff_by_id.get(str(driver.staff_id))
                user_rec = users_by_id.get(str(driver.user_id))
                vehicle_id, vehicle_label = vehicle_by_staff.get(
                    str(driver.staff_id), (None, None)
                )
                dtos.append(
                    replace(
                        driver_to_summary_dto(driver),
                        full_name=staff_rec.full_name if staff_rec else None,
                        phone=str(staff_rec.phone) if staff_rec and staff_rec.phone else (user_rec.phone if user_rec else None),
                        email=user_rec.email if user_rec else None,
                        user_role=user_rec.role.value.lower() if user_rec else None,
                        assigned_vehicle_id=vehicle_id,
                        assigned_vehicle_label=vehicle_label,
                    )
                )
            return OffsetPage(
                data=dtos,
                total=page.total,
                page=page.page,
                page_size=page.page_size,
            )

    async def _hydrate_single_driver(
        self,
        driver: Driver,
        *,
        uow: TransportOpsUnitOfWork,
        temporary_password: str | None = None,
    ) -> DriverDTO:
        staff_by_id, users_by_id, vehicle_by_staff = await self._load_driver_context(
            [driver], uow=uow
        )
        staff_rec = staff_by_id.get(str(driver.staff_id))
        user_rec = users_by_id.get(str(driver.user_id))
        vehicle_id, vehicle_label = vehicle_by_staff.get(
            str(driver.staff_id), (None, None)
        )
        return replace(
            driver_to_dto(driver),
            full_name=staff_rec.full_name if staff_rec else None,
            phone=str(staff_rec.phone) if staff_rec and staff_rec.phone else (user_rec.phone if user_rec else None),
            email=user_rec.email if user_rec else None,
            user_role=user_rec.role.value.lower() if user_rec else None,
            assigned_vehicle_id=vehicle_id,
            assigned_vehicle_label=vehicle_label,
            temporary_password=temporary_password,
        )

    async def _load_driver_context(
        self, drivers: list[Driver], *, uow: TransportOpsUnitOfWork
    ) -> tuple[
        dict[str, TransportStaff],
        dict[str, LinkedUserSummary],
        dict[str, tuple[str, str]],
    ]:
        if not drivers:
            return {}, {}, {}
        staff_rows = await uow.staff.list_by_ids([str(d.staff_id) for d in drivers])
        staff_by_id = {str(s.id): s for s in staff_rows}
        users_by_id = await self._user_provisioning.get_users_by_ids(
            [str(d.user_id) for d in drivers]
        )
        vehicle_by_staff: dict[str, tuple[str, str]] = {}
        staff_assignments_repo = getattr(uow, "staff_assignments", None)
        if self._vehicles is not None and staff_assignments_repo is not None:
            today = self._clock.now().date()
            active_assignments = await staff_assignments_repo.list_between(today, today)
            staff_org_ids = {str(d.staff_id): str(d.organization_id) for d in drivers}
            best_by_staff: dict[str, tuple[str, str]] = {}
            vehicles_by_org: dict[str, list[str]] = {}
            for assignment in sorted(
                active_assignments,
                key=lambda item: (item.kind.value != "permanent", item.starts_on),
            ):
                sid = str(assignment.staff_id)
                if sid not in staff_org_ids or sid in best_by_staff:
                    continue
                vid = str(assignment.vehicle_id)
                org_id = staff_org_ids[sid]
                best_by_staff[sid] = (org_id, vid)
                vehicles_by_org.setdefault(org_id, []).append(vid)
            summaries_by_org_vehicle: dict[tuple[str, str], str] = {}
            for org_id, vehicle_ids in vehicles_by_org.items():
                summaries = await self._vehicles.summaries(
                    vehicle_ids, organization_id=org_id
                )
                for vid, summary in summaries.items():
                    label = (
                        f"{summary.plate_no} — {summary.label}"
                        if summary.label and summary.label != summary.plate_no
                        else summary.plate_no
                    )
                    summaries_by_org_vehicle[(org_id, vid)] = label
            for sid, (org_id, vid) in best_by_staff.items():
                vehicle_by_staff[sid] = (
                    vid,
                    summaries_by_org_vehicle.get((org_id, vid), vid),
                )
        return staff_by_id, users_by_id, vehicle_by_staff

    @staticmethod
    async def _driver_role_id(
        uow: TransportOpsUnitOfWork, organization_id: str
    ) -> TransportStaffRoleId | None:
        """The organization's own "Driver" title, when it has one that is not archived. An
        organization that never set up titles simply gets an untitled staff record."""
        for role in await uow.staff_roles.list_for_organization(organization_id):
            if role.name.casefold() == "driver" and not role.is_archived:
                return role.id
        return None

    @staticmethod
    async def _get_driver_or_raise(
        uow: TransportOpsUnitOfWork, driver_id: str
    ) -> Driver:
        driver = await uow.drivers.get(DriverId(driver_id))
        if driver is None:
            raise NotFoundError(f"Driver {driver_id} not found.")
        return driver


class RouteApplicationService:
    """Route lifecycle + stop-management use-cases: create, update, activate, disable,
    add/remove/move stop, and the `GetRouteByIdQuery`/`ListRoutesQuery`/
    `ListStopsForRouteQuery` read paths."""

    def __init__(
        self,
        *,
        clock: Clock,
        id_generator: IdGenerator,
        vehicles: VehicleSummaryPort | None = None,
    ) -> None:
        self._clock = clock
        self._id_generator = id_generator
        self._vehicles = vehicles

    async def create_route(
        self, command: CreateRouteCommand, *, uow: TransportOpsUnitOfWork
    ) -> RouteDTO:
        _enforce_own_organization(
            actor=command.actor, organization_id=command.organization_id
        )
        await self._ensure_vehicle_in_organization(
            vehicle_id=command.vehicle_id,
            organization_id=command.organization_id,
        )
        async with uow:
            await ensure_route_name_available(uow, command.name)

            route = Route.create(
                id=RouteId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                name=command.name,
                vehicle_id=VehicleId(command.vehicle_id) if command.vehicle_id else None,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.routes.add(route)
            uow.record_events(route.pull_domain_events())
            await uow.commit()
            return route_to_dto(route)

    async def assign_route_vehicle(
        self, command: AssignRouteVehicleCommand, *, uow: TransportOpsUnitOfWork
    ) -> RouteDTO:
        async with uow:
            route = await self._get_route_or_raise(uow, command.route_id)
            await self._ensure_vehicle_in_organization(
                vehicle_id=command.vehicle_id,
                organization_id=str(route.organization_id),
            )
            route.assign_vehicle(
                VehicleId(command.vehicle_id) if command.vehicle_id else None,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(route.pull_domain_events())
            await uow.commit()
            return route_to_dto(route)

    async def _ensure_vehicle_in_organization(
        self, *, vehicle_id: str | None, organization_id: str
    ) -> None:
        if vehicle_id is None:
            return
        if self._vehicles is None:
            raise ValidationError("Vehicle assignment is unavailable.")
        found = await self._vehicles.summaries(
            [vehicle_id], organization_id=organization_id
        )
        if vehicle_id not in found:
            raise ValidationError(
                "The selected bus does not belong to this organization.",
                details={"field": "vehicle_id"},
            )

    async def list_route_vehicle_options(
        self, *, organization_id: str, actor: Principal
    ) -> list[VehicleSummary]:
        _enforce_own_organization(actor=actor, organization_id=organization_id)
        if self._vehicles is None:
            return []
        return await self._vehicles.organization_summaries(
            organization_id=organization_id
        )

    async def update_route(
        self, command: UpdateRouteCommand, *, uow: TransportOpsUnitOfWork
    ) -> RouteDTO:
        async with uow:
            route = await self._get_route_or_raise(uow, command.route_id)
            route.update_details(
                name=command.name,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(route.pull_domain_events())
            await uow.commit()
            return route_to_dto(route)

    async def activate_route(
        self, command: ActivateRouteCommand, *, uow: TransportOpsUnitOfWork
    ) -> RouteDTO:
        async with uow:
            route = await self._get_route_or_raise(uow, command.route_id)
            route.activate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(route.pull_domain_events())
            await uow.commit()
            return route_to_dto(route)

    async def disable_route(
        self, command: DisableRouteCommand, *, uow: TransportOpsUnitOfWork
    ) -> RouteDTO:
        async with uow:
            route = await self._get_route_or_raise(uow, command.route_id)
            route.disable(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(route.pull_domain_events())
            await uow.commit()
            return route_to_dto(route)

    async def add_stop_to_route(
        self, command: AddStopToRouteCommand, *, uow: TransportOpsUnitOfWork
    ) -> StopDTO:
        async with uow:
            route = await self._get_route_or_raise(uow, command.route_id)
            stop = route.add_stop(
                id=StopId(self._id_generator.new_id()),
                name=command.name,
                latitude=command.latitude,
                longitude=command.longitude,
                sequence_no=command.sequence_no,
                geofence_radius_m=command.geofence_radius_m,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(route.pull_domain_events())
            await uow.commit()
            return stop_to_dto(stop)

    async def remove_stop_from_route(
        self, command: RemoveStopFromRouteCommand, *, uow: TransportOpsUnitOfWork
    ) -> RouteDTO:
        """No approved HTTP route yet (`api/routers.py`'s module docstring) — reachable at
        this layer only, mirroring `DeviceApplicationService.register_camera`'s identical
        "use-case exists, no approved endpoint yet" posture."""
        async with uow:
            route = await self._get_route_or_raise(uow, command.route_id)
            route.remove_stop(
                StopId(command.stop_id),
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(route.pull_domain_events())
            await uow.commit()
            return route_to_dto(route)

    async def move_stop(
        self, command: MoveStopCommand, *, uow: TransportOpsUnitOfWork
    ) -> RouteDTO:
        """No approved HTTP route yet (`api/routers.py`'s module docstring) — reachable at
        this layer only, same posture as `remove_stop_from_route` above."""
        async with uow:
            route = await self._get_route_or_raise(uow, command.route_id)
            route.move_stop(
                StopId(command.stop_id),
                new_sequence_no=command.new_sequence_no,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(route.pull_domain_events())
            await uow.commit()
            return route_to_dto(route)

    async def get_route_by_id(
        self, query: GetRouteByIdQuery, *, uow: TransportOpsUnitOfWork
    ) -> RouteDTO:
        async with uow:
            route = await self._get_route_or_raise(uow, query.route_id)
            return route_to_dto(route)

    async def list_routes(
        self, query: ListRoutesQuery, *, uow: TransportOpsUnitOfWork
    ) -> OffsetPage[RouteSummaryDTO]:
        """Backs `GET /routes`'s paginated/filtered/sorted contract (API Contracts §7/§8)."""
        async with uow:
            page = await uow.routes.list_page(
                query.page_request,
                sort=query.sort,
                filters=query.filters,
                search=query.search,
            )
            trip_counts: dict[str, int] = {}
            if page.data and hasattr(uow, "trips") and hasattr(uow.trips, "list_all"):
                try:
                    all_trips = await uow.trips.list_all()
                    for t in all_trips:
                        if getattr(t, "route_id", None):
                            rid = str(t.route_id)
                            trip_counts[rid] = trip_counts.get(rid, 0) + 1
                except Exception:
                    pass
            return OffsetPage(
                data=[
                    route_to_summary_dto(route, trip_count=trip_counts.get(str(route.id), 0))
                    for route in page.data
                ],
                total=page.total,
                page=page.page,
                page_size=page.page_size,
            )

    async def list_stops_for_route(
        self, query: ListStopsForRouteQuery, *, uow: TransportOpsUnitOfWork
    ) -> list[StopDTO]:
        async with uow:
            route = await self._get_route_or_raise(uow, query.route_id)
            return [stop_to_dto(stop) for stop in route.stops]

    @staticmethod
    async def _get_route_or_raise(uow: TransportOpsUnitOfWork, route_id: str) -> Route:
        route = await uow.routes.get(RouteId(route_id))
        if route is None:
            raise NotFoundError(f"Route {route_id} not found.")
        return route


class TripApplicationService:
    """Trip lifecycle use-cases: schedule, start, end, interrupt, resume, change driver, and the
    `GetTripByIdQuery`/`ListTripsQuery` read paths. See module docstring for the
    `ensure_vehicle_has_no_active_trip` guard's placement on both `start_trip` and
    `resume_trip`."""

    def __init__(self, *, clock: Clock, id_generator: IdGenerator) -> None:
        self._clock = clock
        self._id_generator = id_generator

    async def schedule_trip(
        self, command: ScheduleTripCommand, *, uow: TransportOpsUnitOfWork
    ) -> TripDTO:
        _enforce_own_organization(
            actor=command.actor, organization_id=command.organization_id
        )
        async with uow:
            driver = await ensure_driver_exists(uow, DriverId(command.driver_id))
            route = await ensure_route_exists(uow, RouteId(command.route_id))
            # ADR-0059 §3.
            warnings = await planning_compliance_warnings(
                uow, driver.staff_id, command.scheduled_date, refuse_blocked=True
            )
            # ADR-0052 §3: one non-cancelled trip per bus, date and period. The partial unique
            # index is the backstop; this names the problem instead of a bare constraint 409.
            for existing in await uow.trips.list_between(
                command.scheduled_date, command.scheduled_date, vehicle_id=VehicleId(command.vehicle_id)
            ):
                if (
                    existing.trip_type.value == command.trip_type
                    and existing.status is not TripStatus.CANCELLED
                ):
                    raise ConflictError(
                        f"This bus already has a {command.trip_type} trip on "
                        f"{command.scheduled_date.isoformat()}."
                    )

            trip = Trip.schedule(
                id=TripId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                vehicle_id=VehicleId(command.vehicle_id),
                driver_id=driver.id,
                driver_organization_id=driver.organization_id,
                route_id=route.id,
                route_organization_id=route.organization_id,
                trip_type=TripType(command.trip_type),
                scheduled_date=command.scheduled_date,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.trips.add(trip)
            uow.record_events(trip.pull_domain_events())
            await uow.commit()
            return replace(trip_to_dto(trip), warnings=warnings)

    async def cancel_trip(
        self, command: CancelTripCommand, *, uow: TransportOpsUnitOfWork
    ) -> TripDTO:
        """ADR-0054: only a scheduled trip; the reason is shown to the children's parents."""
        async with uow:
            trip = await uow.trips.get(TripId(command.trip_id))
            if trip is None:
                raise NotFoundError(f"Trip {command.trip_id} not found.")
            trip.cancel(reason=command.reason, clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(trip.pull_domain_events())
            await uow.commit()
            return trip_to_dto(trip)

    async def start_trip(
        self, command: StartTripCommand, *, uow: TransportOpsUnitOfWork
    ) -> TripDTO:
        async with uow:
            trip = await self._get_trip_or_raise(uow, command.trip_id)
            await ensure_vehicle_has_no_active_trip(uow, trip.vehicle_id)
            trip.start(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(trip.pull_domain_events())
            await uow.commit()
            return trip_to_dto(trip)

    async def end_trip(
        self, command: EndTripCommand, *, uow: TransportOpsUnitOfWork
    ) -> TripDTO:
        async with uow:
            trip = await self._get_trip_or_raise(uow, command.trip_id)
            trip.end(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(trip.pull_domain_events())
            await uow.commit()
            return trip_to_dto(trip)

    async def auto_end_stale_trips(
        self, *, max_age_hours: float, uow: TransportOpsUnitOfWork
    ) -> int:
        """ADR-0063 §4 — ends trips the driver never ended. A trip left in progress keeps the
        bus reading as "on a trip", which is what opens live tracking to parents. Flagged
        `auto_closed`, so no family is told a trip just ended hours or days after it did."""
        cutoff = (self._clock.now() - timedelta(hours=max_age_hours)).replace(tzinfo=None)
        async with uow:
            trips = await uow.trips.list_open_started_before(cutoff)
            for trip in trips:
                trip.end(clock=self._clock, auto_closed=True)
                uow.record_events(trip.pull_domain_events())
            if trips:
                await uow.commit()
            return len(trips)

    async def interrupt_trip(
        self, command: InterruptTripCommand, *, uow: TransportOpsUnitOfWork
    ) -> TripDTO:
        """No approved HTTP route yet (`api/routers.py`'s module docstring) — reachable at
        this layer only, mirroring `RouteApplicationService.remove_stop_from_route`'s identical
        "use-case exists, no approved endpoint yet" posture."""
        async with uow:
            trip = await self._get_trip_or_raise(uow, command.trip_id)
            trip.interrupt(
                command.reason, clock=self._clock, actor_id=command.actor.user_id
            )
            uow.record_events(trip.pull_domain_events())
            await uow.commit()
            return trip_to_dto(trip)

    async def resume_trip(
        self, command: ResumeTripCommand, *, uow: TransportOpsUnitOfWork
    ) -> TripDTO:
        """No approved HTTP route yet — same posture as `interrupt_trip` above. Also re-runs
        `ensure_vehicle_has_no_active_trip` — see module docstring for why resuming needs the
        same guard `start_trip` has."""
        async with uow:
            trip = await self._get_trip_or_raise(uow, command.trip_id)
            await ensure_vehicle_has_no_active_trip(uow, trip.vehicle_id)
            trip.resume(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(trip.pull_domain_events())
            await uow.commit()
            return trip_to_dto(trip)

    async def change_trip_driver(
        self, command: ChangeTripDriverCommand, *, uow: TransportOpsUnitOfWork
    ) -> TripDTO:
        async with uow:
            trip = await self._get_trip_or_raise(uow, command.trip_id)
            new_driver = await ensure_driver_exists(uow, DriverId(command.driver_id))
            trip.change_driver(
                new_driver.id,
                new_driver_organization_id=new_driver.organization_id,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.record_events(trip.pull_domain_events())
            await uow.commit()
            return trip_to_dto(trip)

    async def get_trip_by_id(
        self, query: GetTripByIdQuery, *, uow: TransportOpsUnitOfWork
    ) -> TripDTO:
        async with uow:
            trip = await self._get_trip_or_raise(uow, query.trip_id)
            return trip_to_dto(trip)

    async def get_active_trip_for_vehicle(
        self, query: GetActiveTripForVehicleQuery, *, uow: TransportOpsUnitOfWork
    ) -> TripDTO | None:
        """`docs/architecture/post-f7-production-readiness-roadmap.md` Phase A item A4 — no
        approved HTTP route (nothing in API Contracts documents this as its own endpoint), the
        same "use-case exists, no approved endpoint yet" posture `interrupt_trip`/`resume_trip`
        already establish. Read-only pass-through to the same `TripRepository.
        active_trip_for_vehicle` the one-active-trip-per-vehicle guard already uses (module
        docstring) — reusing an existing repository capability, not adding a new one."""
        async with uow:
            trip = await uow.trips.active_trip_for_vehicle(VehicleId(query.vehicle_id))
            return trip_to_dto(trip) if trip is not None else None

    async def list_trips(
        self, query: ListTripsQuery, *, uow: TransportOpsUnitOfWork
    ) -> OffsetPage[TripSummaryDTO]:
        """Backs `GET /trips`'s paginated/filtered/sorted contract (API Contracts §7/§8)."""
        async with uow:
            page = await uow.trips.list_page(
                query.page_request,
                sort=query.sort,
                filters=query.filters,
                search=query.search,
            )
            return OffsetPage(
                data=[trip_to_summary_dto(trip) for trip in page.data],
                total=page.total,
                page=page.page,
                page_size=page.page_size,
            )

    async def get_attendance_report(
        self,
        *,
        actor: Principal,
        vehicle_id: str | None = None,
        student_id: str | None = None,
        route_id: str | None = None,
        attendance_date: date | None = None,
        start: date | None = None,
        end: date | None = None,
        status: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> dict[str, Any]:
        async with uow:
            items = await uow.attendances.query_report(
                organization_id=actor.org_id,
                vehicle_id=vehicle_id,
                student_id=student_id,
                route_id=route_id,
                attendance_date=attendance_date,
                start=start,
                end=end,
                status=status,
            )
            total = len(items)
            present = sum(1 for i in items if i["status"] in ("present", "boarded"))
            absent = sum(1 for i in items if i["status"] == "absent")
            rate = round((present / total * 100), 1) if total > 0 else 0.0

            return {
                "records": items,
                "summary": {
                    "total": total,
                    "present": present,
                    "absent": absent,
                    "rate": rate,
                },
            }

    @staticmethod
    async def _get_trip_or_raise(uow: TransportOpsUnitOfWork, trip_id: str) -> Trip:
        trip = await uow.trips.get(TripId(trip_id))
        if trip is None:
            raise NotFoundError(f"Trip {trip_id} not found.")
        return trip


class StudentAssignmentApplicationService:
    """Student-assignment lifecycle use-cases: assign, remove, transfer, graduate, disable, and
    the `GetStudentAssignmentByIdQuery`/`ListStudentAssignmentsQuery` read paths. See module
    docstring for the pre-check ordering `assign_student_to_route` follows."""

    def __init__(
        self,
        *,
        clock: Clock,
        id_generator: IdGenerator,
        vehicle_modes: "VehicleServiceModePort | None" = None,
    ) -> None:
        self._clock = clock
        self._id_generator = id_generator
        self._vehicle_modes = vehicle_modes

    async def assign_student_to_route(
        self, command: AssignStudentToRouteCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentAssignmentDTO:
        _enforce_own_organization(
            actor=command.actor, organization_id=command.organization_id
        )
        async with uow:
            student = await ensure_student_exists(uow, StudentId(command.student_id))
            route = None
            if command.route_id:
                route = await ensure_route_exists(uow, RouteId(command.route_id))
                if command.pickup_stop_id and command.dropoff_stop_id:
                    ensure_pickup_and_dropoff_stops_exist(
                        route,
                        StopId(command.pickup_stop_id),
                        StopId(command.dropoff_stop_id),
                    )
            await ensure_student_has_no_active_assignment(uow, student.id)
            new_vehicle_id = (
                VehicleId(command.vehicle_id) if command.vehicle_id is not None else None
            )
            await ensure_family_vehicle_consistency(uow, student.id, new_vehicle_id)
            if (
                new_vehicle_id is not None
                and self._vehicle_modes is not None
                and await self._vehicle_modes.is_daily_fare(str(new_vehicle_id))
            ):
                raise ConflictError(
                    "This vehicle is a daily-fare bus and carries no enrolled students. "
                    "Choose a monthly bus, or change the vehicle's service first."
                )

            assignment = StudentAssignment.assign(
                id=StudentAssignmentId(self._id_generator.new_id()),
                organization_id=OrganizationId(command.organization_id),
                student_id=student.id,
                student_organization_id=student.organization_id,
                route_id=route.id if route is not None else None,
                route_organization_id=route.organization_id if route is not None else None,
                pickup_stop_id=StopId(command.pickup_stop_id) if command.pickup_stop_id else None,
                dropoff_stop_id=StopId(command.dropoff_stop_id) if command.dropoff_stop_id else None,
                vehicle_id=new_vehicle_id,
                clock=self._clock,
                actor_id=command.actor.user_id,
            )
            uow.student_assignments.add(assignment)
            uow.record_events(assignment.pull_domain_events())
            await uow.commit()
            return student_assignment_to_dto(assignment)

    async def remove_student_assignment(
        self, command: RemoveStudentAssignmentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentAssignmentDTO:
        async with uow:
            assignment = await self._get_assignment_or_raise(
                uow, command.student_assignment_id
            )
            assignment.remove(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(assignment.pull_domain_events())
            await uow.commit()
            return student_assignment_to_dto(assignment)

    async def transfer_student_assignment(
        self, command: TransferStudentAssignmentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentAssignmentDTO:
        async with uow:
            assignment = await self._get_assignment_or_raise(
                uow, command.student_assignment_id
            )
            assignment.transfer(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(assignment.pull_domain_events())
            await uow.commit()
            return student_assignment_to_dto(assignment)

    async def graduate_student_assignment(
        self, command: GraduateStudentAssignmentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentAssignmentDTO:
        async with uow:
            assignment = await self._get_assignment_or_raise(
                uow, command.student_assignment_id
            )
            assignment.graduate(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(assignment.pull_domain_events())
            await uow.commit()
            return student_assignment_to_dto(assignment)

    async def disable_student_assignment(
        self, command: DisableStudentAssignmentCommand, *, uow: TransportOpsUnitOfWork
    ) -> StudentAssignmentDTO:
        async with uow:
            assignment = await self._get_assignment_or_raise(
                uow, command.student_assignment_id
            )
            assignment.disable(clock=self._clock, actor_id=command.actor.user_id)
            uow.record_events(assignment.pull_domain_events())
            await uow.commit()
            return student_assignment_to_dto(assignment)

    async def get_student_assignment_by_id(
        self, query: GetStudentAssignmentByIdQuery, *, uow: TransportOpsUnitOfWork
    ) -> StudentAssignmentDTO:
        async with uow:
            assignment = await self._get_assignment_or_raise(
                uow, query.student_assignment_id
            )
            return student_assignment_to_dto(assignment)

    async def list_student_assignments(
        self, query: ListStudentAssignmentsQuery, *, uow: TransportOpsUnitOfWork
    ) -> OffsetPage[StudentAssignmentSummaryDTO]:
        """Backs `GET /student-assignments`'s paginated/filtered/sorted contract (API
        Contracts §7/§8)."""
        async with uow:
            page = await uow.student_assignments.list_page(
                query.page_request,
                sort=query.sort,
                filters=query.filters,
                search=query.search,
            )
            return OffsetPage(
                data=[
                    student_assignment_to_summary_dto(assignment)
                    for assignment in page.data
                ],
                total=page.total,
                page=page.page,
                page_size=page.page_size,
            )

    async def get_active_assignment_for_student(
        self, student_id: str, *, uow: TransportOpsUnitOfWork
    ) -> StudentAssignmentDTO | None:
        """Application-layer read path over `StudentAssignmentRepository.
        active_assignment_for_student` — previously reachable only as a domain-layer/repository
        method, not a standalone query. Added under the Backend Stabilization phase to back
        CR-1 enforcement (`interfaces/http/deps.parent_access_guard`), which needs a specific
        student's current `assignment_state` without loading by assignment id."""
        async with uow:
            assignment = await uow.student_assignments.active_assignment_for_student(
                StudentId(student_id)
            )
            return (
                student_assignment_to_dto(assignment) if assignment is not None else None
            )

    async def count_active_by_vehicle(
        self, *, uow: TransportOpsUnitOfWork
    ) -> dict[str, int]:
        """Returns map of vehicle_id -> count of active assigned students."""
        async with uow:
            return await uow.student_assignments.count_active_by_vehicle()

    async def list_roster_for_vehicle(
        self, vehicle_id: str, *, uow: TransportOpsUnitOfWork
    ) -> list[dict[str, Any]]:
        """Returns active student roster for a vehicle with student and parent contact info."""
        async with uow:
            return await uow.student_assignments.list_roster_for_vehicle(
                VehicleId(vehicle_id)
            )

    @staticmethod
    async def _get_assignment_or_raise(
        uow: TransportOpsUnitOfWork, student_assignment_id: str
    ) -> StudentAssignment:
        assignment = await uow.student_assignments.get(
            StudentAssignmentId(student_assignment_id)
        )
        if assignment is None:
            raise NotFoundError(
                f"StudentAssignment {student_assignment_id} not found."
            )
        return assignment
