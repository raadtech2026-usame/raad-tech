"""payment notices: mobile-money confirmation messages matched to parents (ADR-0068)

Revision ID: c0d1e2f3a4b5
Revises: b9c0d1e2f3a4
"""

import sqlalchemy as sa
from alembic import op

revision = "c0d1e2f3a4b5"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None

_ROLE_VALUES = (
    "founder", "regional_manager", "support_staff", "finance_staff",
    "org_admin", "driver", "parent",
)
_LIST = "school_erp.payment_notices.list"
_MANAGE = "school_erp.payment_notices.manage"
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
        "erp_payment_notices",
        sa.Column("id", sa.CHAR(26), primary_key=True),
        sa.Column("organization_id", sa.CHAR(26), nullable=False),
        sa.Column("source", sa.VARCHAR(16), nullable=False),
        sa.Column("raw_text", sa.VARCHAR(1000), nullable=False),
        sa.Column("dedupe_key", sa.VARCHAR(64), nullable=False),
        sa.Column("amount", sa.DECIMAL(12, 2), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=True),
        sa.Column("sender_phone", sa.VARCHAR(20), nullable=True),
        sa.Column("reference", sa.VARCHAR(40), nullable=True),
        sa.Column("status", sa.VARCHAR(16), nullable=False),
        sa.Column("reason", sa.VARCHAR(255), nullable=True),
        sa.Column("parent_id", sa.CHAR(26), nullable=True),
        sa.Column("payment_ids_json", sa.VARCHAR(600), nullable=False, server_default="[]"),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", sa.CHAR(26), nullable=True),
        sa.Column("updated_by", sa.CHAR(26), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_index("ix_erp_payment_notices__organization_id", "erp_payment_notices", ["organization_id"])
    op.create_index(
        "ux_erp_payment_notices__org_dedupe", "erp_payment_notices",
        ["organization_id", "dedupe_key"], unique=True,
    )
    op.create_index(
        "ix_erp_payment_notices__org_status", "erp_payment_notices", ["organization_id", "status"]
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
    op.drop_index("ix_erp_payment_notices__org_status", table_name="erp_payment_notices")
    op.drop_index("ux_erp_payment_notices__org_dedupe", table_name="erp_payment_notices")
    op.drop_index("ix_erp_payment_notices__organization_id", table_name="erp_payment_notices")
    op.drop_table("erp_payment_notices")
