# Plan: Split -CSE and -DB into separate SKUs

## Context
- [queries.py](queries.py) `vault` CTE (lines 169-196) groups on `REPLACE(REPLACE(ITEM_NUMBER,'-CSE',''),'-DB','')`. That puts a product's case and display box on one row, and `SUM(qty)` adds boxes to cases.
- A `-DB` row is measured in **boxes**. DB `UNIT_COST` x `BOX_P_CASE` equals the CSE unit cost exactly ($9.291 x 20 = $185.82; $188.60 x 8 = $1,508.79). So the three live DB rows (FGC006078-DB, FGC006466-DB, FGC006035-DB) are each valued today as if every box were a case.
- Dealernet mappings use the bare SKU only (923 bare, 0 suffixed), so joining on `item_key` still works and both rows get the same case price, year tier and sparkline.
- Downstream code (row keys in `style.py`, SKU counts in `transforms.py`, the selection in `streamlit_app.py`) keys on `item_number`, which will now be unique. The sparkline keeps mapping by `item_key`, which is correct because it's a case-price trend.
- `tx.fmtq` rounds to a whole number, so a 0.45-case DB row would show as "0".
- Decisions (from you): DB quantity shown as **case-equivalent** (boxes / boxes per case); DB price = **DN case price / boxes per case**. Because quantity is converted to cases, the existing `qty x case_price` value formulas give exactly that box price, so the market/wholesale/profit/margin SQL needs no change.
- Plain item numbers (no suffix) keep the `qty > 0` rule. FGC005934 has a plain row with 0 qty, so it stays excluded.

## Implementation steps
1. **`queries.py` `vault` CTE**: group by `ITEM_NUMBER` instead of the stripped key. Keep `item_key` as the stripped value (it's used for the DN join and the sparkline), and add `uom` (`'Box'` for `%-DB`, otherwise `'Case'`). Convert DB rows to cases:
   - `quantity_cases = SUM(qty) / NULLIF(MAX(BOX_P_CASE),0)` for DB rows (fall back to the raw qty if BOX_P_CASE is null or 0), raw `SUM(qty)` for the rest.
   - `unit_cost_per_case = MAX(UNIT_COST) * MAX(BOX_P_CASE)` for DB rows (same fallback), otherwise unchanged.
   - `inventory_value` stays `SUM(INVENTORY_VALUE)` (it's in dollars and already correct).
   - Use `MAX(...)` on the descriptive columns as before; with one item number per group these are just the row's values.
   - Add `v.uom` to the final SELECT. The `ON v.item_key = dp.sku` join stays.
2. **`queries.py` docstring**: replace the "one row per item_key... collapse into one SKU" bullet with: one row per `ITEM_NUMBER`; DB rows are boxes converted to case-equivalents; priced at case price / boxes per case through the shared case match.
3. **`data.py`**: add `uom` to `_TEXT_COLS`, and change the `load_inventory` docstring to "one row per item_number".
4. **`transforms.py`**: make `fmtq` show up to 2 decimals for non-integer values (`1.25`, `0.45`) and keep whole numbers as they are (`1,234`). Add `("uom", "UOM")` to the export column list next to Item Number. Update the `-CSE / -DB` docstrings near lines 453-464 if they mention merging.
5. **`style.py`**: add a narrow "UOM" text column after Item Number in the table column list (~line 1245), and a UOM cell in the detail panel (~line 1400). Optionally add a caption on DB rows saying the quantity is box-converted.
6. **`streamlit_app.py`** (~line 214): update the `-CSE` / `-DB` caption so it says they're separate SKUs and DB quantities are case-equivalent.
7. Leave `output/bundle/` alone. It's a generated deploy artifact.

## Verification
- Read-only SQL: run `inventory_sql()` and check 286 rows (283 + 3), that `item_number` is unique, and that FGC006466 shows a CSE row with 52 cases and a DB row with 1.25 cases (unit cost $1,508.79, inventory value $1,885.99).
- Check FGC006035-DB: 0.5 cases, market value about $1,638.84 (0.5 x $3,277.68), down from about $16.4K.
- Compare total `inventory_value` before and after: it should be unchanged. Total market value should drop only by the DB over-count.
- Open the local app (:8501) and use browser_evaluate on the shadowRoot table to confirm the DB rows render separately, the qty shows `1.25`, the UOM column shows "Box", and the sparkline still appears on both rows of FGC006466.

## Critical Files
- [queries.py](queries.py) - `vault` CTE grain, DB conversion, `uom` column
- [transforms.py](transforms.py) - `fmtq` decimals, export columns
- [style.py](style.py) - UOM table column and detail panel
- [data.py](data.py) - text column list and docstring
- [streamlit_app.py](streamlit_app.py) - caption text
