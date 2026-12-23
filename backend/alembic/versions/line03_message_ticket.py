"""Link LINE channel messages to created tickets (P2-LINE-05)."""
import sqlalchemy as sa
from alembic import op

revision = "line03_message_ticket"
down_revision = "line02_group_binding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("channel_message", sa.Column("ticket_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_channel_message_ticket_id", "channel_message", "ticket",
        ["ticket_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_channel_message_ticket_id", "channel_message", ["ticket_id"])


def downgrade() -> None:
    op.drop_index("ix_channel_message_ticket_id", table_name="channel_message")
    op.drop_constraint("fk_channel_message_ticket_id", "channel_message", type_="foreignkey")
    op.drop_column("channel_message", "ticket_id")
