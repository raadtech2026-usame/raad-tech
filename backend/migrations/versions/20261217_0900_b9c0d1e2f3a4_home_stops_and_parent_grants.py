"""mark family stops as private, and take two unused grants away from parents (ADR-0067)

A stop created from a family's own location is that family's pickup point and must never be
offered to another family. `is_home` is the flag; the existing "Guriga ..." stops that drivers
captured at doors are backfilled as home stops.

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
"""

import sqlalchemy as sa
from alembic import op

revision = "b9c0d1e2f3a4"
down_revision = "a8b9c0d1e2f3"
branch_labels = None
depends_on = None

_PARENT_GRANTS = ("billing.plans.list", "reporting.reports.read")


def upgrade() -> None:
    op.add_column(
        "stops",
        sa.Column("is_home", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.execute("UPDATE stops SET is_home = true WHERE name LIKE 'Guriga %'")
    for permission in _PARENT_GRANTS:
        op.execute(
            f"DELETE FROM role_permissions WHERE role = 'parent' AND permission = '{permission}'"
        )


def downgrade() -> None:
    for permission in _PARENT_GRANTS:
        op.execute(
            "INSERT INTO role_permissions (role, permission) "
            f"VALUES ('parent', '{permission}') ON CONFLICT DO NOTHING"
        )
    op.drop_column("stops", "is_home")
