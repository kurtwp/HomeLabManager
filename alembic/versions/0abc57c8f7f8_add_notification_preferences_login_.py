"""add notification_preferences login_attempts firmware_history

Revision ID: 0abc57c8f7f8
Revises: f90e1feb7429
Create Date: 2026-07-26 15:01:53.862004

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0abc57c8f7f8'
down_revision: Union[str, Sequence[str], None] = 'f90e1feb7429'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema.

    The app creates these tables itself when it starts, so each one is only
    created if it is not already there.
    """
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if 'firmware_history' not in existing:
        op.create_table('firmware_history',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('device_mac', sa.String(length=17), nullable=False),
        sa.Column('device_name', sa.String(length=255), nullable=False),
        sa.Column('old_version', sa.String(length=100), nullable=True),
        sa.Column('new_version', sa.String(length=100), nullable=True),
        sa.Column('detected_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('firmware_history', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_firmware_history_device_mac'), ['device_mac'], unique=False)
    if 'login_attempts' not in existing:
        op.create_table('login_attempts',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('username', sa.String(length=100), nullable=False),
        sa.Column('success', sa.Boolean(), nullable=False),
        sa.Column('ip_address', sa.String(length=45), nullable=True),
        sa.Column('timestamp', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
    if 'notification_preferences' not in existing:
        op.create_table('notification_preferences',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('event_type', sa.String(length=50), nullable=False),
        sa.Column('channel', sa.String(length=50), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('event_type', 'channel', name='uq_event_channel')
        )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('notification_preferences')
    op.drop_table('login_attempts')
    with op.batch_alter_table('firmware_history', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_firmware_history_device_mac'))

    op.drop_table('firmware_history')
