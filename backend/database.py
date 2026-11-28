"""SQLite connection and table schemas (Step 1).

Tables: Users, Documents, Topics, QuizAttempts, RevisionPlans.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    create_engine,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = BASE_DIR / "storage"
UPLOADS_DIR = STORAGE_DIR / "uploads"
CHROMA_DIR = STORAGE_DIR / "chroma_db"
DB_PATH = STORAGE_DIR / "study_app.db"

for _d in (STORAGE_DIR, UPLOADS_DIR, CHROMA_DIR):
    _d.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    f"sqlite:///{DB_PATH.as_posix()}",
    connect_args={"check_same_thread": False},  # needed for FastAPI threads
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()

# Document categories accepted on upload (Step 2). One source of truth so
# ingestion, retrieval filters and the UI all use the same strings.
DOC_TYPE_SYLLABUS = "Syllabus"
DOC_TYPE_STUDY_MATERIAL = "Study Material"
DOC_TYPE_PAST_PAPERS = "Past Papers"
DOC_TYPES = (DOC_TYPE_SYLLABUS, DOC_TYPE_STUDY_MATERIAL, DOC_TYPE_PAST_PAPERS)


def _now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    name = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now)

    documents = relationship("Document", back_populates="user", cascade="all, delete-orphan")
    topics = relationship("Topic", back_populates="user", cascade="all, delete-orphan")
    quiz_attempts = relationship("QuizAttempt", back_populates="user", cascade="all, delete-orphan")
    revision_plans = relationship("RevisionPlan", back_populates="user", cascade="all, delete-orphan")


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    filename = Column(String, nullable=False)
    doc_type = Column(String, nullable=False)  # one of DOC_TYPES
    file_path = Column(String, nullable=False)
    page_count = Column(Integer, default=0)
    chunk_count = Column(Integer, default=0)
    uploaded_at = Column(DateTime(timezone=True), default=_now)

    user = relationship("User", back_populates="documents")


class Topic(Base):
    """Syllabus topic map (Step 3). Subtopics point at their parent topic."""

    __tablename__ = "topics"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey("topics.id"), nullable=True)
    name = Column(String, nullable=False)
    past_paper_frequency = Column(Integer, default=0)
    past_questions = Column(JSON, default=list)  # past-paper questions mapped here
    order_index = Column(Integer, default=0)     # syllabus order
    created_at = Column(DateTime(timezone=True), default=_now)

    user = relationship("User", back_populates="topics")
    subtopics = relationship("Topic", cascade="all, delete-orphan")


class QuizAttempt(Base):
    """One diagnostic quiz attempt (Step 5) and its per-topic results (Step 6)."""

    __tablename__ = "quiz_attempts"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    attempt_number = Column(Integer, nullable=False)
    questions = Column(JSON, default=list)       # generated questions with citations
    answers = Column(JSON, default=list)         # student answers + evaluation
    topic_results = Column(JSON, default=dict)   # gap report for this attempt
    score_pct = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), default=_now)
    submitted_at = Column(DateTime(timezone=True), nullable=True)

    user = relationship("User", back_populates="quiz_attempts")


class RevisionPlan(Base):
    """Adaptive revision plan (Step 7), regenerated after each attempt."""

    __tablename__ = "revision_plans"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    quiz_attempt_id = Column(Integer, ForeignKey("quiz_attempts.id"), nullable=True)
    days_available = Column(Integer, nullable=False)
    hours_per_day = Column(Float, nullable=False)
    plan = Column(JSON, default=list)  # day-by-day schedule
    created_at = Column(DateTime(timezone=True), default=_now)

    user = relationship("User", back_populates="revision_plans")


def init_db():
    Base.metadata.create_all(bind=engine)
    _add_missing_columns()


def _add_missing_columns():
    """create_all() never alters existing tables, so add columns introduced in
    later steps to a database created by an earlier version."""
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {row[1] for row in conn.exec_driver_sql(f'PRAGMA table_info("{table.name}")')}
            for column in table.columns:
                if column.name not in existing:
                    col_type = column.type.compile(engine.dialect)
                    conn.exec_driver_sql(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {col_type}')


def get_db():
    """FastAPI dependency that yields a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- Password hashing (standard library PBKDF2-SHA256) ---
_PBKDF2_ITERATIONS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _PBKDF2_ITERATIONS)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt, expected = stored.split("$", 1)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _PBKDF2_ITERATIONS)
    return hmac.compare_digest(digest.hex(), expected)
