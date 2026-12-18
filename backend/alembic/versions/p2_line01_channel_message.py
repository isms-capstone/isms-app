"""Durable channel message inbox/outbox for LINE integration."""
from alembic import op
import sqlalchemy as sa

revision = "p2_line01_channel_message"
down_revision = "por04_email_portal"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "channel_message",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("channel", sa.String(32), nullable=False, server_default="line"),
        sa.Column("event_id", sa.String(128), nullable=False),
        sa.Column("message_id", sa.String(128)),
        sa.Column("source_id", sa.String(128)),
        sa.Column("source_type", sa.String(16)),
        sa.Column("direction", sa.String(8), nullable=False, server_default="in"),
        sa.Column("message_type", sa.String(24), nullable=False, server_default="text"),
        sa.Column("body", sa.Text()),
        sa.Column("metadata_json", sa.JSON()),
        sa.Column("ticket_id", sa.Integer()),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime()),
        sa.Column("last_error", sa.String(500)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("processed_at", sa.DateTime()),
        sa.UniqueConstraint("channel", "event_id", name="uq_channel_message_event"),
    )
    op.create_index("ix_channel_message_queue", "channel_message", ["channel", "direction", "status", "next_attempt_at"])
    for name, cols in [("ix_channel_message_message_id", ["message_id"]), ("ix_channel_message_source_id", ["source_id"]), ("ix_channel_message_ticket_id", ["ticket_id"]), ("ix_channel_message_status", ["status"]), ("ix_channel_message_next_attempt_at", ["next_attempt_at"])]:
        op.create_index(name, "channel_message", cols)


def downgrade():
    op.drop_table("channel_message")
