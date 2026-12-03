"""allow re-recording a salary after its expense is voided

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-12-03 13:30:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d5e6f7a8b9c0"
down_revision: Union[str, None] = "c4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ux_erp_expenses__salary_reference", table_name="erp_expenses")
    op.create_index(
        "ux_erp_expenses__salary_reference",
        "erp_expenses",
        ["organization_id", "reference"],
        unique=True,
        postgresql_where=sa.text(
            "reference LIKE 'SALARY-%' AND reference IS NOT NULL AND is_voided = false"
        ),
    )


def downgrade() -> None:
    op.drop_index("ux_erp_expenses__salary_reference", table_name="erp_expenses")
    op.create_index(
        "ux_erp_expenses__salary_reference",
        "erp_expenses",
        ["organization_id", "reference"],
        unique=True,
        postgresql_where=sa.text("reference LIKE 'SALARY-%' AND reference IS NOT NULL"),
    )
