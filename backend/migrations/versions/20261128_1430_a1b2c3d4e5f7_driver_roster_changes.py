"""transport_ops: driver_roster_changes queue & org_admin approval RBAC grants

Revision ID: a1b2c3d4e5f7
Revises: f6a7b8c9d0e1
Create Date: 2026-11-28 14:30:00.000000

Tracks student enrollments, transfers, and removals initiated by drivers on their assigned
buses so Organization Admins can review pending items, approve or reject/undo them, and
assign monthly transportation fees separately via school_erp.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects.postgresql import insert as pg_insert

revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ROLE_VALUES = (
    "founder",
    "regional_manager",
    "support_staff",
    "finance_staff",
    "org_admin",
    "driver",
    "parent",
)

_GRANTS: tuple[tuple[str, str], ...] = (
    ("org_admin", "transport_ops.driver_roster_changes.list"),
    ("org_admin", "transport_ops.driver_roster_changes.approve"),
    ("org_admin", "transport_ops.driver_roster_changes.reject"),
)

_role_permissions_table = sa.table(
    "role_permissions",
    sa.column("role", sa.Enum(*_ROLE_VALUES, name="role_permission_role")),
    sa.column("permission", sa.VARCHAR()),
)


def upgrade() -> None:
    op.create_table(
        "driver_roster_changes",
        sa.Column("id", sa.CHAR(length=26), nullable=False),
        sa.Column("organization_id", sa.CHAR(length=26), nullable=False),
        sa.Column("driver_id", sa.CHAR(length=26), nullable=False),
        sa.Column("vehicle_id", sa.CHAR(length=26), nullable=False),
        sa.Column("previous_vehicle_id", sa.CHAR(length=26), nullable=True),
        sa.Column("action_type", sa.VARCHAR(length=40), nullable=False),
        sa.Column(
            "approval_status",
            sa.VARCHAR(length=24),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("student_id", sa.CHAR(length=26), nullable=False),
        sa.Column("parent_id", sa.CHAR(length=26), nullable=True),
        sa.Column("student_assignment_id", sa.CHAR(length=26), nullable=True),
        sa.Column("previous_assignment_id", sa.CHAR(length=26), nullable=True),
        sa.Column("route_id", sa.CHAR(length=26), nullable=True),
        sa.Column("pickup_stop_id", sa.CHAR(length=26), nullable=True),
        sa.Column("dropoff_stop_id", sa.CHAR(length=26), nullable=True),
        sa.Column(
            "created_new_student",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "created_new_parent",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("note", sa.VARCHAR(length=500), nullable=True),
        sa.Column("reviewed_by_user_id", sa.CHAR(length=26), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=False), nullable=True),
        sa.Column("review_note", sa.VARCHAR(length=500), nullable=True),
        sa.Column("created_by", sa.CHAR(length=26), nullable=True),
        sa.Column("updated_by", sa.CHAR(length=26), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("deleted_at", sa.DateTime(timezone=False), nullable=True),
        sa.ForeignKeyConstraint(
            ["driver_id"], ["drivers.id"], name=op.f("fk_driver_roster_changes__drivers")
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["students.id"], name=op.f("fk_driver_roster_changes__students")
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["parents.id"], name=op.f("fk_driver_roster_changes__parents")
        ),
        sa.ForeignKeyConstraint(
            ["student_assignment_id"],
            ["student_assignments.id"],
            name=op.f("fk_driver_roster_changes__student_assignments"),
        ),
        sa.ForeignKeyConstraint(
            ["previous_assignment_id"],
            ["student_assignments.id"],
            name=op.f("fk_driver_roster_changes__prev_assignments"),
        ),
        sa.ForeignKeyConstraint(
            ["route_id"], ["routes.id"], name=op.f("fk_driver_roster_changes__routes")
        ),
        sa.ForeignKeyConstraint(
            ["pickup_stop_id"],
            ["stops.id"],
            name=op.f("fk_driver_roster_changes__pickup_stops"),
        ),
        sa.ForeignKeyConstraint(
            ["dropoff_stop_id"],
            ["stops.id"],
            name=op.f("fk_driver_roster_changes__dropoff_stops"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_driver_roster_changes")),
    )
    op.create_index(
        "ix_driver_roster_changes__org_status",
        "driver_roster_changes",
        ["organization_id", "approval_status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_driver_roster_changes__organization_id"),
        "driver_roster_changes",
        ["organization_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_driver_roster_changes__driver_id"),
        "driver_roster_changes",
        ["driver_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_driver_roster_changes__vehicle_id"),
        "driver_roster_changes",
        ["vehicle_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_driver_roster_changes__student_id"),
        "driver_roster_changes",
        ["student_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_driver_roster_changes__parent_id"),
        "driver_roster_changes",
        ["parent_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_driver_roster_changes__approval_status"),
        "driver_roster_changes",
        ["approval_status"],
        unique=False,
    )

    if context.is_offline_mode():
        for role, permission in _GRANTS:
            op.execute(
                pg_insert(_role_permissions_table)
                .values(role=role, permission=permission)
                .on_conflict_do_nothing(index_elements=["role", "permission"])
            )
    else:
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        if "role_permissions" in inspector.get_table_names():
            for role, permission in _GRANTS:
                op.execute(
                    pg_insert(_role_permissions_table)
                    .values(role=role, permission=permission)
                    .on_conflict_do_nothing(index_elements=["role", "permission"])
                )


def downgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        if "role_permissions" in inspector.get_table_names():
            for role, permission in _GRANTS:
                op.execute(
                    _role_permissions_table.delete().where(
                        sa.and_(
                            _role_permissions_table.c.role == role,
                            _role_permissions_table.c.permission == permission,
                        )
                    )
                )
    else:
        for role, permission in _GRANTS:
            op.execute(
                _role_permissions_table.delete().where(
                    sa.and_(
                        _role_permissions_table.c.role == role,
                        _role_permissions_table.c.permission == permission,
                    )
                )
            )

    op.drop_index(op.f("ix_driver_roster_changes__approval_status"), table_name="driver_roster_changes")
    op.drop_index(op.f("ix_driver_roster_changes__parent_id"), table_name="driver_roster_changes")
    op.drop_index(op.f("ix_driver_roster_changes__student_id"), table_name="driver_roster_changes")
    op.drop_index(op.f("ix_driver_roster_changes__vehicle_id"), table_name="driver_roster_changes")
    op.drop_index(op.f("ix_driver_roster_changes__driver_id"), table_name="driver_roster_changes")
    op.drop_index(op.f("ix_driver_roster_changes__organization_id"), table_name="driver_roster_changes")
    op.drop_index("ix_driver_roster_changes__org_status", table_name="driver_roster_changes")
    op.drop_table("driver_roster_changes")
