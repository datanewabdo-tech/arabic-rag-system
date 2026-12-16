"""Plausibility and quality checks across supported scripts (no services)."""

from __future__ import annotations

from app.ingestion.plausibility import letter_share, text_plausibility
from app.ingestion.quality import assess

RU = (
    "В Куйичирчикском районе на реке Чирчик выявили незаконную добычу "
    "песчано-гравийной смеси. Источник: centralasia.media"
)
UK = (
    "Кілер гру намагався підірвати командира елітного загону ССО у Хмельницькому, "
    "- військова контррозвідка СБУ затримала агента рф."
)
FA = (
    "به‌پرداخت ملت از جشنواره هم‌مسیر با ۶ میلیارد تومان جایزه رونمایی کرد؛ "
    "برنامه‌های به‌پرداخت ملت برای جایگاه‌داران"
)
AR = "أعلنت وزارة الخارجية أن المفاوضات ستستأنف الأسبوع المقبل في العاصمة."
MD = "Fields: `documents.jsonl`, `gps-event`, `vessel_key`, `inside_eez` and `dest_port_name`."


def test_supported_scripts_are_plausible() -> None:
    for text in (RU, UK, FA, AR):
        assert text_plausibility(text) >= 0.9, text[:30]
        assert letter_share(text) > 0.5, text[:30]
        q = assess(text)
        assert q.ok, (text[:30], q.reasons)
        assert "implausible characters" not in q.reasons


def test_persian_is_not_judged_by_the_arabic_article_rule() -> None:
    q = assess(FA)
    assert "no Arabic definite articles (gibberish or wrong encoding)" not in q.reasons


def test_markdown_code_spans_are_not_noise() -> None:
    q = assess(MD)
    assert "symbols inside words (random characters / broken font mapping)" not in q.reasons


def test_mojibake_is_still_rejected() -> None:
    bad = "Ø§Ù„Ø¹Ø±Ø¨ÙŠØ© Ù…Ø®Ø±Ø¨Ø© " * 6
    q = assess(bad)
    assert not q.ok
    assert any("mojibake" in r for r in q.reasons)


def test_reversed_arabic_is_flagged() -> None:
    # words written right-to-left in the wrong direction start with ة/ى
    q = assess("ةسردملا يف بلاطلا " * 6)
    assert "reversed Arabic words" in q.reasons


def test_hebrew_is_outside_the_supported_scripts() -> None:
    q = assess("הזירה החות'ית: מתקני הזיקוק הסעודים בראס תנורה " * 3)
    assert not q.ok
    assert "implausible characters" in q.reasons


def test_arabic_gibberish_without_articles_still_gets_the_reason() -> None:
    # Arabic-script words with no "ال" at all: the calibration still applies.
    gib = "كتب مدرسة بيت قلم ولد بنت شمس بحر جبل نهر طريق باب دار يوم ليل صبح"
    q = assess(gib)
    assert "no Arabic definite articles (gibberish or wrong encoding)" in q.reasons
