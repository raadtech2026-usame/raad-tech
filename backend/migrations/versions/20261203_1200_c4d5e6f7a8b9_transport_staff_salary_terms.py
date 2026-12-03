"""transport staff: add monthly salary terms

Revision ID: c4d5e6f7a8b9
Revises: b2c3d4e5f6a8
Create Date: 2026-12-03 12:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, None] = "b2c3d4e5f6a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("transport_staff", sa.Column("monthly_salary", sa.DECIMAL(12, 2), nullable=True))
    op.add_column("transport_staff", sa.Column("salary_currency", sa.CHAR(3), nullable=True))
    op.create_index(
        "ux_erp_expenses__salary_reference",
        "erp_expenses",
        ["organization_id", "reference"],
        unique=True,
        postgresql_where=sa.text("reference LIKE 'SALARY-%' AND reference IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ux_erp_expenses__salary_reference", table_name="erp_expenses")
    op.drop_column("transport_staff", "salary_currency")
    op.drop_column("transport_staff", "monthly_salary")
