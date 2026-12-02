"""
Literature search pipeline for the age-fairness-in-NLP systematic review.

Pulls candidate records from five sources:
  - PubMed (E-utilities)      -> best for Strand B (biomedical/clinical NLP)
  - arXiv API                 -> recent preprints, all strands
  - Semantic Scholar Graph API -> ACL Anthology coverage + general NLP/ML, Strands A/C
  - dblp API                  -> conference proceedings incl. FAccT (no abstracts;
                                  enriched via Semantic Scholar title lookup)
  - OpenAlex                  -> broad umbrella across journals/arXiv/most proceedings

Usage:
    pip install requests
    python literature_search_pipeline.py --strand all --email [REDACTED_EMAIL]

Output:
    raw_<source>.csv   one file per source, before deduplication
    combined_raw.csv   everything stacked together
    combined_deduped.csv  after DOI + fuzzy-title deduplication

Edit the STRAND_KEYWORDS dict below to change what gets searched.
"""

import argparse
import csv
import re
import time
import sys
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher

import requests

# ---------------------------------------------------------------------------
# EDIT ME: keyword lists per strand
# ---------------------------------------------------------------------------
STRAND_KEYWORDS = {
    "A": [  # general NLP fairness treatment of age
        "age bias NLP",
        "ageism language models",
        "age fairness NLP",
        "protected attribute age text",
        "demographic bias age classifier",
    ],
    "B": [  # biomedical NLP where age is clinically load-bearing
        "clinical NLP age",
        "biomedical NLP age",
        "electronic health records age fairness",
        "age-specific clinical language model",
        "geriatric NLP",
        "evidence synthesis age representation",
    ],
    "C": [  # counterfactual fairness methodology
        "counterfactual fairness NLP",
        "counterfactual fairness limitations",
        "counterfactual fairness continuous attribute",
    ],
}

# which sources to query for each strand
STRAND_SOURCES = {
    "A": ["semantic_scholar", "arxiv", "openalex"],
    "B": ["pubmed", "semantic_scholar", "arxiv"],
    "C": ["arxiv", "semantic_scholar"],
}

REQUEST_DELAY = 1.0  # seconds between API calls, be polite
FIELDNAMES = ["title", "authors", "year", "venue", "abstract", "doi", "url",
              "source", "strand", "query"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def normalize_title(title):
    """Lowercase, strip punctuation/whitespace for fuzzy matching."""
    if not title:
        return ""
    t = title.lower()
    t = re.sub(r"[^a-z0-9\s]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def safe_get(url, params=None, headers=None, timeout=30):
    try:
        resp = requests.get(url, params=params, headers=headers, timeout=timeout)
        resp.raise_for_status()
        return resp
    except requests.exceptions.RequestException as e:
        print(f"  [warn] request failed: {e}", file=sys.stderr)
        return None


def record(title="", authors="", year="", venue="", abstract="", doi="",
           url="", source="", strand="", query=""):
    return {
        "title": (title or "").strip(),
        "authors": (authors or "").strip(),
        "year": str(year or "").strip(),
        "venue": (venue or "").strip(),
        "abstract": (abstract or "").strip(),
        "doi": (doi or "").strip().lower(),
        "url": (url or "").strip(),
        "source": source,
        "strand": strand,
        "query": query,
    }


# ---------------------------------------------------------------------------
# PubMed (E-utilities): esearch for PMIDs, efetch for full records
# ---------------------------------------------------------------------------
def search_pubmed(query, strand, retmax=100, email=None):
    print(f"  [pubmed] {query!r}")
    esearch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    params = {"db": "pubmed", "term": query, "retmax": retmax, "retmode": "json"}
    if email:
        params["email"] = email
    resp = safe_get(esearch_url, params=params)
    if resp is None:
        return []
    ids = resp.json().get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []

    time.sleep(REQUEST_DELAY)
    efetch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
    params = {"db": "pubmed", "id": ",".join(ids), "rettype": "abstract",
              "retmode": "xml"}
    if email:
        params["email"] = email
    resp = safe_get(efetch_url, params=params)
    if resp is None:
        return []

    records = []
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as e:
        print(f"  [warn] pubmed xml parse failed: {e}", file=sys.stderr)
        return []

    for article in root.findall(".//PubmedArticle"):
        title_el = article.find(".//ArticleTitle")
        title = "".join(title_el.itertext()) if title_el is not None else ""

        abstract_parts = [
            "".join(a.itertext()) for a in article.findall(".//AbstractText")
        ]
        abstract = " ".join(abstract_parts)

        year_el = article.find(".//PubDate/Year")
        year = year_el.text if year_el is not None else ""

        venue_el = article.find(".//Journal/Title")
        venue = venue_el.text if venue_el is not None else ""

        authors = []
        for a in article.findall(".//AuthorList/Author"):
            last = a.findtext("LastName", "")
            fore = a.findtext("ForeName", "")
            if last:
                authors.append(f"{fore} {last}".strip())
        authors_str = "; ".join(authors)

        doi = ""
        for aid in article.findall(".//ArticleId"):
            if aid.get("IdType") == "doi":
                doi = aid.text
        pmid_el = article.find(".//PMID")
        pmid = pmid_el.text if pmid_el is not None else ""
        url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else ""

        records.append(record(title, authors_str, year, venue, abstract, doi,
                               url, "pubmed", strand, query))
    return records


# ---------------------------------------------------------------------------
# arXiv API (Atom feed)
# ---------------------------------------------------------------------------
def search_arxiv(query, strand, max_results=100):
    print(f"  [arxiv] {query!r}")
    url = "http://export.arxiv.org/api/query"
    params = {"search_query": f"all:{query}", "start": 0,
              "max_results": max_results}
    resp = safe_get(url, params=params)
    if resp is None:
        return []

    ns = {"atom": "http://www.w3.org/2005/Atom",
          "arxiv": "http://arxiv.org/schemas/atom"}
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as e:
        print(f"  [warn] arxiv xml parse failed: {e}", file=sys.stderr)
        return []

    records = []
    for entry in root.findall("atom:entry", ns):
        title = (entry.findtext("atom:title", "", ns) or "").strip()
        title = re.sub(r"\s+", " ", title)
        abstract = (entry.findtext("atom:summary", "", ns) or "").strip()
        abstract = re.sub(r"\s+", " ", abstract)
        published = entry.findtext("atom:published", "", ns)
        year = published[:4] if published else ""
        authors = [a.findtext("atom:name", "", ns)
                   for a in entry.findall("atom:author", ns)]
        authors_str = "; ".join(a for a in authors if a)
        doi = entry.findtext("arxiv:doi", "", ns) or ""
        entry_url = entry.findtext("atom:id", "", ns) or ""

        records.append(record(title, authors_str, year, "arXiv preprint",
                               abstract, doi, entry_url, "arxiv", strand, query))
    return records


# ---------------------------------------------------------------------------
# Semantic Scholar Graph API
# ---------------------------------------------------------------------------
def search_semantic_scholar(query, strand, limit=100):
    print(f"  [semantic_scholar] {query!r}")
    url = "https://api.semanticscholar.org/graph/v1/paper/search"
    params = {
        "query": query,
        "limit": limit,
        "fields": "title,abstract,year,venue,authors,externalIds,url",
    }
    resp = safe_get(url, params=params)
    if resp is None:
        return []
    data = resp.json().get("data", [])

    records = []
    for p in data:
        authors = "; ".join(a.get("name", "") for a in p.get("authors", []) or [])
        doi = (p.get("externalIds") or {}).get("DOI", "") or ""
        records.append(record(
            p.get("title", ""), authors, p.get("year", ""),
            p.get("venue", ""), p.get("abstract", "") or "", doi,
            p.get("url", ""), "semantic_scholar", strand, query,
        ))
    return records


# ---------------------------------------------------------------------------
# dblp API (no abstracts -> enrich via Semantic Scholar title lookup)
# ---------------------------------------------------------------------------
def search_dblp(query, strand, limit=100):
    print(f"  [dblp] {query!r}")
    url = "https://dblp.org/search/publ/api"
    params = {"q": query, "format": "json", "h": limit}
    resp = safe_get(url, params=params)
    if resp is None:
        return []
    hits = resp.json().get("result", {}).get("hits", {}).get("hit", []) or []

    records = []
    for h in hits:
        info = h.get("info", {})
        title = info.get("title", "")
        year = info.get("year", "")
        venue = info.get("venue", "")
        doi = info.get("doi", "") or ""
        entry_url = info.get("url", "")

        raw_authors = info.get("authors", {}).get("author", [])
        if isinstance(raw_authors, dict):
            raw_authors = [raw_authors]
        authors_str = "; ".join(
            a.get("text", a) if isinstance(a, dict) else str(a)
            for a in raw_authors
        )

        records.append(record(title, authors_str, year, venue, "", doi,
                               entry_url, "dblp", strand, query))

    # dblp has no abstracts -- try a light enrichment pass via Semantic Scholar
    for r in records:
        if not r["title"]:
            continue
        time.sleep(REQUEST_DELAY)
        ss_url = "https://api.semanticscholar.org/graph/v1/paper/search"
        ss_params = {"query": r["title"], "limit": 1, "fields": "abstract"}
        ss_resp = safe_get(ss_url, params=ss_params)
        if ss_resp is None:
            continue
        ss_data = ss_resp.json().get("data", [])
        if ss_data:
            r["abstract"] = ss_data[0].get("abstract", "") or ""
    return records


# ---------------------------------------------------------------------------
# OpenAlex
# ---------------------------------------------------------------------------
def reconstruct_openalex_abstract(inverted_index):
    if not inverted_index:
        return ""
    positions = {}
    for word, idxs in inverted_index.items():
        for i in idxs:
            positions[i] = word
    return " ".join(positions[i] for i in sorted(positions))


def search_openalex(query, strand, per_page=100, email=None):
    print(f"  [openalex] {query!r}")
    url = "https://api.openalex.org/works"
    params = {"search": query, "per-page": per_page}
    if email:
        params["mailto"] = email
    resp = safe_get(url, params=params)
    if resp is None:
        return []
    results = resp.json().get("results", [])

    records = []
    for w in results:
        title = w.get("title", "") or w.get("display_name", "")
        year = w.get("publication_year", "")
        # venue name moved from host_venue to primary_location in newer schema
        venue = ""
        loc = w.get("primary_location") or {}
        source = loc.get("source") or {}
        venue = source.get("display_name", "") if source else ""
        if not venue:
            venue = (w.get("host_venue") or {}).get("display_name", "")
        abstract = reconstruct_openalex_abstract(w.get("abstract_inverted_index"))
        doi = (w.get("doi") or "").replace("https://doi.org/", "")
        authors = "; ".join(
            (a.get("author") or {}).get("display_name", "")
            for a in w.get("authorships", []) or []
        )
        records.append(record(title, authors, year, venue, abstract, doi,
                               w.get("id", ""), "openalex", strand, query))
    return records


# ---------------------------------------------------------------------------
# Deduplication: exact DOI match, then bucketed fuzzy title match
# ---------------------------------------------------------------------------
def deduplicate(records, title_threshold=0.93):
    """Two passes: (1) collapse exact DOI matches, (2) fuzzy-match titles
    across ALL surviving records -- including DOI-bearing ones -- since a
    preprint and its published version often carry different DOIs but the
    same title, and should still be treated as one record."""
    seen_doi = {}
    no_doi = []
    for r in records:
        if r["doi"]:
            if r["doi"] not in seen_doi:
                seen_doi[r["doi"]] = r
            else:
                seen_doi[r["doi"]]["source"] += f"; {r['source']}"
        else:
            no_doi.append(r)

    stage1 = list(seen_doi.values()) + no_doi

    # bucket by first word of normalized title to avoid full O(n^2)
    # comparison across the whole set; prefer keeping the record with
    # the longer abstract when two entries turn out to be duplicates
    buckets = {}
    for r in stage1:
        norm = normalize_title(r["title"])
        key = norm.split(" ")[0] if norm else ""
        buckets.setdefault(key, []).append((norm, r))

    deduped = []
    for bucket in buckets.values():
        kept = []  # list of [norm, record] -- record may get swapped for a richer one
        for norm, r in bucket:
            is_dup = False
            for slot in kept:
                k_norm, k_rec = slot
                if SequenceMatcher(None, norm, k_norm).ratio() > title_threshold:
                    k_rec["source"] += f"; {r['source']}"
                    if r["doi"] and not k_rec["doi"]:
                        k_rec["doi"] = r["doi"]
                    if len(r["abstract"]) > len(k_rec["abstract"]):
                        # keep richer abstract, but preserve merged source/doi
                        r["source"] = k_rec["source"]
                        if not r["doi"] and k_rec["doi"]:
                            r["doi"] = k_rec["doi"]
                        slot[1] = r
                    is_dup = True
                    break
            if not is_dup:
                kept.append([norm, r])
        deduped.extend(r for _, r in kept)

    return deduped


# ---------------------------------------------------------------------------
# CSV output
# ---------------------------------------------------------------------------
def write_csv(records, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        for r in records:
            writer.writerow(r)
    print(f"  wrote {len(records)} records -> {path}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
SOURCE_FUNCS = {
    "pubmed": search_pubmed,
    "arxiv": search_arxiv,
    "semantic_scholar": search_semantic_scholar,
    "dblp": search_dblp,
    "openalex": search_openalex,
}


def main():
    global REQUEST_DELAY
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strand", choices=["A", "B", "C", "all"], default="all")
    parser.add_argument("--max-per-query", type=int, default=100)
    parser.add_argument("--delay", type=float, default=REQUEST_DELAY,
                         help="seconds between API calls")
    parser.add_argument("--email", default='[REDACTED_EMAIL]',
                         help="contact email, used for PubMed/OpenAlex polite pool")
    parser.add_argument("--out-prefix", default="")
    args = parser.parse_args()
    REQUEST_DELAY = args.delay

    strands = ["A", "B", "C"] if args.strand == "all" else [args.strand]

    all_records = []
    by_source = {}

    for strand in strands:
        print(f"\n=== Strand {strand} ===")
        for query in STRAND_KEYWORDS[strand]:
            for source_name in STRAND_SOURCES[strand]:
                func = SOURCE_FUNCS[source_name]
                kwargs = {}
                if source_name in ("pubmed", "openalex"):
                    kwargs["email"] = args.email
                if source_name in ("pubmed", "arxiv", "semantic_scholar",
                                    "dblp", "openalex"):
                    key = ("retmax" if source_name == "pubmed"
                           else "max_results" if source_name == "arxiv"
                           else "limit" if source_name in ("semantic_scholar", "dblp")
                           else "per_page")
                    kwargs[key] = args.max_per_query
                try:
                    results = func(query, strand, **kwargs)
                except Exception as e:
                    print(f"  [warn] {source_name} query {query!r} failed: {e}",
                          file=sys.stderr)
                    results = []
                all_records.extend(results)
                by_source.setdefault(source_name, []).extend(results)
                time.sleep(REQUEST_DELAY)

    print("\n=== Writing per-source raw CSVs ===")
    for source_name, recs in by_source.items():
        write_csv(recs, f"{args.out_prefix}raw_{source_name}.csv")

    print("\n=== Writing combined raw CSV ===")
    write_csv(all_records, f"{args.out_prefix}combined_raw.csv")

    print("\n=== Deduplicating ===")
    deduped = deduplicate(all_records)
    write_csv(deduped, f"{args.out_prefix}combined_deduped.csv")

    print(f"\nDone. {len(all_records)} raw records -> {len(deduped)} after "
          f"deduplication.")


if __name__ == "__main__":
    main()