"""Typed, read-only view of the verified Act corpus.

The corpus file ``config/legal/cpa2019_sections.json`` is produced by
``pukar.legal_rag.corpus`` and spot-checked by the owner. This module loads it
into immutable models so the index, retrieval and citation verifier all work
from one validated copy of the Act. It is the closed world: a section, sub-section
or clause that is not here does not exist as far as Pukar is concerned.

Nothing here touches the network, a model or the clock.
"""

import json
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from pukar.config_loader import LEGAL_SUBDIR, default_config_dir

CORPUS_FILENAME: Final = "cpa2019_sections.json"
SEMVER_PATTERN: Final = r"^\d+\.\d+\.\d+$"
SHA256_PATTERN: Final = r"^[0-9a-f]{64}$"


class CorpusLoadError(Exception):
    """The corpus file is missing, malformed, inconsistent or not verified."""


class CorpusModel(BaseModel):
    """Base for corpus models: unknown keys rejected, instances immutable."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class CorpusMetadata(CorpusModel):
    """Where the corpus came from and how far it has been checked."""

    act: str = Field(min_length=1)
    version: str = Field(pattern=SEMVER_PATTERN)
    source_url: str = Field(pattern=r"^https://")
    source_sha256: str = Field(pattern=SHA256_PATTERN)
    source_description: str = Field(min_length=1)
    retrieved_on: date
    verified_on: date | None
    verification_notes: str = Field(min_length=1)
    section_count: int = Field(ge=1)


class Subsection(CorpusModel):
    """One numbered part of a section, e.g. "(2)" of Section 34.

    ``label`` is empty for text before the first "(1)" (or for sections with no
    numbered parts). In Section 2 the numbered parts are definitions (clauses).
    """

    label: str
    text: str = Field(min_length=1)
    clause_labels: tuple[str, ...]


class Section(CorpusModel):
    """One section of the Act with its margin heading and chapter."""

    number: str = Field(pattern=r"^\d+$")
    heading: str = Field(min_length=1)
    chapter: str = Field(min_length=1)
    chapter_title: str = Field(min_length=1)
    page: int = Field(ge=1)
    text: str = Field(min_length=1)
    subsections: tuple[Subsection, ...] = Field(min_length=1)
    superseded_money_note: str | None

    def subsection(self, label: str) -> Subsection | None:
        """Return the sub-section with this label, or None if it does not exist."""
        for part in self.subsections:
            if part.label == label:
                return part
        return None


class LegalCorpus(CorpusModel):
    """The whole verified corpus: metadata plus every section in order."""

    metadata: CorpusMetadata
    sections: tuple[Section, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _sections_are_complete_and_in_order(self) -> Self:
        numbers = [section.number for section in self.sections]
        expected = [str(n) for n in range(1, len(self.sections) + 1)]
        if numbers != expected:
            raise ValueError("sections must be numbered 1, 2, 3 ... in order with none missing")
        if len(self.sections) != self.metadata.section_count:
            raise ValueError(
                f"metadata says {self.metadata.section_count} sections "
                f"but the file has {len(self.sections)}"
            )
        return self

    @cached_property
    def _by_number(self) -> dict[str, Section]:
        return {section.number: section for section in self.sections}

    def section(self, number: str) -> Section | None:
        """Return the section with this number, or None if the Act has no such section."""
        return self._by_number.get(number)


def default_corpus_path() -> Path:
    """Return ``config/legal/cpa2019_sections.json`` (env override, else the repo root)."""
    return default_config_dir() / LEGAL_SUBDIR / CORPUS_FILENAME


def load_corpus(path: Path | None = None, *, require_verified: bool = True) -> LegalCorpus:
    """Load and validate the corpus; fail loudly on anything unexpected.

    Args:
        path: The corpus JSON file; defaults to the repo's ``config/legal`` copy.
        require_verified: When True (the default) an unverified corpus is
            refused, because Pukar may only cite text a person has checked.
    """
    source = path if path is not None else default_corpus_path()
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except OSError as error:
        raise CorpusLoadError(f"cannot read corpus {source}: {error}") from error
    except json.JSONDecodeError as error:
        raise CorpusLoadError(f"corpus {source} is not valid JSON: {error}") from error
    try:
        corpus = LegalCorpus.model_validate(raw)
    except ValidationError as error:
        raise CorpusLoadError(f"invalid corpus {source}:\n{error}") from error
    if require_verified and corpus.metadata.verified_on is None:
        raise CorpusLoadError(
            f"corpus {source} has not been verified (verified_on is null); "
            "spot-check it against the official PDF first."
        )
    return corpus
