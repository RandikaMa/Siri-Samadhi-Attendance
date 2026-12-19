"""Provisioning helpers shared by the CLI and tests."""

from __future__ import annotations

import re
import secrets
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import Student, SyncChange, SyncSite, User, new_sync_id
from security import hash_password
from sync_central import hash_site_token
from sync_service import ENTITY_FIELDS, record_change, serialize_entity

SITE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")


class ProvisioningError(ValueError):
    pass


def create_site(db: Session, site_id: str, name: str) -> dict[str, str]:
    site_id = site_id.strip().lower()
    name = name.strip()
    if not SITE_ID_RE.match(site_id):
        raise ProvisioningError(
            "Site id must be 2-63 characters: lowercase letters, digits, '-' or '_'."
        )
    if not name or len(name) > 128:
        raise ProvisioningError("Site name is required (max 128 characters).")
    if db.get(SyncSite, site_id) is not None:
        raise ProvisioningError("A site with that id already exists.")
    token = secrets.token_urlsafe(40)
    site = SyncSite(
        site_id=site_id,
        name=name,
        token_hash=hash_site_token(token),
        is_active=True,
    )
    db.add(site)
    db.commit()
    return {"site_id": site_id, "name": name, "token": token}


def set_site_active(db: Session, site_id: str, active: bool) -> SyncSite:
    site = db.get(SyncSite, site_id)
    if site is None:
        raise ProvisioningError("Site not found.")
    site.is_active = active
    db.commit()
    return site


def list_sites(db: Session) -> list[SyncSite]:
    return list(db.scalars(select(SyncSite).order_by(SyncSite.site_id)).all())


def create_user_account(
    db: Session,
    email: str,
    password: str,
    role: str = "admin",
) -> User:
    email = email.strip().lower()
    if "@" not in email or len(email) > 256:
        raise ProvisioningError("A valid email address is required.")
    if len(password) < 8 or len(password) > 128:
        raise ProvisioningError("Password must be between 8 and 128 characters.")
    if role not in {"admin", "staff"}:
        raise ProvisioningError("Role must be 'admin' or 'staff'.")
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise ProvisioningError("Email is already registered.")
    user = User(
        email=email,
        hashed_password=hash_password(password),
        role=role,
        is_active=True,
        token_version=0,
        sync_id=new_sync_id(),
        version=0,
    )
    db.add(user)
    record_change(db, "user", user, "create", is_new=True)
    db.commit()
    return user


def seed_outbox(db: Session) -> dict[str, int]:
    """Queue existing unsynchronised records not yet present in the outbox.

    Used once when enabling synchronization on an existing database whose rows
    predate the outbox.
    """
    queued = {"student": 0, "user": 0}
    now_students = list(
        db.scalars(
            select(Student).where(
                Student.version == 0,
                Student.sync_id.notin_(
                    select(SyncChange.entity_sync_id).where(
                        SyncChange.entity_type == "student"
                    )
                ),
            )
        ).all()
    )
    for student in now_students:
        if not student.sync_id:
            student.sync_id = new_sync_id()
        record_change(db, "student", student, "create", is_new=True)
        queued["student"] += 1

    users = list(
        db.scalars(
            select(User).where(
                User.version == 0,
                User.sync_id.notin_(
                    select(SyncChange.entity_sync_id).where(
                        SyncChange.entity_type == "user"
                    )
                ),
            )
        ).all()
    )
    for user in users:
        if not user.sync_id:
            user.sync_id = new_sync_id()
        record_change(db, "user", user, "create", is_new=True)
        queued["user"] += 1
    db.commit()
    return queued
