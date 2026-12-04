#!/usr/bin/env python3
"""Create the version tag and move the latest tag for a release."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

VERSION_RE = re.compile(r"^v\d+\.\d+\.\d+$")


def git(args: list[str], cwd: Path, check: bool = True) -> str:
    proc = subprocess.run(["git", *args], cwd=str(cwd), text=True, capture_output=True, check=False)
    if check and proc.returncode != 0:
        raise SystemExit(proc.stderr.strip() or proc.stdout.strip())
    return proc.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Archive a release with vX.Y.Z and latest tags")
    parser.add_argument("--push", action="store_true", help="push main, the version tag and latest")
    parser.add_argument("--dry-run", action="store_true", help="print actions without changing refs")
    parser.add_argument("--allow-dirty", action="store_true", help="allow an unclean working tree")
    parser.add_argument("--version", help="override static/version.txt")
    args = parser.parse_args()

    repo = Path(__file__).resolve().parents[1]
    version_file = repo / "static" / "version.txt"
    tag = (args.version or version_file.read_text(encoding="utf-8")).strip()
    if not VERSION_RE.fullmatch(tag):
        print(f"invalid version in {version_file}: {tag!r}", file=sys.stderr)
        return 2

    branch = git(["rev-parse", "--abbrev-ref", "HEAD"], repo)
    if branch != "main":
        print(f"release must run on main, current branch: {branch}", file=sys.stderr)
        return 2

    dirty = git(["status", "--porcelain"], repo)
    if dirty and not args.allow_dirty:
        print("working tree is not clean; commit or stash changes first", file=sys.stderr)
        print(dirty, file=sys.stderr)
        return 2

    if git(["rev-parse", "--verify", "--quiet", tag], repo, check=False):
        print(f"version tag already exists: {tag}", file=sys.stderr)
        return 2

    commands = [
        ["git", "tag", "-a", tag, "-m", f"release {tag}"],
        ["git", "tag", "-f", "-a", "latest", "-m", f"latest release {tag}"],
    ]
    if args.push:
        commands += [
            ["git", "push", "origin", "main"],
            ["git", "push", "origin", tag],
            ["git", "push", "origin", "latest", "--force"],
        ]

    for cmd in commands:
        if args.dry_run:
            print("DRY-RUN:", " ".join(cmd))
            continue
        proc = subprocess.run(cmd, cwd=str(repo), text=True, capture_output=True)
        if proc.returncode != 0:
            print(proc.stdout, file=sys.stdout)
            print(proc.stderr, file=sys.stderr)
            return proc.returncode
        print("OK:", " ".join(cmd))

    print("dry run complete; no refs changed" if args.dry_run else f"archived {tag}; latest -> {tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
