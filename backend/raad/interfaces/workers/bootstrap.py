"""Worker process bootstrap (Backend LLD §11.1: workers "can run in-process with the API at
the smallest scale and split into their own process as load grows — no redesign"). Entry
point: `python -m raad.interfaces.workers.bootstrap`.

Builds the *same* composition root as the HTTP app (`core.di.bootstrap.build_container`) —
there is no separate worker-only container, since both processes need identical bindings
(`Settings`, `Clock`, the DB engine/UnitOfWork when `db.url` is configured, etc.). Manages every
worker's lifecycle with graceful shutdown on SIGINT/SIGTERM.

**Architecture Resolution (Backend Stabilization phase, Medium findings #6/#7 of the
pre-production review): "Notification/Report Workers are empty files"; "Scheduler has zero
registered jobs").** Notification Worker (`interfaces/workers/notification_worker.py`) and
Report Worker (`interfaces/workers/report_worker.py`) now have real implementations; three
scheduled jobs are registered below. The Notification Worker is only added to the lifecycle
when a `BrokerConsumer` is actually bound (ADR-0008, `RAAD_BROKER__URL` configured) — with no
broker, there is nothing for it to consume, the same "don't start a worker with nothing to do"
posture `OutboxRelayWorker` already tolerates via its own per-tick no-op instead (the difference
here being the Notification Worker's `consume()` call itself would fail loudly with
`LookupError` against an unbound `BrokerConsumer`, so it is left out of the lifecycle entirely
rather than ticking a guaranteed failure).

**Trip generation is deliberately not among the scheduled jobs registered here** — Backend LLD
§11.2 names "daily trip generation" as a Scheduler job, but no approved document (Database
Design in particular) gives any schedule/recurrence data model a `Trip` could be generated
*from* — `trips` are created one at a time via `POST /trips` (API Contracts §4.3), and inventing
a recurrence schema to drive automatic generation would be a new, undocumented business concept
this phase's "don't invent it" discipline forbids. Flagged as a real, unresolved gap for a
future phase that adds the missing schema, not silently omitted.
"""

from __future__ import annotations

import asyncio
import signal
from typing import Awaitable, Callable

from raad.core.config.settings import Settings, get_settings
from raad.core.di.bootstrap import build_container
from raad.core.di.container import Container
from raad.core.events.ports import BrokerConsumer, TelemetryBrokerConsumer
from raad.core.events.processor import EventProcessorRegistry
from raad.core.logging.setup import configure_logging, get_logger
from raad.core.time.clock import Clock
from raad.core.workers.base import Worker
from raad.core.workers.health import WorkerHealthRegistry
from raad.core.workers.lifecycle import WorkerLifecycle
from raad.core.workers.scheduler import IntervalScheduler, LockPort, ScheduledJob
from raad.core.tenancy.principal import SYSTEM_PRINCIPAL
from raad.modules.school_erp.application.daily_fares import VehicleDailyFareApplicationService
from raad.modules.school_erp.application.ports import SchoolErpUnitOfWork
from raad.modules.school_erp.application.services import (
    ParentFinanceApplicationService,
    SchoolErpApplicationService,
)
from raad.modules.transport_ops.application.ports import TransportOpsUnitOfWork
from raad.modules.transport_ops.application.services import TripApplicationService
from raad.modules.transport_ops.application.staff_services import (
    TransportStaffApplicationService,
)
from raad.modules.iam.application.ports import IamUnitOfWork
from raad.modules.iam.application.services import UserApplicationService
from raad.modules.notifications.application.ports import NotificationsUnitOfWork
from raad.modules.notifications.application.services import NotificationApplicationService
from raad.interfaces.workers.daily_operations_jobs import (
    generate_trips_for_all_organizations,
    notify_uncovered_trips as send_uncovered_trip_alerts,
)
from raad.modules.transport_ops.application.operations_services import (
    DailyOperationsApplicationService,
)
from raad.interfaces.workers.daily_fare_reminders import notify_missing_daily_fares
from raad.interfaces.workers.staff_document_alerts import (
    notify_expiring_staff_documents as send_staff_document_alerts,
)
from raad.interfaces.workers.notification_worker import NotificationWorker
from raad.interfaces.workers.telemetry_worker import TelemetryWorker
from raad.interfaces.workers.outbox_relay import OutboxRelayWorker
from raad.interfaces.workers.report_worker import ReportWorker
from raad.interfaces.workers.scheduler import SchedulerWorker
from raad.modules.billing.application.ports import BillingUnitOfWork
from raad.modules.billing.application.services import BillingApplicationService
from raad.modules.fleet_device.application.ports import FleetDeviceUnitOfWork
from raad.modules.fleet_device.application.services import (
    DeviceApplicationService,
    VehicleApplicationService,
)
from raad.modules.fleet_device.events.subscribers import publish_av_attributes_query
from raad.modules.tracking.application.ports import TrackingUnitOfWork
from raad.modules.tracking.application.services import TrackingApplicationService
from raad.modules.video.application.ports import VideoUnitOfWork
from raad.modules.video.application.services import VideoApplicationService

logger = get_logger("raad.workers.bootstrap")


def build_worker_container(settings: Settings) -> Container:
    """Workers share the HTTP app's composition root — see module docstring."""
    return build_container(settings)


def _register_scheduled_jobs(
    scheduler: IntervalScheduler, container: Container, settings: Settings
) -> None:
    """Wraps each job body with the `LockPort` overlap guard (§11.3) whenever one is bound
    (ADR-0008) — jobs still run without one (no overlap protection), the same graceful
    degradation every other optional port in this codebase already has, since a single
    in-process worker (this phase's only deployment shape, per this file's own module
    docstring) cannot actually overlap with itself."""
    lock_port = container.try_resolve(LockPort)

    async def _with_lock(
        job_name: str, ttl_seconds: int, body: Callable[[], Awaitable[None]]
    ) -> None:
        if lock_port is None:
            await body()
            return
        lock_key = f"scheduler:lock:{job_name}"
        if not await lock_port.acquire(lock_key, ttl_seconds):
            logger.debug("scheduled_job_skipped_locked", extra={"job": job_name})
            return
        try:
            await body()
        finally:
            await lock_port.release(lock_key)

    async def prune_vehicle_positions() -> None:
        async def _body() -> None:
            service = container.resolve(TrackingApplicationService)
            deleted = await service.prune_position_history(
                settings.workers.vehicle_position_retention_days,
                uow=container.resolve(TrackingUnitOfWork),
            )
            if deleted:
                logger.info("vehicle_positions_pruned", extra={"count": deleted})

        await _with_lock(
            "prune_vehicle_positions",
            int(settings.workers.vehicle_position_retention_job_interval_seconds),
            _body,
        )

    async def maintain_position_partitions() -> None:
        """Audit finding B15 — keeps `vehicle_positions`'s monthly partitions provisioned ahead
        of the calendar and drops fully-expired ones (`.claude/rules/database.md` #6's retention
        by partition drop). Shares `prune_vehicle_positions`'s interval: both are retention
        concerns on the same table, and there is no reason to tick them separately."""

        async def _body() -> None:
            service = container.resolve(TrackingApplicationService)
            created, dropped = await service.maintain_position_partitions(
                settings.workers.vehicle_position_retention_days,
                uow=container.resolve(TrackingUnitOfWork),
            )
            if created or dropped:
                # `partitions_created`, not `created`: `created` is a reserved `LogRecord`
                # attribute (the record's own timestamp), and `logging` raises
                # `KeyError: "Attempt to overwrite 'created' in LogRecord"` rather than
                # shadowing it. That exception escaped this job and, before the scheduler
                # gained per-job isolation, aborted the entire tick — taking the subscription
                # lifecycle sweep down with it.
                logger.info(
                    "vehicle_position_partitions_maintained",
                    extra={
                        "partitions_created": created,
                        "partitions_dropped": dropped,
                    },
                )

        await _with_lock(
            "maintain_position_partitions",
            int(settings.workers.vehicle_position_retention_job_interval_seconds),
            _body,
        )

    async def sweep_expired_subscriptions() -> None:
        """ADR-0039 §5 — now drives the **full** subscription lifecycle, not just expiry.

        Kept under its original registered job name so the `RedisLockPort` lock key
        (`sweep_expired_subscriptions`) stays stable across a rolling deploy: renaming it would
        let an old and a new instance hold two different locks and run the lifecycle
        concurrently. The behaviour it wraps is what changed, not its identity — and the job
        itself is idempotent anyway, so a concurrent run would be safe rather than corrupting;
        the stable key just avoids doing double work for no reason."""

        async def _body() -> None:
            service = container.resolve(BillingApplicationService)
            counts = await service.advance_subscription_lifecycle(
                grace_period_days=settings.workers.subscription_grace_period_days,
                uow=container.resolve(BillingUnitOfWork),
            )
            if any(counts.values()):
                # Logged per-transition rather than as one opaque total: "3 suspended" and
                # "3 renewed" are very different operational events.
                logger.info("subscription_lifecycle_advanced", extra=counts)

        await _with_lock(
            "sweep_expired_subscriptions",
            int(settings.workers.subscription_sweep_interval_seconds),
            _body,
        )

    async def mark_overdue_student_invoices() -> None:
        """ADR-0040 — flags student invoices whose due date has passed.

        Registered under the same `RedisLockPort` the other three jobs use, so one instance runs
        it at a time (requirement 39J's "no second scheduler" principle applies here too). The
        job is idempotent by state: `StudentInvoice.mark_overdue` is a no-op on an invoice that
        is already overdue, paid or cancelled, so running it twice changes nothing the second
        time.

        Runs on the subscription sweep's own interval rather than introducing a fourth tunable —
        both are daily-cadence financial housekeeping, and one knob is easier to operate than two.
        """

        async def _body() -> None:
            service = container.resolve(SchoolErpApplicationService)
            marked = await service.mark_overdue_invoices(
                uow=container.resolve(SchoolErpUnitOfWork)
            )
            if marked:
                logger.info("student_invoices_marked_overdue", extra={"count": marked})

        await _with_lock(
            "mark_overdue_student_invoices",
            int(settings.workers.subscription_sweep_interval_seconds),
            _body,
        )

    async def generate_monthly_parent_invoices() -> None:
        """ADR-0047 §9 — issues the current month's Parent Invoices for every organization with
        an active Billing Profile due for it. Registered only when
        `RAAD_WORKERS__AUTO_GENERATE_PARENT_INVOICES=true`.

        Runs every sweep interval, not once a month: it is idempotent through the same unique
        index as the manual button (`ux_erp_parent_invoices__org_parent_period`), so every tick
        after the first in a month issues nothing, and a worker that was down on the 1st still
        bills the month when it comes back. The period comes from the injected `Clock` (UTC).
        """

        async def _body() -> None:
            service = container.resolve(ParentFinanceApplicationService)
            period = container.resolve(Clock).now().strftime("%Y-%m")
            issued = await service.generate_parent_invoices_for_all_organizations(
                period=period,
                actor=SYSTEM_PRINCIPAL,
                school_erp_uow=container.resolve(SchoolErpUnitOfWork),
                transport_ops_uow=container.resolve(TransportOpsUnitOfWork),
            )
            if issued:
                logger.info(
                    "parent_invoices_generated", extra={"count": issued, "period": period}
                )

        await _with_lock(
            "generate_monthly_parent_invoices",
            int(settings.workers.subscription_sweep_interval_seconds),
            _body,
        )

    async def notify_expiring_staff_documents() -> None:
        """ADR-0051 §3 — see `staff_document_alerts.py`. Registered unless
        `RAAD_WORKERS__STAFF_DOCUMENT_EXPIRY_ALERTS=false`."""

        async def _body() -> None:
            sent = await send_staff_document_alerts(
                today=container.resolve(Clock).now().date(),
                staff_service=container.resolve(TransportStaffApplicationService),
                user_service=container.resolve(UserApplicationService),
                notification_service=container.resolve(NotificationApplicationService),
                transport_ops_uow=lambda: container.resolve(TransportOpsUnitOfWork),
                iam_uow=lambda: container.resolve(IamUnitOfWork),
                notifications_uow=lambda: container.resolve(NotificationsUnitOfWork),
            )
            if sent:
                logger.info("staff_document_alerts_sent", extra={"count": sent})

        await _with_lock(
            "notify_expiring_staff_documents",
            int(settings.workers.staff_document_expiry_interval_seconds),
            _body,
        )

    async def remind_missing_daily_fares() -> None:
        """ADR-0070 — see `daily_fare_reminders.py`. Registered unless
        `RAAD_WORKERS__DAILY_FARE_REMINDERS=false`."""

        async def _body() -> None:
            sent = await notify_missing_daily_fares(
                fare_service=container.resolve(VehicleDailyFareApplicationService),
                vehicle_service=container.resolve(VehicleApplicationService),
                user_service=container.resolve(UserApplicationService),
                notification_service=container.resolve(NotificationApplicationService),
                school_erp_uow=lambda: container.resolve(SchoolErpUnitOfWork),
                fleet_uow=lambda: container.resolve(FleetDeviceUnitOfWork),
                iam_uow=lambda: container.resolve(IamUnitOfWork),
                notifications_uow=lambda: container.resolve(NotificationsUnitOfWork),
            )
            if sent:
                logger.info("daily_fare_reminders_sent", extra={"count": sent})

        await _with_lock(
            "remind_missing_daily_fares",
            int(settings.workers.daily_fare_reminder_interval_seconds),
            _body,
        )

    async def generate_daily_trips() -> None:
        """ADR-0052 §4 — registered only when `RAAD_WORKERS__AUTO_GENERATE_TRIPS=true`.
        Idempotent: the plan skips any bus, date and period that already has a trip."""

        async def _body() -> None:
            result = await generate_trips_for_all_organizations(
                days=settings.workers.trip_generation_horizon_days,
                service=container.resolve(DailyOperationsApplicationService),
                uow=container.resolve(TransportOpsUnitOfWork),
            )
            if result.created:
                logger.info("trips_generated", extra={"count": result.created})

        await _with_lock(
            "generate_daily_trips",
            int(settings.workers.trip_generation_interval_seconds),
            _body,
        )

    async def end_stale_trips() -> None:
        """ADR-0063 §4."""

        async def _body() -> None:
            ended = await container.resolve(TripApplicationService).auto_end_stale_trips(
                max_age_hours=settings.workers.trip_auto_end_after_hours,
                uow=container.resolve(TransportOpsUnitOfWork),
            )
            if ended:
                logger.info("stale_trips_ended", extra={"count": ended})

        await _with_lock(
            "end_stale_trips",
            int(settings.workers.subscription_sweep_interval_seconds),
            _body,
        )

    async def notify_uncovered_trips() -> None:
        """ADR-0053 §5 — unless `RAAD_WORKERS__UNCOVERED_TRIP_ALERTS=false`."""

        async def _body() -> None:
            announced = await send_uncovered_trip_alerts(
                now=container.resolve(Clock).now(),
                summary_hour_utc=settings.workers.uncovered_summary_hour_utc,
                service=container.resolve(DailyOperationsApplicationService),
                user_service=container.resolve(UserApplicationService),
                notification_service=container.resolve(NotificationApplicationService),
                transport_ops_uow=lambda: container.resolve(TransportOpsUnitOfWork),
                iam_uow=lambda: container.resolve(IamUnitOfWork),
                notifications_uow=lambda: container.resolve(NotificationsUnitOfWork),
            )
            if announced:
                logger.info("uncovered_trips_announced", extra={"count": announced})

        await _with_lock(
            "notify_uncovered_trips",
            int(settings.workers.uncovered_trip_alert_interval_seconds),
            _body,
        )

    async def reconcile_expired_payments() -> None:
        async def _body() -> None:
            service = container.resolve(BillingApplicationService)
            expired = await service.reconcile_expired_payments(
                timeout_minutes=settings.workers.payment_reconciliation_timeout_minutes,
                uow=container.resolve(BillingUnitOfWork),
            )
            if expired:
                logger.info("payments_reconciled_expired", extra={"count": expired})

        await _with_lock(
            "reconcile_expired_payments",
            int(settings.workers.payment_reconciliation_interval_seconds),
            _body,
        )

    scheduler.register(
        ScheduledJob(
            name="maintain_position_partitions",
            interval_seconds=settings.workers.vehicle_position_retention_job_interval_seconds,
            handler=maintain_position_partitions,
        )
    )
    scheduler.register(
        ScheduledJob(
            name="prune_vehicle_positions",
            interval_seconds=settings.workers.vehicle_position_retention_job_interval_seconds,
            handler=prune_vehicle_positions,
        )
    )
    scheduler.register(
        ScheduledJob(
            name="sweep_expired_subscriptions",
            interval_seconds=settings.workers.subscription_sweep_interval_seconds,
            handler=sweep_expired_subscriptions,
        )
    )
    scheduler.register(
        ScheduledJob(
            name="mark_overdue_student_invoices",
            interval_seconds=settings.workers.subscription_sweep_interval_seconds,
            handler=mark_overdue_student_invoices,
        )
    )
    if settings.workers.auto_generate_parent_invoices:
        scheduler.register(
            ScheduledJob(
                name="generate_monthly_parent_invoices",
                interval_seconds=settings.workers.subscription_sweep_interval_seconds,
                handler=generate_monthly_parent_invoices,
            )
        )
    if settings.workers.auto_generate_trips:
        scheduler.register(
            ScheduledJob(
                name="generate_daily_trips",
                interval_seconds=settings.workers.trip_generation_interval_seconds,
                handler=generate_daily_trips,
            )
        )
    if settings.workers.trip_auto_end_after_hours > 0:
        scheduler.register(
            ScheduledJob(
                name="end_stale_trips",
                interval_seconds=settings.workers.subscription_sweep_interval_seconds,
                handler=end_stale_trips,
            )
        )
    if settings.workers.uncovered_trip_alerts:
        scheduler.register(
            ScheduledJob(
                name="notify_uncovered_trips",
                interval_seconds=settings.workers.uncovered_trip_alert_interval_seconds,
                handler=notify_uncovered_trips,
            )
        )
    if settings.workers.staff_document_expiry_alerts:
        scheduler.register(
            ScheduledJob(
                name="notify_expiring_staff_documents",
                interval_seconds=settings.workers.staff_document_expiry_interval_seconds,
                handler=notify_expiring_staff_documents,
            )
        )
    if settings.workers.daily_fare_reminders:
        scheduler.register(
            ScheduledJob(
                name="remind_missing_daily_fares",
                interval_seconds=settings.workers.daily_fare_reminder_interval_seconds,
                handler=remind_missing_daily_fares,
            )
        )
    scheduler.register(
        ScheduledJob(
            name="reconcile_expired_payments",
            interval_seconds=settings.workers.payment_reconciliation_interval_seconds,
            handler=reconcile_expired_payments,
        )
    )

    async def reconcile_stale_intercom_sessions() -> None:
        async def _body() -> None:
            service = container.resolve(VideoApplicationService)
            # Audit finding B7 — now reconciles EVERY purpose, not intercom alone. The
            # registered job name and lock key are deliberately unchanged so a rolling deploy
            # cannot end up with an old and a new instance holding two different locks.
            reconciled = await service.reconcile_stale_sessions(
                stale_after_seconds=settings.workers.intercom_stale_session_timeout_seconds,
                video_stale_after_seconds=settings.workers.video_stale_session_timeout_seconds,
                uow=container.resolve(VideoUnitOfWork),
            )
            if reconciled:
                logger.info("video_sessions_reconciled", extra={"count": reconciled})

        await _with_lock(
            "reconcile_stale_intercom_sessions",
            int(settings.workers.intercom_reconciliation_interval_seconds),
            _body,
        )

    scheduler.register(
        ScheduledJob(
            name="reconcile_stale_intercom_sessions",
            interval_seconds=settings.workers.intercom_reconciliation_interval_seconds,
            handler=reconcile_stale_intercom_sessions,
        )
    )

    async def retry_av_attributes_discovery() -> None:
        """2026-09-17 — resends the `0x9003` camera/AV discovery request to online devices whose
        earlier request was never answered. `DeviceConnectivityProcessor` already retries on
        reconnect; this covers a device that stays connected. Claiming records each request time
        before anything is published, so an overlapping run finds nothing to claim."""

        async def _body() -> None:
            service = container.resolve(DeviceApplicationService)
            terminal_ids = await service.claim_due_av_attributes_discovery(
                uow=container.resolve(FleetDeviceUnitOfWork)
            )
            published = 0
            for terminal_id in terminal_ids:
                if await publish_av_attributes_query(container, terminal_id):
                    published += 1
            if terminal_ids:
                logger.info(
                    "av_attributes_discovery_retried",
                    extra={"claimed": len(terminal_ids), "published": published},
                )

        await _with_lock(
            "retry_av_attributes_discovery",
            int(settings.workers.av_attributes_discovery_retry_interval_seconds),
            _body,
        )

    scheduler.register(
        ScheduledJob(
            name="retry_av_attributes_discovery",
            interval_seconds=settings.workers.av_attributes_discovery_retry_interval_seconds,
            handler=retry_av_attributes_discovery,
        )
    )


def create_lifecycle(
    container: Container, settings: Settings
) -> tuple[WorkerLifecycle, WorkerHealthRegistry]:
    clock = container.resolve(Clock)
    scheduler = IntervalScheduler(clock)
    _register_scheduled_jobs(scheduler, container, settings)

    outbox_relay = OutboxRelayWorker(
        container, batch_size=settings.workers.outbox_relay_batch_size
    )
    scheduler_worker = SchedulerWorker(scheduler, clock)
    report_worker = ReportWorker(container)

    registry = WorkerHealthRegistry()
    registry.register(outbox_relay)
    registry.register(scheduler_worker)
    registry.register(report_worker)

    workers: list[tuple[Worker, float]] = [
        (outbox_relay, settings.workers.outbox_relay_interval_seconds),
        (scheduler_worker, settings.workers.scheduler_tick_interval_seconds),
        (report_worker, settings.workers.report_worker_interval_seconds),
    ]

    broker_consumer = container.try_resolve(BrokerConsumer)
    if broker_consumer is not None:
        notification_worker = NotificationWorker(
            clock=clock,
            consumer=broker_consumer,
            registry=container.resolve(EventProcessorRegistry),
        )
        registry.register(notification_worker)
        workers.append(
            (notification_worker, settings.workers.notification_worker_interval_seconds)
        )
    else:
        logger.info(
            "notification_worker_not_started",
            extra={"reason": "no BrokerConsumer bound (RAAD_BROKER__URL not configured)"},
        )

    telemetry_consumer = container.try_resolve(TelemetryBrokerConsumer)
    if telemetry_consumer is not None:
        telemetry_worker = TelemetryWorker(
            clock=clock,
            consumer=telemetry_consumer,
            registry=container.resolve(EventProcessorRegistry),
        )
        registry.register(telemetry_worker)
        workers.append(
            (telemetry_worker, settings.workers.telemetry_worker_interval_seconds)
        )
    else:
        logger.info(
            "telemetry_worker_not_started",
            extra={"reason": "no TelemetryBrokerConsumer bound (RAAD_BROKER__URL not configured)"},
        )

    lifecycle = WorkerLifecycle(workers)
    return lifecycle, registry


async def run_workers(
    settings: Settings, stop_event: asyncio.Event | None = None
) -> None:
    container = build_worker_container(settings)
    lifecycle, registry = create_lifecycle(container, settings)

    stop_event = stop_event or asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            # Windows' default ProactorEventLoop doesn't support add_signal_handler; the
            # process still stops via KeyboardInterrupt/termination, just without this
            # graceful in-loop signal path.
            pass

    await lifecycle.start_all()
    logger.info(
        "workers_started", extra={"workers": [h.name for h in registry.snapshot()]}
    )
    await stop_event.wait()
    await lifecycle.stop_all()
    logger.info("workers_stopped")


def main() -> None:
    settings = get_settings()
    settings.validate_on_startup()
    configure_logging(settings.observability)
    asyncio.run(run_workers(settings))


if __name__ == "__main__":
    main()
