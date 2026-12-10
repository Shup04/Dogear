import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import textwrap
import unittest

from dogear.moodle_client import (
    MoodleClient, MoodleConnectionError, MoodleLoginRequired, MoodleToolError, PROTOCOL,
)


# An executable fixture exercises real stdio framing and the connector lifecycle.
SERVER = """
import json, sys
def read():
    return json.loads(sys.stdin.readline())
def send(**fields):
    print(json.dumps(dict(jsonrpc="2.0", **fields)), flush=True)
init = read()
assert init["method"] == "initialize"
send(id=init["id"], result={"protocolVersion": VERSION, "capabilities": {"tools": {}}})
assert read()["method"] == "notifications/initialized"
for line in sys.stdin:
    request = json.loads(line)
    params = request["params"]
    name = params["name"]
    scenario = params["arguments"].get("site", "")
    if scenario == "timeout":
        continue
    if scenario == "eof":
        break
    if scenario == "invalid":
        print("INVALID secret-string", flush=True)
        continue
    if scenario == "mismatch":
        send(id=-12, result={})
        continue
    if scenario == "ping":
        send(method="notifications/progress", params={})
        send(id="ping-test", method="ping")
        assert read() == {"id":"ping-test", "jsonrpc":"2.0", "result":{}}
    err = scenario in ("failure", "expired", "sso")
    if scenario == "expired":
        value = "Moodle browser session ended. secret-string"
    elif scenario == "sso":
        value = "Complete sign-in in the browser window, then return to Moodle."
    elif err:
        value = "<html>https://example.test/?token=secret-string</html>"
    elif name == "moodle_browser_open":
        value = json.dumps({"snapshot":"secret-string"})
    else:
        value = json.dumps([{"name":"Dynamics", "id":32}])
    send(id=request["id"], result={"isError":err, "content":[{"type":"text", "text":value}]})
"""


class MoodleClientTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "connector with spaces"

    def connector(self, *, version=PROTOCOL, timeout=5):
        self.path.write_text(f"#!{sys.executable}\nVERSION = {json.dumps(version)}\n" + textwrap.dedent(SERVER))
        self.path.chmod(0o700)
        return MoodleClient(str(self.path), timeout=timeout)

    def test_handshake_notifications_and_allowed_tool_calls(self):
        with self.connector() as client:
            self.assertEqual(client.call("moodle_list_courses", {"site": "ping"}), [{"name":"Dynamics", "id":32}])
            with self.assertRaises(MoodleToolError):
                client.call("moodle_browser_action", {})
            with self.assertRaises(MoodleToolError):
                client.call("moodle_submit_assignment", {})

    def test_errors_are_classified_without_disclosing_server_text(self):
        with self.connector() as client:
            with self.assertRaises(MoodleLoginRequired) as auth:
                client.call("moodle_whoami", {"site": "expired"})
            with self.assertRaises(MoodleToolError) as denied:
                client.call("moodle_course_grades", {"site": "failure"})
            for exc in (auth.exception, denied.exception):
                self.assertNotIn("secret-string", str(exc))
                self.assertNotIn("https:", str(exc))
            self.assertIsNone(client.call("moodle_browser_open", {}))
            self.assertIsNone(client.call("moodle_browser_open", {"site": "sso"}))

    def test_protocol_and_process_failures(self):
        with self.assertRaisesRegex(MoodleConnectionError, "version"):
            with self.connector(version="unknown"):
                pass
        for scenario in ("invalid", "eof", "mismatch", "timeout"):
            with self.subTest(scenario=scenario), self.connector() as client:
                client.timeout = 0.15
                with self.assertRaises(MoodleConnectionError) as failure:
                    client.call("moodle_whoami", {"site": scenario})
                self.assertNotIn("secret-string", str(failure.exception))

    def test_missing_executable_reports_setup_error(self):
        with self.assertRaisesRegex(MoodleConnectionError, "Install"):
            with MoodleClient(str(self.path)):
                pass
