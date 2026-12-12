from io import BytesIO
import json
from tempfile import TemporaryFile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from dogear.extract import extract


class ExtractionTests(unittest.TestCase):
    def archive(self, **files):
        stream = BytesIO()
        with ZipFile(stream, "w") as package:
            for name, content in files.items():
                package.writestr(name, content)
        stream.seek(0)
        return stream

    def test_slide_order_presenter_notes_and_missing_slide_text(self):
        order = ('<presentation xmlns:r="rel"><sldIdLst><sldId id="10" r:id="b"/>'
                 '<sldId id="11" r:id="a"/></sldIdLst></presentation>')
        slides = ('<Relationships><Relationship Id="a" Type="/slide" Target="slides/slide1.xml"/>'
                  '<Relationship Id="b" Type="/slide" Target="slides/slide2.xml"/></Relationships>')
        notes = ('<Relationships><Relationship Id="n" Type="/notesSlide" '
                 'Target="../notesSlides/notesSlide7.xml"/></Relationships>')
        stream = self.archive(**{
            "ppt/presentation.xml": order, "ppt/_rels/presentation.xml.rels": slides,
            "ppt/slides/slide1.xml": "<slide/>",
            "ppt/slides/slide2.xml": "<slide><p><t>Angular acceleration</t></p></slide>",
            "ppt/slides/_rels/slide2.xml.rels": notes,
            "ppt/notesSlides/notesSlide7.xml": "<notes><p><t>Skip problem 10</t></p></notes>",
        })
        rows, issues = extract(stream, "deck.PPTX")
        self.assertEqual(rows, [["slide 1", "Angular acceleration"], ["slide 1 · speaker notes", "Skip problem 10"]])
        self.assertIn("slide 2", issues[0])

    def test_office_paragraphs_and_runs(self):
        stream = self.archive(**{"word/document.xml": "<doc><p/><p><t>Therm</t><t>istor</t></p></doc>"})
        self.assertEqual(extract(stream, "lab.docx"), ([["paragraph 2", "Thermistor"]], []))
        stream = self.archive(**{"content.xml": "<doc><p>Magnetic <span>flux</span> density</p></doc>"})
        self.assertEqual(extract(stream, "notes.odt"), ([["paragraph 1", "Magnetic flux density"]], []))

    def test_transcripts_keep_times_and_multiple_turns(self):
        speech = {"segments": [{"start": 3760.5, "text": "Your motor speed will change."}]}
        rows, _ = extract(BytesIO(json.dumps(speech).encode()), "whisper.json")
        self.assertEqual(rows, [["01:02:40", "Your motor speed will change."]])
        srt = b"1\r\n00:00:06,000 --> 00:00:07,000\r\nPhase shift.\r\n\r\n2\r\n00:01:02,000 --> 00:01:03,000\r\nNext."
        self.assertEqual(extract(BytesIO(srt), "lecture.srt")[0],
                         [["00:00:06,000", "Phase shift."], ["00:01:02,000", "Next."]])
        remarks = b"Skip the bridge rectifier [[Transcripts/abc#^seg9|09:17]]\n"
        self.assertEqual(extract(BytesIO(remarks), "remarks.md")[0],
                         [["line 1 · 09:17", "Skip the bridge rectifier"]])

    def test_pdf_keeps_physical_page_numbers_and_overlaps_long_windows(self):
        with TemporaryFile() as stream, patch("dogear.extract.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stderr = b""
            run.return_value.stdout = b"Title\f\f" + b"words " * 71 + b"angular acceleration " + b"more " * 180 + b"\f"
            rows, issues = extract(stream, "book.pdf")
            self.assertIn("page 2", issues[0])
            self.assertTrue(any(at == "page 3" and "angular acceleration" in text for at, text in rows))
            self.assertEqual(rows[-1][0], "page 3")
            self.assertIs(run.call_args.kwargs["stdin"], stream)
            run.side_effect = FileNotFoundError()
            with self.assertRaisesRegex(ValueError, "pdftotext"):
                extract(stream, "book.pdf")
