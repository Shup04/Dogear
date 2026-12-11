from pathlib import Path
import os
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dogear.archive_web import ArchiveRetryLater, ArchiveWeb
from dogear.moodle_client import MoodleLoginRequired


@unittest.skipUnless(shutil.which("node"), "requires Node.js")
class ArchiveWebTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.stage = Path(temp.name) / "staging"
        self.stage.mkdir(mode=0o700)
        dist = Path(temp.name)
        (dist / "package.json").write_text('{"type":"module"}')
        (dist / "store.js").write_text("""
            export async function resolveSite(url) { return {url, session:{cookie:'synthetic'}}; }
        """)
        (dist / "moodle.js").write_text("""
            let transport;
            export function setMoodleTransport(next) { transport = next; }
            export async function readSession({url, cookie}) {
                const response = await transport(new URL(url + '/user/preferences.php'), {headers:{Cookie:cookie}});
                return {userid: Number(await response.text())};
            }
        """)
        hook = dist / "fixture.mjs"
        hook.write_text("""
            let signedIn = true, sectionsRead = 0;
            globalThis.fetch = async (url, options) => {
                if (url.origin !== 'https://school.test') throw Error('external request');
                if (options.method !== 'GET' || options.headers.Cookie !== 'synthetic'
                    || options.redirect !== 'manual') throw Error('unexpected request');
                if (url.pathname.endsWith('/user/preferences.php')) {
                    if (!signedIn)
                        return Response.redirect('https://identity.test/tenant/authorize');
                    if (url.pathname.startsWith('/busy/'))
                        return new Response('busy', {status:503, headers:{'Retry-After':'8000'}});
                    return new Response('12');
                }
                if (url.pathname.startsWith('/pluginfile.php/')) {
                    const file = url.pathname.split('/').at(-1);
                    if (file === 'login.pdf')
                        return new Response('<html><title>Sign in to your account</title></html>',
                            {headers:{'Content-Type':'application/pdf'}});
                    if (file === 'challenge.pdf')
                        return Response.redirect('https://identity.test/adfs/ls/?SAMLRequest=secret');
                    if (file === 'missing.pdf')
                        return new Response('<!doctype html><body id="page-error">Missing file</body>',
                            {headers:{'Content-Type':'application/octet-stream', 'Content-Disposition':'inline; filename=error.html'}});
                    if (file === 'lesson.html')
                        return new Response('<html><title>Energy</title><p>Energy balances</p></html>',
                            {headers:{'Content-Type':'text/html'}});
                    if (options.headers['If-None-Match'] === '"sample"')
                        return new Response(null, {status:304});
                    return new Response('offline file', {headers:{
                        'Content-Type':'application/pdf',
                        'Content-Disposition':"attachment; filename*=UTF-8''Lab%201.pdf",
                        ETag:'"sample"'
                    }});
                }
                if (url.pathname.startsWith('/course/')) {
                    if (url.pathname === '/course/view.php' && url.search !== '?id=99&section=2')
                        throw Error('unexpected course URL');
                    if (options.headers['If-None-Match']) throw Error('used folder condition for section');
                    const course = url.search === '?id=101' ? 101 : 99;
                    return new Response('<body class="other course-' + course + '">Read ' + ++sectionsRead + '</body>',
                        {headers:{'Content-Type':'text/html'}});
                }
                switch (url.searchParams.get('id')) {
                    case '41':
                    case '42': return Response.redirect('https://school.test/course/section.php?id=80#section-2', 303);
                    case '43': return Response.redirect('https://school.test/course/view.php?id=99&section=2', 303);
                    case '44': return Response.redirect('https://school.test/course/view.php?id=66', 303);
                    case '45': return Response.redirect('https://school.test/course/section.php?id=101', 303);
                    case '46': return Response.redirect('https://school.test/course/view.php?id=99&edit=1', 303);
                    case '1': return Response.redirect('https://school.test/pluginfile.php/3/mod_resource/content/1/file.pdf');
                    case '2': return Response.redirect('https://outside.test/calendar?token=discard');
                    case '7': return Response.redirect('https://outside.test/lesson/ohms-law#intro');
                    case '8': return Response.redirect('https://outside.test/auth/token/discard');
                    case '9':
                        signedIn = false;
                        return Response.redirect('https://identity.test/tenant/authorize');
                    case '3': return new Response('busy', {status:429, headers:{'Retry-After':'90'}});
                    case '4': return Response.redirect('https://school.test/login/index.php');
                    case '5': return new Response('<body id="page-login-index">', {headers:{'Content-Type':'text/html'}});
                    default: return new Response('missing', {status:404});
                }
            };
        """)
        self.site = "https://school.test"
        self.enterContext(patch("dogear.archive_web._connector_dist", return_value=dist))
        self.enterContext(patch.dict(os.environ, {"NODE_OPTIONS": "--import=" + hook.as_uri()}))

    def test_stream_file_redirect_and_conditional_read(self):
        with ArchiveWeb(self.site, 12, self.stage) as web:
            result = web.get(self.site + "/mod/resource/view.php?id=1")
            self.assertEqual(result["path"].read_bytes(), b"offline file")
            self.assertEqual(result["path"].stat().st_mode & 0o777, 0o600)
            self.assertEqual(result["name"], "Lab 1.pdf")
            self.assertEqual(result["mime"], "application/pdf")
            result = web.get(result["url"], etag=result["etag"])
            self.assertEqual((result["status"], result["path"]), (304, None))

    def test_external_link_and_unsupported_requests_do_not_download(self):
        with ArchiveWeb(self.site, 12, self.stage) as web:
            external = web.get(self.site + "/mod/url/view.php?id=2")
            self.assertEqual(external["external_origin"], "https://outside.test")
            self.assertIsNone(external["path"])
            self.assertNotIn("discard", str(external))
            public = web.get(self.site + "/mod/url/view.php?id=7")
            self.assertEqual(public["external_url"], "https://outside.test/lesson/ohms-law")
            sensitive = web.get(self.site + "/mod/url/view.php?id=8")
            self.assertNotIn("discard", str(sensitive))
            for url in ["https://elsewhere.test/mod/resource/view.php?id=1",
                        self.site + "/mod/assign/view.php?id=4&action=submit",
                        self.site + "/mod/quiz/view.php?id=1",
                        self.site + "/pluginfile.php/3/mod_resource/content/f.pdf?token=hidden"]:
                with self.subTest(url=url), self.assertRaisesRegex(ValueError, "supported Moodle"):
                    web.get(url)
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_identity_expiration_and_backoff(self):
        with self.assertRaises(ArchiveRetryLater) as context, ArchiveWeb(self.site + "/busy", 12, self.stage):
            self.fail("temporarily unavailable")
        self.assertEqual((context.exception.status, context.exception.retry_after), (503, 8000))
        with self.assertRaises(MoodleLoginRequired), ArchiveWeb(self.site, 11, self.stage):
            self.fail("different account")
        with ArchiveWeb(self.site, 12, self.stage) as web:
            for query in ("4", "5"):
                with self.assertRaises(MoodleLoginRequired):
                    web.get(self.site + "/mod/page/view.php?id=" + query)
            with self.assertRaises(ArchiveRetryLater) as context:
                web.get(self.site + "/mod/page/view.php?id=3")
            self.assertEqual((context.exception.status, context.exception.retry_after), (429, 90))
            with self.assertRaises(ArchiveRetryLater):
                web.get(self.site + "/mod/page/view.php?id=1")
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_expired_session_does_not_become_an_external_bookmark(self):
        with ArchiveWeb(self.site, 12, self.stage) as web:
            with self.assertRaises(MoodleLoginRequired):
                web.get(self.site + "/mod/resource/view.php?id=9")
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_inline_folder_section_reuse_and_course_binding(self):
        folder = self.site + "/mod/folder/view.php?id="
        with ArchiveWeb(self.site, 12, self.stage) as web:
            for cmid in ("41", "42"):
                result = web.get(folder + cmid, course_id=99, etag='"folder"')
                self.assertTrue(result["inline_folder"])
                self.assertEqual(result["url"], self.site + "/course/section.php?id=80")
                self.assertIn("Read 1", result["path"].read_text())
                result["path"].unlink()
            direct = web.get(folder + "43", course_id=99)
            self.assertIn("Read 2", direct["path"].read_text())
            direct["path"].unlink()
            with self.assertRaises(ValueError):
                web.get(folder + "45", course_id=99)
            for cmid in ("44", "46"):
                result = web.get(folder + cmid, course_id=99)
                self.assertEqual((result["status"], result["path"]), (303, None))
            self.assertIsNone(web.get(folder + "41")["path"])
            for address in (self.site + "/course/section.php?id=80", self.site + "/mod/url/view.php?id=41"):
                with self.assertRaises(ValueError):
                    web.get(address, course_id=99)
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_attachment_challenges_and_html_payloads(self):
        prefix = self.site + "/pluginfile.php/3/mod_resource/content/1/"
        with ArchiveWeb(self.site, 12, self.stage) as web:
            for name in ("challenge.pdf", "login.pdf"):
                with self.subTest(name=name), self.assertRaises(MoodleLoginRequired):
                    web.get(prefix + name)
            error = web.get(prefix + "missing.pdf")
            self.assertEqual((error["status"], error["issue"], error["path"]), (200, "unexpected_html", None))
            self.assertEqual(list(self.stage.iterdir()), [])
            lesson = web.get(prefix + "lesson.html")
            self.assertIn("Energy balances", lesson["path"].read_text())
