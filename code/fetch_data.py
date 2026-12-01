#!/usr/bin/env python3
"""
Retrieve the quarterly U.S. House Statement of Disbursements source files.

The raw files (~1.2 GB) are intentionally NOT committed to the repository (see
.gitignore); `cleaning.ipynb` reads them from `data/` and writes the cleaned
product `data/all_disbursements.csv`. A small tracked index,
`data/SOURCE_MANIFEST.csv`, records the files (size, SHA-256) the pinned
numbers were produced from. This script is the reproducibility bridge: it
documents the sources, downloads every quarter `cleaning.ipynb` expects into
`data/`, and (re)writes the manifest.

Sources (as of December 2026)
    2010Q1-2022Q4  The per-quarter "detail" CSVs that carry BIOGUIDE_ID. house.gov
                   no longer serves these; the canonical copies are ProPublica's
                   mirror (the files the original analysis used):
                   https://projects.propublica.org/congress/assets/staffers/YYYYQ#-house-disburse-detail.csv
    2023Q1 onward  The House's quarterly "SOD DETAIL GRID" CSV, discovered by
                   scraping the Statement of Disbursements landing and archive pages:
                   https://www.house.gov/the-house-explained/open-government/statement-of-disbursements
                   https://www.house.gov/the-house-explained/open-government/statement-of-disbursements/archive

Local filename convention (what cleaning.ipynb globs)
    YYYYQ#-house-disburse-detail.csv        2010Q1-2022Q4 (mirror)
    YYYYQ#-house-disburse-detail only.csv   2023Q1 onward (house.gov grid)
    (2025Q1-Q2 were also once issued as `details only.xlsx`; either form works.)

house.gov's grid filenames are irregular -- `JAN-MAR-2022-SOD-DETAIL-GRID-FINAL.csv`,
`APRIL-JUNE%202026%20SOD%20DETAIL%20GRID-FINAL.csv`,
`JULY-SEPTEMBER_2024_SOD_DETAIL_GRID-FINAL.csv`, files under `/2026-08/grids/` --
so the quarter is parsed from the file's *basename* (the publish directory's
year can differ from the data year: Oct-Dec 2025 was published in 2026-02/).

Usage
    python code/fetch_data.py                 # download every expected quarter
    python code/fetch_data.py --discover      # also pull grid quarters newer than PINNED_END
    python code/fetch_data.py --verify        # only report presence
    python code/fetch_data.py --manifest      # (re)write SOURCE_MANIFEST from disk
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
MANIFEST = DATA_DIR / "SOURCE_MANIFEST.csv"

# Last quarter pinned in cleaning.ipynb (its END_QUARTER). Keep the two in sync.
PINNED_END = "2026Q3"
FIRST_QUARTER = "2010Q1"
FIRST_GRID_QUARTER = "2023Q1"       # quarters from here on come from the house.gov grid

MIRROR_URL = "https://projects.propublica.org/congress/assets/staffers/{name}"
HOST = "https://www.house.gov"
SOD_PAGES = [
    f"{HOST}/the-house-explained/open-government/statement-of-disbursements",
    f"{HOST}/the-house-explained/open-government/statement-of-disbursements/archive",
]
# A generic client name; no personal contact details are sent to the servers.
UA = {"User-Agent": "Mozilla/5.0 (compatible; sod-archive-fetch/2.0)"}

_MONTH_Q = {"JAN": 1, "FEB": 1, "MAR": 1, "APR": 2, "MAY": 2, "JUN": 2,
            "JUL": 3, "AUG": 3, "SEP": 3, "OCT": 4, "NOV": 4, "DEC": 4}


# ── Filenames and quarters ──────────────────────────────────────────────────
def quarters(first: str, last: str) -> list[str]:
    """All `YYYYQn` keys from `first` to `last` inclusive."""
    out = []
    for year in range(int(first[:4]), int(last[:4]) + 1):
        for q in range(1, 5):
            key = f"{year}Q{q}"
            if first <= key <= last:
                out.append(key)
    return out


def local_name(quarter: str) -> str:
    """The filename cleaning.ipynb expects for a quarter."""
    suffix = " only" if quarter >= FIRST_GRID_QUARTER else ""
    return f"{quarter}-house-disburse-detail{suffix}.csv"


def expected_files() -> list[str]:
    """The pinned source set: FIRST_QUARTER..PINNED_END, one detail file each."""
    return [local_name(q) for q in quarters(FIRST_QUARTER, PINNED_END)]


def quarter_from_filename(href: str) -> str | None:
    """Map a house.gov grid URL to `YYYYQn` using its basename only.

    Handles `2020q3`-style keys and month-range names (`JAN-MAR-2022`,
    `APRIL-JUNE 2026`, `JULY-SEPTEMBER_2024`, `OCT-DEC 2016`); the first month
    token names the quarter.
    """
    name = urllib.parse.unquote(href.split("?")[0]).rsplit("/", 1)[-1].upper()
    m = re.search(r"(20\d\d)Q([1-4])", name)
    if m:
        return f"{m.group(1)}Q{m.group(2)}"
    year = re.search(r"(20\d\d)", name)
    month = re.search(r"(?<![A-Z])(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)", name)
    if year and month:
        return f"{year.group(1)}Q{_MONTH_Q[month.group(1)]}"
    return None


# ── Network helpers ─────────────────────────────────────────────────────────
def _get(url: str, timeout: int = 180) -> tuple[bytes, str]:
    """GET a URL; return (body, content-type)."""
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), r.headers.get("Content-Type", "")


def discover_grid() -> dict[str, str]:
    """Scrape the SoD pages -> {quarter: absolute URL} for grid DETAIL CSVs."""
    found: dict[str, str] = {}
    for page in SOD_PAGES:
        try:
            html = _get(page, timeout=60)[0].decode("utf-8", "ignore")
        except Exception as exc:  # noqa: BLE001 - one unreachable page is not fatal
            print(f"  !! could not read {page}: {exc}")
            continue
        # Each href is a candidate; keep only DETAIL grid CSV/XLSX files (the
        # SUMMARY grids and the PDF volumes sit alongside them).
        for href in re.findall(r'href=["\']([^"\']+)["\']', html):
            base = urllib.parse.unquote(href.split("?")[0]).rsplit("/", 1)[-1].upper()
            if not base.endswith((".CSV", ".XLSX")) or "DETAIL" not in base:
                continue
            quarter = quarter_from_filename(href)
            if quarter:
                found.setdefault(quarter, href if href.startswith("http") else HOST + href)
    return found


def _download(url: str, dest: Path) -> bool:
    """Download to `dest`, refusing HTML (a redirect to a landing page)."""
    try:
        body, ctype = _get(url)
    except Exception as exc:  # noqa: BLE001 - report and continue with the rest
        print(f"  !! failed {url} ({exc})")
        return False
    if "html" in ctype.lower() or body.lstrip()[:1] == b"<":
        print(f"  !! {url} returned HTML, not a data file; skipped")
        return False
    dest.write_bytes(body)
    return True


# ── Commands ────────────────────────────────────────────────────────────────
def download(include_newer: bool) -> list[str]:
    """Fetch every missing expected file (plus newer grid quarters if asked)."""
    DATA_DIR.mkdir(exist_ok=True)
    grid = discover_grid()
    print(f"house.gov: {len(grid)} grid detail quarters "
          f"({min(grid) if grid else '-'}..{max(grid) if grid else '-'})")

    targets: dict[str, str] = {}
    for quarter in quarters(FIRST_QUARTER, PINNED_END):
        if quarter < FIRST_GRID_QUARTER:
            targets[quarter] = MIRROR_URL.format(name=local_name(quarter))
        elif quarter in grid:
            targets[quarter] = grid[quarter]
        else:
            print(f"  !! {quarter}: no grid detail file found on house.gov")
    if include_newer:
        targets.update({q: u for q, u in grid.items() if q > PINNED_END})

    added: list[str] = []
    # One file per quarter; skip anything already on disk (including the legacy
    # 2025Q1-Q2 XLSX, which cleaning.ipynb accepts in place of the CSV).
    for quarter, url in sorted(targets.items()):
        dest = DATA_DIR / local_name(quarter)
        if dest.exists() or list(DATA_DIR.glob(f"{quarter}-house-disburse-detail*.xlsx")):
            continue
        print(f"downloading {dest.name}")
        if _download(url, dest):
            added.append(dest.name)
    return added


def write_manifest() -> None:
    """Index every source file in data/ (filename, size, SHA-256).

    Rows for files no longer on disk are kept, so the manifest stays a record
    of what the pinned numbers were produced from.
    """
    DATA_DIR.mkdir(exist_ok=True)
    rows: dict[str, tuple[str, int, str]] = {}
    if MANIFEST.exists():
        with open(MANIFEST, newline="") as fh:
            for r in csv.DictReader(fh):
                rows[r["filename"]] = (r["filename"], int(r["size_bytes"]), r["sha256"])
    for p in sorted(DATA_DIR.glob("*-house-disburse-detail*")):
        if p.suffix not in (".csv", ".xlsx"):
            continue
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        rows[p.name] = (p.name, p.stat().st_size, h.hexdigest())
    with open(MANIFEST, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["filename", "size_bytes", "sha256"])
        w.writerows(rows[k] for k in sorted(rows))
    print(f"wrote {MANIFEST} ({len(rows)} source files indexed)")


def verify() -> bool:
    """Report which expected quarters are present and which newer ones exist."""
    DATA_DIR.mkdir(exist_ok=True)
    have = {m.group(1) for p in DATA_DIR.iterdir()
            if (m := re.match(r"(\d{4}Q\d)-house-disburse-detail", p.name))}
    expected = quarters(FIRST_QUARTER, PINNED_END)
    missing = [q for q in expected if q not in have]
    newer = sorted(q for q in have if q > PINNED_END)
    print(f"data dir : {DATA_DIR}")
    print(f"pinned   : {len(expected) - len(missing)}/{len(expected)} quarters present "
          f"({FIRST_QUARTER}..{PINNED_END})")
    if missing:
        print(f"missing  : {missing}")
    if newer:
        print(f"newer than END_QUARTER in cleaning.ipynb (not yet pinned): {newer}")
    return not missing


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--discover", action="store_true",
                    help="also download grid quarters newer than PINNED_END")
    ap.add_argument("--verify", action="store_true",
                    help="only report which expected files are present")
    ap.add_argument("--manifest", action="store_true",
                    help="(re)write data/SOURCE_MANIFEST.csv and exit")
    args = ap.parse_args()

    if args.manifest:
        write_manifest()
        return 0
    if not args.verify:
        added = download(include_newer=args.discover)
        print(f"added {len(added)} file(s): {added}" if added else "no new files")
        write_manifest()
    return 0 if verify() else 1


if __name__ == "__main__":
    sys.exit(main())
