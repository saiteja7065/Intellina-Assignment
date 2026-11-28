"""Pydantic schemas for API requests/responses and structured LLM JSON outputs.

Step 1 defines the auth schemas; later steps add topic map, quiz,
gap report and revision plan schemas here.
"""
from datetime import datetime

from pydantic import BaseModel


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    user_id: int
    email: str
    name: str


class DocumentOut(BaseModel):
    id: int
    filename: str
    doc_type: str
    page_count: int
    chunk_count: int
    uploaded_at: datetime
    warning: str | None = None

    model_config = {"from_attributes": True}


# ------------------------------------------------ Step 3: LLM output schemas --

class ExtractedTopic(BaseModel):
    name: str
    subtopics: list[str]


class ExtractedTopicMap(BaseModel):
    topics: list[ExtractedTopic]


class ExtractedQuestion(BaseModel):
    text: str
    source: str  # the [Source: ...] label of the excerpt it came from


class ExtractedQuestions(BaseModel):
    questions: list[ExtractedQuestion]


# --------------------------------------------------- Step 3: API responses --

class PastQuestionOut(BaseModel):
    text: str
    source: str
    similarity: float


class TopicOut(BaseModel):
    id: int
    name: str
    past_paper_frequency: int
    past_questions: list[PastQuestionOut]
    subtopics: list["TopicOut"] = []


# ------------------------------------------------ Step 5: LLM output schemas --

class GeneratedQuestion(BaseModel):
    type: str              # "mcq" or "short"
    topic: str             # topic name from the section header
    subtopic: str          # which subtopic it tests ("" if none)
    question: str
    options: list[str]     # 4 options for mcq, empty for short
    correct_answer: str    # mcq: exact text of the correct option; short: model answer
    explanation: str       # why the correct answer is correct, from the context
    source_id: str         # e.g. "S2"


class GeneratedQuestionSet(BaseModel):
    questions: list[GeneratedQuestion]


class AnswerEvaluation(BaseModel):
    question_id: str
    verdict: str           # "correct", "partially_correct" or "incorrect"
    feedback: str          # why the student's answer is right or wrong


class AnswerEvaluationSet(BaseModel):
    evaluations: list[AnswerEvaluation]


# ------------------------------------------------ Step 6: LLM output schema --

class TopicReason(BaseModel):
    topic: str
    reason: str


class TopicReasonSet(BaseModel):
    reasons: list[TopicReason]


# ------------------------------------------------ Step 7: LLM output schema --

class PlanSession(BaseModel):
    session_id: str
    focus: str
    activity: str


class PlanSessionSet(BaseModel):
    sessions: list[PlanSession]


class PlanRequest(BaseModel):
    days: int
    hours_per_day: float


# ------------------------------------------------------ Step 5: API models --

class QuizGenerateRequest(BaseModel):
    questions_per_topic: int = 2   # 2-3


class QuizAnswerIn(BaseModel):
    question_id: str
    response: str = ""             # mcq: chosen option text; short: free text


class QuizSubmitRequest(BaseModel):
    answers: list[QuizAnswerIn]


class RetrieveRequest(BaseModel):
    query: str
    top_k: int = 4


class ChatTurn(BaseModel):
    role: str      # "user" or "assistant"
    content: str


class AskRequest(BaseModel):
    question: str
    topic: str = ""                    # optional: the topic being explained
    history: list[ChatTurn] = []       # optional: earlier turns (follow-ups)


class RetrievedChunkOut(BaseModel):
    chunk_id: str
    citation: str
    similarity: float
    content: str


class SourceOut(BaseModel):
    id: str
    citation: str
    filename: str
    page: int | None
    section_heading: str | None
    excerpt: str


class GroundedAnswerOut(BaseModel):
    covered: bool
    answer: str
    sources: list[SourceOut]
    retrieved: list[dict]


class TopicMapOut(BaseModel):
    topics: list[TopicOut]
    total_past_questions: int
    unmatched_questions: list[PastQuestionOut] = []
