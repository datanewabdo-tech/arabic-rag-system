"""Supplementary A/B: known-good phrasings (UNSC short, dhow working variant)."""
import json
import time
from types import SimpleNamespace

from sqlalchemy import text as sqltext
from sqlalchemy.orm import Session

from app.api.services import production_services
from app.core.settings import get_settings
from app.db.session import get_engine

QUESTIONS = [
    ("unsc_short", "ما قرارات مجلس الأمن المذكورة في التقرير؟"),
    ("dhow_working", "هل الداو سفن بلا جنسية وماذا يعني ذلك للاعتراض؟"),
]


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

for key, q in QUESTIONS:
    CALLS.clear()
    t0 = time.perf_counter()
    a = pipe.answer(q, role_ids)
    total = time.perf_counter() - t0
    print(
        json.dumps(
            {
                "key": key,
                "route": a.route,
                "not_found": a.not_found,
                "total_secs": round(total, 2),
                "answer_calls": CALLS,
                "cited": a.cited,
                "final": a.text,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
