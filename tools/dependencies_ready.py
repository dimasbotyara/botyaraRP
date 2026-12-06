"""Return success when every exact requirement is already installed via pip."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path


def normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def missing_requirements(requirements_text: str, installed: dict[str, str]) -> list[str]:
    """Return pinned requirements whose normalized names/versions aren't installed."""
    installed = {normalize_name(name): version for name, version in installed.items()}
    missing = []
    for raw_line in requirements_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "==" not in line:
            missing.append(line)
            continue
        name, version = (part.strip() for part in line.split("==", 1))
        if installed.get(normalize_name(name)) != version:
            missing.append(line)
    return missing


def main() -> int:
    project_root = Path(__file__).resolve().parents[1]
    requirements_file = project_root / "requirements.txt"
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "list", "--format=json"],
            cwd=project_root,
            check=True,
            capture_output=True,
            text=True,
        )
        distributions = json.loads(result.stdout)
        installed = {item["name"]: item["version"] for item in distributions}
        missing = missing_requirements(requirements_file.read_text(encoding="utf-8"), installed)
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError, KeyError) as exc:
        print(f"Cannot verify Python dependencies: {exc}", file=sys.stderr)
        return 1

    if missing:
        print("Missing or mismatched requirements: " + ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
