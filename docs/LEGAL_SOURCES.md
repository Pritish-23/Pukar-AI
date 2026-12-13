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
- **Provisional:** encoded, but checked only against secondary or partial
  sources. Must be re-checked against the official text.
- **Verified:** checked against the cited official source on the date shown.
- **Superseded:** replaced by a newer entry (kept for history).

## Register

| Topic | What is encoded or claimed | Source (URL) | Checked on | Config file and version | Status |
|---|---|---|---|---|---|
| Pecuniary jurisdiction thresholds | District up to Rs. 50 lakh; State above that up to Rs. 2 crore; National above Rs. 2 crore; tier decided by consideration paid (2021 Rules). Checked via a saved copy of the PIB release; re-check for later amendments | https://www.pib.gov.in/PressReleasePage.aspx?PRID=1786342 | 2026-11-28 | `config/legal/jurisdiction.yaml` 1.0.0 | Verified |
| Complaint fee slabs | 11 slabs by consideration paid, G.S.R. 606(E) of 17 August 2023; re-check for later amendments | https://egazette.gov.in/WriteReadData/2023/248158.pdf | 2026-11-28 | `config/legal/fees.yaml` 1.0.0 | Verified |
| Limitation period | Section 69: two years from the cause of action; late complaints may be admitted if sufficient cause is shown. Wording taken from an NCDRC order copy on a news site and secondary explainers | https://livelaw.in/pdf_upload/ansal-housing-ltd-548838.pdf | 2026-11-28 | `config/legal/limitation.yaml` 1.0.0 | Provisional |
| Consumer definition | Section 2(7) and its livelihood explanation. Official PDF located but not read end to end; treatment of services in the explanation not confirmed | https://www.indiacode.nic.in/bitstream/123456789/18964/1/cpa.pdf | 2026-11-28 | `config/legal/consumer_status.yaml` 1.0.0 | Provisional |
| Territorial jurisdiction criteria | Section 34(2)(a) to (d), District Commission only; close paraphrase checked against secondary copies | https://www.indiacode.nic.in/bitstream/123456789/18964/1/cpa.pdf | 2026-11-28 | `config/legal/territorial.yaml` 1.0.0 | Provisional |
| National Consumer Helpline details | 1915 and 1800-11-4000 (8 AM to 8 PM); WhatsApp and SMS 8800001915 | https://consumerhelpline.gov.in/public/about | 2026-12-13 | `config/templates/actions.yaml` 1.0.0 | Verified |
| Legal notice not mandatory | A notice is customary but not a precondition to filing. Stated in the action text, so it needs checking before release | to be filled | to be filled | `config/templates/actions.yaml`, filing guide (Step 7.8) | Pending |
| Consumer Protection Act, 2019 section text | Full Act text parsed into sections for the closed citation index | to be filled | to be filled | `config/legal/cpa2019_sections.json` (Step 2.2) | Pending |
| e-Jagriti filing flow | e-Jagriti replaced e-Daakhil in 2025; filing steps must be re-checked on the official portal and PIB pages | to be filled | to be filled | `config/templates/filing_guide.j2` (Step 7.8) | Pending |
| Notice response deadline (for example 15 days) | A config value, not model output | not a legal fact; set by the project | n/a | to be set in config (Step 7.5) | Pending |

## Change history

| Date | Change |
|---|---|
| 2026-11-25 | Register created in Phase 0. No legal constants verified or encoded yet. |
| 2026-12-13 | Added rows for the encoded legal configs from their recorded verification notes. Added the Provisional status and the National Consumer Helpline details. |