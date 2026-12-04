"""cleanup legacy AI Roleplay site name

Revision ID: d8e2f4a1b9c0
Revises: c3f1a2b4d5e6
Create Date: 2026-12-04 12:00:00.000000

"""
from alembic import op

# revision identifiers, used by Alembic.
revision = 'd8e2f4a1b9c0'
down_revision = 'c3f1a2b4d5e6'
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "UPDATE site_settings SET site_name = 'botyaraRP' "
        "WHERE LOWER(TRIM(COALESCE(site_name, ''))) = 'ai roleplay'"
    )


def downgrade():
    pass
