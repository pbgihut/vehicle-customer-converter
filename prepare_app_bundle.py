"""Prepare app_bundle/ before PyInstaller: reference database + column_map.txt."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUNDLE_DIR = ROOT / "app_bundle"
CONFIG_PATH = BUNDLE_DIR / "build_config.json"
DEFAULT_COLUMN_MAP = BUNDLE_DIR / "column_map.txt"
COLUMN_MAP_EXAMPLE = ROOT / "column_map.txt.example"


def load_config() -> dict:
    if not CONFIG_PATH.is_file():
        raise FileNotFoundError(f"Missing {CONFIG_PATH}")
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def resolve_path(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


def ensure_column_map() -> Path:
    BUNDLE_DIR.mkdir(parents=True, exist_ok=True)
    if not DEFAULT_COLUMN_MAP.is_file():
        if COLUMN_MAP_EXAMPLE.is_file():
            shutil.copy2(COLUMN_MAP_EXAMPLE, DEFAULT_COLUMN_MAP)
        else:
            DEFAULT_COLUMN_MAP.write_text(
                "# Bundled column mappings (field=Column Name)\n",
                encoding="utf-8",
            )
    return DEFAULT_COLUMN_MAP


def build_reference_database(config: dict, force: bool) -> Path:
    output = resolve_path(config.get("database_output", "app_bundle/hard_reference_database.xlsx"))
    output.parent.mkdir(parents=True, exist_ok=True)

    skip_if_exists = bool(config.get("skip_database_build_if_exists", True))
    if output.is_file() and skip_if_exists and not force:
        print(f"Using existing reference database: {output}")
        return output

    sources = config.get("database_sources", {})
    required = ["reference_2025", "reference_2026", "current_customer_output"]
    resolved = {key: resolve_path(sources[key]) for key in required}
    missing = [key for key, path in resolved.items() if not path.is_file()]
    if missing:
        lines = "\n".join(f"  {key}: {resolved[key]}" for key in missing)
        if output.is_file():
            print(
                f"Warning: database sources missing; keeping existing {output}\n"
                f"Missing:\n{lines}\n"
                f"Update {CONFIG_PATH} to rebuild the database."
            )
            return output
        raise FileNotFoundError(
            "Cannot build hard_reference_database.xlsx.\n"
            f"Missing sources:\n{lines}\n"
            f"Either place the workbooks at those paths or put a ready-made database at:\n  {output}\n"
            f"Then edit {CONFIG_PATH}"
        )

    cmd = [
        sys.executable,
        str(ROOT / "build_hard_reference_database.py"),
        "--reference-2025",
        str(resolved["reference_2025"]),
        "--reference-2026",
        str(resolved["reference_2026"]),
        "--current-customer-output",
        str(resolved["current_customer_output"]),
        "--output",
        str(output),
    ]
    raw_full = sources.get("raw_full_2025", "").strip()
    if raw_full:
        raw_path = resolve_path(raw_full)
        if raw_path.is_file():
            cmd.extend(["--raw-full-2025", str(raw_path)])
        else:
            print(f"Warning: raw_full_2025 not found, skipping: {raw_path}")

    print("Building reference database...")
    subprocess.run(cmd, cwd=ROOT, check=True)
    if not output.is_file():
        raise RuntimeError(f"Database build did not create {output}")
    print(f"Built reference database: {output}")
    return output


def validate_bundle() -> None:
    db = BUNDLE_DIR / "hard_reference_database.xlsx"
    column_map = ensure_column_map()
    if not db.is_file():
        raise FileNotFoundError(
            f"Missing {db}. Run prepare with valid build_config.json paths, "
            "or copy hard_reference_database.xlsx into app_bundle/."
        )
    print(f"Bundle ready:\n  {db}\n  {column_map}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare files embedded in Convert Vehicle Data.exe")
    parser.add_argument("--force-db", action="store_true", help="Rebuild hard_reference_database.xlsx even if it exists.")
    args = parser.parse_args()

    config = load_config()
    ensure_column_map()
    build_reference_database(config, force=args.force_db)
    validate_bundle()


if __name__ == "__main__":
    main()
