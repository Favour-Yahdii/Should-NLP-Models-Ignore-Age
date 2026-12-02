"""
Automated ACL Anthology harvester across venues and years.

Rather than hand-typing one aclanthology.org/volumes/... URL per venue-year
(the approach in the original script this was adapted from), this script:

  1. Builds the venue x year grid from VENUE_YEARS below.
  2. For each venue-year, discovers every proceedings volume actually
     published for it by scraping the ACL Anthology's own event page
     (conferences) or venue page (journals) -- rather than guessing volume
     ID patterns, which changed in 2020 (old scheme: P17-1, D19-1, N18-1...
     new scheme: 2020.acl-long, 2021.emnlp-main...) and differ across
     venues even within one scheme (ACL splits into long/short/demo/srw/
     tutorials; EMNLP/NAACL/EACL/AACL use a single "-main" volume).
  3. Scrapes each volume's paper list (title, paper URL, PDF URL).
  4. Writes one JSON file per venue-year plus a combined JSON/CSV of every
     paper found, so you can keyword-filter titles before deciding what
     to download.
  5. Optionally downloads PDFs for papers whose title matches a regex you
     supply (or everything, if you pass --download-all -- see the warning
     below).

IMPORTANT -- read before running at scale:
This is a LOT of data. ACL 2025's long-papers volume alone has 1,603
papers; across 7 venues and ~10 years you are looking at tens of
thousands of papers if you download everything. The default behavior is
metadata-only (fast, a few MB of JSON). PDF downloading is opt-in and,
by default, requires a --title-filter regex so you don't accidentally
kick off a 50,000-file download.

I was not able to test this against the live site: aclanthology.org is
not in this sandbox's allowed network domains. The volume/event page
scraping logic is based on directly-fetched real ACL Anthology HTML, but
please run --discover-only first and sanity check the output before
committing to a full run.

Usage:
    pip install requests beautifulsoup4 tqdm

    # Step 1: discover volumes + paper metadata only (fast, no PDFs)
    python acl_anthology_scraper.py --discover-only

    # Step 2: download only papers whose title matches a regex
    python acl_anthology_scraper.py --download --title-filter "bias|fair|age|stereotyp"

    # Or, if you really want everything (see warning above):
    python acl_anthology_scraper.py --download --download-all
"""

import argparse
import csv
import json
import os
import re
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

try:
    from tqdm import tqdm
except ImportError:  # tqdm is optional -- fall back to a no-op wrapper
    def tqdm(iterable, **kwargs):
        return iterable

BASE = "https://aclanthology.org"
REQUEST_DELAY = 1.0  # seconds between requests, be polite to the Anthology

# A default python-requests User-Agent gets blocked or served a stripped
# response by some sites' bot protection. Anthology doesn't require this,
# but it's cheap insurance.
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0 Safari/537.36")
}


# ---------------------------------------------------------------------------
# EDIT ME: venue -> list of years to search
# ---------------------------------------------------------------------------
FULL_RANGE = list(range(2016, 2027))  # last ~10 years; widen/narrow freely


def _minus(missing_years):
    return [y for y in FULL_RANGE if y not in missing_years]


VENUE_YEARS = {
    "aacl": [2020, 2022, 2023, 2025],              # only these years exist
    "acl": FULL_RANGE,                              # all years
    "cl": None,                                     # journal -- see below
    "eacl": _minus([2018, 2019, 2022, 2025]),
    "emnlp": _minus([2026]),                        # 2026 hasn't happened yet
    "naacl": _minus([2017, 2020, 2023, 2026]),
    "tacl": None,                                    # journal -- see below
}

# CL and TACL are journals, not annual conferences, so they don't have a
# per-year "event" page on the Anthology -- they're discovered once from
# their venue page instead (VENUE_YEARS value of None signals this).
JOURNAL_VENUES = {"cl", "tacl"}

# Volumes whose slug suffix contains any of these substrings are skipped by
# default (tutorials, student research workshops, system demos aren't
# usually in scope for a literature review). Edit freely, or pass
# --include-all-tracks to disable this filtering entirely.
DEFAULT_EXCLUDE_TRACK_SUBSTRINGS = ["tutorial", "srw", "demo"]

ILLEGAL_FILENAME_CHARS = r'\/:*?<>|'
FILENAME_TABLE = str.maketrans('', '', ILLEGAL_FILENAME_CHARS)


# ---------------------------------------------------------------------------
# Discovery: find every volume belonging to a venue-year (or a journal)
# ---------------------------------------------------------------------------
def safe_get(url, timeout=30):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        if resp.status_code != 200:
            print(f"  [warn] {resp.status_code} for {url}")
            return None
        return resp
    except requests.exceptions.RequestException as e:
        print(f"  [warn] request failed for {url}: {e}")
        return None


VOLUME_LINK_RE = re.compile(
    r"^(?:https?://aclanthology\.org)?/volumes/([^/?#]+)/?$")


def _extract_volume_links(html, debug_label=""):
    soup = BeautifulSoup(html, "html.parser")
    volumes = []
    seen = set()
    for a in soup.find_all("a", href=True):
        m = VOLUME_LINK_RE.match(a["href"].strip())
        if m:
            vol_id = m.group(1)
            if vol_id not in seen:
                seen.add(vol_id)
                volumes.append((vol_id, urljoin(BASE, a["href"])))
    if not volumes:
        # Helps diagnose silently-empty runs: is the page even the page we
        # expect, or did we get a block page / redirect / different markup?
        snippet = re.sub(r"\s+", " ", html)[:300]
        print(f"    [debug] 0 volume links parsed from {debug_label} "
              f"(page length {len(html)} chars). First 300 chars:\n"
              f"    {snippet!r}")
    return volumes


def discover_event_volumes(venue, year):
    """Conferences: scrape aclanthology.org/events/<venue>-<year>/ for every
    volume link, regardless of old vs. new ID scheme."""
    url = f"{BASE}/events/{venue}-{year}/"
    resp = safe_get(url)
    if resp is None:
        return []
    return _extract_volume_links(resp.text, debug_label=url)


def discover_journal_volumes(venue):
    """Journals (CL, TACL): scrape aclanthology.org/venues/<venue>/ once for
    every volume/issue link across all years."""
    url = f"{BASE}/venues/{venue}/"
    resp = safe_get(url)
    if resp is None:
        return []
    return _extract_volume_links(resp.text, debug_label=url)


def track_excluded(volume_id, exclude_substrings):
    suffix = volume_id.split("-", 1)[-1].lower() if "-" in volume_id else ""
    return any(sub in suffix for sub in exclude_substrings)

def scrape_paper_metadata(paper_url):
    """Scrape authors and DOI from an individual ACL Anthology paper page."""
    resp = safe_get(paper_url)
    if resp is None:
        return [], ""

    soup = BeautifulSoup(resp.text, "html.parser")

    # Authors
    authors = [
        a.get_text(strip=True)
        for a in soup.select('a[href^="/people/"]')
    ]

    # DOI
    doi = ""
    doi_link = soup.find("a", href=re.compile(r"^https?://doi\.org/"))
    if doi_link:
        doi = doi_link["href"].replace("https://doi.org/", "").replace("http://doi.org/", "")

    return authors, doi

# ---------------------------------------------------------------------------
# Scrape one volume page for its paper list
# ---------------------------------------------------------------------------
def scrape_volume(volume_id, volume_url, venue, year):
    """Read every paper entry on a volume page.

    Anchors on the title="Open PDF" tooltip (confirmed stable via the
    Anthology's own Hugo template, hugo/layouts/papers/list-entry.html)
    rather than any assumed wrapper tag/class -- the original version
    assumed a <p class="d-sm-flex"> wrapper, which is actually a <div>,
    explaining why it silently returned nothing.

    Abstracts live in a SEPARATE sibling <div id="abstract-<id>">
    immediately following the entry, where <id> is the paper's anthology
    ID with "." replaced by "--" (e.g. paper "2025.tacl-1.1" -> div id
    "abstract-2025--tacl-1--1"). Not every paper has one -- the template
    only emits it `{{ with $paper.abstract_html }}`, so missing abstracts
    are expected and left as an empty string, not an error.

    Front matter is skipped by checking whether the paper's anthology ID
    ends in ".0" (the actual convention) rather than assuming it's always
    the first entry -- TACL volumes have no front-matter entry at all,
    while ACL conference volumes do.
    """
    resp = safe_get(volume_url)
    if resp is None:
        return []
    soup = BeautifulSoup(resp.text, "html.parser")
    pdf_links = soup.find_all("a", title="Open PDF")

    papers = []
    for pdf_link in pdf_links:
        try:
            pdf_url = urljoin(BASE, pdf_link["href"])
            title_tag = pdf_link.find_next("strong")
            title_a = title_tag.find("a", href=True)
            title = title_a.get_text(strip=True)
            paper_href = title_a["href"]
            paper_url = urljoin(BASE, paper_href)
        except (AttributeError, TypeError, KeyError):
            continue

        anthology_id = paper_href.strip("/").rsplit("/", 1)[-1]
        if anthology_id.endswith(".0"):
            continue  # front-matter / whole-proceedings entry, not a paper
        
        authors, doi = scrape_paper_metadata(paper_url)
        time.sleep(REQUEST_DELAY)  # be polite; this is an extra request

        abstract = ""
        abstract_div = soup.find(
            "div", id=f"abstract-{anthology_id.replace('.', '--')}")
        if abstract_div is not None:
            body = abstract_div.find("div", class_="card-body")
            abstract = (body or abstract_div).get_text(" ", strip=True)
        

        papers.append({
            "title": title,
            "authors": authors,
            "doi": doi,
            "url": paper_url,
            "pdf_url": pdf_url,
            "abstract": abstract,
            "venue": venue,
            "year": year,
            "volume": volume_id,
        })
    return papers


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------
def download_pdf(paper, out_dir, index):
    os.makedirs(out_dir, exist_ok=True)
    fname = "{}.{}.pdf".format(index, paper["title"].translate(FILENAME_TABLE))
    fname = fname[:200]  # keep filenames sane
    fpath = os.path.join(out_dir, fname)
    if os.path.exists(fpath):
        return True
    resp = safe_get(paper["pdf_url"])
    if resp is None:
        return False
    with open(fpath, "wb") as f:
        f.write(resp.content)
    return True


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    global REQUEST_DELAY
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--venues", nargs="+", default=list(VENUE_YEARS.keys()),
                         help="subset of venues to run, e.g. --venues acl emnlp")
    parser.add_argument("--out-dir", default="acl_anthology_data",
                         help="where JSON/CSV metadata and PDFs are written")
    parser.add_argument("--include-all-tracks", action="store_true",
                         help="don't skip tutorials/srw/demo volumes")
    parser.add_argument("--discover-only", action="store_true",
                         help="only list volumes found per venue-year, no "
                              "paper scraping or downloading (fastest sanity "
                              "check)")
    parser.add_argument("--download", action="store_true",
                         help="download matching PDFs (off by default)")
    parser.add_argument("--title-filter", default=None,
                         help="regex; only download papers whose title "
                              "matches this (case-insensitive)")
    parser.add_argument("--download-all", action="store_true",
                         help="download every paper found, ignoring "
                              "--title-filter -- there is no confirmation "
                              "prompt, so make sure you mean it")
    parser.add_argument("--delay", type=float, default=REQUEST_DELAY)
    args = parser.parse_args()
    REQUEST_DELAY = args.delay

    os.makedirs(args.out_dir, exist_ok=True)
    all_papers = []

    for venue in args.venues:
        if venue not in VENUE_YEARS:
            print(f"[warn] unknown venue {venue!r}, skipping")
            continue

        print(f"\n=== {venue.upper()} ===")

        if venue in JOURNAL_VENUES:
            volumes = discover_journal_volumes(venue)
            print(f"  discovered {len(volumes)} volumes (journal, all years)")
            year_label = "all"
            time.sleep(REQUEST_DELAY)
            volume_groups = [(year_label, volumes)]
        else:
            volume_groups = []
            for year in VENUE_YEARS[venue]:
                volumes = discover_event_volumes(venue, year)
                print(f"  {venue}-{year}: {len(volumes)} volumes discovered")
                volume_groups.append((year, volumes))
                time.sleep(REQUEST_DELAY)

        for year, volumes in volume_groups:
            if not args.include_all_tracks:
                kept = [(vid, url) for vid, url in volumes
                        if not track_excluded(vid, DEFAULT_EXCLUDE_TRACK_SUBSTRINGS)]
                skipped = len(volumes) - len(kept)
                if skipped:
                    print(f"    (excluding {skipped} tutorial/srw/demo volumes)")
                volumes = kept

            if args.discover_only:
                for vid, url in volumes:
                    print(f"    - {vid}: {url}")
                continue

            year_papers = []
            for vid, url in volumes:
                papers = scrape_volume(vid, url, venue, year)
                print(f"    {vid}: {len(papers)} papers")
                year_papers.extend(papers)
                time.sleep(REQUEST_DELAY)

            all_papers.extend(year_papers)

            if year_papers:
                out_path = os.path.join(
                    args.out_dir, f"{venue}_{year}.json")
                with open(out_path, "w", encoding="utf8") as f:
                    json.dump(year_papers, f, indent=2, ensure_ascii=False)

    if args.discover_only:
        print("\nDiscover-only run complete -- no papers scraped.")
        return

    # combined metadata across every venue/year
    combined_json = os.path.join(args.out_dir, "combined_papers.json")
    with open(combined_json, "w", encoding="utf8") as f:
        json.dump(all_papers, f, indent=2, ensure_ascii=False)

    combined_csv = os.path.join(args.out_dir, "combined_papers.csv")
    with open(combined_csv, "w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(
            f, fieldnames=[
            "title",
            "authors",
            "doi",
            "url",
            "pdf_url",
            "abstract",
            "venue",
            "year",
            "volume",
            ])
        writer.writeheader()
        writer.writerows(all_papers)

    print(f"\nFound {len(all_papers)} papers total across "
          f"{len(args.venues)} venues.")
    print(f"Metadata written to {combined_json} and {combined_csv}")

    if not args.download:
        print("Skipping PDF download (pass --download to enable).")
        return

    if args.download_all:
        to_download = all_papers
    elif args.title_filter:
        pattern = re.compile(args.title_filter, re.IGNORECASE)
        to_download = [p for p in all_papers if pattern.search(p["title"])]
    else:
        print("[warn] --download was set but neither --title-filter nor "
              "--download-all was given -- refusing to download nothing "
              "or everything by accident. Pass one of them.")
        return

    print(f"\nDownloading {len(to_download)} matching PDFs "
          f"(of {len(all_papers)} total found)...")
    pdf_dir = os.path.join(args.out_dir, "pdfs")
    ok = 0
    for i, paper in enumerate(tqdm(to_download, desc="downloading")):
        if download_pdf(paper, pdf_dir, i + 1):
            ok += 1
        time.sleep(REQUEST_DELAY)
    print(f"Downloaded {ok}/{len(to_download)} PDFs to {pdf_dir}/")


if __name__ == "__main__":
    main()