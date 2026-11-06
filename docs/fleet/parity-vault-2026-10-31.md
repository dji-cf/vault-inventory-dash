# Vault Inventory: KPI parity reference, as_of 2026-10-31 and Live

STATUS: DRAFT. Report only, no app code changed. Branch `coco/vault-asof-snapshot` @ 38aad59.
Purpose: reference numbers for the Hex/Omni rebuild (BI POC). Each one comes from the SQL the Streamlit app runs.

- **as_of:** 2026-10-31, the newest closed month-end. CONFIRMED by SNAPSHOT_DATES_SQL below.
- **Run time, month-end KPI query:** 2026-11-06 16:40:02.541 UTC = 2026-11-06 11:40:02.541 ET (query_id 01c83bc8-031a-5695-69de-0701a31bca9f)
- **Run time, Live KPI query:** 2026-11-06 16:40:42.654 UTC = 2026-11-06 11:40:42.654 ET (query_id 01c83bc8-031a-5a51-69de-0701a31bea43)
- **Row CSV, month-end:** `docs/fleet/parity-vault-2026-10-31-rows.csv`. 255 raw rows (before drop_empty_skus), query_id 01c83bc9-031a-5692-69de-0701a31c3623

> **V7/V9/V10 move with Dealernet prices; aging buckets use CURRENT_DATE().**
> Dealernet prices (`dn_prices`, queries.py) have no snapshot filter. A month-end snapshot
> therefore pins only the vault quantities and costs (V1–V6, V8). V7, V9 and V10 will drift
> whenever Dealernet orders change. Any Hex/Omni comparison must run close to the times above.

## Code read

- `queries.py:52` INVENTORY_SQL; `queries.py:285` `inventory_sql()` puts the snapshot filter in place of `{snapshot_filter}`:
  Live = `END_DATE = '4712-12-31'`; as_of d = `START_DATE <= 'd' AND END_DATE >= 'd'`.
- `streamlit_app.py:55` `data.load_inventory(as_of)`; `:60` `tx.drop_empty_skus`. `:133` `apply_filters` (default = no filter, mapping "All").
  `:137` `tx.stat_cards(flt)`.
- `data.py` load_inventory: lower-cases column names, `fillna(0)` on quantity_cases and inventory_value, `canonical_brand` on `brand`. No KPI reads `brand`.
- `transforms.py:461` drop_empty_skus: drops rows where qty==0 AND inv==0 (after fillna 0). `transforms.py:368` stat_cards.
- `transforms.py:313` apply_filters: with default selections it is an identity, so KPIs = stat_cards(all kept rows).

## Available snapshot dates (CONFIRMED)

```sql
SELECT DISTINCT LAST_DAY(START_DATE) AS as_of
FROM ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V
WHERE START_DATE IS NOT NULL AND END_DATE <> '4712-12-31'
ORDER BY as_of DESC
```
2026-10-31, 2026-09-30, 2026-08-31, 2026-07-31, 2026-06-30, 2026-05-31, 2026-04-30, 2026-03-31,
2026-02-28, 2026-01-31, 2025-12-31, 2025-11-30, 2025-10-31, 2025-09-30, 2025-08-31, 2025-07-31,
2025-06-30, 2025-05-31 (18 dates).

## KPI results (CONFIRMED: values exactly as Snowflake returned them, not rounded)

| KPI_ID | LABEL (stat_cards key) | 2026-10-31 | Live |
|---|---|---|---|
| V1 | products (distinct product_name) | 119 | 123 |
| V2 | brand_buckets | 10 | 10 |
| V3 | skus (distinct item_number) | 218 | 225 |
| V4 | box_types | 14 | 15 |
| V5 | cases | 11989.0000000000 | 12338.0000000000 |
| V6 | inv_val | 4736264.303290652200 | 4829209.212805690800 |
| V7 | mkt_val (gross SUM(market_value)) | 72542252.0715976 | 73294030.3541543 |
| V8 | priced_skus | 189 | 191 |
| V9 | margin = V7 − V6 | 67805987.7683069 | 68464821.1413486 |
| V10 | markup = priced mkt / priced inv | 16.018716697 | 16.035529727 |
| — | kept rows / raw rows | 218 / 255 | 225 / 262 |

Notes:
- V10 for the month-end is NUMBER division (Snowflake shows scale 9); Live was cast `::FLOAT`. Python gives the month-end at full float precision: 16.018716697491897.
- V7/V9 FLOAT precision: SQL 72542252.0715976 vs Python 72542252.07159753. These are the same double. The two clients just print a different number of digits.

## Python cross-check, month-end (CONFIRMED EQUAL)

Method: `python3 -c` imports only `transforms` (pandas-only, no Snowflake, no streamlit). It reads the CSV, applies the
`data.py` load steps that matter (lower-case columns, to_numeric, fillna(0) on qty/inv, None for nulls),
then runs `tx.drop_empty_skus` and then `tx.stat_cards`. Result: raw 255, kept 218, hidden 37.

| KPI | SQL (2026-10-31) | Python transforms | Equal |
|---|---|---|---|
| V1 products | 119 | 119 | yes |
| V2 brand_buckets | 10 | 10 | yes |
| V3 skus | 218 | 218 | yes |
| V4 box_types | 14 | 14 | yes |
| V5 cases | 11989.0000000000 | 11989.0 | yes |
| V6 inv_val | 4736264.303290652200 | 4736264.303290652 | yes |
| V7 mkt_val | 72542252.0715976 | 72542252.07159753 | yes (display digits only) |
| V8 priced_skus | 189 | 189 | yes |
| V9 margin | 67805987.7683069 | 67805987.76830688 | yes (display digits only) |
| V10 markup | 16.018716697 | 16.018716697491897 | yes (SQL scale 9) |

## Caveats

- LIKELY no effect, stated for honesty: the run SQL is not a byte-for-byte copy of `INVENTORY_SQL`. Running an inline
  Python heredoc to render `inventory_sql()` was denied by the sandbox, so I re-typed the query. I also trimmed
  the inner SELECT and the `vault` CTE to the columns the KPIs read (dropped street_date-derived, ratio and
  wholesale columns, plus the final ORDER BY). The CTEs `brand_mapping`, `dn_prices`, `dn_prices_deduped` and `vault`,
  the WHERE/snapshot filter, the GROUP BY, the joins and the `market_value = quantity_cases * case_price` expression are unchanged.
  None of the dropped columns feeds V1–V10. A follow-up can confirm with the verbatim text from `inventory_sql()`.
- The CSV row query also drops `ORACLE_SKU_NAME`, `MAX(dn_latest_date)` and `price_source` from `dn_prices`. That does not change
  dedup, which orders by year_priority and dn_listing_count. It strips `"` from product_name for CSV safety; no product name contained one.
- Aging buckets are not KPIs here, but they use CURRENT_DATE(), so any aging tile drifts daily, even on a fixed as_of.

## KPI SQL (as run, 2026-10-31; Live is identical except the filter line reads `END_DATE = '4712-12-31'` and V10 is cast `::FLOAT`)

```sql
WITH inv AS (
WITH brand_mapping AS (
    SELECT brand_oracle, brand_new
    FROM (VALUES  /* identical VALUES list to queries.py INVENTORY_SQL brand_mapping */ ... ) AS t(brand_oracle, brand_new)
    QUALIFY ROW_NUMBER() OVER (PARTITION BY UPPER(TRIM(brand_oracle)) ORDER BY brand_oracle) = 1
),
dn_prices AS (
    SELECT m.SKU, m.ORACLE_SKU_NAME, AVG(o.TRANSACTION_PRICE) AS case_price, COUNT(*) AS dn_listing_count,
        MAX(o.TRANSACTION_DATE) AS dn_latest_date, 'DN Live' AS price_source, 1 AS year_priority
    FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m
    JOIN EDP_SILVER.ORDERS.DEALERNET_ORDERS o
        ON m.CATEGORY = o.CATEGORY AND TRIM(m.SUBCATEGORY) = TRIM(o.SUBCATEGORY)
        AND TRIM(m.BOX_TYPE) = TRIM(o.BOX_TYPE) AND TRIM(m.YEAR_CLEANED)::NUMBER = o.YEAR_CLEANED
    WHERE o.UOM = 'case'
    GROUP BY m.SKU, m.ORACLE_SKU_NAME
    UNION ALL
    SELECT m.SKU, m.ORACLE_SKU_NAME, AVG(o.TRANSACTION_PRICE), COUNT(*), MAX(o.TRANSACTION_DATE), 'DN Live', 2
    FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m
    JOIN EDP_SILVER.ORDERS.DEALERNET_ORDERS o
        ON m.CATEGORY = o.CATEGORY AND TRIM(m.SUBCATEGORY) = TRIM(o.SUBCATEGORY)
        AND TRIM(m.BOX_TYPE) = TRIM(o.BOX_TYPE) AND TRIM(m.YEAR_CLEANED)::NUMBER - 1 = o.YEAR_CLEANED
    WHERE o.UOM = 'case'
    GROUP BY m.SKU, m.ORACLE_SKU_NAME
    UNION ALL
    SELECT m.SKU, m.ORACLE_SKU_NAME, AVG(o.TRANSACTION_PRICE), COUNT(*), MAX(o.TRANSACTION_DATE), 'DN Live', 3
    FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m
    JOIN EDP_SILVER.ORDERS.DEALERNET_ORDERS o
        ON m.CATEGORY = o.CATEGORY AND TRIM(m.SUBCATEGORY) = TRIM(o.SUBCATEGORY)
        AND TRIM(m.BOX_TYPE) = TRIM(o.BOX_TYPE) AND TRIM(m.YEAR_CLEANED)::NUMBER - 2 = o.YEAR_CLEANED
    WHERE o.UOM = 'case'
    GROUP BY m.SKU, m.ORACLE_SKU_NAME
),
dn_prices_deduped AS (
    SELECT SKU, ORACLE_SKU_NAME, case_price, dn_listing_count, dn_latest_date, price_source, year_priority
    FROM dn_prices
    QUALIFY ROW_NUMBER() OVER (PARTITION BY SKU ORDER BY year_priority ASC, dn_listing_count DESC) = 1
),
vault AS (
    SELECT
        REPLACE(REPLACE(ITEM_NUMBER, '-CSE', ''), '-DB', '') AS item_key,
        MAX(ITEM_NUMBER) AS item_number, MAX(PRODUCT_NAME) AS product_name, MAX(BRAND) AS brand,
        MAX(STREET_DATE) AS street_date, MAX(BOX_TYPE) AS box_type,
        SUM(INVONHANDQUANTITYPEOTRANSACTIONQUANTITY) AS quantity_cases,
        SUM(INVENTORY_VALUE) AS inventory_value
    FROM ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V
    WHERE ITEM_NUMBER IS NOT NULL
      AND START_DATE <= '2026-10-31' AND END_DATE >= '2026-10-31'      -- Live: END_DATE = '4712-12-31'
      AND ( ITEM_NUMBER LIKE '%-CSE' OR ITEM_NUMBER LIKE '%-DB'
          OR ( ITEM_NUMBER NOT LIKE '%-CSE' AND ITEM_NUMBER NOT LIKE '%-DB'
               AND (INVONHANDQUANTITYPEOTRANSACTIONQUANTITY) > 0 ) )
    GROUP BY REPLACE(REPLACE(ITEM_NUMBER, '-CSE', ''), '-DB', '')
)
SELECT v.item_number, v.product_name, COALESCE(bm.brand_new, 'Other') AS brand_bucket, v.box_type,
    v.quantity_cases, v.inventory_value, dp.case_price AS dealernet_price_per_case,
    v.quantity_cases * dp.case_price AS market_value
FROM vault v
LEFT JOIN dn_prices_deduped dp ON v.item_key = dp.sku
LEFT JOIN brand_mapping bm ON UPPER(TRIM(v.brand)) = UPPER(TRIM(bm.brand_oracle))
),
kept AS (SELECT * FROM inv WHERE NOT (COALESCE(quantity_cases,0)=0 AND COALESCE(inventory_value,0)=0))
SELECT
  COUNT(DISTINCT product_name) AS V1_products,
  COUNT(DISTINCT brand_bucket) AS V2_brand_buckets,
  COUNT(DISTINCT item_number) AS V3_skus,
  COUNT(DISTINCT box_type) AS V4_box_types,
  SUM(COALESCE(quantity_cases,0)) AS V5_cases,
  SUM(COALESCE(inventory_value,0)) AS V6_inv_val,
  SUM(market_value) AS V7_mkt_val,
  COUNT_IF(dealernet_price_per_case IS NOT NULL) AS V8_priced_skus,
  SUM(market_value) - SUM(COALESCE(inventory_value,0)) AS V9_margin,
  SUM(IFF(dealernet_price_per_case IS NOT NULL, market_value, NULL))
    / NULLIF(SUM(IFF(dealernet_price_per_case IS NOT NULL, COALESCE(inventory_value,0), NULL)),0) AS V10_markup,
  COUNT(*) AS kept_rows, (SELECT COUNT(*) FROM inv) AS raw_rows,
  CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP())::STRING AS run_utc,
  CONVERT_TIMEZONE('America/New_York', CURRENT_TIMESTAMP())::STRING AS run_et
FROM kept
```
(The brand_mapping VALUES list was pasted in full at run time and matches `queries.py` INVENTORY_SQL. It is shortened here only to keep the report readable.)
