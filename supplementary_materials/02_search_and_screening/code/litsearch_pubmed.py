"""
Literature search pipeline for the age-fairness-in-NLP systematic review.

Pulls candidate records from four sources (dblp exists but is not wired
into any strand below -- see STRAND_SOURCES):
  - PubMed (E-utilities)         -> best for Strand B (biomedical/clinical NLP)
  - arXiv API                    -> recent preprints, all strands
  - Semantic Scholar bulk search -> ACL Anthology coverage + general NLP/ML
  - OpenAlex                     -> broad umbrella across journals/arXiv/proceedings

Usage:
    pip install requests
    python literature_search_pipeline.py --strand all --email [REDACTED_EMAIL]

    # print the rendered per-source query strings without calling any API:
    python literature_search_pipeline.py --strand all --dry-run

Output:
    raw_<source>.csv      one file per source, before deduplication
    combined_raw.csv      everything stacked together
    combined_deduped.csv  after DOI + fuzzy-title deduplication

Edit STRAND_QUERY_GROUPS below to change what gets searched. Each strand is
a list of "AND groups"; within a group, terms are OR'd; groups are AND'd
together. Use a trailing "*" for a wildcard/stem (e.g. "bias*", "fair*").
Multi-word terms are treated as exact phrases automatically.

IMPORTANT -- read before editing queries:
Not every API speaks real boolean logic or wildcards. This script renders
each strand's query differently per source so you get equivalent-as-possible
results everywhere, rather than pasting one string into five APIs:

  - PubMed:      native AND/OR + native right-hand wildcard truncation.
                 Multi-word wildcard terms (e.g. "language model*") are
                 expanded into explicit phrase alternatives rather than
                 relying on undocumented truncation-inside-quotes behavior.
  - arXiv:       native AND/OR/ANDNOT + field prefixes + phrase quotes,
                 but NO wildcard support at all. Every wildcarded term is
                 expanded into an explicit OR-list of literal forms.
  - Sem. Scholar: switched from /paper/search (plain relevance ranking,
                 no boolean, no wildcards) to /paper/search/bulk, which
                 supports "+" (required/AND), "|" (OR), "-" (NOT), parens,
                 and native suffix wildcards on single words. Multi-word
                 wildcard terms are still expanded explicitly, since
                 wildcard-inside-phrase isn't part of its documented syntax.
  - OpenAlex:    supports AND/OR/NOT (must be UPPERCASE) and parens, but
                 the docs are inconsistent about wildcard support (one page
                 says "*" is stripped/ignored, another says it works), so
                 wildcarded terms are expanded explicitly here too, to avoid
                 depending on undocumented behavior.
  - dblp:        no boolean support at all in its search API. It isn't
                 wired into any strand below; if you want it, you'll need
                 to pick a single representative keyword string per strand.

Because wildcard expansion is manual, WILDCARD_EXPANSIONS below is the
single source of truth for what each "term*" expands to. Check it before
relying on results -- it's a reasonable but not exhaustive guess at word
forms (e.g. "discrim*" expands to discrimination/discriminatory/
discriminate/discriminating; add more forms there if you want broader
recall).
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
# EDIT ME: structured boolean queries per strand
#   Each strand = list of AND-groups. Within a group, terms are OR'd.
#   Use a trailing "*" for a wildcard/stem term.
# ---------------------------------------------------------------------------
STRAND_QUERY_GROUPS = {
    "A": [  # general NLP fairness treatment of age
        ["NLP", "natural language processing", "language model*", "LLM*",
         "text classification"],
        ["bias*", "fair*", "stereotyp*", "discrim*", "debias*"],
        ["age", "ageism", "older adult*", "elderly", "geriatric",
         "generational"],
    ],
    "B": [  # biomedical NLP where age is clinically load-bearing
        ["clinical NLP", "biomedical NLP", "electronic health record*",
         "EHR*", "clinical text", "clinical notes"],
        ["age", "geriatric", "pediatric", "age-specific", "subgroup*"],
        ["evidence synthesis", "treatment recommendation*",
         "risk prediction", "clinical guideline*", "fidelity"],
    ],
    "C": [  # counterfactual fairness methodology
        ["counterfactual fairness", "counterfactual*"],
        ["limit*", "critique*", "challeng*", "flashpoint*",
         "continuous attribute*", "continuous variable*"],
    ],
}

# Manual expansions for every wildcarded term used above. Extend freely --
# this is what stands in for real stemming/truncation on APIs that don't
# support it (arXiv, OpenAlex) or don't support it mid-phrase (PubMed, S2).
WILDCARD_EXPANSIONS = {
    "language model*": ["language model", "language models"],
    "LLM*": ["LLM", "LLMs"],
    "bias*": ["bias", "biased", "biases"],
    "fair*": ["fair", "fairness"],
    "stereotyp*": ["stereotype", "stereotypes", "stereotyping",
                   "stereotypical"],
    "discrim*": ["discrimination", "discriminatory", "discriminate",
                 "discriminating"],
    "debias*": ["debias", "debiasing", "debiased"],
    "older adult*": ["older adult", "older adults"],
    "electronic health record*": ["electronic health record",
                                   "electronic health records"],
    "EHR*": ["EHR", "EHRs"],
    "subgroup*": ["subgroup", "subgroups"],
    "treatment recommendation*": ["treatment recommendation",
                                   "treatment recommendations"],
    "clinical guideline*": ["clinical guideline", "clinical guidelines"],
    "counterfactual*": ["counterfactual", "counterfactuals"],
    "limit*": ["limitation", "limitations", "limits", "limiting"],
    "critique*": ["critique", "critiques", "critiquing", "critiqued"],
    "challeng*": ["challenge", "challenges", "challenging", "challenged"],
    "flashpoint*": ["flashpoint", "flashpoints"],
    "continuous attribute*": ["continuous attribute", "continuous attributes"],
    "continuous variable*": ["continuous variable", "continuous variables"],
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
# Query rendering: turn STRAND_QUERY_GROUPS into the right syntax per source
# ---------------------------------------------------------------------------
def _is_phrase(term):
    # treat hyphenated words (e.g. "age-specific") as phrases too, since
    # query-string parsers (OpenAlex/S2 bulk) can otherwise tokenize on
    # the hyphen or misread a bare "-" as a NOT operator
    stripped = term.rstrip("*")
    return " " in stripped or "-" in stripped


def _expand(term):
    """Return list of literal alternatives for a term. Non-wildcard terms
    just return themselves as a single-item list."""
    if term in WILDCARD_EXPANSIONS:
        return WILDCARD_EXPANSIONS[term]
    if term.endswith("*") and " " not in term:
        # single-word wildcard with no manual entry -- leave as a bare
        # stem for sources with native wildcard support; callers that
        # need it expanded (arXiv/OpenAlex) should add an entry above.
        return [term]
    return [term]


def render_pubmed_query(groups):
    """PubMed: native AND/OR, native right-hand truncation on single words."""
    parts = []
    for group in groups:
        terms = []
        for term in group:
            if term.endswith("*") and " " not in term:
                terms.append(term)  # native truncation, e.g. bias*
            elif term.endswith("*"):
                for alt in _expand(term):
                    terms.append(f'"{alt}"')
            elif _is_phrase(term):
                terms.append(f'"{term}"')
            else:
                terms.append(term)
        parts.append("(" + " OR ".join(terms) + ")")
    return " AND ".join(parts)


def render_arxiv_query(groups):
    """arXiv: AND/OR/ANDNOT + field prefixes + phrase quotes, no wildcards."""
    parts = []
    for group in groups:
        terms = []
        for term in group:
            alts = _expand(term.rstrip("*")) if term.endswith("*") and term not in WILDCARD_EXPANSIONS and " " not in term else _expand(term)
            for alt in alts:
                if _is_phrase(alt):
                    terms.append(f'all:"{alt}"')
                else:
                    terms.append(f"all:{alt}")
        parts.append("(" + " OR ".join(terms) + ")")
    return " AND ".join(parts)


def render_s2_bulk_query(groups):
    """Semantic Scholar /paper/search/bulk: '+' required, '|' OR, parens.
    Native suffix wildcard works for single words; multi-word wildcards
    are expanded explicitly."""
    group_strs = []
    for group in groups:
        terms = []
        for term in group:
            if term.endswith("*") and " " not in term:
                terms.append(term)  # native prefix/suffix wildcard, e.g. bias*
            elif term.endswith("*"):
                for alt in _expand(term):
                    terms.append(f'"{alt}"')
            elif _is_phrase(term):
                terms.append(f'"{term}"')
            else:
                terms.append(term)
        group_strs.append("(" + "|".join(terms) + ")")
    # prefix every group with '+' so all groups are required (AND)
    return " ".join(f"+{g}" for g in group_strs)


def render_openalex_query(groups):
    """OpenAlex: AND/OR/NOT must be uppercase; wildcard support is
    inconsistent across their own docs, so expand wildcards explicitly."""
    parts = []
    for group in groups:
        terms = []
        for term in group:
            for alt in _expand(term):
                if _is_phrase(alt):
                    terms.append(f'"{alt}"')
                else:
                    terms.append(alt)
        parts.append("(" + " OR ".join(terms) + ")")
    return " AND ".join(parts)


def render_all_queries(strand):
    groups = STRAND_QUERY_GROUPS[strand]
    return {
        "pubmed": render_pubmed_query(groups),
        "arxiv": render_arxiv_query(groups),
        "semantic_scholar": render_s2_bulk_query(groups),
        "openalex": render_openalex_query(groups),
    }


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
def search_pubmed(query, strand, retmax=200, email=None):
    print(f"  [pubmed] {query!r}")
    esearch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    params = {"db": "pubmed", "term": query, "retmax": retmax, "retmode": "json"}
    if email:
        params["email"] = email
    resp = safe_get(esearch_url, params=params)
    if resp is None:
        return []
    esearch_json = resp.json()
    ids = esearch_json.get("esearchresult", {}).get("idlist", [])

    # Print PubMed's own interpretation of the query, so you can sanity
    # check how AND/OR/truncation actually got parsed.
    translation = esearch_json.get("esearchresult", {}).get(
        "querytranslation", "")
    if translation:
        print(f"  [pubmed] translated as: {translation}")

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
def search_arxiv(query, strand, max_results=200):
    print(f"  [arxiv] {query!r}")
    url = "http://export.arxiv.org/api/query"
    # query is already fully rendered with all:/AND/OR by render_arxiv_query,
    # so it's passed through as search_query verbatim (no "all:" wrapping
    # here, unlike the old free-text version).
    params = {"search_query": query, "start": 0, "max_results": max_results}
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
# Semantic Scholar Graph API -- bulk search endpoint (supports boolean query
# syntax: "+" required/AND, "|" OR, "-" NOT, quotes for phrases, "*" suffix
# wildcard on single words, parens for grouping). Paginates via token.
# ---------------------------------------------------------------------------
def search_semantic_scholar(query, strand, limit=1000):
    print(f"  [semantic_scholar] {query!r}")
    url = "https://api.semanticscholar.org/graph/v1/paper/search/bulk"
    params = {
        "query": query,
        "fields": "title,abstract,year,venue,authors,externalIds,url",
    }
    records = []
    token = None
    while True:
        if token:
            params["token"] = token
        resp = safe_get(url, params=params)
        if resp is None:
            break
        data = resp.json()
        for p in data.get("data", []) or []:
            authors = "; ".join(
                a.get("name", "") for a in p.get("authors", []) or [])
            doi = (p.get("externalIds") or {}).get("DOI", "") or ""
            records.append(record(
                p.get("title", ""), authors, p.get("year", ""),
                p.get("venue", ""), p.get("abstract", "") or "", doi,
                p.get("url", ""), "semantic_scholar", strand, query,
            ))
        token = data.get("token")
        if not token or len(records) >= limit:
            break
        time.sleep(REQUEST_DELAY)
    return records[:limit]


# ---------------------------------------------------------------------------
# dblp API (no abstracts, no boolean query support -- not wired into any
# strand by default; kept here in case you want to add it for FAccT
# proceedings with a single representative keyword string per strand)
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


def search_openalex(query, strand, per_page=200, email=None):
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

    buckets = {}
    for r in stage1:
        norm = normalize_title(r["title"])
        key = norm.split(" ")[0] if norm else ""
        buckets.setdefault(key, []).append((norm, r))

    deduped = []
    for bucket in buckets.values():
        kept = []
        for norm, r in bucket:
            is_dup = False
            for slot in kept:
                k_norm, k_rec = slot
                if SequenceMatcher(None, norm, k_norm).ratio() > title_threshold:
                    k_rec["source"] += f"; {r['source']}"
                    if r["doi"] and not k_rec["doi"]:
                        k_rec["doi"] = r["doi"]
                    if len(r["abstract"]) > len(k_rec["abstract"]):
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
    parser.add_argument("--max-per-query", type=int, default=200)
    parser.add_argument("--delay", type=float, default=REQUEST_DELAY,
                         help="seconds between API calls")
    parser.add_argument("--email", default='[REDACTED_EMAIL]',
                         help="contact email, used for PubMed/OpenAlex polite pool")
    parser.add_argument("--out-prefix", default="")
    parser.add_argument("--dry-run", action="store_true",
                         help="print rendered per-source queries and exit, "
                              "without calling any API")
    args = parser.parse_args()
    REQUEST_DELAY = args.delay

    strands = ["A", "B", "C"] if args.strand == "all" else [args.strand]

    if args.dry_run:
        for strand in strands:
            print(f"\n=== Strand {strand} ===")
            for source_name, q in render_all_queries(strand).items():
                if source_name in STRAND_SOURCES[strand]:
                    print(f"  [{source_name}] {q}")
        return

    all_records = []
    by_source = {}

    for strand in strands:
        print(f"\n=== Strand {strand} ===")
        rendered = render_all_queries(strand)
        for source_name in STRAND_SOURCES[strand]:
            query = rendered[source_name]
            func = SOURCE_FUNCS[source_name]
            kwargs = {}
            if source_name in ("pubmed", "openalex"):
                kwargs["email"] = args.email
            if source_name == "pubmed":
                kwargs["retmax"] = args.max_per_query
            elif source_name == "arxiv":
                kwargs["max_results"] = args.max_per_query
            elif source_name == "semantic_scholar":
                kwargs["limit"] = args.max_per_query
            elif source_name == "openalex":
                kwargs["per_page"] = args.max_per_query
            try:
                results = func(query, strand, **kwargs)
            except Exception as e:
                print(f"  [warn] {source_name} query failed: {e}",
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