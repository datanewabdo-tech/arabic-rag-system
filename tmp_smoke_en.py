"""One English smoke question through the deployed pipeline (real prod vLLM).

Prints route, language, not-found, loop stats, LLM calls, citations, final answer.
"""
import json
import time
from types import SimpleNamespace

from sqlalchemy import text as sqltext
from sqlalchemy.orm import Session

from app.api.services import production_services
from app.core.settings import get_settings
from app.core.textutils import is_bare_number, is_repeat, line_tokens
from app.db.session import get_engine

QUESTION = "Which early-warning indicators does the report list, and what does it say about dhow vessels without nationality?"


class _NullSession:
    def __init__(self) -> None:
        self.merged: list = []

    def get(self, *a, **k):
        return None

    def merge(self, row):
        self.merged.append(row)
        return row

    def commit(self) -> None:
        pass


def loop_stats(text: str) -> dict:
    lines = [line for line in (text or "").splitlines() if line.strip()]
    seen: list[set[str]] = []
    dups = bare = 0
    for line in lines:
        if is_bare_number(line):
            bare += 1
            continue
        if is_repeat(line, seen):
            dups += 1
            continue
        seen.append(line_tokens(line))
    return {"lines": len(lines), "dup_lines": dups, "bare_numbers": bare}


s = get_settings()
e = get_engine(s)
with Session(e) as db:
    uid = db.execute(sqltext("select id::text from users where username='abdelrahman'")).scalar_one()
    role_ids = [
        int(x)
        for x in db.execute(
            sqltext("select role_id from user_roles where user_id=:u"), {"u": uid}
        )
        .scalars()
        .all()
    ]

pipe = production_services(s).pipeline()
real = pipe.llm._client_or_create()
CALLS: list[dict] = []


def create(**kw):
    t0 = time.perf_counter()
    resp = real.chat.completions.create(**kw)
    CALLS.append(
        {
            "max_tokens": kw.get("max_tokens"),
            "finish": resp.choices[0].finish_reason,
            "ctok": resp.usage.completion_tokens if resp.usage else None,
            "secs": round(time.perf_counter() - t0, 2),
        }
    )
    return resp


pipe.llm._client = SimpleNamespace(  # type: ignore[assignment]
    chat=SimpleNamespace(completions=SimpleNamespace(create=create))
)


def live_call(name, values, *, no_think=None):
    use = (name in pipe._NO_THINK) if no_think is None else no_think
    sess = _NullSession()
    r = pipe.llm.complete(sess, pipe.prompts[name], values, pipe.stats, no_think=use)
    return r.text, (r.error if r.text is None else None)


pipe._call = live_call  # type: ignore[method-assign]

CALLS.clear()
t0 = time.perf_counter()
a = pipe.answer(QUESTION, role_ids)
total = time.perf_counter() - t0
ls = loop_stats(a.text)
print(
    json.dumps(
        {
            "question": QUESTION,
            "route": a.route,
            "lang": a.language,
            "not_found": a.not_found,
            "loop": ls["dup_lines"] > 0 or ls["bare_numbers"] > 0,
            **ls,
            "total_secs": round(total, 2),
            "answer_calls": CALLS,
            "cited": a.cited,
            "final": a.text,
        },
        ensure_ascii=False,
    ),
    flush=True,
)
