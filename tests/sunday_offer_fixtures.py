"""Shared Sunday source-offer row fixtures.

Moved from the retired ``tests/test_sunday_source_offer_audit.py`` (its
one-time auditor script was removed 6 December 2026); these helpers still
feed the Sunday discovery, held-source and liveness contracts.
"""

from scripts.author_brief import build_draft

SAT = "2026-10-10"
WEEK_START = "2026-10-04"
MIN_BODY_CHARS = 250


def row(ident, desk, published="2026-10-08", *, chars=450,
        analyzed=False, significant=False, passed=None,
        text_english=None):
    return {
        "id": ident,
        "desk_id": desk,
        "source_slug": "official",
        "source_name": "Issuer source",
        "url": "https://publisher.example/" + str(ident),
        "published_date": published,
        "title_original": "Original source headline",
        "title_english": "Original source headline",
        "source_language_tag": "en",
        "text_original": "Original official body " * 40 if chars >= MIN_BODY_CHARS else "short",
        "text_english": ("E" * chars) if text_english is None else text_english,
        "analyzed_at": "2026-10-10T12:00:00" if analyzed else None,
        "is_significant": 1 if significant else 0,
        "passed_relevance": passed,
    }


def sidecar(rows):
    return build_draft(rows, desks=["china", "singapore"],
                       week_start=WEEK_START, week_ending=SAT)
