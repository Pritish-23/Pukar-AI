# Legal sources register

Every legal constant used by Pukar lives in a versioned file under `config/legal/`
and is listed here. This file is the audit trail: where each fact came from, when
it was verified, and which config file and version encode it.

> Pukar is an automated drafting aid, not legal advice. Please have the document
> reviewed by a qualified professional before relying on it.

## Rules for this register

1. **Official sources only:** India Code, the Gazette of India, official government
   portals (for example e-Jagriti and the National Consumer Helpline) and PIB
   releases. News articles, blogs and law-firm summaries are not sources. Older
   articles often quote outdated figures.
2. A value enters `config/legal/` only with a `source_url`, a `verified_on` date
   and a `version`. The config loader (Step 1.5) fails loudly if any is missing.
3. Each config change adds or updates a row here in the same commit.
4. A fact that cannot be verified is not encoded. The code reports that it is
   missing instead of guessing.

## Status values

- **Pending:** not yet checked against an official source. Nothing is encoded.
- **Verified:** checked against the cited official source on the date shown.
- **Superseded:** replaced by a newer entry (kept for history).

## Register

The "Plan says" column repeats what the build plan states. It is a pointer to
check, **not a verified fact**.

| Topic | Plan says (unverified) | Official source (URL) | Verified on | Config file and version | Status |
|---|---|---|---|---|---|
| Pecuniary jurisdiction thresholds | District up to Rs. 50 lakh; State above that up to Rs. 2 crore; National above Rs. 2 crore; tier decided by consideration paid | to be filled | to be filled | `config/legal/jurisdiction.yaml` (Step 1.3) | Pending |
| Limitation period | Two years from the date the cause of action arose; late complaints may be admitted if sufficient cause for delay is shown | to be filled | to be filled | encoded in rule code with config constant (Step 1.7) | Pending |
| Complaint fee slabs | Slabs by consideration paid, from the 2020 Consumer Disputes Redressal Commissions rules; must be fetched from the official table, not typed from memory | to be filled | to be filled | `config/legal/fees.yaml` (Step 1.4) | Pending |
| Territorial jurisdiction criteria | Where the opposite party resides, carries on business or has a branch; where the cause of action arose in whole or part; where the complainant resides or personally works for gain | to be filled | to be filled | rule code with config references (Step 1.10) | Pending |
| Consumer definition (resale and commercial purpose) | Goods bought for resale or commercial purpose are generally outside "consumer"; nuance for self-employed livelihood use | to be filled | to be filled | rule code (Step 1.9) | Pending |
| Legal notice not mandatory | A notice is customary but not a precondition to filing | to be filled | to be filled | filing guide template (Step 7.8) | Pending |
| Consumer Protection Act, 2019 section text | Full Act text parsed into sections for the closed citation index | to be filled | to be filled | `config/legal/cpa2019_sections.json` (Step 2.2) | Pending |
| e-Jagriti filing flow | e-Jagriti replaced e-Daakhil in 2025; filing steps must be re-checked on the official portal and PIB pages | to be filled | to be filled | `config/templates/filing_guide.j2` (Step 7.8) | Pending |
| National Consumer Helpline details | Number and channels must be verified on the official site before use | to be filled | to be filled | `config/templates/actions.yaml` (Step 1.14) | Pending |
| Notice response deadline (for example 15 days) | A config value, not model output | not a legal fact; set by the project | n/a | to be set in config (Step 7.5) | Pending |

## Change history

| Date | Change |
|---|---|
| 2026-11-25 | Register created in Phase 0. No legal constants verified or encoded yet. |