"""Optional local recorder control. Lecture Asides owns capture and processing."""

import json
from math import isfinite
import os
from pathlib import Path
import shutil
import subprocess

from . import records


def find():
    name = "lecture-asides-control"
    return shutil.which(name, path=str(Path.home() / ".local" / "bin")) or shutil.which(name)


def call(op, payload, vault):
    command = find()
    if not command:
        if op == "status":
            return {"available": False}
        raise ValueError("Install Lecture Asides to control the recorder.")
    if op == "web":
        args = ["web", "--no-open", "--ensure"]
    elif op in ("status", "start", "mark", "stop"):
        args = ["control", op]
    else:
        raise ValueError("Unknown recorder action.")
    try:
        result = subprocess.run([command, *args], input=json.dumps(payload), capture_output=True,
                                encoding="utf-8", timeout=20, env={**os.environ, "LECTURE_ASIDES_VAULT": str(vault)})
    except subprocess.TimeoutExpired:
        raise ValueError("Lecture Asides did not respond. Check the recording before trying again.") from None
    except OSError:
        raise ValueError("Could not run Lecture Asides. Check the installation.") from None
    if result.returncode:
        raise ValueError(result.stderr.strip()[:500] or "Check the recorder in Lecture Asides.")
    if op == "web":
        if result.stdout.strip() != "http://127.0.0.1:7843/":
            raise ValueError("Check the local web address in Lecture Asides.")
        return {"url": result.stdout.strip()}
    try:
        state = json.loads(result.stdout)
        if (not isinstance(state["recording"], bool) or not isinstance(state["interrupted"], bool)
                or not isinstance(state["title"], str) or not isinstance(state["course"], str)
                or not isinstance(state["marks"], int) or not isfinite(state["elapsed"])):
            raise ValueError
        if state["id"] is not None or state["recording"]:
            if not records.LECTURE_ID.fullmatch(state["id"]):
                raise ValueError
        if ((op == "start" and not state["recording"])
                or (op in ("mark", "stop") and state["id"] != payload["id"])):
            raise ValueError
    except (ValueError, KeyError, TypeError, OverflowError):
        raise ValueError("Could not read recorder status. Check the recording in Lecture Asides.") from None
    keys = ("id", "recording", "interrupted", "title", "course", "elapsed", "marks")
    return {"available": True, **{k: state[k] for k in keys}}
