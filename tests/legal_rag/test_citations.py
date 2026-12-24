"""Tests for the citation extractor and verifier (build plan, Step 2.4).

Most tests use the real, committed corpus so the expectations are about the real
Act (Section 69 is the limitation rule, Section 85 has no numbered sub-sections,
and so on). Nothing here touches the network or a model.
"""

from typing import Any

import pytest

from pukar.legal_rag.citations import (
    Citation,
    CitationStatus,
    SupportVerdict,
    check_citation,
    extract_citations,
    headings_match,
    normalise_text,
    verify_text,
)
from pukar.legal_rag.models import LegalCorpus, load_corpus


@pytest.fixture(scope="module")
def corpus() -> LegalCorpus:
    return load_corpus()


def labels(text: str) -> list[str]:
    return [citation.label for citation in extract_citations(text)]


def statuses(text: str, corpus: LegalCorpus, **options: Any) -> list[str]:
    return [check.status.value for check in verify_text(text, corpus, **options).checks]


# ------------------------------------------------------------ extraction: English


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("under Section 39(1)(a) of the Act", ["Section 39(1)(a)"]),
        ("See sections 35 and 36, and Sec. 69(2).", ["Section 35", "Section 36", "Section 69(2)"]),
        (
            "Sections 34(2), 35 and 38(2)(a) apply",
            ["Section 34(2)", "Section 35", "Section 38(2)(a)"],
        ),
        ("as per u/s 72", ["Section 72"]),
        ("S.69(1), SECTION 36 and Sec 38", ["Section 69(1)", "Section 36", "Section 38"]),
        (
            "Sections 35 to 38 describe the procedure",
            ["Section 35", "Section 36", "Section 37", "Section 38"],
        ),
        ("Section 2(7)(ii) defines a consumer", ["Section 2(7)(ii)"]),
        ("Section 34(2)(a), (b) and (c)", ["Section 34(2)(a)(b)(c)"]),
        ("sub-section (2) of section 69", ["Section 69(2)"]),
        ("clause (a) of sub-section (1) of section 39", ["Section 39(1)(a)"]),
        ("Section 34, sub-section (2), clause (a)", ["Section 34(2)(a)"]),
    ],
)
def test_english_citation_forms(text: str, expected: list[str]) -> None:
    assert labels(text) == expected


def test_quantities_next_to_a_section_are_not_taken_for_section_numbers() -> None:
    assert labels("He paid Rs. 42,000 within 25 days; Section 69, 2 years apply.") == ["Section 69"]
    assert labels("Section 69, 30 days later he replied.") == ["Section 69"]


def test_text_without_a_section_reference_has_no_citations() -> None:
    assert extract_citations("The AC stopped cooling after 25 days. Rs. 42,000 was paid.") == []
    assert extract_citations("") == []


def test_a_head_word_without_a_number_is_ignored() -> None:
    assert extract_citations("This section explains the rule. Sections vary.") == []


def test_ranges_that_are_backwards_or_huge_are_not_expanded() -> None:
    assert labels("Sections 38 to 35") == ["Section 38"]
    assert labels("Sections 1 to 900") == ["Section 1"]


# ------------------------------------------------------------ extraction: Hindi and Hinglish


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("उपभोक्ता संरक्षण अधिनियम, 2019 की धारा 69 के अनुसार", ["Section 69"]),
        ("धारा ३४ की उपधारा (२) के तहत", ["Section 34(2)"]),
        ("धारा ३९(१)", ["Section 39(1)"]),
        ("धारा 35 और 36", ["Section 35", "Section 36"]),
        ("धारा 35 से 37", ["Section 35", "Section 36", "Section 37"]),
        ("धारा 69(1) और 69(2) लागू हैं", ["Section 69(1)", "Section 69(2)"]),
        ("dhara 69 ke anusar complaint 2 saal mein", ["Section 69"]),
        ("सेक्शन 39 के तहत", ["Section 39"]),
    ],
)
def test_hindi_and_hinglish_citation_forms(text: str, expected: list[str]) -> None:
    assert labels(text) == expected


def test_devanagari_digits_are_converted() -> None:
    assert normalise_text("धारा ३४(२)") == "धारा 34(2)"
    assert normalise_text("Section 34") == "Section 34"


# ------------------------------------------------------------ which statute


def named(text: str) -> tuple[str | None, bool, bool]:
    [citation] = extract_citations(text)
    return citation.statute_name, citation.statute_is_cpa2019, citation.statute_stated


@pytest.mark.parametrize(
    "text",
    [
        "Section 39 of the Consumer Protection Act, 2019",
        "Under the Consumer Protection Act, 2019, Section 39 applies.",
        "The Consumer Protection Act, 2019 (Section 39) lists remedies.",
        "Section 39 of the Act",
        "Section 39 of this Act",
        "Section 39 of the CPA 2019",
        "उपभोक्ता संरक्षण अधिनियम, 2019 की धारा 39",
    ],
)
def test_the_2019_act_is_recognised_when_named(text: str) -> None:
    _, is_cpa, stated = named(text)
    assert is_cpa
    assert stated


@pytest.mark.parametrize(
    "text",
    [
        "Section 420 of the Indian Penal Code, 1860 deals with cheating.",
        "Under the Indian Contract Act, 1872, Section 73 provides damages.",
        "Section 66 of the Information Technology Act, 2000",
        "Section 125 of the Code of Criminal Procedure, 1973",
        "Consumer Protection Act, 1986 Section 12 applies.",
        "Section 69 of the CPA 1986 gives two years.",
        "भारतीय दंड संहिता की धारा 420 के तहत",
        "भारतीय अनुबंध अधिनियम, 1872 की धारा 73 के तहत",
        "उपभोक्ता संरक्षण अधिनियम, 1986 की धारा 12 के अनुसार",
    ],
)
def test_other_statutes_and_the_repealed_1986_act_are_not_the_2019_act(text: str) -> None:
    _, is_cpa, stated = named(text)
    assert not is_cpa
    assert stated


def test_a_citation_naming_no_statute_is_assumed_to_be_the_2019_act() -> None:
    assert named("Section 69 bars late complaints.") == (None, True, False)


def test_one_statute_name_covers_every_section_in_the_list() -> None:
    cited = extract_citations("Sections 34 and 47 of the Consumer Protection Act, 1986")
    assert [c.statute_is_cpa2019 for c in cited] == [False, False]


# ------------------------------------------------------------ stated headings


def test_a_heading_in_brackets_or_quotes_is_captured() -> None:
    [bracketed] = extract_citations("Section 69 (Limitation period) bars late claims.")
    assert bracketed.stated_heading == "Limitation period"
    [quoted] = extract_citations('Section 34 titled "Jurisdiction of District Commission" applies.')
    assert quoted.stated_heading == "Jurisdiction of District Commission"
    [with_statute] = extract_citations(
        "Section 69 (Limitation period) of the Consumer Protection Act, 2019"
    )
    assert with_statute.stated_heading == "Limitation period"
    assert with_statute.statute_is_cpa2019


def test_clause_letters_and_amounts_in_brackets_are_not_headings() -> None:
    [citation] = extract_citations("Section 34 (a) and a fee (Rs. 500) apply.")
    assert citation.stated_heading is None


def test_a_heading_is_not_attached_when_several_sections_are_listed() -> None:
    cited = extract_citations("Sections 35 and 36 (Manner of complaint)")
    assert [c.stated_heading for c in cited] == [None, None]


@pytest.mark.parametrize(
    ("stated", "actual", "expected"),
    [
        ("Limitation period", "Limitation period.", True),
        ("limitation  PERIOD", "Limitation period.", True),
        ("Definitions", "Definitions.", True),
        ("Jurisdiction of the District Commission", "Jurisdiction of District Commission.", True),
        ("Appeal against order", "Limitation period.", False),
        ("", "Limitation period.", False),
        ("Limitation period", "", False),
    ],
)
def test_heading_matching_allows_small_slips_only(stated: str, actual: str, expected: bool) -> None:
    assert headings_match(stated, actual) is expected


# ------------------------------------------------------------ verification statuses


def test_valid_citations_to_real_provisions(corpus: LegalCorpus) -> None:
    text = "Section 69(1), Section 39(1)(c), Section 2(7)(ii) and Section 34(2)(a)."
    assert statuses(text, corpus) == ["valid"] * 4


def test_a_section_the_act_does_not_have_is_unknown(corpus: LegalCorpus) -> None:
    [check] = verify_text(
        "Section 187 of the Consumer Protection Act, 2019 applies.", corpus
    ).checks
    assert check.status is CitationStatus.UNKNOWN_SECTION
    assert "has no Section 187" in check.detail
    assert "1 to 107" in check.detail


def test_section_zero_and_huge_numbers_are_unknown(corpus: LegalCorpus) -> None:
    assert statuses("Section 0 and Section 108 and Section 9999", corpus) == ["unknown_section"] * 3


def test_a_missing_subsection_is_wrong_subsection(corpus: LegalCorpus) -> None:
    [check] = verify_text("Section 85(1) says the provider is liable.", corpus).checks
    assert check.status is CitationStatus.WRONG_SUBSECTION
    assert "no numbered sub-sections" in check.detail
    [other] = verify_text("Section 69(3) applies.", corpus).checks
    assert other.status is CitationStatus.WRONG_SUBSECTION
    assert "(1), (2)" in other.detail


def test_a_missing_clause_is_wrong_subsection(corpus: LegalCorpus) -> None:
    [check] = verify_text("Section 34(2)(z) says so.", corpus).checks
    assert check.status is CitationStatus.WRONG_SUBSECTION
    assert "has no clause (z)" in check.detail


def test_another_statute_is_never_checked_against_the_act(corpus: LegalCorpus) -> None:
    [check] = verify_text(
        "Under the Indian Contract Act, 1872, Section 73 provides damages.", corpus
    ).checks
    assert check.status is CitationStatus.OTHER_STATUTE
    assert "Indian Contract Act, 1872" in check.detail


def test_a_wrong_heading_is_reported_with_the_real_one(corpus: LegalCorpus) -> None:
    [check] = verify_text("Section 69 (Appeal against order) bars late claims.", corpus).checks
    assert check.status is CitationStatus.HEADING_MISMATCH
    assert check.actual_heading == "Limitation period."
    assert "Appeal against order" in check.detail


def test_the_right_heading_passes(corpus: LegalCorpus) -> None:
    assert statuses("Section 69 (Limitation period) of the Act", corpus) == ["valid"]


def test_the_first_failing_rule_decides_the_status(corpus: LegalCorpus) -> None:
    # Section 187 does not exist, so the heading it states is never examined.
    assert statuses("Section 187 (Limitation period)", corpus) == ["unknown_section"]
    # An unknown statute wins over everything else.
    assert statuses("Section 187 of the Indian Penal Code", corpus) == ["other_statute"]


# ------------------------------------------------------------ the retrieved set


def test_a_real_provision_outside_the_allowed_set_is_rejected(corpus: LegalCorpus) -> None:
    allowed = {"s39.1", "s69.1"}
    text = "Section 69, Section 39(1), Section 34(2) and Section 72."
    assert statuses(text, corpus, allowed_chunk_ids=allowed) == [
        "valid",
        "valid",
        "not_in_retrieved_set",
        "not_in_retrieved_set",
    ]


def test_a_subsection_must_itself_be_allowed(corpus: LegalCorpus) -> None:
    allowed = {"s69.1"}
    assert statuses("Section 69(1)", corpus, allowed_chunk_ids=allowed) == ["valid"]
    assert statuses("Section 69(2)", corpus, allowed_chunk_ids=allowed) == ["not_in_retrieved_set"]


def test_a_whole_section_chunk_allows_any_subsection_citation(corpus: LegalCorpus) -> None:
    assert statuses("Section 85", corpus, allowed_chunk_ids={"s85"}) == ["valid"]


def test_the_retrieved_set_check_is_skipped_when_none_is_given(corpus: LegalCorpus) -> None:
    report = verify_text("Section 34(2)", corpus)
    assert not report.retrieved_set_checked
    assert report.all_valid
    assert verify_text("Section 34(2)", corpus, allowed_chunk_ids=set()).retrieved_set_checked


def test_an_empty_allowed_set_rejects_every_citation(corpus: LegalCorpus) -> None:
    assert (
        statuses("Section 69 and Section 39", corpus, allowed_chunk_ids=set())
        == ["not_in_retrieved_set"] * 2
    )


def test_malformed_chunk_ids_in_the_allowed_set_are_ignored(corpus: LegalCorpus) -> None:
    assert statuses("Section 69", corpus, allowed_chunk_ids={"banana", "69"}) == [
        "not_in_retrieved_set"
    ]


# ------------------------------------------------------------ warnings


def test_citing_a_superseded_money_section_near_an_amount_warns(corpus: LegalCorpus) -> None:
    [check] = verify_text("A claim of one crore rupees falls under Section 34.", corpus).checks
    assert check.status is CitationStatus.VALID
    assert any("old money limits" in warning for warning in check.warnings)


def test_citing_a_superseded_section_without_money_does_not_warn_about_money(
    corpus: LegalCorpus,
) -> None:
    [check] = verify_text("Section 34(2) lists where to file, of the Act.", corpus).checks
    assert not any("old money limits" in warning for warning in check.warnings)


def test_a_citation_without_a_named_statute_carries_a_warning(corpus: LegalCorpus) -> None:
    [unnamed] = verify_text("Section 69 applies.", corpus).checks
    assert any("no statute named" in warning for warning in unnamed.warnings)
    [named_check] = verify_text("Section 69 of the Consumer Protection Act, 2019", corpus).checks
    assert named_check.warnings == ()


# ------------------------------------------------------------ report and support hook


class FakeSupport:
    """Says every claim mentioning 'cricket' is unsupported."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def check(self, claim: str, citation: Citation) -> SupportVerdict:
        self.asked.append((claim, citation.label))
        supported = "cricket" not in claim
        return SupportVerdict(supported=supported, score=0.9 if supported else 0.1, method="fake")


def test_the_support_checker_is_asked_only_about_structurally_valid_citations(
    corpus: LegalCorpus,
) -> None:
    checker = FakeSupport()
    report = verify_text(
        "Section 69 applies. Section 187 applies.", corpus, support_checker=checker
    )
    assert [label for _, label in checker.asked] == ["Section 69"]
    assert report.checks[0].support is not None
    assert report.checks[1].support is None


def test_an_unsupported_claim_is_flagged_without_changing_the_status(corpus: LegalCorpus) -> None:
    report = verify_text(
        "He won the cricket match, so Section 69 applies.", corpus, support_checker=FakeSupport()
    )
    [check] = report.checks
    assert check.status is CitationStatus.VALID
    assert check.is_valid
    assert report.invalid == ()
    assert report.unsupported == (check,)
    assert not report.all_valid


def test_all_valid_needs_no_invalid_and_no_unsupported_citations(corpus: LegalCorpus) -> None:
    good = verify_text("Section 69 applies.", corpus, support_checker=FakeSupport())
    assert good.all_valid
    bad = verify_text("Section 187 applies.", corpus)
    assert not bad.all_valid
    assert len(bad.invalid) == 1


def test_a_draft_with_no_citations_is_trivially_valid(corpus: LegalCorpus) -> None:
    report = verify_text("The AC stopped working after 25 days.", corpus)
    assert report.checks == ()
    assert report.all_valid


def test_check_citation_works_on_one_citation_directly(corpus: LegalCorpus) -> None:
    [citation] = extract_citations("Section 72 of the Act")
    check = check_citation(citation, corpus)
    assert check.status is CitationStatus.VALID
    assert check.actual_heading == "Penalty for non-compliance of order."


def test_the_claim_window_surrounds_the_citation(corpus: LegalCorpus) -> None:
    [citation] = extract_citations(
        "The seller refused a refund. Section 39(1)(c) allows it. Thanks."
    )
    assert "refused a refund" in citation.claim
    assert "Thanks" in citation.claim
    assert citation.raw.startswith("Section 39(1)(c)")


def test_the_same_citation_repeated_is_checked_each_time(corpus: LegalCorpus) -> None:
    assert statuses("Section 69. Later, Section 69 again.", corpus) == ["valid", "valid"]
