"""Unit tests for the omission guard (steering §9)."""

from __future__ import annotations

from app.extraction.models import ExtractedRequirement
from app.ingestion.models import Page
from app.verification import OmissionCandidate, find_omission_candidates


def make_page(text: str, num: int = 1, file_id: str = "f1") -> Page:
    return Page(file_id=file_id, num=num, method="native", text=text)


def make_req(texte: str, extrait: str = "", file_id: str = "f1") -> ExtractedRequirement:
    return ExtractedRequirement(
        categorie="administratif",
        texte=texte,
        eliminatoire=False,
        file_id=file_id,
        page=1,
        extrait_source=extrait,
        confiance=0.9,
        structured_params={},
    )


def test_empty_keywords_returns_no_candidates():
    page = make_page("Caution provisoire exigée.")
    assert find_omission_candidates([page], [], []) == []


def test_unmatched_keyword_hit_is_reported():
    page = make_page("Le dossier comprend une caution provisoire obligatoire.", num=3)
    hits = find_omission_candidates([page], [], ["caution provisoire"])
    assert hits == [OmissionCandidate(file_id="f1", page=3, keyword="caution provisoire")]


def test_keyword_matched_in_requirement_extrait_is_covered():
    page = make_page("Le dossier comprend une caution provisoire obligatoire.")
    req = make_req("Caution", extrait="une caution provisoire obligatoire")
    assert find_omission_candidates([page], [req], ["caution provisoire"]) == []


def test_keyword_matched_in_requirement_texte_is_covered():
    page = make_page("Le dossier comprend une caution provisoire obligatoire.")
    req = make_req("Fournir la caution provisoire exigée")
    assert find_omission_candidates([page], [req], ["caution provisoire"]) == []


def test_requirement_for_other_file_does_not_cover_hit():
    page = make_page("Le dossier comprend une caution provisoire obligatoire.", file_id="f1")
    req = make_req("caution provisoire", file_id="f2")
    hits = find_omission_candidates([page], [req], ["caution provisoire"])
    assert len(hits) == 1


def test_matching_is_case_and_punctuation_insensitive():
    page = make_page("Pièces à fournir : APPEL D’OFFRES public.")
    hits = find_omission_candidates([page], [], ["appel d'offres"])
    assert len(hits) == 1
    assert hits[0].keyword == "appel d'offres"


def test_keyword_not_matched_inside_larger_word():
    page = make_page("Le cautionnement bancaire est exigé.")
    assert find_omission_candidates([page], [], ["caution"]) == []


def test_empty_pages_are_ignored():
    pages = [make_page("", num=1), make_page("   ", num=2)]
    assert find_omission_candidates(pages, [], ["caution"]) == []


def test_duplicate_occurrences_reported_once():
    page = make_page("Caution requise. La caution doit être bancaire.")
    hits = find_omission_candidates([page], [], ["caution"])
    assert len(hits) == 1


def test_multiple_pages_and_keywords_reported_in_order():
    pages = [
        make_page("Caution provisoire exigée.", num=1),
        make_page("Attestation fiscale requise. Caution provisoire aussi.", num=2),
    ]
    hits = find_omission_candidates(
        pages, [], ["caution provisoire", "attestation fiscale"]
    )
    assert [(h.page, h.keyword) for h in hits] == [
        (1, "caution provisoire"),
        (2, "caution provisoire"),
        (2, "attestation fiscale"),
    ]
