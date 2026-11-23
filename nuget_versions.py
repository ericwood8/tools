"""Latest versions of NuGet packages, and what one version targets and depends on, from nuget.org (no dotnet CLI needed).

  python nuget_versions.py ID [ID ...]                    latest stable, latest prerelease (only when newer) and the last few versions
  python nuget_versions.py ID [ID ...] --last 12          show more versions
  python nuget_versions.py ID --deps 17.0.0               target frameworks and dependencies of that version (the nuspec)
  python nuget_versions.py Microsoft.EntityFrameworkCore.SqlServer --major 11     newest stable 11.x only

Exit 0 when every id was found, 1 when one was not (the others are still printed), 2 for a usage error or no network.
Package ids are case-insensitive. Only the public nuget.org flat container is read; nothing is installed or changed.
"""
import argparse
import json
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

BASE = "https://api.nuget.org/v3-flatcontainer"
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+.*)?$")


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "nuget-versions-tool"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def sort_key(version):
    match = SEMVER.match(version)
    if not match:
        return ((0, 0, 0, 0), 0, ())
    major, minor, patch, revision, pre = match.groups()
    numbers = (int(major), int(minor), int(patch), int(revision or 0))
    if pre is None:
        return (numbers, 1, ())
    parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split("."))
    return (numbers, 0, parts)


def is_pre(version):
    return "-" in version


def versions_of(package):
    try:
        data = json.loads(fetch(f"{BASE}/{package.lower()}/index.json"))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    return sorted(data["versions"], key=sort_key)


def show_versions(package, args):
    versions = versions_of(package)
    if versions is None:
        print(f"{package}: not found on nuget.org")
        return False
    if args.major is not None:
        versions = [v for v in versions if v.split(".")[0] == str(args.major)]
        if not versions:
            print(f"{package}: no {args.major}.x versions")
            return True
    stable = [v for v in versions if not is_pre(v)]
    latest_stable = stable[-1] if stable else None
    latest = versions[-1]
    line = f"{package}: stable {latest_stable or '-'}"
    if is_pre(latest):
        line += f"   prerelease {latest}"
    print(line)
    print("  last: " + " ".join(versions[-args.last:]))
    return True


def show_deps(package, version):
    try:
        text = fetch(f"{BASE}/{package.lower()}/{version}/{package.lower()}.nuspec").decode("utf-8-sig")
    except urllib.error.HTTPError as error:
        print(f"{package} {version}: {error.code} (no such version)")
        return False
    root = ET.fromstring(text)
    namespace = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
    metadata = root.find(f"{namespace}metadata")
    print(f"{package} {version}")
    dependencies = metadata.find(f"{namespace}dependencies")
    if dependencies is None:
        print("  no dependencies listed")
        return True
    groups = dependencies.findall(f"{namespace}group")
    if not groups:
        groups = [dependencies]
    for group in groups:
        print(f"  target: {group.get('targetFramework') or '(any)'}")
        items = group.findall(f"{namespace}dependency")
        for item in items:
            print(f"    {item.get('id')} {item.get('version')}")
        if not items:
            print("    (none)")
    return True


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Latest NuGet versions", usage=__doc__)
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--last", type=int, default=5)
    parser.add_argument("--major", type=int)
    parser.add_argument("--deps", metavar="VERSION")
    args = parser.parse_args()
    if not args.ids:
        sys.exit(__doc__)
    if args.deps and len(args.ids) != 1:
        print("--deps takes exactly one package id", file=sys.stderr)
        return 2
    ok = True
    try:
        for package in args.ids:
            ok = (show_deps(package, args.deps) if args.deps else show_versions(package, args)) and ok
    except urllib.error.URLError as error:
        print(f"cannot reach nuget.org: {error}", file=sys.stderr)
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
