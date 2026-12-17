"""Checks for the paths that keep the dashboard responsive.

    .venv/bin/python -m unittest discover tests

No Snowflake and no browser: the cache is driven with stub pulls, and the
frame-level checks read the frozen run in ``output/baseline``.
"""
from __future__ import annotations

import functools
import os
import sys
import threading
import time
import unittest
from datetime import date

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import data  # noqa: E402
import queries  # noqa: E402
import style  # noqa: E402
import transforms as tx  # noqa: E402

BASELINE = os.path.join(ROOT, "output", "baseline", "2026-12-04_latest_trade")


def _cache(fresh=0.2, max_stale=1.0, retry_after=0.3) -> data._SwrCache:
    return data._SwrCache(fresh_for=lambda _v: fresh, max_stale=max_stale,
                          retry_after=retry_after)


def _wait_for(predicate, timeout=3.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class Pull:
    """A stub pull: counts calls, can be slow, can fail."""

    def __init__(self, delay=0.0):
        self.calls, self.delay, self.fail = 0, delay, False
        self._lock = threading.Lock()

    def __call__(self):
        with self._lock:
            self.calls += 1
            n = self.calls
        time.sleep(self.delay)
        if self.fail:
            raise RuntimeError("pull failed")
        return f"v{n}"


class SwrCacheTest(unittest.TestCase):
    def test_fresh_value_is_not_pulled_again(self):
        cache, pull = _cache(), Pull()
        self.assertEqual(cache.get("k", pull), "v1")
        self.assertEqual(cache.get("k", pull), "v1")
        self.assertEqual(pull.calls, 1)

    def test_stale_value_is_served_at_once_and_refreshed_behind(self):
        cache, pull = _cache(), Pull()
        cache.get("k", pull)
        time.sleep(0.25)                      # past fresh, inside max_stale
        pull.delay = 0.3                      # the re-pull is slow...
        started = time.monotonic()
        self.assertEqual(cache.get("k", pull), "v1")
        self.assertLess(time.monotonic() - started, 0.1)   # ...and nobody waits for it
        self.assertTrue(_wait_for(lambda: cache.get("k", pull) == "v2"))
        self.assertEqual(pull.calls, 2)

    def test_only_one_background_pull_at_a_time(self):
        cache, pull = _cache(), Pull()
        cache.get("k", pull)
        time.sleep(0.25)
        pull.delay = 0.2
        for _ in range(20):
            cache.get("k", pull)
        self.assertTrue(_wait_for(lambda: cache.get("k", pull) == "v2"))
        self.assertEqual(pull.calls, 2)

    def test_value_past_max_stale_blocks_on_a_new_pull(self):
        cache, pull = _cache(fresh=0.05, max_stale=0.15), Pull()
        cache.get("k", pull)
        time.sleep(0.2)
        self.assertEqual(cache.get("k", pull), "v2")

    def test_failed_background_pull_keeps_the_value_and_backs_off(self):
        cache, pull = _cache(fresh=0.05, max_stale=5.0, retry_after=0.4), Pull()
        cache.get("k", pull)
        time.sleep(0.1)
        pull.fail = True
        with self.assertLogs(data._LOG, level="ERROR"):
            self.assertEqual(cache.get("k", pull), "v1")
            self.assertTrue(_wait_for(lambda: pull.calls == 2))
            self.assertTrue(_wait_for(lambda: "k" not in cache._pulling))
        for _ in range(10):                   # inside the back-off: not retried
            self.assertEqual(cache.get("k", pull), "v1")
        self.assertEqual(pull.calls, 2)
        pull.fail = False
        time.sleep(0.45)                      # back-off over: retried, and it lands
        cache.get("k", pull)
        self.assertTrue(_wait_for(lambda: cache.get("k", pull) == "v3"))

    def test_failed_blocking_pull_raises(self):
        cache, pull = _cache(), Pull()
        pull.fail = True
        with self.assertRaises(RuntimeError):
            cache.get("k", pull)
        pull.fail = False
        self.assertEqual(cache.get("k", pull), "v2")

    def test_a_pull_that_fails_while_others_wait_is_not_run_again(self):
        cache, pull = _cache(), Pull(delay=0.2)
        pull.fail = True
        with self.assertLogs(data._LOG, level="ERROR"):
            cache.warm("k", pull)             # the cold-start background pull...
            time.sleep(0.05)
            with self.assertRaises(RuntimeError):
                cache.get("k", pull)          # ...which the page is waiting on
        self.assertEqual(pull.calls, 1)
        pull.fail = False
        self.assertEqual(cache.get("k", pull), "v2")   # a later call does retry

    def test_sessions_arriving_together_share_one_pull(self):
        cache, pull = _cache(), Pull(delay=0.2)
        got = []
        threads = [threading.Thread(target=lambda: got.append(cache.get("k", pull)))
                   for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(got, ["v1"] * 8)
        self.assertEqual(pull.calls, 1)

    def test_warm_runs_beside_the_caller_and_get_joins_it(self):
        cache, pull = _cache(), Pull(delay=0.2)
        started = time.monotonic()
        cache.warm("k", pull)
        self.assertLess(time.monotonic() - started, 0.05)   # warm() does not wait
        self.assertEqual(cache.get("k", pull), "v1")         # get() joins that pull
        self.assertEqual(pull.calls, 1)
        cache.warm("k", pull)                                # fresh: nothing to do
        time.sleep(0.05)
        self.assertEqual(pull.calls, 1)

    def test_clear_forces_a_pull_made_after_it(self):
        cache, pull = _cache(fresh=0.05, max_stale=5.0), Pull()
        cache.get("k", pull)
        time.sleep(0.1)
        pull.delay = 0.2
        cache.get("k", pull)                  # starts background pull #2
        self.assertTrue(_wait_for(lambda: pull.calls == 2))
        cache.clear()                         # Refresh, while #2 is in flight
        self.assertEqual(cache.get("k", pull), "v3")   # not #2, which predates the click
        self.assertEqual(cache.get("k", pull), "v3")

    def test_degraded_snapshot_is_refreshed_sooner(self):
        ok = data.Snapshot(pd.DataFrame(), None, {}, {}, None)
        bad = data.Snapshot(pd.DataFrame(), None, {}, {}, RuntimeError("history"))
        self.assertEqual(data._fresh_seconds(ok), data._FRESH_FOR.total_seconds())
        self.assertEqual(data._fresh_seconds(bad), data._RETRY_AFTER.total_seconds())
        self.assertLess(data._FRESH_FOR, data._MAX_STALE)


def _baseline_inventory() -> pd.DataFrame:
    raw = pd.read_csv(os.path.join(BASELINE, "inventory.csv"))
    return data._clean_inventory(raw)


def _browser_order(ranks: list, n: int, ascending: bool) -> list[int]:
    """Port of the comparator in interactive._JS: nulls last, ties by position."""
    def cmp(a, b):
        ra, rb = ranks[a], ranks[b]
        if ra is None or rb is None:
            return ((ra is None) - (rb is None)) or (a - b)
        return ((ra - rb) if ascending else (rb - ra)) or (a - b)
    return sorted(range(n), key=functools.cmp_to_key(cmp))


class SortRanksTest(unittest.TestCase):
    """The browser's sort must land on exactly the order pandas produces."""

    def test_rank_order_equals_sort_view_for_every_column(self):
        df, _hidden = tx.drop_empty_skus(_baseline_inventory())
        cols = [k for k, _h in style.SORT_OPTIONS]
        frames = {
            "all": df,
            "baseball": tx.apply_filters(df, selections={"f_brand_bucket": "Baseball"}),
            "no price": tx.apply_filters(df, mapping="O"),
            "search": tx.apply_filters(df, search="chrome"),
        }
        for name, flt in frames.items():
            ranks = tx.sort_ranks(flt, cols)
            for col in cols:
                for ascending in (True, False):
                    want = [flt.index.get_loc(i)
                            for i in tx.sort_view(flt, col, ascending).index]
                    got = _browser_order(ranks[col], len(flt), ascending)
                    self.assertEqual(got, want, f"{name} / {col} / asc={ascending}")

    def test_rows_carry_their_unsorted_position(self):
        df, _hidden = tx.drop_empty_skus(_baseline_inventory())
        flt = tx.apply_filters(df, selections={"f_brand_bucket": "Baseball"})
        view = tx.sort_view(flt, "inventory_value", False)
        html = style.product_table_html(view, tx.table_totals(flt), selected=None,
                                        sort_col="inventory_value", sort_asc=False,
                                        base=flt)
        positions = [int(chunk.split('"', 1)[0]) for chunk in html.split('data-i="')[1:]]
        self.assertEqual(positions, [flt.index.get_loc(i) for i in view.index])


class PriceHistoryTest(unittest.TestCase):
    def test_sql_takes_only_whole_number_ids(self):
        sql = queries.price_history_sql([13181, 10646.0, "10630", 13181], date(2026, 11, 30))
        self.assertIn("PRODUCT_ID IN (10630, 10646, 13181)", sql)
        self.assertIn("TRANSACTION_DATE_ET >= '2023-12-01'", sql)
        self.assertIn("TRANSACTION_DATE_ET <  '2026-12-01'", sql)
        for bad in ([1.5], ["1; DROP TABLE x"], [None]):
            with self.assertRaises(TypeError):
                queries.price_history_sql(bad)
        with self.assertRaises(ValueError):
            queries.price_history_sql([])

    def test_trend_window_is_the_tail_of_the_detail_window(self):
        for as_of in (None, date(2026, 11, 30), date(2026, 1, 31)):
            self.assertEqual(queries.trend_months(as_of),
                             queries.detail_months(as_of)[-queries.TREND_MONTHS:])

    def test_one_result_feeds_the_sparkline_and_the_chart(self):
        as_of = date(2026, 11, 30)
        inv = pd.DataFrame({"item_key": ["A", "A", "B", "C"],
                            "dn_product_id": pd.array([1, pd.NA, 2, pd.NA], dtype="Int64")})
        hist = pd.DataFrame({
            "PRODUCT_ID": [1, 1, 1, 2],
            "MONTH_START": [date(2024, 3, 1), date(2026, 9, 1), date(2026, 11, 1),
                            date(2024, 6, 1)],
            "CASE_PRICE": [100.0, 120.0, 150.0, 80.0],
            "N_OFFERS": [2, 1, 3, 4],
        })
        trends, details = data._price_history(hist, inv, as_of)

        # Product 1 traded inside the last year: both rows of item A get its line.
        months, prices = trends["A"]
        self.assertEqual(months, queries.trend_months(as_of))
        self.assertEqual([p for p in prices if not pd.isna(p)], [120.0, 150.0])
        self.assertTrue(pd.isna(prices[-2]))             # Oct 2026: a gap, never a zero
        # Product 2 last traded in 2024: a chart, but no sparkline. C is unmapped.
        self.assertNotIn("B", trends)
        self.assertNotIn("C", trends)

        d_months, d_prices, d_counts = details[1]
        self.assertEqual(d_months[0], date(2024, 3, 1))  # leading empty months trimmed
        self.assertEqual(d_months[-1], date(2026, 11, 1))
        self.assertEqual((d_prices[0], d_counts[0]), (100.0, 2))
        self.assertEqual(sum(d_counts), 6)
        self.assertEqual(details[2][0][0], date(2024, 6, 1))
        self.assertEqual(data._price_history(hist.iloc[0:0], inv, as_of), ({}, {}))


if __name__ == "__main__":
    unittest.main()


class PriceRuleSqlTest(unittest.TestCase):
    """The stale-case rule and the outlier guard are in the SQL the app runs."""

    def setUp(self):
        self.sql = queries.inventory_sql()

    def test_no_placeholder_left(self):
        for ph in ("{case_stale_days}", "{outlier_factor}", "{snapshot_filter}"):
            self.assertNotIn(ph, self.sql)
        self.assertNotIn("{case_stale_days}", queries.inventory_sql(date(2026, 11, 30)))

    def test_stale_case_rule_uses_the_constant(self):
        self.assertIn(f"> {queries.DN_CASE_STALE_DAYS}))", self.sql)
        self.assertIn("DATEDIFF('day', b.last_case_date, b.last_box_date)", self.sql)
        self.assertIn("IFF(c.use_box, c.box_case_price, c.last_case_price)", self.sql)

    def test_outlier_guard_uses_the_constant(self):
        f = queries.DN_OUTLIER_FACTOR
        self.assertIn(f"BETWEEN m.med_price / {f} AND m.med_price * {f}", self.sql)

    def test_price_source_labels_unchanged(self):
        self.assertIn("'DN Box Trade', 'DN Case Trade'", self.sql)


class RoyaltyTest(unittest.TestCase):
    """transforms.apply_royalty on the frozen baseline, with stub rates."""

    def setUp(self):
        self.inv = _baseline_inventory()
        sku9 = self.inv["item_number"].astype(str).str[:9].drop_duplicates()
        # Every SKU base but the first two gets 20%; those two must fall back.
        self.missing = list(sku9.iloc[:2])
        self.rates = pd.DataFrame({
            "SKU9": sku9.iloc[2:].values,
            "ROYALTY_PRODUCT_GROUP": "Test PG", "ROYALTY_LEAGUE": "Test",
            "LICENSOR1_RATE": 0.12, "LICENSOR2_RATE": 0.08, "ROYALTY_RATE": 0.20,
            "ROYALTY_MATCH": "Pricing tool name",
        })

    def test_grain_and_pre_royalty_columns_are_kept(self):
        out = tx.apply_royalty(self.inv, self.rates)
        self.assertEqual(len(out), len(self.inv))
        pd.testing.assert_series_equal(
            out["total_potential_profit_pre_royalty"], self.inv["total_potential_profit"],
            check_names=False)

    def test_profit_nets_royalty_and_freight(self):
        out = tx.apply_royalty(self.inv, self.rates)
        priced = out[out["wholesale_value"].notna()]
        expect = (priced["wholesale_value"] - priced["inventory_value"]
                  - priced["wholesale_value"] * priced["royalty_rate"]
                  - priced["wholesale_value"] * tx.FREIGHT_PCT)
        self.assertTrue(((priced["total_potential_profit"] - expect).abs() < 0.01).all())
        unpriced = out[out["wholesale_value"].isna()]
        self.assertTrue(unpriced["total_potential_profit"].isna().all())

    def test_unmatched_sku_never_gets_zero(self):
        out = tx.apply_royalty(self.inv, self.rates)
        miss = out[out["sku9"].isin(self.missing)]
        self.assertTrue((miss["royalty_rate"] > 0).all())
        self.assertTrue(miss["royalty_rate_source"].isin(["Brand average", "Vault average"]).all())
        self.assertTrue((out.loc[~out["sku9"].isin(self.missing), "royalty_rate_source"]
                         == "Product group").all())

    def test_failed_pull_reads_no_rate(self):
        out = tx.apply_royalty(self.inv, None)
        self.assertTrue((out["royalty_rate_source"] == "No rate").all())
        self.assertEqual(tx.royalty_summary(out)["none"], len(out))

    def test_duplicate_rates_are_refused(self):
        dup = pd.concat([self.rates, self.rates.iloc[:1]])
        with self.assertRaises(ValueError):
            tx.apply_royalty(self.inv, dup)

    def test_kpi_margin_ties_to_footer_parts(self):
        out = tx.apply_royalty(self.inv, self.rates)
        c = tx.stat_cards(out)
        self.assertAlmostEqual(
            c["margin"],
            out["wholesale_value"].sum() - out["inventory_value"].sum()
            - out["royalty_cost"].sum() - out["freight_cost"].sum(), places=2)

    def test_snapshot_panel_renders_royalty(self):
        out = tx.apply_royalty(self.inv, self.rates)
        row = out[out["wholesale_value"].notna()
                  & (out["royalty_rate_source"] == "Product group")].iloc[0]
        html = style.detail_panel_html(row)
        self.assertIn("Royalty Rate", html)
        self.assertIn("20.00%", html)
        self.assertIn("12.00% + 8.00%", html)
