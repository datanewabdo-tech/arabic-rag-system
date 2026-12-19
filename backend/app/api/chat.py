"""Chat (SSE), conversations (history, soft delete) and feedback.

Streaming: the answer is validated (citations, language post-check, "not found"
normalisation) before the user sees it, so the stream carries progress events (queued,
started) and then the finished answer, not raw model tokens (D-033).
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import DB, AppSettings, CurrentUser, client_ip, require
from app.api.documents import Svc
from app.api.services import QueueFull
from app.core.settings import Settings
from app.db.models import Conversation, Feedback, Message, User
from app.db.session import get_engine
from app.services.audit import audit

router = APIRouter(tags=["chat"])
Chatter = Annotated[CurrentUser, Depends(require("chat"))]
OwnHistory = Annotated[CurrentUser, Depends(require("view_own_history"))]
DeleteHistory = Annotated[CurrentUser, Depends(require("delete_own_history"))]
AllHistory = Annotated[CurrentUser, Depends(require("view_all_history"))]
TITLE_CHARS = 80
EXCERPT_CHARS = 1500


class AskIn(BaseModel):
    """A question, optionally continuing a conversation."""

    question: str = Field(min_length=1, max_length=4000)
    conversation_id: uuid.UUID | None = None


class SourceOut(BaseModel):
    """A numbered source of an answer (what a citation marker opens)."""

    n: int
    kind: str
    file_name: str
    version_id: str
    document_id: str
    page: int | None = None
    slide: int | None = None
    sheet: str | None = None
    heading_path: str | None = None
    excerpt: str = ""
    cited: bool = False
    chunk_ids: list[str] = Field(default_factory=list)


class FeedbackOut(BaseModel):
    """The viewer's feedback on a message."""

    rating: int
    comment: str


class MessageOut(BaseModel):
    """A stored message."""

    id: uuid.UUID
    role: str
    content: str
    language: str | None
    route: str | None
    not_found: bool
    sources: list[SourceOut]
    error: str | None
    created_at: datetime
    latency_ms: float | None = None
    feedback: FeedbackOut | None = None


class ConversationOut(BaseModel):
    """Conversation summary."""

    id: uuid.UUID
    title: str
    language: str | None
    created_at: datetime
    updated_at: datetime
    deleted: bool = False
    user_id: uuid.UUID | None = None
    username: str | None = None
    messages_count: int | None = None


class ConversationDetail(ConversationOut):
    """Conversation with messages."""

    messages: list[MessageOut]


class ConversationPage(BaseModel):
    """A page of conversations."""

    items: list[ConversationOut]
    total: int


class TitleIn(BaseModel):
    """Rename a conversation."""

    title: str = Field(min_length=1, max_length=200)


class FeedbackIn(BaseModel):
    """Thumbs up (+1) / down (-1) and an optional comment."""

    rating: int = Field(ge=-1, le=1)
    comment: str = Field(default="", max_length=2000)


# --------------------------------------------------------------------------- helpers
def _message_out(m: Message, feedback: Feedback | None = None) -> MessageOut:
    return MessageOut(
        id=m.id,
        role=m.role,
        content=m.content,
        language=m.language,
        route=m.route,
        not_found=m.not_found,
        sources=[SourceOut(**s) for s in (m.sources or [])],
        error=m.error,
        created_at=m.created_at,
        latency_ms=(m.timings_ms or {}).get("total"),
        feedback=FeedbackOut(rating=feedback.rating, comment=feedback.comment)
        if feedback
        else None,
    )


def _conv_out(
    c: Conversation, user: User | None = None, count: int | None = None
) -> ConversationOut:
    return ConversationOut(
        id=c.id,
        title=c.title,
        language=c.language,
        created_at=c.created_at,
        updated_at=c.updated_at,
        deleted=c.deleted_at is not None,
        user_id=c.user_id if user else None,
        username=user.username if user else None,
        messages_count=count,
    )


def _sources(answer: Any) -> list[dict[str, Any]]:
    cited = set(answer.cited)
    return [
        SourceOut(
            n=s.n,
            kind=s.kind,
            file_name=s.file_name,
            version_id=s.version_id,
            document_id=s.document_id,
            page=s.page,
            slide=s.slide,
            sheet=s.sheet,
            heading_path=s.heading_path,
            excerpt=s.text[:EXCERPT_CHARS],
            cited=s.n in cited,
            chunk_ids=list(s.chunk_ids)[:20],
        ).model_dump()
        for s in answer.sources
    ]


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _factory(settings: Settings) -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(settings), expire_on_commit=False)


def _prepare(
    settings: Settings, cu: CurrentUser, body: AskIn, ip: str | None
) -> tuple[uuid.UUID, str, list[tuple[str, str]], str | None, bool]:
    """Store the question; return (conversation id, title, history, previous language, new)."""
    with _factory(settings)() as s:
        new = body.conversation_id is None
        found = None if new else s.get(Conversation, body.conversation_id)
        if new:
            conv = Conversation(user_id=cu.id, title=body.question.strip()[:TITLE_CHARS])
            s.add(conv)
            s.flush()
        elif found is None or found.user_id != cu.id or found.deleted_at is not None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="conversation_not_found")
        else:
            conv = found
        previous = list(
            s.scalars(
                select(Message)
                .where(Message.conversation_id == conv.id, Message.error.is_(None))
                .order_by(Message.created_at.desc())
                .limit(max(settings.history_turns, 0))
            )
        )[::-1]
        history = [(m.role, m.content) for m in previous]
        prev_lang = next((m.language for m in reversed(previous) if m.language), None)
        s.add(Message(conversation_id=conv.id, role="user", content=body.question))
        conv.updated_at = datetime.now(UTC)
        audit(
            s,
            "question_asked",
            user=s.merge(cu.user),
            target_type="conversation",
            target_id=conv.id,
            details={"chars": len(body.question)},
            ip=ip,
        )
        s.commit()
        return conv.id, conv.title, history, prev_lang, new


def _store_answer(
    settings: Settings, conv_id: uuid.UUID, answer: Any | None, model: str, error: str | None
) -> MessageOut:
    with _factory(settings)() as s:
        conv = s.get(Conversation, conv_id)
        if answer is None:
            m = Message(
                conversation_id=conv_id, role="assistant", content="", error=error, model=model
            )
        else:
            m = Message(
                conversation_id=conv_id,
                role="assistant",
                content=answer.text,
                language=answer.language,
                route=answer.route,
                not_found=answer.not_found,
                sources=_sources(answer),
                cited=list(answer.cited),
                error=answer.llm_error if not answer.text else None,
                model=model,
                timings_ms={k: round(v, 1) for k, v in (answer.timings_ms or {}).items()},
            )
        s.add(m)
        if conv is not None:
            conv.updated_at = datetime.now(UTC)
            if answer is not None and not conv.language:
                conv.language = answer.language
        s.commit()
        return _message_out(m)


# --------------------------------------------------------------------------- chat
@router.post("/chat", responses={200: {"content": {"text/event-stream": {}}}})
async def ask(
    body: AskIn, request: Request, settings: AppSettings, svc: Svc, cu: Chatter
) -> StreamingResponse:
    """Ask a question. Server-sent events: ``conversation``, ``queued``, ``started``,
    ``answer`` (the stored message) or ``error``, then ``done``."""
    ip = client_ip(request)
    conv_id, title, history, prev_lang, _ = await anyio.to_thread.run_sync(
        _prepare, settings, cu, body, ip
    )

    async def events() -> AsyncIterator[str]:
        yield _sse("conversation", {"id": str(conv_id), "title": title})
        limiter = svc.limiter
        if limiter.inflight >= limiter.max_inflight:
            yield _sse("queued", {"position": limiter.position() + 1})
        t0 = time.perf_counter()
        try:
            async with limiter.slot():
                yield _sse("started", {"waited_ms": round((time.perf_counter() - t0) * 1000)})
                pipeline = await anyio.to_thread.run_sync(svc.pipeline)
                answer = await anyio.to_thread.run_sync(
                    lambda: pipeline.answer(body.question, cu.role_ids, history or None, prev_lang)
                )
                msg = await anyio.to_thread.run_sync(
                    _store_answer, settings, conv_id, answer, pipeline.model_label, None
                )
            payload = msg.model_dump(mode="json")
            # Optional, backward-compatible fields (not stored: no migration).
            payload["answer_state"] = getattr(answer, "answer_state", None)
            payload["verification"] = getattr(answer, "verification", None)
            payload["coverage"] = getattr(answer, "coverage", None)
            yield _sse("answer", payload)
        except QueueFull:
            yield _sse("error", {"detail": "queue_full"})
        except Exception as exc:  # stored so the conversation shows the failure
            await anyio.to_thread.run_sync(
                _store_answer, settings, conv_id, None, "", f"{type(exc).__name__}"
            )
            yield _sse("error", {"detail": "answer_failed"})
        yield _sse("done", {})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/chat/status")
def chat_status(svc: Svc, _: Chatter) -> dict[str, int]:
    """Current load (the UI shows 'waiting in queue')."""
    lim = svc.limiter
    return {"inflight": lim.inflight, "waiting": lim.waiting, "max_inflight": lim.max_inflight}


# --------------------------------------------------------------------------- own history
def _own(db: Session, cu: CurrentUser, conv_id: uuid.UUID) -> Conversation:
    c = db.get(Conversation, conv_id)
    if c is None or c.user_id != cu.id or c.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="conversation_not_found")
    return c


def _detail(
    db: Session, c: Conversation, viewer: uuid.UUID, user: User | None = None
) -> ConversationDetail:
    fb = {
        f.message_id: f
        for f in db.scalars(
            select(Feedback).where(
                Feedback.user_id == viewer,
                Feedback.message_id.in_([m.id for m in c.messages]),
            )
        )
    }
    out = _conv_out(c, user, len(c.messages))
    return ConversationDetail(
        **out.model_dump(), messages=[_message_out(m, fb.get(m.id)) for m in c.messages]
    )


@router.get("/conversations", response_model=ConversationPage)
def my_conversations(
    db: DB, cu: OwnHistory, q: str | None = None, limit: int = 50, offset: int = 0
) -> ConversationPage:
    """The user's conversations (newest first)."""
    stmt = select(Conversation).where(
        Conversation.user_id == cu.id, Conversation.deleted_at.is_(None)
    )
    if q:
        stmt = stmt.where(Conversation.title.ilike(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(Conversation.updated_at.desc()).limit(min(limit, 200)).offset(offset)
    )
    return ConversationPage(items=[_conv_out(c) for c in rows], total=total)


@router.get("/conversations/{conv_id}", response_model=ConversationDetail)
def my_conversation(conv_id: uuid.UUID, db: DB, cu: OwnHistory) -> ConversationDetail:
    """One of the user's conversations."""
    return _detail(db, _own(db, cu, conv_id), cu.id)


@router.patch("/conversations/{conv_id}", response_model=ConversationOut)
def rename_conversation(
    conv_id: uuid.UUID, body: TitleIn, db: DB, cu: OwnHistory
) -> ConversationOut:
    """Rename."""
    c = _own(db, cu, conv_id)
    c.title = body.title
    db.flush()
    return _conv_out(c)


@router.delete("/conversations/{conv_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conv_id: uuid.UUID, db: DB, cu: DeleteHistory) -> None:
    """Soft delete: hidden from the user; the audit log keeps the metadata."""
    c = _own(db, cu, conv_id)
    c.deleted_at = datetime.now(UTC)
    audit(db, "conversation_deleted", user=cu.user, target_type="conversation", target_id=c.id)


@router.put("/messages/{message_id}/feedback", response_model=FeedbackOut)
def give_feedback(message_id: uuid.UUID, body: FeedbackIn, db: DB, cu: Chatter) -> FeedbackOut:
    """Thumbs up/down on an answer in one of the user's own conversations."""
    if body.rating == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_rating")
    m = db.get(Message, message_id)
    if m is None or m.role != "assistant":
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="message_not_found")
    _own(db, cu, m.conversation_id)
    fb = db.scalar(select(Feedback).where(Feedback.message_id == m.id, Feedback.user_id == cu.id))
    if fb is None:
        fb = Feedback(message_id=m.id, user_id=cu.id, rating=body.rating, comment=body.comment)
        db.add(fb)
    else:
        fb.rating, fb.comment = body.rating, body.comment
    db.flush()
    return FeedbackOut(rating=fb.rating, comment=fb.comment)


# --------------------------------------------------------------------------- all history
@router.get("/admin/conversations", response_model=ConversationPage)
def all_conversations(
    db: DB,
    settings: AppSettings,
    _: AllHistory,
    user_id: uuid.UUID | None = None,
    q: str | None = None,
    include_deleted: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> ConversationPage:
    """Every user's conversations (admins / auditors). User-deleted ones are listed only
    when ``ADMIN_CAN_VIEW_DELETED_HISTORY`` allows it."""
    stmt = select(Conversation, User).join(User, User.id == Conversation.user_id)
    if not (include_deleted and settings.admin_can_view_deleted_history):
        stmt = stmt.where(Conversation.deleted_at.is_(None))
    if user_id:
        stmt = stmt.where(Conversation.user_id == user_id)
    if q:
        stmt = stmt.where(or_(Conversation.title.ilike(f"%{q}%"), User.username.ilike(f"%{q}%")))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(Conversation.updated_at.desc()).limit(min(limit, 200)).offset(offset)
    ).all()
    return ConversationPage(items=[_conv_out(c, u) for c, u in rows], total=total)


@router.get("/admin/conversations/{conv_id}", response_model=ConversationDetail)
def any_conversation(
    conv_id: uuid.UUID, db: DB, settings: AppSettings, cu: AllHistory
) -> ConversationDetail:
    """Read any conversation (audited). Deleted ones follow the policy flag."""
    c = db.get(Conversation, conv_id)
    if c is None or (c.deleted_at is not None and not settings.admin_can_view_deleted_history):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="conversation_not_found")
    audit(db, "conversation_viewed", user=cu.user, target_type="conversation", target_id=c.id)
    return _detail(db, c, c.user_id, db.get(User, c.user_id))
