# Vault price-rule switch

STATUS: CODE CHANGE behind one switch. Default = today's rule. **The rule itself is
PENDING - Maya / Marisa Kaplan / James Dillon** (not picked yet).
Proof for the options: `docs/fleet/vault-price-rule-scout-report.md` on branch
`coco/vault-price-rule-scout` (rule table, R0 / R5 / R9). Base: `coco/vault-asof-snapshot` (38aad59).

## What changed

| file:line | change |
|---|---|
| `queries.py:49-58` | `PRICE_RULE = "avg_all_time"` with the PENDING comment and the 3 options. |
| `queries.py:60-68` | `_CASE_PRICE_EXPR`: one SQL expression per rule (the one place the rule lives). |
| `queries.py:70-75` | `PRICE_RULE_LABELS`: on-screen labels. |
| `queries.py:120, 140, 160` | The 3 year tiers of `dn_prices` now read `{case_price_expr} AS case_price` instead of `AVG(o.TRANSACTION_PRICE) AS case_price`. Nothing else in the tiers changed (joins, `UOM = 'case'`, `COUNT(*)` listing count, `MAX(TRANSACTION_DATE)`). |
| `queries.py:327-329` | `inventory_sql()` substitutes the expression for `PRICE_RULE`. |
| `style.py:33` | `import queries`. |
| `style.py:854-856` | Current Market Value subtitle: `Dealernet basis · N priced SKUs · price rule: <label>`. |

Not changed: `dn_prices_deduped` tie-break (`year_priority ASC, dn_listing_count DESC`), the 0.8
wholesale factor, the No Price / 28-SKU logic, the bundle copy (see below).

| `PRICE_RULE` | label | case_price per tier |
|---|---|---|
| `avg_all_time` (default, R0) | all-time average | `AVG(o.TRANSACTION_PRICE)` |
| `latest_listing` (R5) | latest listing | `MAX_BY(o.TRANSACTION_PRICE, o.TRANSACTION_DATE)` |
| `latest_for_sale_fb` (R9 + R0 fallback) | latest For Sale | `COALESCE(MAX_BY(IFF(type='For Sale', price, NULL), IFF(type='For Sale', date, NULL)), AVG(price))` |

Because there is no new WHERE filter, the listing count and therefore the year tier picked per SKU
are the same under every rule (scout's "app tier" variant). Only the price changes.

## SQL proof (read-only, Live = `END_DATE = '4712-12-31'`, run 2026-11-09)

Query id `01c84da0-031a-6d2e-69de-0701a57b00a3` computes all 3 rules side by side with the
same joins / tiers / tie-break as `queries.py`. Query id `01c84da0-031a-6d2f-69de-0701a57aae87`
is the R0-only run; its total ($73,160,142.60, 262 SKUs, 201 priced) equals the combined run.

| rule | Marisa's 210 SKUs (182 priced) | all 262 Live SKUs (201 priced) |
|---|---|---|
| avg_all_time (today) | $69,354,068 | $73,160,143 |
| latest_listing | $91,422,015 | $95,083,205 |
| latest_for_sale_fb | $90,601,720 | $94,312,683 |

R0 vs scout baseline ($69,402,688, 11,651 cases): today $69,354,068 on 11,646 cases (-$48,620).
DEALERNET_ORDERS has not changed since the scout (99,445 case rows = 66,129 + 33,316, latest
listing 2026-11-01 16:00 PT, 0 rows on/after 2026-11-02; query id `01c84da0-031a-7a09-69de-0701a57ad75f`),
so prices are identical and the drift is vault quantity movement (-5 cases) since 11/06.
The R5 / R9 210-SKU totals are close to the scout's ($91.5M / $90.7M), which used Marisa's cases.

Self-check 2026-11-09: re-run gave the same 3 full-set totals (query id
`01c84da1-031a-6d2e-69de-0701a57b035f`; 201 priced under every rule, so the no-price count does not
change). Limit: the proof query is an equivalent rewrite (tiers via CROSS JOIN, not the 3-branch
UNION ALL); the literal rendered app SQL was not run. The rendered default SQL equals the old
`HEAD:queries.py` SQL after whitespace normalisation (python string compare, no app import).

## How to switch

Edit `queries.py:58`, e.g. `PRICE_RULE = "latest_listing"`, redeploy. The card subtitle shows the
active rule. An unknown value raises `KeyError` in `inventory_sql()` (fails loud, not silently).

## Bundle copy

`git log -- output/bundle/streamlit/vault_inventory_dash/` shows only f8557b9 / 53b8fcd / 6844b9e;
none of the coco/* commits touch it, and its `data.py` still uses `queries.INVENTORY_SQL` (no
as-of). It is not kept in sync, so it was **not** edited.
