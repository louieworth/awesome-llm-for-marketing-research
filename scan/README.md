# Automated paper scan

Every week the pipeline scans arXiv, SSRN and the main marketing and management journals for papers that may belong in this list, and opens a review pull request. A paper reaches the README only after the maintainer ticks it in that PR.

```
Weekly routine: /scan-papers
  fetch_candidates.py ── arXiv API, plus Crossref for SSRN (DOI prefix 10.2139) and 45 journals (by ISSN)
     │                   missing abstracts: OpenAlex and Semantic Scholar by DOI, then OpenAlex search for
     │                   another version of the same SSRN work
     │                   keyword filter; dedup against the README, docs and every earlier scan
     │                   (scan/proposals on main and on all origin/scan/* branches)
     │
  reference_sweep.py ─── reference lists of the papers added to the README since the last scan: OpenAlex,
     │                   else the paper's PDF through pdftotext; same dedup, no keyword filter, own cap
     ▼
  paper-screener ×N    in parallel: include / uncertain / exclude, track A, B or C, with a reason
  paper-classifier     subsection 1.1–3.3, plus +1.4 / +2.3 / +3.3 for datasets
  citation-verifier    authors, title, venue, date, link and author affiliations, checked against
                       Crossref, arXiv and landing pages
  page_count.py        page count of each arXiv preprint that passed
     ▼
  build_proposals.py ── applies the rules in scan/criteria.md (length, journal, tiers, track B bar),
                        writes scan/proposals/<date>.json and the PR checklist
     ▼
  PR "Paper scan <date>: N proposed"   ⏸ maintainer ticks papers, edits section numbers, adds the apply label
     ▼
GitHub-triggered routine: /apply-approved
  apply_proposals.py ── inserts ticked entries into the README in the curation-rules order, updates badge counts,
                        records rejected papers so they are never proposed again
     ▼
  push to the same PR   ⏸ maintainer checks Files changed, then merges
```

## Inclusion rules

The rules live in [`scan/criteria.md`](criteria.md). They are narrower than [`docs/curation-rules.md`](../docs/curation-rules.md), and the agents read both files on every run, so a rule change needs only an edit to those files. In short:

- **Marketing gate.** Every paper needs a marketing setting in its research question, data or evaluation. The screener assigns one of three tracks:
  - **A, consumer simulation:** LLMs that simulate consumers or market-research respondents (category 1).
  - **B, human simulation:** LLMs that stand in for people outside marketing, such as survey and poll respondents, psychology and economic-game participants, and values measured against human data. These count as digital-twin research and go to category 1, but only if they clear the bar below.
  - **C, marketing methods:** LLMs that generate or analyze marketing content (category 2) or augment marketing models and algorithms (category 3).
- **Track B bar.** A track B paper must be published in a peer-reviewed venue (a journal, or the main proceedings or Findings of a major conference), have at least 100 citations or 50 a year, or have a business-school author.
- **Length.** An arXiv preprint needs at least 20 pages (8 on the industry-experiment route).
- **Journals.** An article in a journal outside the UTD 24, marketing journals, flagship journals (Nature, Science, PNAS, PNAS Nexus, Nature-branded research journals) and leading economics journals (AER, Econometrica, JPE, QJE, REStud, RAND) needs at least 100 citations or 50 a year.
- **Tiers, for tracks A and C:**
  - **Tier 1:** UTD 24 journal articles pass regardless of affiliation.
  - **Tier 2:** other papers pass with at least one business-school author.
  - **Tier 3:** papers without one pass if they have at least 100 citations or 50 a year, if the screener flags them as notable, or if they are main-track papers at a top CS venue (`cs_venues` in `scan_config.json`). Recommender and ad-delivery papers (ranking, retrieval, click-through prediction, auto-bidding, budget allocation, campaign forecasting) do not get the venue route. Track A papers with a company author also pass, at any venue, if they check simulated consumers against the outcomes of real A/B tests or field experiments (the industry-experiment route).
- **Business school, broadly.** Business schools count, and so do economics, statistics (including biostatistics) and operations research, industrial engineering and management science departments. Computer science, standalone data science, psychology and most other departments do not.

The citation-verifier finds affiliations: from the first page of the arXiv HTML version, from publisher pages, and for SSRN from university and faculty pages found by web search. When an affiliation stays unknown, a track A or C paper is marked uncertain instead of excluded.

## Reference sweep

The keyword filter misses in-scope papers whose records carry none of its terms: working papers hosted on an author's site (no arXiv or SSRN record), papers whose abstract names no marketing term because the marketing setting is only in the evaluation data, and older preprints whose abstract names no model term. Papers already in the collection cite such work, so each weekly scan also sweeps their reference lists (`scripts/reference_sweep.py`, step 1b of `/scan-papers`):

1. **Sources.** The papers added to README.md since the last scan date, found by comparing README.md with the last main-line commit before that date.
2. **References.** OpenAlex `referenced_works` for each source. When OpenAlex lists none, the script downloads the paper's PDF (arXiv, or an open copy that OpenAlex lists, or the README link when it ends in `.pdf`), extracts the reference list with `pdftotext`, and matches each reference by its DOI, arXiv or SSRN ID, then through Crossref, then by an OpenAlex title search. A reference that matches no record becomes a candidate built from its own text, with the text in `reference` for the screener. SSRN PDFs are never downloaded, because SSRN sits behind a Cloudflare check; the report names those sources so that a downloaded PDF can be swept by hand.
3. **Filtering.** References already in the README, the review docs or `scan/removed.md` are listed as known and dropped, and so are references screened in an earlier scan, references already waiting as deferred candidates, and references from before `reference_sweep.min_year` (2018). The rest skip the keyword filter and go to the same screener, classifier and verifier as keyword candidates, marked `found_via: "reference_sweep"` with the citing papers in `cited_by`.
4. **Cap.** The sweep has its own screening cap (`reference_sweep.max_screen`, 60), ranked by model and marketing terms, a marketing venue and the number of citing papers. Over-cap references are deferred to the next scan like keyword candidates, and they never take the slots of keyword candidates.

The per-paper report, with the references found in the collection, goes to `scan/work/reference_sweep.md`. The sweep can also run by hand on any paper, given as a DOI, an arXiv or SSRN ID, a PDF path or a URL. Without `--append` it replaces `scan/work/candidates.json` (`--out` writes elsewhere), applies no cap unless `--max-screen` is given, and its candidates then go through steps 2–5 of `/scan-papers`:

```bash
python3 scripts/reference_sweep.py https://example.edu/working-paper.pdf
```

```bash
python3 scripts/reference_sweep.py 10.1287/mksc.2024.1176 arXiv:2012.12311 ssrn:4865798 ~/Downloads/paper.pdf
```

```bash
python3 scripts/reference_sweep.py --since 2026-11-01
```

OpenAlex shares a small free daily budget among all requests from one IP address, and a title search costs ten times a lookup by ID. The script therefore matches references through Crossref first and caps OpenAlex title searches (`reference_sweep.max_openalex_searches`). Setting `OPENALEX_API_KEY` gives the script its own budget. `pdftotext` comes with poppler (`apt-get install poppler-utils` or `brew install poppler`); without it the script uses `pypdf` if installed, and otherwise sweeps only papers that OpenAlex has references for.

## One-time setup

### 1. Network allowlist for the cloud environment

The default Trusted network access blocks the domains below. To allow them:

1. Open claude.ai/code/routines, open the routine and choose Edit from the menu next to its name.
2. Go to Advanced settings → Cloud environment and click the settings icon next to the environment name.
3. Set Network access to **Custom** and add one domain per line under Allowed domains:

```
export.arxiv.org
arxiv.org
api.crossref.org
api.openalex.org
api.semanticscholar.org
doi.org
papers.ssrn.com
```

4. Tick **Also include default list of common package managers** and save. Both routines can share this environment.

When the citation-verifier opens a publisher page such as pubsonline.informs.org or journals.sagepub.com, it may get a 403. Verification relies mainly on Crossref, so results are unaffected, and the verifier records the pages it could not open under `issues`. Publisher domains can be added to the allowlist if needed.

### 2. Install the Claude GitHub App

The GitHub trigger needs the Claude GitHub App installed on this repository.

### 3. Create two routines

| Routine | Trigger | Prompt |
|---|---|---|
| paper-scan | Schedule: Mondays at 09:07 | `/scan-papers` |
| paper-apply | GitHub: Pull request → labeled, filtered to the `apply` label | `/apply-approved` |

Point both at this repository and at the environment from step 1. They can also be created from Claude Code with `/schedule`.

## Weekly review

1. A PR titled "Paper scan YYYY-MM-DD: N proposed" arrives. For each candidate it shows the proposed README entry, the reason for inclusion, the classification, the inclusion route (track, tier, citations, affiliations) and the verification notes. Large scans show a compact checklist and link to the full details in `scan/proposals/<date>.md`.
2. **Tick** the papers to include. Ticking a checkbox on a phone is enough.
3. To move a paper, edit the PR description and change `· 1.2` to another section number. `· +1.4` adds the paper's data description and data link to its entry; delete it to leave them out. A paper is listed in one subsection only.
4. Add the **`apply`** label. paper-apply writes the ticked entries into the README, pushes them to the PR, and leaves a summary comment in English.
5. Check the diff under **Files changed** and **merge**.

Notes:

- **Merge the PR even if nothing is included.** Do not close it or delete the branch. Scan history comes from `scan/proposals/*.json` on main and on `origin/scan/*`, and a lost record means the same papers get proposed again.
- Unticked papers are recorded as rejected and are not proposed again. To propose a paper again, delete its record from the proposals JSON.
- After apply, further changes can go straight onto the PR branch, or you can untick and add `apply` again. Entries already written to the README are not removed automatically.
- Papers that an earlier scan left over the screening cap are carried into the next scan, and re-checks of earlier exclusions under new rules are added to an open scan PR with a note in its description.

## Local use

```bash
claude "/scan-papers"
```

```bash
claude "/apply-approved 12"
```

To debug a single script:

```bash
python3 scripts/fetch_candidates.py --since 2026-10-01 --max-screen 20
```

```bash
python3 scripts/lookup.py --title "Using LLMs for Market Research"
```

```bash
python3 scripts/apply_proposals.py --check
```

## Tuning

`scripts/scan_config.json` holds the settings:

- `llm_terms`, `domain_terms` and `llm_regex`: the keyword filter. A record needs a language-model term, and outside the business and marketing journals also a domain term.
- `strong_terms`: ranking weights.
- `max_screen`: the most candidates handed to the agents per scan (80). The rest are listed at the end of the PR, stored as `deferred` in the proposals JSON, and screened first in the next scan (`carried_over` in the stats) until none are left.
- `arxiv.categories` and `crossref.journals`: the arXiv categories and the 45 journals searched (the UTD 24, 14 marketing journals and 7 flagship multidisciplinary journals).
- `crossref.flagship_journals`: journals treated like preprints, which need a domain term and, in full-window runs, the topical gate (Nature, Science, PNAS, PNAS Nexus, and three Nature research journals).
- `crossref.abstract_fill_journals`: journals whose missing Crossref abstracts are filled from OpenAlex and Semantic Scholar before the keyword filter.
- `backfill`: settings for full-window runs, including the SSRN relevance queries and the topical focus gate applied before screening.
- `lookback_days`: the scan window. The next run starts two days before the previous scan date, up to `max_lookback_days`.
- `min_pages`, `journal_rule`, `influence` and `cs_venues`: the length, journal, citation and CS-venue rules described above.
- `reference_sweep`: the reference sweep's oldest year (`min_year`), its screening cap (`max_screen`), its cap on OpenAlex title searches (`max_openalex_searches`) and the title pattern used only to rank its candidates (`rank_title_regex`).
