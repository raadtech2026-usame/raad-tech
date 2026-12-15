# ADR-0064: Cancelled invoices owe nothing; unattended billing respects cancellations

Date: 2026-12-15. Status: Accepted. Amends ADR-0048 and ADR-0047 §9.

## Context

The user reported cancelled money still appearing in totals. Parent invoice reports summed
cancelled rows, a cancelled invoice still showed a balance (so clients listed it as payable),
and the scheduled monthly run, once enabled, would have issued cancelled invoices again on
every tick, because a cancelled invoice does not count against the uniqueness rule.

## Decision

1. A cancelled Parent Invoice has a balance of zero.
2. Report totals exclude cancelled invoices. They are listed only when filtered by
   `status=cancelled`.
3. The scheduled run treats a cancelled invoice as billed: it issues nothing for that family
   or those children in that period. The manual "Generate monthly invoices" action still does,
   and remains the correction path for a wrong fee.

## Unchanged

A month is not locked. An unpaid invoice stays a receivable in its own period, and the next
period is billed separately. Automatic billing stays opt-in
(`RAAD_WORKERS__AUTO_GENERATE_PARENT_INVOICES`); enable it only once this change is deployed.
