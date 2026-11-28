"""Org Admin review, approval, and rollback for driver-initiated bus roster changes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from raad.core.errors.exceptions import NotFoundError, ValidationError
from raad.core.ids.generator import IdGenerator
from raad.core.tenancy.principal import Principal
from raad.core.time.clock import Clock
from raad.modules.transport_ops.application.ports import (
    StudentBillingPort,
    TransportOpsUnitOfWork,
    VehicleSummary,
    VehicleSummaryPort,
)
from raad.modules.transport_ops.domain.entities import (
    DriverRosterChange,
    StudentAssignment,
)
from raad.modules.transport_ops.domain.value_objects import (
    DriverRosterActionType,
    DriverRosterApprovalStatus,
    DriverRosterChangeId,
    StudentAssignmentId,
    StudentAssignmentStatus,
)


@dataclass(frozen=True)
class DriverRosterChangeDTO:
    id: str
    organization_id: str
    driver_id: str
    driver_name: str | None
    vehicle_id: str
    vehicle_plate_no: str | None
    vehicle_label: str | None
    previous_vehicle_id: str | None
    previous_vehicle_plate_no: str | None
    previous_vehicle_label: str | None
    action_type: str
    approval_status: str
    student_id: str
    student_name: str
    parent_id: str | None
    parent_name: str | None
    parent_phone: str | None
    student_assignment_id: str | None
    previous_assignment_id: str | None
    route_id: str | None
    route_name: str | None
    created_new_student: bool
    created_new_parent: bool
    has_monthly_fee: bool
    monthly_fee: str | None
    currency: str | None
    note: str | None
    reviewed_by_user_id: str | None
    reviewed_at: datetime | None
    review_note: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class DriverRosterChangeListDTO:
    pending_count: int
    items: list[DriverRosterChangeDTO]


class DriverRosterChangeApplicationService:
    """Allows Org Admins to track, approve (and assign fees), or reject driver roster edits."""

    def __init__(
        self,
        *,
        clock: Clock,
        id_generator: IdGenerator,
        vehicles: VehicleSummaryPort,
        student_billing: StudentBillingPort | None = None,
    ) -> None:
        self._clock = clock
        self._id_generator = id_generator
        self._vehicles = vehicles
        self._student_billing = student_billing

    async def pending_count(self, *, uow: TransportOpsUnitOfWork) -> int:
        async with uow:
            return await uow.driver_roster_changes.count_pending()

    async def list_changes(
        self,
        principal: Principal,
        *,
        approval_status: str | None = None,
        limit: int = 200,
        uow: TransportOpsUnitOfWork,
    ) -> DriverRosterChangeListDTO:
        parsed_status: DriverRosterApprovalStatus | None = None
        if approval_status and approval_status != "all":
            try:
                parsed_status = DriverRosterApprovalStatus(approval_status)
            except ValueError as exc:
                raise ValidationError(
                    f"Unsupported approval_status: {approval_status!r}",
                    details={"field": "approval_status"},
                ) from exc

        async with uow:
            changes = await uow.driver_roster_changes.list_filtered(
                approval_status=parsed_status, limit=limit
            )
            pending_count = await uow.driver_roster_changes.count_pending()
            dtos = await self._hydrate_changes(changes, principal=principal, uow=uow)
        return DriverRosterChangeListDTO(pending_count=pending_count, items=dtos)

    async def approve_change(
        self,
        principal: Principal,
        *,
        change_id: str,
        review_note: str | None = None,
        monthly_fee: str | None = None,
        currency: str = "USD",
        due_day: int = 10,
        billing_start_period: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> DriverRosterChangeDTO:
        async with uow:
            change = await uow.driver_roster_changes.get(DriverRosterChangeId(change_id))
            if change is None:
                raise NotFoundError(f"DriverRosterChange {change_id} not found.")
            change.approve(
                clock=self._clock,
                actor_id=principal.user_id,
                review_note=review_note,
            )
            uow.record_events(change.pull_domain_events())
            await uow.commit()

        clean_fee = monthly_fee.strip() if isinstance(monthly_fee, str) else monthly_fee
        if (
            clean_fee
            and change.action_type is not DriverRosterActionType.REMOVE_FROM_BUS
            and self._student_billing is not None
        ):
            if change.parent_id is not None:
                await self._student_billing.ensure_parent_billing_profile(
                    organization_id=str(change.organization_id),
                    parent_id=str(change.parent_id),
                    currency=currency,
                    due_day=due_day,
                    billing_start_period=billing_start_period,
                    actor=principal,
                )
            await self._student_billing.set_student_monthly_fee(
                organization_id=str(change.organization_id),
                student_id=str(change.student_id),
                monthly_fee=clean_fee,
                currency=currency,
                actor=principal,
            )

        async with uow:
            refreshed = await uow.driver_roster_changes.get(change.id)
            assert refreshed is not None
            hydrated = await self._hydrate_changes([refreshed], principal=principal, uow=uow)
            return hydrated[0]

    async def reject_change(
        self,
        principal: Principal,
        *,
        change_id: str,
        review_note: str | None = None,
        uow: TransportOpsUnitOfWork,
    ) -> DriverRosterChangeDTO:
        async with uow:
            change = await uow.driver_roster_changes.get(DriverRosterChangeId(change_id))
            if change is None:
                raise NotFoundError(f"DriverRosterChange {change_id} not found.")
            change.reject(
                clock=self._clock,
                actor_id=principal.user_id,
                review_note=review_note,
            )
            events = list(change.pull_domain_events())

            if change.student_assignment_id is not None:
                current_assignment = await uow.student_assignments.get(
                    change.student_assignment_id
                )
                if (
                    current_assignment is not None
                    and current_assignment.status is StudentAssignmentStatus.ACTIVE
                ):
                    current_assignment.remove(
                        clock=self._clock, actor_id=principal.user_id
                    )
                    events += current_assignment.pull_domain_events()

            if change.previous_assignment_id is not None:
                prev = await uow.student_assignments.get(change.previous_assignment_id)
                active_now = await uow.student_assignments.active_assignment_for_student(
                    change.student_id
                )
                if prev is not None and active_now is None:
                    restored = StudentAssignment.assign(
                        id=StudentAssignmentId(self._id_generator.new_id()),
                        organization_id=change.organization_id,
                        student_id=change.student_id,
                        student_organization_id=change.organization_id,
                        route_id=prev.route_id,
                        route_organization_id=change.organization_id if prev.route_id else None,
                        pickup_stop_id=prev.pickup_stop_id,
                        dropoff_stop_id=prev.dropoff_stop_id,
                        vehicle_id=prev.vehicle_id,
                        clock=self._clock,
                        actor_id=principal.user_id,
                    )
                    uow.student_assignments.add(restored)
                    events += restored.pull_domain_events()

            if change.created_new_student and change.action_type in (
                DriverRosterActionType.ENROLL_WITH_NEW_PARENT,
                DriverRosterActionType.ENROLL_UNDER_EXISTING_PARENT,
            ):
                student = await uow.students.get(change.student_id)
                if student is not None:
                    student.disable(clock=self._clock, actor_id=principal.user_id)
                    events += student.pull_domain_events()

            uow.record_events(events)
            await uow.commit()

            refreshed = await uow.driver_roster_changes.get(change.id)
            assert refreshed is not None
            hydrated = await self._hydrate_changes([refreshed], principal=principal, uow=uow)
            return hydrated[0]

    async def _hydrate_changes(
        self,
        changes: list[DriverRosterChange],
        *,
        principal: Principal,
        uow: TransportOpsUnitOfWork,
    ) -> list[DriverRosterChangeDTO]:
        if not changes:
            return []

        student_ids = list({str(c.student_id) for c in changes})
        parent_ids = list({str(c.parent_id) for c in changes if c.parent_id is not None})
        driver_ids = list({str(c.driver_id) for c in changes})
        route_ids = list({str(c.route_id) for c in changes if c.route_id is not None})
        vehicle_ids = list(
            {
                vid
                for c in changes
                for vid in (
                    str(c.vehicle_id),
                    str(c.previous_vehicle_id) if c.previous_vehicle_id else None,
                )
                if vid is not None
            }
        )

        students_by_id = {
            str(s.id): s for s in await uow.students.list_by_ids(student_ids)
        }
        parents_by_id = (
            {str(p.id): p for p in await uow.parents.list_by_ids(parent_ids)}
            if parent_ids
            else {}
        )

        driver_names: dict[str, str] = {}
        for did in driver_ids:
            drv = await uow.drivers.get(changes[0].driver_id.__class__(did))
            if drv is not None:
                staff = await uow.staff.get(drv.staff_id)
                if staff is not None:
                    driver_names[did] = staff.full_name

        route_names: dict[str, str] = {}
        for rid in route_ids:
            route = await uow.routes.get(changes[0].route_id.__class__(rid))  # type: ignore[union-attr]
            if route is not None:
                route_names[rid] = route.name

        org_id = str(changes[0].organization_id)
        vehicles: dict[str, VehicleSummary] = {}
        if vehicle_ids:
            vehicles = await self._vehicles.summaries(vehicle_ids, organization_id=org_id)

        fees_map: dict[str, tuple[str, str]] = {}
        if self._student_billing is not None and student_ids:
            try:
                fees_map = await self._student_billing.get_student_fees_map(student_ids)
            except Exception:
                fees_map = {}

        out: list[DriverRosterChangeDTO] = []
        for c in changes:
            sid = str(c.student_id)
            pid = str(c.parent_id) if c.parent_id is not None else None
            did = str(c.driver_id)
            vid = str(c.vehicle_id)
            pvid = str(c.previous_vehicle_id) if c.previous_vehicle_id is not None else None
            rid = str(c.route_id) if c.route_id is not None else None
            stu = students_by_id.get(sid)
            par = parents_by_id.get(pid) if pid else None
            veh = vehicles.get(vid)
            pveh = vehicles.get(pvid) if pvid else None
            fee_pair = fees_map.get(sid)

            out.append(
                DriverRosterChangeDTO(
                    id=str(c.id),
                    organization_id=str(c.organization_id),
                    driver_id=did,
                    driver_name=driver_names.get(did),
                    vehicle_id=vid,
                    vehicle_plate_no=veh.plate_no if veh else None,
                    vehicle_label=veh.label if veh else None,
                    previous_vehicle_id=pvid,
                    previous_vehicle_plate_no=pveh.plate_no if pveh else None,
                    previous_vehicle_label=pveh.label if pveh else None,
                    action_type=c.action_type.value,
                    approval_status=c.approval_status.value,
                    student_id=sid,
                    student_name=stu.full_name if stu else sid,
                    parent_id=pid,
                    parent_name=par.full_name if par else None,
                    parent_phone=str(par.phone) if par and par.phone else None,
                    student_assignment_id=str(c.student_assignment_id)
                    if c.student_assignment_id
                    else None,
                    previous_assignment_id=str(c.previous_assignment_id)
                    if c.previous_assignment_id
                    else None,
                    route_id=rid,
                    route_name=route_names.get(rid) if rid else None,
                    created_new_student=c.created_new_student,
                    created_new_parent=c.created_new_parent,
                    has_monthly_fee=fee_pair is not None,
                    monthly_fee=fee_pair[0] if fee_pair else None,
                    currency=fee_pair[1] if fee_pair else None,
                    note=c.note,
                    reviewed_by_user_id=c.reviewed_by_user_id,
                    reviewed_at=c.reviewed_at,
                    review_note=c.review_note,
                    created_at=c.created_at,
                    updated_at=c.updated_at,
                )
            )
        return out
