import { Suspense, lazy, type ReactNode } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";
import { RouteGuard } from "./RouteGuard";
import { OrganizationDetailsPage } from "../features/organizations/details/OrganizationDetailsPage";
import { SubscriptionDetailsPage } from "../features/billing/subscription-details/SubscriptionDetailsPage";
import { SubscriptionGate } from "../shared/subscription/SubscriptionGate";
import { SubscriptionRequiredPage } from "../features/billing/SubscriptionRequiredPage";
import { LoginPage } from "./login/LoginPage";
import { ChangePasswordRequiredPage } from "./ChangePasswordRequiredPage";
import { MobileOnlyPage } from "./MobileOnlyPage";
import { PlaceholderPage } from "./PlaceholderPage";
import { DashboardHomePage } from "./DashboardHomePage";
import { AppShell } from "./layout/AppShell";
import { platformNav, organizationNav, driverNav, type NavItem } from "./layout/navConfig";
import { LoadingScreen } from "../shared/components/LoadingScreen/LoadingScreen";
import { useAuthStore } from "../shared/stores/authStore";
import { getDashboardHomePath } from "../shared/auth/dashboard";
import type { Role } from "../shared/api/types";
import { OrganizationsPage } from "../features/organizations/OrganizationsPage";
import { RegionsPage } from "../features/organizations/regions/RegionsPage";
import { UsersPage } from "../features/admin/users/UsersPage";
import { VehiclesPage } from "../features/fleet-devices/vehicles/VehiclesPage";
import { DevicesPage } from "../features/fleet-devices/devices/DevicesPage";
import { StudentsPage } from "../features/transport-ops/students/StudentsPage";
import { ParentsPage } from "../features/transport-ops/parents/ParentsPage";
import { DriversPage } from "../features/transport-ops/drivers/DriversPage";
import { TransportStaffPage } from "../features/transport-ops/staff/TransportStaffPage";
import { DailyOperationsPage } from "../features/transport-ops/operations/DailyOperationsPage";
import { SafetyPage } from "../features/safety/SafetyPage";
import { RoutesPage } from "../features/transport-ops/routes/RoutesPage";
import { TripsPage } from "../features/transport-ops/trips/TripsPage";
import { NotificationsPage } from "../features/notifications/NotificationsPage";
import { BillingPage } from "../features/billing/BillingPage";
import { PlatformFinancePage } from "../features/billing/PlatformFinancePage";
import { OrgFinancePage } from "../features/school-erp/OrgFinancePage";
import { ReportsPage } from "../features/reports/ReportsPage";
import { SystemSettingsPage } from "../features/admin/settings/SystemSettingsPage";
import { AuditLogPage } from "../features/admin/audit/AuditLogPage";
import { OrgSettingsPage } from "../features/organizations/settings/OrgSettingsPage";
import { DriverTodayPage } from "../features/driver-portal/DriverTodayPage";
import { DriverTripsPage } from "../features/driver-portal/DriverTripsPage";
import { DriverStudentsPage } from "../features/driver-portal/DriverStudentsPage";
import {
  DriverAccountPage,
  DriverCrewPage,
  DriverDocumentsPage,
  DriverIncidentsPage,
  DriverUnavailabilityPage,
} from "../features/driver-portal/DriverSelfServicePages";


/**
 * Audit finding B20 — route-level code splitting.
 *
 * Splitting the bundle in `vite.config.ts` was necessary but not sufficient: Rollup emitted
 * separate `mapbox`/`video`/`stripe` chunks, and then Vite `modulepreload`-ed all three from
 * `index.html`, so every user still downloaded Mapbox GL, the mpegts.js demuxer and the Stripe
 * SDK before the login form could paint. Chunks are only actually deferred when nothing in the
 * initial module graph imports them — which means the *routes* have to be lazy, not just the
 * vendor code.
 *
 * These three pages are the sole importers of those libraries:
 *   LiveTrackingPage -> mapbox-gl        (~1.87 MB raw)
 *   VideoPage        -> mpegts.js        (~277 kB raw)
 *   OrgBillingPage   -> @stripe/*        (~11 kB raw, but Org-Admin-only)
 *
 * Every other page stays eagerly imported: they are small, and lazy-loading a cheap route buys
 * a loading flash for no real saving.
 */
const LiveTrackingPage = lazy(() =>
  import("../features/live-monitoring/LiveTrackingPage").then((m) => ({
    default: m.LiveTrackingPage,
  })),
);
const VideoPage = lazy(() =>
  import("../features/video/VideoPage").then((m) => ({ default: m.VideoPage })),
);
// ADR-0044 — lazy for the same reason as `VideoPage`: it mounts the same `mpegts.js` player.
const RecordingsPage = lazy(() =>
  import("../features/video/RecordingsPage").then((m) => ({ default: m.RecordingsPage })),
);
const OrgBillingPage = lazy(() =>
  import("../features/billing/OrgBillingPage").then((m) => ({
    default: m.OrgBillingPage,
  })),
);

/** Wraps a lazily-loaded route element. `AppShell` already renders its own chrome, so the
 * fallback only covers the content area — the sidebar and topbar never flash. */
function Lazy({ children }: { children: ReactNode }) {
  return <Suspense fallback={<LoadingScreen />}>{children}</Suspense>;
}

const PLATFORM_ROLES: Role[] = ["founder", "regional_manager", "support_staff", "finance_staff"];
const ORGANIZATION_ROLES: Role[] = ["org_admin"];
const DRIVER_ROLES: Role[] = ["driver"];

/** `/` itself is never a page — it sends an authenticated user to their own dashboard's home
 * ("automatically redirect users to the correct dashboard according to their assigned role"),
 * or to `/login` when signed out. */
function RootRedirect() {
  const principal = useAuthStore((s) => s.principal);
  if (!principal) {
    return <Navigate to="/login" replace />;
  }
  return <Navigate to={getDashboardHomePath(principal.role)} replace />;
}

/** Every non-header nav item becomes a real route — the built dashboard page where one exists
 * (looked up by full path in `built`), `PlaceholderPage` everywhere else (see that component's
 * own docstring). */
function buildFeatureRoutes(
  nav: NavItem[],
  dashboardHomePath: string,
  built: Record<string, ReactNode> = {},
) {
  return nav
    .filter((item): item is Extract<NavItem, { type: "link" }> => item.type === "link")
    .filter((item) => item.path !== dashboardHomePath)
    .map((item) => ({
      path: item.path.slice(dashboardHomePath.length + 1),
      element: built[item.path] ?? <PlaceholderPage title={item.label} />,
    }));
}

/** Phase F1 (Organization & Region Management) graduated `/platform/organizations` out of
 * `PlaceholderPage`; Phase F2 (User & Access Management) now does the same for
 * `/platform/users` (`navConfig.ts`'s "Users & Roles" entry). Org Admin never sees either route:
 * `organizationNav` has no Organizations entry at all, and its own separate `/org/users` entry
 * stays a `PlaceholderPage` this phase (`UsersPage.tsx`'s own docstring explains why — only
 * `founder`/`regional_manager`/`support_staff` currently hold any `iam.users.*` permission at
 * all, and `org_admin` holds none of them).
 *
 * Phase F3 (Fleet & Device Management) graduates `/platform/vehicles`/`/platform/devices` here
 * too — but unlike Organizations/Users, Fleet & Device is managed from **both** dashboards
 * (`.claude/rules/api.md` #2's `/vehicles`+`/devices` map to the one `fleet_device` bounded
 * context regardless of which dashboard reaches them), so `ORGANIZATION_BUILT_ROUTES` below
 * mounts the *same* `VehiclesPage`/`DevicesPage` components at their `/org/*` nav entries —
 * exactly one shared page component per entity, not a duplicate built per dashboard, mirroring
 * how `fleet_device.api.routers` itself exposes one `GET/POST /vehicles`+`/devices` surface
 * regardless of caller, gated only by `require_permission`.
 *
 * Phase F4 (Transport Operations, Part A — Students/Parents/Linking) graduates
 * `/platform/students`+`/platform/parents` the same way: one `StudentsPage`/`ParentsPage`
 * component reused at both `/platform/*` and `/org/*` (`ORGANIZATION_BUILT_ROUTES` below), since
 * `GET/POST /students`+`/parents` (API Contracts §4.3) are likewise a single surface gated only
 * by `require_permission`, not a platform-vs-org-specific route.
 *
 * Phase F5 (Transport Operations, Part B — Drivers/Routes & Stops) does the same for
 * `/platform/drivers`+`/platform/routes`: one `DriversPage`/`RoutesPage` component reused at
 * both `/platform/*` and `/org/*`.
 *
 * Phase F6 (Transport Operations, Part C — Trips & Student Assignments) graduates
 * `/platform/trips`+`/org/trips` the same way: one `TripsPage` component reused at both.
 * `StudentAssignment` — "the CR-1 gate record" — does **not** get its own nav entry or route at
 * all: the approved design mockup (`docs/architecture/RAAD Console (Standalone).html`) shows no
 * dedicated "Student Assignments" screen — its own Student Management table already carries
 * `Route`/`Stop` columns directly, and `navConfig.ts` has never had a nav entry for it either.
 * Built instead as a section on `StudentsPage`'s own detail drawer
 * (`features/transport-ops/student-assignments/StudentAssignmentSection.tsx`), matching that
 * precedent rather than inventing a new top-level page the design never called for — flagged
 * here, not silently decided.
 *
 * The Device Domain Overhaul adds `/platform/regions` (`RegionsPage`, Founder-only nav entry —
 * `navConfig.ts`) and, unlike every entry above, deliberately does **not** add a
 * `/platform/devices`/`/org/devices` pair anymore: `DevicesPage` stays `PLATFORM_BUILT_ROUTES`-
 * only now — see `ORGANIZATION_BUILT_ROUTES`'s own note for why it was removed from the Org
 * Admin dashboard specifically.
 *
 * **Reversal (platform verification, 2026-07-29):** Phase F4's own reasoning above (paragraph
 * starting "Phase F4") turns out to have been a real deviation from CLAUDE.md's already-approved
 * Business Model ("RAAD does not manage students or parents directly") — `/platform/students`/
 * `/platform/parents` are removed from `PLATFORM_BUILT_ROUTES` and `navConfig.ts`'s
 * `platformNav`, backed by RBAC migration `c4d9a2e6f813` revoking the underlying
 * `transport_ops.students.*`/`.parents.*` grants from every RAAD-staff role. `StudentsPage`/
 * `ParentsPage` remain exactly as built — only reachable via `/org/*` now, which was always the
 * correct shape per the business model; nothing about the component or the `/org` route changed.
 *
 * **Phase F8 (Notifications) graduates `/platform/notifications`/`/org/notifications` the same
 * shared-component way** — but unlike every entry above, `NotificationsPage` isn't tenant- or
 * platform-scoped at all: `GET /notifications` is scoped to the caller's own `recipient_user_id`,
 * so this is one component showing each signed-in user their own personal inbox, identical
 * regardless of which dashboard path reaches it.
 *
 * **Phase F9 (Billing) graduated `/platform/billing`/`/org/billing`** as one shared, read-only
 * `BillingPage` — no write route existed for `Plan`/`Subscription`/`Invoice` that phase, and
 * `POST /billing/payments` always failed with no bound provider. **ADR-0022 splits this pair for
 * the first time**: `/platform/billing` stays exactly `BillingPage` (still genuinely
 * cross-organization and unscoped server-side, `features/billing/api.ts`'s own docstring — a
 * real, pre-existing, already-flagged gap, not new here). `/org/billing` becomes a dedicated
 * `OrgBillingPage` instead — an Org Admin's own current subscription/plan/invoices/payment
 * history, scoped to `principal.organizationId`, plus a real "Pay Invoice" flow now that a
 * verified `StripePaymentAdapter` can be bound.
 *
 * **The ERP finance surfaces (2026-09-05) are the one pair deliberately NOT built as a shared
 * component**, unlike every entity route above. They read from two different bounded contexts,
 * which ADR-0038 §2 and ADR-0039 require to stay separate: `/platform/finance`
 * (`PlatformFinancePage`, in `features/billing/`) is RAAD → Organization revenue, composed
 * entirely from the existing `GET /admin/platform-stats`, `GET /billing/invoices` and
 * `GET /billing/payments`; `/org/finance` (`OrgFinancePage`, in `features/school-erp/`) is the
 * Organization → Student school-finance foundation for the `school_erp` context ADR-0038
 * opened. One shared page would mean one component reading both financial domains — exactly the
 * consolidation those ADRs prohibit.
 *
 * **`/platform/reports` and `/org/reports` graduate from `PlaceholderPage` (ADR-0040 §6)** as one
 * shared `ReportsPage`, unlike the finance pair — and for the mirror-image reason. The catalogue
 * is served by `GET /reports/catalog`, already filtered server-side to what the caller's role can
 * generate, so one component renders whichever list it is handed; it holds no per-dashboard
 * knowledge to duplicate. */
const PLATFORM_BUILT_ROUTES: Record<string, ReactNode> = {
  "/platform/organizations": <OrganizationsPage />,
  "/platform/regions": <RegionsPage />,
  "/platform/users": <UsersPage />,
  "/platform/vehicles": <VehiclesPage />,
  "/platform/devices": <DevicesPage />,
  "/platform/drivers": <DriversPage />,
  "/platform/staff": <TransportStaffPage />,
  "/platform/operations": <DailyOperationsPage />,
  "/platform/safety": <SafetyPage />,
  "/platform/routes": <RoutesPage />,
  "/platform/trips": <TripsPage />,
  "/platform/tracking": <Lazy><LiveTrackingPage /></Lazy>,
  "/platform/notifications": <NotificationsPage />,
  "/platform/finance": <PlatformFinancePage />,
  "/platform/reports": <ReportsPage />,
  "/platform/billing": <BillingPage />,
  "/platform/audit": <AuditLogPage />,
  "/platform/settings": <SystemSettingsPage />,
};

/** Org Admin's own dashboard equivalent of the Fleet & Device / Transport Ops entries above —
 * see this file's own note on why these are the same page components, not separate ones. Every
 * other `organizationNav` entry stays a `PlaceholderPage` until its own phase lands.
 *
 * **`/org/devices` is deliberately absent** (Device Domain Overhaul architecture review) — RAAD
 * owns and manages all GPS/MDVR hardware; schools never register, configure, or even view raw
 * device records. An Org Admin's own device-connectivity visibility is served instead by
 * `VehiclesPage`'s own "Tracking" drawer section (`fleet_device.vehicles.tracking_status`),
 * which carries no device identifier of any kind.
 *
 * **`/org/video` (F10) graduates from `PlaceholderPage`** — `VideoPage.tsx` reuses the existing
 * ADR-0024/0025/0026 `/video/*` contracts and authorization chain unchanged; see that
 * component's own module docstring for why its picker is device-first (a real, confirmed
 * `fleet_device` contract gap, not a design choice) and why browser playback itself is
 * deliberately not wired (the relay's WS-FLV transport needs an approved frontend dependency
 * this change did not add). This is the one narrow, deliberate exception to the "no device
 * visibility" note directly above — `fleet_device.devices.read` (org_admin already holds it,
 * ADR-0018) is exercised here only to resolve `device_id`/`camera_id` for the video request
 * itself, not to add a general device-browsing surface. */
const ORGANIZATION_BUILT_ROUTES: Record<string, ReactNode> = {
  "/org/vehicles": <VehiclesPage />,
  "/org/students": <StudentsPage />,
  "/org/parents": <ParentsPage />,
  "/org/drivers": <DriversPage />,
  "/org/staff": <TransportStaffPage />,
  "/org/operations": <DailyOperationsPage />,
  "/org/safety": <SafetyPage />,
  "/org/routes": <RoutesPage />,
  "/org/trips": <TripsPage />,
  "/org/tracking": <Lazy><LiveTrackingPage /></Lazy>,
  "/org/video": <Lazy><VideoPage /></Lazy>,
  "/org/recordings": <Lazy><RecordingsPage /></Lazy>,
  "/org/notifications": <NotificationsPage />,
  "/org/finance": <OrgFinancePage />,
  "/org/reports": <ReportsPage />,
  "/org/billing": <Lazy><OrgBillingPage /></Lazy>,
  "/org/users": <UsersPage />,
  "/org/settings": <OrgSettingsPage />,
};

const DRIVER_BUILT_ROUTES: Record<string, ReactNode> = {
  "/driver/trips": <DriverTripsPage />,
  "/driver/students": <DriverStudentsPage />,
  "/driver/notifications": <NotificationsPage />,
  "/driver/crew": <DriverCrewPage />,
  "/driver/documents": <DriverDocumentsPage />,
  "/driver/unavailability": <DriverUnavailabilityPage />,
  "/driver/incidents": <DriverIncidentsPage />,
  "/driver/account": <DriverAccountPage />,
};

export const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    path: "/mobile-only",
    element: (
      <RouteGuard>
        <MobileOnlyPage />
      </RouteGuard>
    ),
  },
  {
    path: "/change-password",
    element: (
      <RouteGuard>
        <ChangePasswordRequiredPage />
      </RouteGuard>
    ),
  },
  {
    path: "/platform",
    element: (
      <RouteGuard allowedRoles={PLATFORM_ROLES} enforcePasswordChange>
        <AppShell nav={platformNav} notificationsPath="/platform/notifications" />
      </RouteGuard>
    ),
    children: [
      { index: true, element: <DashboardHomePage /> },
      ...buildFeatureRoutes(platformNav, "/platform", PLATFORM_BUILT_ROUTES),
    ],
  },
  {
    // Organization Details lives outside `PLATFORM_BUILT_ROUTES` because it is not a nav item —
    // it is reached by opening a row on the Organizations list, and carries a path parameter
    // that `buildFeatureRoutes` (nav-driven, static paths only) has no way to express.
    path: "/platform/organizations/:organizationId",
    element: (
      <RouteGuard allowedRoles={PLATFORM_ROLES} enforcePasswordChange>
        <AppShell nav={platformNav} notificationsPath="/platform/notifications" />
      </RouteGuard>
    ),
    children: [{ index: true, element: <OrganizationDetailsPage /> }],
  },
  {
    // Subscription Details (Phase 3, 2026-09-10) — same shape as Organization Details directly
    // above: not a nav item, reached by opening a row on the Billing page's Subscriptions tab,
    // carrying a path parameter `buildFeatureRoutes` (nav-driven, static paths only) cannot
    // express.
    path: "/platform/billing/subscriptions/:subscriptionId",
    element: (
      <RouteGuard allowedRoles={PLATFORM_ROLES} enforcePasswordChange>
        <AppShell nav={platformNav} notificationsPath="/platform/notifications" />
      </RouteGuard>
    ),
    children: [{ index: true, element: <SubscriptionDetailsPage /> }],
  },
  {
    // ADR-0039 (amended 2026-09-09): the subscription payment page sits OUTSIDE the
    // subscription-gated branch below, and must. It is the recovery path — gating it would make
    // the redirect loop and the block permanent, the same reason `/billing` is exempt from the
    // server-side guard. It keeps the ordinary auth and password-change guards.
    path: "/org/subscription",
    element: (
      <RouteGuard allowedRoles={ORGANIZATION_ROLES} enforcePasswordChange>
        <SubscriptionRequiredPage />
      </RouteGuard>
    ),
  },
  {
    path: "/org",
    element: (
      <RouteGuard allowedRoles={ORGANIZATION_ROLES} enforcePasswordChange>
        <SubscriptionGate>
          <AppShell nav={organizationNav} notificationsPath="/org/notifications" />
        </SubscriptionGate>
      </RouteGuard>
    ),
    children: [
      { index: true, element: <DashboardHomePage /> },
      ...buildFeatureRoutes(organizationNav, "/org", ORGANIZATION_BUILT_ROUTES),
    ],
  },
  {
    path: "/driver",
    element: (
      <RouteGuard allowedRoles={DRIVER_ROLES} enforcePasswordChange>
        <AppShell nav={driverNav} notificationsPath="/driver/notifications" />
      </RouteGuard>
    ),
    children: [
      { index: true, element: <DriverTodayPage /> },
      ...buildFeatureRoutes(driverNav, "/driver", DRIVER_BUILT_ROUTES),
    ],
  },
  { path: "/", element: <RootRedirect /> },
  { path: "*", element: <RootRedirect /> },
]);
