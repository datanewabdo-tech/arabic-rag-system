"""Concurrent llm_cache writes must never fail an answer (Phase 3.1.3).

Two requests with the same prompt hash can both miss the cache and both insert
the same primary key. ``ON CONFLICT DO NOTHING`` makes the second a no-op; the
previous ``session.merge`` raised ``IntegrityError`` (observed under two users).
"""

from __future__ import annotations

import threading

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker


def test_concurrent_cache_writes_are_idempotent(db_settings) -> None:  # type: ignore[no-untyped-def]
    from app.db.models import LLMCache
    from app.db.session import get_engine
    from app.ingestion.enrich import cache_completion

    factory = sessionmaker(bind=get_engine(db_settings))
    key = "c" * 64
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            with factory() as session:
                barrier.wait(timeout=10)
                cache_completion(
                    session,
                    key=key,
                    model="m",
                    prompt_name="p",
                    prompt_version="v1",
                    input_hash="h" * 64,
                    output="same output",
                )
                session.commit()
        except BaseException as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []
    with factory() as session:
        rows = list(session.scalars(select(LLMCache).where(LLMCache.key == key)))
    assert len(rows) == 1 and rows[0].output == "same output"


@pytest.mark.parametrize("_", [1, 2, 3])
def test_concurrent_cache_writes_repeatable(db_settings, _: int) -> None:  # type: ignore[no-untyped-def]
    test_concurrent_cache_writes_are_idempotent(db_settings)
