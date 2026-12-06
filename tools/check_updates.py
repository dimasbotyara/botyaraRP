"""Fetch the configured upstream with Dulwich and report whether it moved.

This checks for updates without changing the checked-out files or branch.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from dulwich import porcelain
from dulwich.repo import Repo


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    try:
        with Repo(str(root)) as repo:
            config = repo.get_config()
            head_ref = repo.refs.read_ref(b"HEAD") or b""
            local_branch_ref = head_ref[5:] if head_ref.startswith(b"ref: ") else b""
            local_branch = local_branch_ref.removeprefix(b"refs/heads/")
            remote_name = b"origin"
            merge_ref = b"refs/heads/main"

            if local_branch:
                branch_section = (b"branch", local_branch)
                try:
                    remote_name = config.get(branch_section, b"remote")
                    merge_ref = config.get(branch_section, b"merge")
                except KeyError:
                    pass

            remote_section = (b"remote", remote_name)
            try:
                remote_url = config.get(remote_section, b"url").decode("utf-8")
            except KeyError:
                print("No Git remote is configured; cannot check for updates.")
                return 2

            print(f"Checking {remote_name.decode()} at {remote_url} ...")
            result = porcelain.fetch(
                str(root),
                remote_location=remote_url,
                outstream=io.StringIO(),
                errstream=io.BytesIO(),
                quiet=True,
            )
            upstream = result.refs.get(merge_ref)
            if upstream is None:
                # If no branch tracking config exists, use the remote's default branch.
                upstream = result.refs.get(b"HEAD")
            if upstream is None:
                print("Could not identify the remote's default branch.")
                return 2

            current = repo.head()
            if current == upstream:
                print("You're up to date.")
                return 0

            print("An update is available.")
            print(f"  Local:  {current.decode()[:12]}")
            print(f"  Remote: {upstream.decode()[:12]}")
            print("This check only fetched Git metadata; it did not modify your files.")
            print("Review your changes, back up instance/ if needed, then update deliberately.")
            print("With Dulwich: python -c \"from dulwich import porcelain; porcelain.pull('.')\"")
            return 0
    except Exception as exc:  # network, protocol, malformed repository, etc.
        print(f"Could not check for updates: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
