---
name: "dealernet-offer-history-migration"
created: "2026-11-23T19:53:35.512Z"
status: pending
---

# Plan: Move DealerNet prices to DEALERNET\_OFFER\_HISTORY\_API

## Goal

Replace the DealerNet price source in `queries.py` (the shared `_DN_CTES` block and `DN_PRICE_HISTORY_SQL`). Today it is `EDP_SILVER.ORDERS.DEALERNET_ORDERS`, joined on category, subcategory, box type and year. The new source is `DESA_BRONZE.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API`, keyed by `PRODUCT_ID`. Each SKU is resolved:

1. **By UPC first**, through `TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM` (`BASE_SKU` to `UPC`).
2. **Then by the existing year tiers**, using `EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS` with the box type normalized (`' vN'` stripped).

The price definition stays the same: the all-time average **case** offer price, asks and bids together, with `BOXES_PER_CASE > 1` standing in for `UOM = 'case'`. The only thing that changes is which SKUs get a price, and from which DealerNet product.

## Standalone stance

From here on the dashboard is its own system of record and **does not track the Sigma workbook**.

- **No parity gate.** A change no longer has to reproduce workbook figures. It is checked against the **app's own previous output**: a frozen baseline captured before the change (step 1).
- **No Sigma fallback.** The flag that turned off priority 0 to stay near parity is dropped. The UPC match is simply the pricing rule.
- **Inherited rules stay, restated as app rules.** These behaviors came from the workbook. They are kept as they are, but documented on their own merits, not as "because Sigma does it":
  - `-CSE` / `-DB` rows are kept at any quantity.
  - The gross `market_value` vs the ×0.8 `wholesale_value` split.
  - The priced-vs-all asymmetry in Unrealized Gross Margin.
  - `brand_bucket` keyed on the raw brand.
- **Out of scope:** changing any of those behaviors. Now that parity no longer constrains them, each is fair game for a follow-up, but not in this change.

## Findings from the investigation (2026-11-23)

- **Same feed.** `DEALERNET_ORDERS` is this offer feed rolled down to the day, without the product key. Both carry For Sale / Wanted.
- **UOM rule.** `UOM='case'` lines up exactly with `BOXES_PER_CASE>1`, and `'box'` with `=1`. `PRICE` is the case price.
- **Price agreement.** On the 182 SKUs priced both ways: median ratio 1.000, 174 within 2%, totals within 0.8%.
- **Coverage.** The draft prices 262 of 288 live vault keys (237 by UPC, 25 by attributes). The current path prices 218.
- **UPC hits are clean.** Every hit resolves to exactly one `PRODUCT_ID`. Some correct a wrong attribute mapping, e.g. FGC006247 Blaster v1 vs v2.
- **Freshness.** The table refreshes daily (about 6am ET). `OFFER_HISTORY_ID` is unique.

## Approach

### 1. Freeze the pre-change baseline

Before touching `queries.py`, run the current `inventory_sql()` and `dn_price_history_sql()` on the live snapshot. Save the results to `output/baseline/<date>_pre_offer_api/` as `inventory.csv` and `price_history.csv`, plus a `summary.json` holding:

- SKU, product, brand and box-type counts, and cases.
- Inventory valuation and priced-only valuation.
- Market value and wholesale value.
- Mapped / No Price counts.

This is the "before" side of the diff in step 7. The README's 2026-09-15 workbook figures are not used, and they are already stale since the per-`ITEM_NUMBER` grain change.

### 2. Rewrite the shared price block (`queries.py:57-137`)

Replace the three UNION ALL priority blocks with:

- **`dn_offers`**: the offer rows plus `box_type_norm = REGEXP_REPLACE(TRIM(box_type), ' v[0-9]+$', '')`.

- **`dn_sku_product`**: one row per (sku, product\_id, year\_priority).

  - **Priority 0** is the UPC match: `ARRAY_CONTAINS(REPLACE(x.upc,'-','')::VARIANT, SPLIT(o.upc, ','))`.
  - **Priorities 1-3** keep the existing year / year-1 / year-2 attribute rules, joined on `box_type_norm`.

- **`dn_prices_deduped`**: the same output columns as today (`SKU`, `ORACLE_SKU_NAME`, `case_price`, `dn_listing_count`, `dn_latest_date`, `price_source`, `year_priority`), plus `product_id`.

  - Filter `boxes_per_case > 1`, group by sku and product\_id, and keep one row per SKU ordered by priority, then listing count.
  - `ORACLE_SKU_NAME` becomes `COALESCE(mapping ORACLE_SKU_NAME, offer NAME)`, so UPC-only SKUs still show a DealerNet name.

Callers keep working because the column names don't change. Join on `item_key`, as today, so the `-CSE` and `-DB` rows still share one price.

### 3. Update `INVENTORY_SQL` (`queries.py:243-255`)

- Add `WHEN 0 THEN 'UPC Match'` to the `year_match_type` CASE.
- Keep `price_source = 'DN Live'`, so the pill and filters (`style._price_source_pill`, `transforms` `f_price_source`) need no change.
- Leave the two inline comments at `queries.py:256-259` in place, but reword them to state the gross-vs-×0.8 rule directly instead of citing the workbook.

### 4. Rewrite `DN_PRICE_HISTORY_SQL` (`queries.py:340-366`)

Join `dn_prices_deduped.product_id` straight to `dn_offers`. This drops the second pass through the mapping and the `year_priority - 1` offset.

- Filter `boxes_per_case > 1`, plus `transaction_date >= window_start` and `< window_end`.
- Group by month on `TRANSACTION_DATE_ET`, an ET date, not the UTC-truncated timestamp.

The sparkline still uses exactly the product the row is priced from, and the SQL gets simpler.

### 5. Remove the Sigma framing from code and docs

- **`queries.py` docstring (lines 1-48).**
  - Drop the workbook ID, the "source of truth" sentence, the 2026-09-15 reconciliation paragraph and the `DESA_SILVER.PRICING` note.
  - Rewrite the DealerNet bullet: offer source, UPC first then the year tiers, box-type normalization, and the case rule.
  - Restate the qty-retention and two-value-bases bullets as app rules.
- **`transforms.py`.**
  - Reword the "workbook" rationale in the `stat_cards` docstring (lines 380-390) and the brand-bucket note (lines 255-259) as app rules.
  - Leave the ordering comment at line 187 as it is, since only the wording mentions the workbook.
- **`style.py`.**
  - `:895` and `:1299`: change "workbook's order" to plain "card/column order".
  - `:1321` `TIP_DN_PRICE`: say the price is the average case offer price (asks + bids), matched by UPC and otherwise by the attribute mapping.
  - `TIP_PRICE_TREND`: change "sales" to "offers".
- **`data.py:194`.** Change "the workbook's NULL-skipping Sum" to "NULL-skipping Sum".
- **`README.md`.**
  - Line 3: drop "workbook-validated".
  - Rewrite the DealerNet prices section (about lines 44-48).
  - Caveat 1: the qty rule stays, with no 238 reconciliation claim.
  - Caveat 2: drop "this is the workbook's number too".
  - Caveat 3b: drop the parity argument and keep the raw-brand bucket as the stated rule.
  - Caveats 4 and 5: present them as deliberate app rules.
  - Caveat 6 (the dev vs prod workbook): delete it.
  - **Reference figures** (lines 144-199): replace them with the post-change baseline from step 7, dated and labeled "app baseline". Note that the market measures drift as offers land.
- **`MARGIN_CAVEAT.md:35`.** Drop "the source workbook produces the same number". The caveat itself stays.
- **`snowflake.yml:26-29`.** The comment should list `DESA_BRONZE` and `TOPPS_DATA_PROD` as required reads.
- **Leave alone:**
  - `docs/fleet/*`: historical notes, accurate for their date.
  - `.snowflake/cortex/plans/vault-inventory-streamlit-port.plan.md`: a past plan.
  - `output/bundle/`: generated on deploy.
- **Project memory.** Record the new source and that Sigma is no longer the baseline.

### 6. Access check for the deploy role

Confirm `POWER_ANALYST_ORACLE_PROD` can SELECT on:

- `DESA_BRONZE.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API`
- `TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM`

Run a `SELECT ... LIMIT 1` under that role. A missing grant blocks deployment: request it first. The local run can still use DJI's role.

### 7. Validate against the frozen baseline

1. Compile `inventory_sql()`, `inventory_sql(<a past month-end>)` and `dn_price_history_sql()` with `only_compile`, then run them.

2. Diff the new output against the step-1 baseline, per `item_number`:

   - **Invariants that must not move:** row count, SKU / product / brand / box-type counts, cases and inventory valuation. A change here means a join fanned out or dropped rows, not a pricing change.
   - **Expected to move:** Mapped / No Price counts, priced-only valuation, market value and wholesale value. Report the before → after values.
   - **Row lists:**
     - SKUs newly priced.
     - SKUs that lost a price (expected 0 or close). Each one must be explained.
     - SKUs whose price moved more than 5%. Each one is tagged with a cause: a UPC version correction, a tier change, or a change in the offer mix.

3. Check the as-of path: on a past month-end, the same invariants hold against a baseline run at that same month-end.

4. Check the sparkline:
   - At least as many SKUs have history as before.
   - The last point is the current partial month.
   - Gaps are still bridged.
   - The last-month average sits close to the row's case price.

5. Save the post-change run as `output/baseline/<date>_offer_api/` (same files as step 1). This is the new reference for the README and for future changes.

6. Restart the local server (kill the PID, run `run_local.sh`) and check the table in the browser via shadowRoot, including a `UPC Match` row.

### 8. Deploy

`snow streamlit deploy vault_inventory_dash --replace --role POWER_ANALYST_ORACLE_PROD`, then `SHOW STREAMLITS` to confirm. Only after the step-7 diff is reviewed and approved.

## Risks and decisions

- **Headline numbers will move, by design.** About 44 more SKUs get priced, so market value, wholesale value and the margin KPIs rise. Anyone comparing them against the Sigma workbook will see a gap. Tell the dashboard's users when this ships, with the before/after summary from step 7.
- **Staging dependency.** `STG_SPS__SUPPLIER_ITEM` lives in another team's staging schema. If it breaks or empties, the attribute tiers still price about 194 SKUs. The step-7 invariants would catch a silent drop. Longer term, ask for an FGC-to-UPC field in the Oracle item master, or get `FGC` filled in the API feed.
- **Bronze layer.** The table has no silver contract. Watch for schema drift on `UPC`, `BOXES_PER_CASE` and `PRICE`.
- **Possible follow-ups, out of scope:**
  - Separate ask and bid prices, or a trailing-30-day median instead of the all-time average.
  - Revisiting the inherited workbook rules listed in "Standalone stance".
