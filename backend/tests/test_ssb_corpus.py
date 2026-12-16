"""Corpus routing and filtering for SSB-aware retrieval (no services needed)."""

from __future__ import annotations

from app.core.corpus import corpus_of
from app.generation.pipeline import corpus_hint
from app.retrieval.search import permission_filter


def test_corpus_of_keys() -> None:
    assert corpus_of("ssb:obs:news:1") == "ssb"
    assert corpus_of("ssb:table:fixes") == "ssb"
    assert corpus_of("1egyea2025001-source-pdf-1-100.pdf") == "main"
    assert corpus_of("") == "main"


def test_permission_filter_corpus_is_inside_the_role_filter() -> None:
    plain = str(permission_filter([1, 2]))
    assert "corpus" not in plain
    ssb = str(permission_filter([1, 2], corpus="ssb"))
    assert "allowed_role_ids" in ssb and "ssb" in ssb and "review_ok" in ssb
    main = str(permission_filter([1, 2], corpus="main"))
    # points indexed before the field existed are main
    assert "main" in main and "IsEmpty" in main


def test_corpus_hint_is_conservative() -> None:
    assert corpus_hint("Which MMSI belongs to this vessel?") == "ssb"
    assert corpus_hint("What is Egypt's IMF quota in SDR?") == "main"
    # ambiguous: words that exist in both corpora
    assert corpus_hint("What did the Houthi report say about TARANIS?") is None
    assert corpus_hint("What is the capital of Japan?") is None
