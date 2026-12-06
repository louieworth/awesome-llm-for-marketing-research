---
name: scan-papers
description: Scan arXiv, SSRN and marketing journals for new LLM-for-marketing papers, screen/classify/verify them with subagents, and open a review PR whose body is the approval checklist. Use when asked to scan for new papers, or when the weekly paper-scan routine fires. Never edits README.md.
---

# Scan for new papers

Produces one review PR per run. The maintainer approves papers in the PR; `/apply-approved` writes them into README.md later. This skill **never edits README.md, CONTRIBUTING.md or docs/**.

## 0. Preconditions

- Run `git status --porcelain` and `git rev-parse --abbrev-ref HEAD`. The working tree must be clean and on the default branch (`main`), up to date with `origin`. In a local session, stop and tell the user if it is not. In a cloud run the clone is already clean.
- `DATE=$(date -u +%F)`. This is the scan date.
- Remove stale agent output: `rm -f scan/work/screen-*.json scan/work/classify-*.json scan/work/verify-*.json scan/work/pages.json`.

## 1. Fetch candidates

```bash
python3 scripts/fetch_candidates.py --until "$DATE"
```

The script prints a stats JSON. Candidates an earlier scan left over the screening cap are carried in first (`carried_over`); this run's own over-cap candidates are stored as `deferred` in the proposals file in step 4, so nothing over the cap is lost. If `to_screen` is 0, go on to step 1b, which decides whether to stop. If the arXiv or Crossref requests fail with HTTP 403 (`host_not_allowed` or a tunnel failure), the cloud environment's network allowlist is missing a host (see `scan/README.md`). Report that and stop.

Crossref lacks abstracts for some journals and for most SSRN papers from before 2026, so the script fills them by DOI from OpenAlex, then Semantic Scholar. For SSRN candidates still missing one it also searches OpenAlex for another version of the same work (same title and a shared author), and records where each abstract came from in `abstract_source` (`ssrn_abstracts_missing` and `ssrn_abstracts_filled` in the stats). The fill is optional. If the script prints `openalex abstract fill stopped`, `openalex version search stopped` or `semantic scholar abstract fill stopped`, do not stop: continue with the candidates as fetched, and add one line to the PR body naming the blocked host and the `abstracts_missing` or `ssrn_abstracts_missing` count. Screeners mark a candidate that still has no abstract `uncertain` with a ⚠️ "no abstract" note, unless its title clearly puts it out of scope (`scan/criteria.md`, "Decisions").

## 1b. Sweep the references of newly added papers

```bash
python3 scripts/reference_sweep.py --append
```

Run this even when step 1 reported `to_screen` 0. The script takes the papers added to README.md since the last scan date and reads their reference lists: from OpenAlex, or, when OpenAlex has none, from the paper's PDF through `pdftotext`. It adds to `scan/work/candidates.json` the references that are not in the collection, were not screened before, are not already deferred, and date from `reference_sweep.min_year` on. These candidates skip the keyword filter, because they are the papers it misses: working papers on author sites, papers whose marketing setting is only in the evaluation data, and preprints whose abstract names no model term. They carry `found_via: "reference_sweep"` and go through the same steps as keyword candidates. The sweep has its own cap (`reference_sweep.max_screen`); references over it are deferred to the next scan and never take keyword candidates' slots. CIDs are renumbered, so list them only after this step.

The script prints a stats JSON. `total_to_screen` is the number of candidates for step 2. If it is 0, report both stats outputs and stop: no branch, no PR. The per-paper report is in `scan/work/reference_sweep.md`.

- If the script says `pdftotext not found`, install poppler (`apt-get install -y poppler-utils`, with `sudo` if needed) and rerun the step. If that fails, continue: papers whose references OpenAlex lists are still swept.
- Sources with no references found (`no_references`) are listed with a note, for example an SSRN paper, whose PDF the script never downloads because of SSRN's Cloudflare check. Add one line to the PR body naming them, so that the maintainer can sweep a downloaded PDF by hand.
- Failed requests to OpenAlex, Crossref or arXiv are listed under `errors`. Do not stop for them: continue, and add one line to the PR body naming the host.

## 2. Screen (parallel)

Read `scan/work/candidates.json` and list the `cid`s in order. Split them into batches of at most 12, numbered 01, 02, …. In **one message**, launch one `paper-screener` agent per batch:

> Screen candidates C001–C012 (C001, C002, …, C012). Output: scan/work/screen-01.json

When all agents are done, check that every cid appears in some `screen-*.json`. Re-run a screener for any missing cids.

## 3. Classify and verify (parallel)

```bash
python3 scripts/build_proposals.py --list-passed
```

This prints the cids screened `include` or `uncertain`. If there are none, skip to step 4. Otherwise, in **one message**, launch:

- `paper-classifier` agents, batches of at most 10 → `scan/work/classify-NN.json`
- `citation-verifier` agents, batches of at most 4 → `scan/work/verify-NN.json`

Both read the candidates file themselves. Pass only the cids and the output path.

Then count arXiv pages:

```bash
python3 scripts/page_count.py
```

This downloads the arXiv PDF of each passed paper whose verified version is an arXiv preprint and writes `scan/work/pages.json`. The next step excludes arXiv papers under 20 pages (scan/criteria.md, "Length"). If a download fails, continue: that paper is shown with "Page count not checked".

## 4. Build the review sheet

```bash
python3 scripts/build_proposals.py
```

This writes `scan/proposals/$DATE.json` (the permanent record, including excluded papers so they are never re-screened) and `scan/work/pr_body.md`.

Spot-check `scan/work/pr_body.md`:

- Each proposed entry looks like the README format: `Author, First, et al. "Title." Venue (YYYY-MM). [[link]](url)`.
- Sections are valid (1.1–3.3).
- Reasons are concrete.

If an entry is clearly malformed because of a verifier mistake, fix that cid's fields in `scan/work/verify-NN.json` and rebuild. Do not hand-edit the generated files.

## 5. Branch, commit, PR

```bash
BRANCH="scan/$DATE"
git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null && BRANCH="scan/$DATE-2"
git checkout -b "$BRANCH"
git add scan/proposals/$DATE.*   # .json, plus .md when the sheet was too long for a PR body
git commit -m "Paper scan $DATE: <N> proposed, <M> excluded"
git push -u origin "$BRANCH"
python3 scripts/gh_rest.py open-pr --head "$BRANCH" \
  --title "Paper scan $DATE: <N> proposed" \
  --body-file scan/work/pr_body.md --label paper-scan
```

- `<N>` is include + uncertain.
- Commit **only** the proposals JSON.
- Open the PR even when N is 0: the PR is the history record that stops the same papers being re-screened.
- Use `gh_rest.py`, not `gh pr`. The cloud GitHub proxy rejects GraphQL.

## 6. Report

Reply with:

- the PR URL;
- the counts (fetched per source, screened, include / uncertain / exclude);
- the reference sweep: papers swept, references already in the collection, new candidates, and papers with no references found;
- one line per proposed paper: cid, section, title;
- anything the agents flagged as unresolved.
