"""Compare the tables of two SQL Server "script tables" files, without a server.

compare A.sql B.sql [--names QA UAT] [--out report.txt] [--full-lists]
    Which file has more tables, the tables only in one, and for shared tables
    the column, key, default, constraint and index differences. Exit 1 if any.
columns A.sql TABLE [TABLE ...]
    Columns, keys and constraints of the named tables (dbo may be left out).
--self-test

Reads UTF-8 or UTF-16 (the SSMS default). Names are compared ignoring case.
Only what the scripts contain is compared: script indexes, triggers and so on
in SSMS if they matter. Extended properties are ignored.
"""
import argparse
import re
import sys
from pathlib import Path

NAME = r"\[([^\]]+)\]\.\[([^\]]+)\]"


class Table:
    def __init__(self, schema, name):
        self.schema, self.name = schema, name
        self.columns = {}  # lower name -> (name, definition), in script order
        self.body = ""     # keys and table options after the columns
        self.extra = []    # ALTER TABLE and CREATE INDEX statements

    @property
    def display(self):
        return self.name if self.schema.lower() == "dbo" else f"{self.schema}.{self.name}"


def read(path):
    data = Path(path).read_bytes()
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    return data.decode(encoding, errors="replace")


def parse(text, source="script"):
    tables, extras = {}, []
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    for batch in re.split(r"(?im)^[ \t]*GO[ \t]*\r?$", text):
        batch = batch.strip()
        create = re.search(rf"(?ims)^CREATE TABLE {NAME}\s*\((.*)", batch)
        if create:
            table = Table(create[1], create[2])
            rest = []
            for line in create[3].splitlines():
                line = line.strip()
                column = re.match(r"\[([^\]]+)\]\s+(?!ASC\b|DESC\b)(.*?),?$", line)
                if column and not rest:
                    table.columns[column[1].lower()] = (column[1], " ".join(column[2].split()))
                elif rest or line.startswith(("CONSTRAINT", "PRIMARY", "UNIQUE", "INDEX", ")")):
                    rest.append(line)
            table.body = " ".join(" ".join(rest).split())
            tables[(table.schema.lower(), table.name.lower())] = table
            continue
        for start in re.finditer(r"(?im)^(?:ALTER TABLE|CREATE (?:UNIQUE )?(?:(?:NON)?CLUSTERED )?"
                                 r"(?:COLUMNSTORE )?INDEX)\b", batch):
            statement = " ".join(batch[start.start():].split())
            target = re.search(rf"(?:^ALTER TABLE| ON) {NAME}", statement, re.I)
            if target:
                extras.append(((target[1].lower(), target[2].lower()), statement))
            break
    for key, statement in extras:
        if key in tables:
            tables[key].extra.append(statement)
    expected = len(re.findall(r"(?im)^[ \t]*CREATE TABLE\b", text))
    if expected != len(tables):
        print(f"WARNING: {source}: {expected} CREATE TABLE statements, {len(tables)} parsed",
              file=sys.stderr)
    return tables


def column_differences(a, b, la, lb):
    lines = [f"    only in {la}: {a.columns[c][0]} {a.columns[c][1]}" for c in a.columns if c not in b.columns]
    lines += [f"    only in {lb}: {b.columns[c][0]} {b.columns[c][1]}" for c in b.columns if c not in a.columns]
    for c, (name, definition) in a.columns.items():
        if c in b.columns and definition.lower() != b.columns[c][1].lower():
            lines.append(f"    differs: {name}  {la}: {definition}  |  {lb}: {b.columns[c][1]}")
    if [c for c in a.columns if c in b.columns] != [c for c in b.columns if c in a.columns]:
        lines.append("    column order differs")
    return lines


def other_differences(a, b, la, lb):
    lines = []
    if a.body.lower() != b.body.lower():
        lines += [f"    table keys or options", f"        {la}: {a.body}", f"        {lb}: {b.body}"]
    for label, mine, theirs in ((la, a, b), (lb, b, a)):
        known = {s.lower() for s in theirs.extra}
        lines += [f"    only in {label}: {s}" for s in mine.extra if s.lower() not in known]
    return lines


def report(a, b, la, lb, full_lists=False):
    by_name = lambda tables, keys: sorted((tables[k].display for k in keys), key=str.lower)
    only_a, only_b = by_name(a, a.keys() - b.keys()), by_name(b, b.keys() - a.keys())
    shared = sorted(a.keys() & b.keys(), key=lambda k: a[k].display.lower())
    columns = [(a[k].display, column_differences(a[k], b[k], la, lb)) for k in shared]
    others = [(a[k].display, other_differences(a[k], b[k], la, lb)) for k in shared]
    columns, others = [x for x in columns if x[1]], [x for x in others if x[1]]
    identical = not (only_a or only_b or columns or others)
    if len(a) == len(b):
        more = f"Both have {len(a)} tables"
    else:
        more = f"{la if len(a) > len(b) else lb} has more tables: {la} {len(a)}, {lb} {len(b)}"
    out = [f"{la} vs {lb} TABLE COMPARISON", "", f"Identical: {'YES' if identical else 'NO'}", more, "",
           f"Tables in both: {len(shared)}", "Names without a schema prefix are in dbo."]

    def section(title, count, rows):
        out.extend(["", "", f"{title} ({count})", "-" * 60, *(rows or ["(none)"])])

    section(f"TABLES ONLY IN {la}", len(only_a), only_a)
    section(f"TABLES ONLY IN {lb}", len(only_b), only_b)
    for title, group in (("COLUMNS DIFFER", columns), ("KEYS, CONSTRAINTS OR INDEXES DIFFER", others)):
        section(f"TABLES IN BOTH WHOSE {title}", len(group), [x for n, ls in group for x in (n, *ls)])
    if full_lists:
        for label, tables in ((la, a), (lb, b)):
            section(f"ALL {label} TABLES", len(tables), by_name(tables, tables))
    return "\n".join(out) + "\n", identical


def describe(tables, names):
    out, missing = [], []
    for wanted in names:
        lower = wanted.replace("[", "").replace("]", "").lower()
        found = [t for t in tables.values() if lower in (t.display.lower(), f"{t.schema}.{t.name}".lower())]
        if not found:
            missing.append(wanted)
        for t in found:
            out.append(f"{t.display}  ({len(t.columns)} columns)")
            out += [f"    {n} {d}" for n, d in t.columns.values()]
            out += [f"  {s}" for s in [t.body, *t.extra] if s]
            out.append("")
    return "\n".join(out), missing


def self_test():
    a = parse("CREATE TABLE [dbo].[T](\n\t[Id] [int] NOT NULL,\n\t[N] [varchar](5) NULL,\n"
              " CONSTRAINT [PK] PRIMARY KEY CLUSTERED \n(\n\t[Id] ASC\n)\n) ON [PRIMARY]\nGO\n"
              "ALTER TABLE [dbo].[T] ADD  DEFAULT ((0)) FOR [N]\nGO\n")
    b = parse("CREATE TABLE [dbo].[t](\r\n\t[Id] [int] NOT NULL,\r\n\t[N] [varchar](9) NULL\r\n) ON [PRIMARY]\r\nGO\r\n"
              "CREATE NONCLUSTERED INDEX [IX] ON [dbo].[t] ([N])\r\nGO\r\n"
              "CREATE TABLE [x].[U](\r\n\t[A] [int] NULL\r\n)\r\nGO\r\n")
    assert list(a[("dbo", "t")].columns) == ["id", "n"]
    text, identical = report(a, b, "A", "B")
    assert not identical and "B has more tables: A 1, B 2" in text and "x.U" in text
    assert "differs: N" in text and "only in A: ALTER" in text and "only in B: CREATE NONCLUSTERED" in text
    assert report(a, a, "A", "B")[1]
    assert describe(b, ["x.u", "nope"])[1] == ["nope"]
    print("self-test passed")


def main():
    if "--self-test" in sys.argv:
        return self_test()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    compare = sub.add_parser("compare")
    compare.add_argument("a")
    compare.add_argument("b")
    compare.add_argument("--names", nargs=2, metavar=("A", "B"))
    compare.add_argument("--out")
    compare.add_argument("--full-lists", action="store_true")
    columns = sub.add_parser("columns")
    columns.add_argument("a")
    columns.add_argument("tables", nargs="+")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")
    a = parse(read(args.a), args.a)
    if args.command == "columns":
        text, missing = describe(a, args.tables)
        print(text)
        if missing:
            print("not found: " + ", ".join(missing), file=sys.stderr)
        return 1 if missing else 0
    b = parse(read(args.b), args.b)
    if not a or not b:
        print("no CREATE TABLE statements found", file=sys.stderr)
        return 2
    names = args.names or (Path(args.a).stem, Path(args.b).stem)
    text, identical = report(a, b, *names, full_lists=args.full_lists)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="\r\n")
        print(text.split("\n\n\n")[0] + f"\n\nwrote {args.out}")
    else:
        print(text)
    return 0 if identical else 1


if __name__ == "__main__":
    sys.exit(main())
