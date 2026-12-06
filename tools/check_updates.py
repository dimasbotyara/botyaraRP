"""Pull the configured upstream with Dulwich, then refresh changed dependencies."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from dulwich import porcelain
from dulwich.repo import Repo

from tools.zip_update import update_zip_download

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    root = PROJECT_ROOT
    if not (root / ".git").exists():
        try:
            changed, old_requirements, new_requirements = update_zip_download(root)
            if changed and new_requirements != old_requirements and new_requirements is not None:
                requirements_path = root / "requirements.txt"
                print("requirements.txt changed; installing updated Python dependencies...")
                subprocess.check_call(
                    [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q",
                     "-r", str(requirements_path)],
                    cwd=root,
                )
            if changed:
                print("Update complete. Restart the application if it is running.")
            return 0
        except Exception as exc:  # network, archive, or local-file conflict
            print(f"Could not update the ZIP checkout: {exc}", file=sys.stderr)
            return 1

    try:
        with Repo(str(root)) as repo:
            head_ref = repo.refs.read_ref(b"HEAD") or b""
            if not head_ref.startswith(b"ref: refs/heads/"):
                print("Cannot update from a detached HEAD; check out a local branch first.")
                return 2

            local_branch_ref = head_ref[5:]
            local_branch = local_branch_ref.removeprefix(b"refs/heads/")
            config = repo.get_config()
            remote_name = b"origin"
            merge_ref = b"refs/heads/main"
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
                print("No Git remote is configured; cannot update this checkout.")
                return 2

            expected_local = b"refs/heads/" + merge_ref.removeprefix(b"refs/heads/")
            if local_branch_ref != expected_local:
                print(
                    "Refusing to pull: the current local branch does not match its configured "
                    "upstream branch. Switch to the intended branch first."
                )
                return 2

            status = porcelain.status(repo)
            if status.staged["add"] or status.staged["delete"] or status.staged["modify"] \
                    or status.unstaged or status.untracked:
                print("Refusing to update: commit or back up all tracked and untracked changes first.")
                return 2

            before = repo.head()
            requirements_path = root / "requirements.txt"
            old_requirements = requirements_path.read_bytes() if requirements_path.exists() else None
            print(f"Checking {remote_name.decode()} at {remote_url} ...")
            # Dulwich performs a safe fast-forward only; force is deliberately disabled.
            porcelain.pull(
                str(root),
                remote_location=remote_url,
                refspecs=merge_ref,
                fast_forward=True,
                ff_only=True,
            )
            after = repo.head()

            if after == before:
                print("Already up to date.")
                return 0

            print(f"Updated: {before.decode()[:12]} → {after.decode()[:12]}")
            new_requirements = requirements_path.read_bytes() if requirements_path.exists() else None
            if new_requirements != old_requirements and requirements_path.exists():
                print("requirements.txt changed; installing updated Python dependencies...")
                subprocess.check_call(
                    [sys.executable, "-m", "pip", "install", "-r", str(requirements_path)],
                    cwd=root,
                )
            print("Update complete. Restart the application if it is running.")
            return 0
    except Exception as exc:  # network, protocol, repository, or dependency errors
        print(f"Could not update the project: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
