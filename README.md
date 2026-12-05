# Pukar

**Voice-first consumer grievance drafter**

*Pukar* (पुकार) is Hindi for a call-out or an appeal.

> **Pukar is an automated drafting aid, not legal advice. Please have the document reviewed by a qualified professional before relying on it.**

## Status

**Phase 0 (project skeleton) is in progress.** Nothing beyond the repository setup exists yet. This README will grow as each phase is built and verified.

## What Pukar is planned to do (v1 scope)

Pukar is being built to take a consumer complaint spoken or typed in Hindi or Hinglish and produce:

1. A structured, source-traceable case chronology.
2. An eligibility report from deterministic legal checks (limitation, pecuniary tier, consumer status, territorial jurisdiction, fee, and more).
3. A formal legal notice draft as a PDF, grounded only in the extracted facts and in verified provisions of the Consumer Protection Act, 2019.
4. A filing guide for the e-Jagriti portal.

Design principle: the language model extracts facts and phrases text; plain Python makes every decision involving dates, money or legal rules; a verifier blocks anything ungrounded.

**Deliberately out of scope for v1:** automated submission to e-Jagriti, predicting case outcomes, full complaint-petition generation, payments, multi-user accounts, storing audio by default, and Marathi (deferred, but the code is designed so a language can be added later).

## Setup (Windows, PowerShell)

These commands work once the package skeleton and dependency steps (0.7 and 0.9 of the build plan) are complete.

```powershell
git clone https://github.com/Pritish-23/Pukar-AI.git
cd Pukar-AI
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[core,dev]"
pytest
```

Python 3.11 or 3.12 is required. Python 3.14 is not supported for this project, because some dependencies (for example ChromaDB) have reported problems on it.

## Project layout

- `src/pukar/`: the Python package (`import pukar`)
- `config/legal/`: versioned legal constants, each with source URL, verification date and version
- `docs/`: decision log, legal-source register, benchmarks and model card (added phase by phase)
- `tests/`: unit, property-based and adversarial tests

## Licence

See [LICENSE](LICENSE).