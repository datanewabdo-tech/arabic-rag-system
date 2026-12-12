"""Reproduce the live repetition loop: 10 independent generations of the deception question.

Runs inside the deployed api container (rag-backend:1.0.2). The LLM cache is bypassed in
memory (``pipe._call`` replaced) so every run is an independent generation, exactly what
happens on a live cache miss. Nothing is written anywhere.
"""
import json
import re
import time

from sqlalchemy import text as sqltext
from sqlalchemy.orm import Session

from app.api.services import production_services
from app.core.settings import get_settings
from app.db.session import get_engine
from app.generation.remote import strip_thoughts

Q = "ما أساليب الخداع البحري التي يعرضها التقرير؟"
RUNS = 10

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
client = pipe.llm._client_or_create()
prompt = pipe.prompts["answer_ar"]
cfg = pipe.llm.cfg
kw = pipe.llm._request_kwargs(
    prompt, {"sources": "S", "question": "Q", "task": ""}, no_think=True
)
print(
    json.dumps(
        {
            "kind": "settings",
            "model": kw["model"],
            "temperature": kw["temperature"],
            "max_tokens": kw["max_tokens"],
            "repetition_penalty": kw["extra_body"].get("repetition_penalty"),
            "chat_template_kwargs": kw["extra_body"].get("chat_template_kwargs"),
            "prompt_name": prompt.name,
            "prompt_version": prompt.version,
            "prompt_max_tokens": prompt.max_tokens,
            "thinking_tokens": getattr(cfg, "thinking_tokens", None),
            "answer_repetition_penalty": getattr(cfg, "answer_repetition_penalty", None),
        },
        ensure_ascii=False,
    ),
    flush=True,
)

CALLS: list[dict] = []


def uncached_call(name, values, *, no_think=None):
    p = pipe.prompts[name]
    use = (name in pipe._NO_THINK) if no_think is None else no_think
    kwargs = pipe.llm._request_kwargs(p, values, no_think=use)
    t0 = time.perf_counter()
    resp = client.chat.completions.create(**kwargs)
    dt = time.perf_counter() - t0
    ch = resp.choices[0]
    CALLS.append(
        {
            "prompt": name,
            "finish": ch.finish_reason,
            "ctok": getattr(resp.usage, "completion_tokens", None),
            "ptok": getattr(resp.usage, "prompt_tokens", None),
            "secs": round(dt, 2),
        }
    )
    return strip_thoughts(ch.message.content or ""), None


pipe._call = uncached_call  # type: ignore[method-assign]

_DIG = re.compile(r"\d+")
_CITE = re.compile(r"\[\d{1,2}\]")
_PUNCT = re.compile(r"[^\w\u0600-\u06FF]+", re.UNICODE)
_NUM_ONLY = re.compile(r"^\s*\d+[.)]?\s*$")


def norm(line: str) -> str:
    """Strip citations, digits and punctuation: '1. الإبحار ... [2]' == '2. الإبحار ...'."""
    x = _CITE.sub(" ", line)
    x = _DIG.sub(" ", x)
    x = _PUNCT.sub(" ", x)
    return " ".join(x.split())


def toks(x: str) -> set[str]:
    return {t for t in x.split() if len(t) >= 3}


def loop_stats(text: str) -> dict:
    lines = [l for l in text.splitlines() if l.strip()]
    norms = [norm(l) for l in lines]
    exact = near = frags = 0
    max_sim = 0.0
    for i, n in enumerate(norms):
        if _NUM_ONLY.match(lines[i]):
            frags += 1
        if not n:
            continue
        a = toks(n)
        for j in range(i):
            m = norms[j]
            if not m:
                continue
            if m == n:
                exact += 1
                break
            b = toks(m)
            if a and b:
                sim = len(a & b) / len(a | b)
                max_sim = max(max_sim, sim)
                if sim > 0.8:
                    near += 1
                    break
    return {
        "lines": len(lines),
        "dup_lines": exact + near,
        "exact_norm_dups": exact,
        "near_dups": near,
        "max_sim": round(max_sim, 3),
        "numeric_fragments": frags,
    }


for run in range(1, RUNS + 1):
    CALLS.clear()
    t0 = time.perf_counter()
    a = pipe.answer(Q, role_ids)
    total = time.perf_counter() - t0
    st = loop_stats(a.text)
    print(
        json.dumps(
            {
                "kind": "run",
                "run": run,
                "route": a.route,
                "not_found": a.not_found,
                "total_secs": round(total, 2),
                "loop": st["dup_lines"] >= 3,
                **st,
                "calls": CALLS,
                "text_len": len(a.text),
                "final": a.text,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
print(json.dumps({"kind": "done"}), flush=True)
