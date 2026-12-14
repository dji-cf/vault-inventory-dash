"""Vault Inventory / Dealernet dashboard — layout, state, and interaction.

A Streamlit port of ``vault_inventory_dashboard.html``, in the template's own
order: header → KPI cards → context echo → filters → aging composition →
inventory & market value by brand → product detail → row drill-down. The four
charts are click-to-filter: a slice, legend row or bar sets (or clears) its
dropdown.

Two intentional departures from the template, both flagged in its own comments:

* **Pagination is replaced by a scroll cap.** The template pages 12 rows at a
  time AND ships sticky-header CSS it never uses; its comments say the port
  should scroll instead. A rows-per-view control drives the cap, and the footer
  totals then cover exactly what is on screen.
* **The XLS export is real.** The template's ``exportTable()`` is an ``alert()``
  stub that names ``st.download_button`` as its replacement.
* **The Mapping toggle sits just below the header rather than inside it.** The
  template carries it in the header's second row, but a native Streamlit widget
  cannot live inside an HTML string, so that row becomes a navy strip closing the
  header card: same chrome, one extra element. The header card renders above the
  controls that produce its numbers because the chrome is emitted into containers
  reserved ahead of them - see the slot block below.
"""
from __future__ import annotations

from datetime import date
from functools import partial

import pandas as pd
import streamlit as st

import data
import interactive
import style
import transforms as tx

# Go-live: set DRAFT_LABEL = "" - every DRAFT string below derives from it.
DRAFT_LABEL = "(DRAFT)"
_DRAFT_WORD = DRAFT_LABEL.strip("()")
_TAB_PREFIX = f"{_DRAFT_WORD} — " if DRAFT_LABEL else ""
_TITLE_PREFIX = f"{DRAFT_LABEL} " if DRAFT_LABEL else ""
_FILE_PREFIX = f"{_DRAFT_WORD}_" if DRAFT_LABEL else ""

st.set_page_config(page_title=f"{_TAB_PREFIX}Vault Inventory Dashboard", page_icon="◆", layout="wide")
style.inject_css()

ss = st.session_state

# ── As-of snapshot ───────────────────────────────────────────────────────────
# "Live" (None) is the default and the original behaviour; any other option is a
# month-end that pins the SCD2 version open on that day. Resolved BEFORE the
# load because it chooses which snapshot to pull.
_LIVE = "Live"
# Start pulling the snapshot this run is about to ask for while the date list
# loads, so on a cold start the two Snowflake statements run side by side rather
# than back to back. On every other run the snapshot is fresh and this does nothing.
_wanted = ss.get("as_of", _LIVE)
data.warm(_wanted if isinstance(_wanted, date) else None)
ASOF_OPTS = [_LIVE] + data.load_snapshot_dates()
ss.setdefault("as_of", _LIVE)
if ss["as_of"] not in ASOF_OPTS:
    ss["as_of"] = _LIVE
as_of = None if ss["as_of"] == _LIVE else ss["as_of"]

df_all, pulled_at = data.load_inventory(as_of)
if df_all.empty:
    st.error("The inventory query returned no rows. Check warehouse access and the "
             "VAULT_INV.VAULT_INVENTORY_V grant, then hit Refresh.")
    st.stop()
df_all, hidden_empty = tx.drop_empty_skus(df_all)

# Price Trend sparkline: (months, prices) per SKU. The history is pulled with
# the inventory snapshot, by its own statement; if that statement failed, the
# dashboard still renders and every trend cell reads "Insufficient price
# history" rather than taking the table down with it.
try:
    _price_hist = data.load_dn_price_history(as_of)
    trend_error = None
except Exception as exc:  # noqa: BLE001 - degrade the one column, not the page
    _price_hist, trend_error = {}, exc
df_all = df_all.assign(price_trend=df_all["item_key"].astype(str).map(_price_hist))

# ── session state ────────────────────────────────────────────────────────────
# Public widget keys are plain names; `_{key}_last` shadows a segmented control's
# last good value so `_sticky` can restore it (see below).
ss.setdefault("mapping", "All")
ss.setdefault("_mapping_last", ss["mapping"])
ss.setdefault("f_search", "")
for _key, _col, _all_label in tx.FILTER_SPECS:
    ss.setdefault(_key, "")
ss.setdefault("sort_col", "inventory_value")   # the gold column, descending
if ss["sort_col"] not in dict(style.SORT_OPTIONS):
    ss["sort_col"] = "inventory_value"
ss.setdefault("sort_dir", "↓ Desc")
ss.setdefault("_sort_dir_last", ss["sort_dir"])
# The brand cards' toggles: Cases for Inventory, $ for Market. A toggle skipped
# by the empty-page stop loses its widget state, so it re-seeds from its `_last`
# shadow, not the default.
for _key, _default in (("seg_brand_inv", "cases"), ("seg_brand_mkt", "value")):
    ss.setdefault(_key, ss.get(f"_{_key}_last", _default))
    ss.setdefault(f"_{_key}_last", ss[_key])
ss.setdefault("selected_item", "—")
ss.setdefault("rows", 25)
# Bumped by a row click to arm the drill-down scroll anchor (see the bottom).
ss.setdefault("_scroll_seq", 0)

# ── clicks on the table and the charts ───────────────────────────────────────
# A click must change a widget's session key (the sort controls, a filter
# dropdown, the drill-down selectbox), and a widget's key can only be written
# BEFORE that widget is built. A component's on_<trigger>_change callback runs
# before the script body, so that is where each click is applied: the widgets
# then read the new value in the same run, and the click costs ONE script run.
#
# The older route is kept underneath as a fallback, for a click whose value a
# callback could not read (interactive.fired returns None): the script body gets
# the click from the component's return value, stashes it in a plain _pending_*
# key, and the run ends in a rerun that applies it at the top, here. Two runs
# instead of one, but the click is never lost.
_ASC, _DESC = "↑ Asc", "↓ Desc"


def _sort_state(request: tuple[str, bool] | None) -> tuple[str, str] | None:
    """A header click as the ``(sort_col, sort_dir)`` widget values, if sortable."""
    if request is None:
        return None
    col, ascending = request
    spec = style.COLUMN_BY_KEY.get(col)
    if spec is None or not spec["sortable"]:
        return None
    return col, (_ASC if ascending else _DESC)


def _set_sort(state: tuple[str, str]) -> None:
    ss["sort_col"], ss["sort_dir"] = state
    ss["_sort_dir_last"] = ss["sort_dir"]


def _toggle_filter(fkey: str, label: str) -> None:
    """A chart pick: the active label clears the filter, any other replaces it.

    Applied before the reset loop below, so a label that is not a valid option
    is still blanked there.
    """
    ss[fkey] = "" if ss.get(fkey, "") == label else label


def _toggle_row(item: str) -> None:
    """A row pick: open the drill-down, or close it when the row is the open one.

    Opening also arms the scroll anchor, so the panel - which sits past the
    table, the captions and the selectbox - is brought into view rather than
    opening off screen. Plain (non-widget) keys, and the counter makes every
    click a NEW value, which is what reaches the component JS when a second row
    is clicked while the flag is already set.
    """
    ss["selected_item"] = "—" if item == ss.get("selected_item") else item
    if ss["selected_item"] != "—":
        ss["_scroll_detail"] = True
        ss["_scroll_seq"] = ss.get("_scroll_seq", 0) + 1


def _on_sort() -> None:
    raw = interactive.fired("product_tbl", "sort")
    state = _sort_state(interactive.sort_request(raw)) if raw else None
    if state is not None:
        _set_sort(state)


def _on_select() -> None:
    raw = interactive.fired("product_tbl", "select")
    if raw:
        _toggle_row(interactive.row_key(raw))


def _on_pick(chart_key: str, fkey: str) -> None:
    raw = interactive.fired(chart_key, "pick")
    if raw:
        _toggle_filter(fkey, interactive.pick_label(raw))


# The fallback route's second half: a click stashed by the previous run.
_ps = ss.pop("_pending_sort", None)
if _ps is not None:
    _set_sort(_ps)
_pp = ss.pop("_pending_pick", None)
if _pp is not None:
    _toggle_filter(*_pp)

# A row pick is applied in its callback, before this run has a table to check it
# against, so the check happens here: only a SKU in the snapshot can be open.
if ss["selected_item"] != "—" and ss["selected_item"] not in set(df_all["item_number"].astype(str)):
    ss["selected_item"] = "—"

OPTIONS = tx.filter_options(df_all)

# A filter value can vanish between refreshes (a SKU sells out, a price source
# disappears). Reset it BEFORE the widget is built — Streamlit raises if a keyed
# selectbox's session value is not in its options list.
for _key, _col, _all_label in tx.FILTER_SPECS:
    if ss[_key] and ss[_key] not in OPTIONS[_key]:
        ss[_key] = ""


def _sticky(key: str) -> None:
    """Keep exactly one segment selected.

    ``st.segmented_control`` returns None when the user clicks the already-active
    segment, which would blank the control and silently widen the view. Restore
    the last value instead.
    """
    if ss[key] is None:
        ss[key] = ss[f"_{key}_last"]
    else:
        ss[f"_{key}_last"] = ss[key]


def _clear_filters() -> None:
    ss["f_search"] = ""
    for key, _col, _all_label in tx.FILTER_SPECS:
        ss[key] = ""
    ss["selected_item"] = "—"


def _chart(html: str, *, key: str, fkey: str) -> None:
    """Mount one click-to-filter chart; a click becomes filter ``fkey``.

    The click is applied by ``_on_pick`` before this run began. Only a click
    that callback could not read comes back from ``interactive.chart``; it is
    stashed in ``_pending_pick`` and applied at the top of the next run (see
    above), never written to ``fkey`` here, and the rerun that applies it fires
    at the END of this run: see the last lines of the script.
    """
    pick = interactive.chart(html, key=key, on_pick=partial(_on_pick, key, fkey))
    if pick is not None and pick in OPTIONS[fkey]:   # belt and braces
        ss["_pending_pick"] = (fkey, pick)


def _pickable(frame: pd.DataFrame, fkey: str, col: str) -> frozenset[str]:
    """Labels a chart click may pick: a dropdown option WITH rows in ``frame``.

    ``frame`` is the chart's own cross-filtered frame, so the page after a pick
    is that frame narrowed to the label, which is never empty. It also keeps the
    donut's zero-filled legend rows from filtering to nothing. The builders keep
    the selected label clickable whatever this returns.
    """
    return frozenset(OPTIONS[fkey]) & frozenset(frame[col].astype(str).unique())


SEG_LABELS = {   # the toggle labels are markdown: escape a leading # and any $
    "cases": r"\# of Cases",
    "value": r"\$ Value",
    "markup": "Markup (×)",
}


# Approximate row / (header + footer) heights for the custom table, used to turn
# a rows-per-view choice into a max-height in px.
ROWS_OPTS = [10, 25, 50, 100, "All"]
_ROW_PX, _HEAD_PX = 30, 44


def _cap_px(rows) -> int | None:
    return None if rows == "All" else int(_HEAD_PX + int(rows) * _ROW_PX)


# ── reserved slots, in the TEMPLATE's order ──────────────────────────────────
# A container's on-screen position is fixed where it is DECLARED, not where it is
# filled, so the chrome can render ABOVE the controls that produce the numbers it
# reports. The template reads header -> MAPPING strip -> KPI cards -> context echo
# -> filter bar, and Streamlit has to execute that backwards: every card measures
# the frame the controls produce.
hdr_slot = st.container(key="chrome_hdr", gap=None)
map_slot = st.container(key="chrome_map", gap=None)
kpi_slot = st.container(key="chrome_kpi", gap=None)
ctx_slot = st.container(key="chrome_ctx", gap=None)
flt_slot = st.container(key="chrome_flt", gap=None)

# ── filter + measure ─────────────────────────────────────────────────────────
# Every control is read out of session_state rather than from its widget's return
# value, so the measures can be computed before the widgets below are built.
mapping_code = tx.MAPPING_OPTS[ss["mapping"]]
selections = {key: ss[key] for key, _c, _a in tx.FILTER_SPECS}
flt = tx.apply_filters(df_all, mapping=mapping_code, search=ss["f_search"],
                       selections=selections)

any_filter = bool(ss["f_search"].strip()) or any(selections.values())
cards = tx.stat_cards(flt)
meta = tx.header_meta(flt)
view_label = (f"{tx.fmtq(len(flt))} of {tx.fmtq(len(df_all))} SKUs"
              if any_filter else "All Products")

# ── chrome: header, KPI cards, context echo ──────────────────────────────────
style.render(style.header_html(meta, pulled_at, title_prefix=_TITLE_PREFIX, as_of=as_of),
             container=hdr_slot)
style.render(style.stat_cards_html(cards), container=kpi_slot)
style.render(style.context_bar_html(mapping_code, view_label, any_filter),
             container=ctx_slot)

# ── controls: the navy MAPPING strip, then the filter bar ────────────────────
# Built BEFORE the empty-result guard below. A widget that does not execute on a
# given run disappears from the page, so filtering down to zero rows must not take
# the filter bar with it — there would be nothing left to click to get back.
with map_slot:
    m1, m2, m3, m5, m4 = st.columns([0.55, 2.0, 2.2, 1.1, 0.9])
    style.render(style.mapping_label_html(), container=m1)
    with m2:
        st.segmented_control(
            "Mapping", list(tx.MAPPING_OPTS.keys()), key="mapping",
            on_change=_sticky, args=("mapping",), label_visibility="collapsed",
            help="Mapped = a Dealernet case price was found for the SKU",
        )
    style.render(style.mapping_counts_html(meta), container=m3)
    m5.selectbox(
        "As of", ASOF_OPTS, key="as_of", label_visibility="collapsed",
        format_func=lambda v: v if v == _LIVE else f"As of {v:%b} {v.day}, {v:%Y}",
        help=("Live = current open record; a month-end shows the inventory as it stood "
              "that day. " + style.TIP_AS_OF),
    )
    with m4:
        if st.button("↻ Refresh", key="refresh", width="stretch",
                     help="Clear cached data and re-query Snowflake"):
            data.clear_cache()
            st.rerun()

with flt_slot:
    fcols = st.columns([1.6, 1, 1, 1, 1, 1, 0.8, 0.7])
    fcols[0].text_input("Search", key="f_search",
                        placeholder="Product or item number…",
                        label_visibility="collapsed")
    for i, (key, _col, all_label) in enumerate(tx.FILTER_SPECS):
        fcols[i + 1].selectbox(
            all_label, [""] + OPTIONS[key], key=key,
            format_func=lambda v, _a=all_label: _a if v == "" else v,
            label_visibility="collapsed",
        )
    fcols[6].button("✕ Clear", key="clear", width="stretch",
                    on_click=_clear_filters,
                    help="Reset the search box and all five filters")
    if any_filter:
        style.render(style.filter_badge_html(), container=fcols[7])

if flt.empty:
    st.warning("No SKUs match these filters. Clear one to bring rows back.")
    st.stop()

# An honest caveat about the figures above, rather than leaving the reader to
# discover it. Confirmed against the source data.
notes = []
zero_qty = tx.nonpositive_qty_count(flt)
if zero_qty:
    notes.append(
        f"**{zero_qty} of {len(flt)} SKUs carry no positive on-hand quantity.** The query "
        "keeps every `-CSE` / `-DB` row regardless of quantity by design, so these are "
        "expected. Charts scale by absolute value so a negative bucket stays visible. "
        "`-CSE` and `-DB` are separate SKUs; a `-DB` (UOM Box) quantity is shown as "
        "case equivalents (boxes / boxes per case)."
    )
# Royalty: say plainly when a rate is an estimate, and warn when there is none.
roy = tx.royalty_summary(flt)
if roy["none"]:
    st.warning(
        "Royalty rates could not be loaded, so the margin figures "
        + ("take out freight only, not royalty," if tx.FREIGHT_PCT else "do not take out royalty")
        + f" for {roy['none']} SKUs. Refresh to try again."
    )
elif roy["estimated"]:
    notes.append(
        f"**{roy['estimated']} of {len(flt)} SKUs have no Card Plan product-group match** "
        f"({tx.fmt_abbr(roy['est_value'])} of inventory value). Their royalty uses the "
        "brand's average rate; the SKU Snapshot shows which."
    )
# The blended-markup caveat lives in MARGIN_CAVEAT.md, not in the GUI.
if notes:
    st.caption("  \n".join(notes))

# ── charts: click to filter ──────────────────────────────────────────────────
# A click on an arc, a legend row or a bar sets the same filter as its dropdown
# (f_aging, f_brand_bucket), so the dropdown, the FILTERED badge and ✕ Clear
# follow with no extra wiring. Each chart is drawn from the page frame with ITS
# OWN filter cleared: picking Baseball highlights one bar rather than collapsing
# the brand chart to it, and the rest of the page narrows. Mapping and search
# still apply to every chart, as they always have.
def _frame_without(fkey: str) -> pd.DataFrame:
    if not ss[fkey]:
        return flt
    return tx.apply_filters(df_all, mapping=mapping_code, search=ss["f_search"],
                            selections={**selections, fkey: ""})


aging_frame = _frame_without("f_aging")
brand_frame = _frame_without("f_brand_bucket")

# ── aging composition ────────────────────────────────────────────────────────
style.render(style.section_label_html("Aging Composition"), style.legend_html(),
             style.aging_note_html())
sel_aging = ss["f_aging"] or None
pick_aging = _pickable(aging_frame, "f_aging", "aging_bucket")
a1, a2 = st.columns(2)
# The SVG renders inside the chart component's shadow root, set via innerHTML,
# so st.html's DOMPurify (which strips svg) never touches it.
with a1:
    _chart(style.donut_card_html(
        "Aging composition by", "# of Cases",
        tx.aging_composition(aging_frame, "quantity_cases", selected=sel_aging),
        tx.fmtq_abbr, "Cases", tip=style.TIP_AGING,
        selected=sel_aging, pickable=pick_aging),
        key="chart_aging_cases", fkey="f_aging")
with a2:
    _chart(style.donut_card_html(
        "Aging composition by", "Inventory Value",
        tx.aging_composition(aging_frame, "inventory_value", selected=sel_aging),
        tx.fmt_abbr, "Value", tip=style.TIP_AGING,
        selected=sel_aging, pickable=pick_aging),
        key="chart_aging_value", fkey="f_aging")

# ── inventory & market value by brand ────────────────────────────────────────
# Sorted bars, not donuts: Brand Bucket has 10 categories. Two cards, each with
# a toggle above it. $ Value on the Market card is wholesale_value, the table's
# basis: with no brand picked and the search empty its bars sum to the table
# footer and to the Wholesale Value tile.
style.render(style.section_label_html("Inventory & Market Value by Brand"))
sel_brand = ss["f_brand_bucket"] or None
pick_brand = _pickable(brand_frame, "f_brand_bucket", "brand_bucket")
b1, b2 = st.columns(2)
with b1:
    st.segmented_control("Inventory by Brand", ["cases", "value"], key="seg_brand_inv",
                         format_func=SEG_LABELS.get, on_change=_sticky,
                         args=("seg_brand_inv",), label_visibility="collapsed")
    if ss["seg_brand_inv"] == "value":
        bold, rows, fmt_fn = ("Inventory Value",
                              tx.brand_composition(brand_frame, "inventory_value"),
                              tx.fmt_abbr)
    else:
        bold, rows, fmt_fn = ("# of Cases",
                              tx.brand_composition(brand_frame, "quantity_cases"), tx.fmtq)
    _chart(style.hbars_card_html("Inventory by brand —", bold, rows, fmt_fn,
                                 selected=sel_brand, pickable=pick_brand),
           key="chart_brand_inv", fkey="f_brand_bucket")
with b2:
    st.segmented_control("Market Value by Brand", ["value", "markup"], key="seg_brand_mkt",
                         format_func=SEG_LABELS.get, on_change=_sticky,
                         args=("seg_brand_mkt",), label_visibility="collapsed")
    if ss["seg_brand_mkt"] == "markup":
        mkt_html = style.hbars_card_html(
            "Market value by brand —", "Markup (×)", tx.brand_markup(brand_frame),
            tx.fmt_mult, selected=sel_brand, pickable=pick_brand, neg_below=1.0,
            sub="Wholesale ÷ Oracle cost · priced SKUs only",
            empty="No priced SKUs match these filters.")
    else:
        mkt_html = style.hbars_card_html(
            "Market value by brand —", f"Wholesale (DN × {tx.WHOLESALE_FACTOR:.0%})",
            tx.brand_composition(brand_frame, "wholesale_value"), tx.fmt_abbr,
            selected=sel_brand, pickable=pick_brand)
    _chart(mkt_html, key="chart_brand_mkt", fkey="f_brand_bucket")

# ── product detail ───────────────────────────────────────────────────────────
style.render(style.section_label_html("Product Detail"))

_SORT_LABELS = {k: h for k, h in style.SORT_OPTIONS}
s1, s2, s3, s4 = st.columns([2, 1, 1, 1.2])
s1.selectbox("Sort by", [k for k, _h in style.SORT_OPTIONS], key="sort_col",
             format_func=lambda k: _SORT_LABELS[k], label_visibility="collapsed",
             help="Or click any column header in the table")
s2.segmented_control("Direction", [_DESC, _ASC], key="sort_dir",
                     on_change=_sticky, args=("sort_dir",),
                     label_visibility="collapsed")
s3.selectbox("Rows per view", ROWS_OPTS, key="rows", label_visibility="collapsed",
             help="Rows shown before the table scrolls")

# The workbook is the single most expensive thing a rerun builds (about two
# thirds of one), and a sort, a row pick or a toggle leaves its rows unchanged.
# Cached on the export frame's CONTENT, so it is rebuilt only when the filtered
# rows really are different, and can never be served for the wrong rows.
@st.cache_data(show_spinner=False, max_entries=32)
def _export(frame: pd.DataFrame, sheet_name: str) -> tuple[bytes, str, str]:
    return tx.to_excel(frame, sheet_name=sheet_name)


payload, ext, mime = _export(tx.export_frame(flt), f"{_FILE_PREFIX}inventory")
_file_stamp = f"asof{as_of:%Y%m%d}" if as_of else f"{pulled_at:%Y%m%d}"
s4.download_button(f"⬇ Export {ext.upper()}", payload, key="export",
                   file_name=f"{_FILE_PREFIX}vault_inventory_{_file_stamp}.{ext}",
                   mime=mime, width="stretch",
                   help="The filtered rows, with raw values rather than formatted text")

# Sort in pandas (nulls last in either direction: see transforms.sort_view). The
# table is also handed every sortable column's ranks, with which it re-orders its
# own rows the instant a header is clicked; this render then confirms that order.
sort_col = ss["sort_col"] if ss["sort_col"] in df_all.columns else "inventory_value"
sort_asc = ss["sort_dir"] == _ASC
view = tx.sort_view(flt, sort_col, sort_asc)

totals = tx.table_totals(flt)
selected = None if ss["selected_item"] == "—" else ss["selected_item"]

clicked, sort_click = interactive.table(
    style.product_table_html(view, totals, selected=selected,
                             sort_col=sort_col, sort_asc=sort_asc, base=flt),
    key="product_tbl",
    ranks=tx.sort_ranks(flt, [k for k, _h in style.SORT_OPTIONS]),
    sort_col=sort_col, sort_asc=sort_asc,
    max_height=_cap_px(ss["rows"]),
    on_select=_on_select, on_sort=_on_sort,
)
if hidden_empty:
    st.caption(f"{hidden_empty} SKUs with 0 quantity and $0 cost are hidden.")
if trend_error is not None:
    st.caption(f"Price Trend unavailable: the Dealernet history query failed "
               f"({type(trend_error).__name__}). Hit Refresh to retry.")

# A header or row click was applied by _on_sort / _on_select before this run
# began, so both of these are normally None. What follows is the fallback route
# for a click its callback could not read. The header's direction rule (the
# ACTIVE column flips; a fresh column starts ascending for text and descending
# for numbers, matching the template's sortBy()) lives with the click, in the
# table component, which sends the column AND the direction it chose.
_sort_state_clicked = _sort_state(sort_click)
if _sort_state_clicked is not None:
    # Applied at the top of the next run; the rerun fires at the end of the script.
    ss["_pending_sort"] = _sort_state_clicked

# A row click opens the drill-down; re-clicking the open row closes it. The keys
# _toggle_row writes are plain or not yet built, so this st.rerun() cannot drop them.
item_options = ["—"] + view["item_number"].astype(str).tolist()
if clicked is not None and clicked in set(item_options):
    _toggle_row(clicked)
    st.rerun()

# The selection is OWNED by this selectbox, with the table click as a second
# input to the same session key. That keeps the two interchangeable and gives the
# drill-down a keyboard-accessible path for free.
if selected is not None and selected not in item_options:
    item_options.append(selected)  # sorting/filtering must not invalidate the widget
st.selectbox("Drill into SKU", item_options, key="selected_item",
             label_visibility="collapsed",
             help="Or click any row in the table above")

if ss["selected_item"] != "—":
    match = view[view["item_number"].astype(str) == ss["selected_item"]]
    if not match.empty:
        detail_row = match.iloc[0]
        # The panel's price-history chart. Every product's history arrives with the
        # snapshot, so this is a lookup, not a query. Degraded exactly like the
        # Price Trend column above: a failed history pull costs the chart and the
        # other 18 cells still render, with the reason shown IN the panel rather
        # than as a page caption that scrolls away from it.
        detail_hist, detail_hist_err = None, None
        _pid = detail_row.get("dn_product_id")
        if _pid is not None and not pd.isna(_pid):
            try:
                detail_hist = data.load_sku_price_history(int(_pid), as_of)
            except Exception as exc:  # noqa: BLE001 - degrade the chart, not the panel
                detail_hist_err = exc
        # Mounted BEFORE the panel: it scrolls to its own position, just above it.
        # .pop makes the flag one-shot, so only the run caused by the row click
        # scrolls and later reruns leave the page where the reader put it.
        interactive.scroll_anchor(key="detail_anchor",
                                  scroll=bool(ss.pop("_scroll_detail", False)),
                                  nonce=str(ss["_scroll_seq"]))
        # raw=True is REQUIRED: the panel now contains an <svg>, and st.html's
        # DOMPurify drops svg WITH its children, so the chart would vanish with no
        # error at all. See style.render's docstring.
        style.render(style.detail_panel_html(detail_row, hist=detail_hist,
                                             hist_error=detail_hist_err,
                                             as_of=as_of),
                     raw=True)

# The fallback route's rerun (see "clicks on the table and the charts" above): a
# chart pick or header sort that no callback took reruns HERE, after every widget
# has been drawn, not where it was clicked. st.rerun() counts as a finished run,
# so Streamlit then drops the state of every widget the run did not reach: a
# rerun from the charts would reset the sort controls and rows-per-view and close
# the drill-down below them.
if "_pending_pick" in ss or "_pending_sort" in ss:
    st.rerun()
