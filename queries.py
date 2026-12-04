"""The single SQL statement behind the dashboard.

The app is its own system of record. A change here is checked against the app's
previous output — a frozen run in ``output/baseline/<date>_<label>/`` — not
against any external report. Row, SKU, product, brand, box-type, case and
valuation counts must not move unless the change is meant to move them.

Shape notes that the rest of the app depends on:

* One row per ``ITEM_NUMBER``, so a product's ``-CSE`` (case) and ``-DB``
  (display box) are separate SKUs. ``item_key`` is ``ITEM_NUMBER`` stripped of
  that suffix; it is what Dealernet maps on, so both rows share one case price,
  year tier and sparkline. ``uom`` is ``'Box'`` for ``-DB`` and ``'Case'``
  otherwise. A ``-DB`` row's quantity (boxes) and unit cost (per box) are
  converted to case equivalents via ``BOX_P_CASE``, so the case-price value
  measures price a box at ``case_price / boxes_per_case``.
* ``ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V`` is an SCD2 view;
  ``END_DATE = '4712-12-31'`` pins the currently-open record (Live, default).
  It also keeps 18 monthly versions, so ``inventory_sql(as_of)`` can pin the
  version open on a chosen month-end instead — see the rule above it.
* ``-CSE`` / ``-DB`` rows are kept regardless of on-hand quantity, while plain
  item numbers need a positive quantity. That is a deliberate rule: a stocked
  case/box item stays visible even when it is momentarily at zero or negative,
  and it is why some SKUs carry a zero or negative ``quantity_cases``. The
  charts clamp for it and the UI captions it; do not "fix" it by filtering here.
* Dealernet prices come from the SILVER offer feed
  ``DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API``, joined on
  ``PRODUCT_ID`` to
  ``DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API`` (one row per
  product: name, category, subcategory, box type, UPCs). Source per Mary
  Nikhitha Gode (Data Eng): Slack 2026-11-25 (both tables, fully backfilled,
  daily) and email 2026-12-03 (map by UPC, match ANY of the product's UPCs).
  Despite its name, the offer history holds COMPLETED TRADES only, one row per
  trade (Mary and Srini, 2026-12-04): ``TYPE`` (For Sale / Wanted) says which
  side's listing the trade came from, and both are kept. No open asks or bids
  are in it, so the market price is purely what traded.
  Price is the most recent completed CASE trade (``BOXES_PER_CASE > 1``; Srini,
  2026-12-04); a product with no case trade falls back to its most recent BOX
  trade x the vault's ``BOX_P_CASE`` (box trades carry ``BOXES_PER_CASE = 1``).
  ``price_source`` names which (``DN Case Trade`` / ``DN Box Trade``). It is
  the latest trade overall, regardless of As-of. Each SKU resolves to one
  Dealernet ``PRODUCT_ID``:
  first by UPC (``TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM`` UNION
  ``EDP_SILVER.PRODUCT.SKU_INFORMATION``, against any of the product's
  ``UPCS`` / ``UPC_DETAILS``, leading zeros trimmed both sides), then by the
  attribute mapping ``EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS`` on (category,
  subcategory, box type, year) with a three-tier year fallback — exact, then
  year-1, then year-2 — because split-year products (e.g. 23/24) are mapped as
  2024 while the trades carry 2023. The feed's ' v1' box-type suffix and its
  '(split year)' / '(single year)' category qualifiers are stripped for the
  attribute join. ``year_priority`` records which tier won (0 = UPC).
* Two value measures, on purpose: ``market_value`` is the GROSS
  ``dn_price x qty`` (100%) and is shown only in the SKU Snapshot as "Market
  Value (100%)"; ``wholesale_value`` applies a 0.8 wholesale factor and is the
  headline: the Wholesale Value KPI, the table's WHOLESALE VALUE column and its
  footer, the Unrealized Gross Margin KPI and the profit/margin/markup columns
  all read it. ``dealernet_price_per_case`` stays the raw (100%) latest-trade
  price and
  ``dn_price_80_per_case`` is the same price x 0.8, which is what the table's
  DN Price / Case column shows. Every 0.8 here mirrors
  ``transforms.WHOLESALE_FACTOR``; change them together.
"""
from __future__ import annotations

from datetime import date

# No bind parameters. The only input is the As-of date, which inventory_sql()
# accepts solely as a ``datetime.date``; everything else user-supplied is
# applied downstream in pandas (transforms.apply_filters).
# Dealernet price CTEs, shared by INVENTORY_SQL (one latest-trade price per SKU)
# and DN_PRICE_HISTORY_SQL (the same SKU's PRODUCT_ID, priced per month), so the
# sparkline can never pick a different Dealernet product than the row it sits
# in. Ends with the comma that separates it from the next CTE.
#
# Price rule (Srini, 2026-12-04): the most recent completed CASE trade
# (BOXES_PER_CASE > 1; PRICE is then the case price); a product with no case trade
# falls back to its most recent BOX trade, which INVENTORY_SQL scales by Oracle's
# BOX_P_CASE (box trades carry BOXES_PER_CASE = 1, so the feed cannot say how
# many boxes make a case). Both TYPEs together: For Sale and Wanted name the side
# whose listing the completed trade came from, not open asks and bids. The
# sparkline and the drill-down chart still plot CASE trades only (dn_offers).
# The feed versions box types 'Blaster v1', 'Blaster v2', ...; the mapping table
# names v1 bare ('Blaster') and keeps v2+, so only a trailing ' v1' is stripped
# before the attribute join.
_DN_CTES = """dn_trades AS (
    -- Every completed trade, case and box. SILVER offer history carries no
    -- name / UPC / category text; those come from SILVER products (one row per
    -- PRODUCT_ID). YEAR_CLEANED stays the trade row's.
    SELECT
        o.PRODUCT_ID,
        o.OFFER_HISTORY_ID,
        p.NAME,
        p.CATEGORY,
        TRIM(p.SUBCATEGORY)                              AS subcategory,
        REGEXP_REPLACE(TRIM(p.BOX_TYPE), ' v1$', '')     AS box_type_norm,
        o.YEAR_CLEANED,
        o.PRICE,
        o.TRANSACTION_DATE,
        o.TRANSACTION_DATE_ET,
        COALESCE(o.BOXES_PER_CASE, 0) > 1                AS is_case
    FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API o
    JOIN DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API p
        ON p.PRODUCT_ID = o.PRODUCT_ID
),

dn_offers AS (
    -- CASE trades only: what the sparkline plots.
    SELECT * FROM dn_trades WHERE is_case
),

dn_product_upc AS (
    -- One row per (product, UPC); a SKU matches on ANY of a product's UPCs
    -- (Mary, 2026-12-03). UPCS is an array; UPC_DETAILS ({type, upc} objects)
    -- held 10 pairs missing from UPCS on 2026-12-04, so both are read.
    -- Leading zeros are trimmed on BOTH sides of the UPC join: ~300 Dealernet
    -- UPCs are 13-digit codes with a leading '0' ('0196214111561') for what
    -- our side holds as 12 digits. Trimming changed no existing match.
    SELECT p.PRODUCT_ID, LTRIM(TRIM(REPLACE(u.value::STRING, '-', '')), '0') AS upc
    FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API p,
         LATERAL FLATTEN(INPUT => p.UPCS) u
    UNION
    SELECT p.PRODUCT_ID, LTRIM(TRIM(REPLACE(u.value:upc::STRING, '-', '')), '0') AS upc
    FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_PRODUCTS_API p,
         LATERAL FLATTEN(INPUT => p.UPC_DETAILS) u
    WHERE u.value:upc IS NOT NULL
),

sku_upc AS (
    -- Our FGC -> UPC codes, from two sources UNIONed (Sean, 2026-11-09): the
    -- supplier item master (dashed UPCs) and EDP's SKU_INFORMATION, which adds
    -- codes the master lacks (F24MCVM01 on 2026-12-04). SKU_INFORMATION stores
    -- UPC as decimal text ('887521138463.0') or 'nan', and fills BASE_SKU for
    -- FGC rows only - a product's UPC can sit on its -CSE row - so it is keyed
    -- on SKU minus the -CSE / -DB suffix, the vault's item_key rule. A UPC of
    -- all zeros trims to '' and is dropped at the join.
    SELECT BASE_SKU AS SKU, LTRIM(REPLACE(TRIM(UPC), '-', ''), '0') AS upc
    FROM TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM
    WHERE UPC IS NOT NULL
    UNION
    SELECT REPLACE(REPLACE(TRIM(SKU), '-CSE', ''), '-DB', '') AS SKU,
           LTRIM(REGEXP_REPLACE(TRIM(UPC), '[.]0$', ''), '0') AS upc
    FROM EDP_SILVER.PRODUCT.SKU_INFORMATION
    WHERE UPC IS NOT NULL
      AND LOWER(TRIM(UPC)) <> 'nan'
),

dn_product_attrs AS (
    -- The feed qualifies some categories ('Soccer (split year)', 'Soccer
    -- (single year)'); the mapping table names them bare. Built from ALL trades,
    -- so a box-only product can still be matched and priced by the box fallback.
    SELECT DISTINCT
        PRODUCT_ID,
        REGEXP_REPLACE(CATEGORY, ' [(].*[)]$', '')       AS CATEGORY,
        subcategory,
        box_type_norm,
        YEAR_CLEANED
    FROM dn_trades
),

dn_sku_product AS (
    -- Priority 0: UPC match. sku_upc gives each FGC its UPCs; a hit names the
    -- Dealernet product outright.
    SELECT DISTINCT
        su.SKU,
        pu.PRODUCT_ID,
        0                                                AS year_priority
    FROM sku_upc su
    JOIN dn_product_upc pu
        ON su.upc = pu.upc
    WHERE su.upc <> ''

    UNION ALL

    -- Priorities 1-3: attribute mapping at year, year - 1, year - 2 (split-year
    -- products, e.g. 23/24, are mapped as 2024 while the trades carry 2023).
    SELECT DISTINCT
        m.SKU,
        a.PRODUCT_ID,
        t.year_priority
    FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS m
    CROSS JOIN (VALUES (1), (2), (3)) AS t(year_priority)
    JOIN dn_product_attrs a
        ON m.CATEGORY                    = a.CATEGORY
        AND TRIM(m.SUBCATEGORY)          = a.subcategory
        AND TRIM(m.BOX_TYPE)             = a.box_type_norm
        AND TRIM(m.YEAR_CLEANED)::NUMBER - (t.year_priority - 1) = a.YEAR_CLEANED
),

dn_sku_name AS (
    SELECT SKU, MAX(ORACLE_SKU_NAME) AS ORACLE_SKU_NAME
    FROM EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS
    GROUP BY SKU
),

dn_latest AS (
    -- The most recent trade per product and kind (case / box). A non-positive
    -- PRICE (21 feed rows on 2026-12-04) is never "the price"; two trades at the
    -- same instant (3 feed products) break on OFFER_HISTORY_ID so the pick is
    -- stable. Neither touched a vault SKU on 2026-12-04.
    SELECT PRODUCT_ID, is_case, PRICE, TRANSACTION_DATE_ET
    FROM dn_trades
    WHERE PRICE > 0
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY PRODUCT_ID, is_case
        ORDER BY TRANSACTION_DATE DESC, OFFER_HISTORY_ID DESC
    ) = 1
),

dn_product_stats AS (
    SELECT
        PRODUCT_ID,
        MAX(NAME)                                        AS dn_product_name,
        COUNT_IF(is_case)                                AS n_case,
        COUNT_IF(NOT is_case)                            AS n_box
    FROM dn_trades
    GROUP BY PRODUCT_ID
),

dn_prices AS (
    SELECT
        sp.SKU,
        sp.PRODUCT_ID,
        sp.year_priority,
        s.dn_product_name,
        s.n_case,
        s.n_box,
        lc.PRICE                                         AS last_case_price,
        lc.TRANSACTION_DATE_ET                           AS last_case_date,
        lb.PRICE                                         AS last_box_price,
        lb.TRANSACTION_DATE_ET                           AS last_box_date
    FROM (SELECT SKU, PRODUCT_ID, MIN(year_priority) AS year_priority
          FROM dn_sku_product GROUP BY SKU, PRODUCT_ID) sp
    JOIN dn_product_stats s
        ON s.PRODUCT_ID = sp.PRODUCT_ID
    LEFT JOIN dn_latest lc
        ON lc.PRODUCT_ID = sp.PRODUCT_ID AND lc.is_case
    LEFT JOIN dn_latest lb
        ON lb.PRODUCT_ID = sp.PRODUCT_ID AND NOT lb.is_case
    WHERE lc.PRICE IS NOT NULL OR lb.PRICE IS NOT NULL
),

dn_prices_deduped AS (
    -- Lowest tier wins, then the product with the most case trades, then the most
    -- box trades, so a box-only product never displaces a case-traded one at the
    -- same tier. The case price is resolved in INVENTORY_SQL, where BOX_P_CASE is.
    SELECT
        p.SKU,
        COALESCE(n.ORACLE_SKU_NAME, p.dn_product_name)   AS ORACLE_SKU_NAME,
        p.last_case_price,
        p.last_case_date,
        p.last_box_price,
        p.last_box_date,
        p.n_case,
        p.n_box,
        p.year_priority,
        p.PRODUCT_ID                                     AS product_id
    FROM dn_prices p
    LEFT JOIN dn_sku_name n
        ON n.SKU = p.SKU
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY p.SKU
        ORDER BY p.year_priority ASC, p.n_case DESC, p.n_box DESC
    ) = 1
),

"""

INVENTORY_SQL = """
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

""" + _DN_CTES + """vault AS (
    -- One row per ITEM_NUMBER, so a product's -CSE and -DB are separate SKUs.
    -- A -DB row counts BOXES at a per-box UNIT_COST; both are converted to case
    -- equivalents here (falling back to the raw value when BOX_P_CASE is
    -- missing), so the case-price value formulas below price a box at
    -- case_price / boxes_per_case. INVENTORY_VALUE is dollars and needs no
    -- conversion.
    SELECT
        REPLACE(REPLACE(ITEM_NUMBER, '-CSE', ''), '-DB', '')            AS item_key,
        ITEM_NUMBER                                                     AS item_number,
        IFF(ITEM_NUMBER LIKE '%-DB', 'Box', 'Case')                     AS uom,
        MAX(PRODUCT_NAME)                                               AS product_name,
        MAX(BRAND)                                                      AS brand,
        MAX(STREET_DATE)                                                AS street_date,
        MAX(BOX_TYPE)                                                   AS box_type,
        MAX(BOX_P_CASE)                                                 AS boxes_per_case,
        MAX(PACKS_P_BOX)                                                AS packs_per_box,
        MAX(CARDS_P_PACK)                                               AS cards_per_pack,
        IFF(ITEM_NUMBER LIKE '%-DB',
            SUM(INVONHANDQUANTITYPEOTRANSACTIONQUANTITY)
                / COALESCE(NULLIF(MAX(BOX_P_CASE), 0), 1),
            SUM(INVONHANDQUANTITYPEOTRANSACTIONQUANTITY))               AS quantity_cases,
        IFF(ITEM_NUMBER LIKE '%-DB',
            MAX(UNIT_COST) * COALESCE(NULLIF(MAX(BOX_P_CASE), 0), 1),
            MAX(UNIT_COST))                                             AS unit_cost_per_case,
        SUM(INVENTORY_VALUE)                                            AS inventory_value
    FROM ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V
    WHERE ITEM_NUMBER IS NOT NULL
      AND {snapshot_filter}
      AND (
          ITEM_NUMBER LIKE '%-CSE'
          OR ITEM_NUMBER LIKE '%-DB'
          OR (
              ITEM_NUMBER NOT LIKE '%-CSE'
              AND ITEM_NUMBER NOT LIKE '%-DB'
              AND (INVONHANDQUANTITYPEOTRANSACTIONQUANTITY) > 0
          )
      )
    GROUP BY ITEM_NUMBER
),

dn_sku_price AS (
    -- The price rule, resolved per ITEM_NUMBER because the box fallback needs the
    -- vault's BOX_P_CASE: the latest case trade, else the latest box trade x
    -- BOX_P_CASE. A match with neither (box-only and no usable BOX_P_CASE) is
    -- dropped, so the SKU reads No Price rather than carrying a per-box price.
    -- price_source, dn_listing_count and dn_latest_date describe the trade kind
    -- that set the price.
    SELECT
        b.*,
        COALESCE(b.last_case_price, b.box_case_price)           AS case_price,
        IFF(b.last_case_price IS NOT NULL,
            'DN Case Trade', 'DN Box Trade')                    AS price_source,
        IFF(b.last_case_price IS NOT NULL, b.n_case, b.n_box)   AS dn_listing_count,
        IFF(b.last_case_price IS NOT NULL,
            b.last_case_date, b.last_box_date)                  AS dn_latest_date
    FROM (
        SELECT
            v.item_number,
            dp.*,
            dp.last_box_price * NULLIF(v.boxes_per_case, 0)     AS box_case_price
        FROM vault v
        JOIN dn_prices_deduped dp
            ON dp.SKU = v.item_key
    ) b
    WHERE COALESCE(b.last_case_price, b.box_case_price) IS NOT NULL
)

SELECT
    v.item_number,
    v.item_key,
    v.uom,
    v.product_name,
    v.brand,
    COALESCE(bm.brand_new, 'Other')                             AS brand_bucket,
    v.box_type,
    v.street_date,
    YEAR(v.street_date)                                         AS street_date_year,
    TO_CHAR(v.street_date, 'YYYY-MM')                           AS street_date_month_label,

    CASE
        WHEN v.street_date IS NULL                                      THEN 'Unknown'
        WHEN DATEDIFF('day', v.street_date, CURRENT_DATE()) <= 91      THEN '0-3 Months'
        WHEN DATEDIFF('day', v.street_date, CURRENT_DATE()) <= 182     THEN '3-6 Months'
        WHEN DATEDIFF('day', v.street_date, CURRENT_DATE()) <= 365     THEN '6-12 Months'
        WHEN DATEDIFF('day', v.street_date, CURRENT_DATE()) <= 730     THEN '12-24 Months'
        ELSE '24+ Months'
    END                                                         AS aging_bucket,

    v.boxes_per_case,
    v.packs_per_box,
    v.cards_per_pack,
    v.quantity_cases,
    v.unit_cost_per_case,
    v.inventory_value,

    dp.case_price                                               AS dealernet_price_per_case,
    dp.ORACLE_SKU_NAME                                          AS dealernet_name,
    dp.price_source,
    dp.dn_listing_count,
    dp.dn_latest_date,
    dp.year_priority,

    -- Internal key only: the Dealernet product the row's price came from, so the
    -- drill-down's price history can query the offer feed directly instead of
    -- re-running the whole _DN_CTES mapping block per click. Not a display column
    -- (absent from style.GROUPS) and not in transforms._EXPORT_COLS.
    dp.product_id                                               AS dn_product_id,

    CASE dp.year_priority
        WHEN 0 THEN 'UPC Match'
        WHEN 1 THEN 'Exact Year'
        WHEN 2 THEN 'Split Year (-1)'
        WHEN 3 THEN 'Split Year (-2)'
        ELSE NULL
    END                                                         AS year_match_type,

    -- Wholesale basis: 80% of the Dealernet price (the table's DN Price / Case).
    ROUND(dp.case_price * 0.8, 2)                               AS dn_price_80_per_case,

    -- Gross Dealernet basis (100%), un-rounded: shown only in the SKU Snapshot
    -- as Market Value (100%). Every KPI and table value uses the 0.8 basis below.
    v.quantity_cases * dp.case_price                            AS market_value,

    ROUND(v.quantity_cases * dp.case_price * 0.8, 2)            AS wholesale_value,

    ROUND((v.quantity_cases * dp.case_price * 0.8)
          - v.inventory_value, 2)                               AS total_potential_profit,

    ROUND(dp.case_price * 0.8 - v.unit_cost_per_case, 2)        AS margin_dollars_per_case,

    ROUND((v.quantity_cases * dp.case_price * 0.8)
          / NULLIF(v.inventory_value, 0), 2)                    AS markup_multiple,

    ROUND(
        ((v.quantity_cases * dp.case_price * 0.8) - v.inventory_value)
        / NULLIF(v.quantity_cases * dp.case_price * 0.8, 0)
    , 4)                                                        AS margin_pct,

    CASE
        WHEN dp.case_price IS NOT NULL THEN 'Mapped'
        ELSE                                'No Price'
    END                                                         AS mapping_status

FROM vault v
LEFT JOIN dn_sku_price dp
    ON dp.item_number = v.item_number
LEFT JOIN brand_mapping bm
    ON UPPER(TRIM(v.brand)) = UPPER(TRIM(bm.brand_oracle))

ORDER BY v.brand, v.street_date
"""

# SCD2 rule, checked against the view on 2026-11-03: every closed version runs
# START_DATE = 1st of month .. END_DATE = that month's last day (INCLUSIVE); the
# open version carries END_DATE = '4712-12-31'. So a month-end is covered by the
# version with START_DATE <= d AND END_DATE >= d (``>`` would miss it).
_LIVE_FILTER = "END_DATE = '4712-12-31'"

# Month-ends with a closed SCD2 version. The open version's month-end lies in
# the future and is identical to Live, so it is not offered separately.
SNAPSHOT_DATES_SQL = """
SELECT DISTINCT LAST_DAY(START_DATE) AS as_of
FROM ORACLE_DATA_PROD.VAULT_INV.VAULT_INVENTORY_V
WHERE START_DATE IS NOT NULL
  AND END_DATE <> '4712-12-31'
ORDER BY as_of DESC
"""


def inventory_sql(as_of: date | None = None) -> str:
    """``INVENTORY_SQL`` pinned to Live (None) or to the version open on ``as_of``.

    ``as_of`` must be a real ``datetime.date``; it is rendered via isoformat(),
    so no free text can reach the statement. (Bind params are avoided because
    the pyformat paramstyle would choke on the ``LIKE '%-CSE'`` patterns.)
    """
    if as_of is None:
        flt = _LIVE_FILTER
    else:
        if not isinstance(as_of, date):
            raise TypeError(f"as_of must be a date, got {type(as_of).__name__}")
        d = date(as_of.year, as_of.month, as_of.day).isoformat()
        flt = f"START_DATE <= '{d}' AND END_DATE >= '{d}'"
    return INVENTORY_SQL.replace("{snapshot_filter}", flt)


# ── Dealernet price history (the Price Trend sparkline) ──────────────────────
# Monthly average Dealernet CASE price per SKU, over the 12 calendar months
# ending with the As-of month. Price per case rather than value, so a change
# in on-hand quantity cannot move the line.
#
# The SKU's Dealernet match is the one INVENTORY_SQL chose: dn_prices_deduped
# picks one PRODUCT_ID per SKU, and its case trades are bucketed by ET month.
# Those are the same case trades the row's DN Price / Case is the latest of; a
# box-priced SKU has none, so it draws no line. A month with no case trades
# produces no row. The loader keeps that month as a gap, never a zero.
#
# {window_start} / {window_end} are ISO dates rendered from datetime.date only
# (see dn_price_history_sql). The end bound is exclusive.
DN_PRICE_HISTORY_SQL = """
WITH """ + _DN_CTES + """
dn_match AS (
    SELECT SKU, product_id
    FROM dn_prices_deduped
)

SELECT
    d.SKU                                              AS item_key,
    DATE_TRUNC('month', o.TRANSACTION_DATE_ET)::DATE   AS month_start,
    AVG(o.PRICE)                                       AS case_price,
    COUNT(*)                                           AS n_orders
FROM dn_match d
JOIN dn_offers o
    ON o.PRODUCT_ID = d.product_id
WHERE o.TRANSACTION_DATE_ET >= '{window_start}'
  AND o.TRANSACTION_DATE_ET <  '{window_end}'
GROUP BY 1, 2
ORDER BY 1, 2
"""

TREND_MONTHS = 12


def _month_window(n: int, as_of: date | None = None) -> list[date]:
    """The month starts of an ``n``-month window, oldest first, ending at ``as_of``.

    Live (None) ends in the current calendar month, so the last slot covers a
    partial month. Shared by the table's 12-month sparkline and the drill-down's
    deeper window, so the two can never disagree about where a month begins.
    """
    end = as_of if as_of is not None else date.today()
    y, m = end.year, end.month
    out = []
    for _ in range(n):
        out.append(date(y, m, 1))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def trend_months(as_of: date | None = None) -> list[date]:
    """The sparkline window's month starts, oldest first, ending in the As-of month."""
    return _month_window(TREND_MONTHS, as_of)


def _window_end(months: list[date], as_of: date | None) -> date:
    """The exclusive upper date bound for a window ending with ``months[-1]``."""
    last = months[-1]
    end = date(last.year + (last.month == 12), last.month % 12 + 1, 1)
    if as_of is not None:
        # Past snapshot: stop at the month-end itself (exclusive bound = next day).
        end = min(end, date.fromordinal(as_of.toordinal() + 1))
    return end


def dn_price_history_sql(as_of: date | None = None) -> str:
    """``DN_PRICE_HISTORY_SQL`` for the trend window that ends at ``as_of``."""
    if as_of is not None and not isinstance(as_of, date):
        raise TypeError(f"as_of must be a date, got {type(as_of).__name__}")
    months = trend_months(as_of)
    return (DN_PRICE_HISTORY_SQL
            .replace("{window_start}", months[0].isoformat())
            .replace("{window_end}", _window_end(months, as_of).isoformat()))


# ── Drill-down price history (the SKU Snapshot's in-depth chart) ──────────────
# The SAME measure as DN_PRICE_HISTORY_SQL - monthly average Dealernet CASE trade
# price - but for ONE Dealernet product and over a much deeper window, and it keeps
# the trade count per month, which the sparkline loader throws away.
#
# Deliberately NOT built on _DN_CTES. INVENTORY_SQL now carries dn_product_id (the
# product dn_prices_deduped picked for the row), so this is a single-table scan on
# an indexed id instead of re-running the UPC flatten + attribute join + dedupe over
# the whole offer table on every row click. It therefore cannot drift to a different
# Dealernet product than the row it sits in.
#
# BOXES_PER_CASE > 1 MUST match _DN_CTES.dn_offers (is_case) exactly, so the chart
# plots the same case trades the panel's DN Price / Case is the latest of. The
# chart's points are monthly averages and the panel is one trade, so the two are
# not expected to be equal.
#
# {product_id} is an integer rendered from int() only, and {window_start} /
# {window_end} are ISO dates from datetime.date only - see detail_price_history_sql.
# The end bound is exclusive.
DETAIL_PRICE_HISTORY_SQL = """
SELECT
    DATE_TRUNC('month', TRANSACTION_DATE_ET)::DATE   AS month_start,
    AVG(PRICE)                                       AS case_price,
    COUNT(*)                                         AS n_offers
FROM DESA_SILVER.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API
WHERE PRODUCT_ID = {product_id}
  AND BOXES_PER_CASE > 1
  AND TRANSACTION_DATE_ET >= '{window_start}'
  AND TRANSACTION_DATE_ET <  '{window_end}'
GROUP BY 1
ORDER BY 1
"""

# Three years. The feed is sparse - the median SKU has trades in only 3 of any 12
# months - so a 12-month window leaves most SKUs with too few points to read as a
# series. 36 months is what turns those into a line; monthly stays the grain because
# weekly would be emptier still.
DETAIL_MONTHS = 36


def detail_months(as_of: date | None = None) -> list[date]:
    """The drill-down window's month starts, oldest first, ending at ``as_of``."""
    return _month_window(DETAIL_MONTHS, as_of)


def detail_price_history_sql(product_id, as_of: date | None = None) -> str:
    """``DETAIL_PRICE_HISTORY_SQL`` for one product over the drill-down window.

    ``product_id`` is coerced through ``int()`` and the COERCED value is what is
    interpolated, so nothing else can reach the statement. (Bind parameters are
    avoided repo-wide: the pyformat paramstyle chokes on the ``LIKE '%-CSE'``
    patterns in INVENTORY_SQL.) ``as_of`` is validated as a real ``date`` and
    rendered via isoformat(), exactly as ``inventory_sql`` does.
    """
    try:
        pid = int(product_id)
    except (TypeError, ValueError) as exc:
        raise TypeError(f"product_id must be an integer, got {product_id!r}") from exc
    # int() of a float truncates silently, which would query a DIFFERENT product
    # rather than fail. A product id is never fractional, so reject it outright.
    if pid != product_id and not isinstance(product_id, str):
        raise TypeError(f"product_id must be a whole number, got {product_id!r}")
    if as_of is not None and not isinstance(as_of, date):
        raise TypeError(f"as_of must be a date, got {type(as_of).__name__}")
    months = detail_months(as_of)
    return (DETAIL_PRICE_HISTORY_SQL
            .replace("{product_id}", str(pid))
            .replace("{window_start}", months[0].isoformat())
            .replace("{window_end}", _window_end(months, as_of).isoformat()))
