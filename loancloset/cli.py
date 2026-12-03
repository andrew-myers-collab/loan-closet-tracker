"""Command line for the loan closet. Output is plain words."""
import argparse
import os
import sys
from datetime import date

from . import config, core, sample


def _date(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError("use the form YYYY-MM-DD")


def _days(text):
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError("use a whole number of 1 or more")
    return n


def build_parser():
    # Global options work before or after the command.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--db", default=argparse.SUPPRESS, metavar="FILE")
    shared.add_argument("--today", type=_date, default=argparse.SUPPRESS,
                        metavar="YYYY-MM-DD")
    p = argparse.ArgumentParser(prog="loancloset", parents=[shared],
                                description="Track loans, cleaning and inspection.")
    sub = p.add_subparsers(dest="command", required=True)

    def cmd(name, **kw):
        return sub.add_parser(name, parents=[shared], **kw)

    cmd("init", help="create the closet file")
    s = cmd("add", help="add an item")
    s.add_argument("item_id")
    s.add_argument("--category", required=True)
    s.add_argument("--note", default="")
    s = cmd("checkout", help="lend an item")
    s.add_argument("item_id")
    s.add_argument("--borrower", required=True, metavar="CODE")
    s.add_argument("--days", type=_days, default=None)
    s = cmd("return", help="take an item back")
    s.add_argument("item_id")
    s.add_argument("--condition", choices=["ok", "damaged"], default="ok")
    s = cmd("clean", help="record or list cleaning steps")
    s.add_argument("item_id")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--done", metavar="STEP[,STEP...]")
    g.add_argument("--list", action="store_true")
    s = cmd("inspect", help="record an inspection")
    s.add_argument("item_id")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--pass", dest="passed", action="store_true")
    g.add_argument("--fail", action="store_true")
    s.add_argument("--reason")
    s = cmd("repair", help="record a finished repair")
    s.add_argument("item_id")
    s.add_argument("--done", action="store_true", required=True)
    s = cmd("retire", help="take an item out of use")
    s.add_argument("item_id")
    s.add_argument("--reason", required=True)
    s = cmd("status", help="show counts, overdue and waiting items")
    s.add_argument("--category")
    cmd("overdue", help="list overdue loans")
    s = cmd("history", help="show the history of an item")
    s.add_argument("item_id")
    s = cmd("export", help="write CSV files")
    s.add_argument("--out", required=True, metavar="DIR")
    s.add_argument("--with-borrowers", action="store_true")
    cmd("demo", help="run the demo with synthetic data")
    return p


def run_demo():
    conn = core.connect(":memory:")
    sample.build(conn)
    for line in sample.demo_lines(conn):
        print(line)
    conn.close()


def dispatch(args, conn, today):
    c = args.command
    if c == "init":
        print(f"Closet file ready: {args.db}")
    elif c == "add":
        core.add(conn, today, args.item_id, args.category, args.note)
        print(f"Added {args.item_id} ({args.category}). "
              "It needs cleaning and inspection before it can go out.")
    elif c == "checkout":
        due = core.checkout(conn, today, args.item_id, args.borrower, args.days)
        print(f"{args.item_id} is lent to {args.borrower}, due "
              f"{core.md(due.isoformat())}.")
    elif c == "return":
        state = core.return_item(conn, today, args.item_id, args.condition)
        if state == "needs_repair":
            print(f"{args.item_id} is back. It needs repair, then cleaning.")
        else:
            print(f"{args.item_id} is back. It now needs cleaning.")
    elif c == "clean":
        if args.list:
            for step, done in core.clean_list(conn, args.item_id):
                print(f"[{'x' if done else ' '}] {step}")
        else:
            names = [n for n in args.done.split(",") if n.strip()]
            new, done, total, state = core.clean(conn, today, args.item_id, names)
            print(f"Recorded {core.plural(new, 'new step')}. "
                  f"{done} of {total} steps done.")
            if state == "needs_inspection":
                print(f"All cleaning steps are done. {args.item_id} now needs "
                      "inspection.")
    elif c == "inspect":
        if args.passed:
            core.inspect(conn, today, args.item_id, True)
            print(f"{args.item_id} passed inspection and is ready to lend.")
        else:
            core.inspect(conn, today, args.item_id, False, args.reason)
            print(f"{args.item_id} failed inspection. It needs repair.")
    elif c == "repair":
        state = core.repair(conn, today, args.item_id)
        print(f"Repair recorded. {args.item_id} now needs "
              + ("inspection." if state == "needs_inspection" else "cleaning."))
    elif c == "retire":
        core.retire(conn, today, args.item_id, args.reason)
        print(f"{args.item_id} is retired.")
    elif c == "status":
        print("\n".join(core.status_lines(conn, today, args.category)))
    elif c == "overdue":
        rows = core.overdue_loans(conn, today)
        if not rows:
            print("Nothing is overdue.")
        for r in rows:
            print(f"{r['item_id']} with {r['borrower']}: due "
                  f"{core.md(r['due_date'])}, "
                  f"{core.plural(r['days_overdue'], 'day')} overdue")
    elif c == "history":
        lines = core.history_lines(conn, args.item_id)
        print("\n".join(lines) if lines else "No history yet.")
    elif c == "export":
        core.export(conn, args.out, args.with_borrowers)
        print(f"Wrote items.csv, loans.csv and events.csv to {args.out}.")


def main(argv=None):
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:  # argparse prints its own usage text
        return e.code if isinstance(e.code, int) else 2
    args.db = getattr(args, "db", config.DEFAULT_DB)
    args.today = getattr(args, "today", None)
    # These checks mirror what the parser cannot express.
    if args.command == "inspect" and args.fail and not (args.reason or "").strip():
        print("A failed inspection needs --reason TEXT.", file=sys.stderr)
        return 2
    if args.command == "demo":
        run_demo()
        return 0
    if args.command != "init" and not os.path.exists(args.db):
        print(f"There is no closet file named {args.db}. "
              "Run 'loancloset init' first.", file=sys.stderr)
        return 2
    conn = core.connect(args.db)
    try:
        if args.command == "init":
            core.init_db(conn)
        dispatch(args, conn, args.today or date.today())
        return 0
    except core.RuleError as e:
        print(str(e), file=sys.stderr)
        return e.exit_code
    except ValueError as e:
        print(f"Cannot do that: {e}.", file=sys.stderr)
        return 2
    finally:
        conn.close()
