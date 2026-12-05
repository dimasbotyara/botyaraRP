"""message token usage from the model

Фактическое использование токенов (план, этап 5): prompt/completion_tokens,
сообщённые моделью в usage потока, сохраняются на ответе. NULL — значения нет.

Revision ID: f2a4c6e8b1d3
Revises: c2d8e4f6a1b3
Create Date: 2026-12-05 14:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'f2a4c6e8b1d3'
down_revision = 'c2d8e4f6a1b3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.add_column(sa.Column('prompt_tokens', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('completion_tokens', sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.drop_column('completion_tokens')
        batch_op.drop_column('prompt_tokens')
