#!/usr/bin/env python3
"""Bulk C# refactors that keep a solution compiling: rename a type, split types into files of their own, add the using a moved type needs.

  python cs_refactor.py rename OLD NEW [NEW2 ...]        word-boundary rename over .cs .tt .md .py (pairs: OLD NEW OLD NEW ...)
  python cs_refactor.py split FILE Name1 Name2 ... [--to-dir DIR] [--to-namespace NS]
                                                         each type (with its /// comment) moves to Name.cs; header usings are copied and
                                                         the ones no type of the solution and no known framework name needs are dropped
  python cs_refactor.py use NAMESPACE Type1 Type2 ...    add `using NAMESPACE;` (and a `<#@ import #>` in .tt files) to every file that
                                                         names one of the types and is not already in that namespace

Options: --root DIR (default: the git top level of the current folder), --dry (print, change nothing).
Files are found with `git ls-files --cached --others --exclude-standard`, so untracked new files are included and bin, obj and
.claude worktrees are not. Line endings of each file are kept. A .tt import is put after `import namespace="<root namespace>"`
(--tt-anchor NS, default: the namespace of the file the types came from).
Build afterwards: a type that a file reaches through a namespace you did not move is the only thing this cannot see.
"""
import os
import re
import subprocess
import sys

BS = chr(92)


def rd(p):
    return open(p, encoding='utf-8', newline='').read()


def wr(p, s):
    open(p, 'w', encoding='utf-8', newline='').write(s)


def repo_files(root, exts):
    out = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard'], cwd=root, text=True).split('\n')
    return [f for f in out if f and f.endswith(exts) and not f.startswith('.claude/') and os.path.exists(os.path.join(root, f))]


def decl_end(t, i):
    """Index just after the declaration whose name ends at i: skips strings (regular, verbatim, interpolated, raw), chars and comments."""
    n = len(t)
    depth = 0
    opened = False
    while i < n:
        c = t[i]
        two = t[i:i + 2]
        if two == '//':
            i = t.find('\n', i)
            i = n if i < 0 else i
            continue
        if two == '/*':
            i = t.find('*/', i) + 2
            continue
        if c == "'":
            k = i + 1
            k += 2 if t[k] == BS else 1
            while t[k] != "'":
                k += 1
            i = k + 1
            continue
        if c in '$@"':
            j = i
            while t[j] == '$':
                j += 1
            verbatim = False
            while t[j] == '@':
                verbatim = True
                j += 1
            if t[j] != '"':
                i += 1
                continue
            q = 0
            while t[j] == '"':
                q += 1
                j += 1
            if q >= 3:
                i = t.find('"' * q, j) + q
                while i < n and t[i] == '"':
                    i += 1
                continue
            if q == 2:
                i = j
                continue
            k = j
            while True:
                if t[k] == BS and not verbatim:
                    k += 2
                    continue
                if verbatim and t[k:k + 2] == '""':
                    k += 2
                    continue
                if t[k] == '"':
                    break
                k += 1
            i = k + 1
            continue
        if c in '({[':
            depth += 1
            opened = opened or c == '{'
        elif c in ')}]':
            depth -= 1
            if c == '}' and depth == 0 and opened:
                return i + 1
        elif c == ';' and depth == 0:
            return i + 1
        i += 1
    raise ValueError('declaration does not end')


def find_decl(t, name):
    return re.search(r'^public (?:sealed |static |abstract |readonly )*(?:record struct|record|class|struct|interface|enum) ' + re.escape(name) + r'\b', t, re.M)


def header_usings(t):
    out = []
    for line in t.replace('\r\n', '\n').split('\n'):
        s = line.strip()
        if s == '' or s.startswith('//'):
            continue
        if re.match(r'using [^;(=]*;$', s):
            out.append(s)
            continue
        break
    return out


FRAMEWORK = {
    'System.Text': r'StringBuilder|Encoding|Rune', 'System.Globalization': r'CultureInfo|NumberStyles|DateTimeStyles|CompareInfo',
    'System.Text.Json': r'Json\w+|Utf8\w+', 'System.Text.RegularExpressions': r'Regex|Match|Group', 'System.Data': r'SqlDbType|DataTable|DataRow|IDb\w+',
    'System.Collections.Concurrent': r'Concurrent\w+', 'System.Runtime.CompilerServices': r'ConditionalWeakTable|CallerMemberName|MethodImpl',
}


def declared_by_namespace(root):
    decl = {}
    for rel in repo_files(root, ('.cs',)):
        t = rd(os.path.join(root, rel))
        m = re.search(r'^namespace ([\w.]+);', t, re.M)
        if m:
            for x in re.findall(r'^(?:public|internal) (?:sealed |static |abstract |readonly )*(?:record struct|record|class|struct|interface|enum) (\w+)', t, re.M):
                decl.setdefault(m.group(1), set()).add(x)
    return decl


def cmd_rename(root, args, dry):
    if len(args) < 2 or len(args) % 2:
        sys.exit('rename takes OLD NEW pairs')
    pairs = list(zip(args[::2], args[1::2]))
    n = 0
    for rel in repo_files(root, ('.cs', '.tt', '.md', '.py')):
        p = os.path.join(root, rel)
        s = rd(p)
        t = s
        for old, new in pairs:
            t = re.sub(r'\b' + re.escape(old) + r'\b', new, t)
        if t != s:
            n += 1
            print('rename in', rel)
            if not dry:
                wr(p, t)
    print(n, 'files')


def cmd_use(root, args, dry, anchor='CodeGenNew.Core'):
    namespace, types = args[0], args[1:]
    n = 0
    for rel in repo_files(root, ('.cs', '.tt')):
        p = os.path.join(root, rel)
        s = rd(p)
        nl = '\r\n' if '\r\n' in s else '\n'
        own = re.search(r'^namespace ([\w.]+);', s, re.M)
        if (own and own.group(1) == namespace) or not re.search(r'\b(' + '|'.join(map(re.escape, types)) + r')\b', s):
            continue
        if rel.endswith('.tt'):
            line = f'<#@ import namespace="{namespace}" #>'
            m = re.search(r'<#@ import namespace="' + re.escape(anchor) + r'" #>', s)
            if line in s:
                continue
            if not m:
                print('NO IMPORT ANCHOR', rel)
                continue
            s = s[:m.end()] + nl + line + s[m.end():]
        else:
            line = f'using {namespace};'
            if line in s:
                continue
            limit = s.find('namespace ' + own.group(1)) if own else len(s)
            ms = [m for m in re.finditer(r'^using [^\n]*;\r?\n', s, re.M) if m.start() < limit]
            s = (s[:ms[-1].end()] + line + nl + s[ms[-1].end():]) if ms else line + nl + s
        n += 1
        print('use in', rel)
        if not dry:
            wr(p, s)
    print(n, 'files')


def cmd_split(root, args, dry, to_dir, to_ns):
    src, names = args[0], args[1:]
    p = os.path.join(root, src) if not os.path.isabs(src) else src
    t = rd(p)
    nl = '\r\n' if '\r\n' in t else '\n'
    src_ns = re.search(r'^namespace ([\w.]+);', t, re.M).group(1)
    ns = to_ns or src_ns
    folder = to_dir or os.path.dirname(p)
    heads = header_usings(t)
    decl = declared_by_namespace(root)
    cuts = []
    for name in names:
        m = find_decl(t, name)
        if not m:
            sys.exit(f'{name} is not a top-level public type of {src}')
        lines = t[:m.start()].split('\n')
        k = len(lines) - 2
        while k >= 0 and (lines[k].lstrip().startswith('///') or lines[k].lstrip().startswith('[')):
            k -= 1
        begin = len('\n'.join(lines[:k + 1])) + (1 if k >= 0 else 0)
        end = decl_end(t, m.end())
        if t[end:end + 2] == '\r\n':
            end += 2
        elif t[end:end + 1] == '\n':
            end += 1
        cuts.append((begin, end, name))
    for begin, end, name in sorted(cuts, reverse=True):
        body = t[begin:end].rstrip('\r\n') + nl
        keep = []
        for u in heads:
            ref = u[len('using '):-1].strip()
            if ref.startswith('static '):
                continue
            ok = any(re.search(r'\b' + x + r'\b', body) for x in decl.get(ref, ())) if ref in decl else bool(re.search(FRAMEWORK[ref], body)) if ref in FRAMEWORK else False
            if ok:
                keep.append(u)
        out = nl.join(keep) + (nl + nl if keep else '') + f'namespace {ns};' + nl + nl + body
        target = os.path.join(folder, name + '.cs')
        if os.path.exists(target):
            sys.exit(f'{target} exists')
        print('split', name, '->', os.path.relpath(target, root))
        before = t[:begin]
        after = t[end:]
        # drop one blank line so the gap is not doubled
        if before.endswith(nl + nl) and after.startswith(nl):
            after = after[len(nl):]
        t = before + after
        if not dry:
            wr(target, out)
    if not dry:
        wr(p, t)
    if ns != src_ns:
        print(f'namespace changed to {ns}: now run  use {ns} ' + ' '.join(names))


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        print(__doc__)
        return
    opts = {'root': None, 'dry': False, 'to_dir': None, 'to_ns': None, 'anchor': 'CodeGenNew.Core'}
    rest = []
    i = 0
    while i < len(a):
        if a[i] == '--dry':
            opts['dry'] = True
        elif a[i] in ('--root', '--to-dir', '--to-namespace', '--tt-anchor'):
            opts[{'--root': 'root', '--to-dir': 'to_dir', '--to-namespace': 'to_ns', '--tt-anchor': 'anchor'}[a[i]]] = a[i + 1]
            i += 1
        else:
            rest.append(a[i])
        i += 1
    root = opts['root'] or subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip()
    cmd, args = rest[0], rest[1:]
    if cmd == 'rename':
        cmd_rename(root, args, opts['dry'])
    elif cmd == 'use':
        cmd_use(root, args, opts['dry'], opts['anchor'])
    elif cmd == 'split':
        cmd_split(root, args, opts['dry'], opts['to_dir'], opts['to_ns'])
    else:
        sys.exit('commands: rename, split, use')


if __name__ == '__main__':
    main()
