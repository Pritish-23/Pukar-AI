"""Search the verified Act: a question in, the matching sub-sections out.

``LegalRetriever`` embeds the question with the same multilingual model that
built the index (so Hindi, Hinglish and English all land in one vector space)
and returns the nearest sub-sections of the Consumer Protection Act, 2019 with
their section numbers, headings and similarity scores.

Two safety properties matter to the rest of Pukar:

* The index is closed. Only text from the verified corpus can come back, so a
  drafted citation can be checked against exactly what was retrieved.
* Nothing here judges relevance. A low score is reported as a low score; the
  caller decides what to do, and the threshold is set from measurements, not guessed.
"""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Self

from pukar.legal_rag.index import (
    DEFAULT_INDEX_DIR,
    Embedder,
    LegalIndexError,
    SentenceTransformerEmbedder,
    open_index,
)
from pukar.legal_rag.models import CorpusLoadError, LegalCorpus, load_corpus

DEFAULT_TOP_K: Final = 5
MAX_TOP_K: Final = 20
PREVIEW_CHARS: Final = 160


@dataclass(frozen=True)
class RetrievedChunk:
    """One matching sub-section, with where it sits in the Act."""

    chunk_id: str
    section_number: str
    subsection_label: str
    heading: str
    chapter: str
    page: int
    text: str
    score: float
    superseded_money_note: str

    @property
    def citation(self) -> str:
        """How the provision is cited, e.g. 'Section 34(2)' or 'Section 69'."""
        suffix = f"({self.subsection_label})" if self.subsection_label else ""
        return f"Section {self.section_number}{suffix}"


@dataclass(frozen=True)
class RetrievalResult:
    """Everything one search returned, best match first."""

    query: str
    chunks: tuple[RetrievedChunk, ...]

    @property
    def chunk_ids(self) -> frozenset[str]:
        """Ids of the retrieved sub-sections (what a citation must be inside of)."""
        return frozenset(chunk.chunk_id for chunk in self.chunks)

    @property
    def section_numbers(self) -> tuple[str, ...]:
        """Distinct section numbers, ordered by their best-scoring chunk."""
        seen: list[str] = []
        for chunk in self.chunks:
            if chunk.section_number not in seen:
                seen.append(chunk.section_number)
        return tuple(seen)


class LegalRetriever:
    """Nearest-neighbour search over the index built by ``pukar.legal_rag.index``."""

    def __init__(self, collection: Any, embedder: Embedder) -> None:
        self._collection = collection
        self._embedder = embedder
        self._count = int(collection.count())
        stored_dimension = (collection.metadata or {}).get("dimension")
        self._dimension = int(stored_dimension) if stored_dimension is not None else None

    @classmethod
    def from_disk(
        cls,
        index_dir: Path = DEFAULT_INDEX_DIR,
        *,
        corpus: LegalCorpus | None = None,
        embedder: Embedder | None = None,
    ) -> Self:
        """Open the saved index, refusing one that is stale for this corpus or model."""
        verified = corpus if corpus is not None else load_corpus()
        model = embedder if embedder is not None else SentenceTransformerEmbedder()
        return cls(open_index(index_dir, verified, model.model_name), model)

    def search(
        self, query: str, *, top_k: int = DEFAULT_TOP_K, min_score: float | None = None
    ) -> RetrievalResult:
        """Return the ``top_k`` closest sub-sections to ``query``, best first.

        Args:
            query: A question or description in Hindi, Hinglish or English.
            top_k: How many sub-sections to return (1 to ``MAX_TOP_K``).
            min_score: If given, drop matches scoring below it. Scores are cosine
                similarities (1.0 = same direction); the right cut-off is chosen
                from measurements, so it is off by default.
        """
        cleaned = " ".join(query.split())
        if not cleaned:
            raise ValueError("query must not be empty")
        if not 1 <= top_k <= MAX_TOP_K:
            raise ValueError(f"top_k must be between 1 and {MAX_TOP_K}, got {top_k}")
        vector = self._embedder.embed([cleaned])[0]
        if self._dimension is not None and len(vector) != self._dimension:
            raise LegalIndexError(
                f"query vector has {len(vector)} numbers but the index uses "
                f"{self._dimension}; the index was built with a different model."
            )
        raw = self._collection.query(
            query_embeddings=[vector],
            n_results=min(top_k, self._count),
            include=["documents", "metadatas", "distances"],
        )
        chunks = tuple(
            chunk for chunk in self._parse(raw) if min_score is None or chunk.score >= min_score
        )
        return RetrievalResult(query=cleaned, chunks=chunks)

    @staticmethod
    def _parse(raw: Any) -> list[RetrievedChunk]:
        ids = raw["ids"][0]
        documents = raw["documents"][0]
        metadatas = raw["metadatas"][0]
        distances = raw["distances"][0]
        found: list[RetrievedChunk] = []
        for chunk_id, document, meta, distance in zip(
            ids, documents, metadatas, distances, strict=True
        ):
            found.append(
                RetrievedChunk(
                    chunk_id=str(chunk_id),
                    section_number=str(meta["section"]),
                    subsection_label=str(meta["subsection"]),
                    heading=str(meta["heading"]),
                    chapter=str(meta["chapter"]),
                    page=int(meta["page"]),
                    text=str(document),
                    score=round(1.0 - float(distance), 4),
                    superseded_money_note=str(meta["superseded_money_note"]),
                )
            )
        return found


def _format_hit(rank: int, chunk: RetrievedChunk) -> str:
    preview = " ".join(chunk.text.split())
    if len(preview) > PREVIEW_CHARS:
        preview = preview[:PREVIEW_CHARS].rstrip() + "..."
    flag = "  [money limit superseded]" if chunk.superseded_money_note else ""
    return (
        f"{rank}. {chunk.citation}  score {chunk.score:.3f}  [{chunk.heading}]{flag}\n   {preview}"
    )


def main(argv: list[str] | None = None) -> int:
    """Command line entry: print the best matches for one question."""
    parser = argparse.ArgumentParser(description="Search the verified Act from the command line.")
    parser.add_argument("query", help="Your question in Hindi, Hinglish or English.")
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    args = parser.parse_args(argv)

    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")
    try:
        retriever = LegalRetriever.from_disk(args.index_dir)
        result = retriever.search(args.query, top_k=args.top_k)
    except (LegalIndexError, CorpusLoadError, ValueError) as error:
        print(f"error: {error}")
        return 1
    print(f"query: {result.query}")
    for rank, chunk in enumerate(result.chunks, start=1):
        print(_format_hit(rank, chunk))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
