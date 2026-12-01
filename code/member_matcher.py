"""Recover a House member's BIOGUIDE_ID from a Statement of Disbursements office string.

The Statement of Disbursements identifies a member's office only by a string
such as ``2025 HON. HENRY C. "HANK" JOHNSON  JR.`` (the year is the legislative
year the office belongs to; pre-2018 files omit it). This module resolves such
strings to congressional Bioguide IDs with a 13-tier matching cascade against a
compact House roster, filtering the roster to the representatives serving in
the office's year so same-name collisions (two Mike Rogerses, two Donald
Paynes) resolve to the right person.

Provenance
    The name normalization, legislator index and matching cascade are ported
    from ``house_disbursements.enrich`` in brianckeegan/house-disbursements-dataset,
    itself adapted from Derek Willis's ``house-expenditures`` (public domain /
    CC0). Lookups are copied from that repository's ``data/lookups/``:

    data/lookups/house_legislators.csv  @unitedstates/congress-legislators-derived
                                        House roster (bioguide, names, nickname,
                                        party, state, first/last service year);
                                        rebuilt by that repo's scripts/build_roster.py.
    data/lookups/overrides.json         manual office-string -> bioguide overrides.

``cleaning.ipynb`` is the only consumer; this file holds no notebook state and
does no I/O beyond reading the two lookups.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

NAME_SUFFIXES = {"JR", "SR", "II", "III", "IV", "V"}

# Human-readable label per cascade tier. Tiers 1-2 are "strong" (a manual
# override or an exact match on the legislator's canonical full name).
TIER_LABELS: dict[int, str] = {
    1: "Manual override",
    2: "Exact match on canonical full name",
    3: "First + last (unique)",
    4: "Nickname + last",
    5: "Last name only (unique)",
    6: "Last name + state hint",
    7: "Compound last name",
    8: "Middle name as first",
    9: "Quoted nickname",
    10: "First name + middle initial",
    11: "First initial + last",
    12: "Hyphen/space normalization",
    13: "O'/Mc/De/La prefix",
}
STRONG_TIERS = frozenset({1, 2})


# ── Name normalization ──────────────────────────────────────────────────────
def strip_accents(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def normalize_for_matching(s: str) -> str:
    """Strip accents and unify apostrophes."""
    return strip_accents(s).replace("‘", "'").replace("’", "'").replace("`", "'")


def strip_year_prefix(org: str) -> tuple[str | None, str]:
    """``"2024 HON. JOHN SMITH"`` -> ``("2024", "HON. JOHN SMITH")``."""
    match = re.match(r"^(\d{4})\s+(.+)$", org.strip())
    if match:
        return match.group(1), match.group(2)
    return None, org.strip()


def is_member_org(org: str) -> bool:
    """True if an office string is an individual member's office (``HON. ...``)."""
    _, cleaned = strip_year_prefix(org)
    return cleaned.startswith("HON.")


def parse_member_name(org: str) -> dict:
    """Split a member office string into first / middle / last / suffix / hints."""
    result = {
        "full_raw": org, "first": None, "last": None, "middle": None,
        "suffix": None, "state_hint": None, "quoted_nickname": None, "is_member": False,
    }
    _, cleaned = strip_year_prefix(org)
    if not cleaned.startswith("HON."):
        return result

    result["is_member"] = True
    name = cleaned[4:].strip()
    name = re.sub(r"\s+", " ", re.sub(r"-{2,}", " ", name)).strip()
    name = re.sub(r'(\w)"(\w)', r"\1'\2", name)            # O"ROURKE -> O'ROURKE
    result["full_raw"] = name

    state_match = re.search(r"\(([A-Z]{2})\)\s*$", name)
    if state_match:
        result["state_hint"] = state_match.group(1)
        name = name[: state_match.start()].strip()

    nick_match = re.search(r'"([^"]+)"', name)
    if nick_match:
        result["quoted_nickname"] = nick_match.group(1).strip()
    name = re.sub(r'"[^"]*"\s*', "", name).strip()

    parts = name.split()
    if not parts:
        return result
    if len(parts) >= 2 and parts[-1].rstrip(".").upper() in NAME_SUFFIXES:
        result["suffix"] = parts[-1]
        parts = parts[:-1]
    if len(parts) == 1:
        result["last"] = parts[0]
    elif len(parts) == 2:
        result["first"], result["last"] = parts[0], parts[1]
    else:
        result["first"], result["last"] = parts[0], parts[-1]
        result["middle"] = " ".join(parts[1:-1])
    return result


# ── Roster + index ──────────────────────────────────────────────────────────
@dataclass
class Legislator:
    bioguide_id: str = ""
    first_name: str = ""
    last_name: str = ""
    official_full: str | None = None
    nickname: str | None = None
    suffix: str | None = None
    middle: str | None = None
    party: str = ""
    state: str = ""
    district: str | None = None
    first_year: int = 0        # earliest House-term start year
    last_year: int = 9999      # latest House-term end year


class LegislatorIndex:
    """Lookup tables over a (year-filtered) roster."""

    def __init__(self, legislators: list[Legislator]) -> None:
        self.by_bioguide: dict[str, Legislator] = {}
        self.by_full_name: dict[str, list[Legislator]] = {}
        self.by_last_name: dict[str, list[Legislator]] = {}
        self.by_first_last: dict[tuple[str, str], list[Legislator]] = {}
        self.by_state_last: dict[tuple[str, str], list[Legislator]] = {}
        self.by_nickname_last: dict[tuple[str, str], list[Legislator]] = {}
        for leg in legislators:
            self.by_bioguide[leg.bioguide_id] = leg
            if leg.official_full:
                key = normalize_for_matching(leg.official_full).upper().strip()
                self.by_full_name.setdefault(key, []).append(leg)
            last_u = normalize_for_matching(leg.last_name).upper().strip()
            self.by_last_name.setdefault(last_u, []).append(leg)
            first_u = normalize_for_matching(leg.first_name).upper().strip()
            self.by_first_last.setdefault((first_u, last_u), []).append(leg)
            if leg.state:
                self.by_state_last.setdefault((leg.state.upper(), last_u), []).append(leg)
            if leg.nickname:
                nick_u = normalize_for_matching(leg.nickname).upper().strip()
                self.by_nickname_last.setdefault((nick_u, last_u), []).append(leg)


def _int(value, default: int) -> int:
    try:
        return int(str(value).strip())
    except (ValueError, TypeError):
        return default


def load_legislators(path: Path | str) -> list[Legislator]:
    legs: list[Legislator] = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            legs.append(Legislator(
                bioguide_id=(row.get("bioguide_id") or "").strip(),
                first_name=(row.get("first_name") or "").strip(),
                last_name=(row.get("last_name") or "").strip(),
                official_full=(row.get("full_name") or "").strip() or None,
                nickname=(row.get("nickname") or "").strip() or None,
                suffix=(row.get("suffix") or "").strip() or None,
                middle=(row.get("middle_name") or "").strip() or None,
                party=(row.get("party") or "").strip(),
                state=(row.get("state") or "").strip(),
                district=(row.get("district") or "").strip() or None,
                first_year=_int(row.get("first_year"), 0),
                last_year=_int(row.get("last_year"), 9999),
            ))
    return legs


def load_overrides(path: Path | str | None) -> dict[str, str]:
    """Manual office-string -> bioguide overrides (tolerates trailing commas)."""
    if path is None or not Path(path).exists():
        return {}
    raw = re.sub(r",\s*([}\]])", r"\1", Path(path).read_text(encoding="utf-8"))
    return {k.upper().strip(): v for k, v in json.loads(raw).items()}


# ── Matching cascade ────────────────────────────────────────────────────────
def _unique_match(matches: list[Legislator]) -> Legislator | None:
    if not matches:
        return None
    if len({m.bioguide_id for m in matches}) == 1:
        return matches[0]
    return None


def match_legislator_tier(
    org: str, index: LegislatorIndex, overrides: dict[str, str] | None = None,
) -> tuple[Legislator | None, int | None]:
    """Resolve an office string; return ``(legislator, tier)`` or ``(None, None)``."""
    if not is_member_org(org):
        return None, None
    parsed = parse_member_name(org)
    if not parsed["is_member"]:
        return None, None

    first = normalize_for_matching(parsed["first"] or "").upper().strip()
    last = normalize_for_matching(parsed["last"] or "").upper().strip()
    middle = normalize_for_matching(parsed["middle"] or "").upper().strip()
    state_hint = (parsed["state_hint"] or "").upper().strip()
    if not last:
        return None, None

    # 1. Manual overrides
    if overrides:
        for candidate in (parsed["full_raw"].upper().strip(), org.upper().strip()):
            if candidate in overrides and overrides[candidate] in index.by_bioguide:
                return index.by_bioguide[overrides[candidate]], 1

    # 2. Exact match on canonical full name
    full_raw = normalize_for_matching(parsed["full_raw"] or "").upper().strip()
    if full_raw in index.by_full_name and (r := _unique_match(index.by_full_name[full_raw])):
        return r, 2
    if first and last:
        parts = [first] + ([middle] if middle else []) + [last]
        if parsed["suffix"]:
            parts.append(parsed["suffix"].upper())
        reconstructed = " ".join(parts)
        if reconstructed in index.by_full_name and (
                r := _unique_match(index.by_full_name[reconstructed])):
            return r, 2

    # 3. First + last name
    if first and (first, last) in index.by_first_last:
        matches = index.by_first_last[(first, last)]
        if (r := _unique_match(matches)):
            return r, 3
        if state_hint and len(matches) > 1 and (
                r := _unique_match([m for m in matches if m.state.upper() == state_hint])):
            return r, 3

    # 4. Nickname + last name
    if first and (first, last) in index.by_nickname_last and (
            r := _unique_match(index.by_nickname_last[(first, last)])):
        return r, 4

    # 5. Last name only (if unique)
    if last in index.by_last_name:
        matches = index.by_last_name[last]
        if (r := _unique_match(matches)):
            return r, 5
        if state_hint and len(matches) > 1 and (
                r := _unique_match([m for m in matches if m.state.upper() == state_hint])):
            return r, 5

    # 6. Last name + state hint
    if state_hint and (state_hint, last) in index.by_state_last and (
            r := _unique_match(index.by_state_last[(state_hint, last)])):
        return r, 6

    # 7. Compound last name
    if middle:
        for compound in (f"{middle} {last}", f"{middle}-{last}"):
            if compound in index.by_last_name and (
                    r := _unique_match(index.by_last_name[compound])):
                return r, 7
        if first:
            for full_name, fn_matches in index.by_full_name.items():
                if last in full_name and first in full_name and (r := _unique_match(fn_matches)):
                    return r, 7

    # 8. Middle name as first name
    if middle and (middle, last) in index.by_first_last and (
            r := _unique_match(index.by_first_last[(middle, last)])):
        return r, 8

    # 9. Quoted nickname
    quoted_nick = (parsed.get("quoted_nickname") or "").upper().strip()
    if quoted_nick:
        for idx in (index.by_nickname_last, index.by_first_last):
            if (quoted_nick, last) in idx and (r := _unique_match(idx[(quoted_nick, last)])):
                return r, 9

    # 10. First name + middle initial
    if first and middle and len(middle) > 1:
        initial = middle[0] + "."
        for full_name, fn_matches in index.by_full_name.items():
            if (first in full_name and initial in full_name and last in full_name
                    and (r := _unique_match(fn_matches))):
                return r, 10

    # 11. First initial + last
    if first:
        for (idx_first, idx_last), fn_matches in index.by_first_last.items():
            if idx_last == last and idx_first.startswith(first[0]) and (
                    r := _unique_match(fn_matches)):
                return r, 11

    # 12. Hyphen/space normalization
    if "-" in last and last.replace("-", " ") in index.by_last_name and (
            r := _unique_match(index.by_last_name[last.replace("-", " ")])):
        return r, 12

    # 13. O'/Mc/De/La prefix handling
    if middle and middle in ("O", "MC", "DE", "LA"):
        compound = f"{middle}'{last}" if middle == "O" else f"{middle}{last}"
        for idx_last, fn_matches in index.by_last_name.items():
            if idx_last.replace("’", "'") == compound and (r := _unique_match(fn_matches)):
                return r, 13

    return None, None


class OfficeMatcher:
    """Year-aware office -> bioguide resolver with a per-year index cache.

    ``match(office, year)`` filters the roster to representatives serving in the
    office's legislative year: the office's own ``YYYY`` prefix when present,
    else ``year`` (the file's calendar year; pre-2018 files omit the prefix).
    """

    def __init__(self, roster_path: Path | str, overrides_path: Path | str | None = None):
        self.legislators = load_legislators(roster_path)
        self.overrides = load_overrides(overrides_path)
        self._by_bioguide = {leg.bioguide_id: leg for leg in self.legislators}
        self._cache: dict[int | None, LegislatorIndex] = {}

    def _index(self, year: int | None) -> LegislatorIndex:
        if year not in self._cache:
            legs = self.legislators if year is None else [
                leg for leg in self.legislators if leg.first_year <= year <= leg.last_year]
            self._cache[year] = LegislatorIndex(legs)
        return self._cache[year]

    def match(self, office: str, year: int | None = None) -> tuple[str | None, int | None]:
        if not isinstance(office, str):
            return None, None
        # Drop mojibake runs (e.g. 2012Q3's 'HENRY C. \x89Û_\x89Û_HANK...') so a
        # mis-encoded quote mark does not break parsing; matching only.
        office = re.sub(r"[^\x20-\x7E]+_?", "", office)
        if not is_member_org(office):
            return None, None
        prefix, _ = strip_year_prefix(office)
        if prefix and prefix.isdigit():
            yr = int(prefix)
        else:
            yr = year
            if year is not None:
                office = f"{year} {office.strip()}"   # lets year-keyed overrides apply
        # 1. Overrides resolve against the FULL roster: an override exists precisely
        #    for offices the year filter cannot place (e.g. a member who left before
        #    the legislative year their wind-down office is billed to).
        if self.overrides:
            parsed = parse_member_name(office)
            for key in (parsed["full_raw"].upper().strip(), office.upper().strip()):
                bid = self.overrides.get(key)
                if bid in self._by_bioguide:
                    return bid, 1
        leg, tier = match_legislator_tier(office, self._index(yr), None)
        return (leg.bioguide_id, tier) if leg else (None, None)
