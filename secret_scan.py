"""Read-only scan of a git repository for secrets and personal data, in the tracked files or in every blob and commit message of history.

  python secret_scan.py REPO [--history] [--name REGEX ...] [--known-from FILE] [--show 15]

--name adds a private name to look for (employer, client, database, machine, person); repeat it.
--known-from is a private file whose passwords must not appear (default ~/.claude/CLAUDE.md: the Password column of its tables and
`user` / `password` pairs). Those values are never printed. Exit 1 when a secret was found (not for personal data or names alone), 2 on bad input.
"""
import argparse
import collections
import os
import re
import subprocess
import sys

SECRETS = {
    'known-password': None,  # built from --known-from
    'private-key': r'-----BEGIN [A-Z ]*PRIVATE KEY-----',
    'cloud-or-api-token': r'\b((AKIA|ASIA)[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,}|npm_[A-Za-z0-9]{36}|oy2[a-z0-9]{43})\b',
    'jwt': r'\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}',
}
# worth a look, usually test values or dummies
REVIEW = {
    'password-literal': r'''(?i)(password|pwd|secret|api_?key|signing_?key)["']?\s*[=:]\s*\\?["'][^"'\s{}<>$%()\\]{6,}\\?["']|(Password|Pwd)=[^;"'\s{}<>$%()\\.]{4,}[;"']''',
    'url-with-password': r'\b[a-z][a-z0-9+.-]*://[^\s/:@"\'{}<>$\\]+:[^\s/@"\'{}<>$\\]+@[\w.-]+',
    'email': r'\b[A-Za-z0-9._%+-]+@(?!example\.)[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.(com|net|org|io|edu|gov|us|co)\b',
    'user-folder': r'(?i)[A-Z]:[\\/]+Users[\\/]+(?!someone\b)[\w.-]+|/home/(?!someone\b)[a-z][\w-]+/',
    'phone': r'(?<![\w.-])(\(\d{3}\)\s?|\d{3}[-.])(?!555)\d{3}[-.]\d{4}(?![\w.-])',
    'ssn': r'\b(?!123-45-6789)\d{3}-\d{2}-\d{4}\b',
}


def known_passwords(path):
    found = set()
    for line in open(path, encoding='utf-8'):
        cells = [c.strip().strip('`') for c in line.split('|')]
        if len(cells) > 5 and cells[4] and ' ' not in cells[4] and cells[4] not in ('Password', 'none') and not cells[4].startswith('-'):
            found.add(cells[4])
        found.update(m.group(1) for m in re.finditer(r'`[^`\s]+` / `([^`\s]+)`', line))
    return found


def git(repo, *args, data=None):
    return subprocess.run(['git', '-C', repo, *args], input=data, capture_output=True, check=True).stdout


def tracked(repo):
    """(label, bytes) of every tracked file."""
    for path in git(repo, 'ls-files', '-z').decode('utf-8').split('\0')[:-1]:
        full = os.path.join(repo, path)
        if os.path.isfile(full):
            yield path, open(full, 'rb').read()


def history(repo):
    """(label, bytes) of every blob, commit and tag reachable from any ref."""
    objects = dict((line.split(' ', 1) + [''])[:2] for line in git(repo, 'rev-list', '--all', '--objects').decode('utf-8', 'replace').splitlines())
    out = git(repo, 'cat-file', '--batch', data=('\n'.join(objects) + '\n').encode())
    position = 0
    while position < len(out):
        end = out.index(b'\n', position)
        sha, kind, size = out[position:end].decode().split()
        body = out[end + 1:end + 1 + int(size)]
        position = end + 2 + int(size)
        if kind != 'tree':
            yield f'{sha[:8]} {objects.get(sha) or kind}', body


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('repo')
    parser.add_argument('--history', action='store_true')
    parser.add_argument('--name', action='append', default=[])
    parser.add_argument('--known-from', default=os.path.expanduser('~/.claude/CLAUDE.md'))
    parser.add_argument('--show', type=int, default=15, help='distinct matches shown per kind')
    args = parser.parse_args()
    if not os.path.isdir(os.path.join(args.repo, '.git')):
        print(f'not a git repository: {args.repo}')
        return 2

    known = known_passwords(args.known_from) if os.path.isfile(args.known_from) else set()
    patterns = {}
    if known:
        patterns['known-password'] = re.compile('|'.join(map(re.escape, sorted(known))), re.I)
    patterns.update((k, re.compile(v)) for k, v in {**SECRETS, **REVIEW}.items() if v)
    if args.name:
        patterns['private-name'] = re.compile('|'.join(args.name), re.I)

    def redact(text):
        return patterns['known-password'].sub('<KNOWN-PASSWORD>', text) if known else text

    hits = collections.defaultdict(dict)  # kind -> match -> [count, first place]
    binary = []
    for label, raw in (history if args.history else tracked)(args.repo):
        utf16 = raw.startswith((b'\xff\xfe', b'\xfe\xff'))
        if b'\0' in raw[:8000] and not utf16:
            binary.append(label)
            continue
        text = raw.decode('utf-16' if utf16 else 'utf-8', 'replace')
        for number, line in enumerate(text.splitlines(), 1):
            for kind, pattern in patterns.items():
                for match in pattern.finditer(line):
                    row = hits[kind].setdefault(redact(match.group(0))[:80], [0, f'{label}:{number}'])
                    row[0] += 1

    print(f"{'history' if args.history else 'tracked files'} of {args.repo}; known passwords checked: {len(known)}")
    for kind in ['known-password', *(k for k in {**SECRETS, **REVIEW} if k != 'known-password'), 'private-name']:
        rows = hits.get(kind, {})
        print(f'\n--- {kind}: {sum(r[0] for r in rows.values())}')
        for match, (count, place) in sorted(rows.items(), key=lambda r: -r[1][0])[:args.show]:
            print(f'  {count}x {match!r}  first at {place}')
        if len(rows) > args.show:
            print(f'  ... {len(rows) - args.show} more distinct (--show)')
    print(f'\nbinary files not read (look at images and archives yourself): {len(binary)}')
    for label in binary[:args.show]:
        print(f'  {label}')
    return 1 if any(hits.get(k) for k in SECRETS) else 0


if __name__ == '__main__':
    sys.exit(main())
