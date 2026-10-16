from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from database import Base

class User(Base):
    # Database table එකේ නම
    __tablename__ = "users" 

    id: Mapped[int] = mapped_column(
        primary_key = True,
        index=True
    )

    email: Mapped[str] = mapped_column(
        String(256),
        unique=True,
        index=True,
        nullable=False,
    )

    hashed_password: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )