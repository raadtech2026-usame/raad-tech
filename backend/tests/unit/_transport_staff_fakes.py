"""Shared in-memory fakes for the ADR-0049/0050/0051 repositories, used by every
`transport_ops` unit test whose Unit of Work touches staff: the driver service (a new driver is
a staff member first), the trip tests, and the staff service's own tests. One set of fakes, so
the tests cannot drift into two different ideas of what a staff query returns.

Mirrors the SQLAlchemy repositories' ordering: assignments newest start first, documents newest
first, current documents with an expiry soonest first.
"""

from __future__ import annotations

from raad.core.pagination import FilterCondition, OffsetPage, OffsetPageRequest, SortSpec
from raad.modules.transport_ops.domain.entities import (
    DriverRosterChange,
    StaffDocument,
    StaffDocumentType,
    TransportStaff,
    TransportStaffRole,
    VehicleStaffAssignment,
)
from raad.modules.transport_ops.domain.repositories import (
    DriverRosterChangeRepository,
    IncidentNoteRepository,
    IncidentRepository,
    OperatingClosureRepository,
    RouteTimetableEntryRepository,
    StaffCoverRepository,
    StaffUnavailabilityRepository,
    StaffDocumentRepository,
    StaffDocumentTypeRepository,
    TransportStaffRepository,
    TransportStaffRoleRepository,
    TripRepository,
    VehicleStaffAssignmentRepository,
    AttendanceItem,
    StudentAttendanceRepository,
)


class InMemoryTransportStaffRoleRepository(TransportStaffRoleRepository):
    def __init__(self) -> None:
        self.by_id: dict[str, TransportStaffRole] = {}

    async def get(self, role_id):
        return self.by_id.get(str(role_id))

    def add(self, role: TransportStaffRole) -> None:
        self.by_id[str(role.id)] = role

    async def list_for_organization(self, organization_id: str) -> list[TransportStaffRole]:
        return sorted(
            (r for r in self.by_id.values() if str(r.organization_id) == organization_id),
            key=lambda r: (r.sort_order, r.name),
        )


class InMemoryTransportStaffRepository(TransportStaffRepository):
    def __init__(self) -> None:
        self.by_id: dict[str, TransportStaff] = {}

    async def get(self, staff_id):
        return self.by_id.get(str(staff_id))

    def add(self, staff: TransportStaff) -> None:
        self.by_id[str(staff.id)] = staff

    async def get_by_employee_ref(self, *, organization_id: str, employee_ref: str):
        return next(
            (
                s
                for s in self.by_id.values()
                if str(s.organization_id) == organization_id and s.employee_ref == employee_ref
            ),
            None,
        )

    async def list_by_ids(self, staff_ids: list[str]) -> list[TransportStaff]:
        return [self.by_id[i] for i in dict.fromkeys(staff_ids) if i in self.by_id]

    async def list_not_left(self) -> list[TransportStaff]:
        return sorted(
            (s for s in self.by_id.values() if s.status.value != "left"), key=lambda s: s.full_name
        )

    async def list_page(
        self,
        page_request: OffsetPageRequest,
        *,
        sort: list[SortSpec],
        filters: list[FilterCondition],
        search: str | None,
    ) -> OffsetPage[TransportStaff]:
        rows = sorted(self.by_id.values(), key=lambda s: s.full_name)
        for condition in filters:
            rows = [
                s
                for s in rows
                if str(getattr(getattr(s, condition.field), "value", getattr(s, condition.field)))
                == str(condition.value)
            ]
        if search:
            rows = [s for s in rows if search.casefold() in s.full_name.casefold()]
        start = (page_request.page - 1) * page_request.page_size
        return OffsetPage(
            data=rows[start : start + page_request.page_size],
            total=len(rows),
            page=page_request.page,
            page_size=page_request.page_size,
        )


class InMemoryVehicleStaffAssignmentRepository(VehicleStaffAssignmentRepository):
    def __init__(self) -> None:
        self.by_id: dict[str, VehicleStaffAssignment] = {}

    async def get(self, assignment_id):
        return self.by_id.get(str(assignment_id))

    def add(self, assignment: VehicleStaffAssignment) -> None:
        self.by_id[str(assignment.id)] = assignment

    async def list_between(self, start, end, *, vehicle_id=None) -> list[VehicleStaffAssignment]:
        return [
            a
            for a in self.by_id.values()
            if a.starts_on <= end
            and (a.ends_on is None or a.ends_on >= start)
            and (vehicle_id is None or a.vehicle_id == vehicle_id)
        ]

    async def list_for(self, *, staff_id=None, vehicle_id=None) -> list[VehicleStaffAssignment]:
        rows = [
            a
            for a in self.by_id.values()
            if (staff_id is None or a.staff_id == staff_id)
            and (vehicle_id is None or a.vehicle_id == vehicle_id)
        ]
        return sorted(rows, key=lambda a: (a.starts_on, a.created_at), reverse=True)


class InMemoryStaffDocumentTypeRepository(StaffDocumentTypeRepository):
    def __init__(self) -> None:
        self.by_id: dict[str, StaffDocumentType] = {}

    async def get(self, type_id):
        return self.by_id.get(str(type_id))

    def add(self, doc_type: StaffDocumentType) -> None:
        self.by_id[str(doc_type.id)] = doc_type

    async def list_for_organization(self, organization_id: str) -> list[StaffDocumentType]:
        return sorted(
            (t for t in self.by_id.values() if str(t.organization_id) == organization_id),
            key=lambda t: t.name,
        )

    async def list_by_ids(self, type_ids: list[str]) -> list[StaffDocumentType]:
        return [self.by_id[i] for i in dict.fromkeys(type_ids) if i in self.by_id]

    async def list_required(self) -> list[StaffDocumentType]:
        return [
            t for t in self.by_id.values() if t.required_for.value != "none" and not t.is_archived
        ]


class InMemoryStaffDocumentRepository(StaffDocumentRepository):
    def __init__(self) -> None:
        self.by_id: dict[str, StaffDocument] = {}

    async def get(self, document_id):
        return self.by_id.get(str(document_id))

    def add(self, document: StaffDocument) -> None:
        self.by_id[str(document.id)] = document

    async def list_for_staff(self, staff_id) -> list[StaffDocument]:
        return sorted(
            (d for d in self.by_id.values() if d.staff_id == staff_id),
            key=lambda d: d.created_at,
            reverse=True,
        )

    async def list_current_with_expiry(self) -> list[StaffDocument]:
        return sorted(
            (
                d
                for d in self.by_id.values()
                if d.replaced_by_id is None and d.expires_on is not None
            ),
            key=lambda d: d.expires_on,
        )

    async def list_current_of_types(self, type_ids, *, staff_ids=None) -> list[StaffDocument]:
        return [
            d
            for d in self.by_id.values()
            if d.replaced_by_id is None
            and str(d.type_id) in set(type_ids)
            and (staff_ids is None or str(d.staff_id) in set(staff_ids))
        ]


class InMemoryRouteTimetableEntryRepository(RouteTimetableEntryRepository):
    def __init__(self) -> None:
        self.by_id: dict = {}

    async def get(self, entry_id):
        return self.by_id.get(str(entry_id))

    def add(self, entry) -> None:
        self.by_id[str(entry.id)] = entry

    async def list_all(self, *, route_id=None):
        return [e for e in self.by_id.values() if route_id is None or e.route_id == route_id]


class _Dated:
    def __init__(self) -> None:
        self.by_id: dict = {}

    async def get(self, item_id):
        return self.by_id.get(str(item_id))

    def add(self, item) -> None:
        self.by_id[str(item.id)] = item

    def _overlapping(self, start, end):
        return sorted(
            (
                i
                for i in self.by_id.values()
                if i.withdrawn_at is None and i.starts_on <= end and i.ends_on >= start
            ),
            key=lambda i: i.starts_on,
        )


class InMemoryOperatingClosureRepository(_Dated, OperatingClosureRepository):
    async def list_overlapping(self, start, end):
        return self._overlapping(start, end)


class InMemoryStaffUnavailabilityRepository(_Dated, StaffUnavailabilityRepository):
    async def list_overlapping(self, start, end, *, staff_id=None):
        return [i for i in self._overlapping(start, end) if staff_id is None or i.staff_id == staff_id]

    async def list_for_staff(self, staff_id):
        return sorted(
            (i for i in self.by_id.values() if i.staff_id == staff_id),
            key=lambda i: i.starts_on,
            reverse=True,
        )


class InMemoryStaffCoverRepository(_Dated, StaffCoverRepository):
    async def list_overlapping(self, start, end):
        return self._overlapping(start, end)

    async def list_for_unavailability(self, unavailability_id):
        return [c for c in self.by_id.values() if c.unavailability_id == unavailability_id]


class InMemoryIncidentRepository(IncidentRepository):
    def __init__(self) -> None:
        self.by_id: dict = {}

    async def get(self, incident_id):
        return self.by_id.get(str(incident_id))

    def add(self, incident) -> None:
        self.by_id[str(incident.id)] = incident

    async def list_filtered(self, *, statuses=None, category=None, vehicle_id=None, start=None, end=None, limit=200):
        rows = [
            i
            for i in self.by_id.values()
            if (not statuses or i.status.value in statuses)
            and (category is None or i.category.value == category)
            and (vehicle_id is None or i.vehicle_id == vehicle_id)
        ]
        return sorted(rows, key=lambda i: i.occurred_at, reverse=True)[:limit]


class InMemoryIncidentNoteRepository(IncidentNoteRepository):
    def __init__(self) -> None:
        self.by_id: dict = {}

    async def get(self, note_id):
        return self.by_id.get(str(note_id))

    def add(self, note) -> None:
        self.by_id[str(note.id)] = note

    async def list_for_incident(self, incident_id):
        return sorted((n for n in self.by_id.values() if n.incident_id == incident_id), key=lambda n: (n.created_at, str(n.id)))


class InMemoryStudentAttendanceRepository(StudentAttendanceRepository):
    def __init__(self) -> None:
        self.records: list[dict] = []

    async def list_for_trip(self, trip_id: str) -> list[AttendanceItem]:
        return [
            AttendanceItem(**r)
            for r in self.records
            if r["trip_id"] == trip_id
        ]

    async def get_for_trip_student(
        self, trip_id: str, student_id: str, attendance_date: date
    ) -> AttendanceItem | None:
        rec = next(
            (
                r
                for r in self.records
                if r["trip_id"] == trip_id
                and r["student_id"] == student_id
                and r["attendance_date"] == attendance_date
            ),
            None,
        )
        return AttendanceItem(**rec) if rec else None

    async def record_attendance(
        self,
        *,
        id: str,
        organization_id: str,
        trip_id: str,
        student_id: str,
        vehicle_id: str | None,
        route_id: str | None,
        attendance_date: date,
        status: str,
        marked_by_user_id: str | None,
        marked_at: Any,
        notes: str | None,
    ) -> AttendanceItem:
        for r in self.records:
            if (
                r["trip_id"] == trip_id
                and r["student_id"] == student_id
                and r["attendance_date"] == attendance_date
            ):
                r["status"] = status
                r["marked_at"] = marked_at
                if notes is not None:
                    r["notes"] = notes
                return AttendanceItem(**r)
        item = {
            "id": id,
            "trip_id": trip_id,
            "student_id": student_id,
            "vehicle_id": vehicle_id,
            "route_id": route_id,
            "attendance_date": attendance_date,
            "status": status,
            "marked_at": marked_at,
            "notes": notes,
        }
        self.records.append(item)
        return AttendanceItem(**item)

    async def query_report(
        self,
        *,
        organization_id: str,
        vehicle_id: str | None = None,
        student_id: str | None = None,
        route_id: str | None = None,
        attendance_date: date | None = None,
        start: date | None = None,
        end: date | None = None,
        status: str | None = None,
    ) -> list[dict]:
        return self.records


class InMemoryDriverRosterChangeRepository(DriverRosterChangeRepository):
    def __init__(self) -> None:
        self.by_id: dict[str, DriverRosterChange] = {}

    async def get(self, change_id):
        return self.by_id.get(str(change_id))

    def add(self, change: DriverRosterChange) -> None:
        self.by_id[str(change.id)] = change

    async def list_filtered(self, *, approval_status=None, driver_id=None, limit: int = 200):
        rows = [
            c
            for c in self.by_id.values()
            if (approval_status is None or c.approval_status == approval_status)
            and (driver_id is None or c.driver_id == driver_id)
        ]
        return sorted(rows, key=lambda c: c.created_at, reverse=True)[:limit]

    async def count_pending(self) -> int:
        return sum(1 for c in self.by_id.values() if c.approval_status.value == "pending")


def attach_staff_repositories(uow) -> None:
    """Gives a fake `TransportOpsUnitOfWork` empty staff repositories."""
    uow.staff_roles = InMemoryTransportStaffRoleRepository()
    uow.staff = InMemoryTransportStaffRepository()
    uow.staff_assignments = InMemoryVehicleStaffAssignmentRepository()
    uow.staff_document_types = InMemoryStaffDocumentTypeRepository()
    uow.staff_documents = InMemoryStaffDocumentRepository()
    uow.timetable = InMemoryRouteTimetableEntryRepository()
    uow.closures = InMemoryOperatingClosureRepository()
    uow.unavailability = InMemoryStaffUnavailabilityRepository()
    uow.covers = InMemoryStaffCoverRepository()
    uow.incidents = InMemoryIncidentRepository()
    uow.incident_notes = InMemoryIncidentNoteRepository()
    uow.attendances = InMemoryStudentAttendanceRepository()
    uow.driver_roster_changes = InMemoryDriverRosterChangeRepository()
