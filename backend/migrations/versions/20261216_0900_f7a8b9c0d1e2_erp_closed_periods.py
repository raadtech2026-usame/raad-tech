"""closed months for school finance (ADR-0065)

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
"""

import sqlalchemy as sa
from alembic import op

revision = "f7a8b9c0d1e2"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None

_ROLE_VALUES = (
    "founder", "regional_manager", "support_staff", "finance_staff",
    "org_admin", "driver", "parent",
)
_LIST = "school_erp.closed_periods.list"
_MANAGE = "school_erp.closed_periods.manage"
_GRANTS = tuple(
    (role, _LIST)
    for role in ("org_admin", "founder", "regional_manager", "support_staff", "finance_staff")
) + (("org_admin", _MANAGE),)

_role_permissions = sa.table(
    "role_permissions",
    sa.column("role", sa.Enum(*_ROLE_VALUES, name="role_permission_role")),
    sa.column("permission", sa.VARCHAR()),
)


def upgrade() -> None:
    op.create_table(
        "erp_closed_periods",
        sa.Column("id", sa.CHAR(26), primary_key=True),
        sa.Column("organization_id", sa.CHAR(26), nullable=False),
        sa.Column("period", sa.CHAR(7), nullable=False),
        sa.Column("closed_at", sa.DateTime(), nullable=False),
        sa.Column("reopened_at", sa.DateTime(), nullable=True),
        sa.Column("reopened_reason", sa.VARCHAR(255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.CHAR(26), nullable=True),
        sa.Column("updated_by", sa.CHAR(26), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_index(
        "ux_erp_closed_periods__org_period",
        "erp_closed_periods",
        ["organization_id", "period"],
        unique=True,
        postgresql_where=sa.text("reopened_at IS NULL"),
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
    op.drop_index("ux_erp_closed_periods__org_period", table_name="erp_closed_periods")
    op.drop_table("erp_closed_periods")
