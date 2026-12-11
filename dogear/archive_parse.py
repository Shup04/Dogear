"""Extract offline reading material from the student's ordinary Moodle activity view."""

from dataclasses import dataclass, replace
from html.parser import HTMLParser
from itertools import groupby
from operator import itemgetter
import re
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit, urlunsplit


_RESOURCE_AREAS = {
    'assign': {'intro', 'introattachment', 'activity', 'activityattachment'},
    'folder': {'intro', 'content'},
    'page': {'intro', 'content'},
    'resource': {'intro', 'content'},
    'url': {'intro'},
}
_PRIVATE_AREAS = {
    ('assignsubmission_file', 'submission_files'): 'submission',
    ('assignsubmission_onlinetext', 'submissions_onlinetext'): 'submission',
    ('assignfeedback_file', 'feedback_files'): 'feedback',
    ('assignfeedback_comments', 'feedback'): 'feedback',
    ('assignfeedback_editpdf', 'download'): 'feedback',
}
_VOID = set('area base br col embed frame hr img input link meta param source track wbr'.split())
_BLOCK = set('article blockquote br caption dd div dl dt figcaption h1 h2 h3 h4 h5 h6 hr li ol p pre section tr ul'.split())
_IGNORE_TAGS = set('aside button canvas footer form head nav noscript option script select style template textarea'.split())
_IGNORE_CLASSES = {
    'accesshide', 'activity-navigation', 'commands', 'drawer', 'dropdown-menu', 'gradingtable',
    'expandsummaryicon', 'gradingsummarytable', 'initialbar', 'modal', 'pagination', 'popover-region', 'sr-only',
    'tertiary-navigation', 'userpicture', 'usersummary', 'visually-hidden',
}
_STATUS = {'submissionstatustable', 'attempthistory'}
_FEEDBACK = {'feedback', 'feedbacktable'}
_ONLINE = re.compile(r'(summary|full)_assignsubmission_onlinetext_(\d+)')
_CREDENTIAL = re.compile(r'\b(?:ws_?token|access_token|refresh_token|auth_?token|token|sesskey|MoodleSession|password)\s*[:=]\s*[^\s&<>]+', re.I)
_SENSITIVE_PATH = re.compile(r'(?:^|/)(?:admin|auth|login|logout|token|token(?:pluginfile)?\.php|user|oauth2?)(?:/|$)', re.I)
_YOUTUBE = {'www.youtube.com', 'youtube.com', 'm.youtube.com'}
_YOUTUBE_EMBED = _YOUTUBE | {'www.youtube-nocookie.com', 'youtube-nocookie.com'}
_PLAYER_FLAGS = {'autoplay', 'controls', 'rel', 'playsinline', 'enablejsapi', 'modestbranding',
                 'showinfo', 'fs', 'cc_load_policy', 'loop', 'mute', 'start', 'end'}
_UTM = {'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content', 'utm_id'}


def _timed_video(url):
    """Canonicalize only an identifiable public YouTube video and playback time."""
    host = (url.hostname or '').lower()
    if host not in _YOUTUBE | {'youtu.be'} or url.scheme not in ('http', 'https'):
        return None
    try:
        pairs = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return None
    params = dict(pairs)
    if len(params) != len(pairs):
        return None
    if host == 'youtu.be':
        video = url.path.removeprefix('/')
    elif url.path == '/watch':
        video = params.pop('v', '')
    else:
        return None
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video) or set(params) - {'t'}:
        return None
    dest = f'https://www.youtube.com/watch?v={video}'
    if 't' in params:
        timestamp = params['t']
        if not re.fullmatch(r'(?:\d{1,7}s?|(?=\d)(?:\d{1,3}h)?(?:\d{1,3}m)?(?:\d{1,3}s)?)', timestamp, re.ASCII):
            return None
        dest += '&t=' + timestamp
    return dest


def _origin(url):
    """Expose only the site hosting a protected launch target."""
    if url.scheme not in ('http', 'https') or not re.fullmatch(r'[a-zA-Z0-9.-]+', url.hostname or ''):
        return None
    port = url.port
    suffix = f':{port}' if port is not None and port != (443 if url.scheme == 'https' else 80) else ''
    return f'{url.scheme}://{url.hostname}{suffix}'


def _url_bookmark(url):
    if url.username is not None or url.password is not None:
        return None
    if dest := _timed_video(url):
        return dest
    if url.query:
        try:
            params = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True)
        except ValueError:
            return None
        if params and all(k in _UTM for k, _ in params):
            url = url._replace(query='')
    return _external(url)


def _external(url):
    # Bookmark public pages only. A signed URL can grant access to private material.
    if (url.scheme not in ('http', 'https') or not url.hostname or url.username is not None
            or url.password is not None or _SENSITIVE_PATH.search(unquote(url.path))
            or _CREDENTIAL.search(unquote(url.path))):
        return None
    video = re.fullmatch(r'/embed/([A-Za-z0-9_-]{11})/?', url.path)
    if url.hostname.lower() in _YOUTUBE_EMBED and video:
        # Save the video itself. Presentation settings need not accompany the bookmark.
        try:
            options = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True)
        except ValueError:
            return None
        if all((key == 'feature' and value == 'oembed')
               or (key in _PLAYER_FLAGS and re.fullmatch(r'[0-9]{1,8}', value)) for key, value in options):
            return f'https://www.youtube.com/watch?v={video[1]}'
        return None
    if url.query:
        # Public media identifiers are useful and have a well-defined format.
        if (url.hostname.lower() not in _YOUTUBE or url.path != '/watch'
                or not re.fullmatch(r'v=[A-Za-z0-9_-]{11}', url.query)):
            return None
    return urlunsplit(url._replace(fragment=''))


def _clean_text(value):
    def plain_url(match):
        try:
            return _external(urlsplit(match[0])) or '[link]'
        except ValueError:
            return '[link]'

    value = re.sub(r'https?://[^\s<>]+', plain_url, value, flags=re.I)
    value = re.sub(r'(?<![a-z])ttps://[^\s<>]+', '[link]', value, flags=re.I)
    value = _CREDENTIAL.sub('[redacted]', value)
    return ''.join(c if c.isprintable() or c in '\n\t' else ' ' for c in value)


def _format(chunks):
    # Block boundaries and <br> were recorded as newlines, independent of HTML indentation.
    sections = []
    for pre, group in groupby(chunks, key=itemgetter(0)):
        text = _clean_text(''.join(chunk for _, chunk in group))
        if pre:
            # Code and worked solutions can depend on indentation.
            text = text.strip('\n')
        else:
            text = '\n'.join(line.strip() for line in text.splitlines() if line.strip())
        if text:
            sections.append(text)
    return '\n'.join(sections)


@dataclass
class _Region:
    tag: str = ''
    ignored: bool = False
    main: bool = False
    student: bool = False
    feedback: bool = False
    online: tuple | None = None
    pre: bool = False
    media: bool = False
    course_main: bool = False
    launch: bool = False


class _Activity(HTMLParser):
    def __init__(self, url, kind, prefix):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.kind = kind
        self.prefix = prefix
        self.stack = [_Region()]
        self.has_main = False
        self.error = False
        self.chunks = []
        self.online_chunks = {}
        self.truncated = set()
        self.files = {}
        self.external = {}
        self.restricted_origins = {}
        self.possible_launches = {}

    def _scope(self, region, tag, attrs, ident, classes):
        header = bool(classes & {'activity-header', 'page-header-headings'}) or attrs.get('data-for') == 'page-activity-header'
        main = attrs.get('role') == 'main' or tag == 'main' or ident == 'region-main'
        # Legacy URL/resource activities may contain only a frameset with their target.
        frames = tag == 'frameset' and self.kind in ('url', 'resource')
        region.main |= main or header or frames
        self.has_main |= main or frames
        region.launch |= self.kind == 'url' and region.main and (
            frames or bool(classes & {'urlworkaround', 'url-workaround', 'urlcontent', 'resourcecontent'})
            or ident in ('urlworkaround', 'resourceobject'))

    def _append(self, region, value):
        if region.main and not region.ignored:
            chunks = self.chunks if region.online is None else self.online_chunks.setdefault(region.online, [])
            chunks.append((region.pre, value))

    def _launch_link(self, region, address, *, restricted):
        if self.kind != 'url' or not address:
            return
        if region.launch:
            (self.restricted_origins if restricted else self.external)[address] = None
        else:
            # Some themes omit the workaround wrapper but retain Moodle's single-link launch prompt.
            self.possible_launches[restricted, address] = None

    def _link(self, raw, region, bookmark):
        if not raw or not raw.isprintable() or '\\' in raw:
            return
        try:
            if self.kind == 'url' and bookmark and raw.startswith('ttps://youtu.be/'):
                fixed = 'h' + raw
                if not _timed_video(urlsplit(fixed)):
                    return
                raw = fixed
            link = urlsplit(urljoin(self.url.geturl(), raw))
            if link.username is not None or link.password is not None:
                if bookmark and self.kind == 'url':
                    self._launch_link(region, _origin(link), restricted=True)
                return
            if (link.scheme, link.netloc.lower()) != (self.url.scheme, self.url.netloc.lower()):
                if bookmark:
                    external = _url_bookmark(link) if self.kind == 'url' else _external(link)
                    if external:
                        self.external[external] = None
                    elif self.kind == 'url':
                        self._launch_link(region, _origin(link), restricted=True)
                return
        except ValueError:
            return
        path = unquote(link.path)
        if (not path.startswith(self.prefix) or not path.isprintable() or '\\' in path or _CREDENTIAL.search(path)
                or re.search(r'%[\da-f]{2}', path, re.I) or any(part in ('.', '..') for part in path.split('/'))):
            return
        if (self.kind == 'url' and bookmark and path[len(self.prefix):] in ('course/view.php', 'enrol/index.php')
                and re.fullmatch(r'id=[1-9]\d{0,15}', link.query)):
            self._launch_link(region, urlunsplit(link._replace(fragment='')), restricted=False)
            return
        match = re.fullmatch(r'(?:webservice/)?pluginfile\.php/\d+/([a-z_]+)/([a-z_]+)/(.+)', path[len(self.prefix):])
        if not match or path.endswith('/'):
            return
        component, area, _ = match.groups()
        if component == 'mod_' + self.kind and area in _RESOURCE_AREAS[self.kind]:
            role = 'resource'
        elif self.kind == 'assign' and (role := _PRIVATE_AREAS.get((component, area))):
            if role == 'submission' and not region.student or role == 'feedback' and not region.feedback:
                return
        else:
            return
        address = urlunsplit(link._replace(query='', fragment=''))
        self.files.setdefault(address, {'url': address, 'name': path.rsplit('/', 1)[-1], 'role': role})

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        ident = a.get('id') or ''
        classes = set((a.get('class') or '').split())
        if tag == 'body' and (ident.startswith(('page-login-', 'page-error', 'page-auth-'))
                or ident.startswith('page-mod-') and ident != f'page-mod-{self.kind}-view'
                or 'notloggedin' in classes):
            self.error = True
        if ('errormessage' in classes or ident in {'login', 'loginform'} and tag == 'form'
                or tag == 'input' and (a.get('type') or '').lower() == 'password'
                or a.get('data-rel') == 'fatalerror'):
            self.error = True
        role = a.get('role')
        region = replace(self.stack[-1], tag=tag)
        # Moodle can initially hide the student's full submission behind a preview.
        full_online = region.student and any(t.startswith('full_assignsubmission_onlinetext_')
                                              and _ONLINE.fullmatch(t) for t in classes)
        if region.online and region.online[1] == 'summary' and 'expandsummaryicon' in classes:
            self.truncated.add(region.online[0])
        region.ignored |= (tag in _IGNORE_TAGS or bool(classes & _IGNORE_CLASSES)
                           or role in ('navigation', 'dialog', 'complementary')
                           or ident in ('nav-drawer', 'page-footer')
                           or (a.get('aria-hidden') == 'true' or 'hidden' in a) and not full_online)
        if not region.ignored:
            self._scope(region, tag, a, ident, classes)
            region.student |= bool(classes & _STATUS)
            region.feedback |= bool(classes & (_FEEDBACK | {'attempthistory'}))
            region.pre |= tag == 'pre'
            region.media |= tag in ('audio', 'video')
            if region.student:
                for token in classes:
                    if match := _ONLINE.fullmatch(token):
                        region.online = (match[2], match[1])
                        break
            if region.main:
                if tag in _BLOCK:
                    self._append(region, '\n')
                elif tag in ('td', 'th'):
                    self._append(region, '  ')
                attribute = {'a': 'href', 'object': 'data', 'embed': 'src', 'img': 'src', 'iframe': 'src',
                             'frame': 'src', 'video': 'src', 'audio': 'src', 'source': 'src', 'track': 'src'}.get(tag)
                if attribute:
                    bookmark = (tag in ('a', 'audio', 'video', 'frame', 'iframe', 'object', 'embed')
                                or tag in ('source', 'track') and region.media)
                    if a.get('width') in ('0', '1') or a.get('height') in ('0', '1'):
                        bookmark = False
                    self._link(a.get(attribute), region, bookmark)
                if tag == 'img' and a.get('alt') and not classes & {'icon', 'activityicon'}:
                    self._append(region, a['alt'])
        if tag not in _VOID:
            self.stack.append(region)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                if tag in _BLOCK:
                    self._append(self.stack[i], '\n')
                del self.stack[i:]
                return

    def handle_data(self, data):
        region = self.stack[-1]
        self._append(region, data if region.pre else re.sub(r'\s+', ' ', data))


class _InlineFolder(_Activity):
    """Limit extraction from a course document to one Moodle activity card."""

    def __init__(self, address, prefix, cmid, course_id):
        super().__init__(address, 'folder', prefix)
        self.cmid = str(cmid)
        self.course_id = str(course_id)
        self.course_checked = False
        self.tree = False

    def _scope(self, region, tag, attrs, ident, classes):
        if tag == 'body':
            course_classes = {c for c in classes if re.fullmatch(r'course-\d+', c)}
            if course_classes:
                self.course_checked = course_classes == {f'course-{self.course_id}'}
                self.error |= not self.course_checked
        region.course_main |= tag == 'main' or ident == 'region-main' or attrs.get('role') == 'main'
        if not region.course_main:
            return
        module = re.fullmatch(r'module-(\d+)', ident)
        cmid = module[1] if module else None
        if not cmid and attrs.get('data-for') == 'cmitem':
            cmid = attrs.get('data-id') or attrs.get('data-cmid')
        if not cmid and ('activity' in classes or 'activity-item' in classes):
            cmid = attrs.get('data-cmid')
        if cmid is not None:
            types = {c[8:] for c in classes if c.startswith('modtype_')}
            if t := attrs.get('data-modtype'):
                types.add(t.removeprefix('mod_'))
            region.main = cmid == self.cmid and (not types or types == {'folder'})
            self.has_main |= region.main
        if region.main and (classes & {'foldertree', 'filemanager'} or ident.startswith(('folder_tree', 'foldertree'))):
            self.tree = True


def _result(warning=None):
    return {'text': '', 'online_text': '', 'files': [], 'external': [], 'restricted_origins': [], 'recognized': False,
            'warnings': [warning] if warning else []}


def parse_activity(html: str, url: str, kind: str) -> dict:
    """Read one ordinary Moodle activity. Never return HTML or session-bearing URLs."""
    try:
        address = urlsplit(url)
        params = parse_qsl(address.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return _result('Invalid Moodle activity address.')
    suffix = f'mod/{kind}/view.php'
    ids = [value for key, value in params if key == 'id']
    if (kind not in _RESOURCE_AREAS or address.scheme != 'https' or not address.hostname
            or address.username is not None or not address.path.endswith('/' + suffix)
            or len(ids) != 1 or not re.fullmatch(r'[1-9]\d*', ids[0])
            or any(key != 'id' and (key not in ('redirect', 'forceview') or value not in ('0', '1'))
                   for key, value in params)):
        return _result('Unsupported student activity address.')
    page = _Activity(address, kind, address.path[:-len(suffix)])
    return _extract(page, html)


def parse_inline_folder(html: str, course_url: str, cmid: int, *, course_id: int | None = None) -> dict:
    """Read only the requested folder after Moodle redirects to its course or section."""
    try:
        address = urlsplit(course_url)
        params = parse_qsl(address.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return _result('Invalid inline folder address.')
    route = re.fullmatch(r'(.*/)course/(view|section)\.php', address.path)
    ids = [value for key, value in params if key == 'id']
    if (address.scheme != 'https' or not address.hostname or address.username is not None or not route
            or type(cmid) is not int or cmid < 1 or len(ids) != 1 or not re.fullmatch(r'[1-9]\d*', ids[0])
            or any(k not in ('id', 'section', 'sectionid') or not re.fullmatch(r'\d+', v) for k, v in params)):
        return _result('Unsupported inline folder address.')
    section = route[2] == 'section'
    if course_id is None and not section:
        course_id = int(ids[0])
    if type(course_id) is not int or course_id < 1 or not section and ids[0] != str(course_id):
        return _result('The inline folder course could not be verified.')
    page = _InlineFolder(address, route[1], cmid, course_id)
    result = _extract(page, html)
    if (section and not page.course_checked) or page.error:
        return _result('The inline folder course could not be verified.')
    if not page.has_main:
        return _result('The requested folder was not visible on this course page.')
    if result['recognized'] and not any('/mod_folder/content/' in f['url'] for f in result['files']):
        result['warnings'].append('The inline folder file tree was empty.' if page.tree
                                  else 'Moodle did not render the inline folder file tree.')
    return result


def _extract(page, html):
    result = _result()
    try:
        page.feed(html)
        page.close()
    except (AssertionError, ValueError):
        # HTMLParser raises on malformed marked sections or invalid entity numbers.
        result['warnings'].append('Moodle returned unreadable activity markup.')
        return result
    if page.error or not page.has_main:
        result['warnings'].append('Moodle returned a login, error, or unrecognized activity page.')
        return result
    online = []
    for (attempt, size), chunks in page.online_chunks.items():
        if size == 'summary':
            if (attempt, 'full') in page.online_chunks:
                continue
            if attempt in page.truncated:
                result['warnings'].append('The online submission was available only as a shortened preview.')
                continue
        value = _format(chunks)
        if value:
            online.append(value)
    text = _format(page.chunks)
    if (len(page.possible_launches) == 1 and not (page.external or page.restricted_origins)
            and re.search(r'\bclick\b[^\n]{0,300}\bto open\b', text, re.I)):
        restricted, address = next(iter(page.possible_launches))
        (page.restricted_origins if restricted else page.external)[address] = None
    result.update(text=text, online_text='\n\n'.join(online), files=list(page.files.values()),
                  external=list(page.external), restricted_origins=list(page.restricted_origins), recognized=True)
    if result['online_text']:
        result['text'] += '\n\nOnline submission\n' + result['online_text']
    if not any((result['text'], result['files'], result['external'], result['restricted_origins'])):
        result['warnings'].append('No offline content was visible in this activity.')
    return result
