"""Reads and edits code files of the open Unity project, directly on disk (works while the project doesn't compile)."""
import shutil
import time
from pathlib import Path
from typing import Any, Dict

from ..config import DATA_DIR

CODE_FILES = {".cs", ".shader", ".hlsl", ".cginc", ".uss", ".uxml"}
PART_CHARS = 12000  # per read, so a part always fits in one tool result
BACKUP_DIR = DATA_DIR / "backups"


def resolve(project: str, path: str) -> Path:
    """An existing code file inside the project's Assets folder, or ValueError."""
    if not project:
        raise ValueError("Unity didn't report its project folder")
    assets = (Path(project) / "Assets").resolve()
    file = (Path(project) / str(path or "").replace("\\", "/")).resolve()
    if not file.is_relative_to(assets):
        raise ValueError("The path must be inside Assets, e.g. Assets/Scripts/Player.cs")
    if file.suffix.lower() not in CODE_FILES:
        raise ValueError(f"Only code files can be opened ({', '.join(sorted(CODE_FILES))})")
    if not file.is_file():
        raise ValueError(f"{path} doesn't exist")
    return file


def _text(file: Path) -> str:
    try:
        return file.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{file.name} isn't UTF-8 text, so it can't be edited safely")


def read(file: Path, start_line: int = 1) -> Dict[str, Any]:
    lines = _text(file).lstrip("\ufeff").replace("\r\n", "\n").split("\n")
    start = min(max(1, int(start_line or 1)), len(lines))
    part, size = [], 0
    for line in lines[start - 1:]:
        if part and size + len(line) > PART_CHARS:
            break
        part.append(line)
        size += len(line) + 1
    end = start + len(part) - 1
    out = {"success": True, "message": f"Read {file.name}, lines {start}-{end} of {len(lines)}", "contents": "\n".join(part)}
    if end < len(lines):
        out["next_start_line"] = end + 1
    return out


def back_up(file: Path) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copy2(file, BACKUP_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6:06d}-{file.name}"))


def edit(file: Path, old_text: str, new_text: str) -> Path:
    """Replaces the one place where old_text occurs, keeping the file's line endings. Returns the backup's path."""
    if not old_text:
        raise ValueError("old_text is empty")
    text = _text(file)
    old, new = old_text.replace("\r\n", "\n"), new_text.replace("\r\n", "\n")
    if "\r\n" in text:
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
    found = text.count(old)
    if found != 1:
        raise ValueError(f"old_text occurs {found} times in {file.name}; it must match exactly once. "
                         + ("Include more of the surrounding lines." if found else "Copy it exactly from eye_read_script."))
    backup = back_up(file)
    file.write_bytes(text.replace(old, new).encode("utf-8"))
    return backup
