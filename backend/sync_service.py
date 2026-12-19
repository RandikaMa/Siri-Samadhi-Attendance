"""Offline-first change tracking, conflict handling and entity mapping.

Local business writes call :func:`record_change` in the same database
transaction as the write itself, so a committed business change and its outbox
entry are atomic. Incoming central changes are applied through
:func:`apply_central_change`, which never overwrites a conflicting local edit —
it records a :class:`SyncConflict` instead.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from models import (
    Student,
    SyncChange,
    SyncChangeLog,
    SyncConflict,
    SyncState,
    User,
    new_sync_id,
    utcnow,
)
from sync_config import get_sync_settings

logger = logging.getLogger("attendance.sync")

STUDENT_FIELDS = (
    "admission_number",
    "admission_date",
    "full_name",
    "normalized_name",
    "date_of_birth",
    "address",
    "telephone_number",
    "email",
    "gender",
    "guardian_name",
    "guardian_contact",
    "additional_information",
    "created_at",
    "updated_at",
    "deleted_at",
)
USER_FIELDS = ("email", "hashed_password", "role", "is_active")

ENTITY_FIELDS: dict[str, tuple[str, ...]] = {
    "student": STUDENT_FIELDS,
    "user": USER_FIELDS,
}
ENTITY_MODELS: dict[str, type[Student] | type[User]] = {
    "student": Student,
    "user": User,
}

ALL_OPERATIONS = {"create", "update", "delete"}
_IGNORED_DIFF_FIELDS = {"updated_at"}


class SyncApplyError(RuntimeError):
    """Raised when a remote change is malformed or cannot be applied safely."""


class SyncConflictError(RuntimeError):
    """Internal marker for a conflict path."""


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = (
        value.replace(tzinfo=timezone.utc)
        if value.tzinfo is None
        else value.astimezone(timezone.utc)
    )
    return aware.isoformat().replace("+00:00", "Z")


def _parse_datetime(value: Any, field: str) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        aware = (
            value.replace(tzinfo=timezone.utc)
            if value.tzinfo is None
            else value.astimezone(timezone.utc)
        )
        return aware.replace(tzinfo=None)
    if not isinstance(value, str):
        raise SyncApplyError(f"Invalid timestamp for {field}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SyncApplyError(f"Invalid timestamp for {field}") from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _parse_date(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise SyncApplyError(f"Invalid date for {field}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise SyncApplyError(f"Invalid date for {field}") from exc


def _optional_text(value: Any, field: str, max_length: int | None = None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise SyncApplyError(f"Invalid text for {field}")
    if max_length is not None and len(value) > max_length:
        value = value[:max_length]
    return value


def serialize_entity(entity_type: str, instance: Any) -> dict[str, Any]:
    if entity_type == "student":
        return {
            "admission_number": instance.admission_number,
            "admission_date": instance.admission_date.isoformat()
            if instance.admission_date
            else None,
            "full_name": instance.full_name,
            "normalized_name": instance.normalized_name,
            "date_of_birth": instance.date_of_birth.isoformat()
            if instance.date_of_birth
            else None,
            "address": instance.address,
            "telephone_number": instance.telephone_number,
            "email": instance.email,
            "gender": instance.gender,
            "guardian_name": instance.guardian_name,
            "guardian_contact": instance.guardian_contact,
            "additional_information": instance.additional_information,
            "created_at": _iso(instance.created_at),
            "updated_at": _iso(instance.updated_at),
            "deleted_at": _iso(instance.deleted_at),
        }
    if entity_type == "user":
        return {
            "email": instance.email,
            "hashed_password": instance.hashed_password,
            "role": instance.role,
            "is_active": bool(instance.is_active),
        }
    raise SyncApplyError(f"Unknown entity type: {entity_type}")


def _parse_student_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise SyncApplyError("Student payload must be an object")
    for field in ("admission_number", "full_name", "normalized_name"):
        if not isinstance(payload.get(field), str) or not payload.get(field):
            raise SyncApplyError(f"Missing or invalid student field: {field}")
    parsed: dict[str, Any] = {
        "admission_number": payload["admission_number"][:20],
        "admission_date": _parse_date(payload.get("admission_date"), "admission_date"),
        "full_name": payload["full_name"][:255],
        "normalized_name": payload["normalized_name"][:255],
        "date_of_birth": _parse_date(
            payload.get("date_of_birth"), "date_of_birth"
        ),
        "address": _optional_text(payload.get("address"), "address"),
        "telephone_number": _optional_text(
            payload.get("telephone_number"), "telephone_number", 30
        ),
        "email": _optional_text(payload.get("email"), "email", 256),
        "gender": _optional_text(payload.get("gender"), "gender", 20),
        "guardian_name": _optional_text(
            payload.get("guardian_name"), "guardian_name", 255
        ),
        "guardian_contact": _optional_text(
            payload.get("guardian_contact"), "guardian_contact", 50
        ),
        "additional_information": _optional_text(
            payload.get("additional_information"), "additional_information"
        ),
        "created_at": _parse_datetime(payload.get("created_at"), "created_at"),
        "updated_at": _parse_datetime(payload.get("updated_at"), "updated_at"),
        "deleted_at": _parse_datetime(payload.get("deleted_at"), "deleted_at"),
    }
    return parsed


def _parse_user_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise SyncApplyError("User payload must be an object")
    email = payload.get("email")
    hashed_password = payload.get("hashed_password")
    role = payload.get("role")
    if not isinstance(email, str) or not email:
        raise SyncApplyError("Missing or invalid user email")
    if not isinstance(hashed_password, str) or not hashed_password:
        raise SyncApplyError("Missing or invalid password hash")
    if not isinstance(role, str) or not role:
        raise SyncApplyError("Missing or invalid user role")
    if not isinstance(payload.get("is_active"), bool):
        raise SyncApplyError("Missing or invalid is_active flag")
    return {
        "email": email.strip().lower()[:256],
        "hashed_password": hashed_password[:255],
        "role": role[:20],
        "is_active": bool(payload["is_active"]),
    }


def parse_payload(entity_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    if entity_type == "student":
        return _parse_student_payload(payload)
    if entity_type == "user":
        return _parse_user_payload(payload)
    raise SyncApplyError(f"Unknown entity type: {entity_type}")


def to_json_payload(entity_type: str, parsed: dict[str, Any]) -> dict[str, Any]:
    """Convert a parsed payload (Python dates) to the JSON-safe wire form."""
    if entity_type != "student":
        return dict(parsed)
    return {
        **parsed,
        "admission_date": parsed["admission_date"].isoformat()
        if parsed.get("admission_date")
        else None,
        "date_of_birth": parsed["date_of_birth"].isoformat()
        if parsed.get("date_of_birth")
        else None,
        "created_at": _iso(parsed.get("created_at")),
        "updated_at": _iso(parsed.get("updated_at")),
        "deleted_at": _iso(parsed.get("deleted_at")),
    }


def validate_change_fields(
    entity_type: str,
    operation: str,
    payload: Any,
    changed_fields: Any,
) -> tuple[dict[str, Any], list[str]]:
    if entity_type not in ENTITY_FIELDS:
        raise SyncApplyError("Unknown entity type")
    if operation not in ALL_OPERATIONS:
        raise SyncApplyError("Unknown operation")
    parsed = parse_payload(entity_type, payload)
    if changed_fields is None:
        changed_fields = list(ENTITY_FIELDS[entity_type])
    if not isinstance(changed_fields, list) or not all(
        isinstance(field, str) for field in changed_fields
    ):
        raise SyncApplyError("changed_fields must be a list of strings")
    allowed = set(ENTITY_FIELDS[entity_type])
    unknown = set(changed_fields) - allowed
    if unknown:
        raise SyncApplyError("changed_fields contains unknown fields")
    unique_fields = list(dict.fromkeys(changed_fields))
    if operation == "create" and not unique_fields:
        unique_fields = list(ENTITY_FIELDS[entity_type])
    if operation in {"update", "delete"} and not unique_fields:
        raise SyncApplyError("changed_fields cannot be empty")
    return parsed, unique_fields


def assign_parsed_fields(
    entity_type: str,
    instance: Any,
    parsed: dict[str, Any],
    fields: list[str] | None = None,
) -> None:
    field_list = fields or list(ENTITY_FIELDS[entity_type])
    if entity_type == "student":
        for field in field_list:
            if field not in parsed:
                continue
            value = parsed[field]
            if field in {"created_at", "updated_at"} and value is None:
                continue
            setattr(instance, field, value)
    elif entity_type == "user":
        for field in field_list:
            if field in parsed:
                setattr(instance, field, parsed[field])
    else:
        raise SyncApplyError(f"Unknown entity type: {entity_type}")


# ---------------------------------------------------------------------------
# State helpers
# ---------------------------------------------------------------------------


def get_state(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.get(SyncState, key)
    return row.value if row is not None else default


def set_state(db: Session, key: str, value: str | None) -> None:
    row = db.get(SyncState, key)
    if row is None:
        db.add(SyncState(key=key, value=value))
    else:
        row.value = value
        row.updated_at = utcnow()


# ---------------------------------------------------------------------------
# Outbox recording (called inside the business transaction)
# ---------------------------------------------------------------------------


def _latest_change(
    db: Session, entity_type: str, entity_sync_id: str, *, exclude_done: bool = False
) -> SyncChange | None:
    statement = (
        select(SyncChange)
        .where(
            SyncChange.entity_type == entity_type,
            SyncChange.entity_sync_id == entity_sync_id,
        )
        .order_by(SyncChange.id.desc())
        .limit(1)
    )
    if exclude_done:
        statement = statement.where(SyncChange.status != "done")
    return db.scalar(statement)


def _diff(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    changed = []
    for field in before:
        if field in _IGNORED_DIFF_FIELDS or field not in after:
            continue
        if before.get(field) != after.get(field):
            changed.append(field)
    return changed


def _merge_fields(existing: list[str], new_fields: list[str]) -> list[str]:
    return list(dict.fromkeys([*(existing or []), *(new_fields or [])]))


def record_change(
    db: Session,
    entity_type: str,
    instance: Any,
    operation: str,
    *,
    previous: dict[str, Any] | None = None,
    is_new: bool = False,
) -> SyncChange | None:
    """Queue a local create/update/delete in the outbox (coalescing edits).

    Must be called before the surrounding transaction commits. Multiple local
    edits of the same record before it is sent are coalesced into one pending
    operation so the central server sees the latest complete snapshot. An edit
    made while a previous operation is in flight creates a new pending
    operation, which the sync engine rebases onto the accepted version.
    """
    if entity_type not in ENTITY_FIELDS:
        raise ValueError(f"Unknown entity type: {entity_type}")
    if not getattr(instance, "sync_id", None):
        instance.sync_id = new_sync_id()
    if getattr(instance, "version", None) is None:
        instance.version = 0
    if entity_type == "student":
        now = utcnow()
        if getattr(instance, "created_at", None) is None:
            instance.created_at = now
        if getattr(instance, "updated_at", None) is None:
            instance.updated_at = now

    payload = serialize_entity(entity_type, instance)
    if operation == "create":
        changed_fields = list(ENTITY_FIELDS[entity_type])
    elif previous is not None:
        changed_fields = _diff(previous, payload)
        if operation == "delete":
            if "deleted_at" not in changed_fields:
                changed_fields.append("deleted_at")
        if not changed_fields:
            return None
    elif operation == "delete":
        changed_fields = ["deleted_at"]
    else:
        changed_fields = list(ENTITY_FIELDS[entity_type])

    if get_sync_settings().is_central:
        # The central hub has no upstream to push to: its own edits are
        # appended to the change log immediately so offices receive them.
        if operation != "create" and not changed_fields:
            return None
        if operation == "create":
            instance.version = max(int(getattr(instance, "version", 0) or 0), 1)
        else:
            instance.version = int(getattr(instance, "version", 0) or 0) + 1
        db.add(
            SyncChangeLog(
                entity_type=entity_type,
                entity_sync_id=instance.sync_id,
                operation=operation,
                payload=payload,
                changed_fields=changed_fields,
                version=int(instance.version),
                origin_site_id="central",
            )
        )
        return None

    if is_new:
        # A brand-new sync_id cannot have earlier outbox entries.
        change = SyncChange(
            op_id=new_sync_id(),
            entity_type=entity_type,
            entity_sync_id=instance.sync_id,
            operation=operation,
            payload=payload,
            changed_fields=changed_fields,
            base_version=int(getattr(instance, "version", 0) or 0),
            status="pending",
        )
        db.add(change)
        return change

    latest = _latest_change(db, entity_type, instance.sync_id)
    if latest is not None and latest.status in {"pending", "failed"}:
        latest.payload = payload
        latest.changed_fields = _merge_fields(latest.changed_fields, changed_fields)
        if operation == "delete":
            latest.operation = "delete"
        elif latest.operation == "create":
            latest.operation = "create"
        else:
            latest.operation = "update"
        latest.status = "pending"
        latest.last_error = None
        latest.updated_at = utcnow()
        return latest

    if latest is not None and latest.status == "conflicted":
        # Keep the conflict record aligned with the newest local edit.
        latest.payload = payload
        latest.changed_fields = _merge_fields(latest.changed_fields, changed_fields)
        if operation == "delete":
            latest.operation = "delete"
        latest.updated_at = utcnow()
        conflict = open_conflict_for(db, entity_type, instance.sync_id)
        if conflict is not None:
            conflict.local_payload = payload
            conflict.local_changed_fields = list(latest.changed_fields)
            conflict.local_operation = latest.operation
        return latest

    # Pending entry is in flight (or everything is done): queue a fresh op.
    change = SyncChange(
        op_id=new_sync_id(),
        entity_type=entity_type,
        entity_sync_id=instance.sync_id,
        operation=operation,
        payload=payload,
        changed_fields=changed_fields,
        base_version=int(getattr(instance, "version", 0) or 0),
        status="pending",
    )
    db.add(change)
    return change


# ---------------------------------------------------------------------------
# Conflict helpers
# ---------------------------------------------------------------------------


def open_conflict_for(
    db: Session, entity_type: str, entity_sync_id: str
) -> SyncConflict | None:
    return db.scalar(
        select(SyncConflict)
        .where(
            SyncConflict.entity_type == entity_type,
            SyncConflict.entity_sync_id == entity_sync_id,
            SyncConflict.status == "open",
        )
        .order_by(SyncConflict.id.desc())
        .limit(1)
    )


def create_conflict(
    db: Session,
    *,
    entity_type: str,
    entity_sync_id: str,
    local_operation: str,
    local_change_id: int | None,
    local_payload: dict[str, Any],
    local_changed_fields: list[str],
    base_version: int,
    remote_operation: str,
    remote_payload: dict[str, Any],
    remote_changed_fields: list[str],
    remote_version: int,
    remote_change_seq: int | None = None,
) -> SyncConflict:
    existing = open_conflict_for(db, entity_type, entity_sync_id)
    if existing is not None:
        if (
            existing.local_change_id is not None
            and existing.local_change_id != local_change_id
        ):
            previous_op = db.get(SyncChange, existing.local_change_id)
            if previous_op is not None and previous_op.status == "conflicted":
                previous_op.status = "cancelled"
                previous_op.last_error = "Superseded by a newer conflicting change"
                previous_op.updated_at = utcnow()
        existing.local_operation = local_operation
        existing.local_change_id = local_change_id
        existing.local_payload = local_payload
        existing.local_changed_fields = local_changed_fields
        existing.base_version = base_version
        existing.remote_operation = remote_operation
        existing.remote_payload = remote_payload
        existing.remote_changed_fields = remote_changed_fields
        existing.remote_version = remote_version
        if remote_change_seq is not None or existing.remote_change_seq is None:
            existing.remote_change_seq = remote_change_seq
        return existing
    conflict = SyncConflict(
        entity_type=entity_type,
        entity_sync_id=entity_sync_id,
        local_operation=local_operation,
        local_change_id=local_change_id,
        local_payload=local_payload,
        local_changed_fields=local_changed_fields,
        base_version=base_version,
        remote_operation=remote_operation,
        remote_payload=remote_payload,
        remote_changed_fields=remote_changed_fields,
        remote_version=remote_version,
        remote_change_seq=remote_change_seq,
        status="open",
    )
    db.add(conflict)
    return conflict


def _apply_or_record_conflict(
    db: Session,
    change: dict[str, Any],
    entity_type: str,
    entity_sync_id: str,
    parsed_remote: dict[str, Any],
    remote_fields: list[str],
    operation: str,
    version: int,
    entity: Any | None,
    pending: SyncChange | None,
    remote_change_seq: int | None,
) -> str:
    """Apply a remote change to an existing entity, or raise conflict metadata."""
    local_snapshot = serialize_entity(entity_type, entity)
    local_payload = pending.payload if pending is not None else local_snapshot
    parsed_json = to_json_payload(entity_type, parsed_remote)

    if pending is not None:
        pending_operation = pending.operation
        pending_fields = list(pending.changed_fields or [])
        if (
            pending_operation == "delete"
            and operation == "delete"
        ):
            # Both sides deleted: converge and mark local op done.
            assign_parsed_fields(entity_type, entity, parsed_remote)
            entity.version = version
            pending.status = "done"
            pending.last_error = None
            pending.updated_at = utcnow()
            return "converged_delete"

        conflict_reason = None
        if pending_operation in {"create", "delete"} or operation == "delete":
            conflict_reason = "delete_or_create"
        else:
            overlap = set(pending_fields) & set(remote_fields)
            differing_overlap = [
                field
                for field in overlap
                if local_payload.get(field) != parsed_json.get(field)
            ]
            if differing_overlap:
                conflict_reason = "overlapping_fields:" + ",".join(
                    sorted(differing_overlap)
                )
                overlap = set(differing_overlap)

        if conflict_reason is None:
            # Disjoint concurrent edits: apply remote fields locally and rebase
            # the pending local operation onto the new server version.
            assign_parsed_fields(entity_type, entity, parsed_remote, remote_fields)
            entity.version = int(version)
            pending.base_version = int(version)
            new_pending_fields = [
                field for field in pending_fields if field not in remote_fields
            ]
            merged_payload = dict(pending.payload or {})
            for field in remote_fields:
                if field in parsed_json:
                    merged_payload[field] = parsed_json[field]
            pending.payload = merged_payload
            if new_pending_fields:
                pending.changed_fields = new_pending_fields
                pending.status = "pending"
            else:
                pending.changed_fields = pending_fields
                pending.status = "cancelled"
                pending.last_error = "Change already present on the server"
                open_conflict = open_conflict_for(db, entity_type, entity_sync_id)
                if open_conflict is not None:
                    open_conflict.status = "resolved"
                    open_conflict.resolution = "merged"
                    open_conflict.resolved_at = utcnow()
            pending.updated_at = utcnow()
            return "merged_rebased"

        # Real conflict: never overwrite the local record silently.
        conflict = create_conflict(
            db,
            entity_type=entity_type,
            entity_sync_id=entity_sync_id,
            local_operation=pending_operation,
            local_change_id=pending.id,
            local_payload=local_payload,
            local_changed_fields=pending_fields,
            base_version=int(pending.base_version),
            remote_operation=operation,
            remote_payload=parsed_json,
            remote_changed_fields=remote_fields,
            remote_version=int(version),
            remote_change_seq=remote_change_seq,
        )
        if pending.status in {"pending", "failed", "in_flight"}:
            pending.status = "conflicted"
            pending.last_error = "Conflicting change from another location"
            pending.updated_at = utcnow()
        return "conflict"

    # No pending local change for this record.
    if operation == "delete":
        assign_parsed_fields(entity_type, entity, parsed_remote, remote_fields)
        if entity_type == "student" and entity.deleted_at is None:
            entity.deleted_at = utcnow()
        entity.version = int(version)
        return "applied_delete"

    # If the record was soft-deleted remotely and a later change revives it,
    # assigning the full payload (including deleted_at=None) handles that.
    sensitive_user_change = False
    if entity_type == "user":
        sensitive_user_change = (
            parsed_remote.get("hashed_password") != entity.hashed_password
            or parsed_remote.get("role") != entity.role
            or parsed_remote.get("is_active") != entity.is_active
        )
    assign_parsed_fields(entity_type, entity, parsed_remote)
    entity.version = int(version)
    if entity_type == "user" and sensitive_user_change:
        entity.token_version = int(entity.token_version or 0) + 1
    return "applied"


def _reconcile_own_change(
    db: Session,
    *,
    change: dict[str, Any],
    entity_type: str,
    entity_sync_id: str,
    parsed_remote: dict[str, Any],
    parsed_json: dict[str, Any],
    remote_fields: list[str],
    operation: str,
    version: int,
    entity: Any,
) -> str | None:
    """Recognise a pull of this office's own earlier push.

    If the central server accepted a push but the response never reached this
    office, the same change arrives through the pull stream while the outbox
    row is still active. Matching it avoids a false conflict and rebases any
    newer local edit onto the accepted version.
    """
    settings = get_sync_settings()
    if not settings.site_id or change.get("origin_site_id") != settings.site_id:
        return None
    active_ops = list(
        db.scalars(
            select(SyncChange)
            .where(
                SyncChange.entity_type == entity_type,
                SyncChange.entity_sync_id == entity_sync_id,
                SyncChange.status.in_(("pending", "in_flight", "failed")),
            )
            .order_by(SyncChange.id.asc())
        ).all()
    )
    if not active_ops:
        return None
    matched: SyncChange | None = None
    remote_field_set = set(remote_fields)
    for op in active_ops:
        op_fields = list(op.changed_fields or [])
        if op.operation != operation:
            continue
        if set(op_fields) != remote_field_set:
            continue
        op_payload = op.payload or {}
        if not all(
            op_payload.get(field) == parsed_json.get(field)
            for field in remote_fields
            if field in parsed_json
        ):
            continue
        matched = op
        break
    if matched is None:
        return None

    matched.status = "done"
    matched.batch_id = None
    matched.last_error = None
    matched.updated_at = utcnow()
    remaining = [op for op in active_ops if op.id != matched.id]
    if entity is None:
        # Local record is missing (for example after restoring an older
        # backup); let normal logic create it from the remote snapshot.
        return None

    if not remaining:
        assign_parsed_fields(entity_type, entity, parsed_remote)
        entity.version = int(version)
        return "reconciled_own"

    excluded_fields: set[str] = set()
    for op in remaining:
        excluded_fields.update(op.changed_fields or [])
    fields_to_apply = [
        field
        for field in remote_fields
        if field in parsed_remote and field not in excluded_fields
    ]
    assign_parsed_fields(entity_type, entity, parsed_remote, fields_to_apply)
    entity.version = int(version)
    for op in remaining:
        merged_payload = dict(op.payload or {})
        for field in fields_to_apply:
            merged_payload[field] = parsed_json[field]
        op.payload = merged_payload
        op.base_version = max(int(op.base_version or 0), int(version))
        op.updated_at = utcnow()
    return "reconciled_own_rebased"


def apply_central_change(db: Session, change: dict[str, Any]) -> str:
    """Apply one change from the central change stream to the local database.

    Returns a short outcome string for tests/diagnostics. Raises
    :class:`SyncApplyError` for malformed data; callers must roll back and
    leave the pull cursor untouched in that case.
    """
    entity_type = change.get("entity_type")
    entity_sync_id = change.get("entity_sync_id")
    operation = change.get("operation")
    version = change.get("version")
    remote_change_seq = change.get("seq")

    if entity_type not in ENTITY_MODELS:
        raise SyncApplyError("Unknown entity type in remote change")
    if not isinstance(entity_sync_id, str) or not entity_sync_id:
        raise SyncApplyError("Missing entity identifier in remote change")
    if operation not in ALL_OPERATIONS:
        raise SyncApplyError("Unknown operation in remote change")
    if not isinstance(version, int) or version < 1:
        raise SyncApplyError("Invalid version in remote change")

    parsed_remote, remote_fields = validate_change_fields(
        entity_type, operation, change.get("payload"), change.get("changed_fields")
    )
    model = ENTITY_MODELS[entity_type]
    entity = db.scalar(select(model).where(model.sync_id == entity_sync_id))

    if entity is None:
        if operation == "delete":
            return "ignored_delete_unknown"
        # Guard unique natural keys against a different sync record.
        if entity_type == "student":
            clash = db.scalar(
                select(Student).where(
                    Student.admission_number == parsed_remote["admission_number"],
                    Student.sync_id != entity_sync_id,
                )
            )
            if clash is not None:
                raise SyncApplyError(
                    "Admission number already belongs to another record"
                )
            entity = Student(sync_id=entity_sync_id, version=0)
        else:
            clash = db.scalar(
                select(User).where(
                    User.email == parsed_remote["email"],
                    User.sync_id != entity_sync_id,
                )
            )
            if clash is not None:
                raise SyncApplyError("Email already belongs to another account")
            entity = User(sync_id=entity_sync_id, version=0, token_version=0)
        assign_parsed_fields(entity_type, entity, parsed_remote)
        if entity_type == "student":
            if entity.created_at is None:
                entity.created_at = utcnow()
            if entity.updated_at is None:
                entity.updated_at = utcnow()
            entity.deleted_at = parsed_remote.get("deleted_at")
            entity.normalized_name = parsed_remote.get("normalized_name") or ""
        else:
            entity.token_version = 0
        entity.version = int(version)
        db.add(entity)
        return "created"

    if int(entity.version or 0) >= int(version):
        return "skipped"

    reconciled = _reconcile_own_change(
        db,
        change=change,
        entity_type=entity_type,
        entity_sync_id=entity_sync_id,
        parsed_remote=parsed_remote,
        parsed_json=to_json_payload(entity_type, parsed_remote),
        remote_fields=remote_fields,
        operation=operation,
        version=int(version),
        entity=entity,
    )
    if reconciled is not None:
        return reconciled

    # An open conflict already protects this entity from being overwritten.
    open_conflict = open_conflict_for(db, entity_type, entity_sync_id)
    if open_conflict is not None:
        open_conflict.remote_operation = operation
        open_conflict.remote_payload = parsed_remote
        open_conflict.remote_changed_fields = _merge_fields(
            open_conflict.remote_changed_fields or [], remote_fields
        )
        open_conflict.remote_version = int(version)
        open_conflict.remote_change_seq = remote_change_seq
        return "conflict_refreshed"

    pending = _latest_change(db, entity_type, entity_sync_id, exclude_done=True)
    if pending is not None and pending.status in {"done", "cancelled"}:
        pending = None
    result = _apply_or_record_conflict(
        db,
        change,
        entity_type,
        entity_sync_id,
        parsed_remote,
        remote_fields,
        operation,
        int(version),
        entity,
        pending,
        remote_change_seq,
    )
    return result


def resolve_conflict(
    db: Session, conflict: SyncConflict, resolution: str, resolved_by: str
) -> SyncConflict:
    """Resolve an open conflict by keeping local or remote data explicitly."""
    if conflict.status != "open":
        raise ValueError("Conflict is already resolved")
    if resolution not in {"local", "remote"}:
        raise ValueError("Resolution must be 'local' or 'remote'")

    model = ENTITY_MODELS.get(conflict.entity_type)
    if model is None:
        raise ValueError("Unknown conflict entity type")
    entity = db.scalar(
        select(model).where(model.sync_id == conflict.entity_sync_id)
    )
    local_op = (
        db.get(SyncChange, conflict.local_change_id)
        if conflict.local_change_id is not None
        else None
    )

    if resolution == "remote":
        parsed_remote, remote_fields = validate_change_fields(
            conflict.entity_type,
            conflict.remote_operation,
            conflict.remote_payload,
            conflict.remote_changed_fields,
        )
        if entity is None:
            entity = model(
                sync_id=conflict.entity_sync_id,
                version=0,
            )
            if conflict.entity_type == "user":
                entity.token_version = 0
            assign_parsed_fields(conflict.entity_type, entity, parsed_remote)
            if conflict.entity_type == "student":
                entity.created_at = parsed_remote.get("created_at") or utcnow()
                entity.updated_at = parsed_remote.get("updated_at") or utcnow()
            db.add(entity)
        else:
            assign_parsed_fields(conflict.entity_type, entity, parsed_remote)
            if conflict.entity_type == "user":
                entity.token_version = int(entity.token_version or 0) + 1
        entity.version = int(conflict.remote_version)
        if local_op is not None and local_op.status != "done":
            local_op.status = "cancelled"
            local_op.last_error = "Conflict resolved by keeping server version"
            local_op.updated_at = utcnow()
        conflict.status = "resolved"
        conflict.resolution = "remote"
        conflict.resolved_payload = conflict.remote_payload
        conflict.resolved_by = resolved_by
        conflict.resolved_at = utcnow()
        return conflict

    # Keep local version: create a new operation explicitly based on the
    # remote version (the old op_id is already known to the server).
    if entity is None:
        raise ValueError("Local record no longer exists")
    payload = serialize_entity(conflict.entity_type, entity)
    changed_fields = list(conflict.local_changed_fields or [])
    operation = conflict.local_operation
    if operation == "create" and conflict.remote_operation != "create":
        # The record already exists remotely and has moved on; keeping local
        # data is an update based on the latest remote version.
        operation = "update"
    if (
        conflict.remote_operation == "delete"
        and operation != "delete"
        and conflict.entity_type == "student"
    ):
        # Explicitly revive the record on the central server.
        changed_fields = _merge_fields(changed_fields, ["deleted_at"])
        payload["deleted_at"] = None
    if not changed_fields:
        changed_fields = list(ENTITY_FIELDS[conflict.entity_type])
    new_op = SyncChange(
        op_id=new_sync_id(),
        entity_type=conflict.entity_type,
        entity_sync_id=conflict.entity_sync_id,
        operation=operation,
        payload=payload,
        changed_fields=changed_fields,
        base_version=int(conflict.remote_version),
        status="pending",
    )
    db.add(new_op)
    if local_op is not None and local_op.status != "done":
        local_op.status = "cancelled"
        local_op.last_error = "Superseded by manual conflict resolution"
        local_op.updated_at = utcnow()
    conflict.status = "resolved"
    conflict.resolution = "local"
    conflict.resolved_payload = payload
    conflict.resolved_by = resolved_by
    conflict.resolved_at = utcnow()
    return conflict
