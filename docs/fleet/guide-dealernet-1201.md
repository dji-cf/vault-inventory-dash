# Guide: DealerNet API Migration - Price Review (Tue 2026-12-01, 11:30-12:00 PM ET, Zoom)

For: Maya Iwabuchi. Attendees: Marisa Kaplan, Elizabeth Insoft (Commercial), Meghna Deshpande, Dan Chen, David Ji.
Built: 2026-11-30 by CoCo. Connection `fleet`. Read-only SQL. Code base: branch `coco/vault-asof-snapshot` (trunk), read in worktree `coco/guide-dealernet-1201`.

PENDING = "PENDING" (one marker for this file; grep `PENDING`).

Labels: **CONFIRMED** = a query in this file or the code shows it. **LIKELY** = strong evidence, not proven.

---

## 0. Key numbers (read this first)

| # | What | OLD (trunk feed) | NEW (API tables, trunk logic) | Query |
|---|---|---|---|---|
| 1 | SKUs on screen (after `drop_empty_skus`) | 244 | 244 | Q3, Q6 |
| 2 | Mapped | 204 | 169 | Q3, Q6 |
| 3 | No Price | 40 | 75 (40 + 35 that lose their price) | Q3, Q6 |
| 4 | Current Market Value (gross, qty x case price) | $77,272,794 (card: $77.3M) | $64,144,557 (card: $64.1M) | Q3, Q7 |
| 5 | Change, all SKUs | | -$13,128,237 (-17.0%) | Q7 |
| 6 | Part of #5 from the 35 SKUs with no NEW price | | -$13,061,835 | Q7 |
| 7 | Change on the 169 SKUs priced in both | $64,210,959 | $64,144,557 = -$66,402 (-0.10%) | Q7 |
| 8 | Of those 169: same price (within 0.1%) / up / down | | 137 / 14 / 18 | Q7 |
| 9 | Largest move up / down (169 SKUs) | | +0.57% / -11.8% | Q7 |

Plain meaning: **when the NEW tables find a price, it is almost the same price.** The big drop in value is **lost matches, not price change** (LIKELY cause: product name text in the API products table, see Q8).

Raw query rows: 283 (Q3). Screen hides 39 empty SKUs (0 cases and $0 cost). The 2026-11-09 screen showed 191 / 34 / 225; Vault inventory grew since then. Use the Q3 numbers above for 2026-12-01 (they can move again if Vault changes overnight).

**Important limit.** NEW here = the trunk rule (all-time `AVG` of For Sale + Wanted case rows, year priority 1/2/3) applied to the API tables. **David Ji's review build may use a different rule (LIKELY).** I did not see its code. Where the guide says "David's app shows", the number is `PENDING - David Ji`.

---

## 1. Screen map (trunk app, `streamlit_app.py` on `coco/vault-asof-snapshot`)

The app is ONE page. No tabs. Order on screen: header, MAPPING strip, KPI cards, context bar, filter bar, notes, Aging Composition, Inventory by Brand, Product Detail table, Drill into SKU.

| Screen part | Exact label on screen | file:line |
|---|---|---|
| Header title | `Vault Inventory / Dealernet` (prefix may apply) | style.py:756, streamlit_app.py:143 |
| Header "As Of" field | `Live` or e.g. `Sep 30, 2026`; plus `Data Pulled` | style.py:739-751 |
| MAPPING strip toggle | segmented control `All` / `Mapped` / `No Price` (tip: "Mapped = a Dealernet case price was found for the SKU") | streamlit_app.py:157-161; transforms.py:258-260 |
| MAPPING strip counts | `<n> Mapped · <n> No Price` | style.py:785-786; streamlit_app.py:162 |
| As of selectbox | `Live` or `As of <Mon> <d>, <yyyy>` | streamlit_app.py:163-167 |
| Refresh button | `↻ Refresh` | streamlit_app.py:169 |
| KPI card 1 | `◆ # of Products` (sub: `<n> brand buckets`) | style.py:845-846 |
| KPI card 2 | `◆ # of SKUs` (sub: `<n> box types`) | style.py:847-848 |
| KPI card 3 | `◆ # of Cases` (sub: `<n> cases on hand`) | style.py:849-850 |
| KPI card 4 | `Inventory Valuation` (sub: `Oracle basis`) | style.py:851-852 |
| KPI card 5 | `◆ Current Market Value` (sub: `Dealernet basis · <n> priced SKUs`) | style.py:853-854 |
| KPI card 6 | `◆ Unrealized Gross Margin` (sub: `Pre-royalty · vs. Oracle basis` + markup chip) | style.py:855-857 |
| Search box | placeholder `Product or item number…` | streamlit_app.py:176-178 |
| 5 filters | `All Brand Buckets`, `All Aging Buckets`, `All Street Years`, `All Box Types`, `All Price Sources` | streamlit_app.py:179-184; transforms.py:266-272 |
| Clear button | `✕ Clear` | streamlit_app.py:185-187 |
| Sort | `Sort by` (options = table headers), Direction `↓ Desc` / `↑ Asc`, `Rows per view` | streamlit_app.py:247-254; style.py:1129 |
| Export | `⬇ Export XLSX` (or CSV) | streamlit_app.py:258-261 |
| Table column (Pricing band) | `DN Price / Case` | style.py:1101-1102 |
| Table column (Pricing band) | `Wholesale Value` (= 0.8 x Market Value) | style.py:1103-1104; queries.py (wholesale_value) |
| Table column (Dealernet Match band) | `Price Source` (pill `DN Live`, or `NO PRICE`), `DN Listings`, `DN Latest` | style.py:1118-1122, :993-997 |
| "No Price" state in a row | `Price Source` pill = `NO PRICE`; `DN Price / Case` = `—`; product mini-bar is flat gray | style.py:996, :1016-1018; transforms.py:26 |
| Hidden-rows caption | `<n> SKUs with 0 quantity and $0 cost are hidden.` | streamlit_app.py:281-282; transforms.py:461-470 |
| Drill-down | `Drill into SKU` selectbox (or click a row) | streamlit_app.py:307-314 |

**Correction to the brief:** `Market Value` is **not** an on-screen table column. It is the KPI card `◆ Current Market Value` (style.py:853) and a column in the Excel export only (transforms.py:493). On screen, sort by `Wholesale Value` to get the same order as Market Value (it is Market Value x 0.8). CONFIRMED (style.py:1070-1124).

**DB vs CSE breakout.** Vault has `-CSE` and `-DB` item numbers. The query strips both suffixes into one `item_key` and sums them into one row (queries.py:165, :189). `-CSE` / `-DB` rows are kept even at 0 quantity; plain item numbers only when quantity > 0 (queries.py:179-188). The DealerNet price joins on `item_key = SKU` (queries.py:260-261). So one screen row = case + display-box stock together, priced per **case**.

**Price logic (OLD).** `AVG(o.TRANSACTION_PRICE) AS case_price` over `EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m JOIN EDP_SILVER.ORDERS.DEALERNET_ORDERS o` on CATEGORY, TRIM(SUBCATEGORY), TRIM(BOX_TYPE), YEAR_CLEANED (priority 1 = same year, 2 = year-1, 3 = year-2), `WHERE o.UOM = 'case'`, no date window, no For Sale/Wanted filter (queries.py:88-160). Mapped = case_price NOT NULL (queries.py:255-256). Market Value = qty x case_price, gross (queries.py, `market_value`; transforms.py:368-398).

---

## 2. NEW tables: what the queries show

- Both `DESA_SILVER.SECONDARY_MARKET_ORDERS` tables are readable with this role. CONFIRMED (Q1). The DESA_BRONZE copy was not needed.
- `DEALERNET_OFFER_HISTORY_API`: 22 columns. New vs the BRONZE copy of 2026-11-06: `TRANSACTION_DATE_ET`, `LISTING_ID`, `UOM`, `_LOADED_AT`; the old `SKU`, `UPC`, `FGC` columns are gone; subcategory and box type are still **IDs only**. CONFIRMED (Q1a).
- `DEALERNET_PRODUCTS_API`: one row per `PRODUCT_ID` (13,219 rows = 13,219 ids). It has the **names** `CATEGORY`, `SUBCATEGORY`, `BOX_TYPE`. This is the bridge that was missing on 2026-11-06. CONFIRMED (Q1b, Q2b).
- Freshness: max `_LOADED_AT` 2026-11-30 11:00 UTC; trades 2024-01-01 .. 2026-11-29 (ET); 291,959 rows, all ids distinct; 13,284 rows since 2026-11-01. `PRODUCT_ID` filled on 290,570 rows, `LISTING_ID` 291,877, `UOM` 291,878 (`case`, `box`). `TYPE` still `For Sale` / `Wanted`. CONFIRMED (Q2).
- FGC bridge: `DEALERNET_PRODUCTS_API.FGC` filled on **3 of 13,219** rows; `SKU` on 1,546. So no FGC bridge to Vault yet. The join still goes through `DEALERNET_SKU_MAPPINGS` names. CONFIRMED (Q2b).
- Name match: 608 of 951 `DEALERNET_SKU_MAPPINGS` rows find a product with the same CATEGORY + SUBCATEGORY + BOX_TYPE text in the products table. CONFIRMED (Q4pre).
- Why prices go missing: for sampled lost SKUs, the API products table writes box types with a version suffix (`Hobby Jumbo v1`, `Hobby Jumbo v2`) where the mapping says `Hobby Jumbo`; and soccer uses category `Soccer (split year)` where the mapping says `Soccer`. CONFIRMED for the 10 sampled SKUs (Q8); LIKELY for all 35.
- Odd item: `DEALERNET_PRODUCTS_API.UOM` has only `box`, while the offer table has `case` and `box`. Not checked further.

---

## 3. Results tables

### Q5 - Top 15 SKUs by OLD Market Value (Live)

| # | item_key | name (Oracle) | qty cases | OLD price | NEW price | diff $ | diff % |
|---|---|---|---|---|---|---|---|
| 1 | FGC005971 | MLB - Bowman Draft (2024) | 500 | 4,568.35 | 4,568.35 | 0.00 | 0.0% |
| 2 | FGC006717 | 2025/2026 NBA - Chrome Updates | 98 | 22,562.54 | 22,562.54 | 0.00 | 0.0% |
| 3 | FGC006394 | 2025 NFL - Chrome | 79 | 24,761.09 | 24,761.09 | 0.00 | 0.0% |
| 4 | FGC006461 | 2025 MLB - Bowman Draft | 379 | 5,112.33 | 5,106.06 | -6.27 | -0.1% |
| 5 | FGC006468 | 2025/2026 NBA - Chrome | 115 | 15,466.64 | 15,466.64 | 0.00 | 0.0% |
| 6 | FGC006390 | 2025 NFL - Chrome | 184 | 9,516.68 | 9,516.68 | 0.00 | 0.0% |
| 7 | FGC006721 | 2025/2026 NBA - Chrome Updates | 98 | 17,688.74 | NO NEW PRICE | - | - |
| 8 | FGC006465 | 2025/2026 NBA - Chrome | 175 | 9,318.01 | 9,318.01 | 0.00 | 0.0% |
| 9 | FGC006725 | 2025/2026 NBA - Chrome Updates | 30 | 52,718.50 | 52,718.50 | 0.00 | 0.0% |
| 10 | FGC005972 | MLB - Bowman Draft (2024) | 320 | 4,901.51 | NO NEW PRICE | - | - |
| 11 | FGC006469 | 2025/2026 NBA - Chrome | 35 | 42,691.33 | 42,691.33 | 0.00 | 0.0% |
| 12 | FGC006466 | 2025/2026 NBA - Chrome | 62 | 21,367.00 | NO NEW PRICE | - | - |
| 13 | FGC006716 | 2025/2026 NBA - Definitive | 50 | 25,643.03 | 25,643.03 | 0.00 | 0.0% |
| 14 | FGC006720 | 2025/2026 NBA - Chrome Updates | 97 | 12,817.71 | 12,817.71 | 0.00 | 0.0% |
| 15 | FGC006484 | 2025 MLB - Dynasty | 90 | 13,597.79 | 13,623.87 | +26.08 | +0.2% |

3 of the top 15 lose their price in NEW: $1,733,497 + $1,568,482 + $1,324,754 = $4,626,733 of OLD Market Value. (All three map to box type `Hobby Jumbo` or `Jumbos/HTA`, Q8.)

### Biggest price movers (SKUs priced in both, Q4)

| item_key | name | qty | OLD | NEW | diff $ | diff % | MV change |
|---|---|---|---|---|---|---|---|
| FGC006775 | 2026 Marvel - Chrome (Sapphire) | 30 | 12,122.00 (6 rows) | 10,695.21 (10 rows) | -1,426.79 | -11.8% | -$42,804 |
| FGC006000 | MLB - Chrome Updates Sapphire (2024) | 75 | 8,651.00 | 8,379.19 | -271.81 | -3.1% | -$20,386 |
| FGC006350 | 2025 F1 Racing - Chrome (Sapphire) | 20 | 10,093.46 | 9,949.29 | -144.18 | -1.4% | -$2,883 |
| FGC007156 | 2026 WWE - Chrome (Sapphire) | 40 | 3,480.00 (30 rows) | 3,500.00 (31 rows) | +20.00 | +0.6% | +$800 |

There is no big mover up. The largest rise is +0.57%.

### Q6 - SKUs with no NEW price: 75

- 40 were already `No Price` in OLD (same 40).
- **35 had an OLD price** and lose it in NEW (OLD Market Value $13,061,835):
  FGC006721, FGC005972, FGC006466, FGC006392, FGC007287, FGC006148, FGC006685, FGC005674, FGC005977, FGC007201, FGC007049, FGC006579, FGC006626, FGC007079, FGC007464, FGC007022, FGC006116, FGC005638, FGC005563, FGC006245, FGC005626, FGC007036, FGC005122, FGC007044, FGC005712, FGC006117, FGC006364, FGC005627, FGC005711, FGC007042, FGC006097, FGC006118, FGC007077, FGC005625, FGC006600.
  Many are Hobby Jumbo / Jumbo SKUs (NBA Chrome, Bowman, NFL Chrome) and all UEFA / EPL soccer SKUs.
- 0 SKUs get a NEW price that had no OLD price.

### Q7 - Total Market Value

OLD $77,272,794 vs NEW $64,144,557: -$13,128,237 (-17.0%). Same-SKU basis (169 SKUs): -$66,402 (-0.10%).

---

## 4. Three sample SKUs for the live dealernetx.com check (Marisa's method)

Marisa's method (email 2026-11-24 09:40 ET): on https://www.dealernetx.com browse sport, then year, open the product, read trades on the right side of the product page. The names below are the `DEALERNET_SKU_MAPPINGS` names (Q9), which are DealerNet's own names.

| Role | item_key | Browse: sport (category) > year > product | Box type | Qty | OLD | NEW |
|---|---|---|---|---|---|---|
| Big mover DOWN | FGC006775 | Entertainment > 2026 > Topps Marvel Comic Chrome Sapphire | Hobby (case) | 30 | $12,122.00 | $10,695.21 (-11.8%) |
| Mover UP (largest up = small) | FGC007156 | Combat Sports > 2026 > Topps WWE Chrome Sapphire Edition | Hobby (case) | 40 | $3,480.00 | $3,500.00 (+0.6%) |
| Near 0% (and the largest SKU by value) | FGC005971 | Baseball > 2024 > Bowman Draft | Hobby (case) | 500 | $4,568.35 | $4,568.35 (0.0%) |

Note for FGC005971: the Oracle/DealerNet mapping name is `MLB-BOWMAN DRAFT 2024 Hobby Breaker Case` but the mapping box type is `Hobby`. Ask if "Breaker" (Breaker's Delight) is the right box type. A wrong box type would move a $2.3M line.

What to expect on dealernetx.com: the app price is an **all-time average since 2024 of For Sale asks AND Wanted bids**, case rows only. The site shows recent trades. So a gap between the app and the site is expected and does **not** prove a feed error (scout v2 report, branch `coco/vault-dealernet-api-scout-v2`).

---

## WALKTHROUGH DRAFT

App A = trunk Vault app `ORACLE_DATA_PROD.SANDBOX.VAULT_INVENTORY_DASH` (OLD prices).
App B = David Ji's review app https://app.snowflake.com/streamlit/rea28857/fanatics_collectibles_prod/#/apps/oy4aox3n3onqlrhvra6i (NEW prices). App B is not in this repo. I assume it has the same screen as App A (LIKELY; David can confirm). Before the meeting, open both apps in two browser tabs. In both, make sure `As of` = `Live` and Mapping = `All`.

**Step 1 - Open and set scope (App A).**
- Screen part: MAPPING strip, `As of` selectbox (streamlit_app.py:163-167) and Mapping toggle (streamlit_app.py:157-161).
- Set: `As of` = `Live`. Mapping = `All`. Click `✕ Clear` (streamlit_app.py:185) to reset Search and the 5 filters.
- Point at: header `As Of` = `Live` (style.py:739-741) and the counts `204 Mapped · 40 No Price` (style.py:785-786).
- Number: 204 Mapped / 40 No Price / 244 SKUs (Q3).
- [[SHOT: App A top of page - header "Vault Inventory / Dealernet", As Of Live, MAPPING strip "All" with "204 Mapped · 40 No Price"]]
> "This is today's app on the old DealerNet feed. Live inventory, all SKUs: 244 SKUs, 204 have a DealerNet price, 40 do not."

**Step 2 - Old total value (App A).**
- Screen part: KPI cards (style.py:845-857).
- Point at: card `◆ Current Market Value` (style.py:853-854). Also `◆ # of SKUs` (style.py:847).
- Number: `$77.3M`, sub `Dealernet basis · 204 priced SKUs`; `# of SKUs` = 244 (Q3).
- [[SHOT: App A KPI row - "◆ Current Market Value" $77.3M, 204 priced SKUs]]
> "On the old feed, the market value of the Vault is 77.3 million dollars, from 204 priced SKUs."

**Step 3 - New total value (App B).**
- Screen part: same KPI card `◆ Current Market Value` (style.py:853 in the trunk; App B layout PENDING - David Ji: confirm same card).
- Set: `As of` = `Live`, Mapping = `All`.
- Point at: `◆ Current Market Value` and the MAPPING strip counts.
- Number: App B value = PENDING - David Ji: value shown on review app. My LIKELY value with the trunk rule: `$64.1M`, `169 Mapped · 75 No Price` (Q6, Q7).
- [[SHOT: App B KPI row - "◆ Current Market Value" and MAPPING counts]]
> "On the new API tables the value is [read the card]. With the same rule as today, I get 64.1 million, down 13.1 million, or 17 percent. David, does your build use the same price rule as today, or a new one?"

**Step 4 - Explain the value change (App A vs App B).**
- Screen part: MAPPING strip counts (style.py:785-786) in both apps.
- Point at: Mapped count in A (204) vs B.
- Number: 35 SKUs lose a price = -$13,061,835. On the 169 SKUs priced in both, value moves only -$66,402 (-0.10%); 137 of 169 are within 0.1% (Q6, Q7).
- [[SHOT: App A and App B MAPPING strips side by side - 204 vs 169 Mapped]]
> "Almost all of the drop comes from 35 SKUs that lose their match, not from price changes. Where both feeds price a SKU, the change is one tenth of one percent."

**Step 5 - Top SKUs by value (App A, then App B).**
- Screen part: Product Detail table, `Sort by` (streamlit_app.py:247), Direction (streamlit_app.py:250).
- Set: `Sort by` = `Wholesale Value` (style.py:1103; same order as Market Value), Direction = `↓ Desc`, `Rows per view` = `25`.
- Point at: column `DN Price / Case` (style.py:1101) for the first 15 rows; row FGC005971 is first.
- Number: Q5 table. Row 1 FGC005971 = $4,568.35 in A; LIKELY same in B. Rows FGC006721, FGC005972, FGC006466 have a price in A ($17,688.74 / $4,901.51 / $21,367.00) and LIKELY show `NO PRICE` in B (Q5).
- [[SHOT: App A Product Detail table sorted by Wholesale Value desc, DN Price / Case and Price Source columns visible]]
> "Top 15 by value: 12 prices are the same or within a few dollars. 3 big NBA and Bowman Draft Jumbo SKUs, worth 4.6 million on the old feed, have no price on the new tables."

**Step 6 - Top movers (App A vs App B).**
- Screen part: Search box `Product or item number…` (streamlit_app.py:176-178); table column `DN Price / Case` (style.py:1101); `DN Listings` (style.py:1119).
- Set: Search = `FGC006775`, then `FGC006000`.
- Point at: `DN Price / Case` and `DN Listings` in the single row, in A then in B.
- Number: FGC006775 $12,122.00 (6 listings) -> $10,695.21 (10 listings), -11.8%. FGC006000 $8,651.00 -> $8,379.19, -3.1% (Q4). B values: PENDING - David Ji: confirm.
- [[SHOT: App A row FGC006775 - DN Price / Case $12,122.00, DN Listings 6]]
> "The biggest price move is Marvel Chrome Sapphire 2026, down 11.8 percent. The new table has 10 rows for it, the old one 6. No SKU goes up by more than 0.6 percent."

**Step 7 - Sample 1, big mover down, vs dealernetx.com.**
- Screen part: `Drill into SKU` (streamlit_app.py:307) in App A and App B.
- Set: Search = `FGC006775`; click the row (or pick it in `Drill into SKU`).
- Point at: column `DN Price / Case` in the table row (style.py:1101). The drill-down panel (style.py:1193-1233) has NO price cell; it shows `Mapping Status` (style.py:1221), `Wholesale Value` (style.py:1227, = 0.8 x price x qty) and `DN Listings` (style.py:1231).
- Number: OLD $12,122.00, NEW $10,695.21 (Q4). Then Marisa or Maya browses dealernetx.com: Entertainment > 2026 > Topps Marvel Comic Chrome Sapphire, Hobby case; trades on the right side.
- [[SHOT: App A table row FGC006775 (DN Price / Case) next to the dealernetx.com product page trades list]]
> "Marisa, can you open Entertainment, 2026, Topps Marvel Comic Chrome Sapphire? Which is closer to the recent case trades: 12,122 or 10,695?"

**Step 8 - Sample 2, mover up, vs dealernetx.com.**
- Screen part: same as Step 7.
- Set: Search = `FGC007156`.
- Point at: column `DN Price / Case` in the table row (style.py:1101).
- Number: OLD $3,480.00, NEW $3,500.00, +0.6% (Q4). Browse: Combat Sports > 2026 > Topps WWE Chrome Sapphire Edition, Hobby case.
- [[SHOT: App A row FGC007156 - DN Price / Case $3,480.00]]
> "This is the largest move up, and it is only 20 dollars. Do the trades on the site agree with about 3,500 per case?"

**Step 9 - Sample 3, near 0%, vs dealernetx.com.**
- Screen part: same as Step 7.
- Set: Search = `FGC005971`.
- Point at: `DN Price / Case` (style.py:1101), `Qty (Cases)` (style.py:1084), `Box Type` (style.py:1079).
- Number: $4,568.35 in both, 500 cases, $2,284,176 Market Value - the largest SKU (Q4, Q5). Browse: Baseball > 2024 > Bowman Draft, Hobby case.
- [[SHOT: App A row FGC005971 - DN Price / Case $4,568.35, Qty 500]]
> "No change here, and it is our biggest line. The mapping calls it 'Hobby Breaker Case' but maps it to box type Hobby. Marisa, on the site, is 4,568 a fair case price for this product and box type?"

**Step 10 - No Price SKUs (App A, then App B).**
- Screen part: Mapping toggle `No Price` (streamlit_app.py:157-161; transforms.py:258); `Price Source` column pill `NO PRICE` (style.py:996).
- Set: Mapping = `No Price`. Then `All Price Sources` stays as is.
- Point at: MAPPING counts and the `Price Source` column (`NO PRICE` pill), `DN Price / Case` = `—`.
- Number: App A = 40 rows. App B LIKELY 75 rows = the same 40 + 35 new ones (Q6). App B count PENDING - David Ji: confirm.
- [[SHOT: App B with Mapping = No Price - list of SKUs with NO PRICE pill]]
> "On the new tables 35 more SKUs have no price. The ones I checked fail on name text: the API says 'Hobby Jumbo v1' where our mapping says 'Hobby Jumbo', and 'Soccer (split year)' where we say 'Soccer'. Who owns the fix: the mapping table or the API names?"

**Step 11 - Open items (no screen; speak from this guide).**
- Screen part: none. Optional: App A header `As Of` / `Data Pulled` (style.py:745-751) to show freshness.
- Number: API loaded 2026-11-30 11:00 UTC, trades to 2026-11-29, 13,284 rows since 2026-11-01 (Q2). `LISTING_ID`, `UOM`, `PRODUCT_ID` are filled (Q2). `FGC` filled on 3 of 13,219 products (Q2b).
- [[SHOT: none - talking points, open items list]]
> "Three open items. One: the API now has listing_id, uom and product_id, but no FGC bridge to our SKUs; FGC is filled on 3 of 13,219 products. Two: Sean He is validating the tables. Three: cutover to the API tables is hoped for next week. Can we agree we do not cut over the app until the 35 lost SKUs are mapped again?"

---

## Questions to raise

1. David: what price rule does the review build use? Same as trunk (all-time average, For Sale + Wanted, case rows, year priority 1/2/3), or a new one (For Sale only, a date window, `LISTING_ID`)?
2. David / Mary: should the join use `PRODUCT_ID` (via `DEALERNET_PRODUCTS_API`) and not name text? Who will fill `FGC` in the products table?
3. Who fixes the name drift: `Hobby Jumbo` vs `Hobby Jumbo v1/v2`, `Soccer` vs `Soccer (split year)`? This alone hides $13.1M of value (Q6, Q7).
4. Sean He: what does your validation check, and when is it done? Is "cutover next week" still the plan?
5. Marisa: is the right reference the latest For Sale ask, the latest trade, or an average? Over which window?
6. FGC005971 ($2.3M): is box type `Hobby` correct for "Hobby Breaker Case"?
7. `DEALERNET_PRODUCTS_API.UOM` has only `box`. Is that right, when offers carry `case` and `box`?

## If they ask...

- **"Why is the value 13 million lower?"** 35 SKUs lose their match (-$13.06M). On SKUs priced in both, the change is -$66K (-0.10%) (Q7).
- **"Are the new prices different?"** Almost never. 137 of 169 are within 0.1%; largest down -11.8% (FGC006775); largest up +0.57% (Q7, Q4).
- **"Is the new feed complete?"** Rows run 2024-01-01 to 2026-11-29, no duplicate ids, loaded today (Q2). The 2026-11-06 scout found no missing days on the BRONZE copy.
- **"Are these real sales?"** No. Rows are offers: `For Sale` (asks) and `Wanted` (bids). The app averages both since 2024 (Q2; scout v2 report).
- **"Why 244 SKUs and not 225?"** Vault inventory grew since the 2026-11-09 screen. Today: 283 raw rows, 39 empty rows hidden, 244 shown (Q3).
- **"Is that your number or David's?"** The NEW numbers in this guide copy the trunk rule onto the API tables. David's app may use a different rule. Read his screen for his number.
- **"Where is Market Value in the table?"** It is not a table column. It is the `◆ Current Market Value` card and the Excel export. `Wholesale Value` in the table is 0.8 x Market Value.
- **"What about DB vs CSE?"** `-CSE` and `-DB` stock is one row per item, priced per case (queries.py:165-189).

---

## Appendix A - SQL text and run times

All SELECT / DESCRIBE only, connection `fleet`, 2026-11-30. Run time = `TOTAL_ELAPSED_TIME` from `EDP_SILVER.INFORMATION_SCHEMA.QUERY_HISTORY`.

**Q1a** (0.107 s, query id 01c8c32f-0a1b-6a97-69de-0701b5a220cf)
```sql
DESCRIBE TABLE DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API
```
Result: OFFER_HISTORY_ID, TRANSACTION_DATE, TRANSACTION_DATE_UTC, TRANSACTION_DATE_ET, CATEGORY_ID, SUBCATEGORY_ID, BOX_TYPE_ID, YEAR, YEAR_CLEANED, TYPE, LIST_PRICE, PRICE, QUANTITY, BOX_LIST_PRICE, BOX_PRICE, BOX_QUANTITY, BOXES_PER_CASE, PRODUCT_ID, LISTING_ID, UOM, _SOURCE, _LOADED_AT.

**Q1b** (0.112 s, 01c8c32f-0a1b-6a97-69de-0701b5a220cb)
```sql
DESCRIBE TABLE DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API
```
Result: PRODUCT_ID, SKU, NAME, CATEGORY_ID, CATEGORY, SUBCATEGORY_ID, SUBCATEGORY, BOX_TYPE_ID, BOX_TYPE, YEAR, VARIATION, UOM, IMAGE_URL, RELEASE_DATE, ACTIVE, FGC, UPCS, UPC_DETAILS, _SOURCE, _LOADED_AT.

**Q2** (1.275 s, 01c8c32f-0a1b-684c-69de-0701b5a1d603)
```sql
SELECT MAX(_LOADED_AT) AS max_loaded_at, MAX(TRANSACTION_DATE_ET) AS max_trade_date_et, MIN(TRANSACTION_DATE_ET) AS min_trade_date_et,
 COUNT(*) AS rows_total,
 COUNT_IF(TRANSACTION_DATE_ET >= '2026-11-01') AS rows_since_nov1,
 COUNT(DISTINCT OFFER_HISTORY_ID) AS distinct_ids,
 COUNT_IF(PRODUCT_ID IS NOT NULL) AS product_id_filled,
 COUNT_IF(LISTING_ID IS NOT NULL) AS listing_id_filled,
 COUNT_IF(UOM IS NOT NULL) AS uom_filled,
 LISTAGG(DISTINCT UOM, ',') AS uom_values,
 LISTAGG(DISTINCT TYPE, ',') AS type_values
FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API
```
Result: 2026-11-30 11:00:21 UTC, 2026-11-29, 2024-01-01, 291,959, 13,284, 291,959, 290,570, 291,877, 291,878, `case,box`, `Wanted,For Sale`.

**Q2b** (0.997 s, 01c8c32f-0a1b-68f5-69de-0701b5a20c33)
```sql
SELECT COUNT(*) n, COUNT(DISTINCT PRODUCT_ID) ids, COUNT_IF(FGC IS NOT NULL) fgc_filled, COUNT_IF(SKU IS NOT NULL) sku_filled,
 COUNT_IF(SUBCATEGORY IS NOT NULL) subcat_filled, COUNT_IF(BOX_TYPE IS NOT NULL) bt_filled, LISTAGG(DISTINCT UOM, ',') uoms,
 ANY_VALUE(SKU) sample_sku, MAX(_LOADED_AT) max_loaded
FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API
```
Result: 13,219 / 13,219 / 3 / 1,546 / 13,219 / 13,219 / `box` / NULL / 2026-11-30 11:00:21 UTC.

**Q3** - trunk OLD price, Live, screen counts (3.694 s, 01c8c330-0a1b-68f5-69de-0701b5a2432b). Copies `dn_prices`, `dn_prices_deduped` and `vault` from queries.py:88-189 with the Live filter `END_DATE = '4712-12-31'` (queries.py `_LIVE_FILTER`). Display-only columns (brand mapping, aging, margins) are left out; they do not change price or counts. The last filter copies `tx.drop_empty_skus` (transforms.py:469).
```sql
WITH dn_prices AS (
  SELECT m.SKU, m.ORACLE_SKU_NAME, AVG(o.TRANSACTION_PRICE) case_price, COUNT(*) dn_listing_count, 1 year_priority
  FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m JOIN EDP_SILVER.ORDERS.DEALERNET_ORDERS o
    ON m.CATEGORY=o.CATEGORY AND TRIM(m.SUBCATEGORY)=TRIM(o.SUBCATEGORY) AND TRIM(m.BOX_TYPE)=TRIM(o.BOX_TYPE) AND TRIM(m.YEAR_CLEANED)::NUMBER=o.YEAR_CLEANED
  WHERE o.UOM='case' GROUP BY m.SKU, m.ORACLE_SKU_NAME
  UNION ALL
  SELECT m.SKU, m.ORACLE_SKU_NAME, AVG(o.TRANSACTION_PRICE), COUNT(*), 2
  FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m JOIN EDP_SILVER.ORDERS.DEALERNET_ORDERS o
    ON m.CATEGORY=o.CATEGORY AND TRIM(m.SUBCATEGORY)=TRIM(o.SUBCATEGORY) AND TRIM(m.BOX_TYPE)=TRIM(o.BOX_TYPE) AND TRIM(m.YEAR_CLEANED)::NUMBER-1=o.YEAR_CLEANED
  WHERE o.UOM='case' GROUP BY m.SKU, m.ORACLE_SKU_NAME
  UNION ALL
  SELECT m.SKU, m.ORACLE_SKU_NAME, AVG(o.TRANSACTION_PRICE), COUNT(*), 3
  FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m JOIN EDP_SILVER.ORDERS.DEALERNET_ORDERS o
    ON m.CATEGORY=o.CATEGORY AND TRIM(m.SUBCATEGORY)=TRIM(o.SUBCATEGORY) AND TRIM(m.BOX_TYPE)=TRIM(o.BOX_TYPE) AND TRIM(m.YEAR_CLEANED)::NUMBER-2=o.YEAR_CLEANED
  WHERE o.UOM='case' GROUP BY m.SKU, m.ORACLE_SKU_NAME
), dp AS (SELECT * FROM dn_prices QUALIFY ROW_NUMBER() OVER (PARTITION BY SKU ORDER BY year_priority, dn_listing_count DESC)=1),
vault AS (
  SELECT REPLACE(REPLACE(ITEM_NUMBER,'-CSE',''),'-DB','') item_key, MAX(PRODUCT_NAME) product_name,
         SUM(INVONHANDQUANTITYPEOTRANSACTIONQUANTITY) quantity_cases, SUM(INVENTORY_VALUE) inventory_value
  FROM ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V
  WHERE ITEM_NUMBER IS NOT NULL AND END_DATE='4712-12-31'
    AND (ITEM_NUMBER LIKE '%-CSE' OR ITEM_NUMBER LIKE '%-DB' OR (ITEM_NUMBER NOT LIKE '%-CSE' AND ITEM_NUMBER NOT LIKE '%-DB' AND INVONHANDQUANTITYPEOTRANSACTIONQUANTITY>0))
  GROUP BY 1),
x AS (SELECT v.*, dp.case_price, v.quantity_cases*dp.case_price market_value FROM vault v LEFT JOIN dp ON v.item_key=dp.SKU)
SELECT COUNT(*) raw_rows,
  COUNT_IF(NOT (COALESCE(quantity_cases,0)=0 AND COALESCE(inventory_value,0)=0)) screen_skus,
  COUNT_IF(NOT (COALESCE(quantity_cases,0)=0 AND COALESCE(inventory_value,0)=0) AND case_price IS NOT NULL) screen_mapped,
  COUNT_IF(NOT (COALESCE(quantity_cases,0)=0 AND COALESCE(inventory_value,0)=0) AND case_price IS NULL) screen_no_price,
  SUM(IFF(NOT (COALESCE(quantity_cases,0)=0 AND COALESCE(inventory_value,0)=0), market_value, 0)) screen_market_value,
  SUM(IFF(NOT (COALESCE(quantity_cases,0)=0 AND COALESCE(inventory_value,0)=0), inventory_value, 0)) screen_inventory_value
FROM x
```
Result: raw 283; screen 244; Mapped 204; No Price 40; Market Value $77,272,794.17; Inventory Value $5,407,991.37.

**Q4pre** - name overlap (0.469 s, 01c8c330-0a1b-68f5-69de-0701b5a20da7)
```sql
SELECT COUNT(*) mappings, COUNT_IF(EXISTS (SELECT 1 FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API p
  WHERE p.CATEGORY=m.CATEGORY AND TRIM(p.SUBCATEGORY)=TRIM(m.SUBCATEGORY) AND TRIM(p.BOX_TYPE)=TRIM(m.BOX_TYPE))) name_match
FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m
```
Result: 951 / 608.

**Q4** - NEW vs OLD price per screen SKU (3.155 s, 01c8c331-0a1b-6a68-69de-0701b5a1e457). LIKELY-only for David's build: this copies the trunk rule (same join keys, `UOM='case'`, year priority 1/2/3, tie-break by listing count). `PRICE` replaces `TRANSACTION_PRICE` (scout v2: old TRANSACTION_PRICE = new PRICE). Names come from `DEALERNET_PRODUCTS_API` via `PRODUCT_ID`. Q5 = the first 15 rows of this result (ordered by OLD Market Value desc); Q5 was not run as a separate statement.
```sql
WITH api_orders AS (
  SELECT p.CATEGORY, p.SUBCATEGORY, p.BOX_TYPE, h.YEAR_CLEANED, h.UOM, h.PRICE AS TRANSACTION_PRICE
  FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API h
  JOIN DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API p ON h.PRODUCT_ID = p.PRODUCT_ID
), src AS (
  SELECT 'OLD' s, CATEGORY, SUBCATEGORY, BOX_TYPE, YEAR_CLEANED, UOM, TRANSACTION_PRICE FROM EDP_SILVER.ORDERS.DEALERNET_ORDERS
  UNION ALL SELECT 'NEW', CATEGORY, SUBCATEGORY, BOX_TYPE, YEAR_CLEANED, UOM, TRANSACTION_PRICE FROM api_orders
), dn_prices AS (
  SELECT o.s, m.SKU, AVG(o.TRANSACTION_PRICE) case_price, COUNT(*) n, k.yp year_priority
  FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m
  CROSS JOIN (SELECT 1 yp UNION ALL SELECT 2 UNION ALL SELECT 3) k
  JOIN src o ON m.CATEGORY=o.CATEGORY AND TRIM(m.SUBCATEGORY)=TRIM(o.SUBCATEGORY) AND TRIM(m.BOX_TYPE)=TRIM(o.BOX_TYPE)
    AND TRIM(m.YEAR_CLEANED)::NUMBER-(k.yp-1)=o.YEAR_CLEANED
  WHERE o.UOM='case' GROUP BY o.s, m.SKU, k.yp
), dp AS (SELECT * FROM dn_prices QUALIFY ROW_NUMBER() OVER (PARTITION BY s, SKU ORDER BY year_priority, n DESC)=1),
vault AS (
  SELECT REPLACE(REPLACE(ITEM_NUMBER,'-CSE',''),'-DB','') item_key, MAX(PRODUCT_NAME) product_name, MAX(BRAND) brand, YEAR(MAX(STREET_DATE)) street_year,
         SUM(INVONHANDQUANTITYPEOTRANSACTIONQUANTITY) quantity_cases, SUM(INVENTORY_VALUE) inventory_value
  FROM ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V
  WHERE ITEM_NUMBER IS NOT NULL AND END_DATE='4712-12-31'
    AND (ITEM_NUMBER LIKE '%-CSE' OR ITEM_NUMBER LIKE '%-DB' OR (ITEM_NUMBER NOT LIKE '%-CSE' AND ITEM_NUMBER NOT LIKE '%-DB' AND INVONHANDQUANTITYPEOTRANSACTIONQUANTITY>0))
  GROUP BY 1)
SELECT v.item_key, v.product_name, v.brand, v.street_year, v.quantity_cases,
  ROUND(o.case_price,2) old_price, o.n old_n, o.year_priority old_yp,
  ROUND(nw.case_price,2) new_price, nw.n new_n, nw.year_priority new_yp,
  ROUND(v.quantity_cases*o.case_price,0) old_mv, ROUND(v.quantity_cases*nw.case_price,0) new_mv,
  ROUND(nw.case_price-o.case_price,2) diff_usd, ROUND(100*(nw.case_price/NULLIF(o.case_price,0)-1),1) diff_pct
FROM vault v
LEFT JOIN dp o ON o.s='OLD' AND v.item_key=o.SKU
LEFT JOIN dp nw ON nw.s='NEW' AND v.item_key=nw.SKU
WHERE NOT (COALESCE(v.quantity_cases,0)=0 AND COALESCE(v.inventory_value,0)=0)
ORDER BY COALESCE(old_mv,new_mv,0) DESC
LIMIT 300
```
Result: 244 rows (top 15 in Q5 table above). The OLD side matches Q3 (204 priced).

**Q6 / Q7** - counts and totals (2.788 s, 01c8c331-0a1b-684c-69de-0701b5a1d86f). Same CTEs as Q4 up to `vault` (vault without name/brand/year), then:
```sql
x AS (SELECT v.item_key, v.quantity_cases q, o.case_price op, nw.case_price np FROM vault v
  LEFT JOIN dp o ON o.s='OLD' AND v.item_key=o.SKU LEFT JOIN dp nw ON nw.s='NEW' AND v.item_key=nw.SKU
  WHERE NOT (COALESCE(v.quantity_cases,0)=0 AND COALESCE(v.inventory_value,0)=0))
SELECT COUNT(*) skus, COUNT(op) old_mapped, COUNT(*)-COUNT(op) old_no_price, COUNT(np) new_mapped, COUNT(*)-COUNT(np) new_no_price,
 COUNT_IF(np IS NULL AND op IS NOT NULL) new_null_had_old, COUNT_IF(np IS NOT NULL AND op IS NULL) new_only,
 ROUND(SUM(q*op),0) old_mv, ROUND(SUM(q*np),0) new_mv,
 ROUND(SUM(IFF(np IS NULL AND op IS NOT NULL, q*op, 0)),0) old_mv_lost_in_new,
 ROUND(SUM(IFF(np IS NOT NULL AND op IS NOT NULL, q*op,0)),0) both_old_mv, ROUND(SUM(IFF(np IS NOT NULL AND op IS NOT NULL, q*np,0)),0) both_new_mv,
 COUNT_IF(op IS NOT NULL AND np IS NOT NULL AND ABS(np/op-1)<0.001) both_within_0_1pct,
 COUNT_IF(op IS NOT NULL AND np IS NOT NULL AND np>op*1.001) both_up, COUNT_IF(op IS NOT NULL AND np IS NOT NULL AND np<op*0.999) both_down,
 MAX(np/op-1) max_up_pct, MIN(np/op-1) max_down_pct
FROM x
```
Result: 244 / 204 / 40 / 169 / 75 / 35 / 0 / $77,272,794 / $64,144,557 / $13,061,835 / $64,210,959 / $64,144,557 / 137 / 14 / 18 / +0.00575 / -0.11770.

**Q8** - why NEW price is missing, sample (0.912 s, 01c8c331-0a1b-6a97-69de-0701b5a223ab)
```sql
SELECT m.SKU, m.CATEGORY, m.SUBCATEGORY, m.BOX_TYPE, m.YEAR_CLEANED,
 (SELECT LISTAGG(DISTINCT p.BOX_TYPE, ' | ') FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API p WHERE p.CATEGORY=m.CATEGORY AND TRIM(p.SUBCATEGORY)=TRIM(m.SUBCATEGORY)) api_box_types_same_subcat,
 (SELECT COUNT(*) FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API p WHERE p.CATEGORY=m.CATEGORY) api_products_same_cat,
 (SELECT LISTAGG(DISTINCT p.CATEGORY, ' | ') FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API p WHERE TRIM(p.SUBCATEGORY)=TRIM(m.SUBCATEGORY)) api_cats_same_subcat
FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m
WHERE m.SKU IN ('FGC006721','FGC005972','FGC006466','FGC006392','FGC006148','FGC007049','FGC006775','FGC006000','FGC007156','FGC006350')
LIMIT 50
```
Result (lost SKUs): FGC006721 / FGC006466 / FGC006392 / FGC006148 mapping box type `Hobby Jumbo`, API has only `Hobby Jumbo v1` / `v2`; FGC005972 mapping `Jumbos/HTA` and `Hobby Jumbo`, API has `Hobby Jumbo v1`, `Super Jumbos`; FGC007049 mapping category `Soccer`, API has `Soccer (split year)` (0 products in `Soccer`).

**Q9** - sample SKU names (0.297 s, 01c8c331-0a1b-6a68-69de-0701b5a1e60b)
```sql
SELECT SKU, ORACLE_SKU_NAME, CATEGORY, SUBCATEGORY, BOX_TYPE, YEAR_CLEANED
FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS WHERE SKU IN ('FGC005971','FGC007156','FGC006775') LIMIT 10
```
Result: FGC005971 `MLB-BOWMAN DRAFT 2024 Hobby Breaker Case`, Baseball, Bowman Draft, Hobby, 2024; FGC007156 `2026 WWE - Chrome Sapphire`, Combat Sports, Topps WWE Chrome Sapphire Edition, Hobby, 2026; FGC006775 `2026 Marvel - Chrome Sapphire`, Entertainment, Topps Marvel Comic Chrome Sapphire, Hobby, 2026.

## Appendix B - Sources

- Code: `streamlit_app.py`, `queries.py`, `transforms.py`, `style.py` on `coco/vault-asof-snapshot` (read only).
- Scout report: `docs/fleet/vault-dealernet-api-scout-v2-report.md` on branch `coco/vault-dealernet-api-scout-v2` (read with `git show`, read only).
- Slack group DM C0C65QSB9CG (Mary Nikhitha Gode, Srinivas Yadlapati, 2026-11-25) and Marisa Kaplan email 2026-11-24 09:40 ET: from the task brief; not opened by me.
- Not done: David Ji's app was not opened; dealernetx.com was not opened (by rule).
