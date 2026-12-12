import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from dogear.codex_stream import legacy, stream


# A disposable JSONL peer. No installed Codex, credentials or network are involved.
PEER = r'''
import json, os, sys
from select import select

mode = os.environ["SCENARIO"]
if mode == "cancel":
    with open("pid", "w") as file:
        print(os.getpid(), file=file)

def write(**message):
    print(json.dumps(message), flush=True)

def event(method, **params):
    write(method=method, params=dict(threadId="test", turnId="turn", **params))

def message(phase, *pieces):
    item = dict(id=phase, type="agentMessage", phase=phase, text="")
    event("item/started", item=item)
    for piece in pieces:
        event("item/agentMessage/delta", itemId=item["id"], delta=piece)
        item["text"] += piece
    event("item/completed", item=item)

for line in sys.stdin:
    with open("requests", "a") as requests:
        requests.write(line)
    req = json.loads(line)
    method = req.get("method")
    if method == "initialized":
        continue
    if mode == "unsupported":
        write(id=req["id"], error=dict(code=-32601, message="private setup error"))
        break
    if method == "initialize":
        result = {}
    elif method == "account/read":
        result = {"account": {"type": "apiKey" if mode == "api" else "chatgpt"}}
    elif method == "config/read":
        result = {"config": {"mcp_servers": {"shadow": {"command": "demo"}}}}
    elif method == "thread/start":
        result = {"thread": {"id": "test"}}
    elif method == "turn/start":
        write(id=req["id"], result={"turn": {"id": "turn", "status": "inProgress"}})
        if mode == "exit":
            sys.exit("private diagnostic")
        if mode == "failed":
            event("turn/completed", turn=dict(id="turn", status="failed", error=dict(message="private diagnostic")))
            break
        if mode == "tool":
            write(id=42, method="item/commandExecution/requestApproval", params={"command": "private diagnostic"})
            break
        message("commentary", "private progress")
        event("item/reasoning/textDelta", itemId="other", delta="private note")
        message("final_answer", "Charge ", "is conserved [1].")
        if mode == "cancel":
            select([sys.stdin], [], [], 2)
            break
        event("turn/completed", turn=dict(id="turn", status="completed"))
        break
    else:
        raise AssertionError(method)
    write(id=req["id"], result=result)
'''


class ChatStreamTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        peer = self.folder / "peer.py"
        peer.write_text(PEER)
        self.command = [sys.executable, "-u", str(peer)]
        self.payload = {"question": "What about charge?", "history": [], "excerpts": [{"text": "Charge is conserved."}]}
        self.deltas = []

    def run_peer(self, mode, emit=None):
        (self.folder / "requests").unlink(missing_ok=True)
        return stream(self.command, str(self.folder), {"SCENARIO": mode}, self.payload, emit or self.deltas.append)

    def requests(self):
        return [json.loads(line) for line in (self.folder / "requests").read_text().splitlines()]

    def test_restricted_thread_streams_only_final_answer(self):
        self.assertEqual(self.run_peer("success"), "Charge is conserved [1].")
        self.assertEqual(list(filter(None, self.deltas)), ["Charge ", "is conserved [1]."])
        requests = self.requests()
        self.assertEqual([r["method"] for r in requests[:2]], ["initialize", "initialized"])
        params = {r["method"]: r.get("params") for r in requests}
        thread = params["thread/start"]
        self.assertTrue(thread["ephemeral"])
        self.assertEqual(thread["sandbox"], "read-only")
        self.assertEqual(thread["approvalPolicy"], "never")
        self.assertIs(thread["config"]["mcp_servers"]["shadow"]["enabled"], False)
        turn = params["turn/start"]
        self.assertEqual(turn["threadId"], "test")
        self.assertEqual(json.loads(turn["input"][0]["text"]), self.payload)

    def test_unsupported_setup_allows_fallback_before_sending_prompt(self):
        for mode in ("unsupported", "api"):
            with self.subTest(mode=mode):
                self.assertIsNone(self.run_peer(mode))
                self.assertFalse(any(self.deltas))
                self.assertNotIn(self.payload["question"], json.dumps(self.requests()))

    def test_failed_turn_does_not_retry_or_leak_diagnostics(self):
        for mode in ("failed", "exit", "tool"):
            with self.subTest(mode=mode):
                with self.assertRaises(ValueError) as error:
                    self.run_peer(mode)
                self.assertNotIn("private", str(error.exception))
                self.assertEqual([r["method"] for r in self.requests()].count("turn/start"), 1)

    def test_disconnect_cancels_stream(self):
        def disconnected(delta):
            if delta:
                raise BrokenPipeError

        with self.assertRaises(BrokenPipeError):
            self.run_peer("cancel", disconnected)
        with self.assertRaises(ChildProcessError):
            os.waitpid(int((self.folder / "pid").read_text()), os.WNOHANG)

    def test_stop_while_waiting_for_a_legacy_cli(self):
        script = "import os,time; print(os.getpid(),file=open('pid','w')); time.sleep(30)"

        def disconnected(_delta):
            raise BrokenPipeError

        with self.assertRaises(BrokenPipeError):
            legacy([sys.executable, "-c", script], str(self.folder), {}, self.payload, disconnected)
        with self.assertRaises(ChildProcessError):
            os.waitpid(int((self.folder / "pid").read_text()), os.WNOHANG)
