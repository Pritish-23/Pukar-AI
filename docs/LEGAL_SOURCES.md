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
| Pecuniary jurisdiction thresholds | District up to Rs. 50 lakh; State above that up to Rs. 2 crore; National above Rs. 2 crore; tier decided by consideration paid (2021 Rules). Checked via a saved copy of the PIB release; re-check for later amendments. The statutory basis is confirmed in the Act text (see the CPA 2019 row): the provisos to ss. 34(1), 47(1)(a)(i) and 58(1)(a)(i) allow the Central Government to prescribe other values | https://www.pib.gov.in/PressReleasePage.aspx?PRID=1786342 | 2026-11-28 | `config/legal/jurisdiction.yaml` 1.0.0 | Verified |
| Complaint fee slabs | 11 slabs by consideration paid, G.S.R. 606(E) of 17 August 2023; re-check for later amendments. The Act itself leaves the fee to the rules (s. 35(2)) | https://egazette.gov.in/WriteReadData/2023/248158.pdf | 2026-11-28 | `config/legal/fees.yaml` 1.0.0 | Verified |
| Limitation period | Section 69: two years from the cause of action; late complaints may be admitted if sufficient cause is shown and reasons are recorded. Checked against the official Gazette text (page 28 of the PDF); the owner spot-checked Section 69 in the corpus. The encoded wording is a close paraphrase | https://consumeraffairs.gov.in/public/upload/files/CP%20Act%202019_1732700731.pdf | 2026-12-16 | `config/legal/limitation.yaml` 1.0.1 | Verified |
| Consumer definition | Section 2(7) and its explanation. Checked against the official Gazette text (page 3 of the PDF); the owner spot-checked clause 7 of Section 2. For goods the definition excludes resale or any commercial purpose; for services it excludes any commercial purpose. Explanation (a) on self-employment livelihood is worded for goods and does not mention services, which version 1.1.0 records as a pointer | https://consumeraffairs.gov.in/public/upload/files/CP%20Act%202019_1732700731.pdf | 2026-12-16 | `config/legal/consumer_status.yaml` 1.1.0 | Verified |
| Territorial jurisdiction criteria | Section 34(2)(a) to (d), District Commission only. Checked against the official Gazette text (page 17 of the PDF); the owner spot-checked Section 34. The encoded criteria match, including the District Commission's permission condition in (b). State Commission territory is in s. 47(4) (not encoded). Section 58(2) is about Benches and is not a territorial rule | https://consumeraffairs.gov.in/public/upload/files/CP%20Act%202019_1732700731.pdf | 2026-12-16 | `config/legal/territorial.yaml` 1.0.1 | Verified |
| National Consumer Helpline details | 1915 and 1800-11-4000 (8 AM to 8 PM); WhatsApp and SMS 8800001915 | https://consumerhelpline.gov.in/public/about | 2026-12-13 | `config/templates/actions.yaml` 1.0.0 | Verified |
| Legal notice not mandatory | A notice is customary but not a precondition to filing. Section 35 as enacted lists no notice requirement (read on 2026-12-16), but the rules were not checked. Stated in the action text, so it needs checking before release | https://consumeraffairs.gov.in/public/upload/files/CP%20Act%202019_1732700731.pdf | 2026-12-16 | `config/templates/actions.yaml`, filing guide (Step 7.8) | Pending |
| Consumer Protection Act, 2019 section text | All 107 sections parsed from the Gazette of India (Extraordinary) copy of 9 August 2019, original enacted text. The owner compared 16 sections line by line against the PDF (ss. 1, 2(7), 28, 34, 35, 36, 41, 47, 58, 65, 69, 72, 85, 94, 100, 107). The other 91 passed only the parser's structure checks (107 sections in order, every heading matched to its section, no page furniture in the text). Source file SHA-256 0ae7f82ab5b77d50087cd4cd2dd2dbc12755c0bdb31371fdefd042b020d50756 | https://consumeraffairs.gov.in/public/upload/files/CP%20Act%202019_1732700731.pdf | 2026-12-16 | `config/legal/cpa2019_sections.json` 1.0.0 | Verified (16 of 107 sections checked line by line) |
| Superseded money limits in the Act text | Sections 34, 47 and 58 still show the original limits (Rs. 1 crore and Rs. 10 crore). They are superseded by the 2021 Rules. The corpus flags these three sections so drafts never quote the old figures | https://consumeraffairs.gov.in/public/upload/files/CP%20Act%202019_1732700731.pdf | 2026-12-16 | `config/legal/cpa2019_sections.json` 1.0.0 (field `superseded_money_note`) | Verified |
| Act as enacted: amendments and corrigendum | The corpus is the original enacted text. Later amendments and any corrigendum are not applied. A quick search on 2026-12-15 found no enacted amendment to the Act's text, but that search was not exhaustive. The India Code listing for the Act mentions a corrigendum that has not been read. Section 1(2) excludes the State of Jammu and Kashmir as enacted; whether later legislation changed that was not checked | to be filled | to be filled | `config/legal/cpa2019_sections.json` 1.0.0 | Pending |
| e-Jagriti filing flow | e-Jagriti replaced e-Daakhil in 2025; filing steps must be re-checked on the official portal and PIB pages | to be filled | to be filled | `config/templates/filing_guide.j2` (Step 7.8) | Pending |
| Notice response deadline (for example 15 days) | A config value, not model output | not a legal fact; set by the project | n/a | to be set in config (Step 7.5) | Pending |

## Open items from reading the official Act text

1. **Update `jurisdiction.yaml` notes:** its verification notes still say the State
   tier basis is "to be confirmed against the Act text in Phase 2". It is now
   confirmed as the proviso to s. 47(1)(a)(i); the config should say so, with its
   source and date, and its version should be bumped.
2. **Review wording for services:** the livelihood explanation covers goods only.
   Check the messages in `consumer_status.py` and the entries in `actions.yaml`
   do not suggest the exception applies to services. The rule itself never
   decides eligibility.
3. **Check amendments and the corrigendum** on India Code before the v1.0 release.
4. **Corpus coverage:** spot-check more than 16 sections over time. Before the
   notice templates are written (Phase 7), check Sections 2(10), 2(11), 37, 38
   and 39 against the PDF, and any other section a template cites.

## Change history

| Date | Change |
|---|---|
| 2026-11-25 | Register created in Phase 0. No legal constants verified or encoded yet. |
| 2026-12-13 | Added rows for the encoded legal configs from their recorded verification notes. Added the Provisional status and the National Consumer Helpline details. |
| 2026-12-19 | Phase 2: registered the CPA 2019 corpus (16 of 107 sections checked line by line on 2026-12-16). Recorded what the official text confirmed for limitation, pecuniary tiers, territory and consumer status. Added the superseded-limits and amendments rows and the open-items list. |
| 2026-12-19 | Re-pointed `limitation.yaml` (1.0.1), `territorial.yaml` (1.0.1) and `consumer_status.yaml` (1.1.0) to the Gazette text and moved their rows from Provisional to Verified. Corrected the territorial note on Section 58(2). Added the Section 2(7)(ii) services pointer. |
| 2026-12-31 | Phase 2 close: checked the two 2026-12-19 entries against Git history (both committed that day). Named the sections to spot-check before Phase 7. No legal fact or status changed. |