# Member-matcher lookups

`cleaning.ipynb` recovers `BIOGUIDE_ID` for every quarter by matching each office string (`2025 HON. HENRY C. "HANK" JOHNSON  JR.`) against a House roster with `code/member_matcher.py`. These two files are its only inputs. Both are copied from the companion repository [house-disbursements-dataset](https://github.com/brianckeegan/house-disbursements-dataset) (`data/lookups/`), which maintains the same matcher for the harmonized 2009–2026 dataset.

| File | What it is |
|---|---|
| `house_legislators.csv` | One row per representative whose last House term ends on or after 2005, derived from [`@unitedstates/congress-legislators`](https://github.com/unitedstates/congress-legislators) (public domain): Bioguide ID, first/last/official full name, nickname, suffix, middle name, party, state, district, and the first and last year of House service. The service years drive the matcher's temporal filter. Rebuilt December 2026 so members seated by 2026 special elections (e.g. Aisha Wahab, Everton Blair Jr.) resolve. |
| `overrides.json` | Manual office-string → Bioguide ID corrections for offices the cascade cannot place (garbled strings, same-name collisions, members billed after they left). Keys are matched upper-cased against both the full office string and the name after `HON.`; overrides resolve against the full roster, not the year-filtered one. |

## Refreshing

When a new member appears (a special election, a new Congress), rebuild the roster with the companion repository's script and copy it here:

```bash
uv run --with pyyaml python scripts/build_roster.py   # in house-disbursements-dataset
```

Then re-run `cleaning.ipynb`; its BIOGUIDE_ID diagnostics list any member office still unresolved. Vacant-district placeholders (`2026 HON. 11TH DISTRICT OF NEW JERSEY`) are expected to stay null.

## Overrides added in this repository

Beyond the companion repository's set, two corrections for source `BIOGUIDE_ID`s the cascade alone would not overturn (it overrides a source ID only on a manual override or an exact full-name match):

- `2011 HON. MARION BERRY` → `B000420` (the source codes `D000600`, Mario Diaz-Balart).
- `2012 HON. HENRY C. HANK JOHNSON, JR.` → `J000288` (2012Q3's office string is mis-encoded and the source codes `F000459`, Charles Fleischmann).
