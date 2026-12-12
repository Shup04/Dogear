from io import BytesIO
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from dogear.webapp import _preview


def _document():
    """An original, one-paragraph ODT, generated entirely in memory."""
    document = BytesIO()
    with ZipFile(document, "w") as package:
        package.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        package.writestr("content.xml", """
            <office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
              xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2">
              <office:body><office:text><text:p>Workshop notes on pendulums.</text:p></office:text></office:body>
            </office:document-content>""")
        package.writestr("META-INF/manifest.xml", """
            <manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">
              <manifest:file-entry manifest:media-type="application/vnd.oasis.opendocument.text" manifest:full-path="/"/>
              <manifest:file-entry manifest:media-type="text/xml" manifest:full-path="content.xml"/>
            </manifest:manifest>""")
    document.seek(0)
    return document


class OfficeTests(unittest.TestCase):
    def test_converter_sandbox_receives_only_runtime_and_temporary_materials(self):
        def run(command, **options):
            self.assertEqual(command[0], "/usr/bin/bwrap")
            self.assertIn("--unshare-all", command)
            self.assertIn("--disable-userns", command)
            self.assertIn("--die-with-parent", command)
            self.assertNotIn("--share-net", command)
            self.assertNotIn("/", command)
            self.assertNotIn("/home", command)
            self.assertEqual(set(options["env"]), {"PATH", "HOME", "LANG"})
            self.assertEqual(options["env"]["HOME"], "/tmp")
            self.assertTrue(options["check"])
            self.assertEqual(command.count("--bind"), 1)
            source = Path(command[command.index("--ro-bind") + 1])
            self.assertEqual(source.read_bytes(), b"slides")
            self.output = Path(command[command.index("--bind") + 1])
            self.assertEqual(list(self.output.iterdir()), [])
            (self.output / "material.pdf").write_bytes(b"%PDF-example")

        with patch("dogear.webapp.subprocess.run", side_effect=run):
            with _preview(BytesIO(b"slides"), ".pptx") as pdf:
                self.assertEqual(pdf.read(), b"%PDF-example")
        self.assertFalse(self.output.exists())

    def test_converter_never_falls_back_to_unsandboxed_execution(self):
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("bwrap", 75),
                      subprocess.CalledProcessError(1, "bwrap")):
            with self.subTest(error=error), patch("dogear.webapp.subprocess.run", side_effect=error) as run:
                with self.assertRaisesRegex(ValueError, "Bubblewrap"), _preview(_document(), ".odt"):
                    self.fail("Unexpected successful preview")
                run.assert_called_once()
        with patch("dogear.webapp.subprocess.run") as run:
            with self.assertRaises(ValueError), _preview(_document(), "../document"):
                self.fail("Unexpected successful preview")
            run.assert_not_called()

    def test_untrusted_converter_output_must_be_a_regular_pdf(self):
        for kind in ("missing", "symlink", "text"):
            def run(command, **options):
                pdf = Path(command[command.index("--bind") + 1]) / "material.pdf"
                if kind == "symlink":
                    other = pdf.parent.parent / "private.pdf"
                    other.write_bytes(b"%PDF-test")
                    pdf.symlink_to(other)
                if kind == "text":
                    pdf.write_bytes(b"Unexpected file")

            with self.subTest(kind=kind), patch("dogear.webapp.subprocess.run", side_effect=run):
                with self.assertRaises(ValueError), _preview(_document(), ".odt"):
                    self.fail("Unexpected successful preview")

    @unittest.skipUnless(Path("/usr/bin/bwrap").is_file() and Path("/usr/bin/libreoffice").is_file(),
                         "Optional Bubblewrap or LibreOffice missing")
    def test_real_isolated_odt_preview(self):
        probe = subprocess.run(["/usr/bin/bwrap", "--unshare-user", "--unshare-all", "--disable-userns",
                                "--ro-bind", "/usr", "/usr", "--ro-bind", "/lib", "/lib",
                                "--ro-bind-try", "/lib64", "/lib64", "--", "/usr/bin/true"],
                               timeout=10, capture_output=True)
        if probe.returncode:
            self.skipTest("User or network namespaces unavailable on this host")
        with _preview(_document(), ".odt") as pdf:
            content = pdf.read()
        self.assertTrue(content.startswith(b"%PDF-"))
        self.assertTrue(content.rstrip().endswith(b"%%EOF"))
        self.assertGreater(len(content), 1000)
