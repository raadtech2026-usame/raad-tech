"""daily-fare reminders: remember how far the Org Admin has been told (ADR-0070)

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
"""

import sqlalchemy as sa
from alembic import op

revision = "e2f3a4b5c6d7"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("erp_vehicle_daily_fares", sa.Column("reminded_through", sa.DATE(), nullable=True))


def downgrade() -> None:
    op.drop_column("erp_vehicle_daily_fares", "reminded_through")
