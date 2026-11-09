# vault-value-help

Base: coco/vault-price-rule-switch (016af3f). Source: Marisa Kaplan email 2026-11-04, point 1.

Method: HTML `title="..."` hover tooltip with `escape(...)` (same method already used in style.py). No caption fallback was needed.

## Changes (style.py only)
- style.py:36-38 new constant `VALUE_HELP` = "Market Value = gross Dealernet value (cases x Dealernet case price). Wholesale Value = 80% of Market Value."
- style.py:834-839 `card()` takes optional `tip`; adds `title=` on the outer `stat-card` div when set.
- style.py:863 Current Market Value card passes `tip=VALUE_HELP` (price-rule subtitle unchanged).
- style.py:1074-1076 `_col()` takes optional `tip`, stored as `"tip"`.
- style.py:1114 `wholesale_value` column passes `tip=VALUE_HELP`.
- style.py:1172-1174 `<th>` gets `title=` only when `c.get("tip")` is set.

No numbers, 0.8 factor, queries.py, column order, other cards, or detail panel changed.

## Grep proof
```
style.py:38:   "Wholesale Value = 80% of Market Value.")
style.py:863:  "var(--accent2)", tip=VALUE_HELP)
style.py:1114: tip=VALUE_HELP),
```
`python3 -m py_compile style.py` -> exit 0.

## Self-check notes
- Help text matches the code on this branch: `queries.py:265` `v.quantity_cases * dp.case_price AS market_value`, `queries.py:267` `ROUND(v.quantity_cases * dp.case_price * 0.8, 2) AS wholesale_value`. The task cited `:237` / `:239`. Those were the old line numbers; the price-rule-switch branch moved them.
- `drafts/2026-11-06_feedback_status.md` (the source cited for the email request) is not in this worktree, so the request itself was not checked here.
- `docs/fleet/vault-value-help.md` is untracked, so `git diff --stat 016af3f` lists only `style.py`.
