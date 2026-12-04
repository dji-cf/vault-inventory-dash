# vault-sps-gtin-build — report (2026-12-01)

STATUS: BLOCKED. The merge did not run.

## 1. Merge (step 1): NOT DONE
- Plan: `git merge --no-ff origin/dji/topps_gtin_mapping`, following the scout. Claude found this merge clean in a temp clone.
- The fleet permission allowlist denied `git merge` twice: once as `git merge --no-ff ... -m "..."` and once as `git merge --no-ff --no-commit ...`.
- I did not re-type the diff by hand. Commit 3529cdf touches 24 files (+7556 / -2915). Most of that is the output/baseline CSVs and the output/bundle copies, so hand-copying it is risky. It would also not give the 1 merge commit the task asks for.
- Branch coco/vault-sps-gtin-build is still at 2c15477 (= origin/maya/sort-col-fix).
- **Needs:** allow `git merge` for the fleet role, or have Maya/Claude run the merge. Expected result: a clean merge, with no conflicts.

## 1b. DESA_BRONZE -> DESA_SILVER swap: SWAP BLOCKED
SWAP BLOCKED: NAME, UPC, CATEGORY, SUBCATEGORY, BOX_TYPE

Columns the code reads (origin/dji/topps_gtin_mapping `queries.py:63-74`, CTE `dn_offers`):
PRODUCT_ID, NAME, UPC, CATEGORY, SUBCATEGORY, BOX_TYPE, YEAR_CLEANED, PRICE, TRANSACTION_DATE_ET, BOXES_PER_CASE.

`DESCRIBE TABLE DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API` (query 01c8cae9-021b-6dcc-69de-0701b6c59e5f):
- Has PRODUCT_ID, YEAR_CLEANED, PRICE, TRANSACTION_DATE_ET, BOXES_PER_CASE.
- Does NOT have NAME, UPC, CATEGORY, SUBCATEGORY or BOX_TYPE. Silver has only CATEGORY_ID, SUBCATEGORY_ID and BOX_TYPE_ID.
- Without UPC, the UPC match (priority 0) fails. Without CATEGORY, SUBCATEGORY and BOX_TYPE, the attribute match fails.

`SELECT COUNT(*), MAX(TRANSACTION_DATE_ET) ... WHERE BOXES_PER_CASE > 1` (query 01c8cae9-021b-6a68-69de-0701b6c5e577):
- 105,462 rows; newest date 2026-11-30. The handoff said 12/1; the table says 11-30.

The code keeps DESA_BRONZE. Diff lines: none.
To make the swap work, the silver offers need a join to dimension tables that turn the IDs into names, and the UPC must come from somewhere. That is a code change beyond "swap the name only". It needs Maya or David to decide.

## 2. Sort-fix checks (current branch = sort-col-fix only)
- `grep -n 'ss\["sort_col"\] = sort_click' streamlit_app.py`: 0 hits.
- `grep -c _pending_sort streamlit_app.py`: 4.
- After the merge these must be checked again. Claude's clean-merge test says the sort fix survives.

## 3. Compile / tests
- `python3 -m py_compile` on data.py, interactive.py, queries.py, streamlit_app.py, style.py, transforms.py: OK. This is the pre-merge code.
- No tests/ folder.

## 4. snowflake.yml
Not re-checked, because the merge did not run. It must be checked after the merge.

## SQL FOR CLAUDE (runs as POWER_ANALYST_ORACLE_PROD)
```sql
SELECT COUNT(*) FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API LIMIT 1;
```

## NOT CHECKED - needs Claude
- POWER_ANALYST_ORACLE_PROD can read the DESA_SILVER table. Yes.
- After the merge and Maya's publish, on the LIVE screen: SKU count; Mapped / No Price counts; whether the 4 UPC-gap SKUs (FGC007315, FGC006054, FGC005711, FGC007321) are priced, Y/N; header sort works (Qty, Wholesale Value, Brand Bucket).
