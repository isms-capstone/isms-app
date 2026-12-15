"""Bind one emailed sign-in link to verified Product memberships."""
import sqlalchemy as sa
from alembic import op

revision = "por04_email_portal"
down_revision = "por03_product_directory"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("portal_magic_link", sa.Column("directory_contexts", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("portal_magic_link", "directory_contexts")
