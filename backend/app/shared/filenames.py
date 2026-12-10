"""Windows-safe file and folder names (also fine on POSIX)."""
from __future__ import annotations

import re
import shutil
import time
import unicodedata
from pathlib import Path

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
             *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10)),
             "COM¹", "COM²", "COM³", "LPT¹", "LPT²", "LPT³"}

# Keep full paths comfortably below the classic 260 char MAX_PATH.
MAX_PATH = 240
MAX_COMPONENT = 120


def sanitize_component(name: str | None, fallback: str = "untitled", max_len: int = MAX_COMPONENT) -> str:
    """Make a single path component safe: invalid chars, reserved names, trailing dots/spaces, length."""
    text = unicodedata.normalize("NFC", str(name or ""))
    text = _INVALID.sub("_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    text = re.sub(r"_{2,}", "_", text)
    if not text:
        text = fallback
    stem, dot, ext = text.rpartition(".")
    base = stem if dot and stem else text
    if base.split(".")[0].upper().rstrip() in _RESERVED:
        text = "_" + text
    if len(text) > max_len:
        if dot and stem and 0 < len(ext) <= 8:
            text = text[: max_len - len(ext) - 1].rstrip(" .") + "." + ext
        else:
            text = text[:max_len].rstrip(" .")
    return text or fallback


def fit_path(directory: Path, filename: str) -> Path:
    """Shorten ``filename`` so ``directory/filename`` stays under MAX_PATH."""
    budget = MAX_PATH - len(str(directory)) - 1
    if budget < 16:
        budget = 16
    name = sanitize_component(filename, max_len=max(16, min(MAX_COMPONENT, budget)))
    return directory / name


def unique_path(path: Path) -> Path:
    """Return ``path`` or ``name (2).ext`` etc. if it already exists."""
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for n in range(2, 10_000):
        candidate = path.with_name(f"{stem} ({n}){suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(str(path))


def remove_path(path: Path, attempts: int = 30) -> None:
    """Delete a file or folder; retries briefly because a just-killed process may still hold it (Windows)."""
    for _ in range(attempts):
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            pass
        if not path.exists():
            return
        time.sleep(0.2)


def is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (ValueError, OSError):
        return False
