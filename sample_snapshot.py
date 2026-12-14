"""Copies a generated sample folder aside before a regeneration and lists what the regeneration changed. Samples are not git repositories, so this is the undo and the diff.

  python sample_snapshot.py backup C:/Samples/InvoiceSystemReact                   copy without node_modules, bin, obj, dist, target, .vs; prints the folder
  python sample_snapshot.py diff C:/Samples/InvoiceSystemReact SNAPSHOT            changed, new and removed files (text compared ignoring line endings)
  python sample_snapshot.py diff SAMPLE SNAPSHOT --show docs/X.config              also print the unified diff of one file
  python sample_snapshot.py backup SAMPLE --to D:/somewhere                        the snapshot goes under that folder (default %TEMP%/sample_snapshots)

The snapshot folder is <to>/<sample name>_<yyyymmdd_hhmmss>. Generated noise is left out of the diff (tsbuildinfo, .codegen-manifest.json, the .log files in the sample folder);
`--all` includes it. Run it before `REPLACE=1 bash <sample>/docs/Regenerate.sh` and diff afterwards.
"""
import argparse
import difflib
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

SKIP_DIRS = {"node_modules", "bin", "obj", "dist", "target", ".vs", ".git", "__pycache__", ".angular", ".vite"}
NOISE = ("tsbuildinfo", ".codegen-manifest.json")


def noise(relative):
    name = relative.name
    return name.endswith(NOISE) or (name.endswith(".log") and relative.parent == Path("."))


def walk(root):
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for file in files:
            path = Path(current) / file
            yield path.relative_to(root)


def backup(args):
    source = Path(args.sample).resolve()
    if not source.is_dir():
        sys.exit(f"{source} is not a folder")
    base = Path(args.to) if args.to else Path(os.environ.get("TEMP") or tempfile.gettempdir()) / "sample_snapshots"
    target = base / f"{source.name}_{time.strftime('%Y%m%d_%H%M%S')}"
    count = 0
    for relative in walk(source):
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, destination)
        count += 1
    print(f"{count} files copied to {target}")
    return 0


def text_of(path):
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return None


def diff(args):
    if not args.snapshot.strip() or not Path(args.snapshot).is_dir():
        sys.exit(f"snapshot folder not found: '{args.snapshot}'")
    sample, snapshot = Path(args.sample).resolve(), Path(args.snapshot).resolve()
    now = {p for p in walk(sample) if args.all or not noise(p)}
    before = {p for p in walk(snapshot) if args.all or not noise(p)}
    changed = []
    for relative in sorted(now & before):
        a, b = text_of(snapshot / relative), text_of(sample / relative)
        if a is None or b is None:
            if (snapshot / relative).read_bytes() != (sample / relative).read_bytes():
                changed.append(relative)
        elif a != b:
            changed.append(relative)
    for label, items in (("changed", changed), ("new", sorted(now - before)), ("removed", sorted(before - now))):
        for relative in items:
            print(f"{label:<8}{relative.as_posix()}")
    print(f"{len(changed)} changed, {len(now - before)} new, {len(before - now)} removed")
    if args.show:
        relative = Path(args.show)
        a = (text_of(snapshot / relative) or "").splitlines()
        b = (text_of(sample / relative) or "").splitlines()
        for line in difflib.unified_diff(a, b, "before", "after", lineterm="", n=2):
            print(line)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("backup")
    b.add_argument("sample")
    b.add_argument("--to")
    d = sub.add_parser("diff")
    d.add_argument("sample")
    d.add_argument("snapshot")
    d.add_argument("--show")
    d.add_argument("--all", action="store_true")
    args = parser.parse_args()
    return backup(args) if args.command == "backup" else diff(args)


if __name__ == "__main__":
    sys.exit(main())
