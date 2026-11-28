"""Topic map, quiz generation, grading, gap classification and plan builder.

Step 3: syllabus topic map and past-paper exam weightage.
Step 5: diagnostic quiz generation and answer evaluation.
Step 6: gap report (Weak / Medium / Strong with reasons).
Step 7: adaptive revision plan and progress history.
"""
import json
import random
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from database import (
    DOC_TYPE_PAST_PAPERS,
    DOC_TYPE_SYLLABUS,
    UPLOADS_DIR,
    QuizAttempt,
    RevisionPlan,
    Topic,
)
from models import (
    AnswerEvaluationSet,
    ExtractedQuestions,
    ExtractedTopicMap,
    GeneratedQuestionSet,
    PlanSessionSet,
    TopicReasonSet,
)
from rag_engine import (
    GROUNDING_RULES,
    build_context,
    embed_documents,
    embed_queries,
    generate_json,
    get_all_chunks,
    get_topic_collection,
    retrieve_topic_context,
)

# A past question is only counted for a topic when it is at least this
# similar (cosine similarity, 0-1) to the closest topic. Below this it is
# reported as "unmatched" rather than forced onto the wrong topic.
MATCH_MIN_SIMILARITY = 0.60

_PROMPT_CHAR_BUDGET = 15_000  # chars of excerpts per LLM call


# ============================================================ Step 3 =====

def _excerpt_block(chunks: list[dict]) -> str:
    return "\n\n".join(f"[Source: {c['citation']}]\n{c['content']}" for c in chunks)


def _batches(chunks: list[dict], budget: int = _PROMPT_CHAR_BUDGET):
    batch, size = [], 0
    for c in chunks:
        if batch and size + len(c["content"]) > budget:
            yield batch
            batch, size = [], 0
        batch.append(c)
        size += len(c["content"])
    if batch:
        yield batch


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def extract_topic_map(user_id: int) -> ExtractedTopicMap:
    """Stage A: retrieve every syllabus chunk. Stage B: LLM structures them."""
    chunks = get_all_chunks(user_id, DOC_TYPE_SYLLABUS)
    if not chunks:
        raise ValueError("Upload a syllabus first, then build the topic map.")

    prompt = f"""You are turning a course syllabus into a structured topic map.

STRICT RULES:
1. Use ONLY the syllabus excerpts below. Do not add topics that are not in them.
2. Return the main topics (units / chapters / modules) in the order they appear,
   each with its subtopics in order. Use an empty subtopic list if none are listed.
3. Use short, clean names as written in the syllabus (drop unit numbers, hours,
   marks and page numbers). Do not repeat the same topic twice.
4. Ignore administrative text (course codes, credits, books, grading, schedule).
5. Excerpts may overlap slightly because they were cut from one document.

Syllabus excerpts:
{_excerpt_block(chunks)}
"""
    result: ExtractedTopicMap = generate_json(prompt, ExtractedTopicMap, temperature=0.0)

    # Clean up: trim names, drop empties and duplicates.
    seen = set()
    cleaned = []
    for t in result.topics:
        name = t.name.strip()
        if not name or _norm(name) in seen:
            continue
        seen.add(_norm(name))
        subs, sub_seen = [], set()
        for s in t.subtopics:
            s = s.strip()
            if s and _norm(s) not in sub_seen and _norm(s) != _norm(name):
                sub_seen.add(_norm(s))
                subs.append(s)
        cleaned.append({"name": name, "subtopics": subs})
    if not cleaned:
        raise ValueError("No topics could be found in the uploaded syllabus.")
    return ExtractedTopicMap.model_validate({"topics": cleaned})


def extract_past_questions(user_id: int) -> list[dict]:
    """Stage A: retrieve every past-paper chunk. Stage B: LLM lists the questions."""
    chunks = get_all_chunks(user_id, DOC_TYPE_PAST_PAPERS)
    questions: list[dict] = []
    seen: set[str] = set()
    for batch in _batches(chunks):
        prompt = f"""You are extracting exam questions from past question papers.

STRICT RULES:
1. Use ONLY the excerpts below. Copy each question's wording; do not invent or answer questions.
2. Return each distinct question once. Treat sub-parts (a), (b), ... as separate
   questions when they ask about different things; include the shared stem if needed
   to make a sub-part understandable.
3. Skip instructions, headers, marks, time limits and fragments too incomplete to
   understand. Excerpts may overlap, so the same question can appear twice: list it once.
4. For "source", copy the [Source: ...] label of the excerpt the question came from
   (without the brackets and the word "Source:").

Past paper excerpts:
{_excerpt_block(batch)}
"""
        result: ExtractedQuestions = generate_json(prompt, ExtractedQuestions, temperature=0.0)
        valid_sources = {c["citation"] for c in batch}
        for q in result.questions:
            text = q.text.strip()
            key = _norm(text)[:120]
            if len(key) < 8 or key in seen:
                continue
            seen.add(key)
            source = q.source.strip()
            if source not in valid_sources:  # never trust an LLM-made citation
                source = batch[0]["metadata"]["filename"]
            questions.append({"text": text, "source": source})
    return questions


def build_topic_map(db: Session, user_id: int) -> dict:
    """Rebuild the student's topic map and past-paper weightage from scratch."""
    # The two extractions are independent LLM calls, so run them together.
    with ThreadPoolExecutor(max_workers=2) as pool:
        topics_future = pool.submit(extract_topic_map, user_id)
        questions_future = pool.submit(extract_past_questions, user_id)
        topic_map = topics_future.result()
        past_questions = questions_future.result()

    # Replace any earlier topic map.
    db.query(Topic).filter_by(user_id=user_id).delete()
    db.flush()

    # Save topics; remember every node with the text used to embed it.
    nodes: list[tuple[Topic, Topic | None, str]] = []  # (node, parent, embed_text)
    for i, t in enumerate(topic_map.topics):
        parent = Topic(user_id=user_id, name=t.name, order_index=i, past_paper_frequency=0, past_questions=[])
        db.add(parent)
        db.flush()
        nodes.append((parent, None, t.name))
        for j, s in enumerate(t.subtopics):
            child = Topic(
                user_id=user_id, parent_id=parent.id, name=s, order_index=j,
                past_paper_frequency=0, past_questions=[],
            )
            db.add(child)
            db.flush()
            nodes.append((child, parent, f"{t.name}: {s}"))

    # Vector index of topics -> nearest topic for each past question.
    unmatched: list[dict] = []
    if past_questions:
        topic_index = get_topic_collection(user_id, reset=True)
        topic_index.add(
            ids=[str(n.id) for n, _, _ in nodes],
            documents=[text for _, _, text in nodes],
            embeddings=embed_documents([text for _, _, text in nodes]),
        )
        by_id = {str(n.id): (n, p) for n, p, _ in nodes}
        q_vectors = embed_queries([q["text"] for q in past_questions])
        res = topic_index.query(query_embeddings=q_vectors, n_results=1)

        assigned: dict[int, list[dict]] = {}
        for q, ids, dists in zip(past_questions, res["ids"], res["distances"]):
            similarity = round(1.0 - dists[0], 3)
            entry = {**q, "similarity": similarity}
            if similarity < MATCH_MIN_SIMILARITY:
                unmatched.append(entry)
                continue
            node, parent = by_id[ids[0]]
            assigned.setdefault(node.id, []).append(entry)
            node.past_paper_frequency += 1
            if parent is not None:
                parent.past_paper_frequency += 1  # a subtopic question also counts for its topic
        for node, _, _ in nodes:
            node.past_questions = assigned.get(node.id, [])

    db.commit()
    _save_unmatched(user_id, unmatched)
    return get_topic_map(db, user_id)


# ---- unmatched questions are kept beside the user's uploads ----

def _unmatched_path(user_id: int):
    return UPLOADS_DIR / f"user_{user_id}" / "unmatched_past_questions.json"


def _save_unmatched(user_id: int, unmatched: list[dict]) -> None:
    path = _unmatched_path(user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(unmatched, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_unmatched(user_id: int) -> list[dict]:
    path = _unmatched_path(user_id)
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def get_topic_map(db: Session, user_id: int) -> dict:
    """The saved topic map as a tree, in syllabus order."""
    rows = db.query(Topic).filter_by(user_id=user_id).order_by(Topic.order_index).all()
    children: dict[int, list[Topic]] = {}
    for r in rows:
        if r.parent_id is not None:
            children.setdefault(r.parent_id, []).append(r)

    def node(t: Topic) -> dict:
        return {
            "id": t.id,
            "name": t.name,
            "past_paper_frequency": t.past_paper_frequency or 0,
            "past_questions": t.past_questions or [],
            "subtopics": [node(c) for c in children.get(t.id, [])],
        }

    topics = [node(r) for r in rows if r.parent_id is None]
    unmatched = _load_unmatched(user_id) if topics else []
    matched = sum(t["past_paper_frequency"] for t in topics)
    return {
        "topics": topics,
        "total_past_questions": matched + len(unmatched),
        "unmatched_questions": unmatched,
    }


# ============================================================ Step 5 =====
# Diagnostic quiz: Stage A retrieves each topic's study material, Stage B
# writes questions only from it. Grading: MCQs are marked by the server and
# the LLM explains; short answers are graded by the LLM against the source.

QUIZ_TOP_K = 5
_QUIZ_WORKERS = 4
VERDICT_SCORE = {"correct": 1.0, "partially_correct": 0.5, "incorrect": 0.0}


_OPTION_LABEL = re.compile(r"^\s*(?:\(?[A-Da-d1-4][\).:]|[A-Da-d]\s*-)\s+")
_STOPWORDS = {"the", "and", "of", "a", "an", "in", "to", "vs", "for", "on", "its", "is"}


def _strip_option_label(option: str) -> str:
    """'B) Osmosis' -> 'Osmosis' (the UI shows its own letters after shuffling)."""
    return _OPTION_LABEL.sub("", option.strip(), count=1).strip()


def _words(text: str) -> set[str]:
    return {w for w in _norm(text).split() if w not in _STOPWORDS and len(w) > 2}


def _match_subtopic(llm_subtopic: str, question: str, subtopics: list[Topic]) -> str:
    """Map the LLM's subtopic label onto a real subtopic name (or "")."""
    if not subtopics:
        return ""
    label = _norm(llm_subtopic)
    for s in subtopics:
        if label and (_norm(s.name) == label or label in _norm(s.name) or _norm(s.name) in label):
            return s.name
    # fall back to word overlap with the label and the question text
    words = _words(llm_subtopic) | _words(question)
    best, best_score = "", 0.0
    for s in subtopics:
        sw = _words(s.name)
        if sw:
            score = len(sw & words) / len(sw)
            if score > best_score:
                best, best_score = s.name, score
    return best if best_score >= 0.5 else ""


def _topic_query(topic: Topic, subtopics: list[Topic]) -> str:
    if not subtopics:
        return topic.name
    return f"{topic.name}: " + ", ".join(s.name for s in subtopics)


def _retrieve_for_topic(user_id: int, topic: Topic, subtopics: list[Topic]) -> list[dict]:
    """Stage A for one topic: its own top chunks from the student's study material."""
    return retrieve_topic_context(user_id, _topic_query(topic, subtopics), top_k=QUIZ_TOP_K)


def _generate_questions(topic_blocks: list[dict], count: int, previous: dict[str, list[str]]) -> list[dict]:
    """Stage B: ONE LLM call writes the questions for every topic. Each topic gets
    its own section of sources, and a question may only cite its own topic's sources.
    (One call per quiz instead of one per topic keeps API usage low.)"""
    sections, id_map = [], {}   # id_map: "S7" -> (topic_entry, chunk)
    n = 0
    for entry in topic_blocks:
        t, subs = entry["topic"], entry["subtopics"]
        src_lines = []
        for b in entry["blocks"]:
            n += 1
            id_map[f"S{n}"] = (entry, b)
            src_lines.append(f"[S{n}] ({b['citation']})\n{b['content']}")
        avoid = "\n".join(f"  - {q}" for q in previous.get(t.name, [])[-8:]) or "  (none)"
        sections.append(
            f"=== TOPIC: {t.name}\n"
            f"Subtopics: {', '.join(s.name for s in subs) or '(none listed)'}\n"
            f"Earlier questions on this topic (do not repeat or rephrase):\n{avoid}\n"
            f"Sources for this topic:\n" + "\n\n".join(src_lines)
        )
    type_rule = (
        f"For each topic write {count - 1} multiple-choice questions and exactly 1 short-answer question."
        if count >= 3 else "Write only multiple-choice questions."
    )
    prompt = f"""You are a diagnostic exam generator. For EACH topic section below, write {count}
questions that test whether a student really understands that topic.

{GROUNDING_RULES}
4. A question about a topic may only use and cite the sources listed in THAT topic's
   section. Every question, option, correct answer and explanation must be supported
   by the source in "source_id". Do not test facts that are not in the sources.
5. If a topic's sources contain no material about that topic, write no questions for it.
6. {type_rule} Multiple-choice ("mcq") questions have exactly 4 options: one clearly
   correct and three plausible distractors. Write options without letters or numbers
   (no "A)" or "1."). "correct_answer" must be copied exactly from "options".
   Make all four options similar in length, detail and grammatical form, so the
   correct one cannot be spotted by being the longest or most specific; each
   distractor should be a believable misconception, not an obviously silly answer.
   Short-answer ("short") questions have empty options, need a 1-3 sentence answer,
   and "correct_answer" is the model answer.
7. Cover different subtopics where the sources allow, and test understanding
   (why / how / compare), not only recall of a single word.
8. Write each question as a normal exam question. Never mention "the context",
   "the notes", "the source", "the passage" or "the provided information".
9. Set "topic" to the exact topic name from the section header, and "subtopic" to the
   subtopic it tests (from that topic's list) or "" if none fits.

{chr(10).join(sections)}
"""
    result: GeneratedQuestionSet = generate_json(prompt, GeneratedQuestionSet, temperature=0.7)

    questions, per_topic_count = [], {}
    for q in result.questions:
        found = id_map.get(q.source_id.strip().strip("[]").upper())
        if found is None:
            continue  # cites a source that was not retrieved -> discard
        entry, block = found
        topic = entry["topic"]
        if q.topic.strip() and _norm(q.topic) != _norm(topic.name):
            continue  # cites another topic's source -> discard
        if per_topic_count.get(topic.id, 0) >= count:
            continue
        qtype = "short" if q.type.strip().lower().startswith("short") else "mcq"
        options = [_strip_option_label(o) for o in q.options if o.strip()]
        correct = q.correct_answer.strip()
        if qtype == "mcq":
            correct = _strip_option_label(correct)
            if len(options) != 4 or len(set(options)) != 4 or correct not in options:
                continue  # malformed mcq -> discard
            random.shuffle(options)  # so the answer is not always in the same slot
        else:
            options = []
        per_topic_count[topic.id] = per_topic_count.get(topic.id, 0) + 1
        questions.append({
            "type": qtype,
            "topic_id": topic.id,
            "topic": topic.name,
            "subtopic": _match_subtopic(q.subtopic, q.question, entry["subtopics"]),
            "question": q.question.strip(),
            "options": options,
            "correct_answer": correct,
            "explanation": q.explanation.strip(),
            "citation": block["citation"],           # built from metadata, not the LLM
            "source_chunk_id": block["chunk_id"],
            "source_excerpt": block["content"],
        })
    # keep syllabus order
    order = {e["topic"].id: i for i, e in enumerate(topic_blocks)}
    questions.sort(key=lambda q: order[q["topic_id"]])
    return questions


def generate_quiz(db: Session, user_id: int, questions_per_topic: int = 2) -> QuizAttempt:
    count = max(2, min(questions_per_topic, 3))
    topics = (db.query(Topic).filter_by(user_id=user_id, parent_id=None)
              .order_by(Topic.order_index).all())
    if not topics:
        raise ValueError("Build the topic map first (Upload page).")
    children: dict[int, list[Topic]] = {}
    subs = (db.query(Topic).filter(Topic.user_id == user_id, Topic.parent_id.isnot(None))
            .order_by(Topic.order_index).all())
    for s in subs:
        children.setdefault(s.parent_id, []).append(s)

    # Earlier questions per topic, so a retake asks new ones.
    previous: dict[str, list[str]] = {}
    for a in db.query(QuizAttempt).filter_by(user_id=user_id).all():
        for q in a.questions or []:
            previous.setdefault(q["topic"], []).append(q["question"])

    # Stage A: retrieval for each topic separately (no LLM; run in parallel).
    with ThreadPoolExecutor(max_workers=_QUIZ_WORKERS) as pool:
        retrieved = list(pool.map(lambda t: _retrieve_for_topic(user_id, t, children.get(t.id, [])), topics))
    topic_blocks = [
        {"topic": t, "subtopics": children.get(t.id, []), "blocks": blocks}
        for t, blocks in zip(topics, retrieved) if blocks
    ]
    if not topic_blocks:
        raise ValueError("No questions could be generated. Upload study material that covers your syllabus topics.")

    # Stage B: question generation from those chunks only.
    questions = _generate_questions(topic_blocks, count, previous)
    tested = {q["topic_id"] for q in questions}
    per_topic = [{"topic": t.name, "no_material": t.id not in tested} for t in topics]

    if not questions:
        raise ValueError("No questions could be generated. Upload study material that covers your syllabus topics.")
    for i, q in enumerate(questions, start=1):
        q["id"] = f"q{i}"

    # Replace any unfinished attempt; number = finished attempts + 1.
    db.query(QuizAttempt).filter_by(user_id=user_id, submitted_at=None).delete()
    finished = (db.query(QuizAttempt)
                .filter(QuizAttempt.user_id == user_id, QuizAttempt.submitted_at.isnot(None)).count())
    attempt = QuizAttempt(
        user_id=user_id,
        attempt_number=finished + 1,
        questions=questions,
        answers=[],
        topic_results={"skipped_topics": [b["topic"] for b in per_topic if b["no_material"]]},
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return attempt


def public_quiz(attempt: QuizAttempt) -> dict:
    """The quiz as the student sees it before submitting: no answers, no excerpts."""
    hidden = {"correct_answer", "explanation", "source_excerpt", "source_chunk_id"}
    return {
        "id": attempt.id,
        "attempt_number": attempt.attempt_number,
        "created_at": attempt.created_at,
        "submitted": attempt.submitted_at is not None,
        "skipped_topics": (attempt.topic_results or {}).get("skipped_topics", []),
        "questions": [{k: v for k, v in q.items() if k not in hidden} for q in attempt.questions],
    }


def _evaluate_with_llm(items: list[dict]) -> dict[str, dict]:
    """Stage B for grading: each answer is judged only against its own source chunk."""
    sections = []
    for it in items:
        q = it["question"]
        kind = "multiple choice" if q["type"] == "mcq" else "short answer"
        lines = [
            f"### {q['id']} ({kind})",
            f"Source ({q['citation']}):\n{q['source_excerpt']}",
            f"Question: {q['question']}",
        ]
        if q["type"] == "mcq":
            lines.append("Options: " + " | ".join(q["options"]))
            lines.append(f"Correct option: {q['correct_answer']}")
            lines.append(f"Student chose: {it['response']}")
            lines.append(f"Server verdict (final, do not change): {it['verdict']}")
        else:
            lines.append(f"Model answer: {q['correct_answer']}")
            lines.append(f"Student answer: {it['response']}")
        sections.append("\n".join(lines))
    questions_block = "\n\n".join(sections)

    prompt = f"""You are grading a student's diagnostic quiz.

STRICT RULES:
1. Judge each answer ONLY against its own Source text and model answer. Do not use
   outside knowledge, and do not penalise wording if the meaning matches the Source.
2. Multiple choice: the server verdict is final; copy it into "verdict".
3. Short answer: "correct" if it captures the key idea(s) of the model answer,
   "partially_correct" if it is on the right track but incomplete or partly wrong,
   "incorrect" otherwise.
4. "feedback" (2-4 sentences, addressed to the student as "you"): say why the answer
   is right or wrong, point out the specific misconception if any, and state the
   correct idea using the Source. Refer to the Source as "your notes", never as
   "the Source" or "the context".
5. Return one evaluation per question id below.

{questions_block}
"""
    result: AnswerEvaluationSet = generate_json(prompt, AnswerEvaluationSet, temperature=0.0)
    return {
        e.question_id.strip(): {"verdict": e.verdict.strip().lower(), "feedback": e.feedback.strip()}
        for e in result.evaluations
    }


def submit_quiz(db: Session, attempt: QuizAttempt, responses: dict[str, str]) -> QuizAttempt:
    if attempt.submitted_at is not None:
        raise ValueError("This quiz has already been submitted.")

    results: dict[str, dict] = {}
    to_llm: list[dict] = []
    for q in attempt.questions:
        response = (responses.get(q["id"]) or "").strip()
        if not response:
            results[q["id"]] = {"verdict": "incorrect",
                                "feedback": "You did not answer this question. " + q["explanation"]}
        elif q["type"] == "mcq":
            verdict = "correct" if response == q["correct_answer"] else "incorrect"
            results[q["id"]] = {"verdict": verdict, "feedback": ""}
            to_llm.append({"question": q, "response": response, "verdict": verdict})
        else:
            to_llm.append({"question": q, "response": response, "verdict": None})

    llm_results: dict[str, dict] = {}
    if to_llm:
        try:
            llm_results = _evaluate_with_llm(to_llm)
        except Exception:
            llm_results = {}  # fall back to the stored explanations below

    for it in to_llm:
        q = it["question"]
        ev = llm_results.get(q["id"], {})
        if q["type"] == "mcq":
            results[q["id"]]["feedback"] = ev.get("feedback") or q["explanation"]
        else:
            verdict = ev.get("verdict")
            if verdict not in VERDICT_SCORE:
                verdict = "ungraded"  # grader failed; excluded from the score
            results[q["id"]] = {"verdict": verdict, "feedback": ev.get("feedback") or q["explanation"]}

    answers = []
    for q in attempt.questions:
        r = results[q["id"]]
        answers.append({
            "question_id": q["id"],
            "response": (responses.get(q["id"]) or "").strip(),
            "verdict": r["verdict"],
            "score": VERDICT_SCORE.get(r["verdict"]),
            "feedback": r["feedback"],
        })
    graded = [a["score"] for a in answers if a["score"] is not None]
    attempt.answers = answers
    attempt.score_pct = round(100 * sum(graded) / len(graded), 1) if graded else None
    attempt.submitted_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(attempt)
    return attempt


def quiz_result(attempt: QuizAttempt) -> dict:
    """The full quiz after submission: answers, verdicts, feedback and sources."""
    by_q = {a["question_id"]: a for a in attempt.answers or []}
    items = []
    for q in attempt.questions:
        a = by_q.get(q["id"], {})
        items.append({
            "id": q["id"], "type": q["type"], "topic": q["topic"], "subtopic": q["subtopic"],
            "question": q["question"], "options": q["options"],
            "correct_answer": q["correct_answer"], "explanation": q["explanation"],
            "citation": q["citation"], "source_excerpt": q["source_excerpt"],
            "response": a.get("response", ""), "verdict": a.get("verdict"),
            "score": a.get("score"), "feedback": a.get("feedback", ""),
        })
    return {
        "id": attempt.id,
        "attempt_number": attempt.attempt_number,
        "created_at": attempt.created_at,
        "submitted_at": attempt.submitted_at,
        "score_pct": attempt.score_pct,
        "skipped_topics": (attempt.topic_results or {}).get("skipped_topics", []),
        "items": items,
    }


# ============================================================ Step 6 =====
# Gap report: quiz results -> Weak / Medium / Strong per topic, with a reason.
# Classification and priority are plain rules (no LLM); only the one-line
# diagnostic reason is written by the LLM, from the student's own mistakes.

WEAK_BELOW = 0.50
STRONG_FROM = 0.80
STATUS_ORDER = {"Weak": 0, "Medium": 1, "Strong": 2, "Not tested": 3}


def classify_topic_gap(correct: float, total: int, exam_frequency: int) -> dict:
    """Thresholds and priority formula from the reference guide."""
    accuracy = (correct / total) if total > 0 else 0.0
    if accuracy < WEAK_BELOW:
        status, color = "Weak", "red"
    elif accuracy < STRONG_FROM:
        status, color = "Medium", "yellow"
    else:
        status, color = "Strong", "green"
    # Higher score = higher urgency: knowledge deficit x exam importance.
    priority_score = round((1.0 - accuracy) * (1 + exam_frequency * 0.2), 2)
    return {
        "accuracy_pct": round(accuracy * 100, 1),
        "status": status,
        "badge_color": color,
        "priority_score": priority_score,
    }


def _high_weightage_cutoff(frequencies: list[int]) -> float:
    """A topic counts as 'high weightage' when it appears in past papers at least
    as often as the median topic (and at least once)."""
    nonzero = sorted(f for f in frequencies if f > 0)
    if not nonzero:
        return float("inf")
    return max(1, nonzero[len(nonzero) // 2])


def _fallback_reason(entry: dict) -> str:
    """Plain, data-only reason used when the LLM is unavailable."""
    wrong = [m for m in entry["missed"]]
    n_wrong = len(wrong)
    total = entry["questions_graded"]
    if n_wrong == 0:
        return f"Answered all {total} question{'s' if total != 1 else ''} on this topic correctly."
    subs = Counter(m["subtopic"] for m in wrong if m["subtopic"])
    if not subs:
        focus = ""
    elif len(subs) == 1:
        focus = f", on {next(iter(subs))}"
    else:
        ranked = subs.most_common()
        if ranked[0][1] > ranked[1][1]:
            focus = f", mostly on {ranked[0][0]}"
        else:  # a tie: name them instead of picking one
            names = [name for name, _ in ranked[:3]]
            focus = ", on " + (" and ".join(names) if len(names) == 2 else ", ".join(names[:-1]) + " and " + names[-1])
    return f"Missed {n_wrong} of {total} question{'s' if total != 1 else ''}{focus}."


def _llm_reasons(entries: list[dict]) -> dict[str, str]:
    """One LLM call for all topics that have mistakes (Stage B, no retrieval:
    its only input is the student's own quiz results)."""
    blocks = []
    for e in entries:
        lines = [f"=== TOPIC: {e['topic']} — {e['correct']:g} of {e['questions_graded']} correct"]
        for m in e["missed"]:
            lines.append(
                f"- Subtopic: {m['subtopic'] or 'general'}\n"
                f"  Question: {m['question']}\n"
                f"  Student answered: {m['response'] or '(no answer)'}\n"
                f"  Correct answer: {m['correct_answer']}\n"
                f"  Verdict: {m['verdict']}"
            )
        blocks.append("\n".join(lines))
    prompt = f"""You are diagnosing a student's knowledge gaps from their quiz results.

STRICT RULES:
1. Use ONLY the results below. Do not invent questions, scores or facts.
2. For each topic write ONE concise diagnostic sentence (max ~30 words) that states
   how many questions were missed and what specifically the student got wrong or
   confused, e.g. "Missed 3/4 questions on Thermodynamics, specifically failing to
   apply the First Law to adiabatic processes."
3. Name the concept, not the question number. Do not give study advice.
4. Return one entry per topic, with "topic" copied exactly from the header.

{chr(10).join(blocks)}
"""
    result: TopicReasonSet = generate_json(prompt, TopicReasonSet, temperature=0.2)
    return {_norm(r.topic): r.reason.strip() for r in result.reasons if r.reason.strip()}


def build_gap_report(db: Session, user_id: int, attempt: QuizAttempt) -> dict:
    topics = (db.query(Topic).filter_by(user_id=user_id, parent_id=None)
              .order_by(Topic.order_index).all())
    answers = {a["question_id"]: a for a in attempt.answers or []}

    # Aggregate this attempt's results by topic name.
    per_topic: dict[str, dict] = {}
    for q in attempt.questions:
        a = answers.get(q["id"], {})
        score = a.get("score")
        e = per_topic.setdefault(_norm(q["topic"]), {"correct": 0.0, "graded": 0, "missed": [], "subtopics": {}})
        if score is None:
            continue  # ungraded answers are left out, not counted as wrong
        e["correct"] += score
        e["graded"] += 1
        sub = e["subtopics"].setdefault(q.get("subtopic") or "", {"correct": 0.0, "total": 0})
        sub["correct"] += score
        sub["total"] += 1
        if score < 1.0:
            e["missed"].append({
                "question_id": q["id"],
                "subtopic": q.get("subtopic") or "",
                "question": q["question"],
                "response": a.get("response", ""),
                "correct_answer": q["correct_answer"],
                "verdict": a.get("verdict"),
                "feedback": a.get("feedback", ""),
                "citation": q["citation"],
            })

    cutoff = _high_weightage_cutoff([t.past_paper_frequency or 0 for t in topics])
    report = []
    for t in topics:
        freq = t.past_paper_frequency or 0
        e = per_topic.get(_norm(t.name))
        if e and e["graded"] > 0:
            entry = {
                "topic_id": t.id, "topic": t.name, "past_paper_frequency": freq,
                "tested": True, "correct": e["correct"], "questions_graded": e["graded"],
                **classify_topic_gap(e["correct"], e["graded"], freq),
                "missed": e["missed"],
                "subtopics": [
                    {"name": name, "correct": v["correct"], "total": v["total"],
                     "accuracy_pct": round(100 * v["correct"] / v["total"], 1)}
                    for name, v in e["subtopics"].items() if name
                ],
            }
        else:
            high = freq >= cutoff
            entry = {
                "topic_id": t.id, "topic": t.name, "past_paper_frequency": freq,
                "tested": False, "correct": 0, "questions_graded": 0,
                "accuracy_pct": None,
                # Unattempted high-weightage topics count as Weak (reference guide).
                "status": "Weak" if high else "Not tested",
                "badge_color": "red" if high else "gray",
                "priority_score": round(1 + freq * 0.2, 2) if high else 0.0,
                "missed": [], "subtopics": [],
                "reason": (
                    f"Not tested yet — your study material does not cover it, but it appears in "
                    f"{freq} past-paper question{'s' if freq != 1 else ''}. Add notes for this topic."
                    if high else
                    "Not tested yet — your study material does not cover this topic."
                ),
            }
        report.append(entry)

    # Reasons for tested topics: LLM for topics with mistakes, plain text otherwise.
    with_mistakes = [e for e in report if e["tested"] and e["missed"]]
    reasons_by = "ai"
    llm = {}
    if with_mistakes:
        try:
            llm = _llm_reasons(with_mistakes)
        except Exception:
            reasons_by = "fallback"
    for e in report:
        if e["tested"]:
            e["reason"] = llm.get(_norm(e["topic"])) or _fallback_reason(e)
            if e["missed"] and _norm(e["topic"]) not in llm:
                reasons_by = "fallback"

    report.sort(key=lambda e: (STATUS_ORDER[e["status"]], -e["priority_score"], e["topic"]))
    counts = Counter(e["status"] for e in report)
    return {
        "attempt_id": attempt.id,
        "attempt_number": attempt.attempt_number,
        "score_pct": attempt.score_pct,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "reasons_by": reasons_by,  # "ai" or "fallback" (LLM unavailable)
        "counts": {k: counts.get(k, 0) for k in STATUS_ORDER},
        "topics": report,
    }


def get_gap_report(db: Session, user_id: int, attempt_id: int | None = None, refresh: bool = False) -> dict | None:
    """Gap report for a submitted attempt (default: the latest). Cached on the
    attempt; rebuilt if asked, or if the reasons were fallback text last time."""
    q = db.query(QuizAttempt).filter(QuizAttempt.user_id == user_id, QuizAttempt.submitted_at.isnot(None))
    attempt = (q.filter(QuizAttempt.id == attempt_id).first() if attempt_id
               else q.order_by(QuizAttempt.attempt_number.desc()).first())
    if attempt is None:
        return None
    cached = (attempt.topic_results or {}).get("gap_report")
    if cached and not refresh and cached.get("reasons_by") == "ai":
        return cached
    report = build_gap_report(db, user_id, attempt)
    attempt.topic_results = {**(attempt.topic_results or {}), "gap_report": report}
    db.commit()
    return report


# ============================================================ Step 7 =====
# Adaptive revision plan + progress dashboard.
#
# Plan: the time budget is split across topics by the priority formula
# (1 - accuracy) x (1 + 0.2 x exam frequency) on the server, so the plan always
# fits the student's hours and puts the weakest, most-examined topics first.
# The LLM then writes what to do in each study session, using only the gap
# report (sections to re-read, mistakes, past-paper questions).
# When a newer quiz is submitted, the plan is rebuilt automatically, so
# mastered topics shrink or drop out.

SLOT_MIN = 15            # minutes are allocated in 15-minute units
MIN_TOPIC_MIN = 30       # a weak/medium topic in the plan gets at least this
MAX_SESSION_MIN = 60     # longest single study session
STRONG_REVIEW_MIN = 15   # quick review for strong topics, if time allows
RETAKE_MIN = 20          # final session: retake the diagnostic quiz
UNTESTED_CAP_MIN = 60    # untested topics: one session to add material and start


def _allocate_minutes(topics: list[dict], study_min: int) -> tuple[dict[str, int], list[dict]]:
    """Split the study time across Weak/Medium topics by priority (and give
    Strong topics a short review if there is room). Returns (minutes, excluded)."""
    need = [t for t in topics if t["status"] in ("Weak", "Medium")]
    strong = [t for t in topics if t["status"] == "Strong"]
    excluded = [{"topic": t["topic"], "why": "Not in your study material and rarely examined"}
                for t in topics if t["status"] == "Not tested"]

    units = study_min // SLOT_MIN
    min_units = MIN_TOPIC_MIN // SLOT_MIN
    need.sort(key=lambda t: -t["priority_score"])

    # Not enough time for every topic: keep the highest-priority ones.
    fit = max(0, units // min_units) if need else 0
    for t in need[fit:]:
        excluded.append({"topic": t["topic"], "why": "Not enough time — lower priority than the topics above"})
    need = need[:fit]

    alloc: dict[str, int] = {t["topic"]: min_units for t in need}
    spare = units - min_units * len(need)

    # Strong topics: a quick review only when weak/medium topics already have
    # at least an hour each.
    review_units = STRONG_REVIEW_MIN // SLOT_MIN
    if strong and spare - review_units * len(strong) >= len(need) * (60 // SLOT_MIN - min_units):
        for t in strong:
            alloc[t["topic"]] = review_units
        spare -= review_units * len(strong)
    else:
        for t in strong:
            excluded.append({"topic": t["topic"], "why": "Already strong — no revision needed"})

    # Remaining time in proportion to priority (largest remainder rounding).
    total_w = sum(t["priority_score"] for t in need)
    if need and spare > 0 and total_w > 0:
        shares = [(t["topic"], spare * t["priority_score"] / total_w) for t in need]
        for name, share in shares:
            alloc[name] += int(share)
        left = spare - sum(int(s) for _, s in shares)
        for name, share in sorted(shares, key=lambda x: -(x[1] - int(x[1])))[:left]:
            alloc[name] += 1

    # Untested topics can't be studied from the uploads yet (the plan can only say
    # "add material"), so cap them and give the extra time to tested topics.
    cap = UNTESTED_CAP_MIN // SLOT_MIN
    untested = {t["topic"] for t in need if t["accuracy_pct"] is None}
    tested = [t for t in need if t["accuracy_pct"] is not None]
    surplus = sum(max(0, alloc[n] - cap) for n in untested)
    for n in untested:
        alloc[n] = min(alloc[n], cap)
    if tested:
        i = 0
        while surplus > 0:  # hand back one slot at a time, highest priority first
            alloc[tested[i % len(tested)]["topic"]] += 1
            surplus -= 1
            i += 1
    return {k: v * SLOT_MIN for k, v in alloc.items()}, excluded


def _schedule(order: list[str], minutes: dict[str, int], days: int, day_min: int) -> list[list[dict]]:
    """Cut each topic into sessions of up to an hour, interleave topics
    (round-robin in priority order, so revision is spaced), then fill the days."""
    queues = {t: [] for t in order}
    for t in order:
        left = minutes[t]
        while left > 0:
            m = min(MAX_SESSION_MIN, left)
            queues[t].append(m)
            left -= m
    stream = []
    while any(queues.values()):
        for t in order:
            if queues[t]:
                stream.append({"topic": t, "minutes": queues[t].pop(0)})

    plan_days: list[list[dict]] = [[] for _ in range(days)]
    d, used = 0, 0
    for s in stream:
        m = s["minutes"]
        while m > 0 and d < days:
            room = day_min - used
            if room < SLOT_MIN:
                d, used = d + 1, 0
                continue
            take = min(m, room)
            plan_days[d].append({"topic": s["topic"], "minutes": take})
            used += take
            m -= take
    return plan_days


def _topic_material(db: Session, user_id: int, report: dict) -> dict[str, dict]:
    """Everything the plan may refer to, per topic — all from the student's own data."""
    tree = {t["name"]: t for t in get_topic_map(db, user_id)["topics"]}
    info = {}
    for t in report["topics"]:
        node = tree.get(t["topic"], {})
        past = list(node.get("past_questions", []))
        for s in node.get("subtopics", []):
            past += s.get("past_questions", [])
        weak_subs = [s["name"] for s in t["subtopics"] if s["accuracy_pct"] < 80]
        info[t["topic"]] = {
            "status": t["status"],
            "accuracy_pct": t["accuracy_pct"],
            "reason": t["reason"],
            "weak_subtopics": weak_subs,
            "sections": list(dict.fromkeys(m["citation"] for m in t["missed"]))[:3],
            "missed_concepts": [m["question"] for m in t["missed"]][:4],
            "past_questions": [q["text"] for q in past][:4],
        }
    return info


def _fallback_activity(topic: str, info: dict, k: int) -> tuple[str, str]:
    """Data-only session text, used when the LLM is unavailable. k = session index."""
    subs = ", ".join(info["weak_subtopics"]) or topic
    if info["status"] == "Strong":
        return "Quick review", f"Skim your notes on {topic} and check you can still explain the key ideas."
    if info["accuracy_pct"] is None:  # untested
        pq = info["past_questions"][0] if info["past_questions"] else None
        return ("Get material and learn the basics",
                f"Your uploads don't cover {topic} yet — add notes or a chapter for it."
                + (f" Then try this past-paper question: \"{pq}\"" if pq else ""))
    if k == 0:
        # The exact sections are listed under each session, so don't repeat them here.
        where = (f"the section{'s' if len(info['sections']) > 1 else ''} shown below"
                 if info["sections"] else f"your notes on {topic}")
        return f"Re-learn: {subs}", f"Re-read {where}, focusing on {subs}."
    if k == 1:
        return "Fix your mistakes", "Redo the questions you missed and explain each correct answer in your own words."
    pq = info["past_questions"][(k - 2) % len(info["past_questions"])] if info["past_questions"] else None
    return ("Exam practice",
            f"Answer this past-paper question without notes, then check: \"{pq}\"" if pq
            else f"Write a one-page summary of {topic} from memory, then check it against your notes.")


def _llm_sessions(sessions: list[dict], info: dict[str, dict]) -> dict[str, dict]:
    """Stage B: the LLM writes focus/activity for each fixed session."""
    topic_blocks = []
    for name in dict.fromkeys(s["topic"] for s in sessions):
        i = info[name]
        acc = "not tested" if i["accuracy_pct"] is None else f"{i['accuracy_pct']}%"
        topic_blocks.append(
            f"=== {name} — {i['status']} ({acc})\n"
            f"Diagnosis: {i['reason']}\n"
            f"Weak subtopics: {', '.join(i['weak_subtopics']) or '-'}\n"
            f"Sections to re-read: {'; '.join(i['sections']) or '-'}\n"
            f"Questions the student got wrong: {' | '.join(i['missed_concepts']) or '-'}\n"
            f"Past-paper questions: {' | '.join(i['past_questions']) or '-'}"
        )
    session_lines = [f"{s['id']}: Day {s['day']}, {s['topic']}, {s['minutes']} min" for s in sessions]
    prompt = f"""You are writing a student's day-by-day revision plan. The schedule below is fixed
(which topic, which day, how many minutes). For EACH session write what to do.

STRICT RULES:
1. Use ONLY the topic information below. Do not invent sources, page numbers or questions.
   When pointing to material, name only the section heading from a "Sections to re-read"
   entry (e.g. "3.2 Anaerobic Respiration"). Never write the file name or page number:
   the exact source is already shown to the student under each session.
2. "focus": a short title (max 8 words) — the specific subtopic or skill.
3. "activity": 1-2 concrete sentences the student can do in the given minutes
   (e.g. re-read a named section, redo a missed question, answer a listed past-paper question).
4. When a topic has several sessions, make them progress: understand -> fix mistakes -> exam practice.
5. "Not tested" topics are missing from the student's material: tell them to add notes first.
6. "Strong" topics get only a quick review.
7. Return one entry per session id.

Topics:
{chr(10).join(topic_blocks)}

Sessions:
{chr(10).join(session_lines)}
"""
    result: PlanSessionSet = generate_json(prompt, PlanSessionSet, temperature=0.3)
    return {s.session_id.strip(): {"focus": s.focus.strip(), "activity": s.activity.strip()}
            for s in result.sessions}


def build_revision_plan(db: Session, user_id: int, days: int, hours_per_day: float) -> RevisionPlan:
    days = max(1, min(int(days), 60))
    hours_per_day = max(0.5, min(float(hours_per_day), 12.0))
    report = get_gap_report(db, user_id)
    if report is None:
        raise ValueError("Take the diagnostic quiz first — the plan is built from your gap report.")

    day_min = int(hours_per_day * 60) // SLOT_MIN * SLOT_MIN  # whole 15-min slots
    budget = days * day_min
    retake = RETAKE_MIN if budget >= 2 * RETAKE_MIN + MIN_TOPIC_MIN else 0
    minutes, excluded = _allocate_minutes(report["topics"], budget - retake)
    if not minutes:
        raise ValueError("Not enough time to plan any topic. Increase the days or hours.")

    prio = {t["topic"]: t for t in report["topics"]}
    order = sorted(minutes, key=lambda n: (STATUS_ORDER[prio[n]["status"]], -prio[n]["priority_score"]))
    plan_days = _schedule(order, minutes, days, day_min)

    # Final session: retake the quiz so the plan can adapt.
    if retake:
        for d in range(days - 1, -1, -1):
            if day_min - sum(s["minutes"] for s in plan_days[d]) >= retake:
                plan_days[d].append({"topic": "__retake__", "minutes": retake})
                break

    info = _topic_material(db, user_id, report)
    sessions, per_topic_k = [], {}
    for d, day in enumerate(plan_days, start=1):
        for s in day:
            s["day"] = d
            s["id"] = f"s{len(sessions) + 1}"
            if s["topic"] != "__retake__":
                s["k"] = per_topic_k.get(s["topic"], 0)
                per_topic_k[s["topic"]] = s["k"] + 1
            sessions.append(s)

    study_sessions = [s for s in sessions if s["topic"] != "__retake__"]
    generated_by = "ai"
    try:
        written = _llm_sessions(study_sessions, info)
    except Exception:
        written, generated_by = {}, "fallback"

    for s in sessions:
        if s["topic"] == "__retake__":
            s.update(topic="Re-test", status="", focus="Retake the diagnostic quiz",
                     activity="Take a new quiz on the Quiz page. Your gap report and this plan will update with the results.",
                     sources=[])
            continue
        i = info[s["topic"]]
        w = written.get(s["id"])
        if not w or not w["focus"] or not w["activity"]:
            w = dict(zip(("focus", "activity"), _fallback_activity(s["topic"], i, s["k"])))
            if generated_by == "ai":
                generated_by = "partial"
        s.update(status=i["status"], focus=w["focus"], activity=w["activity"], sources=i["sections"])
        s.pop("k", None)

    topics_out = [
        {"topic": n, "status": prio[n]["status"], "accuracy_pct": prio[n]["accuracy_pct"],
         "priority_score": prio[n]["priority_score"], "minutes": minutes[n]}
        for n in order
    ]

    # What changed since the previous plan (shows the plan adapting).
    previous = (db.query(RevisionPlan).filter_by(user_id=user_id)
                .order_by(RevisionPlan.id.desc()).first())
    changes = []
    if previous and isinstance(previous.plan, dict):
        old = {t["topic"]: t for t in previous.plan.get("topics", [])}
        new = {t["topic"]: t for t in topics_out}
        for name, t in old.items():
            if name not in new:
                now = prio.get(name, {}).get("status", "removed")
                changes.append(f"{name}: removed from the plan (now {now})." if now == "Strong"
                               else f"{name}: removed from the plan.")
        for name, t in new.items():
            o = old.get(name)
            if o is None:
                changes.append(f"{name}: added ({t['status']}, {t['minutes']} min).")
            elif o["status"] != t["status"] or o["minutes"] != t["minutes"]:
                changes.append(f"{name}: {o['status']} → {t['status']}, {o['minutes']} → {t['minutes']} min.")

    plan = RevisionPlan(
        user_id=user_id,
        quiz_attempt_id=report["attempt_id"],
        days_available=days,
        hours_per_day=hours_per_day,
        plan={
            "based_on_attempt": report["attempt_number"],
            "generated_by": generated_by,   # "ai", "partial" or "fallback"
            "budget_minutes": budget,
            "topics": topics_out,
            "excluded": excluded,
            "changes": changes,
            "days": [
                {"day": d, "minutes": sum(s["minutes"] for s in day),
                 "sessions": [{k: s[k] for k in ("id", "topic", "status", "minutes", "focus", "activity", "sources")}
                              for s in day]}
                for d, day in enumerate(plan_days, start=1)
            ],
        },
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


def plan_out(plan: RevisionPlan, auto_updated: bool = False) -> dict:
    return {
        "id": plan.id,
        "days_available": plan.days_available,
        "hours_per_day": plan.hours_per_day,
        "created_at": plan.created_at,
        "auto_updated": auto_updated,
        **plan.plan,
    }


def get_current_plan(db: Session, user_id: int) -> dict | None:
    """Latest plan. If a newer quiz has been submitted since it was made, the
    plan is rebuilt with the same time budget (the adaptive part)."""
    plan = (db.query(RevisionPlan).filter_by(user_id=user_id)
            .order_by(RevisionPlan.id.desc()).first())
    if plan is None:
        return None
    latest = (db.query(QuizAttempt)
              .filter(QuizAttempt.user_id == user_id, QuizAttempt.submitted_at.isnot(None))
              .order_by(QuizAttempt.attempt_number.desc()).first())
    if latest and latest.id != plan.quiz_attempt_id:
        new = build_revision_plan(db, user_id, plan.days_available, plan.hours_per_day)
        return plan_out(new, auto_updated=True)
    return plan_out(plan)


# --------------------------------------------------------- progress (Step 7) --

def _topic_scores(attempt: QuizAttempt) -> dict[str, tuple[float, int]]:
    """{topic name: (points, graded questions)} for one submitted attempt."""
    answers = {a["question_id"]: a for a in attempt.answers or []}
    out: dict[str, list] = {}
    for q in attempt.questions or []:
        score = answers.get(q["id"], {}).get("score")
        if score is None:
            continue
        e = out.setdefault(q["topic"], [0.0, 0])
        e[0] += score
        e[1] += 1
    return {k: (v[0], v[1]) for k, v in out.items()}


def get_progress(db: Session, user_id: int) -> dict:
    """Score history across attempts, overall and per topic (no LLM involved)."""
    attempts = (db.query(QuizAttempt)
                .filter(QuizAttempt.user_id == user_id, QuizAttempt.submitted_at.isnot(None))
                .order_by(QuizAttempt.attempt_number).all())
    topic_order = [t.name for t in db.query(Topic).filter_by(user_id=user_id, parent_id=None)
                   .order_by(Topic.order_index)]
    history = []
    for a in attempts:
        scores = _topic_scores(a)
        history.append({
            "attempt_number": a.attempt_number,
            "submitted_at": a.submitted_at,
            "score_pct": a.score_pct,
            "topics": {name: round(100 * pts / n, 1) for name, (pts, n) in scores.items() if n},
        })
        for name in scores:
            if name not in topic_order:
                topic_order.append(name)

    topics = []
    for name in topic_order:
        series = [{"attempt_number": h["attempt_number"], "accuracy_pct": h["topics"][name]}
                  for h in history if name in h["topics"]]
        if not series:
            topics.append({"topic": name, "series": [], "first": None, "latest": None,
                           "change": None, "status": "Not tested"})
            continue
        first, latest = series[0]["accuracy_pct"], series[-1]["accuracy_pct"]
        topics.append({
            "topic": name, "series": series, "first": first, "latest": latest,
            "change": round(latest - first, 1) if len(series) > 1 else None,
            "status": classify_topic_gap(latest / 100, 1, 0)["status"],
        })
    return {"attempts": history, "topics": topics}
