# Plan: Switch the UPC Match source to Oracle GTINs

## Why
The deployed app runs as `POWER_ANALYST_ORACLE_PROD` alone, with no secondary roles. That role can't read `TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM`. The current UPC Match therefore only works locally, through `OPG_SNOWFLAKEPROD-DEFAULT`. Oracle keeps the same codes as GTINs in `ORACLE_DATA_PROD`, which the role can already read (checked with `EXPLAIN_PRIVILEGES ... for_role`).

## New source
- `ORACLE_DATA_PROD.FCT_EGP.EGP_ITEM_RELATIONSHIPS_VL`
  - Use rows where `ITEMRELATIONSHIPBASEPEOITEMRELATIONSHIPTYPE IN ('GTIN_XREF','ITEM_XREF')`.
  - The code is `ITEMRELATIONSHIPBASEPEOCROSSREFERENCE`, a 14-digit GTIN (`00` + UPC-12).
- `ORACLE_DATA_PROD.FCT_EGP.EGP_SYSTEM_ITEMS_VL`
  - Joins `ITEMBASEPEOINVENTORYITEMID` to `ITEMBASEPEOITEMNUMBER`.
  - Strip `-CSE` / `-DB` from the item number to get the base SKU (`item_key`).
- Join rule: `LTRIM(gtin,'0') = LTRIM(dealernet_upc,'0')`.
  - Zero-stripping on both sides also covers the EAN-13 / GTIN-14 codes, e.g. `05053307…` and `15053307…`.
- Use `DISTINCT` throughout.
  - The view holds 5,026 rows for 4,635 relationship ids, i.e. reloads.
  - It has 0 end-dated rows and an empty status code, so no active-date filter is needed.

## Expected result
From a dry run as the owner role, with secondary roles off and no files changed, Live:

| | Staging UPCs (current local) | Oracle GTINs |
| --- | --- | --- |
| Mapped | 259 (233 UPC / 26 attribute) | 257 (208 UPC / 49 attribute) |
| Market value | $79.0M | $76.4M |

Movement compared with the staging version:
- 4 SKUs lose their price and 2 gain one.
- 2 SKUs reprice by more than 5%:
  - `FGC005551` NBA Chrome Hobby: $5.4k → $1.5k. Oracle stores a neighbouring UPC, so the SKU falls back to the attribute match.
  - `FGC006879-CSE` 2026 F1 Chrome: $11.4k → $3.0k. Oracle's GTIN maps it to Dealernet product 13553; staging maps it to 13753.
- Invariants should hold: rows, SKUs, cases and valuation unchanged.

## Risk to flag: the Oracle item feed has stopped loading
Both `FCT_EGP` views were last loaded **2026-07-16** (last relationship created 2026-07-15).
- Items set up after that have no GTIN. Of 288 Live vault keys, 278 have a GTIN.
- The 10 without one: `FGC006583 FGC007022 FGC007049 FGC007283 FGC007286 FGC007287 FGC007288 FGC007315 FGC007321 FGC008569`.
- These include `FGC007315` (2026 NFL Chrome Value Box, about $1.7M of market value under the staging version).

This is the main reason the result is $76.4M rather than $79.0M. It will get worse as new products land, until whoever owns the `FCT_EGP` pipeline fixes it. It goes in the README as a known caveat and in the summary to you.

## Changes

### 1. `queries.py`
- In `_DN_CTES` → `dn_sku_product`, priority 0, replace the `TOPPS_DATA_PROD...STG_SPS__SUPPLIER_ITEM x` subquery with an Oracle GTIN subquery. It returns `BASE_SKU` and the zero-stripped `g`.
  - Join `dn_product_upc pu ON x.g = LTRIM(pu.upc,'0')`.
  - The `0 AS year_priority` tier and the `'UPC Match'` label stay.
- `dn_product_upc` and the `UPC` column in `dn_offers` stay as they are.
- Update the module docstring bullet: Oracle GTIN source, `00`/zero normalisation, and why staging is not used (the owner role can't read it).

### 2. `snowflake.yml`
- Fix the source-list comment: replace `TOPPS_DATA_PROD.STAGING` with `ORACLE_DATA_PROD.FCT_EGP`.
- Add a note: check new sources with `EXPLAIN_PRIVILEGES(..., for_role => 'POWER_ANALYST_ORACLE_PROD')`, because a local run can pass through secondary roles.

### 3. `README.md`
- Dealernet section, step 1 "By UPC": name the Oracle tables and the GTIN normalisation.
- Caveat 6 (unpriced SKUs): restate the count, and add the `FCT_EGP` staleness, with the 10 keys missing a GTIN and the `FGC005551` neighbouring-UPC case.
- Reference figures: refresh them from the new baseline, mark it as the reference, and list the earlier baselines beside it.
- Update the "Mapped can move when…" line to say a GTIN appears in the Oracle item master.

### 4. `style.py`
- No change. `TIP_DN_PRICE` already says "matched … by UPC, else by the Dealernet SKU mapping", which stays true.

## Verification
1. **Privileges:** `EXPLAIN_PRIVILEGES(..., for_role => 'POWER_ANALYST_ORACLE_PROD')` on both new views should return `{"authorized": true}`.
2. **Run as the deployed app runs:** a Python session with `USE ROLE POWER_ANALYST_ORACLE_PROD; USE SECONDARY ROLES NONE`. Execute `inventory_sql()`, `inventory_sql(2026-10-31)` and `dn_price_history_sql()`. All three must succeed.
3. **Baseline:** `/tmp/dn_baseline.py 2026-11-24_oracle_gtin 2026-10-31`. Diff it against `output/baseline/2026-11-23_offer_api/`:
   - Invariants identical (rows, SKUs, products, brands, box types, cases, valuation).
   - Every SKU that gains a price, loses one or moves more than 5% gets a cause: neighbouring UPC, missing GTIN, or a different Dealernet product.
   - For `FGC006879-CSE`, compare the names of Dealernet products 13553 and 13753 against the vault product, and report which match looks correct. Not fixed in this change.
   - Check that none of the 10 GTINs mapped to more than one Oracle item cause a vault SKU to fan out.
4. **Local app:** restart the server (kill the PID, run `run_local.sh`), then check the table in the browser via shadowRoot. A `UPC Match` row should render with a price and sparkline.
5. **Deploy:** run `snow streamlit deploy vault_inventory_dash --replace --role POWER_ANALYST_ORACLE_PROD`, then confirm with you that the deployed app is updated.
6. **Live check:** read `snow://streamlit/ORACLE_DATA_PROD.SANDBOX.VAULT_INVENTORY_DASH/versions/live/queries.py`. It should contain no `TOPPS_DATA_PROD` and should contain `EGP_ITEM_RELATIONSHIPS_VL`. Then you open the app and confirm it loads.

## Not in scope
- Requesting the `TOPPS_DATA_PROD` grant. I can draft it separately; adding staging UPCs back alongside Oracle's would recover `FGC005551`.
- Fixing the stalled `FCT_EGP` load. That belongs to its pipeline owner.
- Committing. Changes stay uncommitted until you ask.
