"""LINE staff link, preferences, delivery log"""
from alembic import op
import sqlalchemy as sa

revision = "line04_features"
down_revision = "line03_message_ticket"  # ตรวจกับ `alembic heads`
branch_labels = depends_on = None


def upgrade():
    user = lambda: sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    op.create_table("user_line_link", user(), sa.Column("line_user_id", sa.String(255), nullable=False, unique=True))
    op.create_table("line_link_code", user(), sa.Column("code", sa.String(6), nullable=False, unique=True),
                    sa.Column("expires_at", sa.DateTime, nullable=False))
    op.create_table("notification_preference", user(), sa.Column("disabled_events", sa.JSON, nullable=False))
    op.create_table("line_delivery", sa.Column("notification_id", sa.Integer,
                    sa.ForeignKey("routing_notification.id", ondelete="CASCADE"), primary_key=True, autoincrement=False))


def downgrade():
    for name in ("line_delivery", "notification_preference", "line_link_code", "user_line_link"):
        op.drop_table(name)
