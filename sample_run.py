"""Regenerates a generated sample with its docs/Regenerate.sh, reports the result, and runs its API and front end. Windows.

  python sample_run.py C:/Samples/Shop                     regenerate (REPLACE=1), build and test
  python sample_run.py C:/Samples/Shop --start             the same, then start the API and the front end when everything passed
  python sample_run.py C:/Samples/Shop --start --no-regen  only start them
  python sample_run.py C:/Samples/Shop --stop              stop both

--keep runs without REPLACE=1. The full output goes to <temp>/sample_run_<name>.log; only failures, errors and the summary lines are printed.
The API is the folder with Properties/launchSettings.json (its applicationUrl gives the port); the front end is the folder with a vite.config.*
(port 5173) or an angular.json (port 4300). --api-port and --ui-port override. Regenerate.sh stops whatever listens on the sample's ports first.
Exit 1 when the regeneration, a build, a test or a server failed.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORTED = re.compile(r"^FAIL\b|^Error\b|\berror (CS|TS|MSB|NU)\d+|^Done:|^\s*Tests\s+\d|^\s*(Passed|Failed|Skipped)!\s")


def git_bash():
    """Git's bash: a bare "bash" on Windows can be the WSL launcher, which cannot see C:/ paths."""
    git = shutil.which("git")
    if git:
        for folder in Path(git).resolve().parents:
            if (folder / "bin" / "bash.exe").is_file():
                return str(folder / "bin" / "bash.exe")
    sys.exit("Git Bash was not found next to git")


def api_of(sample):
    for settings in sorted(sample.glob("*/Properties/launchSettings.json")):
        found = re.search(r'"applicationUrl"\s*:\s*"[^"]*?http://localhost:(\d+)', settings.read_text(encoding="utf-8-sig"))
        if found:
            return settings.parent.parent, int(found.group(1))
    return None


def ui_of(sample):
    for package in sorted(sample.glob("*/package.json")):
        folder = package.parent
        if any(folder.glob("vite.config.*")):
            return folder, "vite", 5173
        if (folder / "angular.json").is_file():
            return folder, "ng", 4300
    return None


def regenerate(sample, replace):
    script = sample / "docs" / "Regenerate.sh"
    if not script.is_file():
        sys.exit(f"{script} is missing")
    log = Path(tempfile.gettempdir()) / f"sample_run_{sample.name}.log"
    env = dict(os.environ, REPLACE="1" if replace else "0")
    with open(log, "wb") as out:
        code = subprocess.run([git_bash(), script.as_posix()], cwd=sample, env=env, stdout=out, stderr=subprocess.STDOUT).returncode
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    shown = list(dict.fromkeys(line.strip()[:220] for line in lines if REPORTED.search(line)))
    failed = code != 0 or any(line.startswith(("FAIL", "Error")) for line in shown)
    print("\n".join(shown[:40]))
    if len(shown) > 40:
        print(f"... {len(shown) - 40} more lines")
    print(f"regenerate: {'FAILED' if failed else 'ok'} (exit {code}, log {log})")
    return not failed


def tool(name, *arguments):
    result = subprocess.run([sys.executable, str(HERE / name), *map(str, arguments)], capture_output=True, text=True)
    print((result.stdout + result.stderr).strip())
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sample")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--no-regen", action="store_true")
    parser.add_argument("--keep", action="store_true", help="do not set REPLACE=1")
    parser.add_argument("--api-port", type=int)
    parser.add_argument("--ui-port", type=int)
    args = parser.parse_args()
    sample = Path(args.sample).resolve()
    if not sample.is_dir():
        sys.exit(f"{sample} is not a folder")
    api, ui = api_of(sample), ui_of(sample)
    api_port = args.api_port or (api[1] if api else None)
    ui_port = args.ui_port or (ui[2] if ui else None)

    if args.stop:
        codes = []
        if api:
            codes.append(tool("serve_project.py", "stop", api_port))
        if ui:
            codes.append(tool("dev_server.py", "stop", ui_port))
        return 1 if any(codes) else 0

    if not args.no_regen and not regenerate(sample, not args.keep):
        return 1
    if not args.start:
        return 0
    codes = []
    if api:
        codes.append(tool("serve_project.py", "start", api[0], "--port", api_port))
    if ui:
        codes.append(tool("dev_server.py", "start", ui[1], ui[0], "--port", ui_port))
    if not api and not ui:
        print("no API or front end found to start")
        return 1
    return 1 if any(codes) else 0


if __name__ == "__main__":
    sys.exit(main())
