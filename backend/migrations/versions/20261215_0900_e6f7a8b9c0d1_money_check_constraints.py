"""money invariants as database CHECK constraints (ADR-0063 §6)

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
"""

from alembic import op

revision = "e6f7a8b9c0d1"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None

# A line may be 0.00: two real November lines are.
_CHECKS = (
    ("erp_parent_invoices", "ck_erp_parent_invoices__amounts",
     "amount > 0 AND amount_paid >= 0 AND amount_paid <= amount"),
    ("erp_parent_invoice_lines", "ck_erp_parent_invoice_lines__amounts",
     "amount >= 0 AND amount_paid >= 0 AND amount_paid <= amount"),
    ("erp_parent_payments", "ck_erp_parent_payments__amount", "amount > 0"),
    ("erp_parent_payment_allocations", "ck_erp_parent_payment_allocations__amount", "amount > 0"),
    ("erp_expenses", "ck_erp_expenses__amount", "amount > 0"),
    ("erp_income", "ck_erp_income__amount", "amount > 0"),
)


def upgrade() -> None:
    for table, name, condition in _CHECKS:
        op.create_check_constraint(op.f(name), table, condition)


def downgrade() -> None:
    for table, name, _ in reversed(_CHECKS):
        op.drop_constraint(op.f(name), table, type_="check")
