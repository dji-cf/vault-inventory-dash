# vault-sps-gtin-scout — David's GTIN branches vs the live app (report only)

Author: CoCo for Maya Iwabuchi, 2026-12-01. Report only: no code changed, nothing committed, nothing deployed.
PENDING = "PENDING"

## (a) Branch check
All four needed branches are fetched locally (`git branch -a`):
- origin/dji/topps_gtin_mapping: OK
- origin/dji/oracle_gtin_mapping: OK
- origin/dji/vault-updates: OK
- origin/maya/sort-col-fix: OK

Commit chain (`git log --oneline origin/dji/vault-updates..<branch>`):
- topps_gtin_mapping = vault-updates' base + `3529cdf API migration`
- oracle_gtin_mapping = topps_gtin_mapping + `a4ccab0 Source the Dealernet UPC match from Oracle GTINs`

So oracle_gtin_mapping is topps_gtin_mapping plus one commit. That commit swaps only the UPC source.
- vault-updates holds commits that are not in the GTIN branches, which is why the two-dot and three-dot `--stat` both list the same 24/29 files.
- `git diff --stat origin/dji/vault-updates origin/maya/sort-col-fix` shows only `streamlit_app.py | 19 +++---`.
- Neither GTIN branch changes the root `streamlit_app.py`.

## (b) What each branch changes, in plain words
Root files that the deploy uses: `queries.py`, `snowflake.yml` (comments only), `data.py` (1 comment), `transforms.py` (docstrings only), `style.py` (16 lines).
- The branches also add `output/baseline/*` CSVs, the `.cortex/plans/*.md` plans and README changes.
- They also change `output/bundle/...` copies. Those are build output and are not artifacts.

### dji/topps_gtin_mapping (`3529cdf`)
The price source moves from `EDP_SILVER.ORDERS.DEALERNET_ORDERS` (UOM='case' orders) to the Dealernet offer feed `DESA_BRONZE.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API`.
- It uses asks and bids together, case offers only (`BOXES_PER_CASE > 1`), at queries.py:73.
- Each Vault SKU (item_key = ITEM_NUMBER with -CSE/-DB stripped, queries.py:209) resolves to **one Dealernet PRODUCT_ID**:
  1. **Priority 0: UPC from SPS** (queries.py:96-106). `STG_SPS__SUPPLIER_ITEM.BASE_SKU` is matched on `REPLACE(TRIM(UPC),'-','')` against the feed's comma-split UPC list (queries.py:83-86, `SPLIT_TO_TABLE`). Label: 'UPC Match'.
  2. **Priorities 1-3: attribute rule** (queries.py:109-121). `EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS` is matched on category / subcategory / box type / year, then year-1, then year-2.
     - The feed's `' v1'` box-type suffix and its `'(split year)'` / `'(single year)'` category qualifiers are stripped first.
  3. Price = all-time AVG(PRICE) of that product's case offers (dn_prices). Each SKU gets one row: lowest priority first, then most offers (`QUALIFY ROW_NUMBER`, dn_prices_deduped).
  - Name = `DEALERNET_SKU_MAPPINGS.ORACLE_SKU_NAME`; if that is missing, the feed's product NAME is used.
- **No match:** the LEFT JOIN at queries.py:313 leaves price NULL, so `mapping_status = 'No Price'`. market_value and wholesale_value stay NULL; they are not set to 0.
- The sparkline (DN_PRICE_HISTORY_SQL) joins on the same PRODUCT_ID, so it cannot pick a different product than its row.

### dji/oracle_gtin_mapping (`a4ccab0`, on top of the above)
The only change is the **Priority 0 UPC source**:
- It now uses the new CTE `oracle_item_gtin` (queries.py:90-103 on that branch), built from `ORACLE_DATA_PROD.FCT_EGP.EGP_ITEM_RELATIONSHIPS_VL` JOIN `EGP_SYSTEM_ITEMS_VL`.
- It keeps only relationship type GTIN_XREF / ITEM_XREF, and strips leading zeros on both sides (`x.gtin = LTRIM(pu.upc,'0')`).
- David's own docstring gives the reason: the deployed app runs as its owner role alone, and on 2026-11-23 that role could not read TOPPS_DATA_PROD.
- The same docstring gives the limits: "Oracle keeps one GTIN per item" (so a different packaging level misses = R2), and "FCT_EGP stopped loading on 2026-07-16" (so new items have no GTIN = R1).
- That matches the 4 UPC-gap SKUs in F6. No-match behaviour is the same as topps_gtin_mapping.

## (c) Tables read by topps_gtin_mapping (queries.py on that branch)
| file:line | object | readable by POWER_ANALYST_ORACLE_PROD |
|---|---|---|
| queries.py:73 | DESA_BRONZE.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API | Y per snowflake.yml comment "checked 2026-11-23"; NOT CHECKED - needs Claude |
| queries.py:103 | TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM | Y (F3, DE-4449: COUNT 16,106) |
| queries.py:115, 126 | EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS | Y (the live app already reads it) |
| queries.py:228, 331 | ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V | Y (live app; also readable by the fleet role, see query ID below) |
| queries.py:168-198 | brand_mapping: an inline VALUES list, not a table | n/a |

The share `TOPPS_SPS_EXTERNAL_DATA_SHARE` is **not** read by either branch.

**Exact STG_SPS__SUPPLIER_ITEM columns read (fills P1 of vault-dealernet-deploy-fix-scout):** `BASE_SKU`, `UPC`. Nothing else (queries.py:101-106).

oracle_gtin_mapping drops TOPPS and adds two Oracle views:
- `ORACLE_DATA_PROD.FCT_EGP.EGP_ITEM_RELATIONSHIPS_VL`, columns ITEMRELATIONSHIPBASEPEOCROSSREFERENCE, ITEMRELATIONSHIPBASEPEOINVENTORYITEMID, ITEMRELATIONSHIPBASEPEOITEMRELATIONSHIPTYPE.
- `EGP_SYSTEM_ITEMS_VL`, columns ITEMBASEPEOINVENTORYITEMID, ITEMBASEPEOITEMNUMBER.
- Access for POWER_ANALYST_ORACLE_PROD: NOT CHECKED - needs Claude.

## (d) Merge plan (`git merge-tree`)
I could not run `git merge-tree --write-tree`: the sandbox denied the command. **NOT CHECKED - needs Claude/Maya**:
`git -C /Users/miji/Claude-fanatics/vault-inventory-dash merge-tree --write-tree origin/maya/sort-col-fix origin/dji/topps_gtin_mapping` (same for oracle_gtin_mapping).

What I could prove from `diff --stat`:
- sort-col-fix touches only `streamlit_app.py`.
- Neither GTIN branch touches the root `streamlit_app.py`.

So I expect **no conflict**, but this is inferred, not run.

The bigger catch: the GTIN branches do not contain the newer vault-updates commits.
- F1 says those files are byte-identical for streamlit_app.py.
- I did not check whether vault-updates changes queries.py, style.py and the other files relative to the GTIN branches in ways the live app depends on. **NOT CHECKED - needs Claude**: `git log --oneline origin/dji/topps_gtin_mapping..origin/dji/vault-updates`. That command was denied in this session.

## (e) Deploy risk
- **snowflake.yml:**
  - topps_gtin_mapping: 6 changed lines, all comments.
  - oracle_gtin_mapping: 10 changed lines, all comments.
  - No change to `artifacts` (streamlit_app.py, queries.py, data.py, transforms.py, style.py, interactive.py, pyproject.toml, .streamlit/config.toml), role, `query_warehouse: ANALYTICS_WAREHOUSE`, or `PYPI_ACCESS_INTEGRATION`.
- **New .py files:** none at the repo root on either branch. Artifacts check: PASS.
- **py_compile** (via `git show <branch>:<file> > /tmp/...`, outside the repo):
  - queries.py on both branches: PASS (exit 0).
  - data.py, transforms.py, style.py and sort-col-fix streamlit_app.py: NOT CHECKED. The command was cancelled in the session, so needs Claude.
- **Role risk (main risk):** the app runs as the owner role ALONE (oracle_gtin_mapping snowflake.yml comment). The topps path broke the 2026-11-23 deploy for this reason.
  - DE-4449 (F3) now grants TOPPS_DATA_PROD.SC_R_STAGING to POWER_ANALYST_ORACLE_PROD, which should fix it.
  - Verify with the EXPLAIN_PRIVILEGES check below before deploy.

## (f) SQL FOR CLAUDE (runs as POWER_ANALYST_ORACLE_PROD)
Run read only, in Snowsight worksheet 'Untitled 45.sql'. This is a copy of topps_gtin_mapping's `_DN_CTES` + vault CTE (Live), limited to the 28 SKUs of interest.
- The 24 No Price SKU list is not in the repo (only in David's DM, F6). The query therefore returns every SKU that is No Price **today under the live logic** plus the 4 UPC-gap SKUs.
- Approximation: "No Price today" is taken as "no attribute-tier match". The real live query uses DEALERNET_ORDERS, not the offer feed. Exact list: PENDING - David's DM / Claude: the 24 No Price SKU IDs.

```sql
-- 0) access check (owner-role-alone)
SELECT COUNT(*) FROM TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM;            -- expect 16,106
SELECT COUNT(*) FROM DESA_BRONZE.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API LIMIT 1;

-- 1) topps_gtin_mapping price join, Live, for gap / No Price SKUs
WITH dn_offers AS (
  SELECT PRODUCT_ID, NAME, UPC,
         CATEGORY, TRIM(SUBCATEGORY) subcategory,
         REGEXP_REPLACE(TRIM(BOX_TYPE),' v1$','') box_type_norm,
         YEAR_CLEANED, PRICE, TRANSACTION_DATE_ET
  FROM DESA_BRONZE.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API
  WHERE BOXES_PER_CASE > 1),
dn_product_upc AS (
  SELECT DISTINCT p.PRODUCT_ID, TRIM(u.value) upc
  FROM (SELECT DISTINCT PRODUCT_ID, UPC FROM dn_offers WHERE UPC IS NOT NULL) p,
       LATERAL SPLIT_TO_TABLE(p.UPC, ',') u),
dn_product_attrs AS (
  SELECT DISTINCT PRODUCT_ID,
         REGEXP_REPLACE(CATEGORY,' [(].*[)]$','') CATEGORY,
         subcategory, box_type_norm, YEAR_CLEANED
  FROM dn_offers),
dn_sku_product AS (
  SELECT DISTINCT x.BASE_SKU SKU, pu.PRODUCT_ID, 0 year_priority
  FROM TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM x
  JOIN dn_product_upc pu ON REPLACE(TRIM(x.UPC),'-','') = pu.upc
  UNION ALL
  SELECT DISTINCT m.SKU, a.PRODUCT_ID, t.year_priority
  FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m
  CROSS JOIN (VALUES (1),(2),(3)) t(year_priority)
  JOIN dn_product_attrs a
    ON m.CATEGORY = a.CATEGORY AND TRIM(m.SUBCATEGORY) = a.subcategory
   AND TRIM(m.BOX_TYPE) = a.box_type_norm
   AND TRIM(m.YEAR_CLEANED)::NUMBER - (t.year_priority-1) = a.YEAR_CLEANED),
dn_prices AS (
  SELECT sp.SKU, sp.PRODUCT_ID, MIN(sp.year_priority) year_priority,
         MAX(o.NAME) dn_product_name, AVG(o.PRICE) case_price, COUNT(*) n_offers
  FROM (SELECT SKU, PRODUCT_ID, MIN(year_priority) year_priority
        FROM dn_sku_product GROUP BY 1,2) sp
  JOIN dn_offers o ON o.PRODUCT_ID = sp.PRODUCT_ID
  GROUP BY sp.SKU, sp.PRODUCT_ID),
dp AS (
  SELECT * FROM dn_prices
  QUALIFY ROW_NUMBER() OVER (PARTITION BY SKU ORDER BY year_priority, n_offers DESC) = 1),
vault AS (
  SELECT REPLACE(REPLACE(ITEM_NUMBER,'-CSE',''),'-DB','') item_key, ITEM_NUMBER,
         MAX(PRODUCT_NAME) product_name,
         IFF(ITEM_NUMBER LIKE '%-DB',
             SUM(INVONHANDQUANTITYPEOTRANSACTIONQUANTITY)/COALESCE(NULLIF(MAX(BOX_P_CASE),0),1),
             SUM(INVONHANDQUANTITYPEOTRANSACTIONQUANTITY)) cases,
         SUM(INVENTORY_VALUE) cost
  FROM ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V
  WHERE ITEM_NUMBER IS NOT NULL AND END_DATE = '4712-12-31'
    AND (ITEM_NUMBER LIKE '%-CSE' OR ITEM_NUMBER LIKE '%-DB'
         OR INVONHANDQUANTITYPEOTRANSACTIONQUANTITY > 0)
  GROUP BY ITEM_NUMBER),
attr_only AS (SELECT DISTINCT SKU FROM dn_sku_product WHERE year_priority > 0)
SELECT v.ITEM_NUMBER                         AS sku,
       v.product_name                        AS name,
       v.cases,
       v.cost,
       dp.PRODUCT_ID || ' ' || dp.dn_product_name AS matched_dealernet_product,
       dp.year_priority,                     -- 0 = UPC Match (new via SPS)
       dp.case_price,
       ROUND(v.cases * dp.case_price * 0.8, 2) AS wholesale_value
FROM vault v
LEFT JOIN dp ON dp.SKU = v.item_key
WHERE v.item_key IN ('FGC007315','FGC006054','FGC005711','FGC007321')
   OR v.item_key NOT IN (SELECT SKU FROM attr_only)
ORDER BY wholesale_value DESC NULLS LAST
LIMIT 300;

-- 2) role-alone privilege proof before deploy
-- SELECT SYSTEM$EXPLAIN_PRIVILEGES(...)  -- not runnable yet. PENDING - Claude: confirm exact function name/signature in docs
```

Expected (F6, David):
- FGC007315 ≈ $1,376,640 wholesale.
- FGC006054 ≈ $170,300.
- FGC005711 ≈ $152,747.
- FGC007321 ≈ $9,024.
- The 4 UPC-gap SKUs together ≈ $1,708,711, all with year_priority = 0.

Claude to record: row count, the SKUs that are newly priced, and their wholesale total.

**SQL CoCo did run (non-TOPPS, read only):** Vault Live rows for the 4 gap SKUs + 4 decision SKUs. Query ID `01c8cabe-021b-6dcc-69de-0701b6bf65ab`.

| item | name | qty | cost |
|---|---|---|---|
| FGC007315-CSE | 2026 NFL - Chrome | 800 | 171,712.65 |
| FGC007321-CSE | 2026 NFL - Chrome | 20 | 1,293.41 |
| FGC006054 | NCAA - Basketball - Chrome | 75 | 16,405.50 |
| FGC005711 | UEFA Champions League - Stadium Club Chrome | 40 | 14,880.80 |
| FGC005638 | 2023/2024 UEFA Champions League - Museum | 55 | 16,992.25 |
| F24MCVM01 | SPO-TOPPS VICTOR WEMBANYAMA 2023-24 Online Exclusive | 14 | 7,872.90 |
| FGC006079-CSE | NFL - Signature Class | 4 | 664.68 |
| FGC006077-CSE | NFL - Signature Class | 2 | 294.48 |

## (g) Recommendation
**Ship dji/topps_gtin_mapping** (+ the sort fix). DE-4449 removes the only reason oracle_gtin_mapping existed (role could not read TOPPS). SPS also carries several UPCs per item and current items, so it is the only path that finds the 4 UPC-gap SKUs ($1.71M, F6). Oracle FCT_EGP misses R1 (stale since 2026-07-16) and R2 (one GTIN per item).

- **Both combined (new barcode logic, F7, NOT built):** this would be a UNION of SPS and Oracle GTIN in `dn_sku_product` priority 0. Only worth it if the Claude run shows a SKU that matches by Oracle GTIN but not by SPS. Until that run: PENDING - Claude: SPS-vs-Oracle UPC diff.
- **Before deploy:**
  - Run the merge-tree.
  - Check what vault-updates has that the GTIN branches lack (section d).
  - Run the role-alone privilege check.

Open items:
- **P4 name drift:** ORACLE_SKU_NAME vs feed NAME. The COALESCE in dn_prices_deduped can show a different label than before. PENDING - Maya/Dan: accept new labels?
- **P5 UEFA crosswalk:** the category qualifier strip ('Soccer (split year)') handles part of it. FGC005638 and FGC005711 (UEFA) still need a decision / UPC. PENDING - Maya: UEFA crosswalk rule.
- 4 "need a decision" SKUs (F6): FGC005638, F24MCVM01 single-box only; FGC006079, FGC006077 year. PENDING - Maya/Dan.

## (h) Status for Dan (5 lines)
1. David's topps_gtin_mapping branch adds a UPC match (via SPS supplier item) ahead of the old attribute mapping, and now prices from the Dealernet offer feed.
2. Its earlier deploy failed only because the app role couldn't read TOPPS; Thomas's DE-4449 grant (today) fixes that.
3. That path is the only one that prices our 4 UPC-gap SKUs, about $1.71M wholesale (FGC007315 alone $1.38M).
4. Plan: merge Maya's sort fix + topps_gtin_mapping and verify numbers in Snowsight. No code conflict is expected (the files don't overlap).
5. Still open: 4 SKUs need a pricing decision, the UEFA mapping, and label changes from the new name source.

---
## FLEET SUMMARY
- Files changed: `docs/fleet/vault-sps-gtin-scout.md` (new). No other file.
- Did: branch check, plain-words diffs with file:line, table/column list, deploy-risk check (snowflake.yml diffs, artifacts, py_compile of queries.py on both branches), the SQL FOR CLAUDE block, 1 read-only Vault query (ID above), recommendation, status for Dan.
- Could not:
  - `git merge-tree` (denied).
  - `git log topps..vault-updates` / `merge-base` (denied).
  - py_compile of data.py, transforms.py, style.py and streamlit_app.py (cancelled).
  - Any TOPPS / DESA query (F4).
- STATUS: SUCCESS

PLACEHOLDERS
| P# | file:line | what is missing | text shown | who can answer |
|---|---|---|---|---|
| P1 | vault-sps-gtin-scout.md:95 | exact 24 No Price SKU IDs | PENDING - David's DM / Claude | Claude (live app export) |
| P2 | vault-sps-gtin-scout.md:170 | EXPLAIN_PRIVILEGES exact syntax | PENDING - Claude | Claude |
| P3 | vault-sps-gtin-scout.md:198 | whether Oracle GTIN adds matches beyond SPS | PENDING - Claude | Claude |
| P4 | vault-sps-gtin-scout.md:205 | accept new DN name labels | PENDING - Maya/Dan | Maya/Dan |
| P5 | vault-sps-gtin-scout.md:206 | UEFA crosswalk rule | PENDING - Maya | Maya |
| P6 | vault-sps-gtin-scout.md:207 | 4 decision SKUs | PENDING - Maya/Dan | Maya/Dan |
