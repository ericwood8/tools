"""Row counts of every user table of a SQL Server database: save them before a test, compare after, to prove the test rows are gone.

  python sql_rowcounts.py snapshot --server HOST --database NAME --out counts.json
  python sql_rowcounts.py diff --server HOST --database NAME counts.json
  python sql_rowcounts.py show --server HOST --database NAME [--nonzero]

`diff` prints each table whose count changed (before, now, change), tables added or dropped, and exits 1 when anything differs, else 0.
Counts are exact (COUNT_BIG), read-only, through sqlcmd. Windows authentication, or --user with the password in SQLCMDPASSWORD (never a parameter).
Keep the snapshot file outside the repository; it holds table names only.
"""
import argparse
import json
import os
import subprocess
import sys

CHUNK = 100


def sqlcmd(args, query):
    command = ["sqlcmd", "-S", args.server, "-d", args.database, "-b", "-W", "-h", "-1", "-s", "|", "-y", "0", "-Q", "SET NOCOUNT ON; " + query]
    if args.user:
        command += ["-U", args.user]
        if not os.environ.get("SQLCMDPASSWORD"):
            sys.exit("set SQLCMDPASSWORD for --user")
    else:
        command.append("-E")
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        sys.exit((done.stdout + done.stderr).strip())
    return [line for line in done.stdout.splitlines() if line.strip()]


def counts(args):
    names = sqlcmd(args, "SELECT QUOTENAME(s.name) + '.' + QUOTENAME(t.name) FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id WHERE t.is_ms_shipped = 0 ORDER BY 1")
    result = {}
    for start in range(0, len(names), CHUNK):
        part = names[start:start + CHUNK]
        union = " UNION ALL ".join(f"SELECT '{n.replace(chr(39), chr(39) * 2)}', COUNT_BIG(*) FROM {n}" for n in part)
        for line in sqlcmd(args, union):
            name, _, value = line.rpartition("|")
            result[name.strip()] = int(value)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["snapshot", "diff", "show"])
    parser.add_argument("file", nargs="?", help="snapshot file to compare with (diff)")
    parser.add_argument("--server", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--user")
    parser.add_argument("--out", help="snapshot file to write (snapshot)")
    parser.add_argument("--nonzero", action="store_true")
    args = parser.parse_args()

    now = counts(args)
    if args.action == "show":
        for name, value in now.items():
            if value or not args.nonzero:
                print(f"{value:>10}  {name}")
        return 0
    if args.action == "snapshot":
        if not args.out:
            parser.error("snapshot needs --out")
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump({"database": args.database, "counts": now}, handle, indent=1)
        print(f"{len(now)} tables, {sum(now.values())} rows saved to {args.out}")
        return 0
    if not args.file:
        parser.error("diff needs the snapshot file")
    with open(args.file, encoding="utf-8") as handle:
        before = json.load(handle)["counts"]
    differences = 0
    for name in sorted(set(before) | set(now)):
        if name not in now:
            print(f"dropped  {name}")
        elif name not in before:
            print(f"added    {name} ({now[name]} rows)")
        elif before[name] != now[name]:
            print(f"changed  {name}: {before[name]} -> {now[name]} ({now[name] - before[name]:+d})")
        else:
            continue
        differences += 1
    print("same as the snapshot" if not differences else f"{differences} differences")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
