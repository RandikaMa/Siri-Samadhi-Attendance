"""offline sync metadata, conflict log and admission number leases

Revision ID: c3d4e5f6a7b8
Revises: a2b3c4d5e6f7
Create Date: 2026-12-19 00:00:00.000000

Adds globally unique sync identifiers and per-record versions to existing
tables, plus the outbox/change-log/conflict/site tables used by the
offline-first synchronization layer. Existing rows are backfilled with UUIDs
and version 0; run ``python manage.py seed-outbox`` once on an existing office
database to queue its current records for the first push.
"""

from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa


revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "a2b3c4d5e6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MYSQL_ARGS = {
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}


def _backfill_sync_ids(table_name: str) -> None:
    connection = op.get_bind()
    rows = connection.execute(
        sa.text(f"SELECT id FROM {table_name} WHERE sync_id IS NULL")
    ).fetchall()
    for (row_id,) in rows:
        connection.execute(
            sa.text(f"UPDATE {table_name} SET sync_id = :sync_id WHERE id = :id"),
            {"sync_id": str(uuid.uuid4()), "id": row_id},
        )


def upgrade() -> None:
    for table in ("users", "students"):
        op.add_column(
            table,
            sa.Column("sync_id", sa.String(length=36), nullable=True),
        )
        op.add_column(
            table,
            sa.Column(
                "version",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
        )
        _backfill_sync_ids(table)
        op.alter_column(
            table,
            "sync_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )
        op.create_index(
            op.f(f"ix_{table}_sync_id"), table, ["sync_id"], unique=True
        )

    op.create_table(
        "sync_changes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("op_id", sa.String(length=36), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_sync_id", sa.String(length=36), nullable=False),
        sa.Column("operation", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("changed_fields", sa.JSON(), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "status", sa.String(length=20), nullable=False, server_default="pending"
        ),
        sa.Column("batch_id", sa.String(length=36), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("id"),
        **MYSQL_ARGS,
    )
    op.create_index(op.f("ix_sync_changes_op_id"), "sync_changes", ["op_id"], unique=True)
    op.create_index(op.f("ix_sync_changes_entity_type"), "sync_changes", ["entity_type"])
    op.create_index(op.f("ix_sync_changes_entity_sync_id"), "sync_changes", ["entity_sync_id"])
    op.create_index(op.f("ix_sync_changes_status"), "sync_changes", ["status"])
    op.create_index(op.f("ix_sync_changes_batch_id"), "sync_changes", ["batch_id"])
    op.create_index(
        "ix_sync_changes_entity_status",
        "sync_changes",
        ["entity_type", "entity_sync_id", "status"],
    )

    op.create_table(
        "sync_state",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("key"),
        **MYSQL_ARGS,
    )

    op.create_table(
        "sync_conflicts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_sync_id", sa.String(length=36), nullable=False),
        sa.Column("local_operation", sa.String(length=16), nullable=False),
        sa.Column("local_change_id", sa.Integer(), nullable=True),
        sa.Column("local_payload", sa.JSON(), nullable=False),
        sa.Column("local_changed_fields", sa.JSON(), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "remote_operation", sa.String(length=16), nullable=False, server_default="update"
        ),
        sa.Column("remote_payload", sa.JSON(), nullable=False),
        sa.Column("remote_changed_fields", sa.JSON(), nullable=False),
        sa.Column("remote_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("remote_change_seq", sa.Integer(), nullable=True),
        sa.Column(
            "status", sa.String(length=20), nullable=False, server_default="open"
        ),
        sa.Column("resolution", sa.String(length=20), nullable=True),
        sa.Column("resolved_payload", sa.JSON(), nullable=True),
        sa.Column("resolved_by", sa.String(length=256), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        **MYSQL_ARGS,
    )
    op.create_index(
        op.f("ix_sync_conflicts_entity_sync_id"),
        "sync_conflicts",
        ["entity_sync_id"],
    )
    op.create_index(op.f("ix_sync_conflicts_status"), "sync_conflicts", ["status"])
    op.create_index(
        "ix_sync_conflicts_entity_status",
        "sync_conflicts",
        ["entity_type", "entity_sync_id", "status"],
    )

    op.create_table(
        "sync_sites",
        sa.Column("site_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
        sa.Column("last_push_at", sa.DateTime(), nullable=True),
        sa.Column("last_pull_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("site_id"),
        **MYSQL_ARGS,
    )

    op.create_table(
        "sync_processed_ops",
        sa.Column("op_id", sa.String(length=36), nullable=False),
        sa.Column("site_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column(
            "processed_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("op_id"),
        **MYSQL_ARGS,
    )
    op.create_index(
        op.f("ix_sync_processed_ops_site_id"), "sync_processed_ops", ["site_id"]
    )

    op.create_table(
        "sync_change_log",
        sa.Column("seq", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_sync_id", sa.String(length=36), nullable=False),
        sa.Column("operation", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("changed_fields", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("origin_site_id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("seq"),
        **MYSQL_ARGS,
    )
    op.create_index(
        op.f("ix_sync_change_log_entity_type"), "sync_change_log", ["entity_type"]
    )
    op.create_index(
        op.f("ix_sync_change_log_entity_sync_id"),
        "sync_change_log",
        ["entity_sync_id"],
    )
    op.create_index(
        op.f("ix_sync_change_log_origin_site_id"),
        "sync_change_log",
        ["origin_site_id"],
    )
    op.create_index(
        "ix_sync_log_entity_version",
        "sync_change_log",
        ["entity_type", "entity_sync_id", "version"],
    )

    op.create_table(
        "admission_leases",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("site_id", sa.String(length=64), nullable=False),
        sa.Column("block_start", sa.Integer(), nullable=False),
        sa.Column("block_end", sa.Integer(), nullable=False),
        sa.Column("next_suffix", sa.Integer(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.PrimaryKeyConstraint("year"),
        **MYSQL_ARGS,
    )


def downgrade() -> None:
    op.drop_table("admission_leases")
    op.drop_index("ix_sync_log_entity_version", table_name="sync_change_log")
    op.drop_index(op.f("ix_sync_change_log_origin_site_id"), table_name="sync_change_log")
    op.drop_index(op.f("ix_sync_change_log_entity_sync_id"), table_name="sync_change_log")
    op.drop_index(op.f("ix_sync_change_log_entity_type"), table_name="sync_change_log")
    op.drop_table("sync_change_log")
    op.drop_index(op.f("ix_sync_processed_ops_site_id"), table_name="sync_processed_ops")
    op.drop_table("sync_processed_ops")
    op.drop_table("sync_sites")
    op.drop_index("ix_sync_conflicts_entity_status", table_name="sync_conflicts")
    op.drop_index(op.f("ix_sync_conflicts_status"), table_name="sync_conflicts")
    op.drop_index(op.f("ix_sync_conflicts_entity_sync_id"), table_name="sync_conflicts")
    op.drop_table("sync_conflicts")
    op.drop_table("sync_state")
    op.drop_index("ix_sync_changes_entity_status", table_name="sync_changes")
    op.drop_index(op.f("ix_sync_changes_batch_id"), table_name="sync_changes")
    op.drop_index(op.f("ix_sync_changes_status"), table_name="sync_changes")
    op.drop_index(op.f("ix_sync_changes_entity_sync_id"), table_name="sync_changes")
    op.drop_index(op.f("ix_sync_changes_entity_type"), table_name="sync_changes")
    op.drop_index(op.f("ix_sync_changes_op_id"), table_name="sync_changes")
    op.drop_table("sync_changes")
    for table in ("students", "users"):
        op.drop_index(op.f(f"ix_{table}_sync_id"), table_name=table)
        op.drop_column(table, "version")
        op.drop_column(table, "sync_id")
