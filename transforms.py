"""Formatters, filtering, and aggregation — the measure layer.

Everything here is a pure function over the snapshot frame from ``data.py``.
The formatters are deliberate ports of the JavaScript in
``vault_inventory_dashboard.html`` and reproduce its output character for
character, including its asymmetries (``fmt_abbr`` switches to K at 1e3 while
``fmtq_abbr`` waits until 1e4). If a figure renders differently from the HTML
template, that is a bug here, not a design change.

Design contract, inherited from the sibling relic dashboard: **only additive
measures are ever summed, and every ratio is derived at render time from those
sums.** Averaging a column of per-row ratios gives a different (wrong) answer for
footer and KPI figures, so ``table_totals`` recomputes ``margin_pct`` as
Σprofit / Σwholesale rather than averaging the per-SKU margins.
"""
from __future__ import annotations

import io
import math

import pandas as pd

# Dealernet wholesale discount. Mirrors the 0.8 literals in queries.INVENTORY_SQL
# (dn_price_80_per_case, wholesale_value and the margin columns); change both
# together, along with DISCLAIMERS.md.
WHOLESALE_FACTOR = 0.8

# ── null rendering ────────────────────────────────────────────────────────────
# The template's em dash. Every formatter returns it for None/NaN so an unpriced
# SKU reads as "no data" instead of "$0".
NULL_CELL = "—"


def _is_null(v) -> bool:
    if v is None:
        return True
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):  # arrays / non-scalars are never "null" here
        return False


def _jsround(v: float) -> int:
    """JavaScript ``Math.round`` semantics: halves go toward +infinity.

    Python's built-in ``round`` is banker's rounding (``round(2.5) == 2``), which
    would disagree with the HTML template on exact-half cents. Used for every
    money and quantity figure so the two renderings tie out.
    """
    return math.floor(float(v) + 0.5)


# ── formatters (ports of fmt / fmtAbbr / fmtQ / fmtQAbbr / fmtPct / fmtMult) ──
def fmt(v) -> str:
    """Whole dollars: ``$1,234``."""
    if _is_null(v):
        return NULL_CELL
    return "$" + f"{_jsround(v):,}"


def fmt_abbr(v) -> str:
    """Abbreviated dollars: ``$1.2B`` / ``$1.2M`` / ``$12K`` / ``$123``.

    Note the K branch rounds to whole thousands (matching the template), so
    $12,400 reads ``$12K`` — not ``$12.4K``.
    """
    if _is_null(v):
        return NULL_CELL
    v = float(v)
    a = abs(v)
    if a >= 1e9:
        return f"${v / 1e9:.1f}B"
    if a >= 1e6:
        return f"${v / 1e6:.1f}M"
    if a >= 1e3:
        return "$" + f"{_jsround(v / 1e3):,}" + "K"
    return "$" + f"{_jsround(v):,}"


def fmtq(v) -> str:
    """Whole quantity: ``1,234``."""
    if _is_null(v):
        return NULL_CELL
    return f"{_jsround(v):,}"


def fmtq_cases(v) -> str:
    """Per-row case quantity: whole as ``1,234``, a fractional -DB case
    equivalent as up to 2 decimals (``1.25``, ``0.45``) rather than rounding a
    few boxes down to ``0``."""
    if _is_null(v):
        return NULL_CELL
    v = float(v)
    if abs(v - round(v)) < 1e-9:
        return fmtq(v)
    return f"{v:,.2f}".rstrip("0").rstrip(".")


def fmtq_abbr(v) -> str:
    """Abbreviated quantity: ``1.2M`` / ``12K`` / ``123``.

    The K threshold is 1e4, not 1e3 — so 11,292 cases reads ``11K`` while 999
    stays ``999``. That asymmetry against ``fmt_abbr`` is in the template.
    """
    if _is_null(v):
        return NULL_CELL
    v = float(v)
    a = abs(v)
    if a >= 1e6:
        return f"{v / 1e6:.1f}M"
    if a >= 1e4:
        return f"{_jsround(v / 1e3):,}K"
    return f"{_jsround(v):,}"


def fmt_pct(v) -> str:
    """Fraction to one decimal: ``0.1234`` -> ``12.3%``."""
    if _is_null(v):
        return NULL_CELL
    return f"{float(v) * 100:.1f}%"


def fmt_mult(v) -> str:
    """Multiple: ``2.34×``."""
    if _is_null(v):
        return NULL_CELL
    return f"{float(v):.2f}×"


_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fmt_date(v) -> str:
    """``Sep 1, 2026`` — no zero padding on the day, matching the template."""
    if _is_null(v):
        return NULL_CELL
    ts = pd.Timestamp(v)
    return f"{_MON[ts.month - 1]} {ts.day}, {ts.year}"


def fmt_int(v) -> str:
    """Pack-config integers. Blank (not an em dash) when absent, since the
    template prints these bare next to '×' separators."""
    if _is_null(v):
        return NULL_CELL
    return f"{int(float(v)):,}"


# ── ordered categories + the shared aging encoding ────────────────────────────
# Sequential ramp, oldest = most saturated. The donut arcs and the table's Aging
# Bucket chips read from this one map, which is what makes them a shared encoding.
AGING_ORDER = ["0-3 Months", "3-6 Months", "6-12 Months", "12-24 Months", "24+ Months"]
AGING_UNKNOWN = "Unknown"

AGING_COLOR = {
    "0-3 Months": "#93b4dc",
    "3-6 Months": "#4d7ab8",
    "6-12 Months": "#2f5d96",
    "12-24 Months": "#b5822a",
    "24+ Months": "#a8332b",
    AGING_UNKNOWN: "#b8c2d4",
}

# 'Unknown' sorts last: the SQL emits it only for a NULL street date, which is an
# absence of information rather than a point on the age ramp.
_AGING_CATEGORIES = AGING_ORDER + [AGING_UNKNOWN]


def as_aging_category(s: pd.Series) -> pd.Series:
    """Aging bucket as an ORDERED categorical, so ramp order survives groupby.

    Any value the SQL did not produce (it should produce none) falls to
    ``Unknown`` rather than NaN, which keeps it visible and keeps totals whole.
    """
    out = pd.Series(pd.Categorical(s, categories=_AGING_CATEGORIES, ordered=True),
                    index=s.index)
    # AGING_UNKNOWN is always one of the declared categories, so this fill cannot
    # widen the category set or disturb the ordering.
    return out.fillna(AGING_UNKNOWN)


# Categorical palette carried over verbatim from the template (LINE_PALETTE) and
# the sibling relic dashboard's charts.py — identical values in all three places.
LINE_PALETTE = [
    "#4d7ab8", "#16a34a", "#dc2626", "#b5822a", "#7c3aed", "#0891b2",
    "#be185d", "#4b5563", "#ca8a04", "#059669", "#9333ea", "#e11d48",
    "#2563eb", "#65a30d", "#c2410c", "#0f766e", "#a21caf", "#78716c",
    "#1d4ed8", "#15803d",
]
OTHER_GRAY = "#9ca3af"

# Workbook ordering. Indexing colour by THIS list rather than by the filtered
# result means a bucket keeps its colour no matter what the filter leaves behind.
BRAND_ORDER = ["Baseball", "Basketball", "Entertainment", "Football", "Other",
               "Contact Sports", "Soccer", "NIL", "Formula One", "Tennis"]


def brand_color(bucket) -> str:
    """Stable colour per brand bucket; 'Other' is always gray.

    'Other' is a catch-all — the SQL COALESCEs every unmapped brand into it — so
    it deliberately reads as the neutral residual rather than as a real category.
    """
    if bucket == "Other":
        return OTHER_GRAY
    label = str(bucket)
    try:
        i = BRAND_ORDER.index(label)
    except ValueError:
        i = len(BRAND_ORDER)
    return LINE_PALETTE[i % len(LINE_PALETTE)]


# ── brand naming drift ────────────────────────────────────────────────────────
# Oracle sends one brand under two spellings — an acronym and the spelled-out
# name — and the vault view stores whichever the order used. Left alone that
# splits a brand in two everywhere the raw brand column surfaces: the table's
# BRAND cell, the sort, the export, and the Brands header fact (31 instead of
# 20). Each key below is a long form folded onto the acronym Oracle itself uses;
# the acronyms need no entry, they are already the target.
#
# Deliberately covers ONLY pairs where BOTH spellings exist in the source view's
# open records. Lone codes are left verbatim — MCD (McDonalds All American) and
# TRB (Top Rank Boxing) are opaque but they are not duplicates, and inventing a
# label for them here would be a second, unrelated change. Keys are UPPER+TRIM
# because Oracle's casing drifts, which is also why ``brand_mapping`` in
# queries.py carries 'major league baseball' next to 'MAJOR LEAGUE BASEBALL'.
# Every decoding came from the code's own PRODUCT_NAME in the vault view.
BRAND_CANON = {
    "MAJOR LEAGUE BASEBALL": "MLB",
    "NATIONAL BASKETBALL ASSOCIATION": "NBA",
    "NATIONAL FOOTBALL LEAGUE": "NFL",
    "ULTIMATE FIGHTING CHAMPIONSHIP": "UFC",
    "WORLD WRESTLING ENTERTAINMENT": "WWE",
    "DISNEY": "DIS",
    "MARVEL": "MRV",
    "STAR WARS": "STW",
    "TENNIS": "TEN",
    "UEFA CHAMPIONS LEAGUE": "CHP",
    # FOR's rows are hidden by the dashboard's own quantity > 0 rule today, so
    # only the long form currently reaches the table. Folded anyway: both
    # spellings are live in the view's open records, and the split would
    # reappear the moment a FOR row gains quantity.
    "FORMULA 1 RACING": "FOR",
    # 'Brand Other' is not a brand, it is the VeeFriends line under a
    # placeholder label; VFR is the same product. Both bucket to 'Other'.
    "BRAND OTHER": "VFR",
}


def canonical_brand(s: pd.Series) -> pd.Series:
    """Fold each long-form brand spelling onto its Oracle acronym.

    Anything absent from ``BRAND_CANON`` passes through verbatim, including
    NULL — an unrecognised brand must stay visible under its own name rather
    than collapse into a catch-all, which is the trap ``brand_bucket``'s 'Other'
    COALESCE already sets (README caveat 3).

    Deliberately does NOT touch ``brand_bucket``: by rule that column is keyed
    on the RAW brand in SQL, so CHP buckets as 'Other' while UEFA CHAMPIONS
    LEAGUE buckets as 'Soccer' (likewise TRB vs TOP RANK BOXING). Re-deriving
    the bucket from the canonical name here would move ~$167k out of 'Other'
    into 'Soccer' — defensible, but a change to the bucket rule, which belongs
    in the SQL ``brand_mapping``, not here. So a merged brand can legitimately
    show two bucket values in the table, and the bar charts are unaffected.
    """
    # astype(str) renders a null as the string "None", which is not a key, so a
    # null brand falls through the where() and stays null.
    key = s.astype(str).str.upper().str.strip()
    return s.where(~key.isin(BRAND_CANON), key.map(BRAND_CANON))


# Mapping-status toggle: display label -> code, and code -> the value to match.
MAPPING_OPTS = {"All": "A", "Mapped": "S", "No Price": "O"}
MAPPING_LABELS = {"A": "All Mapping", "S": "Mapped", "O": "No Price"}
_MAPPING_MATCH = {"S": "Mapped", "O": "No Price"}


# ── filtering (port of filteredRows) ─────────────────────────────────────────
# (session-state key, dataframe column) for the five dropdown filters, in the
# template's on-screen order.
FILTER_SPECS = [
    ("f_brand_bucket", "brand_bucket", "All Brand Buckets"),
    ("f_aging", "aging_bucket", "All Aging Buckets"),
    ("f_year", "street_date_year", "All Street Years"),
    ("f_box_type", "box_type", "All Box Types"),
    ("f_price_source", "price_source", "All Price Sources"),
]


def filter_options(df: pd.DataFrame) -> dict[str, list[str]]:
    """Dropdown options per filter, as strings, in the template's order.

    Derived from the FULL snapshot, not the filtered view, so the option lists
    stay stable as the user narrows down — the template does the same. NULLs are
    excluded, which is why picking a Price Source implicitly drops unmapped SKUs.
    """
    out: dict[str, list[str]] = {}
    for key, col, _all_label in FILTER_SPECS:
        vals = df[col].dropna().unique().tolist()
        if col == "aging_bucket":
            order = {v: i for i, v in enumerate(_AGING_CATEGORIES)}
            vals = sorted(vals, key=lambda v: order.get(v, len(order)))
        elif col == "brand_bucket":
            order = {v: i for i, v in enumerate(BRAND_ORDER)}
            vals = sorted(vals, key=lambda v: (order.get(v, len(order)), str(v)))
        else:
            # Numeric-aware ordering so street years sort 2023, 2024, 2026 and
            # not as zero-padded-less strings.
            try:
                vals = sorted(vals, key=lambda v: (0, float(v), ""))
            except (TypeError, ValueError):
                vals = sorted(vals, key=lambda v: (1, 0.0, str(v)))
        out[key] = [_opt_str(v) for v in vals]
    return out


def _opt_str(v) -> str:
    """Option value as the string the dropdown shows and the filter compares.

    Street year arrives as a nullable Int64 whose scalar is a float; ``2024.0``
    would neither read nor match correctly.
    """
    if isinstance(v, float) and float(v).is_integer():
        return str(int(v))
    return str(v)


def apply_filters(df: pd.DataFrame, *, mapping: str = "A", search: str = "",
                  selections: dict[str, str] | None = None) -> pd.DataFrame:
    """The template's ``filteredRows``: mapping toggle, text search, then dropdowns.

    ``mapping`` is a code from ``MAPPING_OPTS``. ``search`` matches product name
    OR item number, case-insensitively. ``selections`` maps a ``FILTER_SPECS``
    key to a chosen option string; ``""`` means "all".
    """
    out = df
    want = _MAPPING_MATCH.get(mapping)
    if want is not None:
        out = out[out["mapping_status"] == want]

    q = (search or "").strip().lower()
    if q:
        hay = (out["product_name"].fillna("").astype(str).str.lower()
               + "\x00" + out["item_number"].fillna("").astype(str).str.lower())
        out = out[hay.str.contains(q, regex=False)]

    for key, col, _all_label in FILTER_SPECS:
        chosen = (selections or {}).get(key, "")
        if chosen:
            # Compare as strings, as the template does, so an Int64 street year
            # and its dropdown label agree without dtype juggling.
            out = out[out[col].map(lambda v: _opt_str(v) if not _is_null(v) else None) == chosen]
    return out


# ── sorting ───────────────────────────────────────────────────────────────────
def sort_view(df: pd.DataFrame, col: str, ascending: bool) -> pd.DataFrame:
    """``df`` ordered by ``col``: the product table's row order.

    Nulls sort LAST whichever direction the column is going - an unpriced SKU is
    not "the cheapest", which is what na_position would otherwise imply on an
    ascending price sort. Mergesort is stable, so ties keep ``df``'s own order
    in BOTH directions.
    """
    return df.sort_values(col, ascending=ascending, na_position="last", kind="mergesort")


def sort_ranks(df: pd.DataFrame, cols) -> dict[str, list[int | None]]:
    """Per column, every row's rank in ascending order, in ``df``'s row order.

    Equal values share a rank and a null has none (``None``). This is what lets
    the browser re-order the table the instant a header is clicked: ordering the
    rows by rank (reversed for descending), nulls last, ties by original
    position, reproduces ``sort_view`` exactly, with no value parsing and no
    type-specific comparison in JavaScript.
    """
    out: dict[str, list[int | None]] = {}
    for col in cols:
        # sort=True numbers the distinct values in the same order sort_values
        # puts them in (category order for the aging bucket); a null is -1.
        codes, _uniques = pd.factorize(df[col], sort=True)
        out[col] = [None if c < 0 else int(c) for c in codes]
    return out


# ── aggregation ───────────────────────────────────────────────────────────────
def _dcount(df: pd.DataFrame, col: str) -> int:
    return int(df[col].dropna().nunique())


def header_meta(df: pd.DataFrame) -> dict:
    """The header's right-hand facts plus the mapping split.

    ``brands`` counts the CANONICAL brand — ``data.load_inventory`` folds
    Oracle's duplicate spellings (MLB / MAJOR LEAGUE BASEBALL) onto one label
    via ``canonical_brand``, so this reads 20 where the raw column has 31
    spellings. ``brand_oracle`` still carries the verbatim Oracle value.

    Counting ``brand_bucket`` instead would still be wrong, for the original
    reason: the bucket folds every unmapped brand into 'Other', which would
    understate the real brand spread.
    """
    mapped = int((df["mapping_status"] == "Mapped").sum())
    return {
        "skus": _dcount(df, "item_number"),
        "brands": _dcount(df, "brand"),
        "total_val": float(df["inventory_value"].sum()),
        "mapped": mapped,
        "no_price": int(len(df)) - mapped,
    }


# ── Royalty and other costs in the margin ────────────────────────────────────
# Agreed in the 2026-12-08 call (Ariel Charnowitz, James Dillon, Dan Chen):
# margin = Wholesale Value - Inventory Value - royalty - other costs.
# * Royalty rides the WHOLESALE (80%) basis, like every other margin measure in
#   the table. Rate = Card Plan L1 + L2 wholesale rate (queries.ROYALTY_RATE_SQL).
# * Pre-press, photo and product development are already expensed (Ariel), so the
#   only other cost is freight, about 1% of value. One switch each, below.
# Inventory Value is untouched: it stays the actual carrying cost (James, 12/7).
ROYALTY_ON = True
# Freight is OFF as of 2026-12-14 (Dan Chen, per James Dillon: do not account for
# freight for now). Set back to 0.01 to restore it: the KPI label, tooltip,
# Snapshot cell and export column all follow this one switch.
FREIGHT_PCT = 0.0

# Columns apply_royalty adds; NUMERIC for the export and the snapshot panel.
ROYALTY_COLS = ("royalty_rate", "licensor1_rate", "licensor2_rate",
                "royalty_cost", "freight_cost",
                "total_potential_profit_pre_royalty", "margin_pct_pre_royalty",
                "margin_dollars_per_case_pre_royalty")


def apply_royalty(df: pd.DataFrame, rates: pd.DataFrame | None) -> pd.DataFrame:
    """Net royalty and freight out of the margin columns, in place of the SQL's.

    ``rates`` is ``queries.ROYALTY_RATE_SQL``'s result (lower-case columns, one
    row per ``sku9``), or None / empty when that pull failed.

    A SKU with no product-group rate is never given 0%: it takes the
    cost-weighted average rate of its brand, else of the whole vault, and
    ``royalty_rate_source`` says which, so the reader can see it is an estimate.
    ``royalty_rate_source`` is ``"No rate"`` only when nothing at all matched.

    The SQL's pre-royalty figures are kept as ``*_pre_royalty`` columns.
    """
    out = df.copy()
    before = len(out)
    out["sku9"] = out["item_number"].astype(str).str[:9]

    keep = ["sku9", "royalty_product_group", "royalty_league",
            "licensor1_rate", "licensor2_rate", "royalty_rate", "royalty_match"]
    if rates is not None and not rates.empty:
        r = rates.copy()
        r.columns = [c.lower() for c in r.columns]
        for c in ("licensor1_rate", "licensor2_rate", "royalty_rate"):
            r[c] = pd.to_numeric(r[c], errors="coerce")
        if not r["sku9"].is_unique:
            raise ValueError("royalty rates must be one row per sku9")
        out = out.merge(r[keep], on="sku9", how="left")
    else:
        for c in keep[1:]:
            out[c] = pd.NA if c in ("royalty_product_group", "royalty_league", "royalty_match") else float("nan")
    if len(out) != before:
        raise AssertionError("royalty-rate merge changed the SKU grain")

    out["royalty_rate_source"] = out["royalty_match"].where(out["royalty_rate"].notna(), None)
    out["royalty_rate_source"] = out["royalty_rate_source"].map(
        lambda v: None if v is None or pd.isna(v) else "Product group")

    # Fallbacks for unmatched SKUs: brand average, then vault average (cost-weighted).
    has = out["royalty_rate"].notna() & (out["inventory_value"] > 0)
    w = out.loc[has, "inventory_value"]
    overall = float((out.loc[has, "royalty_rate"] * w).sum() / w.sum()) if w.sum() > 0 else None
    by_brand = (
        (out.loc[has, "royalty_rate"] * w).groupby(out.loc[has, "brand"]).sum()
        / w.groupby(out.loc[has, "brand"]).sum()
    ) if has.any() else pd.Series(dtype=float)
    missing = out["royalty_rate"].isna()
    brand_rate = out.loc[missing, "brand"].map(by_brand)
    use_brand = missing & out.index.isin(brand_rate.dropna().index)
    out.loc[use_brand, "royalty_rate"] = brand_rate.dropna()
    out.loc[use_brand, "royalty_rate_source"] = "Brand average"
    still = out["royalty_rate"].isna()
    if overall is not None:
        out.loc[still, "royalty_rate"] = overall
        out.loc[still, "royalty_rate_source"] = "Vault average"
    else:
        out.loc[still, "royalty_rate_source"] = "No rate"

    # Keep the SQL's pre-royalty figures, then recompute the margin columns.
    out["total_potential_profit_pre_royalty"] = out["total_potential_profit"]
    out["margin_pct_pre_royalty"] = out["margin_pct"]
    out["margin_dollars_per_case_pre_royalty"] = out["margin_dollars_per_case"]

    rate = out["royalty_rate"].fillna(0.0) if ROYALTY_ON else 0.0
    freight = FREIGHT_PCT
    ws = out["wholesale_value"]                     # NaN for unpriced SKUs: stays NaN
    out["royalty_cost"] = ws * rate
    out["freight_cost"] = ws * freight
    out["total_potential_profit"] = (ws - out["inventory_value"]
                                     - out["royalty_cost"] - out["freight_cost"]).round(2)
    out["margin_dollars_per_case"] = (out["dn_price_80_per_case"] * (1 - rate - freight)
                                      - out["unit_cost_per_case"]).round(2)
    out["margin_pct"] = (out["total_potential_profit"] / ws.where(ws != 0)).round(4)
    return out


def royalty_summary(df: pd.DataFrame) -> dict:
    """Counts behind the royalty caption: how many SKUs carry an estimated rate."""
    src = df.get("royalty_rate_source")
    if src is None:
        return {"exact": 0, "estimated": 0, "none": 0, "est_value": 0.0}
    est = src.isin(["Brand average", "Vault average"])
    return {
        "exact": int((src == "Product group").sum()),
        "estimated": int(est.sum()),
        "none": int((src == "No rate").sum()),
        "est_value": float(df.loc[est, "inventory_value"].sum()),
    }


def _sum(df: pd.DataFrame, col: str) -> float:
    return float(df[col].sum()) if col in df.columns else 0.0


def stat_cards(df: pd.DataFrame) -> dict:
    """The six KPI figures, in card order.

    Three subtleties, each a deliberate rule:

    * The value figures read ``wholesale_value`` (80% of the Dealernet price x
      qty), the same basis as the table's Wholesale Value column and footer, so
      the KPI ties to the footer. The gross 100% ``market_value`` appears only in
      the SKU Snapshot.
    * ``margin`` is after royalty and freight (``apply_royalty``): it also takes
      out the summed ``royalty_cost`` and ``freight_cost``.
    * ``margin`` nets the wholesale value of PRICED SKUs against the valuation of
      ALL SKUs, so unpriced inventory drags it down. That is intended: the card
      stays conservative when coverage is incomplete (see MARGIN_CAVEAT.md). It
      therefore differs from the Potential Profit footer, which covers priced
      SKUs only.
    * ``markup`` uses priced rows for BOTH numerator and denominator, so it is a
      like-for-like multiple and does not inherit that drag.
    """
    priced = df[df["dealernet_price_per_case"].notna()]
    inv_val = float(df["inventory_value"].sum())
    ws_val = float(df["wholesale_value"].sum())
    priced_inv = float(priced["inventory_value"].sum())
    priced_ws = float(priced["wholesale_value"].sum())
    cases = float(df["quantity_cases"].sum())
    return {
        "products": _dcount(df, "product_name"),
        "brand_buckets": _dcount(df, "brand_bucket"),
        "skus": _dcount(df, "item_number"),
        "box_types": _dcount(df, "box_type"),
        "cases": cases,
        "inv_val": inv_val,
        "ws_val": ws_val,
        "priced_skus": int(len(priced)),
        "margin": ws_val - inv_val - _sum(df, "royalty_cost") - _sum(df, "freight_cost"),
        "royalty": _sum(df, "royalty_cost"),
        "freight": _sum(df, "freight_cost"),
        "markup": (priced_ws / priced_inv) if priced_inv else None,
    }


def aging_composition(df: pd.DataFrame, value_col: str, *,
                      selected: str | None = None) -> list[dict]:
    """Rows for one aging donut: every bucket, in ramp order, zero-filled.

    Buckets with no rows are kept at 0 so the legend is a stable five (or six)
    entries regardless of the filter. 'Unknown' appears only if present, or
    when it is the chart's ``selected`` bucket, so a picked 'Unknown' always
    keeps a legend row to click off again.
    """
    grouped = df.groupby("aging_bucket", observed=False)[value_col].sum()
    buckets = list(AGING_ORDER)
    if float(grouped.get(AGING_UNKNOWN, 0.0)) != 0.0 or selected == AGING_UNKNOWN:
        buckets.append(AGING_UNKNOWN)
    return [{"label": b, "value": float(grouped.get(b, 0.0)), "color": AGING_COLOR[b]}
            for b in buckets]


def brand_composition(df: pd.DataFrame, value_col: str) -> list[dict]:
    """Rows for one brand-bucket bar chart, largest first.

    Zero-value buckets are dropped (an empty bar carries no information), but
    NEGATIVE ones are kept — they are real, caused by the retained non-positive
    quantity SKUs, and hiding them would break the tie to the KPI total.
    """
    grouped = df.groupby("brand_bucket", observed=True)[value_col].sum()
    rows = [{"label": str(k), "value": float(v), "color": brand_color(k)}
            for k, v in grouped.items() if float(v) != 0.0]
    rows.sort(key=lambda r: r["value"], reverse=True)
    return rows


def brand_markup(df: pd.DataFrame) -> list[dict]:
    """Σwholesale ÷ Σinventory_value per bucket, PRICED rows only, largest first.

    Same basis as the KPI markup chip (``stat_cards``): priced means a Dealernet
    price per case, and the multiple is recomputed from sums, never averaged per
    row, so a bucket's bar equals the chip filtered to that bucket. A bucket with
    no priced row, or whose priced cost sums to <= 0, has no meaningful multiple
    and is dropped.
    """
    priced = df[df["dealernet_price_per_case"].notna()]
    rows = []
    for k, grp in priced.groupby("brand_bucket", observed=True):
        inv = float(grp["inventory_value"].sum())
        if inv <= 0:
            continue
        ws = float(grp["wholesale_value"].sum())
        rows.append({
            "label": str(k), "value": ws / inv, "color": brand_color(k),
            "tip": f"{fmt_abbr(ws)} wholesale ÷ {fmt_abbr(inv)} cost",
        })
    rows.sort(key=lambda r: r["value"], reverse=True)
    return rows


# Columns whose footer total is a plain sum. Ratio columns are absent by design.
_SUMMABLE = ("quantity_cases", "inventory_value", "wholesale_value",
             "total_potential_profit", "dn_listing_count",
             "royalty_cost", "freight_cost")


def table_totals(df: pd.DataFrame) -> dict:
    """Footer totals for the product table.

    ``margin_pct`` is recomputed from the summed additive columns
    (Σprofit / Σwholesale) rather than averaged across rows — averaging per-SKU
    margins would weight a 1-case SKU the same as a 1,000-case one.
    """
    totals = {c: float(df[c].sum()) for c in _SUMMABLE if c in df.columns}
    ws = totals.get("wholesale_value", 0.0)
    totals["margin_pct"] = (totals.get("total_potential_profit", 0.0) / ws) if ws else None
    totals["_rows"] = int(len(df))
    return totals


def nonpositive_qty_count(df: pd.DataFrame) -> int:
    """SKUs carrying no positive on-hand quantity.

    The query keeps every ``-CSE`` / ``-DB`` row regardless of quantity, so these
    are expected, not corrupt. Surfaced in the UI so zero and negative rows are
    not read as a bug.
    """
    return int((df["quantity_cases"] <= 0).sum())


def drop_empty_skus(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Hide SKUs with 0 on-hand quantity AND $0 inventory cost.

    The query keeps every ``-CSE`` / ``-DB`` row regardless of quantity, which
    leaves fully empty SKUs (e.g. FGC007132-CSE) in the table. Dropped here, in
    the app, so the Snowflake query stays unchanged. Returns the kept frame and
    the number of rows hidden.
    """
    empty = (df["quantity_cases"].fillna(0) == 0) & (df["inventory_value"].fillna(0) == 0)
    return df.loc[~empty].reset_index(drop=True), int(empty.sum())


# ── export ────────────────────────────────────────────────────────────────────
# Display order and headers mirror the on-screen table, so an exported file reads
# like a screenshot of it.
_EXPORT_COLS = [
    ("product_name", "Product Name (Oracle)"),
    ("dealernet_name", "Dealernet Name"),
    ("box_type", "Box Type"),
    ("item_number", "Item Number"),
    ("uom", "UOM"),
    ("brand_bucket", "Brand Bucket"),
    ("quantity_cases", "Qty (Cases)"),
    ("street_date", "Street Date"),
    ("aging_bucket", "Aging Bucket"),
    ("brand", "Brand"),
    ("brand_oracle", "Brand (Oracle raw)"),
    ("inventory_value", "Inventory Value"),
    ("boxes_per_case", "Boxes / Case"),
    ("packs_per_box", "Packs / Box"),
    ("cards_per_pack", "Cards / Pack"),
    ("unit_cost_per_case", "Unit Cost / Case"),
    ("dealernet_price_per_case", "DN Price / Case (100%)"),
    ("dn_price_80_per_case", "DN Price / Case (80%)"),
    ("market_value", "Market Value (100%)"),
    ("wholesale_value", "Wholesale Value"),
    ("margin_pct", "Margin %"),
    ("total_potential_profit", "Potential Profit"),
    ("margin_dollars_per_case", "Margin $ / Case"),
    ("markup_multiple", "Markup Multiple"),
    ("royalty_product_group", "Royalty Product Group"),
    ("royalty_rate", "Royalty Rate (wholesale L1+L2)"),
    ("royalty_rate_source", "Royalty Rate Source"),
    ("royalty_cost", "Royalty Cost"),
    *((("freight_cost", "Freight Cost"),) if FREIGHT_PCT else ()),
    ("total_potential_profit_pre_royalty", "Potential Profit (pre-royalty)"),
    ("price_source", "Price Source"),
    ("dn_listing_count", "DN Trades"),
    ("dn_latest_date", "DN Latest"),
    ("year_match_type", "Year Match Type"),
]


def export_frame(df: pd.DataFrame) -> pd.DataFrame:
    """The filtered frame as raw typed values under display headers.

    Values stay numeric and dates stay dates — the point of an export is that the
    recipient can pivot and sum it, which formatted strings would prevent.
    """
    cols = [(c, h) for c, h in _EXPORT_COLS if c in df.columns]
    out = df[[c for c, _ in cols]].copy()
    out.columns = [h for _, h in cols]
    for c in ("Street Date", "DN Latest"):
        if c in out.columns:
            out[c] = pd.to_datetime(out[c], errors="coerce").dt.date
    if "Aging Bucket" in out.columns:
        out["Aging Bucket"] = out["Aging Bucket"].astype(str)
    return out


def to_excel(df: pd.DataFrame, sheet_name: str = "inventory") -> tuple[bytes, str, str]:
    """``(payload, filename_suffix, mime)`` for a download button.

    Degrades to CSV when openpyxl is unavailable (it is pinned in
    pyproject.toml, but the warehouse runtime ships a fixed dependency set).
    The suffix and MIME travel WITH the bytes so a CSV fallback is never served
    under an .xlsx name — a file that no spreadsheet will open.
    """
    buf = io.BytesIO()
    try:
        with pd.ExcelWriter(buf, engine="openpyxl") as w:
            df.to_excel(w, index=False, sheet_name=sheet_name)
    except Exception:
        return (df.to_csv(index=False).encode("utf-8"), "csv", "text/csv")
    return (
        buf.getvalue(),
        "xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
