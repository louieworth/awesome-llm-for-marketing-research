#!/usr/bin/env python3
"""Reference sweep (citation snowballing) over papers in the collection.

The keyword scan in fetch_candidates.py misses in-scope papers that only the
literature points to: working papers hosted on an author's site, papers whose
abstract names no marketing term because the marketing setting is only in
the evaluation data, and older preprints whose abstract names no model term.
This script reads the reference lists of given papers, drops references that
are already in the collection, were screened in an earlier scan or are older
than `reference_sweep.min_year`, and writes the rest as candidates in the
format of fetch_candidates.py. The candidates skip the keyword gates: the
screening agents and build_proposals.py apply the inclusion rules.

Sources (any mix; with none, papers added to README.md since the last scan):

  python3 scripts/reference_sweep.py --since 2026-11-01            # README entries added since a date
  python3 scripts/reference_sweep.py --since-commit 9c4432e        # ... or since a commit
  python3 scripts/reference_sweep.py 10.1287/mksc.2024.1176 arXiv:2012.12311 ssrn:4865798
  python3 scripts/reference_sweep.py paper.pdf https://example.edu/jmp.pdf

References come from OpenAlex `referenced_works`. When OpenAlex has none, the
script downloads the paper's PDF (the path or URL given, arXiv, or an open
copy listed by OpenAlex; never SSRN, which sits behind a Cloudflare check),
extracts its reference list with pdftotext and matches each reference through
Crossref, then OpenAlex. A reference that matches nothing becomes a candidate
built from the reference text itself.

--append adds the candidates to an existing scan/work/candidates.json (the
weekly scan) instead of writing a new file. Set OPENALEX_API_KEY to use an
OpenAlex key; without one, OpenAlex shares a small daily budget per IP address.
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from common import (
    INDEXED_DOCS, QUOTED_TITLE, README, ROOT, WORK_DIR, history_index, http_get, http_json, ids_from_doi,
    ids_from_text, is_known, load_config, normalize_title, scan_history, titles_match,
)
from fetch_candidates import _date, _openalex_abstract, _strip_jats, s2_fill, score

OPENALEX = "https://api.openalex.org"
WORK_SELECT = ("id,doi,title,publication_date,publication_year,type,authorships,primary_location,locations,"
               "abstract_inverted_index,cited_by_count")
SOURCE_SELECT = WORK_SELECT + ",referenced_works,best_oa_location"
CROSSREF_SELECT = "DOI,title,author,issued,posted,published-online,created,container-title,type,abstract"
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
NOT_PAPERS = {"dataset", "paratext", "erratum", "editorial", "letter", "peer-review", "retraction", "libguides",
              "supplementary-materials", "component"}
BLOCKED_PDF_HOSTS = ("ssrn.com",)  # Cloudflare bot check: never fetched, pass a local PDF instead
CACHE = WORK_DIR / "cache" / "refsweep"
REPORT = WORK_DIR / "reference_sweep.md"


class Budget:
    """OpenAlex charges per request without a key (a list filter 1/10 of a search). Count and cap searches."""

    def __init__(self, max_searches):
        self.max_searches, self.searches, self.requests, self.stopped = max_searches, 0, 0, None


def openalex(path, params, budget):
    params = dict(params)
    if os.environ.get("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    budget.requests += 1
    return http_json(f"{OPENALEX}/{path}", params, retries=3)


# ---------- the collection ----------

ENTRY_LINK = re.compile(r"\[\[link\]\]\(([^)\s]+)\)")


def readme_entries(text):
    """{normalized title: entry} for every paper line of a README text."""
    out = {}
    for line in text.splitlines():
        if not line.startswith("- ") or "[[link]]" not in line:
            continue
        m = QUOTED_TITLE.search(line)
        if not m:
            continue
        title = m.group(1).strip().rstrip(".")
        nt = normalize_title(title)
        if not nt or nt in out:
            continue
        link = ENTRY_LINK.search(line)
        url = link.group(1) if link else None
        out[nt] = {"title": title, "url": url, "ids": ids_from_text(url or "")}
    return out


def url_slug(url):
    """Words of a link's file name, e.g. '.../What_Makes_for_A_Good_Thumbnail.pdf' -> 'what makes for a good thumbnail'."""
    name = urllib.parse.unquote(urllib.parse.urlparse(url).path.rstrip("/").rsplit("/", 1)[-1])
    name = re.sub(r"\.(pdf|html?)$", "", name, flags=re.I)
    slug = normalize_title(re.sub(r"[_\-+]", " ", name))
    return slug if len(slug.split()) >= 4 and len(slug) >= 20 and re.search("[a-z]", slug) else None


def collection_files():
    """Per-file indexes of the collection (README, review docs, removed papers), for reporting where a match is."""
    out = []
    for path in INDEXED_DOCS:
        if not path.exists():
            continue
        text = path.read_text()
        titles = {normalize_title(m) for m in QUOTED_TITLE.findall(text)}
        slugs = {s for u in re.findall(r"\]\((https?://[^)\s]+)\)", text) if (s := url_slug(u))}
        long_titles = [t for t in titles if len(t) >= 20 and len(t.split()) >= 3]
        out.append((path.relative_to(ROOT).as_posix(), {"ids": ids_from_text(text), "titles": titles,
                                                         "long_titles": long_titles, "slugs": slugs}))
    return out


def where_known(ids, norm_title, files, raw_norm=None):
    """File holding a matching paper: by ID or title, or for raw reference text by a collection title inside it
    (covering most of the parsed title, which may have run into the venue) or a link's file name that starts
    the parsed title (a working paper renamed since the PDF was posted)."""
    for name, idx in files:
        if is_known(ids, norm_title or "\0", idx):
            return name
    if raw_norm:
        padded, nt = f" {raw_norm} ", norm_title or ""
        for name, idx in files:
            if any(f" {t} " in padded and len(t) >= 0.6 * len(nt) for t in idx["long_titles"]):
                return name
            if nt and any(f"{nt} ".startswith(f"{s} ") for s in idx["slugs"]):
                return name
    return None


# ---------- sources ----------

def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


def readme_at(rev):
    if not rev:
        return ""
    shown = git("show", f"{rev}:README.md")
    if shown.returncode:
        sys.exit(f"cannot read README.md at {rev}: {shown.stderr.strip()}")
    return shown.stdout


def base_commit_before(date):
    """Last commit on the main line (first parent) before `date`, or None if the history starts later."""
    if git("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        git("fetch", "--quiet", "--unshallow", "origin")
    out = git("rev-list", "-1", "--first-parent", f"--before={date}T00:00:00", "HEAD").stdout.strip()
    return out or None


def added_entries(base_rev):
    """README entries present now but not at base_rev (moved entries do not count)."""
    old = readme_entries(readme_at(base_rev))
    old_ids = set().union(*(e["ids"] for e in old.values())) if old else set()
    new = readme_entries(README.read_text())
    return [e for nt, e in new.items() if nt not in old and not (e["ids"] & old_ids)]


def source_from_arg(arg):
    s = arg.strip()
    if Path(s).expanduser().is_file():
        return {"label": Path(s).name, "ids": set(), "pdf": str(Path(s).expanduser()), "url": None}
    m = re.match(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,9}/\S+)$", s, re.I)
    if m:
        return {"label": s, "ids": ids_from_doi(m.group(1)), "pdf": None, "url": None}
    m = re.match(r"^(?:arxiv:)?(\d{4}\.\d{4,5})(?:v\d+)?$", s, re.I)
    if m:
        return {"label": f"arXiv:{m.group(1)}", "ids": {f"arxiv:{m.group(1)}"}, "pdf": None, "url": None}
    m = re.match(r"^ssrn:?\s*(\d{5,8})$", s, re.I)
    if m:
        return {"label": f"SSRN {m.group(1)}", "ids": {f"ssrn:{m.group(1)}"}, "pdf": None, "url": None}
    if s.startswith(("http://", "https://")):
        ids = ids_from_text(s)
        return {"label": s, "ids": ids, "pdf": None if ids else s, "url": s}
    sys.exit(f"not a DOI, arXiv ID, SSRN ID, PDF file or URL: {arg}")


# ---------- OpenAlex records ----------

def work_ids(w):
    ids = {f"openalex:{w['id'].rsplit('/', 1)[-1]}"}
    if w.get("doi"):
        ids |= ids_from_doi(w["doi"])
    for loc in w.get("locations") or []:
        for u in (loc.get("landing_page_url"), loc.get("pdf_url")):
            if u:
                ids |= ids_from_text(u)
    return ids


def record_from_work(w, how):
    ids = work_ids(w)
    arxiv = next((i[6:] for i in sorted(ids) if i.startswith("arxiv:")), None)
    ssrn = next((i[5:] for i in sorted(ids) if i.startswith("ssrn:")), None)
    loc = w.get("primary_location") or {}
    venue = ((loc.get("source") or {}).get("display_name") or "").strip()
    doi = (w.get("doi") or "").removeprefix("https://doi.org/")
    if ssrn and (not venue or "ssrn" in venue.lower() or doi.lower().startswith("10.2139/")):
        source, venue, url = "ssrn", f"SSRN {ssrn}", f"https://papers.ssrn.com/sol3/papers.cfm?abstract_id={ssrn}"
    elif arxiv and (not venue or "arxiv" in venue.lower()):
        source, venue, url = "arxiv", f"arXiv:{arxiv}", f"https://arxiv.org/abs/{arxiv}"
    else:
        source = "journal"
        url = (f"https://arxiv.org/abs/{arxiv}" if arxiv and (not doi or doi.lower().startswith("10.48550/"))
               else f"https://doi.org/{doi}" if doi else loc.get("landing_page_url") or "")
    return {
        "source": source, "title": " ".join((w.get("title") or "").split()),
        "authors": [a.get("author", {}).get("display_name", "") for a in w.get("authorships") or []],
        "date": w.get("publication_date") or str(w.get("publication_year") or ""),
        "venue": venue, "url": url, "abstract": _openalex_abstract(w), "ids": ids,
        "citations": w.get("cited_by_count"), "type": w.get("type"), "resolved_by": how,
    }


def record_from_crossref(it):
    ids = ids_from_doi(it["DOI"])
    ssrn = next((i[5:] for i in ids if i.startswith("ssrn:")), None)
    return {
        "source": "ssrn" if ssrn else "journal", "title": _strip_jats(" ".join(it.get("title") or [])),
        "authors": [" ".join(filter(None, [a.get("given"), a.get("family")])) or a.get("name", "")
                    for a in it.get("author", [])],
        "date": _date(it.get("posted"), it.get("published-online"), it.get("issued"), it.get("created")),
        "venue": f"SSRN {ssrn}" if ssrn else " ".join(it.get("container-title") or []),
        "url": (f"https://papers.ssrn.com/sol3/papers.cfm?abstract_id={ssrn}" if ssrn else f"https://doi.org/{it['DOI']}"),
        "abstract": _strip_jats(it.get("abstract")), "ids": ids, "citations": None, "type": it.get("type"),
        "resolved_by": "crossref",
    }


def work_dois(w):
    """Every DOI a work answers to: OpenAlex merges versions, so an arXiv DOI can return a work whose DOI is SSRN's."""
    out = set()
    for i in work_ids(w):
        kind, val = i.split(":", 1)
        out.add({"doi": val, "arxiv": f"10.48550/arxiv.{val}", "ssrn": f"10.2139/ssrn.{val}"}.get(kind, "").lower())
    return out - {""}


def openalex_by_dois(dois, budget):
    """{lowercase DOI: work} for DOIs OpenAlex knows, 50 per request."""
    dois = sorted({d.lower() for d in dois if d and not re.search(r"[,|\s]", d)})
    found = {}
    for k in range(0, len(dois), 50):
        data = openalex("works", {"filter": "doi:" + "|".join(dois[k:k + 50]), "per-page": 50,
                                  "select": WORK_SELECT}, budget)
        for w in data["results"]:
            for d in work_dois(w):
                found[d] = w
        time.sleep(0.5)
    return found


def openalex_by_ids(work_ids_, budget):
    keys = [w.rsplit("/", 1)[-1] for w in work_ids_]
    out = []
    for k in range(0, len(keys), 50):
        data = openalex("works", {"filter": "openalex_id:" + "|".join(keys[k:k + 50]), "per-page": 50,
                                  "select": WORK_SELECT}, budget)
        out += data["results"]
        time.sleep(0.5)
    return out


def source_work(src, budget):
    """The OpenAlex work of a source paper, by DOI, arXiv or SSRN ID (single-work lookups cost nothing)."""
    keys = []
    for i in sorted(src["ids"]):
        if i.startswith("doi:"):
            keys.insert(0, f"doi:{i[4:]}")
        elif i.startswith("arxiv:"):
            keys.append(f"doi:10.48550/arxiv.{i[6:]}")
        elif i.startswith("ssrn:"):
            keys.append(f"doi:10.2139/ssrn.{i[5:]}")
    for key in dict.fromkeys(keys):
        try:
            return openalex(f"works/{urllib.parse.quote(key, safe='/:')}", {"select": SOURCE_SELECT}, budget)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
    if not keys and src.get("title") and not budget.stopped:
        # No ID in the link (a proceedings page, an author's site): find the work by title. Sources are few, so
        # these searches are counted but not capped; the cap is for reference matching.
        budget.searches += 1
        q = " ".join(re.sub(r"[^\w\s]", " ", src["title"]).split())
        data = openalex("works", {"filter": f"title.search:{q}", "per-page": 5, "select": SOURCE_SELECT}, budget)
        want = normalize_title(src["title"])
        return next((w for w in data["results"] if titles_match(normalize_title(w.get("title") or ""), want)), None)
    return None


def arxiv_records(arxiv_ids):
    out = {}
    ids = sorted(set(arxiv_ids))
    for k in range(0, len(ids), 20):
        root = ET.fromstring(http_get("https://export.arxiv.org/api/query",
                                      {"id_list": ",".join(ids[k:k + 20]), "max_results": 20}, retries=4, timeout=120))
        for e in root.findall("a:entry", ATOM):
            aid = re.sub(r"v\d+$", "", e.findtext("a:id", "", ATOM).rsplit("/abs/", 1)[-1])
            title = " ".join(e.findtext("a:title", "", ATOM).split())
            if not title or title.lower() == "error":
                continue
            ids_ = {f"arxiv:{aid}"} | (ids_from_doi(e.findtext("arxiv:doi")) if e.findtext("arxiv:doi", None, ATOM)
                                       else set())
            out[aid] = {"source": "arxiv", "title": title,
                        "authors": [a.findtext("a:name", "", ATOM) for a in e.findall("a:author", ATOM)],
                        "date": e.findtext("a:published", "", ATOM)[:10], "venue": f"arXiv:{aid}",
                        "url": f"https://arxiv.org/abs/{aid}", "abstract": " ".join(e.findtext("a:summary", "", ATOM).split()),
                        "ids": ids_, "citations": None, "type": "preprint", "resolved_by": "arxiv"}
        time.sleep(3)
    return out


# ---------- PDF reference lists ----------

def pdf_urls(src, work):
    urls = [src["pdf"]] if src.get("pdf") else []
    urls += [f"https://arxiv.org/pdf/{i[6:]}" for i in sorted(src["ids"]) if i.startswith("arxiv:")]
    if work:
        for loc in [work.get("best_oa_location")] + (work.get("locations") or []):
            if loc and loc.get("pdf_url"):
                urls.append(loc["pdf_url"])
    if src.get("url") and re.search(r"\.pdf($|\?)", src["url"], re.I):
        urls.append(src["url"])
    blocked = [u for u in urls if any(h in urllib.parse.urlparse(u).netloc for h in BLOCKED_PDF_HOSTS)]
    return [u for u in dict.fromkeys(urls) if u not in blocked], blocked


def fetch_pdf(url):
    if not url.startswith(("http://", "https://")):
        return Path(url)
    path = CACHE / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".pdf")
    if path.exists():
        return path
    data = http_get(url, headers={"Accept": "application/pdf"}, retries=2, timeout=120)
    if not data.startswith(b"%PDF"):
        raise ValueError("response is not a PDF (an HTML page or a bot check)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def pdf_text(path):
    if shutil.which("pdftotext"):
        res = subprocess.run(["pdftotext", "-enc", "UTF-8", "-q", str(path), "-"], capture_output=True, timeout=180)
        if res.returncode == 0:
            return res.stdout.decode("utf-8", "replace")
    try:
        import pypdf  # optional fallback when poppler is not installed
        return "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(str(path)).pages)
    except ImportError:
        raise RuntimeError("pdftotext not found: install poppler (apt-get install poppler-utils, brew install poppler)")


UP = "A-ZÀ-ÖØ-Þ"
REF_HEADING = re.compile(r"^(?:[0-9IVX]+\.?\s+)?(references|bibliography|works cited|literature cited|"
                         r"references and notes|cited references)(?:\s*\([^)]*\))?\s*:?$", re.I)
END_HEADING = re.compile(r"^(?:[A-Z0-9]{1,3}\.?\s+)?(?:(?:online|web|technical|supplementa(?:l|ry))\s+)?"
                         r"(?:appendix|appendices|supplementa(?:l|ry)\s+(?:materials?|information))\b[^.]{0,80}$", re.I)
LETTER_HEADING = re.compile(rf"^[A-H](?:\.\d+)*\.?\s+[{UP}][\w\-]*(?:\s+[\w\-]+){{0,8}}$")
NUMBERED = re.compile(r"^(?:\[(\d{1,3})\]|(\d{1,3})\.)\s+(?=\S)")
AUTHOR_START = re.compile(
    rf"^(?:(?:van|von|de|der|den|da|del|della|di|du|le|la|st\.?)\s+)*[{UP}][^\W\d_'’`\-]*[\w'’`\-]*\.?"
    rf"(?:[\s\-][{UP}][\w'’`\-]*\.?){{0,2}},\s+(?:[{UP}]\.|[{UP}][^\W\d_]+)")
NATBIB_START = re.compile(rf"^[{UP}][\w'’\-]*\.?(?:\s+(?:[{UP}][\w'’\-]*\.?|van|von|de|der|da|del|di|le|la)){{1,4}}"
                          rf"(?:,\s|\s+and\s+[{UP}]|\.\s+\S)")  # "First M. Last and ..." / "First Last. Title"
CONTINUES = re.compile(r"(,|\band|&|[-–:;(]|\bet|\bin|\bof|\bthe|\bfor)\s*$", re.I)
ENDS = re.compile(r"([.)\]}\"”’!?]|\d|https?://\S+|\bPaper)\s*$")
YEAR_PAREN = re.compile(r"\(((?:19|20)\d{2})[a-z]?\)")
YEAR_BARE = re.compile(r"(?<![\d:./\-])((?:19|20)\d{2})[a-z]?(?=[.,;)]|\s*$)(?!\.\d)")
SENTENCE = re.compile(rf"(?<!\b[{UP}])(?<!\b[Vv]ol)(?<!\bNo)(?<!\bpp)\.\s+(?=\S)")
BARE_DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)")


def reference_lines(text):
    """Lines of every reference section, without running headers, footers and page numbers."""
    lines = [unicodedata.normalize("NFKC", l).strip() for l in text.splitlines()]
    counts = {}
    for l in lines:
        counts[l] = counts.get(l, 0) + 1
    out, inside, n = [], False, len(lines)
    for i, l in enumerate(lines):
        if REF_HEADING.match(l):
            inside = True
            out.append("")
            continue
        if not inside:
            continue
        blank_around = (i == 0 or not lines[i - 1]) and (i + 1 >= n or not lines[i + 1])
        if END_HEADING.match(l) or (blank_around and LETTER_HEADING.match(l) and len(out) > 20):
            inside = False
            continue
        if re.fullmatch(r"\d{1,4}", l) or (l and counts[l] >= 3 and len(l) < 100):
            continue
        out.append(l)
    return out


def join_line(cur, line):
    if not cur:
        return line
    if cur.endswith("-") and line[:1].islower() and not cur.endswith(" -"):
        return cur[:-1] + line
    if cur.endswith(("-", "/")) or (re.search(r"(10\.\d{4,9}/|https?://)\S*\.$", cur) and line[:1].isdigit()):
        return cur + line  # a word, DOI or URL broken across lines
    return f"{cur} {line}"


def split_references(lines):
    numbered = sum(bool(NUMBERED.match(l)) for l in lines) >= 5
    # natbib and ACL lists put given names first and the year late; APA-like lists put "(2024)" after the authors
    natbib = sum(bool(YEAR_PAREN.search(l)) for l in lines) < sum(bool(l) for l in lines) / 10
    refs, cur, blank = [], "", True
    for l in lines:
        if not l:
            blank = True
            continue
        if numbered:
            new = bool(NUMBERED.match(l))
            if new:
                l = NUMBERED.sub("", l, count=1)
        else:  # a line opening with "Surname, X." starts a reference unless the previous line runs on
            paren = bool(YEAR_PAREN.search(l[:250]))
            dated = paren or bool(YEAR_BARE.search(l[:250]))
            new = bool(AUTHOR_START.match(l)) and ((blank and dated) or not CONTINUES.search(cur) and (
                blank or not cur or ENDS.search(cur) or paren))
            # natbib: "First Last and First Last. Title. Venue, 2024." after a reference that ended with its year
            new = new or bool(natbib and NATBIB_START.match(l) and YEAR_BARE.search(cur) and ENDS.search(cur)
                              and not CONTINUES.search(cur))
        if new and cur:
            refs.append(cur)
            cur = ""
        cur = join_line(cur, l)
        blank = False
    if cur:
        refs.append(cur)
    return [r for r in refs if 25 <= len(r) <= 1500]


YEAR_ONLY = re.compile(r"\(?((?:19|20)\d{2})[a-z]?\)?[.,]?")
TRAILING_DATE = re.compile(r",?\s*(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+)?"
                           r"(?:19|20)\d{2}[a-z]?$")


def parse_reference(raw):
    """IDs, year, title and authors of one reference, for the common citation styles:
    APA and INFORMS "Authors (2024). Title. Venue.", Chicago and IEEE with quoted titles, ACL "Authors. 2024.
    Title. In Venue.", and natbib or Nature "Authors. Title. Venue, 2024." with the year near the end."""
    ids = ids_from_text(raw)
    for m in BARE_DOI.findall(raw):
        ids |= ids_from_doi(m.rstrip(".,;)]"))
    sents = [x.strip() for x in SENTENCE.split(raw) if x.strip()]
    paren = YEAR_PAREN.search(raw)
    bare = list(YEAR_BARE.finditer(raw))
    year_only = next((i for i, x in enumerate(sents[:4]) if YEAR_ONLY.fullmatch(x)), None)
    quoted = re.search(r"[“\"]([^”\"]{12,300}?)[,.]?[”\"]", raw)
    if quoted and len(quoted.group(1).split()) >= 3:
        title, rest, authors_text = quoted.group(1), raw[quoted.end():], raw[:quoted.start()]
        year = paren.group(1) if paren else bare[0].group(1) if bare else None
    elif paren and len(raw[paren.end():].lstrip(" .,:;)")) >= 12:
        parts = SENTENCE.split(raw[paren.end():].lstrip(" .,:;)"), 1)
        title, rest, authors_text = parts[0], parts[1] if len(parts) > 1 else "", raw[:paren.start()]
        year = paren.group(1)
    elif year_only is not None and year_only + 1 < len(sents):
        title, rest = sents[year_only + 1], " ".join(sents[year_only + 2:])
        authors_text, year = " ".join(sents[:year_only]), YEAR_ONLY.fullmatch(sents[year_only]).group(1)
    else:  # the year comes after the title: authors are the first sentence, the title the second
        authors_text = sents[0] if len(sents) > 1 else ""
        title, rest = (sents[1], " ".join(sents[2:])) if len(sents) > 1 else (sents[0] if sents else "", "")
        year = paren.group(1) if paren else bare[-1].group(1) if bare else None
    title = TRAILING_DATE.sub("", title.strip(" .,")).strip(" .,")
    if re.match(r"(URL|doi|https?:|arXiv)\b", title, re.I):
        title = ""
    pairs = re.findall(rf"([{UP}][\w'’\-]+(?:\s[\w'’\-]+){{0,2}}),\s+((?:[{UP}]\.[\s\-]?)+)", authors_text)
    if pairs:
        authors = [f"{ini.strip()} {sur}" for sur, ini in pairs]
    else:
        authors = [a.strip(" .") for a in re.split(r",\s*|\s+and\s+|\s*&\s*", authors_text) if len(a.strip(" .")) > 2]
    url = re.search(r"https?://[^\s<>\"]+", raw)
    venue = re.sub(r"^In:?\s+", "", rest.strip(" .,"))[:150]
    return {"raw": raw, "ids": ids, "year": int(year) if year else None, "title": title, "authors": authors[:12],
            "url": url.group(0).rstrip(".,;)") if url else None, "venue": venue}


# ---------- reference matching ----------

def accept(found_title, ref, year=None):
    """A matched record must have its title inside the reference text (or equal the parsed title)."""
    nt = normalize_title(found_title or "")
    if len(nt) < 12:
        return False
    if ref["year"] and year and abs(int(year) - ref["year"]) > 6:
        return False
    inside = len(nt.split()) >= 3 and f" {nt} " in f" {normalize_title(ref['raw'])} "
    return inside or titles_match(nt, normalize_title(ref["title"]))


def crossref_match(ref):
    msg = http_json("https://api.crossref.org/works", {"query.bibliographic": ref["raw"][:500], "rows": 3,
                                                      "select": CROSSREF_SELECT}, retries=2)["message"]
    for it in msg["items"]:
        year = (_date(it.get("issued"), it.get("created")) or "0")[:4]
        if accept(" ".join(it.get("title") or []), ref, year):
            return it
    return None


def openalex_search(ref, budget):
    q = " ".join(re.sub(r"[^\w\s]", " ", ref["title"]).split())
    data = openalex("works", {"filter": f"title.search:{q}", "per-page": 5, "select": WORK_SELECT}, budget)
    for w in data["results"]:
        if accept(w.get("title"), ref, w.get("publication_year")):
            return w
    return None


def note(stats, msg):
    print(msg, file=sys.stderr)
    stats["errors"].append(msg)


def resolve(refs, budget, stats):
    """Turn parsed PDF references into records: by ID through OpenAlex and arXiv, else through Crossref and
    an OpenAlex title search. Unmatched references keep their parsed fields (resolved_by "none")."""
    by_doi = {}
    for r in refs:
        dois = [i[4:] for i in r["ids"] if i.startswith("doi:")]
        dois += [f"10.48550/arxiv.{i[6:]}" for i in r["ids"] if i.startswith("arxiv:")]
        dois += [f"10.2139/ssrn.{i[5:]}" for i in r["ids"] if i.startswith("ssrn:")]
        r["dois"] = [d.lower() for d in dois]
    try:
        by_doi = openalex_by_dois({d for r in refs for d in r["dois"]}, budget)
    except Exception as e:
        note(stats, f"openalex lookup by ID stopped: {e}")
    for r in refs:
        w = next((by_doi[d] for d in r["dois"] if d in by_doi), None)
        if w:
            r["record"] = record_from_work(w, "openalex")
    for r in refs:  # DOIs OpenAlex lacks (often recent SSRN papers): Crossref, which registers them
        for d in r["dois"] if "record" not in r else []:
            if d.startswith("10.48550/"):
                continue
            try:
                r["record"] = record_from_crossref(
                    http_json(f"https://api.crossref.org/works/{urllib.parse.quote(d, safe='/:')}", retries=2)["message"])
                break
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    note(stats, f"crossref lookup of {d} failed: {e}")
            except Exception as e:
                note(stats, f"crossref lookup of {d} failed: {e}")
            finally:
                time.sleep(0.2)
    todo = {i[6:]: r for r in refs if "record" not in r for i in r["ids"] if i.startswith("arxiv:")}
    if todo:
        try:
            for aid, rec in arxiv_records(todo).items():
                todo[aid]["record"] = rec
        except Exception as e:
            note(stats, f"arxiv lookup stopped: {e}")
    hits = {}
    for r in refs:  # without an ID, or with one no database knows (often mangled by line breaks)
        if "record" in r or len(r["title"].split()) < 2:
            continue
        try:
            it = crossref_match(r)
        except Exception as e:
            note(stats, f"crossref matching stopped: {e}")
            break
        if it:
            hits[it["DOI"].lower()] = (r, it)
        time.sleep(0.2)
    if hits:
        try:
            works = openalex_by_dois(hits, budget)
        except Exception as e:
            note(stats, f"openalex lookup of crossref matches stopped: {e}")
            works = {}
        for doi, (r, it) in hits.items():
            r["record"] = record_from_work(works[doi], "crossref+openalex") if doi in works else record_from_crossref(it)
    for r in refs:
        if "record" in r or len(r["title"].split()) < 3:
            continue
        if budget.stopped or budget.searches >= budget.max_searches:
            stats["openalex_searches_skipped"] = stats.get("openalex_searches_skipped", 0) + 1
            continue
        try:
            budget.searches += 1
            w = openalex_search(r, budget)
        except Exception as e:
            budget.stopped = str(e)
            note(stats, f"openalex title search stopped: {e}")
            continue
        if w:
            r["record"] = record_from_work(w, "openalex search")
        time.sleep(0.5)
    for r in refs:
        if "record" not in r:
            r["record"] = record_from_reference(r)


def record_from_reference(r):
    """An unmatched reference as a candidate: parsed title, authors and year, plus the raw text for the screener."""
    url = r["url"] or "https://scholar.google.com/scholar?q=" + urllib.parse.quote(f'"{r["title"]}"')
    return {"source": "reference", "title": r["title"], "authors": r["authors"], "date": str(r["year"] or ""),
            "venue": r["venue"], "url": url, "abstract": "", "ids": set(r["ids"]), "citations": None,
            "type": None, "resolved_by": "none"}


def sweep_score(c, cfg, rank_res):
    """Order only, never a gate: model terms, marketing venue, a method term in the title, and how many swept
    papers cite the reference. fetch_candidates.score() adds 5 for journals, which says little here."""
    llm_re, genai_re, venue_re, title_re = rank_res
    text = f"{c['title']} {c['abstract']} {c.get('reference', '')}"
    s = score(c, cfg, llm_re) - (5 if c["source"] == "journal" else 0)
    s += 4 if llm_re.search(text) or genai_re.search(text) else 0
    s += 3 if venue_re.search(f"{c['venue']} {c.get('reference', '')}") else 0
    s += 2 if title_re.search(c["title"]) else 0
    return s + 3 * (len(c["cited_by"]) - 1)


# ---------- main ----------

def gather_sources(args, history):
    sources, since = [], None
    for a in args.sources:
        sources.append(source_from_arg(a))
    if args.since_commit or args.since or not sources:
        if args.since_commit:
            base, since = args.since_commit, git("show", "-s", "--format=%cs", args.since_commit).stdout.strip()
        else:
            since = args.since or history["last_scan"]
            if not since:
                sys.exit("no earlier scan in scan/proposals: pass --since, --since-commit or sources")
            base = base_commit_before(since)
        for e in added_entries(base):
            sources.append({"label": e["title"], "ids": e["ids"], "pdf": None, "url": e["url"], "title": e["title"]})
    return sources, since


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sources", nargs="*", help="DOI, arXiv ID, SSRN ID (ssrn:123), PDF path or URL")
    ap.add_argument("--since", help="sweep README entries added since this date (YYYY-MM-DD)")
    ap.add_argument("--since-commit", help="sweep README entries added since this commit")
    ap.add_argument("--append", action="store_true", help="add to the existing candidates file (weekly scan)")
    ap.add_argument("--out", default=str(WORK_DIR / "candidates.json"))
    ap.add_argument("--max-screen", type=int)
    ap.add_argument("--min-year", type=int)
    ap.add_argument("--max-searches", type=int, help="cap on OpenAlex title searches (they cost the most)")
    ap.add_argument("--no-git-fetch", action="store_true", help="do not fetch remote scan/* branches")
    args = ap.parse_args()

    cfg = load_config()
    rcfg = cfg.get("reference_sweep", {})
    min_year = args.min_year or rcfg.get("min_year", 2018)
    budget = Budget(args.max_searches if args.max_searches is not None else rcfg.get("max_openalex_searches", 20))
    llm_re = re.compile(cfg["llm_regex"], re.I)
    files = collection_files()
    docs = scan_history(fetch_remote=not args.no_git_fetch)
    history = history_index(docs)
    queued = {"ids": set(), "titles": set()}  # deferred by an earlier scan: fetch_candidates.py carries them in
    for doc in docs.values():
        for c in doc.get("deferred", []):
            queued["ids"] |= set(c.get("ids", []))
            queued["titles"].add(normalize_title(c["title"]))
    existing = None
    if args.append:
        existing = json.loads(Path(args.out).read_text())
        for c in existing["candidates"] + existing.get("over_cap", []):
            queued["ids"] |= set(c.get("ids", []))
            queued["titles"].add(normalize_title(c["title"]))

    sources, since = gather_sources(args, history)
    stats = {"sources": len(sources), "via_openalex": 0, "via_pdf": 0, "no_references": 0, "references": 0,
             "known": 0, "too_old": 0, "already_screened": 0, "already_queued": 0, "not_a_paper": 0,
             "unparsed": 0, "candidates": 0, "errors": []}
    report, pool = [], {}  # pool: key -> record, merged across sources

    def key_of(rec):
        return next((i for i in sorted(rec["ids"]) if not i.startswith("openalex:")), None) or normalize_title(rec["title"])

    def triage(rec, src_label, entry, raw_norm=None):
        nt = normalize_title(rec["title"])
        ids = set(rec["ids"])
        where = where_known(ids, nt, files, raw_norm)
        if where:
            entry["known"].append(f"{rec['title']} ({where})")
            stats["known"] += 1
            return
        year = int((rec.get("date") or "0")[:4] or 0)
        if year and year < min_year:
            stats["too_old"] += 1
            return
        if rec.get("type") in NOT_PAPERS:
            stats["not_a_paper"] += 1
            return
        if nt and is_known(ids, nt, history):
            entry["screened"].append(rec["title"])
            stats["already_screened"] += 1
            return
        if nt and is_known(ids, nt, queued):
            stats["already_queued"] += 1
            return
        k = key_of(rec)
        match = pool.get(k) or next((p for p in pool.values() if set(p["ids"]) & ids or
                                     (nt and titles_match(nt, normalize_title(p["title"])))), None)
        if match:
            if src_label not in match["cited_by"]:
                match["cited_by"].append(src_label)
            match["ids"] = set(match["ids"]) | ids
        else:
            rec["cited_by"] = [src_label]
            pool[k] = rec
        entry["candidates"].append(rec["title"])

    for src in sources:
        entry = {"source": src["label"], "method": None, "references": 0, "known": [], "screened": [],
                 "candidates": [], "note": ""}
        report.append(entry)
        work = None
        try:
            work = source_work(src, budget) if src["ids"] or src.get("title") else None
        except Exception as e:
            note(stats, f"openalex source lookup failed for {src['label']}: {e}")
        if work:
            src["ids"] = src["ids"] | {i for i in work_ids(work) if i.startswith("arxiv:")}
        if work and work.get("referenced_works"):
            entry["method"] = "openalex"
            stats["via_openalex"] += 1
            try:
                refs = openalex_by_ids(work["referenced_works"], budget)
            except Exception as e:
                note(stats, f"openalex reference lookup failed for {src['label']}: {e}")
                refs = []
            entry["references"] = len(work["referenced_works"])
            stats["references"] += len(work["referenced_works"])
            for w in refs:
                if w.get("title"):
                    triage(record_from_work(w, "openalex"), src["label"], entry)
            continue
        urls, blocked = pdf_urls(src, work)
        text, errors = None, []
        for u in urls:
            try:
                text = pdf_text(fetch_pdf(u))
                entry["method"] = f"pdf ({u})"
                break
            except Exception as e:
                errors.append(f"{u}: {e}")
        if not text:
            stats["no_references"] += 1
            entry["method"] = "none"
            ssrn = any(i.startswith("ssrn:") for i in src["ids"] | (work_ids(work) if work else set()))
            entry["note"] = "; ".join(errors) or "OpenAlex lists no references and no PDF was found"
            if blocked or ssrn:
                entry["note"] += ("; SSRN PDFs are not fetched (Cloudflare check): download the PDF and run "
                                  "this script on its path")
            continue
        stats["via_pdf"] += 1
        parsed = list({normalize_title(p["title"]) or p["raw"]: p for p in
                       map(parse_reference, split_references(reference_lines(text)))}.values())
        entry["references"] = len(parsed)
        stats["references"] += len(parsed)
        if not parsed:
            entry["note"] = "no reference list found in the PDF text"
        todo = []
        for r in parsed:  # local checks first, so only plausible candidates cost API calls
            raw_norm = normalize_title(r["raw"])
            where = where_known(r["ids"], normalize_title(r["title"]), files, raw_norm)
            if where:
                entry["known"].append(f"{r['title']} ({where})")
                stats["known"] += 1
            elif not r["year"] or not r["title"]:
                stats["unparsed"] += 1
            elif r["year"] < min_year:
                stats["too_old"] += 1
            else:
                todo.append(r)
        resolve(todo, budget, stats)
        for r in todo:
            if r["record"]["resolved_by"] == "none":
                r["record"]["reference"] = r["raw"]  # what the screener sees in place of an abstract
            triage(r["record"], src["label"], entry, normalize_title(r["raw"]))

    cands = list(pool.values())
    need = [c for c in cands if not c["abstract"] and any(i.startswith("doi:") for i in c["ids"])]
    if need:
        try:
            s2_fill(need)
        except Exception as e:
            note(stats, f"semantic scholar abstract fill stopped: {e}")
        for c in need:
            if c["abstract"]:
                c.setdefault("abstract_source", "semantic_scholar")
    rank_res = (llm_re, re.compile(cfg["genai_regex"], re.I),
                re.compile(cfg["journal_rule"]["marketing_pattern"], re.I),
                re.compile(rcfg.get("rank_title_regex", r"$^"), re.I))
    for c in cands:
        c["ids"] = sorted(c["ids"])
        c["norm_title"] = normalize_title(c["title"])
        c["versions"] = [{k: c[k] for k in ("source", "venue", "url", "date")}]
        c["found_via"] = "reference_sweep"
        c["prefilter_score"] = sweep_score(c, cfg, rank_res)
        c.pop("type", None)
    cands.sort(key=lambda c: (-c["prefilter_score"], -int((c["date"] or "0")[:4] or 0), c["title"]))
    stats.update(candidates=len(cands), resolved={how: sum(c["resolved_by"] == how for c in cands) for how in
                                                  sorted({c["resolved_by"] for c in cands})},
                 openalex_requests=budget.requests, openalex_searches=budget.searches)

    today = dt.date.today().isoformat()
    if existing:
        # The sweep has its own screening cap, so it never displaces keyword candidates. Sweep candidates an
        # earlier scan deferred (fetch_candidates.py carries them in first) count against the sweep's cap, and
        # the keyword candidates get back the slots they held.
        doc = existing
        is_sweep = lambda c: c.get("found_via") == "reference_sweep"
        before = doc["candidates"] + doc.get("over_cap", [])
        keyword, carried = [c for c in before if not is_sweep(c)], [c for c in before if is_sweep(c)]
        slots = len(doc["candidates"])
        cap = args.max_screen if args.max_screen is not None else rcfg.get("max_screen", 60)
        sweep = carried + cands
        doc["candidates"] = keyword[:slots] + sweep[:cap]
        doc["over_cap"] = keyword[slots:] + sweep[cap:]  # build_proposals.py stores these as "deferred"
        screened, over = sweep[:cap], sweep[cap:]
        stats["carried_over"] = len(carried)
    else:  # a one-off run screens everything unless --max-screen says otherwise
        cap = args.max_screen if args.max_screen is not None else len(cands)
        screened, over = cands[:cap], cands[cap:]
        doc = {"scan_date": today, "window": [since or today, today], "stats": {},
               "candidates": screened, "over_cap": over}
    for i, c in enumerate(doc["candidates"], 1):
        c["cid"] = f"C{i:03d}"
    for c in doc["over_cap"]:
        c.pop("cid", None)
    stats.update(to_screen=len(screened), over_cap=len(over))
    doc["stats"]["fetched_references"] = stats["references"]
    doc["stats"]["reference_sweep"] = stats
    doc["stats"]["to_screen"] = len(doc["candidates"])
    doc["stats"]["over_cap"] = len(doc["over_cap"])
    doc["reference_sweep"] = report
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(doc, ensure_ascii=False, indent=1))

    lines = [f"# Reference sweep {today}", ""]
    for e in report:
        lines += [f"## {e['source']}", "",
                  f"- Method: {e['method']} · references: {e['references']} · in the collection: {len(e['known'])}"
                  f" · screened before: {len(e['screened'])} · new candidates: {len(e['candidates'])}"]
        if e["note"]:
            lines.append(f"- Note: {e['note']}")
        if e["known"]:
            lines += ["", "Already in the collection:", ""] + [f"- {t}" for t in e["known"]]
        if e["candidates"]:
            lines += ["", "New candidates:", ""] + [f"- {t}" for t in e["candidates"]]
        lines.append("")
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines))
    print("\n".join(lines), file=sys.stderr)
    cids = f"{screened[0]['cid']}–{screened[-1]['cid']}" if screened else ""
    json.dump({"out": args.out, "report": str(REPORT.relative_to(ROOT)), "cids": cids,
               "total_to_screen": len(doc["candidates"]),
               **{k: v for k, v in stats.items() if k != "errors"}, "errors": stats["errors"]}, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main()
