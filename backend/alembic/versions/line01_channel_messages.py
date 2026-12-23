"""LINE OA raw message intake and idempotency (P2-LINE-01)."""
import sqlalchemy as sa
from alembic import op

revision = "line01_channel_messages"
down_revision = "por_portal02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "channel_message",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("channel", sa.String(32), nullable=False, server_default="line_oa"),
        sa.Column("event_id", sa.String(255), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("sender_id", sa.String(255)),
        sa.Column("group_id", sa.String(255)),
        sa.Column("reply_token", sa.String(255)),
        sa.Column("body", sa.Text()),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="received"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("event_id", name="uq_channel_message_event_id"),
    )
    op.create_index("ix_channel_message_status", "channel_message", ["status"])
    op.create_index("ix_channel_message_sender_id", "channel_message", ["sender_id"])
    op.create_index("ix_channel_message_group_id", "channel_message", ["group_id"])


def downgrade() -> None:
    op.drop_table("channel_message")
