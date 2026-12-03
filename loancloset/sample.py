"""Synthetic sample data and the demo. All names and codes are made up."""
from datetime import date, timedelta

from . import core

DEMO_TODAY = date(2026, 6, 1)

# (item id, category)
ITEMS = [
    ("W-001", "walker"), ("W-002", "walker"), ("W-003", "walker"),
    ("W-004", "walker"), ("W-005", "walker"), ("W-009", "walker"),
    ("C-001", "wheelchair"), ("C-002", "wheelchair"), ("C-003", "wheelchair"),
    ("S-001", "shower chair"), ("S-002", "shower chair"),
    ("K-001", "crutches"), ("K-002", "crutches"),
    ("M-001", "commode"),
]

# Loans that came back: (item, borrower, out, back, what happens after)
RETURNED = [
    ("W-001", "B-001", "2025-12-05", "2025-12-30", "ok"),
    ("W-003", "B-002", "2025-12-10", "2026-01-20", "ok"),
    ("W-005", "B-003", "2025-12-12", "2026-02-01", "ok"),
    ("C-001", "B-004", "2025-12-15", "2026-01-25", "ok"),
    ("S-001", "B-005", "2026-01-05", "2026-02-10", "ok"),
    ("K-001", "B-006", "2026-01-08", "2026-03-01", "ok"),
    ("W-001", "B-007", "2026-01-12", "2026-03-05", "ok"),
    ("W-003", "B-008", "2026-02-01", "2026-03-20", "ok"),
    ("C-001", "B-009", "2026-02-10", "2026-04-01", "ok"),
    ("S-001", "B-010", "2026-02-15", "2026-04-10", "ok"),
    ("K-001", "B-011", "2026-03-05", "2026-04-20", "ok"),
    ("W-005", "B-012", "2026-03-01", "2026-04-25", "ok"),
    ("M-001", "B-013", "2026-03-10", "2026-04-05", "damaged"),
    ("K-002", "B-014", "2026-03-12", "2026-04-15", "retire"),
    ("S-002", "B-015", "2026-04-02", "2026-05-10", "fail"),
    ("C-003", "B-016", "2026-04-15", "2026-05-25", "dirty"),
    ("W-002", "B-018", "2026-04-20", "2026-05-30", "half"),
]
# Loans still open (due dates come from the 60 day default).
OPEN = [
    ("W-004", "B-017", "2026-02-16"),   # 45 days overdue on Jun 01
    ("W-009", "B-022", "2026-03-23"),   # 10 days overdue on Jun 01
    ("C-002", "B-019", "2026-05-20"),   # not overdue
]


def _d(text, plus=0):
    return date.fromisoformat(text) + timedelta(days=plus)


def build(conn):
    """Fill an empty database with 14 items and 20 loans, using the real rules."""
    core.init_db(conn)
    acts = []  # (date, function)

    def at(day, fn):
        acts.append((day, len(acts), fn))

    cat = dict(ITEMS)
    all_steps = lambda i: core.checklists()[cat[i]]["clean"]
    for item, category in ITEMS:
        at(_d("2025-12-01"), lambda c, t, i=item, g=category: core.add(c, t, i, g))
        at(_d("2025-12-02"), lambda c, t, i=item: core.clean(c, t, i, all_steps(i)))
        at(_d("2025-12-03"), lambda c, t, i=item: core.inspect(c, t, i, True))
    for item, who, out, back, end in RETURNED:
        at(_d(out), lambda c, t, i=item, w=who: core.checkout(c, t, i, w))
        cond = "damaged" if end == "damaged" else "ok"
        at(_d(back), lambda c, t, i=item, k=cond: core.return_item(c, t, i, k))
        if end == "damaged":
            at(_d(back, 3), lambda c, t, i=item: core.repair(c, t, i))
        if end == "half":
            at(_d(back, 1), lambda c, t, i=item: core.clean(c, t, i, all_steps(i)[:2]))
            continue
        if end in ("damaged", "ok", "retire", "fail", "dirty"):
            day = _d(back, 4 if end == "damaged" else 1)
            at(day, lambda c, t, i=item: core.clean(c, t, i, all_steps(i)))
        if end == "dirty":
            continue
        if end == "fail":
            at(_d(back, 2), lambda c, t, i=item: core.inspect(
                c, t, i, False, "left rear leg does not lock"))
            continue
        at(_d(back, 5 if end == "damaged" else 2),
           lambda c, t, i=item: core.inspect(c, t, i, True))
        if end == "retire":
            at(_d("2026-05-10"), lambda c, t, i=item: core.retire(
                c, t, i, "frame bent at the hinge"))
    for item, who, out in OPEN:
        at(_d(out), lambda c, t, i=item, w=who: core.checkout(c, t, i, w))
    for day, _, fn in sorted(acts, key=lambda a: (a[0], a[1])):
        fn(conn, day)


def demo_lines(conn, today=DEMO_TODAY):
    """Return the demo text for a database built by build()."""
    lines = core.status_lines(conn, today)
    try:
        core.checkout(conn, today, "W-002", "B-030")
    except core.RuleError as e:
        if e.code != "CLO001":
            raise
        item = core.get_item(conn, "W-002")
        why = core.STATE_WORDS[item["state"]]
        extra = f" ({core.progress(conn, 'W-002')})" \
            if item["state"] == "needs_cleaning" else ""
        lines.append(f"W-002 cannot go out: it is {why}{extra}.")
    return lines
