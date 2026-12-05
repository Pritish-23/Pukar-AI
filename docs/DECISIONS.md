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

## D-005 Packaging: