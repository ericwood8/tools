"""Starts a generated ASP.NET API or Blazor project in the background, waits until it answers, and stops it again. Windows.

  python serve_project.py start C:/x/out/Shop.Api --port 5080 [--path /api/regions] [--env NAME=VALUE ...] [--timeout 120]
  python serve_project.py start C:/x/out/Shop.Blazor --port 5190
  python serve_project.py stop 5080 5190

start runs `dotnet run --urls http://localhost:PORT` in the project folder, detached, with its output in <folder>/../serve_<port>.log, and returns
once http://localhost:PORT<path> (default /) answers with any status below 500, or fails with the end of the log after --timeout seconds. It prints
the URL and the process id. stop ends whatever listens on each port with stop_dev_server.py (next to this file), so it never touches build servers
or other dotnet processes. A project that was already answering on the port is left alone and reported (exit 0, "already up").
"""
import argparse
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def answers(url):
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return response.status < 500
    except urllib.error.HTTPError as error:
        return error.code < 500
    except Exception:
        return False


def start(args):
    folder = Path(args.folder).resolve()
    if not any(folder.glob("*.csproj")):
        sys.exit(f"{folder} has no .csproj")
    url = f"http://localhost:{args.port}"
    # Git Bash rewrites an argument that starts with / into a Windows path (C:/Program Files/Git/api/x); undo that and accept a path with no leading slash
    path = args.path.replace("\\", "/")
    for prefix in ("C:/Program Files/Git", "C:/Program Files (x86)/Git"):
        if path.startswith(prefix):
            path = path[len(prefix):]
    args.path = "/" + path.lstrip("/")
    if answers(url + args.path):
        print(f"already up: {url}")
        return 0
    log = folder.parent / f"serve_{args.port}.log"
    env = dict(os.environ)
    for item in args.env:
        key, _, value = item.partition("=")
        env[key] = value
    with open(log, "wb") as out:
        process = subprocess.Popen(["dotnet", "run", "--urls", url], cwd=folder, env=env, stdout=out, stderr=subprocess.STDOUT,
                                   creationflags=0x00000008 | 0x00000200)   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        if answers(url + args.path):
            print(f"up: {url}{args.path}  (dotnet run pid {process.pid}, log {log})")
            return 0
        if process.poll() is not None:
            break
        time.sleep(2)
    tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
    print(f"not answering at {url}{args.path} after {args.timeout}s; end of {log}:\n" + "\n".join(tail))
    return 1


def stop(args):
    code = 0
    for port in args.ports:
        result = subprocess.run([sys.executable, str(HERE / "stop_dev_server.py"), "--port", str(port)], capture_output=True, text=True)
        print((result.stdout.strip().splitlines() or ["nothing matched"])[-1])
        code = code or result.returncode
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("start")
    one.add_argument("folder")
    one.add_argument("--port", type=int, required=True)
    one.add_argument("--path", default="/", help="the address that must answer (default /)")
    one.add_argument("--env", action="append", default=[], metavar="NAME=VALUE")
    one.add_argument("--timeout", type=int, default=120)
    two = sub.add_parser("stop")
    two.add_argument("ports", type=int, nargs="+")
    args = parser.parse_args()
    return start(args) if args.command == "start" else stop(args)


if __name__ == "__main__":
    sys.exit(main())
