"""LINE Group to customer organization binding (P2-GRP-01)."""
import sqlalchemy as sa
from alembic import op

revision = "line02_group_binding"
down_revision = "line01_channel_messages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "line_group_binding",
        sa.Column("group_id", sa.String(255), primary_key=True),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organization.id", ondelete="CASCADE"), nullable=False),
        sa.Column("display_name", sa.String(255)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_line_group_binding_organization_id", "line_group_binding", ["organization_id"])
    op.create_index("ix_line_group_binding_is_active", "line_group_binding", ["is_active"])


def downgrade() -> None:
    op.drop_table("line_group_binding")
