"""Register a course file in place or make a private copy of an imported file."""

from contextlib import contextmanager, suppress
import os
from pathlib import Path
import shutil
import stat

from .records import FOLDERS
from .workspace import _relative_parts, _walk, _workspace, check_file


@contextmanager
def _open_source(path):
    # Walk the supplied path before normalizing it. A symlink followed by '..'
    # can identify a different file than its lexically normalized path.
    root_fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with _walk(root_fd, path.parts[1:-1]) as parent:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ValueError("Choose a regular file to import.")
                with open(fd, "rb", closefd=False) as source:
                    yield source
            finally:
                os.close(fd)
    finally:
        os.close(root_fd)


@contextmanager
def import_file(root: Path, course: dict, kind: str, source: Path, *, destination_name=None):
    """Yield a path for catalog registration and roll back a new copy on failure."""
    if kind not in FOLDERS:
        raise ValueError(f"Unknown item kind: {kind!r}")
    folder = Path(course["path"]) / FOLDERS[kind]
    parts = _relative_parts(folder)
    source = Path(source).expanduser().absolute()
    name = source.name if destination_name is None else destination_name
    if Path(name).name != name or not name or name.startswith(".") or not name.isprintable() or "\\" in name:
        raise ValueError("Choose a visible file to import.")
    base = Path(root).expanduser().resolve()
    normalized = Path(os.path.normpath(source))
    with _open_source(source) as incoming:
        if name == source.name and normalized.is_relative_to(base / folder):
            relative = normalized.relative_to(base).as_posix()
            check_file(root, relative)
            yield relative
            return

        with _workspace(root) as workspace_fd, _walk(workspace_fd, parts) as parent:
            mode = 0o400 if kind == "resource" else 0o600
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            fd = os.open(name, flags, mode, dir_fd=parent)
            try:
                with open(fd, "wb", closefd=False) as copy:
                    os.fchmod(fd, mode)
                    shutil.copyfileobj(incoming, copy)
                    copy.flush()
                    os.fsync(fd)
                os.fsync(parent)
                yield (folder / name).as_posix()
            except BaseException:
                # A user can replace the file while catalog registration runs.
                with suppress(FileNotFoundError):
                    current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                    if os.path.samestat(os.fstat(fd), current):
                        os.unlink(name, dir_fd=parent)
                raise
            finally:
                os.close(fd)
