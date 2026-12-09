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

import logging
import os
import threading
import time
from dataclasses import dataclass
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

# How long a pulled snapshot is served without question. Past this age it is
# STILL served, at once, while a background thread re-pulls it - see _SwrCache.
# So this is the refresh cadence while the dashboard is in use, not a moment at
# which somebody's click stops to wait for Snowflake.
_FRESH_FOR = timedelta(hours=2)

# The oldest snapshot that may be shown at all. Past this the caller blocks on a
# fresh pull instead, exactly as a cold start does. Half a day is deliberate: a
# snapshot from earlier the same working day opens instantly (and refreshes
# behind the page), while one left over from the previous evening is re-pulled
# before anyone sees it.
_MAX_STALE = timedelta(hours=12)

# After a failed pull, or a pull whose price history failed, how long before a
# background pull is tried again. Stops a Snowflake outage from being re-queried
# on every rerun.
_RETRY_AFTER = timedelta(minutes=5)

# Upper bound on one statement, in seconds. The slowest pull measured (the
# inventory statement, cold) took 34s; this only turns a hung statement into an
# error instead of a refresh that never ends.
_QUERY_TIMEOUT_S = 300

_LOG = logging.getLogger(__name__)

# Floor on the drill-down chart's x-axis, in months. A SKU whose trades all fall in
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


# ══════════════════════════════════════════════════════════════════════════════
# CACHE
# ══════════════════════════════════════════════════════════════════════════════
class _SwrCache:
    """Process-wide stale-while-revalidate cache for the Snowflake pulls.

    ``st.cache_data(ttl=...)`` drops an entry the moment it expires, so whoever
    clicks next waits for the whole re-pull: about a minute when cold, on a
    filter or a sort that needed no new data. Here an entry has two ages:

    * younger than its fresh window: served as is;
    * older, but younger than ``max_stale``: STILL served at once, while ONE
      background thread re-pulls it. The next rerun after that pull lands picks
      the new value up. The header's Data Pulled stamp is the snapshot's own pull
      time, so a snapshot shown past its fresh window never claims to be new;
    * older than ``max_stale``, or absent: the caller blocks on the pull, as it
      always did.

    One lock per key is held for the length of a pull, so sessions that arrive
    together share one pull instead of each starting their own.

    Values are shared between sessions and are NOT copied on the way out (which
    is what st.cache_data did): callers must treat them as read-only.
    """

    def __init__(self, *, fresh_for, max_stale: float, retry_after: float) -> None:
        self._fresh_for = fresh_for          # value -> seconds it stays fresh
        self._max_stale = max_stale
        self._retry_after = retry_after
        self._lock = threading.Lock()        # guards every dict below
        self._entries: dict = {}             # key -> (value, loaded_at, fresh_secs)
        self._key_locks: dict = {}           # key -> lock held while pulling it
        self._pulling: set = set()           # keys with a background pull in flight
        self._retry_at: dict = {}            # key -> earliest next background pull
        self._failures: dict = {}            # key -> (exception, when) of the last failed pull
        self._generation = 0                 # bumped by clear()

    def _lookup(self, key):
        """``(value, state)``; state is ``"fresh"``, ``"stale"`` or ``"miss"``."""
        with self._lock:
            entry = self._entries.get(key)
        if entry is None:
            return None, "miss"
        value, loaded_at, fresh_secs = entry
        age = time.monotonic() - loaded_at
        if age < fresh_secs:
            return value, "fresh"
        if age < self._max_stale:
            return value, "stale"
        return None, "miss"

    def get(self, key, pull, *, spinner: str | None = None):
        """The value for ``key``; blocks on ``pull()`` only when nothing usable is cached."""
        value, state = self._lookup(key)
        if state == "stale":
            self._pull_in_background(key, pull)
        if state != "miss":
            return value
        if spinner is None:
            return self._pull(key, pull)
        with st.spinner(spinner):
            return self._pull(key, pull)

    def warm(self, key, pull) -> None:
        """Start pulling ``key`` on a background thread unless it is already fresh."""
        if self._lookup(key)[1] != "fresh":
            self._pull_in_background(key, pull)

    def clear(self) -> None:
        """Forget everything, so the next ``get`` blocks on a pull made AFTER this call."""
        with self._lock:
            self._generation += 1
            self._entries.clear()
            self._retry_at.clear()
            self._failures.clear()

    def _pull(self, key, pull):
        asked_at = time.monotonic()
        with self._lock:
            key_lock = self._key_locks.setdefault(key, threading.Lock())
        with key_lock:
            # Another thread may have finished this very pull while we waited...
            value, state = self._lookup(key)
            if state == "fresh":
                return value
            with self._lock:
                generation = self._generation
                failure = self._failures.get(key)
            # ...or failed at it, in which case running it again would only make
            # the caller wait twice for the same error.
            if failure is not None and failure[1] >= asked_at:
                raise failure[0]
            try:
                value = pull()
            except Exception as exc:
                with self._lock:
                    self._failures[key] = (exc, time.monotonic())
                raise
            with self._lock:
                # clear() during the pull means the result predates a Refresh
                # click: hand it to this caller, but do not cache it.
                if generation == self._generation:
                    self._entries[key] = (value, time.monotonic(), self._fresh_for(value))
            return value

    def _pull_in_background(self, key, pull) -> None:
        with self._lock:
            if key in self._pulling or time.monotonic() < self._retry_at.get(key, 0.0):
                return
            self._pulling.add(key)
        threading.Thread(target=self._background, args=(key, pull),
                         name="vault-snapshot-pull", daemon=True).start()

    def _background(self, key, pull) -> None:
        try:
            self._pull(key, pull)
        except Exception:  # noqa: BLE001 - whatever is cached stays on screen
            _LOG.exception("Background refresh of %r failed; keeping the cached value", key)
            with self._lock:
                self._retry_at[key] = time.monotonic() + self._retry_after
        finally:
            with self._lock:
                self._pulling.discard(key)


@dataclass(frozen=True)
class Snapshot:
    """One consistent pull: the inventory and the price history of ITS products.

    ``trends`` is the table sparkline's data, ``{item_key: (months, prices)}``
    over ``queries.trend_months``. ``details`` is the drill-down chart's,
    ``{dn_product_id: (months, prices, counts)}`` over ``queries.detail_months``
    with leading empty months trimmed. Both come from ONE statement, so they
    cannot disagree. ``history_error`` is set when that statement failed: the
    inventory is still good, and both dicts are then empty.
    """

    df: pd.DataFrame
    pulled_at: datetime
    trends: dict
    details: dict
    history_error: Exception | None = None
    royalty_error: Exception | None = None


def _fresh_seconds(value) -> float:
    """A snapshot whose price history failed is re-pulled soon, not in two hours."""
    if isinstance(value, Snapshot) and (value.history_error is not None
                                        or value.royalty_error is not None):
        return _RETRY_AFTER.total_seconds()
    return _FRESH_FOR.total_seconds()


@st.cache_resource(show_spinner=False)
def _cache() -> _SwrCache:
    """The one cache instance. A resource, so it survives a source edit in dev."""
    return _SwrCache(fresh_for=_fresh_seconds,
                     max_stale=_MAX_STALE.total_seconds(),
                     retry_after=_RETRY_AFTER.total_seconds())


def clear_cache() -> None:
    """The Refresh button: drop every snapshot so the next run re-queries Snowflake."""
    _cache().clear()
    st.cache_data.clear()


# ══════════════════════════════════════════════════════════════════════════════
# PULLS - plain functions of a connection, so they run on any thread
# ══════════════════════════════════════════════════════════════════════════════
# Snowflake's "connection was not established" state: the session behind a
# long-lived connection has gone. The one error st.connection's own .query()
# retries, by the same means.
_SQLSTATE_NO_CONNECTION = "08001"


def _run_query(conn, sql: str) -> pd.DataFrame:
    """Run one statement on its own cursor and return the result frame.

    Not ``conn.query``: that wraps the call in ``st.cache_data``, a second cache
    under this module's own, and is meant for the script thread. A cursor per
    call is safe from any thread, which is what lets the cold-start statements
    run side by side and a stale snapshot be re-pulled behind the page.
    """
    for attempt in range(3):
        try:
            cur = conn.cursor()
            try:
                cur.execute(sql, timeout=_QUERY_TIMEOUT_S)
                return cur.fetch_pandas_all()
            finally:
                cur.close()
        except Exception as exc:
            if attempt == 2 or getattr(exc, "sqlstate", None) != _SQLSTATE_NO_CONNECTION:
                raise
            time.sleep(1)
            conn.reset()
    raise AssertionError("unreachable")


def _pull_snapshot_dates(conn) -> list[date]:
    df = _run_query(conn, queries.SNAPSHOT_DATES_SQL)
    col = df.columns[0]
    return [pd.Timestamp(v).date() for v in df[col].dropna()]


def _clean_inventory(df: pd.DataFrame) -> pd.DataFrame:
    """The inventory statement's raw result as the typed frame the app reads."""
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

    # dn_product_id is interpolated into the price-history query, so it must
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

    return df


def _price_history(hist: pd.DataFrame, inv: pd.DataFrame,
                   as_of: date | None) -> tuple[dict, dict]:
    """``(trends, details)`` from the price-history statement's result.

    ``details`` is keyed by Dealernet product id: ``(months, prices, counts)``,
    three parallel lists over ``queries.detail_months(as_of)``, oldest first. A
    month with no Dealernet case trades carries ``NaN`` price and ``0`` count -
    never a zero price, which would read as a collapse rather than an absence.
    LEADING empty months are trimmed, so a product whose trades only begin part
    way through the window renders the months it has rather than a line crammed
    into the right-hand third. Interior and trailing gaps are kept: a trailing
    gap is the meaningful fact that nothing has traded lately.

    ``trends`` is keyed by ``item_key``: ``(months, prices)`` over
    ``queries.trend_months(as_of)``, which is the last year of the same window,
    untrimmed. A SKU with no trades in that year is absent; the renderer treats
    a missing key as "Insufficient price history".
    """
    months = queries.detail_months(as_of)
    trend_months = queries.trend_months(as_of)
    if hist.empty:
        return {}, {}
    hist = hist.copy()
    hist.columns = [c.lower() for c in hist.columns]
    hist["month_start"] = pd.to_datetime(hist["month_start"], errors="coerce").dt.date
    hist["case_price"] = pd.to_numeric(hist["case_price"], errors="coerce")
    hist["n_offers"] = pd.to_numeric(hist["n_offers"], errors="coerce")

    # One row per (product, month), so the aggregations only reshape.
    prices = (hist.pivot_table(index="product_id", columns="month_start",
                               values="case_price", aggfunc="mean")
                  .reindex(columns=months))
    counts = (hist.pivot_table(index="product_id", columns="month_start",
                               values="n_offers", aggfunc="sum")
                  .reindex(index=prices.index, columns=months).fillna(0))

    n_trend = len(trend_months)
    details: dict = {}
    by_product: dict = {}
    for pid, p_row, c_row in zip(prices.index, prices.to_numpy(), counts.to_numpy()):
        pid = int(pid)
        p = [float(v) for v in p_row]
        first = next((i for i, v in enumerate(p) if not pd.isna(v)), None)
        if first is None:
            continue
        if not all(pd.isna(v) for v in p[-n_trend:]):
            by_product[pid] = (trend_months, p[-n_trend:])
        # Trim the leading empties, but never below MIN_DETAIL_SLOTS months.
        # Trimming all the way would stretch a two-month series across the full
        # chart width, where it reads as a long, confident trend; keeping a floor
        # leaves it sitting in the right-hand slice of a longer axis, which is
        # what it actually is.
        first = min(first, max(0, len(months) - MIN_DETAIL_SLOTS))
        details[pid] = (months[first:], p[first:], [int(v) for v in c_row[first:]])

    # A product's -CSE and -DB rows share one item_key and one Dealernet product.
    trends: dict = {}
    mapped = inv.loc[inv["dn_product_id"].notna(), ["item_key", "dn_product_id"]]
    for key, pid in zip(mapped["item_key"].astype(str), mapped["dn_product_id"]):
        if int(pid) in by_product:
            trends.setdefault(key, by_product[int(pid)])
    return trends, details


def _pull_snapshot(conn, as_of: date | None) -> Snapshot:
    """Inventory, then the price history of the products it mapped.

    ``pulled_at`` is the UTC instant the inventory SELECT returned. It is stored
    WITH the frame, so a cached snapshot keeps its original pull time - that is
    what makes it a real freshness stamp instead of a render clock.

    A price-history failure does not fail the snapshot: the inventory is still
    good, so the page renders and reports the history as unavailable.
    """
    df = _clean_inventory(_run_query(conn, queries.inventory_sql(as_of)))
    pulled_at = datetime.now(timezone.utc)

    # Royalty rates (one row per SKU base). A failure must not fail the page,
    # but it must not pass silently either: the margin then carries no royalty
    # (every row reads "No rate") and the app shows a warning.
    rates, royalty_error = None, None
    try:
        rates = _run_query(conn, queries.ROYALTY_RATE_SQL)
    except Exception as exc:  # noqa: BLE001 - degrade the royalty, not the page
        _LOG.exception("Royalty rate pull failed")
        royalty_error = exc
    df = tx.apply_royalty(df, rates)

    trends, details, error = {}, {}, None
    product_ids = [int(p) for p in df["dn_product_id"].dropna().unique()]
    if product_ids:
        try:
            hist = _run_query(conn, queries.price_history_sql(product_ids, as_of))
            trends, details = _price_history(hist, df, as_of)
        except Exception as exc:  # noqa: BLE001 - degrade two views, not the page
            _LOG.exception("Dealernet price history pull failed")
            error = exc
    return Snapshot(df, pulled_at, trends, details, error, royalty_error)


# ══════════════════════════════════════════════════════════════════════════════
# LOADERS - what the app calls, once per rerun
# ══════════════════════════════════════════════════════════════════════════════
def _snapshot(as_of: date | None) -> Snapshot:
    conn = _connection()
    return _cache().get(("snapshot", as_of), lambda: _pull_snapshot(conn, as_of),
                        spinner="Loading vault inventory…")


def warm(as_of: date | None = None) -> None:
    """Start pulling ``as_of``'s snapshot in the background, if it is not fresh.

    Called before ``load_snapshot_dates`` so that on a cold start the two
    statements run side by side rather than back to back. A no-op when the
    snapshot is already fresh, which is every other run.
    """
    conn = _connection()
    _cache().warm(("snapshot", as_of), lambda: _pull_snapshot(conn, as_of))


def load_snapshot_dates() -> list[date]:
    """Month-ends offered by the As-of picker, newest first (read-only, cached)."""
    conn = _connection()
    return list(_cache().get(("dates",), lambda: _pull_snapshot_dates(conn),
                             spinner="Loading vault inventory…"))


def load_inventory(as_of: date | None = None) -> tuple[pd.DataFrame, datetime]:
    """The full SKU-grain snapshot, one row per ``item_number``.

    Returns ``(df, pulled_at)``. ``pulled_at`` is the UTC instant the SELECT
    actually ran, so a cached snapshot keeps its original pull time.
    ``clear_cache()`` (the ↻ Refresh button) forces a new pull and therefore a
    new stamp.

    ``as_of=None`` is Live (the open SCD2 record); a month-end date pins the
    version open on that day. Each value caches separately. The frame is a copy,
    so the caller may do what it likes with it.
    """
    snap = _snapshot(as_of)
    return snap.df.copy(), snap.pulled_at


def _history(as_of: date | None) -> Snapshot:
    snap = _snapshot(as_of)
    if snap.history_error is not None:
        # with_traceback(None): the same exception object is raised on every
        # rerun until the next pull, and must not grow a longer traceback each time.
        raise snap.history_error.with_traceback(None)
    return snap


def load_dn_price_history(as_of: date | None = None) -> dict[str, tuple[list[date], list[float]]]:
    """Monthly Dealernet case price per SKU for the Price Trend sparkline.

    Returns ``{item_key: (months, prices)}``. ``months`` is the fixed 12-month
    window from ``queries.trend_months(as_of)``, oldest first. ``prices`` is
    aligned to it, with NaN for a month that had no Dealernet case trades. Gaps
    are never filled with 0, because a zero would read as a price collapse. SKUs
    with no trades in the window are absent; the renderer treats a missing key
    as "Insufficient price history".

    Read-only, and no query of its own: it is part of the inventory snapshot.
    Raises whatever the history statement raised when that pull failed.
    """
    return _history(as_of).trends


def load_sku_price_history(
    product_id, as_of: date | None = None
) -> tuple[list[date], list[float], list[int]]:
    """Monthly Dealernet case price + trade count for ONE product.

    Returns ``(months, prices, counts)``, three parallel lists aligned to the
    window from ``queries.detail_months(as_of)`` with leading empty months
    trimmed (see ``_price_history``), or three empty lists for a product with no
    case trades in the window.

    Read-only, and no query of its own: every product's history arrives with the
    inventory snapshot, so opening a row costs nothing. Raises whatever the
    history statement raised when that pull failed.
    """
    return _history(as_of).details.get(queries.as_product_id(product_id), ([], [], []))
