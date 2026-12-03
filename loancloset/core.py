"""Rules for the loan closet. Every state change goes through this file."""
import csv
import json
import os
import re
import sqlite3
from datetime import date, timedelta

from . import config

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

STATES = ["ready", "on_loan", "needs_cleaning", "needs_inspection",
          "needs_repair", "retired"]

# The only moves an item can make. "ready" appears only after needs_inspection.
ALLOWED = {
    "ready": {"on_loan", "retired"},
    "on_loan": {"needs_cleaning", "needs_repair"},
    "needs_cleaning": {"needs_inspection", "retired"},
    "needs_inspection": {"ready", "needs_repair", "retired"},
    "needs_repair": {"needs_cleaning", "retired"},
    "retired": set(),
}

# Words for messages ("W-001 is waiting for cleaning").
STATE_WORDS = {
    "ready": "ready",
    "on_loan": "out on loan",
    "needs_cleaning": "waiting for cleaning",
    "needs_inspection": "waiting for inspection",
    "needs_repair": "waiting for repair",
    "retired": "retired",
}
# Words for the status lines.
COUNT_WORDS = dict(STATE_WORDS, on_loan="on loan")

BORROWER_RE = re.compile(r"[A-Z]-?\d{3,6}")

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS loans (
    loan_id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(item_id),
    borrower TEXT NOT NULL,
    out_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    back_date TEXT
);
CREATE TABLE IF NOT EXISTS steps (
    step_id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL REFERENCES items(item_id),
    loan_id INTEGER REFERENCES loans(loan_id),
    kind TEXT NOT NULL CHECK (kind IN ('clean', 'inspect')),
    name TEXT NOT NULL,
    done_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    item_id TEXT NOT NULL REFERENCES items(item_id),
    from_state TEXT,
    to_state TEXT NOT NULL,
    detail TEXT NOT NULL
);
"""


class RuleError(Exception):
    """A rule blocked the action. exit_code 1 = rule, 2 = unknown item."""

    def __init__(self, code, message, exit_code=1):
        super().__init__(f"{message} ({code})")
        self.code = code
        self.message = message
        self.exit_code = exit_code


# ---------- dates and text ----------

def md(iso):
    d = date.fromisoformat(iso)
    return f"{MONTHS[d.month - 1]} {d.day:02d}"


def long_date(d):
    return f"{MONTHS[d.month - 1]} {d.day:02d}, {d.year}"


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


# ---------- database ----------

def connect(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)


def checklists():
    path = os.path.join(os.path.dirname(__file__), "checklists.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def log_event(conn, today, item_id, from_state, to_state, detail):
    conn.execute(
        "INSERT INTO events (ts, item_id, from_state, to_state, detail)"
        " VALUES (?, ?, ?, ?, ?)",
        (today.isoformat(), item_id, from_state, to_state, detail))


def get_item(conn, item_id):
    row = conn.execute(
        "SELECT item_id, category, note, state FROM items WHERE item_id = ?",
        (item_id,)).fetchone()
    if row is None:
        raise RuleError("CLO004", f"{item_id} is not in the closet.", 2)
    return {"item_id": row[0], "category": row[1], "note": row[2], "state": row[3]}


def _move(conn, today, item, to_state, detail):
    """Change state and write the event. Call inside a transaction."""
    frm = item["state"]
    if to_state not in ALLOWED[frm]:
        raise RuleError("CLO008", f"{item['item_id']} is {STATE_WORDS[frm]}, "
                        f"so this action is not allowed.")
    conn.execute("UPDATE items SET state = ? WHERE item_id = ?",
                 (to_state, item["item_id"]))
    log_event(conn, today, item["item_id"], frm, to_state, detail)
    item["state"] = to_state


def _cycle(conn, item_id):
    """The return that the current cleaning belongs to (None = intake)."""
    return conn.execute("SELECT MAX(loan_id) FROM loans WHERE item_id = ?",
                        (item_id,)).fetchone()[0]


def _done_names(conn, item_id, kind):
    rows = conn.execute(
        "SELECT name FROM steps WHERE item_id = ? AND kind = ? AND loan_id IS ?",
        (item_id, kind, _cycle(conn, item_id))).fetchall()
    return {r[0] for r in rows}


def _required(item, kind):
    return checklists()[item["category"]][kind]


def progress(conn, item_id):
    """Text such as '2 of 4 steps done' for the current cleaning."""
    item = get_item(conn, item_id)
    need = _required(item, "clean")
    done = _done_names(conn, item_id, "clean")
    return f"{len([s for s in need if s in done])} of {len(need)} steps done"


# ---------- actions ----------

def add(conn, today, item_id, category, note=""):
    if category not in checklists():
        raise RuleError("CLO004", f"'{category}' is not a known category. "
                        f"Known: {', '.join(checklists())}.", 2)
    with conn:
        if conn.execute("SELECT 1 FROM items WHERE item_id = ?",
                        (item_id,)).fetchone():
            raise RuleError("CLO008", f"{item_id} is already in the closet.")
        # A new item must be cleaned and inspected like any returned item.
        conn.execute("INSERT INTO items (item_id, category, note, state)"
                     " VALUES (?, ?, ?, 'needs_cleaning')",
                     (item_id, category, note))
        log_event(conn, today, item_id, None, "needs_cleaning",
                  f"added to the closet as {category}")


def checkout(conn, today, item_id, borrower, days=None):
    days = config.LOAN_DAYS if days is None else days
    if days < 1:
        raise ValueError("days must be 1 or more")
    item = get_item(conn, item_id)
    if item["state"] != "ready":
        raise RuleError("CLO001", f"{item_id} is {STATE_WORDS[item['state']]}.")
    if not BORROWER_RE.fullmatch(borrower):
        raise RuleError("CLO007", "A borrower code looks like B-017: one letter, "
                        "an optional dash, then 3 to 6 digits.")
    due = today + timedelta(days=days)
    with conn:
        conn.execute("INSERT INTO loans (item_id, borrower, out_date, due_date)"
                     " VALUES (?, ?, ?, ?)",
                     (item_id, borrower, today.isoformat(), due.isoformat()))
        _move(conn, today, item, "on_loan",
              f"lent to {borrower}, due {md(due.isoformat())}")
    return due


def return_item(conn, today, item_id, condition="ok"):
    if condition not in ("ok", "damaged"):
        raise ValueError("condition must be ok or damaged")
    item = get_item(conn, item_id)
    if item["state"] != "on_loan":
        raise RuleError("CLO003", f"{item_id} is not out on loan "
                        f"(it is {STATE_WORDS[item['state']]}).")
    with conn:
        loan_id, borrower = conn.execute(
            "SELECT loan_id, borrower FROM loans"
            " WHERE item_id = ? AND back_date IS NULL", (item_id,)).fetchone()
        conn.execute("UPDATE loans SET back_date = ? WHERE loan_id = ?",
                     (today.isoformat(), loan_id))
        if condition == "damaged":
            _move(conn, today, item, "needs_repair",
                  f"returned by {borrower}, damaged")
        else:
            _move(conn, today, item, "needs_cleaning", f"returned by {borrower}")
    return item["state"]


def _check_names(item, names):
    valid = _required(item, "clean")
    lookup = {v.lower(): v for v in valid}
    out = []
    for n in names:
        key = n.strip().lower()
        if key not in lookup:
            raise RuleError("CLO006", f"'{n.strip()}' is not a cleaning step for "
                            f"{item['category']}. Valid steps: {'; '.join(valid)}.")
        out.append(lookup[key])
    return out


def clean(conn, today, item_id, names):
    """Record cleaning steps. Returns (new steps, steps done, steps total, state)."""
    item = get_item(conn, item_id)
    names = _check_names(item, names)
    if item["state"] != "needs_cleaning":
        raise RuleError("CLO008", f"{item_id} is {STATE_WORDS[item['state']]}, "
                        "so no cleaning steps are due.")
    with conn:
        cycle = _cycle(conn, item_id)
        have = _done_names(conn, item_id, "clean")
        new = 0
        for n in names:
            if n in have:
                continue  # a repeated step is ignored
            conn.execute("INSERT INTO steps (item_id, loan_id, kind, name, done_date)"
                         " VALUES (?, ?, 'clean', ?, ?)",
                         (item_id, cycle, n, today.isoformat()))
            have.add(n)
            new += 1
        need = _required(item, "clean")
        if all(s in have for s in need):
            _move(conn, today, item, "needs_inspection", "all cleaning steps done")
    done = len([s for s in need if s in have])
    return new, done, len(need), item["state"]


def clean_list(conn, item_id):
    """Return [(step, done?)] for the current cleaning."""
    item = get_item(conn, item_id)
    done = _done_names(conn, item_id, "clean")
    return [(s, s in done) for s in _required(item, "clean")]


def inspect(conn, today, item_id, passed, reason=None):
    if not passed and not (reason or "").strip():
        raise ValueError("a failed inspection needs a reason")
    item = get_item(conn, item_id)
    if item["state"] in ("needs_cleaning", "needs_inspection"):
        need = _required(item, "clean")
        have = _done_names(conn, item_id, "clean")
        missing = [s for s in need if s not in have]
        if missing:
            raise RuleError(
                "CLO002", f"{item_id} cannot be inspected yet: "
                f"{len(need) - len(missing)} of {len(need)} cleaning steps are done. "
                f"Still to do: {'; '.join(missing)}.")
    if item["state"] != "needs_inspection":
        raise RuleError("CLO008", f"{item_id} is {STATE_WORDS[item['state']]}, "
                        "so it cannot be inspected now.")
    with conn:
        if passed:
            cycle = _cycle(conn, item_id)
            have = _done_names(conn, item_id, "inspect")
            for n in _required(item, "inspect"):
                if n not in have:
                    conn.execute(
                        "INSERT INTO steps (item_id, loan_id, kind, name, done_date)"
                        " VALUES (?, ?, 'inspect', ?, ?)",
                        (item_id, cycle, n, today.isoformat()))
            _move(conn, today, item, "ready", "inspection passed")
        else:
            _move(conn, today, item, "needs_repair",
                  f"inspection failed: {reason.strip()}")
    return item["state"]


def repair(conn, today, item_id):
    item = get_item(conn, item_id)
    if item["state"] != "needs_repair":
        raise RuleError("CLO008", f"{item_id} is {STATE_WORDS[item['state']]}, "
                        "so there is no repair to record.")
    with conn:
        _move(conn, today, item, "needs_cleaning", "repair done")
        have = _done_names(conn, item_id, "clean")
        # After a failed inspection the cleaning is already done.
        if all(s in have for s in _required(item, "clean")):
            _move(conn, today, item, "needs_inspection", "all cleaning steps done")
    return item["state"]


def retire(conn, today, item_id, reason):
    if not (reason or "").strip():
        raise ValueError("a reason is needed")
    item = get_item(conn, item_id)
    if item["state"] == "on_loan":
        raise RuleError("CLO005", f"{item_id} is out on loan. Take it back first.")
    if item["state"] == "retired":
        raise RuleError("CLO008", f"{item_id} is already retired.")
    with conn:
        _move(conn, today, item, "retired", f"retired: {reason.strip()}")


# ---------- reports ----------

def state_counts(conn, category=None):
    """Return {category: {state: count}}."""
    sql = "SELECT category, state, COUNT(*) FROM items"
    args = ()
    if category:
        sql += " WHERE category = ?"
        args = (category,)
    out = {}
    for cat, state, n in conn.execute(sql + " GROUP BY category, state", args):
        out.setdefault(cat, {})[state] = n
    return out


def _check_category(category):
    if category and category not in checklists():
        raise RuleError("CLO004", f"'{category}' is not a known category. "
                        f"Known: {', '.join(checklists())}.", 2)


def overdue_loans(conn, today, category=None):
    """Open loans past due, oldest due date first."""
    _check_category(category)
    sql = ("SELECT l.item_id, l.borrower, l.due_date FROM loans l"
           " JOIN items i ON i.item_id = l.item_id"
           " WHERE l.back_date IS NULL AND l.due_date < ?")
    args = [today.isoformat()]
    if category:
        sql += " AND i.category = ?"
        args.append(category)
    rows = conn.execute(sql + " ORDER BY l.due_date, l.loan_id", args).fetchall()
    return [{"item_id": r[0], "borrower": r[1], "due_date": r[2],
             "days_overdue": (today - date.fromisoformat(r[2])).days}
            for r in rows]


def overdue_summary(conn, today, category=None):
    rows = overdue_loans(conn, today, category)
    if not rows:
        return "Overdue: none."
    parts = [f"{r['item_id']} with {r['borrower']}, {plural(r['days_overdue'], 'day')}."
             for r in rows]
    return "Overdue: " + " ".join(parts)


def status_lines(conn, today, category=None):
    _check_category(category)
    counts = state_counts(conn, category)
    lines = [f"Loan closet, today {long_date(today)}"]
    # Categories appear in the order of checklists.json.
    cats = [category] if category else \
        [c for c in checklists() if c in counts] + sorted(set(counts) - set(checklists()))
    for cat in cats:
        c = counts.get(cat)
        if not c:
            lines.append(f"{cat}: no items")
            continue
        parts = [f"{c[s]} {COUNT_WORDS[s]}" for s in STATES if c.get(s)]
        lines.append(f"{cat}: " + ", ".join(parts))
    lines.append(overdue_summary(conn, today, category))
    sql = ("SELECT item_id FROM items WHERE state = ?"
           + (" AND category = ?" if category else "") + " ORDER BY item_id")
    for state, label in (("needs_cleaning", "Waiting for cleaning"),
                         ("needs_inspection", "Waiting for inspection"),
                         ("needs_repair", "Waiting for repair")):
        args = (state, category) if category else (state,)
        ids = [r[0] for r in conn.execute(sql, args)]
        if not ids:
            continue
        if state == "needs_cleaning":
            ids = [f"{i} ({progress(conn, i)})" for i in ids]
        lines.append(f"{label}: " + ", ".join(ids) + ".")
    return lines


def history_lines(conn, item_id):
    get_item(conn, item_id)
    rows = conn.execute("SELECT ts, detail FROM events WHERE item_id = ?"
                        " ORDER BY ts, event_id", (item_id,)).fetchall()
    return [f"{md(ts)}: {detail}" for ts, detail in rows]


def export(conn, out_dir, with_borrowers=False):
    os.makedirs(out_dir, exist_ok=True)
    codes = [r[0] for r in conn.execute("SELECT DISTINCT borrower FROM loans")]

    def write(name, header, rows):
        with open(os.path.join(out_dir, name), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)

    write("items.csv", ["item_id", "category", "note", "state"],
          conn.execute("SELECT item_id, category, note, state FROM items"
                       " ORDER BY item_id"))
    cols = ["loan_id", "item_id"] + (["borrower"] if with_borrowers else []) + \
           ["out_date", "due_date", "back_date"]
    select = ", ".join("COALESCE(back_date, '')" if c == "back_date" else c
                       for c in cols)
    write("loans.csv", cols,
          conn.execute(f"SELECT {select} FROM loans ORDER BY loan_id"))
    events = []
    for row in conn.execute("SELECT event_id, ts, item_id, COALESCE(from_state, ''),"
                            " to_state, detail FROM events ORDER BY event_id"):
        detail = row[5]
        if not with_borrowers:
            for c in codes:  # hide borrower codes in the text too
                detail = detail.replace(c, "(borrower)")
        events.append(row[:5] + (detail,))
    write("events.csv", ["event_id", "ts", "item_id", "from_state", "to_state",
                         "detail"], events)
