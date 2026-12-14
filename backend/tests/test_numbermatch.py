"""The evaluation number matcher: formatting tolerance without false matches."""

from __future__ import annotations

import pytest

from app.evaluation.numbermatch import present, phrase_present


@pytest.mark.parametrize(
    ("value", "text", "ok"),
    [
        ("0.27", "0.27 percent of GDP", True),
        ("5", "0.5 percent of GDP", False),  # embedded in another number
        ("22", "2.2 million", False),
        ("74%", "74 percent", True),
        ("74%", "47 percent", False),
        ("8", "eight of the seventeen", True),
        ("17", "eight of the seventeen", True),
        ("8", "ثمانية من المعايير", True),
        ("-42", "(42) million", True),
        ("42", "-42 million", False),  # signs count
        ("1,000", "1000.00", True),
        ("1000", "1 billion", False),  # no unit conversion is assumed
        ("3–5 years", "between 3 and 5 years", True),
        ("0.21", "0.21%", True),
        ("12.5", "12,5", False),  # decimal comma is not silently a decimal point
    ],
)
def test_present(value: str, text: str, ok: bool) -> None:
    assert present(value, text) is ok


@pytest.mark.parametrize(
    ("value", "text", "ok"),
    [
        ("automated risk-based selection", "progress in automating risk-based selection", True),
        ("whitelisted companies", "increased the number of whitelisting companies", True),
        ("targeted cash transfers", "the answer talks about energy subsidies", False),
        ("health and education", "more resources to health and education", True),
    ],
)
def test_phrase_present(value: str, text: str, ok: bool) -> None:
    assert phrase_present(value, text) is ok
