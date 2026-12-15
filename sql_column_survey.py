"""Survey the column names of every user database on a SQL Server (Windows authentication, sqlcmd).

  python sql_column_survey.py --server HOST [--database NAME] [--min-len 16] [--top 80] [--known WORD,WORD]
  python sql_column_survey.py --server HOST [--database NAME] --caps [--min-count 1]

Prints how many distinct column names there are, how many are long when split into words, and the
most frequent long words, so an abbreviation list can be chosen from real names. --known lists words
that already have an abbreviation and are left out. --database limits the survey to one database.
--caps lists the all-capitals names (SALESTYPECODE) with the number of tables that have each, most
frequent first, for building a word list that cuts them into words. Read only; the server name is an argument.
"""
import argparse, collections, re, subprocess, sys

def query(database):
    only = f" AND name=N'{database.replace(chr(39), chr(39) * 2)}'" if database else ""
    return ("SET NOCOUNT ON; DECLARE @s nvarchar(max)=N''; "
            "SELECT @s += N'SELECT c.name FROM ['+name+N'].sys.columns c JOIN ['+name+N'].sys.tables t ON t.object_id=c.object_id UNION ALL ' "
            f"FROM sys.databases WHERE database_id>4 AND state=0{only}; "
            "SET @s = LEFT(@s, LEN(@s)-10); EXEC(@s);")

def split(n):
    return re.findall(r'[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+', n.replace('_', ' '))

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--server', required=True)
    p.add_argument('--min-len', type=int, default=16)
    p.add_argument('--top', type=int, default=80)
    p.add_argument('--known', default='')
    p.add_argument('--database', default='')
    p.add_argument('--caps', action='store_true')
    p.add_argument('--min-count', type=int, default=1)
    a = p.parse_args()
    r = subprocess.run(['sqlcmd', '-S', a.server, '-C', '-E', '-h', '-1', '-W', '-Q', query(a.database)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout + r.stderr)
    all_names = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    if a.caps:
        count = collections.Counter(n for n in all_names if re.fullmatch(r'[A-Z][A-Z0-9_]+', n) and re.search(r'[A-Z]{3}', n))
        for n, c in count.most_common():
            if c >= a.min_count:
                print(f'{c}\t{n}')
        return
    names = sorted(set(all_names))
    known = {w.lower() for w in a.known.split(',') if w}
    long_names = [n for n in names if len(' '.join(split(n))) >= a.min_len]
    count = collections.Counter(w.lower() for n in long_names for w in set(split(n)) if len(w) >= 7 and w.lower() not in known)
    print(f'distinct names {len(names)}, long (>= {a.min_len} spaced) {len(long_names)}')
    print(' '.join(f'{w}:{c}' for w, c in count.most_common(a.top)))

main()
