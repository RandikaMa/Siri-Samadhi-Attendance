"""add role to users

Revision ID: 9837f956b798
Revises: 7bc88d131946
Create Date: 2026-11-06 13:52:28.477554

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '9837f956b798'
down_revision: Union[str, Sequence[str], None] = '7bc88d131946'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('users', sa.Column('role', sa.String(length=20), server_default='admin', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('users', 'role')
