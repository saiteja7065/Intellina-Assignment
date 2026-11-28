"""FastAPI entry point and route definitions.

Run from the backend folder:  uvicorn main:app --reload
"""
import re
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from database import (
    BASE_DIR,
    DOC_TYPES,
    UPLOADS_DIR,
    Document,
    QuizAttempt,
    User,
    get_db,
    verify_password,
)
from models import (
    AskRequest,
    DocumentOut,
    GroundedAnswerOut,
    LoginRequest,
    LoginResponse,
    PlanRequest,
    QuizGenerateRequest,
    QuizSubmitRequest,
    RetrievedChunkOut,
    RetrieveRequest,
    TopicMapOut,
)
from seed_demo import seed_demo_user

load_dotenv(BASE_DIR / ".env")

# Imported after load_dotenv so GEMINI_API_KEY is available.
from ingestion import index_document, remove_document_chunks  # noqa: E402
from diagnostic import (  # noqa: E402
    build_topic_map,
    generate_quiz,
    build_revision_plan,
    get_current_plan,
    get_gap_report,
    get_progress,
    plan_out,
    get_topic_map,
    public_quiz,
    quiz_result,
    submit_quiz,
)
from rag_engine import AIQuotaError, grounded_answer, retrieve_topic_context  # noqa: E402

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
ALLOWED_SUFFIXES = (".pdf", ".txt")


def ai_failure(exc: Exception, what: str) -> HTTPException:
    """Turn an AI/service error into a clean HTTP error for the UI."""
    if isinstance(exc, AIQuotaError):
        return HTTPException(status_code=429, detail=str(exc))
    return HTTPException(status_code=502, detail=f"{what}: {exc}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed_demo_user()  # creates tables + demo login if missing
    yield


app = FastAPI(title="GapFinder AI", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # Vite dev server
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_current_user(x_user_id: int | None = Header(None), db: Session = Depends(get_db)) -> User:
    """The frontend sends the user ID returned by /api/login in the X-User-Id header."""
    user = db.get(User, x_user_id) if x_user_id is not None else None
    if user is None:
        raise HTTPException(status_code=401, detail="Not logged in")
    return user


@app.get("/api/health")
def health():
    return {"status": "ok"}


# ------------------------------------------------------------------ auth --

@app.post("/api/login", response_model=LoginResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter_by(email=body.email.strip().lower()).first()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return LoginResponse(user_id=user.id, email=user.email, name=user.name)


# ------------------------------------------------------- documents (Step 2) --

@app.get("/api/doc-types")
def doc_types():
    return list(DOC_TYPES)


@app.get("/api/documents", response_model=list[DocumentOut])
def list_documents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return (
        db.query(Document)
        .filter_by(user_id=user.id)
        .order_by(Document.uploaded_at.desc())
        .all()
    )


@app.post("/api/documents", response_model=DocumentOut)
def upload_document(
    file: UploadFile = File(...),
    doc_type: str = Form(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if doc_type not in DOC_TYPES:
        raise HTTPException(status_code=400, detail=f"doc_type must be one of {list(DOC_TYPES)}")

    filename = (file.filename or "upload").replace("\\", "/").split("/")[-1]
    if not filename.lower().endswith(ALLOWED_SUFFIXES):
        raise HTTPException(status_code=400, detail="Only PDF and .txt files are supported")

    # Re-uploading the same file under the same category replaces the old copy.
    existing = db.query(Document).filter_by(user_id=user.id, filename=filename, doc_type=doc_type).first()
    if existing:
        _delete_document(existing, db)

    doc = Document(user_id=user.id, filename=filename, doc_type=doc_type, file_path="")
    db.add(doc)
    db.flush()  # assigns doc.id

    user_dir = UPLOADS_DIR / f"user_{user.id}"
    user_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^\w.\- ]", "_", filename)
    dest = user_dir / f"{doc.id}_{safe_name}"

    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    if dest.stat().st_size > MAX_UPLOAD_BYTES:
        dest.unlink()
        db.rollback()
        raise HTTPException(status_code=413, detail="File is larger than 25 MB")

    try:
        chunk_count, page_count = index_document(user.id, doc.id, dest, filename, doc_type)
    except Exception as exc:
        db.rollback()
        try:
            remove_document_chunks(user.id, doc.id)
        except Exception:
            pass
        dest.unlink(missing_ok=True)
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=400, detail=str(exc))
        raise ai_failure(exc, "Could not process file")

    doc.file_path = str(dest)
    doc.chunk_count = chunk_count
    doc.page_count = page_count
    db.commit()
    db.refresh(doc)

    result = DocumentOut.model_validate(doc)
    if chunk_count == 0:
        result.warning = (
            "No text could be extracted. If this is a scanned PDF, upload a "
            "text-based PDF or a .txt version instead."
        )
    return result


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = db.query(Document).filter_by(id=document_id, user_id=user.id).first()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    _delete_document(doc, db)
    db.commit()
    return {"deleted": document_id}


def _delete_document(doc: Document, db: Session) -> None:
    remove_document_chunks(doc.user_id, doc.id)
    if doc.file_path:
        Path(doc.file_path).unlink(missing_ok=True)
    db.delete(doc)
    db.flush()


# --------------------------------------------- topic map & weightage (Step 3) --

@app.get("/api/topics", response_model=TopicMapOut)
def read_topic_map(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return get_topic_map(db, user.id)


@app.post("/api/topics/build", response_model=TopicMapOut)
def rebuild_topic_map(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        return build_topic_map(db, user.id)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        db.rollback()
        raise ai_failure(exc, "Could not build topic map")


# ------------------------------------------- RAG pipeline (Step 4) --

@app.post("/api/rag/retrieve", response_model=list[RetrievedChunkOut])
def rag_retrieve(body: RetrieveRequest, user: User = Depends(get_current_user)):
    """Stage A only: shows exactly which chunks would be given to the LLM."""
    if not body.query.strip():
        raise HTTPException(status_code=400, detail="Query is empty")
    try:
        return retrieve_topic_context(user.id, body.query.strip(), top_k=body.top_k)
    except Exception as exc:
        raise ai_failure(exc, "Retrieval failed")


@app.post("/api/rag/answer", response_model=GroundedAnswerOut)
def rag_answer(body: AskRequest, user: User = Depends(get_current_user)):
    """Stage A + Stage B: an answer grounded only in the student's material."""
    if not body.question.strip():
        raise HTTPException(status_code=400, detail="Question is empty")
    try:
        return grounded_answer(
            user.id, body.question.strip(), topic=body.topic.strip(),
            history=[h.model_dump() for h in body.history if h.role in ("user", "assistant")],
        )
    except Exception as exc:
        raise ai_failure(exc, "Could not answer")


# ------------------------------------------- diagnostic quiz (Step 5) --

def _get_attempt(db: Session, user: User, attempt_id: int) -> QuizAttempt:
    attempt = db.query(QuizAttempt).filter_by(id=attempt_id, user_id=user.id).first()
    if attempt is None:
        raise HTTPException(status_code=404, detail="Quiz not found")
    return attempt


@app.post("/api/quiz/generate")
def quiz_generate(body: QuizGenerateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        return public_quiz(generate_quiz(db, user.id, body.questions_per_topic))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        db.rollback()
        raise ai_failure(exc, "Could not generate quiz")


@app.get("/api/quiz/current")
def quiz_current(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The unfinished quiz, if any (so a page reload does not lose it)."""
    attempt = (db.query(QuizAttempt).filter_by(user_id=user.id, submitted_at=None)
               .order_by(QuizAttempt.id.desc()).first())
    return public_quiz(attempt) if attempt else None


@app.get("/api/quiz/attempts")
def quiz_attempts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (db.query(QuizAttempt).filter(QuizAttempt.user_id == user.id, QuizAttempt.submitted_at.isnot(None))
            .order_by(QuizAttempt.attempt_number).all())
    return [
        {"id": a.id, "attempt_number": a.attempt_number, "score_pct": a.score_pct,
         "question_count": len(a.questions or []), "submitted_at": a.submitted_at}
        for a in rows
    ]


@app.get("/api/quiz/{attempt_id}")
def quiz_get(attempt_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    attempt = _get_attempt(db, user, attempt_id)
    return quiz_result(attempt) if attempt.submitted_at else public_quiz(attempt)


@app.post("/api/quiz/{attempt_id}/submit")
def quiz_submit(attempt_id: int, body: QuizSubmitRequest,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    attempt = _get_attempt(db, user, attempt_id)
    try:
        attempt = submit_quiz(db, attempt, {a.question_id: a.response for a in body.answers})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return quiz_result(attempt)


# ------------------------------------------------------- gap report (Step 6) --

@app.get("/api/gap-report")
def gap_report(attempt_id: int | None = None, refresh: bool = False,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Weak / Medium / Strong diagnosis for a submitted quiz (default: the latest).
    Returns null when no quiz has been submitted yet."""
    try:
        return get_gap_report(db, user.id, attempt_id, refresh)
    except Exception as exc:
        db.rollback()
        raise ai_failure(exc, "Could not build gap report")


# ------------------------------------ revision plan & progress (Step 7) --

@app.get("/api/plan")
def plan_current(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Latest plan; rebuilt automatically if a newer quiz has been submitted."""
    try:
        return get_current_plan(db, user.id)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        db.rollback()
        raise ai_failure(exc, "Could not update the plan")


@app.post("/api/plan")
def plan_create(body: PlanRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        return plan_out(build_revision_plan(db, user.id, body.days, body.hours_per_day))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        db.rollback()
        raise ai_failure(exc, "Could not build the plan")


@app.get("/api/progress")
def progress(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return get_progress(db, user.id)


# ---------------------------------------------------------------------------
# Hosting: serve the built React app (frontend/dist) from this same server,
# so one deployed URL serves both the UI and /api. Skipped in local dev,
# where Vite serves the UI on :5173 and proxies /api here.
# ---------------------------------------------------------------------------
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

if FRONTEND_DIST.is_dir():
    from fastapi.responses import FileResponse

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        file = (FRONTEND_DIST / full_path).resolve()
        if full_path and file.is_file() and file.is_relative_to(FRONTEND_DIST.resolve()):
            return FileResponse(file)
        # Client-side routes (/quiz, /gap-report, ...) all load the SPA shell.
        return FileResponse(FRONTEND_DIST / "index.html")
