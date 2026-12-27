"""Row counts and identity values of a SQL Server database: save them before a test, compare after, to prove the test rows are gone.

  python sql_rowcounts.py snapshot --server HOST --database NAME --out counts.json
  python sql_rowcounts.py diff --server HOST --database NAME counts.json
  python sql_rowcounts.py reseed --server HOST --database NAME counts.json [--dry-run]
  python sql_rowcounts.py show --server HOST --database NAME [--nonzero]

`diff` prints each table whose count changed (before, now, change), tables added or dropped and identity values that moved, and exits 1 when
anything differs, else 0. After the test rows are deleted, `reseed` puts each moved identity back to the saved value; it deletes nothing, and
skips a table whose row count differs or that holds an id beyond the saved value. It is the only action that writes.
Counts are exact (COUNT_BIG), through sqlcmd. Windows authentication, or --user with the password in SQLCMDPASSWORD (never a parameter).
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


def identities(args):
    query = ("SELECT QUOTENAME(s.name) + '.' + QUOTENAME(t.name), c.name, ISNULL(CONVERT(varchar(40), CONVERT(decimal(38,0), c.last_value)), ''), "
             "CONVERT(decimal(38,0), c.seed_value), CONVERT(decimal(38,0), c.increment_value) FROM sys.identity_columns c "
             "JOIN sys.tables t ON t.object_id = c.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id WHERE t.is_ms_shipped = 0 ORDER BY 1")
    result = {}
    for line in sqlcmd(args, query):
        name, column, last, seed, increment = [part.strip() for part in line.split("|")]
        # a table never inserted into has no last value; this is the value that makes its next id the seed again once it has been used
        result[name] = {"column": column, "value": int(last) if last else int(seed) - int(increment), "increment": int(increment)}
    return result


def moved(before, now):
    return [name for name in sorted(set(before) & set(now)) if before[name]["value"] != now[name]["value"]]


def reseed(args, saved, counts_now, identities_now):
    skipped = 0
    for name in moved(saved["identities"], identities_now):
        target = saved["identities"][name]["value"]
        column = identities_now[name]["column"].replace("]", "]]")
        aggregate = "MAX" if identities_now[name]["increment"] > 0 else "MIN"
        edge = sqlcmd(args, f"SELECT {aggregate}([{column}]) FROM {name}")[0].strip()
        beyond = edge != "NULL" and (int(edge) - target) * identities_now[name]["increment"] > 0
        if counts_now.get(name) != saved["counts"].get(name) or beyond:
            print(f"skipped  {name}: rows added since the snapshot are still there")
            skipped += 1
            continue
        if not args.dry_run:
            literal = name.replace("'", "''")
            sqlcmd(args, f"DBCC CHECKIDENT('{literal}', RESEED, {target}) WITH NO_INFOMSGS")
        print(f"{'would reseed' if args.dry_run else 'reseeded'}  {name}: {identities_now[name]['value']} -> {target}")
    return 1 if skipped else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["snapshot", "diff", "reseed", "show"])
    parser.add_argument("file", nargs="?", help="snapshot file to compare with (diff, reseed)")
    parser.add_argument("--server", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--user")
    parser.add_argument("--out", help="snapshot file to write (snapshot)")
    parser.add_argument("--nonzero", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="say what reseed would do")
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
            json.dump({"database": args.database, "counts": now, "identities": identities(args)}, handle, indent=1)
        print(f"{len(now)} tables, {sum(now.values())} rows saved to {args.out}")
        return 0
    if not args.file:
        parser.error(f"{args.action} needs the snapshot file")
    with open(args.file, encoding="utf-8") as handle:
        saved = json.load(handle)
    if saved["database"].lower() != args.database.lower():
        sys.exit(f"the snapshot is of {saved['database']}, not {args.database}")
    before = saved["counts"]
    if args.action == "reseed":
        if "identities" not in saved:
            sys.exit("the snapshot holds no identity values; take a new one")
        return reseed(args, saved, now, identities(args))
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
    if "identities" in saved:
        current = identities(args)
        for name in moved(saved["identities"], current):
            print(f"identity {name}: {saved['identities'][name]['value']} -> {current[name]['value']}")
            differences += 1
    print("same as the snapshot" if not differences else f"{differences} differences")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
