"""Product directory context for one-time links and shared request throttling."""
import sqlalchemy as sa
from alembic import op

revision = "por03_product_directory"
down_revision = "adm06_ticket_team"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("portal_magic_link", sa.Column("directory_key", sa.String(50)))
    op.add_column("portal_magic_link", sa.Column("directory_login", sa.String(255)))
    op.add_column("portal_magic_link", sa.Column("directory_subject", sa.String(255)))
    op.create_table("portal_login_throttle",
                    sa.Column("bucket_key", sa.String(64), primary_key=True),
                    sa.Column("window", sa.Integer, primary_key=True),
                    sa.Column("attempts", sa.Integer, nullable=False))


def downgrade():
    op.drop_table("portal_login_throttle")
    for column in ("directory_subject", "directory_login", "directory_key"):
        op.drop_column("portal_magic_link", column)
