"""Files and catalog records available to the local Dogear workspace."""

from contextlib import ExitStack, contextmanager, suppress
import fcntl
import hashlib
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from . import archive, course_settings, records
from .brief import _activity_url
from .moodle import needs_login
from .moodle_fetch import _text
from .workspace import _load, _relative_parts, _walk, _workspace, edit_catalog


_ARCHIVE = {("Resources", "Moodle"), ("Work", "Submitted")}
_TEXT = {".md", ".markdown", ".txt"}
_TEXT_LIMIT = 8 * 1024 * 1024
_PASTE = re.compile(rb"\]\((image-[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\.(?:png|jpe?g|gif|webp))\)")


class Conflict(ValueError):
    """A document changed on disk after the editor opened it."""


def _visible(item):
    return item.get("moodle", {}).get("details", {}).get("visible") is not False


def _resolve(data, path):
    if not isinstance(path, str):
        raise ValueError("Choose a course file.")
    parts = _relative_parts(path)
    if len(parts) < 4 or parts[2] not in records.FOLDERS.values() or "/".join(parts) != path:
        raise ValueError("Choose a file inside Notes, Work or Resources.")
    for name in parts[3:]:
        records._path_part(name)
    course = next((c for c in data["courses"] if c["path"] == "/".join(parts[:2])), None)
    if not course:
        raise ValueError("Unknown course directory.")
    return course, parts


def _archive_files(fd, courses, items):
    """Only expose current activity files, excluding bookmarks and historical copies."""
    paths = {}
    with suppress(FileNotFoundError), _walk(fd, (archive.STATE,)) as cache:
        for item in items:
            if "moodle" not in item or not _visible(item):
                continue
            try:
                state = archive._read(cache, archive._manifest(item))
            except (ValueError, OSError):
                continue
            entries = state.get("files")
            if not isinstance(entries, list) or state.get("item_id", item["id"]) != item["id"]:
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                path = entry.get("path")
                if entry.get("role") == "link" or not isinstance(path, str):
                    continue
                parts = path.split("/")
                if ("/".join(parts[:2]) == courses[item["course"]]["path"]
                        and tuple(parts[2:4]) in _ARCHIVE):
                    paths[path] = item["id"]
    return paths


def _editable(parts, info):
    return bool(parts[2] != "Resources" and parts[2:4] not in _ARCHIVE
                and Path(parts[-1]).suffix.casefold() in _TEXT
                and info.st_mode & stat.S_IWUSR and info.st_uid == os.getuid()
                and info.st_size <= _TEXT_LIMIT)


def _scan(fd, parts, owners, hidden, files, folders):
    path = "/".join(parts)
    if path in hidden:
        return
    info = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
    archived = parts[2:4] in _ARCHIVE
    if stat.S_ISDIR(info.st_mode):
        before = len(files)
        with _walk(fd, parts[-1:]) as child:
            for name in sorted(os.listdir(child), key=str.casefold):
                if name.startswith(".") or not name.isprintable() or "\\" in name or name != name.strip():
                    continue
                with suppress(FileNotFoundError, PermissionError, NotADirectoryError):
                    _scan(child, (*parts, name), owners, hidden, files, folders)
        if not archived or len(files) > before:
            folders.append(path)
    elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and (not archived or path in owners):
        row = {"path": path, "writable": _editable(parts, info), "size": info.st_size,
               "modified": info.st_mtime, "movable": not archived}
        if path in owners:
            row["item"] = owners[path]
        files.append(row)


def index(root):
    """Return the visible tree and the catalog data needed to navigate it."""
    files, folders, items = [], [], {}
    with _workspace(root) as fd:
        fcntl.flock(fd, fcntl.LOCK_SH)
        data = _load(fd)
        account = data.get("moodle", {})
        courses = {c["id"]: course_settings.describe(c) for c in data["courses"]}
        owners = _archive_files(fd, courses, data["items"])
        hidden = set()
        for item in data["items"]:
            if not _visible(item):
                hidden.add(item["path"])
                continue
            path = item["path"]
            if path and Path(path).parts[2:4] not in _ARCHIVE:
                owners[path] = item["id"]
            source = item.get("moodle", {})
            details = source.get("details", {})
            row = {key: item[key] for key in ("id", "title", "kind", "course", "due", "status")}
            if item.get("asides"):
                from .asides import describe
                row["asides"] = item["asides"]
                row.update(describe(item))
            prose = [details.get(key) for key in ("instructions", "description", "intro", "content", "feedback")]
            row.update(path=None, files=[], submitted=details.get("submitted") is True,
                       details="\n\n".join(dict.fromkeys(_text(s) for s in prose if isinstance(s, str) and s)),
                       url=_activity_url(account.get("site"), source))
            items[item["id"]] = row
        for course in courses.values():
            parts = Path(course["path"]).parts
            with suppress(FileNotFoundError, PermissionError, NotADirectoryError), _walk(fd, parts) as parent:
                for zone in records.FOLDERS.values():
                    with suppress(FileNotFoundError, PermissionError, NotADirectoryError):
                        _scan(parent, (*parts, zone), owners, hidden, files, folders)
    originals = {i["id"]: i for i in data["items"]}
    for file in files:
        if "item" in file:
            owner = items[file["item"]]
            original = originals[owner["id"]]
            owner["files"].append(file["path"])
            if original["path"] == file["path"]:
                owner["path"] = file["path"]
                file["movable"] = file["movable"] and "moodle_file" not in original
    links = [link for link in data["links"] if link["source"] in items and link["target"] in items]
    return {"courses": list(courses.values()), "items": list(items.values()), "links": links, "files": files,
            "folders": sorted(folders), "needs_login": needs_login(root), "last_sync": account.get("last_sync")}


def _check_access(fd, data, path):
    course, parts = _resolve(data, path)
    items = [i for i in data["items"] if i["course"] == course["id"]]
    if parts[2:4] in _ARCHIVE and path not in _archive_files(fd, {course["id"]: course}, items):
        raise ValueError("Choose a current Moodle file.")
    if any(i["path"] == path and not _visible(i) for i in items):
        raise ValueError("This file is hidden.")
    return parts


@contextmanager
def _regular(parent, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Choose a regular course file.")
        yield stream


@contextmanager
def open_file(root, path):
    """Resolve every component against an open directory, including for media streams."""
    with _workspace(root) as fd:
        parts = _check_access(fd, _load(fd), path)
        with _walk(fd, parts[:-1]) as parent, _regular(parent, parts[-1]) as stream:
            yield stream


def _version(info, body):
    # Two distinct files (in particular, new blank drafts) may have the same
    # contents. An editor open on the old file must not overwrite a replacement.
    state = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    digest = hashlib.sha256(str(state).encode())
    digest.update(body)
    return digest.hexdigest()


def _read(stream, expected=None):
    info = os.fstat(stream.fileno())
    body = stream.read(_TEXT_LIMIT + 1)
    version = _version(info, body)
    if ((expected is not None and version != expected)
            or info.st_ctime_ns != os.fstat(stream.fileno()).st_ctime_ns):
        raise Conflict("The file changed on disk. Download your draft before reloading.")
    if len(body) > _TEXT_LIMIT or b"\x00" in body:
        raise ValueError("Choose a UTF-8 text file up to 8 MiB.")
    return {"text": body.decode("utf-8"), "version": version}


def read_text(root, path):
    with open_file(root, path) as stream:
        return _read(stream)


def _write(fd, name, body, mode, length=None):
    dest = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, mode, dir_fd=fd)
    info = os.fstat(dest)
    try:
        with os.fdopen(dest, "wb") as stream:
            if length is None:
                stream.write(body)
            else:
                while length:
                    chunk = body.read(min(length, 256 * 1024))
                    if not chunk or len(chunk) > length:
                        raise ValueError("Incomplete upload")
                    stream.write(chunk)
                    length -= len(chunk)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        with suppress(FileNotFoundError):
            if os.path.samestat(info, os.stat(name, dir_fd=fd, follow_symlinks=False)):
                os.unlink(name, dir_fd=fd)
        raise


def save_text(root, path, text, version):
    if not isinstance(version, str) or not version:
        raise Conflict("Open the current file before saving changes.")
    if not isinstance(text, str) or "\x00" in text or len(body := text.encode("utf-8")) > _TEXT_LIMIT:
        raise ValueError("Keep the document under 8 MiB of UTF-8 text.")
    with _workspace(root) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        parts = _check_access(fd, _load(fd), path)
        name = parts[-1]
        try:
            with _walk(fd, parts[:-1]) as parent, _regular(parent, name) as current:
                info = os.fstat(current.fileno())
                if not _editable(parts, info):
                    raise ValueError("This file is read-only.")
                _read(current, expected=version)
                tmp = f".save-{uuid4().hex}"
                _write(parent, tmp, body, 0o600)
                try:
                    with _regular(parent, tmp) as staged:
                        now = os.stat(name, dir_fd=parent, follow_symlinks=False)
                        if not os.path.samestat(info, now) or info.st_ctime_ns != now.st_ctime_ns:
                            raise Conflict("The file changed while saving. Download your draft before reloading.")
                        os.replace(tmp, name, src_dir_fd=parent, dst_dir_fd=parent)
                        os.fsync(parent)
                        return {"version": _version(os.fstat(staged.fileno()), body)}
                finally:
                    with suppress(FileNotFoundError):
                        os.unlink(tmp, dir_fd=parent)
        except (FileNotFoundError, NotADirectoryError):
            raise Conflict("The file moved or was removed. Download your draft before reloading.") from None


@contextmanager
def _created(parent, name, kind, body, length=None):
    if kind == "folder":
        os.mkdir(name, 0o700, dir_fd=parent)
    else:
        _write(parent, name, body, 0o400 if kind == "resource" else 0o600, length)
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    try:
        os.fsync(parent)
        yield
    except BaseException:
        with suppress(FileNotFoundError):
            if os.path.samestat(info, os.stat(name, dir_fd=parent, follow_symlinks=False)):
                (os.rmdir if kind == "folder" else os.unlink)(name, dir_fd=parent)
        raise


def register(root, path):
    """Include an existing personal file in the graph without copying it."""
    with edit_catalog(root) as (data, _), _workspace(root) as fd:
        course, parts = _resolve(data, path)
        if parts[2:4] in _ARCHIVE:
            raise ValueError("Moodle manages this folder.")
        with _walk(fd, parts[:-1]) as parent, _regular(parent, parts[-1]):
            kind = next(key for key, folder in records.FOLDERS.items() if folder == parts[2])
            item = records.add_item(data, course["id"], kind, Path(path).stem, path)
            return {"item": item["id"], "path": path}


def create(root, folder, name, kind, body=b"", *, length=None, draft_for=None, due=None):
    """Publish a new file and its catalog record under the same workspace lock."""
    records._path_part(name)
    if not isinstance(folder, str) or kind not in (*records.FOLDERS, "folder", "image"):
        raise ValueError("Choose a folder and a supported file type.")
    if draft_for is not None and (kind != "assignment" or Path(name).suffix.casefold() not in _TEXT or due):
        raise ValueError("Create a Markdown draft in Work. Its deadline stays on the original assignment.")
    if isinstance(body, str):
        body = body.encode("utf-8")
    if isinstance(body, bytes):
        if length is not None and length != len(body):
            raise ValueError("Incomplete upload")
        length = None
    elif type(length) is not int or length < 0 or not callable(getattr(body, "read", None)):
        raise ValueError("Supply file contents as text, bytes or a stream with its length.")
    path = f"{folder}/{name}"
    result = {"path": path}
    with _workspace(root) as fd, ExitStack() as pending:
        course, parts = _resolve(_load(fd), path)
        if parts[2:4] in _ARCHIVE:
            raise ValueError("The Moodle archive is read-only.")
        if kind in records.FOLDERS and records.FOLDERS[kind] != parts[2]:
            raise ValueError(f"Choose a folder inside {records.FOLDERS[kind]}.")
        if kind == "image":
            if parts[2] == "Resources" or Path(name).suffix.casefold() not in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
                raise ValueError("Choose a supported image in Notes or Work.")
        parent = pending.enter_context(_walk(fd, parts[:-1]))
        # Do not lock other catalog users or expose partial files while
        # receiving a potentially large upload.
        if kind != "folder":
            temp = f".upload-{uuid4().hex}"
            pending.enter_context(_created(parent, temp, kind, body, length))
        with edit_catalog(root) as (data, rollback):
            with _walk(fd, parts[:-1]) as current:
                if not os.path.samestat(os.fstat(current), os.fstat(parent)):
                    raise Conflict("The import folder changed. Choose the destination again.")
            if kind in records.FOLDERS:
                result["item"] = records.add_item(data, course["id"], kind, Path(name).stem, path, due)["id"]
                if draft_for is not None:
                    source = records.get_item(data, draft_for)
                    if (source["course"] != course["id"] or source["kind"] != "assignment"
                            or not _visible(source) or source["id"] == result["item"]):
                        raise ValueError("Choose an assignment in this course.")
                    records.add_link(data, result["item"], source["id"])
            if kind == "folder":
                rollback.enter_context(_created(parent, name, kind, body))
            else:
                rollback.enter_context(_moved(parent, temp, parent, name))
    return result


def _rename(src, name, dst, target, directory):
    # os.rename can overwrite a file between an existence check and a move.
    # A hard link publishes a regular file only at an unoccupied name.
    if directory:
        # Reserve an empty directory so an existing empty folder survives too.
        with _created(dst, target, "folder", b""):
            os.rename(name, target, src_dir_fd=src, dst_dir_fd=dst)
    else:
        os.link(name, target, src_dir_fd=src, dst_dir_fd=dst, follow_symlinks=False)
        try:
            os.unlink(name, dir_fd=src)
        except BaseException:
            os.unlink(target, dir_fd=dst)
            raise


@contextmanager
def _moved(src, name, dst, target):
    info = os.stat(name, dir_fd=src, follow_symlinks=False)
    directory = stat.S_ISDIR(info.st_mode)
    if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise ValueError("Only regular files and folders can be moved.")
    _rename(src, name, dst, target, directory)
    try:
        os.fsync(src)
        os.fsync(dst)
        yield
    except BaseException:
        if os.path.samestat(info, os.stat(target, dir_fd=dst, follow_symlinks=False)):
            _rename(dst, target, src, name, directory)
        raise


def _carry_images(src, name, dst, rollback):
    """Copy pasted images alongside a moved draft. Other notes may share them."""
    if os.path.samestat(os.fstat(src), os.fstat(dst)) or Path(name).suffix.casefold() not in _TEXT:
        return
    if not stat.S_ISREG(os.stat(name, dir_fd=src, follow_symlinks=False).st_mode):
        return
    with _regular(src, name) as draft:
        if os.fstat(draft.fileno()).st_size > _TEXT_LIMIT:
            return
        names = set(_PASTE.findall(draft.read(_TEXT_LIMIT)))
    for filename in names:
        image = filename.decode("ascii")
        try:
            os.stat(image, dir_fd=src, follow_symlinks=False)
        except FileNotFoundError:
            continue
        with _regular(src, image) as original:
            length = os.fstat(original.fileno()).st_size
            try:
                rollback.enter_context(_created(dst, image, "image", original, length))
            except FileExistsError:
                # Two drafts that share a paste can move to the same folder.
                with _regular(dst, image) as existing:
                    if hashlib.file_digest(original, "sha256").digest() != hashlib.file_digest(existing, "sha256").digest():
                        raise FileExistsError("A different image already uses this name.") from None


def move(root, path, destination):
    """Rename or relocate a local file or subfolder, retaining stable catalog IDs."""
    with edit_catalog(root) as (data, rollback):
        course, source = _resolve(data, path)
        new_course, target = _resolve(data, destination)
        if source[2:4] in _ARCHIVE or target[2:4] in _ARCHIVE:
            raise ValueError("The Moodle archive is read-only.")
        if source[2] != target[2]:
            raise ValueError(f"Move this item within {source[2]}.")
        if destination.startswith(path + "/"):
            raise ValueError("A folder cannot be moved inside itself.")
        for item in data["items"]:
            old = item["path"]
            if not old or (old != path and not old.startswith(path + "/")):
                continue
            if ("moodle_file" in item or not _visible(item)
                    or ("moodle" in item and new_course["id"] != course["id"])):
                raise ValueError("This move would change a Moodle activity.")
            if old == path and "moodle" not in item:
                if item["title"] == Path(path).stem:
                    item["title"] = Path(destination).stem
                elif item["title"] == source[-1]:
                    item["title"] = target[-1]
            item.update(path=destination + old[len(path):], course=new_course["id"])
        fd = rollback.enter_context(_workspace(root))
        src = rollback.enter_context(_walk(fd, source[:-1]))
        dst = rollback.enter_context(_walk(fd, target[:-1]))
        _carry_images(src, source[-1], dst, rollback)
        rollback.enter_context(_moved(src, source[-1], dst, target[-1]))
    return {"path": destination}
