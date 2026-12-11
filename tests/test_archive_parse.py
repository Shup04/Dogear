import unittest

from dogear.archive_parse import parse_activity, parse_inline_folder


SITE = 'https://campus.test/learn'


def view(kind, html):
    return parse_activity(html, f'{SITE}/mod/{kind}/view.php?id=31', kind)


class ActivityTest(unittest.TestCase):
    def test_student_assignment_with_attempt_status_full_online_text_and_attachments(self):
        files = SITE + '/pluginfile.php/99/'
        page = f'''<body id="page-mod-assign-view"><div class="activity-header"><h1>Lab &amp; journal</h1>
            <div id="intro"><p>Read pages 1–5.</p><img alt="Diagram" src="{files}mod_assign/intro/0/fig.svg">
            <a href="{files}mod_assign/introattachment/0/work%20sheet.pdf?forcedownload=1">Worksheet</a></div></div>
            <main><div class="submissionstatustable"><table><tr><th>Submission status</th><td>Submitted for grading</td></tr></table>
            <div class="summary_assignsubmission_onlinetext_27">250 words. Truncated…</div>
            <div hidden aria-hidden="true" class="hidefull full_assignsubmission_onlinetext_27"><p>My proof &lt; y.</p><p>The end.</p></div>
            <a href="{files}assignsubmission_file/submission_files/27/report.pdf">report.pdf</a></div>
            <div class="feedback"><p>Good work</p><a href="{files}assignfeedback_file/feedback_files/12/mark.pdf">Mark</a></div>
            <img src="{files}user/icon/theme/f1"><script>sesskey='sensitive'</script>
            <div class="gradingtable"><div class="submissionstatustable"><a href="{files}assignsubmission_file/submission_files/999/other.doc">Other student</a></div></div>
            <a href="{files}assignsubmission_file/submission_files/998/bad.doc">Extra link</a>
            </main></body>'''
        result = view('assign', page)
        self.assertTrue(result['recognized'])
        self.assertEqual(result['online_text'], 'My proof < y.\nThe end.')
        for phrase in ['Lab & journal', 'Read pages 1–5.', 'Submitted for grading', 'Good work']:
            self.assertIn(phrase, result['text'])
        for phrase in ['Other student', 'sensitive', 'Truncated']:
            self.assertNotIn(phrase, result['text'])
        self.assertEqual([(f['name'], f['role']) for f in result['files']], [
            ('fig.svg', 'resource'), ('work sheet.pdf', 'resource'), ('report.pdf', 'submission'), ('mark.pdf', 'feedback')])
        self.assertTrue(all('?' not in f['url'] for f in result['files']))

    def test_resource_wrappers_and_folder_tree(self):
        for kind in ('resource', 'folder', 'page'):
            with self.subTest(kind=kind):
                dest = f'../../pluginfile.php/99/mod_{kind}/content/3/week1/session.pdf'
                page = f'''<section id="region-main"><div role="main"><h2>Material</h2>
                    <object data="{dest}"><embed src="{dest}"/></object><iframe src="{dest}"></iframe>
                    <ul><li><a href="{dest}">Session</a></li></ul></div></section>'''
                result = view(kind, page)
                self.assertEqual(result['text'], 'Material\nSession')
                self.assertEqual(result['files'], [{'url': f'{SITE}/pluginfile.php/99/mod_{kind}/content/3/week1/session.pdf',
                                                    'name': 'session.pdf', 'role': 'resource'}])

    def test_skips_unsafe_links_and_hidden_chrome(self):
        page = '''<body><nav><a href="https://wrong.test">Other</a></nav><main>
            <a href="https://videos.test/physics">Tutorial</a><a href="https://evil.test/private?token=SECRETVALUE">External link</a>
            <a href="https://name:password@videos.test/media">Auth</a><div>sesskey=SECRETVALUE</div>
            <a href="/learn/pluginfile.php/55/mod_page/content/%2E%2E/escape">Unsafe path</a>
            <img src="/learn/pluginfile.php/55/theme_custom/logo/malicious.png">
            <a href="/outside/pluginfile.php/55/mod_page/content/0/demo.pdf">Other Moodle</a>
            <input value="SECRETVALUE"><script>SECRETVALUE</script><form>Form internals</form>
            <div class="modal">Private modal</div><div aria-hidden="true">UI panel</div></main></body>'''
        result = view('page', page)
        self.assertEqual(result['external'], ['https://videos.test/physics'])
        self.assertEqual(result['files'], [])
        self.assertNotIn('SECRETVALUE', str(result))
        for phrase in ['Private modal', 'UI panel', 'Form internals']:
            self.assertNotIn(phrase, result['text'])

    def test_login_error_grader_and_empty_views(self):
        for html in [
            '<body id="page-login-index"><main>Log in</main></body>',
            '<section role="main"><div class="errormessage">Exception</div></section>',
            '<main><form id="login">Username</form></main>',
            '<body id="page-mod-assign-grader"><main>Grading table</main></body>',
            '<html>Plain response</html>',
        ]:
            with self.subTest(html=html):
                result = view('assign', html)
                self.assertFalse(result['recognized'])
                self.assertTrue(result['warnings'])
                self.assertFalse(result['text'])
        result = parse_activity('<main>Grader page</main>', SITE + '/mod/assign/view.php?id=31&userid=73', 'assign')
        self.assertFalse(result['recognized'])
        for html, empty in [('<main></main>', True), ('<main><div class="submissionstatustable">No submission yet</div></main>', False)]:
            with self.subTest(html=html):
                result = view('assign', html)
                self.assertTrue(result['recognized'])
                self.assertEqual(bool(result['warnings']), empty)

    def test_short_submission_summary_and_history(self):
        page = '''<main><div class="submissionstatustable"><div class="summary_assignsubmission_onlinetext_11">My final answer</div></div>
            <div class="attempthistory"><div class="summary_assignsubmission_onlinetext_3">My draft</div></div></main>'''
        self.assertEqual(view('assign', page)['online_text'], 'My final answer\n\nMy draft')

    def test_preview_with_missing_full_text_and_preformatted_work(self):
        page = '''<main><div class="submissionstatustable"><div class="summary_assignsubmission_onlinetext_3">
            <a class="expandsummaryicon expand_assignsubmission_onlinetext_3" href="">Expand</a>
            400 words. My paper…</div></div></main>'''
        result = view('assign', page)
        self.assertFalse(result['online_text'])
        self.assertIn('preview', ' '.join(result['warnings']))
        page = '''<main><div class="submissionstatustable"><div class="summary_assignsubmission_onlinetext_3">
            <pre>if total &lt; 2:\n    total += 3\n\nprint(total)</pre></div></div></main>'''
        self.assertEqual(view('assign', page)['online_text'], 'if total < 2:\n    total += 3\n\nprint(total)')

    def test_course_subdirectory_resource_frame(self):
        page = '<frameset><frame src="../../pluginfile.php/7/mod_resource/content/2/Week%201.pdf"></frameset>'
        url = SITE + '/mod/resource/view.php?forceview=1&id=123'
        result = parse_activity(page, url, 'resource')
        self.assertTrue(result['recognized'])
        self.assertEqual(result['files'][0]['name'], 'Week 1.pdf')

    def test_external_embeds_and_media_are_bookmarks_without_credentials(self):
        page = '''<main>
            <iframe src="https://www.youtube-nocookie.com/embed/aa_bb-12345?feature=oembed&amp;rel=0"></iframe>
            <object data="https://media.example/public/lecture.pdf"></object>
            <video><source src="https://media.example/lesson.mp4">
                <track src="https://media.example/lesson.en.vtt"></video>
            <audio src="https://media.example/discussion.ogg"></audio>
            <a href="https://www.youtube.com/watch?v=aa_bb-12345">Video</a>
            <embed src="https://media.example/handout.pdf?token=private">
            <iframe width="1" height="1" src="https://tracking.example/one"></iframe>
            <img src="https://tracking.example/one.gif">
            <div hidden><iframe src="https://tracking.example/two"></iframe></div>
            <iframe src="https://youtube.com/embed/aa_bb-12345?access_token=private"></iframe>
            <picture><source src="https://tracking.example/header.webp"></picture>
            </main>'''
        result = view('page', page)
        self.assertEqual(result['files'], [])
        self.assertEqual(result['external'], ['https://www.youtube.com/watch?v=aa_bb-12345',
                         'https://media.example/public/lecture.pdf', 'https://media.example/lesson.mp4',
                         'https://media.example/lesson.en.vtt', 'https://media.example/discussion.ogg'])

    def test_url_frameset_bookmarks_external_target(self):
        page = '<frameset><frame src="https://university.test/public-slides"></frameset>'
        self.assertEqual(view('url', page)['external'], ['https://university.test/public-slides'])

    def test_url_launch_safe_course_and_enrollment_bookmarks(self):
        page = '''<main><a href="../../course/view.php?id=100">Unrelated link</a>
            <div class="urlworkaround">Click <a href="../../enrol/index.php?id=9">here</a> to open the course.
            <a href="../../course/view.php?id=7#week-1">Course</a>
            <a href="../../enrol/index.php?id=7&amp;sesskey=PRIVATE">Login</a>
            <a href="../../user/edit.php?id=7">Other</a><a href="../quiz/view.php?id=98">Quiz</a></div></main>'''
        result = view('url', page)
        self.assertEqual(result['external'], [SITE + '/enrol/index.php?id=9', SITE + '/course/view.php?id=7'])
        self.assertFalse(result['files'])
        self.assertFalse(result['restricted_origins'])
        self.assertNotIn('PRIVATE', str(result))

    def test_url_launch_youtube_playback_time_and_utm(self):
        page = '''<main class="urlworkaround"><a href="https://www.youtube.com/watch?t=3m4s&amp;v=aa_bb-12345">Video</a>
            <a href="ttps://youtu.be/aa_bb-12345?t=94">Video again</a>
            <a href="https://university.test/readings?utm_source=tracking&amp;utm_campaign=private">Readings</a>
            <a href="https://youtu.be/aa_bb-12345?t=bad">Invalid timestamp</a>
            <a href="ttps://university.test/path">Unknown scheme</a></main>'''
        result = view('url', page)
        self.assertEqual(result['external'], ['https://www.youtube.com/watch?v=aa_bb-12345&t=3m4s',
                         'https://www.youtube.com/watch?v=aa_bb-12345&t=94', 'https://university.test/readings'])
        self.assertEqual(result['restricted_origins'], ['https://youtu.be'])

    def test_url_launch_private_target_keeps_only_origin(self):
        page = '''<main><a href="https://other.test/login?token=OUTSIDE">Unrelated</a><div class="urlworkaround">
            <a href="https://files.test:8443/private/PRIVATE?e=SECRET">Open</a>
            <a href="https://files.test:8443/private?email_id=PERSON">Open</a></div></main>'''
        result = view('url', page)
        self.assertEqual(result['restricted_origins'], ['https://files.test:8443'])
        self.assertFalse(result['external'])
        for private in ('PRIVATE', 'SECRET', 'OUTSIDE', 'PERSON'):
            self.assertNotIn(private, str(result))
        bare = '<main>Click <a href="https://protected.test/private?ref=PRIVATE">here</a> to open the resource.</main>'
        self.assertEqual(view('url', bare)['restricted_origins'], ['https://protected.test'])
        self.assertFalse(view('page', bare)['restricted_origins'])
        hints = '<main><a href="https://protected.test/private?ref=PRIVATE">Suggested reading</a></main>'
        self.assertFalse(view('url', hints)['restricted_origins'])

    def test_inline_folder_only_from_verified_course_and_target_module(self):
        url = SITE + '/course/section.php?id=9'
        prefix = '../pluginfile.php/99/mod_folder/content/0/'
        page = f'''<body id="page-course-section" class="course-17"><nav><li id="module-23">
            <a href="{prefix}nav.pdf">Navigation</a></li></nav><main><h1>Course title</h1>
            <li id="module-12" class="activity modtype_folder"><a href="{prefix}sibling.pdf">Sibling</a></li>
            <li id="module-23" class="activity modtype_folder" data-for="cmitem" data-id="23"><h3>Study notes</h3>
              <div id="folder_tree0"><a href="{prefix}week1/study.pdf">Lecture notes</a></div>
              <img src="../pluginfile.php/99/user/icon/theme/f1">
              <a href="../pluginfile.php/99/assignsubmission_file/submission_files/123/report.pdf">Submission</a>
            </li><li data-for="cmitem" data-id="50"><a href="{prefix}neighbor.pdf">Neighbor</a></li>
            </main></body>'''
        result = parse_inline_folder(page, url, 23, course_id=17)
        self.assertTrue(result['recognized'])
        self.assertFalse(result['warnings'])
        self.assertEqual(result['files'], [{'url': SITE + '/pluginfile.php/99/mod_folder/content/0/week1/study.pdf',
                                            'name': 'study.pdf', 'role': 'resource'}])
        self.assertIn('Study notes', result['text'])
        for name in ['Course title', 'Sibling', 'Neighbor', 'Navigation']:
            self.assertNotIn(name, result['text'])
        for wrong in [None, 8]:
            result = parse_inline_folder(page, url, 23, course_id=wrong)
            self.assertFalse(result['recognized'])
            self.assertFalse(result['files'])

    def test_inline_folder_absent_unrendered_and_empty(self):
        url = SITE + '/course/view.php?id=17&section=3'
        for case, body, recognized, issue in [
            ('absent', '<li id="module-81">Neighbor</li>', False, 'not visible'),
            ('wrong type', '<li id="module-23" class="modtype_assign">Homework</li>', False, 'not visible'),
            ('missing tree', '<li class="activity-item" data-modtype="folder" data-cmid="23">Downloads</li>',
             True, 'did not render'),
            ('empty tree', '<li data-for="cmitem" data-id="23"><div class="foldertree"></div></li>',
             True, 'empty'),
        ]:
            with self.subTest(case=case):
                result = parse_inline_folder(f'<main>{body}</main>', url, 23, course_id=17)
                self.assertEqual(result['recognized'], recognized)
                self.assertIn(issue, ' '.join(result['warnings']))
                self.assertFalse(result['files'])
        self.assertFalse(parse_inline_folder('<main></main>', url, 23, course_id=8)['recognized'])
