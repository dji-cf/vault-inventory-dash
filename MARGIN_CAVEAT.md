# Margin caveat: blended markup looks too high

This note used to appear as a caption under the KPI cards whenever the blended markup
(then Current Market Value ÷ Oracle cost) was 5× or higher. It was taken out of the
dashboard and moved here.

## What the dashboard showed

> **Unrealized Gross Margin implies a ~16× blended markup.** This is concentrated in
> premium box types (Sapphire, Delight) where the Oracle unit cost looks like a
> per-box figure against a per-case Dealernet price. Sort by *Markup Multiple*,
> available in the export, to see the outliers. Treat the margin card as an upper
> bound until that unit mismatch is resolved upstream.

The multiple was computed live (`cards["markup"]`, formatted by `tx.fmt_mult`), so
the exact figure depends on the current data and filters. It read 16.04× when this
note was written.

## Evidence

- About **$65.5M** gross (100%) market value against **$4.37M** Oracle cost gave a
  blended markup of roughly 16× when this note was written. The card has used the
  80% wholesale basis since 2026-12-04, so the same data now reads about 12.8×.
- The skew concentrates in the premium box types `Sapphire` and `Delight`, which
  show markups of 40–99×.
- Worst case observed: **2025/26 NBA Bowman Sapphire**, $266 Oracle cost against a
  $27,241 Dealernet case price (about 82×).
- The most likely cause is a unit mismatch upstream: the Oracle unit cost looks like
  a **per-box** figure, measured against a **per-case** Dealernet price.

## How to read the numbers

Until the mismatch is fixed, treat **Wholesale Value** and **Unrealized Gross
Margin** as upper bounds. The 80% basis lowers both by a fifth but does not fix the
per-box / per-case mismatch, which is a far larger factor. To find the outliers, sort the export by *Markup
Multiple*.

The economics are questionable, but the fix belongs upstream in Oracle, not in
this app.

## History

- First flagged as a known risk during the Streamlit port
  (`.snowflake/cortex/plans/vault-inventory-streamlit-port.plan.md`), where the
  decision was to build as-is and investigate separately.
- Added as an in-app caption in commit `a4db88c`, and later removed from the GUI in
  favour of this file.
- Still unresolved upstream as far as this repo records.
