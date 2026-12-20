"""Build and open the ChromaDB index of the verified Consumer Protection Act.

Each numbered sub-section of the Act becomes one searchable chunk, so a hit can
be cited precisely ("section 34(2)"). Chunks are embedded with a multilingual
model (BGE-M3 by default) and stored in a local ChromaDB folder.

The index is *closed and versioned*: it records which corpus (SHA-256 of the
source PDF and version) and which embedding model built it, and ``open_index``
refuses an index that does not match the corpus on disk. It also refuses to be
built from a corpus nobody has verified.

Heavy libraries (chromadb, sentence-transformers) are imported only when used,
so this module imports cleanly, and its logic can be unit-tested with a fake
embedder, on a machine that does not have them installed.
"""

import argparse
import importlib
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Protocol

from pukar.legal_rag.models import CorpusLoadError, LegalCorpus, load_corpus

EMBEDDING_MODEL: Final = "BAAI/bge-m3"
COLLECTION_NAME: Final = "cpa2019"
DEFAULT_INDEX_DIR: Final = Path("chroma_db/cpa2019")
DISTANCE_SPACE: Final = "cosine"
INDEX_FORMAT_VERSION: Final = 1
EMBED_CALL_SIZE: Final = 32
MODEL_BATCH_SIZE: Final = 16
MODEL_MAX_SEQ_LENGTH: Final = 4096
STORE_BATCH_SIZE: Final = 100
INSTALL_HINT: Final = (
    'Install the retrieval packages with: pip install -e ".[rag]" -c constraints.txt'
)


class LegalIndexError(Exception):
    """Base class for index problems."""


class IndexBuildError(LegalIndexError):
    """The index could not be built (unverified corpus, bad embeddings, ...)."""


class IndexStaleError(LegalIndexError):
    """The index is missing, or does not match the corpus or model in use."""


class Embedder(Protocol):
    """Turns texts into unit-length vectors. Real and fake embedders both fit."""

    @property
    def model_name(self) -> str:
        """Name recorded in the index so a different model is detected later."""
        ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, in the same order."""
        ...


class SentenceTransformerEmbedder:
    """BGE-M3 (or another sentence-transformers model) running locally on CPU.

    The model is loaded on first use. The first load downloads it from the
    Hugging Face Hub once and caches it; after that no network is needed.
    """

    def __init__(
        self,
        model_name: str = EMBEDDING_MODEL,
        *,
        device: str = "cpu",
        batch_size: int = MODEL_BATCH_SIZE,
        max_seq_length: int = MODEL_MAX_SEQ_LENGTH,
    ) -> None:
        self._model_name = model_name
        self._device = device
        self._batch_size = batch_size
        self._max_seq_length = max_seq_length
        self._model: Any = None

    @property
    def model_name(self) -> str:
        return self._model_name

    def _load(self) -> Any:
        if self._model is None:
            try:
                module = importlib.import_module("sentence_transformers")
            except ImportError as error:
                raise LegalIndexError(
                    f"sentence-transformers is not installed. {INSTALL_HINT}"
                ) from error
            model = module.SentenceTransformer(self._model_name, device=self._device)
            model.max_seq_length = self._max_seq_length
            self._model = model
        return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._load().encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        result: list[list[float]] = vectors.tolist()
        return result


@dataclass(frozen=True)
class Chunk:
    """One searchable piece of the Act: a sub-section (or a whole short section)."""

    chunk_id: str
    section_number: str
    subsection_label: str
    heading: str
    chapter: str
    page: int
    text: str
    embed_text: str
    superseded_money_note: str


@dataclass(frozen=True)
class IndexInfo:
    """What was built, for the owner to read and for the index metadata."""

    chunk_count: int
    dimension: int
    corpus_version: str
    corpus_sha256: str
    embedding_model: str
    index_dir: Path


def _chunk_id(section_number: str, subsection_label: str) -> str:
    return f"s{section_number}.{subsection_label}" if subsection_label else f"s{section_number}"


def build_chunks(corpus: LegalCorpus) -> list[Chunk]:
    """Split the corpus into one chunk per sub-section.

    The text that gets embedded starts with the section number and margin heading,
    so a short sub-section such as "(3) ..." still carries its context.
    """
    chunks: list[Chunk] = []
    for section in corpus.sections:
        for part in section.subsections:
            chunks.append(
                Chunk(
                    chunk_id=_chunk_id(section.number, part.label),
                    section_number=section.number,
                    subsection_label=part.label,
                    heading=section.heading,
                    chapter=section.chapter,
                    page=section.page,
                    text=part.text,
                    embed_text=f"Section {section.number}. {section.heading}\n{part.text}",
                    superseded_money_note=section.superseded_money_note or "",
                )
            )
    ids = [chunk.chunk_id for chunk in chunks]
    if len(set(ids)) != len(ids):
        raise IndexBuildError("duplicate chunk ids; the corpus has repeated sub-section labels")
    return chunks


def chunk_metadata(chunk: Chunk) -> dict[str, str | int]:
    """Metadata stored beside each vector (ChromaDB allows only plain values)."""
    return {
        "section": chunk.section_number,
        "subsection": chunk.subsection_label,
        "heading": chunk.heading,
        "chapter": chunk.chapter,
        "page": chunk.page,
        "superseded_money_note": chunk.superseded_money_note,
    }


def _open_client(index_dir: Path) -> Any:
    try:
        chromadb = importlib.import_module("chromadb")
        config = importlib.import_module("chromadb.config")
    except ImportError as error:
        raise LegalIndexError(f"chromadb is not installed. {INSTALL_HINT}") from error
    return chromadb.PersistentClient(
        path=str(index_dir), settings=config.Settings(anonymized_telemetry=False)
    )


def _collection_names(client: Any) -> set[str]:
    return {str(getattr(entry, "name", entry)) for entry in client.list_collections()}


def _embed_all(
    embedder: Embedder,
    texts: Sequence[str],
    progress: Callable[[int, int], None] | None,
) -> list[list[float]]:
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_CALL_SIZE):
        vectors.extend(embedder.embed(texts[start : start + EMBED_CALL_SIZE]))
        if progress is not None:
            progress(min(start + EMBED_CALL_SIZE, len(texts)), len(texts))
    return vectors


def _check_vectors(vectors: list[list[float]], expected_count: int) -> int:
    """Return the vector dimension, or raise if the embedder returned nonsense."""
    if len(vectors) != expected_count:
        raise IndexBuildError(
            f"embedder returned {len(vectors)} vectors for {expected_count} chunks"
        )
    dimension = len(vectors[0]) if vectors else 0
    if dimension == 0:
        raise IndexBuildError("embedder returned empty vectors")
    for vector in vectors:
        if len(vector) != dimension:
            raise IndexBuildError("embedder returned vectors of different lengths")
        if not all(math.isfinite(value) for value in vector):
            raise IndexBuildError("embedder returned a vector with NaN or infinite values")
    return dimension


def build_index(
    corpus: LegalCorpus,
    embedder: Embedder,
    index_dir: Path,
    *,
    progress: Callable[[int, int], None] | None = None,
) -> IndexInfo:
    """Embed every chunk and store it, replacing any earlier index in ``index_dir``."""
    meta = corpus.metadata
    if meta.verified_on is None:
        raise IndexBuildError("refusing to index a corpus that has not been verified")
    chunks = build_chunks(corpus)
    vectors = _embed_all(embedder, [chunk.embed_text for chunk in chunks], progress)
    dimension = _check_vectors(vectors, len(chunks))

    client = _open_client(index_dir)
    if COLLECTION_NAME in _collection_names(client):
        client.delete_collection(COLLECTION_NAME)
    collection = client.create_collection(
        name=COLLECTION_NAME,
        metadata={
            "index_format": INDEX_FORMAT_VERSION,
            "corpus_version": meta.version,
            "corpus_sha256": meta.source_sha256,
            "embedding_model": embedder.model_name,
            "chunk_count": len(chunks),
            "dimension": dimension,
        },
        configuration={"hnsw": {"space": DISTANCE_SPACE}},
        embedding_function=None,
    )
    for start in range(0, len(chunks), STORE_BATCH_SIZE):
        batch = chunks[start : start + STORE_BATCH_SIZE]
        collection.add(
            ids=[chunk.chunk_id for chunk in batch],
            embeddings=vectors[start : start + STORE_BATCH_SIZE],
            documents=[chunk.text for chunk in batch],
            metadatas=[chunk_metadata(chunk) for chunk in batch],
        )
    return IndexInfo(
        chunk_count=len(chunks),
        dimension=dimension,
        corpus_version=meta.version,
        corpus_sha256=meta.source_sha256,
        embedding_model=embedder.model_name,
        index_dir=index_dir,
    )


def open_index(index_dir: Path, corpus: LegalCorpus, embedding_model: str) -> Any:
    """Open the stored index, checking it matches this corpus and embedding model.

    Raises:
        IndexStaleError: the index is missing, or was built from a different
            corpus or model, so searching it could cite the wrong text.
    """
    rebuild_hint = "Rebuild it with: python -m pukar.legal_rag.index"
    if not index_dir.exists():
        raise IndexStaleError(f"no index found at {index_dir}. {rebuild_hint}")
    client = _open_client(index_dir)
    if COLLECTION_NAME not in _collection_names(client):
        raise IndexStaleError(
            f"index at {index_dir} has no '{COLLECTION_NAME}' data. {rebuild_hint}"
        )
    collection = client.get_collection(COLLECTION_NAME, embedding_function=None)
    stored = collection.metadata or {}
    meta = corpus.metadata
    expected: dict[str, str | int] = {
        "index_format": INDEX_FORMAT_VERSION,
        "corpus_version": meta.version,
        "corpus_sha256": meta.source_sha256,
        "embedding_model": embedding_model,
        "chunk_count": len(build_chunks(corpus)),
    }
    for key, wanted in expected.items():
        if stored.get(key) != wanted:
            raise IndexStaleError(
                f"index is out of date: {key} is {stored.get(key)!r}, expected {wanted!r}. "
                f"{rebuild_hint}"
            )
    if collection.count() != expected["chunk_count"]:
        raise IndexStaleError(
            f"index holds {collection.count()} chunks, expected {expected['chunk_count']}. "
            f"{rebuild_hint}"
        )
    return collection


def _print_progress(done: int, total: int) -> None:
    print(f"  embedded {done}/{total} chunks", flush=True)


def main(argv: list[str] | None = None) -> int:
    """Command line entry: build the index from the verified corpus."""
    parser = argparse.ArgumentParser(description="Build the ChromaDB index of the Act.")
    parser.add_argument(
        "--corpus", type=Path, default=None, help="Corpus JSON (default: config/legal)."
    )
    parser.add_argument("--index-dir", type=Path, default=DEFAULT_INDEX_DIR)
    parser.add_argument(
        "--model", default=EMBEDDING_MODEL, help="sentence-transformers model name."
    )
    args = parser.parse_args(argv)

    try:
        corpus = load_corpus(args.corpus)
    except CorpusLoadError as error:
        print(f"error: {error}")
        return 1
    embedder = SentenceTransformerEmbedder(args.model)
    print(
        f"Indexing {len(build_chunks(corpus))} chunks with {args.model} (first run downloads it)."
    )
    started = time.perf_counter()
    try:
        info = build_index(corpus, embedder, args.index_dir, progress=_print_progress)
    except LegalIndexError as error:
        print(f"error: {error}")
        return 1
    elapsed = time.perf_counter() - started
    print(f"chunks indexed  : {info.chunk_count}")
    print(f"vector length   : {info.dimension}")
    print(f"embedding model : {info.embedding_model}")
    print(f"corpus          : v{info.corpus_version} (sha256 {info.corpus_sha256[:12]}...)")
    print(f"index folder    : {info.index_dir}")
    print(f"took            : {elapsed:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
