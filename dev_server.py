"""Starts a Node front-end dev server (Vite or `ng serve`) in the background, waits until it answers, and stops it again by port. Windows.

  python dev_server.py start vite FOLDER --port 5173                    npx vite --port 5173 (React)
  python dev_server.py start ng FOLDER --port 4300                      npx ng serve --proxy-config proxy.conf.json --port 4300 (Angular; --no-proxy leaves the proxy out)
  python dev_server.py stop 5173 4300

start runs the server in FOLDER, detached, with its output in <FOLDER>/../dev_<port>.log, and returns once http://localhost:PORT/ answers (any status
below 500) or fails with the end of the log after --timeout seconds. A server already answering on the port is left alone ("already up", exit 0).
stop ends the process that listens on each port, with its children (the dev server is node.exe plus helpers), but only when that process is node.exe
(exit 2 for any other program: use stop_dev_server.py for a dotnet API). It is the Node counterpart of serve_project.py, which starts the API.
"""
import argparse
import csv
import io
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def answers(url):
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return response.status < 500
    except urllib.error.HTTPError as error:
        return error.code < 500
    except Exception:
        return False


def listener(port):
    """The pid that listens on the port, or None."""
    # no -p tcp: that lists IPv4 only, and Vite and ng serve listen on [::1]
    text = subprocess.run(["netstat", "-ano"], capture_output=True, text=True).stdout
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3] == "LISTENING" and re.search(rf":{port}$", parts[1]):
            return int(parts[4])
    return None


def image_name(pid):
    text = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout.strip()
    rows = list(csv.reader(io.StringIO(text)))
    return rows[0][0] if rows and len(rows[0]) > 1 else ""


def start(args):
    folder = Path(args.folder).resolve()
    if not (folder / "package.json").is_file():
        sys.exit(f"{folder} has no package.json")
    if not (folder / "node_modules").is_dir():
        sys.exit(f"{folder} has no node_modules: run npm install first")
    url = f"http://localhost:{args.port}/"
    if answers(url):
        print(f"already up: {url}")
        return 0
    if args.kind == "vite":
        command = ["npx", "vite", "--port", str(args.port)]
    else:
        command = ["npx", "ng", "serve", "--port", str(args.port)]
        if not args.no_proxy and (folder / "proxy.conf.json").is_file():
            command += ["--proxy-config", "proxy.conf.json"]
    log = folder.parent / f"dev_{args.port}.log"
    with open(log, "wb") as out:
        process = subprocess.Popen(command, cwd=folder, shell=True, stdout=out, stderr=subprocess.STDOUT, env=dict(os.environ),
                                   creationflags=0x00000008 | 0x00000200)   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        if answers(url):
            print(f"up: {url}  (pid {listener(args.port) or process.pid}, log {log})")
            return 0
        time.sleep(2)
    tail = log.read_text(errors="replace").splitlines()[-15:]
    print("not answering after %d s; the log ends:\n%s" % (args.timeout, "\n".join(tail)))
    return 1


def stop(args):
    code = 0
    for port in args.ports:
        pid = listener(port)
        if pid is None:
            print(f"{port}: nothing listens")
            continue
        name = image_name(pid)
        if name.lower() != "node.exe":
            print(f"{port}: pid {pid} is {name or 'unknown'}, not node.exe; left alone")
            code = 2
            continue
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
        print(f"{port}: stopped node.exe pid {pid}")
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("start")
    s.add_argument("kind", choices=["vite", "ng"])
    s.add_argument("folder")
    s.add_argument("--port", type=int, required=True)
    s.add_argument("--no-proxy", action="store_true")
    s.add_argument("--timeout", type=int, default=120)
    t = sub.add_parser("stop")
    t.add_argument("ports", nargs="+", type=int)
    args = parser.parse_args()
    return start(args) if args.command == "start" else stop(args)


if __name__ == "__main__":
    sys.exit(main())
