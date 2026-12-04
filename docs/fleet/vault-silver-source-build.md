# vault-silver-source-build (2026-12-04)

Base: adec9e9 (LIVE). Not deployed. Only queries.py, README.md and this doc changed.

## Change
- `_DN_CTES.dn_offers` now reads `DESA_SILVER...DEALERNET_OFFER_HISTORY_API o JOIN
  DESA_SILVER...DEALERNET_PRODUCTS_API p ON PRODUCT_ID`. NAME, CATEGORY, SUBCATEGORY and BOX_TYPE
  come from products. YEAR_CLEANED, PRICE and TRANSACTION_DATE_ET come from the offer row.
  The query still keeps only `BOXES_PER_CASE > 1` and still strips ' v1' and '(split year)'.
- `dn_product_upc` uses `LATERAL FLATTEN(UPCS)` UNION `LATERAL FLATTEN(UPC_DETAILS):upc`. It removes dashes, trims, and matches ANY UPC (Mary, 2026-12-03).
- Tiers 0-3, the dedupe, the price rule, the 0.8 factor and the KPI basis are unchanged.
  `DN_PRICE_HISTORY_SQL` reuses `_DN_CTES`, so the sparkline gets the same source and product.
- Docstring updated with the new source and Mary's dates (Slack 2026-11-25, email 2026-12-03).

## UPC_DETAILS check (read-only SQL, 2026-12-04)
- UPC_DETAILS holds **10** (PRODUCT_ID, UPC) pairs that are not in UPCS. These are now included.
- No UPC element contains a comma. PRODUCTS_API has 0 duplicate PRODUCT_IDs, so the join cannot fan out.

## Grep proof
`grep -rn DESA_BRONZE --include=*.py .` returns no matches. Non-.py files that still mention it:
`snowflake.yml:29` (a deploy-config comment; left alone because the task is scoped to .py/docs)
and `docs/fleet/vault-sps-gtin-build.md` (a historical report).

## VERIFY: NOT DONE

> The app role, `POWER_ANALYST_ORACLE_PROD`, has access; only the fleet role does not.

The fleet role `SVC_ORACLE_CORTEX_CODE_ROLE` has no access to `TOPPS_DATA_PROD.STAGING`.
That schema holds STG_SPS__SUPPLIER_ITEM, the source for UPC tier 0. The error was:
"Schema 'TOPPS_DATA_PROD.STAGING' does not exist or not authorized". Because of this, the app's
INVENTORY_SQL cannot run under this role, so I could not check the expected 246 / 230 /
~$80.04M against Claude's numbers. I stopped verification as the task instructs.
For the same reason, these lists were not produced:

| item | value |
|---|---|
| SKUs / priced / gross | PENDING - Maya (run with a role that can read TOPPS_DATA_PROD.STAGING): live totals |
| gained SKUs | PENDING - Maya: same |
| lost SKUs | PENDING - Maya: same |
| PRODUCT_ID changes | PENDING - Maya: same (Claude saw FGC006645 12504 -> 13767) |
| top 10 value moves | PENDING - Maya: same |

`python3 -m py_compile` passes on all .py files. Streamlit was not run.
