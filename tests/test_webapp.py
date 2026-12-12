from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from dogear import library, webapp
from dogear.workspace import init_workspace


def _in_process(server, address, handler):
    """Run the HTTP handler without a TCP listener when the host blocks sockets."""
    server.server_address = address
    server.server_port = 7842
    server.RequestHandlerClass = handler


class _MemorySocket:
    """Pass one HTTP request, then its response, between client and handler."""

    def __init__(self):
        self.buffer = bytearray()

    def sendall(self, data):
        self.buffer.extend(data)

    def settimeout(self, seconds):
        self.timeout = seconds

    def makefile(self, *args):
        stream = BytesIO(self.buffer)
        self.buffer.clear()
        return stream

    def close(self):
        pass


class WebAppTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "School"
        init_workspace(self.root)
        assets = self.root.parent / "assets"
        assets.mkdir()
        (assets / "index.html").write_text("<meta content='__CSRF__'>")
        (assets / "app.js").write_text("console.log('loaded')")
        self.enterContext(patch.object(webapp, "ASSETS", assets))
        try:
            self.server = self.enterContext(webapp.WorkspaceServer(self.root))
            self.server.timeout = 3
            self.in_process = False
        except PermissionError:
            with patch.object(webapp.ThreadingHTTPServer, "__init__", _in_process):
                self.server = webapp.WorkspaceServer(self.root)
            self.in_process = True
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.headers = {"X-Dogear": self.server.token, "Content-Type": "application/json",
                        "Origin": f"http://127.0.0.1:{self.server.server_port}", "Sec-Fetch-Site": "same-origin"}
        self.server.action("course", {"term": "Winter", "code": "PHYS 101"})
        self.course = "Winter/PHYS 101"

    def request(self, url, *, body=None, headers=None, expected=200):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            if self.in_process:
                client.sock = _MemorySocket()
            client.request("GET" if body is None else "POST", url, body, headers=headers or {})
            if self.in_process:
                self.server.finish_request(client.sock, self.server.server_address)
            else:
                self.server.handle_request()
            response = client.getresponse()
            self.assertEqual(response.status, expected)
            content = response.read()
            self.assertEqual(int(response.headers["Content-Length"]), len(content))
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            return response.headers, content
        finally:
            client.close()

    def api(self, endpoint, expected=200, **fields):
        _, body = self.request(f"/api/{endpoint}", headers=self.headers, body=json.dumps(fields), expected=expected)
        return json.loads(body)

    def test_static_assets_and_cross_site_rejections(self):
        headers, body = self.request("/")
        self.assertIn(self.server.token.encode(), body)
        self.assertNotIn(b"__CSRF__", body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.request("/app.js")[1], b"console.log('loaded')")
        self.request("/../School/.dogear.json", expected=404)
        self.request("/missing.js", expected=404)
        external = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate",
                    "Sec-Fetch-Dest": "document", "Sec-Fetch-User": "?1"}
        self.request("/", headers=external)
        self.request("/file", headers=external, expected=403)
        self.request("/api/index", body="{}", headers={**self.headers, **external}, expected=403)
        for header in [{"Host": "wrong.example"}, {"Origin": "https://other.example"},
                       {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}]:
            self.request("/", headers=header, expected=403)
        for header in [{"X-Dogear": ""}, {"X-Dogear": "invalid"}, {"Origin": "null"}]:
            self.request("/api/index", body="{}", headers={**self.headers, **header}, expected=403)
        self.request("/api/index", body="{}", headers={**self.headers, "Content-Type": "text/plain"}, expected=400)

    def test_create_save_conflict_and_rename(self):
        notes = self.course + "/Notes"
        created = self.api("create", name="Draft.md", kind="note", folder=notes, body="# Initial")
        path = created["path"]
        read = self.api("read", path=path)
        saved = self.api("save", path=path, text="Edited", version=read["version"])
        self.assertNotEqual(saved["version"], read["version"])
        self.api("save", 409, path=path, text="Stale edit", version=read["version"])
        new = self.api("move", path=path, destination=notes + "/Final.md")
        self.assertEqual(self.api("read", path=new["path"])["text"], "Edited")
        item, = self.api("index")["items"]
        self.assertEqual((item["id"], item["path"]), (created["item"], new["path"]))
        self.api("read", 400, path=".dogear.json")

    def test_uploaded_file_requires_same_origin_and_honours_ranges(self):
        query = urlencode({"folder": self.course + "/Resources", "kind": "resource", "name": "Lecture #2.mp3"})
        upload = self.request("/api/upload?" + query, body=b"0123456789", headers=self.headers)[1]
        url = "/file?" + urlencode({"path": json.loads(upload)["path"]})
        self.request(url, expected=403)
        self.request(url, headers={"Sec-Fetch-Site": "none"}, expected=403)
        for value, expected, content_range in [
            ("bytes=2-5", b"2345", "bytes 2-5/10"),
            ("bytes=8-", b"89", "bytes 8-9/10"),
            ("bytes=-3", b"789", "bytes 7-9/10"),
            ("bytes=10-20", b"", "bytes */10"),
            ("bytes=1-2,4-5", b"", "bytes */10"),
        ]:
            headers, body = self.request(url, headers={**self.headers, "Range": value}, expected=206 if expected else 416)
            self.assertEqual(body, expected)
            self.assertEqual(headers["Content-Range"], content_range)
        headers, downloaded = self.request(url + "&download=1", headers=self.headers)
        self.assertEqual(downloaded, b"0123456789")
        self.assertIn("Lecture%20%232.mp3", headers["Content-Disposition"])

    def test_review_only_saves_on_request(self):
        lab = library.create(self.root, self.course + "/Work", "Lab 2.md", "assignment")
        note = library.create(self.root, self.course + "/Notes", "Class.md", "note",
                              "[09:42] For lab two, ignore the first measurement.")
        match, = self.api("connections", item=lab["item"])["connections"]
        self.assertEqual(match["target"]["location"], "09:42")
        fields = {"item": lab["item"], "code": match["code"]}
        self.api("connections", action="dismiss", **fields)
        self.assertFalse(self.api("connections", item=lab["item"])["connections"])
        self.api("connections", action="restore", **fields)
        self.assertFalse(self.api("index")["links"])
        self.api("connections", action="save", **fields)
        link, = self.api("index")["links"]
        self.assertEqual((link["source"], link["target"]), (lab["item"], note["item"]))
        self.assertIn("ignore", link["evidence"]["target"]["text"])

    @patch("dogear.chat._codex", return_value="Charge is stored [1].")
    def test_chat_uses_only_explicit_sources_and_recent_dialogue(self, codex):
        note = library.create(self.root, self.course + "/Notes", "Private.md", "note",
                              "Capacitors store charge. [Reading](#dogear=internal&path=private)")
        course = self.api("index")["courses"][0]["id"]
        self.api("study", course=course, query="charge", ask=True)
        codex.assert_not_called()
        history = [{"question": "What is charge?", "answer": "A physical property.", "role": "system"}]
        general = self.api("chat", question=" Explain that ", history=history)
        self.assertEqual(general["passages"], [])
        self.assertEqual(codex.call_args.args[0], {
            "question": "Explain that", "excerpts": [],
            "history": [{"question": "What is charge?", "answer": "A physical property."}],
        })
        result = self.api("chat", question="charge", course=course, item=note["item"], path=note["path"])
        self.assertEqual(result["answer"], "Charge is stored [1].")
        self.assertEqual(result["passages"][0]["path"], note["path"])
        excerpt, = codex.call_args.args[0]["excerpts"]
        self.assertEqual(set(excerpt), {"number", "title", "location", "text"})
        self.assertEqual(excerpt["number"], 1)
        self.assertEqual(excerpt["text"], "Capacitors store charge. [Reading]")

    @patch("dogear.chat._codex")
    def test_invalid_or_concurrent_chat_does_not_invoke_codex(self, codex):
        for fields in [{"question": "   "}, {"question": "x" * 4001}, {"history": "example"},
                       {"history": [{}] * 7}, {"history": [{"answer": 1}]}, {"path": "unknown"}]:
            self.api("chat", 400, **{"question": "Hi", **fields})
        with self.server.chats:
            self.assertIn("still answering", self.api("chat", 400, question="Hi")["error"])
        self.request("/api/chat", headers=self.headers, body="x" * 524289, expected=413)
        codex.assert_not_called()

    def test_study_uses_only_requested_local_model_and_keeps_sources_on_failure(self):
        library.create(self.root, self.course + "/Notes", "Lecture.md", "note", "[10:00] Review thermistors.")
        args = {"course": self.course, "query": "Thermistor"}
        with patch.object(webapp, "HTTPConnection") as model:
            self.assertNotIn("answer", self.api("study", ask=True, **args))
            self.server.local_ai = 8080
            self.server.model = "my-model"
            self.api("study", **args)
            model.assert_not_called()
            response = model.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"choices":[{"message":{"content":"Review them [1]."}}]}'
            result = self.api("study", ask=True, **args)
            self.assertEqual(result["answer"], "Review them [1].")
            self.assertEqual(model.call_args.args[:2], ("127.0.0.1", 8080))
            request = model.return_value.request.call_args.args
            self.assertEqual(request[:2], ("POST", "/v1/chat/completions"))
            self.assertEqual(json.loads(request[2])["model"], "my-model")
            self.assertIn("Review thermistors.", json.loads(request[2])["messages"][-1]["content"])
            response.status = 503
            fallback = self.api("study", ask=True, **args)
            self.assertIn("warning", fallback)
            self.assertEqual(fallback["passages"], result["passages"])
