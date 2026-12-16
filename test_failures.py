"""Runs `dotnet test` and prints each failing test with its message, read from the TRX file (VSTest runner).

  python test_failures.py CodeGenNew.Tests
  python test_failures.py CodeGenNew.Tests --filter "FullyQualifiedName~ChildGrid" --no-build
  python test_failures.py --trx TestResults/r.trx         only read an existing result file

Prints "passed=N failed=N skipped=N", then for each failure its name and the first --lines lines of the message (default 6, each cut at --width).
--show N stops after N failures (default 20). The TRX goes to a temporary folder, so nothing is left in the project. Exit 0 all passed,
1 a test failed, 2 the run produced no result (a build error: its `error` lines are printed).
"""
import argparse
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {"t": "http://microsoft.com/schemas/VisualStudio/TeamTest/2010"}


def report(trx, args):
    root = ET.parse(trx).getroot()
    results = root.findall(".//t:UnitTestResult", NS)
    failed = [r for r in results if r.get("outcome") == "Failed"]
    passed = sum(1 for r in results if r.get("outcome") == "Passed")
    print(f"passed={passed} failed={len(failed)} skipped={len(results) - passed - len(failed)}")
    for result in failed[:args.show]:
        print(f"\nFAIL {result.get('testName')[:args.width]}")
        message = result.findtext(".//t:ErrorInfo/t:Message", default="(no message)", namespaces=NS)
        lines = [line.rstrip() for line in message.splitlines() if line.strip()]
        for line in lines[:args.lines]:
            print("    " + line[:args.width])
    if len(failed) > args.show:
        print(f"\n... {len(failed) - args.show} more failures (--show)")
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project", nargs="?", default=".")
    parser.add_argument("--filter")
    parser.add_argument("--no-build", action="store_true")
    parser.add_argument("--trx", help="read this result file instead of running the tests")
    parser.add_argument("--lines", type=int, default=6)
    parser.add_argument("--width", type=int, default=250)
    parser.add_argument("--show", type=int, default=20)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.trx:
        return report(args.trx, args)
    with tempfile.TemporaryDirectory() as folder:
        command = ["dotnet", "test", args.project, "--nologo", "-v", "q", "--logger", "trx;LogFileName=result.trx", "--results-directory", folder]
        if args.filter:
            command += ["--filter", args.filter]
        if args.no_build:
            command.append("--no-build")
        run = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
        trx = Path(folder) / "result.trx"
        if trx.is_file():
            return report(trx, args)
        output = (run.stdout or "") + (run.stderr or "")
        errors = list(dict.fromkeys(line.strip() for line in output.splitlines() if re.search(r"\berror\b", line)))
        print("no test result was written" + (":" if errors else "; the output ends:"))
        for line in errors[:args.show] or output.splitlines()[-10:]:
            print("    " + line[:args.width])
        return 2


if __name__ == "__main__":
    sys.exit(main())
