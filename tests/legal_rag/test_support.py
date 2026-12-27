"""Tests for the claim-to-section support check (build plan, Step 2.4).

Rankers are either scripted fakes or the keyword ranker over the real, committed
corpus. The dense ranker is tested with a fake searcher, so nothing here loads
BGE-M3 or touches the network.
"""

import pytest

from pukar.legal_rag.citations import Citation, SupportVerdict, extract_citations, verify_text
from pukar.legal_rag.models import LegalCorpus, load_corpus
from pukar.legal_rag.retrieve import RetrievalResult, RetrievedChunk
from pukar.legal_rag.support import (
    FETCH_CHUNKS,
    Bm25Ranker,
    DenseRanker,
    RankedChunk,
    TopKSupportChecker,
    focus_claim,
    tokenise,
)

LIMITATION_CLAIM = (
    "The complaint must be filed within two years from the date on which the cause of "
    "action arose, as provided by Section {}."
)


@pytest.fixture(scope="module")
def corpus() -> LegalCorpus:
    return load_corpus()


@pytest.fixture(scope="module")
def bm25(corpus: LegalCorpus) -> Bm25Ranker:
    return Bm25Ranker(corpus)


def hit(section: str, score: float = 1.0, label: str = "1") -> RankedChunk:
    return RankedChunk(f"s{section}.{label}", section, score)


class ScriptedRanker:
    """Returns the same scripted hits for any query and remembers the queries."""

    name = "scripted"

    def __init__(self, hits: list[RankedChunk]) -> None:
        self._hits = hits
        self.queries: list[str] = []

    def rank(self, query: str, top_k: int) -> list[RankedChunk]:
        self.queries.append(query)
        return self._hits[:top_k]


def one_citation(text: str) -> Citation:
    [citation] = extract_citations(text)
    return citation


# ------------------------------------------------------------ tokenising


def test_tokenise_lowercases_stems_and_drops_stopwords_and_short_words() -> None:
    assert tokenise("The Commission MAY direct replacing of the goods") == [
        "commission",
        "direct",
        "replac",
        "good",
    ]
    assert tokenise("it is on an ox") == []


def test_tokenise_ignores_digits_and_non_english_text() -> None:
    assert tokenise("42,000 रुपये 25") == []


# ------------------------------------------------------------ the keyword ranker


def test_bm25_finds_the_limitation_rule_for_a_limitation_question(bm25: Bm25Ranker) -> None:
    hits = bm25.rank("filed within two years from the date the cause of action arose", 5)
    assert hits[0].section_number == "69"
    assert hits == sorted(hits, key=lambda h: -h.score)


def test_bm25_finds_the_penalty_for_disobeying_an_order(bm25: Bm25Ranker) -> None:
    hits = bm25.rank("imprisonment and fine for failing to comply with an order", 5)
    assert "72" in [h.section_number for h in hits]


def test_bm25_abstains_when_it_recognises_too_few_terms(bm25: Bm25Ranker) -> None:
    assert bm25.rank("xyzzy plugh quux", 5) == []
    assert bm25.rank("order", 5) == []
    assert bm25.rank("", 5) == []


def test_bm25_returns_no_more_than_asked_for_and_never_more_than_the_cap(
    bm25: Bm25Ranker,
) -> None:
    query = "the commission may order the opposite party to pay compensation to the consumer"
    assert len(bm25.rank(query, 3)) == 3
    assert len(bm25.rank(query, 500)) <= FETCH_CHUNKS


def test_bm25_reports_chunk_ids_that_belong_to_their_sections(bm25: Bm25Ranker) -> None:
    for ranked in bm25.rank("appeal to the state commission within forty-five days", 10):
        assert ranked.chunk_id.startswith(f"s{ranked.section_number}")


# ------------------------------------------------------------ the dense ranker


class FakeSearcher:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def search(self, query: str, *, top_k: int) -> RetrievalResult:
        self.calls.append((query, top_k))
        chunk = RetrievedChunk(
            chunk_id="s39.1",
            section_number="39",
            subsection_label="1",
            heading="Findings of District Commission.",
            chapter="IV",
            page=21,
            text="(1) remedies",
            score=0.62,
            superseded_money_note="",
        )
        return RetrievalResult(query=query, chunks=(chunk,))


def test_dense_ranker_wraps_the_retriever_and_caps_the_depth() -> None:
    searcher = FakeSearcher()
    ranker = DenseRanker(searcher)
    assert ranker.name == "dense"
    assert ranker.rank("replacement of defective goods", 500) == [RankedChunk("s39.1", "39", 0.62)]
    assert searcher.calls == [("replacement of defective goods", FETCH_CHUNKS)]


# ------------------------------------------------------------ focusing the claim


def test_the_citation_words_are_cut_out_of_the_claim() -> None:
    text = (
        "The Commission may order a refund under Section 39(1)(c) "
        "of the Consumer Protection Act, 2019."
    )
    [citation] = extract_citations(text)
    focused = focus_claim(citation.claim)
    assert "Section" not in focused
    assert "Consumer Protection" not in focused
    assert "may order a refund" in focused


def test_only_the_cited_sentence_is_used_by_default() -> None:
    text = (
        "He bought an air conditioner. It failed within a week. "
        "Section 39 lets the Commission order replacement."
    )
    [citation] = extract_citations(text)
    focused = focus_claim(citation.claim)
    assert "lets the Commission order replacement" in focused
    assert "air conditioner" not in focused


def test_context_sentences_add_earlier_sentences() -> None:
    text = (
        "He bought an air conditioner. It failed within a week. "
        "Section 39 lets the Commission order replacement."
    )
    [citation] = extract_citations(text)
    one = focus_claim(citation.claim, context_sentences=1)
    assert "It failed within a week" in one
    assert "air conditioner" not in one
    two = focus_claim(citation.claim, context_sentences=2)
    assert "air conditioner" in two


def test_a_very_short_cited_sentence_pulls_in_the_sentence_before_it() -> None:
    text = "The seller ignored three reminders about the defective unit. See Section 39."
    [citation] = extract_citations(text)
    assert "ignored three reminders" in focus_claim(citation.claim)


def test_every_citation_in_the_window_is_removed_not_only_the_one_checked() -> None:
    text = "Sections 34 and 47 of the Act decide the forum and Section 35 the filing."
    [first, *_] = extract_citations(text)
    focused = focus_claim(first.claim)
    assert "Section" not in focused
    assert "35" not in focused


def test_text_without_a_citation_focuses_on_its_first_sentence() -> None:
    assert focus_claim("Plain text without any reference. Second sentence.") == (
        "Plain text without any reference."
    )


# ------------------------------------------------------------ the checker


def check(
    ranker: ScriptedRanker, section: str, *, top_sections: int = 5, context: int = 0
) -> SupportVerdict:
    text = f"The Commission may direct replacement of the defective goods, Section {section}."
    citation = one_citation(text)
    checker = TopKSupportChecker(ranker, top_sections=top_sections, context_sentences=context)
    return checker.check(citation.claim, citation)


def test_a_cited_section_in_the_top_sections_is_supported() -> None:
    verdict = check(ScriptedRanker([hit("39", 0.9), hit("2", 0.5), hit("35", 0.4)]), "39")
    assert verdict.supported
    assert verdict.score == 0.9
    assert verdict.method == "scripted top-5"


def test_a_cited_section_missing_from_the_top_sections_is_flagged() -> None:
    verdict = check(ScriptedRanker([hit("39", 0.9), hit("2", 0.5), hit("35", 0.4)]), "72")
    assert not verdict.supported
    assert verdict.score == 0.0


def test_top_sections_counts_sections_not_chunks() -> None:
    ranked = [hit("39", 0.9, str(n)) for n in range(1, 7)] + [hit("69", 0.5), hit("72", 0.4)]
    assert check(ScriptedRanker(ranked), "69", top_sections=2).supported
    assert not check(ScriptedRanker(ranked), "72", top_sections=2).supported
    assert check(ScriptedRanker(ranked), "72", top_sections=3).supported


def test_the_score_is_the_best_chunk_score_of_the_cited_section() -> None:
    ranked = [hit("39", 0.9), hit("69", 0.3, "1"), hit("69", 0.7, "2")]
    assert check(ScriptedRanker(ranked), "69").score == 0.7


def test_the_checker_abstains_when_the_ranker_cannot_judge() -> None:
    verdict = check(ScriptedRanker([]), "39")
    assert verdict.supported
    assert verdict.score == 0.0
    assert "abstained" in verdict.method


def test_the_checker_abstains_when_nothing_is_left_of_the_claim() -> None:
    ranker = ScriptedRanker([hit("39")])
    citation = one_citation("Section 39")
    verdict = TopKSupportChecker(ranker).check(citation.claim, citation)
    assert verdict.supported
    assert "no claim text" in verdict.method
    assert ranker.queries == []


def test_the_ranker_is_given_the_claim_without_the_citation() -> None:
    ranker = ScriptedRanker([hit("39")])
    check(ranker, "39")
    assert ranker.queries == ["The Commission may direct replacement of the defective goods, ."]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [({"top_sections": 0}, "top_sections"), ({"context_sentences": -1}, "context_sentences")],
)
def test_bad_settings_are_refused(kwargs: dict[str, int], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        TopKSupportChecker(ScriptedRanker([]), **kwargs)


# ------------------------------------------------------------ end to end with the real corpus


def test_a_right_citation_is_supported_and_a_wrong_one_is_flagged(
    corpus: LegalCorpus, bm25: Bm25Ranker
) -> None:
    checker = TopKSupportChecker(bm25)
    right = verify_text(LIMITATION_CLAIM.format("69(1)"), corpus, support_checker=checker)
    assert right.all_valid
    wrong = verify_text(LIMITATION_CLAIM.format("41"), corpus, support_checker=checker)
    assert [c.status.value for c in wrong.checks] == ["valid"]
    assert len(wrong.unsupported) == 1
    assert not wrong.all_valid


def test_a_claim_too_short_for_the_keyword_ranker_is_not_flagged(
    corpus: LegalCorpus, bm25: Bm25Ranker
) -> None:
    report = verify_text(
        "The order was not obeyed, Section 69.", corpus, support_checker=TopKSupportChecker(bm25)
    )
    [only] = report.checks
    assert only.support is not None
    assert only.support.supported
    assert "abstained" in only.support.method


def test_the_dense_ranker_plugs_into_verification(corpus: LegalCorpus) -> None:
    checker = TopKSupportChecker(DenseRanker(FakeSearcher()))
    supported = verify_text(
        "The Commission can direct a refund, Section 39(1)(c).", corpus, support_checker=checker
    )
    assert supported.all_valid
    flagged = verify_text(
        "The Commission can direct a refund, Section 72.", corpus, support_checker=checker
    )
    assert len(flagged.unsupported) == 1
