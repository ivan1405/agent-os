"""Approved-root safety and discovery. Read-only; links never lead outside the root."""

import hashlib
import os
import stat
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from agentos_ingestion.application.ports import Discovered, Discovery

_FORBIDDEN = (Path("/"), Path("/home"), Path("/root"), Path("/Users"), Path("/etc"), Path("/proc"))


class UnsafeRootError(ValueError):
    pass


class RootUnavailableError(OSError):
    pass


class FileChangedError(OSError):
    pass


def check_root(path: Path, home: str | None = None) -> Path:
    """Resolve an approved root and refuse the home directory, its parents and system trees."""
    home_value = os.environ.get("HOME") if home is None else home
    try:
        real = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise RootUnavailableError("root is not mounted") from exc
    if not real.is_dir():
        raise RootUnavailableError("root is not a directory")
    if real in _FORBIDDEN or any(real == parent for parent in _FORBIDDEN):
        raise UnsafeRootError("root is a system directory")
    if home_value and home_value != "/":
        home_path = Path(home_value).resolve()
        if real == home_path or real in home_path.parents:
            raise UnsafeRootError("root is the home directory or contains it")
    if real.parent == Path("/") and real.name in ("home", "root", "Users"):
        raise UnsafeRootError("root is a system directory")
    return real


def discover(
    root: Path,
    matches: Callable[[PurePosixPath], bool],
    *,
    max_files: int,
    max_depth: int,
) -> Discovery:
    """Walk `root` (already resolved) without following directory links.

    File links are accepted only when their target resolves inside the root. Hidden entries
    are ignored. Results are sorted by relative path so imports are deterministic.
    """
    files: list[Discovered] = []
    outside = 0
    too_many = False
    stack: list[tuple[Path, PurePosixPath, int]] = [(root, PurePosixPath(), 0)]
    while stack and not too_many:
        directory, relative_dir, depth = stack.pop()
        try:
            entries = sorted(os.scandir(directory), key=lambda item: item.name)
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            relative = relative_dir / entry.name
            try:
                if entry.is_symlink():
                    target = Path(entry.path).resolve(strict=True)
                    if not target.is_relative_to(root):
                        outside += 1
                        continue
                    info = target.stat()
                    if not stat.S_ISREG(info.st_mode) or not matches(relative):
                        continue
                    real = target
                elif entry.is_dir(follow_symlinks=False):
                    if depth + 1 <= max_depth:
                        stack.append((Path(entry.path), relative, depth + 1))
                    continue
                elif entry.is_file(follow_symlinks=False) and matches(relative):
                    info = entry.stat(follow_symlinks=False)
                    real = Path(entry.path)
                else:
                    continue
            except (OSError, RuntimeError):
                continue
            if len(files) >= max_files:
                too_many = True
                break
            files.append(
                Discovered(relative, real, info.st_size, info.st_mtime_ns, info.st_ino, info.st_dev)
            )
    files.sort(key=lambda item: str(item.relative))
    return Discovery(files, outside, too_many)


def open_verified(file: Discovered) -> BinaryIO:
    """Open read-only without following a link swapped in after discovery."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(file.real_path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or (info.st_ino, info.st_dev) != (
            file.inode,
            file.device,
        ):
            raise FileChangedError("file changed during discovery")
    except BaseException:
        os.close(descriptor)
        raise
    return os.fdopen(descriptor, "rb")


def head(handle: BinaryIO, length: int) -> bytes:
    handle.seek(0)
    return handle.read(length)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
