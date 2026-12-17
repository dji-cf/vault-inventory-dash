"""Pixel-faithful chrome: CSS + HTML/SVG builders ported from the HTML template.

``vault_inventory_dashboard.html`` was written as a port spec — it keeps the
sibling relic dashboard's class names so this module can adapt that stylesheet
rather than rewrite it. Two structural changes were unavoidable:

**Rescoping.** The template styles bare elements (``body``, ``header``, ``table``,
``td``, ``thead th``). Every selector here is scoped under a ``.fct`` wrapper so
it cannot collide with Streamlit's own DOM, and ``:root`` variables move onto
``.fct``. ``position: sticky`` on the header is dropped — Streamlit owns the
scroll container — so the header renders as a card.

**Splitting.** Page styles cannot pierce a Custom Component's shadow root, so the
product table's CSS ships separately as ``TABLE_CSS`` (injected into the
component) while the page chrome uses ``CSS``. Rules needed on both sides
(chips, status pills, tokens) live in the shared blocks and are concatenated into
each.

The donut and horizontal-bar charts are built here as inline SVG/CSS rather than
handed to Altair: the template's donut pairs an arc ring with an itemised
value+percentage legend beside it, and its bars are a label/track/value grid.
Reproducing those in Altair would approximate the design instead of porting it.
"""
from __future__ import annotations

import math
import os
from datetime import date, datetime, timezone
from html import escape

import pandas as pd

import streamlit as st
import queries  # leaf module (imports only datetime) - no cycle
import transforms as tx

# Freshness tooltips read best in the reader's own wall-clock time. The zone is
# PINNED rather than taken from the host clock: the SiS container runs in UTC, so
# a host-derived zone would silently differ between local dev and deployed. Set
# DASHBOARD_TZ to any IANA name to override.
#
# zoneinfo is stdlib, but the tz DATABASE it reads is not guaranteed to exist in
# a minimal container image, so a missing/unknown zone degrades to a UTC-only
# tooltip rather than taking the header down. `tzdata` is pinned in
# pyproject.toml to make the named-zone branch reliable on the container runtime.
try:
    from zoneinfo import ZoneInfo

    _LOCAL_TZ = ZoneInfo(os.getenv("DASHBOARD_TZ") or "America/New_York")
except Exception:  # any lookup failure means "no local zone" -> UTC-only tooltip
    _LOCAL_TZ = None


# ══════════════════════════════════════════════════════════════════════════════
# CSS
# ══════════════════════════════════════════════════════════════════════════════

# Page-level only. @font-face rules are DOCUMENT-scoped, so importing the faces
# once here makes them available inside the table component's shadow root too —
# the component's own stylesheet does not need (and may ignore) an @import.
# ONE face: Inter, at every size and weight the chrome uses. The template paired
# it with DM Mono for micro-labels, but that read as a second, competing typeface
# beside the native Streamlit widgets — the filter bar and the aging legend in
# particular — so the dashboard is deliberately single-face now. The digit
# alignment DM Mono used to buy comes from font-variant-numeric: tabular-nums,
# which the numeric rules already carry.
# If the host cannot reach fonts.googleapis.com the stack falls back to system
# faces: label typography changes, layout does not.
_FONT_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
"""

# Tokens + box model. Needed in the page stylesheet for the chrome AND inside the
# table component, because page styles can't pierce the shadow root.
_TOKENS_CSS = """
.fct, .fct * { box-sizing: border-box; margin: 0; padding: 0; }
.fct {
  --bg: #f0f2f5;
  --surface: #ffffff;
  --surface2: #f8f9fc;
  --border: #e2e8f0;
  --accent: #4d7ab8;
  --accent2: #16a34a;
  --text: #1a2b4a;
  --muted: #6b7fa3;
  --selected-bg: #eff6ff;
  --selected-border: #4d7ab8;

  --navy: #1a2b4a;
  --navy-deep: #0f1e38;
  --gold: #b5822a;
  --gold-wash: #fffbf0;
  --on-navy: #7a99c0;
  --on-navy-bright: #e0eaf7;

  --pos: #16a34a;
  --neg: #dc2626;

  /* AGING BUCKET RAMP — sequential, oldest = most saturated. Shared encoding:
     the donut arcs and the table's Aging Bucket chips use the same values. */
  --age-0-3:    #93b4dc;
  --age-3-6:    #4d7ab8;
  --age-6-12:   #2f5d96;
  --age-12-24:  #b5822a;
  --age-24plus: #a8332b;

  --band-identity:  #1f3d6a;
  --band-inventory: #166534;
  --band-pack:      #57534e;
  --band-pricing:   #155e63;
  --band-margin:    #8a6314;
  --band-dealernet: #5b3a8e;

  color: var(--text);
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
  font-size: 14px;
}
"""

# Chips and status pills appear in the table (shadow root) AND in the drill-down
# panel (page), so they are shared rather than duplicated.
_CHIP_CSS = """
.fct .chip {
  font-size: 10px; font-weight: 700;
  padding: 1px 6px; border-radius: 4px; vertical-align: middle;
  white-space: nowrap; display: inline-block;
}
.fct .chip-up   { background: #dcfce7; color: #166534; }
.fct .chip-down { background: #fee2e2; color: #7f1d1d; }
.fct .chip-new  { background: #e0e7ff; color: #3730a3; }
.fct .chip-age  { color: #fff; }

.fct .status-pill {
  font-family: 'Inter', sans-serif;
  font-size: 10px; font-weight: 700;
  padding: 2px 8px; border-radius: 10px;
  background: var(--accent); color: #fff;
  letter-spacing: 0; white-space: nowrap; display: inline-block;
}
.fct .pill-live { background: #e8f5ec; color: #2a6e3f; }
.fct .pill-none { background: #fdecea; color: #9c2a22; }

.fct .no-data {
  text-align: center; padding: 40px;
  color: var(--muted); font-size: 13px;
  white-space: normal;
}
"""

_CHROME_CSS = """
/* ── HEADER ──────────────────────────────────────────────────────────────────
   The template's header element is sticky and full-bleed. Streamlit owns the
   scroll container, so it becomes a rounded card instead — same chrome, no
   sticking.

   NOTE: not one LESS-THAN character may appear anywhere in this stylesheet, not
   even inside a comment. st.html sanitizes with DOMPurify, whose SAFE_FOR_XML
   guard FORCE-REMOVES any element whose own text looks like markup (a less-than
   followed by a letter, "!" or "/") and it runs BEFORE the allowed-tags check. A
   style element is exactly that shape — its innerHTML is its text — so a single
   "header" written in angle brackets here silently deletes all 11 KB of page CSS
   and the whole dashboard renders as naked HTML. _checked() below is what makes
   that failure loud instead of silent. */
.fct .hdr {
  background: var(--navy);
  /* Only the TOP row lives in this card now. The MAPPING row below it is a native
     segmented control, which cannot sit inside an HTML string, so it becomes a
     separate navy strip: the card takes the top radius and zero bottom margin, the
     strip takes the bottom radius, and the two read as one header. */
  border-radius: 10px 10px 0 0;
  padding: 0 22px;
  margin-bottom: 0;
  box-shadow: 0 2px 8px rgba(0,0,0,.25);
  display: flex; flex-direction: column;
}
.fct .header-row { display: flex; align-items: center; gap: 20px; width: 100%; flex-wrap: wrap; }
.fct .header-row-top { padding: 12px 0; }
.fct .mapping-counts { display: flex; align-items: center; gap: 8px; }
.fct .hdr-vdiv {
  width: 2px; height: 20px; background: rgba(255,255,255,.5);
  margin: 0 6px; align-self: center; border-radius: 2px;
}
.fct .header-row-label {
  font-size: 10px; letter-spacing: 0;
  color: var(--on-navy); white-space: nowrap;
}
/* The title and the "As of / Data pulled" line share a BASELINE - the only
   alignment that reads as correct between a 24px title and a 10px label. They
   are grouped so .hdr-meta, which is a two-line stack, can stay box-centered in
   the row on its own: one align-items on .header-row cannot serve both. */
.fct .hdr-title-group { display: flex; align-items: baseline; gap: 20px; flex-wrap: wrap; }
.fct .logo {
  font-size: 24px; font-weight: 500; letter-spacing: 0;
  color: #ffffff; line-height: 1.1;
}
/* Only SIZE separates the qualifier from the title: same face, same weight,
   same white. */
.fct .logo span { font-size: 15px; }

.fct .dataset-selector-wrap { display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap; }
.fct .dataset-label {
  font-size: 10px; font-weight: 700;
  color: var(--on-navy); letter-spacing: 0; white-space: nowrap;
}
.fct .dataset-value {
  color: #fff; font-size: 13px; font-weight: 700;
}
.fct .dataset-value.dim { color: rgba(255,255,255,.85); font-size: 12px; font-weight: 400; }
.fct .dataset-sep { color: rgba(255,255,255,.4); margin: 0 6px; }

.fct .hdr-meta { margin-left: auto; display: flex; gap: 26px; row-gap: 10px; flex-wrap: wrap; }
.fct .hdr-meta > div {
  font-size: 10px; font-weight: 700; letter-spacing: 0;
  color: var(--on-navy);
}
.fct .hdr-meta b {
  display: block; margin-top: 2px; color: #fff; font-size: 14px;
  font-variant-numeric: tabular-nums; letter-spacing: 0;
}

/* ── SECTION LABELS ─────────────────────────────────────────────────────────
   The template declares .section-label but renders .trend-title instead;
   revived here — it is the same ::after hairline device. Values match the relic
   dashboard's .sec-title so the two read alike once merged. */
.fct .section-label {
  font-size: 12px; font-weight: 700; letter-spacing: 0;
  color: var(--muted);
  margin: 8px 0 12px;
  display: flex; align-items: center; gap: 10px;
}
.fct .section-label::after { content: ''; flex: 1; height: 1px; background: var(--border); }

/* ── LEGEND ─────────────────────────────────────────────────────────────────── */
.fct .legend { display: flex; gap: 20px; margin-bottom: 14px; flex-wrap: wrap; }
/* Small hover marker for elements that carry a title tooltip. */
.fct .info-tip { margin-left: 5px; color: var(--muted); font-size: 10px; font-weight: 400; cursor: help; }
.fct .legend[title], .fct .chart-title[title], .fct .stat-card[title] { cursor: help; }
.fct .aging-note { font-size: 11px; color: var(--muted); margin: -6px 0 12px; }
.fct .legend-item {
  display: flex; align-items: center; gap: 8px;
  font-size: 12px; color: var(--muted);
}
.fct .legend-dot { width: 10px; height: 10px; border-radius: 2px; flex-shrink: 0; }

/* ── CONTEXT BAR ────────────────────────────────────────────────────────────── */
.fct .context-bar { display: flex; align-items: center; gap: 10px; margin: 0 0 14px; flex-wrap: wrap; }
.fct .context-status, .fct .context-view {
  font-size: 12px; font-weight: 700; letter-spacing: 0;
  padding: 4px 11px; border-radius: 5px; color: #fff;
}
.fct .context-status { background: var(--gold); }
.fct .context-status.status-S { background: var(--accent2); }
.fct .context-status.status-O { background: var(--neg); }
.fct .context-sep { color: var(--muted); }
.fct .context-view { background: #5a7fbf; }
.fct .context-view.view-filtered { background: #7b52ab; }

/* .filter-badge - shown in the filter row whenever a filter is narrowing the view. */
.fct .filter-badge {
  font-size: 10px; letter-spacing: 0;
  color: var(--accent); border: 1px solid var(--accent);
  border-radius: 4px; padding: 3px 8px;
  display: inline-block; white-space: nowrap;
}

/* ── STAT CARDS ─────────────────────────────────────────────────────────────── */
.fct .stat-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 14px;
  margin-bottom: 22px;
}
.fct .stat-card {
  background: var(--surface);
  border-radius: 8px;
  padding: 16px 20px;
  box-shadow: 0 1px 4px rgba(0,0,0,.08);
  border-top: 3px solid var(--accent);
}
.fct .stat-card-total  { border-top-color: var(--gold); background: var(--gold-wash); }
.fct .stat-card-market { border-top-color: var(--accent2); }
.fct .stat-card-margin { border-top-color: var(--band-dealernet); }
.fct .stat-card-label {
  font-size: 10px; font-weight: 700;
  letter-spacing: 0; color: var(--muted); margin-bottom: 6px;
}
.fct .stat-card-value {
  font-size: 26px; font-weight: 700; color: var(--text);
  line-height: 1.1; letter-spacing: -.5px;
  font-variant-numeric: tabular-nums;
}
.fct .stat-card-sub {
  font-size: 11px; color: var(--muted); margin-top: 3px;
  font-variant-numeric: tabular-nums;
}

/* ── DETAIL PANEL (row drill-down) ─────────────────────────────────────────── */
@keyframes fctSlideIn {
  from { opacity: 0; transform: translateY(-8px); }
  to   { opacity: 1; transform: translateY(0); }
}
.fct .detail-panel {
  background: var(--surface);
  border: 1px solid var(--accent2);
  border-radius: 10px;
  overflow: hidden;
  margin-top: 14px;
  animation: fctSlideIn 0.25s ease;
}
.fct .detail-panel-header {
  background: var(--navy);
  padding: 12px 20px;
  display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
}
.fct .detail-panel-title {
  font-size: 16px; font-weight: 700; color: #fff; letter-spacing: 0;
}
.fct .detail-count-badge {
  background: rgba(255,255,255,.12);
  border: 1px solid rgba(255,255,255,.2);
  color: #c5d4ea;
  font-size: 11px; padding: 2px 8px; border-radius: 20px;
}
.fct .detail-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: 1px; background: var(--border);
}
.fct .detail-cell { background: var(--surface); padding: 12px 16px; }
.fct .detail-cell .dc-lbl {
  font-size: 9px; font-weight: 700;
  letter-spacing: 0; color: var(--muted); margin-bottom: 4px;
}
.fct .detail-cell .dc-val { font-size: 14px; font-weight: 600; font-variant-numeric: tabular-nums; }

/* Drill-down price history. PAGE-LEVEL on purpose: the panel is emitted straight
   into the page, so the .spark* rules in _TABLE_CSS and the .chart-* rules in
   _CHART_CSS - which ship into component shadow roots - cannot reach it. These
   few rules are therefore duplicated rather than imported. No less-than character
   anywhere in here: see _checked(). */
.fct .detail-chart {
  background: var(--surface);
  border-top: 1px solid var(--border);
  padding: 16px 20px 14px;
}
.fct .detail-chart-title {
  font-size: 12px; font-weight: 700; letter-spacing: 0; color: var(--muted);
  margin-bottom: 10px;
}
.fct .detail-chart-title b { color: var(--text); font-weight: 700; }
.fct .detail-chart .legend { margin-bottom: 12px; gap: 16px; }
.fct .legend-dot.dot-line { height: 0; border-radius: 0; border-top: 2px solid var(--accent2); }
.fct .legend-dot.dot-raw { height: 0; border-radius: 0; border-top: 2px dotted var(--muted); }
.fct .legend-dot.dot-cost { height: 0; border-radius: 0; border-top: 2px dashed var(--accent); }
.fct .legend-dot.dot-vol { background: var(--muted); opacity: .35; }
.fct svg.pchart { display: block; width: 100%; height: auto; overflow: visible; }
.fct svg.pchart .pc-grid { stroke: var(--border); stroke-width: 1; }
.fct svg.pchart .pc-axis-lbl {
  font-family: 'Inter', sans-serif; font-size: 9.5px; fill: var(--muted);
  font-variant-numeric: tabular-nums;
}
/* Trade counts: deliberately gray and subordinate, so blue and green keep meaning
   only cost and price. A one-trade month still gets a visible stub (see the
   builder's minimum bar height). */
.fct svg.pchart .pc-vol { fill: var(--muted); opacity: .35; }
/* Cost is BLUE and price-side is GREEN, matching _mix_bar's encoding, which has
   already taught this dashboard's readers that pairing. Gold is reserved for
   Inventory Value. */
.fct svg.pchart .pc-cost {
  fill: none; stroke: var(--accent); stroke-width: 1.25; stroke-dasharray: 5 4;
}
.fct svg.pchart .pc-cost-lbl {
  font-family: 'Inter', sans-serif; font-size: 9.5px; font-weight: 600;
  fill: var(--accent); font-variant-numeric: tabular-nums;
}
.fct svg.pchart .pc-raw {
  fill: none; stroke: var(--muted); stroke-width: 1.5; opacity: .8;
  stroke-linejoin: round; stroke-linecap: round;
}
.fct svg.pchart .pc-raw-gap {
  fill: none; stroke: var(--muted); stroke-width: 1; stroke-dasharray: 2 2; opacity: .45;
}
.fct svg.pchart .pc-raw-pt { fill: var(--muted); opacity: .8; }
.fct svg.pchart .pc-ws {
  fill: none; stroke: var(--accent2); stroke-width: 2;
  stroke-linejoin: round; stroke-linecap: round;
}
.fct svg.pchart .pc-ws-gap {
  fill: none; stroke: var(--accent2); stroke-width: 1.25; stroke-dasharray: 3 3; opacity: .7;
}
.fct svg.pchart .pc-ws-pt { fill: var(--accent2); }
/* A month backed by a single trade is drawn hollow. 35% of priced months are
   single-trade, so this is the chart's most load-bearing honesty signal. */
.fct svg.pchart .pc-thin { fill: var(--surface); stroke: var(--accent2); stroke-width: 1.5; }
.fct svg.pchart .pc-end {
  font-family: 'Inter', sans-serif; font-size: 11px; font-weight: 700;
  fill: var(--accent2); font-variant-numeric: tabular-nums;
}
.fct svg.pchart .pc-hit { fill: transparent; }
.fct svg.pchart .pc-hit:hover { fill: var(--text); fill-opacity: .05; }
.fct .pchart-note { font-size: 11px; color: var(--muted); margin-top: 10px; line-height: 1.5; }
.fct .pchart-note em { font-style: normal; color: var(--text); font-weight: 600; }
.fct .pchart-empty {
  font-size: 12px; color: var(--muted); font-style: italic;
  background: var(--surface2); border-radius: 6px; padding: 18px 20px; text-align: center;
}
"""

# The four charts render inside interactive.chart's shadow root (click-to-filter),
# so, like the table's, their CSS ships into the component and no page rule can
# reach them. The section labels and the aging ramp legend above them are page
# chrome and stay in _CHROME_CSS.
_CHART_CSS = """
/* ── CHARTS ───────────────────────────────────────────────────────────────────
   The relic dashboard renders its charts through Altair, so their text picks up
   the theme font (Inter), which is now the dashboard's only face, and they sit on
   the same surface treatment as its .table-wrap: radius 8px plus a soft shadow,
   no border. Both
   are mirrored here so the hand-built donuts read as the same family of chart.
   The aging ramp colours are deliberately NOT touched — that sequential encoding
   is shared with the table's Aging Bucket chips. */
.fct .chart-wrap {
  background: var(--surface);
  border-radius: 8px;
  box-shadow: 0 1px 4px rgba(0,0,0,.08);
  padding: 18px 22px 14px;
  overflow-x: auto;
  height: 100%;
}
.fct .chart-wrap svg { display: block; }
.fct .chart-title {
  font-size: 12px; font-weight: 700; letter-spacing: 0; color: var(--muted);
  margin-bottom: 14px;
}
.fct .chart-title b { color: var(--text); font-weight: 700; }

/* Donut: SVG on the left, itemised legend on the right. */
.fct .donut-row { display: flex; align-items: center; gap: 22px; flex-wrap: wrap; }
.fct .donut-center-val {
  font-family: 'Inter', sans-serif; font-size: 20px; font-weight: 700;
  fill: #1a2b4a; font-variant-numeric: tabular-nums;
}
.fct .donut-center-lbl {
  font-family: 'Inter', sans-serif; font-size: 9px; font-weight: 700;
  fill: #6b7fa3; letter-spacing: .7px;
}
.fct .donut-legend { flex: 1; min-width: 190px; display: flex; flex-direction: column; gap: 6px; }
.fct .donut-legend-row {
  display: grid; grid-template-columns: 10px 1fr auto auto;
  align-items: center; gap: 8px;
  font-size: 12px; color: var(--muted);
}
.fct .donut-legend-row .dl-dot { width: 10px; height: 10px; border-radius: 2px; }
.fct .donut-legend-row .dl-val { color: var(--text); font-variant-numeric: tabular-nums; }
.fct .donut-legend-row .dl-pct { width: 42px; text-align: right; font-variant-numeric: tabular-nums; }

/* Horizontal bars: label / track / value. */
.fct .hbars { display: flex; flex-direction: column; gap: 7px; }
.fct .hbar-row {
  display: grid; grid-template-columns: 112px 1fr 76px;
  align-items: center; gap: 10px;
  font-size: 12px; color: var(--muted);
}
.fct .hbar-label { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.fct .hbar-track { background: var(--surface2); border-radius: 3px; height: 14px; overflow: hidden; }
.fct .hbar-fill { display: block; height: 100%; border-radius: 3px; }
.fct .hbar-val { text-align: right; color: var(--text); font-variant-numeric: tabular-nums; }

/* Chart titles carry a tooltip; same marker as the page chrome's. */
.fct .info-tip { margin-left: 5px; color: var(--muted); font-size: 10px; font-weight: 400; cursor: help; }
.fct .chart-title[title] { cursor: help; }

/* ── CLICK TO FILTER ──────────────────────────────────────────────────────────
   Anything carrying data-pick sets (or clears) a page filter: the donut arcs,
   mouse only, and the legend and bar rows, which also take the keyboard
   (tabindex, role=button, Enter or Space). With a pick active, the picked item is
   .is-sel and every other item .is-dim. The two centre labels opt out of pointer
   events so they can never swallow a click. The pickable rows pad out into
   their own negative margin, so the hover wash has room without moving layout. */
.fct [data-pick] { cursor: pointer; }
.fct .is-dim { opacity: .35; }
.fct circle[data-pick]:hover { opacity: .8; }
.fct circle.is-dim[data-pick]:hover { opacity: .6; }
.fct .donut-legend-row[data-pick], .fct .hbar-row[data-pick] {
  border-radius: 4px; padding: 2px 4px; margin: -2px -4px;
}
.fct .donut-legend-row[data-pick]:hover, .fct .hbar-row[data-pick]:hover {
  background: var(--surface2);
}
.fct .donut-legend-row[data-pick]:focus-visible, .fct .hbar-row[data-pick]:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 1px;
}
.fct .is-sel .dl-label, .fct .is-sel .hbar-label { color: var(--text); font-weight: 700; }
.fct .donut-center-val, .fct .donut-center-lbl { pointer-events: none; }
"""

_TABLE_CSS = """
/* ── TABLE ──────────────────────────────────────────────────────────────────── */
.fct .table-wrap {
  background: var(--surface);
  border-radius: 8px;
  overflow-x: auto;
  box-shadow: 0 1px 4px rgba(0,0,0,.08);
}
/* min-width:max-content is what lets the 22 columns size to their content and
   scroll sideways rather than compressing into illegibility. */
.fct table { width: 100%; min-width: max-content; border-collapse: collapse; table-layout: auto; }

.fct thead th {
  background: var(--navy);
  padding: 4px 5px;
  text-align: right;
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0;
  color: #ffffff;
  white-space: nowrap;
  border-bottom: 1px solid rgba(255,255,255,.08);
  cursor: pointer;
  user-select: none;
}
.fct thead th:first-child { text-align: left; background: #000000 !important; color: #fff !important; }
.fct thead th.sorted { color: var(--gold); }
.fct thead th .sort-arrow { margin-left: 4px; opacity: .6; }

.fct .col-group-header th {
  background: var(--navy-deep);
  color: #ffffff;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0;
  padding: 3px 5px;
  text-align: center;
  border-bottom: 1px solid rgba(255,255,255,.06);
  cursor: default;
}
.fct .col-group-header th:first-child { background: #000000 !important; }

/* Band tints repeat on both header rows so each group reads as one vertical
   stripe. */
.fct .th-identity  { background: var(--band-identity)  !important; color: #fff !important; border-bottom: none !important; }
.fct .th-inventory { background: var(--band-inventory) !important; color: #fff !important; border-bottom: none !important; }
.fct .th-pack      { background: var(--band-pack)      !important; color: #fff !important; border-bottom: none !important; }
.fct .th-pricing   { background: var(--band-pricing)   !important; color: #fff !important; border-bottom: none !important; }
.fct .th-margin    { background: var(--band-margin)    !important; color: #fff !important; border-bottom: none !important; }
.fct .th-dealernet { background: var(--band-dealernet) !important; color: #fff !important; border-bottom: none !important; }

/* Inventory Value is the authoritative measure — it gets the gold treatment the
   template reserves for its TOTAL VALUE column. */
.fct thead th.td-total { background: var(--gold) !important; color: #fff !important; }
.fct .td-total { font-weight: 700; color: #000000; font-size: 11px; }

.fct td {
  padding: 4px 5px;
  text-align: right;
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
  border-bottom: 1px solid var(--border);
  color: var(--text);
  white-space: nowrap;
}
.fct td:first-child {
  text-align: left;
  font-size: 11px;
  font-weight: 500;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fct td.td-left  { text-align: left; }
.fct td.td-muted { color: var(--muted); }
.fct td.td-pos   { color: var(--pos); }
.fct td.td-neg   { color: var(--neg); }
.fct td.td-null  { color: #b8c2d4; }
.fct td.td-code  { font-size: 11px; }

.fct tbody tr[data-key] { cursor: pointer; }
.fct tbody tr:hover { background: var(--surface2); }
.fct tbody tr.selected { background: var(--selected-bg); border-left: 3px solid var(--selected-border); }
.fct tbody tr.selected td:first-child { padding-left: 13px; }

.fct .tfoot-row { background: var(--surface2); border-top: 2px solid var(--border); }
.fct .tfoot-row td { font-weight: 700; font-size: 10.5px; }

/* Bar-in-cell under the product name: cost / margin split per case. */
.fct .mix-bar-wrap {
  display: flex; gap: 2px; height: 4px;
  border-radius: 3px; overflow: hidden;
  width: 80px; margin-top: 3px;
}
.fct .mix-bar-seg { height: 100%; }
.fct .sub-label { color: var(--muted); font-size: 10px; font-weight: 400; }

/* Price Trend sparkline: green when the Dealernet case price rose over the
   window, red when it fell, muted when it is unchanged. */
.fct td.td-spark { text-align: center; padding-top: 2px; padding-bottom: 2px; }
.fct svg.spark { display: block; margin: 0 auto; overflow: visible; --spark: var(--muted); }
.fct svg.spark.up   { --spark: var(--pos); }
.fct svg.spark.down { --spark: var(--neg); }
.fct svg.spark .spark-hit { fill: transparent; }
.fct svg.spark .spark-line {
  fill: none; stroke: var(--spark); stroke-width: 1.5;
  stroke-linejoin: round; stroke-linecap: round;
}
.fct svg.spark .spark-gap {
  fill: none; stroke: var(--spark); stroke-width: 1;
  stroke-dasharray: 2 2; opacity: .7;
}
.fct svg.spark .spark-pt,
.fct svg.spark .spark-dot { fill: var(--spark); }
.fct .spark-na { color: var(--muted); font-size: 9.5px; font-style: italic; }
.fct thead th.no-sort { cursor: help; }
.fct thead th[title]:not(.no-sort) { text-decoration: underline dotted rgba(255,255,255,.45); text-underline-offset: 2px; }

/* STICKY: the 22-column table scrolls sideways, so the product name column is
   pinned — it is what keeps rows identifiable. thead/tfoot stick as blocks,
   which handles the two-row grouped header with no per-row top offsets.
   A sticky cell is transparent by default, so the tbody backgrounds below are
   required or scrolling content shows through; .selected comes last to beat
   :hover at the same specificity. */
.fct .table-wrap.scrollable { overflow: auto; }
.fct .table-wrap.scrollable thead { position: sticky; top: 0; z-index: 3; }
.fct .table-wrap.scrollable tfoot { position: sticky; bottom: 0; z-index: 3; }
.fct thead th:first-child { position: sticky; left: 0; z-index: 4; }
.fct tbody td:first-child { position: sticky; left: 0; z-index: 1; background: var(--surface); }
.fct tbody tr:hover td:first-child { background: var(--surface2); }
.fct tbody tr.selected td:first-child { background: var(--selected-bg); }
.fct tfoot td:first-child { position: sticky; left: 0; z-index: 4; background: var(--surface2); }
.fct td.no-data:first-child { position: static; max-width: none; }
"""

# Streamlit's own widgets sit between the ported blocks; these few rules stop the
# default spacing from breaking the template's rhythm. Global, not .fct-scoped.
_STREAMLIT_CSS = """
/* The template packs its filter bar tightly; Streamlit's default block gap
   would spread the six controls over twice the height. */
div[data-testid="stHorizontalBlock"] { gap: 10px; }
/* Both emission wrappers add vertical rhythm the template does not want. The
   donuts go out through st.markdown rather than st.html (see render() below), and
   Streamlit gives every markdown container margin-bottom:-1rem to cancel the
   trailing paragraph margin of its OWN output - .fct content has no trailing
   paragraph, so that would pull the next block 16px upward. */
div[data-testid="stHtml"],
div[data-testid="stMarkdownContainer"]:has(> .fct) { line-height: 0; }
div[data-testid="stHtml"] > *,
div[data-testid="stMarkdownContainer"] > .fct { line-height: normal; }
div[data-testid="stMarkdownContainer"]:has(> .fct) { margin-bottom: 0; }
/* The drill-down panel is the LAST element on the page, so a click on a row
   could only ever scroll it as far as the page bottom - on a tall viewport it
   would stop a few hundred pixels short of the top. Reserving a viewport for the
   panel's block gives the scroll somewhere to go, so the panel lands at the top
   of the screen (see interactive.scroll_anchor). The space exists only while a
   drill-down is open, because the element itself does. */
div[data-testid="stElementContainer"]:has(.detail-panel) { min-height: 100vh; }
"""


# The template's own widget chrome (.status-toggle, .search-box, .filter-select,
# .sort-btn, .export-btn) has no markup in this port - native Streamlit controls
# stand in for it. These rules dress those controls to the template's spec, keyed
# off the st-key-* classes Streamlit emits for any widget or container with a key.
_WIDGET_CSS = """
/* MAPPING STRIP - the template's .header-row-bottom, closing the navy header. */
.st-key-chrome_map {
  background: var(--navy);
  border-radius: 0 0 10px 10px;
  padding: 7px 22px 9px;
  margin-bottom: 18px;
  box-shadow: 0 2px 8px rgba(0,0,0,.25);
}
.st-key-chrome_map div[data-testid="stHorizontalBlock"] { align-items: center; }

/* .status-toggle - one bordered group, hairline-separated segments, pastel actives.
   The per-segment active colors are positional: ALL / MAPPED / NO PRICE. */
.st-key-mapping div[data-testid="stButtonGroup"] {
  border: 1px solid rgba(255,255,255,.28);
  border-radius: 7px; overflow: hidden; gap: 0; width: fit-content;
}
.st-key-mapping div[data-testid="stButtonGroup"] button {
  font-size: 11px; font-weight: 600; letter-spacing: 0;
  border: none; border-right: 1px solid rgba(255,255,255,.28); border-radius: 0;
  background: transparent; color: var(--on-navy-bright);
  padding: 4px 14px; min-height: 0;
}
.st-key-mapping div[data-testid="stButtonGroup"] button:last-child { border-right: none; }
.st-key-mapping div[data-testid="stButtonGroup"] button:hover {
  background: rgba(255,255,255,.10); color: #fff;
}
.st-key-mapping div[data-testid="stButtonGroup"] button[data-selected] {
  background: var(--surface2); color: var(--text);
}
.st-key-mapping div[data-testid="stButtonGroup"] button:nth-child(2)[data-selected] {
  background: #e8f5ec; color: #2a6e3f;
}
.st-key-mapping div[data-testid="stButtonGroup"] button:nth-child(3)[data-selected] {
  background: #fdecea; color: #9c2a22;
}

/* Refresh is a port addition, not in the template; give it the on-navy ghost look. */
.st-key-refresh button {
  font-size: 11px; letter-spacing: 0;
  background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.28);
  color: var(--on-navy-bright); border-radius: 6px; padding: 4px 12px; min-height: 0;
}
.st-key-refresh button:hover {
  background: rgba(255,255,255,.16); color: #fff; border-color: rgba(255,255,255,.5);
}

/* FILTER BAR - .search-box and five .filter-select, on white. The face comes
   from the Inter theme font: these containers are NOT .fct descendants, so they
   inherit from Streamlit's root rather than from the chrome's own rules. */
.st-key-chrome_flt { margin-bottom: 20px; }
.st-key-chrome_flt div[data-testid="stHorizontalBlock"] { align-items: center; }
div[class*="st-key-f_"] div[data-testid="stSelectbox"] { min-width: 120px; }
div[class*="st-key-f_"] input { font-size: 12px; }
/* The open popover renders OUTSIDE the widget container, so it needs its own
   rule or the option list shows at the theme's 14px while the closed value
   reads 12px. */
div[data-testid="stSelectboxVirtualDropdown"] li { font-size: 12px; }
/* Must out-specify the rule above, which is (0,1,2) - hence the attribute
   selector rather than the bare .st-key-f_search class, which lost at (0,1,1)
   and silently left the search box at 12px. */
div[class*="st-key-f_search"] input { font-size: 13px; padding: 8px 14px; }

/* .sort-btn / .export-btn - ghost buttons on the page ground. */
.st-key-clear button, .st-key-export button {
  font-size: 11px; letter-spacing: 0;
  background: none; border: 1px solid var(--border); color: var(--muted);
  border-radius: 6px; padding: 5px 12px; min-height: 0;
}
.st-key-clear button:hover, .st-key-export button:hover {
  border-color: var(--accent); color: var(--accent);
}

/* PRODUCT DETAIL controls and the BRAND CARD toggles (seg_brand_inv,
   seg_brand_mkt) - the same segmented idiom, on white rather than navy. */
div[class*="st-key-sort_"] div[data-testid="stButtonGroup"],
div[class*="st-key-seg_"] div[data-testid="stButtonGroup"] {
  border: 1px solid var(--border);
  border-radius: 6px; overflow: hidden; gap: 0; width: fit-content;
}
div[class*="st-key-sort_"] div[data-testid="stButtonGroup"] button,
div[class*="st-key-seg_"] div[data-testid="stButtonGroup"] button {
  font-size: 11px;
  border: none; border-right: 1px solid var(--border); border-radius: 0;
  background: var(--surface); color: var(--muted); padding: 5px 12px; min-height: 0;
}
div[class*="st-key-sort_"] div[data-testid="stButtonGroup"] button:last-child,
div[class*="st-key-seg_"] div[data-testid="stButtonGroup"] button:last-child { border-right: none; }
div[class*="st-key-sort_"] div[data-testid="stButtonGroup"] button[data-selected],
div[class*="st-key-seg_"] div[data-testid="stButtonGroup"] button[data-selected] {
  background: var(--surface2); color: var(--text); font-weight: 600;
}
div[class*="st-key-sort_"] input, .st-key-rows input {
  font-size: 12px;
}
"""

_CSS_BODY = (_FONT_CSS + _TOKENS_CSS + _CHIP_CSS + _CHROME_CSS + _STREAMLIT_CSS
             + _WIDGET_CSS)

# Raw CSS (no <style> tag) for the table mounted via interactive.table — injected
# into the component's shadow root.
_TABLE_CSS_BODY = _TOKENS_CSS + _CHIP_CSS + _TABLE_CSS

# Likewise for the charts mounted via interactive.chart. _CHIP_CSS brings
# .no-data; _TOKENS_CSS the --age-*, --neg and --surface* tokens.
_CHART_CSS_BODY = _TOKENS_CSS + _CHIP_CSS + _CHART_CSS


def _checked(css: str, what: str) -> str:
    """Reject a stylesheet DOMPurify would silently delete.

    A less-than character anywhere in the CSS text trips DOMPurify's SAFE_FOR_XML
    mXSS guard, which force-removes the entire style element. See _CHROME_CSS.
    """
    if "<" in css:
        i = css.index("<")
        raise AssertionError(
            f"{what} contains a less-than character at offset {i}: "
            f"...{css[max(0, i - 60):i + 20]!r}... DOMPurify's SAFE_FOR_XML guard "
            "deletes the entire style element, which silently unstyles the whole "
            "page. Rewrite it without that character."
        )
    return css


CSS = "<style>" + _checked(_CSS_BODY, "page CSS") + "</style>"

TABLE_CSS = _checked(_TABLE_CSS_BODY, "table CSS")

# Keep it MULTI-LINE: CCv2 reads a single-line string holding "/", "*", "[" or
# "]" as a file path or glob, and then demands an asset_dir in pyproject.toml.
CHART_CSS = _checked(_CHART_CSS_BODY, "chart CSS")


def inject_css() -> None:
    st.html(CSS)


def open_fct() -> str:
    return '<div class="fct">'


def close_fct() -> str:
    return "</div>"


def wrap(*parts: str) -> str:
    """Bracket HTML fragments in the scoped wrapper for a single emission."""
    return open_fct() + "".join(parts) + close_fct()


def render(*parts: str, container=None, raw: bool = False) -> None:
    """Emit scoped chrome into ``container`` (default: the page).

    ``raw=True`` routes through ``st.markdown`` instead of ``st.html``, and is
    REQUIRED for anything containing SVG. ``st.html`` sanitizes with
    DOMPurify(USE_PROFILES={'html': True}), whose tag profile carries no svg set,
    and ``svg`` is in DOMPurify's FORBID_CONTENTS - so the element is dropped WITH
    its children and the donut rings vanish silently. The markdown renderer runs
    rehype-raw with no sanitizer and no element allow-list, so the SVG survives.

    ``st.html`` stays the default everywhere else: it is the stricter channel and it
    does not re-parse the payload as markdown. Inside a raw-HTML block remark does
    no inline processing, so a ``*`` or ``_`` in a product name is safe either way -
    but a NEWLINE in the data would close the block and hand the remainder to the
    markdown parser, so the raw path flattens them first.
    """
    body = wrap(*parts)
    target = st if container is None else container
    if raw:
        target.markdown(body.replace("\n", " "), unsafe_allow_html=True)
    else:
        target.html(body)


# ══════════════════════════════════════════════════════════════════════════════
# FRESHNESS
# ══════════════════════════════════════════════════════════════════════════════
def _rel_age(secs: float) -> str:
    """Coarse human age for a data-pull stamp ("12 min ago").

    Deliberately low-resolution: the point is answering "is this stale?" at a
    glance, not stopwatch precision. Never says "0 min ago" — anything under 45s
    reads as "just now".
    """
    if secs < 45:
        return "just now"
    mins = secs / 60
    if mins < 60:
        return f"{int(round(mins)) or 1} min ago"
    hrs, rem_min = divmod(int(round(mins)), 60)
    if hrs < 24:
        return f"{hrs} hr ago" if rem_min == 0 else f"{hrs} hr {rem_min} min ago"
    days = int(round(hrs / 24))
    return "1 day ago" if days == 1 else f"{days} days ago"


def freshness_label(pulled_at: datetime, now: datetime | None = None) -> tuple[str, str]:
    """``(relative, absolute)`` strings for a UTC data-pull instant.

    The absolute form always carries an explicit zone, and appends UTC whenever a
    local zone is available, so a screenshot of the tooltip is never ambiguous.
    ``now`` is injectable for tests.
    """
    now = now or datetime.now(timezone.utc)
    # A stamp slightly in the future (clock skew between the app host and
    # wherever `now` came from) must not render as a negative age.
    rel = _rel_age(max(0.0, (now - pulled_at).total_seconds()))
    utc_txt = pulled_at.strftime("%b %d, %Y %H:%M UTC")
    if _LOCAL_TZ is None:
        return rel, utc_txt
    local = pulled_at.astimezone(_LOCAL_TZ)
    # Build 12-hour time by hand: the %-I / %#I no-pad flags are platform-specific.
    hour12 = local.strftime("%I").lstrip("0") or "12"
    stamp = f"{local.strftime('%b %d, %Y')} {hour12}:{local.strftime('%M %p')}"
    return rel, f"{stamp} {local.tzname()} ({utc_txt})"


# ══════════════════════════════════════════════════════════════════════════════
# CHROME BUILDERS
# ══════════════════════════════════════════════════════════════════════════════
def header_html(meta: dict, pulled_at: datetime | None = None,
                title_prefix: str = "", as_of: date | None = None) -> str:
    """Header card: identity, freshness, and the three headline facts.

    The As Of field reads "Live" for the open SCD2 record (default) or the
    chosen month-end, e.g. "As of Sep 30, 2026". It is paired with a real Data
    Pulled stamp, which says when the query ran, not which period it shows.
    """
    if as_of is None:
        asof_txt = "Live"
        asof_tip = "Currently-open SCD2 record of VAULT_INVENTORY_V. " + TIP_AS_OF
    else:
        asof_txt = f"{as_of:%b} {as_of.day}, {as_of:%Y}"
        asof_tip = (f"SCD2 version open on {as_of.isoformat()} (month-end snapshot). "
                    + TIP_AS_OF)
    fresh = ""
    if pulled_at is not None:
        rel, abs_txt = freshness_label(pulled_at)
        fresh = ('<span class="dataset-sep">&middot;</span>'
                 '<label class="dataset-label">Data Pulled</label>'
                 f'<span class="dataset-value dim" title="Last query against Snowflake: '
                 f'{escape(abs_txt)}">{escape(rel)}</span>')
    return (
        '<div class="hdr">'
        '<div class="header-row header-row-top">'
        '<div class="hdr-title-group">'
        f'<div class="logo">{escape(title_prefix)}Vault Inventory / Dealernet</div>'
        '<div class="dataset-selector-wrap">'
        '<label class="dataset-label">As Of</label>'
        f'<span class="dataset-value" title="{escape(asof_tip)}">{escape(asof_txt)}</span>'
        f'{fresh}'
        "</div></div>"
        '<div class="hdr-meta">'
        f'<div>SKUs<b>{tx.fmtq(meta["skus"])}</b></div>'
        f'<div>Brands<b>{tx.fmtq(meta["brands"])}</b></div>'
        f'<div>Total Value<b>{tx.fmt_abbr(meta["total_val"])}</b></div>'
        "</div></div></div>"
    )


def mapping_label_html() -> str:
    """The MAPPING micro-label, left of the native toggle in the navy strip."""
    return '<span class="header-row-label">Mapping</span>'


def mapping_counts_html(meta: dict) -> str:
    """The live mapped / no-price counts, right of the native toggle.

    These and mapping_label_html() are the text of the template's
    .header-row-bottom; the toggle between them is a native segmented control, so
    the row is assembled in Streamlit rather than in one HTML string.
    """
    return (
        '<div class="mapping-counts">'
        '<div class="hdr-vdiv"></div>'
        f'<span class="header-row-label">{tx.fmtq(meta["mapped"])} Mapped '
        f'&middot; {tx.fmtq(meta["no_price"])} No Price</span>'
        "</div>"
    )


def filter_badge_html() -> str:
    """The template's FILTERED pill, shown only while a filter is narrowing."""
    return '<span class="filter-badge">Filtered</span>' 


def context_bar_html(mapping: str, view_label: str, filtered: bool) -> str:
    scls = "" if mapping == "A" else f" status-{mapping}"
    vcls = " view-filtered" if filtered else ""
    return (
        '<div class="context-bar">'
        f'<span class="context-status{scls}">{tx.MAPPING_LABELS.get(mapping, "All Mapping")}</span>'
        '<span class="context-sep">&middot;</span>'
        f'<span class="context-view{vcls}">{escape(view_label)}</span>'
        "</div>"
    )


def legend_html() -> str:
    """The aging ramp — the encoding shared by both donuts and the table chips."""
    items = "".join(
        f'<div class="legend-item"><div class="legend-dot" style="background:'
        f'{tx.AGING_COLOR[b]}"></div>{escape(b)}</div>'
        for b in tx.AGING_ORDER
    )
    return (f'<div class="legend" title="{escape(TIP_AGING)}">{items}'
            '<span class="info-tip">&#9432;</span></div>')


def aging_note_html() -> str:
    """The visible aging-source note under the aging legend."""
    return f'<div class="aging-note">{escape(AGING_SOURCE_NOTE)}</div>'


def section_label_html(text: str) -> str:
    return f'<div class="section-label">{escape(text)}</div>'


def stat_cards_html(c: dict) -> str:
    """The six KPI cards, in card order.

    The margin card's markup chip is the like-for-like multiple over priced SKUs;
    the margin figure itself nets priced wholesale value against ALL valuation, so
    the two deliberately do not reconcile. See ``transforms.stat_cards``.
    """
    def card(cls: str, label: str, value: str, sub: str, color: str | None = None,
             tip: str | None = None) -> str:
        style = f' style="color:{color}"' if color else ""
        title = f' title="{escape(tip)}"' if tip else ""
        info = '<span class="info-tip">&#9432;</span>' if tip else ""
        return (
            f'<div class="stat-card {cls}"{title}>'
            f'<div class="stat-card-label">{label}{info}</div>'
            f'<div class="stat-card-value"{style}>{value}</div>'
            f'<div class="stat-card-sub">{sub}</div>'
            "</div>"
        )

    markup_chip = (
        "" if c["markup"] is None
        else f'<span class="chip chip-up">{tx.fmt_mult(c["markup"])} markup</span>'
    )
    return (
        '<div class="stat-cards">'
        + card("", "&#9670; # of Products", tx.fmtq(c["products"]),
               f'{c["brand_buckets"]} brand buckets')
        + card("", "&#9670; # of SKUs", tx.fmtq(c["skus"]),
               f'{c["box_types"]} box types')
        + card("", "&#9670; # of Cases", tx.fmtq_abbr(c["cases"]),
               f'{tx.fmtq(c["cases"])} cases on hand')
        + card("stat-card-total", "Inventory Valuation", tx.fmt_abbr(c["inv_val"]),
               "Oracle basis", "var(--gold)", tip=TIP_INV_VALUE)
        + card("stat-card-market", "&#9670; Wholesale Value", tx.fmt_abbr(c["ws_val"]),
               f'80% of Dealernet &middot; {c["priced_skus"]} priced SKUs', "var(--accent2)",
               tip=TIP_WHOLESALE)
        + card("stat-card-margin", "&#9670; Unrealized Gross Margin", tx.fmt_abbr(c["margin"]),
               f"{'After royalty + freight' if tx.FREIGHT_PCT else 'After royalty'} &middot; vs. Oracle basis {markup_chip}",
               "var(--band-dealernet)" if c["margin"] >= 0 else "var(--neg)",
               tip=(TIP_MARGIN if tx.FREIGHT_PCT else TIP_MARGIN_NO_FREIGHT).format(roy=tx.fmt_abbr(c.get("royalty", 0.0)),
                                     fr=tx.fmt_abbr(c.get("freight", 0.0)),
                                     fpct=f"{tx.FREIGHT_PCT:.0%}"))
        + "</div>"
    )


# ══════════════════════════════════════════════════════════════════════════════
# CHARTS (inline SVG / CSS — ports of donutSvg / donutLegend / hbars)
# ══════════════════════════════════════════════════════════════════════════════
# Mounted through interactive.chart, which turns a click on any [data-pick]
# element into a page filter. ``selected`` is the chart's active filter value
# (or None) and ``pickable`` the labels a click may pick: the app passes the
# labels that have rows in the chart's own cross-filtered frame, so a pick can
# never empty the page. The selected label is always pickable, so it can be
# clicked off again.
_DONUT = {"W": 150, "H": 150, "R": 56, "SW": 20}


def _pick_state(label: str, selected: str | None,
                pickable: frozenset[str]) -> tuple[bool, str]:
    """``(clickable, highlight class)`` for one chart item.

    The class is ``is-sel`` for the selected item, ``is-dim`` for every other
    item while a selection is active, and empty when there is none.
    """
    can = label in pickable or (selected is not None and label == selected)
    state = "" if selected is None else "is-sel" if label == selected else "is-dim"
    return can, state


def _pick_attrs(label: str, can: bool, state: str, *, keyboard: bool) -> str:
    """The click target's attributes: ``data-pick``, plus the keyboard set."""
    if not can:
        return ""
    attrs = f' data-pick="{escape(label, quote=True)}"'
    if keyboard:
        pressed = "true" if state == "is-sel" else "false"
        attrs += f' tabindex="0" role="button" aria-pressed="{pressed}"'
    return attrs


def _pick_hint(can: bool, state: str) -> str:
    """The tooltip suffix naming what a click will do."""
    if not can:
        return ""
    return " · click to clear" if state == "is-sel" else " · click to filter"


def _cls(base: str, state: str) -> str:
    return f"{base} {state}" if state else base


def _donut_svg(rows: list[dict], fmt_fn, center_label: str, *,
               selected: str | None = None,
               pickable: frozenset[str] = frozenset()) -> str:
    """Arc ring with the net total in the middle.

    Negative values cannot be drawn: a negative ``stroke-dasharray`` renders
    nothing and would corrupt the cumulative offset for every arc after it. So
    the RING is scaled by the sum of positive values only, while the CENTRE shows
    the true net total (positives less negatives). The legend beside it still
    lists every bucket at its real value, so nothing is hidden — the ring is a
    composition of what is actually on hand.

    Arcs are mouse-only click targets; the legend rows carry the keyboard path.
    """
    w, h, r, sw = _DONUT["W"], _DONUT["H"], _DONUT["R"], _DONUT["SW"]
    cx, cy = w / 2, h / 2
    circumference = 2 * 3.141592653589793 * r

    net_total = sum(row["value"] for row in rows)
    positives = [row for row in rows if row["value"] > 0]
    arc_total = sum(row["value"] for row in positives)

    if arc_total <= 0:
        return (
            f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#eef1f6" stroke-width="{sw}"/>'
            f'<text x="{cx}" y="{cy + 4}" text-anchor="middle" class="donut-center-lbl">'
            "NO DATA</text></svg>"
        )

    arcs, cum = [], 0.0
    for row in positives:
        label = str(row["label"])
        can, state = _pick_state(label, selected, pickable)
        cls = f' class="{state}"' if state else ""
        length = row["value"] / arc_total * circumference
        pct = row["value"] / arc_total * 100
        arcs.append(
            f'<circle{cls} cx="{cx}" cy="{cy}" r="{r}" fill="none"'
            f' stroke="{row["color"]}" stroke-width="{sw}"'
            f' stroke-dasharray="{length:.2f} {circumference - length:.2f}"'
            f' stroke-dashoffset="{-cum:.2f}"'
            f'{_pick_attrs(label, can, state, keyboard=False)}>'
            f'<title>{escape(label)}: {fmt_fn(row["value"])} ({pct:.1f}%)'
            f'{_pick_hint(can, state)}</title>'
            "</circle>"
        )
        cum += length

    return (
        f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#eef1f6" stroke-width="{sw}"/>'
        f'<g transform="rotate(-90 {cx} {cy})">{"".join(arcs)}</g>'
        f'<text x="{cx}" y="{cy - 1}" text-anchor="middle" class="donut-center-val">'
        f"{fmt_fn(net_total)}</text>"
        f'<text x="{cx}" y="{cy + 14}" text-anchor="middle" class="donut-center-lbl">'
        f"{escape(center_label)}</text>"
        "</svg>"
    )


def _donut_legend(rows: list[dict], fmt_fn, *, selected: str | None = None,
                  pickable: frozenset[str] = frozenset()) -> str:
    """Itemised legend: dot, label, value, share of the positive total.

    The legend is zero-filled, so the selected bucket always has a row to click
    off, even when its value leaves it no arc.
    """
    arc_total = sum(row["value"] for row in rows if row["value"] > 0)
    out = []
    for row in rows:
        label = str(row["label"])
        can, state = _pick_state(label, selected, pickable)
        pct = (row["value"] / arc_total * 100) if arc_total > 0 else 0.0
        out.append(
            f'<div class="{_cls("donut-legend-row", state)}"'
            f'{_pick_attrs(label, can, state, keyboard=True)}>'
            f'<span class="dl-dot" style="background:{row["color"]}"></span>'
            f'<span class="dl-label">{escape(label)}</span>'
            f'<span class="dl-val">{fmt_fn(row["value"])}</span>'
            f'<span class="dl-pct">{pct:.1f}%</span>'
            "</div>"
        )
    return '<div class="donut-legend">' + "".join(out) + "</div>"


def donut_card_html(title_prefix: str, title_bold: str, rows: list[dict],
                    fmt_fn, center_label: str, tip: str | None = None, *,
                    selected: str | None = None,
                    pickable: frozenset[str] = frozenset()) -> str:
    """A full donut panel: titled card, ring, and legend.

    The centre shows the net total of every bucket in ``rows``; the selection is
    carried by the highlight, not by the total.
    """
    title = f' title="{escape(tip)}"' if tip else ""
    info = '<span class="info-tip">&#9432;</span>' if tip else ""
    return (
        '<div class="chart-wrap">'
        f'<div class="chart-title"{title}>{escape(title_prefix)} <b>{escape(title_bold)}</b>{info}</div>'
        '<div class="donut-row">'
        + _donut_svg(rows, fmt_fn, center_label, selected=selected, pickable=pickable)
        + _donut_legend(rows, fmt_fn, selected=selected, pickable=pickable)
        + "</div></div>"
    )


def hbars_card_html(title_prefix: str, title_bold: str, rows: list[dict], fmt_fn, *,
                    selected: str | None = None,
                    pickable: frozenset[str] = frozenset(),
                    neg_below: float = 0.0, sub: str | None = None,
                    empty: str = "No inventory matches these filters.") -> str:
    """Sorted horizontal bars — used for brand buckets, which have 10 categories.

    Bar width is scaled by the largest ABSOLUTE value so a negative bucket (real,
    caused by the retained non-positive-quantity SKUs) still renders a visible
    bar; bars below ``neg_below`` are tinted red rather than given a negative
    width, which would silently draw nothing. ``neg_below`` is 0 for amounts and
    1.0 for markup multiples (wholesale below cost).

    A row's optional ``tip`` joins its tooltip. ``sub`` is a basis line under the
    title. A ``selected`` label with no row (its bucket summed to zero or was
    dropped) gets a placeholder row at the bottom, an empty track and an em dash,
    so it can still be clicked off.
    """
    head = ('<div class="chart-wrap">'
            f'<div class="chart-title">{escape(title_prefix)} <b>{escape(title_bold)}</b></div>'
            + (f'<div class="chart-sub">{escape(sub)}</div>' if sub else ""))
    if selected is not None and selected not in {str(row["label"]) for row in rows}:
        rows = rows + [{"label": selected, "value": None, "color": ""}]
    if not rows:
        return head + f'<div class="no-data">{escape(empty)}</div></div>'

    scale = max((abs(row["value"]) for row in rows if row["value"] is not None),
                default=0.0) or 1.0
    bars = []
    for row in rows:
        label, v = str(row["label"]), row["value"]
        can, state = _pick_state(label, selected, pickable)
        fill = ""
        if v is not None:
            color = "var(--neg)" if v < neg_below else row["color"]
            fill = (f'<span class="hbar-fill" style="background:{color};'
                    f'width:{abs(v) / scale * 100:.1f}%"></span>')
        tip = f"{label}: {fmt_fn(v)}"
        if row.get("tip"):
            tip += f" · {row['tip']}"
        bars.append(
            f'<div class="{_cls("hbar-row", state)}"'
            f' title="{escape(tip + _pick_hint(can, state))}"'
            f'{_pick_attrs(label, can, state, keyboard=True)}>'
            f'<span class="hbar-label">{escape(label)}</span>'
            f'<span class="hbar-track">{fill}</span>'
            f'<span class="hbar-val">{fmt_fn(v)}</span>'
            "</div>"
        )
    return head + '<div class="hbars">' + "".join(bars) + "</div></div>"


# ══════════════════════════════════════════════════════════════════════════════
# CELL BUILDERS
# ══════════════════════════════════════════════════════════════════════════════
def _null_cell() -> str:
    return f'<span style="color:#b8c2d4">{tx.NULL_CELL}</span>'


def _aging_chip(bucket) -> str:
    label = str(bucket)
    color = tx.AGING_COLOR.get(label, "#b8c2d4")
    return f'<span class="chip chip-age" style="background:{color}">{escape(label)}</span>'


def _price_source_pill(row) -> str:
    src = row["price_source"]
    if src is None or pd.isna(src):
        return '<span class="status-pill pill-none">NO PRICE</span>'
    return f'<span class="status-pill pill-live">{escape(str(src))}</span>'


def _signed(v, fmt_fn) -> str:
    """Green when >= 0, red when negative — the template's convention."""
    if v is None or pd.isna(v):
        return _null_cell()
    color = "var(--pos)" if float(v) >= 0 else "var(--neg)"
    return f'<span style="color:{color}">{fmt_fn(v)}</span>'


def _mix_bar(row) -> str:
    """Cost / margin split for ONE case, as a bar under the product name.

    A flat gray bar means unpriced. When the Oracle cost exceeds the wholesale
    price the cost segment fills the whole bar, so an underwater SKU reads as
    all-cost rather than wrapping around.
    """
    price = row["dealernet_price_per_case"]
    if price is None or pd.isna(price) or float(price) <= 0:
        return ('<div class="mix-bar-wrap"><span class="mix-bar-seg" '
                'style="background:#d7dee9;width:100%"></span></div>')
    wholesale = float(price) * tx.WHOLESALE_FACTOR
    cost = float(row["unit_cost_per_case"] or 0.0)
    cost_pct = 100.0 if wholesale <= 0 else max(0.0, min(100.0, cost / wholesale * 100.0))
    return (
        '<div class="mix-bar-wrap">'
        f'<span class="mix-bar-seg" style="background:var(--accent);width:{cost_pct:.1f}%"></span>'
        f'<span class="mix-bar-seg" style="background:var(--accent2);width:{100 - cost_pct:.1f}%"></span>'
        "</div>"
    )


# Price Trend sparkline, after the autos dashboard's sparkline_svg
# (autos-dashboard/fct_table.py). Same size, per-row min/max scaling, end dot,
# <title> hover and hit-rect. Three differences: it plots Dealernet case price,
# it colours by direction, and missing months are gaps rather than zeros.
_SPARK_W, _SPARK_H, _SPARK_PAD = 96, 22, 3
_SPARK_NA = '<span class="spark-na">Insufficient price history</span>'


def _money0(v: float) -> str:
    return f"${v:,.0f}"


def _runs(pts: list[tuple[int, float]]) -> list[list[tuple[int, float]]]:
    """Split points into runs of CONSECUTIVE slot indices.

    Shared by the table sparkline and the drill-down price chart so the two can
    never disagree about what counts as a gap: each run is drawn as one solid
    segment, and the space between runs is bridged with a dotted line.
    """
    if not pts:
        return []
    runs, cur = [], [pts[0]]
    for p in pts[1:]:
        if p[0] == cur[-1][0] + 1:
            cur.append(p)
        else:
            runs.append(cur)
            cur = [p]
    runs.append(cur)
    return runs


def _price_sparkline(trend) -> str:
    """Inline SVG for one SKU's ``(months, prices)``, or the no-history note.

    x is the month's slot in the fixed window, so a gap keeps its width. Present
    months that sit next to each other are joined by a solid line; a gap is
    bridged by a dotted line, and an isolated month is drawn as a dot. Fewer than two
    priced months gives the note, because a single point has no trend.
    Direction is the first priced month against the last.
    """
    if not isinstance(trend, tuple) or len(trend) != 2:
        return _SPARK_NA
    months, prices = trend
    n = len(prices)
    pts = [(i, float(v)) for i, v in enumerate(prices)
           if v is not None and not pd.isna(v)]
    if n < 2 or len(pts) < 2:
        return _SPARK_NA

    w, h, pad = _SPARK_W, _SPARK_H, _SPARK_PAD
    lo = min(v for _i, v in pts)
    hi = max(v for _i, v in pts)
    span = hi - lo

    def xy(i: int, v: float) -> tuple[float, float]:
        x = pad + (w - 2 * pad) * i / (n - 1)
        y = h / 2 if span <= 0 else pad + (h - 2 * pad) * (1 - (v - lo) / span)
        return x, y

    runs = _runs(pts)
    # Dotted bridges across interior gaps, drawn first so the solid runs and
    # dots paint over their ends. Leading/trailing empty months get none.
    marks = []
    for a, b in zip(runs, runs[1:]):
        (x1, y1), (x2, y2) = xy(*a[-1]), xy(*b[0])
        marks.append(f'<line class="spark-gap" x1="{x1:.1f}" y1="{y1:.1f}" '
                     f'x2="{x2:.1f}" y2="{y2:.1f}"/>')
    for run in runs:
        coords = [xy(i, v) for i, v in run]
        if len(coords) == 1:
            x, y = coords[0]
            marks.append(f'<circle class="spark-pt" cx="{x:.1f}" cy="{y:.1f}" r="1.5"/>')
        else:
            line = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
            marks.append(f'<polyline class="spark-line" points="{line}"/>')

    (i0, first), (i1, last) = pts[0], pts[-1]
    trend_cls = "up" if last > first else "down" if last < first else "flat"
    tip = (f"Dealernet avg case price: {months[i0]:%b %y} {_money0(first)} → "
           f"{months[i1]:%b %y} {_money0(last)}")
    if first > 0:
        tip += f" ({(last - first) / first * 100:+.0f}%)"
    tip += f" · {len(pts)} of {n} months with trades"
    tip = escape(tip)
    lx, ly = xy(i1, last)
    return (f'<svg class="spark {trend_cls}" width="{w}" height="{h}" '
            f'viewBox="0 0 {w} {h}" role="img" aria-label="{tip}">'
            f'<title>{tip}</title><rect class="spark-hit" width="{w}" height="{h}"/>'
            + "".join(marks)
            + f'<circle class="spark-dot" cx="{lx:.1f}" cy="{ly:.1f}" r="2.25"/></svg>')



# ══════════════════════════════════════════════════════════════════════════════
# DRILL-DOWN PRICE HISTORY CHART
# ══════════════════════════════════════════════════════════════════════════════
# The big sibling of _price_sparkline: same gap/run logic (both call _runs), same
# <title>-only hover, but a real axis, two price bases, a cost reference line and
# a trade-count strip. It is PAGE-LEVEL html (see render(raw=True)), not a
# component, so the SVG must stay free of newlines and all hover is native <title>.
_PC = {
    "w": 960, "pad_l": 58, "pad_r": 16,
    "top": 14, "bot": 152,            # price plot band
    "vol_top": 168, "vol_bot": 200,   # trade-count strip
    "xlbl": 218, "h": 232,
}


# The share of the plot the PRICE band must keep once the cost line is folded into
# the y domain. Below this the cost line is pinned and labelled instead.
_PC_BAND_MIN = 0.35


def _nice_axis(lo: float, hi: float, ticks: int = 4) -> tuple[float, float, list[float]]:
    """Round ``[lo, hi]`` out to a 1 / 2 / 5 x 10^k step and return the tick values."""
    if not (hi > lo):
        pad = abs(hi) * 0.1 or 1.0
        lo, hi = hi - pad, hi + pad
    raw = (hi - lo) / max(1, ticks)
    mag = 10.0 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    step = next((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), 10 * mag)
    nlo = math.floor(lo / step) * step
    nhi = math.ceil(hi / step) * step
    out, v = [], nlo
    while v <= nhi + step * 1e-9:
        out.append(round(v, 6))
        v += step
    return nlo, nhi, out


def _series_marks(pts, xy, cls: str) -> list[str]:
    """One series as solid runs, dotted gap bridges and isolated dots.

    ``cls`` is the CSS stem: ``pc-ws`` yields ``.pc-ws`` / ``.pc-ws-gap`` /
    ``.pc-ws-pt``. Bridges are emitted FIRST so the solid runs paint over them,
    exactly as _price_sparkline does.
    """
    runs = _runs(pts)
    marks = []
    for a, b in zip(runs, runs[1:]):
        (x1, y1), (x2, y2) = xy(*a[-1]), xy(*b[0])
        marks.append(f'<line class="{cls}-gap" x1="{x1:.1f}" y1="{y1:.1f}" '
                     f'x2="{x2:.1f}" y2="{y2:.1f}"/>')
    for run in runs:
        coords = [xy(i, v) for i, v in run]
        if len(coords) == 1:
            x, y = coords[0]
            marks.append(f'<circle class="{cls}-pt" cx="{x:.1f}" cy="{y:.1f}" r="2"/>')
        else:
            line = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
            marks.append(f'<polyline class="{cls}" points="{line}"/>')
    return marks


def _price_history_svg(months, prices, counts, *, unit_cost) -> str:
    """The chart for one SKU. ``prices`` are the RAW (100%) monthly averages.

    The wholesale (80%) line is the primary series, because every headline figure
    in this dashboard is on that basis; the raw line sits behind it, lighter, as
    context. ``unit_cost`` is a flat reference, not a history.
    """
    n = len(prices)
    pts_raw = [(i, float(v)) for i, v in enumerate(prices)
               if v is not None and not pd.isna(v)]
    if n == 0 or not pts_raw:
        return ""
    pts_ws = [(i, v * tx.WHOLESALE_FACTOR) for i, v in pts_raw]

    g = _PC
    plot_w = g["w"] - g["pad_l"] - g["pad_r"]
    # A single priced month still gets a chart (27% of SKUs are in that state), so
    # the x divisor must never be zero; one point lands at the left edge.
    def x_of(i: int) -> float:
        return g["pad_l"] + (plot_w * i / (n - 1) if n > 1 else 0.0)

    lo = min(v for _i, v in pts_ws)
    hi = max(v for _i, v in pts_raw)
    span0 = hi - lo

    # The cost line joins the y domain only while the PRICE band stays readable.
    # Oracle cost can be a tiny fraction of a secondary-market trade price (see
    # MARGIN_CAVEAT.md on the ~12.8x blended markup), and stretching the axis to
    # reach it would flatten the price line into a horizontal smear - losing the
    # movement the chart exists to show. The test is therefore "would the price
    # band still fill at least _PC_BAND_MIN of the plot": if not, the line is
    # pinned to the nearer edge and labelled "(off scale)", so a pinned line can
    # never be misread as a level while its real value stays on screen.
    cost = None if unit_cost is None or pd.isna(unit_cost) else float(unit_cost)
    cost_off = False
    if cost is not None and cost > 0:
        widened = max(hi, cost) - min(lo, cost)
        if span0 <= 0 or span0 / widened >= _PC_BAND_MIN:
            lo, hi = min(lo, cost), max(hi, cost)
        else:
            cost_off = True
    else:
        cost = None

    nlo, nhi, tick_vals = _nice_axis(lo, hi)
    vspan = (nhi - nlo) or 1.0

    def y_of(v: float) -> float:
        return g["bot"] - (g["bot"] - g["top"]) * (v - nlo) / vspan

    def xy(i: int, v: float) -> tuple[float, float]:
        return x_of(i), y_of(v)

    parts = []
    # Gridlines + $ labels.
    for tv in tick_vals:
        y = y_of(tv)
        parts.append(f'<line class="pc-grid" x1="{g["pad_l"]:.0f}" y1="{y:.1f}" '
                     f'x2="{g["w"] - g["pad_r"]:.0f}" y2="{y:.1f}"/>')
        parts.append(f'<text class="pc-axis-lbl" x="{g["pad_l"] - 8:.0f}" '
                     f'y="{y + 3:.1f}" text-anchor="end">{escape(_money0(tv))}</text>')

    # Trade-count strip. Scaled to the window's own peak, with a floor so a
    # single-trade month is a visible stub rather than nothing.
    max_n = max(counts) if counts else 0
    if max_n > 0:
        bar_w = max(2.0, min(14.0, plot_w / max(n, 1) * 0.5))
        vh = g["vol_bot"] - g["vol_top"]
        for i, c in enumerate(counts):
            if c <= 0:
                continue
            bh = max(1.5, vh * c / max_n)
            parts.append(f'<rect class="pc-vol" x="{x_of(i) - bar_w / 2:.1f}" '
                         f'y="{g["vol_bot"] - bh:.1f}" width="{bar_w:.1f}" '
                         f'height="{bh:.1f}" rx="1"/>')
        parts.append(f'<text class="pc-axis-lbl" x="{g["pad_l"] - 8:.0f}" '
                     f'y="{g["vol_bot"]:.0f}" text-anchor="end">'
                     f'{tx.fmtq(max_n)}</text>')
        parts.append(f'<text class="pc-axis-lbl" x="{g["pad_l"] - 8:.0f}" '
                     f'y="{g["vol_top"] + 8:.0f}" text-anchor="end">trades</text>')

    # Cost reference line.
    if cost is not None:
        cy = y_of(min(max(cost, nlo), nhi)) if cost_off else y_of(cost)
        parts.append(f'<line class="pc-cost" x1="{g["pad_l"]:.0f}" y1="{cy:.1f}" '
                     f'x2="{g["w"] - g["pad_r"]:.0f}" y2="{cy:.1f}"/>')
        lbl = f"Cost {_money0(cost)}" + (" (off scale)" if cost_off else "")
        parts.append(f'<text class="pc-cost-lbl" x="{g["pad_l"] + 4:.0f}" '
                     f'y="{cy - 5:.1f}">{escape(lbl)}</text>')

    # Raw 100% behind, wholesale 80% in front.
    parts += _series_marks(pts_raw, xy, "pc-raw")
    parts += _series_marks(pts_ws, xy, "pc-ws")

    # Per-point markers on the primary series; hollow where one trade backs it.
    for i, v in pts_ws:
        thin = counts[i] == 1
        cls = "pc-thin" if thin else "pc-ws-pt"
        parts.append(f'<circle class="{cls}" cx="{x_of(i):.1f}" '
                     f'cy="{y_of(v):.1f}" r="{2.6 if thin else 2.4:.1f}"/>')

    # x labels, thinned so the ticks cannot collide. The last month is always
    # labelled; if the regular tick before it would land too close, that one is
    # dropped rather than letting the two overprint each other.
    every = max(1, math.ceil(n / 12))
    show = list(range(0, n, every))
    while len(show) > 1 and (n - 1) - show[-1] < max(1, round(every * 0.9)):
        show.pop()
    if show and show[-1] != n - 1:
        show.append(n - 1)
    for i in sorted(set(show)):
        anchor = "start" if i == 0 else "end" if i == n - 1 else "middle"
        parts.append(f'<text class="pc-axis-lbl" x="{x_of(i):.1f}" '
                     f'y="{g["xlbl"]:.0f}" text-anchor="{anchor}">'
                     f'{escape(f"{months[i]:%b %y}")}</text>')

    # One hit rect per month, carrying the month's numbers as a native tooltip.
    slot = plot_w / max(n - 1, 1)
    for i in range(n):
        v = prices[i]
        if v is None or pd.isna(v):
            tip = f"{months[i]:%b %Y} - no case trades"
        else:
            tip = (f"{months[i]:%b %Y} - {tx.fmtq(counts[i])} "
                   f"trade{'' if counts[i] == 1 else 's'} - wholesale "
                   f"{_money0(float(v) * tx.WHOLESALE_FACTOR)} - DN avg "
                   f"{_money0(float(v))}")
        parts.append(f'<rect class="pc-hit" x="{x_of(i) - slot / 2:.1f}" '
                     f'y="{g["top"]:.0f}" width="{slot:.1f}" '
                     f'height="{g["vol_bot"] - g["top"]:.0f}">'
                     f'<title>{escape(tip)}</title></rect>')

    (i0, f0), (i1, l1) = pts_ws[0], pts_ws[-1]
    # Lifted well clear: the label is right-anchored at the same x as the final
    # point, so it extends back OVER the line it belongs to.
    parts.append(f'<text class="pc-end" x="{g["w"] - g["pad_r"]:.0f}" '
                 f'y="{max(g["top"] + 9, y_of(l1) - 13):.1f}" text-anchor="end">'
                 f'{escape(_money0(l1))}</text>')

    aria = (f"Dealernet wholesale case price, {months[i0]:%b %Y} {_money0(f0)} to "
            f"{months[i1]:%b %Y} {_money0(l1)}, "
            f"{len(pts_ws)} of {n} months with trades")
    return (f'<svg class="pchart" viewBox="0 0 {g["w"]} {g["h"]}" role="img" '
            f'aria-label="{escape(aria)}"><title>{escape(aria)}</title>'
            + "".join(parts) + "</svg>")


def _pc_legend() -> str:
    items = (
        ('dot-line', f"Wholesale ({int(tx.WHOLESALE_FACTOR * 100)}%)"),
        ('dot-raw', "DN avg (100%)"),
        ('dot-cost', "Unit cost / case"),
        ('dot-vol', "Trades per month"),
    )
    return ('<div class="legend" title="' + escape(TIP_PRICE_HISTORY) + '">'
            + "".join(f'<div class="legend-item"><div class="legend-dot {c}"></div>'
                      f'{escape(t)}</div>' for c, t in items)
            + '<span class="info-tip">&#9432;</span></div>')


def detail_chart_html(hist, *, unit_cost, as_of=None, error=None,
                      mapped: bool = True) -> str:
    """The price-history section of the SKU Snapshot.

    ``hist`` is ``(months, prices, counts)`` from data.load_sku_price_history, or
    None. Every branch returns a section, never an empty string: a reader who
    clicked a row is owed an explanation of why there is no line.
    """
    def head(window: int) -> str:
        # The window is the one actually DRAWN, which is not the query depth: the
        # loader trims leading months with no trades. A title reading "36 months"
        # above a 12-month axis is the kind of small lie that costs a reader trust
        # in every other number on the panel.
        return ('<div class="detail-chart">'
                '<div class="detail-chart-title">Dealernet case <b>trade</b> price'
                f' &#183; last {window} months'
                f'<span class="info-tip" title="{escape(TIP_PRICE_HISTORY)}">'
                '&#9432;</span></div>')

    def shell(msg: str) -> str:
        return (head(queries.DETAIL_MONTHS)
                + f'<div class="pchart-empty">{escape(msg)}</div></div>')

    if error is not None:
        return shell(f"Price history unavailable ({type(error).__name__}). "
                     "Hit ↻ Refresh to retry.")
    if not mapped:
        return shell("No Dealernet product is mapped to this SKU, so it has no "
                     "trade history.")
    if not hist or not hist[0]:
        return shell(f"No Dealernet case trades in the last "
                     f"{queries.DETAIL_MONTHS} months.")

    months, prices, counts = hist
    svg = _price_history_svg(months, prices, counts, unit_cost=unit_cost)
    if not svg:
        return shell(f"No Dealernet case trades in the last "
                     f"{queries.DETAIL_MONTHS} months.")

    priced = [i for i, v in enumerate(prices) if v is not None and not pd.isna(v)]
    thin = sum(1 for i in priced if counts[i] == 1)

    notes = []
    if len(priced) == 1:
        notes.append(f"<em>1 month with trades</em> in this window &#8212; a point, "
                     f"not a trend.")
    else:
        notes.append(f"<em>{len(priced)} of {len(months)} months</em> carry case "
                     f"trades.")
    if thin:
        notes.append(f"<em>{thin} of {len(priced)}</em> priced months rest on a "
                     f"single trade, drawn as a hollow point.")
    notes.append("The panel's DN Price / Case is the single <em>most recent</em> case "
                 "trade (DN Latest), so it need not equal this line's last point.")
    notes.append("Unit cost is the snapshot's per-case cost &#8212; a flat reference, "
                 "not a cost history.")
    notes.append(f"Window ends with the As-of month ({as_of:%b %Y})."
                 if as_of is not None else "The current month is partial.")

    return (head(len(months)) + _pc_legend() + svg
            + '<div class="pchart-note">' + " ".join(notes) + "</div></div>")


def _text_cell(key: str):
    def fn(row):
        v = row[key]
        if v is None or (not isinstance(v, str) and pd.isna(v)):
            return _null_cell()
        return escape(str(v))
    return fn


def _num_cell(key: str, fmt_fn):
    def fn(row):
        return fmt_fn(row[key])
    return fn


def _date_cell(key: str):
    def fn(row):
        return tx.fmt_date(row[key])
    return fn


def _sum_total(key: str, fmt_fn):
    def fn(totals):
        return fmt_fn(totals.get(key))
    return fn


# ══════════════════════════════════════════════════════════════════════════════
# COLUMN SPEC — mirrors the template's GROUPS array.
#
# A group is (label, header_css, [columns]); a column is
# (key, header, td_css, sort_type, cell_fn, total_fn). One definition drives the
# two-row header, the body rows and the footer totals, so nothing can drift out
# of alignment. Column ORDER is fixed here, verbatim.
# ══════════════════════════════════════════════════════════════════════════════
def _col(key, header, td, sort_type, cell, total=None, *, tip=None, sortable=True):
    """``tip`` becomes the header's hover text. ``sortable=False`` keeps a column
    (the sparkline) out of the sort menu and makes its header inert."""
    return {"key": key, "header": header, "td": td, "sort": sort_type,
            "cell": cell, "total": total, "tip": tip, "sortable": sortable}


# ── Tooltip copy ─────────────────────────────────────────────────────────────
# Shared by the column headers, the KPI cards and the aging section so each
# definition is written once.
AGING_SOURCE_NOTE = (
    "Aging is based on the street date recorded in Oracle item master (item EFF). "
    "Recorded street dates may not reflect subsequent changes to actual release dates."
)
TIP_AGING = (
    AGING_SOURCE_NOTE + " Buckets measure days from street date to today: 0-3 months "
    "(up to 91 days), 3-6 (182), 6-12 (365), 12-24 (730), 24+ beyond that. Unknown = "
    "no street date recorded."
)
TIP_DN_SOURCE = (
    "Dealernet case price from the most recent completed case trade in Dealernet's "
    "offer history. A product with no case trade, or whose latest box trade is more "
    "than 60 days newer than its latest case trade, uses that box trade x the "
    "Oracle boxes per case (Price Source says which). Each trade is tagged For Sale or "
    "Wanted by which side's listing it came from; both are included, and no open asks "
    "or bids are used. The Dealernet "
    "product is matched to the SKU by UPC, else by the Dealernet SKU mapping on category, "
    "subcategory, box type and year (exact year, else year-1, else year-2)."
)
TIP_DN_PRICE = (
    "DN Price / Case at 80%: the Dealernet case price x 0.8 wholesale factor, "
    "the price behind Wholesale Value. The full (100%) price is in the SKU Snapshot "
    "and the export. " + TIP_DN_SOURCE
)
TIP_PRICE_TREND = (
    "Monthly average Dealernet case trade price over the trailing 12 months, ending at the "
    "As Of month. Green = up and red = down, comparing the first and last months with "
    "trades. Dotted segments = months with no Dealernet case trades. Per-case price, so changes in "
    "on-hand quantity do not affect it."
)
TIP_PRICE_HISTORY = (
    "Monthly average Dealernet case TRADE price for the Dealernet product matched to "
    "this SKU: completed trades from Dealernet's offer history, averaged per month. "
    "For Sale / Wanted only says which side's listing a trade came from, and both are "
    "included; open asks and bids are not part of this price. The green line is the "
    "wholesale (80%) basis every headline figure on this dashboard uses; the gray line "
    "is the raw 100% average. Dotted segments are months with no case trades, never a "
    "price of zero. Per-case price, so changes in on-hand quantity do not affect it."
)
TIP_INV_VALUE = (
    "Inventory Valuation: Oracle book value, i.e. what the vault cost (on-hand cases x "
    "Oracle unit cost). Differs from Wholesale Value, which is what it would sell for."
)
TIP_WHOLESALE = (
    "Wholesale Value: on-hand cases x Dealernet case price x 0.8 wholesale factor "
    "(i.e. cases x DN Price / Case). Covers priced SKUs only. The margin figures are "
    "measured against this. The gross 100% Market Value is in the SKU Snapshot. "
    + TIP_DN_SOURCE
)
TIP_MARGIN = (
    "Unrealized Gross Margin = Wholesale Value - Inventory Value - royalty ({roy}) "
    "- freight ({fr}, {fpct} of Wholesale Value). Royalty = each SKU's Card Plan "
    "wholesale rate (licensor 1 + licensor 2, product group, No Channel) x its "
    "Wholesale Value. A SKU with no product-group match uses its brand's average "
    "rate (see the SKU Snapshot). The markup chip is still Wholesale Value / "
    "Inventory Value, before royalty."
)
TIP_MARGIN_NO_FREIGHT = (
    "Unrealized Gross Margin = Wholesale Value - Inventory Value - royalty ({roy}). "
    "Royalty = each SKU's Card Plan "
    "wholesale rate (licensor 1 + licensor 2, product group, No Channel) x its "
    "Wholesale Value. A SKU with no product-group match uses its brand's average "
    "rate (see the SKU Snapshot). The markup chip is still Wholesale Value / "
    "Inventory Value, before royalty."
)
TIP_AS_OF = (
    "Month-end snapshot of Oracle inventory (quantity, cost, street date). "
    "Dealernet prices and aging always reflect today; the Price Trend window ends "
    "at the selected month."
)

TIP_UOM = (
    "Case for -CSE and plain item numbers, Box for -DB. A Box row's quantity and "
    "unit cost are converted to cases (boxes / boxes per case), so it is valued at "
    "the Dealernet case price divided by boxes per case."
)


GROUPS = [
    # The anchor column sits outside every band — black header, pinned, and it
    # carries the cost/margin mini-bar under the product name.
    ("", "", [
        _col("product_name", "Product Name (Oracle)", "", "text",
             lambda r: escape(str(r["product_name"] or "")) + _mix_bar(r)),
    ]),
    ("&#9670; Identity", "th-identity", [
        _col("price_trend", "Price Trend (12 Mo)", "td-spark", "none",
             lambda r: _price_sparkline(r.get("price_trend")),
             tip=TIP_PRICE_TREND, sortable=False),
        _col("box_type", "Box Type", "td-left", "text", _text_cell("box_type")),
        _col("item_number", "Item Number", "td-left td-code", "text", _text_cell("item_number")),
        _col("uom", "UOM", "td-left td-muted", "text", _text_cell("uom"), tip=TIP_UOM),
        _col("brand_bucket", "Brand Bucket", "td-left td-muted", "text", _text_cell("brand_bucket")),
    ]),
    ("&#9670; Inventory", "th-inventory", [
        _col("quantity_cases", "Qty (Cases)", "", "num",
             _num_cell("quantity_cases", tx.fmtq_cases), _sum_total("quantity_cases", tx.fmtq)),
        _col("aging_bucket", "Aging Bucket", "td-left", "text",
             lambda r: _aging_chip(r["aging_bucket"]), tip=TIP_AGING),
        _col("inventory_value", "Inventory Value", "td-total", "num",
             _num_cell("inventory_value", tx.fmt), _sum_total("inventory_value", tx.fmt),
             tip=TIP_INV_VALUE),
    ]),
    ("&#9670; Pricing", "th-pricing", [
        _col("unit_cost_per_case", "Unit Cost / Case", "", "num",
             _num_cell("unit_cost_per_case", tx.fmt)),
        _col("dn_price_80_per_case", "DN Price / Case", "", "num",
             _num_cell("dn_price_80_per_case", tx.fmt), tip=TIP_DN_PRICE),
        _col("wholesale_value", "Wholesale Value", "", "num",
             _num_cell("wholesale_value", tx.fmt), _sum_total("wholesale_value", tx.fmt),
             tip=TIP_WHOLESALE),
    ]),
    ("&#9670; Margin", "th-margin", [
        # The footer % is Σprofit / Σwholesale from transforms.table_totals, not an
        # average of the per-row percentages.
        _col("margin_pct", "Margin %", "", "num",
             lambda r: _signed(r["margin_pct"], tx.fmt_pct), _sum_total("margin_pct", tx.fmt_pct)),
        _col("total_potential_profit", "Potential Profit", "", "num",
             lambda r: _signed(r["total_potential_profit"], tx.fmt),
             _sum_total("total_potential_profit", tx.fmt)),
        _col("margin_dollars_per_case", "Margin $ / Case", "", "num",
             lambda r: _signed(r["margin_dollars_per_case"], tx.fmt)),
    ]),
]

COLUMNS = [c for _label, _css, cols in GROUPS for c in cols]
COLUMN_BY_KEY = {c["key"]: c for c in COLUMNS}
# Sort-menu options: the on-screen header paired with its column key.
SORT_OPTIONS = [(c["key"], c["header"]) for c in COLUMNS if c["sortable"]]


def _td_attr(col: dict) -> str:
    """``class="..."`` attribute for a body/footer cell, or empty when unstyled."""
    return f' class="{col["td"]}"' if col["td"] else ""


def product_table_html(df: pd.DataFrame, totals: dict, *, selected: str | None,
                       sort_col: str, sort_asc: bool, base: pd.DataFrame) -> str:
    """The 15-column banded product table.

    Columns dropped from the table (Dealernet Name, Street Date, Brand, Pack
    Config, Price Source, DN Trades, DN Latest) are still in the SKU Snapshot
    and the export.

    Rows carry ``data-key`` (the item number) and header cells carry
    ``data-sort`` (the column key); ``interactive.table`` binds click listeners to
    both. No inline ``onclick`` — the SiS content-security policy forbids it, and
    the component's JS is the supported path.

    ``df`` is the rows in display order; ``base`` is the same rows in their
    unsorted order. Each row carries ``data-i``, its position in ``base``, which
    is the index ``transforms.sort_ranks(base, ...)`` is aligned to and the tie
    break of a stable sort - together they let the component re-order the rows
    in the browser. A sortable header carries ``data-dir``, the direction a
    first click on it sorts in.
    """
    position = {label: i for i, label in enumerate(base.index)}
    ghead = ['<tr class="col-group-header">']
    chead = ["<tr>"]
    for glabel, gcss, cols in GROUPS:
        if glabel == "":
            ghead.append("<th></th>")
        else:
            ghead.append(f'<th colspan="{len(cols)}" class="{gcss}">{glabel}</th>')
        for c in cols:
            classes = [gcss] if gcss else []
            if c["td"] == "td-total":
                classes.append("td-total")
            if c["key"] == sort_col:
                classes.append("sorted")
            tip = f' title="{escape(c["tip"])}"' if c["tip"] else ""
            if not c["sortable"]:
                # No data-sort: interactive.table binds clicks only to
                # th[data-sort], so this header is inert.
                classes.append("no-sort")
                cls = f' class="{" ".join(classes)}"'
                chead.append(f'<th{cls}{tip}>{c["header"]}</th>')
                continue
            cls = f' class="{" ".join(classes)}"' if classes else ""
            arrow = ("↑" if sort_asc else "↓") if c["key"] == sort_col else "↕"
            dim = "" if c["key"] == sort_col else ' style="opacity:.3"'
            # A fresh column starts ascending for text and descending for
            # numbers, which is the useful default in each case.
            first = "asc" if c["sort"] == "text" else "desc"
            chead.append(
                f'<th{cls}{tip} data-sort="{escape(c["key"])}" data-dir="{first}">'
                f'{c["header"]}<span class="sort-arrow"{dim}>{arrow}</span></th>'
            )
    ghead.append("</tr>")
    chead.append("</tr>")

    ncols = len(COLUMNS)
    body = []
    for label, row in df.iterrows():
        key = str(row["item_number"])
        sel = ' class="selected"' if selected is not None and key == selected else ""
        cells = "".join(f"<td{_td_attr(c)}>{c['cell'](row)}</td>" for c in COLUMNS)
        body.append(f'<tr data-key="{escape(key)}" data-i="{position[label]}"{sel}>{cells}</tr>')
    if not body:
        body = [f'<tr><td class="no-data" colspan="{ncols}">'
                "No products match these filters.</td></tr>"]

    # Footer totals cover the WHOLE filtered set, which is the same set the table
    # renders (there is no pagination), so the numbers tie to what is on screen.
    fcells = [f'<td>TOTAL ({tx.fmtq(totals.get("_rows", len(df)))} SKUs)</td>']
    for c in COLUMNS[1:]:
        fcells.append(f"<td{_td_attr(c)}>{c['total'](totals) if c['total'] else ''}</td>")
    foot = '<tr class="tfoot-row">' + "".join(fcells) + "</tr>"

    return ('<div class="table-wrap"><table><thead>'
            + "".join(ghead) + "".join(chead)
            + "</thead><tbody>" + "".join(body)
            + "</tbody><tfoot>" + foot + "</tfoot></table></div>")


def _rate(v) -> str:
    """Royalty rates need two decimals: 14.25%, not 14.2%."""
    return f"{float(v) * 100:.2f}%"


def _royalty_rate_cell(row) -> str:
    """``28.25% · NBA - Chrome (14.25% + 14.00%)``, or the fallback it used."""
    rate = row.get("royalty_rate")
    if rate is None or pd.isna(rate):
        return _null_cell()
    src = row.get("royalty_rate_source")
    pg = row.get("royalty_product_group")
    if src == "Product group" and pg is not None and not pd.isna(pg):
        l1, l2 = row.get("licensor1_rate"), row.get("licensor2_rate")
        parts = " + ".join(_rate(v) for v in (l1, l2) if v is not None and not pd.isna(v))
        detail = f"{escape(str(pg))} ({parts})" if parts else escape(str(pg))
    else:
        detail = escape(str(src or ""))
    return f"{_rate(rate)} &middot; {detail}"


def detail_panel_html(row, *, hist=None, hist_error=None, as_of=None) -> str:
    """Inline drill-down panel for one SKU.

    Carries every field the table dropped (Dealernet Name, Street Date, Brand,
    Pack Config, mapping, trades, DN Latest) plus both price bases: DN Price
    and Market Value at 100%, next to their 80% (wholesale) counterparts, and
    below them the price-history chart.

    An expanding panel rather than an overlay modal, matching the template (which
    has no true modals either).

    The chart is the panel's THIRD child, inside the same returned string and the
    same element. That is deliberate: the reserved viewport comes from
    ``:has(.detail-panel) { min-height: 100vh }`` on the element's CONTAINER, so a
    chart emitted as a second st element would land a full screen below the panel
    the scroll anchor just delivered the reader to. ``hist`` is None for an
    unmapped SKU as well as a failed query - the two are told apart by
    ``mapping_status``, so the reader is never shown the wrong reason.
    """
    def cell(label: str, value: str, color: str | None = None) -> str:
        style = f' style="color:{color}"' if color else ""
        return (f'<div class="detail-cell"><div class="dc-lbl">{label}</div>'
                f'<div class="dc-val"{style}>{value}</div></div>')

    dn_name = row["dealernet_name"]
    dn_cell = escape(str(dn_name)) if dn_name and not pd.isna(dn_name) else _null_cell()
    pack = " × ".join(tx.fmt_int(row[k]) for k in
                      ("boxes_per_case", "packs_per_box", "cards_per_pack"))
    listings = tx.fmtq(row["dn_listing_count"]) if row["dn_listing_count"] else _null_cell()

    def money(key: str) -> str:
        v = row.get(key)
        return _null_cell() if v is None or pd.isna(v) else tx.fmt(v)

    def date_or_null(key: str) -> str:
        v = row.get(key)
        return _null_cell() if v is None or pd.isna(v) else tx.fmt_date(v)

    brand = row.get("brand")
    brand_cell = escape(str(brand)) if brand and not pd.isna(brand) else _null_cell()
    return (
        '<div class="detail-panel">'
        '<div class="detail-panel-header">'
        f'<div class="detail-panel-title">{escape(str(row["product_name"] or ""))}</div>'
        f'<span class="detail-count-badge">{escape(str(row["item_number"]))}</span>'
        f'<span class="detail-count-badge">{escape(str(row["brand_bucket"]))}</span>'
        "</div>"
        '<div class="detail-grid">'
        + cell("Dealernet Name", dn_cell)
        + cell("Mapping Status", _price_source_pill(row))
        + cell("Aging Bucket", _aging_chip(row["aging_bucket"]))
        + cell("Street Date", date_or_null("street_date"))
        + cell("Brand", brand_cell)
        + cell("UOM", escape(str(row.get("uom") or "")) or _null_cell())
        + cell("Qty (Cases)", tx.fmtq_cases(row["quantity_cases"]))
        + cell("Pack Config", pack)
        + cell("Inventory Value", tx.fmt(row["inventory_value"]), "var(--gold)")
        + cell("DN Price / Case (100%)", money("dealernet_price_per_case"))
        + cell("DN Price / Case (80%)", money("dn_price_80_per_case"))
        + cell("Market Value (100%)", money("market_value"))
        + cell("Wholesale Value (80%)", money("wholesale_value"), "var(--accent2)")
        + cell("Royalty Rate (wholesale)", _royalty_rate_cell(row))
        + cell("Royalty Cost", money("royalty_cost"))
        + (cell(f"Freight ({tx.FREIGHT_PCT:.0%})", money("freight_cost")) if tx.FREIGHT_PCT else "")
        + cell("Margin % (after royalty)", _signed(row["margin_pct"], tx.fmt_pct))
        + cell("Potential Profit (after royalty)", _signed(row["total_potential_profit"], tx.fmt))
        + cell("Potential Profit (pre-royalty)",
               _signed(row.get("total_potential_profit_pre_royalty"), tx.fmt))
        + cell("Markup Multiple", tx.fmt_mult(row["markup_multiple"]))
        + cell("DN Trades", listings)
        + cell("DN Latest", date_or_null("dn_latest_date"))
        + "</div>"
        + detail_chart_html(hist, unit_cost=row.get("unit_cost_per_case"),
                            as_of=as_of, error=hist_error,
                            mapped=row.get("mapping_status") == "Mapped")
        + "</div>"
    )
