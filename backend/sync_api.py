"""Central server synchronization endpoints (``APP_ROLE=central`` only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import SyncSite, utcnow
from student_service import allocate_central_block
from sync_central import (
    process_push_op,
    pull_changes,
    verify_site_credentials,
)
from sync_config import get_sync_settings


def _require_central_role() -> None:
    if not get_sync_settings().is_central:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Not Found"
        )


def require_sync_site(
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(_require_central_role),
) -> SyncSite:
    site_id = request.headers.get("x-site-id", "").strip()
    authorization = request.headers.get("authorization", "")
    token = ""
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    site = verify_site_credentials(db, site_id, token)
    if site is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid site credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    site.last_seen_at = utcnow()
    db.commit()
    return site


class PushRequest(BaseModel):
    batch_id: str | None = Field(default=None, max_length=64)
    ops: list[dict[str, Any]] = Field(default_factory=list, max_length=200)


class PullRequest(BaseModel):
    cursor: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=500)


class AdmissionBlockRequest(BaseModel):
    year: int = Field(ge=1900, le=9999)
    block_size: int = Field(ge=1, le=100000)
    min_suffix: int = Field(default=0, ge=0)


router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.get("/ping")
def sync_ping(site: SyncSite = Depends(require_sync_site)):
    return {"status": "ok", "site_id": site.site_id, "role": "central"}


@router.post("/push")
def sync_push(
    body: PushRequest,
    db: Session = Depends(get_db),
    site: SyncSite = Depends(require_sync_site),
):
    if len(body.ops) > 200:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Too many operations in one batch.",
        )
    results = [process_push_op(db, site.site_id, op) for op in body.ops]
    site_row = db.get(SyncSite, site.site_id)
    if site_row is not None:
        site_row.last_push_at = utcnow()
        db.commit()
    return {"results": results}


@router.post("/pull")
def sync_pull(
    body: PullRequest,
    db: Session = Depends(get_db),
    site: SyncSite = Depends(require_sync_site),
):
    result = pull_changes(db, body.cursor, body.limit)
    site_row = db.get(SyncSite, site.site_id)
    if site_row is not None:
        site_row.last_pull_at = utcnow()
        db.commit()
    return result


@router.post("/admission-blocks")
def sync_admission_blocks(
    body: AdmissionBlockRequest,
    db: Session = Depends(get_db),
    site: SyncSite = Depends(require_sync_site),
):
    try:
        block_start, block_end = allocate_central_block(
            db, body.year, body.block_size, body.min_suffix
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    db.commit()
    return {
        "year": body.year,
        "site_id": site.site_id,
        "block_start": block_start,
        "block_end": block_end,
    }
