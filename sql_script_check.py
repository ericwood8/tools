"""Proves that an idempotent SQL Server script builds an empty database, runs again without a change, and matches another database (Windows authentication, sqlcmd).

  python sql_script_check.py --server HOST --script CustomerPortal_New.sql --compare CustomerPortal_New
  python sql_script_check.py --server HOST --script schema.sql              (build and rerun only)

It creates a throwaway database zz_ScriptCheck_<n>, runs the script (sqlcmd -I -b, so a failure stops it), runs it a second time, prints the object counts
(tables, foreign keys, check constraints, indexes, rows of every table), and with --compare lists the columns (name, type, length, nullability), the
constraint names and the index names that differ from that database. The throwaway database is dropped at the end, also after a failure; with --keep it stays.
Nothing is changed in the compared database. Exit 1 when a run fails or the schemas differ.
"""
import argparse
import os
import subprocess
import sys

SCHEMA = (
    "SELECT 'col ' + CAST(t.name AS nvarchar(128)) COLLATE DATABASE_DEFAULT + '.' + CAST(c.name AS nvarchar(128)) COLLATE DATABASE_DEFAULT + ' ' + CAST(TYPE_NAME(c.user_type_id) AS nvarchar(128)) COLLATE DATABASE_DEFAULT + ' ' + CAST(c.max_length AS varchar) + ' ' + CAST(c.is_nullable AS varchar) "
    "FROM sys.columns c JOIN sys.tables t ON t.object_id = c.object_id "
    "UNION ALL SELECT 'obj ' + CAST(name AS nvarchar(128)) COLLATE DATABASE_DEFAULT + ' ' + CAST(type AS nvarchar(4)) COLLATE DATABASE_DEFAULT FROM sys.objects WHERE parent_object_id > 0 AND type IN ('PK','UQ','F','C','D') "
    "UNION ALL SELECT 'idx ' + CAST(t.name AS nvarchar(128)) COLLATE DATABASE_DEFAULT + '.' + CAST(i.name AS nvarchar(128)) COLLATE DATABASE_DEFAULT FROM sys.indexes i JOIN sys.tables t ON t.object_id = i.object_id WHERE i.name IS NOT NULL ORDER BY 1")
COUNTS = ("SELECT CAST((SELECT COUNT(*) FROM sys.tables) AS varchar) + ' tables, ' + CAST((SELECT COUNT(*) FROM sys.foreign_keys) AS varchar) + ' foreign keys, '"
          " + CAST((SELECT COUNT(*) FROM sys.check_constraints) AS varchar) + ' checks, '"
          " + CAST((SELECT COUNT(*) FROM sys.indexes i JOIN sys.tables t ON t.object_id = i.object_id WHERE i.is_primary_key = 0 AND i.type > 0) AS varchar) + ' other indexes, '"
          " + CAST((SELECT SUM(p.rows) FROM sys.partitions p JOIN sys.tables t ON t.object_id = p.object_id WHERE p.index_id IN (0, 1)) AS varchar) + ' rows'")


def sqlcmd(server, database, *args):
    command = ["sqlcmd", "-S", server, "-E", "-C", "-b", "-W", "-h", "-1"] + (["-d", database] if database else []) + list(args)
    return subprocess.run(command, capture_output=True, text=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"})


def query(server, database, text):
    result = sqlcmd(server, database, "-Q", "SET NOCOUNT ON; " + text)
    if result.returncode != 0:
        sys.exit(f"query failed on {database}: {(result.stdout + result.stderr).strip()[:600]}")
    return [line for line in result.stdout.splitlines() if line.strip()]


def run_script(server, database, script):
    result = sqlcmd(server, database, "-I", "-i", script)
    return result.returncode == 0, (result.stdout + result.stderr).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True)
    parser.add_argument("--script", required=True)
    parser.add_argument("--compare", help="a database whose columns, constraint names and index names must equal the built one")
    parser.add_argument("--keep", action="store_true", help="leave the throwaway database")
    args = parser.parse_args()

    name = f"zz_ScriptCheck_{os.getpid()}"
    sqlcmd(args.server, None, "-Q", f"CREATE DATABASE [{name}]")
    failed = False
    try:
        for attempt in ("first run", "second run"):
            ok, output = run_script(args.server, name, args.script)
            print(f"{attempt}: {'ok' if ok else 'FAILED'}")
            if not ok:
                print(output[:1500])
                failed = True
                break
        if not failed:
            print("built:", query(args.server, name, COUNTS)[0])
            if args.compare:
                print("compared:", query(args.server, args.compare, COUNTS)[0])
                built = set(query(args.server, name, SCHEMA))
                other = set(query(args.server, args.compare, SCHEMA))
                for label, rows in (("only in the built database", built - other), (f"only in {args.compare}", other - built)):
                    if rows:
                        failed = True
                        print(f"{label}: {len(rows)}")
                        for row in sorted(rows)[:20]:
                            print("   ", row)
                if not failed:
                    print("schemas match (columns, constraint names, index names)")
    finally:
        if not args.keep:
            sqlcmd(args.server, None, "-Q", f"DROP DATABASE [{name}]")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
