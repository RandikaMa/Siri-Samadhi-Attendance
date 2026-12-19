"""Student management API endpoints."""

import csv
import io
from datetime import date
from math import ceil

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import extract, func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from database import get_db
from models import Student, User, utcnow
from schemas import (
    DuplicateCheckResponse,
    StudentCreate,
    StudentDuplicateMatch,
    StudentImportResponse,
    StudentListResponse,
    StudentResponse,
    StudentSummaryResponse,
    StudentUpdate,
)
from security import get_current_user
from student_service import (
    DUPLICATE_MESSAGE,
    AdmissionNumberUnavailable,
    escape_like,
    find_duplicates,
    generate_admission_number,
    normalize_name,
)
from sync_service import record_change, serialize_entity
from student_import import (
    ImportFileError,
    MAX_FILE_BYTES,
    TEMPLATE_HEADERS,
    import_students,
)

router = APIRouter(
    prefix="/api/students",
    tags=["students"],
    dependencies=[Depends(get_current_user)],
)

SORT_COLUMNS = {
    "admission_number": Student.admission_number,
    "full_name": Student.full_name,
    "date_of_birth": Student.date_of_birth,
    "admission_date": Student.admission_date,
    "created_at": Student.created_at,
}


@router.get("/import-template")
def import_template():
    """Download a sample CSV template for bulk imports."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(TEMPLATE_HEADERS)
    writer.writerow(
        [
            "Nimal Perera",
            "2012-05-10",
            "2013-08-01",
            "123 Flower Road, Kandy",
            "0771234567",
            "nimal@example.com",
            "male",
            "Anura Perera",
            "0771234568",
            "Replace or delete this sample row",
        ]
    )
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="students_import_template.csv"'
        },
    )


@router.post("/import", response_model=StudentImportResponse)
async def import_students_endpoint(
    file: UploadFile = File(...),
    allow_duplicates: bool = Form(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Bulk-import students from a .csv or .xlsx file."""
    _require_admin_confirm_duplicate(allow_duplicates, current_user)

    try:
        # Read in bounded chunks so an oversized upload cannot exhaust memory.
        chunks = bytearray()
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) > MAX_FILE_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="The file is too large (maximum 5 MB).",
                )

        try:
            result = await run_in_threadpool(
                import_students,
                db,
                file.filename or "upload",
                bytes(chunks),
                allow_duplicates=allow_duplicates,
            )
        except ImportFileError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except AdmissionNumberUnavailable as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        return result
    finally:
        await file.close()


def _require_admin_confirm_duplicate(
    confirm_duplicate: bool,
    current_user: User,
) -> None:
    """Only administrators may override a potential-duplicate warning."""
    if confirm_duplicate and current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Only an administrator can proceed with a potential "
                "duplicate. Please ask an administrator to review the record."
            ),
        )


def _get_active_student(db: Session, student_id: int) -> Student:
    student = db.scalar(
        select(Student).where(
            Student.id == student_id,
            Student.deleted_at.is_(None),
        )
    )
    if student is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found",
        )
    return student


def _duplicate_error(matches: list[Student]) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "potential_duplicate",
            "message": DUPLICATE_MESSAGE,
            "matches": [
                StudentDuplicateMatch.model_validate(match).model_dump(
                    mode="json"
                )
                for match in matches
            ],
        },
    )


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The student record conflicts with an existing record. "
                "Please try again."
            ),
        )
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The student record could not be saved. Please try again.",
        )


@router.get("/check-duplicate", response_model=DuplicateCheckResponse)
def check_duplicate(
    full_name: str = Query(..., min_length=1, max_length=255),
    date_of_birth: date = Query(...),
    exclude_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
):
    """Check whether an active student already has the same name and DOB."""
    matches = find_duplicates(
        db,
        full_name=full_name,
        date_of_birth=date_of_birth,
        exclude_student_id=exclude_id,
    )

    return DuplicateCheckResponse(
        is_duplicate=bool(matches),
        message=DUPLICATE_MESSAGE if matches else None,
        matches=matches,
    )


@router.get("/summary", response_model=StudentSummaryResponse)
def student_summary(
    year: int | None = Query(default=None, ge=1900, le=9999),
    db: Session = Depends(get_db),
):
    """Return dashboard totals, latest admission and recent students."""
    active = Student.deleted_at.is_(None)
    target_year = year if year is not None else date.today().year

    total_students = (
        db.scalar(select(func.count()).select_from(Student).where(active)) or 0
    )
    admitted_this_year = (
        db.scalar(
            select(func.count())
            .select_from(Student)
            .where(
                active,
                Student.admission_date >= date(target_year, 1, 1),
                Student.admission_date < date(target_year + 1, 1, 1),
            )
        )
        or 0
    )
    recent = list(
        db.scalars(
            select(Student)
            .where(active)
            .order_by(Student.created_at.desc(), Student.id.desc())
            .limit(5)
        ).all()
    )

    return StudentSummaryResponse(
        total_students=total_students,
        admitted_this_year=admitted_this_year,
        latest_admission_number=(
            recent[0].admission_number if recent else None
        ),
        recent=recent,
    )


@router.get("", response_model=StudentListResponse)
def list_students(
    search: str | None = Query(default=None, max_length=255),
    admission_year: int | None = Query(default=None, ge=1900, le=9999),
    sort_by: str = Query(
        default="created_at",
        pattern="^(admission_number|full_name|date_of_birth|admission_date|created_at)$",
    ),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    filters = [Student.deleted_at.is_(None)]

    if search and search.strip():
        search_value = search.strip()
        name_pattern = f"%{escape_like(normalize_name(search_value))}%"
        number_pattern = f"%{escape_like(search_value)}%"
        filters.append(
            or_(
                Student.admission_number.like(
                    number_pattern, escape="\\"
                ),
                Student.normalized_name.like(name_pattern, escape="\\"),
            )
        )

    if admission_year is not None:
        filters.append(
            Student.admission_date >= date(admission_year, 1, 1)
        )
        filters.append(
            Student.admission_date < date(admission_year + 1, 1, 1)
        )

    total = (
        db.scalar(
            select(func.count()).select_from(Student).where(*filters)
        )
        or 0
    )
    total_students = (
        db.scalar(
            select(func.count())
            .select_from(Student)
            .where(Student.deleted_at.is_(None))
        )
        or 0
    )

    sort_column = SORT_COLUMNS[sort_by]
    order_expression = (
        sort_column.asc() if sort_order == "asc" else sort_column.desc()
    )

    items = db.scalars(
        select(Student)
        .where(*filters)
        .order_by(order_expression, Student.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    year_expression = extract("year", Student.admission_date)
    admission_years = [
        int(year)
        for year in db.scalars(
            select(year_expression)
            .where(Student.deleted_at.is_(None))
            .distinct()
            .order_by(year_expression.desc())
        ).all()
        if year is not None
    ]

    return StudentListResponse(
        items=list(items),
        total=total,
        total_students=total_students,
        page=page,
        page_size=page_size,
        pages=max(1, ceil(total / page_size)) if total else 0,
        admission_years=admission_years,
    )


@router.post(
    "",
    response_model=StudentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_student(
    data: StudentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_admin_confirm_duplicate(data.confirm_duplicate, current_user)

    duplicates = find_duplicates(
        db,
        full_name=data.full_name,
        date_of_birth=data.date_of_birth,
    )
    if duplicates and not data.confirm_duplicate:
        raise _duplicate_error(duplicates)

    try:
        admission_number = generate_admission_number(db, data.admission_date)
    except AdmissionNumberUnavailable as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    now = utcnow()
    student = Student(
        admission_number=admission_number,
        normalized_name=normalize_name(data.full_name),
        created_at=now,
        updated_at=now,
        **data.model_dump(exclude={"confirm_duplicate"}),
    )

    db.add(student)
    record_change(db, "student", student, "create", is_new=True)
    _commit(db)
    db.refresh(student)

    return student


@router.get("/{student_id}", response_model=StudentResponse)
def get_student(
    student_id: int,
    db: Session = Depends(get_db),
):
    return _get_active_student(db, student_id)


@router.put("/{student_id}", response_model=StudentResponse)
def update_student(
    student_id: int,
    data: StudentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_admin_confirm_duplicate(data.confirm_duplicate, current_user)

    student = _get_active_student(db, student_id)
    previous = serialize_entity("student", student)

    duplicates = find_duplicates(
        db,
        full_name=data.full_name,
        date_of_birth=data.date_of_birth,
        exclude_student_id=student.id,
    )
    if duplicates and not data.confirm_duplicate:
        raise _duplicate_error(duplicates)

    # The admission number is intentionally never updated.
    for field, value in data.model_dump(
        exclude={"confirm_duplicate"}
    ).items():
        setattr(student, field, value)

    student.normalized_name = normalize_name(data.full_name)
    student.updated_at = utcnow()
    record_change(db, "student", student, "update", previous=previous)

    _commit(db)
    db.refresh(student)

    return student


@router.delete(
    "/{student_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_student(
    student_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an administrator can delete a student record.",
        )

    student = _get_active_student(db, student_id)
    previous = serialize_entity("student", student)
    student.deleted_at = utcnow()
    student.updated_at = utcnow()
    record_change(db, "student", student, "delete", previous=previous)

    _commit(db)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
