# Vault Inventory / Dealernet — inventory dashboard

A Streamlit port of `vault_inventory_dashboard.html`, driven by a single
query that joins the Oracle vault inventory snapshot to Dealernet case prices.
Deploys to Streamlit-in-Snowflake on the container runtime. The app is its own
system of record: changes are validated against its own frozen output (see
*Reference figures*), not against any external report.

The HTML file is kept in the repo as the **design reference** — it is the
authority on layout, colour, column order, and formatting. If the app and the
HTML disagree on how something looks, the HTML is right.

## What it shows

| Section | Content |
|---|---|
| Header | Live-snapshot label, data-pull freshness, SKU / brand / total-value facts, mapping split |
| KPI cards | Products, SKUs, Cases, Inventory Valuation, Wholesale Value (80%), Unrealized Gross Margin |
| Aging composition | Two donuts — cases and inventory value, by aging bucket |
| Inventory & market value by brand | Two sorted bar charts by brand bucket, each with a toggle: Inventory (# of cases / inventory value) and Market (wholesale value / markup ×) |
| Product detail | 15 columns: the product name plus 4 banded groups (Identity, Inventory, Pricing, Margin), sortable, with a footer total row |
| Drill-down | Click any row for the SKU Snapshot: every field the table drops (Dealernet name, street date, brand, pack config, mapping, DN Trades, DN Latest), DN Price and Market Value at both 100% and 80%, and a 36-month price history chart |
| Price history | In the SKU Snapshot: monthly Dealernet case **trade** price over 36 months — the wholesale (80%) line in front, the raw 100% behind it, a dashed unit-cost reference and a per-month trade-count strip. Months with no trades are gaps, never zeros; a month backed by a single trade is drawn as a hollow point |

Filters: a mapping toggle (ALL / MAPPED / NO PRICE), free-text search over
product name and item number, and five dropdowns (brand bucket, aging bucket,
street year, box type, price source). The charts are a second way in: clicking
an aging slice or legend row, or a brand bar, sets that dropdown (clicking it
again clears it). Each chart ignores its own filter, so it keeps showing every
bucket with the pick highlighted while the rest of the page narrows.

## Data model

`queries.py` holds the whole thing — one statement, no bind parameters.

**Grain.** One row per `ITEM_NUMBER`, so a product's `-CSE` (case) and `-DB`
(display box) are separate SKUs. `item_key` is `ITEM_NUMBER` with that suffix
stripped; both rows share one Dealernet price and sparkline through it.

**Inventory is a snapshot; price is a time series.**
`ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V` is an SCD2 view keeping 18 monthly
versions. Live (the default) pins `END_DATE = '4712-12-31'`, the currently-open
record, and the header reads `LIVE SNAPSHOT` beside a `DATA PULLED` stamp —
relative age, absolute timestamp on hover. The **As of** picker pins the version
open on a chosen month-end instead.

Inventory therefore moves only in month-end steps, while Dealernet trades carry a
per-trade timestamp and are the one true time series here: that is what the table's
12-month sparkline and the drill-down's 36-month chart plot. The two dimensions are
independent, and one caveat follows from that — picking a past As-of re-pins the
inventory and moves the chart's window, but the panel's headline
`dealernet_price_per_case` stays the **latest trade overall** (not the latest
before the As-of date), and it is one trade where the chart plots monthly
averages, so it will not equal the chart's last point.

**Dealernet prices** come from the offer feed
`DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API`, joined on
`PRODUCT_ID` to `DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API`
(name, category, box type, UPCs; a SKU matches on any of a product's UPCs).
Despite the name, the offer history is **completed trades only** (Mary and
Srini, 2026-12-04): `TYPE` (*For Sale* / *Wanted*) says which side's listing a
trade came from, and there are no open asks or bids in it. Since 2026-12-04
(Srini) the price is the **most recent completed case trade**
(`BOXES_PER_CASE > 1`, latest `TRANSACTION_DATE`, either `TYPE`). A product
with no case trade, or (since 2026-12-17) whose latest box trade is more than
`DN_CASE_STALE_DAYS` (60) newer than its latest case trade, uses its most
recent **box** trade × the vault's `BOX_P_CASE`. A trade more than
`DN_OUTLIER_FACTOR` (4) × from the median of the product's 7 most recent trades
of that kind is skipped. On the box trade: box trades carry `BOXES_PER_CASE = 1`, so the feed itself cannot
say how many boxes make a case. `price_source` (the *Price Source* filter and
the Snapshot's mapping pill) reads `DN Case Trade` or `DN Box Trade`; *DN
Trades* counts trades of that kind and *DN Latest* is the date of the trade
used. Non-positive prices are skipped and same-instant ties break on
`OFFER_HISTORY_ID`. Until 2026-12-04 the price was the all-time average case
trade price. Each SKU resolves to exactly one Dealernet `PRODUCT_ID`:

1. **By UPC** (`year_priority` 0, *UPC Match*): the SKU's UPCs from two
   sources, UNIONed — `TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM` (dashes
   stripped) and `EDP_SILVER.PRODUCT.SKU_INFORMATION` — against the product's
   `UPCS` array and `UPC_DETAILS` UPCs (any match). `SKU_INFORMATION` stores the
   UPC as decimal text (`887521138463.0`) or `nan`: the `.0` is stripped and
   `nan` skipped. Its `BASE_SKU` is filled for `FGC` rows only and a product's
   UPC can sit on its `-CSE` row, so it is keyed on `SKU` minus the `-CSE` /
   `-DB` suffix. Leading zeros are trimmed on **both** sides, because about 300
   Dealernet UPCs are 13-digit codes with a leading `0`; a UPC that trims to
   nothing (all zeros) never matches. Sean flagged the second source on
   2026-11-09; on 2026-12-04 it added one match the supplier master lacks
   (`F24MCVM01` → product 10186, see caveat 6).
2. **Else by attributes**: `EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS` on
   (category, subcategory, box type, year) with a three-tier year fallback —
   exact, then year−1, then year−2 — because a split-year product (e.g. a 23/24
   release mapped as 2024) carries 2023 in the feed. The feed's `' v1'` box-type
   suffix and its `(split year)` / `(single year)` Soccer category qualifiers are
   stripped for this join; `v2`+ stay, since the mapping names them.

The lowest tier wins, then the product with the most case trades, then the most
box trades (candidates are built from case and box trades alike, so a box-only
product can match, but never displaces a case-traded one at the same tier).
`year_match_type` surfaces the tier in the export. The Price Trend sparkline and
the drill-down's price-history chart both bucket the same product's case trades by
ET month, so neither can plot a different Dealernet product than the row it sits
in: `INVENTORY_SQL` carries the resolved `PRODUCT_ID` as `dn_product_id`, and the
drill-down queries the offer feed on that id directly rather than re-resolving the
mapping.

**The 0.8 wholesale factor.** Every value the dashboard headlines is on the
wholesale (80%) basis. The factor is `transforms.WHOLESALE_FACTOR`, mirrored by
the `0.8` literals in `queries.INVENTORY_SQL`; change them together.

- `dn_price_80_per_case = dn_case_price × 0.8` — the table's *DN Price / Case*.
- `wholesale_value = quantity × dn_case_price × 0.8` — the *Wholesale Value* KPI
  card, the table column and its footer, the *Unrealized Gross Margin* card and
  every per-row margin measure (potential profit, margin $/case, markup
  multiple, margin %).
- `dealernet_price_per_case` (the raw latest-trade price) and
  `market_value = quantity × dn_case_price` (gross, un-rounded) are the 100%
  figures. They appear only in the SKU Snapshot and the export.

See caveat 5 below for the history.

## Known data caveats

These are documented rather than smoothed over, and all were confirmed against
the source data. Caveat 1 is also shown in the UI; caveat 2 is documented in
`MARGIN_CAVEAT.md` only.

**1. Some SKUs carry no positive on-hand quantity (39 on 2026-11-23).** The
query deliberately keeps every `-CSE` / `-DB` row regardless of quantity, while
plain item numbers need a positive quantity, so a stocked case/box item stays
visible while it is momentarily at zero or negative. Zero
and negative rows are therefore expected. Charts scale by *absolute* value and
tint negative bars red so a negative bucket stays visible; the donut ring is
scaled by the positive total while its centre shows the true net.

**2. The margin headline implies a ~15× blended markup, and that is suspect.**
$79.0M gross (100%) market value against $5.35M Oracle cost (2026-11-23); about 12× on the 80% wholesale basis the card now uses. The skew concentrates in premium
box types — `Sapphire` and `Delight` — where the Oracle unit cost looks like a
**per-box** figure measured against a **per-case** Dealernet price. Worst case
observed: 2025/26 NBA Bowman Sapphire at $266/case Oracle cost vs a $27,241
Dealernet case price, 82×. Until that unit mismatch is resolved upstream, treat
*Wholesale Value* and *Unrealized Gross Margin* as upper bounds. The app no
longer shows a caption for this; the full note is in `MARGIN_CAVEAT.md`.

The economics are questionable, but the fix belongs upstream in Oracle, not here.

**3. `brand_bucket` folds every unmapped brand into `'Other'`.** The bucket is a
COALESCE over a 76-row mapping table, so `Other` mixes explicitly-mapped brands
with unmapped ones and is coloured neutral gray for that reason. The bucket is
keyed on the **raw** Oracle brand and caveat 3b leaves it that way, so it is
unaffected by the brand merge.

**3b. Oracle sends one brand under two spellings, and the app merges them.**
`MLB` and `MAJOR LEAGUE BASEBALL` are one brand; so are `NBA`/`NATIONAL
BASKETBALL ASSOCIATION`, `NFL`, `UFC`, `WWE`, `DIS`/`Disney`, `MRV`/`Marvel`,
`STW`/`Star Wars`, `TEN`/`Tennis`, `CHP`/`UEFA Champions League`,
`FOR`/`Formula 1 Racing` and `VFR`/`Brand Other`. Left raw, each one split into
two table rows, two sort positions and two entries in the header's brand count.
`transforms.BRAND_CANON` folds each long form onto the acronym and
`data.load_inventory` applies it, so **31 raw spellings read as 20 brands**.
The verbatim value survives as `brand_oracle` and as the export's
*Brand (Oracle raw)* column.

This is deliberately an **app-layer** step, not a `queries.py` change — the SQL
keeps the raw spelling, and its own 31-brand figure stays true. Two
consequences to know:

* `brand_bucket` is keyed on the raw brand by rule, so the merge leaves it
  untouched and the brand-bucket bars do not move. `brand_mapping` maps
  `CHP` → `Other` but `UEFA CHAMPIONS LEAGUE` → `Soccer` (and `TRB` → `Other`
  while `TOP RANK BOXING` → `Contact Sports`), so the merged `CHP` brand
  legitimately shows **both** `Soccer` and `Other` in the table. Re-deriving
  the bucket from the canonical name would move ~$167k from `Other` into
  `Soccer`. That is a reasonable change, but it is a change to the bucket rule:
  make it in `brand_mapping`, deliberately, and re-freeze the baseline.
* `BRAND_CANON` covers only pairs where **both** spellings exist in the view's
  open records. Lone codes stay verbatim — `MCD` (McDonalds All American) and
  `TRB` (Top Rank Boxing) are opaque but they are not duplicates.

**4. Two KPIs deliberately do not reconcile.** *Unrealized Gross Margin* nets the
wholesale value of **priced** SKUs against the valuation of **all** SKUs, so
unpriced inventory drags it down. The markup chip beside it uses priced rows for
both numerator and denominator. That asymmetry is a deliberate app rule: the
margin card stays conservative while price coverage is incomplete, and the chip
stays a like-for-like multiple.

**5. One value basis: wholesale (80%).** Until 2026-12-04 the KPI cards
(*Current Market Value*, *Unrealized Gross Margin*) read the gross 100%
`market_value` while the table read the 80% `wholesale_value`, and this caveat
said not to unify them. On 2026-12-04 the business asked for a single basis: the
KPI is now *Wholesale Value* (80%), the margin card nets the 80% figure, and the
table's *DN Price / Case* is the 80% price. The 100% DN price and market value
are kept in the SKU Snapshot (labelled "100%") and the export, so nothing is
lost. Margin and the markup chip are about 20% lower than before as a result.

**6. Unpriced and box-priced SKUs.** 13 Live SKUs have no Dealernet price
(2026-12-04, 12 on screen). Five are 2023-24 UEFA / Champions League items:
four have mapped subcategories (e.g. `Topps UEFA Club Competitions Chrome`)
that the feed has since renamed, and `FGC005122` (Dynasty) has no 23/4
product in the feed at all; none has a UPC on Dealernet. The other eight have
no `DEALERNET_SKU_MAPPINGS` row and no UPC match.

Four SKUs are priced by the **box-trade fallback** (`DN Box Trade`), all
previously *No Price*:

| SKU | Dealernet product | Basis |
|---|---|---|
| `FGC005638` | 10645, 23/4 UEFA Museum (UPC) | $600 box × 12 = $7,200 / case |
| `F24MCVM01` | 10186, Wembanyama Mercury (`SKU_INFORMATION` UPC) | $18,000 box × 1 |
| `FGC005434` | 11320, Galactic Antiquities (attribute map) | $6,000 box × 1 |
| `FGC007232-CSE` | 12464, Cactus Jack ASG (attribute map) | $1,808 box × 50; qty 0, hidden on screen |

Two of those rest on questionable attribute mappings, kept because the
mapping table says so: `FGC005434` is *Star Wars - Definitive* in the vault but
mapped to *Galactic Antiquities*, and `FGC007232-CSE` is an ASG Mega box mapped
to a Hobby product. Fix them in `DEALERNET_SKU_MAPPINGS`, not here.

**6b. The Dealernet category backfill (2026-12-05/06).** Until then the offer
history carried only the 9 legacy categories (Baseball, Basketball, Football,
Entertainment, Combat Sports, Racing, Tennis, Soccer split / single year).
Multi Sports (category id 521, NCAA / NIL) and about 30 others had no trades,
so `FGC005116` (Inception) priced at nothing even though its STG_SPS box UPC
already matches product 8775 (2023 Bowman Inception University, Multi Sports).
Mary is backfilling those categories to January 2024. Nothing in the SQL filters
on category, so the backfill flows in on its own and match counts and totals
will move. Only the UPC tier can reach the new categories:
`DEALERNET_SKU_MAPPINGS` has rows for the 9 legacy categories only, so the
attribute fallback needs rows added upstream first. Diff against
`output/baseline/2026-12-04_pre_sku_info/` and re-freeze once it lands.

## Reference figures

**App baseline, 2026-11-23** (`output/baseline/2026-11-23_offer_api/`, Live).
The frozen run is the reference for the next change: re-run the queries, diff
per `item_number`, and explain every movement. The pre-change run sits beside
it in `2026-11-23_pre_offer_api/`. A newer frozen run, taken just before the
`SKU_INFORMATION` UPC source went in, is `2026-12-04_pre_sku_info/` (285 SKUs ·
266 Mapped / 19 No Price · 240 UPC Match / 26 Exact Year). The figures below stay
on 2026-11-23 until the category backfill (caveat 6b) is diffed and re-frozen.

**Price-rule change, 2026-12-04** (latest trade instead of all-time average).
A/B on one connection, frozen as `2026-12-04_pre_latest_trade/` and
`2026-12-04_latest_trade/` (Live; feed loaded through 2026-12-03):

| Measure (on screen, after `drop_empty_skus`) | Average | Latest trade |
|---|---|---|
| Priced / No Price | 231 / 15 | 234 / 12 |
| Wholesale value (80%) | $64,355,454.77 | $81,645,225.60 |
| Market value (100%) | $80,444,318.45 | $102,056,532.00 |
| Unrealized gross margin | $58,949,823.88 | $76,239,594.71 |
| Blended markup (priced) | 12.26× | 15.43× |

Every inventory column, Live and As-of, is identical; so are the Dealernet
product, tier, trade count, DN Latest and name of all 268 previously priced
SKUs (265 of them change price). The sparkline is identical for every vault
SKU. Query-level Mapped goes 268 → 272: the four box-priced SKUs of caveat 6,
one of them hidden. The value rises because recent trades run above the old
averages (median latest ÷ average 1.15×; the three Bowman Draft SKUs
`FGC005971/72/73` alone add about $5.4M). The figure quoted when the rule was
requested, about $82.7M, was not reproduced; no reading of the rule gave it.

| Measure | Value |
|---|---|
| SKUs | 282 |
| Products | 150 |
| Brands (canonical, what the header shows) | 20 |
| Brands (raw Oracle spellings) | 31 |
| Brand buckets | 10 |
| Box types | 17 |
| Cases | 13,914.2 |
| Inventory valuation | $5,346,491.27 |
| Inventory valuation (priced only) | $5,097,698.68 |
| Market value (gross 100%, SKU Snapshot only) | $79,038,366.65 |
| Wholesale value (×0.8, KPI card + table column + footer) | $63,230,693.38 |
| Potential profit (footer) | $58,132,994.65 |
| Unrealized gross margin (wholesale − all valuation) | $57,884,202.11 |
| Blended markup (priced, wholesale basis) | 12.40× |
| Mapping | 259 Mapped / 23 No Price |
| Match tier | 233 UPC Match / 26 Exact Year / 0 Split Year |
| Aging SKUs 0-3 / 3-6 / 6-12 / 12-24 / 24+ | 50 / 30 / 81 / 90 / 31 |

These are **query-level** figures (`inventory_sql()` output). The page then hides
SKUs with zero quantity *and* zero cost (`tx.drop_empty_skus`), so on screen the
same run reads 243 SKUs · 131 products · 18 brands · 15 box types · 223 Mapped /
20 No Price. Cases, valuation, market value, margin and markup are unaffected
(the hidden rows are all zero).

Chart-level references, so a regression in one donut or bar is detectable rather
than hidden inside a matching grand total:

| Chart | Values |
|---|---|
| Aging by cases | 0-3 `2,988` · 3-6 `1,017` · 6-12 `4,120.7` · 12-24 `3,573.5` · 24+ `2,215` |
| Aging by inventory value | `1,136,507.58` · `415,295.04` · `1,737,427.07` · `1,359,580.98` · `697,680.59` |
| Brand bucket by cases | Baseball `6,137` · Football `2,440.95` · Basketball `2,245.25` · Entertainment `933` · Contact Sports `639` · NIL `529` · Other `386` · Formula One `300` · Soccer `264` · Tennis `40` |
| Brand bucket by inventory value | Baseball `2,086,122.11` · Basketball `1,320,913.01` · Football `792,989.40` · Entertainment `330,926.43` · Contact Sports `216,555.33` · Other `170,215.10` · Formula One `165,401.76` · Soccer `138,494.63` · NIL `98,288.73` · Tennis `26,584.78` |

Row-level spot check — `FGC006461-CSE`: qty `379`, unit cost `290.4444634407`,
inventory value `110,078.45`, DN price `5,104.06` (80%: `4,083.25`), market value
`1,934,438.35`, wholesale `1,547,550.68`, potential profit `1,437,472.23`,
margin $/case `3,792.80`, markup `14.06`, margin % `0.9289`, `407` trades,
`Exact Year`.

What should and should not move between runs:

- **Holds** for an unchanged inventory snapshot: SKU / product / brand /
  box-type counts, cases and inventory valuation. A change there from a pricing
  edit means a join fanned out or dropped rows.
- **Drifts on its own:** aging buckets move as `CURRENT_DATE()` advances (they
  are computed by `DATEDIFF` against today). Market value, wholesale value,
  margin, markup and trade counts move as new Dealernet trades land, because
  `case_price` is the single latest trade. That makes them far more volatile
  than the old all-time average: one trade can move a SKU by hundreds of
  thousands (`FGC006390-CSE`, −$710K at 80% on one 2026-12-02 trade). Mapped /
  No Price can move when a new product first gets trades or a UPC lands in
  either UPC source.
- The brand merge of caveat 3b sits downstream of the SQL: it renames a display
  column and touches no measure. The one number it moves is the header's brand
  count, 31 → 20.

## Run locally

```powershell
# from c:\Users\dji\dashboards\vault-inventory-dash
& .venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

### macOS

```bash
# one-time: Python 3.12 venv via uv (no admin rights or Homebrew needed)
pip3 install --user uv            # or: curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.12
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r pyproject.toml

# each run: opens on http://localhost:8501
./run_local.sh
```

`run_local.sh` sets `SNOWFLAKE_DEFAULT_CONNECTION_NAME` to the
`rea28857-fanatics_collectibles_prod` entry in `~/.snowflake/connections.toml`;
export a different name first to override it. The connection signs in through
the browser (`oauth_authorization_code`). If queries fail with "does not exist
or not authorized", add `role = "POWER_ANALYST_ORACLE_PROD"` to that entry.

Defaults are the `FANATICS_COLLECTIBLES_PROD` connection and the
`ANALYTICS_WAREHOUSE` warehouse, both hardcoded in `data.py`, so no env vars are
needed. To override:

```powershell
$env:SNOWFLAKE_DEFAULT_CONNECTION_NAME = "FANATICS_COLLECTIBLES_DEV"
$env:SNOWFLAKE_WAREHOUSE = "MY_WH"
$env:DASHBOARD_TZ = "America/Los_Angeles"   # DATA PULLED tooltip zone
```

### Recreating the venv

```powershell
python -m venv .venv
& .venv\Scripts\python.exe -m pip install -e .
# This machine's global keyring config forces a file backend, and any env
# missing keyrings.alt hard-crashes on connect instead of falling back.
& .venv\Scripts\python.exe -m pip install keyring keyrings.alt
```

## Deploy

```powershell
# needs snow >= 3.14 (3.21.0 installed)
snow streamlit deploy vault_inventory_dash --replace --role POWER_ANALYST_ORACLE_PROD
snow sql -q "SHOW STREAMLITS LIKE 'VAULT_INVENTORY_DASH' IN ACCOUNT"
```

Target: `ORACLE_DATA_PROD.SANDBOX.VAULT_INVENTORY_DASH`. The connection's default
role (`SVC_CLAUDE_MCP_ROLE`) cannot read the source tables, hence `--role`.

A clean exit from `snow streamlit deploy` is **not** proof of success — the
`SHOW STREAMLITS` check is. And `snow` does not verify that the paths under
`artifacts:` exist: a missing file uploads as a zero-byte stage object and the
app dies on first import, so confirm the artifact list after adding a module.

## Gotchas

- **Container runtime is required, not preferred.** `interactive.py` renders the
  product table through `st.components.v2`, which needs Streamlit ≥ 1.51.
  Never fall back to the warehouse runtime or `definition_version: 1.1`.
- **The PyPI EAI is mandatory** because `pyproject.toml` ships in `artifacts` —
  its mere presence triggers PyPI resolution. Without the integration the
  container build fails with "Failed to retrieve packages from the package
  server".
- **Component CSS ships separately.** The table renders in a shadow DOM, which
  page styles cannot pierce, so `style.TABLE_CSS` is injected into the component
  while `style.CSS` handles page chrome. Rules needed on both sides (chips,
  status pills, design tokens) live in shared blocks. Adding a table rule to
  `_CHROME_CSS` will silently do nothing.
- **Never write a `<` into the page CSS, not even in a comment.** `st.html`
  sanitizes with DOMPurify, whose `SAFE_FOR_XML` guard force-removes any element
  whose own text looks like markup, and it runs before the allowed-tags check. A
  `<style>` element is exactly that shape, so one `<header>` in a prose comment
  deletes the *entire* stylesheet and the whole dashboard renders as naked HTML
  with no error anywhere. This is what `style._checked()` exists to catch — it
  raises at import instead. `unsafe_allow_javascript=True` does not help: the
  guard runs first, and `elements/html.py` returns from the style-only branch
  before that flag is even assigned.
- **`st.html` strips inline SVG.** It passes DOMPurify
  `USE_PROFILES={'html': True}` with no `svg: True`, and `svg` is in DOMPurify's
  default `FORBID_CONTENTS`, so the element goes *with its children* — the donut
  rings vanish silently while their legends stay. Anything carrying SVG must go
  out through `style.render(..., raw=True)`, which uses `st.markdown`; that
  renderer runs rehype-raw with no sanitizer. Everything else stays on `st.html`,
  the stricter channel, which also avoids re-parsing free text as markdown.
- **No inline event handlers.** The SiS content-security policy forbids
  `onclick` and `eval`. Row and header clicks travel back through the
  component's `select` and `sort` triggers instead.
- **Trigger values are transient and absent until first fired.** Read them with
  `res.get("sort")`, never `res.sort` — attribute access raises on first render.
- **Ratios are never averaged.** Footer and KPI ratios are recomputed from summed
  additive columns (`Σprofit / Σwholesale`). Averaging per-SKU percentages weights
  a 1-case SKU like a 1,000-case one and gives a different, wrong answer.
- **Windows OAuth**: keep `client_store_temporary_credential = true` plus
  `oauth_enable_refresh_token = true` in `~/.snowflake/connections.toml`, with
  `keyrings.alt` installed, or every connect opens a browser.
- **No app logs.** There is no `SYSTEM$GET_SERVICE_LOGS` for a STREAMLIT object
  and no restart or scale knob. Redeploy with `--replace` to pick up changes.

## Speed: what keeps a click from waiting

Measured 2026-12-08 on ANALYTICS_WAREHOUSE (X-Small): the inventory statement
takes 12-34 s, and about three quarters of that is **compile** time (9-25 s; the
views behind it), not execution, so a bigger warehouse would barely help.
Everything below exists to keep that cost away from a click.

- **A click never waits on a refresh.** `data._SwrCache` serves a snapshot for
  2 h (`_FRESH_FOR`). After that it is *still served at once* while one
  background thread re-pulls it, and the next rerun shows the new pull. Only a
  snapshot older than 12 h (`_MAX_STALE`), a cold start, a new As-of date or
  ↻ Refresh blocks on Snowflake. The header's *Data Pulled* stamp is the
  snapshot's own pull time, so an older snapshot never reads as new.
- **Two statements per snapshot, not three plus one per row click.** The price
  history is one single-table scan keyed on the `dn_product_id` the inventory
  statement already returns. It feeds the 12-month sparkline *and* the 36-month
  drill-down chart, so opening a row is a lookup. On a cold start the snapshot is
  pulled alongside the As-of date list.
- **Header sort happens in the browser.** The table is sent with every sortable
  column's ranks (`transforms.sort_ranks`), and the component re-orders its own
  rows on click, then tells Python, whose render confirms the same order.
  A new sortable column needs nothing extra. The JS comparator must stay in step
  with `transforms.sort_view`; `tests/test_fast_paths.py` holds the two together.
- **One script run per click.** Table and chart clicks are applied in the
  component's `on_<trigger>_change` callback, which runs before the script body
  and can therefore write a widget's key. The stash-then-`st.rerun()` route is
  kept as a fallback for a click the callback could not read.
- **The Excel export is cached** on the content of the filtered rows, so a sort,
  a row pick or a toggle does not rebuild the workbook.
- **Shared snapshots are read-only.** The cache hands every session the same
  objects; `load_inventory` returns a copy of the frame for that reason.

The remaining cold-start wait is the inventory statement's compile time. The
fix for that is outside the app: materialise the statement into a table on a
schedule and select from it.

## Files

| File | Role |
|---|---|
| `streamlit_app.py` | Layout, session state, filters, click callbacks, drill-down, export |
| `queries.py` | The inventory statement and the 36-month price-history statement (the sparkline is its last 12 months) |
| `data.py` | `st.connection` wiring (local / SiS / SPCS) + the snapshot cache and its loaders (inventory, sparkline history, per-SKU price history) |
| `transforms.py` | Formatters, filtering, sorting, KPI and chart aggregation, export shaping |
| `style.py` | Scoped CSS, chrome builders, inline-SVG charts (donuts, bars, sparkline, drill-down price history), table + panel HTML |
| `interactive.py` | Clickable + sortable table, click-to-filter charts, and the drill-down scroll anchor, via `st.components.v2` |
| `tests/test_fast_paths.py` | Checks for the snapshot cache, the in-browser sort order and the price-history reshaping: `.venv/bin/python -m unittest discover tests` (no Snowflake needed) |
| `snowflake.yml` | Deployment manifest (container runtime) |
| `.streamlit/config.toml` | Theme tokens matching the HTML palette |
| `vault_inventory_dashboard.html` | Design reference — the authority on appearance |

## Deliberate departures from the HTML template

| HTML | Here | Why |
|---|---|---|
| `wholesale = dnPrice × qty` | `wholesale_value = dnPrice × qty × 0.8` everywhere; gross `market_value` only in the SKU Snapshot | The mock predates the 0.8 wholesale factor (caveat 5) |
| `AS OF: Sep 2026` | `As Of` `Live Snapshot` + `Data Pulled` | No as-of dimension exists in the view |
| Bebas Neue + Inter + DM Mono | **Inter only** | Bebas went in `53b8fcd`; DM Mono followed — as the micro-label face it read as a competing typeface beside the native widgets. `font-variant-numeric: tabular-nums` replaces its digit alignment |
| ALL-CAPS labels, wide tracking | **Title Case**, tracking 0 | Requested directly. Every `text-transform: uppercase` is gone and the paired `letter-spacing` was zeroed with it — tracking existed to open up caps. Acronyms (SKUs, DN, CSV, UTC, NIL) and the Oracle brand codes stay upper |
| `.logo` 28px Bebas, muted `/ Dealernet` | 24px Inter **500**, `/ Dealernet` size-only | Unbolded on request; the qualifier now shares the title's face, weight and white |
| `.header-row` centers everything | `.hdr-title-group` baseline-aligns title + freshness | One `align-items` cannot serve both a 24px title and the two-line `.hdr-meta` stack |
| 12-row pagination | Scroll cap + rows-per-view | The template's own comments specify this for the port |
| `onclick` sortable headers | `data-sort` + component trigger | Same behaviour; SiS forbids inline handlers |
| `exportTable()` alert stub | `st.download_button` | The template flags it as a stub for the port |
| Sticky full-bleed `<header>` | Rounded header card | Streamlit owns the scroll container |
