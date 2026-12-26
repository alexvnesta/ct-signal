"""US Census Bureau direct: ACS 1-year state estimates.

Data Commons is our default source, but its ACS named variables ride the
5-year releases, which run ~2 years stale for state totals. The Census API
itself publishes 1-year estimates for every state within months of the
reference year, so the four housing/income/poverty comparisons fetch here.

Two live-verified quirks drive the design:
  - The API intermittently serves an HTML error page with HTTP 200, so every
    fetch retries until the body parses as a JSON array.
  - The 2024 redesign renumbered tables (median gross rent moved from
    B25107 to B25113, the poverty universe is B17020). Codes are pinned in
    the catalog; a missing column returns no data rather than silently
    ranking the wrong series, and the fixture takes over.
"""
from __future__ import annotations

import json
import math
import pathlib
import re
import time
import urllib.error
import urllib.request

from .. import config
from .datacommons import STATE_NAMES

CT = "09"

API = "https://api.census.gov/data/{vintage}/acs/acs1?get=NAME,{cols}&for=state:*&key={key}"


class CensusError(RuntimeError):
    pass


def _get_json(url: str, tries: int = 3, pause: float = 2.0) -> list:
    # Any transport/URL/parse fault is retried and finally becomes
    # CensusError: a broken environment (a secret set from the whole .env
    # once, control characters and all) must degrade to fixtures, never
    # crash a publishing cycle. CI learned this overnight.
    last = "no attempt"
    for _ in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                body = resp.read().decode("utf-8", "replace")
            rows = json.loads(body)
            if isinstance(rows, list) and rows and isinstance(rows[0], list):
                return rows
            last = "body is not a data array"       # flaky HTML-200 page
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                raise CensusError(f"vintage missing at {exc.code}") from None
            last = f"HTTP {exc.code}"
        except (ValueError, OSError) as exc:        # InvalidURL is a ValueError
            last = str(exc)[:120]
        time.sleep(pause)
    raise CensusError(f"census fetch failed: {last}")


def _margin_col(col: str) -> str:
    return col[:-1] + "M" if col.endswith("E") else ""


def _values(rows: list, spec: dict) -> tuple[dict[str, float], dict[str, float]]:
    """Map state FIPS -> indicator value and Census margin of error."""
    hdr = rows[0]
    num_col = spec.get("value") or spec["num"]
    den_col = spec.get("den")
    want = [c for c in (num_col, den_col) if c]
    if any(c not in hdr for c in want) or "state" not in hdr:
        return {}, {}                    # this vintage uses other codes
    vi = hdr.index(num_col)
    di = hdr.index(den_col) if den_col else -1
    gi = hdr.index("state")
    num_moe_col = spec.get("margin") or spec.get("num_margin") or _margin_col(num_col)
    den_moe_col = spec.get("den_margin") or (_margin_col(den_col) if den_col else "")
    mi = hdr.index(num_moe_col) if num_moe_col in hdr else -1
    dmi = hdr.index(den_moe_col) if den_moe_col and den_moe_col in hdr else -1
    per = float(spec.get("per", 100))
    out: dict[str, float] = {}
    margins: dict[str, float] = {}
    for row in rows[1:]:
        try:
            if di > 0:
                num, den = float(row[vi]), float(row[di])
                if not den:
                    continue
                ratio = num / den * per
                out[row[gi]] = round(ratio, 2)
                if mi >= 0 and dmi >= 0:
                    num_moe = float(row[mi])
                    den_moe = float(row[dmi])
                    # First-order ratio margin: sqrt(M_num^2 + (p*M_den)^2) / den
                    p = ratio / per
                    moe = per * math.sqrt(num_moe ** 2 + (p * den_moe) ** 2) / den
                    margins[row[gi]] = round(moe, 2)
            else:
                out[row[gi]] = float(row[vi])
                if mi >= 0:
                    margins[row[gi]] = float(row[mi])
        except (ValueError, TypeError):
            continue
    return out, margins


def _rank(values: dict[str, float], vintage: str, spec: dict,
          margins: dict[str, float] | None = None) -> dict:
    margins = margins or {}
    ranked = sorted(values.items(), key=lambda kv: kv[1], reverse=True)
    rows, ct_block = [], None
    for rank, (fips, value) in enumerate(ranked, start=1):
        moe = margins.get(fips)
        if fips == CT:
            ct_block = {"value": value, "date": vintage, "rank": rank}
            if moe is not None:
                ct_block["moe"] = moe
        row = {"state": STATE_NAMES.get(f"geoId/{fips}", fips),
               "value": value, "rank": rank, "highlight": fips == CT}
        if moe is not None:
            row["moe"] = moe
        rows.append(row)
    table = spec.get("table", "")
    return {
        "rows": rows, "ct": ct_block, "n": len(rows), "cache": False,
        "query": (f"api.census.gov ACS 1-Year {vintage}: "
                  f"get=NAME,{table or spec.get('value') or spec['num']}&for=state:*"),
        "citation": (f"https://data.census.gov/table/ACSDT1Y{vintage}.{table}"
                     "?g=040XX00US$0400000" if table else
                     "https://www.census.gov/programs-surveys/acs"),
    }


def stackup(spec: dict, fixture: pathlib.Path | None = None) -> dict | None:
    """ACS 1-year state comparison, same shape as datacommons.stackup().

    spec (catalog census1yr block): vintages [2025, 2024]; a `value` column,
    or a `num`/`den` ratio scaled by `per`; `table` for the citation link.
    """
    key = config.CENSUS_API_KEY.strip()
    if key and not re.fullmatch(r"[0-9a-f]{20,}", key):
        key = ""       # malformed key (stray newlines from a bad secret): fixtures
    if key:
        base = [c for c in (spec.get("value") or spec["num"], spec.get("den")) if c]
        margin_cols = [c for c in (
            spec.get("margin") or spec.get("num_margin") or _margin_col(base[0]),
            spec.get("den_margin") or (_margin_col(base[1]) if len(base) > 1 else ""),
        ) if c]
        cols = base + [c for c in margin_cols if c not in base]
        for vintage in spec["vintages"]:
            url = API.format(vintage=vintage, cols=",".join(cols),
                             key=key)
            try:
                values, margins = _values(_get_json(url), spec)
            except CensusError:
                # vintage not shipped (404 fast) or API hiccup (retries
                # exhausted): try the next vintage, then fall to fixtures
                continue
            if CT in values and len(values) >= 40:
                return _rank(values, str(vintage), spec, margins)
    if fixture and fixture.exists():
        blob = json.loads(fixture.read_text())
        name_to_fips = {v: k.split("/")[-1]
                        for k, v in STATE_NAMES.items()}
        values = {name_to_fips.get(k, k): v
                  for k, v in blob["values"].items()}
        margins = {name_to_fips.get(k, k): v
                   for k, v in (blob.get("margins") or {}).items()}
        return _rank(values, blob["vintage"], spec, margins)
    return None
