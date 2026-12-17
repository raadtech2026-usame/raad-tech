"""Composition-root wiring (Backend LLD §9.2).

Binds the interfaces that have a concrete implementation *today*. Module-specific ports
(`PushSenderPort` -> `FcmPushSender`, `PaymentProviderPort` -> `EvcPlusPaymentAdapter`,
`DeviceCommandPort` -> `DeviceCommandClient`, `VideoSignalingPort` -> `VideoSignalingClient`)
still have no bound adapter and stay deliberately absent, so resolving them fails loudly
(`LookupError`) instead of silently resolving to a fake. `ScopeResolver`/`PermissionEvaluator`
(ADR-0004/0005) and `BrokerPort`/`BrokerConsumer`/`DeadLetterQueue`/`LockPort` (ADR-0008, Redis
Streams at MVP) are now bound for real, conditional on their own settings being configured.
"""

from __future__ import annotations

import os
from datetime import timedelta

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from raad.core.audit.writer import AuditWriter
from raad.core.config.settings import Settings
from raad.core.db.engine import build_engine, build_session_factory
from raad.core.db.unit_of_work import SqlAlchemyUnitOfWork, UnitOfWork
from raad.core.di.container import Container
from raad.core.di.billing_audit_adapter import AuditPlanHistoryAdapter
from raad.core.di.session_cap_adapter import SystemSettingSessionCapAdapter
from raad.core.events.outbox import OutboxWriter, SqlOutboxPublisher
from raad.core.events.ports import (
    BrokerConsumer,
    BrokerPort,
    OutboxPublisher,
    TelemetryBrokerConsumer,
)
from raad.core.events.processor import EventProcessorRegistry
from raad.core.events.redis_streams import (
    RedisDeadLetterQueue,
    RedisStreamsBrokerConsumer,
    RedisStreamsBrokerPort,
)
from raad.core.health.service import HealthCheckService
from raad.core.ids.generator import IdGenerator, UlidGenerator
from raad.core.observability.metrics import MetricsRegistry
from raad.core.policies import (
    OrganizationAccessPolicy,
    SubscriptionAccessPolicy,
    VideoAccessPolicy,
)
from raad.core.security.login_rate_limiter import LoginRateLimiter
from raad.core.security.password_hashing import PasswordHasher, Pbkdf2PasswordHasher
from raad.core.security.password_policy import PasswordPolicy
from raad.core.security.permissions import PermissionEvaluator
from raad.core.security.tokens import JwtTokenService, TokenService
from raad.core.tenancy.resolver import ScopeResolver
from raad.core.time.clock import Clock, SystemClock
from raad.core.workers.dlq import DeadLetterQueue
from raad.core.workers.idempotency import IdempotencyStore, InMemoryIdempotencyStore
from raad.core.workers.retry import ExponentialBackoffRetryPolicy, RetryPolicy
from raad.core.workers.scheduler import LockPort, RedisLockPort
from raad.modules.iam.application.ports import IamUnitOfWork, SessionCapPort
from raad.modules.iam.application.services import (
    AuthApplicationService,
    MeApplicationService,
    PermissionApplicationService,
    UserApplicationService,
)
from raad.modules.iam.infra.adapters import IamPermissionEvaluator
from raad.modules.iam.infra.repositories import SqlAlchemyIamUnitOfWork
from raad.modules.fleet_device.application.ports import FleetDeviceUnitOfWork
from raad.modules.fleet_device.application.services import (
    DeviceApplicationService,
    DeviceInventoryApplicationService,
    VehicleApplicationService,
)
from raad.modules.fleet_device.application.ports import CameraSignalStatePort
from raad.modules.fleet_device.events.subscribers import register_fleet_device_processors
from raad.modules.fleet_device.infra.adapters import RedisCameraSignalStatePort
from raad.modules.fleet_device.infra.repositories import (
    SqlAlchemyFleetDeviceUnitOfWork,
)
from raad.modules.organization.application.ports import (
    IamProvisioningPort,
    OrganizationUnitOfWork,
)
from raad.modules.organization.application.services import (
    OrganizationApplicationService,
    RegionApplicationService,
    ScopeAssignmentApplicationService,
)
from raad.modules.organization.infra.adapters import (
    IamUserProvisioningAdapter as OrganizationIamUserProvisioningAdapter,
    OrganizationScopeResolver,
)
from raad.modules.organization.infra.repositories import (
    SqlAlchemyOrganizationUnitOfWork,
)
from raad.modules.tracking.application.ports import (
    GeofenceStatePort,
    LatestPositionPort,
    TrackingUnitOfWork,
)
from raad.modules.tracking.application.services import (
    FleetOverviewApplicationService,
    TrackingApplicationService,
)
from raad.modules.tracking.events.subscribers import register_tracking_processors
from raad.modules.tracking.infra.adapters import (
    RedisGeofenceStatePort,
    RedisLatestPositionPort,
)
from raad.modules.tracking.infra.repositories import SqlAlchemyTrackingUnitOfWork
from raad.modules.transport_ops.application.ports import (
    StudentBillingPort,
    TransportOpsUnitOfWork,
    UserProvisioningPort,
    VehicleDirectoryPort,
)
from raad.modules.transport_ops.application.services import (
    DriverApplicationService,
    ParentApplicationService,
    RouteApplicationService,
    StudentApplicationService,
    StudentAssignmentApplicationService,
    StudentParentApplicationService,
    TripApplicationService,
)
from raad.modules.data_transfer.application.ports import DataTransferUnitOfWork
from raad.modules.data_transfer.application.services import (
    DataTransferApplicationService,
)
from raad.modules.data_transfer.infra.repositories import (
    SqlAlchemyDataTransferUnitOfWork,
)
from raad.modules.transport_ops.application.import_services import (
    ImportApplicationService,
)
from raad.modules.transport_ops.application.incident_services import IncidentApplicationService
from raad.modules.transport_ops.application.roster_change_services import (
    DriverRosterChangeApplicationService,
)
from raad.modules.transport_ops.application.operations_services import (
    DailyOperationsApplicationService,
)
from raad.modules.transport_ops.application.staff_services import (
    TransportStaffApplicationService,
)
from raad.modules.transport_ops.infra.adapters import IamUserProvisioningAdapter
from raad.modules.transport_ops.infra.repositories import (
    SqlAlchemyTransportOpsUnitOfWork,
)
from raad.modules.billing.application.ports import BillingUnitOfWork, PaymentProviderPort
from raad.modules.billing.application.services import BillingApplicationService
from raad.modules.school_erp.application.payment_notices import PaymentNoticeApplicationService
from raad.modules.school_erp.application.ports import (
    SchoolErpUnitOfWork,
    StudentTransportContextPort,
)
from raad.modules.school_erp.application.services import (
    ParentFinanceApplicationService,
    SchoolErpApplicationService,
)
from raad.modules.school_erp.infra.repositories import SqlAlchemySchoolErpUnitOfWork
from raad.modules.platform_finance.application.ports import (
    PlatformFinanceUnitOfWork,
    SubscriptionRevenuePort,
)
from raad.modules.platform_finance.application.services import (
    PlatformFinanceApplicationService,
)
from raad.modules.platform_finance.infra.repositories import (
    SqlAlchemyPlatformFinanceUnitOfWork,
)
from raad.core.di.report_definitions import register_report_definitions
from raad.modules.reporting.application.catalog import ReportCatalog
from raad.modules.reporting.application.export_service import ReportExportService
from raad.modules.reporting.infra.renderers import (
    ExcelReportRenderer,
    PdfReportRenderer,
)
from raad.core.di.transport_staff_adapters import (
    FleetVehicleDirectoryAdapter,
    FleetVehicleSummaryAdapter,
)
from raad.modules.transport_ops.application.ports import VehicleSummaryPort
from raad.modules.transport_ops.application.self_service import SelfServiceApplicationService
from raad.core.di.safety_adapters import BrokerDeviceCommandAdapter, TransportOpsActiveTripAdapter
from raad.modules.tracking.application.safety_services import SafetyAlertApplicationService
from raad.core.di.erp_adapters import (
    TransportOpsParentPhoneAdapter,
    BillingOnboardingAdapter,
    BillingSubscriptionRevenueAdapter,
    TransportOpsStudentBillingAdapter,
    TransportOpsStudentContextAdapter,
)
from raad.modules.organization.application.ports import BillingProvisioningPort
from raad.modules.billing.infra.adapters import StripePaymentAdapter
from raad.modules.billing.infra.repositories import SqlAlchemyBillingUnitOfWork
from raad.modules.notifications.application.ports import (
    NotificationsUnitOfWork,
    PushNotificationSenderPort,
)
from raad.modules.notifications.infra.adapters import (
    FirebaseFcmPushSender,
    NoopPushNotificationSender,
)
from raad.modules.notifications.application.services import NotificationApplicationService
from raad.modules.notifications.events.subscribers import register_notification_processors
from raad.modules.notifications.infra.repositories import (
    SqlAlchemyNotificationsUnitOfWork,
)
from raad.modules.reporting.application.ports import ReportingUnitOfWork
from raad.modules.reporting.application.services import ReportingApplicationService
from raad.modules.reporting.infra.repositories import SqlAlchemyReportingUnitOfWork
from raad.modules.video.application.ports import (
    RecordingSearchResultPort,
    VideoProviderPort,
    VideoUnitOfWork,
)
from raad.modules.video.application.services import VideoApplicationService
from raad.modules.video.events.subscribers import register_video_processors
from raad.modules.video.infra.adapters import Jt1078RelayAdapter
from raad.modules.video.infra.recording_search import RedisRecordingSearchResultPort
from raad.modules.video.infra.jt1078_relay_client import Jt1078RelayRpcClient
from raad.modules.video.infra.repositories import SqlAlchemyVideoUnitOfWork
from raad.modules.platform_audit.application.ports import PlatformAuditUnitOfWork
from raad.modules.platform_audit.application.services import (
    PlatformAuditApplicationService,
    PlatformStatsApplicationService,
)
from raad.modules.platform_audit.infra.repositories import (
    SqlAlchemyPlatformAuditUnitOfWork,
)


def build_container(settings: Settings) -> Container:
    container = Container()
    # Priority 1 Item 5 (PROJECT_STATUS.md, health checks): pre-declared here (rather than only
    # inside their own `if settings.redis.url:`/`if settings.broker.url:` blocks below) so
    # `HealthCheckService`'s construction at the very end of this function can reference them
    # regardless of which combination of dependencies is actually configured.
    latest_position_redis_client: Redis | None = None
    broker_redis_client: Redis | None = None
    container.bind_singleton(Settings, settings)
    # Priority 1 Item 5 (PROJECT_STATUS.md, "minimum monitoring") — always bound, no
    # dependencies of its own; RequestLoggingMiddleware increments it on every request,
    # `/metrics` (interfaces/http/health.py) renders it.
    container.bind_singleton(MetricsRegistry, MetricsRegistry())
    container.bind_singleton(Clock, SystemClock())
    container.bind_singleton(PasswordHasher, Pbkdf2PasswordHasher())
    container.bind_singleton(
        PasswordPolicy, PasswordPolicy(settings.auth.password_policy)
    )
    container.bind_singleton(IdGenerator, UlidGenerator())
    # Phase 14: stateless, pure decision objects - no constructor dependencies, same
    # unconditional-singleton treatment as any other side-effect-free core service.
    container.bind_singleton(SubscriptionAccessPolicy, SubscriptionAccessPolicy())
    # ADR-0039 — tenant-wide SaaS access gate, resolved by
    # `interfaces/http/subscription_guard.enforce_organization_subscription` on every
    # /api/v1 request. Pure and stateless, so a singleton like every other policy here.
    container.bind_singleton(OrganizationAccessPolicy, OrganizationAccessPolicy())
    container.bind_singleton(VideoAccessPolicy, VideoAccessPolicy())
    container.bind_singleton(OutboxWriter, OutboxWriter())
    # AuditWriter (ADR-0007) - stateless, same unconditional-singleton treatment as
    # OutboxWriter above; threaded through every SqlAlchemy<Module>UnitOfWork factory below.
    container.bind_singleton(AuditWriter, AuditWriter())
    container.bind_singleton(EventProcessorRegistry, EventProcessorRegistry())
    container.bind_singleton(
        RetryPolicy,
        ExponentialBackoffRetryPolicy(
            max_attempts=settings.workers.retry_max_attempts,
            base_delay_seconds=settings.workers.retry_base_delay_seconds,
            max_delay_seconds=settings.workers.retry_max_delay_seconds,
        ),
    )
    # Process-local only (`core/workers/idempotency.py`) — replace with a Redis/DB-backed
    # store before running more than one worker process.
    container.bind_singleton(IdempotencyStore, InMemoryIdempotencyStore())

    # UserApplicationService needs no TokenService, so it's always constructible (unlike
    # AuthApplicationService, below, which is bound only alongside TokenService).
    container.bind_singleton(
        UserApplicationService,
        UserApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
            password_hasher=container.resolve(PasswordHasher),
            password_policy=container.resolve(PasswordPolicy),
        ),
    )
    # PermissionApplicationService needs no TokenService either — always constructible, same
    # reasoning as UserApplicationService above.
    container.bind_singleton(
        PermissionApplicationService,
        PermissionApplicationService(clock=container.resolve(Clock)),
    )

    # OrganizationApplicationService now additionally needs `IamProvisioningPort` (ADR-0017) —
    # bound further below, inside the `if settings.db.url:` block, since the concrete adapter
    # needs a DB-backed `IamUnitOfWork` factory (same reasoning ParentApplicationService/
    # DriverApplicationService's own binding already documents). RegionApplicationService is
    # unaffected and stays bound unconditionally here.
    container.bind_singleton(
        RegionApplicationService,
        RegionApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
        ),
    )
    # ScopeAssignmentApplicationService needs no id_generator either — composite-key grant
    # data, same reasoning as PermissionApplicationService above.
    container.bind_singleton(
        ScopeAssignmentApplicationService,
        ScopeAssignmentApplicationService(clock=container.resolve(Clock)),
    )
    container.bind_singleton(
        VehicleApplicationService,
        VehicleApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
        ),
    )
    container.bind_singleton(
        DeviceApplicationService,
        DeviceApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
            av_attributes_discovery_retry_after=timedelta(
                seconds=settings.workers.av_attributes_discovery_retry_after_seconds
            ),
            # ADR-0046 §1: resolved lazily - the Redis-backed store is bound further down, in
            # the `settings.redis.url` block. Unbound, every camera reads `unknown`.
            camera_signal_states=lambda: container.try_resolve(CameraSignalStatePort),
        ),
    )
    container.bind_singleton(
        DeviceInventoryApplicationService,
        DeviceInventoryApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
        ),
    )

    # StudentApplicationService/ParentApplicationService need no TokenService either — always
    # constructible, same reasoning as OrganizationApplicationService above.
    container.bind_singleton(
        StudentApplicationService,
        StudentApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
        ),
    )
    container.bind_singleton(
        ImportApplicationService,
        ImportApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
        ),
    )
    container.bind_singleton(
        DataTransferApplicationService,
        DataTransferApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
            import_service=container.resolve(ImportApplicationService),
        ),
    )
    # ParentApplicationService/DriverApplicationService now additionally need
    # `UserProvisioningPort` (ADR-0003, accepted) — bound further below, inside the
    # `if settings.db.url:` block, since the concrete adapter needs a DB-backed
    # `IamUnitOfWork` factory. Both bindings therefore moved there too; see that block for the
    # actual `container.bind_singleton(ParentApplicationService, ...)`/`DriverApplicationService`
    # calls.
    # StudentParentApplicationService needs no id_generator (StudentParent has no surrogate id
    # to mint, `application/services.py`'s Phase 10.7 docstring) or TokenService — always
    # constructible, same reasoning as the two services above.
    container.bind_singleton(
        StudentParentApplicationService,
        StudentParentApplicationService(clock=container.resolve(Clock)),
    )
    # RouteApplicationService is bound alongside VehicleSummaryPort in the DB block below.
    # TripApplicationService needs no TokenService either — always constructible, same
    # reasoning as the services above.
    container.bind_singleton(
        TripApplicationService,
        TripApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
        ),
    )
    # StudentAssignmentApplicationService needs no TokenService either — always constructible,
    # same reasoning as the services above.
    container.bind_singleton(
        StudentAssignmentApplicationService,
        StudentAssignmentApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
        ),
    )

    # ADR-0022: `PaymentProviderPort` -> `StripePaymentAdapter`, conditionally bound behind a
    # real settings check — the exact `if settings.<x>.url:` conditional-binding shape
    # `LatestPositionPort`/`BrokerPort` above already establish, not a new DI idiom. Unbound
    # (stays a `LookupError` on a direct `resolve`, `None` from `try_resolve`) whenever the
    # provider isn't `"stripe"` or its secret key is missing — EVC Plus/Zaad's own stub adapters
    # are deliberately never bound here (`infra/adapters.py`'s own docstring: no real merchant
    # account/API docs exist to build a verified integration against).
    if settings.payment.provider == "stripe" and settings.payment.provider_credentials.get(
        "secret_key"
    ):
        container.bind_singleton(
            PaymentProviderPort,
            StripePaymentAdapter(
                http_client=httpx.AsyncClient(timeout=30.0),
                secret_key=settings.payment.provider_credentials["secret_key"],
                webhook_secret=settings.payment.provider_credentials.get("webhook_secret", ""),
            ),
        )

    # BillingApplicationService is always constructible too — `payment_provider` is optional
    # by design (see that class's own module docstring: only `initiate_payment`'s actual charge
    # step needs it). `try_resolve` mirrors `LatestPositionPort`'s pattern above but, unlike
    # Tracking, a `None` result here does not block binding the service — it is passed straight
    # through to the optional constructor arg.
    # `plan_history` is unconditionally bound (unlike `payment_provider`, which depends on
    # optional provider credentials) — `AuditPlanHistoryAdapter` has no external dependency of
    # its own to be missing, it only reads this same database's `audit_entries` table, so there
    # is no configuration state in which it cannot be constructed.
    container.bind_singleton(
        BillingApplicationService,
        BillingApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
            payment_provider=container.try_resolve(PaymentProviderPort),
            plan_history=AuditPlanHistoryAdapter(container),
        ),
    )

    # ADR-0040: the two ERP finance services. Both take an optional cross-module port whose
    # concrete adapter lives in `core/di/erp_adapters.py` — bound unconditionally because both
    # adapters resolve their target lazily, per call, so neither forces an import-time
    # dependency between the modules they bridge. `SchoolErpApplicationService` degrades to
    # "no transport attribution" and `PlatformFinanceApplicationService` to "0.00 subscription
    # revenue" if a target is ever unavailable, rather than failing the whole request.
    container.bind_singleton(
        StudentTransportContextPort, TransportOpsStudentContextAdapter(container)
    )
    container.bind_singleton(
        SubscriptionRevenuePort, BillingSubscriptionRevenueAdapter(container)
    )
    # ADR-0040 §5 — plan selection during organization onboarding.
    container.bind_singleton(BillingProvisioningPort, BillingOnboardingAdapter(container))

    # ADR-0040 §6 — the report catalogue. Registered here, at the composition root, because it
    # is the one place allowed to know about several modules at once: each builder reads through
    # the owning module's application service, so `reporting` itself never imports their domains.
    _report_catalog = ReportCatalog()
    register_report_definitions(_report_catalog, container)
    container.bind_singleton(ReportCatalog, _report_catalog)
    # The composition root is the one place allowed to know both the application abstraction and
    # its concrete infrastructure — which is exactly why the API layer resolves the *service*
    # rather than importing a renderer (architecture gate rule 5).
    container.bind_singleton(
        ReportExportService,
        ReportExportService(
            catalog=_report_catalog,
            renderers={"pdf": PdfReportRenderer(), "xlsx": ExcelReportRenderer()},
        ),
    )
    container.bind_singleton(
        SchoolErpApplicationService,
        SchoolErpApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
            transport_context=container.try_resolve(StudentTransportContextPort),
        ),
    )
    container.bind_singleton(
        PlatformFinanceApplicationService,
        PlatformFinanceApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
            subscription_revenue=container.try_resolve(SubscriptionRevenuePort),
        ),
    )

    # NotificationApplicationService needs no TokenService either — always constructible, same
    # reasoning as the services above.
    container.bind_singleton(
        NotificationApplicationService,
        NotificationApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
        ),
    )

    firebase_credentials_present = bool(
        settings.firebase.credentials_path
        or settings.firebase.credentials_json
        or settings.firebase.credentials_base64
        or os.getenv("RAAD_FIREBASE__CREDENTIALS_BASE64")
        or os.getenv("RAAD_FIREBASE__CREDENTIALS_JSON")
        or os.getenv("FIREBASE_CREDENTIALS_BASE64")
        or os.getenv("FIREBASE_CREDENTIALS_JSON")
        or os.getenv("FIREBASE_CREDENTIALS_PATH")
        or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    )
    if settings.firebase.enabled or firebase_credentials_present:
        push_sender: PushNotificationSenderPort = FirebaseFcmPushSender(
            credentials_path=settings.firebase.credentials_path
            or os.getenv("FIREBASE_CREDENTIALS_PATH")
            or os.getenv("GOOGLE_APPLICATION_CREDENTIALS"),
            credentials_json=settings.firebase.credentials_json
            or os.getenv("RAAD_FIREBASE__CREDENTIALS_JSON")
            or os.getenv("FIREBASE_CREDENTIALS_JSON"),
            credentials_base64=settings.firebase.credentials_base64
            or os.getenv("RAAD_FIREBASE__CREDENTIALS_BASE64")
            or os.getenv("FIREBASE_CREDENTIALS_BASE64"),
            project_id=settings.firebase.project_id
            or os.getenv("RAAD_FIREBASE__PROJECT_ID")
            or os.getenv("FIREBASE_PROJECT_ID"),
        )
    else:
        push_sender = NoopPushNotificationSender()
    container.bind_singleton(PushNotificationSenderPort, push_sender)

    # ReportingApplicationService needs no TokenService either — always constructible, same
    # reasoning as the services above.
    container.bind_singleton(
        ReportingApplicationService,
        ReportingApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
        ),
    )

    # VideoApplicationService's own bind_singleton call is deliberately *not* here — it needs
    # `container.try_resolve(VideoProviderPort)` to see whatever the broker block below
    # conditionally binds, so it's positioned immediately after that block instead (same
    # dependency-ordering reasoning `PlatformStatsApplicationService`'s own comment gives for its
    # own late position, further down this file).

    # PlatformAuditApplicationService needs no id_generator (AuditEntry is never created
    # through this module; SystemSetting is keyed by its own `key`, not a minted id) or
    # TokenService — always constructible, same reasoning as the services above.
    container.bind_singleton(
        PlatformAuditApplicationService,
        PlatformAuditApplicationService(clock=container.resolve(Clock)),
    )

    # SessionCapPort (ADR-0019): bound unconditionally — unlike TokenService/RedisLatestPosition
    # Port below, this needs no external dependency beyond Postgres (already required), and
    # `AuthApplicationService`'s own construction (below) requires it with no default. The
    # adapter resolves `PlatformAuditApplicationService`/`PlatformAuditUnitOfWork` lazily, per
    # call, so binding it here (before `PlatformAuditUnitOfWork` itself is bound, further down)
    # is safe — nothing calls `get_max_sessions()` until an actual login/refresh request.
    container.bind_singleton(SessionCapPort, SystemSettingSessionCapAdapter(container))

    # LatestPositionPort (Database Design §7.1: latest position is Redis-backed, not read from
    # the PostgreSQL history table) — RedisLatestPositionPort (Backend Stabilization phase)
    # needs a reachable `RAAD_REDIS__URL`; left unbound without one, same "fail loudly, don't
    # fake it" policy as `db.url`/`jwt_secret_key` below. `decode_responses=True` since the
    # adapter reads the key's value as a JSON *string* (`redis.asyncio.Redis.get` would
    # otherwise return `bytes`).
    if settings.redis.url:
        # Priority 1 Item 4 (PROJECT_STATUS.md, Redis production hardening): explicit
        # connection-level timeouts/health-check, previously absent entirely — see
        # `RedisConnectionSettings`'s own docstring (`core/config/settings.py`).
        latest_position_redis_client = Redis.from_url(
            settings.redis.url,
            decode_responses=True,
            socket_connect_timeout=settings.redis.socket_connect_timeout_seconds,
            socket_timeout=settings.redis.socket_timeout_seconds,
            health_check_interval=settings.redis.health_check_interval_seconds,
        )
        container.bind_singleton(
            LatestPositionPort,
            RedisLatestPositionPort(
                latest_position_redis_client,
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
            ),
        )
        # GeofenceStatePort (post-F7 roadmap item A5; ADR-0014) - reuses the same Redis client
        # as LatestPositionPort above rather than opening a second connection, the same
        # "reuse, don't duplicate" convention the device-gateway's own Redis wiring follows.
        container.bind_singleton(
            GeofenceStatePort, RedisGeofenceStatePort(latest_position_redis_client)
        )
        # RecordingSearchResultPort (ADR-0044 §2) - the MDVR's own recording index, cached for
        # minutes, never persisted: storing it in PostgreSQL would make the VPS a second,
        # immediately-stale copy of the device's archive, which is precisely what that ADR
        # exists to prevent. Same "reuse, don't duplicate" client as the two ports above.
        container.bind_singleton(
            RecordingSearchResultPort,
            RedisRecordingSearchResultPort(latest_position_redis_client),
        )
        # CameraSignalStatePort (ADR-0046 §1) - the terminal's own per-channel video-signal
        # report, the same volatile device-reported kind of state as the recording index above,
        # kept the same way: Redis with a TTL, never a table.
        container.bind_singleton(
            CameraSignalStatePort,
            RedisCameraSignalStatePort(latest_position_redis_client),
        )
        # LoginRateLimiter (Priority 1 Item 3, PROJECT_STATUS.md) - same "reuse, don't
        # duplicate" reasoning as GeofenceStatePort immediately above. Left unbound without a
        # reachable RAAD_REDIS__URL, same policy as everything else in this `if` block -
        # RateLimitMiddleware (interfaces/http/middleware.py) treats that as "not enforced,"
        # logged once, never as a reason to refuse login itself.
        container.bind_singleton(
            LoginRateLimiter,
            LoginRateLimiter(latest_position_redis_client, settings=settings.auth.rate_limit),
        )

    # TrackingApplicationService is always constructible — `latest_position_port` is optional
    # at the service level (Backend Stabilization phase, see that class's own module
    # docstring), identical to `BillingApplicationService.payment_provider`/
    # `VideoApplicationService.video_provider`'s already-established pattern. Only
    # `get_current_vehicle_position` needs the port and fails loudly without one; every other
    # method (including `prune_position_history`, the retention scheduled job's own entry
    # point) needs no Redis at all and must stay reachable regardless.
    container.bind_singleton(
        TrackingApplicationService,
        TrackingApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
            latest_position_port=container.try_resolve(LatestPositionPort),
        ),
    )

    # Event broker (ADR-0008: Redis Streams at MVP) - BrokerPort/BrokerConsumer/LockPort/
    # DeadLetterQueue all stay unbound without a reachable RAAD_BROKER__URL, the same "fail
    # loudly, don't fake it" policy every other pending-infra port in this file follows. A
    # separate Redis client from `latest_position_redis_client` above - `broker.url` is an
    # independently configurable setting (ADR-0008's own reasoning), even though an MVP
    # deployment will typically point both at the same instance.
    if settings.broker.url:
        # Priority 1 Item 4: same connection-level hardening as latest_position_redis_client
        # above, independently configurable via `settings.broker.*` (this client's own
        # RedisConnectionSettings fields, not shared with `settings.redis.*`).
        broker_redis_client = Redis.from_url(
            settings.broker.url,
            decode_responses=True,
            socket_connect_timeout=settings.broker.socket_connect_timeout_seconds,
            socket_timeout=settings.broker.socket_timeout_seconds,
            health_check_interval=settings.broker.health_check_interval_seconds,
        )
        broker_port = RedisStreamsBrokerPort(
            broker_redis_client, max_length=settings.broker.stream_max_length
        )
        container.bind_singleton(BrokerPort, broker_port)
        container.bind_singleton(LockPort, RedisLockPort(broker_redis_client))
        dead_letter_queue = RedisDeadLetterQueue(broker_redis_client)
        container.bind_singleton(DeadLetterQueue, dead_letter_queue)
        container.bind_singleton(
            BrokerConsumer,
            RedisStreamsBrokerConsumer(
                broker_redis_client,
                group_name="notification-worker",
                retry_policy=container.resolve(RetryPolicy),
                dead_letter_queue=dead_letter_queue,
                batch_size=settings.workers.notification_worker_batch_size,
            ),
        )
        container.bind_singleton(
            TelemetryBrokerConsumer,
            RedisStreamsBrokerConsumer(
                broker_redis_client,
                stream_name=settings.broker.telemetry_stream_name,
                group_name="telemetry-worker",
                retry_policy=container.resolve(RetryPolicy),
                dead_letter_queue=dead_letter_queue,
                batch_size=settings.workers.telemetry_worker_batch_size,
            ),
        )

        # EventProcessorRegistry (already bound as an empty singleton above) gets the
        # Notification Worker's four D1 processors registered - see
        # `modules/notifications/events/subscribers.py`'s own module docstring.
        register_notification_processors(
            container.resolve(EventProcessorRegistry), container
        )

        # Same registry, roadmap track B2's consumer half (ADR-0009): persists
        # `DevicePositionReported` events published by the device-plane service - see
        # `modules/tracking/events/subscribers.py`'s own module docstring for the wire-envelope
        # contract and for why the producer side isn't wired yet either.
        register_tracking_processors(container.resolve(EventProcessorRegistry), container)

        # Same registry, post-F7 production readiness roadmap item A3: persists
        # `DeviceOnline`/`DeviceOffline` (published by the device-plane service since ADR-0010,
        # never consumed anywhere on this backend before now) onto `devices.last_seen_at` - see
        # `modules/fleet_device/events/subscribers.py`'s own module docstring.
        register_fleet_device_processors(container.resolve(EventProcessorRegistry), container)

        # Same registry, ADR-0026 §7: reconciles `VideoSession.status` with the JT1078 relay's
        # own observed reality (`VideoSessionActivated`/`Ended`/`Failed`, published by
        # `services/jt1078` since the JT1078 backend-integration phase, never consumed anywhere
        # on this backend before now) - see `modules/video/events/subscribers.py`'s own module
        # docstring. Each processor resolves `VideoApplicationService` lazily inside `process()`,
        # so registering here (before that service is bound, a few lines below) is safe - the
        # same ordering `DeviceConnectivityProcessor`/`DeviceAuthCodeProcessor` above already
        # rely on.
        register_video_processors(container.resolve(EventProcessorRegistry), container)

        # JT1078 backend-integration phase: `VideoProviderPort` -> `Jt1078RelayAdapter`, real and
        # native (not a hardware/vendor-API stub) - reuses this exact `broker_redis_client`/
        # `broker_port` for both the session-creation RPC to `services/jt1078` and the
        # device-start signal to `device-gateway` (`infra/adapters.py`'s own module docstring has
        # the full request-flow reasoning). Gated additionally on `device_plane.
        # jt1078_signaling_url` (the relay's own public-facing viewer base URL, e.g.
        # `ws://jt1078-relay:7911`) - without a real value there, the adapter could still call the
        # relay, but every returned `stream_url` would be malformed, so both must be configured
        # together or neither binds, matching `PaymentProviderPort`'s own "fail loudly, don't
        # half-configure" posture.
        if settings.device_plane.jt1078_signaling_url:
            container.bind_singleton(
                VideoProviderPort,
                Jt1078RelayAdapter(
                    rpc_client=Jt1078RelayRpcClient(broker_redis_client),
                    broker=broker_port,
                    viewer_base_url=settings.device_plane.jt1078_signaling_url,
                ),
            )

    # VideoApplicationService — `video_provider` is optional by design (see that class's own
    # module docstring), identical to `BillingApplicationService.payment_provider`'s posture.
    # Positioned here (after the broker block above) specifically so `container.try_resolve(
    # VideoProviderPort)` sees whatever that block just conditionally bound - see the comment
    # left in this function's own earlier video section for why the binding isn't there instead.
    container.bind_singleton(
        VideoApplicationService,
        VideoApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
            video_provider=container.try_resolve(VideoProviderPort),
            # ADR-0044 §2: bound only when Redis is configured (the `if settings.redis.url:`
            # block above). Without it, recording search fails loudly at call time rather than
            # answering with an empty list the device never reported.
            recording_search_results=container.try_resolve(RecordingSearchResultPort),
        ),
    )

    # ADR-0055/0057 — safety alerts. After the broker block, like VideoApplicationService, so
    # `try_resolve(BrokerPort)` sees the broker; without one, an SOS acknowledgement is recorded
    # as "not confirmed on the device" instead of failing.
    broker_for_commands = container.try_resolve(BrokerPort)
    container.bind_singleton(
        SafetyAlertApplicationService,
        SafetyAlertApplicationService(
            clock=container.resolve(Clock),
            id_generator=container.resolve(IdGenerator),
            active_trips=TransportOpsActiveTripAdapter(container),
            device_commands=BrokerDeviceCommandAdapter(broker_for_commands) if broker_for_commands else None,
        ),
    )

    # TokenService needs a non-empty signing secret. In `dev`/`staging` without one configured
    # (e.g. no .env populated yet) it is left unbound — same "fail loudly, don't fake it"
    # policy as the ports above — rather than signing tokens with an empty key.
    if settings.auth.jwt_secret_key:
        container.bind_singleton(
            TokenService,
            JwtTokenService(
                secret_key=settings.auth.jwt_secret_key,
                algorithm=settings.auth.jwt_algorithm,
                access_token_ttl_seconds=settings.auth.access_token_ttl_seconds,
                refresh_token_ttl_seconds=settings.auth.refresh_token_ttl_seconds,
                clock=container.resolve(Clock),
            ),
        )
        container.bind_singleton(
            AuthApplicationService,
            AuthApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                token_service=container.resolve(TokenService),
                password_hasher=container.resolve(PasswordHasher),
                session_cap_port=container.resolve(SessionCapPort),
                lockout_settings=settings.auth.lockout,
            ),
        )

    # Engine/session factory/UnitOfWork need a configured DB URL. Left unbound without one
    # (dev/CI with no PostgreSQL reachable yet) — same policy as TokenService above — rather
    # than constructing an AsyncEngine against an empty connection string.
    if settings.db.url:
        engine: AsyncEngine = build_engine(settings.db)
        session_factory: async_sessionmaker[AsyncSession] = build_session_factory(
            engine
        )
        container.bind_singleton(AsyncEngine, engine)
        container.bind_singleton(async_sessionmaker, session_factory)
        container.bind_factory(
            UnitOfWork,
            lambda: SqlAlchemyUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            IamUnitOfWork,
            lambda: SqlAlchemyIamUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        # PermissionEvaluator (Database Design §4.4's RBAC permission matrix) needs a fresh
        # IamUnitOfWork per `has_permission` call, not a shared one — `container.resolve`
        # (not a captured variable) re-invokes the `IamUnitOfWork` factory above every time,
        # exactly like every other per-request UnitOfWork resolution in this codebase.
        container.bind_singleton(
            PermissionEvaluator,
            IamPermissionEvaluator(lambda: container.resolve(IamUnitOfWork)),
        )
        container.bind_factory(
            OrganizationUnitOfWork,
            lambda: SqlAlchemyOrganizationUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        # ScopeResolver (Phase 2 §17.4's effective_org_scope) needs a fresh
        # OrganizationUnitOfWork per call, same reasoning as PermissionEvaluator above.
        container.bind_singleton(
            ScopeResolver,
            OrganizationScopeResolver(
                lambda: container.resolve(OrganizationUnitOfWork)
            ),
        )
        # IamProvisioningPort (ADR-0017) — a fresh IamUnitOfWork per call, same uow_factory
        # shape as PermissionEvaluator/ScopeResolver/transport_ops's identical port above.
        container.bind_singleton(
            IamProvisioningPort,
            OrganizationIamUserProvisioningAdapter(
                user_service=container.resolve(UserApplicationService),
                uow_factory=lambda: container.resolve(IamUnitOfWork),
            ),
        )
        # OrganizationApplicationService depends on IamProvisioningPort (just bound above),
        # so — unlike RegionApplicationService — it's bound here, inside the DB-configured
        # block, rather than unconditionally near the top of this function.
        container.bind_singleton(
            OrganizationApplicationService,
            OrganizationApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                iam_provisioning=container.resolve(IamProvisioningPort),
                billing_provisioning=container.try_resolve(BillingProvisioningPort),
            ),
        )
        container.bind_factory(
            FleetDeviceUnitOfWork,
            lambda: SqlAlchemyFleetDeviceUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            TrackingUnitOfWork,
            lambda: SqlAlchemyTrackingUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            TransportOpsUnitOfWork,
            lambda: SqlAlchemyTransportOpsUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        # UserProvisioningPort (ADR-0003, accepted) — a fresh IamUnitOfWork per call, same
        # `uow_factory` shape as PermissionEvaluator/ScopeResolver above.
        container.bind_singleton(
            UserProvisioningPort,
            IamUserProvisioningAdapter(
                user_service=container.resolve(UserApplicationService),
                uow_factory=lambda: container.resolve(IamUnitOfWork),
            ),
        )
        container.bind_singleton(
            StudentBillingPort,
            TransportOpsStudentBillingAdapter(container),
        )
        # ParentApplicationService/DriverApplicationService now depend on
        # UserProvisioningPort (just bound above), so — unlike every sibling
        # transport_ops service — both are bound here, inside the DB-configured block, rather
        # than unconditionally near the top of this function.
        container.bind_singleton(
            ParentApplicationService,
            ParentApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                user_provisioning=container.resolve(UserProvisioningPort),
                student_billing=container.resolve(StudentBillingPort),
            ),
        )
        container.bind_singleton(VehicleSummaryPort, FleetVehicleSummaryAdapter(container))
        container.bind_singleton(
            RouteApplicationService,
            RouteApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                vehicles=container.resolve(VehicleSummaryPort),
            ),
        )
        container.bind_singleton(
            DriverApplicationService,
            DriverApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                user_provisioning=container.resolve(UserProvisioningPort),
                vehicles=container.resolve(VehicleSummaryPort),
            ),
        )
        container.bind_singleton(
            ImportApplicationService,
            ImportApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                user_provisioning=container.resolve(UserProvisioningPort),
                student_billing=container.resolve(StudentBillingPort),
            ),
        )
        container.bind_singleton(
            DataTransferApplicationService,
            DataTransferApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                import_service=container.resolve(ImportApplicationService),
            ),
        )
        # ADR-0049/0050/0051 — also needs UserProvisioningPort (driver access), and asks
        # fleet_device which organization owns a bus through the composition-root adapter.
        container.bind_singleton(VehicleDirectoryPort, FleetVehicleDirectoryAdapter(container))
        container.bind_singleton(
            TransportStaffApplicationService,
            TransportStaffApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                user_provisioning=container.resolve(UserProvisioningPort),
                vehicle_directory=container.resolve(VehicleDirectoryPort),
            ),
        )
        # ADR-0056 — the incident log.
        container.bind_singleton(
            IncidentApplicationService,
            IncidentApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                vehicle_directory=container.resolve(VehicleDirectoryPort),
            ),
        )
        # ADR-0052/0053/0054 — timetable, cover and the daily board.
        container.bind_singleton(
            DailyOperationsApplicationService,
            DailyOperationsApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                vehicle_directory=container.resolve(VehicleDirectoryPort),
            ),
        )
        # ADR-0061 — mobile self-service for parents and drivers (VehicleSummaryPort bound above).
        container.bind_singleton(
            SelfServiceApplicationService,
            SelfServiceApplicationService(
                clock=container.resolve(Clock),
                vehicles=container.resolve(VehicleSummaryPort),
                operations=container.resolve(DailyOperationsApplicationService),
                incidents=container.resolve(IncidentApplicationService),
                user_provisioning=container.resolve(UserProvisioningPort),
            ),
        )
        container.bind_singleton(
            DriverRosterChangeApplicationService,
            DriverRosterChangeApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                vehicles=container.resolve(VehicleSummaryPort),
                student_billing=container.resolve(StudentBillingPort),
            ),
        )
        container.bind_factory(
            BillingUnitOfWork,
            lambda: SqlAlchemyBillingUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            SchoolErpUnitOfWork,
            lambda: SqlAlchemySchoolErpUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            PlatformFinanceUnitOfWork,
            lambda: SqlAlchemyPlatformFinanceUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            NotificationsUnitOfWork,
            lambda: SqlAlchemyNotificationsUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            ReportingUnitOfWork,
            lambda: SqlAlchemyReportingUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            VideoUnitOfWork,
            lambda: SqlAlchemyVideoUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            DataTransferUnitOfWork,
            lambda: SqlAlchemyDataTransferUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )
        container.bind_factory(
            PlatformAuditUnitOfWork,
            lambda: SqlAlchemyPlatformAuditUnitOfWork(
                session_factory,
                container.resolve(OutboxWriter),
                container.resolve(AuditWriter),
            ),
        )

        # OutboxPublisher (the Outbox Relay's read/publish side) additionally needs a
        # BrokerPort — bound above (ADR-0008) only when `settings.broker.url` is configured;
        # stays unbound without one, the same "fail loudly, don't fake it" policy as every
        # other pending-infra port. `OutboxRelayWorker` already documents the resulting
        # previously-permanent no-op this makes conditional instead.
        broker = container.try_resolve(BrokerPort)
        if broker is not None:
            container.bind_singleton(
                OutboxPublisher, SqlOutboxPublisher(session_factory, broker)
            )

    # HealthCheckService (Priority 1 Item 5) — always bound, referencing whichever of
    # engine/latest_position_redis_client/broker_redis_client actually got constructed above
    # (each independently optional); `container.try_resolve(AsyncEngine)` rather than a local
    # variable since the DB engine, unlike the two Redis clients, is already bound to the
    # container by the `if settings.db.url:` block earlier in this function.
    container.bind_singleton(
        HealthCheckService,
        HealthCheckService(
            engine=container.try_resolve(AsyncEngine),
            redis_client=latest_position_redis_client,
            broker_client=broker_redis_client,
        ),
    )

    # PlatformStatsApplicationService (ADR-0020) — bound last, here rather than alongside
    # PlatformAuditApplicationService near the top of this function, because it depends on
    # OrganizationApplicationService/UserApplicationService/VehicleApplicationService/
    # DeviceApplicationService/BillingApplicationService (all bound only inside the
    # `if settings.db.url:` block above) *and* HealthCheckService (just bound, unconditionally,
    # directly above this). Re-checks `settings.db.url` rather than assuming those four are
    # present — without a configured database none of them exist in the container at all, and
    # `container.resolve(...)` would raise; the platform-stats route itself has no meaning
    # without a database regardless.
    if settings.db.url:
        container.bind_singleton(
            PlatformStatsApplicationService,
            PlatformStatsApplicationService(
                clock=container.resolve(Clock),
                organization_service=container.resolve(OrganizationApplicationService),
                user_service=container.resolve(UserApplicationService),
                vehicle_service=container.resolve(VehicleApplicationService),
                device_service=container.resolve(DeviceApplicationService),
                billing_service=container.resolve(BillingApplicationService),
                health_check_service=container.resolve(HealthCheckService),
            ),
        )

    # FleetOverviewApplicationService (ADR-0031) — bound here for the identical reason
    # PlatformStatsApplicationService immediately above is: depends on
    # VehicleApplicationService/DeviceApplicationService, both bound only inside this
    # `if settings.db.url:` block. `latest_position_port` is optional (`container.try_resolve`,
    # the same pattern `TrackingApplicationService`'s own binding above already uses) — without
    # a reachable Redis, every vehicle's `position` is simply `None`, never a 500.
    if settings.db.url:
        container.bind_singleton(
            FleetOverviewApplicationService,
            FleetOverviewApplicationService(
                vehicle_service=container.resolve(VehicleApplicationService),
                device_service=container.resolve(DeviceApplicationService),
                latest_position_port=container.try_resolve(LatestPositionPort),
            ),
        )

    # MeApplicationService (ADR-0023) — bound last, same reasoning as
    # PlatformStatsApplicationService immediately above: depends on
    # ParentApplicationService/DriverApplicationService/StudentParentApplicationService, all
    # bound only inside the `if settings.db.url:` block above (the first two require
    # UserProvisioningPort, itself DB-backed). Re-checks `settings.db.url` rather than assuming
    # they're present — the /me routes have no meaning without a database regardless.
    if settings.db.url:
        container.bind_singleton(
            MeApplicationService,
            MeApplicationService(
                parent_service=container.resolve(ParentApplicationService),
                driver_service=container.resolve(DriverApplicationService),
                student_parent_service=container.resolve(StudentParentApplicationService),
                # ADR-0060 (`GET /me/transport`).
                student_assignment_service=container.resolve(
                    StudentAssignmentApplicationService
                ),
                route_service=container.resolve(RouteApplicationService),
                trip_service=container.resolve(TripApplicationService),
                vehicle_service=container.resolve(VehicleApplicationService),
            ),
        )

    # ParentFinanceApplicationService (2026-09-10 explicit user directive) — bound last, same
    # reasoning as MeApplicationService immediately above: depends on
    # ParentApplicationService/StudentParentApplicationService, both bound only inside the
    # `if settings.db.url:` block above.
    if settings.db.url:
        container.bind_singleton(
            ParentFinanceApplicationService,
            ParentFinanceApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                parent_service=container.resolve(ParentApplicationService),
                student_parent_service=container.resolve(StudentParentApplicationService),
                # ADR-0042: `generate_parent_invoices` needs the same transport-context
                # resolution `SchoolErpApplicationService` already uses, for the identical
                # "capture vehicle/route on the invoice at issue time" reasoning (ADR-0040 §3).
                transport_context=container.try_resolve(StudentTransportContextPort),
                # ADR-0047: student- and vehicle-level finance name students across families.
                student_service=container.resolve(StudentApplicationService),
            ),
        )
        container.bind_singleton(
            PaymentNoticeApplicationService,
            PaymentNoticeApplicationService(
                clock=container.resolve(Clock),
                id_generator=container.resolve(IdGenerator),
                finance=container.resolve(ParentFinanceApplicationService),
                parent_phones=TransportOpsParentPhoneAdapter(
                    container.resolve(ParentApplicationService)
                ),
            ),
        )

    return container
