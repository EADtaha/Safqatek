"""Excerpt verification against cited source pages (steering §9).

Checks, in order:
1. Cited page exists and is usable (image-only pages → ``image_only``).
2. Excerpt length within [MIN_EXCERPT_CHARS, source length].
3. Every number and date in the excerpt appears exactly in the source.
4. Fuzzy text match ``partial_ratio >= FUZZY_THRESHOLD`` against the cited page,
   or against the cited page concatenated with the next page of the same file
   for a sentence cut by a page break.
"""

from __future__ import annotations

from rapidfuzz.fuzz import partial_ratio

from app.verification.models import ExcerptCheck
from app.verification.normalize import (
    boundaries_ok,
    extract_dates,
    extract_numbers,
    normalize_exact,
    normalize_text,
)


def _contains_token(normalized_source: str, token: str) -> bool:
    start = 0
    while True:
        idx = normalized_source.find(token, start)
        if idx == -1:
            return False
        if boundaries_ok(normalized_source, idx, idx + len(token)):
            return True
        start = idx + 1


def verify_excerpt(
    excerpt: str,
    file_id: str,
    page_num: int,
    pages: list,
    config,
) -> ExcerptCheck:
    """Verify a verbatim excerpt against the cited page (and next page on break)."""
    page_index = {(p.file_id, p.num): p for p in pages}
    page = page_index.get((file_id, page_num))
    if page is None:
        return ExcerptCheck(state="failed", reasons=["page_not_found"])
    if page.method == "image":
        return ExcerptCheck(state="image_only", reasons=["page_image_only"])
    if not (page.text or "").strip():
        return ExcerptCheck(state="failed", reasons=["page_empty"])

    normalized_excerpt = normalize_text(excerpt)
    if len(normalized_excerpt) < config.MIN_EXCERPT_CHARS:
        return ExcerptCheck(state="failed", reasons=["excerpt_too_short"])

    exact_excerpt = normalize_exact(excerpt)
    numbers = extract_numbers(excerpt)
    dates = extract_dates(excerpt)

    candidates: list[tuple[list, str]] = [([page], page.text)]
    next_page = page_index.get((file_id, page_num + 1))
    if next_page is not None and (next_page.text or "").strip():
        candidates.append(
            ([page, next_page], page.text + " " + next_page.text)
        )

    saw_long_enough = False
    all_reasons: list[str] = []
    for used_pages, source_text in candidates:
        normalized_source = normalize_text(source_text)
        if len(normalized_excerpt) > len(normalized_source):
            continue
        saw_long_enough = True

        exact_source = normalize_exact(source_text)
        reasons: list[str] = []
        if any(not _contains_token(exact_source, n) for n in numbers):
            reasons.append("number_not_found_in_source")
        if any(not _contains_token(exact_source, d) for d in dates):
            reasons.append("date_not_found_in_source")
        if partial_ratio(normalized_excerpt, normalized_source) < config.FUZZY_THRESHOLD:
            reasons.append("excerpt_mismatch")

        if not reasons:
            state = (
                "ocr_only"
                if any(p.method == "ocr" for p in used_pages)
                else "verified"
            )
            return ExcerptCheck(
                state=state,
                reasons=[],
                used_next_page=len(used_pages) > 1,
            )
        for reason in reasons:
            if reason not in all_reasons:
                all_reasons.append(reason)

    if not saw_long_enough:
        return ExcerptCheck(state="failed", reasons=["excerpt_longer_than_source"])
    return ExcerptCheck(state="failed", reasons=all_reasons or ["excerpt_mismatch"])
