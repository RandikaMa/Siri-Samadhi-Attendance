import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv()

#Database connection details .env file එකෙන් ලබාගන්නවා.
DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set (check backend/.env)")

#SQLAlchemy සහ MySQL අතර connection එක කළමනාකරණය කරනවා.
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=3600,
)

#Database queries සහ transactions සිදු කරන session එකක් නිර්මාණය කරනවා.
sessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False
)

class Base(DeclarativeBase):
    pass

#FastAPI endpoint එකකට database session එක ලබාදී වැඩ අවසන් වූ විට එය close කරනවා.
def get_db():
    db = sessionLocal()

    try:
        yield db
    finally:
        db.close()
