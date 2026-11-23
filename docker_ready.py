"""Says whether the Docker engine answers and, with --start, starts Docker Desktop (Windows) and waits until it does.

  python docker_ready.py                    check only: prints the engine version, exit 0; or says it is down, exit 1
  python docker_ready.py --start            when the engine is down, start Docker Desktop and wait (default 180 s)
  python docker_ready.py --start --timeout 300
  python docker_ready.py --self-test

Starting Docker Desktop is a change on the user's machine: say so before using --start. Without --start nothing is started.
`docker info` is the probe because a started Docker Desktop shows its window long before the engine pipe exists.
The first start after a crash can print "removing stale socket ... userAnalyticsOtlpHttp.sock: The file cannot be accessed by the system";
the engine often still comes up (this tool keeps waiting), and when it does not, the docker skill's section 5 gives the fix (restart Windows).
Exit codes: 0 engine up, 1 down (no --start), 3 --start but Docker Desktop is not installed where expected, 5 still down after the wait.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

PROBE_SECONDS = 20
POLL_SECONDS = 5


def probe():
    """The engine's version when `docker info` answers, otherwise None."""
    try:
        result = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, text=True, timeout=PROBE_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def desktop_exe():
    candidates = [Path(os.environ.get(name, "")) / "Docker" / "Docker" / "Docker Desktop.exe" for name in ("ProgramFiles", "ProgramW6432")]
    return next((c for c in candidates if c.is_file()), None)


def launch(exe):
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(exe)], creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def stale_socket():
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "Docker" / "run" / "userAnalyticsOtlpHttp.sock" if local else None


def ensure(start, timeout, probe=probe, desktop_exe=desktop_exe, launch=launch, sleep=time.sleep, clock=time.monotonic, say=print):
    version = probe()
    if version:
        say(f"docker engine up: {version}")
        return 0
    if not start:
        say("docker engine is down (run with --start to start Docker Desktop)")
        return 1
    exe = desktop_exe()
    if not exe:
        say("Docker Desktop.exe was not found under Program Files: start Docker by hand")
        return 3
    say(f"starting {exe}")
    launch(exe)
    began = clock()
    while clock() - began < timeout:
        sleep(POLL_SECONDS)
        version = probe()
        if version:
            say(f"docker engine up: {version} (after {int(clock() - began)} s)")
            return 0
    sock = stale_socket()
    say(f"docker engine still down after {timeout} s")
    if sock and sock.exists():
        say(f"{sock} exists: if Docker Desktop shows the 'removing stale socket' error, quit it, restart Windows, then start it again (docker skill, section 5)")
    return 5


def self_test():
    failed = 0

    def check(name, got, expected):
        nonlocal failed
        if got != expected:
            failed += 1
            print(f"FAIL {name}: expected {expected!r}, got {got!r}")

    lines = []
    now = [0.0]

    def clock():
        return now[0]

    def sleep(seconds):
        now[0] += seconds

    check("already up", ensure(False, 10, probe=lambda: "28.0.1", say=lines.append), 0)
    check("down, check only", ensure(False, 10, probe=lambda: None, say=lines.append), 1)
    check("not installed", ensure(True, 10, probe=lambda: None, desktop_exe=lambda: None, say=lines.append), 3)

    answers = iter([None, None, None, "28.0.1"])
    launched = []
    check("comes up after three polls", ensure(True, 60, probe=lambda: next(answers), desktop_exe=lambda: Path("Docker Desktop.exe"),
                                              launch=launched.append, sleep=sleep, clock=clock, say=lines.append), 0)
    check("launched once", len(launched), 1)

    now[0] = 0.0
    check("never comes up", ensure(True, 20, probe=lambda: None, desktop_exe=lambda: Path("Docker Desktop.exe"),
                                   launch=lambda exe: None, sleep=sleep, clock=clock, say=lines.append), 5)
    check("wait was bounded", now[0] <= 25, True)
    print("all checks passed" if not failed else f"{failed} check(s) failed")
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", action="store_true", help="start Docker Desktop when the engine is down")
    parser.add_argument("--timeout", type=int, default=180, help="seconds to wait after starting (default 180)")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        sys.exit(self_test())
    sys.exit(ensure(args.start, args.timeout))


if __name__ == "__main__":
    main()
