"""Corpus identity of a document.

A corpus is the source family a document belongs to (``ssb`` for the SSB
sample, ``main`` for everything already in the knowledge base). It is derived
from the document key prefix, so it needs no schema change:

    ssb:obs:news:...   -> ssb
    hr/policy_v1.docx  -> main

The corpus is a retrieval-routing tag, never a permission: the Qdrant
permission filter on roles still applies to every corpus.
"""

from __future__ import annotations

MAIN = "main"
SSB = "ssb"


def corpus_of(document_key: str) -> str:
    """Corpus name for a document key (``main`` when there is no known prefix)."""
    prefix = (document_key or "").split(":", 1)[0].strip().lower()
    return prefix if prefix in {SSB} else MAIN
