"""The clickable, sortable product table and the click-to-filter charts, via
``st.components.v2``.

Custom Components v2 (Streamlit >= 1.51) render frameless with bidirectional
data flow. The component is defined with inline HTML/CSS/JS only, which is the
one form Streamlit-in-Snowflake supports: no asset directories, and the content
security policy forbids external scripts and ``eval`` — neither is used here.

The component renders in a shadow DOM (``isolate_styles`` is never passed, so the
isolating default applies). That is why the table CSS ships via ``css=`` — page
styles cannot pierce a shadow root — and why the JS must write into the
``.mount`` child rather than ``parentElement``, which would wipe the injected
``<style>``.

Two triggers travel back to Python:

``select``
    a ``tbody tr[data-key]`` click — the item number of the clicked row.
``sort``
    a ``thead th[data-sort]`` click — the column and direction to sort by. This
    is what keeps the template's sortable headers working without inline
    ``onclick`` handlers, which the SiS content-security policy rejects.

Both are applied IN THE BROWSER first — the rows are re-ordered and the clicked
row is highlighted the instant the click lands — and then sent to Python, which
stays the owner of the state: its next render of the table is the same picture,
so nothing visibly changes when it arrives. A header sort therefore costs the
reader no round trip at all, where it used to wait on two script runs.

Each trigger is handed to an ``on_<name>_change`` callback (see ``fired``), which
runs BEFORE the script body, so the app can write the new state where every
widget will read it and the click costs one script run.

The chart component is ONE definition mounted once per chart, under distinct
keys, and sends one trigger:

``pick``
    a click, or Enter / Space, on any ``[data-pick]`` element (a donut arc, a
    legend row, a bar row) — the category label, which the app applies as that
    chart's page filter. Its SVG is set through ``innerHTML`` in the shadow
    root, so ``st.html``'s DOMPurify never sees it.
"""
from __future__ import annotations

import streamlit as st

from style import CHART_CSS, TABLE_CSS

_SHELL_HTML = '<div class="fct"><div class="mount"></div></div>'

def fired(key: str, name: str) -> str | None:
    """Inside an ``on_<name>_change`` callback: the value trigger ``name`` fired with.

    A callback runs before the script body, so this is the only place a click can
    be turned into session state that the widgets built later in the SAME run
    will read. Taking the value here also marks it handled, so ``table`` /
    ``chart`` do not hand it to the script body a second time.

    Returns ``None`` when the value is not readable from a callback. The script
    body then still receives it from ``table`` / ``chart`` and applies it the
    slower way (stash, then rerun), so a click is never lost.
    """
    try:
        raw = st.session_state[key][name]
    except Exception:  # noqa: BLE001 - absent key / trigger: let the body handle it
        return None
    if not isinstance(raw, str):
        return None
    st.session_state[f"_fired_{key}_{name}"] = raw
    return raw


def _unhandled(key: str, name: str, raw):
    """``raw`` unless a callback already took it through ``fired`` in this run."""
    handled = st.session_state.pop(f"_fired_{key}_{name}", None)
    return raw if isinstance(raw, str) and raw != handled else None


def _label(raw: str) -> str:
    """Strip the ``#time.counter`` suffix the JS adds to make every click unique.

    rsplit, so a ``#`` inside a label or an item number can never truncate it.
    """
    return raw.rsplit("#", 1)[0]


def row_key(raw: str) -> str:
    """The item number in a ``select`` trigger value."""
    return _label(raw)


def sort_request(raw: str) -> tuple[str, bool] | None:
    """``(column_key, ascending)`` from a ``sort`` trigger value, or ``None``."""
    col, sep, direction = _label(raw).rpartition(":")
    if not sep or direction not in ("asc", "desc"):
        return None
    return col, direction == "asc"


# Re-runs whenever the mounted data changes: re-render the table, rebind the row
# and header listeners, and (one-shot, Python-controlled) scroll into view.
_JS = """
export default function ({ data, setTriggerValue, parentElement }) {
  const mount = parentElement.querySelector('.mount');
  // Python's render replaces the DOM a moment after a click the browser has
  // already applied (see below). Keep the reader where they were: always
  // sideways - the columns never change - and vertically when the same number
  // of rows comes back, i.e. a sort or a row pick rather than a new filter.
  const old = mount.querySelector('.table-wrap');
  const keep = old && { left: old.scrollLeft, top: old.scrollTop,
                        rows: old.querySelectorAll('tbody tr[data-key]').length };
  mount.innerHTML = data.html;
  const wrap = mount.querySelector('.table-wrap');
  // rows-per-view cap: bound the table height and scroll the overflow (null = uncapped)
  if (wrap && data.maxHeight) {
    wrap.classList.add('scrollable');
    wrap.style.maxHeight = data.maxHeight + 'px';
  }
  const tbody = mount.querySelector('tbody');
  const rows = Array.from(mount.querySelectorAll('tbody tr[data-key]'));
  if (wrap && keep) {
    wrap.scrollLeft = keep.left;
    if (keep.rows === rows.length) wrap.scrollTop = keep.top;
  }
  // Date.now() plus a counter makes every click a NEW value. A trigger only
  // fires on CHANGE, so the same header twice (a direction flip) or the same row
  // twice (open, then close) must not repeat a value Python has already seen.
  let n = 0;
  const stamp = () => '#' + Date.now() + '.' + (++n);

  // Row pick: highlight at once; Python opens (or closes) the drill-down.
  rows.forEach((tr) => {
    tr.addEventListener('click', () => {
      const wasOpen = tr.classList.contains('selected');
      rows.forEach((r) => r.classList.remove('selected'));
      if (!wasOpen) tr.classList.add('selected');
      setTriggerValue('select', tr.getAttribute('data-key') + stamp());
    });
  });

  // Header sort, applied HERE before Python hears of it. data.ranks[col][i] is
  // row i's rank in ascending order (null = no value), i being the row's data-i:
  // its position in the unsorted frame. Ordering by rank, nulls last, ties by i,
  // is exactly the stable sort Python runs (transforms.sort_view), so the table
  // Python sends back is the one already on screen.
  const headers = Array.from(mount.querySelectorAll('thead th[data-sort]'));
  let sortCol = data.sortCol, sortAsc = data.sortAsc;
  const reorder = (col, asc) => {
    const rank = (data.ranks || {})[col];
    if (!rank || !tbody) return;
    const keyed = rows.map((tr) => ({ tr, i: Number(tr.getAttribute('data-i')) }));
    keyed.sort((a, b) => {
      const ra = rank[a.i], rb = rank[b.i];
      if (ra === null || rb === null) return (ra === null) - (rb === null) || a.i - b.i;
      return (asc ? ra - rb : rb - ra) || a.i - b.i;
    });
    tbody.append(...keyed.map((k) => k.tr));   // moves the nodes; listeners stay bound
    headers.forEach((th) => {
      const on = th.getAttribute('data-sort') === col;
      th.classList.toggle('sorted', on);
      const arrow = th.querySelector('.sort-arrow');
      if (arrow) {
        arrow.textContent = on ? (asc ? '↑' : '↓') : '↕';
        arrow.style.opacity = on ? '' : '.3';
      }
    });
    if (wrap) wrap.scrollTop = 0;
  };
  headers.forEach((th) => {
    th.addEventListener('click', () => {
      const col = th.getAttribute('data-sort');
      // Clicking the ACTIVE column flips direction, matching the template's
      // sortBy(); a fresh column starts in its own default direction (data-dir).
      const asc = col === sortCol ? !sortAsc : th.getAttribute('data-dir') === 'asc';
      sortCol = col; sortAsc = asc;
      reorder(col, asc);
      // The value is the STATE to reach, not "this header was clicked", so if two
      // quick clicks reach Python as one event it still lands where the screen is.
      setTriggerValue('sort', col + ':' + (asc ? 'asc' : 'desc') + stamp());
    });
  });
  if (data.scroll) {
    const el = wrap || mount.firstElementChild;
    // ~80ms lets layout settle before scrolling
    if (el) setTimeout(() => el.scrollIntoView({ behavior: 'smooth', block: 'start' }), 80);
  }
}
"""

_renderer = st.components.v2.component("vault_table", html=_SHELL_HTML,
                                       css=TABLE_CSS, js=_JS)


def _noop() -> None:
    """Registers a trigger that has no callback of its own."""


def table(html: str, *, key: str, ranks: dict, sort_col: str, sort_asc: bool,
          scroll: bool = False, max_height: int | None = None,
          on_select=None, on_sort=None) -> tuple[str | None, tuple[str, bool] | None]:
    """Mount the table; return ``(clicked_row_key, sort_request)``.

    ``ranks`` is ``transforms.sort_ranks`` over the unsorted frame and
    ``sort_col`` / ``sort_asc`` the order ``html`` is already in; with them the
    component sorts in the browser on a header click.

    ``on_select`` / ``on_sort`` are callbacks that take the click through
    ``fired``. Both returned values are then ``None``: they are non-``None`` only
    for a click no callback took, on the script run that click caused (trigger
    values are transient), and are how the app's slower path picks it up.
    ``sort_request`` is ``(column_key, ascending)``.

    ``max_height`` (px) caps the scroll container for the rows-per-view control;
    ``None`` leaves it uncapped and renders every row.
    """
    res = _renderer(
        key=key,
        data={"html": html, "scroll": scroll, "maxHeight": max_height,
              "ranks": ranks, "sortCol": sort_col, "sortAsc": sort_asc},
        on_select_change=on_select or _noop,
        on_sort_change=on_sort or _noop,
    )
    # ComponentResult is a dict subclass holding ONLY the keys that currently have
    # values, and trigger values are transient. A trigger that has never fired is
    # therefore absent, and attribute access (res.sort) raises AttributeError on
    # first render — so read both with .get().
    sort_raw = _unhandled(key, "sort", res.get("sort"))
    select_raw = _unhandled(key, "select", res.get("select"))
    return (row_key(select_raw) if select_raw else None,
            sort_request(sort_raw) if sort_raw else None)


# Re-runs whenever the mounted HTML changes: re-render the chart and rebind the
# listeners. Only [data-pick] elements are bound, so a label the app left
# unpickable is inert. Enter / Space on a focused row does what a click does.
_CHART_JS = """
export default function ({ data, setTriggerValue, parentElement }) {
  const mount = parentElement.querySelector('.mount');
  mount.innerHTML = data.html;
  // Date.now() plus a counter makes every click a NEW value, so re-picking the
  // same label (on, off, on) still reaches Python. The counter alone would not
  // do: it resets whenever this function re-runs, which is on every data change,
  // so "label#1" would recur after a pick and unpick round trip.
  let n = 0;
  const fire = (el) => setTriggerValue('pick',
      el.getAttribute('data-pick') + '#' + Date.now() + '.' + (++n));
  mount.querySelectorAll('[data-pick]').forEach((el) => {
    el.addEventListener('click', () => fire(el));
    el.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fire(el); }
    });
  });
}
"""

# One definition, mounted once per chart. The mount's default height="content"
# sizes the frameless host to the card, so no explicit height is needed.
_chart_renderer = st.components.v2.component("vault_chart", html=_SHELL_HTML,
                                              css=CHART_CSS, js=_CHART_JS)


def chart(html: str, *, key: str, on_pick=None) -> str | None:
    """Mount one chart; return the clicked category label, or ``None``.

    ``on_pick`` is a callback that takes the click through ``fired``; the return
    value is then ``None``. It is non-``None`` only for a click no callback took,
    on the script run that click caused. ``key`` must be unique per chart, and
    must not start with ``f_`` or ``sort_``: the widget CSS matches those
    prefixes.
    """
    res = _chart_renderer(key=key, data={"html": html}, on_pick_change=on_pick or _noop)
    raw = _unhandled(key, "pick", res.get("pick"))   # .get(): see the comment in table()
    return pick_label(raw) if raw else None


def pick_label(raw: str) -> str:
    """The category label in a ``pick`` trigger value."""
    return _label(raw)


# ── drill-down scroll anchor ─────────────────────────────────────────────────
# A write-only component: no CSS, no triggers, and an empty host div, so it adds
# effectively no height to the page. It is mounted immediately BEFORE the
# drill-down panel and scrolls to its OWN position, because the panel is a
# separate st.html element that this component's shadow root cannot reach.
_SCROLL_JS = """
export default function ({ data, parentElement }) {
  if (!data.scroll) return;
  // parentElement is the component's SHADOW ROOT, not an element: it has no
  // geometry and no scrollIntoView. Its .host is the element on the page.
  const host = parentElement.host || parentElement;
  // Streamlit scrolls <main>, not the window, and its 53px header floats OVER the
  // top of that scroll area - so scroll the container by hand with room left for
  // the header rather than calling scrollIntoView, whose scroll-margin Chrome
  // ignores on a zero-height target like this one.
  const HEADER_PX = 65;
  const scroller = (() => {
    for (let el = host.parentElement; el; el = el.parentElement) {
      const oy = getComputedStyle(el).overflowY;
      if ((oy === 'auto' || oy === 'scroll') && el.scrollHeight > el.clientHeight) return el;
    }
    return document.scrollingElement || document.documentElement;
  })();
  // Scrolled TWICE on purpose. The first pass (~80ms, as in the table hook above)
  // fires as soon as layout settles; at that point the panel below may not have
  // been laid out yet, so the container is still short and the browser clamps the
  // scroll early. The second pass, once the panel has height, lands it properly.
  const go = () => {
    const top = scroller.scrollTop + host.getBoundingClientRect().top
                - scroller.getBoundingClientRect().top - HEADER_PX;
    scroller.scrollTo({ top, behavior: 'smooth' });
  };
  setTimeout(go, 80);
  setTimeout(go, 400);
}
"""

_scroll_renderer = st.components.v2.component("vault_scroll",
                                              html='<div class="mount"></div>',
                                              js=_SCROLL_JS)


def scroll_anchor(*, key: str, scroll: bool, nonce: str = "") -> None:
    """Scroll the page to this point when ``scroll`` is True.

    ``scroll`` is the one-shot guard: it keeps an ordinary re-mount (the panel
    opened from the dropdown, or any later rerun with it still open) from yanking
    the page. ``nonce`` must CHANGE on every click that should scroll — the JS
    re-runs only when ``data`` changes, so a second click while the flag is
    already True would otherwise be swallowed as "no change", the same reason the
    sort trigger carries a counter suffix.
    """
    _scroll_renderer(key=key, data={"scroll": scroll, "nonce": nonce})
