#!/usr/bin/env python3
"""Fetch new candidate papers from arXiv and Crossref (SSRN + marketing journals).

Drops papers already in the collection or screened in an earlier scan, merges
versions of the same paper, ranks by keyword relevance, and writes
scan/work/candidates.json for the screening agents.
"""

import argparse
import datetime as dt
import hashlib
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

from common import (
    WORK_DIR, collection_index, history_index, http_get, http_json, ids_from_doi,
    is_known, load_config, normalize_title, scan_history,
)

S2_URL = "https://api.semanticscholar.org/graph/v1/paper/batch?fields=abstract,citationCount"
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom",
        "os": "http://a9.com/-/spec/opensearch/1.1/"}


def _term(field, t):
    return f'{field}:"{t}"' if re.search(r"[\s\-/]", t) else f"{field}:{t}"


def fetch_arxiv(cfg, terms, since, until, chunk_days=45):
    """arXiv API deep paging fails with HTTP 500 on large result sets, so query in date slices."""
    out, lo = [], since
    while lo <= until:
        hi = min(lo + dt.timedelta(days=chunk_days - 1), until)
        out += _fetch_arxiv_slice(cfg, terms, lo, hi)
        lo = hi + dt.timedelta(days=1)
    return out


def _fetch_arxiv_slice(cfg, terms, since, until):
    """One date slice; slices that ended before today are cached under scan/work/cache/."""
    key = hashlib.md5(json.dumps([cfg["categories"], terms["llm_terms"], terms["domain_terms"]]).encode()).hexdigest()[:8]
    cache = WORK_DIR / "cache" / f"arxiv_{since}_{until}_{key}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    out = _query_arxiv_slice(cfg, terms, since, until)
    if until < dt.date.today():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(out))
    return out


def _query_arxiv_slice(cfg, terms, since, until):
    cats = " OR ".join(f"cat:{c}" for c in cfg["categories"])
    llm = " OR ".join(_term("abs", t) for t in terms["llm_terms"])
    dom = " OR ".join(_term("abs", t) for t in terms["domain_terms"])
    query = (f"({cats}) AND ({llm}) AND ({dom}) AND "
             f"submittedDate:[{since:%Y%m%d}0000 TO {until:%Y%m%d}2359]")
    out, start, page = [], 0, 200
    while True:
        xml = http_get("https://export.arxiv.org/api/query", {
            "search_query": query, "start": start, "max_results": page,
            "sortBy": "submittedDate", "sortOrder": "descending"}, retries=6)
        root = ET.fromstring(xml)
        entries = root.findall("a:entry", ATOM)
        total = int(root.findtext("os:totalResults", "0", ATOM))
        for e in entries:
            arxiv_id = re.sub(r"v\d+$", "", e.findtext("a:id", "", ATOM).rsplit("/abs/", 1)[-1])
            ids = {f"arxiv:{arxiv_id}"}
            doi = e.findtext("arxiv:doi", None, ATOM)
            if doi:
                ids |= ids_from_doi(doi)
            out.append({
                "source": "arxiv",
                "title": " ".join(e.findtext("a:title", "", ATOM).split()),
                "authors": [a.findtext("a:name", "", ATOM) for a in e.findall("a:author", ATOM)],
                "date": e.findtext("a:published", "", ATOM)[:10],
                "venue": f"arXiv:{arxiv_id}",
                "journal_ref": e.findtext("arxiv:journal_ref", None, ATOM),
                "url": f"https://arxiv.org/abs/{arxiv_id}",
                "abstract": " ".join(e.findtext("a:summary", "", ATOM).split()),
                "categories": [c.get("term") for c in e.findall("a:category", ATOM)],
                "ids": sorted(ids),
            })
        start += len(entries)
        if not entries or start >= total:
            break
        time.sleep(3)  # arXiv API etiquette
    return out


def _date(*candidates):
    """Most precise Crossref date among candidates, as YYYY[-MM[-DD]]."""
    best = []
    for d in candidates:
        p = [x for x in (d or {}).get("date-parts", [[None]])[0] if x]
        if len(p) > len(best):
            best = p
    return "-".join(f"{x:02d}" if i else str(x) for i, x in enumerate(best))


def _strip_jats(s):
    s = html.unescape(html.unescape(s or ""))  # SSRN abstracts are often entity-escaped HTML
    return " ".join(re.sub(r"<[^>]+>", " ", s).split())


def fetch_crossref(cfg, filters, since, until, query=None, limit=None):
    """Crossref works matching filters whose DOI was created in [since, until].

    With `query`, results come in relevance order and stop after `limit`.
    """
    out, cursor = [], "*"
    params = {"mailto": cfg["mailto"]} if cfg.get("mailto") else {}
    if query:  # with a cursor, Crossref returns results unranked unless the sort is given explicitly
        params.update({"query.bibliographic": query, "sort": "score", "order": "desc"})
    limit = limit or cfg["max_records"]
    filt = ",".join(filters + [f"from-created-date:{since}", f"until-created-date:{until}"])
    select = "DOI,title,abstract,author,created,posted,published-online,published-print,container-title,volume,issue,page,type"
    while cursor and len(out) < limit:
        msg = http_json("https://api.crossref.org/works", {
            "filter": filt, "rows": min(1000, limit), "cursor": cursor, "select": select, **params})["message"]
        items = msg["items"]
        for it in items:
            title = " ".join(" ".join(it.get("title") or []).split())
            if not title:
                continue
            ids = ids_from_doi(it["DOI"])
            ssrn = next((i for i in ids if i.startswith("ssrn:")), None)
            journal = " ".join(it.get("container-title") or [])
            out.append({
                "source": "ssrn" if ssrn else "journal",
                "title": _strip_jats(title),
                "authors": [" ".join(filter(None, [a.get("given"), a.get("family")])) or a.get("name", "")
                            for a in it.get("author", [])],
                "date": _date(it.get("posted"), it.get("published-online"), it.get("created")),
                "venue": f"SSRN {ssrn[5:]}" if ssrn else journal,
                "url": (f"https://papers.ssrn.com/sol3/papers.cfm?abstract_id={ssrn[5:]}" if ssrn
                        else f"https://doi.org/{it['DOI']}"),
                "abstract": _strip_jats(it.get("abstract")),
                "ids": sorted(ids),
            })
        if not items:
            break
        cursor = msg.get("next-cursor")
    return out


def doi_of(c):
    return next(i[4:] for i in c["ids"] if i.startswith("doi:"))


def fill_abstracts(cands, cfg):
    """Fill missing journal abstracts (Crossref lacks them for some publishers)."""
    wanted = [n.lower() for n in cfg["crossref"]["abstract_fill_journals"]]
    todo = [c for c in cands if c["source"] == "journal" and not c["abstract"]
            and any(w in c["venue"].lower() for w in wanted)]
    doi_fill(todo)
    return len(todo), sum(bool(c["abstract"]) for c in todo)


def fill_ssrn_abstracts(cands):
    """Fill missing SSRN abstracts: by DOI, then from another version of the same work.

    Crossref has abstracts for nearly all recent SSRN papers but only for a minority of
    2023-2025 ones, and a paper screened on its title alone is easily misjudged.
    """
    todo = [c for c in cands if c["source"] == "ssrn" and not c.get("abstract") and any(
        i.startswith("doi:") for i in c["ids"])]
    doi_fill(todo)
    for c in todo:
        if not c["abstract"] and not other_version_fill(c):
            break
    return len(todo), sum(bool(c["abstract"]) for c in todo)


def _openalex_abstract(w):
    words = sorted((p, t) for t, ps in (w.get("abstract_inverted_index") or {}).items() for p in ps)
    return " ".join(t for _, t in words)


def doi_fill(todo):
    """Abstracts by DOI from OpenAlex (50 per request), then Semantic Scholar."""
    by_doi = {doi_of(c).lower(): c for c in todo}
    dois = list(by_doi)
    for k in range(0, len(dois), 50):
        batch = dois[k:k + 50]
        try:
            data = http_json("https://api.openalex.org/works", {
                "filter": "doi:" + "|".join(batch), "per-page": 50, "select": "doi,abstract_inverted_index"})
        except Exception as e:
            print(f"openalex abstract fill stopped: {e}", file=sys.stderr)
            break
        for w in data["results"]:
            c = by_doi.get((w.get("doi") or "").lower().removeprefix("https://doi.org/"))
            if c and not c["abstract"] and _openalex_abstract(w):
                c["abstract"], c["abstract_source"] = _openalex_abstract(w), "openalex"
        time.sleep(1.5)
    rest = [c for c in todo if not c["abstract"]]
    if rest:
        try:
            s2_fill(rest)
        except Exception as e:
            print(f"semantic scholar abstract fill stopped: {e}", file=sys.stderr)


def _surnames(names):
    return {normalize_title(n).split()[-1] for n in names if normalize_title(n)}


def other_version_fill(c):
    """Abstract of another version of the same work (journal article, other preprint) found by
    an OpenAlex title search. Needs the same normalized title and a shared author surname.

    Returns False when the search itself failed (after http_get's retries), so the caller stops."""
    try:
        data = http_json("https://api.openalex.org/works", {
            "search": c["title"], "per-page": 10,
            "select": "id,doi,title,abstract_inverted_index,authorships"})
    except Exception as e:
        print(f"openalex version search stopped: {e}", file=sys.stderr)
        return False
    finally:
        time.sleep(1)
    want, mine = normalize_title(c["title"]), _surnames(c.get("authors", []))
    for w in data.get("results", []):
        if normalize_title(w.get("title") or "") != want or not _openalex_abstract(w):
            continue
        theirs = _surnames(a.get("author", {}).get("display_name", "") for a in w.get("authorships", []))
        if mine and not mine & theirs:
            continue
        c["abstract"] = _openalex_abstract(w)
        c["abstract_source"] = f"other version: {w.get('doi') or w['id']}"
        break
    return True


def s2_fill(cands):
    """Remaining abstracts (and citations) from Semantic Scholar, 500 DOIs per request."""
    todo = [c for c in cands if not c["abstract"] or c.get("citations") is None]
    for k in range(0, len(todo), 500):
        batch = todo[k:k + 500]
        body = json.dumps({"ids": [f"DOI:{doi_of(c)}" for c in batch]}).encode()
        for attempt in range(8):
            try:
                req = urllib.request.Request(S2_URL, data=body, headers={"Content-Type": "application/json"})
                res = json.loads(urllib.request.urlopen(req, timeout=120).read())
                break
            except urllib.error.HTTPError as e:
                if e.code != 429:
                    raise
                time.sleep(5 * (attempt + 1))
        else:
            print("semantic scholar abstract fill stopped: repeated 429s", file=sys.stderr)
            return
        for c, r in zip(batch, res):
            if not r:
                continue
            if not c["abstract"] and r.get("abstract"):
                c["abstract"], c["abstract_source"] = r["abstract"], "semantic_scholar"
            if c.get("citations") is None:
                c["citations"] = r.get("citationCount")
        time.sleep(2)


def in_focus(c, focus):
    """Backfill-only topical gate (scan/criteria.md tracks), applied before agent screening."""
    title, text = c["title"], f"{c['title']} {c['abstract']}"
    if focus["public_data"].search(text):
        return True
    if focus["human_sim_strong"].search(text):  # track B: digital twins and human surrogates need no consumer term
        return True
    if focus["human_sim"].search(text) and focus["consumer"].search(text):
        return True
    if focus["marketing_core"].search(title):
        return True
    return len({m.lower() for m in focus["marketing_core"].findall(c["abstract"])}) >= 2


def score(c, cfg, llm_re):
    title, abstract = c["title"].lower(), c["abstract"].lower()
    s = 0
    for t in cfg["domain_terms"]:
        pat = r"\b" + re.escape(t.lower()) + r"\b"
        if re.search(pat, title):
            s += 3
        elif re.search(pat, abstract):
            s += 1
    s += sum(2 for t in cfg["strong_terms"] if t.lower() in title or t.lower() in abstract)
    if c["source"] == "journal":
        s += 5
    if llm_re.search(c["title"]):
        s += 2
    return s


def merge_versions(cands):
    """Collapse arXiv / SSRN / journal records of the same paper; keep the published one first."""
    rank = {"journal": 0, "ssrn": 1, "arxiv": 2}
    groups = {}
    for c in sorted(cands, key=lambda c: rank[c["source"]]):
        key = normalize_title(c["title"])
        if key in groups:
            g = groups[key]
            g["ids"] = sorted(set(g["ids"]) | set(c["ids"]))
            g["versions"].append({k: c[k] for k in ("source", "venue", "url", "date")})
            if not g["abstract"] and c["abstract"]:
                g["abstract"] = c["abstract"]
        else:
            c["versions"] = [{k: c[k] for k in ("source", "venue", "url", "date")}]
            groups[key] = c
    return list(groups.values())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--until", type=dt.date.fromisoformat, default=dt.date.today())
    ap.add_argument("--since", type=dt.date.fromisoformat)
    ap.add_argument("--max-screen", type=int)
    ap.add_argument("--skip", action="append", default=[], choices=["arxiv", "ssrn", "journals"])
    ap.add_argument("--no-git-fetch", action="store_true", help="do not fetch remote scan/* branches")
    ap.add_argument("--out", default=str(WORK_DIR / "candidates.json"))
    args = ap.parse_args()

    cfg = load_config()
    llm_re = re.compile(cfg["llm_regex"], re.I)
    collection = collection_index()
    docs = scan_history(fetch_remote=not args.no_git_fetch)
    history = history_index(docs)

    until = args.until
    if args.since:
        since = args.since
    else:
        since = until - dt.timedelta(days=cfg["lookback_days"])
        if history["last_scan"]:
            since = min(since, dt.date.fromisoformat(history["last_scan"]) - dt.timedelta(days=2))
        since = max(since, until - dt.timedelta(days=cfg["max_lookback_days"]))

    backfill = (until - since).days > cfg["backfill"]["min_window_days"]
    raw, stats = [], {"mode": "backfill" if backfill else "weekly"}
    if "arxiv" not in args.skip:
        got = fetch_arxiv(cfg["arxiv"], cfg, since, until)
        stats["fetched_arxiv"] = len(got)
        raw += got
    if "ssrn" not in args.skip:
        if backfill:  # all SSRN DOIs over years is ~10^5 records; use targeted relevance queries
            # Relevance ranking over a multi-year window buries most papers below the per-query limit,
            # so run every query on quarterly slices and keep the top results of each slice.
            got, step = [], dt.timedelta(days=cfg["backfill"]["ssrn_slice_days"])
            lo = since
            while lo <= until:
                hi = min(lo + step - dt.timedelta(days=1), until)
                for q in cfg["backfill"]["ssrn_queries"]:
                    got += fetch_crossref(cfg["crossref"], ["prefix:10.2139"], lo, hi,
                                          query=q, limit=cfg["backfill"]["ssrn_top_per_query"])
                    time.sleep(1)
                lo = hi + dt.timedelta(days=1)
            got = list({c["ids"][0]: c for c in got}.values())
        else:
            got = fetch_crossref(cfg["crossref"], ["prefix:10.2139"], since, until)
        stats["fetched_ssrn"] = len(got)
        raw += got
    if "journals" not in args.skip:
        issns = [f"issn:{i}" for i in cfg["crossref"]["journals"].values()]
        got = fetch_crossref(cfg["crossref"], issns, since, until)
        stats["fetched_journals"] = len(got)
        stats["abstracts_missing"], stats["abstracts_filled"] = fill_abstracts(got, cfg)
        raw += got

    # Literal LLM mention everywhere; a marketing/behavior term too outside the business and marketing
    # journals. Flagship multidisciplinary journals are treated like preprints: they need a domain term,
    # and the topical gate in backfill runs.
    dom_res = [re.compile(r"\b" + re.escape(t) + r"\b", re.I) for t in cfg["domain_terms"]]
    flagship = {html.unescape(n).lower() for n in cfg["crossref"].get("flagship_journals", [])}
    field_journal = lambda c: c["source"] == "journal" and html.unescape(c["venue"]).lower() not in flagship
    filtered = []
    for c in raw:
        text = f"{c['title']} {c['abstract']}"
        if not llm_re.search(text):
            continue
        if not field_journal(c) and not any(r.search(text) for r in dom_res):
            continue
        filtered.append(c)
    stats["keyword_match"] = len(filtered)
    if backfill:
        focus = {k: re.compile(v, re.I) for k, v in cfg["backfill"]["focus"].items()}
        filtered = [c for c in filtered if field_journal(c) or in_focus(c, focus)]
        stats["focus_match"] = len(filtered)

    merged = merge_versions(filtered)
    fresh = []
    stats["already_in_collection"] = stats["already_screened"] = 0
    for c in merged:
        nt = normalize_title(c["title"])
        if is_known(c["ids"], nt, collection):
            stats["already_in_collection"] += 1
        elif is_known(c["ids"], nt, history):
            stats["already_screened"] += 1
        else:
            c["norm_title"] = nt
            fresh.append(c)
    stats["new"] = len(fresh)

    # Candidates an earlier scan left over the cap are stored as "deferred" in its proposals file.
    # Carry them in, ahead of this window's papers, until a scan screens them.
    seen, carried = {i for c in fresh for i in c["ids"]}, 0
    for doc in docs.values():
        for c in doc.get("deferred", []):
            if not c.get("ids") or set(c["ids"]) & seen:
                continue
            nt = normalize_title(c["title"])
            if is_known(c["ids"], nt, collection, history):
                continue
            c.update(norm_title=nt, carried_over=True)
            c.pop("cid", None)
            fresh.append(c)
            seen |= set(c["ids"])
            carried += 1
    stats["carried_over"] = carried
    stats["ssrn_abstracts_missing"], stats["ssrn_abstracts_filled"] = fill_ssrn_abstracts(fresh)

    for c in fresh:
        c["prefilter_score"] = score(c, cfg, llm_re)
    fresh.sort(key=lambda c: (not c.get("carried_over"), -c["prefilter_score"], c["date"]))
    cap = args.max_screen or cfg["max_screen"]
    screened, skipped = fresh[:cap], fresh[cap:]
    for i, c in enumerate(screened, 1):
        c["cid"] = f"C{i:03d}"
    stats["to_screen"] = len(screened)
    stats["over_cap"] = len(skipped)

    out = {
        "scan_date": until.isoformat(),
        "window": [since.isoformat(), until.isoformat()],
        "stats": stats,
        "candidates": screened,
        "over_cap": skipped,  # build_proposals.py stores these as "deferred" for the next scan
    }
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    json.dump({"out": args.out, "window": out["window"], **stats}, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main()
