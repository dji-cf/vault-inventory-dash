# Margin caveat: blended markup looks too high

This note used to appear as a caption under the KPI cards whenever the blended markup
(Current Market Value ÷ Oracle cost) was 5× or higher. It was taken out of the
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

- About **$65.5M** Current Market Value against **$4.37M** Oracle cost gives a
  blended markup of roughly 16×.
- The skew concentrates in the premium box types `Sapphire` and `Delight`, which
  show markups of 40–99×.
- Worst case observed: **2025/26 NBA Bowman Sapphire**, $266 Oracle cost against a
  $27,241 Dealernet case price (about 82×).
- The most likely cause is a unit mismatch upstream: the Oracle unit cost looks like
  a **per-box** figure, measured against a **per-case** Dealernet price.

## How to read the numbers

Until the mismatch is fixed, treat **Current Market Value** and **Unrealized Gross
Margin** as upper bounds. To find the outliers, sort the export by *Markup
Multiple*.

The source workbook produces the same number, so the dashboard matching it is
correct even though the economics are questionable. The fix belongs upstream in
Oracle, not in this app.

## History

- First flagged as a known risk during the Streamlit port
  (`.snowflake/cortex/plans/vault-inventory-streamlit-port.plan.md`), where the
  decision was to build as-is and investigate separately.
- Added as an in-app caption in commit `a4db88c`, and later removed from the GUI in
  favour of this file.
- Still unresolved upstream as far as this repo records.
