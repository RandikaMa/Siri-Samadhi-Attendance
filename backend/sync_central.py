"""Central (online hub) side of the synchronization protocol.

The central server is a normal instance of the backend (``APP_ROLE=central``)
that additionally exposes the ``/api/sync`` routes. Changes are versioned per
entity, appended to an ordered change log, and checked for conflicting edits
using the changed-field sets and base versions supplied by each office.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import (
    SyncChangeLog,
    SyncConflict,
    SyncProcessedOp,
    SyncSite,
    utcnow,
)
from sync_service import (
    ALL_OPERATIONS,
    ENTITY_FIELDS,
    ENTITY_MODELS,
    SyncApplyError,
    assign_parsed_fields,
    serialize_entity,
    to_json_payload,
    validate_change_fields,
)

logger = logging.getLogger("attendance.sync.central")


def hash_site_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_site_credentials(
    db: Session, site_id: str, token: str
) -> SyncSite | None:
    if not site_id or not token:
        return None
    site = db.get(SyncSite, site_id)
    if site is None or not site.is_active:
        return None
    expected = site.token_hash
    actual = hash_site_token(token)
    if not hmac.compare_digest(expected, actual):
        return None
    return site


def _now_iso(value) -> str | None:
    from sync_service import _iso  # shared timestamp formatting

    return _iso(value)


def _canonical(entity_type: str, entity: Any) -> dict[str, Any]:
    return serialize_entity(entity_type, entity)


def _processed(db: Session, op_id: str) -> SyncProcessedOp | None:
    return db.get(SyncProcessedOp, op_id)


def _store_processed(
    db: Session, op_id: str, site_id: str, result: dict[str, Any]
) -> None:
    processed = SyncProcessedOp(
        op_id=op_id,
        site_id=site_id,
        status=str(result.get("status", "error")),
        result=result,
    )
    db.add(processed)


def _error_result(op_id: str, code: str, message: str) -> dict[str, Any]:
    return {
        "op_id": op_id,
        "status": "error",
        "code": code,
        "message": message,
        "retryable": False,
    }


def _remote_changed_fields(
    db: Session, entity_type: str, entity_sync_id: str, base_version: int, version: int
) -> list[str]:
    rows = db.scalars(
        select(SyncChangeLog)
        .where(
            SyncChangeLog.entity_type == entity_type,
            SyncChangeLog.entity_sync_id == entity_sync_id,
            SyncChangeLog.version > base_version,
            SyncChangeLog.version <= version,
        )
        .order_by(SyncChangeLog.seq.asc())
    ).all()
    fields: list[str] = []
    for row in rows:
        for field in row.changed_fields or []:
            if field not in fields:
                fields.append(field)
    if not fields:
        fields = list(ENTITY_FIELDS[entity_type])
    return fields


def _resolve_open_conflicts(
    db: Session, entity_type: str, entity_sync_id: str
) -> None:
    conflicts = db.scalars(
        select(SyncConflict).where(
            SyncConflict.entity_type == entity_type,
            SyncConflict.entity_sync_id == entity_sync_id,
            SyncConflict.status == "open",
        )
    ).all()
    for conflict in conflicts:
        conflict.status = "resolved"
        conflict.resolution = "superseded"
        conflict.resolved_at = utcnow()


def _conflict_result(
    db: Session,
    *,
    site_id: str,
    op_id: str,
    entity_type: str,
    entity_sync_id: str,
    incoming_operation: str,
    incoming_payload: dict[str, Any],
    incoming_fields: list[str],
    base_version: int,
    entity: Any,
    remote_changed_fields: list[str],
) -> dict[str, Any]:
    remote_payload = _canonical(entity_type, entity)
    remote_operation = "delete" if getattr(entity, "deleted_at", None) is not None else "update"
    conflict = SyncConflict(
        entity_type=entity_type,
        entity_sync_id=entity_sync_id,
        local_operation=incoming_operation,
        local_change_id=None,
        local_payload=to_json_payload(entity_type, incoming_payload),
        local_changed_fields=incoming_fields,
        base_version=base_version,
        remote_operation=remote_operation,
        remote_payload=remote_payload,
        remote_changed_fields=remote_changed_fields,
        remote_version=int(entity.version),
        status="open",
    )
    db.add(conflict)
    db.flush()
    return {
        "op_id": op_id,
        "status": "conflict",
        "conflict_id": conflict.id,
        "remote_operation": remote_operation,
        "remote_payload": remote_payload,
        "remote_changed_fields": remote_changed_fields,
        "remote_version": int(entity.version),
        "message": "A conflicting change exists on the central server.",
    }


def _accept(
    db: Session,
    *,
    op_id: str,
    origin_site_id: str,
    entity_type: str,
    entity: Any,
    operation: str,
    changed_fields: list[str],
    log_change: bool,
) -> dict[str, Any]:
    canonical = _canonical(entity_type, entity)
    if log_change:
        db.add(
            SyncChangeLog(
                entity_type=entity_type,
                entity_sync_id=entity.sync_id,
                operation=operation,
                payload=canonical,
                changed_fields=changed_fields,
                version=int(entity.version),
                origin_site_id=origin_site_id,
            )
        )
    return {
        "op_id": op_id,
        "status": "accepted",
        "new_version": int(entity.version),
        "canonical_payload": canonical,
        "changed_fields": changed_fields,
        "applied_operation": operation,
    }


def process_push_op(db: Session, site_id: str, op: Any) -> dict[str, Any]:
    """Process one pushed operation idempotently and commit the result.

    The idempotency record, entity change and change-log entry are written in
    one transaction. Retrying the same ``op_id`` returns the stored result
    without applying the change twice.
    """
    if not isinstance(op, dict):
        return {
            "op_id": "",
            "status": "error",
            "code": "invalid_operation",
            "message": "Malformed operation.",
            "retryable": False,
        }

    op_id = op.get("op_id")
    if not isinstance(op_id, str) or not op_id or len(op_id) > 64:
        return {
            "op_id": "",
            "status": "error",
            "code": "invalid_operation",
            "message": "Missing operation id.",
            "retryable": False,
        }

    existing = _processed(db, op_id)
    if existing is not None:
        return dict(existing.result)

    entity_type = op.get("entity_type")
    entity_sync_id = op.get("entity_sync_id")
    operation = op.get("operation")
    base_version = op.get("base_version")

    try:
        if entity_type not in ENTITY_MODELS:
            raise SyncApplyError("Unknown entity type")
        if not isinstance(entity_sync_id, str) or not entity_sync_id or len(entity_sync_id) > 36:
            raise SyncApplyError("Invalid entity identifier")
        if operation not in ALL_OPERATIONS:
            raise SyncApplyError("Unknown operation")
        if not isinstance(base_version, int) or base_version < 0:
            raise SyncApplyError("Invalid base version")
        parsed, fields = validate_change_fields(
            entity_type, operation, op.get("payload"), op.get("changed_fields")
        )
    except SyncApplyError:
        result = _error_result(
            op_id,
            "invalid_operation",
            "The change was rejected because it is not valid.",
        )
        _store_processed(db, op_id, site_id, result)
        db.commit()
        return result

    model = ENTITY_MODELS[entity_type]
    try:
        entity = db.scalar(select(model).where(model.sync_id == entity_sync_id))

        if operation == "create":
            if entity is not None:
                # Same logical record already exists (retry with a new op id).
                result = _accept(
                    db,
                    op_id=op_id,
                    origin_site_id=site_id,
                    entity_type=entity_type,
                    entity=entity,
                    operation="update",
                    changed_fields=list(ENTITY_FIELDS[entity_type]),
                    log_change=False,
                )
            else:
                if entity_type == "student":
                    clash = db.scalar(
                        select(model).where(
                            model.admission_number == parsed["admission_number"],
                            model.sync_id != entity_sync_id,
                        )
                    )
                    if clash is not None:
                        result = _error_result(
                            op_id,
                            "duplicate_admission_number",
                            "The admission number is already used by another "
                            "record on the central server.",
                        )
                        _store_processed(db, op_id, site_id, result)
                        db.commit()
                        return result
                else:
                    clash = db.scalar(
                        select(model).where(
                            model.email == parsed["email"],
                            model.sync_id != entity_sync_id,
                        )
                    )
                    if clash is not None:
                        result = _error_result(
                            op_id,
                            "duplicate_email",
                            "The email address is already used by another "
                            "account on the central server.",
                        )
                        _store_processed(db, op_id, site_id, result)
                        db.commit()
                        return result

                entity = model(sync_id=entity_sync_id, version=1)
                assign_parsed_fields(entity_type, entity, parsed)
                if entity_type == "student":
                    if entity.created_at is None:
                        entity.created_at = utcnow()
                    if entity.updated_at is None:
                        entity.updated_at = utcnow()
                else:
                    entity.token_version = 0
                db.add(entity)
                db.flush()
                result = _accept(
                    db,
                    op_id=op_id,
                    origin_site_id=site_id,
                    entity_type=entity_type,
                    entity=entity,
                    operation="create",
                    changed_fields=fields or list(ENTITY_FIELDS[entity_type]),
                    log_change=True,
                )
            _store_processed(db, op_id, site_id, result)
            db.commit()
            return result

        # update / delete
        if entity is None:
            result = _error_result(
                op_id,
                "entity_missing",
                "The record does not exist on the central server.",
            )
            _store_processed(db, op_id, site_id, result)
            db.commit()
            return result

        current_version = int(entity.version or 0)
        if base_version > current_version:
            result = _error_result(
                op_id,
                "base_version_ahead",
                "The change refers to a newer version than the central server has.",
            )
            _store_processed(db, op_id, site_id, result)
            db.commit()
            return result

        if base_version == current_version:
            if operation == "delete":
                if getattr(entity, "deleted_at", None) is not None:
                    result = _accept(
                        db,
                        op_id=op_id,
                        origin_site_id=site_id,
                        entity_type=entity_type,
                        entity=entity,
                        operation="delete",
                        changed_fields=fields,
                        log_change=False,
                    )
                else:
                    deleted_at = parsed.get("deleted_at") or utcnow()
                    if entity_type == "student":
                        entity.deleted_at = deleted_at
                        entity.updated_at = parsed.get("updated_at") or utcnow()
                    else:
                        # Users are disabled rather than hard deleted.
                        entity.is_active = False
                    entity.version = current_version + 1
                    result = _accept(
                        db,
                        op_id=op_id,
                        origin_site_id=site_id,
                        entity_type=entity_type,
                        entity=entity,
                        operation="delete",
                        changed_fields=fields,
                        log_change=True,
                    )
                    _resolve_open_conflicts(db, entity_type, entity_sync_id)
            else:
                assign_parsed_fields(entity_type, entity, parsed, fields)
                entity.version = current_version + 1
                applied_operation = (
                    "delete"
                    if getattr(entity, "deleted_at", None) is not None
                    else "update"
                )
                result = _accept(
                    db,
                    op_id=op_id,
                    origin_site_id=site_id,
                    entity_type=entity_type,
                    entity=entity,
                    operation=applied_operation,
                    changed_fields=fields,
                    log_change=True,
                )
                _resolve_open_conflicts(db, entity_type, entity_sync_id)
            _store_processed(db, op_id, site_id, result)
            db.commit()
            return result

        # base_version < current_version: concurrent change at another site.
        remote_fields = _remote_changed_fields(
            db, entity_type, entity_sync_id, base_version, current_version
        )
        current_payload = _canonical(entity_type, entity)

        if operation == "delete":
            if getattr(entity, "deleted_at", None) is not None:
                result = _accept(
                    db,
                    op_id=op_id,
                    origin_site_id=site_id,
                    entity_type=entity_type,
                    entity=entity,
                    operation="delete",
                    changed_fields=fields,
                    log_change=False,
                )
            else:
                result = _conflict_result(
                    db,
                    site_id=site_id,
                    op_id=op_id,
                    entity_type=entity_type,
                    entity_sync_id=entity_sync_id,
                    incoming_operation="delete",
                    incoming_payload=parsed,
                    incoming_fields=fields,
                    base_version=base_version,
                    entity=entity,
                    remote_changed_fields=remote_fields,
                )
            _store_processed(db, op_id, site_id, result)
            db.commit()
            return result

        if entity_type == "student" and getattr(entity, "deleted_at", None) is not None:
            result = _conflict_result(
                db,
                site_id=site_id,
                op_id=op_id,
                entity_type=entity_type,
                entity_sync_id=entity_sync_id,
                incoming_operation="update",
                incoming_payload=parsed,
                incoming_fields=fields,
                base_version=base_version,
                entity=entity,
                remote_changed_fields=remote_fields,
            )
            _store_processed(db, op_id, site_id, result)
            db.commit()
            return result

        effective: list[str] = []
        conflicting: list[str] = []
        remote_set = set(remote_fields)
        for field in fields:
            if field not in parsed:
                continue
            incoming_value = parsed[field]
            current_value = current_payload.get(field)
            if field in remote_set:
                if incoming_value != current_value:
                    conflicting.append(field)
            elif incoming_value != current_value:
                effective.append(field)

        if conflicting:
            result = _conflict_result(
                db,
                site_id=site_id,
                op_id=op_id,
                entity_type=entity_type,
                entity_sync_id=entity_sync_id,
                incoming_operation="update",
                incoming_payload=parsed,
                incoming_fields=fields,
                base_version=base_version,
                entity=entity,
                remote_changed_fields=remote_fields,
            )
        elif not effective:
            result = _accept(
                db,
                op_id=op_id,
                origin_site_id=site_id,
                entity_type=entity_type,
                entity=entity,
                operation="update",
                changed_fields=fields,
                log_change=False,
            )
        else:
            assign_parsed_fields(entity_type, entity, parsed, effective)
            entity.version = current_version + 1
            result = _accept(
                db,
                op_id=op_id,
                origin_site_id=site_id,
                entity_type=entity_type,
                entity=entity,
                operation="update",
                changed_fields=effective,
                log_change=True,
            )
            _resolve_open_conflicts(db, entity_type, entity_sync_id)

        _store_processed(db, op_id, site_id, result)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        logger.exception("Integrity error applying sync operation")
        return {
            "op_id": op_id,
            "status": "error",
            "code": "integrity_error",
            "message": "The change conflicts with a unique record on the server.",
            "retryable": False,
        }
    except Exception:
        db.rollback()
        logger.exception("Unexpected error applying sync operation")
        return {
            "op_id": op_id,
            "status": "error",
            "code": "temporary_error",
            "message": "The server could not process this change right now.",
            "retryable": True,
        }


def pull_changes(db: Session, cursor: int, limit: int = 200) -> dict[str, Any]:
    limit = max(1, min(int(limit), 500))
    cursor = max(0, int(cursor))
    rows = list(
        db.scalars(
            select(SyncChangeLog)
            .where(SyncChangeLog.seq > cursor)
            .order_by(SyncChangeLog.seq.asc())
            .limit(limit + 1)
        ).all()
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    changes = [
        {
            "seq": row.seq,
            "entity_type": row.entity_type,
            "entity_sync_id": row.entity_sync_id,
            "operation": row.operation,
            "payload": row.payload,
            "changed_fields": row.changed_fields,
            "version": row.version,
            "origin_site_id": row.origin_site_id,
            "created_at": _now_iso(row.created_at),
        }
        for row in rows
    ]
    next_cursor = rows[-1].seq if rows else cursor
    return {"changes": changes, "next_cursor": next_cursor, "has_more": has_more}
