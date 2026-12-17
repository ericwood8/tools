"""Review a SQL Server schema for design problems, or list the columns of a table that match some words (Windows authentication, sqlcmd, read only).

  python sql_schema_review.py review --server HOST --database NAME [--limit 8] [--only KEY,KEY]
  python sql_schema_review.py columns --server HOST --database NAME --table dbo.SalesOrder --words ship,deliver,freight

review runs one catalog query per check and prints its count and the first rows. The checks: nokey, untrusted, fkindex, fkmissing, float, text,
secrets, mixedtypes, bits, bigtext, keynames, audit, wide, similar, typemismatch, cascade, empty. --only runs just those.
columns matches each word as a part of the column name (case-insensitive) and prints position, name, type and nullability; a word that is a
part of an unrelated name (AR in Warehouse) shows up, so read the list before using it. Nothing is changed; the server is an argument.
"""
import argparse
import re
import subprocess
import sys

NAME = re.compile(r"^[A-Za-z0-9_.\[\]]+$")
WORD = re.compile(r"^[A-Za-z0-9_]+$")

TYPE = ("ty.name + CASE WHEN ty.name IN ('varchar','char','nvarchar','nchar') THEN '(' + CASE WHEN c.max_length=-1 THEN 'max' ELSE CAST(c.max_length AS varchar) END + ')' "
        "WHEN ty.name='decimal' THEN '(' + CAST(c.precision AS varchar) + ',' + CAST(c.scale AS varchar) + ')' ELSE '' END")
TBL = "OBJECT_SCHEMA_NAME(c.object_id) + '.' + OBJECT_NAME(c.object_id)"
USER_COLUMNS = "FROM sys.columns c JOIN sys.tables t ON t.object_id=c.object_id JOIN sys.types ty ON ty.user_type_id=c.user_type_id"

CHECKS = {
    "nokey": ("Tables with no primary key and no unique index",
              "SELECT s.name + '.' + t.name FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id "
              "WHERE NOT EXISTS (SELECT 1 FROM sys.indexes i WHERE i.object_id=t.object_id AND (i.is_primary_key=1 OR i.is_unique=1)) ORDER BY 1"),
    "untrusted": ("Foreign keys that are untrusted or disabled",
                  "SELECT OBJECT_SCHEMA_NAME(f.parent_object_id) + '.' + OBJECT_NAME(f.parent_object_id) + '  ' + f.name FROM sys.foreign_keys f WHERE f.is_not_trusted=1 OR f.is_disabled=1 ORDER BY 1"),
    "fkindex": ("Foreign key columns with no index that starts with them",
                "SELECT OBJECT_SCHEMA_NAME(fc.parent_object_id) + '.' + OBJECT_NAME(fc.parent_object_id) + '.' + COL_NAME(fc.parent_object_id, fc.parent_column_id) "
                "FROM sys.foreign_key_columns fc WHERE fc.constraint_column_id=1 AND NOT EXISTS (SELECT 1 FROM sys.index_columns ic WHERE ic.object_id=fc.parent_object_id "
                "AND ic.column_id=fc.parent_column_id AND ic.key_ordinal=1) ORDER BY 1"),
    "fkmissing": ("Columns named like a key (...Id) with no foreign key, not a primary key",
                  "SELECT " + TBL + " + '.' + c.name " + USER_COLUMNS + " WHERE c.name LIKE '%Id' AND c.name<>'Id' "
                  "AND NOT EXISTS (SELECT 1 FROM sys.foreign_key_columns fc WHERE fc.parent_object_id=c.object_id AND fc.parent_column_id=c.column_id) "
                  "AND NOT EXISTS (SELECT 1 FROM sys.index_columns ic JOIN sys.indexes i ON i.object_id=ic.object_id AND i.index_id=ic.index_id "
                  "WHERE i.is_primary_key=1 AND ic.object_id=c.object_id AND ic.column_id=c.column_id) ORDER BY 1"),
    "float": ("float or real columns named like money or a rate",
              "SELECT " + TBL + " + '.' + c.name " + USER_COLUMNS + " WHERE ty.name IN ('float','real') AND (c.name LIKE '%Price%' OR c.name LIKE '%Amount%' "
              "OR c.name LIKE '%Cost%' OR c.name LIKE '%Total%' OR c.name LIKE '%Tax%' OR c.name LIKE '%Rate%') ORDER BY 1"),
    "text": ("Text columns named like a date, a flag or a quantity",
             "SELECT " + TBL + " + '.' + c.name + '  ' + " + TYPE + " " + USER_COLUMNS + " WHERE ty.name IN ('varchar','char','nvarchar','nchar') "
             "AND (c.name LIKE '%Date' OR c.name LIKE '%DateTime' OR c.name LIKE 'Is[A-Z]%' OR c.name LIKE '%Qty' OR c.name LIKE '%Quantity' OR c.name LIKE '%Amount' OR c.name LIKE '%Price') ORDER BY 1"),
    "secrets": ("Columns that look like passwords, tokens or card data (names only)",
                "SELECT " + TBL + " + '.' + c.name + '  ' + " + TYPE + " " + USER_COLUMNS + " WHERE c.name LIKE '%password%' OR c.name LIKE '%pwd%' OR c.name LIKE '%secret%' "
                "OR c.name LIKE '%token%' OR c.name LIKE '%ssn%' OR c.name LIKE '%CreditCardNumber%' OR c.name LIKE '%CardNumber%' ORDER BY 1"),
    "mixedtypes": ("Same column name with different types (names used in more than 5 places)",
                   "SELECT TOP 40 c.name + '  ' + CAST(COUNT(DISTINCT ty.name + CAST(c.max_length AS varchar)) AS varchar) + ' types, ' + CAST(COUNT(*) AS varchar) + ' uses' "
                   + USER_COLUMNS + " GROUP BY c.name HAVING COUNT(DISTINCT ty.name + CAST(c.max_length AS varchar))>1 AND COUNT(*)>5 ORDER BY COUNT(DISTINCT ty.name + CAST(c.max_length AS varchar)) DESC, COUNT(*) DESC"),
    "bits": ("bit columns: nullable (three states) and not null without a default",
             "SELECT CAST(SUM(CASE WHEN c.is_nullable=1 THEN 1 ELSE 0 END) AS varchar) + ' nullable, ' + CAST(SUM(CASE WHEN c.is_nullable=0 AND c.default_object_id=0 THEN 1 ELSE 0 END) AS varchar) + ' not null with no default' "
             + USER_COLUMNS + " WHERE ty.name='bit'"),
    "bigtext": ("(n)varchar(max) columns named like a name, code, number or e-mail",
                "SELECT " + TBL + " + '.' + c.name " + USER_COLUMNS + " WHERE ty.name IN ('varchar','nvarchar') AND c.max_length=-1 "
                "AND (c.name LIKE '%Name' OR c.name LIKE '%Code' OR c.name LIKE '%Number' OR c.name LIKE '%Email') ORDER BY 1"),
    "keynames": ("Primary key naming: Id, <Table>Id, other",
                 "SELECT CAST(SUM(CASE WHEN c.name='Id' THEN 1 ELSE 0 END) AS varchar) + ' Id, ' + CAST(SUM(CASE WHEN c.name=t.name+'Id' THEN 1 ELSE 0 END) AS varchar) + ' TableId, ' "
                 "+ CAST(SUM(CASE WHEN c.name<>'Id' AND c.name<>t.name+'Id' THEN 1 ELSE 0 END) AS varchar) + ' other' "
                 "FROM sys.tables t JOIN sys.indexes i ON i.object_id=t.object_id AND i.is_primary_key=1 JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id AND ic.key_ordinal=1 "
                 "JOIN sys.columns c ON c.object_id=t.object_id AND c.column_id=ic.column_id"),
    "audit": ("Audit column coverage (tables, with a created column, with an updated column, with a row version)",
              "SELECT CAST((SELECT COUNT(*) FROM sys.tables) AS varchar) + ' tables, ' "
              "+ CAST((SELECT COUNT(DISTINCT object_id) FROM sys.columns WHERE name IN ('CreatedDate','CreatedOn','CreateDate','DateCreated','Created')) AS varchar) + ' created, ' "
              "+ CAST((SELECT COUNT(DISTINCT object_id) FROM sys.columns WHERE name IN ('UpdatedDate','ModifiedDate','UpdatedOn','LastModified','DateModified','Updated','ModifiedOn')) AS varchar) + ' updated, ' "
              "+ CAST((SELECT COUNT(DISTINCT object_id) FROM sys.columns WHERE name IN ('RowVersion','Timestamp','RowVer')) AS varchar) + ' row version'"),
    "wide": ("Tables with more than 60 columns",
             "SELECT OBJECT_SCHEMA_NAME(object_id) + '.' + OBJECT_NAME(object_id) + '  ' + CAST(COUNT(*) AS varchar) FROM sys.columns "
             "WHERE object_id IN (SELECT object_id FROM sys.tables) GROUP BY object_id HAVING COUNT(*)>60 ORDER BY COUNT(*) DESC"),
    "similar": ("Table names that differ only in case, underscores or a trailing s",
                "SELECT OBJECT_SCHEMA_NAME(a.object_id) + '.' + a.name + '  ~  ' + OBJECT_SCHEMA_NAME(b.object_id) + '.' + b.name FROM sys.tables a JOIN sys.tables b ON a.object_id<b.object_id "
                "AND REPLACE(REPLACE(LOWER(a.name),'_',''),'s','')=REPLACE(REPLACE(LOWER(b.name),'_',''),'s','')"),
    "typemismatch": ("Foreign keys whose column type differs from the key it points to",
                     "SELECT OBJECT_SCHEMA_NAME(fc.parent_object_id) + '.' + OBJECT_NAME(fc.parent_object_id) + '.' + pc.name + ' ' + pt.name + '(' + CAST(pc.max_length AS varchar) + ') -> ' "
                     "+ OBJECT_NAME(fc.referenced_object_id) + '.' + rc.name + ' ' + rt.name + '(' + CAST(rc.max_length AS varchar) + ')' FROM sys.foreign_key_columns fc "
                     "JOIN sys.columns pc ON pc.object_id=fc.parent_object_id AND pc.column_id=fc.parent_column_id JOIN sys.columns rc ON rc.object_id=fc.referenced_object_id AND rc.column_id=fc.referenced_column_id "
                     "JOIN sys.types pt ON pt.user_type_id=pc.user_type_id JOIN sys.types rt ON rt.user_type_id=rc.user_type_id WHERE pc.user_type_id<>rc.user_type_id OR pc.max_length<>rc.max_length"),
    "cascade": ("Foreign keys with a cascading action (information)",
                "SELECT OBJECT_SCHEMA_NAME(f.parent_object_id) + '.' + OBJECT_NAME(f.parent_object_id) + '  ' + f.name + '  ' + f.delete_referential_action_desc COLLATE DATABASE_DEFAULT FROM sys.foreign_keys f WHERE f.delete_referential_action<>0"),
    "empty": ("Empty and populated tables (information)",
              "SELECT CAST(SUM(CASE WHEN rc=0 THEN 1 ELSE 0 END) AS varchar) + ' empty, ' + CAST(SUM(CASE WHEN rc>0 THEN 1 ELSE 0 END) AS varchar) + ' populated' "
              "FROM (SELECT t.object_id, SUM(p.row_count) rc FROM sys.tables t JOIN sys.dm_db_partition_stats p ON p.object_id=t.object_id AND p.index_id IN (0,1) GROUP BY t.object_id) x"),
}
SUMMARY_ONLY = {"bits", "keynames", "audit", "empty"}


def run(server, database, sql):
    result = subprocess.run(["sqlcmd", "-S", server, "-C", "-E", "-d", database, "-h", "-1", "-W", "-b", "-Q", "SET NOCOUNT ON; " + sql],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        sys.exit((result.stdout + result.stderr).strip() or "sqlcmd failed")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def review(args):
    chosen = [k.strip() for k in args.only.split(",") if k.strip()] or list(CHECKS)
    unknown = [k for k in chosen if k not in CHECKS]
    if unknown:
        sys.exit("unknown check: " + ", ".join(unknown) + "; known: " + ", ".join(CHECKS))
    for key in chosen:
        title, sql = CHECKS[key]
        rows = run(args.server, args.database, sql)
        if key in SUMMARY_ONLY:
            print(f"[{key}] {title}: {rows[0] if rows else 'none'}")
            continue
        print(f"[{key}] {title}: {len(rows)}")
        for row in rows[:args.limit]:
            print("    " + row)
        if len(rows) > args.limit:
            print(f"    ... {len(rows) - args.limit} more (--limit N)")


def columns(args):
    if not NAME.match(args.table):
        sys.exit("--table must be a table name such as dbo.SalesOrder")
    words = [w for w in args.words.split(",") if w]
    if not words or not all(WORD.match(w) for w in words):
        sys.exit("--words is a comma list of plain words")
    where = " OR ".join(f"c.name LIKE '%{w}%'" for w in words)
    sql = (f"SELECT CAST(c.column_id AS varchar) + '|' + c.name + '|' + {TYPE} + '|' + CASE WHEN c.is_nullable=1 THEN 'null' ELSE 'not null' END "
           f"{USER_COLUMNS} WHERE c.object_id=OBJECT_ID('{args.table}') AND ({where}) ORDER BY c.column_id")
    rows = run(args.server, args.database, sql)
    for row in rows:
        print(row)
    print(f"{len(rows)} columns match")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("review", "columns"):
        p = sub.add_parser(name)
        p.add_argument("--server", required=True)
        p.add_argument("--database", required=True)
        if name == "review":
            p.add_argument("--limit", type=int, default=8)
            p.add_argument("--only", default="")
        else:
            p.add_argument("--table", required=True)
            p.add_argument("--words", required=True)
    args = parser.parse_args()
    if not NAME.match(args.database.replace(" ", "_")):
        sys.exit("--database must be a plain name")
    review(args) if args.command == "review" else columns(args)


if __name__ == "__main__":
    main()
