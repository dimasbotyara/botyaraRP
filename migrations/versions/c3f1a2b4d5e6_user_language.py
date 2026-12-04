"""user interface language

Revision ID: c3f1a2b4d5e6
Revises: 7f5a1f8d219d
Create Date: 2026-12-04 10:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'c3f1a2b4d5e6'
down_revision = '7f5a1f8d219d'
branch_labels = None
depends_on = None


def upgrade():
    # NULL = язык не выбран явно: сработает автоопределение по браузеру.
    # Явный выбор сохраняется в users.language и в cookie.
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('language', sa.String(length=5), nullable=True))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('language')
