"""Tests for the retriever (build plan, Step 2.3).

Most tests use a fake ChromaDB collection that returns results in ChromaDB's
shape, so they run anywhere. A few use the real ChromaDB with a tiny index and a
fake embedder, and are skipped when ChromaDB is not installed (for example CI).
Nothing here downloads or runs BGE-M3.
"""

import hashlib
import importlib.util
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from pukar.legal_rag import retrieve as retrieve_module
from pukar.legal_rag.index import IndexStaleError, LegalIndexError, build_chunks, build_index
from pukar.legal_rag.models import LegalCorpus
from pukar.legal_rag.retrieve import (
    MAX_TOP_K,
    LegalRetriever,
    RetrievalResult,
    RetrievedChunk,
    main,
)

requires_chromadb = pytest.mark.skipif(
    importlib.util.find_spec("chromadb") is None, reason="chromadb is not installed"
)

FAKE_MODEL = "fake-hash-model"
DIMENSION = 16


class FakeEmbedder:
    """Deterministic 16-number vectors from a hash of the text, ignoring whitespace layout."""

    model_name = FAKE_MODEL

    def __init__(self) -> None:
        self.seen: list[str] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.seen.extend(texts)
        vectors = []
        for text in texts:
            tidy = " ".join(text.split())
            raw = [byte - 127.5 for byte in hashlib.sha256(tidy.encode()).digest()[:DIMENSION]]
            norm = math.sqrt(sum(value * value for value in raw))
            vectors.append([value / norm for value in raw])
        return vectors


class FakeCollection:
    """Answers ``query`` in ChromaDB's response shape and records the request."""

    def __init__(self, count: int = 10, dimension: int | None = DIMENSION) -> None:
        self._count = count
        self.metadata: dict[str, Any] | None = {} if dimension is None else {"dimension": dimension}
        self.requests: list[dict[str, Any]] = []

    def count(self) -> int:
        return self._count

    def query(self, **request: Any) -> dict[str, Any]:
        self.requests.append(request)
        return {
            "ids": [["s39.1", "s2.10", "s69.1"]],
            "documents": [["(1) remedies text", '(10) "defect" means', "(1) two years"]],
            "metadatas": [
                [
                    meta("39", "1", "Findings of District Commission.", page=21),
                    meta("2", "10", "Definitions.", page=4),
                    meta("69", "1", "Limitation period.", page=28, note="n/a note"),
                ]
            ],
            "distances": [[0.10, 0.20, 0.60]],
        }


def meta(
    section: str, label: str, heading: str, *, page: int, note: str = ""
) -> dict[str, str | int]:
    return {
        "section": section,
        "subsection": label,
        "heading": heading,
        "chapter": "IV",
        "page": page,
        "superseded_money_note": note,
    }


def make_retriever(collection: FakeCollection | None = None) -> LegalRetriever:
    return LegalRetriever(collection or FakeCollection(), FakeEmbedder())


# ------------------------------------------------------------ result objects


def chunk(section: str, label: str, *, score: float = 0.5) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"s{section}.{label}" if label else f"s{section}",
        section_number=section,
        subsection_label=label,
        heading="Heading.",
        chapter="IV",
        page=1,
        text="text",
        score=score,
        superseded_money_note="",
    )


def test_citation_includes_the_subsection_only_when_there_is_one() -> None:
    assert chunk("34", "2").citation == "Section 34(2)"
    assert chunk("2", "").citation == "Section 2"


def test_result_exposes_retrieved_ids_and_distinct_sections_in_rank_order() -> None:
    result = RetrievalResult(
        query="q", chunks=(chunk("39", "1"), chunk("2", "10"), chunk("39", "2"), chunk("69", ""))
    )
    assert result.chunk_ids == {"s39.1", "s2.10", "s39.2", "s69"}
    assert result.section_numbers == ("39", "2", "69")


# ------------------------------------------------------------ searching


def test_search_turns_chroma_results_into_scored_chunks() -> None:
    result = make_retriever().search("defective AC", top_k=3)
    assert [c.chunk_id for c in result.chunks] == ["s39.1", "s2.10", "s69.1"]
    assert [c.score for c in result.chunks] == [0.9, 0.8, 0.4]
    top = result.chunks[0]
    assert (top.section_number, top.subsection_label, top.page) == ("39", "1", 21)
    assert top.heading == "Findings of District Commission."
    assert top.text == "(1) remedies text"
    assert top.citation == "Section 39(1)"
    assert result.chunks[2].superseded_money_note == "n/a note"


def test_search_cleans_the_question_before_embedding_it() -> None:
    embedder = FakeEmbedder()
    LegalRetriever(FakeCollection(), embedder).search("  defective \n\n  AC\tunit  ")
    assert embedder.seen == ["defective AC unit"]


def test_search_never_asks_for_more_results_than_the_index_holds() -> None:
    collection = FakeCollection(count=2)
    LegalRetriever(collection, FakeEmbedder()).search("q", top_k=5)
    assert collection.requests[0]["n_results"] == 2
    assert collection.requests[0]["include"] == ["documents", "metadatas", "distances"]


def test_min_score_drops_weak_matches_and_is_off_by_default() -> None:
    retriever = make_retriever()
    assert len(retriever.search("q").chunks) == 3
    kept = retriever.search("q", min_score=0.8).chunks
    assert [c.chunk_id for c in kept] == ["s39.1", "s2.10"]
    assert retriever.search("q", min_score=0.95).chunks == ()


@pytest.mark.parametrize("query", ["", "   ", "\n\t"])
def test_an_empty_question_is_refused(query: str) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        make_retriever().search(query)


@pytest.mark.parametrize("top_k", [0, -1, MAX_TOP_K + 1])
def test_top_k_outside_the_allowed_range_is_refused(top_k: int) -> None:
    with pytest.raises(ValueError, match="top_k must be between"):
        make_retriever().search("q", top_k=top_k)


def test_a_model_that_does_not_match_the_index_is_detected() -> None:
    retriever = LegalRetriever(FakeCollection(dimension=1024), FakeEmbedder())
    with pytest.raises(LegalIndexError, match="16 numbers but the index uses 1024"):
        retriever.search("q")


def test_an_index_without_a_recorded_dimension_still_searches() -> None:
    result = LegalRetriever(FakeCollection(dimension=None), FakeEmbedder()).search("q")
    assert len(result.chunks) == 3


# ------------------------------------------------------------ with the real ChromaDB


def tiny_corpus() -> LegalCorpus:
    return LegalCorpus.model_validate(
        {
            "metadata": {
                "act": "Test Act",
                "version": "1.0.0",
                "source_url": "https://example.gov.in/act.pdf",
                "source_sha256": "a" * 64,
                "source_description": "Tiny test corpus.",
                "retrieved_on": "2026-12-15",
                "verified_on": "2026-12-16",
                "verification_notes": "Made for tests.",
                "section_count": 2,
            },
            "sections": [
                {
                    "number": "1",
                    "heading": "Jurisdiction.",
                    "chapter": "IV",
                    "chapter_title": "COMMISSION",
                    "page": 17,
                    "text": "(1) one (2) two",
                    "subsections": [
                        {"label": "1", "text": "(1) part one", "clause_labels": []},
                        {"label": "2", "text": "(2) part two", "clause_labels": []},
                    ],
                    "superseded_money_note": "limit is superseded",
                },
                {
                    "number": "2",
                    "heading": "Limitation period.",
                    "chapter": "IV",
                    "chapter_title": "COMMISSION",
                    "page": 28,
                    "text": "A plain section.",
                    "subsections": [{"label": "", "text": "A plain section.", "clause_labels": []}],
                    "superseded_money_note": None,
                },
            ],
        }
    )


@requires_chromadb
def test_from_disk_finds_each_chunk_when_asked_for_its_own_text(tmp_path: Path) -> None:
    corpus = tiny_corpus()
    embedder = FakeEmbedder()
    build_index(corpus, embedder, tmp_path / "idx")
    retriever = LegalRetriever.from_disk(tmp_path / "idx", corpus=corpus, embedder=embedder)
    for built in build_chunks(corpus):
        top = retriever.search(built.embed_text, top_k=3).chunks[0]
        assert top.chunk_id == built.chunk_id
        assert top.score > 0.999


@requires_chromadb
def test_from_disk_refuses_an_index_built_by_another_model(tmp_path: Path) -> None:
    corpus = tiny_corpus()
    build_index(corpus, FakeEmbedder(), tmp_path / "idx")

    class OtherModel(FakeEmbedder):
        model_name = "some-other-model"

    with pytest.raises(IndexStaleError, match="embedding_model"):
        LegalRetriever.from_disk(tmp_path / "idx", corpus=corpus, embedder=OtherModel())


@requires_chromadb
def test_from_disk_refuses_a_missing_index(tmp_path: Path) -> None:
    with pytest.raises(IndexStaleError, match="no index found"):
        LegalRetriever.from_disk(tmp_path / "nope", corpus=tiny_corpus(), embedder=FakeEmbedder())


# ------------------------------------------------------------ command line


def test_main_prints_ranked_matches(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        LegalRetriever, "from_disk", classmethod(lambda cls, *a, **k: make_retriever())
    )
    code = main(["defective   AC", "--top-k", "3"])
    output = capsys.readouterr().out
    assert code == 0
    assert "query: defective AC" in output
    assert "1. Section 39(1)  score 0.900  [Findings of District Commission.]" in output
    assert "2. Section 2(10)  score 0.800" in output
    assert "   (1) remedies text" in output


def test_main_flags_sections_whose_money_limits_are_superseded(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Flagged(FakeCollection):
        def query(self, **request: Any) -> dict[str, Any]:
            response = super().query(**request)
            response["metadatas"][0][0]["superseded_money_note"] = "old limit"
            return response

    retriever = LegalRetriever(Flagged(), FakeEmbedder())
    monkeypatch.setattr(LegalRetriever, "from_disk", classmethod(lambda cls, *a, **k: retriever))
    main(["q"])
    assert "[money limit superseded]" in capsys.readouterr().out


def test_main_shortens_long_text_in_the_preview(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Long(FakeCollection):
        def query(self, **request: Any) -> dict[str, Any]:
            response = super().query(**request)
            response["documents"][0][0] = "word " * 100
            return response

    retriever = LegalRetriever(Long(), FakeEmbedder())
    monkeypatch.setattr(LegalRetriever, "from_disk", classmethod(lambda cls, *a, **k: retriever))
    main(["q"])
    preview = [line for line in capsys.readouterr().out.splitlines() if line.startswith("   word")]
    assert preview[0].endswith("...")
    assert len(preview[0]) <= retrieve_module.PREVIEW_CHARS + 10


@pytest.mark.parametrize(
    ("argv", "message"),
    [(["   "], "must not be empty"), (["q", "--top-k", "99"], "top_k must be between")],
)
def test_main_reports_bad_questions_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    message: str,
) -> None:
    monkeypatch.setattr(
        LegalRetriever, "from_disk", classmethod(lambda cls, *a, **k: make_retriever())
    )
    assert main(argv) == 1
    output = capsys.readouterr().out
    assert output.startswith("error: ")
    assert message in output


def test_main_reports_a_stale_or_missing_index(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(cls: type, *args: Any, **kwargs: Any) -> LegalRetriever:
        raise IndexStaleError("no index found at x. Rebuild it")

    monkeypatch.setattr(LegalRetriever, "from_disk", classmethod(refuse))
    assert main(["q"]) == 1
    assert "error: no index found" in capsys.readouterr().out
