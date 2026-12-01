"""transport_ops: assign routes directly to buses

Revision ID: b2c3d4e5f6a8
Revises: a1b2c3d4e5f7
Create Date: 2026-12-01 12:00:00.000000

Routes can be assigned independently of a trip timetable. Existing unambiguous route/bus links
are copied from active student assignments and active timetable entries.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b2c3d4e5f6a8"
down_revision: Union[str, None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("routes", sa.Column("vehicle_id", sa.CHAR(length=26), nullable=True))
    op.create_index("ix_routes__vehicle_id", "routes", ["vehicle_id"])
    op.execute(
        sa.text(
            """
            WITH candidates AS (
                SELECT route_id, vehicle_id
                FROM student_assignments
                WHERE status = 'active' AND route_id IS NOT NULL AND vehicle_id IS NOT NULL
                UNION
                SELECT route_id, vehicle_id
                FROM route_timetable_entries
                WHERE is_active = TRUE AND route_id IS NOT NULL AND vehicle_id IS NOT NULL
            ), unique_routes AS (
                SELECT route_id, MIN(vehicle_id) AS vehicle_id
                FROM candidates
                GROUP BY route_id
                HAVING COUNT(DISTINCT vehicle_id) = 1
            )
            UPDATE routes AS r
            SET vehicle_id = u.vehicle_id
            FROM unique_routes AS u
            WHERE r.id = u.route_id
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_routes__vehicle_id", table_name="routes")
    op.drop_column("routes", "vehicle_id")
