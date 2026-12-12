import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from dogear import chat


SIGNED_IN = subprocess.CompletedProcess([], 0, b"Logged in using ChatGPT\n")


@patch("dogear.chat.shutil.which", return_value="/bin/codex")
@patch("dogear.chat.subprocess.run")
class CodexTests(unittest.TestCase):
    def test_only_prompt_on_stdin_with_restricted_cli(self, run, _which):
        run.side_effect = [SIGNED_IN, subprocess.CompletedProcess([], 0, b" Answer.\n")]
        payload = {"question": "Explain momentum", "history": [], "excerpts": []}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "unused", "CODEX_API_KEY": "unused"}):
            self.assertEqual(chat._codex(payload), "Answer.")
        check, request = run.call_args_list
        self.assertEqual(check.args[0][1:3], ["login", "status"])
        self.assertIn(chat._STORE, check.args[0])
        self.assertIn(chat._STORE, request.args[0])
        for call in (check, request):
            self.assertNotIn("OPENAI_API_KEY", call.kwargs["env"])
            self.assertNotIn("CODEX_API_KEY", call.kwargs["env"])
        command = request.args[0]
        self.assertEqual(command[-1], "-")
        self.assertNotIn(payload["question"], " ".join(command))
        self.assertEqual(json.loads(request.kwargs["input"]), payload)
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
        for flag in ("--ephemeral", "--ignore-user-config", "shell_tool", "apps", "hooks"):
            self.assertIn(flag, command)
        self.assertFalse(Path(request.kwargs["cwd"]).exists())

    def test_missing_cli_or_chatgpt_login(self, run, which):
        which.return_value = None
        with self.assertRaisesRegex(ValueError, "Install"):
            chat._codex({})
        run.assert_not_called()
        which.return_value = "/bin/codex"
        for status in (subprocess.CompletedProcess([], 1, b"Not logged in"),
                       subprocess.CompletedProcess([], 0, b"Logged in using an API key")):
            run.return_value = status
            with self.assertRaisesRegex(ValueError, "codex login"):
                chat._codex({})
            self.assertEqual(run.call_args.args[0][1:3], ["login", "status"])

    def test_safe_failure_messages(self, run, _which):
        for failure in [subprocess.CompletedProcess([], 1, b"private debug details"),
                        subprocess.CompletedProcess([], 0, b" "),
                        subprocess.TimeoutExpired("codex", 120), OSError("private file")]:
            run.side_effect = [SIGNED_IN, failure]
            with self.assertRaises(ValueError) as error:
                chat._codex({})
            self.assertNotIn("private", str(error.exception))
