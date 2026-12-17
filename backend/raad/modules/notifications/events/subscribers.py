"""Notification event subscribers (Backend LLD §11.2's "Notification Worker" row: "subscribe
to domain events... trip-lifecycle/geofence event -> notification service"; Database Design
§7.5's D1 notification catalog). `core.events.processor.EventProcessorRegistry`'s own module
docstring names this exact shape: "a future `TripStartedNotifier` is owned by
`modules/notifications` and registers itself" — this file is that registration.

**Architecture Resolution (Backend Stabilization phase, Medium finding #6 of the pre-production
review: "Notification/Report Workers are empty files").** Four `EventProcessor`s, one per D1
transport `NotificationType` with a clear, already-shipped, 1:1 source event
(`trip_started`<-`TripStarted`, `trip_completed`<-`TripEnded`, `approaching_stop`<-
`VehicleApproachingStop`, `arrived_org`<-`VehicleArrivedAtOrganization`). **`subscription`/
`system` notification types are deliberately not auto-triggered from any event this phase** — no
approved document names which billing/system event(s) should produce one (unlike the four
transport types, which the D1 catalog and the already-shipped `Trip`/`GeofenceCrossing` events
line up unambiguously); inventing a mapping would be a new, undocumented business rule. Both
types remain reachable via `NotificationApplicationService.create_notification` for direct/manual
use, unaffected by this file.

**Recipient resolution and CR-1 gating happen here, not in `domain/policies.py`** — exactly the
deferral that module's own docstring names: *"the withholding decision belongs to the not-yet-
built Notification Worker."* For a given `vehicle_id`, this resolves every `StudentAssignment`
currently `active` for that vehicle (`transport_ops`'s own `StudentAssignmentRepository.list_all`,
via `TransportOpsUnitOfWork`, filtered client-side — no new `transport_ops` repository method is
added; `transport_ops` is a stable, already-shipped bounded context and this phase's own "prefer
minimal changes" constraint applies). **Deliberately not routed through
`StudentAssignmentApplicationService.list_student_assignments`** — since the Pagination/
Filtering/Sorting phase, that method is offset-paginated (a page, never "every assignment"), and
this worker genuinely needs the full unscoped set to filter by `vehicle_id` client-side, exactly
as `list_all()` (untouched by that phase) already provides; capping this read at any single
page size would silently miss real assignments once a tenant's total row count exceeds it — a
correctness regression this worker cannot risk. `list_all()` returns domain `StudentAssignment`
entities, not DTOs, so `status`/`vehicle_id` are compared through their own value-object/enum
shape (`.status.value`, `str(a.vehicle_id)`), not string equality against a DTO field. Then
every parent linked to each such student
(`StudentParentApplicationService.list_parents_for_student` + `ParentApplicationService.
get_parent_by_id` for `user_id`), then evaluates `SubscriptionAccessPolicy` (CR-1) before
calling `NotificationApplicationService.create_notification` — the same policy, same
`AssignmentState`/`SubscriptionState` inputs `interfaces/http/policy_guards.
resolve_cr1_decision` already uses for the HTTP-facing tracking/video routes, applied here in a
worker context instead. `assignment_state` is always `ACTIVE` by construction (the vehicle-scoped
assignment list is already filtered to `active`), so only `subscription_state` can still deny —
**no `safety_override`**: D4's live-GPS exception (ADR-0006) is specific to live position during
an active trip, not notifications, so a lapsed organization's subscription-gated notifications
are correctly withheld exactly like any other CR-1-gated read, matching `flutter.md` #4's
framing that only *live GPS* gets the safety carve-out. **ADR-0016 (RAAD business model
realignment) amends this further**: `SubscriptionAccessPolicy` no longer takes a `billing_model`
input at all (RAAD bills Organizations only) — the gate is now the *organization's own*
subscription state, resolved once per `vehicle_id` (not once per parent, since it no longer
varies by parent), not a per-parent lookup.

**`SYSTEM_PRINCIPAL`** — moved to `core/tenancy/principal.py` (ADR-0022), since `billing`'s own
webhook-callback path now needs the identical "*a* `Principal` for a non-human caller" constant
this module already established; see that module's own docstring for the full reasoning.
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from raad.core.di.container import Container
from raad.core.events.base import DomainEvent
from raad.core.events.processor import EventProcessor, EventProcessorRegistry
from raad.core.errors.exceptions import NotFoundError
from raad.core.logging.setup import get_logger
from raad.core.policies.subscription_access import (
    AssignmentState,
    SubscriptionAccessPolicy,
    parse_subscription_state,
)
from raad.core.tenancy.principal import SYSTEM_PRINCIPAL
from raad.modules.billing.application.ports import BillingUnitOfWork
from raad.modules.billing.application.services import BillingApplicationService
from raad.modules.notifications.application.commands import CreateNotificationCommand
from raad.core.time.clock import Clock, SystemClock
from raad.modules.notifications.application.ports import (
    NotificationsUnitOfWork,
    PushNotificationSenderPort,
)
from raad.modules.notifications.domain.value_objects import UserId
from raad.modules.notifications.application.services import NotificationApplicationService
from raad.modules.transport_ops.application.ports import TransportOpsUnitOfWork
from raad.modules.transport_ops.application.queries import (
    GetParentByIdQuery,
    GetTripByIdQuery,
    ListParentsForStudentQuery,
)
from raad.core.pagination import MAX_PAGE_SIZE, FilterCondition, OffsetPageRequest
from raad.modules.iam.application.ports import IamUnitOfWork
from raad.modules.iam.application.queries import ListUsersQuery
from raad.modules.iam.application.services import UserApplicationService
from raad.modules.fleet_device.application.ports import FleetDeviceUnitOfWork
from raad.modules.fleet_device.application.queries import GetVehicleByIdQuery
from raad.modules.fleet_device.application.services import VehicleApplicationService
from raad.modules.transport_ops.application.incident_services import IncidentApplicationService
from raad.modules.transport_ops.application.operations_services import (
    DailyOperationsApplicationService,
)
from raad.modules.transport_ops.application.self_service import SelfServiceApplicationService
from raad.modules.transport_ops.application.services import (
    ParentApplicationService,
    StudentParentApplicationService,
    TripApplicationService,
)

logger = get_logger("raad.notifications.events.subscribers")


class _NotificationFanOut:
    """Shared recipient-resolution + CR-1-gating + dispatch logic for every D1 transport
    `EventProcessor` below. Resolves every dependency fresh from the DI `Container` per call —
    the same pattern `interfaces/http/policy_guards.py` already establishes for orchestrating
    multiple modules' own application services without a cross-module DB read."""

    def __init__(self, container: Container) -> None:
        self._container = container

    async def notify_vehicle_watchers(
        self,
        *,
        vehicle_id: str,
        organization_id: str,
        type: str,
        title: str,
        body: str,
        data: dict[str, Any] | None,
        trip_id: str | None,
        stop_id: str | None = None,
        route_id: str | None = None,
        trip_type: str | None = None,
    ) -> None:
        # Deliberately `uow.student_assignments.list_all()`, not `StudentAssignmentApplicationService.
        # list_student_assignments` — since the Pagination/Filtering/Sorting phase, that method is
        # offset-paginated (a page, never "every assignment"); this worker needs the true unscoped
        # set to filter by `vehicle_id` client-side (see class docstring). `list_all()` returns
        # domain `StudentAssignment` entities: `.status` is a `(str, Enum)`, comparable directly
        # against a plain string; `.vehicle_id` is a `VehicleId | None` value object, so it is
        # stringified before comparison rather than compared to the raw `vehicle_id` parameter.
        assignments_uow = self._container.resolve(TransportOpsUnitOfWork)
        async with assignments_uow:
            assignments = await assignments_uow.student_assignments.list_all()
        active_student_ids = {
            str(a.student_id)
            for a in assignments
            if a.status == "active"
            and a.vehicle_id is not None
            and str(a.vehicle_id) == vehicle_id
            and _rides_to_stop(a, stop_id=stop_id, route_id=route_id, trip_type=trip_type)
        }
        if not active_student_ids:
            logger.info(
                "notify_vehicle_watchers_no_active_students",
                extra={"vehicle_id": vehicle_id, "type": type, "stop_id": stop_id},
            )
            return

        cr1_granted = await self._is_cr1_granted(organization_id=organization_id)
        if not cr1_granted:
            logger.info(
                "notify_vehicle_watchers_withheld_cr1",
                extra={"organization_id": organization_id, "vehicle_id": vehicle_id, "type": type},
            )
            return

        student_parent_service = self._container.resolve(StudentParentApplicationService)
        parent_service = self._container.resolve(ParentApplicationService)
        notification_service = self._container.resolve(NotificationApplicationService)

        notified_user_ids: set[str] = set()
        for student_id in active_student_ids:
            links = await student_parent_service.list_parents_for_student(
                ListParentsForStudentQuery(student_id=student_id),
                uow=self._container.resolve(TransportOpsUnitOfWork),
            )
            for link in links:
                parent = await parent_service.get_parent_by_id(
                    GetParentByIdQuery(parent_id=link.parent_id),
                    uow=self._container.resolve(TransportOpsUnitOfWork),
                )
                if parent.user_id in notified_user_ids:
                    continue
                notified_user_ids.add(parent.user_id)
                await notification_service.create_notification(
                    CreateNotificationCommand(
                        organization_id=organization_id,
                        recipient_user_id=parent.user_id,
                        type=type,
                        title=title,
                        body=body,
                        data=data,
                        trip_id=trip_id,
                        actor=SYSTEM_PRINCIPAL,
                    ),
                    uow=self._container.resolve(NotificationsUnitOfWork),
                )
                await self._send_push(
                    user_id=parent.user_id,
                    title=title,
                    body=body,
                    type=type,
                    data=data,
                    trip_id=trip_id,
                )

    async def _send_push(
        self,
        *,
        user_id: str,
        title: str,
        body: str,
        type: str,
        data: dict[str, Any] | None,
        trip_id: str | None,
    ) -> None:
        push_sender = self._container.try_resolve(PushNotificationSenderPort)
        if push_sender is None:
            logger.info(
                "fcm_push_skipped_no_sender",
                extra={"user_id": user_id, "type": type},
            )
            return
        notifications_uow = self._container.try_resolve(NotificationsUnitOfWork)
        if notifications_uow is None:
            logger.info(
                "fcm_push_skipped_no_uow",
                extra={"user_id": user_id, "type": type},
            )
            return

        try:
            async with notifications_uow:
                if not hasattr(notifications_uow, "device_tokens"):
                    logger.info(
                        "fcm_push_skipped_uow_missing_device_tokens_repo",
                        extra={"user_id": user_id, "type": type},
                    )
                    return
                tokens = await notifications_uow.device_tokens.list_active_for_user(
                    UserId(user_id)
                )
                if not tokens:
                    logger.info(
                        "fcm_push_skipped_no_active_tokens",
                        extra={"user_id": user_id, "type": type},
                    )
                    return
                token_strings = [str(t.fcm_token) for t in tokens]

                payload_data: dict[str, str] = {"type": type}
                if trip_id:
                    payload_data["trip_id"] = str(trip_id)
                if data:
                    for k, v in data.items():
                        if v is not None:
                            payload_data[str(k)] = str(v)

                dead_tokens = await push_sender.send_to_tokens(
                    tokens=token_strings,
                    title=title,
                    body=body,
                    data=payload_data,
                )
                if dead_tokens:
                    clock = self._container.try_resolve(Clock) or SystemClock()
                    for dead in dead_tokens:
                        token_entity = next(
                            (t for t in tokens if str(t.fcm_token) == dead), None
                        )
                        if token_entity:
                            token_entity.revoke(clock=clock, actor_id=None)
                    await notifications_uow.commit()
        except Exception as exc:
            logger.warning(
                "fcm_push_notification_failed",
                extra={"user_id": user_id, "error": str(exc)},
            )

    _dispatch_push = _send_push

    async def resolve_trip(self, trip_id: str) -> Any | None:
        """The trip, or `None` when it no longer exists (see `resolve_vehicle_id_for_trip`)."""
        trip_service = self._container.resolve(TripApplicationService)
        try:
            return await trip_service.get_trip_by_id(
                GetTripByIdQuery(trip_id=trip_id),
                uow=self._container.resolve(TransportOpsUnitOfWork),
            )
        except NotFoundError:
            return None

    async def resolve_vehicle_id_for_trip(self, trip_id: str) -> str | None:
        """Returns `None` when the referenced trip no longer exists.

        `Trip` ids arrive here inside events published by `tracking`, and a trip reference across
        that module boundary is an opaque id with no foreign key behind it
        (`.claude/rules/database.md` #3) - so an event outliving its trip is an expected shape,
        not an anomaly. It was nonetheless raising `NotFoundError` straight out of the processor,
        which the worker treats as a transient failure: five retries, then the dead-letter queue.

        That is wrong twice over. The condition is permanent, so retrying cannot help; and the
        resulting ERROR rows crowd out genuine failures - 30 of the 78 DLQ entries on 2026-09-05
        were this one cause, drowning a handful of real video-session failures.
        """
        trip_service = self._container.resolve(TripApplicationService)
        try:
            trip = await trip_service.get_trip_by_id(
                GetTripByIdQuery(trip_id=trip_id),
                uow=self._container.resolve(TransportOpsUnitOfWork),
            )
        except NotFoundError:
            return None
        return trip.vehicle_id

    async def _is_cr1_granted(self, *, organization_id: str) -> bool:
        """ADR-0016 (RAAD business model realignment): `SubscriptionAccessPolicy` no longer
        takes a `billing_model` input — every organization's own subscription state gates its
        parents' non-safety notifications now, resolved once per `vehicle_id` (this no longer
        varies by parent, unlike the former per-parent-subscription check)."""
        billing_service = self._container.resolve(BillingApplicationService)
        subscription = await billing_service.get_active_subscription_for_organization(
            organization_id, uow=self._container.resolve(BillingUnitOfWork)
        )
        subscription_state = parse_subscription_state(
            subscription.status if subscription is not None else None
        )
        decision = SubscriptionAccessPolicy().evaluate(
            assignment_state=AssignmentState.ACTIVE,
            subscription_state=subscription_state,
        )
        return decision.allowed


def _rides_to_stop(
    assignment: Any, *, stop_id: str | None, route_id: str | None, trip_type: str | None
) -> bool:
    """A stop event concerns only the children who use that stop on that trip: the pickup stop
    in the morning, the dropoff stop in the afternoon. With no stop named (trip started, trip
    ended, arrived) every child on the bus is concerned."""
    if stop_id is None:
        return True
    if route_id is not None and str(assignment.route_id) != route_id:
        return False
    own_stop = assignment.dropoff_stop_id if trip_type == "afternoon" else assignment.pickup_stop_id
    return str(own_stop) == stop_id


class TripStartedNotifier(EventProcessor):
    event_type = "TripStarted"

    def __init__(self, fan_out: _NotificationFanOut) -> None:
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        vehicle_id = event.payload["vehicle_id"]
        await self._fan_out.notify_vehicle_watchers(
            vehicle_id=vehicle_id,
            organization_id=event.org_id,
            type="trip_started",
            title="Trip started",
            body="Your child's bus trip has started.",
            data={"trip_id": event.aggregate_id, "vehicle_id": vehicle_id, "kind": "trip_started"},
            trip_id=event.aggregate_id,
        )


class TripEndedNotifier(EventProcessor):
    event_type = "TripEnded"

    def __init__(self, fan_out: _NotificationFanOut) -> None:
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        if event.payload.get("auto_closed"):
            return  # ADR-0063 §4: housekeeping, not news.
        vehicle_id = event.payload["vehicle_id"]
        await self._fan_out.notify_vehicle_watchers(
            vehicle_id=vehicle_id,
            organization_id=event.org_id,
            type="trip_completed",
            title="Trip completed",
            body="Your child's bus trip has ended.",
            data={"trip_id": event.aggregate_id, "vehicle_id": vehicle_id, "kind": "trip_completed"},
            trip_id=event.aggregate_id,
        )


class VehicleApproachingStopNotifier(EventProcessor):
    event_type = "VehicleApproachingStop"

    def __init__(self, fan_out: _NotificationFanOut) -> None:
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        trip_id = event.payload["trip_id"]
        trip = await self._fan_out.resolve_trip(trip_id)
        if trip is None:
            # The trip is gone; there is nobody to notify, and no later attempt could change that.
            # Acknowledged rather than retried - see resolve_vehicle_id_for_trip.
            logger.info(
                "notification_skipped_trip_not_found",
                extra={"event_type": event.event_type, "trip_id": trip_id},
            )
            return
        stop_id = event.payload["stop_id"]
        await self._fan_out.notify_vehicle_watchers(
            vehicle_id=trip.vehicle_id,
            organization_id=event.org_id,
            type="approaching_stop",
            title="Approaching stop",
            body="The school bus is approaching your home.",
            data={
                "trip_id": trip_id,
                "stop_id": stop_id,
                "vehicle_id": trip.vehicle_id,
                "trip_type": trip.trip_type,
            },
            trip_id=trip_id,
            # Only the families whose child uses this stop on this trip, never the whole bus.
            stop_id=stop_id,
            route_id=trip.route_id,
            trip_type=trip.trip_type,
        )


class VehicleEnteredStopGeofenceNotifier(EventProcessor):
    """Fires when the bus physically enters the 500 m geofence around a student's stop — the
    third of the six per-student daily notifications ('bus is at your stop').  Mirrors
    `VehicleApproachingStopNotifier` exactly: same fan-out helper, same stop-scoped recipient
    filter so only the families whose child uses *this* stop receive it, same CR-1 gate."""

    event_type = "VehicleEnteredStopGeofence"

    def __init__(self, fan_out: _NotificationFanOut) -> None:
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        trip_id = event.payload["trip_id"]
        trip = await self._fan_out.resolve_trip(trip_id)
        if trip is None:
            logger.info(
                "notification_skipped_trip_not_found",
                extra={"event_type": event.event_type, "trip_id": trip_id},
            )
            return
        stop_id = event.payload.get("stop_id")
        if not stop_id:
            return
        await self._fan_out.notify_vehicle_watchers(
            vehicle_id=trip.vehicle_id,
            organization_id=event.org_id,
            type="approaching_stop",
            title="Bus is at your stop",
            body="The school bus has arrived at your child's stop.",
            data={
                "trip_id": trip_id,
                "stop_id": stop_id,
                "vehicle_id": trip.vehicle_id,
                "trip_type": trip.trip_type,
                "kind": "bus_at_stop",
            },
            trip_id=trip_id,
            stop_id=stop_id,
            route_id=trip.route_id,
            trip_type=trip.trip_type,
        )


class VehicleArrivedAtOrganizationNotifier(EventProcessor):
    event_type = "VehicleArrivedAtOrganization"

    def __init__(self, fan_out: _NotificationFanOut) -> None:
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        trip_id = event.payload["trip_id"]
        vehicle_id = await self._fan_out.resolve_vehicle_id_for_trip(trip_id)
        if vehicle_id is None:
            # The trip is gone; there is nobody to notify, and no later attempt could change that.
            # Acknowledged rather than retried - see resolve_vehicle_id_for_trip.
            logger.info(
                "notification_skipped_trip_not_found",
                extra={"event_type": event.event_type, "trip_id": trip_id},
            )
            return
        await self._fan_out.notify_vehicle_watchers(
            vehicle_id=vehicle_id,
            organization_id=event.org_id,
            type="arrived_org",
            title="Arrived at school",
            body="The bus has arrived safely at school.",
            data={"trip_id": trip_id},
            trip_id=trip_id,
        )


class TripCancelledNotifier(EventProcessor):
    """ADR-0054 §2: tells the parents of children who ride a cancelled trip's route on its bus.

    **Not subscription-gated**, unlike the four D1 notifiers above: a child waiting at a stop for
    a bus that is not coming is a safety matter, and `.claude/rules/backend.md` #6 keeps safety
    notifications out of billing's reach. Recipients come from `transport_ops`'s own application
    service (active assignments on that route and bus → linked parents → their logins).
    """

    event_type = "TripCancelled"

    def __init__(self, container: Container, fan_out: _NotificationFanOut | None = None) -> None:
        self._container = container
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        trip_id = event.aggregate_id
        if not trip_id:
            return
        service = self._container.resolve(DailyOperationsApplicationService)
        trip, user_ids = await service.parent_user_ids_for_trip(
            trip_id, uow=self._container.resolve(TransportOpsUnitOfWork)
        )
        if trip is None:
            logger.info("trip_cancelled_notice_skipped_trip_not_found", extra={"trip_id": trip_id})
            return
        period = "morning" if trip.trip_type.value == "morning" else "afternoon"
        day = trip.scheduled_date.isoformat()
        reason = event.payload.get("reason") or trip.cancelled_reason or ""
        notification_service = self._container.resolve(NotificationApplicationService)
        for user_id in user_ids:
            title = f"Your child's {period} bus on {day} is cancelled"
            body = f"The {period} bus on {day} will not run. Reason: {reason}"
            data = {
                "kind": "trip_cancelled",
                "trip_id": trip_id,
                "scheduled_date": day,
                "trip_type": trip.trip_type.value,
            }
            await notification_service.create_notification(
                CreateNotificationCommand(
                    organization_id=str(trip.organization_id),
                    recipient_user_id=user_id,
                    type="system",
                    title=title,
                    body=body,
                    data=data,
                    trip_id=trip_id,
                    actor=SYSTEM_PRINCIPAL,
                ),
                uow=self._container.resolve(NotificationsUnitOfWork),
            )
            if self._fan_out:
                await self._fan_out._dispatch_push(
                    user_id=user_id,
                    title=title,
                    body=body,
                    type="trip_cancelled",
                    data=data,
                    trip_id=trip_id,
                )
        # ADR-0061: the driver's phone is where a cancellation matters first.
        _trip, driver_user_id = await self._container.resolve(
            SelfServiceApplicationService
        ).driver_user_id_for_trip(trip_id, uow=self._container.resolve(TransportOpsUnitOfWork))
        if driver_user_id is not None:
            driver_title = f"Your {period} trip on {day} is cancelled"
            driver_body = f"The {period} trip on {day} will not run. Reason: {reason}"
            driver_data = {
                "kind": "trip_cancelled",
                "audience": "driver",
                "trip_id": trip_id,
                "scheduled_date": day,
                "trip_type": trip.trip_type.value,
            }
            await notification_service.create_notification(
                CreateNotificationCommand(
                    organization_id=str(trip.organization_id),
                    recipient_user_id=driver_user_id,
                    type="system",
                    title=driver_title,
                    body=driver_body,
                    data=driver_data,
                    trip_id=trip_id,
                    actor=SYSTEM_PRINCIPAL,
                ),
                uow=self._container.resolve(NotificationsUnitOfWork),
            )
            if self._fan_out:
                await self._fan_out._dispatch_push(
                    user_id=driver_user_id,
                    title=driver_title,
                    body=driver_body,
                    type="trip_cancelled",
                    data=driver_data,
                    trip_id=trip_id,
                )


class StudentAbsenceNotifier(EventProcessor):
    """A parent said their child will not ride this trip: the trip's driver is told, by name.

    Not subscription-gated: it is a safety and operations notice, and `.claude/rules/backend.md`
    #6 keeps those out of billing's reach."""

    event_type = "StudentAbsenceReported"

    def __init__(self, container: Container, fan_out: _NotificationFanOut | None = None) -> None:
        self._container = container
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        trip_id = event.aggregate_id
        student_id = event.payload.get("student_id")
        if not trip_id or not student_id:
            return
        trip, driver_user_id, student_name = await self._container.resolve(
            SelfServiceApplicationService
        ).absence_notice_context(
            trip_id, student_id, uow=self._container.resolve(TransportOpsUnitOfWork)
        )
        if trip is None or driver_user_id is None:
            logger.info("student_absence_notice_skipped", extra={"trip_id": trip_id})
            return
        name = student_name or "A student"
        title = f"{name} will not ride today"
        body = f"{name}'s parent says they will not be at the stop. You can skip their stop."
        data = {
            "kind": "student_absent",
            "audience": "driver",
            "trip_id": trip_id,
            "student_id": student_id,
        }
        await self._container.resolve(NotificationApplicationService).create_notification(
            CreateNotificationCommand(
                organization_id=str(trip.organization_id),
                recipient_user_id=driver_user_id,
                type="system",
                title=title,
                body=body,
                data=data,
                trip_id=trip_id,
                actor=SYSTEM_PRINCIPAL,
            ),
            uow=self._container.resolve(NotificationsUnitOfWork),
        )
        if self._fan_out:
            await self._fan_out._dispatch_push(
                user_id=driver_user_id,
                title=title,
                body=body,
                type="student_absent",
                data=data,
                trip_id=trip_id,
            )


class StudentStopChosenNotifier(EventProcessor):
    """A parent set their child's pickup stop: the bus's driver is told, so they come to it."""

    event_type = "StudentStopChosen"

    def __init__(self, container: Container, fan_out: _NotificationFanOut | None = None) -> None:
        self._container = container
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        student_id = event.aggregate_id
        if not student_id:
            return
        name, driver_user_ids = await self._container.resolve(
            SelfServiceApplicationService
        ).stop_notice_context(
            student_id,
            event.payload.get("vehicle_id"),
            uow=self._container.resolve(TransportOpsUnitOfWork),
        )
        if not driver_user_ids:
            return
        who = name or "A student"
        title = f"New pickup stop: {who}"
        body = (
            f"{who}'s parent set a new pickup point. Open the route to see it."
            if event.payload.get("is_new_stop")
            else f"{who}'s parent chose a different stop. Open the route to see it."
        )
        data = {
            "kind": "student_stop_chosen",
            "audience": "driver",
            "student_id": student_id,
            "stop_id": event.payload.get("stop_id"),
        }
        for user_id in driver_user_ids:
            await self._container.resolve(NotificationApplicationService).create_notification(
                CreateNotificationCommand(
                    organization_id=str(event.org_id),
                    recipient_user_id=user_id,
                    type="system",
                    title=title,
                    body=body,
                    data=data,
                    actor=SYSTEM_PRINCIPAL,
                ),
                uow=self._container.resolve(NotificationsUnitOfWork),
            )
            if self._fan_out:
                await self._fan_out._dispatch_push(
                    user_id=user_id, title=title, body=body, type="student_stop_chosen", data=data, trip_id=None
                )


class StaffCoverCreatedNotifier(EventProcessor):
    """ADR-0061: tells a substitute who can log in (a driver) that they are covering a bus.
    Other staff have no login, so there is nobody to tell."""

    event_type = "StaffCoverCreated"

    def __init__(self, container: Container, fan_out: _NotificationFanOut | None = None) -> None:
        self._container = container
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        payload = event.payload
        staff_id = payload.get("substitute_staff_id")
        if not staff_id or not event.org_id:
            return
        user_id = await self._container.resolve(SelfServiceApplicationService).user_id_for_staff(
            staff_id, uow=self._container.resolve(TransportOpsUnitOfWork)
        )
        if user_id is None:
            return
        starts_on, ends_on = payload.get("starts_on"), payload.get("ends_on")
        days = starts_on if starts_on == ends_on else f"{starts_on} to {ends_on}"
        title = "You are covering a bus"
        body = f"You have been assigned as a substitute on {days}. Open your trips to see them."
        data = {
            "kind": "cover_assigned",
            "cover_id": event.aggregate_id,
            "vehicle_id": payload.get("vehicle_id"),
            "starts_on": starts_on,
            "ends_on": ends_on,
        }
        await self._container.resolve(NotificationApplicationService).create_notification(
            CreateNotificationCommand(
                organization_id=event.org_id,
                recipient_user_id=user_id,
                type="system",
                title=title,
                body=body,
                data=data,
                trip_id=None,
                actor=SYSTEM_PRINCIPAL,
            ),
            uow=self._container.resolve(NotificationsUnitOfWork),
        )
        if self._fan_out:
            await self._fan_out._dispatch_push(
                user_id=user_id,
                title=title,
                body=body,
                type="cover_assigned",
                data=data,
                trip_id=None,
            )


class StaffSelfReportedUnavailabilityNotifier(EventProcessor):
    """ADR-0061: when a driver reports their own unavailability from the app, the office is
    told. One recorded by an Org Admin notifies nobody: they already know."""

    event_type = "StaffUnavailabilityRecorded"

    def __init__(self, container: Container, fan_out: _NotificationFanOut | None = None) -> None:
        self._container = container
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        payload = event.payload
        staff_id, actor_id = payload.get("staff_id"), payload.get("actor_id")
        if not staff_id or not actor_id or not event.org_id:
            return
        own_user_id = await self._container.resolve(SelfServiceApplicationService).user_id_for_staff(
            staff_id, uow=self._container.resolve(TransportOpsUnitOfWork)
        )
        if own_user_id != actor_id:
            return
        starts_on, ends_on = payload.get("starts_on"), payload.get("ends_on")
        days = starts_on if starts_on == ends_on else f"{starts_on} to {ends_on}"
        title = "A driver reported they are unavailable"
        body = f"Unavailable on {days}. Open Daily Operations to arrange cover."
        data = {
            "kind": "staff_unavailable",
            "unavailability_id": event.aggregate_id,
            "staff_id": staff_id,
            "starts_on": starts_on,
            "ends_on": ends_on,
        }
        notification_service = self._container.resolve(NotificationApplicationService)
        for user_id in await _active_org_admin_ids(self._container, event.org_id):
            await notification_service.create_notification(
                CreateNotificationCommand(
                    organization_id=event.org_id,
                    recipient_user_id=user_id,
                    type="system",
                    title=title,
                    body=body,
                    data=data,
                    trip_id=None,
                    actor=SYSTEM_PRINCIPAL,
                ),
                uow=self._container.resolve(NotificationsUnitOfWork),
            )
            if self._fan_out:
                await self._fan_out._dispatch_push(
                    user_id=user_id,
                    title=title,
                    body=body,
                    type="staff_unavailable",
                    data=data,
                    trip_id=None,
                )


_ALARM_SOMALI_LABELS = {
    "sos": "Badhanka gargaarka degdegga ah (SOS) ayaa la riixay",
    "collision": "Baska waxaa ku dhacay shil",
    "rollover": "Baska wuu rogmaday",
    "forward_collision": "Khatar: baska wuxuu ku dhow yahay inuu ku dhaco wax ka horreeya",
    "pedestrian_collision": "Khatar: qof lugaynaya ayaa baska hortiisa ku dhow",
    "lane_departure": "Baska wuu ka leexday laynkiisa waddada",
    "headway": "Baska wuxuu aad ugu dhow yahay gaadiidka ka horreeya",
    "fatigue": "Darawalka waxaa ka muuqda daal ama lulmo",
}


async def _active_org_admin_ids(container: Container, organization_id: str) -> list[str]:
    """Every active Org Admin of an organization, paged within the allowed page size."""
    service = container.resolve(UserApplicationService)
    ids: list[str] = []
    page = 1
    while True:
        result = await service.list_users(
            ListUsersQuery(
                page_request=OffsetPageRequest(page=page, page_size=MAX_PAGE_SIZE),
                filters=[
                    FilterCondition(field="organization_id", op="eq", value=organization_id),
                    FilterCondition(field="role", op="eq", value="org_admin"),
                    FilterCondition(field="status", op="eq", value="active"),
                ],
            ),
            uow=container.resolve(IamUnitOfWork),
        )
        ids.extend(u.id for u in result.data)
        if page * MAX_PAGE_SIZE >= result.total:
            return ids
        page += 1


class SafetyAlertRaisedNotifier(EventProcessor):
    """ADR-0055 §4: a critical alarm (SOS, collision, rollover, ADAS) alerts every active Org Admin at
    once. Late alarms (backfill or delayed) and other types are only shown on the Safety page.
    Not subscription-gated: a safety notification (`.claude/rules/backend.md` #6). A repeat on an
    open alert publishes no event, so it never notifies twice."""

    event_type = "SafetyAlertRaised"

    def __init__(self, container: Container, fan_out: _NotificationFanOut | None = None) -> None:
        self._container = container
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        payload = event.payload
        if not payload.get("is_critical") or payload.get("is_late") or not event.org_id:
            return
        alarm_type = payload.get("alarm_type", "")
        vehicle_id = payload.get("vehicle_id")

        vehicle_label = None
        plate_number = None
        if vehicle_id:
            try:
                vehicle_service = self._container.try_resolve(VehicleApplicationService)
                fleet_uow = self._container.try_resolve(FleetDeviceUnitOfWork)
                if vehicle_service and fleet_uow:
                    vehicle = await vehicle_service.get_vehicle_by_id(
                        GetVehicleByIdQuery(vehicle_id=vehicle_id), uow=fleet_uow
                    )
                    vehicle_label = vehicle.label
                    plate_number = vehicle.plate_number
            except Exception:
                pass

        alarm = _ALARM_SOMALI_LABELS.get(alarm_type, "Digniin badbaado oo ka timid baska")
        # The bus's own name already says it is a bus, so it is never prefixed with "Baska".
        bus = (
            f"{vehicle_label} ({plate_number})"
            if vehicle_label and plate_number
            else (plate_number or vehicle_label)
        )
        title = f"⚠️ {alarm}"
        body = (
            f"{bus}: {alarm}. Taabo si aad u daawato kaamirada tooska ah."
            if bus
            else f"{alarm}. Fur bogga Badbaadada si aad u aragto baska iyo waqtiga."
        )

        notification_service = self._container.resolve(NotificationApplicationService)
        for user_id in await _active_org_admin_ids(self._container, event.org_id):
            await notification_service.create_notification(
                CreateNotificationCommand(
                    organization_id=event.org_id,
                    recipient_user_id=user_id,
                    type="system",
                    title=title,
                    body=body,
                    data={
                        "kind": "safety_alert",
                        "alert_id": event.aggregate_id,
                        "alarm_type": alarm_type,
                        "vehicle_id": vehicle_id,
                        "plate_number": plate_number,
                        "vehicle_label": vehicle_label,
                    },
                    trip_id=payload.get("trip_id"),
                    actor=SYSTEM_PRINCIPAL,
                ),
                uow=self._container.resolve(NotificationsUnitOfWork),
            )
            if self._fan_out:
                await self._fan_out._dispatch_push(
                    user_id=user_id,
                    title=title,
                    body=body,
                    type="safety_alert",
                    data={
                        "kind": "safety_alert",
                        "alert_id": event.aggregate_id,
                        "alarm_type": alarm_type,
                        "vehicle_id": vehicle_id or "",
                        "plate_number": plate_number or "",
                        "vehicle_label": vehicle_label or "",
                    },
                    trip_id=payload.get("trip_id"),
                )


class IncidentParentNoticeNotifier(EventProcessor):
    """ADR-0056 §4: delivers the notice an Org Admin chose to send, to the parents of the
    students linked to the incident. The message is read through `transport_ops`, never carried
    in the event."""

    event_type = "IncidentParentNoticeSent"

    def __init__(self, container: Container, fan_out: _NotificationFanOut | None = None) -> None:
        self._container = container
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        if not event.aggregate_id:
            return
        service = self._container.resolve(IncidentApplicationService)
        notice = await service.parent_notice(
            event.aggregate_id, uow=self._container.resolve(TransportOpsUnitOfWork)
        )
        if notice is None:
            return
        notification_service = self._container.resolve(NotificationApplicationService)
        title = "A message from your child's school about transport"
        body = notice.message
        data = {"kind": "incident_notice", "incident_id": notice.incident_id}
        for user_id in notice.parent_user_ids:
            await notification_service.create_notification(
                CreateNotificationCommand(
                    organization_id=notice.organization_id,
                    recipient_user_id=user_id,
                    type="system",
                    title=title,
                    body=body,
                    data=data,
                    trip_id=None,
                    actor=SYSTEM_PRINCIPAL,
                ),
                uow=self._container.resolve(NotificationsUnitOfWork),
            )
            if self._fan_out:
                await self._fan_out._dispatch_push(
                    user_id=user_id,
                    title=title,
                    body=body,
                    type="incident_notice",
                    data=data,
                    trip_id=None,
                )


class DriverRosterChangeRecordedNotifier(EventProcessor):
    """Alerts every active Org Admin when a driver adds, removes, or transfers students."""

    event_type = "DriverRosterChangeRecorded"

    def __init__(self, container: Container, fan_out: _NotificationFanOut | None = None) -> None:
        self._container = container
        self._fan_out = fan_out

    async def process(self, event: DomainEvent) -> None:
        if not event.org_id:
            return
        payload = event.payload
        action_type = str(payload.get("action_type") or "")
        labels = {
            "enroll_with_new_parent": "Arday iyo waalid cusub ayuu darawalku baska ku soo daray",
            "enroll_under_existing_parent": "Arday cusub ayuu darawalku ku soo daray baska",
            "transfer_to_bus": "Arday ayuu darawalku u soo wareejiyay baska",
            "remove_from_bus": "Arday ayuu darawalku ka saaray baska",
        }
        title = labels.get(action_type, "Isbeddel liiska ardayda baska ah")
        body = (
            "Fadlan eeg qaybta ansixinta (Driver Roster Review) si aad u hubiso, u Approve "
            "gareyso, lacagna ugu qoondeyso."
        )
        data = {
            "kind": "driver_roster_change",
            "change_id": event.aggregate_id,
            "action_type": action_type,
            "student_id": str(payload.get("student_id") or ""),
            "parent_id": str(payload.get("parent_id") or ""),
            "vehicle_id": str(payload.get("vehicle_id") or ""),
        }
        notification_service = self._container.resolve(NotificationApplicationService)
        for user_id in await _active_org_admin_ids(self._container, event.org_id):
            await notification_service.create_notification(
                CreateNotificationCommand(
                    organization_id=event.org_id,
                    recipient_user_id=user_id,
                    type="system",
                    title=title,
                    body=body,
                    data=data,
                    trip_id=None,
                    actor=SYSTEM_PRINCIPAL,
                ),
                uow=self._container.resolve(NotificationsUnitOfWork),
            )
            if self._fan_out:
                await self._fan_out._dispatch_push(
                    user_id=user_id,
                    title=title,
                    body=body,
                    type="driver_roster_change",
                    data=data,
                    trip_id=None,
                )


def register_notification_processors(
    registry: EventProcessorRegistry, container: Container
) -> None:
    """Called once from `interfaces/workers/bootstrap.py` when wiring the Notification Worker.
    Kept as a plain function (not a class) since registration is a one-time, order-independent
    side effect — no state of its own beyond what `EventProcessorRegistry` already holds."""
    fan_out = _NotificationFanOut(container)
    registry.register(TripStartedNotifier(fan_out))
    registry.register(TripEndedNotifier(fan_out))
    registry.register(VehicleApproachingStopNotifier(fan_out))
    registry.register(VehicleEnteredStopGeofenceNotifier(fan_out))
    registry.register(VehicleArrivedAtOrganizationNotifier(fan_out))
    registry.register(TripCancelledNotifier(container, fan_out=fan_out))
    registry.register(StudentAbsenceNotifier(container, fan_out=fan_out))
    registry.register(StudentStopChosenNotifier(container, fan_out=fan_out))
    registry.register(StaffCoverCreatedNotifier(container, fan_out=fan_out))
    registry.register(StaffSelfReportedUnavailabilityNotifier(container, fan_out=fan_out))
    registry.register(SafetyAlertRaisedNotifier(container, fan_out=fan_out))
    registry.register(IncidentParentNoticeNotifier(container, fan_out=fan_out))
    registry.register(DriverRosterChangeRecordedNotifier(container, fan_out=fan_out))
