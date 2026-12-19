"""Client-friendly system status, conflict resolution and backup management."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backup_service import (
    BACKUP_NAME_RE,
    BackupError,
    create_backup,
    get_backup_dir,
    list_backups,
    prune_backups,
    restore_backup,
)
from database import engine, get_db, sessionLocal
from models import SyncChange, SyncConflict, SyncSite, SyncState, User, utcnow
from provisioning import ProvisioningError, create_site, list_sites, set_site_active
from security import get_current_user
from sync_config import APP_VERSION, get_sync_settings
from sync_service import resolve_conflict, set_state

router = APIRouter(prefix="/api/system", tags=["system"])

_SENSITIVE_KEYS = {"hashed_password", "token", "token_hash", "token_version"}


def _require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an administrator can perform this action.",
        )
    return current_user


def _require_central_admin(
    current_user: User = Depends(_require_admin),
) -> User:
    if not get_sync_settings().is_central:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This feature is only available on the central server.",
        )
    return current_user


def _serialize_site(site: SyncSite) -> dict[str, Any]:
    return {
        "site_id": site.site_id,
        "name": site.name,
        "is_active": bool(site.is_active),
        "created_at": site.created_at.isoformat() if site.created_at else None,
        "last_seen_at": site.last_seen_at.isoformat() if site.last_seen_at else None,
        "last_push_at": site.last_push_at.isoformat() if site.last_push_at else None,
        "last_pull_at": site.last_pull_at.isoformat() if site.last_pull_at else None,
    }


def _now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _sanitize_payload(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload
    cleaned = {}
    for key, value in payload.items():
        if key in _SENSITIVE_KEYS:
            continue
        if key == "email" and isinstance(value, str):
            cleaned[key] = value
        else:
            cleaned[key] = value
    return cleaned


def _serialize_conflict(conflict: SyncConflict) -> dict[str, Any]:
    return {
        "id": conflict.id,
        "entity_type": conflict.entity_type,
        "entity_sync_id": conflict.entity_sync_id,
        "status": conflict.status,
        "local_operation": conflict.local_operation,
        "local_changed_fields": conflict.local_changed_fields or [],
        "local_payload": _sanitize_payload(conflict.local_payload),
        "base_version": conflict.base_version,
        "remote_operation": conflict.remote_operation,
        "remote_changed_fields": conflict.remote_changed_fields or [],
        "remote_payload": _sanitize_payload(conflict.remote_payload),
        "remote_version": conflict.remote_version,
        "resolution": conflict.resolution,
        "resolved_by": conflict.resolved_by,
        "created_at": conflict.created_at.isoformat() if conflict.created_at else None,
        "resolved_at": conflict.resolved_at.isoformat() if conflict.resolved_at else None,
    }


def _state(db: Session, key: str) -> str | None:
    row = db.get(SyncState, key)
    return row.value if row is not None else None


def _count(db: Session, statement) -> int:
    return int(db.scalar(statement) or 0)


@router.get("/status")
def system_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    settings = get_sync_settings()
    pending = _count(
        db,
        select(func.count())
        .select_from(SyncChange)
        .where(SyncChange.status.in_(("pending", "in_flight"))),
    )
    failed = _count(
        db,
        select(func.count())
        .select_from(SyncChange)
        .where(SyncChange.status == "failed"),
    )
    conflicts = _count(
        db,
        select(func.count())
        .select_from(SyncConflict)
        .where(SyncConflict.status == "open"),
    )
    last_result = _state(db, "last_result") or "never"
    last_error = _state(db, "last_error")
    last_success_at = _state(db, "last_success_at")
    last_attempt_at = _state(db, "last_attempt_at")
    is_syncing = _state(db, "is_syncing") == "1"

    if settings.is_central:
        mode = "central"
    elif settings.is_office and settings.enabled and settings.configured:
        mode = "office"
    else:
        mode = "standalone"

    if mode != "office":
        state = "disabled"
    elif not settings.configured:
        state = "not_configured"
    elif is_syncing:
        state = "syncing"
    elif last_result == "success":
        state = "synchronized"
    elif last_result == "offline":
        state = "offline"
    elif last_result == "failed":
        state = "failed"
    else:
        state = "starting"

    backup_last_at = _state(db, "backup_last_at")
    backup_last_file = _state(db, "backup_last_file")
    backup_last_error = _state(db, "backup_last_error")
    backups = list_backups()

    return {
        "version": APP_VERSION,
        "server_time": _now_iso(),
        "mode": mode,
        "sync": {
            "enabled": mode == "office",
            "configured": settings.configured,
            "state": state,
            "last_result": last_result,
            "last_success_at": last_success_at,
            "last_attempt_at": last_attempt_at,
            "last_error": last_error,
            "pending_changes": pending,
            "failed_changes": failed,
            "open_conflicts": conflicts,
        },
        "backup": {
            "enabled": True,
            "last_backup_at": backup_last_at,
            "last_backup_file": backup_last_file,
            "last_error": backup_last_error,
            "count": len(backups),
        },
    }


@router.post("/sync/run")
def trigger_sync(
    request: Request,
    current_user: User = Depends(_require_admin),
):
    settings = get_sync_settings()
    if not (settings.is_office and settings.enabled and settings.configured):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Synchronization is not enabled on this server.",
        )
    worker = getattr(request.app.state, "sync_worker", None)
    if worker is None or not worker.is_alive():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The synchronization service is not running.",
        )
    worker.trigger()
    return {"status": "queued"}


@router.get("/conflicts")
def list_conflicts(
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_admin),
):
    conflicts = list(
        db.scalars(
            select(SyncConflict)
            .order_by(
                (SyncConflict.status == "open").desc(),
                SyncConflict.id.desc(),
            )
            .limit(100)
        ).all()
    )
    return {"items": [_serialize_conflict(item) for item in conflicts]}


class ConflictResolution(BaseModel):
    resolution: Literal["local", "remote"]


@router.post("/conflicts/{conflict_id}/resolve")
def resolve_conflict_endpoint(
    conflict_id: int,
    body: ConflictResolution,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_admin),
):
    conflict = db.get(SyncConflict, conflict_id)
    if conflict is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conflict not found."
        )
    if conflict.status != "open":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This conflict has already been resolved.",
        )
    try:
        resolve_conflict(db, conflict, body.resolution, current_user.email)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    db.commit()
    worker = getattr(request.app.state, "sync_worker", None)
    if worker is not None and worker.is_alive():
        worker.trigger()
    return _serialize_conflict(conflict)


@router.get("/backups")
def get_backups(
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_admin),
):
    return {
        "items": list_backups(),
        "last_backup_at": _state(db, "backup_last_at"),
        "last_error": _state(db, "backup_last_error"),
    }


@router.post("/backups")
def create_backup_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_admin),
):
    # End any open transaction before taking a consistent snapshot.
    db.commit()
    try:
        info = create_backup(engine, "manual")
    except BackupError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        ) from exc
    prune_backups()
    set_state(db, "backup_last_at", _now_iso())
    set_state(db, "backup_last_file", info["name"])
    set_state(db, "backup_last_error", None)
    db.commit()
    return info


@router.get("/backups/{filename}")
def download_backup(
    filename: str,
    current_user: User = Depends(_require_admin),
):
    if not BACKUP_NAME_RE.match(filename):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid backup file name."
        )
    path = get_backup_dir() / filename
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Backup not found."
        )
    return FileResponse(path, filename=filename)


@router.post("/backups/{filename}/restore")
def restore_backup_endpoint(
    filename: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_admin),
):
    if not BACKUP_NAME_RE.match(filename):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid backup file name."
        )
    # Release the request session before replacing the SQLite file.
    db.rollback()
    db.close()
    try:
        info = restore_backup(engine, filename)
    except BackupError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    fresh = sessionLocal()
    try:
        set_state(fresh, "backup_last_error", None)
        fresh.commit()
    finally:
        fresh.close()
    worker = getattr(request.app.state, "sync_worker", None)
    if worker is not None and worker.is_alive():
        worker.trigger()
    return info


# ---------------------------------------------------------------------------
# Central server site provisioning (create the token used by office servers)
# ---------------------------------------------------------------------------


class SiteCreate(BaseModel):
    site_id: str
    name: str


@router.get("/sites")
def get_sites(
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_central_admin),
):
    sites = list_sites(db)
    return {"items": [_serialize_site(site) for site in sites]}


@router.post("/sites", status_code=status.HTTP_201_CREATED)
def create_site_endpoint(
    body: SiteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_central_admin),
):
    try:
        result = create_site(db, body.site_id, body.name)
    except ProvisioningError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    site = db.get(SyncSite, result["site_id"])
    payload = _serialize_site(site) if site is not None else {
        "site_id": result["site_id"],
        "name": result["name"],
        "is_active": True,
        "created_at": None,
        "last_seen_at": None,
        "last_push_at": None,
        "last_pull_at": None,
    }
    # The raw token is returned exactly once, at creation time.
    payload["token"] = result["token"]
    return payload


@router.post("/sites/{site_id}/enable")
def enable_site_endpoint(
    site_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_central_admin),
):
    return _set_site_state_endpoint(db, site_id, True)


@router.post("/sites/{site_id}/disable")
def disable_site_endpoint(
    site_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(_require_central_admin),
):
    return _set_site_state_endpoint(db, site_id, False)


def _set_site_state_endpoint(db: Session, site_id: str, active: bool) -> dict[str, Any]:
    try:
        site = set_site_active(db, site_id, active)
    except ProvisioningError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return _serialize_site(site)
