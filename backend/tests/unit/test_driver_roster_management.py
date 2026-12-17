"""Unit tests for Driver bus student management and Org Admin approval/pricing."""

from __future__ import annotations

import unittest
from datetime import date, datetime, time, timezone
from decimal import Decimal
from types import SimpleNamespace

from _transport_staff_fakes import attach_staff_repositories
from raad.core.errors.exceptions import AuthorizationError, ValidationError
from raad.core.ids.generator import IdGenerator
from raad.core.pagination import OffsetPage
from raad.core.tenancy.principal import Principal, Role
from raad.core.time.clock import Clock
from raad.modules.transport_ops.application.incident_services import IncidentApplicationService
from raad.modules.transport_ops.application.operations_services import (
    DailyOperationsApplicationService,
)
from raad.modules.transport_ops.application.ports import (
    StudentBillingPort,
    TransportOpsUnitOfWork,
    UserProvisioningPort,
    VehicleDirectoryPort,
    VehicleSummary,
    VehicleSummaryPort,
)
from raad.modules.transport_ops.application.roster_change_services import (
    DriverRosterChangeApplicationService,
)
from raad.modules.transport_ops.application.self_service import (
    DriverEnrollChildInput,
    SelfServiceApplicationService,
)
from raad.modules.transport_ops.domain.entities import (
    Driver,
    Parent,
    Route,
    RouteTimetableEntry,
    Stop,
    Student,
    StudentAssignment,
    StudentParent,
    TransportStaff,
    VehicleStaffAssignment,
)
from raad.modules.transport_ops.domain.value_objects import (
    DriverId,
    DriverRosterActionType,
    DriverRosterApprovalStatus,
    OrganizationId,
    ParentId,
    PhoneNumber,
    RouteId,
    RouteTimetableEntryId,
    StaffAssignmentKind,
    StopId,
    StudentAssignmentId,
    StudentAssignmentStatus,
    StudentId,
    TransportStaffId,
    TripType,
    UserId,
    VehicleId,
    VehicleStaffAssignmentId,
)

ORG_ID = "01J00000000000000000000001"
DRIVER_USER_ID = "01J00000000000000000000010"
ADMIN_USER_ID = "01J00000000000000000000011"
DRIVER_ID = "01J00000000000000000000020"
STAFF_ID = "01J00000000000000000000021"
BUS_OWN_ID = "01J00000000000000000000030"
BUS_OTHER_ID = "01J00000000000000000000031"
ROUTE_ID = "01J00000000000000000000040"
STOP_ID = "01J00000000000000000000041"


class _FixedClock(Clock):
    def __init__(self) -> None:
        self._now = datetime(2026, 11, 28, 9, 0, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self._now


class _SeqIds(IdGenerator):
    def __init__(self) -> None:
        self._n = 100

    def new_id(self) -> str:
        self._n += 1
        return f"01J00000000000000000{self._n:06d}"


class _InMemoryStudents:
    def __init__(self) -> None:
        self.by_id: dict[str, Student] = {}

    async def get(self, student_id):
        return self.by_id.get(str(student_id))

    def add(self, student: Student) -> None:
        self.by_id[str(student.id)] = student

    async def list_by_ids(self, student_ids: list[str]) -> list[Student]:
        return [self.by_id[s] for s in student_ids if s in self.by_id]

    async def list_page(self, page_request, *, sort=None, filters=None, search=None):
        rows = list(self.by_id.values())
        if search:
            q = search.lower()
            rows = [s for s in rows if q in s.full_name.lower()]
        return OffsetPage(data=rows, total=len(rows), page=1, page_size=25)


class _InMemoryParents:
    def __init__(self) -> None:
        self.by_id: dict[str, Parent] = {}

    async def get(self, parent_id):
        return self.by_id.get(str(parent_id))

    async def list_by_phone(self, phone: str):
        return []

    async def get_by_phone(self, phone: str):
        for p in self.by_id.values():
            if p.phone and str(p.phone) == phone:
                return p
        return None

    def add(self, parent: Parent) -> None:
        self.by_id[str(parent.id)] = parent

    async def list_by_ids(self, parent_ids: list[str]) -> list[Parent]:
        return [self.by_id[p] for p in parent_ids if p in self.by_id]


class _InMemoryStudentParents:
    def __init__(self) -> None:
        self.links: list[StudentParent] = []

    def add(self, link: StudentParent) -> None:
        self.links.append(link)

    async def list_by_student(self, student_id):
        return [l for l in self.links if str(l.student_id) == str(student_id)]

    async def list_by_parent(self, parent_id):
        return [l for l in self.links if str(l.parent_id) == str(parent_id)]

    async def list_by_students(self, student_ids):
        wanted = {str(s) for s in student_ids}
        return [l for l in self.links if str(l.student_id) in wanted]

    async def list_by_parents(self, parent_ids):
        wanted = {str(p) for p in parent_ids}
        return [l for l in self.links if str(l.parent_id) in wanted]


class _InMemoryDrivers:
    def __init__(self) -> None:
        self.by_id: dict[str, Driver] = {}

    async def get(self, driver_id):
        return self.by_id.get(str(driver_id))

    async def get_by_user_id(self, user_id):
        for d in self.by_id.values():
            if str(d.user_id) == str(user_id):
                return d
        return None


class _InMemoryRoutes:
    def __init__(self) -> None:
        self.by_id: dict[str, Route] = {}

    async def get(self, route_id):
        return self.by_id.get(str(route_id))

    async def list_all(self):
        return list(self.by_id.values())


class _InMemoryTrips:
    def __init__(self) -> None:
        self.by_id: dict = {}

    def add(self, trip) -> None:
        self.by_id[str(trip.id)] = trip

    async def list_between(self, start, end, *, vehicle_id=None):
        return []


class _InMemoryAssignments:
    def __init__(self) -> None:
        self.by_id: dict[str, StudentAssignment] = {}
        self.operations: list[str] = []

    async def get(self, asg_id):
        return self.by_id.get(str(asg_id))

    def add(self, asg: StudentAssignment) -> None:
        self.operations.append(f"add:{asg.status.value}")
        self.by_id[str(asg.id)] = asg

    async def active_assignment_for_student(self, student_id):
        for a in self.by_id.values():
            if str(a.student_id) == str(student_id) and a.status is StudentAssignmentStatus.ACTIVE:
                return a
        return None

    async def list_active_for_vehicles(self, vehicle_ids):
        wanted = {str(v) for v in vehicle_ids}
        return [
            a
            for a in self.by_id.values()
            if a.status is StudentAssignmentStatus.ACTIVE and a.vehicle_id and str(a.vehicle_id) in wanted
        ]

    async def list_active_for_route_vehicle(self, route_id, vehicle_id):
        return [
            a
            for a in self.by_id.values()
            if a.status is StudentAssignmentStatus.ACTIVE
            and (
                (a.vehicle_id and str(a.vehicle_id) == str(vehicle_id))
                or (a.route_id and str(a.route_id) == str(route_id) and a.vehicle_id is None)
            )
        ]


class _FakeUow(TransportOpsUnitOfWork):
    def __init__(self) -> None:
        self.students = _InMemoryStudents()  # type: ignore[assignment]
        self.parents = _InMemoryParents()  # type: ignore[assignment]
        self.student_parents = _InMemoryStudentParents()  # type: ignore[assignment]
        self.drivers = _InMemoryDrivers()  # type: ignore[assignment]
        self.routes = _InMemoryRoutes()  # type: ignore[assignment]
        self.trips = _InMemoryTrips()  # type: ignore[assignment]
        self.student_assignments = _InMemoryAssignments()  # type: ignore[assignment]
        attach_staff_repositories(self)
        self.events = []
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    def record_events(self, events):
        self.events.extend(events)

    async def commit(self):
        self.committed = True

    async def flush_pending_changes(self):
        self.student_assignments.operations.append("flush")

    async def rollback(self):
        return None


class _FakeVehicles(VehicleSummaryPort):
    async def summaries(self, vehicle_ids: list[str], *, organization_id: str) -> dict[str, VehicleSummary]:
        catalog = {
            BUS_OWN_ID: VehicleSummary(id=BUS_OWN_ID, plate_no="AA-100", label="Bus 1"),
            BUS_OTHER_ID: VehicleSummary(id=BUS_OTHER_ID, plate_no="BB-200", label="Bus 2"),
        }
        return {vid: catalog[vid] for vid in vehicle_ids if vid in catalog}


class _FakeVehicleDirectory(VehicleDirectoryPort):
    async def organization_of_vehicle(self, vehicle_id: str) -> str | None:
        return ORG_ID


class _FakeProvisioning(UserProvisioningPort):
    def __init__(self) -> None:
        self._n = 500
        self.calls: list[dict] = []

    async def create_user_with_temporary_password(
        self,
        *,
        organization_id: str,
        role: Role,
        email: str | None,
        phone: str | None,
        full_name: str,
        actor: Principal,
        initial_password: str | None = None,
    ) -> tuple[str, str]:
        self._n += 1
        self.calls.append({"role": role, "phone": phone, "org": organization_id})
        return f"01J00000000000000000{self._n:06d}", "TempPass123!"


class _FakeBilling(StudentBillingPort):
    def __init__(self) -> None:
        self.fees: dict[str, tuple[str, str]] = {}
        self.profiles: set[str] = set()

    async def set_student_monthly_fee(
        self, *, organization_id: str, student_id: str, monthly_fee, currency: str = "USD", actor: Principal
    ) -> None:
        self.fees[student_id] = (str(monthly_fee), currency)

    async def ensure_parent_billing_profile(
        self, *, organization_id: str, parent_id: str, currency: str = "USD", due_day: int = 10, billing_start_period: str | None = None, actor: Principal
    ) -> None:
        self.profiles.add(parent_id)

    async def get_student_fees_map(self, student_ids: list[str]) -> dict[str, tuple[str, str]]:
        return {sid: self.fees[sid] for sid in student_ids if sid in self.fees}


class DriverRosterManagementTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.clock = _FixedClock()
        self.ids = _SeqIds()
        self.uow = _FakeUow()
        self.billing = _FakeBilling()
        self.provisioning = _FakeProvisioning()
        self.vehicles = _FakeVehicles()

        staff = TransportStaff.register(
            id=TransportStaffId(STAFF_ID),
            organization_id=OrganizationId(ORG_ID),
            full_name="Axmed Darawal",
            phone=PhoneNumber("+252611111111"),
            clock=self.clock,
        )
        self.uow.staff.add(staff)
        driver = Driver.register(
            id=DriverId(DRIVER_ID),
            organization_id=OrganizationId(ORG_ID),
            user_id=UserId(DRIVER_USER_ID),
            license_no="LIC-100",
            staff_id=TransportStaffId(STAFF_ID),
            clock=self.clock,
        )
        self.uow.drivers.by_id[DRIVER_ID] = driver
        self.uow.staff_assignments.add(
            VehicleStaffAssignment.assign(
                id=VehicleStaffAssignmentId("01J00000000000000000000090"),
                organization_id=OrganizationId(ORG_ID),
                staff_id=TransportStaffId(STAFF_ID),
                vehicle_id=VehicleId(BUS_OWN_ID),
                role_id=None,
                starts_on=date(2026, 1, 1),
                ends_on=None,
                kind=StaffAssignmentKind.PERMANENT,
                reason=None,
                clock=self.clock,
            )
        )
        route = Route.create(
            id=RouteId(ROUTE_ID),
            organization_id=OrganizationId(ORG_ID),
            name="KM4 - Hodan",
            vehicle_id=VehicleId(BUS_OWN_ID),
            clock=self.clock,
        )
        route.add_stop(
            id=StopId(STOP_ID),
            name="Tarabuunka",
            latitude=2.0469,
            longitude=45.3182,
            sequence_no=1,
            geofence_radius_m=500,
            clock=self.clock,
        )
        self.uow.routes.by_id[ROUTE_ID] = route

        self.driver_principal = Principal(
            user_id=DRIVER_USER_ID,
            role=Role.DRIVER,
            org_id=ORG_ID,
        )
        self.admin_principal = Principal(
            user_id=ADMIN_USER_ID,
            role=Role.ORG_ADMIN,
            org_id=ORG_ID,
        )

        self.self_service = SelfServiceApplicationService(
            clock=self.clock,
            vehicles=self.vehicles,
            operations=DailyOperationsApplicationService(
                clock=self.clock,
                id_generator=self.ids,
                vehicle_directory=_FakeVehicleDirectory(),
            ),
            incidents=IncidentApplicationService(
                clock=self.clock,
                id_generator=self.ids,
                vehicle_directory=_FakeVehicleDirectory(),
            ),
            user_provisioning=self.provisioning,
        )
        self.review_service = DriverRosterChangeApplicationService(
            clock=self.clock,
            id_generator=self.ids,
            vehicles=self.vehicles,
            student_billing=self.billing,
        )

    async def test_driver_enroll_is_immediate_and_admin_can_complete_fee(self) -> None:
        lookup = await self.self_service.driver_lookup_parent_by_phone(
            self.driver_principal, phone="+252615550001", uow=self.uow
        )
        self.assertFalse(lookup.found)

        result = await self.self_service.driver_enroll_students(
            self.driver_principal,
            vehicle_id=BUS_OWN_ID,
            route_id=ROUTE_ID,
            pickup_stop_id=STOP_ID,
            dropoff_stop_id=STOP_ID,
            existing_parent_id=None,
            parent_full_name="Xaliimo Waalid",
            parent_email=None,
            parent_phone="+252615550001",
            parent_alternate_phone=None,
            parent_address="Hodan",
            parent_emergency_contact_name="Cali",
            parent_emergency_contact_phone="+252615550099",
            parent_notes=None,
            children=[DriverEnrollChildInput(full_name="Cumar Arday", gender="male", is_primary=True)],
            note="Subaxda ayuu soo raacay",
            uow=self.uow,
        )
        self.assertTrue(result.created_new_parent)
        self.assertEqual(result.vehicle_id, BUS_OWN_ID)
        self.assertEqual(len(result.changes), 1)
        self.assertEqual(self.provisioning.calls[0]["role"], Role.PARENT)

        # Admin sees the applied audit row immediately; only fee setup remains.
        listing = await self.review_service.list_changes(self.admin_principal, uow=self.uow)
        self.assertEqual(listing.pending_count, 0)
        self.assertEqual(listing.items[0].approval_status, "applied")
        self.assertFalse(listing.items[0].has_monthly_fee)
        self.assertTrue(listing.items[0].created_new_parent)
        self.assertTrue(listing.items[0].created_new_student)

        # Admin approves and assigns $25.00 monthly fee
        approved = await self.review_service.approve_change(
            self.admin_principal,
            change_id=listing.items[0].id,
            monthly_fee="25.00",
            currency="USD",
            uow=self.uow,
        )
        self.assertEqual(approved.approval_status, DriverRosterApprovalStatus.APPROVED.value)
        self.assertTrue(approved.has_monthly_fee)
        self.assertEqual(approved.monthly_fee, "25.00")
        self.assertIn(result.parent_id, self.billing.profiles)

    async def test_driver_cannot_manage_unassigned_bus(self) -> None:
        with self.assertRaises(AuthorizationError):
            await self.self_service.driver_enroll_students(
                self.driver_principal,
                vehicle_id=BUS_OTHER_ID,
                route_id=ROUTE_ID,
                pickup_stop_id=STOP_ID,
                dropoff_stop_id=STOP_ID,
                existing_parent_id=None,
                parent_full_name="Test",
                parent_email=None,
                parent_phone="+252615550002",
                parent_alternate_phone=None,
                parent_address=None,
                parent_emergency_contact_name=None,
                parent_emergency_contact_phone=None,
                parent_notes=None,
                children=[DriverEnrollChildInput(full_name="Test Child")],
                note=None,
                uow=self.uow,
            )

    async def test_existing_parent_moves_siblings_and_reject_restores_previous_bus(self) -> None:
        # Seed existing Parent + Sibling on BUS_OTHER_ID
        parent_id = ParentId("01J00000000000000000000070")
        parent = Parent.register(
            id=parent_id,
            organization_id=OrganizationId(ORG_ID),
            user_id=UserId("01J00000000000000000000071"),
            full_name="Maxamed Waalid",
            phone=PhoneNumber("+252617770001"),
            clock=self.clock,
        )
        self.uow.parents.add(parent)
        sib_id = StudentId("01J00000000000000000000072")
        sib = Student.enroll(
            id=sib_id,
            organization_id=OrganizationId(ORG_ID),
            full_name="Ayaan Maxamed",
            clock=self.clock,
        )
        self.uow.students.add(sib)
        self.uow.student_parents.add(
            StudentParent.link(
                student_id=sib_id,
                student_organization_id=OrganizationId(ORG_ID),
                parent_id=parent_id,
                parent_organization_id=OrganizationId(ORG_ID),
                is_primary=True,
                clock=self.clock,
            )
        )
        old_asg = StudentAssignment.assign(
            id=StudentAssignmentId("01J00000000000000000000073"),
            organization_id=OrganizationId(ORG_ID),
            student_id=sib_id,
            student_organization_id=OrganizationId(ORG_ID),
            route_id=RouteId(ROUTE_ID),
            route_organization_id=OrganizationId(ORG_ID),
            pickup_stop_id=StopId(STOP_ID),
            dropoff_stop_id=StopId(STOP_ID),
            vehicle_id=VehicleId(BUS_OTHER_ID),
            clock=self.clock,
        )
        self.uow.student_assignments.add(old_asg)

        lookup = await self.self_service.driver_lookup_parent_by_phone(
            self.driver_principal, phone="+252617770001", uow=self.uow
        )
        self.assertTrue(lookup.found)
        self.assertEqual(lookup.full_name, "Maxamed Waalid")
        self.assertEqual(lookup.existing_vehicle_ids, [])
        self.assertEqual(lookup.children, [])

        # A driver may transfer only a student from their own bus, to another org bus.
        old_asg.transfer(clock=self.clock)
        own_asg = StudentAssignment.assign(
            id=StudentAssignmentId("01J00000000000000000000074"),
            organization_id=OrganizationId(ORG_ID),
            student_id=sib_id,
            student_organization_id=OrganizationId(ORG_ID),
            route_id=RouteId(ROUTE_ID),
            route_organization_id=OrganizationId(ORG_ID),
            pickup_stop_id=StopId(STOP_ID),
            dropoff_stop_id=StopId(STOP_ID),
            vehicle_id=VehicleId(BUS_OWN_ID),
            clock=self.clock,
        )
        self.uow.student_assignments.add(own_asg)
        self.uow.student_assignments.operations.clear()
        moved = await self.self_service.driver_transfer_student(
            self.driver_principal,
            student_id=str(sib_id),
            vehicle_id=BUS_OTHER_ID,
            uow=self.uow,
        )
        self.assertEqual(len(moved), 1)
        self.assertEqual(moved[0].action_type, DriverRosterActionType.TRANSFER_TO_BUS.value)
        active_now = await self.uow.student_assignments.active_assignment_for_student(sib_id)
        self.assertIsNotNone(active_now)
        self.assertEqual(str(active_now.vehicle_id), BUS_OTHER_ID)

        self.assertEqual(moved[0].approval_status, DriverRosterApprovalStatus.APPLIED.value)
        self.assertEqual(
            self.uow.student_assignments.operations,
            ["flush", "add:active"],
            "the previous active assignment must be flushed before inserting its replacement",
        )

    async def test_driver_sees_students_via_timetable_and_route_only_assignments(self) -> None:
        # Remove staff assignment so this second driver is linked ONLY via RouteTimetableEntry
        self.uow.staff_assignments.by_id.clear()
        self.uow.timetable.add(
            RouteTimetableEntry.create(
                id=RouteTimetableEntryId("01J00000000000000000000080"),
                organization_id=OrganizationId(ORG_ID),
                route_id=RouteId(ROUTE_ID),
                vehicle_id=VehicleId(BUS_OWN_ID),
                trip_type=TripType.MORNING,
                weekdays=(1, 2, 3, 4, 5, 6, 7),
                planned_departure=time(7, 0),
                default_driver_id=DriverId(DRIVER_ID),
                valid_from=date(2026, 1, 1),
                valid_until=None,
                is_active=True,
                clock=self.clock,
            )
        )
        # Student 1 assigned directly to BUS_OWN_ID
        s1_id = StudentId("01J00000000000000000000081")
        self.uow.students.add(
            Student.enroll(
                id=s1_id,
                organization_id=OrganizationId(ORG_ID),
                full_name="Fartuun Axmed",
                clock=self.clock,
            )
        )
        self.uow.student_assignments.add(
            StudentAssignment.assign(
                id=StudentAssignmentId("01J00000000000000000000082"),
                organization_id=OrganizationId(ORG_ID),
                student_id=s1_id,
                student_organization_id=OrganizationId(ORG_ID),
                route_id=RouteId(ROUTE_ID),
                route_organization_id=OrganizationId(ORG_ID),
                pickup_stop_id=StopId(STOP_ID),
                dropoff_stop_id=StopId(STOP_ID),
                vehicle_id=VehicleId(BUS_OWN_ID),
                clock=self.clock,
            )
        )
        # Student 2 assigned to ROUTE_ID only (vehicle_id=None)
        s2_id = StudentId("01J00000000000000000000083")
        self.uow.students.add(
            Student.enroll(
                id=s2_id,
                organization_id=OrganizationId(ORG_ID),
                full_name="Guuleed Xasan",
                clock=self.clock,
            )
        )
        self.uow.student_assignments.add(
            StudentAssignment.assign(
                id=StudentAssignmentId("01J00000000000000000000084"),
                organization_id=OrganizationId(ORG_ID),
                student_id=s2_id,
                student_organization_id=OrganizationId(ORG_ID),
                route_id=RouteId(ROUTE_ID),
                route_organization_id=OrganizationId(ORG_ID),
                pickup_stop_id=StopId(STOP_ID),
                dropoff_stop_id=StopId(STOP_ID),
                vehicle_id=None,
                clock=self.clock,
            )
        )

        vehicles = await self.self_service.driver_my_vehicles(self.driver_principal, uow=self.uow)
        self.assertEqual([v.id for v in vehicles], [BUS_OWN_ID])

        students = await self.self_service.my_students(
            self.driver_principal, vehicle_id=BUS_OWN_ID, uow=self.uow
        )
        self.assertEqual([s["full_name"] for s in students], ["Fartuun Axmed", "Guuleed Xasan"])
        self.assertTrue(all(s["vehicle_id"] == BUS_OWN_ID for s in students))

    async def test_create_my_trip_uses_assigned_bus_and_lookup_normalizes_phone(self) -> None:
        self.uow.timetable.add(
            RouteTimetableEntry.create(
                id=RouteTimetableEntryId("01J00000000000000000000090"),
                organization_id=OrganizationId(ORG_ID),
                route_id=RouteId(ROUTE_ID),
                vehicle_id=VehicleId(BUS_OWN_ID),
                trip_type=TripType.MORNING,
                weekdays=(1, 2, 3, 4, 5, 6, 7),
                planned_departure=time(7, 0),
                default_driver_id=DriverId(DRIVER_ID),
                valid_from=date(2026, 1, 1),
                valid_until=None,
                is_active=True,
                clock=self.clock,
            )
        )
        trip = await self.self_service.create_my_trip(
            self.driver_principal,
            route_id=ROUTE_ID,
            trip_type="morning",
            scheduled_date=date(2026, 11, 29),
            vehicle_id=None,
            uow=self.uow,
        )
        self.assertIsNotNone(trip.vehicle)
        assert trip.vehicle is not None
        self.assertEqual(trip.vehicle.id, BUS_OWN_ID)

        par_id = ParentId("01J00000000000000000000091")
        self.uow.parents.add(
            Parent.register(
                id=par_id,
                organization_id=OrganizationId(ORG_ID),
                user_id=UserId("01J00000000000000000000092"),
                full_name="Faadumo Cali",
                phone=PhoneNumber("+252615222333"),
                clock=self.clock,
            )
        )
        found = await self.self_service.driver_lookup_parent_by_phone(
            self.driver_principal, phone="0615222333", uow=self.uow
        )
        self.assertTrue(found.found)
        self.assertEqual(found.parent_id, str(par_id))


if __name__ == "__main__":
    unittest.main()
