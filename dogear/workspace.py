"""The portable catalog and course directories in a private school workspace."""

from contextlib import ExitStack, contextmanager, suppress
import fcntl
import json
import os
from pathlib import Path
import stat
import tomllib
from uuid import uuid4

from .records import validate_catalog


CATALOG = ".dogear.json"
_PROGRAM = Path(__file__).resolve().parent.parent
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _git_root(path):
    marker = path / ".git"
    return marker.is_file() or (marker / "HEAD").is_file()


def _dogear_checkout(path):
    # An installed copy can be asked to initialize a different source checkout.
    if not (path / "dogear" / "workspace.py").is_file():
        return False
    try:
        with (path / "pyproject.toml").open("rb") as stream:
            project = tomllib.load(stream).get("project")
    except (FileNotFoundError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    return isinstance(project, dict) and project.get("name") == "dogear-school"


def _root_path(root):
    root = Path(root).expanduser()
    if root.is_symlink():
        raise ValueError("Choose a workspace directory that is not a symbolic link.")
    root = root.resolve()
    if root.is_relative_to(_PROGRAM) or _PROGRAM.is_relative_to(root):
        raise ValueError("Choose a school workspace separate from the Dogear software.")
    if any(_dogear_checkout(path) for path in (root, *root.parents)):
        raise ValueError("Choose a school workspace outside the Dogear source checkout.")
    if ".git" in root.parts:
        raise ValueError("Choose a workspace outside Git's internal directories.")
    if not _git_root(root) and any(_git_root(parent) for parent in root.parents):
        raise ValueError("Choose a workspace outside the enclosing Git repository.")
    return root


@contextmanager
def _workspace(root, *, create=False):
    root = _root_path(root)
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(root, _DIRECTORY)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError(
                "Use a directory owned by you with owner-only access "
                "(chmod go-rwx on your school workspace)."
            )
        yield fd
    finally:
        os.close(fd)


def _load(fd):
    # An imported workspace may contain a symlink, FIFO, or other special file.
    # O_NONBLOCK lets us check the file type without waiting for a FIFO writer.
    catalog = os.open(CATALOG, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(catalog, encoding="utf-8") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(f"{CATALOG} must be a regular file.")
        data = json.load(stream)
    validate_catalog(data)
    return data


def _save(fd, data):
    validate_catalog(data)
    temp = f".dogear-{uuid4().hex}.tmp"
    dest = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=fd)
    try:
        with os.fdopen(dest, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, CATALOG, src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        with suppress(FileNotFoundError):
            os.unlink(temp, dir_fd=fd)


def init_workspace(root: Path) -> None:
    """Create a workspace or check an existing one while preserving its data."""
    with _workspace(root, create=True) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            data = _load(fd)
        except FileNotFoundError:
            _save(fd, {"version": 1, "courses": [], "items": [], "links": []})
            os.fsync(fd)
        else:
            for course in data["courses"]:
                ensure_course_dirs(root, course)


def read_catalog(root: Path) -> dict:
    with _workspace(root) as fd:
        return _load(fd)


@contextmanager
def edit_catalog(root: Path):
    """Keep new files and their catalog entries under the same workspace lock."""
    with _workspace(root) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        data = _load(fd)
        with ExitStack() as imports:
            yield data, imports
            _save(fd, data)
        # The catalog now points at the imports. Keep both if the flush fails.
        os.fsync(fd)


def _relative_parts(path):
    path = Path(path)
    if path.is_absolute() or not path.parts or ".." in path.parts or ".git" in path.parts:
        raise ValueError("Use a path inside the school workspace.")
    return path.parts


@contextmanager
def _walk(root_fd, parts, *, create=False):
    """Open each component relative to its parent, without following symlinks."""
    fd = root_fd
    with ExitStack() as handles:
        for name in parts:
            if create:
                with suppress(FileExistsError):
                    os.mkdir(name, 0o700, dir_fd=fd)
            fd = os.open(name, _DIRECTORY, dir_fd=fd)
            handles.callback(os.close, fd)
        yield fd


def ensure_course_dirs(root: Path, course: dict) -> None:
    parts = _relative_parts(course["path"])
    with _workspace(root) as fd, _walk(fd, parts, create=True) as course_fd:
        for folder in ("Resources", "Work", "Notes"):
            with _walk(course_fd, (folder,), create=True):
                pass


def check_file(root: Path, relative_path: str) -> Path:
    parts = _relative_parts(relative_path)
    with _workspace(root) as fd, _walk(fd, parts[:-1]) as parent:
        info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Choose a regular file inside the school workspace.")
    return Path(root).expanduser().resolve().joinpath(*parts)
