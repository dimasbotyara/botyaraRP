"""Update a GitHub ZIP download in place while preserving local runtime data."""
from __future__ import annotations

import hashlib
import json
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

import requests

REPOSITORY = "dimasbotyara/botyaraRP"
API_COMMIT = f"https://api.github.com/repos/{REPOSITORY}/commits/main"
API_ARCHIVE = f"https://api.github.com/repos/{REPOSITORY}/zipball/"
METADATA = ".botyararp-update.json"
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_EXPANDED_BYTES = 256 * 1024 * 1024
MAX_FILES = 10_000
PROTECTED_ROOTS = {
    ".env", ".venv", ".git", "instance", "admins.txt", "logs", "backups",
    "node_modules", ".botyararp-update.json", ".botyararp-update.tmp", ".coverage", "test-results",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_protected(relative: str) -> bool:
    normalized = relative.casefold()
    first = normalized.split("/", 1)[0]
    return first in PROTECTED_ROOTS or normalized.startswith("static/uploads/")


def _manifest_path(root: Path) -> Path:
    return root / METADATA


def _load_manifest(root: Path) -> dict | None:
    path = _manifest_path(root)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise ValueError("ZIP updater metadata is invalid; move .botyararp-update.json aside")
    for relative, digest in data["files"].items():
        parsed = PurePosixPath(relative)
        if (not isinstance(relative, str) or parsed.is_absolute() or ".." in parsed.parts
                or "\\\\" in relative or not isinstance(digest, str) or len(digest) != 64):
            raise ValueError("ZIP updater metadata contains an unsafe file entry")
    return data


def _safe_target(root: Path, relative: str) -> Path:
    target = root / relative
    try:
        target.resolve().relative_to(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError(f"Refusing to write outside project directory: {relative}") from exc
    return target


def _download_archive(sha: str, target: Path) -> None:
    response = requests.get(API_ARCHIVE + sha, timeout=(10, 60), stream=True)
    response.raise_for_status()
    size = 0
    with target.open("wb") as output:
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_ARCHIVE_BYTES:
                raise ValueError("Downloaded source archive exceeds the 64 MiB safety limit")
            output.write(chunk)


def _read_archive(archive_path: Path) -> dict[str, tuple[bytes, int]]:
    files: dict[str, tuple[bytes, int]] = {}
    total_size = 0
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_FILES:
            raise ValueError("Source archive contains too many entries")
        roots = {PurePosixPath(entry.filename).parts[0] for entry in entries if entry.filename}
        if len(roots) != 1:
            raise ValueError("Unexpected archive layout; expected one repository root folder")
        prefix = next(iter(roots))
        for entry in entries:
            if not entry.filename:
                continue
            if "\\" in entry.filename:
                raise ValueError("Backslash paths are not accepted in source archives")
            path = PurePosixPath(entry.filename)
            if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] != prefix:
                raise ValueError("Unsafe path found in source archive")
            relative_parts = path.parts[1:]
            if not relative_parts:
                continue
            relative = "/".join(relative_parts)
            if _is_protected(relative) or entry.is_dir():
                continue
            mode = (entry.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError(f"Symbolic links are not accepted in source archives: {relative}")
            total_size += entry.file_size
            if entry.file_size > MAX_EXPANDED_BYTES or total_size > MAX_EXPANDED_BYTES:
                raise ValueError("Expanded source archive exceeds the 256 MiB safety limit")
            if relative in files:
                raise ValueError(f"Duplicate file path in source archive: {relative}")
            files[relative] = (archive.read(entry), mode)
    return files


def update_zip_download(root: Path) -> tuple[bool, bytes | None, bytes | None]:
    """Pull latest main into a ZIP-downloaded folder. Returns changed and req contents."""
    root = root.resolve()
    manifest = _load_manifest(root)

    print("This folder has no .git directory; checking the GitHub ZIP release instead.")
    response = requests.get(API_COMMIT, timeout=(10, 30))
    response.raise_for_status()
    latest_sha = response.json()["sha"]
    if manifest and manifest.get("commit") == latest_sha:
        print("Already up to date.")
        return False, None, None

    if manifest is None:
        print(
            "A ZIP download has no revision metadata, so the updater cannot detect local code edits. "
            "It will replace project source files, while preserving .env, .venv, instance/, "
            "admins.txt, and uploaded avatars."
        )
        if input("Continue with the first ZIP update? [y/N] ").strip().lower() not in {"y", "yes"}:
            print("Update cancelled.")
            return False, None, None

    with tempfile.TemporaryDirectory(prefix="botyararp-update-") as temp_dir:
        temp = Path(temp_dir)
        archive_path = temp / "source.zip"
        _download_archive(latest_sha, archive_path)
        files = _read_archive(archive_path)

        previous_files = manifest["files"] if manifest else {}
        conflicts = []
        for relative, expected_hash in previous_files.items():
            if _is_protected(relative):
                continue
            local = _safe_target(root, relative)
            if not local.is_file() or _sha(local.read_bytes()) != expected_hash:
                conflicts.append(relative)
        if manifest is not None:
            for relative in files:
                local = _safe_target(root, relative)
                if local.exists() and relative not in previous_files and not _is_protected(relative):
                    conflicts.append(relative)
        if conflicts:
            sample = ", ".join(conflicts[:8])
            raise ValueError(
                "Local source edits or untracked files would be overwritten. Back them up or "
                f"remove them before updating. Conflicts: {sample}"
            )

        old_requirements_path = root / "requirements.txt"
        old_requirements = old_requirements_path.read_bytes() if old_requirements_path.exists() else None
        rollback = temp / "rollback"
        rollback.mkdir()
        touched: list[str] = []
        try:
            for relative, (data, mode) in files.items():
                destination = _safe_target(root, relative)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.exists():
                    backup = rollback / relative
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(destination, backup)
                touched.append(relative)
                staged = destination.with_name(destination.name + ".botyara-update-tmp")
                staged.write_bytes(data)
                if mode:
                    try:
                        staged.chmod(mode & 0o777)
                    except OSError:
                        pass
                staged.replace(destination)

            new_manifest = {
                "commit": latest_sha,
                "files": {relative: _sha(data) for relative, (data, _mode) in files.items()},
            }
            metadata_temp = _manifest_path(root).with_suffix(".tmp")
            metadata_temp.write_text(json.dumps(new_manifest, indent=2), encoding="utf-8")
            metadata_temp.replace(_manifest_path(root))
        except Exception:
            for relative in reversed(touched):
                destination = _safe_target(root, relative)
                backup = rollback / relative
                if backup.exists():
                    shutil.copy2(backup, destination)
                elif destination.exists():
                    destination.unlink()
            raise

    new_requirements = (root / "requirements.txt").read_bytes() if (root / "requirements.txt").exists() else None
    print(f"Updated ZIP checkout to {latest_sha[:12]}.")
    return True, old_requirements, new_requirements
