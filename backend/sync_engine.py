"""Office-side background synchronization engine.

Pull-before-push preserves remote changes; push is idempotent via operation
ids; pull batches and the pull cursor are committed in one transaction so a
crash or failed validation never advances past unapplied remote data.
"""

from __future__ import annotations

import copy
import logging
import threading
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import or_, select

from models import (
    AdmissionLease,
    Student,
    SyncChange,
    SyncConflict,
    SyncState,
    new_sync_id,
    utcnow,
)
from sync_client import (
    CentralClient,
    SyncConfigError,
    SyncHttpError,
    SyncProtocolError,
    SyncTransportError,
)
from sync_config import SyncSettings, get_sync_settings, validate_central_url
from sync_service import (
    ENTITY_FIELDS,
    ENTITY_MODELS,
    SyncApplyError,
    apply_central_change,
    assign_parsed_fields,
    create_conflict,
    get_state,
    parse_payload,
    set_state,
    validate_change_fields,
)

logger = logging.getLogger("attendance.sync.engine")

OFFLINE_MESSAGE = (
    "Unable to reach the central server. Your changes are stored safely and "
    "will sync automatically when the connection returns."
)
REJECTED_MESSAGE = (
    "Synchronization was rejected by the central server. "
    "Please contact your administrator."
)
FAILED_MESSAGE = (
    "Synchronization could not be completed. No local data was changed."
)


class SyncCycleFailure(RuntimeError):
    """A safe, user-facing synchronization failure."""


def _now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _set_state_commit(session_factory, values: dict[str, str | None]) -> None:
    db = session_factory()
    try:
        for key, value in values.items():
            set_state(db, key, value)
        db.commit()
    finally:
        db.close()


def _reset_in_flight(session_factory, message: str) -> None:
    db = session_factory()
    try:
        ops = db.scalars(
            select(SyncChange).where(SyncChange.status == "in_flight")
        ).all()
        for op in ops:
            op.status = "pending"
            op.batch_id = None
            op.last_error = message[:500]
            op.updated_at = utcnow()
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Pull
# ---------------------------------------------------------------------------


def _pull_once(
    db, client: CentralClient, settings: SyncSettings, *, max_batches: int = 100
) -> int:
    applied_batches = 0
    for _ in range(max_batches):
        cursor = int(get_state(db, "last_pull_seq", "0") or 0)
        response = client.pull(cursor, limit=200)
        changes = response.get("changes")
        next_cursor = response.get("next_cursor")
        if not isinstance(changes, list) or not isinstance(next_cursor, int):
            raise SyncProtocolError("Pull response is malformed")
        if next_cursor < cursor:
            raise SyncProtocolError("Pull cursor moved backwards")
        try:
            for change in changes:
                if not isinstance(change, dict):
                    raise SyncProtocolError("Remote change is malformed")
                seq = change.get("seq")
                if isinstance(seq, int) and seq <= cursor:
                    continue
                apply_central_change(db, change)
            set_state(db, "last_pull_seq", str(int(next_cursor)))
            db.commit()
        except Exception:
            db.rollback()
            raise
        applied_batches += 1
        if not response.get("has_more"):
            break
    return applied_batches


# ---------------------------------------------------------------------------
# Push
# ---------------------------------------------------------------------------


def _claim_batch(
    db, settings: SyncSettings
) -> tuple[str | None, list[SyncChange]]:
    ops = list(
        db.scalars(
            select(SyncChange)
            .where(SyncChange.status == "pending")
            .order_by(SyncChange.id.asc())
            .limit(settings.batch_size)
        ).all()
    )
    if not ops:
        return None, []
    batch_id = new_sync_id()
    for op in ops:
        op.status = "in_flight"
        op.batch_id = batch_id
        op.attempts = int(op.attempts or 0) + 1
        op.last_error = None
        op.updated_at = utcnow()
    db.commit()
    # Build immutable request data before the session closes/commits again.
    return batch_id, ops


def _process_push_results(
    db, batch_id: str, claimed: list[SyncChange], response: dict[str, Any]
) -> tuple[int, int]:
    """Apply push results to outbox rows. Returns (retryable_errors, failed)."""
    results = response.get("results")
    if not isinstance(results, list):
        raise SyncProtocolError("Push response is malformed")
    by_op_id = {
        item.get("op_id"): item
        for item in results
        if isinstance(item, dict) and isinstance(item.get("op_id"), str)
    }
    claimed_ids = [op.op_id for op in claimed]
    for op_id in claimed_ids:
        if op_id not in by_op_id:
            raise SyncProtocolError("Push response is missing an operation result")

    retryable_errors = 0
    failed = 0
    try:
        for op in claimed:
            if op.status != "in_flight" or op.batch_id != batch_id:
                continue
            result = by_op_id[op.op_id]
            status = result.get("status")
            if status == "accepted":
                new_version = result.get("new_version")
                canonical_payload = result.get("canonical_payload")
                if not isinstance(new_version, int) or new_version < 1:
                    raise SyncProtocolError("Accepted result has invalid version")
                if not isinstance(canonical_payload, dict):
                    raise SyncProtocolError("Accepted result has no snapshot")
                model = ENTITY_MODELS[op.entity_type]
                entity = db.scalar(
                    select(model).where(model.sync_id == op.entity_sync_id)
                )
                if entity is not None:
                    parsed = parse_payload(op.entity_type, canonical_payload)
                    newer_pending = list(
                        db.scalars(
                            select(SyncChange)
                            .where(
                                SyncChange.entity_type == op.entity_type,
                                SyncChange.entity_sync_id == op.entity_sync_id,
                                SyncChange.status == "pending",
                                SyncChange.id != op.id,
                            )
                            .order_by(SyncChange.id.asc())
                        ).all()
                    )
                    if not newer_pending:
                        assign_parsed_fields(op.entity_type, entity, parsed)
                        entity.version = max(int(entity.version or 0), new_version)
                    else:
                        excluded: set[str] = set()
                        for pending in newer_pending:
                            excluded.update(pending.changed_fields or [])
                        fields_to_apply = [
                            field
                            for field in ENTITY_FIELDS[op.entity_type]
                            if field not in excluded
                        ]
                        assign_parsed_fields(
                            op.entity_type, entity, parsed, fields_to_apply
                        )
                        entity.version = max(int(entity.version or 0), new_version)
                        for pending in newer_pending:
                            merged_payload = dict(pending.payload or {})
                            for field in fields_to_apply:
                                if field in parsed:
                                    merged_payload[field] = parsed[field]
                            pending.payload = merged_payload
                            pending.base_version = max(
                                int(pending.base_version or 0), new_version
                            )
                            pending.updated_at = utcnow()
                op.status = "done"
                op.batch_id = None
                op.last_error = None
                op.updated_at = utcnow()

            elif status == "conflict":
                remote_payload = result.get("remote_payload")
                remote_version = result.get("remote_version")
                if not isinstance(remote_payload, dict) or not isinstance(
                    remote_version, int
                ):
                    raise SyncProtocolError("Conflict result is malformed")
                remote_fields = result.get("remote_changed_fields")
                if not isinstance(remote_fields, list):
                    remote_fields = list(ENTITY_FIELDS[op.entity_type])
                remote_operation = result.get("remote_operation")
                if remote_operation not in {"create", "update", "delete"}:
                    remote_operation = "update"
                create_conflict(
                    db,
                    entity_type=op.entity_type,
                    entity_sync_id=op.entity_sync_id,
                    local_operation=op.operation,
                    local_change_id=op.id,
                    local_payload=op.payload,
                    local_changed_fields=list(op.changed_fields or []),
                    base_version=int(op.base_version or 0),
                    remote_operation=remote_operation,
                    remote_payload=remote_payload,
                    remote_changed_fields=remote_fields,
                    remote_version=remote_version,
                )
                op.status = "conflicted"
                op.batch_id = None
                op.last_error = "Conflicting change needs review"
                op.updated_at = utcnow()

            elif status == "error":
                retryable = bool(result.get("retryable"))
                message = result.get("message")
                if not isinstance(message, str) or not message:
                    message = "The server could not process this change."
                op.batch_id = None
                op.last_error = message[:500]
                op.updated_at = utcnow()
                if retryable:
                    op.status = "pending"
                    retryable_errors += 1
                else:
                    op.status = "failed"
                    failed += 1
            else:
                raise SyncProtocolError("Unknown push result status")
        db.commit()
    except Exception:
        db.rollback()
        raise
    return retryable_errors, failed


def _push_pending(db, client: CentralClient, settings: SyncSettings) -> int:
    pushed_total = 0
    for _ in range(1000):
        batch_id, claimed = _claim_batch(db, settings)
        if batch_id is None or not claimed:
            break
        request_ops = [
            {
                "op_id": op.op_id,
                "entity_type": op.entity_type,
                "entity_sync_id": op.entity_sync_id,
                "operation": op.operation,
                "base_version": int(op.base_version or 0),
                "payload": copy.deepcopy(op.payload),
                "changed_fields": list(op.changed_fields or []),
            }
            for op in claimed
        ]
        response = client.push(batch_id, request_ops)
        retryable_errors, failed = _process_push_results(
            db, batch_id, claimed, response
        )
        pushed_total += len(claimed)
        if retryable_errors:
            raise SyncCycleFailure(FAILED_MESSAGE)
        if failed:
            # Permanent per-record errors are stored on the outbox row for the
            # status screen; other records continue to synchronize.
            continue
        if len(claimed) < settings.batch_size:
            break
    return pushed_total


# ---------------------------------------------------------------------------
# Admission number block prefetch
# ---------------------------------------------------------------------------


def _local_max_suffix(db, year: int) -> int:
    numbers = db.scalars(
        select(Student.admission_number).where(
            Student.admission_number.like(f"{year}%")
        )
    ).all()
    highest = 0
    for number in numbers:
        suffix = number[4:]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return highest


def ensure_admission_blocks(
    db, client: CentralClient, settings: SyncSettings
) -> None:
    """Make sure this office holds a number block for the current/next year.

    Failures are non-fatal (the office can still sync records) and are stored
    for diagnostics; next cycle retries.
    """
    if not settings.site_id:
        return
    current_year = date.today().year
    for year in (current_year, current_year + 1):
        lease = db.get(AdmissionLease, year)
        if lease is not None and lease.site_id == settings.site_id and lease.next_suffix <= lease.block_end + 1:
            if lease.next_suffix <= lease.block_end:
                continue
        min_suffix = _local_max_suffix(db, year)
        if lease is not None:
            min_suffix = max(min_suffix, lease.block_end)
        try:
            block = client.request_admission_block(
                year=year, block_size=settings.lease_size, min_suffix=min_suffix
            )
            block_start = int(block["block_start"])
            block_end = int(block["block_end"])
            if lease is None:
                lease = AdmissionLease(
                    year=year,
                    site_id=settings.site_id,
                    block_start=block_start,
                    block_end=block_end,
                    next_suffix=block_start,
                )
                db.add(lease)
            else:
                lease.site_id = settings.site_id
                lease.block_start = block_start
                lease.block_end = block_end
                lease.next_suffix = block_start
                lease.updated_at = utcnow()
            db.commit()
        except Exception as exc:  # noqa: BLE001 - prefetch is best effort
            db.rollback()
            logger.warning(
                "Could not prefetch admission block for %s: %s",
                year,
                type(exc).__name__,
            )


# ---------------------------------------------------------------------------
# Full cycle
# ---------------------------------------------------------------------------


def run_sync_cycle(
    session_factory, settings: SyncSettings | None = None
) -> str:
    """Run one pull -> push -> pull cycle. Returns a result code."""
    settings = settings or get_sync_settings()
    if not settings.is_office or not settings.enabled or not settings.configured:
        return "disabled"

    url_error = validate_central_url(
        settings.central_url, settings.allow_insecure_http
    )
    if url_error:
        _set_state_commit(
            session_factory,
            {
                "is_syncing": "0",
                "last_result": "failed",
                "last_attempt_at": _now_iso(),
                "last_error": url_error,
            },
        )
        return "failed"

    _set_state_commit(
        session_factory,
        {
            "is_syncing": "1",
            "last_attempt_at": _now_iso(),
        },
    )

    client = CentralClient(settings)
    db = session_factory()
    try:
        _pull_once(db, client, settings)
        _push_pending(db, client, settings)
        _pull_once(db, client, settings)
        ensure_admission_blocks(db, client, settings)
        failures = int(get_state(db, "consecutive_failures", "0") or 0)
        set_state(db, "consecutive_failures", "0")
        set_state(db, "is_syncing", "0")
        set_state(db, "last_result", "success")
        set_state(db, "last_error", None)
        set_state(db, "last_success_at", _now_iso())
        db.commit()
        return "success"
    except SyncTransportError:
        db.rollback()
        _reset_in_flight(session_factory, "Central server unreachable")
        failures = _bump_failures(session_factory)
        _set_state_commit(
            session_factory,
            {
                "is_syncing": "0",
                "last_result": "offline",
                "last_error": OFFLINE_MESSAGE,
                "consecutive_failures": str(failures),
            },
        )
        return "offline"
    except SyncHttpError as exc:
        db.rollback()
        logger.warning("Sync HTTP error: status=%s", exc.status_code)
        _reset_in_flight(session_factory, "Server rejected synchronization")
        failures = _bump_failures(session_factory)
        message = REJECTED_MESSAGE if exc.status_code in {401, 403} else FAILED_MESSAGE
        _set_state_commit(
            session_factory,
            {
                "is_syncing": "0",
                "last_result": "failed",
                "last_error": message,
                "consecutive_failures": str(failures),
            },
        )
        return "failed"
    except (SyncConfigError, SyncProtocolError, SyncApplyError, SyncCycleFailure) as exc:
        db.rollback()
        logger.warning("Sync cycle failed: %s", str(exc))
        _reset_in_flight(session_factory, "Synchronization interrupted")
        failures = _bump_failures(session_factory)
        message = str(exc) if isinstance(exc, SyncCycleFailure) else FAILED_MESSAGE
        _set_state_commit(
            session_factory,
            {
                "is_syncing": "0",
                "last_result": "failed",
                "last_error": message,
                "consecutive_failures": str(failures),
            },
        )
        return "failed"
    except Exception:
        db.rollback()
        logger.exception("Unexpected sync cycle error")
        _reset_in_flight(session_factory, "Synchronization interrupted")
        failures = _bump_failures(session_factory)
        _set_state_commit(
            session_factory,
            {
                "is_syncing": "0",
                "last_result": "failed",
                "last_error": FAILED_MESSAGE,
                "consecutive_failures": str(failures),
            },
        )
        return "failed"
    finally:
        db.close()


def _bump_failures(session_factory) -> int:
    db = session_factory()
    try:
        current = int(get_state(db, "consecutive_failures", "0") or 0)
        value = current + 1
        set_state(db, "consecutive_failures", str(value))
        db.commit()
        return value
    finally:
        db.close()


class SyncWorker(threading.Thread):
    """Daemon thread that runs sync cycles with exponential backoff."""

    def __init__(self, session_factory, settings: SyncSettings | None = None):
        super().__init__(name="sync-worker", daemon=True)
        self._session_factory = session_factory
        self._initial_settings = settings
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._cycle_lock = threading.Lock()
        self.last_result: str | None = None

    def trigger(self) -> None:
        self._wake_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    def run(self) -> None:
        failures = 0
        while not self._stop_event.is_set():
            settings = self._initial_settings or get_sync_settings()
            if not settings.is_office or not settings.enabled or not settings.configured:
                return
            with self._cycle_lock:
                result = run_sync_cycle(self._session_factory, settings)
            self.last_result = result
            if result == "success":
                failures = 0
                delay = settings.interval_seconds
            elif result == "disabled":
                return
            else:
                failures += 1
                delay = min(
                    settings.interval_seconds * (2 ** min(failures, 4)),
                    60.0,
                )
            self._wake_event.wait(timeout=delay)
            self._wake_event.clear()
