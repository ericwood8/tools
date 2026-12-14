"""Reads a SQLite file without changing it: one SELECT, a table list, or the columns of a table. Read-only (the file is opened with mode=ro).

  python sqlite_query.py DB "SELECT * FROM SalesQuote WHERE Status='requested'"     rows as a table, header first
  python sqlite_query.py DB --tables                                                   every table with its row count
  python sqlite_query.py DB --columns SalesQuote                                       name, type, not null, default, key
  python sqlite_query.py DB "SELECT ..." --limit 50 --width 60

Use it to read the database back after a click-through of a generated project over a throwaway SQLite file (the matrix scratch folders under %TEMP%),
instead of a one-off `python -c`. Only SELECT, WITH and PRAGMA table_info/table_list are accepted (exit 2 otherwise); more than one statement is refused.
"""
import argparse
import re
import sqlite3
import sys
from pathlib import Path


def show(header, rows, width):
    cells = [[("NULL" if v is None else str(v)).replace("\r", " ").replace("\n", " ")[:width] for v in row] for row in rows]
    sizes = [max([len(h)] + [len(r[i]) for r in cells]) for i, h in enumerate(header)]
    print(" | ".join(h.ljust(sizes[i]) for i, h in enumerate(header)))
    print("-+-".join("-" * s for s in sizes))
    for row in cells:
        print(" | ".join(v.ljust(sizes[i]) for i, v in enumerate(row)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("db")
    parser.add_argument("sql", nargs="?")
    parser.add_argument("--tables", action="store_true")
    parser.add_argument("--columns", metavar="TABLE")
    parser.add_argument("--limit", type=int, default=200, help="most rows printed (default 200)")
    parser.add_argument("--width", type=int, default=80, help="longest cell printed (default 80)")
    args = parser.parse_args()

    path = Path(args.db)
    if not path.is_file():
        sys.exit(f"{path} is not a file")
    connection = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        if args.tables:
            names = [r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            show(["table", "rows"], [(n, connection.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]) for n in names], args.width)
            return 0
        if args.columns:
            rows = connection.execute(f'PRAGMA table_info("{args.columns}")').fetchall()
            if not rows:
                sys.exit(f"no table {args.columns}")
            show(["name", "type", "not null", "default", "key"], [(r[1], r[2], r[3], r[4], r[5]) for r in rows], args.width)
            return 0
        if not args.sql:
            parser.error("give a SELECT, --tables or --columns")
        statement = args.sql.strip().rstrip(";").strip()
        if ";" in re.sub(r"'(?:[^']|'')*'", "", statement):
            print("one statement only", file=sys.stderr)
            return 2
        if not re.match(r"(?i)^(select|with)\b", statement):
            print("only SELECT or WITH is accepted", file=sys.stderr)
            return 2
        cursor = connection.execute(statement)
        header = [d[0] for d in cursor.description]
        rows = cursor.fetchmany(args.limit + 1)
        show(header, rows[:args.limit], args.width)
        print(f"({min(len(rows), args.limit)} rows{', more not shown' if len(rows) > args.limit else ''})")
        return 0
    except sqlite3.Error as error:
        print(f"SQLite: {error}", file=sys.stderr)
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
