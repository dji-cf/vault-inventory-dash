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
* Dealernet prices come from the offer feed
  ``DESA_BRONZE.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API`` (asks and
  bids together), as the all-time average CASE offer price
  (``BOXES_PER_CASE > 1``). Each SKU resolves to one Dealernet ``PRODUCT_ID``:
  first by UPC, using the GTINs in Oracle's item master
  (``ORACLE_DATA_PROD.FCT_EGP.EGP_ITEM_RELATIONSHIPS_VL``), then by the
  attribute mapping ``EDP_SILVER.PRODUCT.DEALERNET_SKU_MAPPINGS`` on (category,
  subcategory, box type, year) with a three-tier year fallback — exact, then
  year-1, then year-2 — because split-year products (e.g. 23/24) are mapped as
  2024 while the offers carry 2023. The feed's ' v1' box-type suffix and its
  '(split year)' / '(single year)' category qualifiers are stripped for the
  attribute join. ``year_priority`` records which tier won (0 = UPC).
  The UPC source is Oracle, not ``TOPPS_DATA_PROD.STAGING.STG_SPS__SUPPLIER_ITEM``:
  the deployed app runs as its owner role alone, which cannot read
  ``TOPPS_DATA_PROD``. Oracle keeps one GTIN per item, so a SKU whose Dealernet
  UPC is a different packaging level falls through to the attribute tiers, and
  ``FCT_EGP`` stopped loading on 2026-07-16, so newer items have no GTIN yet.
* Two value measures, on purpose: ``market_value`` is the GROSS
  ``dn_price x qty`` and is what the Current Market Value and Unrealized Gross
  Margin KPIs read; ``wholesale_value`` applies a 0.8 wholesale factor and is
  what the table's WHOLESALE VALUE column and its footer read, along with the
  profit/margin/markup columns derived from it. The KPIs report the market at
  face value while the table reports what a wholesale sale would realize, so
  keep the two bases separate. ``dealernet_price_per_case`` stays the raw
  average.
"""
from __future__ import annotations

from datetime import date

# No bind parameters. The only input is the As-of date, which inventory_sql()
# accepts solely as a ``datetime.date``; everything else user-supplied is
# applied downstream in pandas (transforms.apply_filters).
# Dealernet price CTEs, shared by INVENTORY_SQL (one all-time price per SKU) and
# DN_PRICE_HISTORY_SQL (the same SKU's PRODUCT_ID, priced per month), so the
# sparkline can never pick a different Dealernet product than the row it sits
# in. Ends with the comma that separates it from the next CTE.
#
# Only CASE offers count (BOXES_PER_CASE > 1; PRICE is then the case price), asks
# (For Sale) and bids (Wanted) together. The feed versions box types 'Blaster v1',
# 'Blaster v2', ...; the mapping table names v1 bare ('Blaster') and keeps v2+,
# so only a trailing ' v1' is stripped before the attribute join.
_DN_CTES = """dn_offers AS (
    SELECT
        PRODUCT_ID,
        NAME,
        UPC,
        CATEGORY,
        TRIM(SUBCATEGORY)                                AS subcategory,
        REGEXP_REPLACE(TRIM(BOX_TYPE), ' v1$', '')       AS box_type_norm,
        YEAR_CLEANED,
        PRICE,
        TRANSACTION_DATE_ET
    FROM DESA_BRONZE.SECONDARY_MARKET_ORDERS.DEALERNET_OFFER_HISTORY_API
    WHERE BOXES_PER_CASE > 1
),

dn_product_upc AS (
    -- The feed's UPC column is a comma list; one row per (product, UPC).
    SELECT DISTINCT p.PRODUCT_ID, TRIM(u.value) AS upc
    FROM (SELECT DISTINCT PRODUCT_ID, UPC FROM dn_offers WHERE UPC IS NOT NULL) p,
         LATERAL SPLIT_TO_TABLE(p.UPC, ',') u
),

oracle_item_gtin AS (
    -- GTIN-14 (UPC-12 with a '00' prefix) or EAN codes per Oracle item, keyed
    -- by base SKU (-CSE / -DB stripped, i.e. item_key). Leading zeros are
    -- stripped here and on the feed side so the code lengths line up. The view
    -- carries duplicate reloads, hence DISTINCT.
    SELECT DISTINCT
        REPLACE(REPLACE(i.ITEMBASEPEOITEMNUMBER, '-CSE', ''), '-DB', '') AS BASE_SKU,
        LTRIM(TRIM(r.ITEMRELATIONSHIPBASEPEOCROSSREFERENCE), '0')       AS gtin
    FROM ORACLE_DATA_PROD.FCT_EGP.EGP_ITEM_RELATIONSHIPS_VL r
    JOIN (SELECT DISTINCT ITEMBASEPEOINVENTORYITEMID, ITEMBASEPEOITEMNUMBER
          FROM ORACLE_DATA_PROD.FCT_EGP.EGP_SYSTEM_ITEMS_VL) i
        ON i.ITEMBASEPEOINVENTORYITEMID = r.ITEMRELATIONSHIPBASEPEOINVENTORYITEMID
    WHERE r.ITEMRELATIONSHIPBASEPEOITEMRELATIONSHIPTYPE IN ('GTIN_XREF', 'ITEM_XREF')
),

dn_product_attrs AS (
    -- The feed qualifies some categories ('Soccer (split year)', 'Soccer
    -- (single year)'); the mapping table names them bare.
    SELECT DISTINCT
        PRODUCT_ID,
        REGEXP_REPLACE(CATEGORY, ' [(].*[)]$', '')       AS CATEGORY,
        subcategory,
        box_type_norm,
        YEAR_CLEANED
    FROM dn_offers
),

dn_sku_product AS (
    -- Priority 0: UPC match. A hit on the item's Oracle GTIN names the
    -- Dealernet product outright.
    SELECT DISTINCT
        x.BASE_SKU                                       AS SKU,
        pu.PRODUCT_ID,
        0                                                AS year_priority
    FROM oracle_item_gtin x
    JOIN dn_product_upc pu
        ON x.gtin = LTRIM(pu.upc, '0')

    UNION ALL

    -- Priorities 1-3: attribute mapping at year, year - 1, year - 2 (split-year
    -- products, e.g. 23/24, are mapped as 2024 while the offers carry 2023).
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

dn_prices AS (
    SELECT
        sp.SKU,
        sp.PRODUCT_ID,
        MIN(sp.year_priority)                            AS year_priority,
        MAX(o.NAME)                                      AS dn_product_name,
        AVG(o.PRICE)                                     AS case_price,
        COUNT(*)                                         AS dn_listing_count,
        MAX(o.TRANSACTION_DATE_ET)                       AS dn_latest_date
    FROM (SELECT SKU, PRODUCT_ID, MIN(year_priority) AS year_priority
          FROM dn_sku_product GROUP BY SKU, PRODUCT_ID) sp
    JOIN dn_offers o
        ON o.PRODUCT_ID = sp.PRODUCT_ID
    GROUP BY sp.SKU, sp.PRODUCT_ID
),

dn_prices_deduped AS (
    SELECT
        p.SKU,
        COALESCE(n.ORACLE_SKU_NAME, p.dn_product_name)   AS ORACLE_SKU_NAME,
        p.case_price,
        p.dn_listing_count,
        p.dn_latest_date,
        'DN Live'                                        AS price_source,
        p.year_priority,
        p.PRODUCT_ID                                     AS product_id
    FROM dn_prices p
    LEFT JOIN dn_sku_name n
        ON n.SKU = p.SKU
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY p.SKU
        ORDER BY p.year_priority ASC, p.dn_listing_count DESC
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

    CASE dp.year_priority
        WHEN 0 THEN 'UPC Match'
        WHEN 1 THEN 'Exact Year'
        WHEN 2 THEN 'Split Year (-1)'
        WHEN 3 THEN 'Split Year (-2)'
        ELSE NULL
    END                                                         AS year_match_type,

    -- Gross Dealernet basis, un-rounded: the Current Market Value KPI is
    -- Sum(dn_price * quantity_cases). The 0.8 wholesale discount below belongs
    -- to the WHOLESALE VALUE column (and the profit/margin columns) only; the
    -- KPI stays gross by rule, so do not "unify" the two.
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
LEFT JOIN dn_prices_deduped dp
    ON v.item_key = dp.sku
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
# picks one PRODUCT_ID per SKU, and its case offers are bucketed by ET month.
# That makes each month an exact slice of the row's all-time DN Price / Case.
# A month with no case offers produces no row. The loader keeps that month as a
# gap, never a zero.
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


def trend_months(as_of: date | None = None) -> list[date]:
    """The trend window's month starts, oldest first, ending in the As-of month.

    Live (None) ends in the current calendar month, so the last point covers a
    partial month.
    """
    end = as_of if as_of is not None else date.today()
    y, m = end.year, end.month
    out = []
    for _ in range(TREND_MONTHS):
        out.append(date(y, m, 1))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def dn_price_history_sql(as_of: date | None = None) -> str:
    """``DN_PRICE_HISTORY_SQL`` for the trend window that ends at ``as_of``."""
    if as_of is not None and not isinstance(as_of, date):
        raise TypeError(f"as_of must be a date, got {type(as_of).__name__}")
    months = trend_months(as_of)
    last = months[-1]
    window_end = date(last.year + (last.month == 12), last.month % 12 + 1, 1)
    if as_of is not None:
        # Past snapshot: stop at the month-end itself (exclusive bound = next day).
        window_end = min(window_end, date.fromordinal(as_of.toordinal() + 1))
    return (DN_PRICE_HISTORY_SQL
            .replace("{window_start}", months[0].isoformat())
            .replace("{window_end}", window_end.isoformat()))
