"""initial schema

Revision ID: f90e1feb7429
Revises: 
Create Date: 2026-07-26 12:46:02.938995

"""
from typing import Sequence, Union



# revision identifiers, used by Alembic.
revision: str = 'f90e1feb7429'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema.

    The app creates its tables itself when it starts (init_db), so there is
    nothing to change here. The column settings this revision used to alter
    already match the models on any database the app made.
    """


def downgrade() -> None:
    """Downgrade schema."""
