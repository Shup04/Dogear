"""Keep offline copies of student-visible Moodle materials by course and activity."""

from collections import Counter
from contextlib import ExitStack, contextmanager, suppress
from datetime import datetime, timezone
import errno
import fcntl
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory
from time import time
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from . import archive_parse
from .archive_web import ArchiveRetryLater, ArchiveStorageError, ArchiveWeb
from .moodle_client import MoodleConnectionError, MoodleLoginRequired
from .workspace import _relative_parts, _walk, _workspace, read_catalog


STATE = ".dogear-archive"
KINDS = {"resource", "folder", "page", "assign", "url"}
DAY = 86400
RESERVE = 1024 ** 3


def _manifest(item):
    return hashlib.sha256(item["id"].encode()).hexdigest() + ".json"


def _read(fd, name):
    try:
        file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return {}
    with os.fdopen(file, encoding="utf-8") as stream:
        if not stat.S_ISREG(os.fstat(file).st_mode):
            raise ValueError("Invalid Moodle archive checkpoint.")
        result = json.load(stream)
    if not isinstance(result, dict):
        raise ValueError("Invalid Moodle archive checkpoint.")
    return result


def _write(fd, name, data):
    tmp = f".{uuid4().hex}.tmp"
    file = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
    try:
        with os.fdopen(file, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        with suppress(FileNotFoundError):
            os.unlink(tmp, dir_fd=fd)


def _discard_interrupted_staging(cache):
    """Reclaim abandoned transfer files while holding the archive lock."""
    for name in os.listdir(cache):
        if not re.fullmatch(r"staging-[a-z0-9_]{8}", name):
            continue
        with _walk(cache, (name,)) as folder:
            for entry in os.listdir(folder):
                if re.fullmatch(r"(?:[0-9a-f]{32}|read-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", entry):
                    if stat.S_ISREG(os.stat(entry, dir_fd=folder, follow_symlinks=False).st_mode):
                        os.unlink(entry, dir_fd=folder)
            remaining = os.listdir(folder)
            if remaining == [".gitignore"] and _existing(folder, ".gitignore", hashlib.sha256(b"*\n").hexdigest()):
                os.unlink(".gitignore", dir_fd=folder)
                remaining.clear()
        if not remaining:
            os.rmdir(name, dir_fd=cache)


def _eligible(data, *, include_hidden=False):
    courses = {c["id"]: c for c in data["courses"] if c.get("moodle", {}).get("enrolled")}
    rows = []
    for item in data["items"]:
        remote = item.get("moodle", {})
        course = courses.get(item["course"])
        if not course or remote.get("last_seen") != course["moodle"]["last_seen"]:
            continue
        details = remote["details"]
        if details.get("type") in KINDS and (include_hidden or details.get("visible") is not False):
            rows.append((course, item))
    # Save the student's own work first on a new or interrupted archive.
    rows.sort(key=lambda pair: not pair[1]["moodle"]["details"].get("submitted", False))
    return rows


def _defer(cache, seconds):
    previous = _read(cache, "backoff.json").get("until", 0)
    until = max(previous, time() + max(1, seconds))
    _write(cache, "backoff.json", {"until": until})
    return until


def defer_sync(root, seconds):
    """Persist a server-requested pause, including one received during metadata discovery."""
    with _workspace(root) as fd, _walk(fd, (STATE,), create=True) as cache:
        fcntl.flock(cache, fcntl.LOCK_EX)
        return _defer(cache, seconds)


def archive_blocked_until(root):
    with _workspace(root) as fd:
        try:
            with _walk(fd, (STATE,)) as cache:
                return _read(cache, "backoff.json").get("until", 0)
        except FileNotFoundError:
            return 0


def archive_item(root, item):
    with _workspace(root) as fd:
        try:
            with _walk(fd, (STATE,)) as cache:
                return _read(cache, _manifest(item)) or None
        except FileNotFoundError:
            return None


def _legacy_moodle_link(root_fd, state, activity_url):
    """Identify origin-only redirect fallbacks written by earlier archive versions."""
    for file in state.get("files", []):
        if file["role"] != "link":
            continue
        parts = _relative_parts(file["path"])
        try:
            with _walk(root_fd, parts[:-1]) as parent:
                fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                with os.fdopen(fd, encoding="utf-8") as stream:
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        continue
                    lines = stream.read(65536).splitlines()
            redirect = any(line.startswith(("Moodle: ", "External site: ")) for line in lines)
            for line in lines:
                dest = urlsplit(line)
                if (dest.scheme in ("http", "https") and dest.netloc != urlsplit(activity_url).netloc
                        and (dest.path or not redirect)):
                    return False
        except (OSError, ValueError):
            continue
    return True


def _count(summary, state, root_fd, activity_url):
    summary[state.get("status", "pending")] += 1
    if state.get("status") == "linked":
        restricted = state.get("moodle_only_link")
        if restricted is None:
            restricted = _legacy_moodle_link(root_fd, state, activity_url)
        summary["moodle_only_links"] += int(restricted)
    for file in state.get("files", []):
        if file["role"] == "text":
            summary["texts"] += 1
        elif file["role"] == "online_submission":
            summary["texts"] += 1
            summary["submission_files"] += 1
        elif file["role"] == "link":
            continue
        else:
            summary["files"] += 1
            if file["role"] in ("submission", "feedback"):
                summary[file["role"] + "_files"] += 1
        summary["bytes"] += file["bytes"]


def archive_status(root, data=None, *, include_issues=False):
    if data is None:
        data = read_catalog(root)
    rows = _eligible(data, include_hidden=True)
    eligible_ids = {item["id"] for _, item in rows if item["moodle"]["details"].get("visible") is not False}
    issues = []
    summary = Counter(dict.fromkeys(("eligible", "complete", "partial", "unavailable", "linked",
                                     "pending", "files", "submission_files", "feedback_files", "texts", "bytes",
                                     "retained_activities", "blocked_until", "moodle_only_links"), 0))
    summary["eligible"] = len(eligible_ids)
    summary["hidden"] = len(rows) - len(eligible_ids)
    with _workspace(root) as fd:
        try:
            with _walk(fd, (STATE,)) as cache:
                for item in data["items"]:
                    if "moodle" not in item:
                        continue
                    state = _read(cache, _manifest(item))
                    if item["id"] not in eligible_ids:
                        if state.get("files"):
                            summary["retained_activities"] += 1
                        continue
                    _count(summary, state, fd, item["moodle"].get("url", ""))
                    if include_issues and state.get("status") in ("partial", "unavailable"):
                        issues.append({"item_id": item["id"], "course_id": item["course"], "title": item["title"],
                                       "status": state["status"], "issues": state.get("issues", [])})
                summary["blocked_until"] = _read(cache, "backoff.json").get("until", 0)
        except FileNotFoundError:
            summary["pending"] = len(eligible_ids)
    return dict(summary, issues=issues) if include_issues else dict(summary)


def _name(value, fallback):
    name = "".join(c if c.isprintable() and c not in "/\\" else "_" for c in (value or ""))
    return name.strip(" .").encode()[:180].decode(errors="ignore").rstrip() or fallback


def _hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _existing(parent, name, digest):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    except FileNotFoundError:
        return False
    with os.fdopen(fd, "rb") as stream:
        return stat.S_ISREG(os.fstat(fd).st_mode) and hashlib.file_digest(stream, "sha256").hexdigest() == digest


def _publish(root_fd, folder, stage, name, role):
    """Create a private, immutable copy, giving changed content a revision filename."""
    size = stage.stat().st_size
    digest = _hash(stage)
    name = _name(name, "Material")
    original = Path(name)
    stage.chmod(0o400)
    with stage.open("rb") as stream:
        os.fsync(stream.fileno())
    with _walk(root_fd, _relative_parts(folder), create=True) as parent:
        for number in range(100):
            if number:
                suffix = digest[:12] if number == 1 else f"{digest[:12]}-{number}"
                name = f"{original.stem} [{suffix}]{original.suffix}"
            try:
                os.link(stage, name, dst_dir_fd=parent, follow_symlinks=False)
            except FileExistsError:
                if not _existing(parent, name, digest):
                    continue
            os.fsync(parent)
            return {"path": (folder / name).as_posix(), "sha256": digest, "bytes": size, "role": role}
    raise ValueError("Too many archive filename collisions.")


def _intact(root_fd, record, *, verify=False):
    if not record:
        return False
    parts = _relative_parts(record["path"])
    try:
        with _walk(root_fd, parts[:-1]) as parent:
            info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_size != record["bytes"]:
                return False
            return not verify or _existing(parent, parts[-1], record["sha256"])
    except FileNotFoundError:
        return False


def _attachment_page(response):
    """A Moodle error or activity page is not a copy of the requested attachment."""
    if (response.get("mime") or "").partition(";")[0].lower() not in ("text/html", "application/xhtml+xml"):
        return False
    address = urlsplit(response["url"]).path
    if "/pluginfile.php/" not in address:
        return True
    name = response.get("name") or unquote(address)
    return Path(name).suffix.casefold() not in ("", ".html", ".htm", ".xhtml")


def _source_version(item):
    source = item["moodle"]
    details = {k: v for k, v in source["details"].items() if k != "completed"}
    raw = json.dumps([item["title"], source.get("due"), details], sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()


def _interval(course, item, now):
    end = course["moodle"].get("reports", {}).get("enrollment", {}).get("end")
    for date in (end, item.get("due")):
        if isinstance(date, str):
            try:
                if datetime.fromisoformat(date).timestamp() < now - 30 * DAY:
                    return 7 * DAY
            except (ValueError, OverflowError, OSError):
                pass
    return 3600 if item["moodle"]["details"]["type"] == "assign" else DAY


def _current(root_fd, old, version, now, kind):
    if (kind in ("url", "folder") and old.get("status") == "complete"
            and all(f["role"] == "text" for f in old.get("files", []))):
        # Revisit older snapshots whose only saved content was a heading.
        return False
    return (old.get("version") == version and now < old.get("next_check", 0)
            and (old.get("status") != "linked" or old.get("bookmark_checked"))
            and all(_intact(root_fd, f) for f in old.get("files", [])))


class Activity:
    def __init__(self, root_fd, course, item, state, staging, web):
        self.root_fd, self.web, self.staging = root_fd, web, Path(staging)
        self.item, self.source, self.state = item, item["moodle"], state
        self.course = Path(course["path"])
        self.course_id = course["moodle"]["id"]
        # Leave filenames stable if the instructor renames the activity.
        cmid = self.source["key"].removeprefix("cm:")
        if not re.fullmatch(r"[0-9]+", cmid):
            raise ValueError("Invalid Moodle activity ID.")
        self.cmid = int(cmid)
        self.folder = state.setdefault("folder", f"{_name(item['title'], 'Activity')} [{cmid}]")
        if self.folder != Path(self.folder).name or self.folder.startswith("."):
            raise ValueError("Invalid archive folder.")
        self.files = {file["source"]: file for file in state.get("files", [])}
        self.issues = []

    def save(self, stage, name, role, source, response=None):
        zone = Path("Work/Submitted") if role in ("submission", "online_submission") else Path("Resources/Moodle")
        record = _publish(self.root_fd, self.course / zone / self.folder, stage, name, role)
        record["source"] = source
        if response:
            record.update(etag=response.get("etag"), modified=response.get("modified"))
        previous = self.files.get(source)
        if previous and previous["path"] != record["path"]:
            history = self.state.setdefault("revisions", [])
            if previous["path"] not in history:
                history.append(previous["path"])
        self.files[source] = record
        self.state["files"] = list(self.files.values())

    def text(self, body, name, role):
        stage = self.staging / uuid4().hex
        try:
            stage.write_text(body.rstrip() + "\n", encoding="utf-8")
            self.save(stage, name, role, ":" + role)
        finally:
            stage.unlink(missing_ok=True)

    def get(self, url, key, **options):
        prev = self.files.get(key)
        if prev and (prev.get("etag") or prev.get("modified")) and _intact(self.root_fd, prev, verify=True):
            options.update(etag=prev.get("etag"), modified=prev.get("modified"))
        return self.web.get(url, **options)

    def file(self, file):
        key = file["role"] + ":" + file["url"]
        response = self.get(file["url"], key)
        path = response.get("path")
        try:
            if response["status"] == 304 and _intact(self.root_fd, self.files.get(key)):
                return True
            if response.get("issue") == "unexpected_html":
                self.issues.append(f"Moodle returned a web page in place of the {file['role']} attachment.")
                return False
            if response["status"] != 200 or path is None:
                self.issues.append(f"{file['role']} attachment returned HTTP {response['status']}.")
                return False
            if _attachment_page(response):
                self.issues.append(f"Moodle returned a web page in place of the {file['role']} attachment.")
                return False
            name = response.get("name") or unquote(Path(urlsplit(response["url"]).path).name) or file["name"]
            self.save(Path(path), name, file["role"], key, response)
            return True
        finally:
            if path:
                Path(path).unlink(missing_ok=True)

    def visit(self):
        kind = self.source["details"]["type"]
        url = self.source["url"]
        options = {"course_id": self.course_id} if kind == "folder" else {}
        response = self.get(url, ":activity", **options)
        if kind == "url" and response["status"] in (301, 302, 303, 307, 308) and not response.get("external_origin"):
            # Request Moodle's own display page for this module, without following an unknown route.
            response = self.web.get(url + "&forceview=1")
        inline = kind == "folder" and response.get("inline_folder")
        path = response.get("path")
        try:
            status = response["status"]
            if status == 304 and _intact(self.root_fd, self.files.get(":activity")):
                return "complete"
            if 300 <= status < 400 and response.get("external_origin"):
                bookmark = response.get("external_url") or response["external_origin"]
                self.state["moodle_only_link"] = not bool(response.get("external_url"))
                self.text(f"{bookmark}\nMoodle: {url}", "External link.txt", "link")
                return "linked"
            if response.get("issue") == "unexpected_html":
                self.issues.append("Moodle returned a web page in place of the original file.")
                return "unavailable"
            if status != 200 or path is None:
                self.issues.append(f"Activity returned HTTP {status}.")
                return "unavailable"
            mime = (response.get("mime") or "").partition(";")[0].lower()
            if inline and mime not in ("text/html", "application/xhtml+xml"):
                self.issues.append("Moodle did not return an HTML page for the inline folder.")
                return "partial"
            if mime not in ("text/html", "application/xhtml+xml") or "/pluginfile.php/" in urlsplit(response["url"]).path:
                if _attachment_page(response):
                    self.issues.append("Moodle returned a web page in place of the original file.")
                    return "unavailable"
                name = response.get("name") or unquote(Path(urlsplit(response["url"]).path).name)
                if not name or name == "view.php":
                    name = _name(self.item["title"], "Material") + (mimetypes.guess_extension(mime) or "")
                self.save(Path(path), name, "resource", ":activity", response)
                return "complete"
            if Path(path).stat().st_size > 32 * 1024 * 1024:
                self.issues.append("Activity HTML exceeds the parser limit.")
                return "unavailable"
            html = Path(path).read_text(encoding="utf-8", errors="replace")
            if inline:
                page = archive_parse.parse_inline_folder(html, response["url"], self.cmid, course_id=self.course_id)
            else:
                page = archive_parse.parse_activity(html, response["url"], kind)
        finally:
            if path:
                Path(path).unlink(missing_ok=True)

        self.issues.extend(page["warnings"])
        if not page["recognized"]:
            self.issues.append("Moodle returned an unrecognized activity page.")
            return "partial" if inline else "unavailable"
        if page["text"]:
            self.text(page["text"], "Activity.txt", "text")
        if page.get("online_text"):
            self.text(page["online_text"], "Online submission.txt", "online_submission")
        bookmarks = list(page["external"])
        origins = page.get("restricted_origins", []) if kind == "url" else []
        if bookmarks or origins:
            self.state["moodle_only_link"] = not any(urlsplit(link).netloc != urlsplit(url).netloc for link in bookmarks)
            if origins:
                bookmarks.append(f"Moodle: {url}")
                bookmarks.extend(f"External site: {origin}" for origin in origins)
            self.text("\n".join(bookmarks), "External links.txt", "link")
        downloaded = 0
        submitted = bool(page.get("online_text"))
        for file in page["files"]:
            try:
                if self.file(file):
                    downloaded += 1
                    submitted |= file["role"] == "submission"
            except (MoodleConnectionError, MoodleLoginRequired):
                raise
            except ValueError:
                self.issues.append(f"The {file['role']} attachment address or filename was unsupported.")
        if kind == "assign" and self.source["details"].get("submitted") and not submitted:
            self.issues.append("Moodle reports a submission but no downloadable submitted work was visible.")
        if kind == "resource" and not downloaded and not page["external"]:
            self.issues.append("The file activity did not expose its original file.")
        if kind == "folder" and not downloaded:
            self.issues.append("The folder did not expose any downloadable files.")
        if kind == "url" and not downloaded and not bookmarks:
            self.issues.append("The link activity did not expose a bookmarkable destination.")
        if self.issues:
            return "partial" if self.files or inline else "unavailable"
        if not downloaded and bookmarks and kind in ("url", "resource"):
            return "linked"
        if downloaded or page["text"] or submitted:
            return "complete"
        self.issues.append("No downloadable material was visible.")
        return "unavailable"


@contextmanager
def _backoff(cache):
    try:
        yield
    except ArchiveRetryLater as error:
        _defer(cache, error.retry_after)
        raise


def archive_materials(root, site, user_id, *, recheck=False, retry_incomplete=False):
    root = Path(root).expanduser().resolve()
    data = read_catalog(root)
    account = data.get("moodle", {})
    if account.get("site") != site or account.get("user_id") != user_id:
        raise ValueError("The archive needs the same signed-in Moodle account as the workspace.")
    rows = _eligible(data)
    checked = cached = 0
    with _workspace(root) as fd, _walk(fd, (STATE,), create=True) as cache:
        try:
            fcntl.flock(cache, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another Moodle archive sync is already running.") from None
        _discard_interrupted_staging(cache)
        blocked = _read(cache, "backoff.json").get("until", 0)
        if time() < blocked:
            raise ValueError(f"Moodle asked Dogear to wait until {datetime.fromtimestamp(blocked, timezone.utc).isoformat()}.")
        with _backoff(cache), TemporaryDirectory(prefix="staging-", dir=root / STATE) as staging, ExitStack() as clients:
            (Path(staging) / ".gitignore").write_text("*\n", encoding="utf-8")
            web = None
            print(f"Checking the offline archive for {len(rows)} Moodle activities…", flush=True)
            for index, (course, item) in enumerate(rows, 1):
                old = _read(cache, _manifest(item))
                if old.get("status") == "linked" and "moodle_only_link" not in old:
                    old["moodle_only_link"] = _legacy_moodle_link(fd, old, item["moodle"]["url"])
                    _write(cache, _manifest(item), old)
                now = time()
                version = _source_version(item)
                retry = retry_incomplete and old.get("status") in ("partial", "unavailable")
                if not recheck and not retry and _current(fd, old, version, now, item["moodle"]["details"]["type"]):
                    cached += 1
                    continue
                if shutil.disk_usage(staging).free < RESERVE:
                    raise ArchiveStorageError("Archive paused to preserve 1 GiB of free disk space.")
                if web is None:
                    web = clients.enter_context(ArchiveWeb(site, user_id, staging))
                state = dict(old, version=version, title=item["title"], item_id=item["id"], files=old.get("files", []))
                activity = Activity(fd, course, item, state, staging, web)
                try:
                    state["status"] = activity.visit()
                except (MoodleLoginRequired, MoodleConnectionError, ArchiveStorageError):
                    state.update(status="partial", next_check=0, issues=["Sync interrupted."])
                    _write(cache, _manifest(item), state)
                    raise
                except OSError as error:
                    if error.errno in (errno.ENOSPC, errno.EDQUOT):
                        raise ArchiveStorageError("Archive paused because the disk is full.") from None
                    raise
                except ValueError:
                    activity.issues.append("A material could not be parsed or safely stored.")
                    state["status"] = "partial" if activity.files else "unavailable"
                if state["status"] == "linked":
                    state["bookmark_checked"] = True
                interval = _interval(course, item, now)
                if state["status"] in ("partial", "unavailable"):
                    interval = min(interval, DAY)
                state.update(checked_at=now, next_check=now + interval, issues=list(dict.fromkeys(activity.issues)))
                _write(cache, _manifest(item), state)
                checked += 1
                if checked == 1 or checked % 25 == 0:
                    print(f"Archived or checked {index}/{len(rows)} activities ({cached} cached).", flush=True)
    return dict(archive_status(root, data), checked=checked, cached=cached)
