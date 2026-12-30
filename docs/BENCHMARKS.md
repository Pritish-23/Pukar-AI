# Pukar benchmarks

Only measured results belong in this file. Each table says what was run and what it does not prove.

## Citation verifier (Phase 2)

- Measured: 2026-12-30, at commit `0d9d6e5`
- Command: `python eval/run_citation_eval.py`
- Data: `eval/citation_drafts.json`, 100 drafts with one citation each (50 valid, 50 bad)
- Corpus: Consumer Protection Act, 2019 (`config/legal/cpa2019_sections.json`)
- Dense model: `BAAI/bge-m3`; support cut-off: cited section within the top 5 sections

A draft is rejected if its citation is invalid or unsupported. A draft with no extracted citation counts as accepted (none occurred).

### Headline results

| Setup | Bad drafts rejected | 95% range | Valid drafts rejected | 95% range |
|---|---|---|---|---|
| Structural checks only | 36/50 (72%) | 58-82% | 0/50 (0%) | 0-7% |
| Structural + BM25 | 44/50 (88%) | 76-94% | 3/50 (6%) | 2-16% |
| Structural + dense | 50/50 (100%) | 93-100% | 5/50 (10%) | 4-21% |

The ranges are 95% Wilson intervals.

### Rejected, by category

| Category | Structural | + BM25 | + dense |
|---|---|---|---|
| Unknown section (13) | 13 | 13 | 13 |
| Wrong sub-section or clause (13) | 13 | 13 | 13 |
| Real section, wrong claim (12) | 0 | 7 | 12 |
| Other statute (12) | 10 | 11 | 12 |

A rejection is not always for the intended fault. Rejected for the intended fault: structural 35, BM25 42, dense 47, out of 50.

### Valid drafts wrongly rejected, by language

| Style | Structural | + BM25 | + dense |
|---|---|---|---|
| English (20) | 0 | 1 | 1 |
| Hinglish (18) | 0 | 2 | 4 |
| Hindi (12) | 0 | 0 | 0 |

### Change made after the first run

The adversarial tests showed that "Section 69A" was read as Section 69 and accepted. The parser now keeps the letter suffix.

| Setup | Bad drafts rejected, before | After |
|---|---|---|
| Structural | 35/50 | 36/50 |
| + BM25 | 43/50 | 44/50 |
| + dense | 50/50 | 50/50 |

False rejects did not change. The bug was found using these drafts, so the "after" figures are not a blind measurement.

### Decision

Use the dense ranker for the support check. It was the only setup that rejected every bad draft. Its cost is more false rejects, which lead to a regeneration or human review rather than a bad citation in a notice.

### Limits

- The drafts were written by the same agent that wrote the verifier, and no lawyer or law student has reviewed them. Real model output is likely to be harder.
- 50 drafts per side is a small sample.
- The support check is a topical heuristic. It does not prove that a citation is legally correct, and can miss a wrong section on a closely related subject.
- Two other-statute drafts (`o03`, `o10`) pass the structural checks. The dense ranker rejected them for topic mismatch, not because it recognised the other statute.
- Dense false rejects are concentrated in Hinglish (4 of 18). Three of the five are Hinglish citations of Section 39(1) remedies.
- BM25 abstained on 22 drafts and let those claims through.
- The evaluation does not use a retrieved set. That rule is covered by tests, not by these rates.
- The dense results are not checked in CI, which runs only the structural and BM25 tests.
- Latency and memory use were not measured.