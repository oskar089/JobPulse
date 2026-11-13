"""Pure ATS analysis: posting keyword coverage and CV text-layer sanity checks.

Missing keywords are only reported, never added to the CV: the user decides
whether a gap is real experience they forgot to mention or a true gap.
"""

import re

from app.matching.vocabulary import find_terms

FULL_COVERAGE = 100.0
GARBLED_GLYPH_RATIO = 0.02
REPLACEMENT_CHARACTER = "\ufffd"
PRIVATE_USE_FIRST = "\ue000"
PRIVATE_USE_LAST = "\uf8ff"

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def analyze_keyword_coverage(posting_text: str, cv_text: str) -> dict:
    """Compare the vocabulary terms in a posting with those found in the CV text."""
    keywords = find_terms(posting_text)
    matched = keywords & find_terms(cv_text)
    coverage = len(matched) / len(keywords) * FULL_COVERAGE if keywords else FULL_COVERAGE
    return {
        "coverage": round(coverage, 1),
        "matched": sorted(matched),
        "missing": sorted(keywords - matched),
        "keywords": sorted(keywords),
    }


def cv_text_issues(cv_text: str) -> list[str]:
    """Return issue codes that suggest an ATS cannot read the CV's text layer."""
    if not cv_text or not cv_text.strip():
        return ["empty_text_layer"]

    issues: list[str] = []
    if not _EMAIL.search(cv_text):
        issues.append("no_email")
    garbled = sum(
        1
        for char in cv_text
        if char == REPLACEMENT_CHARACTER or PRIVATE_USE_FIRST <= char <= PRIVATE_USE_LAST
    )
    if garbled / len(cv_text) > GARBLED_GLYPH_RATIO:
        issues.append("garbled_glyphs")
    return issues
