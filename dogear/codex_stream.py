"""One ephemeral Codex app-server turn over a private stdio connection."""

import json
import os
from select import select
import subprocess
from time import monotonic


class _ProtocolError(Exception):
    pass


def legacy(command, directory, env, payload, emit):
    """Keep the Stop button working with CLI versions that only return a final reply."""
    with subprocess.Popen(command, cwd=directory, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        data = json.dumps(payload).encode()
        deadline = monotonic() + 120
        try:
            while True:
                try:
                    output, _ = process.communicate(data, timeout=1)
                    return subprocess.CompletedProcess(command, process.returncode, output)
                except subprocess.TimeoutExpired:
                    if monotonic() >= deadline:
                        raise
                    data = None
                    emit("")
        finally:
            if process.poll() is None:
                process.kill()


def _events(process, emit):
    # Read from the descriptor so a partial JSON line can't block cancellation.
    deadline = monotonic() + 15
    pending = bytearray()
    while monotonic() < deadline:
        if not select([process.stdout], [], [], 1)[0]:
            emit("")  # detect a disconnected browser even while the model is thinking
            continue
        block = os.read(process.stdout.fileno(), 65536)
        if not block:
            break
        pending.extend(block)
        if len(pending) > 4 * 1024 * 1024:
            raise _ProtocolError
        while (i := pending.find(b"\n")) >= 0:
            event = json.loads(pending[:i])
            del pending[:i+1]
            if "error" in event or ("id" in event and "method" in event):
                # Never service tool, permission or credential requests.
                raise _ProtocolError
            if event.get("id") == 4:
                deadline = monotonic() + 120
            yield event
    raise _ProtocolError


def _answer(events, emit):
    commentary = set()
    answer = ""
    for event in events:
        method = event.get("method")
        params = event.get("params", {})
        item = params.get("item", {})
        if method == "item/started" and item.get("phase") == "commentary":
            commentary.add(item["id"])
        elif method == "item/agentMessage/delta" and params["itemId"] not in commentary:
            emit(params["delta"])
        elif method == "item/completed" and item.get("type") == "agentMessage":
            if item.get("phase") != "commentary" and item["id"] not in commentary:
                answer += item["text"]
        elif method == "turn/completed":
            if params["turn"]["status"] == "completed" and answer.strip():
                return answer.strip()
            raise _ProtocolError


def stream(command, directory, env, payload, emit):
    """Return None for unsupported startup only. Never retry a submitted turn."""
    with subprocess.Popen(command, cwd=directory, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        events = _events(process, emit)

        def request(method, params, number=None):
            data = {"method": method, "params": params}
            if number:
                data["id"] = number
            try:
                process.stdin.write(json.dumps(data).encode() + b"\n")
                process.stdin.flush()
            except BrokenPipeError:
                raise _ProtocolError from None
            if number:
                for event in events:
                    if event.get("id") == number:
                        return event["result"]

        started = False
        try:
            request("initialize", {"clientInfo": {"name": "dogear", "version": "0.1.0"}}, 1)
            request("initialized", {})
            account = request("account/read", {"refreshToken": False}, 2).get("account")
            if not account or account.get("type") != "chatgpt":
                raise _ProtocolError
            # Unlike exec, app-server reads user config. Disable each connector
            # explicitly: an empty table would merge with the configured ones.
            config = request("config/read", {"includeLayers": False}, 3)["config"]
            disabled = {name: {"enabled": False} for name in config.get("mcp_servers") or {}}
            thread = request("thread/start", {
                "ephemeral": True, "cwd": directory, "approvalPolicy": "never", "sandbox": "read-only",
                "config": {"mcp_servers": disabled},
            }, 4)["thread"]["id"]
            started = True
            request("turn/start", {"threadId": thread, "input": [
                {"type": "text", "text": json.dumps(payload), "text_elements": []}
            ]}, 5)
            return _answer(events, emit)
        except (_ProtocolError, KeyError, TypeError, AttributeError, ValueError):
            if started:
                raise ValueError("Codex stopped before finishing the answer. Try again.") from None
            return None
        finally:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
