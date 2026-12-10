"""Download advertised course files into the private workspace."""

from contextlib import contextmanager, suppress
import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile
from urllib.parse import unquote, urlsplit

from . import records
from .imports import import_file
from .moodle_client import MoodleConnectionError, MoodleLoginRequired
from .workspace import check_file, edit_catalog, read_catalog


def _pluginfile(site, url):
    if not isinstance(url, str) or not url.isprintable():
        return False
    base, file = urlsplit(site), urlsplit(url)
    path = unquote(file.path)
    prefix = base.path.rstrip("/") + "/"
    return (
        base.scheme == file.scheme == "https" and base.netloc == file.netloc
        and file.username is None and not file.query and not file.fragment
        and path.isprintable() and "\\" not in path and ".." not in path.split("/")
        and path.startswith(prefix)
        and re.fullmatch(r"(?:webservice/)?pluginfile\.php/[0-9]+/.+", path[len(prefix):]) is not None
    )


def _account(data, site, user_id):
    source = data.get("moodle", {})
    if source.get("site") != site or type(user_id) is not int or user_id <= 0 or source.get("user_id") != user_id:
        raise MoodleLoginRequired("Select the Moodle account linked to this workspace before downloading files.")


def _identity(client, site, user_id):
    user = client.call("moodle_whoami", {"site": site})
    if not isinstance(user, dict) or type(user.get("userid")) is not int or user["userid"] != user_id:
        raise MoodleLoginRequired("The active Moodle login differs from the workspace account.")


@contextmanager
def _checked_download(result):
    if not isinstance(result, dict) or not isinstance(result.get("path"), str):
        raise ValueError("Missing connector download.")
    path = Path(result["path"])
    tmp = Path(tempfile.gettempdir()).resolve()
    if not path.is_relative_to(tmp):
        raise ValueError("Invalid connector download path.")
    relative = path.relative_to(tmp)
    if not re.fullmatch(r"(?:moodle-mcp/file-|moodle-mcp-file-)[a-zA-Z0-9]{6}/[^/]+", relative.as_posix()):
        raise ValueError("Unexpected connector download directory.")
    for parent in relative.parents:
        if parent == Path("."):
            continue
        info = (tmp / parent).lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("Unsafe connector download directory.")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
        raise ValueError("Invalid connector download file.")
    try:
        if type(result.get("bytes")) is not int or info.st_size != result["bytes"] or info.st_size > 50 * 1024 * 1024:
            raise ValueError("Incomplete connector download.")
        yield path
    finally:
        with suppress(FileNotFoundError):
            if os.path.samestat(path.lstat(), info):
                path.unlink()
                with suppress(OSError):
                    path.parent.rmdir()


def _cached(data, root, item, reference):
    for other in data["items"]:
        if other["course"] != item["course"] or other.get("moodle_file") != reference:
            continue
        if other["kind"] != "resource" or not other["path"]:
            continue
        try:
            path = check_file(root, other["path"])
            size = reference["size"]
            return other, size is None or path.stat().st_size == size
        except FileNotFoundError:
            return other, False
    return None, False


def _linked(data, source, attachment):
    return {"source": source["id"], "target": attachment["id"], "locator": None} in data["links"]


def _link(data, source, attachment):
    if not _linked(data, source, attachment):
        records.add_link(data, source["id"], attachment["id"])


def _store(data, imports, root, source, reference, temp):
    existing, readable = _cached(data, root, source, reference)
    if readable:
        _link(data, source, existing)
        return False
    course = next(row for row in data["courses"] if row["id"] == source["course"])
    name = temp.name
    if os.path.lexists(root / course["path"] / "Resources" / name):
        signature = hashlib.sha256(f"{reference['url']}\n{reference['size']}".encode()).hexdigest()[:12]
        stem = temp.stem.encode()[:160].decode(errors="ignore")
        name = f"{stem} [{signature}]{temp.suffix[:15]}"
    path = imports.enter_context(import_file(root, course, "resource", temp, destination_name=name))
    if existing:
        records.set_file(data, existing["id"], path)
    else:
        existing = records.add_item(data, course["id"], "resource", temp.name, path)
        existing["moodle_file"] = reference
    _link(data, source, existing)
    return True


def download_files(client, root, site, user_id, *, advertised=None):
    """Return (saved, skipped) for attachments advertised by this fetch, when supplied."""
    data = read_catalog(root)
    latest = data
    _account(data, site, user_id)
    _identity(client, site, user_id)
    enrolled = {c["id"]: c["moodle"]["id"] for c in data["courses"] if c.get("moodle", {}).get("enrolled")}
    saved = skipped = 0
    for item in data["items"]:
        remote = item.get("moodle", {})
        if item["course"] not in enrolled or remote.get("last_seen") != data["moodle"]["last_sync"]:
            continue
        files = remote.get("details", {}).get("files", [])
        if not isinstance(files, list):
            skipped += 1
            continue
        for file in files:
            try:
                url = file.get("url") if isinstance(file, dict) else None
                if advertised is not None:
                    if not isinstance(url, str) or (enrolled[item["course"]], remote["key"], url) not in advertised:
                        continue
                if not _pluginfile(site, url):
                    raise ValueError("Missing or unsupported course file URL.")
                reference = {"url": url, "size": file.get("size")}
                attachment, readable = _cached(latest, root, item, reference)
                if readable:
                    if not _linked(latest, item, attachment):
                        with edit_catalog(root) as (current, _):
                            _account(current, site, user_id)
                            _link(current, item, attachment)
                        latest = current
                    skipped += 1
                    continue
                result = client.call("moodle_download_file", {"site": site, "url": url})
                with _checked_download(result) as temp:
                    if isinstance(reference["size"], int) and reference["size"] != temp.stat().st_size:
                        raise ValueError("Advertised file size has changed.")
                    _identity(client, site, user_id)
                    with edit_catalog(root) as (current, imports):
                        _account(current, site, user_id)
                        stored = _store(current, imports, root, item, reference, temp)
                    latest = current
                saved += int(stored)
                skipped += int(not stored)
            except (MoodleConnectionError, MoodleLoginRequired):
                raise
            except (OSError, ValueError):
                skipped += 1
    return saved, skipped
