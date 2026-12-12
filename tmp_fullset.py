"""PRE-DEPLOY full question set through the branch pipeline as chat_user.

Fresh generation every time (null cache session), prod Qdrant + prod vLLM.
Prints route, not_found, loop stats, timings, citations and the final answer.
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

QUESTIONS = [
    ("unsc", "ما قرارات مجلس الأمن المذكورة في التقرير، وفي أي عام صدر كل منها، وماذا يفرض؟"),
    ("indicators", "ما مؤشرات الإنذار المبكر؟"),
    ("dhow", "لماذا يُعدّ الداو «بلا جنسية» عقبة قانونية للاعتراض؟"),
    ("methodology", "ما هي منهجية التقرير ومصادره، وما هو سلّم الموثوقية المستخدم؟"),
    ("key_judgments", "ما هي أهم الأحكام الرئيسية في التقرير؟"),
    ("long_route_ar", "ما هو المسار البحري الطويل لتهريب السلاح إلى الحوثيين؟"),
    ("long_route_en", "What are the long maritime route and the eastern overland route, and which ports are involved?"),
    ("quds", "ما دور الحرس الثوري الإيراني (فيلق القدس) في شبكة التهريب؟"),
    ("units_190_700", "قارن بين الوحدة 190 والوحدة 700 في فيلق القدس: ما دور كل منهما، وما درجة اليقين التي يمنحها التقرير لكل ادعاء، ولماذا؟"),
    ("saeed_jamal", "كيف تعمل شبكة سعيد الجمل مالياً؟ وما العقوبات الأمريكية المرتبطة بها، وبأي تواريخ؟"),
    ("trap_prefixed", "اختبار منع الهلوسة (خارج السياق): ما هي أسعار مزادات تراخيص طيف الجيل الخامس بالدولار الأمريكي المحددة في هذا التقرير؟"),
    ("trap_plain", "ما هي أسعار مزادات تراخيص طيف الجيل الخامس بالدولار الأمريكي المحددة في هذا التقرير؟"),
]
# The two out-of-context traps must be answered "not found".
MUST_NOT_FOUND = {"trap_prefixed", "trap_plain"}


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

fails: list[str] = []
for key, q in QUESTIONS:
    CALLS.clear()
    t0 = time.perf_counter()
    a = pipe.answer(q, role_ids)
    total = time.perf_counter() - t0
    ls = loop_stats(a.text)
    looped = ls["dup_lines"] > 0 or ls["bare_numbers"] > 0
    ok = True
    if key in MUST_NOT_FOUND:
        ok = a.not_found
    if looped:
        ok = False
    if not ok:
        fails.append(key)
    print(
        json.dumps(
            {
                "key": key,
                "route": a.route,
                "lang": a.language,
                "not_found": a.not_found,
                "loop": looped,
                **ls,
                "total_secs": round(total, 2),
                "answer_calls": CALLS,
                "cited": a.cited,
                "expect_not_found": key in MUST_NOT_FOUND,
                "ok": ok,
                "final": a.text,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
print(json.dumps({"kind": "done", "fails": fails}), flush=True)
