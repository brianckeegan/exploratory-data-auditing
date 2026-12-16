# exploratory-data-auditing

Code for cleaning and reproducing the analyses in the *Harvard Data Science
Review* article on **Exploratory Data Auditing**, applied to ~15 years of the
U.S. House of Representatives
[Statement of Disbursements](https://www.house.gov/the-house-explained/open-government/statement-of-disbursements)
(SoD) — the quarterly public record of every payment made from House
appropriations.

The repository is a **reproducibility trust contract**: a reader who clones it
can retrieve the same source data, re-run the notebooks from a fresh kernel,
and obtain the same numbers the article reports.

---

## Project layout

```
exploratory-data-auditing/
├── cleaning.ipynb              retrieval + schema normalization + validation + BIOGUIDE_ID recovery
│                               → writes data/all_disbursements.csv
├── analysis_v4.ipynb           anomaly analysis (consumes the cleaned data)
├── code/
│   ├── fetch_data.py           retrieve the raw quarterly disbursement files
│   ├── fetch_biographical.py   enrichment + reference inputs
│   ├── member_matcher.py       office string → BIOGUIDE_ID matcher (used by cleaning.ipynb)
│   └── analysis_v3.ipynb       previous analysis notebook (superseded by analysis_v4)
├── data/                       data root (mostly gitignored — see .gitignore)
│   ├── SOURCE_MANIFEST.csv     tracked index: filename, size, sha256
│   ├── lookups/                tracked: House roster + manual overrides for the matcher
│   ├── bioguide_corrections.csv  tracked: source BIOGUIDE_IDs the matcher corrected
│   ├── disbursements/          raw quarterly files YYYYQ#-house-disburse-detail[ only].csv (gitignored, ~1.2 GB)
│   ├── all_disbursements.csv   cleaned product (gitignored, ~1.3 GB)
│   ├── propublica_members.csv  member id → gender / party / name / state
│   ├── legislators-historical.csv  congress-legislators historical roster
│   ├── census_state.txt        Census ANSI state codes
│   ├── census_cenpop2020.csv   Census 2020 centers of population
│   ├── member_data_2015_2023.csv  House Clerk office building/room
│   ├── personnel_bp.gexf       bipartite member↔payee personnel network
│   └── personnel_proj.gexf     staff-to-staff projection of the personnel network
├── images/                     figures produced by analysis_v4.ipynb
├── .github/workflows/
│   └── fetch-disbursements.yml annual (Jan 6) data-refresh automation
├── requirements.txt            Python environment
├── LICENSE                     MIT
└── README.md                   this file
```

The data pipeline is strictly one-directional:

```
data/disbursements/*.csv  ──cleaning.ipynb──▶  data/all_disbursements.csv  ──analysis_v4.ipynb──▶  images/ + GEXF
     (67 raw files, 2010Q1–2026Q3)    normalize+validate      (19-col contract)             anomaly tests
```

`analysis_v4.ipynb` performs **no** schema normalization or datetime parsing —
that is exclusively `cleaning.ipynb`'s contract. Its analysis window is read
from the cleaned data, so moving `END_QUARTER` in `cleaning.ipynb` extends
every analysis without edits.

---

## Notebooks

### `cleaning.ipynb` — retrieval, schema normalization & validation

Retrieves whatever raw and enrichment files are missing (by calling
`code/fetch_data.py` and `code/fetch_biographical.py`), then reads every
quarterly file under `data/disbursements/`, normalizes four historical schema
eras plus two single-quarter transitional schemas into one common 19-column
schema, recovers `BIOGUIDE_ID` for every quarter, validates the result, and
writes `data/all_disbursements.csv`. Section by section:

| Section | What it does |
|---|---|
| **Title** | Provenance, scope, pinned-numbers contract. |
| **Imports** | Single imports cell (incl. the `code/` modules `fetch_data`, `fetch_biographical`, `member_matcher`); no plotting. |
| **Configuration & provenance** | `DATA_DIR`/`RAW_DIR`, `END_QUARTER` (2026Q3), the retrieval switches (`FETCH_RAW`, `FETCH_ENRICHMENT`, `FETCH_WAYBACK`, `REFRESH_ENRICHMENT`), `EXPECTED_QUARTERS` (63), `EXCLUDED_QUARTERS` (2010), `schema_era()` dispatch, the schema-era reference table. |
| **Retrieval** | `fetch_data.download(end=END_QUARTER)` fetches missing raw quarters into `data/disbursements/` (ProPublica mirror through 2022, house.gov grid from 2023) and `verify` asserts they are all present; `fetch_biographical` fetches missing `analysis_v4.ipynb` inputs into `data/`. Idempotent: with everything on disk it makes no network requests. The tracked manifest is not rewritten here. |
| **File discovery** | Globs `data/disbursements/` (and, for files left by older fetches, `data/`), parses the `YYYYQ#` key, picks one file per quarter (the grid `detail only` file from 2023, the archived `detail` file before; CSV over XLSX), asserts every expected quarter is present; quarters after `END_QUARTER` are reported and skipped. |
| **Common-schema contract** | `ADAPTER_COLUMNS` (15) / `COMMON_COLUMNS` (19); `validate_schema()` on every adapter and the final frame; `SCHEMA_E_SOURCE_COLUMNS`, the 18-column House grid header every 2023+ file must carry. |
| **Raw read helper & parsers** | `read_raw` (latin1/xlsx, header-whitespace strip, unnamed-column drop), `_to_amount`, `_to_dt` (explicit formats only, incl. four-digit-year `dd-Mon-yyyy`; out-of-window years such as 2026Q2's `14-MAR-0026` typos become null), `_to_txn_date` (reconstructs the year-less `MM-DD`/`DD-Mon` dates of 2011–2016), `_drop_total_rows`. |
| **Per-schema adapters A–E** | One adapter per era; every domain-knowledge fix preserved as an explicit, commented, **asserted** step (Schema-1 no-totals proof; the 2017Q2 three-column positional shift; the 2018Q2 mini-schema; the 2022Q4 overhaul; the 2023–2026 grid with its source-header contract). |
| **Adapter dispatch & run** | Loops the 63 quarters, records raw row counts and raw headers, concatenates. |
| **Derived columns** | `CATEGORY` normalization; Congress-derived `TERM_QUARTER` (1–8); `PERIOD_DATE` / `DATE_IS_RECONSTRUCTED`. |
| **BIOGUIDE_ID reconstruction** | One year-aware name matcher for every quarter; replaces a source ID only on a strong match and logs each replacement to `data/bioguide_corrections.csv`. |
| **Integrity checks** | Asserted: quarter coverage, power-of-two truncation watch, AMOUNT numeric, date ranges/types, `BIOGUIDE_ID` coverage (≥ 99.5% of member-office rows in both source eras) and matcher/source agreement (≥ 99%), category consistency, totals removal, the 2017Q2 shift, source-schema consistency across Schema E. |
| **Pinned headline numbers** | Hard-asserts 63 quarters / 6,636,636 rows / \$22,583,486,909.07 / 1,095 members, and that the 2011Q1–2025Q2 slice still equals the earlier release. |
| **Write cleaned output** | Writes `data/all_disbursements.csv` and round-trips it (shape, columns, datetime dtypes). |

**Common schema (`data/all_disbursements.csv`, 19 columns):**
`YEAR-QUARTER, YEAR, QUARTER, TERM_QUARTER, BIOGUIDE_ID, OFFICE, PROGRAM,
CATEGORY, PAYEE, PURPOSE, AMOUNT, DATE, PERIOD_DATE, DATE_IS_RECONSTRUCTED,
START DATE, END DATE, TRANSCODE, RECORDID, VOUCHER_ID`.

#### `BIOGUIDE_ID`: one identifier across the 2022/2023 source break

The House stopped publishing `BIOGUIDE_ID` with the 2023Q1 files; a member's
office is then identified only by a string like
`2025 HON. HENRY C. "HANK" JOHNSON  JR.`. `code/member_matcher.py` (ported
from the companion
[house-disbursements-dataset](https://github.com/brianckeegan/house-disbursements-dataset)
repository, after Derek Willis's `house-expenditures`, CC0) resolves such
strings with a 13-tier cascade against a congress-legislators-derived House
roster filtered to the members serving in the office's year. It is applied to
**every** quarter, so member identity is consistent across the break.

Applied to 2011–2022, where the source does carry IDs, the matcher agrees with
the source on 99.42% of the rows it resolves. Where they disagree, the source
is usually wrong, often in ways that flip gender or party: Cathy McMorris
Rodgers is coded as Robert Rodgers (`R000373`), Lisa Blunt Rochester as William
Rochester (`R000360`), Robin Kelly as Mike Kelly (`K000376`), Michelle Lujan
Grisham as Wayne Grisham (`G000480`), Conor Lamb as Connie Mack (`M001155`).
`cleaning.ipynb` replaces a source ID only when the matcher's evidence is
strong (a manual override or an exact match on the member's canonical full
name): 21,280 rows across 25 source IDs, every one listed in
`data/bioguide_corrections.csv`. Weaker matches never override the source.
Member-office rows carry an ID 99.95% of the time in 2011–2022 and 99.97% in
2023–2026; the remainder are vacant-district placeholder offices
(`2026 HON. 11TH DISTRICT OF NEW JERSEY`), which have no member by
construction.

### `analysis_v4.ipynb` — anomaly analysis

Consumes `data/all_disbursements.csv` (plus locally-cached enrichment inputs
in `data/`) and runs the *Exploratory Data Auditing* test battery over the
whole cleaned window (2011Q1–2026Q3; the 112th–119th Congresses). Front
matter: title, single imports cell, the cleaned-data load with an
**integration-contract assertion** (column set, datetime dtypes, 2011 start),
and the analysis window read from the data. The analytic body covers:

- **Continuous anomalies** — personnel-compensation outliers, last-digit /
  pre- vs post-decimal distributions, **Benford's law** by category, by
  member, and by member×category, relative-size-factor ratios.
- **Categorical anomalies** — expense-count distributions, spending by
  **gender** and by **party** (Welch, Mann–Whitney, and the Appendix B joint
  linear models).
- **Temporal anomalies** — the COVID-19 spending shock (fixed 2017–2019 *vs.*
  2020–2022 windows), quarterly / term-quarterly cyclicality, inter-event
  timing.
- **Textual and relational anomalies** — payee-name normalization and the
  member↔payee personnel network, exported as `data/personnel_bp.gexf` and
  `data/personnel_proj.gexf`.
- **Spatial anomalies** — travel vs. distance-to-DC (Census centers of
  population).

The per-member and per-group computations are vectorized (one `groupby`
instead of a boolean scan of the full table per member), so the whole
notebook runs in about three minutes on the 2011–2026 data; the per-member
travel Benford counts alone went from ~6 minutes to under a second. The
interpretive prose was written against the submitted 2011–2022 window;
re-check quoted figures and named members against the printed outputs.

---

## Scripts

### `code/fetch_data.py`

Called by `cleaning.ipynb`'s Retrieval section (`download(end=...)`,
`verify(end=...)`) and usable from the shell. Retrieves the raw quarterly SoD files (the ~1.2 GB that is *not* committed)
into `data/disbursements/`, and maintains the tracked archive index. Files
left directly in `data/` by earlier versions are recognized and not
re-downloaded.

- *(default)* download every quarter `cleaning.ipynb` expects (through
  `PINNED_END`, kept equal to the notebook's `END_QUARTER`): 2010Q1–2022Q4 from
  the ProPublica mirror of the per-quarter CSVs (house.gov no longer serves
  them), 2023Q1 onward from the House's quarterly `SOD DETAIL GRID` CSVs,
  discovered by scraping the
  [SoD](https://www.house.gov/the-house-explained/open-government/statement-of-disbursements)
  and [archive](https://www.house.gov/the-house-explained/open-government/statement-of-disbursements/archive)
  pages. The quarter is parsed from each file's basename, which handles every
  naming variant the House has used (`JAN-MAR-2022-…`,
  `APRIL-JUNE%202026%20SOD%20DETAIL…`, `JULY-SEPTEMBER_2024_…`). Responses that
  turn out to be HTML (a redirect to a landing page) are rejected rather than
  saved as data.
- `--discover` — also download grid quarters newer than `PINNED_END`.
- `--manifest` — (re)write `data/SOURCE_MANIFEST.csv` (filename, size,
  sha256), keeping rows for files no longer on disk.
- `--verify` — report which expected quarters are present and flag newer
  quarters not yet pinned in `cleaning.ipynb`.

### `code/fetch_biographical.py`

Called by `cleaning.ipynb`'s Retrieval section and usable from the shell.
Produces the enrichment / reference inputs that `analysis_v4.ipynb` reads
from `data/`, so that notebook is reproducible offline:

- `data/propublica_members.csv` — member `bioguide_id → gender / party / name /
  state`, built from the canonical, still-maintained
  [congress-legislators](https://unitedstates.github.io/congress-legislators/)
  roster (the legacy ProPublica Congress API this file is named after has been
  retired).
- `data/legislators-historical.csv` — raw congress-legislators historical
  roster.
- `data/census_state.txt`, `data/census_cenpop2020.csv` — Census ANSI state
  codes and 2020
  [centers of population](https://www.census.gov/geographies/reference-files/time-series/geo/centers-population.html).
- `data/member_data_2015_2023.csv` — House Clerk `MemberData.xml` office
  building/room via the Wayback Machine, with a **live clerk.house.gov
  fallback** (current Congress only) so a valid file always exists. No
  figure uses it yet.

Flags: `--force` (re-fetch), `--skip-wayback` (skip the slow archive.org pull).

### `code/member_matcher.py`

The office-string → `BIOGUIDE_ID` matcher `cleaning.ipynb` imports. Its inputs
are the two tracked lookups in `data/lookups/` (see
`data/lookups/README.md` for provenance and how to refresh the roster when new
members are seated).

### Automation — `.github/workflows/fetch-disbursements.yml`

Runs every **January 6** (`cron: "0 6 6 1 *"`) and on manual dispatch. By
January the prior calendar year's quarterly SoD files are published. The job
installs `requirements.txt`, runs `code/fetch_data.py --discover`, uploads the
fetched raw files as a 90-day build artifact, refreshes
`data/SOURCE_MANIFEST.csv`, and **opens a pull request** with a maintainer
checklist (bump `END_QUARTER` / `PINNED_END`, update the pinned headline
numbers with a documented reason, refresh the roster if new members were
seated). It deliberately does *not* silently re-pin the cleaned data on the
default branch — the reproducibility pins stay human-reviewed.

---

## Data provenance & sources

Primary source — the U.S. House **Statement of Disbursements archive**:

> <https://www.house.gov/the-house-explained/open-government/statement-of-disbursements/archive>

house.gov now serves only the quarterly `SOD DETAIL GRID` CSVs (2016Q1 onward,
re-exported without `BIOGUIDE_ID`) and PDF volumes. The per-quarter CSVs
that carry `BIOGUIDE_ID` (2010–2022) are taken from the ProPublica
[House Office Expenditures](https://projects.propublica.org/represent/expenditures)
mirror (`https://projects.propublica.org/congress/assets/staffers/`). Files are
stored locally in `data/disbursements/` as `YYYYQ#-house-disburse-detail.csv` (2010–2022) and
`YYYYQ#-house-disburse-detail only.csv` (2023 onward; 2025Q1–Q2 were once also
issued as `details only.xlsx`, which the notebook still accepts). See
`data/SOURCE_MANIFEST.csv` for exact sizes and SHA-256 checksums of the files
the pins were produced from.

**Re-exports.** The House has re-exported its 2023–2025 grids with the
`SUBTOTAL` / `GRAND TOTAL` rows included, and the mirror's copies of a few
2012–2017 quarters differ byte-wise (quoting, line endings, zero-padding) from
the copies originally pinned. All are content-identical: re-run on today's
downloads, `cleaning.ipynb` reproduces the earlier 2011Q1–2025Q2 release
exactly (6,040,756 rows, \$20,174,379,954.18, every quarter's row count and
total). Only the raw row count differs, so it is reported but not pinned.

**Newest quarters.** Every 2023Q1–2026Q3 grid carries the same 18-column
header. Each 2025Q2–2026Q3 detail file reconciles per office to the cent
against the House's own summary grid (one 2025Q3 office excepted). 2025Q4 has
fewer rows than its neighbors (94,238) with a normal dollar total; it
reconciles fully, consistent with the October–November 2025 shutdown rather
than a truncated export.

### Per-file describe table

Rows and unique members are measured **after cleaning** (subtotal/total rows
removed). 2010 is excluded (see *Scope* below). Unique members count distinct
recovered `BIOGUIDE_ID`s; totals are the cleaned `AMOUNT` sum.

| Quarter | Source file | Cleaned rows | Unique members | Cleaned total |
|---|---|--:|--:|--:|
| 2011Q1 | `2011Q1-house-disburse-detail.csv` | 119,231 | 540 | $326.3M |
| 2011Q2 | `2011Q2-house-disburse-detail.csv` | 112,855 | 536 | $310.6M |
| 2011Q3 | `2011Q3-house-disburse-detail.csv` | 105,990 | 496 | $313.8M |
| 2011Q4 | `2011Q4-house-disburse-detail.csv` | 103,582 | 479 | $349.1M |
| 2012Q1 | `2012Q1-house-disburse-detail.csv` | 118,910 | 486 | $329.0M |
| 2012Q2 | `2012Q2-house-disburse-detail.csv` | 102,790 | 464 | $303.5M |
| 2012Q3 | `2012Q3-house-disburse-detail.csv` | 93,360 | 452 | $299.8M |
| 2012Q4 | `2012Q4-house-disburse-detail.csv` | 90,337 | 449 | $321.2M |
| 2013Q1 | `2013Q1-house-disburse-detail.csv` | 107,854 | 529 | $298.6M |
| 2013Q2 | `2013Q2-house-disburse-detail.csv` | 95,638 | 522 | $282.6M |
| 2013Q3 | `2013Q3-house-disburse-detail.csv` | 96,677 | 487 | $283.0M |
| 2013Q4 | `2013Q4-house-disburse-detail.csv` | 88,785 | 464 | $297.6M |
| 2014Q1 | `2014Q1-house-disburse-detail.csv` | 102,354 | 459 | $292.6M |
| 2014Q2 | `2014Q2-house-disburse-detail.csv` | 94,473 | 450 | $276.4M |
| 2014Q3 | `2014Q3-house-disburse-detail.csv` | 90,252 | 450 | $281.3M |
| 2014Q4 | `2014Q4-house-disburse-detail.csv` | 91,131 | 448 | $308.6M |
| 2015Q1 | `2015Q1-house-disburse-detail.csv` | 102,726 | 507 | $295.4M |
| 2015Q2 | `2015Q2-house-disburse-detail.csv` | 95,493 | 496 | $277.4M |
| 2015Q3 | `2015Q3-house-disburse-detail.csv` | 91,563 | 478 | $276.8M |
| 2015Q4 | `2015Q4-house-disburse-detail.csv` | 96,048 | 464 | $313.8M |
| 2016Q1 | `2016Q1-house-disburse-detail.csv` | 103,132 | 458 | $300.7M |
| 2016Q2 | `2016Q2-house-disburse-detail.csv` | 99,251 | 541 | $285.5M |
| 2016Q3 | `2016Q3-house-disburse-detail.csv` | 92,555 | 443 | $295.8M |
| 2016Q4 | `2016Q4-house-disburse-detail.csv` | 90,675 | 445 | $309.8M |
| 2017Q1 | `2017Q1-house-disburse-detail.csv` | 103,087 | 498 | $297.1M |
| 2017Q2 | `2017Q2-house-disburse-detail.csv` | 98,669 | 488 | $290.1M |
| 2017Q3 | `2017Q3-house-disburse-detail.csv` | 97,734 | 464 | $294.8M |
| 2017Q4 | `2017Q4-house-disburse-detail.csv` | 94,086 | 461 | $325.5M |
| 2018Q1 | `2018Q1-house-disburse-detail.csv` | 85,279 | 349 | $255.4M |
| 2018Q2 | `2018Q2-house-disburse-detail.csv` | 97,856 | 457 | $300.8M |
| 2018Q3 | `2018Q3-house-disburse-detail.csv` | 94,055 | 449 | $312.9M |
| 2018Q4 | `2018Q4-house-disburse-detail.csv` | 93,044 | 449 | $340.6M |
| 2019Q1 | `2019Q1-house-disburse-detail.csv` | 108,131 | 537 | $315.6M |
| 2019Q2 | `2019Q2-house-disburse-detail.csv` | 111,977 | 514 | $313.5M |
| 2019Q3 | `2019Q3-house-disburse-detail.csv` | 111,086 | 497 | $324.9M |
| 2019Q4 | `2019Q4-house-disburse-detail.csv` | 114,059 | 470 | $363.8M |
| 2020Q1 | `2020Q1-house-disburse-detail.csv` | 121,052 | 455 | $363.3M |
| 2020Q2 | `2020Q2-house-disburse-detail.csv` | 78,499 | 453 | $335.7M |
| 2020Q3 | `2020Q3-house-disburse-detail.csv` | 81,147 | 451 | $354.0M |
| 2020Q4 | `2020Q4-house-disburse-detail.csv` | 80,906 | 450 | $379.2M |
| 2021Q1 | `2021Q1-house-disburse-detail.csv` | 96,244 | 511 | $348.0M |
| 2021Q2 | `2021Q2-house-disburse-detail.csv` | 92,076 | 489 | $339.7M |
| 2021Q3 | `2021Q3-house-disburse-detail.csv` | 97,327 | 464 | $360.0M |
| 2021Q4 | `2021Q4-house-disburse-detail.csv` | 102,260 | 460 | $401.8M |
| 2022Q1 | `2022Q1-house-disburse-detail.csv` | 110,844 | 453 | $391.7M |
| 2022Q2 | `2022Q2-house-disburse-detail.csv` | 110,745 | 447 | $395.6M |
| 2022Q3 | `2022Q3-house-disburse-detail.csv` | 120,047 | 449 | $422.5M |
| 2022Q4 | `2022Q4-house-disburse-detail.csv` | 106,238 | 450 | $476.1M |
| 2023Q1 | `2023Q1-house-disburse-detail only.csv` | 126,102 | 528 | $440.7M |
| 2023Q2 | `2023Q2-house-disburse-detail only.csv` | 122,488 | 490 | $418.7M |
| 2023Q3 | `2023Q3-house-disburse-detail only.csv` | 126,131 | 470 | $450.1M |
| 2023Q4 | `2023Q4-house-disburse-detail only.csv` | 117,508 | 459 | $485.0M |
| 2024Q1 | `2024Q1-house-disburse-detail only.csv` | 137,622 | 457 | $488.2M |
| 2024Q2 | `2024Q2-house-disburse-detail only.csv` | 124,153 | 452 | $442.0M |
| 2024Q3 | `2024Q3-house-disburse-detail only.csv` | 120,045 | 456 | $474.6M |
| 2024Q4 | `2024Q4-house-disburse-detail only.csv` | 121,192 | 452 | $514.9M |
| 2025Q1 | `2025Q1-house-disburse-detail only.csv` | 126,650 | 512 | $480.6M |
| 2025Q2 | `2025Q2-house-disburse-detail only.csv` | 126,755 | 492 | $447.5M |
| 2025Q3 | `2025Q3-house-disburse-detail only.csv` | 124,903 | 464 | $469.6M |
| 2025Q4 | `2025Q4-house-disburse-detail only.csv` | 94,238 | 453 | $480.9M |
| 2026Q1 | `2026Q1-house-disburse-detail only.csv` | 134,504 | 458 | $507.2M |
| 2026Q2 | `2026Q2-house-disburse-detail only.csv` | 123,701 | 452 | $457.4M |
| 2026Q3 | `2026Q3-house-disburse-detail only.csv` | 118,534 | 447 | $494.0M |
| **Total** | **63 quarters** | **6,636,636** | **1,095 distinct** | **$22,583.5M** |

---

## Pinned headline numbers

| Metric | Value |
|---|--:|
| Source files read | 67 (2010Q1–2026Q3) |
| Cleaned quarters | 63 (2011Q1–2026Q3) |
| Cleaned rows | 6,636,636 |
| Grand-total `AMOUNT` | \$22,583,486,909.07 |
| Distinct members (`BIOGUIDE_ID`) | 1,095 |
| Cleaned rows / total through 2025Q2 (earlier release) | 6,040,756 / \$20,174,379,954.18 |

`cleaning.ipynb` asserts every one of these; a change is a deliberate,
documented signal that the upstream source shifted. Raw rows read (6,973,247
from the files listed above) and subtotal rows removed (336,611) are reported
but not pinned, because they depend on which export of a quarter is on disk.

## Scope & limitations

- **2010 is excluded.** The 2010Q1–Q2 raw files cram date, posting code,
  record id, and payee into one fixed-width `PAYEE` field (a pre-Schema-1
  layout the source never normalized); the original analysis also excluded all
  of 2010. The cleaned universe is a consistent **2011Q1–2026Q3** boundary.
- **`BIOGUIDE_ID` is recovered, not published, from 2023.** Coverage of
  member-office rows is ≥ 99.9% in both eras; residual nulls are vacant
  districts. 25 source IDs for 2011–2022 are corrected (see above), which
  shifts ~0.6% of 2011–2022 member rows relative to analyses that used the
  source's IDs as published.
- **`DATE` vs `PERIOD_DATE`.** `DATE` is the true transaction date, null where
  the source has none (notably personnel rows); `PERIOD_DATE` (= `DATE` else
  `START DATE`) is for time-series binning. The pre-billing audit uses the
  true (possibly null) `DATE` on purpose.

## Reproduce

```bash
pip install -r requirements.txt

# Retrieves raw files (~1.2 GB) + enrichment inputs, then cleans and validates.
jupyter nbconvert --to notebook --execute --inplace cleaning.ipynb
jupyter nbconvert --to notebook --execute --inplace analysis_v4.ipynb
```

The fetch scripts also run on their own (`python code/fetch_data.py`,
`python code/fetch_biographical.py`); `python code/fetch_data.py --manifest`
refreshes `data/SOURCE_MANIFEST.csv` when re-pinning.

Released under an [MIT License](LICENSE).
