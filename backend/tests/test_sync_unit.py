"""Unit tests for offline change tracking, conflicts and central processing."""

import os

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("JWT_SECRET", "test-secret-that-is-at-least-32-characters-long")

import unittest
from datetime import date, datetime
from unittest import mock

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, IS_SQLITE
from models import (
    AdmissionLease,
    AdmissionSequence,
    Student,
    SyncChange,
    SyncChangeLog,
    SyncConflict,
    SyncState,
    User,
    new_sync_id,
    utcnow,
)
from student_service import (
    AdmissionNumberUnavailable,
    allocate_central_block,
    reserve_admission_numbers,
)
from sync_central import process_push_op, pull_changes
from sync_service import (
    apply_central_change,
    record_change,
    resolve_conflict,
    serialize_entity,
    set_state,
    get_state,
)


def make_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine


def make_student(**overrides):
    defaults = dict(
        admission_number="2026001",
        admission_date=date(2026, 1, 10),
        full_name="Nimal Perera",
        normalized_name="nimal perera",
        date_of_birth=date(2012, 5, 10),
        telephone_number="0770000001",
        address="Kandy",
        gender="male",
        email=None,
        guardian_name=None,
        guardian_contact=None,
        additional_information=None,
        deleted_at=None,
    )
    defaults.update(overrides)
    return Student(**defaults)


def student_op(
    student,
    operation="create",
    changed_fields=None,
    base_version=0,
    op_id=None,
    sync_id=None,
):
    payload = serialize_entity("student", student)
    if changed_fields is None:
        changed_fields = list(payload.keys())
    return {
        "op_id": op_id or new_sync_id(),
        "entity_type": "student",
        "entity_sync_id": sync_id or student.sync_id,
        "operation": operation,
        "base_version": base_version,
        "payload": payload,
        "changed_fields": changed_fields,
    }


class SyncOutboxTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_engine()
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.env = mock.patch.dict(
            os.environ,
            {
                "APP_ROLE": "office",
                "SYNC_ENABLED": "false",
                "SYNC_SITE_ID": "office_a",
            },
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.engine.dispose()

    def test_create_update_delete_coalesce_into_one_operation(self):
        db = self.Session()
        student = make_student(sync_id=new_sync_id())
        db.add(student)
        record_change(db, "student", student, "create", is_new=True)
        db.commit()
        self.assertEqual(len(db.scalars(select(SyncChange)).all()), 1)
        first = db.scalars(select(SyncChange)).one()
        self.assertEqual(first.operation, "create")
        self.assertEqual(first.status, "pending")
        self.assertEqual(first.base_version, 0)

        previous = serialize_entity("student", student)
        student.telephone_number = "0771111111"
        student.updated_at = utcnow()
        record_change(db, "student", student, "update", previous=previous)
        previous = serialize_entity("student", student)
        student.address = "Colombo"
        student.updated_at = utcnow()
        record_change(db, "student", student, "update", previous=previous)
        db.commit()
        changes = db.scalars(select(SyncChange)).all()
        self.assertEqual(len(changes), 1)
        change = changes[0]
        self.assertEqual(change.operation, "create")
        self.assertIn("telephone_number", change.changed_fields)
        self.assertIn("address", change.changed_fields)
        self.assertEqual(change.payload["telephone_number"], "0771111111")
        self.assertEqual(change.payload["address"], "Colombo")

        previous = serialize_entity("student", student)
        student.deleted_at = utcnow()
        student.updated_at = utcnow()
        record_change(db, "student", student, "delete", previous=previous)
        db.commit()
        changes = db.scalars(select(SyncChange)).all()
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0].operation, "delete")
        self.assertIn("deleted_at", changes[0].changed_fields)

    def test_disjoint_remote_change_is_merged_and_rebased(self):
        db = self.Session()
        sync_id = new_sync_id()
        student = make_student(sync_id=sync_id, version=1)
        db.add(student)
        db.commit()

        # Local edits the phone number (pending, base version 1).
        previous = serialize_entity("student", student)
        student.telephone_number = "0772222222"
        student.updated_at = utcnow()
        record_change(db, "student", student, "update", previous=previous)
        db.commit()
        pending = db.scalars(select(SyncChange)).one()
        self.assertEqual(pending.base_version, 1)

        # Another site edits the address at version 2.
        remote = make_student(
            sync_id=sync_id,
            version=2,
            telephone_number="0770000001",
            address="Galle",
            full_name="Nimal Bandara",
        )
        remote.updated_at = utcnow()
        outcome = apply_central_change(
            db,
            {
                "seq": 10,
                "entity_type": "student",
                "entity_sync_id": sync_id,
                "operation": "update",
                "payload": serialize_entity("student", remote),
                "changed_fields": ["address", "full_name"],
                "version": 2,
                "origin_site_id": "office_b",
            },
        )
        db.commit()
        self.assertEqual(outcome, "merged_rebased")
        db.refresh(student)
        self.assertEqual(student.telephone_number, "0772222222")
        self.assertEqual(student.address, "Galle")
        self.assertEqual(student.full_name, "Nimal Bandara")
        self.assertEqual(student.version, 2)
        db.refresh(pending)
        self.assertEqual(pending.status, "pending")
        self.assertEqual(pending.base_version, 2)
        self.assertEqual(pending.changed_fields, ["telephone_number"])
        self.assertEqual(pending.payload["address"], "Galle")
        self.assertEqual(pending.payload["telephone_number"], "0772222222")
        self.assertEqual(len(db.scalars(select(SyncConflict)).all()), 0)

    def test_overlapping_remote_change_creates_conflict_without_overwrite(self):
        db = self.Session()
        sync_id = new_sync_id()
        student = make_student(sync_id=sync_id, version=1)
        db.add(student)
        db.commit()
        previous = serialize_entity("student", student)
        student.telephone_number = "0772222222"
        student.updated_at = utcnow()
        record_change(db, "student", student, "update", previous=previous)
        db.commit()
        pending = db.scalars(select(SyncChange)).one()

        remote = make_student(
            sync_id=sync_id,
            version=2,
            telephone_number="0773333333",
        )
        outcome = apply_central_change(
            db,
            {
                "seq": 11,
                "entity_type": "student",
                "entity_sync_id": sync_id,
                "operation": "update",
                "payload": serialize_entity("student", remote),
                "changed_fields": ["telephone_number"],
                "version": 2,
                "origin_site_id": "office_b",
            },
        )
        db.commit()
        self.assertEqual(outcome, "conflict")
        db.refresh(student)
        db.refresh(pending)
        conflict = db.scalars(select(SyncConflict)).one()
        self.assertEqual(student.telephone_number, "0772222222")
        self.assertEqual(pending.status, "conflicted")
        self.assertEqual(conflict.status, "open")
        self.assertEqual(conflict.remote_payload["telephone_number"], "0773333333")
        self.assertEqual(conflict.local_payload["telephone_number"], "0772222222")

        resolve_conflict(db, conflict, "remote", "admin@example.com")
        db.commit()
        db.refresh(student)
        db.refresh(pending)
        self.assertEqual(student.telephone_number, "0773333333")
        self.assertEqual(student.version, 2)
        self.assertEqual(pending.status, "cancelled")
        self.assertEqual(conflict.status, "resolved")
        self.assertEqual(conflict.resolution, "remote")

    def test_resolving_local_creates_new_operation_based_on_remote_version(self):
        db = self.Session()
        sync_id = new_sync_id()
        student = make_student(sync_id=sync_id, version=1)
        db.add(student)
        db.commit()
        previous = serialize_entity("student", student)
        student.full_name = "Local Name"
        student.normalized_name = "local name"
        student.updated_at = utcnow()
        record_change(db, "student", student, "update", previous=previous)
        db.commit()
        remote = make_student(sync_id=sync_id, version=2, full_name="Remote Name", normalized_name="remote name")
        apply_central_change(
            db,
            {
                "seq": 12,
                "entity_type": "student",
                "entity_sync_id": sync_id,
                "operation": "update",
                "payload": serialize_entity("student", remote),
                "changed_fields": ["full_name", "normalized_name"],
                "version": 2,
                "origin_site_id": "office_b",
            },
        )
        db.commit()
        conflict = db.scalars(select(SyncConflict)).one()
        resolve_conflict(db, conflict, "local", "admin@example.com")
        db.commit()
        active = db.scalars(
            select(SyncChange).where(
                SyncChange.entity_sync_id == sync_id,
                SyncChange.status == "pending",
            )
        ).all()
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0].base_version, 2)
        self.assertEqual(active[0].operation, "update")
        self.assertEqual(active[0].payload["full_name"], "Local Name")
        self.assertEqual(conflict.resolution, "local")
        self.assertEqual(len(db.scalars(select(SyncChange).where(SyncChange.status == "conflicted")).all()), 0)

    def test_delete_versus_update_conflict_and_revival(self):
        db = self.Session()
        sync_id = new_sync_id()
        student = make_student(sync_id=sync_id, version=1)
        db.add(student)
        db.commit()
        previous = serialize_entity("student", student)
        student.telephone_number = "0774444444"
        student.updated_at = utcnow()
        record_change(db, "student", student, "update", previous=previous)
        db.commit()
        remote = make_student(sync_id=sync_id, version=2, deleted_at=utcnow())
        outcome = apply_central_change(
            db,
            {
                "seq": 13,
                "entity_type": "student",
                "entity_sync_id": sync_id,
                "operation": "delete",
                "payload": serialize_entity("student", remote),
                "changed_fields": ["deleted_at"],
                "version": 2,
                "origin_site_id": "office_b",
            },
        )
        db.commit()
        self.assertEqual(outcome, "conflict")
        db.refresh(student)
        self.assertIsNone(student.deleted_at)
        conflict = db.scalars(select(SyncConflict)).one()
        self.assertEqual(conflict.remote_operation, "delete")
        resolve_conflict(db, conflict, "local", "admin@example.com")
        db.commit()
        new_op = db.scalars(
            select(SyncChange).where(SyncChange.status == "pending")
        ).one()
        self.assertEqual(new_op.operation, "update")
        self.assertIn("deleted_at", new_op.changed_fields)
        self.assertIsNone(new_op.payload["deleted_at"])
        self.assertEqual(new_op.base_version, 2)

        # Apply the manual revival through a real central processor.
        central_engine = make_engine()
        CentralSession = sessionmaker(bind=central_engine, expire_on_commit=False)
        cdb = CentralSession()
        c_student = make_student(sync_id=sync_id, version=2, deleted_at=utcnow(), telephone_number="0770000001")
        cdb.add(c_student)
        cdb.commit()
        result = process_push_op(
            cdb,
            "office_a",
            {
                "op_id": new_op.op_id,
                "entity_type": "student",
                "entity_sync_id": sync_id,
                "operation": "update",
                "base_version": 2,
                "payload": new_op.payload,
                "changed_fields": new_op.changed_fields,
            },
        )
        self.assertEqual(result["status"], "accepted")
        self.assertIsNone(c_student.deleted_at)
        self.assertEqual(c_student.telephone_number, "0774444444")
        self.assertEqual(c_student.version, 3)
        cdb.close()
        central_engine.dispose()
        db.close()


class CentralProcessorTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_engine()
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.env = mock.patch.dict(os.environ, {"APP_ROLE": "central"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.engine.dispose()

    def test_idempotent_push_and_disjoint_merge_and_conflict(self):
        db = self.Session()
        sync_id = new_sync_id()
        transient = make_student(sync_id=sync_id)
        op = student_op(transient, operation="create", changed_fields=list(serialize_entity("student", transient).keys()))
        first = process_push_op(db, "site_a", op)
        self.assertEqual(first["status"], "accepted")
        self.assertEqual(first["new_version"], 1)
        # Retry same op_id returns the stored result without another log row.
        second = process_push_op(db, "site_a", op)
        self.assertEqual(first, second)
        self.assertEqual(db.scalar(select(func.count()).select_from(Student)), 1)
        self.assertEqual(db.scalar(select(func.count()).select_from(SyncChangeLog)), 1)

        # Malformed payload is rejected and does not change data.
        bad = dict(op)
        bad["op_id"] = new_sync_id()
        bad["payload"] = {"full_name": "Broken"}
        bad_result = process_push_op(db, "site_a", bad)
        self.assertEqual(bad_result["status"], "error")
        self.assertEqual(bad_result["code"], "invalid_operation")

        # Site B updates address at base version 1.
        update_address = dict(op)
        update_address["op_id"] = new_sync_id()
        update_address["operation"] = "update"
        update_address["base_version"] = 1
        update_address["payload"] = dict(transient_payload := serialize_entity("student", transient), address="Galle")
        update_address["changed_fields"] = ["address"]
        result_b = process_push_op(db, "site_b", update_address)
        self.assertEqual(result_b["status"], "accepted")
        self.assertEqual(result_b["new_version"], 2)

        # Site A changes telephone at stale base version 1: disjoint -> merged.
        update_phone = dict(op)
        update_phone["op_id"] = new_sync_id()
        update_phone["operation"] = "update"
        update_phone["base_version"] = 1
        update_phone["payload"] = dict(serialize_entity("student", transient), telephone_number="0775555555")
        update_phone["changed_fields"] = ["telephone_number"]
        result_a = process_push_op(db, "site_a", update_phone)
        self.assertEqual(result_a["status"], "accepted")
        self.assertEqual(result_a["new_version"], 3)
        self.assertEqual(result_a["changed_fields"], ["telephone_number"])
        self.assertEqual(result_a["canonical_payload"]["address"], "Galle")
        self.assertEqual(result_a["canonical_payload"]["telephone_number"], "0775555555")

        # Overlapping stale edit creates a central conflict, not an overwrite.
        conflict_op = dict(op)
        conflict_op["op_id"] = new_sync_id()
        conflict_op["operation"] = "update"
        conflict_op["base_version"] = 2
        conflict_op["payload"] = dict(serialize_entity("student", transient), telephone_number="0776666666")
        conflict_op["changed_fields"] = ["telephone_number"]
        conflict_result = process_push_op(db, "site_b", conflict_op)
        self.assertEqual(conflict_result["status"], "conflict")
        self.assertEqual(conflict_result["remote_version"], 3)
        self.assertEqual(conflict_result["remote_payload"]["telephone_number"], "0775555555")
        self.assertEqual(conflict_result["remote_changed_fields"], ["telephone_number"])
        self.assertEqual(db.scalar(select(func.count()).select_from(SyncConflict).where(SyncConflict.status == "open")), 1)
        student = db.scalars(select(Student)).one()
        self.assertEqual(student.telephone_number, "0775555555")
        db.close()

    def test_push_delete_conflicts_with_concurrent_update(self):
        db = self.Session()
        sync_id = new_sync_id()
        transient = make_student(sync_id=sync_id)
        create_op = student_op(transient, operation="create")
        process_push_op(db, "site_a", create_op)
        update_op = dict(create_op)
        update_op["op_id"] = new_sync_id()
        update_op["operation"] = "update"
        update_op["base_version"] = 1
        update_op["payload"] = dict(serialize_entity("student", transient), address="Matara")
        update_op["changed_fields"] = ["address"]
        process_push_op(db, "site_b", update_op)
        delete_op = dict(create_op)
        delete_op["op_id"] = new_sync_id()
        delete_op["operation"] = "delete"
        delete_op["base_version"] = 1
        delete_payload = dict(serialize_entity("student", transient), deleted_at="2026-12-19T00:00:00Z")
        delete_op["payload"] = delete_payload
        delete_op["changed_fields"] = ["deleted_at"]
        result = process_push_op(db, "site_a", delete_op)
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(result["remote_operation"], "update")
        student = db.scalars(select(Student)).one()
        self.assertIsNone(student.deleted_at)
        self.assertEqual(student.version, 2)
        db.close()

    def test_central_direct_changes_are_logged_for_offices(self):
        db = self.Session()
        student = make_student(sync_id=new_sync_id())
        db.add(student)
        record_change(db, "student", student, "create", is_new=True)
        db.commit()
        self.assertEqual(student.version, 1)
        self.assertEqual(len(db.scalars(select(SyncChangeLog)).all()), 1)
        self.assertEqual(len(db.scalars(select(SyncChange)).all()), 0)

        previous = serialize_entity("student", student)
        student.address = "Nuwara Eliya"
        student.updated_at = utcnow()
        record_change(db, "student", student, "update", previous=previous)
        db.commit()
        self.assertEqual(student.version, 2)
        rows = db.scalars(select(SyncChangeLog).order_by(SyncChangeLog.seq.asc())).all()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1].changed_fields, ["address"])
        self.assertEqual(rows[1].origin_site_id, "central")
        pulled = pull_changes(db, 0)
        self.assertEqual(len(pulled["changes"]), 2)
        self.assertEqual(pulled["next_cursor"], rows[-1].seq)
        db.close()

    def test_user_payload_never_syncs_token_version(self):
        db = self.Session()
        user = User(
            email="staff@example.com",
            hashed_password="hash-value",
            role="staff",
            is_active=True,
            token_version=7,
            sync_id=new_sync_id(),
            version=1,
        )
        db.add(user)
        db.commit()
        payload = serialize_entity("user", user)
        self.assertNotIn("token_version", payload)
        self.assertEqual(payload["email"], "staff@example.com")
        db.close()


class AdmissionLeaseUnitTests(unittest.TestCase):
    def setUp(self):
        self.engine = make_engine()
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)

    def tearDown(self):
        self.engine.dispose()

    def test_central_allocates_blocks_above_min_suffix(self):
        db = self.Session()
        start, end = allocate_central_block(db, 2026, 1000, min_suffix=0)
        self.assertEqual((start, end), (1, 1000))
        start2, end2 = allocate_central_block(db, 2027, 500, min_suffix=250)
        self.assertEqual((start2, end2), (251, 750))
        start3, end3 = allocate_central_block(db, 2026, 1000, min_suffix=0)
        self.assertEqual((start3, end3), (1001, 2000))
        db.commit()
        db.close()

    def test_office_uses_leased_blocks_and_fails_clearly_offline(self):
        engine = make_engine()
        Session = sessionmaker(bind=engine, expire_on_commit=False)
        env = mock.patch.dict(
            os.environ,
            {
                "APP_ROLE": "office",
                "SYNC_ENABLED": "true",
                "SYNC_SITE_ID": "office_a",
                "SYNC_SITE_TOKEN": "token",
                "SYNC_CENTRAL_URL": "https://central.example.com",
                "ADMISSION_LEASE_SIZE": "10",
            },
        )
        with env:
            db = Session()
            with mock.patch(
                "sync_client.CentralClient.request_admission_block",
                return_value={"block_start": 1, "block_end": 10},
            ) as mocked:
                self.assertEqual(reserve_admission_numbers(db, 2026, 1), 1)
                self.assertEqual(reserve_admission_numbers(db, 2026, 2), 2)
                db.commit()
                self.assertEqual(mocked.call_count, 1)
            lease = db.get(AdmissionLease, 2026)
            self.assertEqual(lease.block_start, 1)
            self.assertEqual(lease.block_end, 10)
            self.assertEqual(lease.next_suffix, 4)

            # Exhaust the local block while offline.
            lease.next_suffix = 11
            db.commit()
            from sync_client import SyncTransportError

            with mock.patch(
                "sync_client.CentralClient.request_admission_block",
                side_effect=SyncTransportError("offline"),
            ):
                with self.assertRaises(AdmissionNumberUnavailable) as raised:
                    reserve_admission_numbers(db, 2026, 1)
                self.assertIn("connect to the internet", str(raised.exception))
                self.assertIn("No student record was saved", str(raised.exception))
            db.close()

        # Standalone mode keeps the original local sequence behaviour.
        with mock.patch.dict(os.environ, {"APP_ROLE": "office", "SYNC_ENABLED": "false"}):
            db = Session()
            self.assertEqual(reserve_admission_numbers(db, 2025, 1), 1)
            self.assertEqual(reserve_admission_numbers(db, 2025, 2), 2)
            db.commit()
            sequence = db.get(AdmissionSequence, 2025)
            self.assertEqual(sequence.last_number, 3)
            db.close()
        engine.dispose()

    def test_office_max_existing_suffix_is_respected_before_leasing(self):
        engine = make_engine()
        Session = sessionmaker(bind=engine, expire_on_commit=False)
        env = mock.patch.dict(
            os.environ,
            {
                "APP_ROLE": "office",
                "SYNC_ENABLED": "true",
                "SYNC_SITE_ID": "office_a",
                "SYNC_SITE_TOKEN": "token",
                "SYNC_CENTRAL_URL": "https://central.example.com",
                "ADMISSION_LEASE_SIZE": "10",
            },
        )
        with env:
            db = Session()
            db.add(make_student(admission_number="2026042", sync_id=new_sync_id()))
            db.commit()
            captured = {}

            def fake_block(self, year, block_size, min_suffix):
                captured["min_suffix"] = min_suffix
                return {"block_start": min_suffix + 1, "block_end": min_suffix + block_size}

            with mock.patch(
                "sync_client.CentralClient.request_admission_block", fake_block
            ):
                self.assertEqual(reserve_admission_numbers(db, 2026, 1), 43)
                db.commit()
            self.assertEqual(captured["min_suffix"], 42)
            db.close()
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
