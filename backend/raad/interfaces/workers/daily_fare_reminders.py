"""Missing daily-bus fares (ADR-0070).

Once a day is over, a daily bus that was expected to collect and did not (or collected part) is
told to every active Org Admin of its organization, once. `VehicleDailyFare.reminded_through`
remembers how far each bus has been told, in a transaction separate from the notifications: a
crash between the two re-sends the reminder next run rather than losing it. An organization with
no active Org Admin has nobody to tell, so its buses stay unmarked and are told once one exists.
Lives in the interfaces layer because it composes `school_erp`, `fleet_device`, `iam` and
`notifications`.
"""

from __future__ import annotations

from typing import Callable

from raad.core.logging.setup import get_logger
from raad.core.tenancy.principal import SYSTEM_PRINCIPAL
from raad.interfaces.workers.staff_document_alerts import active_org_admin_ids
from raad.modules.fleet_device.application.ports import FleetDeviceUnitOfWork
from raad.modules.fleet_device.application.queries import GetVehicleByIdQuery
from raad.modules.fleet_device.application.services import VehicleApplicationService
from raad.modules.iam.application.ports import IamUnitOfWork
from raad.modules.iam.application.services import UserApplicationService
from raad.modules.notifications.application.commands import CreateNotificationCommand
from raad.modules.notifications.application.ports import NotificationsUnitOfWork
from raad.modules.notifications.application.services import NotificationApplicationService
from raad.modules.school_erp.application.daily_fares import (
    MissingFareReminderDTO,
    VehicleDailyFareApplicationService,
)
from raad.modules.school_erp.application.ports import SchoolErpUnitOfWork

logger = get_logger("raad.workers.daily_fare_reminders")

NOTIFICATION_TYPE = "system"
NOTIFICATION_KIND = "daily_fare_missing"
_MAX_DAYS_LISTED = 5


def reminder_text(bus: str, reminder: MissingFareReminderDTO) -> tuple[str, str]:
    days = reminder.missing_days
    listed = ", ".join(d.isoformat() for d in days[:_MAX_DAYS_LISTED])
    more = f" and {len(days) - _MAX_DAYS_LISTED} more" if len(days) > _MAX_DAYS_LISTED else ""
    noun = "day" if len(days) == 1 else "days"
    return (
        f"Daily fare missing: {bus}",
        f"{bus} has {len(days)} {noun} without its full fare ({listed}{more}); "
        f"{reminder.shortfall_amount} {reminder.currency} missing. Record the collection, or mark "
        "the day off if the bus did not run.",
    )


async def notify_missing_daily_fares(
    *,
    fare_service: VehicleDailyFareApplicationService,
    vehicle_service: VehicleApplicationService,
    user_service: UserApplicationService,
    notification_service: NotificationApplicationService,
    school_erp_uow: Callable[[], SchoolErpUnitOfWork],
    fleet_uow: Callable[[], FleetDeviceUnitOfWork],
    iam_uow: Callable[[], IamUnitOfWork],
    notifications_uow: Callable[[], NotificationsUnitOfWork],
) -> int:
    """Sends every reminder due; returns how many buses were reminded."""
    reminders = await fare_service.collect_due_reminders(uow_factory=school_erp_uow)
    admins_by_org: dict[str, list[str]] = {}
    sent = 0
    for reminder in reminders:
        org = reminder.organization_id
        if org not in admins_by_org:
            admins_by_org[org] = await active_org_admin_ids(
                org, user_service=user_service, iam_uow=iam_uow
            )
        admins = admins_by_org[org]
        if not admins:
            logger.info("daily_fare_reminder_no_recipient", extra={"organization_id": org})
            continue
        try:
            vehicle = await vehicle_service.get_vehicle_by_id(
                GetVehicleByIdQuery(vehicle_id=reminder.vehicle_id), uow=fleet_uow()
            )
            bus = vehicle.label or vehicle.plate_no
        except Exception:  # noqa: BLE001 - a missing name must not stop the reminder
            bus = "A daily bus"
        title, body = reminder_text(bus, reminder)
        for admin_id in admins:
            await notification_service.create_notification(
                CreateNotificationCommand(
                    organization_id=org,
                    recipient_user_id=admin_id,
                    type=NOTIFICATION_TYPE,
                    title=title,
                    body=body,
                    data={
                        "kind": NOTIFICATION_KIND,
                        "vehicle_id": reminder.vehicle_id,
                        "days": [d.isoformat() for d in reminder.missing_days],
                    },
                    trip_id=None,
                    actor=SYSTEM_PRINCIPAL,
                ),
                uow=notifications_uow(),
            )
        await fare_service.mark_reminded(
            reminder.fare_id, reminder.through, uow=school_erp_uow()
        )
        sent += 1
    return sent
