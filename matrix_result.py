"""Summarizes the log of a CodeGenNew matrix run (Docs/Verification/Tools/matrix_check.py) and finds the scratch projects it left behind.

  python matrix_result.py LOG                      one line per cell: PASS, FAIL or SKIP; the first words of a failure; the output folder of each section
  python matrix_result.py LOG --full               a failure's whole message
  python matrix_result.py --latest StoreAvail      the newest codegen_StoreAvail* scratch folders under %TEMP% (newest first), to serve or click through
  python matrix_result.py LOG --failed-only        only the cells that did not pass

Exit code 1 when a cell failed. The log is what `run_logged.py` wrote (or any file holding the matrix output); the cell lines look like `blazor   FAIL  <message>`.
"""
import argparse
import os
import re
import sys
import tempfile
from pathlib import Path

CELL = re.compile(r"^(?P<stack>[a-z0-9_]+)\s+(?P<status>PASS|FAIL|SKIP)\b\s*(?P<message>.*)$")


def latest(name, count):
    temp = Path(os.environ.get("TEMP") or tempfile.gettempdir())
    folders = sorted((p for p in temp.glob(f"codegen_{name}*") if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    if not folders:
        print(f"no codegen_{name}* folder under {temp}")
        return 1
    for folder in folders[:count]:
        out = folder / "out"
        parts = sorted(p.name for p in out.iterdir() if p.is_dir()) if out.is_dir() else []
        print(f"{folder}   {', '.join(parts)}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("log", nargs="?")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--failed-only", action="store_true")
    parser.add_argument("--latest", metavar="NAME")
    parser.add_argument("--count", type=int, default=3, help="folders listed by --latest (default 3)")
    args = parser.parse_args()
    if args.latest:
        return latest(args.latest, args.count)
    if not args.log:
        parser.error("give the log file or --latest NAME")
    text = Path(args.log).read_text(encoding="utf-8", errors="replace")
    failed = passed = skipped = 0
    for line in text.splitlines():
        line = line.rstrip()
        if line.startswith("== "):
            print(line)
        elif line.startswith("output:"):
            print("  " + line)
        elif (m := CELL.match(line)):
            status = m.group("status")
            if status == "FAIL":
                failed += 1
            elif status == "PASS":
                passed += 1
            else:
                skipped += 1
            if args.failed_only and status == "PASS":
                continue
            message = m.group("message")
            if not args.full and len(message) > 200:
                message = message[:200] + " ..."
            print(f"  {m.group('stack'):<9}{status}  {message}".rstrip())
        elif line.startswith("FINISHED"):
            print(line)
    print(f"cells: {passed} passed, {failed} failed, {skipped} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
