"""let an Org Admin reset passwords inside their own organization (ADR-0066)

Revision ID: a8b9c0d1e2f3
Revises: f7a8b9c0d1e2
"""

from alembic import op

revision = "a8b9c0d1e2f3"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None

_PERMISSION = "iam.users.reset_password"


def upgrade() -> None:
    op.execute(
        "INSERT INTO role_permissions (role, permission) "
        f"VALUES ('org_admin', '{_PERMISSION}')"
    )


def downgrade() -> None:
    op.execute(
        f"DELETE FROM role_permissions WHERE role = 'org_admin' AND permission = '{_PERMISSION}'"
    )
