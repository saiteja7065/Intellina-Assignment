# GapFinder AI — Diagnostic Study Assistant

GapFinder finds what a student doesn't know yet. The student uploads their syllabus, notes and
past papers. The app builds a topic map, writes a diagnostic quiz from the student's own
material (every question cites its page), marks it, and produces a **gap report** (Weak /
Medium / Strong per topic, with reasons) and a **revision plan** that fits the days left and
updates itself after every retake.

**Stack:** React + Tailwind CSS, FastAPI + Uvicorn, SQLite (SQLAlchemy), ChromaDB,
Google GenAI SDK (Gemini), PyMuPDF.

**Live demo:** https://gapfinder-ai-a7os.onrender.com (free hosting: the first visit after
a quiet spell takes about 50 seconds to wake up, and uploaded data resets when the server
restarts — upload the three PDFs in `sample_data/` to try it.)

**Demo login:** `student@demo.com` / `demo123`

---

## Contents

1. [Requirements](#1-requirements)
2. [Setup](#2-setup)
3. [Run](#3-run)
4. [Demo walkthrough](#4-demo-walkthrough)
5. [Features](#5-features)
6. [How retrieval and generation are kept separate](#6-how-retrieval-and-generation-are-kept-separate)
7. [Project structure](#7-project-structure)
8. [API reference](#8-api-reference)
9. [Troubleshooting](#9-troubleshooting)

---

## 1. Requirements

| Tool | Version |
|---|---|
| Python | 3.10 or newer (developed on 3.11) |
| Node.js | 18 or newer (developed on 22) |
| Gemini API key | Free key from [Google AI Studio](https://aistudio.google.com/apikey) |

An internet connection is needed for Gemini calls and for the two web fonts.

## 2. Setup

Run these from the `diagnostic-study-ai/` folder.

**Backend**

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

**API key**: copy the example file and put your key in it.

```bash
# Windows
copy .env.example .env
# macOS / Linux
cp .env.example .env
```

```ini
# .env
GEMINI_API_KEY=your-key-here
```

**Frontend**

```bash
cd frontend
npm install
```

## 3. Run

Use two terminals, both starting in `diagnostic-study-ai/`.

```bash
# Terminal 1: API on http://localhost:8000
cd backend
# Windows
..\.venv\Scripts\python -m uvicorn main:app --reload
# macOS / Linux
../.venv/bin/python -m uvicorn main:app --reload
```

```bash
# Terminal 2: app on http://localhost:5173
cd frontend
npm run dev
```

Open **http://localhost:5173** and sign in with `student@demo.com` / `demo123`.

On first start the backend creates the database (`storage/study_app.db`) and the demo user
automatically. To create the demo user by hand: `python backend/seed_demo.py`.
Interactive API docs are at http://localhost:8000/docs.

## 4. Demo walkthrough

About 10 minutes, using the sample files in [`sample_data/`](sample_data/): a short biology
syllabus, study notes and a past paper. The notes deliberately leave out **Genetics** and the
**Krebs cycle**, so you can see the app refuse to invent material.

| # | Where | Do this | What you should see |
|---|---|---|---|
| 1 | Sign in | Use the demo login | The **Your material** page |
| 2 | Your material | Add `biology_syllabus.pdf` under **Syllabus**, `biology_notes.pdf` under **Study material**, `bio_past_paper_2024.pdf` under **Past papers** | A red tick beside each type, with page and passage counts |
| 3 | Your material | Click **Build topic map** (20–60 s) | 4 topics in syllabus order. The red **×4** beside each is how many past-paper questions were about it. One question (on the First World War) is listed as not matching the syllabus |
| 4 | Quiz | Choose **Full check**, then **Start the quiz** (15–40 s) | About 9 questions, each with its source page. Genetics is listed as not tested because the notes don't cover it |
| 5 | Quiz | Answer some right and some wrong, leave one blank, then **Hand in for marking** | The score circled in red, ticks and crosses in the margin, and feedback for every answer that points back to the notes |
| 6 | Gap report | Open it from the results or the menu | Topics sorted weakest first, with a highlighter label (Weak / Medium / Strong), the score in the margin, and a one-line reason naming the exact mistake |
| 7 | Gap report | Click **Explain** on a weak topic, then ask *"What does RuBisCO do?"* | An answer from the notes, with the Calvin-cycle section as its source. Then ask *"Explain the Krebs cycle"*: the app says the notes don't cover it |
| 8 | Revision plan | Enter e.g. 4 days, 1.5 hours a day, then **Make my plan** | A day-by-day plan: weak, often-examined topics get the most time, each session says what to re-read or practise, and the last session is a retake |
| 9 | Quiz | Start a new quiz and answer everything correctly | New questions (none repeated) and a higher score |
| 10 | Revision plan | Open it again | **"Your plan changed after quiz attempt 2"**, listing what changed. Topics that became Strong drop to a 15-minute review |
| 11 | Progress | Open it | The score change since attempt 1, a line chart across attempts, and each topic's first-to-latest score, e.g. "50% → 100% (+50)" |

**Gemini usage:** the free tier allows about 20 generation requests per model per day. The
walkthrough above uses about 13: topic map 2, each quiz 1 plus 1 for marking, each gap report 1,
each plan 1, each chat answer 1. Uploads and search use embeddings, which have a separate quota.
If the daily limit is reached, the app says so clearly. Multiple-choice answers are still
marked, and written answers show "could not be marked" instead of a guess.

## 5. Features

| Requirement | Where |
|---|---|
| Material upload (PDF or text) for syllabus, notes, past papers | Your material page, `POST /api/documents` |
| Topic map from the syllabus, past questions mapped to topics | Your material page, `backend/diagnostic.py` (Step 3) |
| Diagnostic quiz from the material, with citations | Quiz page, `backend/diagnostic.py` (Step 5) |
| Answer evaluation explaining right / wrong | Quiz results, `backend/diagnostic.py` (Step 5) |
| Gap report: Weak / Medium / Strong with reasons | Gap report page (Step 6) |
| Personalised revision plan by priority and time, adapts after retakes | Revision plan page (Step 7) |
| Explain-this-topic assistant answering only from the uploads | "Explain a topic" panel, `backend/rag_engine.py` |
| Progress dashboard across attempts | Progress page (Step 7) |
| Login with demo credentials, saved student data | SQLite database, `backend/seed_demo.py` |

**Rules used in the diagnosis** (from the reference guide):

- **Weak:** below 50% correct, or not tested but often examined. **Medium:** 50–79%. **Strong:** 80% or more.
- **Priority** = (1 − accuracy) × (1 + 0.2 × past-paper questions on the topic).
- A past-paper question counts for a topic only if its similarity to the topic is at least 0.60. Otherwise it is listed as not matching the syllabus.

## 6. How retrieval and generation are kept separate

All AI features run as two stages in [backend/rag_engine.py](backend/rag_engine.py):

| | Stage A: retrieval | Stage B: generation |
|---|---|---|
| **What** | Vector search in ChromaDB (Gemini embeddings, `gemini-embedding-001`) | Gemini (`gemini-3.5-flash`) |
| **Input** | A query (topic name or question) | Only the chunks Stage A returned |
| **Uses an LLM?** | No, only embeddings and similarity | Yes |
| **Functions** | `retrieve_topic_context`, `get_all_chunks` | `answer_from_context`, `generate_json` |

**Retrieval rules**
- Each student has their own collection (`user_<id>_materials`), and every query is also filtered by `user_id` and `doc_type`.
- Only the top 3–5 chunks are returned, and chunks with similarity below 0.60 are dropped, so unrelated text never reaches the LLM.
- If nothing relevant is found, the LLM is **not called**. The app answers *"Your uploaded study material does not cover this."*

**Generation rules**
- Retrieved chunks are numbered `[S1]…[Sn]` in the prompt. The model must use only that context, say when the material doesn't cover the question, and cite source IDs.
- The model never writes citation text. The server maps each cited ID back to the chunk's stored metadata (file, page, section) and discards IDs that weren't retrieved.
- An answer with no valid citation is treated as ungrounded and replaced with the "not covered" message.

**Where each feature uses the two stages**

| Feature | Retrieval (Stage A) | Generation (Stage B) |
|---|---|---|
| Topic map | All *Syllabus* chunks | Extract topics and subtopics as JSON |
| Exam weightage | All *Past Papers* chunks, then a vector match of each question to its nearest topic | Extract the individual questions (the matching itself uses no LLM) |
| Diagnostic quiz | Top 5 *Study Material* chunks, retrieved separately for each topic | One call writes 2–3 questions per topic. Each question may cite only its own topic's chunks. Citation, options and answer are validated on the server |
| Answer evaluation | The question's own stored source chunk | MCQs are marked by the server and the LLM explains why. Written answers are graded by the LLM against the source |
| Explain-this-topic chat | Top 3–5 *Study Material* chunks for the topic and question (a short follow-up also uses the previous question) | Answer from those chunks with citations. Earlier chat turns only help interpret the question and are never a source |
| Gap report | None (input is the student's own quiz results) | Labels and priority are plain rules. One call writes a one-sentence reason per topic with mistakes. A data-only reason is used if the LLM is unavailable |
| Revision plan | None (input is the gap report: sections to re-read, mistakes, past-paper questions) | Minutes per topic and day slots come from the priority formula (no LLM). One call writes each session's focus and activity. Rebuilt automatically after every new quiz |
| Progress | None | None: plain calculations |

To see the separation directly:
- `POST /api/rag/retrieve` with `{"query": "...", "top_k": 4}` runs Stage A only and shows exactly which chunks the LLM would see.
- `POST /api/rag/answer` with `{"question": "..."}` runs Stage A and Stage B and returns a grounded answer with sources.

## 7. Project structure

```
diagnostic-study-ai/
├── backend/
│   ├── main.py           # FastAPI app and all routes
│   ├── database.py       # SQLite tables, password hashing, storage paths
│   ├── models.py         # Pydantic schemas (API + structured LLM output)
│   ├── ingestion.py      # PDF/text extraction, chunking, section headings
│   ├── rag_engine.py     # Stage A retrieval (ChromaDB) / Stage B generation (Gemini)
│   ├── diagnostic.py     # Topic map, quiz, marking, gap report, plan, progress
│   └── seed_demo.py      # Demo login
├── frontend/
│   ├── index.html
│   └── src/
│       ├── App.jsx, api.js, index.css   # shell, API helper, design tokens
│       ├── pages/        # Login, Upload, Quiz, GapReport, RevisionPlan, Dashboard
│       └── components/   # TopicChat (explain panel), Marks (red-pen marks)
├── sample_data/          # Biology syllabus, notes and past paper for the demo
├── storage/              # Created at runtime: uploads/, chroma_db/, study_app.db
├── .env.example
└── requirements.txt
```

## 8. API reference

All endpoints except `/api/login` and `/api/health` need the header `X-User-Id`, set to the
`user_id` returned by login.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/login` | Sign in, returns `user_id` |
| GET / POST | `/api/documents` | List, or upload (`file`, `doc_type` = Syllabus / Study Material / Past Papers) |
| DELETE | `/api/documents/{id}` | Remove a file and its search data |
| GET | `/api/topics` | The topic map |
| POST | `/api/topics/build` | Build or rebuild the topic map |
| POST | `/api/quiz/generate` | New quiz, `{"questions_per_topic": 2 or 3}` |
| GET | `/api/quiz/current` | Unfinished quiz, if any |
| GET | `/api/quiz/attempts` | Marked attempts |
| GET | `/api/quiz/{id}` | One attempt (full marking once submitted) |
| POST | `/api/quiz/{id}/submit` | Hand in, `{"answers": [{"question_id", "response"}]}` |
| GET | `/api/gap-report` | Latest gap report (`?attempt_id=`, `?refresh=true`) |
| GET / POST | `/api/plan` | Current plan (auto-updates) / new plan `{"days", "hours_per_day"}` |
| GET | `/api/progress` | Scores per attempt and per topic |
| POST | `/api/rag/retrieve`, `/api/rag/answer` | Retrieval only / grounded answer |

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| "The daily Gemini API quota for this key is used up" | The free tier allows about 20 requests per model per day. Wait for the daily reset (midnight Pacific time), enable billing on the key in Google AI Studio, or change `GENERATION_MODEL` in `backend/rag_engine.py` to another Gemini model, which has its own quota. Restart the backend after changing it |
| "GEMINI_API_KEY is not set in .env" | Create `diagnostic-study-ai/.env` from `.env.example` and restart the backend |
| Code change not picked up | Stop the backend (Ctrl+C) and start it again. `--reload` doesn't always reload on Windows |
| Port 8000 or 5173 already in use | Stop the other process, or run on another port (`--port 8001`) and update the proxy in `frontend/vite.config.js` |
| A PDF uploads but has "no text" | It's a scanned image. Upload a text-based PDF or a .txt version (OCR isn't included) |
| Topic map or quiz takes a minute | Normal for large files: Gemini reads the whole syllabus and writes every question in one request |
| Start again with an empty database | Stop the backend and delete `storage/study_app.db`, `storage/chroma_db/` and `storage/uploads/`. They are recreated, with the demo user, on the next start |
