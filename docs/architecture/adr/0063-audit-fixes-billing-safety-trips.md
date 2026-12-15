# ADR-0063: December 2026 audit fixes

- Status: Accepted
- Date: 2026-12-15
- Amends: ADR-0039 (§1, §3), ADR-0048, ADR-0052

## Context

A production audit (2026-12-15) found the defects below. The product owner directed that they be
fixed.

## Decisions

1. **A 0.00 SaaS invoice is paid at issue**, and never counts as unpaid. Without this a free plan
   locks its organization out at the second period end.
2. **Safety capabilities are not billing-gated** (`.claude/rules/security.md` #6). ADR-0039's
   outer gate ran before CR-1 and so cancelled CR-1's own live-GPS carve-out. An explicit list in
   `core/policies/organization_access.is_safety_capability` stays open: live position and
   `/ws/tracking` for parents and drivers, trip start/end for drivers, notifications for every
   tenant role, SOS alerts for the Org Admin. Everything else stays closed, including the Org
   Admin's live map and all history.
3. **An inactive parent is not billed**, whatever their billing profile says.
4. **Trips left open longer than `RAAD_WORKERS__TRIP_AUTO_END_AFTER_HOURS` (12) are ended** by
   the worker, flagged `auto_closed`; no "trip ended" notification is sent.
5. **`/metrics` answers 404 to proxied requests.** Internal scrapes are unaffected.
6. **Money invariants are also database CHECK constraints** (migration `e6f7a8b9c0d1`).
7. A cancellation reason is kept in the invoice's `notes`.

## Not changed, pending a product decision

- `past_due` still denies access immediately (ADR-0039 amendment, 2026-09-09), so the automatic
  grace window only sets when a subscription becomes `suspended`.
- The vehicle report still attributes collections with no frozen bus to the student's current bus,
  which differs from ADR-0047 §5.
- A driver may still reverse their own current-period receipt marks.

## Known documentation gap

`data_transfer`, student attendance, staff salary tracking and the driver web portal exist in code
without an ADR and in places contradict `CLAUDE.md` and `.claude/rules/`. They need a
retrospective record.
