# loan-closet-tracker

[![ci](https://github.com/andrew-myers-collab/loan-closet-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/andrew-myers-collab/loan-closet-tracker/actions/workflows/ci.yml)

A volunteer loan closet lends walkers, wheelchairs, and shower chairs. When a paper log is the only control, an item can go to the next person without cleaning or a check. This tool records each loan and return. It does not let an item go out again until the cleaning and inspection steps for that return are recorded. It uses Python 3.12+ and the standard library only (`sqlite3`), and keeps everything in one local file.

## Quick start

```
python -m loancloset demo                       # runs on synthetic data, writes no file

python -m loancloset init                       # creates loancloset.db
python -m loancloset add W-001 --category walker
python -m loancloset clean W-001 --done "wipe frame and handles,wipe grips,wipe feet and wheels,dry"
python -m loancloset inspect W-001 --pass
python -m loancloset checkout W-001 --borrower B-017
python -m loancloset return W-001
python -m loancloset status
```

Run the tests: `python -m unittest discover -s tests -v`

Global options: `--db FILE` (default `loancloset.db`) and `--today YYYY-MM-DD`. Exit codes: 0 ok, 1 a rule blocked the action, 2 usage error or unknown item.

All commands: `init`, `add ITEM --category CAT [--note TEXT]`, `checkout ITEM --borrower CODE [--days N]`, `return ITEM [--condition ok|damaged]`, `clean ITEM --done STEP[,STEP...]` or `--list`, `inspect ITEM --pass` or `--fail --reason TEXT`, `repair ITEM --done`, `retire ITEM --reason TEXT`, `status [--category CAT]`, `overdue`, `history ITEM`, `export --out DIR [--with-borrowers]`, `demo`.

## Sample output

Real output of `python -m loancloset demo`:

```
Loan closet, today Jun 01, 2026
walker: 3 ready, 2 on loan, 1 waiting for cleaning
wheelchair: 1 ready, 1 on loan, 1 waiting for inspection
shower chair: 1 ready, 1 waiting for repair
crutches: 1 ready, 1 retired
commode: 1 ready
Overdue: W-004 with B-017, 45 days. W-009 with B-022, 10 days.
Waiting for cleaning: W-002 (2 of 4 steps done).
Waiting for inspection: C-003.
Waiting for repair: S-002.
W-002 cannot go out: it is waiting for cleaning (2 of 4 steps done).
```

A blocked checkout on the command line:

```
$ python -m loancloset checkout W-002 --borrower B-030
W-002 is waiting for cleaning. (CLO001)
```

## The item life cycle

```
add -> needs_cleaning
ready -> (checkout) -> on_loan -> (return) -> needs_cleaning
                                  (return --condition damaged) -> needs_repair
needs_cleaning -> (all cleaning steps done) -> needs_inspection
needs_inspection -> (inspect --pass) -> ready
needs_inspection -> (inspect --fail) -> needs_repair
needs_repair -> (repair --done) -> needs_cleaning
retire: any state except on_loan -> retired
```

Rules the code enforces:

- The only way to `ready` is a passing inspection. There is no skip or override flag.
- Cleaning steps belong to one return. Steps from an earlier return do not count.
- A new item starts as `needs_cleaning`. It must be cleaned and inspected like a returned item.
- After a failed inspection the cleaning is already done. `repair --done` moves the item to `needs_cleaning` and, in the same transaction, on to `needs_inspection`. After a damaged return the item still needs its cleaning.
- Error codes: `CLO001` item not ready; `CLO002` cleaning not complete; `CLO003` item not on loan; `CLO004` unknown item or category; `CLO005` retire while on loan; `CLO006` unknown step (the message lists the valid ones); `CLO007` bad borrower code. `CLO008` is an addition: the action does not fit the item's state (for example, cleaning an item that is ready, or adding an item twice).

## Checklists and how to edit them

The steps live in `loancloset/checklists.json`, one `clean` list and one `inspect` list for each category. The text is generic. The closet must write its own cleaning and inspection steps with a qualified person, and edit the file to match. Keep commas out of step names, because `clean --done` splits on commas. To add a category, add a block to the file. If you change a list while an item is mid-cleaning, the new list applies at once.

## Privacy

Stored: item id, category, a short note, state, a borrower code (such as `B-017`), dates, and the history of state changes. Not stored: name, phone, address, or health data. There is no column for them. The code must match `^[A-Z]-?\d{3,6}$`. The volunteer looks up the contact in the closet's own system. `export` leaves out the borrower column, and hides borrower codes in the event text, unless you pass `--with-borrowers`. Do not put personal details in `--note`, `--reason`, or inspection reasons. The tool cannot check free text.

## Design notes

- One state table (`ALLOWED` in `core.py`) is the only source of legal moves. Every change goes through one function that checks it and writes the event row in the same transaction. A test fails if any path leads to `ready` without a passing inspection.
- Loan length is `LOAN_DAYS` in `loancloset/config.py` (60). Due date is the out date plus calendar days. An item is overdue only when the due date is before today.
- Dates in messages use English month names (`Mar 02`). CSV files use ISO dates.
- Event times are dates, taken from `--today` (default: the real date). That lets the sample data span six months.
- The demo builds its data in memory through the same rules as real use. `python scripts/make_sample_data.py sample.db` writes the same data to a file. Use `--db sample.db --today 2026-06-01` to explore it.

## Limits

- No fees, reservations, photos, web page, network, or accounts.
- No undo. A wrong entry is fixed by a new entry; the history keeps both.
- One writer at a time. SQLite locks the file while a command runs.
- The checklist is read from the package folder, not from the database file.
- The tool gives no medical or cleaning-chemical advice.

## Data and scope

All data in this repository is synthetic. Item ids, borrower codes, and dates are made up.

This tool records steps. It does not say that an item is clean or safe.

## License

MIT. See [LICENSE](LICENSE).
