"""POST-FIX verification: live-style runs through the real complete() path.

Branch code mounted read-only into a throwaway container, prod services, prod env.
The LLM cache is replaced by an in-memory session that always misses and records
what would have been cached, so nothing is written and every run is an independent
generation. The OpenAI client is wrapped to record finish_reason, tokens and time.
"""
import json
import time
from types import SimpleNamespace

from sqlalchemy import text as sqltext
from sqlalchemy.orm import Session

from app.api.services import production_services
from app.core.settings import get_settings
from app.core.textutils import is_bare_number, is_repeat, line_tokens, tail_repeats
from app.db.session import get_engine

Q = "ما أساليب الخداع البحري التي يعرضها التقرير؟"
RUNS = int(__import__("os").environ.get("RUNS", "10"))


class _NullSession:
    """Always-miss cache session: records would-be writes, touches no database."""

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
    """Repeated and bare-number lines left in the final answer."""
    lines = [line for line in text.splitlines() if line.strip()]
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
    uid = db.execute(
        sqltext("select id::text from users where username='abdelrahman'")
    ).scalar_one()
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
    raw = resp.choices[0].message.content or ""
    CALLS.append(
        {
            "answer": "repetition_penalty" in (kw.get("extra_body") or {}),
            "max_tokens": kw.get("max_tokens"),
            "finish": resp.choices[0].finish_reason,
            "ctok": resp.usage.completion_tokens if resp.usage else None,
            "secs": round(time.perf_counter() - t0, 2),
            "tail": raw[-240:],
            "tail_repeats": tail_repeats(raw),
            "raw_len": len(raw),
        }
    )
    return resp


pipe.llm._client = SimpleNamespace(  # type: ignore[assignment]
    chat=SimpleNamespace(completions=SimpleNamespace(create=create))
)

MERGED: list = []


def live_call(name, values, *, no_think=None):
    use = (name in pipe._NO_THINK) if no_think is None else no_think
    sess = _NullSession()
    r = pipe.llm.complete(sess, pipe.prompts[name], values, pipe.stats, no_think=use)
    MERGED.extend(sess.merged)
    return r.text, (r.error if r.text is None else None)


pipe._call = live_call  # type: ignore[method-assign]

STAT_KEYS = ("llm_loop_detected", "llm_truncated", "llm_truncated_after_retry", "llm_calls")

for run in range(1, RUNS + 1):
    CALLS.clear()
    MERGED.clear()
    before = {k: pipe.stats.get(k, 0) for k in STAT_KEYS}
    t0 = time.perf_counter()
    a = pipe.answer(Q, role_ids)
    total = time.perf_counter() - t0
    ls = loop_stats(a.text)
    answer_calls = [c for c in CALLS if c["answer"]]
    print(
        json.dumps(
            {
                "kind": "run",
                "run": run,
                "route": a.route,
                "not_found": a.not_found,
                "total_secs": round(total, 2),
                "loop": ls["dup_lines"] > 0 or ls["bare_numbers"] > 0,
                **ls,
                "answer_calls": answer_calls,
                "all_calls": len(CALLS),
                "answer_would_cache": [
                    m.prompt_name for m in MERGED if m.prompt_name.startswith("answer_")
                ],
                "stats_delta": {
                    k: pipe.stats.get(k, 0) - before[k] for k in STAT_KEYS
                },
                "timings_ms": {k: round(v) for k, v in a.timings_ms.items()},
                "cited": a.cited,
                "final": a.text,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
print(json.dumps({"kind": "done"}), flush=True)
