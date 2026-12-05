"""sampling settings for chat completion

temperature/top_p вынесены из константы в настройки сайта.

Revision ID: c2d8e4f6a1b3
Revises: b1f7c3d9e2a4
Create Date: 2026-12-05 10:30:00.000000

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'c2d8e4f6a1b3'
down_revision = 'b1f7c3d9e2a4'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('site_settings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('temperature', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('top_p', sa.Float(), nullable=True))
    # Существующие базы получают текущее «заводское» значение, чтобы
    # поведение генерации не изменилось.
    op.execute('UPDATE site_settings SET temperature = 0.8')


def downgrade():
    with op.batch_alter_table('site_settings', schema=None) as batch_op:
        batch_op.drop_column('top_p')
        batch_op.drop_column('temperature')
