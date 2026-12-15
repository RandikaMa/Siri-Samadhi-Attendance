from datetime import date, datetime, timezone

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_serializer,
    field_validator,
)

class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value


# API එකට එන login data එක validate කරනවා.
class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class UserResponse(BaseModel):
    id: int
    email: EmailStr
    role: str = "admin"
    is_active: bool = True

    model_config = ConfigDict(from_attributes=True)

class TokenResponse(BaseModel):
    access_token:str
    token_type:str="bearer"


# ---------------------------------------------------------------------------
# Student schemas
# ---------------------------------------------------------------------------

_OPTIONAL_TEXT_FIELDS = (
    "address",
    "telephone_number",
    "email",
    "gender",
    "guardian_name",
    "guardian_contact",
    "additional_information",
)


class StudentBase(BaseModel):
    full_name: str = Field(min_length=1, max_length=255)
    admission_date: date
    date_of_birth: date
    address: str | None = Field(default=None, max_length=1000)
    telephone_number: str | None = Field(default=None, max_length=30)
    email: EmailStr | None = None
    gender: str | None = Field(default=None, max_length=20)
    guardian_name: str | None = Field(default=None, max_length=255)
    guardian_contact: str | None = Field(default=None, max_length=50)
    additional_information: str | None = Field(default=None, max_length=5000)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Full name is required")
        return cleaned

    @field_validator(*_OPTIONAL_TEXT_FIELDS, mode="before")
    @classmethod
    def blank_strings_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value

    @field_validator("date_of_birth")
    @classmethod
    def validate_date_of_birth(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("Date of birth cannot be in the future")
        return value


class StudentCreate(StudentBase):
    # Set to true by the administrator after reviewing a potential duplicate.
    confirm_duplicate: bool = False


class StudentUpdate(StudentBase):
    confirm_duplicate: bool = False


class StudentResponse(StudentBase):
    id: int
    admission_number: str
    normalized_name: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("created_at", "updated_at")
    def serialize_utc(self, value: datetime) -> str:
        """Emit an explicit UTC offset so clients do not parse these as local."""
        aware = (
            value.replace(tzinfo=timezone.utc)
            if value.tzinfo is None
            else value.astimezone(timezone.utc)
        )
        return aware.isoformat()


class StudentDuplicateMatch(BaseModel):
    id: int
    admission_number: str
    full_name: str
    date_of_birth: date
    admission_date: date
    telephone_number: str | None = None
    email: EmailStr | None = None

    model_config = ConfigDict(from_attributes=True)


class DuplicateCheckResponse(BaseModel):
    is_duplicate: bool
    message: str | None = None
    matches: list[StudentDuplicateMatch] = Field(default_factory=list)


class StudentImportRow(BaseModel):
    row: int
    admission_number: str | None = None
    full_name: str | None = None
    message: str | None = None


class StudentImportResponse(BaseModel):
    imported: int
    failed: int
    skipped_duplicates: int
    total_rows: int
    rows: list[StudentImportRow]
    errors: list[StudentImportRow]
    duplicates: list[StudentImportRow]


class StudentListResponse(BaseModel):
    items: list[StudentResponse]
    total: int
    total_students: int
    page: int
    page_size: int
    pages: int
    admission_years: list[int]


class StudentSummaryResponse(BaseModel):
    total_students: int
    admitted_this_year: int
    latest_admission_number: str | None = None
    recent: list[StudentResponse]