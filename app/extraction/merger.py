"""Deduplication and tender-field merging.

``deduplicate_requirements`` collapses requirements that the LLM extracted
multiple times from overlapping windows into a single entry.

Merge rules (spec §5):
- Candidates: same ``file_id`` + same ``page`` + excerpt similarity ≥ threshold.
- Never merge if any numeric param differs between the two.
- When merging: keep the entry with the higher ``confiance``; discard the other.
"""

from __future__ import annotations

from rapidfuzz.fuzz import partial_ratio

from app.extraction.models import ExtractedRequirement

# Numeric param keys — merging is blocked if these differ.
_NUMERIC_PARAM_KEYS = ("min_amount_mad", "min_count", "max_age_years")


def deduplicate_requirements(
    reqs: list[ExtractedRequirement],
    threshold: int,
) -> list[ExtractedRequirement]:
    """Return *reqs* with duplicate entries removed.

    Args:
        reqs:      Flat list of requirements, possibly containing duplicates
                   produced by overlapping windows.
        threshold: Minimum ``rapidfuzz.fuzz.partial_ratio`` score (0–100) for
                   two excerpts to be considered duplicates.

    Returns:
        New list with duplicates resolved (higher-confidence version kept).
        Order of survivors is preserved (first occurrence wins for equal confidence).
    """
    survivors: list[ExtractedRequirement] = []

    for candidate in reqs:
        merged = False
        for i, existing in enumerate(survivors):
            if _are_duplicates(candidate, existing, threshold):
                # Keep the higher-confidence version.
                if candidate.confiance > existing.confiance:
                    survivors[i] = candidate
                merged = True
                break
        if not merged:
            survivors.append(candidate)

    return survivors


# ── Helpers ────────────────────────────────────────────────────────────────────

def _are_duplicates(a: ExtractedRequirement, b: ExtractedRequirement, threshold: int) -> bool:
    """Return True if *a* and *b* are considered the same requirement."""
    # Must share file and page.
    if a.file_id != b.file_id or a.page != b.page:
        return False

    # Excerpt similarity gate.
    score = partial_ratio(a.extrait_source, b.extrait_source)
    if score < threshold:
        return False

    # Block merge if any numeric param differs.
    if _numeric_params_differ(a.structured_params, b.structured_params):
        return False

    return True


def _numeric_params_differ(params_a: dict, params_b: dict) -> bool:
    """Return True if any numeric param has a different value in the two dicts."""
    for key in _NUMERIC_PARAM_KEYS:
        val_a = params_a.get(key)
        val_b = params_b.get(key)
        # Both absent or both None → no difference.
        if val_a is None and val_b is None:
            continue
        # One present, one absent → different.
        if (val_a is None) != (val_b is None):
            return True
        # Both present — compare the parsed numeric value.
        num_a = val_a.get("valeur") if isinstance(val_a, dict) else None
        num_b = val_b.get("valeur") if isinstance(val_b, dict) else None
        if num_a != num_b:
            return True
    return False
