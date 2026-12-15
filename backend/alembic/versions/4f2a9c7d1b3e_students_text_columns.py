"""align students text columns with the model

Revision ID: 4f2a9c7d1b3e
Revises: 1c4b5a6d7e8f
Create Date: 2026-12-11 00:00:00.000000

MariaDB upgraded these columns to MEDIUMTEXT when the table was converted to
utf8mb4. The SQLAlchemy model declares Text, so this revision brings the
database back in line and keeps ``alembic check`` clean.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = "4f2a9c7d1b3e"
down_revision: Union[str, Sequence[str], None] = "1c4b5a6d7e8f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Convert MEDIUMTEXT columns back to TEXT."""
    op.alter_column(
        "students",
        "address",
        existing_type=mysql.MEDIUMTEXT(),
        type_=sa.Text(),
        existing_nullable=True,
    )
    op.alter_column(
        "students",
        "additional_information",
        existing_type=mysql.MEDIUMTEXT(),
        type_=sa.Text(),
        existing_nullable=True,
    )


def downgrade() -> None:
    """Restore the MariaDB-specific MEDIUMTEXT columns."""
    op.alter_column(
        "students",
        "address",
        existing_type=sa.Text(),
        type_=mysql.MEDIUMTEXT(),
        existing_nullable=True,
    )
    op.alter_column(
        "students",
        "additional_information",
        existing_type=sa.Text(),
        type_=mysql.MEDIUMTEXT(),
        existing_nullable=True,
    )
