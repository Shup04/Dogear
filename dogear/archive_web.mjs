// Read-only Moodle material downloads. Authentication stays in this subprocess.
import { randomUUID } from 'node:crypto';
import { link, open, statfs, unlink } from 'node:fs/promises';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { setTimeout as sleep } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';

const reserve = 1024 ** 3;
const step = 16 * 1024 ** 2;
const sectionLimit = 32 * 1024 ** 2;
const materials = /^(?:mod\/(?:resource|assign|folder|page|url)\/view\.php)$/;
const attachments = /^(?:webservice\/)?pluginfile\.php\/[1-9]\d*\/[^/]+\/.+/;
const safeEtag = /^(?:W\/)?"[!#-~]{0,256}"$/;
const mimeType = /^[\w.+-]+\/[\w.+-]+$/;

class FetchFailure extends Error {
    constructor(error, status = 0, retry_after = null) {
        super(error);
        this.reply = {error, status, retry_after};
    }
}

function allowURL(input, site) {
    const url = new URL(input, site.href + '/');
    const prefix = site.pathname.replace(/\/$/, '') + '/';
    if (url.protocol !== 'https:' || url.origin !== site.origin || url.username || url.password ||
        !url.pathname.startsWith(prefix)) throw new FetchFailure('unsupported');
    const path = decodeURIComponent(url.pathname.slice(prefix.length));
    if (/[\u0000-\u001f\u007f\\]/.test(path) || path.split('/').some(p => p === '..' || p === '.'))
        throw new FetchFailure('unsupported');
    if (materials.test(path)) {
        if (!/^[1-9]\d*$/.test(url.searchParams.get('id') || '') || url.searchParams.getAll('id').length !== 1)
            throw new FetchFailure('unsupported');
        for (const [key, value] of url.searchParams) {
            if (key !== 'id' && (!['redirect', 'forceview'].includes(key) || !/^[01]$/.test(value)))
                throw new FetchFailure('unsupported');
        }
    } else if (attachments.test(path)) {
        for (const [key, value] of url.searchParams) {
            if (key !== 'forcedownload' || !/^[01]$/.test(value)) throw new FetchFailure('unsupported');
        }
        // The regular website serves the same file using browser authentication.
        url.pathname = url.pathname.replace('/webservice/pluginfile.php/', '/pluginfile.php/');
    } else {
        throw new FetchFailure('unsupported');
    }
    url.hash = '';
    return url;
}

// Course pages are only readable via a redirect originating at the requested folder.
function folderSection(location, site, courseId) {
    if (location.origin !== site.origin || location.username || location.password) return null;
    const base = site.pathname.replace(/\/$/, '') + '/course/';
    const course = location.pathname === base + 'view.php';
    if (!course && location.pathname !== base + 'section.php') return null;
    const params = location.searchParams;
    const id = params.get('id');
    if (!/^[1-9]\d{0,15}$/.test(id ?? '') || (course && id !== String(courseId))) return null;
    const seen = new Set();
    for (const [key, value] of params) {
        if (seen.has(key)) return null;
        if (key !== 'id' && (!course || !['section', 'sectionid'].includes(key) || !/^\d{1,16}$/.test(value)))
            return null;
        seen.add(key);
    }
    if (seen.has('section') && seen.has('sectionid')) return null;
    location.hash = '';
    return location;
}

async function sectionCopy(folder, saved) {
    const path = 'read-' + randomUUID();
    await link(join(folder, saved.path), join(folder, path));
    return {...saved, path};
}

function httpDate(value) {
    if (typeof value !== 'string' || value.length > 64 || !Number.isFinite(Date.parse(value))) return null;
    return new Date(value).toUTCString();
}

function retryDelay(headers, status) {
    const value = headers.get('retry-after');
    if (value && /^\d{1,10}$/.test(value)) return Number(value);
    const date = httpDate(value);
    return date ? Math.max(0, Math.ceil((Date.parse(date) - Date.now()) / 1000)) : status === 429 ? 3600 : 300;
}

async function checkTransient(response) {
    const {status} = response;
    if (status === 429 || status === 408 || status >= 500) {
        await response.body?.cancel();
        throw new FetchFailure('retry', status, retryDelay(response.headers, status));
    }
}

function filename(header) {
    if (!header) return null;
    const encoded = /(?:^|;)\s*filename\*=UTF-8'[^']*'([^;]+)/i.exec(header);
    const ordinary = /(?:^|;)\s*filename=(?:"([^"]*)"|([^;]+))/i.exec(header);
    let name = ordinary?.[1] || ordinary?.[2] || '';
    if (encoded) {
        try { name = decodeURIComponent(encoded[1].trim()); } catch { /* Use the ordinary filename. */ }
    }
    return name.split(/[\\/]/).at(-1).replace(/[\p{C}]/gu, '').trim().slice(0, 240) || null;
}

async function availableSpace(folder, required) {
    const {bavail, bsize} = await statfs(folder);
    if (bavail * bsize < reserve + required) throw new FetchFailure('storage');
}

function loginPage(markup) {
    return /<body\b[^>]*(?:id=["']page-(?:login|auth)-|class=["'][^"']*\bnotloggedin\b)/i.test(markup)
        || /<input\b[^>]*\bname\s*=\s*["'](?:SAMLRequest|SAMLResponse)["']/i.test(markup)
        || /<title\b[^>]*>\s*(?:sign in to your account|log in to the site)\s*<\/title>/i.test(markup)
        || (/<input\b[^>]*\btype\s*=\s*["']?password\b/i.test(markup)
            && /<form\b[^>]*(?:id=["'](?:login|signin|loginform)["']|action=["'][^"']*\b(?:login|signin|authenticate)\b)/i.test(markup));
}

async function stage(response, folder, result, attachment, sectionCourse) {
    const size = Number(response.headers.get('content-length') || 0);
    if (sectionCourse && size > sectionLimit) {
        await response.body?.cancel();
        throw new FetchFailure('unsupported');
    }
    await availableSpace(folder, Math.max(0, size));
    const name = 'read-' + randomUUID();
    const path = join(folder, name);
    const file = await open(path, 'wx', 0o600);
    let sinceCheck = 0, length = 0;
    const head = [];
    async function* chunks() {
        for await (const chunk of response.body) {
            if (length < 256 * 1024) head.push(chunk.subarray(0, 256 * 1024 - length));
            length += chunk.length;
            if (sectionCourse && length > sectionLimit) throw new FetchFailure('unsupported');
            sinceCheck += chunk.length;
            if (sinceCheck >= step) {
                await availableSpace(folder, step);
                sinceCheck = 0;
            }
            yield chunk;
        }
    }
    try {
        await file.writeFile(chunks());
        if (size > 0 && !response.headers.get('content-encoding') && length !== size)
            throw new FetchFailure('retry', 0, 300);
        const markup = Buffer.concat(head).toString('utf8');
        const html = ['text/html', 'application/xhtml+xml'].includes(result.mime)
            || /^\s*(?:<!doctype\s+html\b|<(?:html|head|body|title|form|div|p)\b)/i.test(markup);
        if (html && loginPage(markup)) throw new FetchFailure('login');
        if (sectionCourse) {
            const classes = /<body\b[^>]*?\sclass\s*=\s*(["'])(.*?)\1/is.exec(markup)?.[2] || '';
            const courses = classes.split(/\s+/).filter(tag => /^course-\d+$/.test(tag));
            // section.php identifies a section rather than a course in its URL.
            const needsCourseClass = courses.length > 0 || result.url.includes('/course/section.php?');
            if (!html || (needsCourseClass && (courses.length !== 1 || courses[0] !== 'course-' + sectionCourse)))
                throw new FetchFailure('unsupported');
        }
        if (html && attachment) {
            const names = [result.name, decodeURIComponent(new URL(result.url).pathname.split('/').at(-1))];
            const errorPage = /<(?:body|p|div)\b[^>]*(?:id=["']page-error\b|class=["'][^"']*\berrormessage\b)/i.test(markup);
            if (errorPage || names.some(n => n && /\.[^./]+$/.test(n) && !/\.x?html?$/i.test(n))) {
                await unlink(path);
                return null;
            }
        }
        await file.sync();
    } catch (err) {
        await unlink(path).catch(() => {});
        throw err;
    } finally {
        await file.close();
    }
    return name;
}

async function pacedFetch(state, url, options) {
    await sleep(Math.max(0, state.lastRequest + 450 - Date.now()));
    state.lastRequest = Date.now();
    return fetch(url, options);
}

function signInEndpoint(location) {
    return /(?:^|\.)(?:login|signin|sso|idp)\./i.test(location.hostname)
        || /\/(?:login|signin|sso|adfs\/ls|saml2?|oauth2?\/authorize)(?:[/.]|$)/i.test(location.pathname)
        || location.searchParams.has('SAMLRequest');
}

async function readMaterial(state, request, folder) {
    if (state.retryUntil > Date.now())
        throw new FetchFailure('retry', state.retryStatus, Math.ceil((state.retryUntil - Date.now()) / 1000));
    let url = allowURL(request.url, state.site);
    const courseId = request.course_id;
    if (courseId != null && (!Number.isSafeInteger(courseId) || courseId <= 0 ||
            url.pathname !== state.site.pathname.replace(/\/$/, '') + '/mod/folder/view.php'))
        throw new FetchFailure('unsupported');
    let sectionKey;
    const headers = {Cookie: state.cookie, 'Accept-Encoding': 'identity'};
    if (safeEtag.test(request.etag || '')) headers['If-None-Match'] = request.etag;
    const modified = httpDate(request.modified);
    if (modified) headers['If-Modified-Since'] = modified;
    const signal = AbortSignal.timeout(300000);

    for (let hop = 0; hop <= 6; ++hop) {
        if (sectionKey && state.sections.has(sectionKey)) return sectionCopy(folder, state.sections.get(sectionKey));
        const res = await pacedFetch(state, url, {method: 'GET', headers, redirect: 'manual', signal});
        const status = res.status;
        const mime = (res.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
        const result = {
            status, url: url.href, path: null, name: filename(res.headers.get('content-disposition')),
            mime: mime.length <= 128 && mimeType.test(mime) ? mime : '',
            etag: safeEtag.test(res.headers.get('etag') || '') ? res.headers.get('etag') : null,
            modified: httpDate(res.headers.get('last-modified')),
        };
        if (status >= 300 && status < 400 && status !== 304) {
            await res.body?.cancel();
            const to = res.headers.get('location');
            if (!to) return result;
            const location = new URL(to, url);
            if (location.origin === state.site.origin && /\/(?:login|auth)\//.test(location.pathname))
                throw new FetchFailure('login');
            if (courseId && (hop === 0 || sectionKey)) {
                const target = folderSection(location, state.site, courseId);
                if (target) {
                    url = target;
                    sectionKey = courseId + ' ' + target.href;
                    delete headers['If-None-Match'];
                    delete headers['If-Modified-Since'];
                    continue;
                }
                if (sectionKey) {
                    await state.verify();
                    return result;
                }
            }
            if (location.origin !== state.site.origin) {
                if (location.protocol === 'https:' || location.protocol === 'http:') {
                    // URL and File activities can legitimately point elsewhere, including to services
                    // with their own login. Check our Moodle identity at its original site first.
                    if (!/\/mod\/(?:url|resource)\/view\.php$/.test(url.pathname) && signInEndpoint(location))
                        throw new FetchFailure('login');
                    await state.verify();
                    result.external_origin = location.origin;
                    // Never follow a third-party redirect. Only pass bookmark candidates
                    // without credentials or private query parameters to the HTML link filter.
                    const video = ['www.youtube.com', 'youtube.com', 'm.youtube.com'].includes(location.hostname)
                        && location.pathname === '/watch' && /^\?v=[a-zA-Z0-9_-]{11}$/.test(location.search);
                    location.hash = '';
                    if (!location.username && !location.password && (!location.search || video)
                            && location.href.length <= 4096) result.bookmark = location.href;
                }
                return result;
            }
            try { url = allowURL(location, state.site); }
            catch {
                await state.verify();
                return result;
            }
            continue;
        }
        if (status === 401) {
            await res.body?.cancel();
            throw new FetchFailure('login');
        }
        await checkTransient(res);
        if (status !== 200) {
            await res.body?.cancel();
            return result;
        }
        result.path = await stage(res, folder, result, url.pathname.includes('/pluginfile.php/'), sectionKey && courseId);
        if (sectionKey) {
            result.inline_folder = true;
            // Multiple visible folders can share a course section. Keep a few private copies
            // for this session; callers unlink their own independent directory entries.
            if (state.sections.size === 8) {
                const [key, old] = state.sections.entries().next().value;
                await unlink(join(folder, old.path));
                state.sections.delete(key);
            }
            state.sections.set(sectionKey, result);
            return sectionCopy(folder, result);
        }
        if (result.path === null) {
            await state.verify();
            result.issue = 'unexpected_html';
        }
        return result;
    }
    throw new FetchFailure('unsupported');
}

async function authenticate(dist, request) {
    const site = new URL(request.site);
    if (site.protocol !== 'https:' || site.username || site.password || site.search || site.hash ||
        !Number.isSafeInteger(request.user_id) || request.user_id <= 0) throw new FetchFailure('unsupported');
    const {resolveSite} = await import(pathToFileURL(join(dist, 'store.js')));
    const {readSession, setMoodleTransport} = await import(pathToFileURL(join(dist, 'moodle.js')));
    const saved = await resolveSite(request.site).catch(() => { throw new FetchFailure('login'); });
    if (!saved.session || saved.url !== request.site) throw new FetchFailure('login');
    const cookie = saved.session.cookie;
    const state = {site, cookie, lastRequest: 0, retryUntil: 0, retryStatus: 0, sections: new Map()};
    // The connector's default HTTP error discards Retry-After on this first read.
    setMoodleTransport(async (url, init) => {
        if (String(url) !== request.site + '/user/preferences.php' || (init.method ?? 'GET') !== 'GET')
            throw new FetchFailure('unsupported');
        const response = await pacedFetch(state, url, {...init, method: 'GET', redirect: 'manual'});
        await checkTransient(response);
        // This fixed identity endpoint has no course material or external bookmark to redirect to.
        if (response.status === 401 || (response.status >= 300 && response.status < 400)) {
            await response.body?.cancel();
            throw new FetchFailure('login');
        }
        return response;
    });
    state.verify = async () => {
        try {
            const identity = await readSession({url: request.site, cookie});
            if (identity.userid !== request.user_id) throw new FetchFailure('login');
        } catch (err) {
            if (err instanceof FetchFailure) throw err;
            if (err.errorcode === 'sessionexpired' || /\b(?:cookie|sesskey|sign in)\b/i.test(err.message))
                throw new FetchFailure('login');
            throw new FetchFailure('retry', 0, 300);
        }
    };
    await state.verify();
    return state;
}

// Only predetermined error labels reach the parent process. Node network
// errors can otherwise include redirect targets or private source URLs.
const [dist, folder] = process.argv.slice(2);
let state;
for await (const line of createInterface({input: process.stdin, crlfDelay: Infinity})) {
    try {
        const request = JSON.parse(line);
        if (!state) {
            state = await authenticate(dist, request);
            console.log('{}');
        } else {
            console.log(JSON.stringify(await readMaterial(state, request, folder)));
        }
    } catch (err) {
        const error = ['ENOSPC', 'EDQUOT', 'EACCES', 'EROFS', 'EIO'].includes(err.code) ? 'storage' : 'retry';
        const reply = err.reply || {error, retry_after: 300};
        if (state && reply.error === 'retry' && state.retryUntil <= Date.now()) {
            state.retryUntil = Date.now() + reply.retry_after * 1000;
            state.retryStatus = reply.status || 0;
        }
        console.log(JSON.stringify(reply));
    }
}
for (const page of state?.sections.values() || []) await unlink(join(folder, page.path)).catch(() => {});
