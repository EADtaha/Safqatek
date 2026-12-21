"""Omission guard (steering §9).

Scans every page for configured eliminatory keywords. Any hit without a
matching requirement is surfaced as a « Passage à contrôler » candidate; the
UI never claims extraction is complete. An empty keyword list yields no hits.
"""

from __future__ import annotations

import re

from app.verification.models import OmissionCandidate
from app.verification.normalize import normalize_text


def _contains_keyword(normalized_text: str, normalized_keyword: str) -> bool:
    pattern = r"(?<!\w)" + re.escape(normalized_keyword) + r"(?!\w)"
    return re.search(pattern, normalized_text) is not None


def find_omission_candidates(
    pages: list,
    requirements: list,
    keywords: list[str],
) -> list[OmissionCandidate]:
    """Return (file_id, page, keyword) hits not covered by any requirement."""
    normalized_keywords: list[tuple[str, str]] = []
    for keyword in keywords:
        normalized = normalize_text(keyword or "")
        if normalized:
            normalized_keywords.append((keyword, normalized))
    if not normalized_keywords:
        return []

    req_texts_by_file: dict[str, list[str]] = {}
    for requirement in requirements:
        combined = normalize_text(
            f"{requirement.texte or ''} {requirement.extrait_source or ''}"
        )
        req_texts_by_file.setdefault(requirement.file_id, []).append(combined)

    candidates: list[OmissionCandidate] = []
    seen: set[tuple[str, int, str]] = set()
    for page in pages:
        page_norm = normalize_text(page.text or "")
        if not page_norm:
            continue
        for keyword, keyword_norm in normalized_keywords:
            if not _contains_keyword(page_norm, keyword_norm):
                continue
            covered = any(
                _contains_keyword(text_norm, keyword_norm)
                for text_norm in req_texts_by_file.get(page.file_id, [])
            )
            if covered:
                continue
            key = (page.file_id, page.num, keyword)
            if key in seen:
                continue
            seen.add(key)
            candidates.append(OmissionCandidate(
                file_id=page.file_id,
                page=page.num,
                keyword=keyword,
            ))
    return candidates
