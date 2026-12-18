r"""List and remove the scratch projects that CodeGenNew's verification tools leave in the temp folder (the user has little disk space).

  python scratch_clean.py                              list what there is: folder, size, age
  python scratch_clean.py clean --older-than 2         remove the scratch folders older than 2 hours
  python scratch_clean.py clean --all                  remove every scratch folder
  python scratch_clean.py clean --all --dry-run        show what would go
  python scratch_clean.py clean --all --snapshots      also the sample snapshots (sample_snapshot.py backup) older than --older-than
  python scratch_clean.py configs [--remove]           the CLI project files whose scratch database is gone

A scratch folder is a folder of the temp folder named codegen_<project>_<8 characters> (new_scratch_project.py, matrix_check.py), auth0_desktop_<8 characters>
or sample_run_<..> output (auth0_desktop_check.py). Nothing else is touched: not a sample, not a repository, not a folder that does not match those names.
A scratch project file (Projects\<name>.config of the CLI) is an orphan when its DatabaseName points into a codegen_ folder that no longer exists; `configs`
lists them and --remove deletes them. A folder a program still holds open is reported and left.
"""
import argparse
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

SCRATCH = re.compile(r"^(codegen_[A-Za-z0-9_]+_[a-z0-9_]{8}|auth0_desktop_[a-z0-9_]{8})$")
DEFAULT_PROJECTS = Path(r"C:\Github\CodeGenNew\CodeGenNew.Cli\bin\Debug\net11.0\Projects")


def size_of(path):
    total = 0
    for root, _, files in os.walk(long(path)):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def long(path):
    """Windows long-path form, so node_modules and target folders can be walked and removed."""
    text = str(Path(path).resolve())
    return text if not os.name == "nt" or text.startswith("\\\\?\\") else "\\\\?\\" + text


def human(count):
    for unit in ("B", "KB", "MB", "GB"):
        if count < 1024 or unit == "GB":
            return f"{count:.0f} {unit}" if unit == "B" else f"{count:.1f} {unit}"
        count /= 1024


def scratch_folders(temp):
    for entry in sorted(Path(temp).iterdir()):
        if entry.is_dir() and SCRATCH.match(entry.name):
            yield entry


def snapshot_folders(temp):
    root = Path(temp) / "sample_snapshots"
    if root.is_dir():
        yield from sorted(p for p in root.iterdir() if p.is_dir())


def age_hours(path):
    return (time.time() - path.stat().st_mtime) / 3600


def remove(path):
    def writable(function, target, _):
        os.chmod(target, stat.S_IWRITE)
        function(target)

    shutil.rmtree(long(path), onerror=writable)


def listing(args):
    total = 0
    rows = [(p, "scratch") for p in scratch_folders(args.temp)] + [(p, "snapshot") for p in snapshot_folders(args.temp)]
    for path, kind in rows:
        size = size_of(path)
        total += size
        print(f"{human(size):>10}  {age_hours(path):6.1f} h  {kind:8}  {path.name}")
    print(f"{len(rows)} folders, {human(total)}")


def clean(args):
    wanted = [p for p in scratch_folders(args.temp)]
    if args.snapshots:
        wanted += list(snapshot_folders(args.temp))
    if not args.all and args.older_than is None:
        sys.exit("say what to remove: --all, or --older-than HOURS")
    freed = removed = 0
    for path in wanted:
        if not args.all and age_hours(path) < args.older_than:
            continue
        size = size_of(path)
        if args.dry_run:
            print(f"would remove {path.name} ({human(size)})")
            continue
        try:
            remove(path)
        except OSError as error:
            print(f"left {path.name}: {error.strerror or error}")
            continue
        removed += 1
        freed += size
        print(f"removed {path.name} ({human(size)})")
    print(f"{'would free' if args.dry_run else 'freed'} {human(freed)} in {removed} folders" if not args.dry_run else "dry run: nothing removed")


def orphan_configs(projects, temp):
    for config in sorted(Path(projects).glob("*.config")):
        try:
            text = config.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        match = re.search(r"^DatabaseName\s*=\s*(.+)$", text, re.M)
        if not match:
            continue
        database = match.group(1).strip().replace("/", "\\")
        marker = os.path.join(str(temp), "codegen_").replace("/", "\\").lower()
        if database.lower().startswith(marker) and not Path(database).exists():
            yield config


def configs(args):
    found = list(orphan_configs(args.projects, args.temp))
    for config in found:
        if args.remove:
            config.unlink()
        print(("removed " if args.remove else "orphan  ") + config.name)
    print(f"{len(found)} project files whose scratch database is gone" + (" (removed)" if args.remove else " (run with --remove to delete them)"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--temp", default=tempfile.gettempdir())
    sub = parser.add_subparsers(dest="command")
    clean_parser = sub.add_parser("clean")
    clean_parser.add_argument("--older-than", type=float, metavar="HOURS")
    clean_parser.add_argument("--all", action="store_true")
    clean_parser.add_argument("--snapshots", action="store_true", help="also the folders of sample_snapshot.py (all of them with --all)")
    clean_parser.add_argument("--dry-run", action="store_true")
    config_parser = sub.add_parser("configs")
    config_parser.add_argument("--projects", default=str(DEFAULT_PROJECTS))
    config_parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    {None: listing, "clean": clean, "configs": configs}[args.command](args)


if __name__ == "__main__":
    main()
