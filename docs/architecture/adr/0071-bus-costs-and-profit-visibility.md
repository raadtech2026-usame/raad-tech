# ADR-0071: Bus costs, salaries and profit are visible per bus, and what is not charged to a bus is shown

Status: Accepted (2026-12-20, user request)

## Context
After ADR-0070 the owner asked: record a daily bus's expenses where its collections are, deduct
them, and see profit; find why expenses and paid crew salaries rarely reached a bus's report.

Findings in production (read-only, 2026-12-20):
- The only salary expense (`SALARY-…-2026-12`, 200.00) had `vehicle_id = NULL` although the staff
  member has exactly one current bus. The single-salary form took the bus from an effect that runs
  when the crew list loads; nothing re-checked at the moment of saving, so a payment could be
  saved with no bus. The bulk "Pay salaries" drawer resolves the bus at save time and was correct.
- 3 of the 14 expenses were organization-wide (fleet fuel, salaries, workshop) and by design
  (ADR-0047, `sum_by_vehicle_between` excludes NULL) appear only in Profit & Loss. The vehicle
  view did not say so, so a person looking at a bus table could not see where that money went.

## Decisions
1. **Salary resolves its bus when it is saved.** If the form has no bus and the staff member has
   exactly one current bus, that bus is used. With none or several, the expense stays
   organization-wide and the form says so (nothing is split or guessed).
2. **The daily-bus report carries expenses and net.** Per bus: `expense_amount` (non-voided
   expenses naming that bus in the window) and `net_amount = collected − expense`. Same window
   and single-currency rule as the rest of the report. Expenses are the ordinary `Expense` rows;
   nothing is stored twice.
3. **Daily buses tab can record an expense for a bus** with the existing expense write (bus and
   date set), so daily running costs live beside the collections.
4. **Vehicle finance shows what is not charged to a bus** as one line under the table (total
   expenses from Profit & Loss minus the sum of bus expenses) and the net after it, so the table
   reconciles to Profit & Loss. Shared costs are never allocated across buses automatically.

## Not done
Automatic allocation of shared costs (fuel for all buses) across buses; splitting a salary across
several buses; changing existing rows (a person edits an old expense to name its bus).
