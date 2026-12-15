"""convert users table to utf8mb4

Revision ID: 1c4b5a6d7e8f
Revises: 9837f956b798
Create Date: 2026-11-06 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '1c4b5a6d7e8f'
down_revision: Union[str, Sequence[str], None] = '9837f956b798'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Convert the legacy latin1 users table to utf8mb4."""
    op.execute(
        "ALTER TABLE users CONVERT TO CHARACTER SET utf8mb4 "
        "COLLATE utf8mb4_unicode_ci"
    )


def downgrade() -> None:
    """Convert the users table back to latin1 (best effort)."""
    op.execute(
        "ALTER TABLE users CONVERT TO CHARACTER SET latin1 "
        "COLLATE latin1_swedish_ci"
    )
