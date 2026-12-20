"""Tests for the ChromaDB index builder (build plan, Step 2.3).

The embedder is always a small fake, so nothing here downloads or runs BGE-M3.
Tests that need the real ChromaDB are skipped automatically on a machine that
does not have it installed (for example CI, which installs only the core groups).
"""

import hashlib
import importlib
import importlib.util
import math
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from pukar.legal_rag import index as index_module
from pukar.legal_rag.index import (
    COLLECTION_NAME,
    Chunk,
    IndexBuildError,
    IndexStaleError,
    LegalIndexError,
    SentenceTransformerEmbedder,
    build_chunks,
    build_index,
    chunk_metadata,
    main,
    open_index,
)
from pukar.legal_rag.models import LegalCorpus, load_corpus

requires_chromadb = pytest.mark.skipif(
    importlib.util.find_spec("chromadb") is None, reason="chromadb is not installed"
)

FAKE_MODEL = "fake-hash-model"
SHA_A = "a" * 64
SHA_B = "b" * 64


class FakeEmbedder:
    """Deterministic 16-number vectors derived from a hash of the text."""

    model_name = FAKE_MODEL

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            raw = [byte - 127.5 for byte in hashlib.sha256(text.encode()).digest()[:16]]
            norm = math.sqrt(sum(value * value for value in raw))
            vectors.append([value / norm for value in raw])
        return vectors


class BrokenEmbedder:
    """Returns whatever vectors it was given, to test the sanity checks."""

    model_name = "broken"

    def __init__(self, vectors: list[list[float]]) -> None:
        self._vectors = vectors

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return self._vectors[: len(texts)]


def make_corpus(*, sha: str = SHA_A, verified: bool = True, labels: str = "12") -> LegalCorpus:
    """Two sections: s1 has sub-sections per ``labels``; s2 is plain text."""
    return LegalCorpus.model_validate(
        {
            "metadata": {
                "act": "Test Act",
                "version": "1.0.0",
                "source_url": "https://example.gov.in/act.pdf",
                "source_sha256": sha,
                "source_description": "Tiny test corpus.",
                "retrieved_on": "2026-12-15",
                "verified_on": "2026-12-16" if verified else None,
                "verification_notes": "Made for tests.",
                "section_count": 2,
            },
            "sections": [
                {
                    "number": "1",
                    "heading": "Jurisdiction of District Commission.",
                    "chapter": "IV",
                    "chapter_title": "COMMISSION",
                    "page": 17,
                    "text": "(1) one (2) two",
                    "subsections": [
                        {"label": label, "text": f"({label}) part {label}", "clause_labels": []}
                        for label in labels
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


# ------------------------------------------------------------ chunking


def test_build_chunks_makes_one_chunk_per_subsection_with_stable_ids() -> None:
    chunks = build_chunks(make_corpus())
    assert [chunk.chunk_id for chunk in chunks] == ["s1.1", "s1.2", "s2"]
    first = chunks[0]
    assert first.section_number == "1"
    assert first.subsection_label == "1"
    assert first.page == 17
    assert first.text == "(1) part 1"
    assert first.superseded_money_note == "limit is superseded"
    assert chunks[2].superseded_money_note == ""


def test_embedded_text_carries_the_section_number_and_heading() -> None:
    chunk = build_chunks(make_corpus())[1]
    assert chunk.embed_text == "Section 1. Jurisdiction of District Commission.\n(2) part 2"


def test_duplicate_subsection_labels_are_refused() -> None:
    with pytest.raises(IndexBuildError, match="duplicate chunk ids"):
        build_chunks(make_corpus(labels="11"))


def test_chunk_metadata_uses_only_plain_values() -> None:
    meta = chunk_metadata(build_chunks(make_corpus())[0])
    assert meta == {
        "section": "1",
        "subsection": "1",
        "heading": "Jurisdiction of District Commission.",
        "chapter": "IV",
        "page": 17,
        "superseded_money_note": "limit is superseded",
    }
    assert all(isinstance(value, str | int) for value in meta.values())


def test_the_real_corpus_chunks_cleanly() -> None:
    chunks = build_chunks(load_corpus())
    ids = {chunk.chunk_id for chunk in chunks}
    assert len(chunks) == len(ids) == 277
    assert {"s2", "s2.7", "s34.2", "s69.1", "s69.2", "s107.3"} <= ids
    assert all(chunk.embed_text.startswith("Section ") for chunk in chunks)
    flagged = {chunk.section_number for chunk in chunks if chunk.superseded_money_note}
    assert flagged == {"34", "47", "58"}


# ------------------------------------------------------------ refusing to build


def test_an_unverified_corpus_is_not_indexed(tmp_path: Path) -> None:
    with pytest.raises(IndexBuildError, match="not been verified"):
        build_index(make_corpus(verified=False), FakeEmbedder(), tmp_path / "idx")


@pytest.mark.parametrize(
    ("vectors", "message"),
    [
        ([[0.1, 0.2]], "returned 1 vectors for 3 chunks"),
        ([[], [], []], "empty vectors"),
        ([[0.1, 0.2], [0.1], [0.1, 0.2]], "different lengths"),
        ([[0.1, 0.2], [0.1, math.nan], [0.1, 0.2]], "NaN or infinite"),
        ([[0.1, 0.2], [0.1, math.inf], [0.1, 0.2]], "NaN or infinite"),
    ],
)
def test_nonsense_embeddings_are_rejected_before_anything_is_stored(
    tmp_path: Path, vectors: list[list[float]], message: str
) -> None:
    with pytest.raises(IndexBuildError, match=message):
        build_index(make_corpus(), BrokenEmbedder(vectors), tmp_path / "idx")
    assert not (tmp_path / "idx").exists()


def test_progress_is_reported_in_batches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(index_module, "EMBED_CALL_SIZE", 2)
    seen: list[tuple[int, int]] = []
    bad = BrokenEmbedder([])  # fails after the first batch is requested
    with pytest.raises(IndexBuildError):
        build_index(
            make_corpus(),
            bad,
            tmp_path / "idx",
            progress=lambda done, total: seen.append((done, total)),
        )
    assert seen[0] == (2, 3)


# ------------------------------------------------------------ the real model wrapper


def test_the_sentence_transformer_embedder_loads_lazily_and_normalises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, Any] = {"loads": 0}

    class FakeModel:
        max_seq_length = 0

        def encode(self, texts: list[str], **options: Any) -> Any:
            calls["options"] = options
            return SimpleNamespace(tolist=lambda: [[1.0, 0.0] for _ in texts])

    def fake_class(name: str, device: str) -> FakeModel:
        calls["loads"] += 1
        calls["name"], calls["device"] = name, device
        return FakeModel()

    monkeypatch.setattr(
        importlib, "import_module", lambda _name: SimpleNamespace(SentenceTransformer=fake_class)
    )
    embedder = SentenceTransformerEmbedder("some/model", batch_size=4, max_seq_length=999)
    assert calls["loads"] == 0
    assert embedder.model_name == "some/model"
    assert embedder.embed(["a", "b"]) == [[1.0, 0.0], [1.0, 0.0]]
    embedder.embed(["c"])
    assert calls["loads"] == 1
    assert (calls["name"], calls["device"]) == ("some/model", "cpu")
    assert calls["options"]["normalize_embeddings"] is True
    assert calls["options"]["batch_size"] == 4


def test_missing_sentence_transformers_gives_an_install_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_name: str) -> Any:
        raise ImportError("no module")

    monkeypatch.setattr(importlib, "import_module", refuse)
    with pytest.raises(LegalIndexError, match=r"sentence-transformers is not installed.*\.\[rag\]"):
        SentenceTransformerEmbedder().embed(["text"])


def test_missing_chromadb_gives_an_install_hint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse(_name: str) -> Any:
        raise ImportError("no module")

    monkeypatch.setattr(importlib, "import_module", refuse)
    with pytest.raises(LegalIndexError, match=r"chromadb is not installed.*\.\[rag\]"):
        open_index(tmp_path, make_corpus(), FAKE_MODEL)


def test_opening_a_folder_that_does_not_exist_says_to_rebuild(tmp_path: Path) -> None:
    with pytest.raises(IndexStaleError, match="no index found.*Rebuild it"):
        open_index(tmp_path / "missing", make_corpus(), FAKE_MODEL)


# ------------------------------------------------------------ with the real ChromaDB


@requires_chromadb
def test_build_then_open_round_trip(tmp_path: Path) -> None:
    corpus = make_corpus()
    info = build_index(corpus, FakeEmbedder(), tmp_path / "idx")
    assert (info.chunk_count, info.dimension) == (3, 16)
    assert info.embedding_model == FAKE_MODEL
    collection = open_index(tmp_path / "idx", corpus, FAKE_MODEL)
    assert collection.count() == 3
    stored = collection.get(ids=["s1.2"], include=["documents", "metadatas"])
    assert stored["documents"] == ["(2) part 2"]
    assert stored["metadatas"][0]["section"] == "1"
    assert stored["metadatas"][0]["superseded_money_note"] == "limit is superseded"


@requires_chromadb
def test_rebuilding_replaces_the_old_index_instead_of_adding_to_it(tmp_path: Path) -> None:
    build_index(make_corpus(), FakeEmbedder(), tmp_path / "idx")
    build_index(make_corpus(), FakeEmbedder(), tmp_path / "idx")
    assert open_index(tmp_path / "idx", make_corpus(), FAKE_MODEL).count() == 3


@requires_chromadb
def test_the_nearest_chunk_to_its_own_vector_is_itself(tmp_path: Path) -> None:
    corpus = make_corpus()
    build_index(corpus, FakeEmbedder(), tmp_path / "idx")
    collection = open_index(tmp_path / "idx", corpus, FAKE_MODEL)
    chunk: Chunk = build_chunks(corpus)[2]
    query = FakeEmbedder().embed([chunk.embed_text])
    result = collection.query(query_embeddings=query, n_results=1)
    assert result["ids"] == [[chunk.chunk_id]]


@requires_chromadb
def test_an_index_built_by_a_different_model_is_stale(tmp_path: Path) -> None:
    build_index(make_corpus(), FakeEmbedder(), tmp_path / "idx")
    with pytest.raises(IndexStaleError, match="embedding_model is 'fake-hash-model'"):
        open_index(tmp_path / "idx", make_corpus(), "some-other-model")


@requires_chromadb
def test_an_index_built_from_a_different_corpus_is_stale(tmp_path: Path) -> None:
    build_index(make_corpus(sha=SHA_A), FakeEmbedder(), tmp_path / "idx")
    with pytest.raises(IndexStaleError, match="corpus_sha256"):
        open_index(tmp_path / "idx", make_corpus(sha=SHA_B), FAKE_MODEL)


@requires_chromadb
def test_an_index_with_missing_chunks_is_stale(tmp_path: Path) -> None:
    corpus = make_corpus()
    build_index(corpus, FakeEmbedder(), tmp_path / "idx")
    open_index(tmp_path / "idx", corpus, FAKE_MODEL).delete(ids=["s2"])
    with pytest.raises(IndexStaleError, match="holds 2 chunks, expected 3"):
        open_index(tmp_path / "idx", corpus, FAKE_MODEL)


@requires_chromadb
def test_a_folder_without_our_collection_is_stale(tmp_path: Path) -> None:
    index_module._open_client(tmp_path)  # creates an empty ChromaDB store
    with pytest.raises(IndexStaleError, match=f"has no '{COLLECTION_NAME}' data"):
        open_index(tmp_path, make_corpus(), FAKE_MODEL)


# ------------------------------------------------------------ command line


def write_corpus_file(folder: Path, *, verified: bool) -> Path:
    path = folder / "corpus.json"
    path.write_text(make_corpus(verified=verified).model_dump_json(), encoding="utf-8")
    return path


@requires_chromadb
def test_main_builds_the_index_and_prints_a_summary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(index_module, "SentenceTransformerEmbedder", lambda _model: FakeEmbedder())
    corpus_path = write_corpus_file(tmp_path, verified=True)
    code = main(["--corpus", str(corpus_path), "--index-dir", str(tmp_path / "idx")])
    output = capsys.readouterr().out
    assert code == 0
    assert "chunks indexed  : 3" in output
    assert "vector length   : 16" in output
    assert (tmp_path / "idx").exists()


def test_main_reports_an_unverified_corpus_and_exits_with_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    corpus_path = write_corpus_file(tmp_path, verified=False)
    code = main(["--corpus", str(corpus_path), "--index-dir", str(tmp_path / "idx")])
    assert code == 1
    assert "has not been verified" in capsys.readouterr().out
    assert not (tmp_path / "idx").exists()


def test_main_reports_a_missing_corpus_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["--corpus", str(tmp_path / "nope.json")])
    assert code == 1
    assert "cannot read corpus" in capsys.readouterr().out


def test_main_reports_index_errors_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        index_module, "SentenceTransformerEmbedder", lambda _model: BrokenEmbedder([])
    )
    corpus_path = write_corpus_file(tmp_path, verified=True)
    code = main(["--corpus", str(corpus_path), "--index-dir", str(tmp_path / "idx")])
    assert code == 1
    assert "error: embedder returned 0 vectors" in capsys.readouterr().out
