"""v1 router aggregation (Backend LLD §16.1).

One router per resource prefix, each owned by exactly one module, mounted under the
versioned base path `/api/v1`. `iam`'s `auth_router`/`users_router` have real endpoints as of
Phase 5.4; every other router remains empty (Phase 4.2 scope) — this file establishes correct
placement so real endpoints land under the right prefix as each module's layers are built out.

**OpenAPI-only Bearer security scheme.** `_bearer_scheme` below is `fastapi.security.HTTPBearer`
with `auto_error=False` — it exists *purely* so FastAPI's OpenAPI generator registers a
`securitySchemes` entry and Swagger UI renders the 🔒 Authorize button (previously entirely
absent: real JWT verification lives in `SecurityContextMiddleware`, a plain Starlette
`BaseHTTPMiddleware` outside FastAPI's dependency graph, which OpenAPI generation cannot see —
`get_principal`/`require_permission` in `interfaces/http/deps.py` only read the `Principal` that
middleware already attached to `request.state`, they never touch `fastapi.security` either).
`auto_error=False` means this dependency extracts the `Authorization` header if present and
returns quietly (never raises) if it's absent or malformed — it performs no signature/expiry
check and its return value is never consumed here, so it duplicates nothing: `Security
ContextMiddleware` remains the *only* place a token is actually verified, exactly as before.
Attached once, at this aggregating router, rather than to each of the ten modules' own router
files — the one cosmetic side effect is that `/auth/login`/`/auth/refresh` (genuinely public)
also get a padlock icon in Swagger, a documented, accepted trade-off against touching every
module's own router file for a purely OpenAPI-visibility change.
"""

from fastapi import APIRouter, Depends, Security
from fastapi.security import HTTPBearer

from raad.interfaces.http.subscription_guard import (
    enforce_organization_subscription,
)

from raad.modules.data_transfer.api.routers import data_transfer_admin_router
from raad.modules.billing.api.routers import billing_router
from raad.modules.fleet_device.api.routers import (
    device_inventory_router,
    devices_router,
    vehicles_router,
)
from raad.modules.iam.api.routers import (
    auth_router,
    me_router,
    roles_router,
    users_router,
)
from raad.modules.notifications.api.routers import notifications_router
from raad.modules.organization.api.routers import (
    organizations_router,
    regions_router,
    scope_assignments_router,
)
from raad.modules.platform_audit.api.routers import admin_router
from raad.modules.platform_audit.api.deps import (
    get_platform_audit_service,
    get_platform_audit_uow,
)
from raad.modules.platform_audit.application.ports import PlatformAuditUnitOfWork
from raad.modules.platform_audit.application.queries import GetSystemSettingQuery
from raad.modules.platform_audit.application.services import PlatformAuditApplicationService
from raad.modules.platform_finance.api.routers import platform_finance_router
from raad.modules.school_erp.api.routers import school_finance_router
from raad.modules.reporting.api.routers import reports_router
from raad.modules.tracking.api.routers import safety_alerts_router, tracking_router
from raad.modules.transport_ops.api.imports_router import imports_router
from raad.modules.transport_ops.api.me_routers import me_transport_router
from raad.modules.transport_ops.api.routers import (
    daily_operations_router,
    driver_roster_changes_router,
    drivers_router,
    incidents_router,
    operating_closures_router,
    parents_router,
    route_timetable_router,
    routes_router,
    staff_assignments_router,
    staff_covers_router,
    staff_document_types_router,
    staff_compliance_router,
    staff_documents_router,
    student_assignments_router,
    staff_unavailability_router,
    students_router,
    transport_staff_roles_router,
    transport_staff_router,
    trips_router,
)
from raad.modules.video.api.routers import video_router

_bearer_scheme = HTTPBearer(
    scheme_name="BearerAuth",
    description=(
        "Paste the access_token returned by POST /auth/login or POST /auth/refresh. "
        "Verification itself happens in SecurityContextMiddleware, not here."
    ),
    auto_error=False,
)

# ADR-0039 §2 — tenant-wide SaaS subscription enforcement, attached **once, here**, rather than
# per-route. Every `/api/v1` route below inherits it, including any route added later: a new
# endpoint cannot forget to opt in, it has to deliberately opt out via that module's own
# `_EXEMPT_PATH_PREFIXES`. This is the literal application of `.claude/rules/backend.md` #6's
# "a single, tested capability policy ... never scattered `if subscription_active` checks".
#
# Ordering relative to `Security(_bearer_scheme)` is irrelevant — that one is OpenAPI-cosmetic
# and never raises (`auto_error=False`); real JWT verification stays in SecurityContextMiddleware,
# which has already run and attached `request.state.principal` by the time this dependency does.
api_router = APIRouter(
    prefix="/api/v1",
    dependencies=[
        Security(_bearer_scheme),
        Depends(enforce_organization_subscription),
    ],
)

api_router.include_router(auth_router, prefix="/auth", tags=["auth"])  # iam (C1)
api_router.include_router(users_router, prefix="/users", tags=["users"])
# Priority 1 Item 6 (PROJECT_STATUS.md) — RBAC role/permission matrix management, no documented
# API Contracts surface (see roles_router's own module-level comment in iam/api/routers.py).
api_router.include_router(roles_router, prefix="/roles", tags=["users"])
# ADR-0023 — canonical self-service identity resolution (closes Known Issue #17), no documented
# API Contracts surface (see me_router's own module-level comment in iam/api/routers.py).
api_router.include_router(me_router, prefix="/me", tags=["me"])
# ADR-0061 — mobile self-service (trips, crew, documents, unavailability, incidents). Owned
# by transport_ops, whose data it is; self-scoped the same way.
api_router.include_router(me_transport_router, prefix="/me", tags=["me"])

api_router.include_router(
    organizations_router, prefix="/organizations", tags=["organizations"]
)  # organization (C2)
api_router.include_router(regions_router, prefix="/regions", tags=["organizations"])
# Priority 1 Item 6 (PROJECT_STATUS.md) — RAAD-staff region/support scope-assignment management,
# no documented API Contracts surface (see scope_assignments_router's own module-level comment).
api_router.include_router(
    scope_assignments_router, prefix="/scope-assignments", tags=["organizations"]
)

api_router.include_router(
    vehicles_router, prefix="/vehicles", tags=["fleet"]
)  # fleet_device (C3)
api_router.include_router(devices_router, prefix="/devices", tags=["fleet"])
api_router.include_router(
    device_inventory_router, prefix="/device-inventory", tags=["fleet"]
)  # ADR-0018

api_router.include_router(
    students_router, prefix="/students", tags=["transport-ops"]
)  # transport_ops (C4)
api_router.include_router(parents_router, prefix="/parents", tags=["transport-ops"])
api_router.include_router(routes_router, prefix="/routes", tags=["transport-ops"])
api_router.include_router(trips_router, prefix="/trips", tags=["transport-ops"])
api_router.include_router(
    drivers_router, prefix="/drivers", tags=["transport-ops"]
)  # transport_ops (C4) — Phase 10.8; no documented API Contracts row, see routers.py
api_router.include_router(
    student_assignments_router,
    prefix="/student-assignments",
    tags=["transport-ops"],
)  # transport_ops (C4) — Phase 13
# ADR-0049/0050/0051 — transport staff, bus crew history, staff documents.
api_router.include_router(
    transport_staff_router, prefix="/transport-staff", tags=["transport-ops"]
)
api_router.include_router(
    transport_staff_roles_router, prefix="/transport-staff-roles", tags=["transport-ops"]
)
api_router.include_router(
    staff_assignments_router, prefix="/staff-assignments", tags=["transport-ops"]
)
api_router.include_router(
    staff_document_types_router, prefix="/staff-document-types", tags=["transport-ops"]
)
api_router.include_router(
    staff_documents_router, prefix="/staff-documents", tags=["transport-ops"]
)
# ADR-0058 — who does not meet a document requirement.
api_router.include_router(
    staff_compliance_router, prefix="/staff-compliance", tags=["transport-ops"]
)
# ADR-0052/0053/0054 — daily transport operations.
api_router.include_router(
    route_timetable_router, prefix="/route-timetable", tags=["transport-ops"]
)
api_router.include_router(
    operating_closures_router, prefix="/operating-closures", tags=["transport-ops"]
)
api_router.include_router(
    staff_unavailability_router, prefix="/staff-unavailability", tags=["transport-ops"]
)
api_router.include_router(staff_covers_router, prefix="/staff-covers", tags=["transport-ops"])
api_router.include_router(
    daily_operations_router, prefix="/daily-operations", tags=["transport-ops"]
)
# ADR-0056 — the incident log.
api_router.include_router(incidents_router, prefix="/incidents", tags=["transport-ops"])
api_router.include_router(
    driver_roster_changes_router,
    prefix="/driver-roster-changes",
    tags=["transport-ops"],
)
api_router.include_router(imports_router, prefix="/imports", tags=["imports"])
api_router.include_router(
    data_transfer_admin_router,
    prefix="/admin/organizations",
    tags=["admin-imports"],
)

api_router.include_router(
    tracking_router, prefix="/tracking", tags=["tracking"]
)  # tracking (C5)
# ADR-0055 — safety alerts from device alarms.
api_router.include_router(safety_alerts_router, prefix="/safety-alerts", tags=["tracking"])

api_router.include_router(video_router, prefix="/video", tags=["video"])  # video (C6)

api_router.include_router(
    notifications_router, prefix="/notifications", tags=["notifications"]
)  # notifications (C7)

api_router.include_router(
    billing_router, prefix="/billing", tags=["billing"]
)  # billing (C8)

api_router.include_router(
    reports_router, prefix="/reports", tags=["reporting"]
)  # reporting (C9)

api_router.include_router(
    admin_router, prefix="/admin", tags=["admin"]
)  # platform_audit (C10)

# ADR-0038/ADR-0040 — the two ERP finance contexts. Three financial domains now live behind
# three prefixes, and the prefix is what names which one: `/billing` is RAAD -> Organization,
# `/school-finance` is Organization -> Student, `/platform-finance` is Vendor -> RAAD. They are
# never merged (ADR-0038 §2).
api_router.include_router(
    school_finance_router, prefix="/school-finance", tags=["school-finance"]
)  # school_erp (C11)

api_router.include_router(
    platform_finance_router, prefix="/platform-finance", tags=["platform-finance"]
)  # platform_finance (C12)

config_router = APIRouter()


@config_router.get("/map-provider", summary="Get active map provider")
async def get_active_map_provider(
    service: PlatformAuditApplicationService = Depends(get_platform_audit_service),
    uow: PlatformAuditUnitOfWork = Depends(get_platform_audit_uow),
) -> dict[str, str]:
    """Returns the platform-wide active map provider ('mapbox' or 'google_maps')."""
    dto = await service.get_system_setting(GetSystemSettingQuery(key="maps.provider"), uow=uow)
    if dto is None or not dto.value:
        dto = await service.get_system_setting(GetSystemSettingQuery(key="active_map_provider"), uow=uow)
    provider = "mapbox"
    api_key = ""
    if dto is not None and isinstance(dto.value, dict):
        provider = str(dto.value.get("provider", "mapbox"))
        api_key = str(dto.value.get("api_key") or dto.value.get("apiKey") or "")
    return {"provider": provider, "apiKey": api_key}


api_router.include_router(config_router, prefix="/config", tags=["config"])

# WebSocket endpoints (/ws/tracking, /ws/notifications, Backend LLD §16.2) are wired
# separately in interfaces/http/ws.py, mounted directly on the app (not this router) since
# they live outside /api/v1 — see that file's own module docstring for why.
