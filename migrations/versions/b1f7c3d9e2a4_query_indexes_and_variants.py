"""query indexes and message response variants

Индексы под реальные запросы (SQLite их не создаёт сам для FK/сортировок)
и колонка ``messages.variant_of`` для свайпов вариантов ответа.

Revision ID: b1f7c3d9e2a4
Revises: e4a9b7c1d2f3
Create Date: 2026-12-05 10:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'b1f7c3d9e2a4'
down_revision = 'e4a9b7c1d2f3'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.add_column(sa.Column('variant_of', sa.Integer(), nullable=True))
        batch_op.create_index('ix_messages_variant_of', ['variant_of'], unique=False)
        batch_op.create_index('ix_messages_chat_created', ['chat_id', 'created_at'], unique=False)
        # FK самодобавляется отдельно: в batch-режиме SQLite пересоздаёт
        # таблицу, поэтому ограничение создаётся вместе с колонкой.
        batch_op.create_foreign_key(
            'fk_messages_variant_of_messages', 'messages', ['variant_of'], ['id'])

    with op.batch_alter_table('chats', schema=None) as batch_op:
        batch_op.create_index(
            'ix_chats_user_character_updated', ['user_id', 'character_id', 'updated_at'], unique=False)

    with op.batch_alter_table('characters', schema=None) as batch_op:
        batch_op.create_index(
            'ix_characters_creator_private_created', ['creator_id', 'is_private', 'created_at'], unique=False)

    with op.batch_alter_table('bans', schema=None) as batch_op:
        batch_op.create_index('ix_bans_user_id', ['user_id'], unique=False)
        batch_op.create_index('ix_bans_banned_ip', ['banned_ip'], unique=False)

    with op.batch_alter_table('activity_logs', schema=None) as batch_op:
        batch_op.create_index('ix_activity_logs_created_at', ['created_at'], unique=False)
        batch_op.create_index('ix_activity_logs_category_level', ['category', 'level'], unique=False)


def downgrade():
    with op.batch_alter_table('activity_logs', schema=None) as batch_op:
        batch_op.drop_index('ix_activity_logs_category_level')
        batch_op.drop_index('ix_activity_logs_created_at')

    with op.batch_alter_table('bans', schema=None) as batch_op:
        batch_op.drop_index('ix_bans_banned_ip')
        batch_op.drop_index('ix_bans_user_id')

    with op.batch_alter_table('characters', schema=None) as batch_op:
        batch_op.drop_index('ix_characters_creator_private_created')

    with op.batch_alter_table('chats', schema=None) as batch_op:
        batch_op.drop_index('ix_chats_user_character_updated')

    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.drop_constraint('fk_messages_variant_of_messages', type_='foreignkey')
        batch_op.drop_index('ix_messages_chat_created')
        batch_op.drop_index('ix_messages_variant_of')
        batch_op.drop_column('variant_of')
