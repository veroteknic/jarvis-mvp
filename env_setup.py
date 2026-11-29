"""Safe local environment setup.

Creates .env from .env.example only when .env is missing. An existing .env is
never overwritten unless force=True is passed explicitly.
"""
from __future__ import annotations

import shutil
from pathlib import Path


def ensure_env_file(base_dir: Path | None = None, template_name: str = ".env.example", force: bool = False) -> tuple[bool, Path]:
    base = Path(base_dir) if base_dir else Path(__file__).resolve().parent
    target = base / ".env"
    template = base / template_name

    if target.exists() and not force:
        return False, target
    if not template.exists():
        return False, target

    shutil.copyfile(template, target)
    return True, target


if __name__ == "__main__":
    created, path = ensure_env_file()
    if created:
        print(f"created {path} from .env.example")
    elif path.exists():
        print(f"kept existing {path} (not overwritten)")
    else:
        print(".env.example not found; no changes made")
