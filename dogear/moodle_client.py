"""Synchronous stdio client for the local college-things/moodle-mcp connector."""

import json
import os
import re
import select
import subprocess
from time import monotonic, sleep


PROTOCOL = "2025-11-25"
TOOLS = frozenset({
    "moodle_check_site", "moodle_whoami", "moodle_list_courses",
    "moodle_grades_overview", "moodle_deadlines", "moodle_course_contents",
    "moodle_assignments", "moodle_assignment_status", "moodle_quizzes",
    "moodle_course_grades", "moodle_course_pages", "moodle_forums",
    "moodle_forum_discussions", "moodle_forum_posts", "moodle_download_file",
    "moodle_browser_open", "moodle_browser_sync_login", "moodle_browser_close",
})


class MoodleConnectionError(ValueError):
    """The connector could not complete the protocol exchange."""


class MoodleRateLimited(MoodleConnectionError):
    """The metadata connector reported throttling without exposing response headers."""

    def __init__(self, retry_after):
        self.retry_after = retry_after
        super().__init__("Moodle is limiting requests or temporarily unavailable. Dogear has paused the sync.")


class MoodleToolError(ValueError):
    """A Moodle tool failed while the connector remained available."""


class MoodleLoginRequired(MoodleToolError):
    """The user must complete Moodle sign-in in the connector's browser."""


def _handle_error(tool, detail):
    # Server errors can include a URL, session key, page contents or user info.
    # Classify known failures locally and only return our own messages.
    detail = detail.lower()
    if re.search(r"\b(?:http|status)\s+429\b|too many requests|rate limit", detail):
        raise MoodleRateLimited(3600)
    if re.search(r"\b(?:http|status)\s+503\b", detail):
        raise MoodleRateLimited(300)
    if tool == "moodle_browser_open" and "complete sign-in in the browser window" in detail:
        # The window opened on the SSO provider. Let the user finish there.
        return
    login_messages = (
        "no moodle site is logged in", "not logged in", "session ended",
        "session expired", "invalidtoken", "sign in to moodle", "complete sign-in",
        "call moodle_login", "invalid token", "sessionexpired",
    )
    if any(message in detail for message in login_messages) or (
        tool == "moodle_whoami" and "it may want you to accept a policy or enrol first" in detail
    ):
        raise MoodleLoginRequired("Moodle sign-in is needed. Complete login in the connector browser.")
    if "could not open chromium" in detail:
        raise MoodleToolError("Chromium could not open. Run 'moodle-mcp browser-install' and close any other connector window.")
    if "browser-session mode" in detail:
        raise MoodleToolError(f"{tool} is unavailable in browser-session mode.")
    raise MoodleToolError(f"{tool} failed. Check Moodle connectivity and your access to this data.")


class MoodleClient:
    def __init__(self, executable="moodle-mcp", *, timeout=90, interval=0):
        self.executable = executable
        self.timeout = timeout
        self.interval = interval
        self._last_call = 0.0
        self._process = None
        self._buffer = bytearray()
        self._id = 0

    def __enter__(self):
        try:
            self._process = subprocess.Popen(
                [self.executable], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0,
            )
        except OSError:
            raise MoodleConnectionError("Cannot start moodle-mcp. Install the local connector and check its executable path.") from None
        try:
            result = self._request("initialize", {
                "protocolVersion": PROTOCOL, "capabilities": {},
                "clientInfo": {"name": "dogear", "version": "0.1.0"},
            })
            if result.get("protocolVersion") != PROTOCOL:
                raise MoodleConnectionError("The connector negotiated an incompatible MCP version. Use moodle-mcp 1.2.1.")
            capabilities = result.get("capabilities")
            if not isinstance(capabilities, dict) or "tools" not in capabilities:
                raise MoodleConnectionError("The connector did not advertise MCP tools.")
            self._send({"method": "notifications/initialized"})
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()

    def close(self):
        process, self._process = self._process, None
        self._buffer.clear()
        if process is None:
            return
        try:
            process.stdin.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        finally:
            process.stdout.close()

    def _send(self, message):
        wire = json.dumps({"jsonrpc": "2.0", **message}, separators=(",", ":")).encode() + b"\n"
        try:
            self._process.stdin.write(wire)
        except OSError:
            raise MoodleConnectionError("The Moodle connector stopped accepting requests.") from None

    def _message(self, deadline):
        stream = self._process.stdout
        start = 0
        while True:
            end = self._buffer.find(b"\n", start)
            if end >= 0:
                line = self._buffer[:end]
                del self._buffer[:end + 1]
                break
            start = len(self._buffer)
            if start >= 64 * 1024 * 1024:
                raise MoodleConnectionError("The connector returned a message too large to process.")
            ready, _, _ = select.select([stream], [], [], max(0, deadline - monotonic()))
            if not ready or monotonic() >= deadline:
                raise MoodleConnectionError("The Moodle connector timed out. Retry the sync.")
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                raise MoodleConnectionError("The Moodle connector closed before replying. Check the installation and retry.")
            self._buffer.extend(chunk)
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            raise MoodleConnectionError("The connector returned invalid JSON.") from None
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise MoodleConnectionError("The connector returned an invalid MCP message.")
        return message

    def _request(self, method, params):
        if self._process is None:
            raise MoodleConnectionError("The Moodle connector is closed.")
        self._id += 1
        self._send({"id": self._id, "method": method, "params": params})
        deadline = monotonic() + self.timeout
        while True:
            message = self._message(deadline)
            if "method" in message:
                if "id" in message:
                    reply = {"id": message["id"]}
                    if message["method"] == "ping":
                        reply["result"] = {}
                    else:
                        reply["error"] = {"code": -32601, "message": "Method not supported"}
                    self._send(reply)
                continue
            if message.get("id") != self._id:
                raise MoodleConnectionError("The connector returned a mismatched request ID.")
            if "error" in message:
                raise MoodleConnectionError("The connector rejected the MCP request. Check the installed connector version.")
            if not isinstance(message.get("result"), dict):
                raise MoodleConnectionError("The connector returned an invalid MCP result.")
            return message["result"]

    def call(self, name, arguments):
        if name not in TOOLS:
            raise MoodleToolError("Dogear does not support that Moodle operation.")
        delay = self.interval - (monotonic() - self._last_call)
        if delay > 0:
            sleep(delay)
        self._last_call = monotonic()
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        blocks = result.get("content")
        if not isinstance(blocks, list):
            raise MoodleConnectionError("The connector returned invalid tool content.")
        if result.get("isError"):
            detail = " ".join(b["text"] for b in blocks if isinstance(b, dict) and isinstance(b.get("text"), str))
            return _handle_error(name, detail)
        if name == "moodle_browser_open":
            return None  # Its result contains the page snapshot, unused for interactive login.
        if len(blocks) != 1 or not isinstance(blocks[0], dict) or not isinstance(blocks[0].get("text"), str):
            raise MoodleConnectionError("The connector returned an unexpected Moodle response format.")
        try:
            return json.loads(blocks[0]["text"])
        except (ValueError, RecursionError):
            raise MoodleConnectionError("The connector returned an unreadable Moodle result.") from None
