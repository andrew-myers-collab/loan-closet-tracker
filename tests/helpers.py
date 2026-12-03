"""Shared test helpers."""
from datetime import date

from loancloset import core

T0 = date(2026, 3, 2)


def new_db():
    conn = core.connect(":memory:")
    core.init_db(conn)
    return conn


def steps(category="walker", kind="clean"):
    return core.checklists()[category][kind]


def ready_item(conn, item_id="W-001", category="walker", today=T0):
    """Add an item and bring it to ready through the real rules."""
    core.add(conn, today, item_id, category)
    core.clean(conn, today, item_id, steps(category))
    core.inspect(conn, today, item_id, True)


def state(conn, item_id):
    return core.get_item(conn, item_id)["state"]


def to_needs_cleaning(conn, item_id="W-001", today=T0):
    ready_item(conn, item_id, today=today)
    core.checkout(conn, today, item_id, "B-017")
    core.return_item(conn, today, item_id)
