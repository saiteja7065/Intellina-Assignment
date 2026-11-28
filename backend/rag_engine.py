"""Separated Retrieval (ChromaDB) and Generation (LLM) logic.

Two stages, kept in separate functions (Step 4):

  Stage A - RETRIEVAL (retrieve_topic_context, get_all_chunks)
      Deterministic vector search in the student's own ChromaDB collection,
      filtered by user_id and doc_type. No LLM call.

  Stage B - GENERATION (answer_from_context, generate_json)
      The LLM receives only the chunks Stage A returned, numbered [S1]..[Sn],
      and must cite those IDs. Citation text is built on the server from chunk
      metadata, never written by the model, and unknown IDs are discarded.
"""
import os
import re
import time

import chromadb
from google import genai
from google.genai import types

from pydantic import BaseModel

from database import CHROMA_DIR, DOC_TYPE_STUDY_MATERIAL

GENERATION_MODEL = "gemini-3.5-flash"
EMBEDDING_MODEL = "gemini-embedding-001"
GENAI_TIMEOUT_MS = 120_000  # fail fast instead of hanging on a stuck request
EMBEDDING_DIM = 768
_EMBED_BATCH = 100  # max texts per embed_content request

# Retrieval settings (Step 4): top 3-5 chunks, and ignore chunks that are
# not actually about the query so the LLM is never handed unrelated text.
DEFAULT_TOP_K = 4
MAX_TOP_K = 5
MIN_RETRIEVAL_SIMILARITY = 0.60  # calibrated on sample notes: off-topic text scores < 0.56

NOT_COVERED_MESSAGE = "Your uploaded study material does not cover this."

_chroma = chromadb.PersistentClient(path=str(CHROMA_DIR))
_genai_client = None


def get_genai_client() -> genai.Client:
    global _genai_client
    if _genai_client is None:
        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not set in .env")
        _genai_client = genai.Client(
            api_key=key,
            # structured JSON output requires the v1beta API
            http_options=types.HttpOptions(timeout=GENAI_TIMEOUT_MS, api_version="v1beta"),
        )
    return _genai_client


def get_user_collection(user_id: int):
    """Each student gets their own collection, so searches never cross users."""
    return _chroma.get_or_create_collection(
        name=f"user_{user_id}_materials",
        metadata={"hnsw:space": "cosine"},
    )


class AIQuotaError(RuntimeError):
    """The Gemini API key has used up its quota; retrying now will not help."""


_MAX_RETRY_WAIT_S = 30


def _call_gemini(fn):
    """Run one Gemini request, retrying only errors that can clear up soon
    (per-minute rate limits, temporary server errors)."""
    for attempt in range(4):
        try:
            return fn()
        except Exception as exc:
            msg = str(exc)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                if "PerDay" in msg or "per day" in msg.lower():
                    raise AIQuotaError(
                        "The daily Gemini API quota for this key is used up. "
                        "It resets every 24 hours; try again later or use a key with a higher quota."
                    ) from exc
                delay = re.search(r"retryDelay['\"]?:\s*['\"]?(\d+(?:\.\d+)?)s", msg)
                wait = float(delay.group(1)) if delay else 2 ** (attempt + 2)
                if attempt == 3 or wait > _MAX_RETRY_WAIT_S:
                    raise AIQuotaError(
                        "The Gemini API rate limit was reached. Please wait a minute and try again."
                    ) from exc
                time.sleep(wait + 1)
            elif any(code in msg for code in ("500", "503", "UNAVAILABLE", "INTERNAL")) and attempt < 3:
                time.sleep(2 ** (attempt + 2))
            else:
                raise


def _embed(texts: list[str], task_type: str) -> list[list[float]]:
    client = get_genai_client()
    vectors: list[list[float]] = []
    for start in range(0, len(texts), _EMBED_BATCH):
        batch = texts[start : start + _EMBED_BATCH]
        resp = _call_gemini(lambda: client.models.embed_content(
            model=EMBEDDING_MODEL,
            contents=batch,
            config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=EMBEDDING_DIM),
        ))
        vectors.extend(e.values for e in resp.embeddings)
    return vectors


def embed_documents(texts: list[str]) -> list[list[float]]:
    """Embeddings for stored chunks."""
    return _embed(texts, "RETRIEVAL_DOCUMENT")


def embed_query(text: str) -> list[float]:
    """Embedding for a search query (topic name, question, chat message)."""
    return _embed([text], "RETRIEVAL_QUERY")[0]


def embed_queries(texts: list[str]) -> list[list[float]]:
    return _embed(texts, "RETRIEVAL_QUERY")


# =================================================================
# RETRIEVAL ONLY — deterministic reads from the vector store, no LLM
# =================================================================

def get_all_chunks(user_id: int, doc_type: str) -> list[dict]:
    """Every chunk of one category, in document and reading order.
    Used where the whole document is needed (syllabus, past papers)."""
    res = get_user_collection(user_id).get(
        where={"doc_type": doc_type}, include=["documents", "metadatas"]
    )
    blocks = [
        {"content": doc, "metadata": meta, "citation": format_citation(meta)}
        for doc, meta in zip(res["documents"], res["metadatas"])
    ]
    blocks.sort(key=lambda b: (b["metadata"]["document_id"], b["metadata"]["chunk_index"]))
    return blocks


def format_citation(meta: dict) -> str:
    """Citation built from stored metadata — never from LLM output."""
    parts = [meta["filename"]]
    if meta.get("page"):
        parts.append(f"Page {meta['page']}")
    if meta.get("section_heading"):
        parts.append(meta["section_heading"])
    return ", ".join(parts)


def retrieve_topic_context(
    user_id: int,
    query: str,
    top_k: int = DEFAULT_TOP_K,
    doc_type: str = DOC_TYPE_STUDY_MATERIAL,
    min_similarity: float = MIN_RETRIEVAL_SIMILARITY,
) -> list[dict]:
    """STAGE A — RETRIEVAL. Semantic search over the student's own material.

    Filters strictly by user_id and doc_type, returns at most `top_k` chunks
    (3-5) that clear `min_similarity`. No LLM is involved here, so what comes
    back is exactly what exists in the uploaded files.
    """
    top_k = max(1, min(top_k, MAX_TOP_K))
    collection = get_user_collection(user_id)
    if collection.count() == 0:
        return []
    res = collection.query(
        query_embeddings=[embed_query(query)],
        n_results=top_k,
        where={"$and": [{"user_id": user_id}, {"doc_type": doc_type}]},
        include=["documents", "metadatas", "distances"],
    )
    blocks = []
    for chunk_id, doc, meta, dist in zip(
        res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]
    ):
        similarity = round(1.0 - dist, 3)
        if similarity < min_similarity:
            continue
        blocks.append({
            "chunk_id": chunk_id,
            "content": doc,
            "metadata": meta,
            "citation": format_citation(meta),
            "similarity": similarity,
        })
    return blocks


def get_topic_collection(user_id: int, reset: bool = False):
    """Vector index of the student's syllabus topics, used to match past-paper
    questions to topics by similarity (Step 3)."""
    name = f"user_{user_id}_topics"
    if reset:
        try:
            _chroma.delete_collection(name)
        except Exception:
            pass
    return _chroma.get_or_create_collection(name=name, metadata={"hnsw:space": "cosine"})


# =================================================================
# GENERATION ONLY — the LLM sees nothing except the prompt it is given
# =================================================================

def generate_json(prompt: str, schema, temperature: float = 0.2):
    """Call Gemini with a Pydantic response schema and return the parsed object."""
    client = get_genai_client()
    resp = _call_gemini(lambda: client.models.generate_content(
        model=GENERATION_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=schema,
            temperature=temperature,
        ),
    ))
    if resp.parsed is not None:
        return resp.parsed
    return schema.model_validate_json(resp.text)


GROUNDING_RULES = """STRICT RULES:
1. Use ONLY the information in the Context below. Do not use outside knowledge,
   even if you know the topic well.
2. If the Context does not contain the answer, say that the material does not cover it.
3. Every source in the Context has an ID like [S1]. Cite the IDs of the sources
   you used. Only cite IDs that appear in the Context."""


def build_context(blocks: list[dict]) -> str:
    """Number the retrieved chunks [S1], [S2], ... with their file/page labels."""
    return "\n\n".join(
        f"[S{i}] ({b['citation']})\n{b['content']}" for i, b in enumerate(blocks, start=1)
    )


def resolve_sources(blocks: list[dict], source_ids: list[str]) -> list[dict]:
    """Map the LLM's cited IDs back to the real chunks. Unknown IDs are dropped,
    so a citation can never point at something that was not retrieved."""
    by_id = {f"S{i}": b for i, b in enumerate(blocks, start=1)}
    out, seen = [], set()
    for sid in source_ids:
        key = sid.strip().strip("[]").upper()
        if key in by_id and key not in seen:
            seen.add(key)
            b = by_id[key]
            out.append({
                "id": key,
                "citation": b["citation"],
                "filename": b["metadata"]["filename"],
                "page": b["metadata"].get("page") or None,
                "section_heading": b["metadata"].get("section_heading") or None,
                "excerpt": b["content"],
            })
    return out


class GroundedAnswer(BaseModel):
    covered: bool          # False when the context does not answer the question
    answer: str
    source_ids: list[str]  # e.g. ["S1", "S3"]


def answer_from_context(question: str, blocks: list[dict], topic: str = "",
                        history: list[dict] | None = None) -> dict:
    """STAGE B — GENERATION. Answers using only the chunks from Stage A.
    `history` (earlier chat turns) only helps interpret follow-up questions;
    it is never a source of facts."""
    if not blocks:  # nothing relevant was retrieved: don't even call the LLM
        return {"covered": False, "answer": NOT_COVERED_MESSAGE, "sources": []}

    convo = ""
    if history:
        turns = "\n".join(f"{h['role'].capitalize()}: {h['content'][:600]}" for h in history[-4:])
        convo = ("\nConversation so far (use it ONLY to understand what the student is asking; "
                 f"it is NOT a source of facts):\n{turns}\n")
    topic_line = f'\nThe student is studying the topic "{topic}".\n' if topic else ""

    prompt = f"""You are a study assistant that explains topics from a student's own notes.

{GROUNDING_RULES}
4. If the material does not cover the question, set "covered" to false, set "answer"
   to "{NOT_COVERED_MESSAGE}" and return no source IDs.
5. Explain clearly for a student, in a few short paragraphs or bullet points.
   Do not write the [S1] markers inside the answer text; list them in "source_ids".
{topic_line}{convo}
Context:
{build_context(blocks)}

Student's question: {question}
"""
    result: GroundedAnswer = generate_json(prompt, GroundedAnswer, temperature=0.2)
    sources = resolve_sources(blocks, result.source_ids)
    if not result.covered or not sources:
        # An answer with no valid citation is treated as ungrounded.
        return {"covered": False, "answer": NOT_COVERED_MESSAGE, "sources": []}
    return {"covered": True, "answer": result.answer.strip(), "sources": sources}


def grounded_answer(user_id: int, question: str, top_k: int = DEFAULT_TOP_K,
                    topic: str = "", history: list[dict] | None = None) -> dict:
    """Full RAG pipeline: Stage A retrieval, then Stage B generation."""
    # The search query adds the topic and the previous question, so a short
    # follow-up ("explain that more simply") still finds the right material.
    parts = [topic] if topic else []
    if history:
        last_user = next((h["content"] for h in reversed(history) if h["role"] == "user"), "")
        if last_user and len(question.split()) < 8:
            parts.append(last_user[:200])
    parts.append(question)
    query = ": ".join(parts)

    blocks = retrieve_topic_context(user_id, query, top_k=top_k)                     # Stage A
    result = answer_from_context(question, blocks, topic=topic, history=history)    # Stage B
    result["retrieved"] = [
        {"citation": b["citation"], "similarity": b["similarity"]} for b in blocks
    ]
    return result
