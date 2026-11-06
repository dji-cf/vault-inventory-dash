# Vault x Dealernet `/offer-history` API — scout report v2

STATUS: DRAFT. REPORT ONLY. NO CODE CHANGE.
For: Maya Iwabuchi (Collect Intel). Asked by: Dan Chen (Slack C0C5ECTA76J, 2026-10-29).
Context: Mary Nikhitha Gode (DE), Marisa Kaplan, James Dillon.
Run: 2026-11-06, connection `fleet`, base `coco/vault-asof-snapshot` @ 38aad59.
Replaces the failed 10/29 `vault-dealernet-api-scout` run.

Labels: **CONFIRMED** = shown by a query in this report. **LIKELY** = strong evidence but not proven.
**I DON'T KNOW** = not checkable from here.

---

## (i) 3-line answer for Maya to send Dan

> The new Dealernet API table is complete (no missing days, no duplicate IDs since 2024-01-01) and has the same listings as the old feed plus ~4% more. But it carries subcategory and box type only as numeric IDs, so the Vault app can't use it until DE adds an ID-to-name lookup. We derived one from the old feed and with it the API gives the same prices (all within 12%, most within 4%).
> Both feeds are **offers** (For Sale asks + Wanted bids), not completed sales. The "prices look off" problem is not the source: the app averages every ask *and* bid since 2024 with no date window. On 10 SKUs we checked, the latest For Sale case price is within 10% of Marisa's static price on 5 and within 12% on 7.
> Recommendation: keep the old feed for now, ask Mary for a subcategory/box-type name table, and separately fix the price logic (For Sale only + recent window), which is where most of Marisa's variance comes from (a few SKUs also look mis-mapped).

---

## App today (base branch, `queries.py`)

| What | file:line |
|---|---|
| `dn_prices` CTE, 3 UNION ALL year-priority blocks | `queries.py:87-145` |
| `AVG(o.TRANSACTION_PRICE) AS case_price`, `COUNT(*) AS dn_listing_count`, `MAX(o.TRANSACTION_DATE) AS dn_latest_date` | `queries.py:92-94` (repeated at :112-114, :132-134) |
| Join `EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m` to `EDP_SILVER.ORDERS.DEALERNET_ORDERS o` on CATEGORY, TRIM(SUBCATEGORY), TRIM(BOX_TYPE), TRIM(YEAR_CLEANED)::NUMBER (= / -1 / -2) | `queries.py:97-102`, `:117-122`, `:137-142` |
| `WHERE o.UOM = 'case'` (only filter: **no TRANSACTION_TYPE filter, no date window**) | `queries.py:103`, `:123`, `:143` |
| `dn_prices_deduped`: lowest year_priority, then highest listing count | `queries.py:147-161` |
| `'Mapped'` / `'No Price'` | `queries.py:254-257` |
| `LEFT JOIN dn_prices_deduped dp ON v.item_key = dp.sku` | `queries.py:260-261` |

CONFIRMED (read from `git` worktree at 38aad59).

---

## (a) Access + columns

`CURRENT_USER()` = `SVC_ORACLE_CORTEX_CODE`, `CURRENT_ROLE()` = `SVC_ORACLE_CORTEX_CODE_ROLE`.
All three tables were readable. **CONFIRMED.**

**DESA_BRONZE.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API** (279,004 rows, created 2026-10-05, owner SC_W_SECONDARY_MARKET_ORDERS)
`OFFER_HISTORY_ID` VARCHAR, `TRANSACTION_DATE` TIMESTAMP_TZ, `TRANSACTION_DATE_UTC` DATE, `CATEGORY_ID` VARCHAR, `CATEGORY` VARCHAR,
`SUBCATEGORY_ID` VARCHAR, `BOX_TYPE_ID` VARCHAR, `YEAR` VARCHAR (e.g. `24/5`), `YEAR_CLEANED` NUMBER, `TYPE` VARCHAR,
`LIST_PRICE` FLOAT, `PRICE` FLOAT, `QUANTITY` NUMBER, `BOX_LIST_PRICE` FLOAT, `BOX_PRICE` FLOAT, `BOX_QUANTITY` NUMBER,
`BOXES_PER_CASE` NUMBER, `_SOURCE`, `_UPDATED_AT`, `PRODUCT_ID`, `SKU`, `UPC`, `FGC` (all VARCHAR).

- No `UOM` column, as the vendor guide says. **CONFIRMED.**
- `PRODUCT_ID`, `SKU`, `UPC`, `FGC` are not in the vendor guide and are **100% NULL** (0 of 279,004 non-null), so they don't bridge to Vault SKUs. **CONFIRMED.**
- `TYPE` values are `For Sale` / `Wanted`, not `buy` / `sell` as the vendor guide says. **CONFIRMED.**

**EDP_SILVER.ORDERS.DEALERNET_ORDERS** (267,789 rows; same count as `DESA_SILVER.PRICING.DEALERNET_ORDERS`)
`_SOURCE` (`Aurora MySQL`), `_UPDATED_AT`, `CATEGORY`, `SUBCATEGORY`, `BOX_TYPE`, `YEAR`, `YEAR_CLEANED` NUMBER, `TRANSACTION_TYPE`,
`BOX_PRICE` FLOAT, `UOM`, `TRANSACTION_PRICE` FLOAT, `QUANTITY` FLOAT, `BOX_QUANTITY` FLOAT, `TOTAL_AMOUNT` FLOAT, `TRANSACTION_DATE` TIMESTAMP_LTZ.

**EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS**
`_SOURCE`, `_UPDATED_AT`, `CATEGORY`, `SUBCATEGORY`, `BOX_TYPE`, `YEAR`, `YEAR_CLEANED` NUMBER, `SKU`, `ORACLE_SKU_NAME`,
`NOT_MATCHED_REASON`, `DATE_ADDED`, `DATE_UPDATED`. All names, no IDs. **CONFIRMED.**

---

## (b) Coverage, gaps, duplicates

### Rows per month (new `TRANSACTION_DATE_UTC` vs old `TRANSACTION_DATE`)

| month | new n | new distinct IDs | old n |
|---|---|---|---|
| 2024-01 | 5,340 | 5,340 | 5,267 |
| 2024-02 | 5,717 | 5,717 | 5,315 |
| 2024-03 | 5,980 | 5,980 | 5,704 |
| 2024-04 | 5,840 | 5,840 | 5,378 |
| 2024-05 | 5,411 | 5,411 | 5,395 |
| 2024-06 | 5,295 | 5,295 | 5,109 |
| 2024-07 | 5,593 | 5,593 | 5,246 |
| 2024-08 | 5,731 | 5,731 | 5,194 |
| 2024-09 | 6,483 | 6,483 | 6,192 |
| 2024-10 | 5,979 | 5,979 | 5,599 |
| 2024-11 | 5,879 | 5,879 | 5,685 |
| 2024-12 | 6,785 | 6,785 | 6,483 |
| 2025-01 | 6,893 | 6,893 | 6,561 |
| 2025-02 | 6,148 | 6,148 | 6,075 |
| 2025-03 | 7,339 | 7,339 | 7,159 |
| 2025-04 | 6,940 | 6,940 | 6,951 |
| 2025-05 | 6,670 | 6,670 | 6,381 |
| 2025-06 | 6,891 | 6,891 | 7,022 |
| 2025-07 | 7,554 | 7,554 | 7,029 |
| 2025-08 | 7,719 | 7,719 | 7,787 |
| 2025-09 | 8,195 | 8,195 | 7,884 |
| 2025-10 | 8,590 | 8,590 | 8,082 |
| 2025-11 | 8,164 | 8,164 | 8,231 |
| 2025-12 | 9,911 | 9,911 | 9,352 |
| 2026-01 | 10,555 | 10,555 | 9,859 |
| 2026-02 | 9,694 | 9,694 | 9,259 |
| 2026-03 | 11,263 | 11,263 | 10,744 |
| 2026-04 | 10,893 | 10,893 | 10,597 |
| 2026-05 | 10,749 | 10,749 | 10,455 |
| 2026-06 | 11,167 | 11,167 | 11,019 |
| 2026-07 | 11,179 | 11,179 | 10,727 |
| 2026-08 | 14,059 | 14,059 | 14,086 |
| 2026-09 | 12,663 | 12,663 | 12,299 |
| 2026-10 | 13,073 | 13,073 | 13,091 |
| 2026-11 (partial) | 2,662 | 2,662 | 500 |

Totals: new 279,004 vs old 267,789 (+4.2%). The old feed's max `TRANSACTION_DATE` is 2026-11-01 16:00 PT, so it currently
lags the API by ~5 days. The API is current to 2026-11-06. **CONFIRMED.**
(Month buckets differ slightly in time zone: UTC date for new, LTZ for old. **LIKELY** that this explains a few of the small months where old > new.)

### Gap days
Calendar 2024-01-01 .. yesterday vs distinct `TRANSACTION_DATE_UTC`: **0 missing days.** **CONFIRMED.**

The three Airflow PROD failure days by name:

| day | rows | max `_UPDATED_AT` |
|---|---|---|
| 2026-10-20 | 628 | 2026-10-21 14:42 PT (backfilled by a later run) |
| 2026-10-26 | 538 | 2026-10-27 08:02 PT |
| 2026-10-28 | 449 | 2026-10-29 08:01 PT |

All three days are present. 10/25 (40 rows) and 10/27 (71 rows) are thin. **I DON'T KNOW** whether that is a quiet weekend or day,
or a partial load. Ask Mary (Q4).

### Duplicates
`OFFER_HISTORY_ID` with count > 1: **0 rows.** Mary's "no gaps, no duplicates" holds. **CONFIRMED.**

---

## (c) Offers vs sales; per case vs per box

### New table, by `TYPE`
| TYPE | rows | AVG(PRICE) | AVG(LIST_PRICE) | AVG(BOX_PRICE) | PRICE<>LIST_PRICE | BOXES_PER_CASE>1 | =1 |
|---|---|---|---|---|---|---|---|
| Wanted | 170,366 | 1,655.65 | 1,653.05 | 393.68 | 6,678 | 66,649 | 103,717 |
| For Sale | 108,638 | 1,259.28 | 1,273.67 | 360.80 | 11,232 | 34,442 | 74,196 |

### Old table, by `TRANSACTION_TYPE`, `UOM`
| TRANSACTION_TYPE | UOM | rows | min date | max date | AVG(TRANSACTION_PRICE) | AVG(BOX_PRICE) |
|---|---|---|---|---|---|---|
| Wanted | box | 99,019 | 2023-12-31 16:00 PT | 2026-11-01 16:00 PT | 259.85 | 259.85 |
| For Sale | box | 69,325 | 2023-12-31 | 2026-11-01 | 309.81 | 309.81 |
| Wanted | case | 66,129 | 2023-12-31 | 2026-11-01 | 3,765.05 | 580.62 |
| For Sale | case | 33,316 | 2023-12-31 | 2026-11-01 | 3,209.79 | 443.46 |

**Answer: the rows are offers, not completed sales. `For Sale` = asks / listings; `Wanted` = bids.** **LIKELY → near-CONFIRMED.**
Proof:
1. The only type values in both feeds are `For Sale` and `Wanted`, which are listing words. There is no `Sold` / `Completed` / `buy` / `sell` value. **CONFIRMED.**
2. The endpoint is `/offer-history` and the row key is `offer_history_id`. **CONFIRMED** (column name).
3. 61% of API rows are `Wanted` (bids). A bid with no counterparty is not a trade. **CONFIRMED** (counts).
4. `PRICE` differs from `LIST_PRICE` on only 17,910 of 279,004 rows (6.4%). That reads like a revised or negotiated offer, not a trade print. **LIKELY.**
   Whether `PRICE` is ever a *realized* trade price, as the vendor guide's "agreed/realized unit price" says: **I DON'T KNOW**, ask Mary (Q1).

So the app's `case_price` today is an all-time average of **asks and bids mixed** (`queries.py:92`, no type filter at `:103`).
That matches Marisa's "leverage the direct Dealernet listing" (= For Sale asks), and the app is not doing that.

**Per case or per box:**
- Old: `TRANSACTION_PRICE` is the price **per unit of `UOM`**. When `UOM='case'` it's the case price and `BOX_PRICE` = case/boxes
  (sample: Bowman Chrome 2023 case 2,340, box 195 = 2,340/12). **CONFIRMED.**
- New: `PRICE` is the price per listed unit. When `BOXES_PER_CASE > 1` it's a case price; `BOX_PRICE ≈ PRICE / BOXES_PER_CASE`
  (only 7 rows break this by > $1). When `BOXES_PER_CASE = 1` it's a box listing. **CONFIRMED.**
- On matched rows, old `UOM='case'` ↔ new `BOXES_PER_CASE>1` on 95,701 of 96,168 (99.5%), and old `UOM='box'` ↔ `BOXES_PER_CASE=1`
  on 144,455 of 144,567 (99.9%). The replacement for `WHERE o.UOM='case'` is `WHERE BOXES_PER_CASE > 1`. **CONFIRMED.**
  The ~467 `case` + `bpc=1` rows average $12,573, which looks like case listings missing a pack-out. **LIKELY**, and a candidate for
  James's "bad unit conversion" (Q3).
- Old `TRANSACTION_PRICE` = new `PRICE` (not `LIST_PRICE`): where the two differ, the old value equals `PRICE` 13,638 times
  and `LIST_PRICE` 828 times. **CONFIRMED.**

---

## (d) Old vs new compare + column map

### Same product, Oct 2026 (aggregated per type / unit; LIMIT 40)
These are 3 Mapped Vault SKUs. "api cat+year" = API rows with only `CATEGORY` + `YEAR_CLEANED` equal, since no name exists in the API.

| SKU | source | type | unit | rows | avg price |
|---|---|---|---|---|---|
| FGC005673 (2024 Topps Chrome Hobby, Baseball 2024) | old | For Sale | box | 2 | 528 |
| | old | For Sale | case | 1 | 6,700 |
| | api cat+year | For Sale | case | 5 | 7,312 |
| | api cat+year | Wanted | case | 4 | 3,869 |
| | api cat+year | For Sale / Wanted | box | 22 / 33 | 577 / 394 |
| FGC006644 (2026 MLB Cosmic Chrome Hobby, Baseball 2026) | old | (none in Oct for exact product) | | 0 | |
| | api cat+year | For Sale / Wanted | case | 306 / 607 | 2,873 / 3,399 |
| | api cat+year | For Sale / Wanted | box | 830 / 1,141 | 275 / 312 |
| FGC006716 (25/26 NBA Definitive Hobby, Basketball 2025) | old | For Sale / Wanted | case | 3 / 7 | 26,000 / 25,259 |
| | old | For Sale / Wanted | box | 3 / 8 | 10,833 / 10,223 |
| | api cat+year | For Sale / Wanted | case | 202 / 262 | 7,058 / 5,546 |

Category + year alone pulls in every product of that sport-year (hundreds of rows at unrelated prices).
**The API can't be joined to Vault without a subcategory/box-type name bridge.** **CONFIRMED.**

### Column map (old → new)
| old `EDP_SILVER.ORDERS.DEALERNET_ORDERS` | new `...DEALERNET_OFFER_HISTORY_API` | note |
|---|---|---|
| CATEGORY | CATEGORY (+ CATEGORY_ID) | same names, e.g. `Soccer (split year)` |
| SUBCATEGORY | SUBCATEGORY_ID | **ID only**, needs lookup |
| BOX_TYPE | BOX_TYPE_ID | **ID only**, needs lookup (e.g. 2=Hobby, 3=Blaster, 6=Mega, 4=Hobby Jumbo, 1=Retail; derived, see e) |
| YEAR / YEAR_CLEANED | YEAR / YEAR_CLEANED | same |
| TRANSACTION_PRICE | PRICE | per listed unit; LIST_PRICE = original ask |
| BOX_PRICE | BOX_PRICE (+ BOX_LIST_PRICE) | |
| TRANSACTION_DATE (LTZ) | TRANSACTION_DATE (TZ) / TRANSACTION_DATE_UTC | |
| UOM ('case'/'box') | *(none)*: BOXES_PER_CASE > 1 → case | 99.5% agreement |
| TRANSACTION_TYPE | TYPE | same values `For Sale` / `Wanted` |
| QUANTITY / BOX_QUANTITY / TOTAL_AMOUNT | QUANTITY / BOX_QUANTITY / *(none)* | TOTAL_AMOUNT = PRICE*QUANTITY |
| *(none)* | OFFER_HISTORY_ID | unique key, which old lacks |

---

## (e) Bridge result + Mapped SKU count

**Official bridge: none exists.** **CONFIRMED.**
- `INFORMATION_SCHEMA.COLUMNS` with `%SUBCATEGORY%` / `%BOX_TYPE%`:
  - DESA_BRONZE: only `DEALERNET_OFFER_HISTORY_API` and `DEV_DEALERNET_OFFER_HISTORY_API` have `SUBCATEGORY_ID` / `BOX_TYPE_ID`. The 9 per-sport bronze tables (`DEALERNET_BASEBALL`, `_FOOTBALL`, ...) only have `SUBCATEGORYNAME` / `BOXTYPENAME`. No IDs (DESCRIBE of `DEALERNET_BASEBALL` confirms).
  - EDP_SILVER: only `DEALERNET_SKU_MAPPINGS` and `DEALERNET_ORDERS` have SUBCATEGORY and BOX_TYPE, as names.
  - DESA_SILVER: `PRICING.DEALERNET_ORDERS`, `PRICING.DEALERNET_MAPPING` (names), `TOPPS.DIM_PRODUCT_VARIANT.P_SUBCATEGORY` (unrelated).
- **Does `EDP_SILVER.ORDERS.DEALERNET_ORDERS` have ID columns? No.** DESCRIBE shows 15 columns, none of which is an ID (see a).
- `SHOW TABLES LIKE '%DEALERNET%' IN ACCOUNT`: 13 tables (9 sport bronze, API + DEV_API, DESA_SILVER.PRICING ORDERS + MAPPING). No lookup or dim table.

**Derived bridge (test only, not for production):** API rows were matched to old rows on
(UTC date, CATEGORY, YEAR_CLEANED, TYPE, QUANTITY, ROUND(PRICE,2)). 240,735 matched pairs.
Of 674 subcategory IDs seen, **671 map to a single name ≥ 90% of the time**. Box-type IDs are similar (e.g. 2→Hobby 99.7%,
3→Blaster 99.4%), with one weak one (264→Hobby II 63%). The API has 1,072 subcategory IDs in total, so **~400 IDs have no name**
this way (mostly products that never matched an old row). **CONFIRMED** (numbers). Fit for production: **no**, it's a heuristic.

### Impact test (live Vault, `END_DATE='4712-12-31'`, 262 SKUs today)
| variant | Mapped SKUs | gross market value (qty × case_price) |
|---|---|---|
| A. App today, `dn_prices_deduped` as-is (p1–p3) | **201** | $73,294,030 |
| B. Old + `TRANSACTION_TYPE='For Sale'` (p1–p3) | 197 | $75,498,544 |
| C. Old, priority-1 only | 194 | $72,471,361 |
| D. **API, priority-1 only**, derived lookup, `BOXES_PER_CASE>1` | **178** | $69,399,850 |

API p1 maps 16 fewer SKUs than old p1 (178 vs 194). **LIKELY** cause: subcategory IDs with no derived name.
(Docstring `queries.py:3-7` says 184 Mapped / 238 SKUs. Vault has grown since 2026-09-15, so A is today's baseline.)

**10 SKUs where price changes most (old p1 vs API p1):**
| SKU | name | old case avg | old n | API case avg | API n | change |
|---|---|---|---|---|---|---|
| FGC007208 | 2026 NFL - Bowman Sapphire | 16,434 | 6 | 14,444 | 12 | -12.1% |
| FGC006644 | 2026 MLB - Cosmic Chrome Hobby | 8,209 | 4 | 7,469 | 41 | -9.0% |
| FGC005673 | MLB-CHROME 2024 Hobby | 2,840 | 123 | 2,740 | 134 | -3.5% |
| FGC006786 | 2026 Disney - Chrome Sapphire | 16,605 | 23 | 16,067 | 21 | -3.2% |
| FGC006000 | MLB-CHROME UPDATES SAPPHIRE 2024 OE | 8,651 | 17 | 8,379 | 16 | -3.1% |
| FGC005807 | FOR-CHROME 2024 Hobby Breaker | 2,185 | 70 | 2,247 | 63 | +2.8% |
| FGC007209 | 2026 Veefriends - Chrome Sapphire | 5,692 | 10 | 5,825 | 9 | +2.3% |
| FGC006716 | 2025/2026 NBA - Definitive Hobby | 26,249 | 28 | 25,643 | 33 | -2.3% |
| FGC006797 | 2026 Star Wars - Chrome Sapphire | 7,000 | 1 | 7,133 | 3 | +1.9% |
| FGC006682 | 2025/2026 NBA - Bowman - Delight | 7,946 | 109 | 8,073 | 111 | +1.6% |

Where both feeds price a SKU, the prices barely differ. **Switching source won't fix the "prices look off" complaint.** **CONFIRMED.**

### Marisa reconciliation (xlsx present, sheet "Vault Reconciliation", read-only)
The file exists at `/Users/miji/Claude-fanatics/coco-fleet/sources/Nov 2026 Vault Dashboard Reconciliation v3.xlsx`.
(The `python3` openpyxl read was denied by the sandbox; the sheet was read with the read-only file reader instead.) Marisa's case = her static box × boxes/case.
API prices use the derived bridge, case listings only.

| SKU | Marisa case | API all-time avg (app logic) | API For Sale avg | API For Sale 90d | API latest For Sale |
|---|---|---|---|---|---|
| FGC005424 2023 Bowman Draft Sapphire | 12,250 | 6,854 | 7,770 | – | **12,500** |
| FGC005550 23/24 Topps Chrome BKB Hobby | 11,025 | 1,496 | 1,679 | – | 2,220 |
| FGC005551 23/24 Topps Chrome BKB Breaker | 6,240 | 1,467 | 1,662 | – | 2,250 |
| FGC005562 2024 Bowman BSB Hobby | 3,612 | 2,609 | 2,718 | **3,600** | **3,600** |
| FGC005563 2024 Bowman HTA Jumbo | 5,000 | 3,887 | 4,261 | **5,000** | **5,000** |
| FGC005564 2024 Bowman HTA Choice | 3,174 | 2,779 | 2,772 | – | 2,900 |
| FGC005673 2024 Topps Chrome BSB Hobby | 6,031 | 2,740 | 3,126 | **6,600** | **6,700** |
| FGC005674 2024 Topps Chrome BSB Jumbo | 5,530 | 3,482 | 3,603 | – | **5,499** |
| FGC005675 2024 Topps Chrome BSB Delight | 4,350 | 3,091 | 3,067 | – | 3,850 |
| FGC005719 2024 Pristine BSB | 6,573 | 3,898 | 4,104 | – | 4,200 |

- The **latest For Sale** case listing is within 10% of Marisa's price on 5 of 10 SKUs (5424, 5562, 5563, 5564, 5674) and within 12%
  on 7 of 10 (adds 5673 +11%, 5675 -11.5%). The app-logic all-time ask+bid average is 12–86% low on all 10 (5564 -12% to 5550 -86%).
  *(Self-check fix: the first draft said "6 of 10 within ~10%" and "25–85% low". Both were wrong; corrected from the same table.)*
- A second possible unit problem is already logged on the cost side: `README.md:72-79` says Oracle unit cost looks per-box against a
  per-case Dealernet price for Sapphire/Delight (worst 82×). That could also be James's "bad unit conversion". **LIKELY** (README text, not re-queried).
- **The main driver of Marisa's "OFF" column is the price logic (no date window + bids mixed in), not the data source.**
  **LIKELY** (downgraded in self-check): true for 7 of 10; 3 SKUs (5550, 5551, 5719) stay 36–80% off even on the latest For Sale price.
- FGC005550 / FGC005551 (23/24 Topps Chrome Basketball) are 4–5× apart on every measure. That fits James's "incorrect reference data":
  the SKU mapping probably points at a cheaper subcategory or box type. **LIKELY.**

---

## (f) TRANSACTION_TYPE = 'For Sale' filter impact (old table, app logic otherwise unchanged)
David's version filters `o.TRANSACTION_TYPE = 'For Sale'` at
`/Users/miji/Claude-fanatics/david_tutorial /vault_inv_dash/queries.py:67` (line 67, not 66) and takes the *latest* price, not the average.

| | Mapped | gross market value |
|---|---|---|
| without filter (app today) | 201 | $73,294,030 |
| with `For Sale` only | 197 | $75,498,544 (+$2.20M, +3.0%) |

You lose 4 SKUs that only have bids. Value rises because bids sit below asks on most products. On its own, the filter barely
moves the gap to Marisa. The date window (latest / 90-day) is the big lever (see e). **CONFIRMED.**

---

## (g) What the app would need to change (NOT done)
1. `queries.py:97-98, 117-118, 137-138`: swap `EDP_SILVER.ORDERS.DEALERNET_ORDERS` for the API table **joined to a DE-owned ID→name lookup** (does not exist yet).
2. `queries.py:99-102` (and :119-122, :139-142): join on SUBCATEGORY/BOX_TYPE names from that lookup, or move the mapping table to IDs.
3. `queries.py:103, 123, 143`: replace `o.UOM = 'case'` with `BOXES_PER_CASE > 1` (no UOM in API).
4. `queries.py:92, 112, 132`: `TRANSACTION_PRICE` → `PRICE`. Decide AVG-all-time vs latest/recent `For Sale` (biggest effect on value).
5. `queries.py:103` etc.: add `TYPE = 'For Sale'` (Marisa: "direct Dealernet listing") and a date window, e.g. last 90 days.
6. `queries.py:94, 114, 134`: `TRANSACTION_DATE` → `TRANSACTION_DATE_UTC` (or TZ cast) for `dn_latest_date`.
7. `queries.py:147-161`: dedupe tiebreak on `dn_listing_count` changes meaning if windowed. Maybe prefer most recent.
8. `queries.py:1-18`: docstring headline numbers (184/54, $65.49M) are Sigma-validated. They must be re-validated or re-scoped after any change.
9. `transforms.py:500-501`, `style.py:1119-1122`: "DN Listings" / "DN Latest" labels. Rename if counts become offers or windowed.
10. `output/bundle/streamlit/vault_inventory_dash/queries.py:90-91` (bundle copy): rebuild after the change.

---

## (h) 5 questions for Mary
1. Is `PRICE` ever a completed trade, or always the current/last offer price? Is there any API field that marks a deal as done?
2. Can DE publish subcategory and box-type lookups (ID → name, from Dealernet's catalog endpoint if there is one) into silver?
   We found ~1,072 subcategory IDs and 46 box-type IDs, and could only name ~670 / ~40 from the old feed.
3. What do `BOXES_PER_CASE = 1` rows mean when the old feed says `UOM='case'` (~467 rows, avg $12.6k)? Are they unit-conversion errors?
4. 2026-10-25 (40 rows) and 2026-10-27 (71 rows) are thin next to ~500/day. Real volume or a partial pull? Does the daily load re-pull prior days?
5. `PRODUCT_ID`, `SKU`, `UPC`, `FGC` are in the table but 100% NULL. Are they planned (a direct FGC bridge would remove the name join)? And will the old Aurora feed (`EDP_SILVER.ORDERS.DEALERNET_ORDERS`, latest 2026-11-01) be retired?

---

## Findings summary
| # | Finding | Label |
|---|---|---|
| 1 | All 3 tables readable by SVC_ORACLE_CORTEX_CODE_ROLE | CONFIRMED |
| 2 | API: no gap days since 2024-01-01; 10/20, 10/26, 10/28 present; 0 duplicate IDs | CONFIRMED |
| 3 | API has ~4% more rows than old and is ~5 days fresher | CONFIRMED |
| 4 | Both feeds are offers (For Sale asks / Wanted bids), not done deals | LIKELY (strong) |
| 5 | `PRICE` is per listed unit; case ⇔ `BOXES_PER_CASE>1`; old TRANSACTION_PRICE = API PRICE | CONFIRMED |
| 6 | No official ID→name bridge anywhere; old table has no IDs | CONFIRMED |
| 7 | Derived bridge: API prices ≈ old prices (max ±12%); 178 vs 194 Mapped at p1 | CONFIRMED (heuristic) |
| 8 | Marisa variance mainly comes from all-time ask+bid average, not the source | LIKELY (7 of 10 SKUs) |
| 9 | 23/24 Topps Chrome BKB SKUs look mis-mapped | LIKELY |
| 10 | Whether `PRICE` is ever realized | I DON'T KNOW |

All SQL was SELECT / SHOW / DESCRIBE / WITH. No Snowflake objects changed, no app code changed, Dealernet API not called.
