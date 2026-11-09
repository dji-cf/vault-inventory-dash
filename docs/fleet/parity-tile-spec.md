# PARITY tile spec: Hex / Omni rebuilds (Vault, Relic, Autos)

STATUS: DRAFT. REPORT ONLY. No app code changed. Written by CoCo for Maya Iwabuchi (Collect Intel), 2026-11-09.
Plan: `coco-fleet/drafts/2026-11-06_hex_omni_poc_tests.md` §2.1-2.3, §3.1, §3.4 (Maya approved 2026-11-06, option A = Claude reads the tile in Chrome).
Builder: David Ji. POC owner: Shane Fitzgerald. Question being answered: Dan Chen, "can we replicate exactly our current dashboards with either tool?" (Slack C0BA6BLHY3A, 2026-10-23 11:30).

PENDING = "PENDING" (one marker for this file; `grep PENDING` finds every open spot).

## The tile (same for all 3 apps, plan §3.1)

- One **table** tile named **`PARITY`**, on its own tab (Hex) / page (Omni).
- Exactly 3 columns: `KPI_ID` | `LABEL` | `VALUE`. `VALUE` = plain number as text or float, **full precision, no rounding, no `$`, no `M`, no thousands separators**.
- Plus one row `KPI_ID = 'AS_OF'` (the as_of / period the tile used) and one row `KPI_ID = 'BUILT_AT'` (`CURRENT_TIMESTAMP()` in UTC).
- The tile uses the **same filter inputs** as the page (Omni: dashboard filters in the URL; Hex: input parameters). The SQL below has the test values as literals; in the rebuild, wire those literals to the page inputs and keep the test values as the defaults.
- Easiest build: paste the "Combined PARITY SQL" of the app into one Omni SQL query / Hex SQL cell and show the result as a table.
- Row order is not important; Claude matches on `KPI_ID`.

Labels used below: CONFIRMED = proven by the reference report and by my re-run; LIKELY = strong evidence, not fully proven; I DON'T KNOW = not proven.

---

## Vault

### a. Identity

| Item | Value | Label |
|---|---|---|
| App name | Vault Inventory Dashboard | CONFIRMED (plan §2.1) |
| Snowflake app object | `ORACLE_DATA_PROD.SANDBOX.VAULT_INVENTORY_DASH` (code branch `coco/vault-asof-snapshot` @ 38aad59) | CONFIRMED (plan §2.1, report line 3) |
| Reference report | `docs/fleet/parity-vault-2026-10-31.md`, branch `coco/parity-vault-ref`, commit `c84be82e240cbfcbfdfe328724e5b33cf85f4cd5` (2026-11-06 11:45 -0500) | CONFIRMED (git log) |
| as_of | 2026-10-31 (month-end snapshot) | CONFIRMED |
| Report run time | 2026-11-06 16:40:02.541 UTC = 11:40:02.541 ET, query_id `01c83bc8-031a-5695-69de-0701a31bca9f` | CONFIRMED (report line 7) |
| `queries.py` in this worktree = 38aad59 | `git diff --stat 38aad59 -- queries.py` is empty | CONFIRMED |

### b. Filter inputs

| Page input | Test value | Source |
|---|---|---|
| As of | `2026-10-31` (SCD2 filter `START_DATE <= '2026-10-31' AND END_DATE >= '2026-10-31'`) | plan §2.1, report line 19 |
| Mapping | All (`mapping="A"`) | plan §2.1 |
| Search | empty | plan §2.1 |
| All dropdowns | All | plan §2.1 |

With these defaults `apply_filters` is an identity (report line 24), so no filter SQL is needed beyond the as_of.

### c. KPI table

| KPI_ID | LABEL | reference VALUE (2026-10-31) | tolerance |
|---|---|---|---|
| V1 | products (distinct product_name) | 119 | exact |
| V2 | brand_buckets | 10 | exact |
| V3 | skus (distinct item_number) | 218 | exact |
| V4 | box_types | 14 | exact |
| V5 | cases | 11989.0000000000 | ±0.01 |
| V6 | inv_val | 4736264.303290652200 | ±1.00 |
| V7 | mkt_val (gross SUM(market_value)) | 72542252.0715976 | ±1.00, same run window |
| V8 | priced_skus | 189 | exact |
| V9 | margin = V7 − V6 | 67805987.7683069 | ±1.00, same run window |
| V10 | markup = priced mkt / priced inv | 16.018716697 | ±0.0001, same run window |

App steps kept in the SQL (do not "fix" in the rebuild): `drop_empty_skus` (drop rows with qty = 0 AND inv = 0, `transforms.py:461`) = the `kept` CTE; gross market value (NOT ×0.8); `-CSE`/`-DB` rows kept at any qty; brand_mapping VALUES list copied from `queries.py:53-85`.

### d. SQL per KPI

**Shared CTE (V-SHARED).** Paste this first, then ONE of the KPI SELECTs below directly after it. Copied from the report's KPI SQL (report lines 91-151); the elided `brand_mapping` VALUES list is filled in from `queries.py:55-83` (same file as 38aad59, as the report says it used).

```sql
WITH inv AS (
WITH brand_mapping AS (
    SELECT brand_oracle, brand_new
    FROM (VALUES
        ('ATHLETES UNLIMITED','Other'),('ATU','Other'),('AUSTRALIAN BASKETBALL','Other'),
        ('BOXING','Contact Sports'),('BUNDESLIGA','Soccer'),('Bundesliga','Soccer'),
        ('CHP','Other'),('CRICKET','Other'),('DFL','Soccer'),('DIS','Entertainment'),
        ('DISNEY','Entertainment'),('DUN','Entertainment'),('DUNE','Entertainment'),
        ('ENGLISH PREMIER LEAGUE','Soccer'),('ENT','Entertainment'),('EUR','Soccer'),
        ('English Premier League','Soccer'),('FOR','Formula One'),('FORMULA 1 RACING','Formula One'),
        ('GLB','Other'),('GPK','Other'),('LACROSSE','Other'),('MAJOR LEAGUE BASEBALL','Baseball'),
        ('MAJOR LEAGUE SOCCER','Soccer'),('MARVEL','Entertainment'),('MCD','NIL'),
        ('MCDONALDS ALL AMERICAN','NIL'),('MIN','Other'),('MLB','Baseball'),('MLS','Soccer'),
        ('MRV','Entertainment'),('MUSIC & ENTERTAINMENT','Entertainment'),
        ('Major League Soccer','Soccer'),('Marvel','Entertainment'),
        ('McDONALDS ALL AMERICAN','NIL'),('NATIONAL BASKETBALL ASSOCIATION','Basketball'),
        ('NATIONAL FOOTBALL LEAGUE','Football'),('NBA','Basketball'),('NBL','Other'),
        ('NCAA - BASKETBALL','NIL'),('NCAA - FOOTBALL','NIL'),('NFL','Football'),
        ('NHL','Other'),('NIL','NIL'),('NIL HOCKEY','Other'),
        ('National Basketball Association','Basketball'),('OLY','Other'),('OLYMPICS','Other'),
        ('OVERTIME ELITE','NIL'),('Olympics','Other'),('PIX','Entertainment'),
        ('PIXAR','Entertainment'),('PREMIER LEAGUE','Soccer'),('SBS','Other'),
        ('STAR WARS','Entertainment'),('STH','Entertainment'),('STRANGER THINGS','Entertainment'),
        ('STW','Entertainment'),('Soccer Club Exclusives','Soccer'),('Star Wars','Entertainment'),
        ('TEN','Tennis'),('TENNIS','Tennis'),('TOP RANK BOXING','Contact Sports'),
        ('TRB','Other'),('TWD','Entertainment'),('Tennis','Tennis'),
        ('UEFA CHAMPIONS LEAGUE','Soccer'),('UEFA Champions League','Soccer'),
        ('UEFA EUROS','Soccer'),('UFC','Contact Sports'),
        ('ULTIMATE FIGHTING CHAMPIONSHIP','Contact Sports'),('VFR','Other'),
        ('WNBA','Basketball'),('WORLD WRESTLING ENTERTAINMENT','Contact Sports'),
        ('WWE','Contact Sports'),('major league baseball','Baseball')
    ) AS t(brand_oracle, brand_new)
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
      AND START_DATE <= '2026-10-31' AND END_DATE >= '2026-10-31'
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
```

V1 (after V-SHARED):
```sql
SELECT COUNT(DISTINCT product_name) AS V1_products FROM kept
```
V2:
```sql
SELECT COUNT(DISTINCT brand_bucket) AS V2_brand_buckets FROM kept
```
V3:
```sql
SELECT COUNT(DISTINCT item_number) AS V3_skus FROM kept
```
V4:
```sql
SELECT COUNT(DISTINCT box_type) AS V4_box_types FROM kept
```
V5:
```sql
SELECT SUM(COALESCE(quantity_cases,0)) AS V5_cases FROM kept
```
V6:
```sql
SELECT SUM(COALESCE(inventory_value,0)) AS V6_inv_val FROM kept
```
V7:
```sql
SELECT SUM(market_value) AS V7_mkt_val FROM kept
```
V8:
```sql
SELECT COUNT_IF(dealernet_price_per_case IS NOT NULL) AS V8_priced_skus FROM kept
```
V9:
```sql
SELECT SUM(market_value) - SUM(COALESCE(inventory_value,0)) AS V9_margin FROM kept
```
V10:
```sql
SELECT SUM(IFF(dealernet_price_per_case IS NOT NULL, market_value, NULL))
     / NULLIF(SUM(IFF(dealernet_price_per_case IS NOT NULL, COALESCE(inventory_value,0), NULL)),0) AS V10_markup
FROM kept
```

### e. Combined PARITY SQL (Vault)

= V-SHARED + this tail. Paste V-SHARED, then this directly after `kept AS (...)`. I ran exactly this text (V-SHARED + tail) once, see "g. Proof run".

```sql
SELECT 'V1' AS KPI_ID, 'products (distinct product_name)' AS LABEL, (SELECT COUNT(DISTINCT product_name) FROM kept)::STRING AS VALUE
UNION ALL SELECT 'V2', 'brand_buckets', (SELECT COUNT(DISTINCT brand_bucket) FROM kept)::STRING
UNION ALL SELECT 'V3', 'skus (distinct item_number)', (SELECT COUNT(DISTINCT item_number) FROM kept)::STRING
UNION ALL SELECT 'V4', 'box_types', (SELECT COUNT(DISTINCT box_type) FROM kept)::STRING
UNION ALL SELECT 'V5', 'cases', (SELECT SUM(COALESCE(quantity_cases,0)) FROM kept)::STRING
UNION ALL SELECT 'V6', 'inv_val', (SELECT SUM(COALESCE(inventory_value,0)) FROM kept)::STRING
UNION ALL SELECT 'V7', 'mkt_val (gross SUM(market_value))', (SELECT SUM(market_value) FROM kept)::STRING
UNION ALL SELECT 'V8', 'priced_skus', (SELECT COUNT_IF(dealernet_price_per_case IS NOT NULL) FROM kept)::STRING
UNION ALL SELECT 'V9', 'margin = V7 - V6', (SELECT SUM(market_value) - SUM(COALESCE(inventory_value,0)) FROM kept)::STRING
UNION ALL SELECT 'V10', 'markup = priced mkt / priced inv', (SELECT SUM(IFF(dealernet_price_per_case IS NOT NULL, market_value, NULL))
    / NULLIF(SUM(IFF(dealernet_price_per_case IS NOT NULL, COALESCE(inventory_value,0), NULL)),0) FROM kept)::STRING
UNION ALL SELECT 'AS_OF', 'As of (month-end snapshot)', '2026-10-31'
UNION ALL SELECT 'BUILT_AT', 'Query run time (UTC)', CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP())::STRING
```

For a Live tile (not part of this test): the only change is the filter line `END_DATE = '4712-12-31'` (report line 89).

### f. Drift warning (Vault)

> **V7/V9/V10 move with Dealernet prices; aging buckets use CURRENT_DATE().** (report line 11)
> Dealernet prices have no snapshot filter, so only V1-V6 and V8 are pinned by the month-end. Aging tiles (not KPIs here) drift daily.
> **Run the Streamlit/SQL side and the Hex/Omni side within ±30 min of each other.**

### g. Proof run (Vault)

Run: **2026-11-09 20:17:42.309 UTC = 2026-11-09 15:17:42.309 ET**, query_id `01c84d81-031a-7a09-69de-0701a57761ab`. SQL = section e.

| KPI_ID | report | re-run | diff | Label |
|---|---|---|---|---|
| V1 | 119 | 119 | 0 | CONFIRMED |
| V2 | 10 | 10 | 0 | CONFIRMED |
| V3 | 218 | 218 | 0 | CONFIRMED |
| V4 | 14 | 14 | 0 | CONFIRMED |
| V5 | 11989.0000000000 | 11989.0000000000 | 0 | CONFIRMED |
| V6 | 4736264.303290652200 | 4736264.303290652200 | 0 | CONFIRMED |
| V7 | 72542252.0715976 | 72542252.0715976 | 0 | CONFIRMED |
| V8 | 189 | 189 | 0 | CONFIRMED |
| V9 | 67805987.7683069 | 67805987.7683069 | 0 | CONFIRMED |
| V10 | 16.018716697 | 16.018716697 | 0 | CONFIRMED |

Dealernet prices did not move between 2026-11-06 and this run (V7/V9/V10 unchanged). That can change at any time.

---

## Relic

### a. Identity

| Item | Value | Label |
|---|---|---|
| App name | FCT Relic - Inventory Dashboard | CONFIRMED (report line 9) |
| Snowflake app object | `ORACLE_DATA_PROD.SANDBOX.VAULT_INV_DASH` (yes, this name is the RELIC app; code branch `miwabuchi` @ d64fcac) | CONFIRMED (report lines 9-10, plan §2.2) |
| Reference report | `docs/fleet/parity-relic-2026-10-01.md` in repo `relic_inventory_dash`, branch `coco/parity-relic-ref`, commit `0b41904c383c7f7bc614cc4616102c780715086f` (2026-11-09 15:06:36 -0500) | CONFIRMED (git log) |
| as_of | 2026-10-01 (Oct-26). Note: the app's default is the newest month 2026-11-01, so the month picker must be set to Oct-26. | CONFIRMED (report lines 28-29) |
| Report run time | 2026-11-09 20:03:13.439 UTC = 15:03:13.439 ET, query_id `01c84d73-031a-7925-69de-0701a574a7b7` | CONFIRMED (report line 11) |

### b. Filter inputs

| Page input | Test value | Source |
|---|---|---|
| As of (month) | `2026-10-01` (Oct-26) | report line 28, plan §2.2 |
| Status | ALL (AGING tab always uses "A" = all) | report line 13 |
| Other filters | none (all blank) | report line 13, plan §2.2 |

### c. KPI table

| KPI_ID | LABEL | reference VALUE (2026-10-01) | tolerance |
|---|---|---|---|
| R1 | total_val | 78501883.713143360291 | ±1.00 |
| R2 | whole_val | 53082044.341126938404 | ±1.00 |
| R3 | nonwhole_val | 23586083.636797159846 | ±1.00 |
| R4 | cutsig_val | 1833755.735219262041 | ±1.00 |
| R5 | whole_qty | 134941.0000 | exact |
| R6 | nonwhole_qty | 31746402.0000 | exact |
| R7 | cutsig_qty | 6076.0000 | exact |
| R8 | whole_items | 30503 | exact |
| R9 | nonwhole_items | 52379 | exact |
| R10 | cutsig_items | 2215 | exact |
| R11 | brands (excl. 'OTHER') | 27 | exact |
| R12 | total_subj (union of 3 types, excl. 'OTHER') | 12426 | exact |
| R12W | whole_subj | 9072 | exact |
| R12NW | nonwhole_subj | 6184 | exact |
| R12CS | cutsig_subj | 769 | exact |
| R13A | total_12 (valuation, age >= 366 d) | 15692153.628820323764 | ±1.00 |
| R13B | avg_age (value-weighted days) | 190.914152653633 | ±0.1 day |
| R13C | pct_unslated_12 (%) | 22.378483082260 | ±0.01 pt |
| R13D | items_12 | 36266 | exact |

App steps kept in the SQL (from the report): per-bin allocation `COALESCE(ITEM_INV_VALU,0) * (qty_onhand / item_qty)`; INNER JOIN `item_age` (on-hand gate); BRAND `UPPER()`; `GREATEST(0, DATEDIFF(...))` age clamp; subjects = `SUM(qty_onhand) > 0` minus `'OTHER'`, union across types; `in12` = `age_days >= 366`. R13A-R13D are the AGING-tab `aging_stats` values (status ALL). The report did not cross-check in pandas (report §6, SKIPPED); every R KPI has SQL, none is pandas-only.

### d. SQL per KPI

**Shared CTE (R-SHARED).** Paste this first, then ONE of the KPI SELECTs below. This is the report's `onhand_sql('2026-10-01')` (report lines 36-126) wrapped as `o`, plus `subj` (report lines 135-141). I removed only the `--` comment lines, as the report did when it ran it (report line 131).

```sql
WITH o AS (
WITH txns AS (
    SELECT ITEM_NUMBER, SUBJECT_NAME, BRAND, TEAM, RELIC_FORM_TYPE,
           ITEM_USED_STATUS, SUBINVENTORY_CODE, LOCATOR_NAME,
           TRY_TO_DECIMAL(QTY::string, 38, 4)        AS qty
    FROM ORACLE_DATA_PROD.ATHLETE_SPEND.ATH_SPEND_REC_RELIC_RAW_V
    WHERE TXN_DATE <= TO_DATE('2026-10-01')
    UNION ALL
    SELECT ITEM_NUMBER, SUBJECT_NAME, BRAND, TEAM, RELIC_FORM_TYPE,
           ITEM_USED_STATUS, SUBINVENTORY_CODE, LOCATOR_NAME,
           TRY_TO_DECIMAL(QTY::string, 38, 4)
    FROM ORACLE_DATA_PROD.ATHLETE_SPEND.ATH_SPEND_CON_RELIC_RAW_V
    WHERE TXN_DATE <= TO_DATE('2026-10-01')
),
bins AS (
    SELECT ITEM_NUMBER, SUBJECT_NAME, BRAND, TEAM, RELIC_FORM_TYPE,
           ITEM_USED_STATUS, SUBINVENTORY_CODE, LOCATOR_NAME,
           SUM(qty) AS qty_onhand
    FROM txns
    GROUP BY 1,2,3,4,5,6,7,8
    HAVING SUM(qty) > 0
),
item_qty AS (
    SELECT ITEM_NUMBER, SUM(qty_onhand) AS item_qty
    FROM bins
    GROUP BY 1
),
val AS (
    SELECT ITEM_NUMBER, ITEM_INV_VALU
    FROM ORACLE_DATA_PROD.ATHLETE_SPEND.ATH_SPEND_RELIC_ITEM_INV_VAL_V
    WHERE TO_DATE('01-' || PERIOD_NAME, 'DD-MON-YY') = TO_DATE('2026-10-01')
),
    item_age AS (
        SELECT ITEM_NUMBER,
               MIN(TRY_TO_DATE(RECEIPT_DATE, 'MM/DD/YYYY')) AS age_date,
               MAX(ITEM_DESCRIPTION)                        AS item_description
        FROM ORACLE_DATA_PROD.ATHLETE_SPEND.FCT_INVENTORY_AGING
        GROUP BY ITEM_NUMBER
    )
SELECT
    COALESCE(NULLIF(TRIM(b.ITEM_NUMBER), ''), 'OTHER')             AS item_number,
    a.item_description                                             AS item_description,
    COALESCE(NULLIF(TRIM(b.SUBJECT_NAME), ''), 'OTHER')           AS subject_name,
    UPPER(COALESCE(NULLIF(TRIM(b.BRAND), ''), 'OTHER'))           AS brand,
    UPPER(COALESCE(NULLIF(TRIM(b.TEAM), ''), ''))                   AS team,
    UPPER(COALESCE(NULLIF(TRIM(b.RELIC_FORM_TYPE), ''), 'OTHER')) AS relic_form_type,
    UPPER(COALESCE(NULLIF(TRIM(b.ITEM_USED_STATUS), ''), ''))       AS item_used_status,
    b.SUBINVENTORY_CODE,
    TRIM(b.LOCATOR_NAME)                                            AS bin_location,
    b.qty_onhand,
    COALESCE(v.ITEM_INV_VALU, 0) * (b.qty_onhand / iq.item_qty)     AS valuation,
    CASE
        WHEN UPPER(b.ITEM_NUMBER) LIKE 'MEM%'           THEN 'WHOLE'
        WHEN UPPER(b.RELIC_FORM_TYPE) = 'CUT SIGNATURE' THEN 'CUT SIG'
        ELSE 'NON-WHOLE'
    END AS itype,
    CASE
        WHEN b.SUBINVENTORY_CODE = 'REL_SLATE'  THEN 'S'
        WHEN b.SUBINVENTORY_CODE = 'RELIC_OBSO' THEN 'O'
        ELSE 'U'
    END AS status,
    CASE
        WHEN b.SUBINVENTORY_CODE = 'REL_SLATE' THEN
            CASE
                WHEN SPLIT_PART(UPPER(b.LOCATOR_NAME), '.', 3) IN ('', '000')
                    THEN 'NO PROGRAM'
                ELSE SPLIT_PART(UPPER(b.LOCATOR_NAME), '.', 3)
            END
        ELSE NULL
    END AS program,
    a.age_date                                                     AS age_date,
    GREATEST(0, DATEDIFF('day', a.age_date, TO_DATE('2026-10-01')))    AS age_days
FROM bins b
JOIN item_qty iq      ON iq.ITEM_NUMBER = b.ITEM_NUMBER
LEFT JOIN val v       ON v.ITEM_NUMBER = b.ITEM_NUMBER
JOIN item_age a       ON a.ITEM_NUMBER = b.ITEM_NUMBER
),
subj AS (
  SELECT itype, subject_name FROM o GROUP BY 1,2
  HAVING SUM(qty_onhand) > 0 AND subject_name <> 'OTHER'
)
```

R1 (after R-SHARED):
```sql
SELECT SUM(valuation)::STRING AS R1_total_val FROM o
```
R2:
```sql
SELECT SUM(IFF(itype='WHOLE',valuation,0))::STRING AS R2_whole_val FROM o
```
R3:
```sql
SELECT SUM(IFF(itype='NON-WHOLE',valuation,0))::STRING AS R3_nonwhole_val FROM o
```
R4:
```sql
SELECT SUM(IFF(itype='CUT SIG',valuation,0))::STRING AS R4_cutsig_val FROM o
```
R5:
```sql
SELECT SUM(IFF(itype='WHOLE',qty_onhand,0))::STRING AS R5_whole_qty FROM o
```
R6:
```sql
SELECT SUM(IFF(itype='NON-WHOLE',qty_onhand,0))::STRING AS R6_nonwhole_qty FROM o
```
R7:
```sql
SELECT SUM(IFF(itype='CUT SIG',qty_onhand,0))::STRING AS R7_cutsig_qty FROM o
```
R8:
```sql
SELECT COUNT(DISTINCT IFF(itype='WHOLE',item_number,NULL)) AS R8_whole_items FROM o
```
R9:
```sql
SELECT COUNT(DISTINCT IFF(itype='NON-WHOLE',item_number,NULL)) AS R9_nonwhole_items FROM o
```
R10:
```sql
SELECT COUNT(DISTINCT IFF(itype='CUT SIG',item_number,NULL)) AS R10_cutsig_items FROM o
```
R11:
```sql
SELECT COUNT(DISTINCT brand) AS R11_brands FROM o WHERE brand <> 'OTHER'
```
R12:
```sql
SELECT COUNT(DISTINCT subject_name) AS R12_total_subj FROM subj
```
R12W:
```sql
SELECT COUNT(*) AS R12W_whole_subj FROM subj WHERE itype='WHOLE'
```
R12NW:
```sql
SELECT COUNT(*) AS R12NW_nonwhole_subj FROM subj WHERE itype='NON-WHOLE'
```
R12CS:
```sql
SELECT COUNT(*) AS R12CS_cutsig_subj FROM subj WHERE itype='CUT SIG'
```
R13A:
```sql
SELECT SUM(IFF(age_days >= 366, valuation, 0))::STRING AS R13A_total_12 FROM o
```
R13B:
```sql
SELECT (SUM(IFF(age_days IS NOT NULL, valuation*age_days, 0))
        / NULLIF(SUM(IFF(age_days IS NOT NULL, valuation, 0)),0))::STRING AS R13B_avg_age FROM o
```
R13C:
```sql
SELECT (100 * SUM(IFF(status='U' AND age_days >= 366, valuation, 0))
        / NULLIF(SUM(IFF(status='U', valuation, 0)),0))::STRING AS R13C_pct_unslated_12 FROM o
```
R13D:
```sql
SELECT COUNT(DISTINCT IFF(age_days >= 366, item_number, NULL)) AS R13D_items_12 FROM o
```

### e. Combined PARITY SQL (Relic)

= R-SHARED + this tail. I ran exactly this text (R-SHARED + tail) once, see "g. Proof run".

```sql
SELECT 'R1' AS KPI_ID, 'total_val' AS LABEL, (SELECT SUM(valuation) FROM o)::STRING AS VALUE
UNION ALL SELECT 'R2', 'whole_val', (SELECT SUM(IFF(itype='WHOLE',valuation,0)) FROM o)::STRING
UNION ALL SELECT 'R3', 'nonwhole_val', (SELECT SUM(IFF(itype='NON-WHOLE',valuation,0)) FROM o)::STRING
UNION ALL SELECT 'R4', 'cutsig_val', (SELECT SUM(IFF(itype='CUT SIG',valuation,0)) FROM o)::STRING
UNION ALL SELECT 'R5', 'whole_qty', (SELECT SUM(IFF(itype='WHOLE',qty_onhand,0)) FROM o)::STRING
UNION ALL SELECT 'R6', 'nonwhole_qty', (SELECT SUM(IFF(itype='NON-WHOLE',qty_onhand,0)) FROM o)::STRING
UNION ALL SELECT 'R7', 'cutsig_qty', (SELECT SUM(IFF(itype='CUT SIG',qty_onhand,0)) FROM o)::STRING
UNION ALL SELECT 'R8', 'whole_items', (SELECT COUNT(DISTINCT IFF(itype='WHOLE',item_number,NULL)) FROM o)::STRING
UNION ALL SELECT 'R9', 'nonwhole_items', (SELECT COUNT(DISTINCT IFF(itype='NON-WHOLE',item_number,NULL)) FROM o)::STRING
UNION ALL SELECT 'R10', 'cutsig_items', (SELECT COUNT(DISTINCT IFF(itype='CUT SIG',item_number,NULL)) FROM o)::STRING
UNION ALL SELECT 'R11', 'brands (excl. OTHER)', (SELECT COUNT(DISTINCT brand) FROM o WHERE brand <> 'OTHER')::STRING
UNION ALL SELECT 'R12', 'total_subj (union of 3 types, excl. OTHER)', (SELECT COUNT(DISTINCT subject_name) FROM subj)::STRING
UNION ALL SELECT 'R12W', 'whole_subj', (SELECT COUNT(*) FROM subj WHERE itype='WHOLE')::STRING
UNION ALL SELECT 'R12NW', 'nonwhole_subj', (SELECT COUNT(*) FROM subj WHERE itype='NON-WHOLE')::STRING
UNION ALL SELECT 'R12CS', 'cutsig_subj', (SELECT COUNT(*) FROM subj WHERE itype='CUT SIG')::STRING
UNION ALL SELECT 'R13A', 'total_12 (valuation, age >= 366 d)', (SELECT SUM(IFF(age_days >= 366, valuation, 0)) FROM o)::STRING
UNION ALL SELECT 'R13B', 'avg_age (value-weighted days)', (SELECT (SUM(IFF(age_days IS NOT NULL, valuation*age_days, 0))
           / NULLIF(SUM(IFF(age_days IS NOT NULL, valuation, 0)),0)) FROM o)::STRING
UNION ALL SELECT 'R13C', 'pct_unslated_12 (%)', (SELECT (100 * SUM(IFF(status='U' AND age_days >= 366, valuation, 0))
           / NULLIF(SUM(IFF(status='U', valuation, 0)),0)) FROM o)::STRING
UNION ALL SELECT 'R13D', 'items_12', (SELECT COUNT(DISTINCT IFF(age_days >= 366, item_number, NULL)) FROM o)::STRING
UNION ALL SELECT 'AS_OF', 'As of (month, Oct-26)', '2026-10-01'
UNION ALL SELECT 'BUILT_AT', 'Query run time (UTC)', CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP())::STRING
```

### f. Drift warning (Relic)

> **FCT_INVENTORY_AGING is live: re-run on the day of comparison.** (report line 5)
> The item universe (INNER JOIN to `item_age`) and the age basis both come from that view, so old months restate over time.
> **Run the Streamlit/SQL side and the Hex/Omni side within ±30 min of each other.**

### g. Proof run (Relic)

Run: **2026-11-09 20:18:16.220 UTC = 2026-11-09 15:18:16.220 ET**, query_id `01c84d82-031a-7925-69de-0701a577a033`. SQL = section e.

| KPI_ID | report | re-run | diff | Label |
|---|---|---|---|---|
| R1 | 78501883.713143360291 | 78501883.713143360291 | 0 | CONFIRMED |
| R2 | 53082044.341126938404 | 53082044.341126938404 | 0 | CONFIRMED |
| R3 | 23586083.636797159846 | 23586083.636797159846 | 0 | CONFIRMED |
| R4 | 1833755.735219262041 | 1833755.735219262041 | 0 | CONFIRMED |
| R5 | 134941.0000 | 134941.0000 | 0 | CONFIRMED |
| R6 | 31746402.0000 | 31746402.0000 | 0 | CONFIRMED |
| R7 | 6076.0000 | 6076.0000 | 0 | CONFIRMED |
| R8 | 30503 | 30503 | 0 | CONFIRMED |
| R9 | 52379 | 52379 | 0 | CONFIRMED |
| R10 | 2215 | 2215 | 0 | CONFIRMED |
| R11 | 27 | 27 | 0 | CONFIRMED |
| R12 | 12426 | 12426 | 0 | CONFIRMED |
| R12W | 9072 | 9072 | 0 | CONFIRMED |
| R12NW | 6184 | 6184 | 0 | CONFIRMED |
| R12CS | 769 | 769 | 0 | CONFIRMED |
| R13A | 15692153.628820323764 | 15692153.628820323764 | 0 | CONFIRMED |
| R13B | 190.914152653633 | 190.907435505266 | −0.006717148367 day | CONFIRMED (inside ±0.1 day) |
| R13C | 22.378483082260 | 22.378483082260 | 0 | CONFIRMED |
| R13D | 36266 | 36266 | 0 | CONFIRMED |

R13B moved 15 minutes after the report while R13A/R13C/R13D and all valuations stayed equal. Self-check re-run 2026-11-09 20:23:02.567 UTC (query_id `01c84d87-031a-6d2f-69de-0701a5774eb7`) gave the same 190.907435505266, so it is not run-to-run noise. LIKELY cause: `FCT_INVENTORY_AGING` receipt dates (`MIN(RECEIPT_DATE)` = age basis) changed between 20:03 and 20:18 UTC without crossing the 366-day line. Not proven: I did not compare the view's rows at the two times. It is within tolerance, but use the fresh value from the combined SQL as the reference on the day of comparison.

---

## Autos

### a. Identity

| Item | Value | Label |
|---|---|---|
| App name | Autograph Inventory (Autos) Scorecard: headline, brand grid, Oracle tie-out | CONFIRMED (plan §2.3) |
| Snowflake app object | `ORACLE_DATA_PROD.SANDBOX.AUTOS_INV_DASH` (code branch `coco/autos-asof-header` @ d620536a0601a6b6fee059c86a4098f92936a9c7) | CONFIRMED (report line 10) |
| Reference report | `docs/fleet/parity-autos-oct26.md` in repo `autos-dashboard`, branch `coco/parity-autos-ref`, commit `231274d1a94f6d892af87aa1991c761675963bac` (2026-11-09 15:01:02 -0500) | CONFIRMED (git log) |
| Period | `Oct-26`, PERIOD_END 2026-10-31. inv_type `'Autos'`. Path = live (`ASOF_SUBJECT_UNSLATED_SQL`), because feed_covers(2026-10-31) = FALSE. Era column = `BRAND_CURRENT`. Snapshot MAX(AS_OF_DATE) = 2026-09-28. | CONFIRMED (report lines 11-18) |
| Report run time | 2026-11-09 11:56:36.245 -0800 = 19:56:36.245 UTC = 14:56:36.245 ET | CONFIRMED (report line 19) |

### b. Filter inputs

| Page input | Test value | Source |
|---|---|---|
| Period | `Oct-26` (PERIOD_END `2026-10-31`). Not the newest period in the list (Nov-26). | report lines 11-12 |
| vs. | prior month (Sep-26). Not used by A1-A3. | plan §2.3 |
| Brands | all (the brand filter narrows only the grid, not the headline) | plan §2.3, report line 28 |
| Delta mode | "Δ" | plan §2.3 |
| Month-end switch | `ASOF_UNSLATED = True`, method label **"Oracle month-end split"** (data_scorecard.py:21-22) | report line 16 |
| "$8.34M month-end fix" switch | CONFIRMED **ON** = `ASOF_UNSLATED = True` (updated 2026-11-09). Proof: `coco-fleet/SUMMARY.md:355` ("$8.34M fix is now in autos-joe-scope (part 4): Oracle month-end split from AUTOS_INV_ASOF_V, behind switch ASOF_UNSLATED"); `coco-fleet/threads/autos-joe-scope.jsonl` line 2, 2026-11-02 16:19:36 ("added part 4 = month-end fix for the $8.34M gap, behind switch ASOF_UNSLATED"); state ON = autos `data_scorecard.py:21` `ASOF_UNSLATED = True` on `coco/autos-asof-header` (d620536) and `coco/parity-autos-ref` (comment :20 "Approved by Maya 2026-11-02 16:30"). The 16:19:36 thread entry and SUMMARY.md:355 say "default OFF": that was the state before the 16:30 approval; the live code (d620536) has it ON. Note: autos `docs/fleet/joe-prep-autos.md:10-13` splits the $8.34M gap into shelf split $5.62M + no on-hand row $1.75M + not in snapshot $0.98M; the $0.98M "not in snapshot" part is not removed by the switch. | plan §2.3 note |

### c. KPI table

| KPI_ID | LABEL | reference VALUE (Oct-26) | tolerance |
|---|---|---|---|
| A1 | Unslated inventory (excl. obsolete + 7 excluded brands) | 179808126.342607981600 | ±1.00 |
| A2.Basketball | VALUE_ Basketball (sort 1) | 52450346.212524966300 | ±1.00 |
| A2.Soccer | VALUE_ Soccer (sort 2) | 39570634.713842430200 | ±1.00 |
| A2.Football | VALUE_ Football (sort 3) | 34920212.347528953500 | ±1.00 |
| A2.Entertainment | VALUE_ Entertainment (sort 4) | 34085683.616832672200 | ±1.00 |
| A2.Baseball | VALUE_ Baseball (sort 5) | 5425919.330592535000 | ±1.00 |
| A2.Formula One | VALUE_ Formula One (sort 6) | 2796998.931424199800 | ±1.00 |
| A2.Tennis | VALUE_ Tennis (sort 7) | 5343296.226095809600 | ±1.00 |
| A2.Contact Sports | VALUE_ Contact Sports (sort 8) | 5215034.963766415000 | ±1.00 |
| A2S.Basketball | SUBJECTS Basketball | 1099 | exact (LIKELY = app, report line 45) |
| A2S.Soccer | SUBJECTS Soccer | 3200 | exact (LIKELY) |
| A2S.Football | SUBJECTS Football | 2252 | exact (LIKELY) |
| A2S.Entertainment | SUBJECTS Entertainment | 985 | exact (LIKELY) |
| A2S.Baseball | SUBJECTS Baseball | 2371 | exact (LIKELY) |
| A2S.Formula One | SUBJECTS Formula One | 183 | exact (LIKELY) |
| A2S.Tennis | SUBJECTS Tennis | 361 | exact (LIKELY) |
| A2S.Contact Sports | SUBJECTS Contact Sports | 1067 | exact (LIKELY) |
| A3.1 | Oracle autograph on-hand (AUTO_SUNNY + AUTO_MILAN + AUTO_OC + AUTO_OBSOL) | 275152939.966456826100 | ±1.00 |
| A3.2 | − Obsolete (AUTO_OBSOL) | -13211257.234365724500 | ±1.00 |
| A3.3 | − Excluded brands (AUTOS_BRAND_MAP IS_EXCLUDED) | -498476.136960108700 | ±1.00 |
| A3.4 | − Slated / on-card (not unslated) | -81635080.252523011300 | ±1.00 |
| A3.5 | − Other (month-end vs split used) | 0 | ±1.00 |
| A3.6 | = Unslated inventory (excl. obsolete + 7 excluded brands) | 179808126.342607981600 | ±1.00 |

A2 = one row per brand ("A2.<BRAND>"), A3 = the 6 "How this ties to Oracle" lines. Lines 2-5 are stored **negative** (the app shows them with "−"; report lines 54-59). KPI_ID naming `A2.<BRAND>` / `A2S.<BRAND>` / `A3.<n>` is my design choice: PENDING - Maya / David Ji: confirm the A2/A3 KPI_ID naming (easy to change; it lives only in the combined SQL's first column).

Pandas-only steps in the app (report lines 87-99). The Hex/Omni copy must rebuild them; the report gives the SQL equivalent, which the SQL below uses:
- feed vs live path choice: NO SQL - pandas only (report `parity-autos-oct26.md:91`, data_scorecard.py:195-209, :238). Manual decision for this test: live path, because feed_covers(2026-10-31) = FALSE.
- ASOF_UNSLATED switch / method label: NO SQL - pandas only (report `parity-autos-oct26.md:92`, data_scorecard.py:21-22, :276-279). Constant = True for this test.
- Brand map rules (UPPER(TRIM) keys, drop blank RAW_BRAND, drop IS_EXCLUDED, drop unmapped, era column BRAND_CURRENT after 2026-04-30): SQL in the `m` / `grid` CTEs (report lines 94-96).
- Tie-out arithmetic (data_scorecard.py:338-370): SQL in the A3 SELECT (report lines 52-59: line 3 = ASOF_UNSLATED − A1; line 4 = ORACLE_TOTAL − OBSOLETE − ASOF_UNSLATED; line 5 = ASOF_UNSLATED − used = 0 by construction).

### d. SQL per KPI

**Shared CTE (A-SHARED).** Paste this first, then the KPI SELECT. `item_attrs`, `me`, `rows_` = report Q3 (lines 122-165) word for word; `s`, `m` and the grid SELECT = report Q4 (lines 222-237); `tie` = report Q5 `me` CTE (lines 243-249), renamed `tie` so it does not clash with Q3's `me`. Q5's `snap`/`shelf` CTEs are not included: SHELF_UNSLATED is not used for the "Oracle month-end split" method (report line 63).

```sql
WITH item_attrs AS (
    SELECT
        s.ITEM_NUMBER,
        MAX(s.SUBJECT_NAME) AS SUBJECT_NAME,
        MAX(s.BRAND)        AS RAW_BRAND,
        SUM(s.NET_VALUATION) AS SNAP_VALUE,
        SUM(s.QUANTITY)      AS SNAP_QTY,
        SUM((s.VAL_181_365 + s.VAL_OVER_1Y + s.VAL_OVER_2Y))     AS SNAP_AGED_VALUE,
        SUM((s.QTY_181_365 + s.QTY_OVER_1Y + s.QTY_OVER_2Y))     AS SNAP_AGED_QTY
    FROM ORACLE_DATA_PROD.SANDBOX.AUTOS_AGING_SNAPSHOT s
    WHERE s.AS_OF_DATE = (SELECT MAX(AS_OF_DATE) FROM ORACLE_DATA_PROD.SANDBOX.AUTOS_AGING_SNAPSHOT)
    GROUP BY s.ITEM_NUMBER
),
me AS (
    SELECT
        ITEM_NUMBER,
        MAX(SUBJECT_NAME)                                         AS SUBJECT_NAME,
        MAX(RAW_BRAND)                                            AS RAW_BRAND,
        SUM(IFF(IS_UNSLATED, NET_VALUE, 0))                       AS UV,
        SUM(IFF(IS_UNSLATED, NET_QUANTITY, 0))                    AS UQ,
        SUM(IFF(SUBINVENTORY_CODE = 'AUTO_OC', NET_QUANTITY, 0))    AS QOC,
        SUM(IFF(SUBINVENTORY_CODE = 'AUTO_OBSOL', NET_QUANTITY, 0)) AS QOB
    FROM ORACLE_DATA_PROD.ATHLETE_SPEND.AUTOS_INV_ASOF_V
    WHERE PERIOD_END = '2026-10-31' AND INVENTORY_TYPE = 'Autos'
    GROUP BY ITEM_NUMBER
),
rows_ AS (
    SELECT
        COALESCE(x.RAW_BRAND, a.RAW_BRAND)       AS RAW_BRAND,
        COALESCE(x.SUBJECT_NAME, a.SUBJECT_NAME) AS SUBJECT_NAME,
        x.ITEM_NUMBER,
        x.UV AS VALUE_, x.UQ AS QTY,
        x.UV * ZEROIFNULL(DIV0(a.SNAP_AGED_VALUE, a.SNAP_VALUE)) AS AGED_VALUE,
        x.UQ * ZEROIFNULL(DIV0(a.SNAP_AGED_QTY, a.SNAP_QTY))     AS AGED_QTY,
        x.QOC AS QTY_ON_CARD, x.QOB AS QTY_OBSOLETE,
        0 AS BOOK_VALUE, 0 AS AGED_VALUE_BOOK, 0 AS BOOK_QTY, 0 AS AGED_QTY_BOOK
    FROM me x
    LEFT JOIN item_attrs a ON a.ITEM_NUMBER = x.ITEM_NUMBER
    UNION ALL
    SELECT a.RAW_BRAND, a.SUBJECT_NAME, a.ITEM_NUMBER,
           0, 0, 0, 0, 0, 0,
           a.SNAP_VALUE, a.SNAP_AGED_VALUE, a.SNAP_QTY, a.SNAP_AGED_QTY
    FROM item_attrs a
),
s AS (
SELECT RAW_BRAND, SUBJECT_NAME, COUNT(DISTINCT ITEM_NUMBER) AS ITEMS, SUM(VALUE_) AS VALUE_, SUM(QTY) AS QTY,
    SUM(BOOK_VALUE) AS BOOK_VALUE
FROM rows_ GROUP BY 1, 2
HAVING SUM(VALUE_) <> 0 OR SUM(QTY) <> 0 OR SUM(BOOK_VALUE) <> 0),
m AS (
SELECT UPPER(TRIM(RAW_BRAND)) AS RAW_KEY, BRAND_CURRENT, BRAND_LEGACY, IS_EXCLUDED, SORT_ORDER
FROM ORACLE_DATA_PROD.SANDBOX.AUTOS_BRAND_MAP WHERE RAW_BRAND IS NOT NULL),
grid AS (
SELECT IFF('2026-10-31'::DATE <= '2026-04-30'::DATE, COALESCE(m.BRAND_LEGACY, m.BRAND_CURRENT), m.BRAND_CURRENT) AS BRAND,
       MIN(m.SORT_ORDER) AS SORT_ORDER,
       SUM(s.VALUE_) AS VALUE_,
       COUNT(DISTINCT COALESCE(TRIM(s.SUBJECT_NAME), '')) AS SUBJECTS
FROM s JOIN m ON m.RAW_KEY = UPPER(TRIM(s.RAW_BRAND))
WHERE COALESCE(TRIM(s.RAW_BRAND), '') <> '' AND NOT m.IS_EXCLUDED
GROUP BY 1 HAVING BRAND IS NOT NULL),
tie AS (
    SELECT SUM(NET_VALUE) AS ORACLE_TOTAL,
           SUM(IFF(SUBINVENTORY_CODE = 'AUTO_OBSOL', NET_VALUE, 0)) AS OBSOLETE,
           SUM(IFF(IS_UNSLATED, NET_VALUE, 0)) AS ASOF_UNSLATED
    FROM ORACLE_DATA_PROD.ATHLETE_SPEND.AUTOS_INV_ASOF_V
    WHERE PERIOD_END = '2026-10-31' AND INVENTORY_TYPE = 'Autos'
),
a1 AS (SELECT SUM(VALUE_) AS HEADLINE FROM grid)
```

A1 (after A-SHARED; headline = sum over all mapped brands, views/scorecard.py:132):
```sql
SELECT HEADLINE::STRING AS A1_headline FROM a1
```
A2 (one row per brand; VALUE_ and SUBJECTS; = report Q4 final SELECT):
```sql
SELECT BRAND, SORT_ORDER, VALUE_::STRING AS VALUE_, SUBJECTS FROM grid ORDER BY SORT_ORDER, BRAND
```
A3 (tie-out lines 1-6, report lines 52-59):
```sql
SELECT ORACLE_TOTAL::STRING                                   AS A3_1_oracle_total,
       (-OBSOLETE)::STRING                                    AS A3_2_obsolete,
       (-(ASOF_UNSLATED - (SELECT HEADLINE FROM a1)))::STRING AS A3_3_excluded_brands,
       (-(ORACLE_TOTAL - OBSOLETE - ASOF_UNSLATED))::STRING   AS A3_4_slated_on_card,
       '0'                                                    AS A3_5_other,
       (SELECT HEADLINE FROM a1)::STRING                      AS A3_6_unslated
FROM tie
```

### e. Combined PARITY SQL (Autos)

= A-SHARED + this tail. I ran exactly this text (A-SHARED + tail) once, see "g. Proof run". `SNAP_ASOF` is an extra audit row so Claude can see if the snapshot moved.

```sql
SELECT 'A1' AS KPI_ID, 'Unslated inventory (excl. obsolete + 7 excluded brands)' AS LABEL, (SELECT HEADLINE FROM a1)::STRING AS VALUE
UNION ALL SELECT 'A2.' || BRAND, 'VALUE_ ' || BRAND || ' (sort ' || SORT_ORDER::STRING || ')', VALUE_::STRING FROM grid
UNION ALL SELECT 'A2S.' || BRAND, 'SUBJECTS ' || BRAND, SUBJECTS::STRING FROM grid
UNION ALL SELECT 'A3.1', 'Oracle autograph on-hand (AUTO_SUNNY + AUTO_MILAN + AUTO_OC + AUTO_OBSOL)', ORACLE_TOTAL::STRING FROM tie
UNION ALL SELECT 'A3.2', '- Obsolete (AUTO_OBSOL)', (-OBSOLETE)::STRING FROM tie
UNION ALL SELECT 'A3.3', '- Excluded brands (AUTOS_BRAND_MAP IS_EXCLUDED)', (-(ASOF_UNSLATED - (SELECT HEADLINE FROM a1)))::STRING FROM tie
UNION ALL SELECT 'A3.4', '- Slated / on-card (not unslated)', (-(ORACLE_TOTAL - OBSOLETE - ASOF_UNSLATED))::STRING FROM tie
UNION ALL SELECT 'A3.5', '- Other (month-end vs split used)', '0'
UNION ALL SELECT 'A3.6', '= Unslated inventory (excl. obsolete + 7 excluded brands)', (SELECT HEADLINE FROM a1)::STRING
UNION ALL SELECT 'AS_OF', 'Period Oct-26 (PERIOD_END)', '2026-10-31'
UNION ALL SELECT 'SNAP_ASOF', 'AUTOS_AGING_SNAPSHOT MAX(AS_OF_DATE)', (SELECT MAX(AS_OF_DATE) FROM ORACLE_DATA_PROD.SANDBOX.AUTOS_AGING_SNAPSHOT)::STRING
UNION ALL SELECT 'BUILT_AT', 'Query run time (UTC)', CONVERT_TIMEZONE('UTC', CURRENT_TIMESTAMP())::STRING
```

### f. Drift warning (Autos)

> **AUTOS_INV_ASOF_V / AUTOS_AGING_SNAPSHOT can change: re-run on the day of comparison.** (report line 5)
> Subject and brand attributes come from the newest snapshot (`MAX(AS_OF_DATE)`, 2026-09-28 at run time), and every snapshot-only item adds a row, so A1-A3 can move without any code change. Check the `SNAP_ASOF` row on both sides.
> **Run the Streamlit/SQL side and the Hex/Omni side within ±30 min of each other.**

### g. Proof run (Autos)

Run: **2026-11-09 20:19:00.252 UTC = 2026-11-09 15:19:00.252 ET**, query_id `01c84d83-031a-78fa-69de-0701a5778197`. SQL = section e. SNAP_ASOF = 2026-09-28 (unchanged).

| KPI_ID | report | re-run | diff | Label |
|---|---|---|---|---|
| A1 | 179808126.342607981600 | 179808126.342607981600 | 0 | CONFIRMED |
| A2 (8 brands VALUE_) | as in table c | identical for all 8 | 0 | CONFIRMED |
| A2S (8 brands SUBJECTS) | as in table c | identical for all 8 | 0 | CONFIRMED (SQL = SQL); LIKELY = app nunique (report line 45) |
| A3.1 | 275152939.966456826100 | 275152939.966456826100 | 0 | CONFIRMED |
| A3.2 | −13211257.234365724500 | -13211257.234365724500 | 0 | CONFIRMED |
| A3.3 | −498476.136960108700 | -498476.136960108700 | 0 | CONFIRMED |
| A3.4 | −81635080.252523011300 | -81635080.252523011300 | 0 | CONFIRMED |
| A3.5 | −0.00 | 0 | 0 | CONFIRMED |
| A3.6 | 179808126.34 | 179808126.342607981600 | 0 | CONFIRMED |

---

## Tolerance

From plan §2 and §3.4. Compare the **raw VALUE** in the PARITY tile, **never the card text** ("$12.3M", "4.7M", rounded %).

| Kind | Tolerance | KPI_IDs |
|---|---|---|
| Money | ±1.00 | V6, V7, V9, R1-R4, R13A, A1, A2.*, A3.* |
| Counts | exact | V1-V4, V8, R5-R12CS (qty and counts), R13D, A2S.* |
| Cases | ±0.01 | V5 |
| Ratios | ±0.0001 | V10 |
| Days | ±0.1 | R13B |
| Percent | ±0.01 pt | R13C |

Notes: R5-R7 are quantities with 4 decimals; they are whole numbers, so "exact" applies. `AS_OF` must match exactly. `BUILT_AT` is not compared; it is used to check that both sides ran within ±30 min.

## How Claude checks

Short form of plan §3.4 steps 1-5 (option A, Claude in Chrome, read only):

1. Read this file and the app's reference report: KPI_ID | LABEL | VALUE, the SQL, the run time. If there is no run time, or it is older than 24 h, write "NOT CHECKED - stale reference" (re-run the combined PARITY SQL first to get a fresh reference).
2. Open the published Hex app / Omni dashboard URL in Claude in Chrome. Set ONLY the filters listed in the app's "Filter inputs" table. Never click Save, Publish, Edit, Run all, Share, or any writeback control. If a sign-in page shows: "NOT CHECKED - Chrome sign-in needed".
3. Go to the PARITY tab/page and read the PARITY tile with `get_page_text`. Check that its `AS_OF` row = the test as_of (Vault 2026-10-31, Relic 2026-10-01, Autos 2026-10-31).
4. Compare each KPI_ID with the reference VALUE using the Tolerance table. Use the raw VALUE, never the formatted card text. Check `BUILT_AT` is within ±30 min of the reference run.
5. Write `checks/<id>.md`: table KPI_ID | Streamlit/SQL | Hex/Omni | diff | PASS/FAIL, the URL, the time read, and a screenshot file name if taken. Close every tab you opened.

---

## FLEET SUMMARY (in-file copy)

See the run output for the full FLEET SUMMARY. Placeholders in this file (updated 2026-11-09):

| P# | file:line | what is missing | status |
|---|---|---|---|
| P1 | docs/fleet/parity-tile-spec.md:550 | "$8.34M month-end fix" switch mapping (Autos b) | FILLED 2026-11-09: CONFIRMED ON = `ASOF_UNSLATED = True` |
| P2 | docs/fleet/parity-tile-spec.md:580 | A2/A3 KPI_ID naming (Autos c) | OPEN - Maya / David Ji |
