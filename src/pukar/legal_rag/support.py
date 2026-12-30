"""Heuristic check that the sentence around a citation is about the cited provision.

``citations.py`` can prove a provision *exists*, but not that it was cited for the
right reason: a real section cited for the wrong proposition passes every number
check. This module adds a weak, honest second signal. It asks a ranker (dense
BGE-M3 retrieval or classic BM25 keyword search) which sections of the Act best
match the claim, with the citation text removed, and reports whether the cited
section is among the top few.

Limits, stated plainly:

* It flags *suspicious* citations for human review. It never proves a claim is
  legally correct, and a "supported" verdict is not legal approval.
* It can miss a wrong citation when the cited section is topically close to the
  true one (for example Sections 38 and 39, both about the procedure).
* It can wrongly flag a right citation when the claim is short, vague, or
  phrased very differently from the Act's wording.
* The keyword ranker understands English only. On a claim with too few English
  words it abstains (reports "supported" with an abstention note) rather than
  guess; the dense ranker handles Hindi and Hinglish.

Nothing here touches the network; the dense ranker uses a retriever you pass in.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from pukar.legal_rag.citations import Citation, SupportVerdict, extract_citations
from pukar.legal_rag.index import build_chunks
from pukar.legal_rag.models import LegalCorpus
from pukar.legal_rag.retrieve import RetrievalResult

DEFAULT_TOP_SECTIONS: Final = 5
FETCH_CHUNKS: Final = 20
MIN_QUERY_TERMS: Final = 3
MIN_CONTEXT_WORDS: Final = 4
BM25_K1: Final = 1.5
BM25_B: Final = 0.75
_PLACEHOLDER: Final = "CITATIONHERE"
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?।])\s+")
_WORD = re.compile(r"[a-z]{3,}")
_STOPWORDS: Final = frozenset(
    """
    the and for are was were this that with from have has had not but any all may shall such
    his her their its who whom which what when where there here been being than then them they
    will would could should can under upon into onto over about also each other either neither
    one two three section sections act acts sub clause please kindly notice complaint
    """.split()  # noqa: SIM905 - a readable word list beats a 70-item literal
)


@dataclass(frozen=True)
class RankedChunk:
    """One chunk a ranker returned, best first."""

    chunk_id: str
    section_number: str
    score: float


class Ranker(Protocol):
    """Ranks chunks of the Act against a piece of text."""

    @property
    def name(self) -> str:
        """Short method name shown in verdicts, e.g. 'bm25' or 'dense'."""
        ...

    def rank(self, query: str, top_k: int) -> list[RankedChunk]:
        """Best-first chunks for ``query``; an empty list means 'cannot judge'."""
        ...


class Searcher(Protocol):
    """Anything shaped like ``LegalRetriever.search``."""

    def search(self, query: str, *, top_k: int) -> RetrievalResult:
        """Return the closest provisions to ``query``."""
        ...


class DenseRanker:
    """Ranks with the BGE-M3 retriever; understands English, Hindi and Hinglish."""

    name = "dense"

    def __init__(self, searcher: Searcher) -> None:
        self._searcher = searcher

    def rank(self, query: str, top_k: int) -> list[RankedChunk]:
        found = self._searcher.search(query, top_k=min(top_k, FETCH_CHUNKS))
        return [RankedChunk(c.chunk_id, c.section_number, c.score) for c in found.chunks]


def _stem(word: str) -> str:
    """Strip one common ending: 'replacing', 'replaced' and 'replaces' become 'replac'.

    'replace' itself keeps its final 'e', so it does not match those three forms.
    """
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def tokenise(text: str) -> list[str]:
    """Lower-case English content words, stemmed, without stopwords."""
    return [_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOPWORDS]


class Bm25Ranker:
    """Classic keyword ranking (BM25) over the chunks of the verified corpus."""

    name = "bm25"

    def __init__(self, corpus: LegalCorpus) -> None:
        chunks = build_chunks(corpus)
        self._ids = [chunk.chunk_id for chunk in chunks]
        self._sections = [chunk.section_number for chunk in chunks]
        self._terms = [Counter(tokenise(chunk.text)) for chunk in chunks]
        self._lengths = [sum(terms.values()) for terms in self._terms]
        self._average_length = sum(self._lengths) / len(self._lengths)
        document_frequency: Counter[str] = Counter()
        for terms in self._terms:
            document_frequency.update(terms.keys())
        total = len(chunks)
        self._idf = {
            term: math.log(1 + (total - count + 0.5) / (count + 0.5))
            for term, count in document_frequency.items()
        }

    def rank(self, query: str, top_k: int) -> list[RankedChunk]:
        query_terms = [term for term in tokenise(query) if term in self._idf]
        if len(set(query_terms)) < MIN_QUERY_TERMS:
            return []
        scored: list[tuple[float, int]] = []
        for index, terms in enumerate(self._terms):
            score = 0.0
            for term in set(query_terms):
                frequency = terms.get(term, 0)
                if frequency:
                    norm = 1 - BM25_B + BM25_B * self._lengths[index] / self._average_length
                    score += (
                        self._idf[term] * frequency * (BM25_K1 + 1) / (frequency + BM25_K1 * norm)
                    )
            if score > 0:
                scored.append((score, index))
        scored.sort(key=lambda pair: -pair[0])
        return [
            RankedChunk(self._ids[index], self._sections[index], round(score, 4))
            for score, index in scored[: min(top_k, FETCH_CHUNKS)]
        ]


def focus_claim(claim: str, context_sentences: int = 0) -> str:
    """The sentence around a citation, with the citation itself removed.

    The citation's own words ("Section 39(1)(b) of the Consumer Protection Act,
    2019") must not influence the match, so they are cut out. ``context_sentences``
    earlier sentences are added for context; independently, one earlier sentence is
    added when the cited sentence is very short once the citation is removed.
    """
    marked = claim
    for found in extract_citations(claim):
        marked = marked.replace(found.raw, _PLACEHOLDER)
    sentences = _SENTENCE_SPLIT.split(marked)
    position = next((i for i, s in enumerate(sentences) if _PLACEHOLDER in s), 0)
    first = max(0, position - context_sentences)
    chosen = " ".join(sentences[first : position + 1])
    if len(chosen.replace(_PLACEHOLDER, " ").split()) < MIN_CONTEXT_WORDS and first > 0:
        chosen = sentences[first - 1] + " " + chosen
    return " ".join(chosen.replace(_PLACEHOLDER, " ").split())


class TopKSupportChecker:
    """Supported if the cited section is among the ranker's top ``top_sections`` sections."""

    def __init__(
        self,
        ranker: Ranker,
        *,
        top_sections: int = DEFAULT_TOP_SECTIONS,
        context_sentences: int = 0,
    ) -> None:
        if top_sections < 1:
            raise ValueError("top_sections must be at least 1")
        if context_sentences < 0:
            raise ValueError("context_sentences must not be negative")
        self._ranker = ranker
        self._top_sections = top_sections
        self._context_sentences = context_sentences

    def check(self, claim: str, citation: Citation) -> SupportVerdict:
        """Judge whether ``claim`` plausibly concerns the cited section."""
        focused = focus_claim(claim, self._context_sentences)
        if not focused:
            return SupportVerdict(True, 0.0, f"{self._ranker.name}: abstained (no claim text)")
        hits = self._ranker.rank(focused, FETCH_CHUNKS)
        if not hits:
            return SupportVerdict(True, 0.0, f"{self._ranker.name}: abstained (cannot judge)")
        top_sections = _first_sections(hits, self._top_sections)
        cited_scores = [hit.score for hit in hits if hit.section_number == citation.section]
        supported = citation.section in top_sections
        best = max(cited_scores, default=0.0)
        return SupportVerdict(supported, best, f"{self._ranker.name} top-{self._top_sections}")


def _first_sections(hits: Sequence[RankedChunk], count: int) -> list[str]:
    seen: list[str] = []
    for hit in hits:
        if hit.section_number not in seen:
            seen.append(hit.section_number)
        if len(seen) == count:
            break
    return seen
