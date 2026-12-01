# Scout: DealerNet API build fails on deploy (TOPPS_DATA_PROD grant) - 2026-11-30

For: Maya Iwabuchi (takes over from David Ji). Demo asker: Dan Chen (Wed 12/2).
Built by CoCo, connection `fleet`, read-only SQL. Base: `coco/vault-asof-snapshot` (38aad59). REPORT ONLY - no code changed.

PENDING = "PENDING" (one marker for this file; grep `PENDING`).
Labels: **CONFIRMED** = a query below shows it. **LIKELY** = strong evidence, not proven. **NOT CHECKED - needs Claude** = I cannot see it from here.

Identity for every query below: `SELECT CURRENT_USER(), CURRENT_ROLE()` -> `SVC_ORACLE_CORTEX_CODE`, `SVC_ORACLE_CORTEX_CODE_ROLE` (QID 01c8c3c5-0a1b-6a68-69de-0701b5b9108b).

---

## (a) David's branch found? **N**

- `git -C /Users/miji/Claude-fanatics/vault-inventory-dash branch -a`: local branches are `main`, `miwabuchi`, 16 `coco/*`; remotes `origin/main`, `origin/coco/draft-label-vault`, `origin/coco/vault-asof-snapshot`, `origin/coco/vault-joe-fixes`. **No `dji*` / David branch.**
- **David's branch is not local: Maya must `git fetch` (or David pushes it).**
- SQL: `SHOW STREAMLITS IN SCHEMA ORACLE_DATA_PROD.SANDBOX` -> 0 rows (QID 01c8c3c5-0a1b-68f5-69de-0701b5b8b8bf). `DESCRIBE STREAMLIT ORACLE_DATA_PROD.SANDBOX.VAULT_INVENTORY_DASH` -> "does not exist or not authorized" (QID 01c8c3c5-0a1b-68f5-69de-0701b5b8b8f7).
- **NO ACCESS for role SVC_ORACLE_CORTEX_CODE_ROLE** to any Streamlit object, so I could not find David's app stage or read his `.py` files. Everything below is from F1-F5 plus my own read-only SQL.
- Exact error text on deploy: **NOT CHECKED - needs Claude** (David's Slack DM D0B5BEW4ET0). Deployed app screen: **NOT CHECKED - needs Claude**.

## (b) Table list for the new price path

David's code not seen, so this is: trunk tables + F2 table + API tables + the replacement candidates I found.

| # | Table | Where from | Database | Readable by SVC_ORACLE_CORTEX_CODE_ROLE | Proof (QID) |
|---|---|---|---|---|---|
| 1 | ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V | queries.py:177 | ORACLE_DATA_PROD | Y | DESCRIBE 01c8c3c5-0a1b-68f5-69de-0701b5b8b8fb |
| 2 | EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS (view on DESA_SILVER.PRICING.DEALERNET_MAPPING) | queries.py:97, :117, :137 | EDP_SILVER | Y | DESCRIBE 01c8c3c5-0a1b-684c-69de-0701b5b8c393 |
| 3 | EDP_SILVER.ORDERS.DEALERNET_ORDERS (view on DESA_SILVER.PRICING.DEALERNET_ORDERS) | queries.py:98, :118, :138 | EDP_SILVER | Y | DESCRIBE 01c8c3c5-0a1b-684c-69de-0701b5b8c38f |
| 4 | **TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM** | from F2 | TOPPS_DATA_PROD | **N** ("Schema 'TOPPS_DATA_PROD.STAGING' does not exist or not authorized") | DESCRIBE 01c8c3c5-0a1b-6a68-69de-0701b5b910d3 |
| 5 | DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API | F5 | DESA_SILVER | Y (22 cols; PRODUCT_ID, UOM, TYPE, PRICE; no SKU) | DESCRIBE 01c8c3c5-0a1b-684c-69de-0701b5b8c38b |
| 6 | DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API | found (SHOW TABLES LIKE '%DEALERNET%') | DESA_SILVER | Y (PRODUCT_ID, names, `SKU` = a UPC, `UPCS` array, `FGC` filled on 3 of 13,219) | DESCRIBE 01c8c3c6-0a1b-6a68-69de-0701b5b911c7; fill 01c8c3c6-0a1b-5a00-69de-0701b5b921cb |
| 7 | ORACLE_DATA_PROD.FCT_EGP.EGP_ITEM_RELATIONSHIPS_VL (Oracle GTIN cross-ref) | found (replacement candidate) | ORACLE_DATA_PROD | Y | types 01c8c3c7-0a1b-6a68-69de-0701b5b91317 |
| 8 | ORACLE_DATA_PROD.FCT_EGP.EGP_SYSTEM_ITEMS_VL (Oracle item master: item id -> item number) | found (replacement candidate) | ORACLE_DATA_PROD | Y | cols 01c8c3c7-0a1b-5a00-69de-0701b5b9232f |

Readable by the deploy role POWER_ANALYST_ORACLE_PROD: **NOT CHECKED - needs Claude** for all rows (I cannot assume that role). Row 7 is granted SELECT to database role `SC_R_FCT_EGP` and roles CDEE_READER_PROD / CDEE_USER_PROD (SHOW GRANTS 01c8c3c9-0a1b-6a68-69de-0701b5b918a3); whether POWER_ANALYST_ORACLE_PROD inherits one of these is not proven.

## (c) Replacement for STG_SPS__SUPPLIER_ITEM

**Exact-name search: no candidate.** `SHOW TABLES/VIEWS LIKE '%SUPPLIER_ITEM%' IN ACCOUNT` = 0 / 0 (QIDs 01c8c3c6-0a1b-5a00-69de-0701b5b92077, 01c8c3c6-0a1b-6a68-69de-0701b5b91117). `'%SPS%'` tables/views = 0 / 0 (01c8c3c6-0a1b-6a68-69de-0701b5b9110f, 01c8c3c6-0a1b-6a68-69de-0701b5b9110b). `'%SUPPLIER%'` finds only AP/PO supplier spend objects (ORACLE_DATA_PROD.FUSION.SUPPLIER_SPEND_*_V, FCT_POZ.POZ_SUPPLIER*), no item keys (01c8c3c6-0a1b-684c-69de-0701b5b8c3df, 01c8c3c6-0a1b-6a68-69de-0701b5b9119b). No `_V` / `_V2` view exists for this.

**Why David needs it (LIKELY).** The API tables have no FGC SKU: offers carry only PRODUCT_ID; `DEALERNET_PRODUCTS_API.SKU` is a UPC (sample `887521093007`) and matches 0 Vault SKUs; `FGC` matches 0 (QID 01c8c3c6-0a1b-6a68-69de-0701b5b91247). So a SKU <-> UPC bridge is needed; an SPS Commerce supplier-item table is that kind of table. Its columns are not visible to me, so "same key columns" is **not proven**.

**Candidate replacement (LIKELY, readable today by the fleet role): Oracle GTIN cross-reference.**
Chain: Vault item_key -> `EGP_SYSTEM_ITEMS_VL.ITEMBASEPEOITEMNUMBER` -> `ITEMBASEPEOINVENTORYITEMID` = `EGP_ITEM_RELATIONSHIPS_VL.ITEMRELATIONSHIPBASEPEOINVENTORYITEMID` (type `GTIN_XREF` 4,518 rows, `ITEM_XREF/Barcode` 508) -> `ITEMRELATIONSHIPBASEPEOCROSSREFERENCE` (leading zeros stripped) = flattened `DEALERNET_PRODUCTS_API.UPCS` -> PRODUCT_ID -> offers.

Proof (QID 01c8c3c7-0a1b-684c-69de-0701b5b8c65b): of 291 current Vault item_keys, **279 have a GTIN**, **217 reach a DealerNet product**; those 217 hold $3,607,990 of $5,407,794 Oracle cost.
With the screen's current-row filter (283 SKUs, QID 01c8c3c7-0a1b-6a68-69de-0701b5b9152b): trunk prices 216; UPC path finds a product for 214 and a For Sale case price for 208; 49 SKUs are priced only by the UPC path, 57 only by the trunk, 18 by neither.

```sql
WITH v AS (SELECT REPLACE(REPLACE(ITEM_NUMBER,'-CSE',''),'-DB','') k, SUM(INVENTORY_VALUE) val FROM ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V WHERE ITEM_NUMBER IS NOT NULL AND END_DATE='4712-12-31' GROUP BY 1),
x AS (SELECT DISTINCT REPLACE(REPLACE(i.ITEMBASEPEOITEMNUMBER,'-CSE',''),'-DB','') k, LTRIM(r.ITEMRELATIONSHIPBASEPEOCROSSREFERENCE,'0') upc
      FROM ORACLE_DATA_PROD.FCT_EGP.EGP_ITEM_RELATIONSHIPS_VL r JOIN ORACLE_DATA_PROD.FCT_EGP.EGP_SYSTEM_ITEMS_VL i ON i.ITEMBASEPEOINVENTORYITEMID=r.ITEMRELATIONSHIPBASEPEOINVENTORYITEMID),
p AS (SELECT DISTINCT p.PRODUCT_ID, LTRIM(u.value::STRING,'0') upc FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API p, LATERAL FLATTEN(p.UPCS) u)
SELECT COUNT(*) vault_skus, COUNT_IF(k IN (SELECT k FROM x)) with_gtin,
 COUNT_IF(k IN (SELECT x.k FROM x JOIN p ON p.upc=x.upc)) with_dn_product, SUM(val) val_all,
 SUM(IFF(k IN (SELECT x.k FROM x JOIN p ON p.upc=x.upc), val, 0)) val_dn
FROM v;   -- 291 / 279 / 217 / 5,407,794 / 3,607,989  (01c8c3c7-0a1b-684c-69de-0701b5b8c65b)
```

Caveats: `EGP_ITEM_RELATIONSHIPS_VL` last `_LOADED_AT` = **2026-07-16** (QID 01c8c3c9-0a1b-5a00-69de-0701b5b9293f), so SKUs set up after July have no GTIN (e.g. FGC007315, FGC007173, FGC008569, FGC007625). It is a raw Fusion table, not a `_V` view. Deploy-role access NOT CHECKED. Whether it gives the same mapping as STG_SPS__SUPPLIER_ITEM: PENDING - David Ji: which columns his code reads from STG_SPS__SUPPLIER_ITEM.

**Grant request text (fallback; Maya sends it herself to Shane / Data Eng; I ran no GRANT):**

> Hi Shane - the Vault Inventory Streamlit app (ORACLE_DATA_PROD.SANDBOX.VAULT_INVENTORY_DASH) fails on deploy when it maps SKUs to DealerNet prices, because the app role cannot query TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM. Could you grant:
> - USAGE on database TOPPS_DATA_PROD
> - USAGE on schema TOPPS_DATA_PROD.STAGING
> - SELECT on table TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM
>
> to roles POWER_ANALYST_ORACLE_PROD (Streamlit app owner / deploy role) and SVC_ORACLE_CORTEX_CODE_ROLE (our read-only Cortex Code service role)? Read only, no write needed. If there is a supported view of this table in ORACLE_DATA_PROD / EDP_SILVER we would rather use that. Thanks - Maya

## (d) The "2 missing SKU mappings (~$3M)": answered by David - 4 SKUs, $1,708,711 (updated 2026-12-01; old candidates kept below)

Query (current rows, same filter as queries.py:163-189, Live), SKUs with no trunk price, sorted by UPC-path DealerNet basis then cost (QID 01c8c3c8-0a1b-6a68-69de-0701b5b9160b). Not one pair reaches $3M at cost (largest unmapped cost is $171,713), so the $3M must be a DealerNet basis (qty x case price) (updated 2026-12-01: replaced by David's answer below, 4 SKUs / $1,708,711 wholesale). Top by size:

| SKU | Name (Oracle) | Box | Cases | Cost $ | DN basis $ | In DEALERNET_SKU_MAPPINGS? | Closest DealerNet product | Why the join fails |
|---|---|---|---|---|---|---|---|---|
| **FGC007315** | 2026 NFL - Chrome | Value Box | 800 | 171,713 | ~1,660,000 (800 x $2,075, LIKELY) | No | Football / Topps Chrome / Blaster v1 / 2026 ("2026 Topps Chrome Football Blaster v1 SEALED BOX ONLY", PRODUCT_ID 13763, median For Sale case $2,075, 9 rows) | No mapping row; no GTIN in Oracle xref (loaded before SKU existed) |
| **FGC006473** | 2025/2026 NBA - Chrome | Value Box | 168 | 24,709 | ~349,440 (168 x $2,080, LIKELY) | No | Basketball / Topps NBA Chrome / Blaster v1 / 25/6 (PRODUCT_ID 12230, $2,080, 105 rows) | No mapping row; its GTINs (05053307078925, 15053307081878) are not in DN UPCS |
| FGC005116 | NCAA - Basketball / Football - Inception | Hobby | 200 | 19,600 | none - no valid DN case price (David 2026-12-01: No listing, R2/R3/R6) (updated 2026-12-01) | No | not found by name | No mapping row; GTIN 00887521116881 not in DN UPCS |
| FGC007173 | 2026 WWE - Royalty | Hobby | 50 | 30,972 | none - only the 2025 product is listed (David 2026-12-01: R1/R3/R6) (updated 2026-12-01) | No | not checked | No mapping row; no GTIN |
| FGC007191 | 2025 Marvel - Studios Chrome | Sapphire | 29 | 22,530 | 226,055 | No | Entertainment / Topps Marvel Comic Chrome Sapphire / Hobby / 2025 | No mapping row (UPC path finds it) |
| F24MCVM01 | Topps Victor Wembanyama 2023-24 Online Excl. | - | 14 | 7,873 | 133,000 | No | Basketball / Topps Mercury: Victor Wembanyama / Hobby / 23/4 | Not an FGC SKU (mapping view keeps only `FGC%`) |

Queries: GTIN / DN name check 01c8c3c8-0a1b-684c-69de-0701b5b8c97b; case prices 01c8c3c8-0a1b-5a00-69de-0701b5b92797.
Best LIKELY guess: FGC007315 + FGC006473 = ~$2.0M on the For Sale median; this is short of $3M, so the Notion "2 SKUs ~ $3M" may use another price (Wanted bids, a different window) or another pair. (Guess replaced by David's answer 2026-12-01.)

**Answer (updated 2026-12-01):** David Ji (Slack DM D0B5BEW4ET0, 2026-12-01 10:44 ET, section 5 "THE $1.71M WHOLESALE VALUE GAP") says the gap is **4 SKUs, $1,708,711 wholesale value**, not 2 SKUs and not $3M. The old build (TOPPS_DATA_PROD) found a UPC match for these 4; the Oracle GTIN build misses all 4:

| SKU | Wholesale value $ | Reason (David) |
|---|---|---|
| FGC007315 | 1,376,640 | R1 - Oracle has no GTIN (FCT_EGP stopped loading 2026-07-16) |
| FGC006054 | 170,300 | R2 - Oracle GTIN differs from the DealerNet UPC |
| FGC005711 | 152,747 | R2 - Oracle GTIN differs from the DealerNet UPC |
| FGC007321 | 9,024 | R1 - Oracle has no GTIN |
| **Total** | **1,708,711** | |

The earlier LIKELY pair was half right: FGC007315 yes; FGC006473 no (David lists it as priceable, DN product 12230, not in the UPC gap).
Two sources for FGC007315, both shown (updated 2026-12-01): my estimate is gross, 800 x $2,075 = ~$1,660,000 (For Sale median, QID 01c8c3c8-0a1b-5a00-69de-0701b5b92797). David's figure is wholesale, $1,376,640. Wholesale = 0.8 x gross (queries.py:239), so David's figure means $1,720,800 gross = $2,151 / case. The two rules give different case prices. David's price rule is not seen, so I do not pick one.
R2 SKUs (FGC006054, FGC005711) have a GTIN at another package level (per David); R1 SKUs (FGC007315, FGC007321) have no GTIN after 2026-07-16. So only the TOPPS_DATA_PROD SPS path finds them.

## (e) Name drift: fixed / remaining

**David's approach (evidence F3 only, code not seen):** FGC006721 is fixed (Box `Jumbo`, $17,743/case); the 5 UEFA SKUs FGC005626, FGC005638, FGC005712, FGC005711, FGC005122 are still No Price. His app: 222 Mapped / 24 No Price. Exact fixed count of the 35 in his build: PENDING - David Ji (or Claude from the app screen).

**Proposed smallest rule** (on the DEALERNET_PRODUCTS_API side, before joining to DEALERNET_SKU_MAPPINGS names):
- `BOX_TYPE`: `TRIM(REGEXP_REPLACE(BOX_TYPE, '\\s+v[0-9]+$', ''))` (strips ` v1` / ` v2`)
- `CATEGORY` (and SUBCATEGORY): `REPLACE(x, ' (split year)', '')`

Result on the 35 SKUs from F5 (QID 01c8c3c8-0a1b-6a68-69de-0701b5b917cf; trunk join on names + offers `UOM='case'`, year = mapping year, -1 or -2):

| Rule | SKUs fixed (of 35) |
|---|---|
| none (base) | 0 |
| box-type ` vN` strip only | 17 |
| ` (split year)` strip only | 7 |
| **both** | **25** |
| **remaining** | **10** |

Remaining 10 (all Soccer): FGC007022, FGC006116, FGC005638, FGC005626, FGC005122, FGC005712, FGC006117, FGC005627, FGC005711, FGC005625 (mapping keys: QID 01c8c3c8-0a1b-68f5-69de-0701b5b941fb).
- FGC007022: API calls it `Soccer (single year)`; adding `' (single year)'` to the strip LIKELY fixes it (product found; offer year not checked) -> LIKELY 26 / 9.
- The other 9 (incl. all 5 UEFA No Price SKUs in David's app - consistent with F3) need a **subcategory crosswalk**, not a string rule. API renamed them (QID 01c8c3c8-0a1b-684c-69de-0701b5b8caef), LIKELY: `Topps Museum Champions League` -> `Topps UEFA Museum`; `Topps UEFA Club Competitions Chrome` / `Topps Chrome Champions League UEFA` -> `Topps UEFA Chrome`; `Topps Stadium Club Chrome UEFA Champions League` -> `Topps UEFA Stadium Chrome`; `Topps Chrome UEFA Sapphire` -> `Topps UEFA Chrome Sapphire`; `Topps Dynasty UEFA Club Competitions` -> `Topps UEFA Dynasty`; box `HTA Jumbo` / `Jumbos/HTA` -> `Hobby Jumbo v1`. PENDING - David Ji / Marisa Kaplan: confirm crosswalk.
- Alternative that avoids names entirely: the UPC path in (c).

```sql
-- rule test (01c8c3c8-0a1b-6a68-69de-0701b5b917cf), abridged
p AS (SELECT PRODUCT_ID, CATEGORY c0, TRIM(SUBCATEGORY) sc0, TRIM(BOX_TYPE) bt0,
        REPLACE(CATEGORY,' (split year)','') c1, TRIM(REPLACE(SUBCATEGORY,' (split year)','')) sc1,
        TRIM(REGEXP_REPLACE(BOX_TYPE,'\\s+v[0-9]+$','')) bt1
      FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API)
-- join EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m on m.CATEGORY=p.c1 AND TRIM(m.SUBCATEGORY)=p.sc1 AND TRIM(m.BOX_TYPE)=p.bt1
-- then DEALERNET_OFFER_HISTORY_API o on PRODUCT_ID, UOM='case', o.YEAR_CLEANED BETWEEN m.YEAR_CLEANED-2 AND m.YEAR_CLEANED
```

## (f) Status for Dan and David (5 lines)

1. David's DealerNet build is not in our repo yet (no branch locally) - David, please push it so Maya can take it over before 12/2.
2. Deploy fails because the app role cannot read TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM; no copy exists in ORACLE_DATA_PROD / EDP_SILVER / DESA_SILVER. Grant request is drafted for Shane.
3. Possible no-grant fix: Oracle's own GTIN cross-ref (ORACLE_DATA_PROD.FCT_EGP) links 217 of 291 Vault SKUs to DealerNet products by UPC - but it was last loaded in July, so new SKUs are missing.
4. Name drift: stripping " v1/v2" and " (split year)" restores 25 of the 35 lost SKUs; the 10 left are all Soccer/UEFA with renamed subcategories (needs a small crosswalk).
5. (updated 2026-12-01) Per David, the UPC gap is 4 SKUs, $1,708,711 wholesale (FGC007315, FGC006054, FGC005711, FGC007321), not 2 SKUs / $3M; the old TOPPS_DATA_PROD build matched all 4 by UPC.

---

## FLEET SUMMARY

- Files changed: `docs/fleet/vault-dealernet-deploy-fix-scout.md` (new). No other file.
- Did: checked branches (no David branch); tried Streamlit SHOW/DESCRIBE (no access); described all trunk/API tables; confirmed no read on TOPPS_DATA_PROD.STAGING; searched account for SUPPLIER_ITEM / SPS / SUPPLIER / DEALERNET / UPC / GTIN objects; found and proved an Oracle GTIN -> DealerNet UPC path; drafted the grant text; listed unmapped SKUs by value; tested a name-drift rule on the 35 SKUs (25 fixed, 10 left).
- Could not: read David's code or app stage (no branch; no Streamlit privilege); see STG_SPS__SUPPLIER_ITEM columns; check deploy-role grants; get the exact error text. (updated 2026-12-01: the ~$3M SKUs and the P2 prices are now filled from David's Slack DM 2026-12-01 10:44 ET.)

PLACEHOLDERS

| P# | file:line | what is missing | text shown | who can answer |
|---|---|---|---|---|
| P1 | docs/fleet/vault-dealernet-deploy-fix-scout.md:61 | columns David reads from STG_SPS__SUPPLIER_ITEM | PENDING - David Ji: which columns ... | David Ji |
| P2 | docs/fleet/vault-dealernet-deploy-fix-scout.md:80-81 (FGC005116 / FGC007173) | DealerNet case price | FILLED (updated 2026-12-01; source: David Ji Slack DM 2026-12-01 10:44 ET) | David Ji |
| P3 | docs/fleet/vault-dealernet-deploy-fix-scout.md:86-100 | the 2 SKU numbers (~$3M) | FILLED: 4 SKUs, $1,708,711 (updated 2026-12-01; source: David Ji Slack DM 2026-12-01 10:44 ET) | David Ji |
| P4 | docs/fleet/vault-dealernet-deploy-fix-scout.md:104 | fixed count of the 35 in his build | PENDING - David Ji (or Claude from the app screen) | David Ji / Claude |
| P5 | docs/fleet/vault-dealernet-deploy-fix-scout.md:122 | UEFA subcategory crosswalk | PENDING - David Ji / Marisa Kaplan: confirm crosswalk | David Ji / Marisa Kaplan |

STATUS: SUCCESS
