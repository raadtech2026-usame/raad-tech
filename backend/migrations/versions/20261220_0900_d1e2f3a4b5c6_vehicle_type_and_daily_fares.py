"""vehicle type + service mode, and the daily-fare bus (ADR-0070)

Purely additive: every existing vehicle becomes a `school_bus` that carries students monthly,
which is exactly what it already was. Nothing is backfilled into the new table, so no daily fare
is expected from any bus until an Org Admin sets one.

Revision ID: d1e2f3a4b5c6
Revises: c0d1e2f3a4b5
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d1e2f3a4b5c6"
down_revision = "c0d1e2f3a4b5"
branch_labels = None
depends_on = None

_ROLE_VALUES = (
    "founder", "regional_manager", "support_staff", "finance_staff",
    "org_admin", "driver", "parent",
)
_LIST = "school_erp.vehicle_daily_fares.list"
_MANAGE = "school_erp.vehicle_daily_fares.manage"
_GRANTS = tuple(
    (role, _LIST)
    for role in ("org_admin", "founder", "regional_manager", "support_staff", "finance_staff")
) + (("org_admin", _MANAGE),)

_role_permissions = sa.table(
    "role_permissions",
    sa.column("role", sa.Enum(*_ROLE_VALUES, name="role_permission_role")),
    sa.column("permission", sa.VARCHAR()),
)

_TYPE = postgresql.ENUM("school_bus", "minibus", "van", "car", name="vehicle_type", create_type=False)
_MODE = postgresql.ENUM(
    "monthly_students", "daily_fare", name="vehicle_service_mode", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    # `add_column` on an existing table creates no type by itself, so create them explicitly.
    _TYPE.create(bind, checkfirst=True)
    _MODE.create(bind, checkfirst=True)
    op.add_column(
        "vehicles", sa.Column("vehicle_type", _TYPE, nullable=False, server_default="school_bus")
    )
    op.add_column(
        "vehicles",
        sa.Column("service_mode", _MODE, nullable=False, server_default="monthly_students"),
    )
    op.create_table(
        "erp_vehicle_daily_fares",
        sa.Column("id", sa.CHAR(26), primary_key=True),
        sa.Column("organization_id", sa.CHAR(26), nullable=False),
        sa.Column("vehicle_id", sa.CHAR(26), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False),
        sa.Column("rates_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("off_days_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("ended_on", sa.DATE(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.CHAR(26), nullable=True),
        sa.Column("updated_by", sa.CHAR(26), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_index(
        "ux_erp_vehicle_daily_fares__org_vehicle",
        "erp_vehicle_daily_fares",
        ["organization_id", "vehicle_id"],
        unique=True,
    )
    op.bulk_insert(
        _role_permissions,
        [{"role": role, "permission": permission} for role, permission in _GRANTS],
    )


def downgrade() -> None:
    for role, permission in _GRANTS:
        op.execute(
            _role_permissions.delete().where(
                _role_permissions.c.role == role,
                _role_permissions.c.permission == permission,
            )
        )
    op.drop_index("ux_erp_vehicle_daily_fares__org_vehicle", table_name="erp_vehicle_daily_fares")
    op.drop_table("erp_vehicle_daily_fares")
    op.drop_column("vehicles", "service_mode")
    op.drop_column("vehicles", "vehicle_type")
    _MODE.drop(op.get_bind(), checkfirst=True)
    _TYPE.drop(op.get_bind(), checkfirst=True)
