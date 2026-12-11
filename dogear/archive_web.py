"""A synchronous reader for authorized Moodle materials using the local connector session."""

import json
import os
from pathlib import Path
import select
import shutil
import stat
import subprocess
from threading import Lock

from urllib.parse import urlsplit

from .archive_parse import _external
from .moodle_client import MoodleConnectionError, MoodleLoginRequired
from .moodle_fetch import canonical_site
from .moodle_setup import VERSION, executable


class ArchiveRetryLater(MoodleConnectionError):
    """Stop the current crawl. The server may provide an earliest retry time."""

    def __init__(self, status=0, retry_after=None):
        self.status = status
        self.retry_after = retry_after if retry_after is not None else (3600 if status == 429 else 300)
        message = f"Moodle returned HTTP {status}." if status else "The Moodle archive connection was interrupted."
        message += f" Wait at least {self.retry_after} seconds before retrying."
        super().__init__(message)


class ArchiveStorageError(OSError):
    """The staging volume cannot accept the next transfer."""


def _connector_dist():
    entry = shutil.which(executable())
    if entry:
        dist = Path(entry).resolve().parent
        try:
            package = json.loads((dist.parent / "package.json").read_text())
        except (OSError, ValueError):
            package = {}
        if package.get("name") == "moodle-mcp" and package.get("version") == VERSION:
            return dist
    raise ValueError(f"Offline archiving needs the pinned Moodle connector v{VERSION}. Run 'moodle setup'.")


class ArchiveWeb:
    """One private process, one bound Moodle identity and one read at a time."""

    def __init__(self, site, user_id, temp_dir):
        self.site = canonical_site(site)
        if type(user_id) is not int or user_id < 1:
            raise ValueError("A Moodle student ID is required to archive materials.")
        self.user_id = user_id
        self.temp_dir = Path(temp_dir).absolute()
        self.process = None
        self._request_lock = Lock()

    def __enter__(self):
        info = self.temp_dir.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Archive staging requires a private directory owned by you.")
        helper = Path(__file__).with_suffix(".mjs")
        self.process = subprocess.Popen(
            ["node", str(helper), str(_connector_dist()), str(self.temp_dir)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            encoding="utf-8", bufsize=1,
        )
        try:
            self._call({"site": self.site, "user_id": self.user_id})
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()

    def close(self):
        process, self.process = self.process, None
        if process is None:
            return
        try:
            process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        finally:
            process.stdout.close()

    def _call(self, request):
        if not self.process:
            raise MoodleConnectionError("The Moodle archive connection is closed.")
        try:
            self.process.stdin.write(json.dumps(request) + "\n")
            self.process.stdin.flush()
            if not select.select([self.process.stdout], [], [], 340)[0]:
                self.close()
                raise ArchiveRetryLater()
            line = self.process.stdout.readline(32768)
            reply = json.loads(line)
        except (OSError, json.JSONDecodeError):
            raise MoodleConnectionError("The Moodle archive reader stopped before completing the request.") from None
        error = reply.get("error")
        if error == "login":
            raise MoodleLoginRequired("The archive needs the workspace's Moodle account. Run 'moodle login'.")
        if error == "retry":
            raise ArchiveRetryLater(reply.get("status", 0), reply.get("retry_after"))
        if error == "storage":
            raise ArchiveStorageError("Archive staging has insufficient free space or could not write a file.")
        if error:
            raise ValueError("This link is outside the supported Moodle material and attachment pages.")
        return reply

    def get(self, url, *, etag=None, modified=None, course_id=None):
        """An expected course ID permits a folder's direct redirect to its inline course section."""
        with self._request_lock:
            result = self._call({"url": url, "etag": etag, "modified": modified, "course_id": course_id})
        candidate = result.pop("bookmark", None)
        if candidate:
            link = _external(urlsplit(candidate))
            if link:
                result["external_url"] = link
        if result.get("path"):
            name = result["path"]
            if not name or name != Path(name).name or not name.startswith("read-"):
                raise MoodleConnectionError("The archive reader returned an invalid staging filename.")
            result["path"] = self.temp_dir / name
        return result
