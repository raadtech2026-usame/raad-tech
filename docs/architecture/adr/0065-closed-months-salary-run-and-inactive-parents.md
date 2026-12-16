# ADR-0065: Closed months, the salary run, and inactive parents

- Status: Accepted (user direction, 2026-12-16: "5 qodob xali")
- Amends: ADR-0040, ADR-0047, ADR-0049, ADR-0063, ADR-0064

## Context

A review of school finance found: a past month could be changed at any time with its totals
moving silently; salaries were paid one person at a time through a form that forced a bus;
"cancelled" and "balance" were written out in many queries; the platform view still listed the
pre-2026-09-11 student invoices beside real ones; and the rule for an inactive parent was
nowhere written down.

## Decisions

### 1. An ended month can be closed
An Org Admin closes a month after it ends (`erp_closed_periods`). While closed (409):
- no income or expense dated in it is recorded, edited or voided;
- no parent payment dated in it (`received_on`) is recorded or voided;
- no parent invoice for that period is generated or cancelled.

Reopening needs a reason. The closure row is kept and marked reopened, never deleted.

A debt from a closed month **can still be collected**: the payment is dated when the money is
received, in an open month. The closed month's cash does not change; the amount still owed on
its invoices does, which is correct.

The check is in the application layer. A close that races a write made in the same instant is
not prevented; closing is a rare, deliberate act on a month that has already ended.

The frozen legacy `StudentInvoice`/`StudentPayment` routes are not guarded: their money is in no
total (ADR-0047).

### 2. Salaries are paid as one run
The staff page offers "Pay salaries": every staff member with a monthly salary for a chosen
month, unpaid ones preselected, one confirmation. It records the same expense with the same
`SALARY-{staffId}-{period}` reference per person, so the existing unique index still prevents
paying twice. The bus is taken from the person's current crew assignment when there is exactly
one, and left empty otherwise; it is optional in the single form too. This is not payroll: no
advances, deductions or tax (ADR-0038 scope is unchanged). Each payment is its own request, so
a failure part-way leaves the earlier ones recorded and reports the rest; running again pays
only those still unpaid.

### 3. "Cancelled" and "still owed" are stated once
In SQL, `_not_cancelled` and `_outstanding` in `school_erp/infra/repositories.py`. In Python,
`ParentInvoice.balance_due`. New queries use them.

### 4. Legacy student billing leaves the screens
The platform organization view no longer lists legacy student invoices and payments. The data
and API routes are kept (ADR-0042 decision 2).

### 5. What deactivating a parent does
- They get **no new invoices** from either the manual or the scheduled run (ADR-0063).
- Invoices already issued **remain debt** and still count in receivables.
- Removing such a debt is a person's decision: cancel the invoice (ADR-0064). Deactivating never
  cancels money automatically.
