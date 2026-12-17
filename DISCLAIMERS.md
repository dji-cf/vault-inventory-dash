# Disclaimers

How the dashboard's figures are built. This text used to appear in the dashboard's
collapsed "About these numbers" note under the KPI cards.

- **Inventory Valuation** = Oracle unit cost per case × on-hand cases (book value).
- **DN Price / Case** (table) = 80% of the Dealernet (DN) price: the most recent
  completed case trade, or, for a product with no case trade or whose latest box
  trade is more than 60 days newer than its latest case trade, that box trade ×
  the Oracle boxes per case (*Price Source* says which). Dealernet's
  offer history is completed trades only: For Sale /
  Wanted says which side's listing a trade came from, and no open asks or bids
  are used. The full 100% price is in the SKU Snapshot and the export.
- **Wholesale Value** = 80% of the DN price × on-hand cases. It is the headline:
  the KPI card, the table column and its footer all use it. Unpriced SKUs are
  excluded, not counted as zero.
- **Market Value (100%)** = the unadjusted DN price × on-hand cases. It appears
  only in the SKU Snapshot and the export.
- **Potential Profit** = Wholesale Value − Inventory Value, per priced SKU; the
  footer sums priced SKUs only.
- **Unrealized Gross Margin** (KPI card) = Wholesale Value of priced SKUs −
  Inventory Valuation of **all** SKUs, so unpriced stock pulls it down and it
  will not match the Potential Profit footer. See `MARGIN_CAVEAT.md`.
- The **markup chip** is Wholesale Value ÷ Inventory Value over priced SKUs only.
  All figures are pre-royalty.
- Display boxes (`-DB`) are converted to case-equivalents (boxes ÷ boxes per case)
  and valued at the DN case price on the same basis.

The 80% is `transforms.WHOLESALE_FACTOR`, mirrored by the `0.8` literals in
`queries.INVENTORY_SQL`; update this file if it changes. The evidence behind each
point is in the README's "Known data caveats".
