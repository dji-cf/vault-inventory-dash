"""Snowflake connection + the cached snapshot loader.

Local runs read ``~/.snowflake/connections.toml``; the entry is selected by
``SNOWFLAKE_DEFAULT_CONNECTION_NAME`` and defaults to FANATICS_COLLECTIBLES_PROD
so ``streamlit run`` works with no extra env setup. Override either value at
launch:

    $env:SNOWFLAKE_DEFAULT_CONNECTION_NAME = "FANATICS_COLLECTIBLES_DEV"
    $env:SNOWFLAKE_WAREHOUSE = "MY_WH"

Deployed to the Streamlit-in-Snowflake CONTAINER runtime (SPCS under the hood)
there is no connections.toml and no browser for OAuth. Snowflake injects an
OAuth login token at /snowflake/session/token plus SNOWFLAKE_ACCOUNT /
SNOWFLAKE_HOST; we detect those and connect as the app's owner role.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import streamlit as st

import queries
import transforms as tx  # ordered aging categories; imports only pandas (no cycle)

_WAREHOUSE = os.getenv("SNOWFLAKE_WAREHOUSE") or "ANALYTICS_WAREHOUSE"

# Snowpark Container Services — and the Streamlit-in-Snowflake CONTAINER runtime,
# which is SPCS under the hood — mounts a short-lived OAuth login token here and
# sets SNOWFLAKE_ACCOUNT / SNOWFLAKE_HOST. Its presence means we are running
# INSIDE Snowflake rather than on a laptop.
_SPCS_TOKEN_PATH = "/snowflake/session/token"

# How long a pulled snapshot stays warm. The loader and the inner conn.query
# cache share this value and the same SQL text, so both layers fill and expire
# together and the freshness stamp cannot drift away from the data it describes.
_TTL = timedelta(hours=2)

# Floor on the drill-down chart's x-axis, in months. A SKU whose offers all fall in
# the last month or two keeps a window this wide, so the line occupies the slice of
# time it really covers instead of being stretched across the whole chart. Matches
# the sparkline's 12-month window, so the two read on the same timescale.
MIN_DETAIL_SLOTS = 12


def _running_in_snowflake() -> bool:
    """True when hosted by Streamlit-in-Snowflake or a Snowpark Container service."""
    if os.path.exists(_SPCS_TOKEN_PATH):
        return True
    try:
        from snowflake.snowpark.context import get_active_session

        get_active_session()
        return True
    except Exception:
        return False


# Local `streamlit run` ONLY: select the connections.toml entry. When hosted in
# Streamlit-in-Snowflake the runtime provides a connection named 'default';
# overriding SNOWFLAKE_DEFAULT_CONNECTION_NAME there makes the connector search
# for a named connection that does not exist ("Default connection ... cannot be
# found, known ones are ['default']"). So set it only when NOT hosted.
#
# NOTE the default is a real connection name, not the literal "default": this
# machine's connections.toml has no entry called "default", so that would break
# local runs outright.
if not _running_in_snowflake():
    _CONN_NAME = os.getenv("SNOWFLAKE_DEFAULT_CONNECTION_NAME") or "FANATICS_COLLECTIBLES_PROD"
    os.environ["SNOWFLAKE_DEFAULT_CONNECTION_NAME"] = _CONN_NAME


def _spcs_connection_kwargs() -> dict | None:
    """Connector kwargs for a standalone Snowpark Container Services run.

    Returns None when the SPCS login token is absent, so callers fall back to the
    connections.toml / in-DB session behaviour.
    """
    try:
        with open(_SPCS_TOKEN_PATH) as f:
            token = f.read()
    except OSError:
        return None
    return {
        "account": os.environ["SNOWFLAKE_ACCOUNT"],
        "host": os.environ["SNOWFLAKE_HOST"],
        "authenticator": "oauth",
        "token": token,
        "warehouse": _WAREHOUSE,
    }


@st.cache_resource(show_spinner=False)
def _connection():
    """One pooled Snowflake connection for the app session.

    Locally, naming the connection "snowflake" with no extra kwargs makes
    Streamlit call the connector with no args, which loads the entry selected by
    SNOWFLAKE_DEFAULT_CONNECTION_NAME. Hosted in Streamlit-in-Snowflake (either
    runtime) the platform supplies the session through its built-in 'default'
    connection, so again: no name override, no extra kwargs. Only a standalone
    SPCS *service* needs the injected OAuth token.
    """
    if _running_in_snowflake():
        try:
            conn = st.connection("snowflake", type="snowflake")
        except Exception:
            # Standalone SPCS service: no 'default' connection — use the token.
            spcs = _spcs_connection_kwargs()
            conn = (
                st.connection("snowflake", type="snowflake", **spcs)
                if spcs is not None
                else st.connection("snowflake", type="snowflake")
            )
    else:
        conn = st.connection("snowflake", type="snowflake")
    if _WAREHOUSE:
        try:
            conn.query(f"USE WAREHOUSE {_WAREHOUSE}", ttl=0)
        except Exception:
            pass
    return conn


# Measures arrive as Snowflake NUMBER -> Python Decimal, which pandas holds as
# object dtype; arithmetic and .sum() then behave unpredictably (Decimal/float
# TypeErrors). Coerce every one to float up front.
_NUMERIC_COLS = (
    "quantity_cases",
    "unit_cost_per_case",
    "inventory_value",
    "dealernet_price_per_case",
    "dn_price_80_per_case",
    "dn_listing_count",
    "year_priority",
    "market_value",
    "wholesale_value",
    "total_potential_profit",
    "margin_dollars_per_case",
    "markup_multiple",
    "margin_pct",
    "dn_product_id",
    "boxes_per_case",
    "packs_per_box",
    "cards_per_pack",
    "street_date_year",
)

# Text columns where SQL NULL must read as a real missing value rather than the
# string "None" once it reaches a formatter or a filter dropdown.
_TEXT_COLS = (
    "item_number",
    "item_key",
    "uom",
    "product_name",
    "brand",
    "brand_bucket",
    "box_type",
    "aging_bucket",
    "dealernet_name",
    "price_source",
    "year_match_type",
    "mapping_status",
    "street_date_month_label",
)


@st.cache_data(ttl=_TTL, show_spinner=False)
def load_snapshot_dates() -> list[date]:
    """Month-ends offered by the As-of picker, newest first (read-only, cached)."""
    df = _connection().query(queries.SNAPSHOT_DATES_SQL, ttl=_TTL)
    col = df.columns[0]
    return [pd.Timestamp(v).date() for v in df[col].dropna()]


@st.cache_data(ttl=_TTL, show_spinner="Loading vault inventory…")
def load_inventory(as_of: date | None = None) -> tuple[pd.DataFrame, datetime]:
    """The full SKU-grain snapshot, one row per ``item_number``.

    Returns ``(df, pulled_at)``. ``pulled_at`` is the UTC instant the SELECT
    actually ran, captured INSIDE the cached body so a cache HIT keeps the
    original pull time — that is what makes it a real freshness stamp instead of
    a render clock. ``st.cache_data.clear()`` (the ↻ Refresh button) forces a new
    pull and therefore a new stamp.

    ``as_of=None`` is Live (the open SCD2 record); a month-end date pins the
    version open on that day. Each value caches separately.
    """
    df = _connection().query(queries.inventory_sql(as_of), ttl=_TTL)
    pulled_at = datetime.now(timezone.utc)

    df.columns = [c.lower() for c in df.columns]

    for c in _NUMERIC_COLS:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")

    # Additive measures: a NULL would poison sums and the footer totals. The
    # ratio columns (margin_pct, markup_multiple) are deliberately NOT filled —
    # NULL there means "unpriced", which must render as an em dash, not 0%.
    # market_value and wholesale_value are likewise left NULL for unpriced rows:
    # pandas .sum() skips NaN, which is exactly the NULL-skipping Sum we want, so
    # filling them with 0.0 would change nothing but lose the "unpriced" signal.
    for c in ("quantity_cases", "inventory_value"):
        if c in df.columns:
            df[c] = df[c].fillna(0.0)

    for c in _TEXT_COLS:
        if c in df.columns:
            df[c] = df[c].astype("object").where(df[c].notna(), None)

    df["street_date"] = pd.to_datetime(df["street_date"], errors="coerce")
    df["dn_latest_date"] = pd.to_datetime(df["dn_latest_date"], errors="coerce")

    # street_date_year drives a filter dropdown, so it must be a clean nullable
    # integer — a float would render as "2024.0".
    if "street_date_year" in df.columns:
        df["street_date_year"] = df["street_date_year"].astype("Int64")

    # dn_product_id is interpolated into the drill-down's history query, so it must
    # be a clean nullable integer too: a float would render as "12504.0" and match
    # no Dealernet product, and int() of a NaN raises rather than returning NULL.
    # Int64 keeps an unmapped SKU as pd.NA, which the caller tests before querying.
    if "dn_product_id" in df.columns:
        df["dn_product_id"] = df["dn_product_id"].round().astype("Int64")

    # The SQL already assigns the bucket; making it an ORDERED categorical here is
    # what keeps the donuts, the legend and the filter dropdown in ramp order
    # (oldest last) and keeps empty buckets visible as zero rows.
    df["aging_bucket"] = tx.as_aging_category(df["aging_bucket"])

    # Oracle sends one brand under two spellings, so the raw column splits a
    # brand across two table rows, two sort positions, two export rows and two
    # entries in the Brands header fact. Fold them HERE — inside the cache, on
    # the whole snapshot — so the table, the sort, the export and the KPI all
    # agree; doing it at render time would fix the visible cell and leave the
    # header at 31. brand_oracle keeps the verbatim value and needs no entry in
    # _TEXT_COLS, having been copied after that loop already ran.
    df["brand_oracle"] = df["brand"]
    df["brand"] = tx.canonical_brand(df["brand"])

    # The SQL's ORDER BY sorts on the RAW brand, so merged spellings arrive
    # interleaved. Re-sort on the canonical value to restore the intended
    # default table order; mergesort is stable, so street_date ties hold.
    df = df.sort_values(["brand", "street_date"], kind="mergesort",
                        na_position="last").reset_index(drop=True)

    return df, pulled_at


@st.cache_data(ttl=_TTL, show_spinner="Loading Dealernet price history…")
def load_dn_price_history(as_of: date | None = None) -> dict[str, tuple[list[date], list[float]]]:
    """Monthly Dealernet case price per SKU for the Price Trend sparkline.

    Returns ``{item_key: (months, prices)}``. ``months`` is the fixed 12-month
    window from ``queries.trend_months(as_of)``, oldest first. ``prices`` is
    aligned to it, with NaN for a month that had no Dealernet case orders. Gaps
    are never filled with 0, because a zero would read as a price collapse. SKUs
    with no orders in the window are absent; the renderer treats a missing key
    as "Insufficient price history".
    """
    months = queries.trend_months(as_of)
    df = _connection().query(queries.dn_price_history_sql(as_of), ttl=_TTL)
    if df.empty:
        return {}
    df.columns = [c.lower() for c in df.columns]
    df["month_start"] = pd.to_datetime(df["month_start"], errors="coerce").dt.date
    df["case_price"] = pd.to_numeric(df["case_price"], errors="coerce")
    grid = (df.pivot_table(index="item_key", columns="month_start",
                           values="case_price", aggfunc="mean")
              .reindex(columns=months))
    return {str(k): (months, [float(v) for v in vals])
            for k, vals in zip(grid.index, grid.to_numpy())}


@st.cache_data(ttl=_TTL, show_spinner=False)
def load_sku_price_history(
    product_id, as_of: date | None = None
) -> tuple[list[date], list[float], list[int]]:
    """Monthly Dealernet case price + offer count for ONE product.

    Returns ``(months, prices, counts)``, three parallel lists aligned to the
    window from ``queries.detail_months(as_of)``, oldest first. A month with no
    Dealernet case offers carries ``NaN`` price and ``0`` count — never a zero
    price, which would read as a collapse rather than an absence (the same rule
    load_dn_price_history follows).

    LEADING empty months are trimmed, so a product whose offers only begin part
    way through the window renders the months it has rather than a line crammed
    into the right-hand third. Interior and trailing gaps are kept: a trailing gap
    is the meaningful fact that nothing has traded lately.

    Keyed per product, so each SKU the reader opens caches separately under the
    shared TTL. ``show_spinner=False``: the panel is already on screen and a
    spinner on every row click reads as a fault.
    """
    months = queries.detail_months(as_of)
    df = _connection().query(
        queries.detail_price_history_sql(product_id, as_of), ttl=_TTL)
    if df.empty:
        return [], [], []
    df.columns = [c.lower() for c in df.columns]
    df["month_start"] = pd.to_datetime(df["month_start"], errors="coerce").dt.date
    df["case_price"] = pd.to_numeric(df["case_price"], errors="coerce")
    df["n_offers"] = pd.to_numeric(df["n_offers"], errors="coerce")

    by_month = df.set_index("month_start")
    prices = [float(by_month["case_price"].get(m, float("nan"))) for m in months]
    counts = [int(by_month["n_offers"].get(m, 0) or 0) for m in months]

    first = next((i for i, v in enumerate(prices) if not pd.isna(v)), None)
    if first is None:
        return [], [], []
    # Trim the leading empties, but never below MIN_DETAIL_SLOTS months. Trimming
    # all the way would stretch a two-month series across the full chart width,
    # where it reads as a long, confident trend; keeping a floor leaves it sitting
    # in the right-hand slice of a longer axis, which is what it actually is.
    first = min(first, max(0, len(months) - MIN_DETAIL_SLOTS))
    return months[first:], prices[first:], counts[first:]
