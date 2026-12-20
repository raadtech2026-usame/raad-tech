# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

**Division of labor with `docs/PROJECT_STATUS.md`** (that file's own §14 states this explicitly):
this file is the authority on *why* — architecture, invariants, business rules, permanent
engineering lessons, and pointers to ADRs. `PROJECT_STATUS.md` is the authority on *current state
and what's next* (per-feature ✅/🟡/❌/⏸ status in its §3, the numbered Known Issues in its §10,
sprint-by-sprint history in its §8/§9). Read both before implementing; if they disagree, trust the
running code and fix whichever doc is stale.

## What RAAD Is

RAAD is a cloud-based **School Bus Tracking and Student Transportation Management Platform**.

It exists to solve one problem: giving schools, transport operators, drivers, and parents real-time
visibility and control over school bus operations. Every feature decision should be evaluated against
that single purpose.

## Product Scope

### In scope (this is what RAAD does)

- Real-time GPS tracking of school buses
- Live video streaming from onboard bus cameras (JT1078)
- GPS/vehicle terminal communication (JT808)
- Parent notifications (e.g., bus location, arrival/departure, pickup/drop-off events)
- Fleet management (buses/vehicles as assets)
- Driver management
- Route management
- Student transportation (linking students to routes/buses, boarding/alighting tracking)

### School ERP — in scope since 2026-09-04 (ADR-0038)

**This reverses the previous permanent "RAAD is not a school ERP" boundary.** Every earlier
version of this section, and `.claude/rules/architecture.md` #8, made School ERP permanently out
of scope *"absent an explicit new charter."* The 2026-09-04 user directive is that charter;
`docs/architecture/adr/0038-school-erp-scope-reversal.md` records it, the audit that preceded it,
and the module-placement decision it turns on. A reader who finds ERP code in a repository whose
history says "never build ERP" should land there.

RAAD is now a combined **School Bus Tracking & Transportation Management Platform** *and*
**School ERP / School Management Platform**. Added to scope:

- School/organization profile and academic structure (classes/grades)
- Full student registration and student records (beyond transportation-only fields)
- Parents/guardians as school records, not only transportation contacts
- Teachers/staff where the school-management use case requires it
- **School finance:** student fee plans, student invoices, student payments, discounts,
  outstanding balances, student financial history, organization income, organization expenses
  (with category + reason + optional vehicle), financial categories, payment methods, and
  financial reporting/dashboards derived from actual transactions

**Two financial domains, never mixed (ADR-0038 §2, ADR-0039).** This distinction is mandatory and
is a security boundary, not a modelling preference:

| | Issuer | Payer | Module | Aggregates |
|---|---|---|---|---|
| **RAAD SaaS billing** | RAAD | Organization | `billing` (C8) | `Plan`, `Subscription`, `Invoice`, `Payment` |
| **School ERP finance** | Organization | Student/Parent | `school_erp` (C11) | `StudentInvoice`, `StudentPayment`, `FeePlan`, `Income`, `Expense`, `FinancialCategory` |

Two `Invoice`-shaped aggregates exist deliberately. Do not "consolidate" them.

### Still explicitly out of scope

The ERP charter is bounded. Absent a further explicit requirement, do **not** add:

- Learning Management System (LMS) / courseware
- Exams, gradebook marks, academic assessment records
- Timetabling / scheduling of classes
- General (non-school) enterprise ERP functionality

Classroom attendance and payroll are no longer blanket-prohibited — payroll appears only as an
**expense category** in school finance, and attendance only if a separate requirement asks for
it. Neither is built today. If a request would pull RAAD toward the four items above, say so
explicitly and ask for confirmation rather than implementing it.

**ERP access never bypasses transportation security.** An ERP permission grants no tracking,
video, intercom or device reachability. D5 (video), CR-1 (tracking visibility) and ADR-0026's
per-parent video grants are evaluated independently of any ERP grant.

## ERP Finance & Reporting (ADR-0040, 2026-09-05)

ADR-0038 opened the School ERP charter but **added no code**; ADR-0039 then built the
organization subscription lifecycle. ADR-0040 is the implementation of what remained, and it is
where a reader should land for the current shape of RAAD's money.

**Three financial domains, three modules, three permission namespaces.** The separation is a
security boundary, not a modelling preference — merging any two makes a cross-domain permission
leak permanently easy to reintroduce:

| Flow | Issuer | Payer | Module | Tenant-scoped? |
|---|---|---|---|---|
| RAAD SaaS billing | RAAD | Organization | `billing` (C8) | yes |
| School ERP finance | Organization | Student/Parent | `school_erp` (C11, new) | yes |
| Platform operations | Vendor/Employee | RAAD | `platform_finance` (C12, new) | **no** |

`platform_finance` carrying **no `organization_id`** is deliberate and load-bearing: there is no
tenant column for a scope filter to match, so no organization can reach RAAD's own costs. RBAC is
the entire gate (`founder`/`finance_staff` only; no `org_admin` grant exists in the namespace).

**`school_erp` (C11)** — six aggregates: `FinancialCategory`, `FeePlan`, `StudentInvoice`,
`StudentPayment`, `Income`, `Expense`. Three things about it are not obvious:

- **Money is `Decimal`, not `float`.** `school_erp.Money` and `platform_finance.Money` reject a
  non-`Decimal` amount outright and quantise with explicit `ROUND_HALF_UP` (Python's default is
  banker's rounding, which turns 10.005 into 10.00 — not what a bursar expects). They deliberately
  do **not** reuse `billing.Money`, which is float-backed and predates ADR-0038 §3's requirement.
  Amounts cross the outbox and the HTTP wire as exact decimal *strings* for the same reason.
- **Transport context is captured on the invoice at issue time**, not resolved live (ADR-0040 §3):
  a bill is a historical record, `.claude/rules/backend.md` #3 forbids the cross-module read a live
  lookup would need, and it makes per-bus revenue one indexed `GROUP BY`. Resolved through
  `StudentTransportContextPort`, whose adapter lives in `core/di/erp_adapters.py`.
- **Partial payment is a stored state, not a derived one.** `StudentInvoice.amount_paid` is
  maintained by `apply_payment()`, so "who still owes" is a column comparison. `balance_due` is
  clamped at zero in both Python *and* SQL (`GREATEST(net - paid, 0)`) so one overpaid student can
  never mask another's real debt inside a per-bus total.

**`transport_fees` is gone.** ADR-0038 left its fate open; ADR-0040 §2 migrated its rows into
`erp_student_invoices` (status remap `due→issued`, `waived→cancelled`) and dropped the table.
`billing`'s `TransportFee` aggregate, commands, queries and repository were deleted with it —
`billing` now has no school→student concept at all.

**Permanent lesson this phase re-paid.** `CHAR(n)` blank-padding bit again, and worse than before:
a padded `vehicle_id` read back from `erp_student_invoices` becomes a *different `GROUP BY` key*
from the same id read through a mapper, so the Vehicle Financial Overview silently split one bus
into two rows and the invoice-to-expense join matched nothing. Both `mappers.py` **and** the
hand-written aggregate queries in `repositories.py` now strip it — the raw-row reads bypass the
mappers entirely and needed it independently. Caught only by
`tests/integration/test_school_erp_repository.py`; a fake-backed unit test cannot see it.

**Plans, onboarding and the lifecycle.** `plans` gained `device_limit`/`user_limit` alongside the
existing `vehicle_limit` (additive; monthly-vs-annual stays one plan row per tier × cycle, because
`billing_cycle` drives every period date `Subscription.open`/`renew` computes). `Plan` gained its
first write surface (`POST/PATCH /billing/plans`, `/activate`, `/disable`, Founder-only behind a
new `billing.plans.manage`). `OnboardOrganizationCommand` gained an optional `plan_id`, closing the
follow-up its own docstring had flagged since ADR-0017 — it opens the subscription and issues the
first invoice through `BillingProvisioningPort`, reusing `open_organization_subscription` so **no
date arithmetic is reimplemented**. A failure there is logged, not propagated: an organization
without a subscription is recoverable, and the platform Subscriptions view surfaces it.

**Reporting renders real artifacts.** `openpyxl` (MIT) and `reportlab` (BSD) are the first
rendering dependencies this repository has taken on, approved before installation
(`.claude/rules/workflow.md` #1/#2) and confined to `reporting/infra/renderers.py`. Eleven report
definitions live in a **code-resident** catalogue (`core/di/report_definitions.py`) — not a
`report_definitions` table, since the schema authority still defines none. Export is
**synchronous** (`GET /reports/{key}/export?format=pdf|xlsx`): Phase-2 §10.1's object store does
not exist, so bytes stream back rather than an artifact URL being faked. The async `ReportRun`
aggregate is untouched and remains the right home for long runs once a store exists.

**Not built, disclosed rather than assumed done:** expense attachments (the nullable
`attachment_url` column exists; no upload endpoint or blob store does), parent-facing access to
school invoices (must be per-student-ownership scoped per ADR-0038 — a role-wide grant would
repeat ADR-0039 §7's stale-grant exposure, so `parent` holds **no** `school_erp.*` permission), and
scheduled recurring student-invoice generation (the aggregate and the idempotent batch endpoint
exist and are driven on demand; a cron-driven generator is the natural next slice).

## ERP Workflow Completion & Audit (2026-09-08)

ADR-0040 built the ERP finance *engine*; this pass audited it against a running stack and closed
the gap between "the code exists" and "a bursar can use it". No new bounded context, no new
route, no schema change beyond one additive RBAC grant — the ADR's design is unchanged, and
every fix below is a defect or a missing consumer of something it already built.

**The automatic-accounting rule is now enforced, tested and live-verified.** Student transport
revenue never requires a manual `Income` record: `Student → StudentInvoice → StudentPayment` is
the only path, and Profit & Loss's `student_revenue`, the finance summary's `collected_amount`,
per-bus revenue and every report all derive from `erp_student_payments`. Verified end to end over
real HTTP against the running API — recording a 20.00 payment moved `student_revenue` 0.00 → 20.00
with `erp_income` still empty; a separate 500.00 donation then landed in `other_income` only.
`ProfitAndLossDTO` keeps the two lines apart precisely so a double entry is *visible* rather than
absorbed. The Income tab now names the already-counted figure and says the ledger is for
donations/sponsorships/grants/government support — the surface that stops the double entry being
made at all. Manual income remains possible (a school genuinely receives non-student money); what
is prevented is it being *necessary*.

**Six real defects, five of them invisible to a fully green test suite.** Each is now covered by
a regression test, and the durable rule from each is in Permanent Engineering Lessons below.

1. **`reporting.reports.request` was granted to no role.** Both ADR-0040 §6 routes check it; no
   migration ever inserted it. Every call to the report catalogue and every export returned 403
   for every role including Founder — the entire Reports feature was unreachable in production.
   Closed by migration `c2f4a9d18e37` (founder/regional_manager/support_staff/finance_staff/
   org_admin).
2. **`ReportExportService.export` never checked `definition.roles`.** One shared permission
   cannot separate "may export their own school's billing" from "may export RAAD's own costs", so
   fixing (1) alone would have let an Org Admin export `platform.invoices`/`platform.payments`/
   `platform.subscriptions` — whose builders set `organization_ids=None` deliberately — and
   `platform.profit_and_loss`/`platform.expenses`, which read a module with no `organization_id`
   at all. The two are one fix. Live-verified: 403 for org_admin, 200 for their own reports.
3. **Report builders asked for `page_size=1000` against a `MAX_PAGE_SIZE` of 100** — a
   `ValidationError` in the constructor, so seven of eleven reports returned 422 rather than a
   short report. Replaced by `_collect`, which pages within the allowed size up to the documented
   1000-row cap and reports the true pre-cap total, with `_metadata` naming the cut when it bites.
4. **`_MoneyValidatingModel._money_fields` was a Pydantic private attribute**, so reading it in a
   validator raised `TypeError: argument of type 'ModelPrivateAttr' is not iterable` on *every*
   money-carrying request: the whole `school_erp` write surface returned 500. Now
   `MONEY_FIELDS: ClassVar[...]`.
5. **Three layers rounded money three different ways.** `school_erp.Money` documents explicit
   `ROUND_HALF_UP` because a bursar expects 10.005 → 10.01, but the API schema and both
   application-layer `_decimal` helpers quantised *upstream* of it with `quantize`'s default
   (banker's rounding), so the domain's stated rule never got to apply. All three now round the
   same way.
6. **`sum_by_vehicle_between` grouped by a nullable `vehicle_id` including NULL**, and the caller
   keyed the result by `vehicle_id or ""` — so every organization-wide expense (rent, salaries)
   was charged to the Vehicle Financial Overview's "Unassigned" row. Live-reproduced with a
   30.00 unattributed expense. The query now excludes NULL and the service attributes nothing to
   the Unassigned row; the cost still counts in P&L, where it belongs.

**A seventh, cross-cutting:** `DomainError` was absent from `core/errors/handlers._STATUS_TABLE`
and fell through to the 500 default, so every business-rule refusal — "Category 'Fuel' is an
expense category, not an income category" — was served as a server fault, logged as
`unhandled_app_error`. Now 400, with `ConflictError`/`RuleViolationError` still 409 above it.

**Frontend: the workflow is reachable, not just the read models.** Before this pass every ERP
write function in `features/school-erp/api.ts` was dead code — the page was read-only, so a
school could see finance it had no way to enter. Added, all against endpoints that already
existed: fee-plan create/archive, financial categories, the monthly billing run (multi-select
cohort, idempotent re-run reported honestly), **record payment** on any unsettled invoice
(defaulting to the remaining balance, since partial payment is first-class), void payment,
manual income and vehicle-attributable expense. `PlatformFinancePage` gained the same for RAAD's
own ledger. Student and vehicle **names** replace raw ULIDs across every finance table, resolved
through two cached lookups with the id as an honest fallback — ADR-0040 §3 stores ids on the
invoice on purpose and `.claude/rules/backend.md` #3 forbids the join, so the resolution is
client-side by necessity. Plan catalogue management (`POST/PATCH /billing/plans`, `/activate`,
`/disable`) got its first client, Founder-gated; `Plan` now carries `deviceLimit`/`userLimit`.
`CreateOrganizationForm` sends `plan_id`, which is what makes ADR-0040 §5 reachable at all —
without it every new organization was onboarded with no subscription and met ADR-0039's
subscription-inactive gate on first login.

**Verified:** backend 1647 unit/architecture/contract + 304 integration; frontend 639 tests, `tsc`
clean, production build clean; the full fee-plan → invoice → payment → P&L → per-bus chain and all
11 reports × both formats exercised over real HTTP against the running stack.
**Not verified:** browser interaction (the Chrome extension is not connected in this environment)
— the frontend is covered by component tests, `tsc` and a real production build only.

## Business Model (Realigned 2026-07-28)

RAAD is a **three-level multi-tenant platform**, in this strict order of authority:

1. **RAAD Platform (Super Admin)** — RAAD's own company dashboard. RAAD manages Organizations,
   Subscriptions/Billing, Devices (hardware onboarding end-to-end), Drivers-as-fleet-assets
   visibility, Live GPS/Video, Fleet Monitoring, Support, and Platform Analytics. **RAAD does not
   manage students or parents directly, and does not run classroom/attendance/ERP functionality**
   — that stays this project's permanent out-of-scope boundary (Product Scope, above).
2. **Organization** — owns all operational data: Vehicles, Drivers, Routes/Stops, Students,
   Parents, Staff Users, Device Assignments. Only reachable after RAAD onboards the Organization
   (below) — an Organization never provisions itself.
3. **Parent / Driver** — mobile-only (`.claude/rules/flutter.md` #1), scoped to exactly one
   Organization, created only by that Organization.

This realignment added five ADR-driven changes on top of the architecture documented below, each
formalized as an ADR before implementation (`.claude/rules/workflow.md` #7/#8). **All five have
now landed** — full verification detail (test counts, live-verification steps, exact bugs found
during implementation) lives in `PROJECT_STATUS.md`, not duplicated here:

- **Organization Onboarding** (`docs/architecture/adr/0017-organization-onboarding-orchestration.md`,
  reusing ADR-0003's provisioning-port pattern, now **Accepted** — previously "Proposed, not
  accepted"): RAAD creates the Organization, selects its Plan, and creates the first Org Admin —
  handing off a username/phone + one-time temporary password — in one orchestrated flow. The same
  provisioning-port pattern also backs Driver registration.
- **Organization-only billing** (`docs/architecture/adr/0016-organization-only-billing-model.md`,
  amending ADR-0006): direct parent billing is removed **outright, not deprecated in place** —
  `SubscriberType.PARENT`, `Organization.billing_model=parent_pays`,
  `RenewParentSubscriptionCommand` are all deleted. RAAD bills Organizations only. Usage-metrics
  tracking (active users, MAU, active devices, active vehicles) ships with **no pricing formula**
  — none is documented anywhere, so only tracking/display exists.
- **Device inventory** (`docs/architecture/adr/0018-device-inventory-and-allocation.md`,
  formalizing the previously-draft-only `docs/architecture/RAAD_DevicePlane_Architecture_v0_1_draft.md`
  §3.5): Supplier → RAAD registers into `device_inventory` (platform-scoped, **no**
  `organization_id`, like `regions`/`plans`) → RAAD allocates to an Organization (creates the
  `devices` row via the existing `Device.register()`, unchanged shape) → the Organization can now
  **read** (never manage) devices allocated to it — a narrow, explicit, flagged reversal of the
  Device Domain Overhaul's original zero-device-visibility posture for `org_admin`, granting only
  `fleet_device.devices.read`, no other `.devices.*` permission.
- **Account-sharing protection** (`docs/architecture/adr/0019-account-sharing-session-cap.md`): a
  concurrent-session cap on `refresh_tokens`, not device attestation — a deliberate lightweight
  tier (no fingerprinting; blocked on the Flutter app existing beyond scaffold). **Implementation:**
  `core.policies.session_limit.SessionLimitPolicy` enforced inside `AuthApplicationService.login`/
  `.refresh` — oldest non-revoked/non-expired `RefreshToken`s are revoked once a per-role cap is
  exceeded; a refresh's own rotated token is deliberately excluded from that count (a 1:1
  replacement, not a net-new session — counting it would make every ordinary refresh spuriously
  evict an unrelated session). The cap lives in **one** `SystemSetting` row (`key="session_cap"`,
  value `{role: max_sessions}` dict) rather than one row per role, because `SystemSettingKey`'s
  26-character max can't fit a per-role key like `session_cap.regional_manager`. Read via a new
  `SessionCapPort` abstraction that `iam` depends on only abstractly, with its concrete adapter
  placed in `core/di/` (the composition root, not `iam` itself) — **this is the reference pattern**
  for any future case of one module reading another module's `SystemSetting` value
  (`.claude/rules/backend.md` #3); confirmed clean against the architecture-gate module-boundary
  test. Self-service `GET`/`DELETE /auth/sessions` returns a **masked** `ip_address`. A "login from
  an unrecognized device" signal is visibility-only (`.claude/rules/security.md` #8, no automated
  block) and is deliberately skipped on a genuinely first-ever login (a flagged interpretive
  choice — the ADR's own "not seen in the last N sessions" leaves N undefined).
- **Platform Analytics dashboard** (`docs/architecture/adr/0020-platform-analytics-read-model.md`):
  a new `platform_audit.PlatformStatsApplicationService` (distinct from
  `PlatformAuditApplicationService`), constructor-injected with `organization`/`iam`/
  `fleet_device`/`billing`'s own application services plus the existing `HealthCheckService` —
  legal per the architecture-gate Rule 1 (application-layer imports only, never `domain`/`infra`).
  Closes the previously-fabricated Online/Offline Devices KPI via a new `devices.is_online`
  boolean, populated by the *existing* `DeviceConnectivityProcessor` extended in place (no new
  event consumer needed). New `admin.platform_stats.read` permission (Founder/Regional
  Manager/Support Staff/Finance Staff) rather than reusing `admin.audit.read`, since
  `finance_staff` doesn't hold that grant. "Live Vehicle Locations" and "Active Drivers" KPIs are
  a flagged scope cut, not silently dropped (no safe cheap Redis aggregate for the former; neither
  module is in the ADR's own decision scope for the latter).

## Core Technical Domains

RAAD's real-time capabilities target two vehicle telematics protocols — these terms recur across
GPS ingestion, video, and device-communication code:

- **JT808** (JT/T 808) — protocol between the bus's onboard terminal and the platform: GPS
  positioning, terminal registration/auth, status, alarms/events, and commands sent to the device.
- **JT1078** (JT/T 1078) — protocol for transmitting live audio/video from onboard cameras to the
  platform over the public network.

Treat both as first-class architectural concerns: most "real-time tracking" and "live video" work
in this codebase is ultimately about correctly implementing, parsing, or relaying JT808/JT1078
traffic. **The procured hardware is now confirmed genuinely JT/T 808-2019 + JT/T 1078-2016
compliant (ADR-0025, 2026-08-10)** — see below for how that reverses the earlier, since-superseded
non-compliance finding, and exactly what still needs implementation work as a result.

**Native protocol compliance confirmed (ADR-0025), superseding the original vendor-protocol
finding (ADR-0009).** ADR-0009 originally found, from `docs/vendor/HARDWARE_ANALYSIS.md` (tracing
only to the vendor's own `mdvrdocs/` documentation available at the time), that the procured MDVR
hardware (Shenzhen Tianyou Security Technology Co., Ltd, brand "LSZ", model `LSZ-C5804DG-Q-F`)
spoke a proprietary ASCII/binary protocol, not JT/T 808/1078 — confirmed at the time against the
codebase's own JT/T 808-2013 parser, which couldn't parse a single frame that hardware sent. Two
new supplier documents received 2026-08-10 (`mdvrdocs/MDVR-808-1078-spec.pdf`, a 70-page
message-by-message JT/T 808-2019 + JT/T 1078-2016 specification, and `mdvrdocs/
LSZ-C5804DG-Q-F_Compliance_Confirmation_RAAD-TECH.pdf`) establish, and the user has confirmed
verification of, genuine compliance for this exact model. **`docs/architecture/adr/
0025-jt808-2019-jt1078-2016-native-protocol-compliance.md` records the reversal and its concrete
consequences** — ADR-0009 itself is not edited (this codebase keeps ADRs as historical records;
ADR-0025 is where a reader following ADR-0009 forward should land for the current finding), and
ADR-0009's *other* decisions (deployable separation, event-only device/business-plane
communication, the Anti-Corruption Layer principle, keeping the dormant JT/T 808 code rather than
deleting it) are unchanged and are exactly what make this reversal cheap to absorb.

**Device gateway rename (ADR-0010) and current adapter roles.** The device-plane deployable was
renamed `services/jt808/` → `services/device-gateway/` and reorganized into `src/vendors/
{jt808,lsz,teltonika,queclink,ruptela}/` behind a common `DeviceProtocolAdapter` interface — a
single multi-vendor entry point for every GPS/MDVR integration, not a JT808-specific service;
`teltonika`/`queclink`/`ruptela` remain structural placeholders only (no hardware procured, no
vendor docs, no code invented ahead of either). ADR-0010 also wires a real Redis-backed event bus
(`RedisEventPublisher`, shared by every vendor adapter) and a broker-driven device registry
projection. **`src/vendors/jt808/` is now the live, primary GPS adapter for this vendor
relationship (ADR-0025 §4)** — it needs the field-width rework named below before a real device
can complete a handshake against it. **`src/vendors/lsz/` (the proprietary-protocol adapter) is
kept, dormant** — the same "kept, untouched, for a possible future case" posture `vendors/jt808/`
itself held before this reversal, not deleted, in case a specific unit or firmware batch ever
turns out to need it after all. The architectural principles (separate plane, event-only
communication with the business plane, same `DevicePositionReported`/`DeviceOnline`/
`DeviceOffline`/`DeviceAlarmRaised` event contract) apply identically regardless of which adapter
is live. `.claude/rules/jt808.md`/`.claude/rules/jt1078.md` no longer carry a "Reality check"
disclaimer (ADR-0025 §6) — they describe the actual, current target again, not a hypothetical
future vendor's.

**JT808 device-plane provisioning/identity gap closed (2026-08-09), now targeting the confirmed
2019 wire shape.** A source-code audit found the JT808 registration/authentication/location
handler stack (`services/device-gateway/src/vendors/jt808/`) was real and tested but permanently
wired to a fail-closed `NullDeviceProvisioningPort`. A new `ProjectionBackedJt808ProvisioningPort`
(mirroring the LSZ adapter's own equivalent pattern) resolves a device's `terminal_id` against the
shared, vendor-agnostic `DeviceRegistryProjection` (already indexed by both `terminal_id` and
`serial_number`, fed by `fleet_device`'s own `DeviceRegistered`/`DeviceActivated`/
`DeviceAssignedToVehicle` events over the broker) — a real, pre-provisioned device (registered →
activated → assigned to a vehicle, the same dashboard flow `RegisterDeviceWizard.tsx` already
provides) is correctly identified and resolved to its `device_id`/`vehicle_id`/`organization_id`
at `0x0100`; unknown/inactive/unassigned/suspended/retired devices all correctly reject
(`TERMINAL_NOT_FOUND`, connection closed — never auto-created, never pending). A new
`HeartbeatHandler` (`0x0002`) and a `touch()` call added to `LocationHandler` (`0x0200`) trigger
`DeviceSessionManager`'s pre-existing `AUTHENTICATED → ONLINE` promotion and `DeviceOnline`/
`DeviceOffline` publishing — both were already fully built, just never triggered before this.
**Field-width rework and `0x0102` auth-code lifecycle implemented (2026-08-11).** The
header/`0x0100`/`0x0102` field-width rework to the confirmed JT/T 808-2019 shape (`BCD[10]`
terminal phone, a protocol-version byte, wider manufacturer-ID/terminal-model/terminal-ID fields,
IMEI + software-version parsing in `0x0102`) is complete — `header.py`/`registration_body.py`/
`authentication_body.py` now parse the real 2019 shape. `0x0200`'s own basic-info layout was
confirmed byte-for-byte identical between the 2013 citation already implemented and the confirmed
2019 supplier spec (a citation-only fix, no parsing-logic change). The prior three-way `0x0102`
auth-code conflict (JT808 Technical Design's device-held-static-secret reading, the primary JT/T
808 spec's platform-issued-code reading, Backend LLD's Redis-rotating-token reading) is resolved
in favor of the platform-issued/echoed-back model per ADR-0025 §3 and now **implemented**:
`ProjectionBackedJt808ProvisioningPort.authorize_registration` mints a random code on `0x0100`
success, hashes it at rest in `Device.auth_key_hash` (an existing column, previously always
`None`) via a new `auth_code_hashing.py` (PBKDF2-HMAC-SHA256), `verify_auth_code` checks it by
hash comparison on `0x0102`; a new `DeviceAuthCodeIssued` event keeps `fleet_device`'s own
`Device.auth_key_hash` column mirrored via a new `DeviceAuthCodeProcessor` subscriber.

**JT/T 1078 video-signaling forwarding + the `services/jt1078/` relay build-out implemented
(2026-08-11), per ADR-0024 §1/§8 and ADR-0025 §5.** `device-gateway`'s `vendors/jt808/` adapter
gained a new `commands/` package: `video_signaling.py` encodes/decodes `0x9101`/`0x9102`/
`0x9105`/`0x9205`/`0x9201`/`0x9202` (downlink, platform → terminal) and `0x1205` (uplink resource-
list report) against the confirmed supplier spec's own §6.2/§6.3 tables — a deliberate refinement
of ADR-0024 §8's literal "backend publishes already-encoded body" wording: the Business API
publishes structured, business-meaningful fields only, and device-gateway itself owns the wire
encoding, keeping every byte of JT/T 808/1078 protocol knowledge inside the device-plane
deployable (the Anti-Corruption-Layer principle ADR-0009 established, unchanged). A new, command-
family-agnostic `PendingCommandTracker`/`CommandSender` give every platform-initiated command real
correlation-ID tracking (`.claude/rules/jt808.md` #6); `TERMINAL_GENERAL_RESPONSE` (`0x0001`) is
now a real `CommandAckHandler` (previously a placeholder). A new `RedisVideoSignalingConsumer`
receives command requests from the broker and forwards them. **A real Business-API-side publisher
of those requests now exists too (2026-08-12)** — see the `VideoProviderPort` paragraph below;
this consumer was built and tested against that publisher's exact wire contract.

`services/jt1078/` is now a real, tested relay, not an empty scaffold — **runtime: Python 3.11+,
asyncio, stdlib + the already-approved `redis>=5.0` only, zero new dependency** (evidence-based:
the direct device-plane sibling of `device-gateway`, same deployment/Redis precedent, and
`device-gateway` itself already proves stdlib-only asyncio can hand-roll a closed wire protocol at
production quality — applied identically here to the JT/T 1078 extended-RTP payload and a minimal
hand-rolled WS-FLV server, RFC 6455, no WebSocket library). Implements: spec-verified extended-RTP
ingest demux + subpackaged-frame reassembly; session lifecycle (create → active → ended/failed,
viewer-count tracking, idle/ingest-timeout sweeps, a device stop-signal reusing the same
`Jt1078SignalCommandRequested` wire contract `device-gateway`'s consumer expects); signed,
single-use, session-scoped viewer tokens (D5 — the relay performs no RBAC of its own, structurally
never reaches a media byte without one); a repackage-only FLV muxer; the WS-FLV viewer delivery
server. Full ingest → repackage → viewer path proven over real loopback sockets with synthetic
frames. **Not built this phase, disclosed not silently assumed:** AVC/HEVC sequence-header
(SPS/PPS) population from a real device's own parameter sets; HLS (live/WS-FLV only this phase).
**Never tested against the physical MDVR** — everything above is verified against the supplier's
own written specification and synthetic byte fixtures only. Docker: new `jt1078-relay.Dockerfile`
+ a `jt1078-relay` service block mirroring `device-gateway`'s exact shape (own container, own
published ports 7910/7911, same Redis instance).

**Business API `VideoProviderPort` → JT1078 relay wiring implemented (2026-08-12).** Closes the
"no Business-API-facing control endpoint" gap the paragraph above originally flagged, connecting
the three previously-independent pieces into one working request path: `VideoApplicationService`
→ `Jt1078RelayAdapter` (`backend/raad/modules/video/infra/adapters.py`, the first real
`VideoProviderPort` implementation) → `Jt1078RelayRpcClient` (`infra/jt1078_relay_client.py`), a
new Redis list-based BLPOP/RPUSH RPC (`raad:jt1078:session_requests` /
`raad:jt1078:session_responses:{request_id}`) → `services/jt1078`'s new `SessionRequestServer`
(allocates ingest coordinates, mints the signed viewer token) → the adapter publishes a
`Jt1078SignalCommandRequested` event on the **existing** `raad:events` broker stream, the exact
wire contract `RedisVideoSignalingConsumer` (above) already expects → the real `0x9101`/`0x9201`
JT808 command reaches the device. **This RPC channel is new and additive, not a replacement for
ADR-0024 §8**: device-gateway ↔ relay coordination stays broker-only, unchanged; the RPC exists
only because the backend ↔ relay session-request/response shape doesn't fit the broker's fan-out
Stream model. `VideoProviderPort.start_live`/`start_playback` were widened to take
`terminal_id`/`channel_no`, resolved once in `routers.py` from `fleet_device`'s own DTOs (no
second, adapter-internal cross-module lookup) — the same deliberate, minimal port-evolution shape
ADR-0022 already established a precedent for. No new route; the existing three `/video/*` routes
are unchanged, and `enforce_d5()` still runs first, before any of this is reached — no media byte
ever transits the FastAPI process, and no new authentication model was introduced.
`Jt1078RelayAdapter` is conditionally bound in `core/di/bootstrap.py` only when both a broker and
`device_plane.jt1078_signaling_url` are configured (a real DI-ordering bug — `VideoApplicationService`
bound before the conditional block, silently resolving `video_provider=None` even with a broker
configured — was found and fixed while wiring this in, mirroring `PlatformStatsApplicationService`'s
own documented precedent for the identical constraint). **Two things flagged, not silently
resolved**: the **relay**, not the backend, mints the viewer token (ADR-0024 §5 point 2 reads
"minted by the backend") — the backend never holds `JT1078_RELAY_VIEWER_TOKEN_SECRET`, so it
structurally cannot mint one itself; the authorization property that section actually protects (no
session decision happens outside the backend's own D5/RBAC check, which runs before the RPC is
ever made) is unchanged. And the relay's own session-lifecycle events are not yet consumed back
into `VideoSession` (`video/events/subscribers.py` is still empty, pre-existing, unchanged by this
phase) — `VideoSession` reaches `ACTIVE` once the RPC + device signal succeed, not on a confirmed
"media is flowing" signal, and ADR-0024 §16's own reconciliation-timeout safety net for a session
stuck in `REQUESTED`/`ACTIVE` does not exist yet. **Never tested against the physical MDVR** —
this wiring is unit/integration-tested against fakes only.

## Domain Vocabulary

- **Fleet** — the set of buses/vehicles operated by a school or transport operator.
- **Route** — a defined path a bus follows, with an ordered set of stops.
- **Driver** — the operator assigned to a bus/route.
- **Student transportation record** — the association between a student and the route/bus they ride.
- **Parent notification** — an alert sent to a parent/guardian about their child's bus (e.g., approaching stop, boarded, dropped off).

## Repository Status

The Business API backend (`backend/`) is a running FastAPI modular monolith with **all ten**
bounded contexts implemented end-to-end (domain → application → infra → API → database
migration), backed by a live PostgreSQL schema. Cross-cutting RBAC (seeded permission matrix),
tenant/region `ScopeResolver`, CR-1/D5 policy enforcement, the `audit_entries` write
architecture, the Redis Streams event broker, both background workers, and three scheduled jobs
are implemented and verified. A real CI/CD gate and contract-test suite exist for all four
deployables (backend, frontend, mobile, device-gateway). **Current per-feature status
(✅ Complete / 🟡 Partial / ❌ Missing / ⏸ Deliberately deferred) lives in `PROJECT_STATUS.md`
§3** — this section covers only the architectural facts, cross-module rules, and non-obvious
invariants a future change must not violate, not a status snapshot that will drift.

### Tech stack (decided)

- **Language/framework:** Python, FastAPI (async, modular monolith — `.claude/rules/architecture.md`).
- **Database:** **PostgreSQL** via the `asyncpg` driver (ADR-0002, superseding an earlier MySQL 8.x
  decision — see `.claude/rules/database.md`). **Redis** backs `tracking`'s read-only
  `RedisLatestPositionPort` and, independently configurable (`RAAD_BROKER__URL`), the event
  broker (ADR-0008: Redis Streams) plus its `LockPort`/`DeadLetterQueue`.
- **ORM/migrations:** SQLAlchemy 2.x async + Alembic, revisions in `backend/migrations/versions/`.
- **Dependency injection:** a small hand-rolled composition root (`backend/raad/core/di/`), not a
  third-party DI framework.
- **Dev tooling** (pytest, ruff/mypy): still **not formally approved** — `backend/pyproject.toml`'s
  own comments track this as an open item. `black` is applied inconsistently across the codebase
  — don't assume every file is currently `black`-clean.

### Completed bounded contexts

Each has the fixed `api/application/domain/infra/events` module shape
(`.claude/rules/backend.md` #1), registered in `core/di/bootstrap.py` and
`interfaces/http/api_v1.py`. The notes below cover durable architectural facts only — what's
deliberately *not* built, cross-module id-handling rules, and non-obvious invariants — not
implementation history (see `PROJECT_STATUS.md` §3 for current per-feature status).

- **IAM** — users, JWT auth, seeded RBAC (`role_permissions`, ADR-0004) — `require_permission`
  resolves for real on every route. `users` starts empty on every fresh deployment, deliberately —
  no migration/seed creates an account, since every documented way to create a `User`
  (`POST /users`) requires an already-authenticated in-scope admin caller. `python -m
  raad.interfaces.cli.bootstrap_founder` is the one-time, operator-invoked bootstrap CLI (never a
  seeded row or an unauthenticated HTTP endpoint) — see `docs/runbooks/founder-bootstrap.md`.
  **ADR-0023** adds `GET /me`/`/me/students`/`/me/driver-profile` — see "Canonical `/me`" below.
- **Organization** — organizations, regions, tenant hierarchy, `region_assignments`/
  `support_assignments` backing a real `ScopeResolver` (ADR-0005).
- **Fleet Device** — vehicles, devices, cameras, device↔vehicle assignment lifecycle. RAAD owns
  and manages all GPS/MDVR hardware; schools never register, configure, or view device internals.
  `org_admin` holds **zero** `fleet_device.devices.*` permissions except the single ADR-0018
  `.read` grant below — `fleet_device.vehicles.*` stays fully granted, since vehicles are
  legitimately school fleet data. `devices` carries `imei`/`iccid`/`serial_number` (nullable,
  globally unique like `terminal_id`) for hardware-intake theft/fraud/RMA workflows.
  `VehicleApplicationService.get_vehicle_by_id` embeds only `tracking_status.last_seen_at` —
  deliberately no derived `is_connected` boolean, since no source in this module can answer
  "online right now" honestly — this is the *only* device-derived data an Org Admin session can
  ever reach; `list_vehicles` leaves it `null` to avoid an N+1 lookup per page. **ADR-0018**
  added `device_inventory` — a platform-scoped, pre-tenant pool with deliberately **no**
  `organization_id` column, "like `regions`/`plans`" — via a `DeviceInventoryItem` aggregate
  (`manufactured/in_stock/allocated/scrapped`). Two RAAD-only routes: `POST /device-inventory`
  (receive stock) and `POST /device-inventory/{id}/allocate` (allocates to an Organization,
  creating the `devices` row via the existing `Device.register()` in the same transaction,
  linked back by `devices.inventory_id`). **No `GET /device-inventory` list/detail route
  exists** — ADR-0018 documents only the two `POST` routes (routes are contract-driven here, not
  capability-driven) — a flagged real usability gap, not silently invented around. Allocation
  reuses the inventory item's own `serial_number` as the new device's `terminal_id` (confirmed
  with the user: LSZ has no real JT808 `terminal_id` concept; `serial_number` is already its wire
  identity — grounded in ADR-0009/0010/0015). `device_status_log` (Database Design §7.3) remains
  documented-but-not-built.
- **Tracking** — vehicle positions, geofence crossings. `RedisLatestPositionPort` is read-only;
  the JT808 Technical Design names the device-plane service itself, not this backend, as the
  writer of `vehicle:{id}:last` — `TrackingApplicationService.record_vehicle_position` persists
  history only, never also writes Redis. Both routes enforce `TrackingVisibilityPolicy`
  (`.claude/rules/security.md` #4's four-dimension predicate) via
  `interfaces/http/policy_guards.resolve_tracking_decision` — ADR-0006 resolves the D4-vs-CR-1
  conflict (safety-over-billing wins for genuinely live position during an active trip; trip
  history stays fully CR-1-gated).
- **Transport Operations** — `Student`, `Parent`, `student_parents` M:N link, `Driver`,
  `Route`+`Stop` child entity, `Trip`, and `StudentAssignment` ("the CR-1 access gate"). Only
  `trip_students` (the roster snapshot, Database Design §6.9) remains unbuilt — its data source,
  `student_assignments`, only recently landed, so `Trip` ships as vehicle+driver+route only, no
  student roster. The `/drivers` REST resource has no documented row in API Contracts §4.3 — built
  anyway on Database Design §6.1/ADR-0001's table ownership, the same uniform-CRUD precedent
  `student_parents` established. `Route.remove_stop`/`move_stop` and `Trip.interrupt`/`resume` are
  implemented and unit-tested but have no approved HTTP route this phase — the same
  "use-case-exists-no-endpoint-yet" posture `fleet_device`'s `RegisterCameraCommand` established.
  **`Trip.vehicle_id`/`StudentAssignment.vehicle_id` are opaque, format-validated-only
  cross-module ids with no existence check** — `transport_ops` cannot perform a cross-module DB
  read (`.claude/rules/backend.md` #3), and ADR-0003 (the only cross-module coordination design in
  this codebase) covers a write workflow, not read/validation; this mirrors the existing
  `Parent.user_id`/`Driver.user_id` precedent. **Known, unresolved event-catalog collision:**
  `StudentAssignment`'s four revocation events (`StudentAssignmentRemoved`/`StudentTransferred`/
  `StudentGraduated`/`StudentDisabled`) share three exact `event_type` strings with `Student`'s
  own status-change events — distinguishable only by `aggregate_type`, never disambiguated in the
  LLD's event catalog.
- **Billing (C8)** — `Plan`, `Subscription`, `Invoice`, `Payment` (no `retry()` — a retry is a
  brand-new `Payment.initiate(...)` with a fresh idempotency key), `TransportFee` — **removed by ADR-0040**,
  migrated into `school_erp.StudentInvoice` (see ERP Finance below). `Plan`/`Subscription` are no
  longer read-only — `Plan` has the ADR-0040 §5 write surface (`POST/PATCH /billing/plans`,
  `/activate`, `/disable`, Founder-only) and `Subscription` has the ADR-0039 platform-admin
  lifecycle actions (suspend/reactivate/extend-grace, `founder`/`finance_staff`).
  **Permanent gotcha:** `payments.idempotency_key` is `CHAR(64)` per the schema authority, and
  PostgreSQL blank-pads `CHAR(n)` storage on `SELECT` (unlike `VARCHAR`) — `infra/mappers.py`'s
  `model_to_payment` strips the padding before it reaches the domain layer; any future `CHAR(n)`
  column needs the identical treatment. A declined payment marks `Payment` `failed` and leaves the
  invoice unchanged (a resolved documentation conflict: `invoices.status` has no `failed` value in
  Database Design §8.3, despite Phase-2's narrative saying to mark the invoice failed). **Superseded
  by ADR-0022** — see "Payment Provider Architecture" below for the current design. ADR-0016
  removed the parent-billing path outright — see Business Model above.
- **Notifications (C7)** — `Notification` (create/mark_read, the in-app store) and `DeviceToken`
  (FCM registration). **`GET /notifications`/`GET /notifications/{id}` are scoped by personal
  ownership** (`recipient_user_id = principal.user_id`), **not tenant** — the first endpoints in
  this codebase scoped that way; a non-owner request 404s, never 403s, generalizing Backend LLD
  §14.3's "404-over-403 avoids confirming existence of out-of-scope data" from cross-tenant to
  cross-user. `notification_preferences` (Database Design §7.7) is unbuilt — no document gives it
  a route. **Real, unresolved event-contract conflict:** API Contracts §13.2 documents a single
  `student.assignment_changed` wire event with a `new_status` payload field; the actually-shipped
  `transport_ops` events are the four separate ones above, with no `new_status` field and no
  translation layer anywhere in this codebase. `notifications.data_json` established this
  codebase's first `JSONB` column (ADR-0002).
- **Reporting (C9)** — `ReportRun` (request/start/succeed/fail) is the only aggregate built.
  **Real, unresolved documentation gap:** `ReportDefinition` (Phase 2 §2/§10.1's conceptual
  pairing with `ReportRun`) has no table anywhere in Database Design (the schema authority) and no
  API route manages one. `ReportType` is therefore an opaque, non-empty, length-validated string
  (`report_runs.definition_key`), not a closed enum — no document gives exact wire-format values.
  No list route is documented, so none exists. Actual report rendering (PDF/Excel) is out of
  scope — `ReportRendererPort` is unbound (see Known gaps below).
- **Video (C6)** — `VideoSession` (`request_live`/`request_playback`/`activate`/`end`/`fail`) is
  the only aggregate built — `playback_requests` is read as descriptive elaboration of
  `window_start`/`window_end`, not a second aggregate. **Native JT1078 is explicitly not
  implemented** — built around an unbound `VideoProviderPort` abstraction (MVP: a hardware/vendor
  video API). All three routes call `interfaces/http/policy_guards.enforce_d5`
  (`.claude/rules/jt1078.md` #1: "Parents have zero reachable path to video, anywhere, ever")
  before any application-service call, resolving `organization_id` via `fleet_device` (no
  cross-module DB read). `video_sessions` carries no `stream_url`/token column — that stays
  Redis-owned by the (not-yet-built) JT1078 service; a bound provider's return value is surfaced
  only in the API response, never persisted.
- **Platform & Audit (C10)** — `AuditEntry` (`GET /admin/audit`, read-only) and `SystemSetting`
  (`GET`/`PATCH /admin/settings`) are built; `Integration` (Database Design §8.9) is not — no
  document gives it any lifecycle verbs or route. **`AuditEntry` is never created through this
  module** (ADR-0007): `audit_entries` is a shared-kernel table, written transactionally by every
  *other* module's own `UnitOfWork.commit()` via `core.audit.writer.AuditWriter`. `platform_audit`
  is purely the read side.

### Architecture patterns in use

All ten completed contexts apply the same patterns identically, enforced by an automated
`tests/architecture/` gate suite (ten tests: domain purity, layer dependency direction, module
boundaries, API-layer boundaries), not just asserted:

- **Clean Architecture / layered dependency direction:** `api → application → domain`; `infra`
  implements interfaces `domain` defines; domain never imports FastAPI or SQLAlchemy
  (`.claude/rules/backend.md` #2).
- **DDD:** aggregates with buffered domain events (`_AggregateRoot._record()` /
  `pull_domain_events()`, deliberately duplicated per module rather than shared), value objects,
  domain-owned invariants.
- **Repository pattern:** one `SqlAlchemy<Entity>Repository` per aggregate, composing
  `core.db.repository.SqlAlchemyRepositoryBase`; every repository keeps an in-memory identity map
  so in-place aggregate mutations get re-projected onto their ORM row via
  `flush_tracked_changes()` immediately before commit.
- **Unit of Work:** `core.db.unit_of_work.SqlAlchemyUnitOfWork`, extended per module to bundle
  that module's repositories onto one transaction boundary; `commit()` always flushes tracked
  changes, then delegates to the base class's outbox-write-then-session-commit.
- **Domain events + transactional outbox + transactional audit trail:** every state change
  buffers `DomainEvent`s on the aggregate; `commit()` writes them to the `outbox` table **and**
  the `audit_entries` table, in the *same* transaction as the business rows
  (`core/events/outbox.py`, `core/audit/writer.py` — ADR-0007) — no event without a committed
  change, no committed change silently missing its event or audit row. The outbox's publish/relay
  side is bound whenever a broker is configured (ADR-0008); `audit_entries`' read side
  (`GET /admin/audit`) has no such dependency and is fully live regardless.
- **Dependency injection:** one composition root, `core/di/bootstrap.py`; unbound dependencies
  fail loudly (`LookupError`/`NotImplementedError`) rather than resolving to a fake.
- **RBAC + tenant/region scope + domain policies (ADR-0004/0005/0006):** `require_permission` and
  `get_scope`/`ScopeResolver` both resolve for real on every route in every module.
  `interfaces/http/policy_guards.py` (outside any single module, since it orchestrates multiple
  modules' application services) is the CR-1/D5 enforcement point — `TrackingVisibilityPolicy` on
  both `tracking` routes, `VideoAccessPolicy` on all three `video` routes.

### Project structure (current)

```
backend/
├── raad/
│   ├── main.py            # ASGI app factory / composition root wiring
│   ├── core/               # cross-cutting kernel: config, security, tenancy, db, events, audit,
│   │                       # errors, logging, di, ids, time, workers
│   ├── modules/             # one package per bounded context, each:
│   │   └── <context>/
│   │       ├── domain/      # entities, value objects, domain events, repository interfaces
│   │       ├── application/ # commands, queries, DTOs, application services, ports
│   │       ├── infra/        # SQLAlchemy models, mappers, concrete repositories, UnitOfWork
│   │       ├── api/          # FastAPI routers, request/response schemas, DI deps
│   │       └── events/       # publishers/subscribers
│   └── interfaces/http/     # api_v1 router aggregation, shared deps, middleware, error handlers
├── migrations/               # Alembic env.py + versions/
└── tests/                    # unit/, integration/ (live-DB round trips), contract/, architecture/
```

### Migration status

- **Engine:** PostgreSQL (ADR-0002). Single linear Alembic chain, no branches, in build order:
  `iam → organization → fleet_device → tracking → transport_ops (student → parent →
  student_parents → driver → route → trip → student_assignment) → billing → notifications →
  reporting → iam (role_permissions, ADR-0004) → organization (region/support_assignments,
  ADR-0005) → video → core (audit_entries, ADR-0007) → platform_audit (system_settings)` (head,
  plus the RBAC-grant/payment/session-cap/analytics/`/me` migrations layered on since — see each
  ADR for its own revision).
- **Verified zero drift:** `alembic check` reports clean against the live schema; the full chain
  round-trips (`upgrade → downgrade → upgrade`) with no orphaned objects. **Permanent rule:**
  every migration introducing a PostgreSQL native `ENUM` type must include an explicit
  `DROP TYPE` in `downgrade()` — `alembic revision --autogenerate` never emits this itself, and
  omitting it breaks re-upgrade after a downgrade.
- `migrations/env.py` imports `infra/models` from all ten modules plus `core.audit.writer` — keep
  this in sync 1:1 with which modules/shared-kernel packages have a model-bearing source file.

### Known gaps (tracked, not hidden)

Full history of every closed phase (Final Backend Completion, Pagination/Filtering/Sorting,
WebSocket, Tenant Isolation Security Audit, and others) lives in `PROJECT_STATUS.md` §9. What
remains here is what's still genuinely open, plus two flagged, unresolved documentation
conflicts (do not silently pick a side on either):

- **`PaymentProviderPort` is resolved (ADR-0022, Stripe)** — see "Payment Provider Architecture"
  below. `VideoProviderPort`/`ReportRendererPort` remain unbound — no vendor/hardware video
  adapter and no report-rendering engine exist yet, both "fail loudly, don't fake it." Load
  tests (`docs/business/...Phase2...` §13.1 NFR targets) are not yet written —
  `testing/load/` is scaffolding only.
- **`ReportDefinition`** (Reporting, above) has no schema-authority table — will need an approved
  documentation update before report content generation can be meaningfully implemented.
- **The `student.assignment_changed`-vs-four-separate-events conflict** (Notifications, above) —
  will need an approved documentation update, not code-level invention, before the Notification
  Worker's event-contract handling can be reconciled with API Contracts §13.2.
- RBAC (`role_permissions`) and `ScopeResolver` grants are editable only via Founder-only routes
  (`POST /roles/{role}/permissions`(`/revoke`), `POST /scope-assignments/regions`/`/support`
  (`/revoke`)) — reachable at the application layer only before this, the same
  "use-case-exists-no-endpoint-yet" posture as `Route.remove_stop`/`Trip.interrupt`.
- **Event broker: Redis Streams (ADR-0008)**, bound whenever `RAAD_BROKER__URL` is configured.
  Notification Worker and Report Worker are both built (`interfaces/workers/`); three scheduled
  jobs run under `RedisLockPort` (`prune_vehicle_positions`, `sweep_expired_subscriptions`,
  `reconcile_expired_payments`). **Trip generation is deliberately not registered** — no document
  gives a schedule/recurrence data model to generate a `Trip` from.

## Permanent Engineering Lessons

Bugs found during implementation that represent a durable rule for future code, not just history
— apply these proactively rather than rediscovering them:

- **Tenant scope is enforced centrally, at the repository layer (ADR-0021) — this is the
  mandatory pattern for any new tenant-owned resource.** `SqlAlchemyRepositoryBase` takes the
  caller's `TenantRegionScope` at construction and applies it inside `get_by_id`/`list_page`/
  `list_all`/`list_cursor_page` via `_apply_scope` (`scope_by_own_id=True` only for
  `Organization`, the one aggregate that *is* the tenant root). **Never rely on a call site
  remembering to filter by `organization_id`** (`.claude/rules/backend.md` #4) — a live-reproduced
  vulnerability (a brand-new Org Admin's `GET /vehicles` returning other organizations' vehicles)
  found this exact mistake repeated across every module before the fix. Out-of-scope
  single-resource access 404s, never 403s. Any creation command that accepts a client-supplied
  `organization_id` needs an explicit `_enforce_own_organization`-style check too — the repository
  fix alone doesn't close a write-side IDOR on a command with no cross-aggregate reference to
  transitively validate against.
- **Aggregate-less domain events must pass `aggregate_id=None`, never a composite string.** A
  composite id like `f"{role}:{permission}"` reliably exceeds `outbox.aggregate_id`'s `CHAR(26)`
  and raises `StringDataRightTruncationError` in production despite passing every fake-backed
  unit test (a fake repository can't catch a real column-width constraint). `RolePermission`/
  `ScopeAssignment`-style "pure grant/revoke reference data" aggregates have no real minted ULID
  identity to begin with — `DomainEvent.aggregate_id` is `str | None` specifically to allow this.
- **Any datetime read back from Postgres and later compared against `Clock.now()` (tz-aware) must
  go through this codebase's existing `_aware_utc`/`_naive` helpers on *every* datetime field on
  that mapper, not just the one that first crashed.** `model_to_user` originally missed this on
  three of four datetime fields even after the crash on the fourth was fixed and understood.
- **Any *optional* hardening layer bound to Redis (rate limiting, caching) must fail open on
  `RedisError`** — logged once, never cascade-failing the endpoint it protects. Proven necessary
  when a configured-but-unreachable Redis took down `/auth/login` entirely until the middleware
  was fixed to distinguish "unbound" from "bound but down."
- **The broker and the cache share one `maxmemory` budget in this MVP topology, so
  `maxmemory-policy` is `noeviction`, never `allkeys-lru`.** An unconsumed outbox Stream entry is
  a lost domain event forever, not reconstructable state (unlike the cache side — latest
  position, geofence state, rate-limit counters), so silent eviction under memory pressure is
  never acceptable while broker and cache share one Redis instance. Splitting them onto separate
  processes so the cache side could safely use `allkeys-lru` is a documented future step, not
  attempted (`.claude/rules/architecture.md` #7: no premature microservices).
- **Any `CHAR(n)` column needs its padding stripped on read**, the same way `model_to_payment`
  strips `payments.idempotency_key`'s blank-padding — PostgreSQL pads `CHAR(n)` on `SELECT`
  (unlike `VARCHAR`), and the domain layer must never see the padding artifact.
- **Changing `--requirepass` on the shared Redis service requires updating its healthcheck in the
  same change.** A plain `redis-cli ping` healthcheck starts failing with `NOAUTH` the instant a
  password is added, marking every container in the stack "unhealthy" — the fix needs
  `CMD-SHELL` (not `CMD`, which never expands shell variables) plus `redis-cli -a
  "$REDIS_PASSWORD" --no-auth-warning ping`.
- **Prometheus counters must be labeled by the matched route *template*, never the raw request
  path** — labeling by raw path creates one time-series per resource ID (unbounded cardinality).
  `RequestLoggingMiddleware` reads `request.scope["route"].path` (populated by Starlette's own
  routing by the time `call_next` returns), falling back to the raw path only for a genuine 404.
- **Never log a database/cache connection string with its credential in plaintext** — redact
  `user:PASS@` down to `user:***@` on every log line, including inside operational shell scripts
  (`scripts/db/backup.sh`/`restore.sh` both originally logged the real password until this was
  caught during live verification).
- **A vendor-supplied field must be clamped/validated at the adapter boundary before it reaches
  domain logic that assumes it's already in range.** The LSZ vendor adapter
  (`services/device-gateway/src/vendors/lsz/handlers/position_handler.py`) was passing
  out-of-range `heading_deg`/`alarm_flags` straight through, silently failing *every* real
  position event (both of the vendor's own documented worked examples triggered it) until this
  was caught by live verification, not by any unit test.
- **Every hand-rolled `async def run_forever(self): while True: await self.poll_once()` consumer
  loop must catch and log per-iteration exceptions, never let one propagate out of the loop.**
  Found live (2026-08-19, ADR-0030 end-to-end verification against the physical bench unit): a
  single `redis.exceptions.BusyLoadingError` (Redis reloading its dataset — but any transient
  Redis error has the identical effect) on `services/jt1078/src/session/session_request_server.
  SessionRequestServer.run_forever`'s very first iteration silently killed that `asyncio.Task`
  for the rest of the process's life — nothing ever awaits or logs a fire-and-forget task's
  result until shutdown, so 22+ real, live session-creation requests piled up completely
  unprocessed with zero error output until the process was later stopped and `stop()`'s own
  `await self._session_request_task` finally surfaced the buried exception. The exact same
  unprotected pattern existed in two more places — `services/device-gateway/src/registry/
  redis_device_registry_consumer.RedisDeviceRegistryConsumer.run_forever` and
  `.../vendors/jt808/commands/redis_video_signaling_consumer.RedisVideoSignalingConsumer.
  run_forever` — fixed identically, all three now `catch Exception, log, `asyncio.sleep(1)`,
  continue`, matching the resilience this codebase's own `backend/raad/core/workers/base.py
  Worker._tick` already established as the correct shape for a supervised polling loop.
- **A Redis-backed in-memory projection needs an explicit, consumer-group-independent replay on
  cold start — an incremental consumer group alone is not enough.** Found in the same live
  session: `device-gateway`'s `DeviceRegistryProjection` is a plain in-memory `dict`, nothing
  about it survives a process restart, but the Redis consumer *group* reading it into existence
  (`device-gateway-registry`) is itself durable Redis state — its delivery cursor persists across
  restarts. A restarted process therefore combined an empty projection with an already-caught-up
  group, and `xreadgroup(..., {stream: ">"})` returned nothing, ever, for any device registered
  before the restart (`terminal_not_found` on a real, previously-working JT/T 808 registration).
  Fixed by `RedisDeviceRegistryConsumer.replay_from_start` — a one-time raw `XRANGE` (not
  `XREADGROUP`, so it never touches the group's own cursor) that rebuilds the full projection
  before any vendor adapter starts accepting connections (`gateway.DeviceGateway.start`),
  leaving the incremental consumer-group loop to handle only what's genuinely new afterward.
- **A BCD-encoded identity field re-derived in two different wire protocols is not guaranteed to
  be the same width.** JT/T 808-2019's own terminal-phone `terminal_id` is `BCD[10]` (20 hex
  digits, ADR-0025 §2); JT/T 1078's own extended-RTP ingest frame carries the *same* underlying
  SIM/phone-number identity as its own, narrower `BCD[6]` (12 hex digits) "SIM card number"
  field — the same value, right-justified/zero-padded into the wider field, not two different
  identities. `services/jt1078/src/session/session_manager.SessionManager.
  resolve_ingest_by_terminal_id` compared the two with plain `==` and could therefore never
  match a real device's ingest connection to its own session — confirmed live: the device
  correctly dialed the relay's ingest port and streamed valid frames, every one rejected as
  `unsolicited_ingest_connection_rejected` regardless of correctness. Fixed by matching on the
  narrower field's own trailing-suffix length (`_terminal_id_matches_sim_card_number`), not
  exact equality. **Any future cross-protocol identity comparison between this vendor's
  JT/T 808 and JT/T 1078 fields must check each spec table's own stated byte width first, never
  assume two identity-shaped fields are directly comparable.**
- **`docker-compose.yml` must wire every config value an adapter's own `from_env()` reads — an
  unset one degrading to a silently-wrong default is worse than a missing one that fails loudly.**
  `services/jt1078/src/config.RelayConfig.effective_public_ingest_host` falls back to
  `ingest_host`'s own default, `0.0.0.0` — a *bind* address, structurally never a valid
  destination — when `JT1078_RELAY_PUBLIC_INGEST_HOST` is unset. Live-verified: the device
  acknowledged every `0x9101`/`0x9201` (a wire-valid command), because `0.0.0.0` is syntactically
  a fine IP for that field: only the device's own subsequent, silent inability to dial it exposed
  the gap, and the JT808 side of the exchange gave no indication anything was wrong. Now wired in
  `docker-compose.yml`, documented in `docker/.env.example` with no safe universal default (the
  reachable address depends on network topology this file cannot know), and set to a real value
  in this environment's own `docker/.env`.
- **Two servers of the same kind on one host will silently split the environment in two, and
  every ordinary check will agree while they do.** Local development ran a native Windows
  PostgreSQL 17 *and* Docker Compose's `postgres` service, both bound to `0.0.0.0:5432` — Windows
  lets both bind without either erroring, and the native one won every loopback connection, so
  Docker's published port was shadowed and the container database was unreachable from the host
  entirely. Both held a database named `raad`, both accepted the same-shaped URL, and for a time
  both reported the same Alembic revision. The application wrote to one; Alembic and the whole
  test suite read the other. Nothing failed. The damage was epistemic: a schema claim verified
  against one server was read back against the other, so `alembic check`'s perfectly accurate
  "Target database is not up to date" was misdiagnosed as a stale version marker and nearly
  "fixed" with `alembic stamp head` — which would have marked two genuinely unapplied migrations
  as applied and left `video_purpose` permanently missing `intercom`. The two servers also
  disagreed on the login role (`postgres` vs `raad`), a second axis the URL shape hid just as
  well. **Rules that follow.** (1) Publish a containerised service on a host port that cannot
  collide with a conventional local install of the same software (`POSTGRES_PORT=5433`), and
  record *why* in `.env.example`, or the next person will helpfully set it back. (2) Address it
  as `127.0.0.1`, never `localhost` — a name can resolve to a different listener than the one
  intended. (3) **Never conclude anything about "the database" from a connection other than the
  one under test**: a database name, a port and a migration revision are all non-unique, so
  identity must come from `select version()` plus `data_directory`, read on the same connection
  as the claim. (4) Assert that identity in the test suite itself
  (`backend/tests/integration/test_database_identity_guard.py`), configuration-driven so CI's own
  server still passes — a split that announces itself costs minutes; one that does not costs days.
- **A permission string is not a grant.** `require_permission(Permission("x"))` compiles, passes
  every unit test, and 403s every caller in production if no migration ever inserted `x` into
  `role_permissions` — the string is checked against data, and nothing links the two. Two ADR-0040
  routes shipped that way and made the whole Reports feature unreachable. **Whenever a route
  introduces a permission string, diff the set used across `api/routers.py` against the set every
  migration grants** (a dozen lines of `re.findall`), and grant it in the same change.
- **One permission covering many resources cannot be the whole authorization gate.** Where a
  single route serves a catalogue of things with different audiences —
  `GET /reports/{definition_key}/export` over eleven definitions — the per-resource rule
  (`ReportDefinition.roles`) must be enforced at the point of *use*, not only where the catalogue
  is *listed*: a caller can always name a key they were never offered. This is what stood between
  an Org Admin and a cross-tenant export of every organization's invoices.
- **A "cap" larger than the layer below allows is an error, not a smaller result.**
  `OffsetPageRequest` rejects `page_size > MAX_PAGE_SIZE` in its constructor, so a caller asking
  for 1000 rows got a `ValidationError`, not 100 rows. Page up to the cap
  (`core/di/report_definitions._collect`) rather than requesting it in one go, and keep the true
  pre-cap total so a truncated view can say so.
- **Pydantic v2 turns any underscore-prefixed class attribute into a `ModelPrivateAttr`.** A
  config tuple named `_money_fields` read back as a descriptor, and `x in cls._money_fields`
  raised `TypeError` on every request that carried an amount — the entire `school_erp` write
  surface, 500ing in production against a green suite. Configuration a validator reads must be a
  `ClassVar` with a plain name. More generally: **the unit tests call application services
  directly and never build a request model, so anything living purely inside a Pydantic schema is
  untested by default** — `tests/unit/test_school_erp_api_schemas.py` is the pattern for closing
  that seam.
- **Where two layers both quantise money, they must round identically, and the outer one wins.**
  `Money` documents explicit `ROUND_HALF_UP` (a bursar expects 10.005 → 10.01), but the API schema
  and the application-layer `_decimal` helpers quantised first with `quantize`'s default —
  ROUND_HALF_EVEN — leaving the domain's own rule nothing to act on. A rounding convention stated
  in one layer and defaulted in the layer above it is not in force.
- **`GROUP BY` on a nullable column silently produces a NULL bucket, and `x or ""` merges it with
  a real one.** `sum_by_vehicle_between` grouped expenses by a nullable `vehicle_id`; the caller
  keyed the map by `vehicle_id or ""`, so every unattributed cost was charged to the Vehicle
  Financial Overview's "Unassigned" row — two different meanings of "no vehicle" collapsed onto
  one key. Exclude NULL in the query when the aggregate is per-entity, and never map "absent" to
  the same key as "absent on the other side of the join".
- **A renderer must coerce what a builder hands it.** One builder leaking a `BillingPeriod` value
  object into a cell produced a perfectly good PDF (reportlab `str()`s it) and a 500 for XLSX
  (openpyxl raises). When two backends consume the same intermediate structure, normalise at the
  boundary — the format that happens to be forgiving is not proof the data is right.
- **Audit actor columns are stamped in one place: `SqlAlchemyUnitOfWork.commit()`.**
  `created_by`/`updated_by` come from the request's bound user (`principal_id_var`, set by the
  HTTP middleware), never from a repository or a call site. Workers and webhooks bind nobody and
  correctly write NULL ("system"). Stamp `updated_by` only on rows `session.is_modified()`
  reports as changed. Repositories re-project every tracked aggregate onto its row before
  commit, including rows that were only read, so stamping all dirty rows would turn every read
  into an UPDATE and a `row_version` bump. `tests/integration/test_unit_of_work_actor_columns.py`
  is the guard.
- **A payment-provider webhook confirming captured money must be acknowledged even when it
  cannot be applied.** If the invoice was voided or settled by another payment while the charge
  was in flight, raising returns a non-2xx and the provider retries indefinitely, while the money
  is real either way. Keep the payment PAID, leave the invoice and subscription untouched, and
  record `PaymentRequiresReview` for a manual refund (`_apply_paid_side_effects`, finance P0.3).
  Every new rule that makes an invoice unpayable needs this branch checked in the same change.
- **A total that adds `amount` columns must prove it adds one currency.** `SUM(amount)`
  labelled with `MIN(currency)` silently produces a plausible, wrong figure. Every finance
  aggregate has a sibling `currencies_*` query with the *same* filters, and the service refuses
  (409) when the set has more than one element. Keep the two filter sets identical when either
  changes.
- **A lost race and a refused constraint are 409/422, not 500 (Known Issue #16, closed by
  ADR-0048 §6).** `StaleDataError` and `IntegrityError` are SQLAlchemy exceptions, outside the
  `AppError` hierarchy, so they bypassed the status table and answered 500 — the loser of two
  simultaneous payments on one invoice was told the server crashed. They are mapped once, at the
  edge (`core/errors/handlers.py`), by SQLSTATE; the transaction is already rolled back when they
  arrive, so only the status changes. Never catch them per call site to "fix" a 500.
- **Every `AppError` subclass needs an explicit row in `core/errors/handlers._STATUS_TABLE`.**
  The fallback is 500, so a plain `DomainError` — a business rule correctly refusing input —
  answered as a server fault, logged as `unhandled_app_error` and paged an on-call. Base classes
  go *below* their subclasses in that list, since it is walked most-specific-first.

## Frontend Implementation Status

The React web dashboard (`frontend/`) follows `docs/architecture/frontend-flutter-master-roadmap.md`
(phases F0–F13 for React, M0–M5 for Flutter). Design source: `docs/architecture/RAAD Console
(Standalone).html` (the approved interactive mockup) and `docs/architecture/logo-raad.png`
(shield + location pin, brand blue `#1E63FF` / brand green `#2FBF4F`). The mockup was **extracted
into a design system, not converted 1:1** — three flagged departures: (1) ad-hoc pixel values
rationalized into one scale (`styles/tokens.css`); (2) the smallest label text raised to an 11px
legibility floor; (3) several interactive elements with no real accessibility semantics (a
non-interactive settings toggle `<div>`, a drawer with no dialog role/Escape handling) rebuilt
with real ARIA/keyboard support. `Skeleton`/`EmptyState` components exist because every
real network-backed view needs both — the mockup itself depicts neither.

**Two-dashboard architecture, not one app with a role switcher** (the mockup's "tap role to
switch view" was a demo convenience only — a `Principal` has exactly one role per session):

- **Platform Dashboard** (`/platform/*`) — Founder, Regional Manager, Support Staff, Finance
  Staff. Manages the whole platform, including tenant provisioning (`/platform/organizations`).
- **Organization Dashboard** (`/org/*`) — Org Admin only, scoped server-side to their own
  organization; no "Organizations" nav item.
- Driver/Parent have **no web dashboard** — both are mobile-only (`.claude/rules/flutter.md` #1);
  `MobileOnlyPage` shows a clear redirect message if either reaches the web login.

This mapping lives in `shared/auth/dashboard.ts`; per-role nav trees in `app/layout/navConfig.ts`.
**Live Video is absent from every platform role's nav**, not just hidden from Parents — a
deliberate reading of `.claude/rules/api.md` #2 ("Org-Admin only," not "Org-Admin plus RAAD
staff"). Finance Staff's nav is pruned to Dashboard/Organizations/Billing/Reports
(`.claude/rules/security.md` #3's "billing scope only") — presentation only
(`.claude/rules/frontend.md` #2); the backend's RBAC matrix remains the real gate regardless.

**Phase F0** (design tokens, component library, app shell, routing, `PlaceholderPage` for every
unbuilt route) is complete. New deps this phase: `lucide-react` (the mockup's icon set is Lucide's
exact names), `@fontsource/manrope`/`sora`/`jetbrains-mono` (self-hosted, replacing the mockup's
Google Fonts CDN calls), `@tanstack/react-table` (headless table logic; sorting/pagination stay
server-driven per API Contracts §7/§8), `clsx`. **The dashboard home page shows no fabricated
KPI numbers** — no aggregate summary endpoint existed at the time, and fabricating numbers would
break this project's "fail loudly, don't fake it" posture (closed later by ADR-0020, above).

**Phases F1–F5 and the Device Domain Overhaul are complete** (Organizations/Regions, Users,
Vehicles/Devices, Students/Parents/linking, Drivers/Routes/Stops) — each entity gets one shared
component pair reused across both `/platform/*` and `/org/*` where both dashboards need it.
`/org/devices` was **removed entirely**, matching the backend's `org_admin`-holds-zero-device-
permissions posture — `VehiclesPage`'s own "Tracking" drawer section (`last_seen_at` only) is the
only device-derived data an Org Admin session can reach.

**Phase F6 — Trips & StudentAssignment** is complete. **A real backend whitelist gap was found
while building this, not silently worked around:** `Driver`/`Route` repositories (`transport_ops`)
whitelist only `status` as a filter — no `organization_id` — while `Vehicle` (`fleet_device`)
does whitelist it. `ScheduleTripForm`'s vehicle picker is therefore organization-scoped for real;
its driver/route pickers are deliberately global, with a hint that a cross-organization pick will
be rejected server-side (the backend's own `DomainError`, surfaced verbatim, is the real safety
net — never a client-side filter that can't be built honestly). **`StudentAssignment` — "the CR-1
access gate" — deliberately has no dedicated nav page**, matching the approved mockup: built as a
second section on `StudentsPage`'s own detail drawer, a flagged, narrow exception to
`.claude/rules/frontend.md` #1's "no cross-folder `api.ts` import" discipline (a component import,
not a duplicated data read). Shows only the current active assignment, not a history list — the
response carries no `assignedAt`/`endedAt` to order past rows by.

**Map provider: Mapbox GL JS (ADR-0011, user-confirmed)**, behind a pluggable
`shared/map/MapProvider.ts` interface (`.claude/rules/frontend.md` #6 requires this). New deps:
`mapbox-gl`/`@types/mapbox-gl`. `tracking`'s existing REST/WebSocket contracts already expose
plain decimal-degree `lat`/`lng` — no backend change was needed.

**Phase F7 — Live Monitoring & Maps** is complete, but deliberately the "per-vehicle detail view"
half of live tracking, **not** an always-every-vehicle fleet map — `/ws/tracking` supports exactly
one active vehicle subscription per connection (a documented backend simplification), so the page
is a vehicle picker plus one live map. No ETA anywhere (no backend capability exists). Explicitly
out of scope: simultaneous multi-vehicle live markers, and trip position history/playback
(`GET /tracking/trips/{id}/positions`, a distinct scrubber feature).

**Phase F8 — Notifications** is complete. `GET /notifications` is scoped by personal ownership,
not tenant (see Notifications, above) — there is no "every notification in this organization"
admin view. First cursor-paginated page in this frontend (`useInfiniteQuery`, matching the
backend's cursor-only contract — no client-chosen sort). Live-updated over `/ws/notifications` by
**refetching**, not merging WS fields into the cache, since the push frame deliberately carries no
`status`/`read_at`/`data`. `AppShell`'s topbar bell badge goes live for the first time
(`useUnreadCount`, capped at the most recent 50 notifications — a disclosed real limitation, not a
fabricated total).

**Phase F9 — Billing** is complete, **read-only by design** — no `Plan`/`Subscription`/`Invoice`
write route exists this phase, confirmed before writing any UI. **`POST /billing/payments` has no
client function at all** (`features/billing/api.ts`'s own documented decision) — with no
`PaymentProviderPort` bound at the time, every click would both show a broken action *and* leave a
real, permanently-`PENDING` database row behind; this extends the "fail loudly, don't fake it"
posture from *data* to *affordances* (don't offer a control guaranteed to fail). Superseded at
`/org/billing` specifically by ADR-0022 below; `/platform/billing` is unchanged. First tabbed page
in this frontend (`shared/components/Tabs/`, distinct from `FilterChips`). A confirmed RBAC gap
shapes the tab switcher: Regional Manager/Support Staff hold `billing.plans.list` alone, not
`.subscriptions.list`/`.invoices.list` — the tab switcher is omitted for that pair, mirroring the
Founder Dashboard's "omit what would 403" precedent.

**Development Redis environment (ADR-0008/ADR-0010 made runnable):** `docker/docker-compose.yml`'s
`redis` service is real now (`redis:7-alpine`, AOF, healthcheck); the Business API broker and the
Device Gateway's event bus share one local Redis instance by convention
(`redis://localhost:6379/0`). Live verification of this environment found and fixed a real bug —
see the LSZ clamping lesson in Permanent Engineering Lessons above.

**Canonical local database (2026-09-04): Docker Compose's `postgres` service, and only that.**
Containers reach it as `postgres:5432` on the Compose network; Alembic, the test suite and every
developer command reach the *same* server from Windows as **`127.0.0.1:5433`**
(`POSTGRES_PORT=5433` in `docker/.env`, host-side publish only — the container-internal port is
still 5432, so no service wiring changed). The role is `raad`, matching CI's own
`POSTGRES_USER: raad` and production; a native install's `postgres` superuser is not
interchangeable with it. Port 5433 exists specifically to keep a conventional local PostgreSQL
install from shadowing the container — see the two-servers lesson in Permanent Engineering
Lessons above for what that cost, and
`backend/tests/integration/test_database_identity_guard.py` for the test that now makes a
recurrence fail loudly instead of silently. A native PostgreSQL 17 that previously served this
role is stopped and set to Manual start (not uninstalled; its data directory and a verified
`pg_dump --format=custom` backup are both retained), and its ~83k rows were **deliberately not
migrated** — demo/test data only, confirmed with the user, so the container's own dataset stands
as canonical rather than being merged with it.

**Device onboarding readiness audit** (`docs/architecture/device-onboarding-readiness-audit.md`,
run before F7): confirmed registration and GPS→Postgres ingestion genuinely work end to end;
found gaps outside F7's own scope — no writer anywhere for the Redis `vehicle:{id}:last` key
(neither this backend nor the device-gateway — since resolved for the online/offline half by
ADR-0020's `devices.is_online`, the position-cache half remains open), the geofence pipeline fully
coded but never invoked from the live position-ingestion path, and no boarding/alighting/
overspeed/SOS/ignition implementation anywhere. None of these gate F7 itself.

## Production Readiness Hardening (Priority 1)

A read-only production-readiness audit (`PROJECT_STATUS.md` §9) found nine concrete gaps between
this repository and a real VPS deployment — `PROJECT_STATUS.md` §5's Priority 1 list. Items 1–4
were worked strictly one at a time (architecture review → implementation → tests → live
verification → docs → `PROJECT_STATUS.md` update); Items 5–9 were directed to run back to back
without per-item approval, per explicit user instruction, still each getting its own review/
tests/verification/docs. **All nine are now complete, live-verified, or correctly
audited-and-left-unbuilt pending an external dependency** — full verification detail (exact test
counts, live-verification transcripts, bug-hunt narratives) lives in `PROJECT_STATUS.md` §5/§15,
not duplicated here. What follows is only what a future change must know:

1. **Backups** — a `backup` Compose service runs `pg_dump --format=custom` on a schedule (chosen
   specifically because it enables `pg_restore --clean --if-exists`, which a plain-SQL dump
   can't). `restore.sh` requires an explicit `--target-url` and `--confirm` — never an implicit
   "current database" — so a mistyped invocation can't silently wipe the wrong one. Off-site copy
   via `rclone` is a deliberately pluggable, **not-yet-configured** hook (`BACKUP_RCLONE_REMOTE`
   unset — no cloud storage account provisioned; `PROJECT_STATUS.md` Known Issue #12). The live
   drill (seed → backup → restore into a throwaway DB → assert round-trip) is CI-enforced
   (`testing/backups/test_backup_restore.sh`). Runbook: `docs/runbooks/backup-and-restore.md`.
2. **TLS/HTTPS** — mechanism complete, **not yet live-tested against a real domain** (no Docker
   daemon in this sandbox). Two-phase bootstrap avoids the chicken-and-egg cert problem:
   `prod.conf` (plain HTTP + ACME webroot, the safe always-bootable default) → get a certificate →
   flip to `prod-tls.conf`. `${DOMAIN_NAME}` substitution uses nginx's own official templating
   mount, not a custom render step. `certbot` reloads nginx via shared PID namespace
   (`pid: "service:nginx"`), deliberately not a Docker-socket mount (which would grant
   effectively-root host access for the same outcome). Runbook:
   `docs/runbooks/tls-setup.md` (first live test is a Let's Encrypt **staging** request, so no
   rate-limit consequence on the first real exercise).
3. **Auth rate limiting + account lockout** — account lockout lives on the `User` aggregate
   (`record_failed_login`/`is_locked`, default 5 attempts / 15 minutes, both configurable) and is
   identity-based (locks the account regardless of source IP); rate limiting is IP-based (Redis
   `INCR`+`EXPIRE` fixed window, `LoginRateLimiter`, scoped only to `POST /auth/login` — not a
   general per-route framework). Live-verified end to end against real HTTP/Postgres.
   Rate-limiting's own counting logic is unit-tested only against a fake Redis — no reachable
   Redis in this sandbox (`PROJECT_STATUS.md` Known Issue #14).
4. **Redis production hardening** — mechanism complete, **not yet live-tested against a running
   Redis process**. `--requirepass` now required (`REDIS_PASSWORD`); broker and cache split onto
   separate logical Redis DBs (0 cache / 1 broker) sharing one `maxmemory` budget under
   `noeviction` (see Permanent Engineering Lessons above for why). New `RedisConnectionSettings`
   makes connect/socket timeouts and health-check interval explicit for both clients (previously
   relying on undocumented library defaults). Runbook: `docs/runbooks/redis-operations.md`.
5. **Real health checks + minimum monitoring** — `/health/ready` now runs real, timeout-bounded
   checks (Postgres `SELECT 1` mandatory; each Redis client's `PING` only gating if actually
   configured). New hand-rolled `/metrics` (no new dependency — the actual need doesn't justify a
   full Prometheus client library), labeled by route *template* (see Permanent Engineering Lessons
   above). Grafana/Sentry/OpenTelemetry deliberately not built — each needs a real external
   account/target this session cannot obtain or fabricate meaningfully
   (`docs/runbooks/monitoring.md`).
6. **RBAC grant/revoke routes** — Founder-only routes now expose the previously
   application-layer-only `PermissionApplicationService`/`ScopeAssignmentApplicationService`. See
   the `aggregate_id=None` lesson in Permanent Engineering Lessons above — the bug this item found
   and fixed.
7. **Deployment & rollback runbooks** — `docs/runbooks/vps-deployment.md` (provisioning, firewall,
   Docker, `.env` walkthrough) and `docs/runbooks/rollback.md` (application-code rollback vs.
   migration rollback — the latter names ADR-0016's billing cutover as this codebase's own real
   precedent for a genuinely destructive migration, not a blanket "every migration is safely
   reversible" claim). Necessarily unverified against a real running VPS.
8. **Payment provider integration** — audited, genuinely blocked on two external dependencies at
   the time (no real EVC Plus merchant account/API docs; no documented webhook signature scheme
   or a `Principal` shape for a non-human caller). **A real, still-unresolved documentation
   conflict, flagged not resolved:** Phase 2 §20 describes a **Parent-Pays** EVC Plus workflow
   that ADR-0016 (Organization-only billing) removed outright — no later document redesigns the
   *payment* workflow for the model that replaced it. **Superseded for Stripe specifically by
   ADR-0022** below; EVC Plus/Zaad remain unresolved per this same conflict.
9. **Mobile App MVP** — built directly against the approved
   `docs/architecture/frontend-flutter-master-roadmap.md` §5 (M0–M5). M0 (Foundation) and M2
   (Driver) are code-complete. **M3 (Parent) was partially blocked** on a real backend gap found
   while wiring it: `GET /parents/{parent_id}/students` has no ownership check on the
   path-supplied `parent_id` — since closed by ADR-0023's `/me` endpoints below, though the mobile
   client itself is not yet rewired to them (a follow-up, not done in that pass). M4 (FCM push)
   and M5 (offline resilience + store release) were not attempted — both need real external
   accounts (Firebase; Play Store/App Store Connect). **The one categorical, disclosed limitation
   for this entire item:** no Flutter/Dart SDK exists in this sandbox — every Dart file written is
   "written and carefully reviewed, not yet verified" (parsed/compiled/run) until a real `flutter
   analyze`/`flutter test`/`flutter run` actually succeeds against it, unlike every other Priority
   1 item, which retained some independent verification path despite an incomplete environment.

## Payment Provider Architecture + Organization Billing (ADR-0022, 2026-08-06)

Direct continuation of the program above, at explicit user directive: Organization Billing needed
a real, self-scoped UI, and "no placeholder payment functionality should ship... leaving only real
provider credentials... to be added after VPS deployment," targeting **Hostinger VPS via
Coolify**. Full design record: `docs/architecture/adr/0022-payment-provider-architecture.md`.
Four genuinely blocking design forks were resolved via `AskUserQuestion` before implementing (all
"(Recommended)" options accepted): (1) **Stripe** gets a real, verified adapter now; EVC
Plus/Zaad stay interface-complete stubs (no real merchant docs exist for either, and Phase 2
§20's own EVC Plus workflow describes the Parent-Pays flow ADR-0016 removed — flagged, not
silently picked around, same as Priority 1 Item 8 above). (2) Secrets are environment variables,
composition-root only (`core/di/bootstrap.py`) — **never** `SystemSetting`, since `org_admin`
holds `admin.settings.read`/`.update` too, which would let any Org Admin read/tamper with a
platform-wide secret. (3) The webhook authenticates via a per-provider HMAC signature (Stripe's
own `Stripe-Signature` scheme) over a shared secret — no `Principal`/RBAC involved at all;
`SYSTEM_PRINCIPAL` (now a shared constant in `core/tenancy/principal.py`) represents the caller
for the audit trail only. (4) Coolify owns reverse-proxy/TLS for its own deployment path — this
stack's own `nginx`/`certbot` stay the alternative generic-VPS path, never both running together.

**`PaymentProviderPort` redesign.** Three findings from reading the actual code first: the
previous port was shaped entirely around mobile money, with no way to carry a client-tokenized
card `payment_method_id`; `Payment.mark_paid`/`mark_failed` had no same-state idempotency guard
(a real bug — every provider retries a webhook until it gets a `200`, and a duplicate "paid"
callback would have re-run `subscription.renew(...)` a second time, double-advancing the billing
period — fixed at both the entity level and a service-level short-circuit, with a regression test
proving a replayed callback doesn't move `current_period_end` twice); `infra/adapters.py` was
empty. Now three methods (`charge`, `verify_webhook_signature`, `parse_webhook_event`).
`StripePaymentAdapter` (new `httpx` dependency, chosen over the official `stripe` SDK — matching
this codebase's "hand-roll a narrow need" pattern) calls the real Payment Intents API
(`confirm=true`, no 3D Secure/SCA flow — a deliberate v1 scope cut) and implements Stripe's
documented HMAC-SHA256 webhook scheme, verified against self-constructed test vectors (no live
Stripe account exists in this environment). `EvcPlusPaymentAdapter`/`ZaadPaymentAdapter`
implement the full interface but raise a clear "no merchant API documentation exists" error.

**Webhook route, wired for real.** `POST /billing/payments/callback` has **no**
`Depends(require_permission(...))` — the HMAC signature check *is* this route's authentication; a
missing/invalid signature is a `401`, logged (no `audit_entries` row — no aggregate mutation
happens for a rejected request). New `GET /billing/payments` (payment history — no list route
existed for `Payment` before) behind a new `billing.payments.list` permission. **Permanent
lesson:** a route with no `Depends(require_permission(...))` can still transitively need a
`Principal` through its UoW dependency — `get_billing_uow_unscoped` (mirroring `iam.api.deps.
get_iam_uow`'s `login`/`refresh` precedent) was needed because `get_billing_uow` otherwise
resolves scope from an authenticated caller that doesn't exist for a signed webhook.

**Frontend — `OrgBillingPage` + a real "Pay Invoice" flow.** `/org/billing` is a dedicated,
`principal.organizationId`-scoped page; `/platform/billing` (the shared, cross-organization
`BillingPage`) is untouched. `InvoicesSection` mounts only once a subscription id is known,
since `GET /billing/invoices` is not tenant-scoped server-side (a real, pre-existing gap) — an
unfiltered call at mount time would leak every organization's invoices for a moment. New
`shared/components/ConfirmDialog/` — this frontend's first genuinely consequential/hard-to-reverse
action (charging a real card) gets a real confirm step, distinct from every prior mutation's
"loading button + toast" convention. Stripe Elements (`@stripe/stripe-js` +
`@stripe/react-stripe-js`, new dependencies, required for PCI-compliant client-side tokenization —
the raw card number never reaches this backend) mounts inside it, gated by a
`getBillingProviderConfig()` read against the existing `GET /admin/settings`.

**Deployment — a Coolify overlay, alongside the existing generic-VPS path.** Coolify already runs
its own Traefik reverse proxy with automatic TLS, so this stack's `nginx`/`certbot` must not also
run. `nginx`/`certbot` are gated behind a new `gateway` Compose profile, defaulted **on** via
`docker/.env.example` so every existing dev/generic-VPS command is unaffected — Coolify simply
never activates it. Runbook: `docs/runbooks/coolify-deployment.md` (mechanism-verified only, not
live-tested against a running Coolify instance).

**What remains, genuinely external:** a real Stripe (or EVC Plus/Zaad, once real merchant
documentation exists) merchant account's live credentials, and a real Hostinger VPS + Coolify
instance.

## Canonical `/me` Self-Service Identity Resolution (ADR-0023, 2026-08-07)

At explicit user direction, closes `PROJECT_STATUS.md` Known Issue #17 (discovered while building
the Mobile App MVP): neither `parent` nor `driver` had any safe way to resolve its own domain
identity (`Parent.id`/`Driver.id`) from an authenticated `Principal`, and
`GET /parents/{parent_id}/students` took `parent_id` straight from the URL path with **no
ownership check** comparing it to the caller's own linked `Parent.user_id` — a real cross-parent
privacy leak in waiting. Per `.claude/rules/workflow.md` #8,
`docs/architecture/adr/0023-canonical-me-identity-resolution.md` was written and accepted before
any implementation.

**One canonical capability.** `GET /me` resolves the caller's own cross-module identity in one
place (`user_id`/`role`/`organization_id`, plus `parent_id`/`driver_id` only when the role
matches and a linked row resolves); `GET /me/students` and `GET /me/driver-profile` are thin views
built on that same resolution. Org Admin (and every RAAD-staff role) needs no separate lookup —
`organization_id` is already on `Principal` directly.

**Ownership: `iam`, composing `transport_ops`'s application services** — the same legal
cross-module shape ADR-0020's `PlatformStatsApplicationService` established (application-layer
only, confirmed against the architecture-gate module-boundary test). `iam` was chosen as the
owning module because it already owns `Principal`/`User`/`GET /auth/me` — the natural home for
"who am I, across the whole platform." New mirror methods, each already precedented 1:1 by an
existing sibling: `DriverRepository.get_by_user_id`/`DriverApplicationService.
get_driver_by_user_id` (mirroring `Parent`'s existing equivalent, added during Backend
Stabilization for CR-1 enforcement).

**No client-supplied `parent_id`/`driver_id` — structural, not a runtime check.** Every method
`MeApplicationService` exposes takes only a `Principal` as its identity input; the route
signatures have no `parent_id`/`driver_id` parameter to accept, so there is nothing for a caller
to override — this directly closes the IDOR class Known Issue #17 described, by construction, not
by adding a check that could later be forgotten on a new route. The pre-existing
`GET /parents/{parent_id}/students` (still Org-Admin-reachable) was **not** fixed by this ADR —
explicitly out of scope, a materially different risk since it's usable only by roles that can
already see any organization's data by design.

**Authorization: self-scoping, not RBAC** — matching `GET /auth/me`'s existing posture. `/me`
routes are gated by `Depends(get_current_user)` alone, no `require_permission`, safe specifically
because every response derives from `principal.user_id` alone. **Zero RBAC migration, zero schema
migration.** 404-over-403 when no linked domain record resolves (`/me/students`/
`/me/driver-profile`); `/me` itself never 404s.

**One real, previously unflagged RBAC finding, recorded not silently corrected:**
`transport_ops.student_parents.list` is not actually Org-Admin-only, as earlier documentation
claimed — `founder`/`regional_manager`/`support_staff` also hold it (a later RBAC migration
revoked `.students.*`/`.parents.*` from RAAD-staff roles but never touched
`.student_parents.list`). `parent`/`driver` still hold neither, so this ADR introduces no new
exposure either way.

**What remains:** wiring the mobile app's Parent/Driver screens to these endpoints — no Flutter
SDK in this environment to verify any such change against, the same disclosed limitation Priority
1 Item 9 above carries.

## CI Hardening — Frontend + Device Gateway CI (2026-08-07)

`PROJECT_STATUS.md` §14's own process (re-verify the repo, read this file, continue only the next
approved roadmap item) led here after every Priority 1 item was complete or externally blocked:
the next actionable Priority 2 backlog item was CI hardening (the other five Priority 2 items are
each blocked on an unresolved architecture/documentation gap, a new-dependency decision needing
`.claude/rules/workflow.md` #1/#2's explicit go-ahead, or a real external account — recorded as
such in `PROJECT_STATUS.md` §5, not silently skipped).

New `frontend-pipeline.yml` and `device-gateway-pipeline.yml` (`.github/workflows/`), mirroring
`backend-pipeline.yml`'s exact scope discipline — build/install → test only, **no lint/
security-scan gate**, since `eslint` has no config anywhere in `frontend/` yet and `ruff`/`mypy`
remain formally unapproved (`backend/pyproject.toml`'s own tracked-as-open comment) — and using
only already-approved tooling (`npm`/Vitest; stdlib `unittest` + the already-approved `redis>=5.0`).
**Zero new dependencies, zero new external accounts.** `jt808-pipeline.yml`'s filename is
deliberately left as-is, not renamed — the original JT/T 808 code still lives on, dormant, inside
`services/device-gateway/src/vendors/jt808/` (ADR-0009/0010). Not live-tested against a real
GitHub Actions run — no way to trigger one in this sandbox, the same disclosed posture every other
workflow file in this repository already carries.

## Parent Video Access Authorization (ADR-0026, 2026-08-12)

At explicit user direction: organizations must be able to grant individual, named parents live
and/or playback video access — off by default for every parent, server-enforced, never a
client-side toggle. This is a formal, narrow revisit of D5 ("Parents have zero reachable path to
video, anywhere, ever"), not a weakening of it — and not a new requirement invented from
nothing: `docs/business/Project_Brief_v1.md` §4.8 always said Parents may "View live video (if
enabled by the organization)," and `docs/architecture/frontend-flutter-master-roadmap.md` §2.5
point 2 had already found this conflict during frontend planning and deliberately deferred it,
naming its own resolution condition verbatim: *"a 'business requirement changes' trigger only if
you want to actually revisit D5 itself."* This ADR is that trigger.
`docs/architecture/adr/0026-parent-video-access-authorization.md` has the full design; this
section records what changed and why, per this file's own division of labor with
`PROJECT_STATUS.md`.

**Two independent booleans on `Parent`, not a new permission system.** `has_video_live_access`/
`has_video_playback_access` (`.claude/rules/naming.md`'s `is_`/`has_` boolean convention; the
user's own "video_live_access"/"video_playback_access" vocabulary is the prose/permission name)
live directly on the `transport_ops.Parent` aggregate, off by default, mutated only by four new
idempotent domain methods (`grant_video_live_access`/`revoke_video_live_access`/`grant_video_
playback_access`/`revoke_video_playback_access`) — mirroring `Parent.activate`/`disable`'s exact
shape, the same "boolean capability flag on the owning aggregate" pattern `StudentParent.
is_primary`/`devices.is_online` already established. RBAC (`role_permissions`) grants
per-*role*, not per-instance, so a per-parent flag has no home there without inventing a parallel
system — this was investigated and ruled out before touching schema, per the user's own explicit
instruction. Migration `1470274175d8` (additive, `server_default=false`), live-Postgres
round-tripped in this session.

**Grant/revoke: a dedicated, more restrictive endpoint, not folded into ordinary profile edits.**
`PATCH /parents/{id}/video-access` (org_admin + founder only, a **new**
`transport_ops.parents.grant_video_access` permission — deliberately distinct from
`.parents.update`, since granting access to a child's live video feed is materially more
sensitive than editing a phone number, `.claude/rules/security.md` #1).

**The authorization chain, exactly as specified, entirely server-side**:
`Parent (Principal) → D5 role gate (VideoAccessPolicy, now includes Role.PARENT narrowly) → self
identity (_resolve_parent_id, reused) → explicit permission (matching purpose — live/playback
independently, one flag never satisfies the other) → child/device ownership (new
find_owned_student_id_for_device: device_id → its active vehicle assignment → the existing CR-1
find_owned_student_id_for_vehicle, unmodified) → only then VideoSession/VideoProviderPort.`
`interfaces/http/policy_guards.resolve_d5_decision`/`enforce_d5` were widened to take
`device_id`/`purpose`; all three `/video/*` routes updated. **A parent owning nothing at all
raises `NotFoundError` (404), never `403`** — this codebase's established cross-tenant-probing-
avoidance convention (`resolve_cr1_decision`'s own precedent), extended to video; only an
owning-but-ungranted parent gets `403 VideoForbiddenError`. RBAC additionally grants Parent the
same three `video.*` permissions Org Admin already holds — layer-2 "may attempt," not "may
succeed," the identical split CR-1 already established for `tracking.vehicles.read_latest`.
`GET /me` (ADR-0023) now surfaces both flags for client-side UI gating — presentation only,
never a second authorization system (`.claude/rules/frontend.md` #2).

**Relay-lifecycle reconciliation, concurrency ceilings, and real SPS/PPS/AVCC — the remaining
software-only JT1078 gaps this same session's own prior report had flagged, closed together.**
`VideoApplicationService`'s eager, optimistic `session.activate()` (fired synchronously right
after the provider RPC returned, before the relay had any real signal media was flowing) is
removed; a new `video/events/subscribers.py` (previously empty) consumes the relay's own
already-published `VideoSessionActivated`/`Ended`/`Failed` events and drives real `activate`/
`end`/`fail` transitions, mirroring `fleet_device`'s own `DeviceConnectivityProcessor` shape
exactly. `services/jt1078`'s `SessionManager` gained configurable global (default 50, citing
Phase 2 §13.1's own "e.g., start 50 global") and per-organization concurrency ceilings, raising
`SessionCapacityExceededError` before any allocation. `flv_muxer.py` gained real SPS/PPS
extraction and `AVCDecoderConfigurationRecord` construction (ISO/IEC 14496-15), closing the seam
`build_avc_sequence_header_tag` previously left unpopulated. `audit_entries` needed no new code
at all — every `VideoSession` transition and every parent video-access grant/revoke already
flows through the existing `UnitOfWork.commit()` → `AuditWriter` pipeline (ADR-0007); the
reconciliation fix above was the only real gap, now live-Postgres-verified with two dedicated
tests.

**One prior-ADR amendment, in place, same session — mirroring ADR-0025's own precedent for
revising a document once it's actually implemented.** ADR-0024 §5 point 2 read "a signed viewer
token minted by the *backend*"; the shipped design has the **relay** mint it (the backend never
holds `JT1078_RELAY_VIEWER_TOKEN_SECRET`, so it structurally cannot). Corrected in ADR-0024 itself
rather than left as a silent contradiction — the security property that section actually
protects (no session decision happens outside the backend's own D5/RBAC/permission check, which
always runs first) is unchanged.

**Mobile player: Flutter only, confirmed via `AskUserQuestion`, not assumed.** The web dashboard
has no Parent login at all — a web-only player would be permanently unreachable by any parent —
so `.claude/rules/flutter.md` #3 ("no live video anywhere in the mobile app") is narrowly
amended for Parent only; Driver's own exclusion is unaffected, and `.claude/rules/frontend.md` #4
(web dashboard, Org-Admin-only) is untouched. New mobile dependency `media_kit`/`media_kit_video`/
`media_kit_libs_video` (MIT license) for FLV decode/render, also confirmed via
`AskUserQuestion` before adding (`.claude/rules/workflow.md` #1) — the relay's bespoke WS-FLV
binary-frame protocol is bridged to an ordinary `http://127.0.0.1` URL via a new `FlvRelayBridge`
(the already-approved `web_socket_channel` in, `dart:io.HttpServer` out, no new dependency for
the bridge itself). Carries the identical "written, not compiled or run" limitation every prior
mobile phase already discloses — no Flutter SDK in this sandbox.

**What remains, disclosed not silently dropped:** HLS; ADR-0024 §16's own defensive
reconciliation-timeout job (for the case where *no* relay lifecycle event ever arrives at all,
e.g. a relay crash); the Org-Admin web video player (F10 — the user's own explicit
Flutter-only choice this phase); a real Flutter SDK and a physical MDVR to verify any of this
against, backend through mobile.

**Note on F10 and ADR-0027/0028/0029 (corrected 2026-08-19):** the paragraph above's "F10 —
Flutter-only choice this phase" was accurate when ADR-0026 was written (2026-08-12) but stopped
being current two days later. **The Org-Admin web video player (F10, `/org/video`,
`VideoPage.tsx`) was built 2026-08-14 (commit `600c4da`)** — its own, un-ADR'd frontend phase,
not part of ADR-0026 or ADR-0028. ADR-0027 (2026-08-16, commit `560580d`: a `GET /vehicles/
{vehicle_id}/device-assignment` read model + `Device.is_online`) and ADR-0028 (2026-08-16, commit
`8b5bd0c`) then *unified* that already-existing F10 page with GPS tracking into one Vehicle
Operations view on `/platform/tracking`/`/org/tracking` (`/org/video` itself is kept, unchanged,
as the only path to a device not yet assigned to any vehicle). ADR-0029 (2026-08-16, commit
`857d68b`) extended that same unified view's video capability to Founder/Regional Manager/Support
Staff. All three are `Accepted`/implemented. **Live-verified end to end against the physical
`LSZ-C5804DG-Q-F` bench unit, 2026-08-19** (real `POST /video/live` → `0x9101` → the device
streaming genuine JT/T 1078 extended-RTP frames → `VideoSession.status=active` → a real WS-FLV
viewer) — see this file's own "Automatic Camera/Channel Discovery (ADR-0030...)" section above
for that verification pass and the four real bugs it found and fixed.
`docs/PROJECT_STATUS.md` has been updated in place to match throughout (search it for `600c4da`);
this note is kept as the historical record of the correction, not duplicated as a second live
status copy that could itself drift.

## Automatic Camera/Channel Discovery (ADR-0030, 2026-08-18)

A read-only bench-test diagnostic against the physical `LSZ-C5804DG-Q-F` unit found JT808
registration/heartbeat/GPS fully working but zero `Camera` rows: `RegisterCameraCommand` existed
at the application layer with no HTTP route, and no event subscriber turned a device-reported
channel list into a `Camera` row. The user explicitly declined a one-off manual fix for the test
device and asked for the generic product workflow — any JT/T808/1078-compliant MDVR added through
**Add Device** should have its cameras discovered and registered automatically, no database/shell
intervention ever. Per `.claude/rules/workflow.md` #8,
`docs/architecture/adr/0030-automatic-camera-channel-discovery.md` was written and accepted before
implementation.

**A real correction found while investigating:** the message pair that actually reports channel
*count/capability* is `0x9003`/`0x1003` ("Query/Upload Terminal A/V Attributes",
`mdvrdocs/MDVR-808-1078-spec.pdf` §6.1.1/§6.1.2) — not `0x9205`/`0x1205`
(`commands/video_signaling.py`'s `QueryResourceList`/`ResourceListReport`), which the code's own
existing comment already correctly scoped as the terminal's own **recording** resource list
(browsing recorded files), not physical channel capability. `0x9003`/`0x1003` was net-new protocol
code (`services/device-gateway/src/vendors/jt808/commands/av_attributes.py`,
`handlers/av_attributes_handler.py`), reusing the *existing* `Jt1078SignalCommandRequested` broker
wire contract verbatim (one new entry in `redis_video_signaling_consumer.py`'s `_BUILDERS` table —
no new consumer, no new event type on the request side).

**Discovery trigger: once per device, on first successful authentication** — a new, purely
additive `devices.av_attributes_requested_at` column (migration `7d3a9c1e5b42`) is the idempotency
guard `DeviceApplicationService.record_device_seen` sets (widened to return `str | None`: the
device's own `terminal_id` exactly when this `DeviceOnline` transition should trigger discovery,
`None` otherwise) and `fleet_device.events.subscribers.DeviceConnectivityProcessor` checks before
publishing the `0x9003` request — a later reconnect never re-triggers it. **Channel-to-position
mapping deliberately defaults to `position=other`/`label="Channel N"`, never guessed semantics** —
the vendor spec's own channel-numbering convention (Table 5.31) is not hardcoded as a
platform-wide mapping, since RAAD cannot confirm it holds for every future JT/T1078-compliant
vendor (ADR-0010's multi-vendor premise); an Org Admin can rename/reposition a discovered camera
once a camera-editing surface exists (none does yet — a disclosed, pre-existing gap this ADR does
not close). A new `DeviceAvAttributesReportedProcessor` (`fleet_device/events/subscribers.py`)
consumes the resulting `DeviceAvAttributesReported` event and calls the existing, previously-
unreachable `DeviceApplicationService.register_camera` once per channel `1..max_video_channels` —
idempotent by construction via `register_camera`'s own `ux_cameras__device_channel` invariant
(`ConflictError` on replay, caught and logged, not treated as an error).

**Two real gaps found and fixed while verifying this work, not by the original implementation
pass — the same "a fake can't catch a real wiring gap" lesson this file's Permanent Engineering
Lessons section already names for the LSZ adapter's field clamping.** (1) The new
`DeviceAvAttributesReported` event was never added to device-gateway's
`events/publisher_port.DeviceEvent` union, `LoggingEventPublisher`, or
`events/redis_event_publisher._fields_for` — with the real `RedisEventPublisher` this raised
`TypeError` on every `0x1003` reply (the final `raise TypeError("Unrecognized device-plane event
type...")` fallthrough), and with the default `LoggingEventPublisher` the event silently vanished
with no log line; both handler unit tests used a recording fake publisher, so `pytest` never
caught either failure mode. Fixed by adding the missing branch to all three. (2)
`backend/tests/unit/test_fleet_device_application.py::RecordDeviceSeenTests::
test_updates_last_seen_at_and_commits` still asserted the pre-ADR-0030 always-`None` return value
against the now-widened `str | None` signature — fixed, plus a new regression test proving a
second `DeviceOnline` for the same device does not re-trigger discovery. Verified after both
fixes: device-gateway's full suite (419 tests, including the new `test_av_attributes*`/
`test_pending_commands`/`test_redis_video_signaling_consumer` cases, 24 of them) and backend
`tests/unit` + `tests/architecture` (1427 tests + 10 subtests) all pass; `tests/integration` (278
tests + 21 subtests) passes with migration `7d3a9c1e5b42` applied and an upgrade→downgrade→upgrade
round trip clean (`alembic check`: zero drift) — the only integration failures are two pre-existing
Redis-timeout tests unrelated to this change (no reachable Redis broker in this sandbox).
`tests/contract`'s pre-existing `NoSilentUndocumentedRoutesTests` failure (routes from ADR-0017
through ADR-0023 never added to that suite's own documented-routes accounting) is untouched — this
ADR adds no new HTTP route — and is flagged, not fixed, here.

**What this ADR does not do**, per its own text: build a camera-editing UI/API; route the JT1078
relay through nginx/Coolify; touch any other JT/T808/1078 message; change how
`POST /video/live`/`/playback` resolve a camera (already generic via `device.cameras`); or start
`services/jt1078` by default in every environment (it already has no Compose `profile` gate).

## Fleet Overview / All Vehicles Map Mode (ADR-0031, 2026-08-23)

The Live Tracking frontend redesign needed an "All Vehicles" map mode — every currently-online
vehicle as its own marker, updating live, with no camera/video initialization at all (10 buses ×
4 cameras = 40 possible streams is never the desired behavior for this mode). **No bulk "which
vehicles are online" data source existed anywhere in this backend** — confirmed by reading the
actual code, not assumed: `GET /vehicles` (list) deliberately returns `tracking_status: null` on
every row specifically to avoid an N+1 device lookup per list page; `GET /devices?
filter[is_online]=true` returns online devices but carries no `vehicle_id` at all (no reverse
device→vehicle mapping in the wire contract); and no REST endpoint anywhere returns bulk latest
positions (`LatestPositionPort`/`GET /tracking/vehicles/{id}/latest` is single-vehicle only).
Building the online-vehicle set from these alone would have meant a REST fan-out bounded only by
the existing ≤100-vehicle page cap — up to ~200 calls purely to determine who's online, before a
single realtime update — repeating exactly the N+1 shape `tracking_status: null` was introduced
elsewhere in this codebase specifically to avoid. Per `.claude/rules/workflow.md` #8,
`docs/architecture/adr/0031-fleet-overview-online-vehicles-read-model.md` was written and accepted
before implementation.

**New `GET /tracking/vehicles/online`, owned by `tracking`** — mirroring ADR-0020/ADR-0023's "new
composing application service lives in the module that owns the capability" precedent, never a
cross-module DB read. A new `FleetOverviewApplicationService` composes
`VehicleApplicationService`/`DeviceApplicationService` (per-call UoW, mirroring
`PlatformStatsApplicationService`'s own shape) plus a new, optional `LatestPositionPort.
get_latest_many` (one Redis `MGET`, never a `get_latest` loop). Two small, additive `fleet_device`
methods, no schema/migration: `DeviceRepository.list_online_with_active_assignment()` (one JOIN,
`_apply_scope`-scoped like every other `list_*` method, ADR-0021) and `VehicleRepository.
list_by_ids()`. Capped at 100 online vehicles, sorted deterministically, with the true pre-cap
count (`total_online`) returned separately — an organization past the cap gets an honest "showing
X of Y" signal, never a silent truncation.

**Realtime updates reuse `/ws/tracking` exactly as-is, deliberately capped rather than
redesigned.** `/ws/tracking` already enforces exactly one active vehicle subscription per
*connection*, not per browser tab, so opening up to `total_online` independent connections (one
per online vehicle) is a correct, already-tested reuse with zero backend protocol change — the
same "N independent instances of a single-item primitive" shape `MultiCameraVideoPanel`/
`CameraTile`'s N independent `useVideoSessionController` instances already proved safe for. The
ADR evaluated this against the shared, small DB pool before committing to it: 100 near-simultaneous
connections is a real but acceptable latency burst against RAAD's realistic per-organization fleet
size (tens to a couple hundred buses, not thousands — no NFR target suggests otherwise); 500+ would
not be. Raising the cap needs a genuine `/ws/tracking` multi-vehicle-subscribe protocol change,
explicitly not attempted here.

**A real authorization gap found and fixed while wiring this route, not silently shipped.** The
reused `tracking.vehicles.read_latest` permission (deliberately no new permission/migration) is
also held by `parent`, for their existing single-vehicle, CR-1-gated use case. This new *bulk*
route has no per-vehicle ownership check at all (an admin fleet-list view, matching `GET
/vehicles`/`GET /devices` (list)'s own posture, not the single-vehicle CR-1 posture) — reusing the
permission alone would have let a parent's own mobile JWT list every vehicle in their
organization, not just their child's. Fixed with an explicit, migration-free role-set check
(`_FLEET_OVERVIEW_ELIGIBLE_ROLES` — Founder/Regional Manager/Support Staff/Org Admin only),
mirroring `core.policies.video_access`'s own identical `_VIDEO_ELIGIBLE_ROLES` shape for the exact
same "the permission is broader than this one route needs" mismatch.

**What remains open, disclosed in the ADR itself:** `position` is `null` for every vehicle today —
the pre-existing, separately-tracked JT808 `LatestPositionWriter` wiring gap this file's own
"Device onboarding readiness audit" section already names as open, not new to this ADR and not
required to close it; populates automatically once that gap is separately closed. The 100-vehicle
cap is a real ceiling, not a soft default.

## Parent Invoice as a Real Financial Aggregate (ADR-0042, 2026-09-11)

Direct continuation of the previous day's Parent-centric work (ADR-0041, "Parent & Student Domain
Restructure + Parent Payments"), at explicit user directive: a master re-architecture asking
**Parent** — not Student — to be the transportation payer, with a **real** Parent Invoice, not a
grouped view. This is a deliberate, explicit reversal of ADR-0041 §1, by the same authority that
accepted it one day earlier — the same posture this file already applies to ADR-0025 over
ADR-0009 and ADR-0038 over the prior ERP-out-of-scope stance. ADR-0041 is not edited; ADR-0042
(`docs/architecture/adr/0042-parent-invoice-as-primary-financial-aggregate.md`) is where a reader
following it forward should land for §1 specifically — every other ADR-0041 decision (nested
Parent+Student transactional registration, report preview reusing the export code path) is
unaffected.

**Two new real aggregates in `school_erp` (C11), alongside the existing six.**
`ParentBillingProfile` — one per `(organization_id, parent_id)`, carrying `monthly_fee`,
`billing_start_period`, `due_day`; no `FeePlan` reference, since Fee Plans must stay optional and
never gate Parent registration. `ParentInvoice` — the real monthly bill, owning `ParentInvoiceLine`
children (one per billed child, equal-split allocation of the family total, remainder cents to the
first lines, transport context captured at generation time — the identical "a bill is a historical
record" reasoning ADR-0040 §3 already established for `StudentInvoice`). Unique on
`(organization_id, parent_id, period)`, the idempotency guard behind monthly generation.
**`StudentInvoice`/`StudentPayment`/`FeePlan` are kept, completely unmodified** — the historical
record of the workflow that produced them; nothing new reads or writes them, and the legacy
per-student issue/generate/pay routes stay callable. Payment status (`unpaid`/`partial`/`paid`,
plus `cancelled`) lives directly on `ParentInvoice` — no separate payment-transaction aggregate,
per the directive's own explicit "no payment method/reference/history in the UI" instruction; every
transition still reaches `audit_entries` for free via the existing outbox pipeline (ADR-0007).

**Non-destructive migration, not a move.** `20260911_1000_d4e8f2a71c53` creates the three new
tables purely additively, then backfills: every non-cancelled `erp_student_invoices` row whose
student resolves to exactly one parent (via `student_parents`, preferring the `is_primary` link,
else the lexicographically-first `parent_id` — a disclosed, deterministic tiebreak for a genuinely
ambiguous case) is *copied* into a new `erp_parent_invoices` row grouped by `(parent, period)`,
with one `erp_parent_invoice_lines` row per source invoice. The source rows are untouched. A
student with no linked parent is skipped and counted, never guessed at. Live-run against this
environment's own seeded data: 6 Parent Invoices created from 10 eligible `erp_student_invoices`
rows, 1 skipped for lacking a resolvable parent — logged in the migration's own one-line summary.
A second migration (`a9c73e5f0b8d`) grants the new `school_erp.parent_billing_profiles.*`/
`.parent_invoices.*` permissions using the identical `org_admin`-manage / RAAD-staff-list-only /
`parent`-none role split every other `school_erp.*` pair already uses.

**A real, reproducible migration authoring bug found and fixed in this same pass**: pre-creating a
brand-new PostgreSQL ENUM via an explicit `.create(bind, checkfirst=True)` call before
`op.create_table` raised a spurious `DuplicateObjectError` against this project's async-engine-
bridged Alembic connection, even against a verified-empty `pg_type` (confirmed via direct `psql`
immediately before each failing attempt). The fix — and the pattern every future brand-new-table
migration in this chain should follow — is to declare the `ENUM` inline on its owning column with
no pre-`create()` call and no `create_type=False`, letting `op.create_table`'s own DDL compilation
create the type the first time it's referenced (the pattern every prior *new-table* migration in
this chain, e.g. `erp_fee_plan_status` in `7387f1b2ee6a`, already used without incident).
`ba7616be7d03`'s own explicit pre-create remains correct for its own case — `op.add_column` on an
*existing* table has no automatic type-creation to rely on, unlike `create_table`.

**Reporting repointed, not rebuilt.** `get_finance_summary`/`get_vehicle_financial_overview` (now
reading `ParentInvoiceRepository`'s grouped queries, including a disclosed pro-rata collected-share
allocation for per-vehicle figures — `line.amount * invoice.amount_paid / invoice.amount`, since
payment is recorded against the whole family invoice, never per child) and `get_profit_and_loss`
(its `student_revenue` line — wire field name kept stable, every consumer's own label now reads
"Parent Transportation Collections" — now sourced from `sum_collected_between`, filtered by each
invoice's own `invoice_date` since this model keeps no separate payment-transaction ledger to filter
a payment date from) all moved from `SchoolErpApplicationService`'s `StudentInvoice`/
`StudentPayment` reads to the new tables. `org.outstanding_balances` is renamed to `org.receivables`
or (catalogue-key rename only, no migration — `ReportDefinition` is code-resident) and repointed;
`org.parent_invoices`/`org.parent_payment_status` now read `ParentInvoiceRepository` directly, no
longer a `StudentInvoice` grouping scan; `org.student_billing`/`org.bus_report` stay registered,
unchanged, reading the frozen historical `StudentInvoice` table, but are no longer the frontend
Report Center's primary listing. `org.vehicle_revenue` needed no change — it already calls the
(now-repointed) `get_vehicle_financial_overview`.

**A second real bug found while wiring `ParentFinanceApplicationService.list_parent_invoices` to
the two report builders that call it with `page_size=1000`**: the rewrite's first pass passed
`page_size` straight into `OffsetPageRequest`, which rejects any value above `MAX_PAGE_SIZE` (100)
in its own constructor — exactly the "a cap larger than the layer below allows is an error, not a
smaller result" Permanent Lesson this file already documents for report builders, now also true one
layer up, in the service method reports call *through*. Fixed by paging internally in
`MAX_PAGE_SIZE` chunks up to the requested size when it exceeds the cap, mirroring `core/di/
report_definitions._collect`'s own established technique.

**Frontend: the whole workflow reachable end to end, in the directive's own vocabulary.**
`CreateParentForm.tsx` gained a "Parent billing" section in the same nested registration
transaction's own drawer — `monthlyFee` left blank means "configure later"; filled in, it commits a
second, independently-committed `PUT .../billing-profile` call after `POST /parents` succeeds (the
same disclosed "second call, second transaction, second module" gap ADR-0003's own IAM-user-
provisioning precedent already accepts). `ParentsPage.tsx`'s detail drawer gained `Billing` (the
family's `ParentBillingProfile`, editable via the new `BillingProfileForm.tsx`) and
`Current invoice` (this family's most recent real `ParentInvoice`, with the "Update Payment Status"
action placed directly beside it, per the directive's own mockup) sections, replacing the old
`PaymentHistorySection`/`RecordParentPaymentForm` outright. The new `SetInvoicePaymentStatusForm.tsx`
is the *entire* payment surface this frontend now has: a plain Unpaid/Partial/Paid radiogroup, an
amount field that appears only for Partial, and a `ConfirmDialog` step before saving any actual
status change — no payment method, reference, or history anywhere. `OrgFinancePage.tsx`'s
"Parent invoices" tab now lists real invoices (`row.id`, not a `(parentId, period)` composite key),
its KPI row reads "Expected Billing"/"Collected"/"Receivables"/"Net Result", and "Generate invoices"
became "Generate monthly invoices" — one click against the new `POST /parent-invoices/generate`,
no fee-plan/student picker, since the Billing Profile already names the parent and the fee.

**Live-verified end to end against the running stack and its own real (small, seeded) dataset** —
not a fake-backed test claim: `alembic upgrade head` (and a full downgrade→downgrade→upgrade round
trip, `alembic check` clean both times), `PUT .../billing-profile` → `POST .../generate` (idempotent
re-run against an already-migrated period correctly skipped; a fresh period correctly issued
`$80.00 unpaid`, `due_date` honoring the profile's own `due_day`) → `PATCH .../payment-status`
(`partial` → `$30.00`/`$50.00` balance, then `paid` → full/`$0.00`) → `GET /school-finance/summary`
(billed/collected/outstanding moved by exactly the same amounts) → `GET /school-finance/vehicles`
and `GET /school-finance/profit-and-loss` (the P&L's own `student_revenue` line matched the finance
summary's `collected_amount` exactly, proving no double-count) → all four updated/new report
`preview` endpoints, plus a real PDF and a real XLSX export. Backend: 1734 unit/architecture/
contract tests + 157 subtests, 335 integration tests (1 pre-existing, unrelated Redis skip) — all
green. Frontend: 708 tests, `tsc -b` clean, production build clean.
**Not verified:** browser/UI interaction — the Chrome extension was not connected in this
environment for this pass, the same disclosed limitation this file already carries for several
earlier phases; every workflow above was instead verified directly against the running API.

## Live Video Stream Ownership, Camera Presence and Fallback (ADR-0046, 2026-09-26)

Production (2026-09-18 → 09-25) showed live video failing for reasons that were RAAD's own, on top
of a fragile device uplink. `docs/architecture/adr/0046-live-video-stream-ownership-and-camera-presence.md`
has the evidence and the design; what a future change must not undo:

- **The relay owns the physical stream, not the viewer's session.** A JT/T 1078 terminal keeps one
  transmission per channel and `0x9102` names only the channel. One session per viewer owning the
  channel let one user's timed-out session stop another user's video. Device streams are keyed by
  `(terminal, channel, kind)` and shared by every session watching them; `0x9102` goes out only when
  the last one has left (after a linger). Never reintroduce a per-session start/stop.
- **One publisher, in order.** The relay publishes every start and stop for a stream, stamped with a
  generation; the Business API only asks (`relay_signals_device`). Two publishers (backend starts,
  relay stops) let a stale stop land after a new start on every focus change.
- **Live and intercom on one channel are separate streams**, and a live stop while an intercom is open
  uses `0x9102` close type 2 ("video only"). Close type 0 closes all audio of the channel and killed
  a running intercom in production.
- **Camera presence is the terminal's own report** (`0x0200` item `0x15`, video signal loss per
  channel), kept in Redis for 30 days so it survives outages (`fleet_device.CameraSignalStatePort`, the ADR-0044 pattern),
  exposed as `CameraDTO.video_signal`. The channel count from `0x1003` says how many inputs exist,
  not how many cameras: this terminal has cameras on ch1 and ch3 only. `POST /video/live` refuses an
  `absent` camera (409 `CAMERA_NOT_CONNECTED`); intercom and playback are not gated.
- **Keyframe-aware delivery.** A viewer never receives an inter frame without its keyframe; a viewer
  that falls behind is resynchronised on the next keyframe, never fed single dropped chunks.
- **Main → sub fallback is per viewer and lives in the browser** (`features/video/mainStreamFallback.ts`),
  because only the player can see a frozen or lagging picture. The relay runs a channel on main while
  any session wants main, so one viewer's fallback never downgrades another's.

**Permanent lesson.** When the terminal's own state is shared by several platform requests, model the
terminal's resource and reference-count it; a request-shaped model silently turns every concurrent
user into a way to break the others.

**Not verified here:** the terminal's behaviour for close type 2 and a mid-session resolution change
in the browser; the terminal was offline for this work.

## Parent Payment Ledger, Student & Vehicle Finance (ADR-0047, 2026-09-28)

Amends ADR-0042 §4 at the user's direction.
`docs/architecture/adr/0047-parent-payment-ledger-student-and-vehicle-finance.md` has the
design; what a future change must not undo:

- **Money reaches a Parent Invoice only through a `ParentPayment`.** Each payment is allocated to
  the invoice's lines (one per student), and the invoice's status and `amount_paid` are derived
  from the lines. Never reintroduce a way to set a paid amount directly: two paths disagree.
  - Guards live in the domain: cancelled (409), fully paid (409), currency (400), and allocation
    above a line's balance (400).
  - `row_version` refuses concurrent double payment.
  - `idempotency_key` (a partial unique per organization) makes a resubmitted form one payment.
- **Student and parent figures are the same rows at two grains.** A student's balance is their
  lines; a parent's is the sum. Legacy `StudentInvoice`/`StudentPayment` stay readable but never
  add to any total: ADR-0042 already copied their money into Parent Invoices.
- **Every figure has one source, so nothing is counted twice.**

  | Figure | Source |
  |---|---|
  | Student income | Payment allocations, by `received_on` |
  | Daily vehicle income | `erp_income.income_type = daily_vehicle` (requires a bus) |
  | Other income | `erp_income.income_type = other` |
  | Expenses | `erp_expenses` |

  Student income is never an `Income` row.
- **Vehicle attribution is the bus frozen on the invoice line at generation, copied onto each
  allocation.** `StudentAssignment` has no effective dates, so live assignment must never be used
  to re-attribute past money.
- **Parents read their own invoices only through `GET /me/invoices`**, self-scoped. `parent`
  still holds no `school_erp.*` permission.
- **Automatic monthly billing is opt-in per deployment**
  (`RAAD_WORKERS__AUTO_GENERATE_PARENT_INVOICES`, default false).

**Not built:**
- Expense attachments (needs `python-multipart` and a file store with a backup).
- EVC Plus/Zaad.
- ~~Per-child pricing inside a family~~ — built by ADR-0048, below.

## Transport People Foundation (ADR-0049/0050/0051, 2026-09-30)

Phase 1 of the transport-management roadmap. RAAD tracks the people who work on buses; it is
**not an HR system** — no payroll, recruitment, generic attendance, timesheets, appraisal,
benefits or leave. What a future change must not undo:

- **Every driver is a staff member first.** `TransportStaff` holds the person (name, phones,
  title, status); `Driver` is the driving extension (licence + login), linked by
  `drivers.staff_id` (NOT NULL, unique). Never record a person twice: "Give driver access"
  creates a login and a `Driver` for an existing staff member, and `POST /drivers` creates the
  staff record in the same transaction. Only drivers log in; other staff have no login.
- **A job title is a label and grants nothing.** Titles are each organization's own
  (`transport_staff_roles`), archived, never deleted. Driving is the `Driver` extension, never
  the word "Driver"; the UI only flags a mismatch.
- **Crew history is never overwritten.** A `VehicleStaffAssignment` is ended (`ends_on`
  inclusive), never edited or deleted; each records the title held at the time. One open
  assignment per person per bus (partial unique index); overlapping dated rows are refused by
  the service. A bus is checked against the staff member's organization through `fleet_device`'s
  application service (`core/di/transport_staff_adapters.py`); a bus elsewhere is a 404. The
  crew lives at `/staff-assignments?vehicle_id=`, because `/vehicles` belongs to `fleet_device`.
- **"Left" is one transaction:** it ends every current or planned assignment today and disables
  the linked driver.
- **Personal data stays out of events and audit.** Payloads carry ids, statuses, dates and the
  names of changed fields only. Emergency contacts and document numbers are Org Admin only: the
  router nulls them for every other role and sets `private_fields_visible`.
- **Documents are metadata only** — no files. A renewal is a new row; the old one points at it
  (`replaced_by_id`, a `DEFERRABLE INITIALLY DEFERRED` FK, because a flush emits a table's
  UPDATEs before its INSERTs) and stops alerting. Each alert threshold is sent once, to every
  active Org Admin, in-app (`system` type); a document is marked only after its notifications
  are written. `RAAD_WORKERS__STAFF_DOCUMENT_EXPIRY_ALERTS=false` disables the job.

**Permanent lesson.** A self-referencing foreign key updated in the same flush that inserts its
target fails with an immediate constraint, whatever the domain order: make it deferrable.
`tests/architecture/test_permissions_are_granted.py` now enforces "a permission string is not a
grant" for every route.

**Later phases:** absence and substitutes (2, built), incidents (3, built), compliance (4, built), a staff
mobile role (5), dashboards (6).

## Daily Transport Operations (ADR-0052/0053/0054, 2026-09-30)

Phase 2 of the transport-management roadmap. What a future change must not undo:

- **Trips come from a weekly timetable, through one plan.** `route_timetable_entries` (bus,
  route, morning/afternoon, weekdays, default driver, validity) and `operating_closures` feed
  `_plan_generation`, which the opt-in job (`RAAD_WORKERS__AUTO_GENERATE_TRIPS`), the manual
  "Generate the next 7 days" action and its dry-run preview all use. Change generation rules
  there only, or the preview stops matching what is created.
- **One non-cancelled trip per bus, date and period** (`ux_trips__vehicle_date_type`, partial).
  Generation never recreates a trip that exists **or was cancelled**: a cancellation is a
  decision. Editing a timetable entry never touches trips already generated.
- **Unavailability is not leave management.** No requests, approvals, balances or accruals;
  the Org Admin records a fact, and nothing is reassigned automatically. The note is Org Admin
  only and never enters an event.
- **A cover changes crew and trips in one commit**: the substitute's temporary crew row
  (ADR-0050) plus, for a driver, the switch of that driver's *scheduled* trips on that bus.
  Withdrawing restores the original driver on days they are available.
- **One coverage rule** (`_Coverage` in `operations_services.py`): the board, the generation
  plan and the uncovered-trip alerts all ask it. A trip is uncovered when its driver is
  inactive, is no longer active staff, or is unavailable that day.
- **Cancellation is final, from `scheduled` only, with a reason parents read.** Parents of the
  children on that route and bus are told by `TripCancelledNotifier`, **not subscription-gated**
  (a child waiting at a stop is a safety matter, `.claude/rules/backend.md` #6).
- `trip_status` gained `cancelled` through `ALTER TYPE … ADD VALUE` in an autocommit block;
  PostgreSQL will not use a new enum value in the transaction that added it.

**Permanent lesson.** **Do every read before the first `add()` in a Unit of Work.** A query
issued after an `add()` autoflushes, and autoflush orders INSERTs by class name, not by
foreign key — it bypasses `SqlAlchemyUnitOfWork`'s dependency-ordered flush, which runs only
at commit. Creating a cover wrote `staff_covers` before the crew row it references and failed
on the foreign key; only the PostgreSQL test saw it.

**Not built:** term calendars, per-stop timings and ETA, recurring unavailability, staff
requesting time off, automatic substitute suggestions, the `trip_students` roster snapshot.
The driver app receives `cancelled` and substitutes' trips untested (no Flutter SDK here).

## Safety Alerts & Incident Log (ADR-0055/0056/0057, 2026-09-30)

Phase 3 of the transport-management roadmap. What a future change must not undo:

- **An alert is an alarm that started.** The device gateway publishes `DeviceAlarmRaised` only
  on the rising edge of a mapped alarm bit (the previous alarm word lives in Redis per
  terminal), and `safety_alerts` keeps **one open alert per bus and type** (partial unique
  index while `open`/`acknowledged`): a repeat bumps `occurrences` and publishes nothing, so a
  flapping bit is one alert and one notification. Unmapped bits are ignored, never guessed.
- **Critical (SOS, collision, rollover) and not late → Org Admins are notified.** An alarm
  received more than 10 minutes after it happened is shown, flagged, and notifies nobody.
  Neither alerts nor parent notices are subscription-gated (`.claude/rules/backend.md` #6).
- **Acknowledging an SOS asks the terminal to clear it (`0x8203`), best effort.** The alert is
  acknowledged in RAAD whatever the device does; `device_confirmation` records only whether the
  request could be sent. Other types are status bits the terminal clears itself.
- **Incidents are an operational log, not a case system.** No driver scoring, discipline,
  insurance or legal fields. Closed is final and needs a resolution; "recorded in error" is set
  only on close, so nothing is deleted. Text, people and notes are Org Admin only (RAAD staff
  get category, severity, status, dates and bus), and **no event carries text or people**: the
  parent-notice notifier reads the message back through `transport_ops`.
- **Alert → incident is two modules, two transactions**: the incident is recorded, then the
  alert is resolved with its id. A failure between them leaves the incident and an open alert,
  never a resolved alert with no incident.

**Permanent lesson.** **Convert client times to UTC before they reach a naive column.** The
mappers only strip `tzinfo`, so an offset like `+03:00` was stored three hours off while every
test (all in UTC) passed. Normalise in the application service, where the value enters.

**Not verified:** a real alarm and `0x8203` on the physical terminal (offline); the local
Docker gateway image predates this phase. **Not built:** attachments (no file store), the LSZ
adapter's alarms, parent-facing incident history.

## Document Requirements & Compliance (ADR-0058/0059, 2026-10-01)

Phase 4 of the transport-management roadmap. Metadata only: no document files, no vehicle
documents. What a future change must not undo:

- **Nothing is required until an Org Admin says so.** A document type's `required_for`
  (`none`/`drivers`/`all_staff`) and `enforcement` (`warn`/`block`) default to `none`/`warn`.
  Never seed or migrate a type to required: production had no documents recorded, and a
  requirement without them flags everyone at once. The setup screen shows the impact first.
- **`drivers` means driver access, never a job title** (ADR-0049 §2: a title grants nothing).
- **Compliance is computed, never stored, by one rule.** `domain.services.staff_compliance`
  decides; `application/compliance.ComplianceIndex` loads once and answers for any person and
  day. The staff record, the compliance list, the board, the generation preview and the planning
  checks all ask it. A second implementation anywhere would let them disagree.
- **Missing and expired both fail.** A document is valid through its expiry date; no expiry date
  always passes; a superseded document never counts; an archived type requires nothing.
- **Compliance is one more reason in the one coverage rule** (`driver_not_compliant`), checked
  on the trip's date. Generation still creates the trip and flags it. Crew get a badge and
  never make a trip uncovered.
- **`block` refuses new planning only**: naming a substitute, setting or changing a timetable
  driver, scheduling a trip. Crew assignment only warns. **Starting, ending or cancelling a
  trip is never blocked**, and nothing is reassigned or cancelled automatically: refusing the
  06:45 trip because a licence lapsed overnight leaves children at their stops. The board and
  the uncovered-trip alerts are what catch it.
- **Reasons never include a document number**, so every reader of staff may see compliance.

**Not built:** uploads and scans (would reverse ADR-0051 and needs a file store), vehicle
documents, requirements per job title, staff self-service (Phase 5), compliance reports (Phase 6).

## Mobile App & Self-Service API (ADR-0060/0061, 2026-10-02)

Phase 5 of the transport-management roadmap, and the first time the Flutter app was compiled.
What a future change must not undo:

- **Parents and drivers reach their data only through self-scoped `/me` routes.** No
  permission, and no route takes a parent, driver, staff or student id; the two path ids that
  exist (a trip, an unavailability) answer 404 when they are someone else's. Never grant
  `parent` or `driver` an organization-wide read to make a screen work.
- **A parent sees only their own child's two stops.** `/me/transport` never returns the route's
  stop list: that would give one family another family's pickup point.
- **"Is a trip active" comes from `transport_ops`, never from the cached position.** The device
  plane cannot know trips and always writes `trip_id=None`. Deriving the tracking time window
  from the snapshot denied every parent, during every trip, with a fully green suite whose
  fakes carried a `trip_id` production never produces.
- **A stop notification goes to the families at that stop, on that trip**: pickup stop in the
  morning, dropoff stop in the afternoon. Trip started/ended/arrived still go to the whole bus.
- **One stop must never silence the stops after it.** The evaluator passes over a stop with no
  radius, and moves to a later stop once the bus is there (ADR-0061 §7, amending ADR-0014).
- **The app says only what RAAD knows.** No boarding record exists, so history says a trip ran
  or was cancelled, never that a child boarded or missed the bus. No ETA: the app shows the
  straight-line distance to the family's stop from the live position.
- **A driver's unavailability is a reported fact** (ADR-0053 unchanged): nothing is reassigned,
  the office is told, and the driver can withdraw only until cover exists.
- **The phone is never a tracking source.** The Android manifest requests no location.
- **A release build refuses plain HTTP** (`Env.releaseConfigurationError`, and the Android
  network security config). Debug builds may use it to reach a development machine.
- **One Flutter app, role-routed.** Somali by default, English available
  (`core/l10n/strings.dart`). Known bus events are worded by the app; the office's own
  messages are shown as written.

**Permanent lessons.**
- **A fake that carries a value production never produces proves nothing.** Build fakes from
  what the upstream actually emits; here that was `trip_id=None`.
- **The first compile is a test nobody had run.** The mobile code had been "complete" for two
  months with a subscribe frame the server ignored (no `type`), list responses decoded to an
  empty map, and no token refresh. None was visible until a toolchain and a real server met it.

**Not built:** background push (no Firebase project, no sender; `PushService` is the seam),
ETA, notification preferences, a boarding record, iOS build, store release signing.

## Organization Admin on Mobile (ADR-0062, 2026-10-07)

RAAD Mobile has three experiences: parent, driver, and a read-only view for the Organization
Admin. What a future change must not undo:

- **The admin view reads; it does not write.** It uses endpoints the web dashboard already
  calls with permissions `org_admin` already holds: no new route, permission or migration.
  Acknowledging an alert or cancelling a trip from a phone each needs its own decision.
- **There is no "organization user" role.** The seven roles are unchanged; `org_admin` is the
  only organization-side account. RAAD's own staff roles get no mobile experience.
- **No video for the admin on mobile.** Org Admin video stays on the web
  (`.claude/rules/frontend.md` #4); mobile video stays the per-parent grant of ADR-0026.
- **One theme for all three experiences**, taken from `frontend/src/styles/tokens.css`, light
  and dark, following the device until the person chooses. Do not give a role its own theme,
  and use `context.muted`/`context.colors` in screens, not fixed colours.
- **A figure that cannot be read is a dash, never zero.**

## Closed Months, Salary Run, Inactive Parents (ADR-0063/0064/0065)

- **A closed month's money does not change.** Every write that dates money (income, expense,
  parent payment, void, parent invoice generate/cancel) calls `_ensure_open`. A new money write
  must call it too. Old debt is still collectable with a payment dated in an open month.
- **Salaries stay ordinary expenses** with reference `SALARY-{staffId}-{period}`; "Pay salaries"
  is that write repeated. No payroll module.
- **Deactivating a parent also disables their children and ends their bus assignments**
  (ADR-0066), unless a child has another active parent; reactivating does not undo it. An Org
  Admin may reset passwords inside their own organization.
- **Deactivating a parent stops new invoices and cancels nothing.** Existing debt stays until a
  person cancels it. A cancelled invoice is never re-issued by the scheduled run (ADR-0064).
- **"Not cancelled" and "still owed" are stated once** (`_not_cancelled`, `_outstanding`).

## Vehicle Type and Daily-Fare Buses (ADR-0070, 2026-12-20)

A vehicle has a `vehicle_type` (label only) and exactly one `service_mode`: `monthly_students`
(parent invoices) or `daily_fare`. What a future change must not undo:

- **`VehicleDailyFare` holds what is expected; `Income(daily_vehicle)` is what was collected.**
  Never store a collection twice, and never let a daily bus's money enter a student figure.
- **A fare change is a new rate** (`effective_from`), never an edit of an old one, and it may not
  reach a closed month. Days off are per bus only: school-wide closures (ADR-0052) do not
  apply to a daily bus, which may run on a school holiday.
- **The shortfall is summed per day**, so one over-collected day cannot hide a missed one.
- **Students cannot be assigned to a `daily_fare` bus** (409). The reverse is not enforced:
  students already on a bus switched to `daily_fare` stay on its monthly invoices.
- **A job reminds Org Admins of missing daily fares** (yesterday and before, once per day via
  `reminded_through`; off days and closures excluded; UTC dates).
- **Bus costs are visible per bus (ADR-0071).** The daily-bus report carries `expense_amount` and
  `net_amount` (collected − expenses naming the bus). Organization-wide costs stay out of bus rows
  by design; Vehicle finance states their total beneath the table. A salary with no bus takes the
  staff member's single current bus *at save time*; with none or several it stays organization-wide.
- **Not verified against PostgreSQL** when written (no database was reachable).

## Per-Student Transport Pricing (ADR-0048, 2026-09-28)

Amends ADR-0042 §1 at the user's direction ("the fee must be assigned individually to each
student"). `docs/architecture/adr/0048-per-student-transport-pricing.md` has the design; what a
future change must not undo:

- **Each student's fee is their own row, `StudentBillingProfile`** (`erp_student_billing_profiles`,
  one per organization + student). A Parent Invoice line is that fee, frozen at generation; the
  invoice total is the sum of its lines. There is no family fee to split. The
  `ParentBillingProfile` is only the billing *account* (active, start period, due day, currency);
  its old `monthly_fee` column is kept as history and must not be read again.
- **Never price a child by guessing.** No fee means `no_fee`: the child is left off the invoice
  and named in the generation preview and in the scheduled run's WARNING log. 0.00 means "rides
  free". The migration took each student's fee from their latest real invoice line and invented
  none for never-billed students.
- **One plan decides the run and its preview** (`_plan_generation`). Change billing rules there
  and nowhere else, or the confirmation screen will stop matching what is issued.
- **A child is billed once per period** even with two paying guardians: primary link wins, then
  the lowest parent id; a child already on another live invoice for the period is skipped.
- **The per-family unique index is partial (`status <> 'cancelled'`)**, so cancel-and-regenerate
  is the correction path for a wrong fee.
- **Siblings share one bus** (the transport family/vehicle rule), so per-line vehicle snapshots
  differ only across families or across a family's bus change today.
