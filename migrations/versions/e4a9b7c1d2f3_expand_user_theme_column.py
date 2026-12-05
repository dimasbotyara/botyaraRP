"""expand user theme column for multi-theme support

Revision ID: e4a9b7c1d2f3
Revises: d8e2f4a1b9c0
Create Date: 2026-12-04 23:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'e4a9b7c1d2f3'
down_revision = 'd8e2f4a1b9c0'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column(
            'theme',
            existing_type=sa.String(length=10),
            type_=sa.String(length=40),
            existing_nullable=True,
        )


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column(
            'theme',
            existing_type=sa.String(length=40),
            type_=sa.String(length=10),
            existing_nullable=True,
        )
