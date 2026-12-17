# ADR-0067: Mobile parity for the Org Admin, parent-chosen stops, driver weekly planning

Status: Accepted (user decisions, 2026-12-17)

## Context
A live audit of the mobile app (Org Admin, Driver, Parent) found bugs (fixed in `7235397`) and the
user decided the product direction below. Several decisions amend earlier text:
ADR-0062 / `.claude/rules/flutter.md` #1 (admin on mobile is read-only), ADR-0061 / flutter.md #2
(the phone is never a location source), ADR-0061 §"a parent never sees the route's stop list".

## Decisions
1. **The Org Admin on mobile may do what the web dashboard does** (finance, trips, staff, routes,
   attendance), through the same endpoints and the same permissions. No new permission. Video stays
   web-only (frontend.md #4). Exceptions the web keeps: RAAD-staff-only screens (devices, billing of
   RAAD itself). This **amends ADR-0062 and flutter.md #1**.
2. **The phone's location may be read to place a stop, never to track.** A driver may capture a stop
   at their position, and a parent may share their position as their child's pickup point. The app
   never streams location (flutter.md #2 stays for tracking). Android requests
   `ACCESS_FINE_LOCATION` for this one purpose.
3. **A driver's own trips follow the office's rules**: not in the past, not on a closed day, one
   trip per bus and period, blocking document types refuse (ADR-0052/0059). `POST /me/trips/plan`
   plans several days at once; each day and period is judged alone and the refused ones come back
   with the reason.
4. **A parent chooses the pickup stop.** `GET /me/students/{id}/stop-options` offers the shared stops
   of the child's route by name and order, and `PUT /me/students/{id}/stop` takes a shared stop or the
   phone's position (a new private stop). `stops.is_home` marks a family's own point: it is never
   offered to another family and never shown on a parent's map, which keeps ADR-0061's privacy rule.
   The bus's driver is notified (`StudentStopChosen`). `assign-student-stop` (driver) is restricted to
   the driver and the Org Admin: before, any authenticated role could place a stop for any student.
5. **Parents lose `billing.plans.list` and `reporting.reports.read`**: nothing in their experience
   uses them.
6. **Parent absence** (`POST /me/students/{id}/absence`) acts only on the child's own bus, never
   overwrites a boarded child, uses the Mogadishu date, and tells the driver (`StudentAbsenceReported`).

## Consequences
Migration `b9c0d1e2f3a4` adds `stops.is_home` (existing "Guriga ..." stops backfilled) and revokes the
two parent grants. Compatibility: the previous mobile build keeps working (additive endpoints).
Out of scope here and decided separately: in-app payment and automatic payment recognition.
