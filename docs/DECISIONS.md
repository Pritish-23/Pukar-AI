# Decision log

Running log of engineering decisions for Pukar. Entries are numbered and never
silently rewritten: if a decision changes, a new entry supersedes the old one.

Format: **Status** (Accepted / Open / Superseded) - **Context** - **Decision** - **Consequences**.

---

## D-001 Development environment
- **Status:** Accepted (2026-11-25)
- **Context:** Step 0.1 environment check: Windows 11 Pro (build 22623), VS Code 1.147, Git 2.54, NVIDIA GTX 1060 6GB (driver 581.42), no CUDA toolkit installed.
- **Decision:** Windows-native development in VS Code with PowerShell commands. WSL2 is used only if a later step proves it necessary.
- **Consequences:** All commands in the build are PowerShell syntax; differences for Kaggle or Linux CI are noted where relevant.

## D-002 Python version: 3.12 (3.14 not used)
- **Status:** Accepted (2026-11-25)
- **Context:** The machine had only Python 3.14.7. The plan targets 3.11 and says to choose the newest version supported by pipecat-ai, langgraph and unsloth. User reports on the ChromaDB GitHub issue tracker describe install/import failures on Python 3.14 (user reports, not an official support statement). Pipecat's README (read on a mirror fork's PyPI page) recommends 3.12. Sources conflict on Unsloth. LangGraph support was not confirmed.
- **Decision:** Install Python 3.12.10 alongside 3.14 and build the project venv on it. `requires-python = ">=3.11,<3.13"`.
- **Consequences:** 3.14 stays installed but is not used for Pukar. Support for pipecat-ai, langgraph and unsloth will be re-checked against official pages when each is installed (Phases 2, 6 and 8).

## D-003 Repository and package names
- **Status:** Accepted (2026-11-25)
- **Context:** The owner had already created the GitHub repo as `Pritish-23/Pukar-AI` and cloned it to `D:\Projects\Pukar-AI`. The build plan writes the slug as `pukar-ai`. GitHub URLs are case-insensitive. PyPI names `pukar` and `pukar-ai` were both free when checked.
- **Decision:** Keep the owner's repo name `Pukar-AI`. The Python package and import name remain lowercase `pukar`.
- **Consequences:** No rename. Docs link to `github.com/Pritish-23/Pukar-AI`.

## D-004 Local GPU and the Phase 6 plan (unverified concern)
- **Status:** Open (to be resolved in Phase 6)
- **Context:** The local GPU is a GTX 1060 6GB, an older (Pascal) architecture. The build plan assumed a generic 6 GB card and a local Qwen3-1.7B QLoRA debug run. Whether Unsloth and bitsandbytes 4-bit training work reliably on Pascal has NOT been verified.
- **Decision:** Phases 0 to 5 are CPU-only and unaffected. Before Phase 6, check Unsloth's current docs for supported GPUs. If Pascal is unsupported, move the 1.7B debug run to Kaggle as well.
- **Consequences:** Local use may be limited to GGUF inference. About 887 MiB of VRAM was already in use by other apps at check time.

## D-005 Packaging: optional dependency groups
- **Status:** Accepted (entry text written 2026-12-31 from `pyproject.toml`; it was missing)
- **Context:** A failed voice, RAG or training install must not block the rules engine.
- **Decision:** `src` layout, no base dependencies, and one optional group per concern (`core`, `dev`, `ingest`, `rag`, `graph`, `serve`, `pdf`, `eval`). Installed versions are pinned in `constraints.txt`. Training dependencies are to live in `training/requirements-train.txt`.
- **Consequences:** Install with `pip install -e ".[core,dev]" -c constraints.txt`, adding groups as needed. CI installs `core`, `dev` and `ingest`, not `rag`.

## D-006 Limitation date conventions
- **Status:** Accepted (2026-12-05)
- **Context:** Deadline arithmetic needs a fixed rule for equal dates and leap days.
- **Decision:** A deadline equal to the reference date is within time. A 29 February start rolls back to 28 February when the target year is not a leap year. The reference date is always passed in.
- **Consequences:** These are project conventions, covered by tests. They are not statements of how a Commission would decide.

## D-007 Legal corpus source
- **Status:** Accepted (2026-12-19)
- **Context:** The build plan names India Code as the source. The corpus was built from the Gazette of India copy published by the Department of Consumer Affairs. The reason for this choice was not recorded.
- **Decision:** Use the Gazette copy (original enacted text), with its URL and SHA-256 stored in the corpus metadata.
- **Consequences:** Later amendments and any corrigendum are not applied. Check India Code before v1.0.

## D-008 Retrieval index
- **Status:** Accepted (2026-12-20)
- **Context:** Retrieval has to handle English, Hindi and Hinglish queries over English Act text.
- **Decision:** One chunk per sub-section, prefixed with section number and heading; `BAAI/bge-m3` embeddings; ChromaDB with cosine distance.
- **Consequences:** The index is built locally and is not committed. Dense results are not reproduced in CI.

## D-009 Citation verifier is closed-world
- **Status:** Accepted (2026-12-24, extended 2026-12-30)
- **Context:** A draft must not cite a provision that cannot be checked.
- **Decision:** Only the Consumer Protection Act, 2019 corpus is accepted. A citation naming no statute is assumed to be this Act, with a warning. Letter suffixes are kept, so "69A" is unknown rather than read as 69.
- **Consequences:** Valid citations of other statutes are rejected. Citations the parser fails to extract are not checked, so legal text must stay in templates.

## D-010 Dense ranker for the support check
- **Status:** Accepted (2026-12-30)
- **Context:** On 100 drafts, dense rejected 50/50 bad and 5/50 valid; BM25 rejected 44/50 and 3/50. See `docs/BENCHMARKS.md`.
- **Decision:** Use dense with the top-5 cut-off when the pipeline is wired (Phase 7). Do not tune the ranker or cut-off on these drafts.
- **Consequences:** More false rejects, mostly Hinglish, which lead to regeneration or human review. Two other-statute drafts still pass the structural checks.

## D-011 Adversarial test filename
- **Status:** Accepted (2026-12-30)
- **Context:** The plan names `tests/adversarial/test_citations.py`, which shares a filename with `tests/legal_rag/test_citations.py` and would clash under the current pytest setup.
- **Decision:** Name it `test_citation_drafts.py`.
- **Consequences:** Test filenames must stay unique across folders.

## D-012 Numbers and money: ask rather than guess
- **Status:** Accepted (2027-01-02)
- **Context:** A wrong amount can change the pecuniary tier and would appear in a legal notice. Some spoken forms are ambiguous.
- **Decision:** `parse_number` and `parse_amount` take one phrase, not a sentence, and return `None` when it is unclear. This includes "do chaar hazaar", "do lakh pachas" (often meant as 2,50,000), "sath" or "sat" (7 or 60), ranges and rough amounts. Money is `Decimal`, never float.
- **Consequences:** More follow-up questions. The word lists are hand-written and have not yet been measured on real speech.

## D-013 Only exact dates are accepted
- **Status:** Accepted (2027-01-02)
- **Context:** Dates drive the limitation and warranty checks, and spoken relative dates are often rounded or incomplete.
- **Decision:** Accept full dates (numeric dates are read day first, two-digit years as 20xx), "aaj", "yesterday" and counts in days against the passed-in reference date. Weeks, months, years, dates without a year, bare "kal", impossible dates and future dates are `UNCERTAIN` with no value.
- **Consequences:** The dialogue manager must ask for the date in these cases. "25 din se" is read as starting 25 days before the reference date.