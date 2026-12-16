"""A web form for writing, previewing and publishing pages.

    python _form.py         (or double-click "New Post.bat")

Starts a small web server on 127.0.0.1 only (this computer; nothing on the
network can reach it), opens the form in your browser, and stops when you
close the browser tab (or the window it runs in).

The form does what _new.py and _publish.py do, with the same code:
  New post   trip report or article, written in Markdown (stored as a .md
             file in _content/), with pictures
  Edit page  load any article or trip report, change it, publish it again
  New section...  (last choice in the Section list) a section page with an
             empty Articles list, linked from the homepage; a homepage entry
             with the same name and no link yet becomes that link. It is
             published at once, like a page (see _new.plan_section).
  Preview    the page exactly as the build makes it, with the build's checks
  Publish    create or change the page's files, list it, add the Latest
             Updates line, build, check, commit only those files and push.
             If anything fails, exactly what this publish did is undone (see
             publish_plan in _publish.py) and the error is shown.

Drafts are saved as you type to _drafts/ (git-ignored): one per new post,
one per page you edit. The form offers to restore them the next time.

Every picture is re-encoded in the browser before it is uploaded (rotated
upright first), which removes all its metadata: EXIF with GPS location and
camera details, XMP, IPTC and comments. The server accepts only the JPEG or
PNG that results, and strips metadata again in case (see _pictures.py).

Pictures you add go to the draft first. On Publish they are copied to a
folder named after the page, next to it in _content/ (see _build.py), and
only the ones the text still uses are published.

Security: every request must come to 127.0.0.1 on this server's port, and
every action must carry a secret made when the server starts (it is in the
address the browser opens), so another website open in your browser cannot
use the form.
"""

import datetime
import hmac
import html
import json
import mimetypes
import os
import re
import secrets
import shutil
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
CONTENT = os.path.join(ROOT, '_content')
DRAFTS = os.path.join(ROOT, '_drafts')

sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
import _build    # noqa: E402
import _new      # noqa: E402
import _pictures  # noqa: E402
import _publish  # noqa: E402

TOKEN = secrets.token_urlsafe(24)
MAX_JSON = 10 * 1024 * 1024
MAX_PICTURE = 40 * 1024 * 1024
PICTURE_TYPES = {'.jpg', '.jpeg', '.png', '.gif', '.webp'}
SERVED_TYPES = PICTURE_TYPES | {'.html', '.css', '.svg', '.ico'}
TAB_GONE = 5 * 60      # a tab that has not pinged for this long is closed
CLOSE_GRACE = 8        # seconds to wait after the last tab closes (a reload)
IDLE_LIMIT = 30 * 60   # stop after this long with no request at all
KEY = re.compile(r'(new-\d{8}-\d{6}-[a-z0-9]{4}|edit-[A-Za-z0-9._-]+)')

LOCK = threading.Lock()          # one change at a time
STATE = {'tabs': {}, 'last': time.time(), 'closed_at': None,
         'preview_assets': {}, 'port': 0}


class Problem(Exception):
    """An error to show on the form."""


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, '/')


def now():
    return datetime.datetime.now().isoformat(timespec='seconds')


# ---------------------------------------------------------------- drafts

def draft_path(key, *more):
    if not KEY.fullmatch(key or ''):
        raise Problem('bad draft name')
    return os.path.join(DRAFTS, key, *more) if more else os.path.join(DRAFTS, key + '.json')


def edit_key(source):
    return 'edit-' + re.sub(r'[^A-Za-z0-9._-]', '_',
                            os.path.relpath(source, CONTENT).replace(os.sep, '__'))


def read_draft(key):
    try:
        with open(draft_path(key), encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def save_draft(key, form):
    old = read_draft(key) if key else None
    if not key:
        key = (edit_key(source_of(form)) if form.get('mode') == 'edit' else
               f'new-{datetime.datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}')
    draft = {'form': form, 'saved': now(),
             'pictures': (old or {}).get('pictures', [])}
    os.makedirs(DRAFTS, exist_ok=True)
    tmp = draft_path(key) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(draft, f, ensure_ascii=False, indent=1)
    os.replace(tmp, draft_path(key))
    return key


def delete_draft(key):
    if key and read_draft(key) is not None:
        os.remove(draft_path(key))
    if key and os.path.isdir(draft_path(key, '')):
        shutil.rmtree(draft_path(key, ''))


def list_drafts():
    out = []
    if not os.path.isdir(DRAFTS):
        return out
    for f in sorted(os.listdir(DRAFTS)):
        key = f[:-5]
        if not f.endswith('.json') or not KEY.fullmatch(key):
            continue
        d = read_draft(key) or {}
        form = d.get('form', {})
        if form.get('mode') == 'edit':
            what = f'Edit: {form.get("title") or form.get("source")}'
        elif form.get('type') == 'trip':
            what = f'New trip report: {form.get("park") or "(no park yet)"}'
        else:
            what = f'New article: {form.get("title") or "(no title yet)"}'
        out.append({'key': key, 'what': what, 'saved': d.get('saved', ''),
                    'mode': form.get('mode'), 'source': form.get('source', '')})
    return sorted(out, key=lambda d: d['saved'], reverse=True)


# ---------------------------------------------------------------- pages

def source_of(form):
    source = os.path.normpath(os.path.join(ROOT, *str(form.get('source', '')).split('/')))
    if not source.startswith(CONTENT + os.sep) or not source.endswith(_build.ARTICLE_EXTS):
        raise Problem('that is not a page in _content/')
    return source


def sections():
    out = []
    for slug in _build.section_slugs():
        lines = _new.read_lines(os.path.join(CONTENT, slug + '.txt'))
        names = [h for h in _new.lists(lines)
                 if not (slug == _new.TRIP_SECTION and h == _new.TRIP_LIST)]
        out.append({'slug': slug, 'title': _new.header_value(lines, 'title') or slug,
                    'lists': names})
    return out


def pages():
    """Every article and trip report, as the section lists show them."""
    out = []
    drafts = {d['key'] for d in list_drafts()}
    for sec in sections():
        lines = _new.read_lines(os.path.join(CONTENT, sec['slug'] + '.txt'))
        for heading, (_, entries) in _new.lists(lines).items():
            for i in entries:
                parts = _new.entry_parts(lines[i])
                base = os.path.join(CONTENT, sec['slug'], *parts[1][:-5].split('/'))
                source = next((base + e for e in _build.ARTICLE_EXTS
                               if os.path.isfile(base + e)), None)
                if not source:
                    continue
                out.append({'source': rel(source), 'section': sec['title'], 'list': heading,
                            'text': re.sub(r'<[^>]+>', '', parts[0]),
                            'date': parts[2] if len(parts) > 2 else '',
                            'draft': edit_key(source) in drafts})
    return out


def load_page(source):
    text = _new.read_text(source)
    header, body = _build.parse(rel(source), text, _build.ARTICLE_KEYS)
    return {'mode': 'edit', 'source': rel(source),
            'format': os.path.splitext(source)[1][1:],
            'title': header['title'], 'heading': header.get('heading', header['title']),
            'description': header['description'],
            'text': '\n'.join(line for _, line in body).strip('\n') + '\n',
            'add_update': False, 'update': ''}


# ---------------------------------------------------------------- plans

def plan_from(form, body=None):
    body = form.get('text', '') if body is None else body
    if form.get('mode') == 'edit':
        source = source_of(form)
        update = None
        if form.get('add_update'):
            update = form.get('update', '').strip() or \
                f'Updated <a href="./{rel(_build.output_path(source))}">' \
                f'{form.get("title", "").strip()}</a>.'
        return _new.plan_edit(source, title=form.get('title', ''),
                              heading=form.get('heading', ''),
                              description=form.get('description', ''),
                              body=body, update=update)
    trip = form.get('type') == 'trip'
    description = form.get('description', '').strip()
    if not description and not trip:
        description = _new.auto_description(body)
    return _new.plan_new(
        'trip' if trip else form.get('section', ''),
        form.get('park', '') if trip else form.get('title', ''),
        [form.get('first', ''), form.get('last', '')] if trip else [],
        use_and=bool(form.get('use_and')) and trip,
        slug=form.get('slug', '').strip() or None,
        list_name=None if trip else (form.get('list') or None),
        description=description or None,
        date=None if trip else (form.get('date') or None),
        update=form.get('update', '').strip() or None,
        no_update=not form.get('add_update', True),
        body=body, ext='.md',
        title=(form.get('title', '').strip() or None) if trip else None)


def with_pictures(form, key):
    """(plan, {destination in _content: draft file}, {output path: draft
    file}) with the text's picture links moved to the page's folder."""
    plan = plan_from(form)
    folder = _new.picture_folder(plan.page)
    text = form.get('text', '')
    draft = (read_draft(key) if key else None) or {}
    used = {}
    for pic in draft.get('pictures', []):
        name, old = pic['name'], pic['folder']
        if old != folder:
            text = text.replace(f'({old}/{name})', f'({folder}/{name})')
            text = text.replace(f'"{old}/{name}"', f'"{folder}/{name}"')
        if f'{folder}/{name}' in text:
            used[name] = draft_path(key, name)
    if text != form.get('text', ''):
        plan = plan_from(form, text)
    base = os.path.join(os.path.dirname(plan.source), folder)
    copies = {os.path.join(base, n): src for n, src in used.items() if os.path.isfile(src)}
    outputs = {_build.output_path(d): s for d, s in copies.items()}
    return plan, copies, outputs, text


# ---------------------------------------------------------------- actions

def act_preview(data):
    form, key = data.get('form', {}), data.get('key')
    try:
        plan, copies, outputs, text = with_pictures(form, key)
        site = _build.build(overrides=plan.files, extra_assets=outputs)
    except (_new.Refused, _build.ContentError) as e:
        raise Problem(str(e))
    STATE['preview_assets'] = outputs
    page = site.pages[plan.page]
    base = f'http://127.0.0.1:{STATE["port"]}/{rel(os.path.dirname(plan.page))}/'
    page = page.replace('<head>\n', f'<head>\n    <base href="{base}">\n', 1)
    notes = []
    body = plan.files[plan.source].split('\n\n', 1)[-1]
    if body.strip() in ('', _build.PLACEHOLDER):
        notes.append('The text is empty: Publish will refuse until you write something.')
    if _build.DESCRIBE in plan.files[plan.source]:
        notes.append('There is no description and none could be made from the text.')
    return {'html': page, 'problems': site.problems, 'warnings': site.warnings,
            'notes': notes, 'address': _publish.live_url(rel(plan.page)),
            'title': plan.title, 'entry': plan.entry, 'list': plan.list_name,
            'update': plan.update, 'files': [rel(p) for p in plan.files] +
            [rel(p) for p in copies], 'text': text}


def act_publish(data):
    form, key = data.get('form', {}), data.get('key')
    try:
        plan, copies, _, text = with_pictures(form, key)
    except (_new.Refused, _build.ContentError) as e:
        raise Problem(str(e))
    try:
        result = _publish.publish_plan(plan, copies)
    except _publish.Stop as e:
        return {'ok': False, 'error': str(e), 'log': e.log}
    if key:
        delete_draft(key)
    result.update(ok=True, files=[rel(p) for p in plan.files] + [rel(p) for p in copies])
    return result


def act_upload(query, data):
    key = query.get('key', [''])[0]
    draft = read_draft(key)
    if draft is None:
        raise Problem('save the draft before adding pictures')
    name = os.path.splitext(os.path.basename(query.get('name', ['picture'])[0]))[0]
    # The page re-encoded the picture already; this is the backstop: only
    # JPEG or PNG (by content, not by name), with any metadata removed.
    try:
        data = _pictures.strip(data)
    except ValueError as e:
        raise Problem(str(e))
    ext = '.jpg' if _pictures.kind(data) == 'jpeg' else '.png'
    form = draft['form']
    try:
        plan = plan_from(form)
    except (_new.Refused, _build.ContentError) as e:
        raise Problem('fill in the form first, so the picture can go in the page\'s '
                      f'folder: {e}')
    folder = _new.picture_folder(plan.page)
    stem = _new.slugify(name) or 'picture'
    taken = {p['name'] for p in draft.get('pictures', [])}
    published = os.path.join(os.path.dirname(plan.source), folder)
    n = 1
    while True:
        fname = f'{stem}{ext}' if n == 1 else f'{stem}-{n}{ext}'
        if fname not in taken and not os.path.exists(os.path.join(published, fname)):
            break
        n += 1
    os.makedirs(draft_path(key, ''), exist_ok=True)
    with open(draft_path(key, fname), 'wb') as f:
        f.write(data)
    draft.setdefault('pictures', []).append({'name': fname, 'folder': folder})
    with open(draft_path(key), 'w', encoding='utf-8') as f:
        json.dump(draft, f, ensure_ascii=False, indent=1)
    alt = ' '.join(stem.split('-')).capitalize()
    src = f'{folder}/{fname}'
    if form.get('format', 'md') == 'txt':
        snippet = f'<img src="{src}" alt="{html.escape(alt)}">'
    else:
        snippet = f'![{alt}]({src})'
    STATE['preview_assets'][_build.output_path(os.path.join(published, fname))] = \
        draft_path(key, fname)
    return {'name': fname, 'snippet': snippet, 'kb': len(data) // 1024}


def act_section(data):
    """"New section...": with dry, what it would do; otherwise publish it
    the same way as a page (build, check, commit only its two files, push,
    undo everything on a problem)."""
    name = data.get('name', '')
    try:
        linked = _new.plain_entry(name) is not None
        plan = _new.plan_section(name, data.get('folder', ''),
                                 data.get('description', ''), data.get('intro', ''))
    except _new.Refused as e:
        raise Problem(str(e))
    summary = {'slug': plan.section, 'title': plan.title, 'linked': linked,
               'entry': plan.entry, 'file': rel(plan.source),
               'text': plan.files[plan.source], 'address': rel(plan.page)}
    if data.get('dry'):
        return summary
    try:
        result = _publish.publish_plan(plan, message=f'Add {plan.title} section')
    except _publish.Stop as e:
        return {'ok': False, 'error': str(e), 'log': e.log}
    result.update(summary, ok=True, files=[rel(p) for p in plan.files])
    return result


def act(path, data):
    if path == '/api/state':
        return {'sections': sections(), 'drafts': list_drafts(),
                'plain_entries': [{'name': n, 'note': note} for _, n, target, note
                                  in _new.homepage_entries() if not target],
                'reserved': sorted(_new.RESERVED),
                'today': datetime.date.today().isoformat(),
                'trip_section': _new.TRIP_SECTION, 'site': _publish.live_url()}
    if path == '/api/pages':
        return {'pages': pages()}
    if path == '/api/load':
        form = load_page(source_of(data))
        draft = read_draft(edit_key(source_of(data)))
        return {'form': form, 'key': edit_key(source_of(data)),
                'draft': draft and {'saved': draft['saved'], 'form': draft['form']}}
    if path == '/api/draft/get':
        draft = read_draft(data.get('key', ''))
        if draft is None:
            raise Problem('that draft no longer exists')
        return {'form': draft['form'], 'key': data['key']}
    if path == '/api/draft/save':
        key = data.get('key') or None
        if key and not KEY.fullmatch(key):
            raise Problem('bad draft name')
        return {'key': save_draft(key, data.get('form', {}))}
    if path == '/api/draft/delete':
        delete_draft(data.get('key', ''))
        return {}
    if path == '/api/preview':
        return act_preview(data)
    if path == '/api/publish':
        return act_publish(data)
    if path == '/api/section':
        return act_section(data)
    raise Problem(f'unknown action {path}')


# ---------------------------------------------------------------- server

class Handler(BaseHTTPRequestHandler):
    timeout = 60
    server_version = 'mikesutter-form'

    def log_message(self, fmt, *args):
        pass

    def allowed_host(self):
        return self.headers.get('Host') == f'127.0.0.1:{STATE["port"]}'

    def send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        STATE['last'] = time.time()
        if not self.allowed_host():
            return self.send(403, {'error': 'wrong host'})
        url = urllib.parse.urlsplit(self.path)
        if url.path == '/_form':
            given = urllib.parse.parse_qs(url.query).get('t', [''])[0]
            if not hmac.compare_digest(given, TOKEN):
                return self.send(403, 'Open the form with "New Post.bat".',
                                 'text/plain; charset=utf-8')
            page = APP.replace('__TOKEN__', TOKEN)
            return self.send(200, page, 'text/html; charset=utf-8',
                             {'Content-Security-Policy': "frame-ancestors 'none'",
                              'Referrer-Policy': 'no-referrer'})
        return self.static(urllib.parse.unquote(url.path))

    def static(self, path):
        """The public site files, for the preview: generated pages, css,
        pictures in _content/ and pictures in the drafts."""
        parts = [p for p in path.split('/') if p]
        if not parts:
            parts = ['index.html']
        if any(p.startswith(('.', '_')) or p == '..' for p in parts):
            return self.send(404, {'error': 'not found'})
        target = os.path.normpath(os.path.join(ROOT, *parts))
        ext = os.path.splitext(target)[1].lower()
        if ext not in SERVED_TYPES:
            return self.send(404, {'error': 'not found'})
        found = STATE['preview_assets'].get(target)
        if not found:
            for slug in _build.section_slugs():
                found = found or _build.section_assets(slug).get(target)
        if not found and os.path.isfile(target):
            found = target
        if not found:
            return self.send(404, {'error': 'not found'})
        with open(found, 'rb') as f:
            data = f.read()
        ctype = mimetypes.guess_type(target)[0] or 'application/octet-stream'
        if ext in ('.html', '.css'):
            ctype += '; charset=utf-8'
        self.send(200, data, ctype)

    def do_POST(self):
        STATE['last'] = time.time()
        url = urllib.parse.urlsplit(self.path)
        origin = self.headers.get('Origin')
        if not self.allowed_host() or (origin and origin != f'http://127.0.0.1:{STATE["port"]}'):
            return self.send(403, {'error': 'wrong host'})
        length = int(self.headers.get('Content-Length') or 0)
        limit = MAX_PICTURE if url.path == '/api/upload' else MAX_JSON
        if length > limit:
            return self.send(413, {'error': f'too large (over {limit // 1024 // 1024} MB)'})
        raw = self.rfile.read(length)

        data = {}
        if url.path != '/api/upload':
            try:
                data = json.loads(raw.decode('utf-8') or '{}')
            except ValueError:
                return self.send(400, {'error': 'bad request'})
        token = self.headers.get('X-Token') or data.get('token', '')
        if not hmac.compare_digest(str(token), TOKEN):
            return self.send(403, {'error': 'bad token'})

        tab = str(data.get('tab', ''))[:40]
        if url.path == '/api/ping':
            STATE['tabs'][tab] = time.time()
            STATE['closed_at'] = None
            return self.send(200, {})
        if url.path == '/api/bye':
            if data.get('form'):
                with LOCK:
                    try:
                        key = data.get('key') or None
                        if key is None or KEY.fullmatch(key):
                            save_draft(key, data['form'])
                    except Exception:
                        pass
            STATE['tabs'].pop(tab, None)
            if not STATE['tabs']:
                STATE['closed_at'] = time.time()
            return self.send(200, {})

        with LOCK:
            try:
                if url.path == '/api/upload':
                    result = act_upload(urllib.parse.parse_qs(url.query), raw)
                else:
                    result = act(url.path, data)
                return self.send(200, result)
            except (Problem, _new.Refused, _build.ContentError) as e:
                return self.send(200, {'ok': False, 'error': str(e)})
            except Exception as e:  # show it rather than lose it
                return self.send(200, {'ok': False, 'error': f'unexpected error: {e!r}'})


def watch(server):
    """Stop the server when the last tab has closed, or after a long idle."""
    while True:
        time.sleep(1)
        t = time.time()
        for tab, seen in list(STATE['tabs'].items()):
            if t - seen > TAB_GONE:
                STATE['tabs'].pop(tab, None)
                if not STATE['tabs']:
                    STATE['closed_at'] = t
        closed = STATE['closed_at']
        if (closed and not STATE['tabs'] and t - closed > CLOSE_GRACE) \
                or t - STATE['last'] > IDLE_LIMIT:
            print('The form was closed. Stopping.')
            server.shutdown()
            return


def main(argv):
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    STATE['port'] = server.server_address[1]
    url = f'http://127.0.0.1:{STATE["port"]}/_form?t={TOKEN}'
    STATE['closed_at'] = time.time() + 60   # give the browser a minute to open it
    threading.Thread(target=watch, args=(server,), daemon=True).start()
    print('The form is open in your browser. Keep this window open while you write;')
    print('close the browser tab when you are done (closing this window stops it too).')
    print(f'If the browser did not open, go to:\n  {url}')
    if '--no-browser' not in argv:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    server.server_close()
    return 0


# ---------------------------------------------------------------- the page

APP = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>New Post - mikesutter.top</title>
<style>
  body { background:#1a1a1a; color:#e6e6e6; font-family:Arial, sans-serif; margin:0; }
  a { color:#55acee; }
  main { max-width:1000px; margin:0 auto; padding:16px 20px 60px; }
  h1 { font-size:22px; margin:6px 0 14px; }
  nav button { margin-right:6px; }
  button { background:#2d2d2d; color:#e6e6e6; border:1px solid #555; border-radius:4px;
           padding:6px 12px; font-size:14px; cursor:pointer; }
  button:hover { border-color:#55acee; }
  button.on { background:#55acee; color:#111; border-color:#55acee; }
  button.primary { background:#2f6f3e; border-color:#3f8f52; }
  button:disabled { opacity:.5; cursor:default; }
  label { display:block; margin:10px 0 3px; color:#bbb; font-size:13px; }
  input[type=text], input[type=date], select, textarea {
    background:#111; color:#e6e6e6; border:1px solid #555; border-radius:4px;
    padding:6px 8px; font-size:14px; box-sizing:border-box; }
  input[type=text], select { width:100%; }
  textarea { width:100%; height:440px; font-family:Consolas, monospace; font-size:14px;
             line-height:1.45; }
  textarea.drop { border-color:#55acee; outline:2px dashed #55acee; }
  .row { display:flex; gap:14px; flex-wrap:wrap; }
  .row > div { flex:1; min-width:180px; }
  .hint { color:#999; font-size:12px; margin-top:3px; }
  .box { border:1px solid #444; border-radius:6px; padding:10px 14px; margin:12px 0; }
  .error { border-color:#b5483f; background:#2a1715; white-space:pre-wrap; }
  .ok { border-color:#3f8f52; background:#15261a; }
  .warn { border-color:#a88a2c; background:#28230f; }
  .tools { display:flex; gap:8px; align-items:center; margin:12px 0 6px; flex-wrap:wrap; }
  .actions { display:flex; gap:10px; margin:14px 0; align-items:center; }
  iframe { width:100%; height:700px; border:1px solid #444; border-radius:6px; background:#1a1a1a; }
  #pages { max-height:520px; overflow:auto; }
  #pages div.item { padding:5px 8px; border-bottom:1px solid #333; cursor:pointer; }
  #pages div.item:hover { background:#262626; }
  #pages .sec { color:#999; font-size:12px; margin-top:12px; }
  .small { font-size:12px; color:#999; }
  details pre { white-space:pre-wrap; font-size:12px; color:#bbb; }
  dialog { background:#222; color:#e6e6e6; border:1px solid #555; border-radius:8px; max-width:460px; }
  dialog::backdrop { background:rgba(0,0,0,.6); }
  .hidden { display:none !important; }
</style>
</head>
<body>
<main>
<h1>mikesutter.top</h1>
<nav>
  <button id="tab-new" class="on" type="button">New post</button>
  <button id="tab-edit" type="button">Edit a page</button>
  <span id="saved" class="small" style="margin-left:10px"></span>
</nav>

<div id="drafts" class="box warn hidden"></div>
<div id="notice"></div>

<section id="edit-list" class="hidden">
  <label for="filter">Find a page</label>
  <input type="text" id="filter" placeholder="Type part of a title">
  <div id="pages"></div>
</section>

<section id="form-area">
  <div id="editing" class="box hidden"></div>

  <div id="new-only">
    <div class="row">
      <div>
        <label>Type</label>
        <label style="display:inline;margin-right:14px"><input type="radio" name="type" value="trip" checked> Trip report</label>
        <label style="display:inline"><input type="radio" name="type" value="article"> Article</label>
      </div>
      <div>
        <label for="section">Section</label>
        <select id="section"></select>
      </div>
      <div id="list-wrap" class="hidden">
        <label for="list">List on the section page</label>
        <select id="list"></select>
      </div>
    </div>

    <div id="trip-fields" class="row">
      <div><label for="park">Park</label><input type="text" id="park" placeholder="Hersheypark"></div>
      <div style="flex:0 0 auto"><label for="first">First day</label><input type="date" id="first"></div>
      <div style="flex:0 0 auto"><label for="last">Last day (optional)</label><input type="date" id="last"></div>
      <div style="flex:0 0 auto"><label>&nbsp;</label>
        <label style="display:inline"><input type="checkbox" id="use_and"> Two separate days ("14 and 16")</label></div>
    </div>
  </div>

  <div id="new-section" class="box hidden">
    <b>New section</b>
    <div class="row">
      <div><label for="ns-name">Name</label><input type="text" id="ns-name" placeholder="Music &amp; Vinyl"></div>
      <div><label for="ns-folder">Folder name</label><input type="text" id="ns-folder" placeholder="music">
        <div class="hint" id="ns-folder-hint"></div></div>
    </div>
    <div class="row">
      <div><label for="ns-desc">Homepage description</label><input type="text" id="ns-desc">
        <div class="hint" id="ns-desc-hint"></div></div>
    </div>
    <div class="row">
      <div><label for="ns-intro">Intro (optional)</label><textarea id="ns-intro" style="height:70px"></textarea>
        <div class="hint">Shown above the list of articles, one paragraph per line. Leave empty for none.</div></div>
    </div>
    <div id="ns-match" class="box warn hidden"></div>
    <div class="actions">
      <button type="button" id="ns-create" class="primary">Create section</button>
      <button type="button" id="ns-cancel">Cancel</button>
      <span id="ns-busy" class="small"></span>
    </div>
    <div id="ns-result"></div>
  </div>

  <div id="post-fields">
  <div class="row">
    <div><label for="title" id="title-label">Title</label><input type="text" id="title">
      <div class="hint" id="title-hint"></div></div>
  </div>
  <div class="row" id="heading-row">
    <div><label for="heading">Heading on the page</label><input type="text" id="heading"></div>
  </div>
  <div class="row" id="article-fields">
    <div><label for="date">Date in the list</label><input type="date" id="date"></div>
    <div><label for="slug">File name (optional)</label><input type="text" id="slug" placeholder="made from the title">
      <div class="hint">Part of the page's address. It can't change later.</div></div>
  </div>
  <div class="row">
    <div><label for="description">Description (optional)</label><input type="text" id="description">
      <div class="hint" id="desc-hint">For search engines and link previews.</div></div>
  </div>
  <div class="row">
    <div><label><input type="checkbox" id="add_update" checked> Add a line to Latest Updates on the homepage</label>
      <input type="text" id="update" placeholder="Custom text (optional); today's date goes in front"></div>
  </div>

  <div class="tools">
    <button type="button" id="pick-text">Load a .md or .txt file…</button>
    <button type="button" id="pick-pics">Add pictures…</button>
    <span class="small" id="format-note">Markdown. Drag pictures or a text file onto the box.</span>
    <input type="file" id="text-file" accept=".md,.txt,.markdown,text/plain,text/markdown" class="hidden">
    <input type="file" id="pic-files" accept="image/*" multiple class="hidden">
  </div>
  <textarea id="text" spellcheck="true" placeholder="Write here."></textarea>

  <div class="actions">
    <button type="button" id="preview">Preview</button>
    <button type="button" id="publish" class="primary">Publish</button>
    <span id="busy" class="small"></span>
  </div>
  <div id="result"></div>
  <div id="preview-info" class="small"></div>
  <iframe id="frame" class="hidden" title="Preview"></iframe>
  </div>
</section>

<dialog id="dlg"><p id="dlg-text"></p><div id="dlg-buttons" class="actions"></div></dialog>
</main>

<script>
const TOKEN = "__TOKEN__";
const TAB = Math.random().toString(36).slice(2);
const $ = id => document.getElementById(id);
let state = {}, key = null, mode = 'new', source = '', format = 'md';
let dirty = false, saveTimer = null, lastSection = '';

async function api(path, data) {
  const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Token': TOKEN},
                               body: JSON.stringify(Object.assign({tab: TAB}, data || {}))});
  return r.json();
}
function esc(s) { return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function ask(text, buttons) {
  return new Promise(resolve => {
    $('dlg-text').textContent = text;
    const box = $('dlg-buttons'); box.innerHTML = '';
    buttons.forEach(([label, value, cls]) => {
      const b = document.createElement('button'); b.type = 'button'; b.textContent = label;
      if (cls) b.className = cls;
      b.onclick = () => { $('dlg').close(); resolve(value); };
      box.appendChild(b);
    });
    $('dlg').showModal();
  });
}

// ---------------------------------------------------------------- the form
function typeNow() { return document.querySelector('input[name=type]:checked').value; }
function form() {
  return {
    mode, source, format, type: typeNow(), section: $('section').value, list: $('list').value,
    park: $('park').value, first: $('first').value, last: $('last').value, use_and: $('use_and').checked,
    title: $('title').value, heading: $('heading').value, date: $('date').value, slug: $('slug').value,
    description: $('description').value, add_update: $('add_update').checked, update: $('update').value,
    text: $('text').value,
  };
}
function fill(f) {
  mode = f.mode || 'new'; source = f.source || ''; format = f.format || 'md';
  document.querySelectorAll('input[name=type]').forEach(r => r.checked = (r.value === (f.type || 'trip')));
  if (f.section) $('section').value = f.section;
  for (const k of ['park','first','last','title','heading','date','slug','description','update','text'])
    $(k).value = f[k] || '';
  $('use_and').checked = !!f.use_and;
  $('add_update').checked = f.add_update !== undefined ? !!f.add_update : mode === 'new';
  if (!$('date').value) $('date').value = state.today;
  layout(); fillLists(); if (f.list) $('list').value = f.list;
}
function layout() {
  const trip = typeNow() === 'trip', edit = mode === 'edit';
  $('new-only').classList.toggle('hidden', edit);
  $('trip-fields').classList.toggle('hidden', !trip || edit);
  $('article-fields').classList.toggle('hidden', trip || edit);
  $('heading-row').classList.toggle('hidden', !edit);
  $('section').disabled = trip;
  if (trip || edit) { $('new-section').classList.add('hidden'); $('post-fields').classList.remove('hidden'); }
  if (trip && !edit) $('section').value = state.trip_section;
  $('title-label').textContent = edit ? 'Title (browser tab)' : (trip ? 'Title (optional)' : 'Title');
  $('title-hint').textContent = trip && !edit ? 'Leave empty for "Park Trip Report - dates".' : '';
  $('desc-hint').textContent = edit ? 'For search engines and link previews.' :
      (trip ? 'Leave empty for "Trip report for Park, Month Year."' : 'Leave empty to use the first sentence of the text.');
  $('format-note').textContent = format === 'md'
    ? 'Markdown. Drag pictures or a text file onto the box.'
    : 'This page uses the original .txt format: HTML, with blank lines between paragraphs and "- " lines for lists.';
  $('editing').classList.toggle('hidden', !edit);
  $('editing').innerHTML = edit ? 'Editing <b>' + esc(source) + '</b> &nbsp; <button type="button" id="stop-edit">Start a new post instead</button>' : '';
  if (edit) $('stop-edit').onclick = () => startNew();
}
function fillSections() {
  $('section').innerHTML = state.sections.map(s => '<option value="' + esc(s.slug) + '">' + esc(s.title) + '</option>').join('') +
    '<option value="__new__">New section…</option>';
}
function fillLists() {
  if ($('section').value === '__new__') $('section').value = lastSection || state.trip_section;
  lastSection = $('section').value;
  const sec = (state.sections || []).find(s => s.slug === $('section').value);
  const lists = sec ? sec.lists : [];
  $('list').innerHTML = lists.map(l => '<option>' + esc(l) + '</option>').join('');
  $('list-wrap').classList.toggle('hidden', typeNow() === 'trip' || lists.length < 2);
}
function startNew() {
  key = null; dirty = false;
  fill({mode: 'new', type: 'trip', date: state.today});
  $('result').innerHTML = ''; $('notice').innerHTML = ''; $('frame').classList.add('hidden'); $('preview-info').textContent = '';
  showTab('new');
}

// ---------------------------------------------------------------- drafts
function changed() {
  dirty = true; $('saved').textContent = '';
  clearTimeout(saveTimer); saveTimer = setTimeout(saveDraft, 1500);
}
async function saveDraft() {
  clearTimeout(saveTimer);
  if (!dirty) return key;
  const r = await api('/api/draft/save', {key, form: form()});
  if (r.key) { key = r.key; dirty = false; $('saved').textContent = 'Draft saved ' + new Date().toLocaleTimeString(); }
  return key;
}
function showDrafts() {
  const box = $('drafts'), list = (state.drafts || []).filter(d => d.key !== key);  // not the one open here
  box.classList.toggle('hidden', !list.length);
  box.innerHTML = '<b>Unfinished drafts</b>' + list.map(d =>
    '<div style="margin-top:6px">' + esc(d.what) + ' <span class="small">(saved ' + esc(d.saved.replace('T', ' ')) + ')</span> ' +
    '<button type="button" data-restore="' + esc(d.key) + '">Restore</button> ' +
    '<button type="button" data-discard="' + esc(d.key) + '">Discard</button></div>').join('');
  box.querySelectorAll('[data-restore]').forEach(b => b.onclick = async () => {
    const r = await api('/api/draft/get', {key: b.dataset.restore});
    if (r.error) return show('error', r.error);
    fill(r.form); key = r.key; dirty = false; showTab(mode === 'edit' ? 'edit-form' : 'new');
    $('saved').textContent = 'Draft restored';
  });
  box.querySelectorAll('[data-discard]').forEach(b => b.onclick = async () => {
    if (await ask('Discard this draft and its pictures? This cannot be undone.', [['Discard', true], ['Cancel', false]]) !== true) return;
    await api('/api/draft/delete', {key: b.dataset.discard});
    if (key === b.dataset.discard) key = null;
    await refreshState();
  });
}
async function refreshState() { state = await api('/api/state'); showDrafts(); }

// ---------------------------------------------------------------- tabs
function showTab(which) {
  $('tab-new').classList.toggle('on', which === 'new');
  $('tab-edit').classList.toggle('on', which !== 'new');
  $('edit-list').classList.toggle('hidden', which !== 'edit');
  $('form-area').classList.toggle('hidden', which === 'edit');
}
async function loadPages() {
  const r = await api('/api/pages');
  const q = $('filter').value.toLowerCase();
  let html = '', last = '';
  for (const p of r.pages || []) {
    if (q && !(p.text + ' ' + p.source).toLowerCase().includes(q)) continue;
    const sec = p.section + ' - ' + p.list;
    if (sec !== last) { html += '<div class="sec">' + esc(sec) + '</div>'; last = sec; }
    html += '<div class="item" data-source="' + esc(p.source) + '">' + esc(p.text) +
            (p.date ? ' <span class="small">' + esc(p.date) + '</span>' : '') +
            (p.draft ? ' <span class="small">(unsaved draft)</span>' : '') + '</div>';
  }
  $('pages').innerHTML = html || '<p class="small">No pages match.</p>';
  $('pages').querySelectorAll('.item').forEach(d => d.onclick = () => openPage(d.dataset.source));
}
async function openPage(src) {
  if (dirty) await saveDraft();
  const r = await api('/api/load', {source: src});
  if (r.error) return show('error', r.error);
  let f = r.form;
  if (r.draft) {
    const pick = await ask('You have an unsaved draft of this page from ' + r.draft.saved.replace('T', ' ') + '.',
                           [['Restore the draft', 'draft'], ['Load the published page', 'page']]);
    if (pick === 'draft') f = r.draft.form;
  }
  fill(f); key = r.key; dirty = false;
  $('result').innerHTML = ''; $('frame').classList.add('hidden'); $('preview-info').textContent = '';
  showTab('edit-form');
}

// ---------------------------------------------------------------- text and pictures
function insertAtCursor(snippet) {
  const t = $('text'), s = t.selectionStart, e = t.selectionEnd, v = t.value;
  const before = v.slice(0, s).replace(/\s*$/, ''), after = v.slice(e).replace(/^\s*/, '');
  const add = (before ? '\n\n' : '') + snippet + (after ? '\n\n' : '\n');
  t.value = before + add + after;
  t.selectionStart = t.selectionEnd = (before + add).length;
  t.focus(); changed();
}
async function loadTextFile(file) {
  const text = await file.text();
  if ($('text').value.trim()) {
    const pick = await ask('Replace the text in the box with ' + file.name + '?', [['Replace', 'replace'], ['Add at the cursor', 'insert'], ['Cancel', null]]);
    if (!pick) return;
    if (pick === 'insert') return insertAtCursor(text.trim());
  }
  $('text').value = text; changed();
}
// Every picture is drawn onto a canvas and saved again before it is uploaded,
// so nothing but the pixels survives: no EXIF (GPS location, camera, date),
// XMP, IPTC, comments or extra images. The EXIF rotation flag is applied while
// drawing, so a photo that relied on it is stored the right way up.
async function decodeUpright(file) {
  try {
    const bmp = await createImageBitmap(file, {imageOrientation: 'from-image'});
    return {src: bmp, w: bmp.width, h: bmp.height};
  } catch (e) {
    // Browsers without that option: an <img> also applies the rotation flag.
    const img = new Image(), url = URL.createObjectURL(file);
    try { img.src = url; await img.decode(); } finally { URL.revokeObjectURL(url); }
    return {src: img, w: img.naturalWidth, h: img.naturalHeight};
  }
}
async function reencode(file, maxSide) {
  const {src, w, h} = await decodeUpright(file);
  const scale = maxSide ? Math.min(1, maxSide / Math.max(w, h)) : 1;
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(w * scale)); c.height = Math.max(1, Math.round(h * scale));
  const ctx = c.getContext('2d'); ctx.drawImage(src, 0, 0, c.width, c.height);
  if (src.close) src.close();
  let type = 'image/jpeg';
  if (file.type !== 'image/jpeg') {   // keep transparency, if the picture has any
    const px = ctx.getImageData(0, 0, c.width, c.height).data;
    for (let i = 3; i < px.length; i += 4) if (px[i] < 255) { type = 'image/png'; break; }
  }
  const blob = await new Promise(r => c.toBlob(r, type, maxSide ? 0.85 : 0.92));
  if (!blob) throw new Error('the browser could not save it');
  const name = file.name.replace(/\.[^.]+$/, '') + (type === 'image/png' ? '.png' : '.jpg');
  return new File([blob], name, {type});
}
async function addPictures(files) {
  for (let file of files) {
    if (!file.type.startsWith('image/')) { show('error', file.name + ' is not a picture.'); continue; }
    if (file.type === 'image/gif' &&
        await ask(file.name + ' is a GIF. Pictures are saved again without their hidden data, ' +
                  'so an animated GIF becomes a still picture.', [['Add it', true], ['Skip it', false]]) !== true) continue;
    let maxSide = null;
    if (file.size > 500 * 1024) {
      const kb = Math.round(file.size / 1024);
      const pick = await ask(file.name + ' is ' + kb + ' KB, over 500 KB, so the page will load slowly. ' +
        'Resize it to at most 1600 pixels wide? Either way, its location and camera data are removed.',
        [['Resize', 'resize', 'primary'], ['Keep full size', 'keep'], ['Skip it', null]]);
      if (!pick) continue;
      if (pick === 'resize') maxSide = 1600;
    }
    try { file = await reencode(file, maxSide); }
    catch (e) { show('error', 'Could not add ' + file.name + ' (it could not be read as a picture): ' + e.message); continue; }
    if (maxSide && file.size > 500 * 1024) show('warn', file.name + ' is still ' + Math.round(file.size / 1024) + ' KB after resizing.');
    dirty = true; await saveDraft();
    if (!key) { show('error', 'Could not save the draft, so the picture was not added.'); return; }
    $('busy').textContent = 'Adding ' + file.name + '…';
    const r = await fetch('/api/upload?key=' + encodeURIComponent(key) + '&name=' + encodeURIComponent(file.name),
                          {method: 'POST', headers: {'X-Token': TOKEN}, body: file}).then(r => r.json());
    $('busy').textContent = '';
    if (r.error) { show('error', 'Could not add ' + file.name + ': ' + r.error); continue; }
    insertAtCursor(r.snippet);
  }
}

// ---------------------------------------------------------------- new section
// "New section…" in the Section list: makes _content/<folder>.txt with an
// empty Articles list and links it from the homepage (see _new.plan_section).
let nsFolderTouched = false, nsDescFromHome = false;
function slugOf(t) {
  return t.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/<[^>]+>/g, '')
          .replace(/&/g, ' and ').replace(/['’".]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
}
function folderFrom(name) { return slugOf(name.split('&')[0]) || slugOf(name); }
function homeMatch(name) {
  const k = s => s.trim().split(/\s+/).join(' ').toLowerCase();
  return name.trim() ? (state.plain_entries || []).find(e => k(e.name) === k(name)) : null;
}
function openNewSection() {
  $('new-section').classList.remove('hidden'); $('post-fields').classList.add('hidden');
  ['ns-name', 'ns-folder', 'ns-desc', 'ns-intro'].forEach(i => $(i).value = '');
  $('ns-result').innerHTML = ''; nsFolderTouched = false; nsDescFromHome = false;
  nsUpdate(); $('ns-name').focus();
}
function closeNewSection(slug) {
  $('new-section').classList.add('hidden'); $('post-fields').classList.remove('hidden');
  fillSections(); $('section').value = slug || lastSection || state.trip_section; fillLists();
}
function nsUpdate() {
  const m = homeMatch($('ns-name').value);
  if (!nsFolderTouched) $('ns-folder').value = folderFrom($('ns-name').value);
  const f = $('ns-folder').value.trim() || 'folder';
  $('ns-folder-hint').textContent = 'Its page will be ' + state.site + f + '/' + f + '_index.html. It can\'t change later.';
  if (m) {
    $('ns-desc').value = m.note; $('ns-desc').readOnly = true; nsDescFromHome = true;
    $('ns-desc-hint').textContent = 'From the homepage entry, kept as it is (to change it, edit _content/index.txt).';
    $('ns-match').innerHTML = '<b>' + esc(m.name) + '</b> is already on the homepage, without a link. ' +
      'Create section will turn that entry into a link to the new section and keep its description; ' +
      'it will not add a second entry.';
    $('ns-match').classList.remove('hidden');
  } else {
    if (nsDescFromHome) { $('ns-desc').value = ''; nsDescFromHome = false; }
    $('ns-desc').readOnly = false;
    $('ns-desc-hint').textContent = 'One line, next to the link on the homepage. Also the section page\'s description for search engines.';
    $('ns-match').classList.add('hidden');
  }
}
async function nsCreate() {
  const data = {name: $('ns-name').value, folder: $('ns-folder').value.trim(),
                description: $('ns-desc').value, intro: $('ns-intro').value};
  const nsShow = (kind, html) => $('ns-result').innerHTML = '<div class="box ' + kind + '">' + html + '</div>';
  const d = await api('/api/section', Object.assign({dry: true}, data));
  if (d.error) { nsShow('error', esc(d.error)); return; }
  const go = await ask('Create the "' + d.title + '" section now? ' +
    (d.linked ? 'The homepage entry "' + d.title + '" becomes a link, with its description as it is.'
              : 'This homepage entry is added: ' + d.entry) +
    ' Its page (' + d.address + ') says "Nothing here yet." until its first article. ' +
    'This commits ' + d.file + ' and _content/index.txt and pushes them to GitHub, which puts them on the live site.',
    [['Create and publish', true, 'primary'], ['Cancel', false]]);
  if (go !== true) return;
  $('ns-create').disabled = $('ns-cancel').disabled = true;
  $('ns-busy').textContent = 'Publishing… (building, checking, committing, pushing)';
  const r = await api('/api/section', data);
  $('ns-create').disabled = $('ns-cancel').disabled = false; $('ns-busy').textContent = '';
  const log = r.log ? '<details><summary>Git commands run</summary><pre>' + esc(r.log.join('\n')) + '</pre></details>' : '';
  if (!r.ok) { nsShow('error', '<b>Not created.</b>\n' + esc(r.error) + log); return; }
  await refreshState();
  document.querySelector('input[name=type][value=article]').checked = true;
  closeNewSection(r.slug); layout(); fillLists();
  $('notice').innerHTML = '<div class="box ok"><b>Created the ' + esc(r.title) + ' section</b> as commit ' + esc(r.commit) + ' ("' + esc(r.message) + '").<br>' +
       'Live in about a minute: <a href="' + esc(r.url) + '" target="_blank" rel="noopener">' + esc(r.url) + '</a><br>' +
       'It is selected below: write its first article.' + log + '</div>';
}

// ---------------------------------------------------------------- preview and publish
function show(kind, text, html) {
  $('result').innerHTML = '<div class="box ' + kind + '">' + (html || esc(text)) + '</div>';
}
async function preview() {
  await saveDraft();
  $('busy').textContent = 'Building the preview…';
  const r = await api('/api/preview', {key, form: form()});
  $('busy').textContent = '';
  if (r.error) { show('error', r.error); return null; }
  if (r.text !== $('text').value) { $('text').value = r.text; changed(); }
  $('frame').srcdoc = r.html; $('frame').classList.remove('hidden');
  let info = 'Address: ' + esc(r.address) + '<br>Listed under "' + esc(r.list) + '": ' + esc(r.entry);
  if (r.update) info += '<br>Latest Updates: ' + esc(r.update);
  $('preview-info').innerHTML = info;
  const lines = r.problems.concat(r.notes);
  if (lines.length) show('error', 'Publish would stop because of:\n' + lines.join('\n'));
  else if (r.warnings.length) show('warn', r.warnings.join('\n'));
  else $('result').innerHTML = '';
  return r;
}
async function publish() {
  const p = await preview();
  if (!p) return;
  if (p.problems.length || p.notes.length) return;
  const go = await ask('Publish "' + p.title + '" now? This commits ' + p.files.length +
                       ' file(s) and pushes them to GitHub, which puts them on the live site.',
                       [['Publish', true, 'primary'], ['Cancel', false]]);
  if (go !== true) return;
  $('publish').disabled = $('preview').disabled = true;
  $('busy').textContent = 'Publishing… (building, checking, committing, pushing)';
  const r = await api('/api/publish', {key, form: form()});
  $('publish').disabled = $('preview').disabled = false;
  $('busy').textContent = '';
  const log = r.log ? '<details><summary>Git commands run</summary><pre>' + esc(r.log.join('\n')) + '</pre></details>' : '';
  if (!r.ok) { show('error', '', '<b>Not published.</b>\n' + esc(r.error) + log); return; }
  show('ok', '', '<b>Published</b> as commit ' + esc(r.commit) + ' ("' + esc(r.message) + '").<br>' +
       'The live site updates in about a minute: <a href="' + esc(r.url) + '" target="_blank" rel="noopener">' + esc(r.url) + '</a>' +
       (r.warnings && r.warnings.length ? '<br><span class="small">' + esc(r.warnings.join(' ')) + '</span>' : '') +
       '<br><button type="button" id="another">Write another</button>' + log);
  $('another').onclick = startNew;
  key = null; dirty = false; $('saved').textContent = '';
  if (mode === 'edit') { const s = source; await refreshState(); const l = await api('/api/load', {source: s}); fill(l.form); key = l.key; }
  else await refreshState();
}

// ---------------------------------------------------------------- start
async function init() {
  await refreshState();
  fillSections();
  startNew();
  document.querySelectorAll('input, select, textarea').forEach(el => {
    if (el.type === 'file' || el.id === 'filter' || el.id === 'section' || el.closest('#new-section')) return;
    el.addEventListener('input', changed); el.addEventListener('change', changed);
  });
  document.querySelectorAll('input[name=type]').forEach(r => r.addEventListener('change', () => { layout(); fillLists(); }));
  $('section').addEventListener('change', () => {
    if ($('section').value === '__new__') { openNewSection(); return; }
    fillLists(); changed();
  });
  $('ns-name').addEventListener('input', nsUpdate);
  $('ns-folder').addEventListener('input', () => { nsFolderTouched = $('ns-folder').value.trim() !== ''; nsUpdate(); });
  $('ns-create').onclick = nsCreate;
  $('ns-cancel').onclick = () => closeNewSection();
  $('tab-new').onclick = () => { if (mode === 'edit') startNew(); else showTab('new'); };
  $('tab-edit').onclick = () => { showTab('edit'); loadPages(); };
  $('filter').oninput = loadPages;
  $('pick-text').onclick = () => $('text-file').click();
  $('pick-pics').onclick = () => $('pic-files').click();
  $('text-file').onchange = e => { if (e.target.files[0]) loadTextFile(e.target.files[0]); e.target.value = ''; };
  $('pic-files').onchange = e => { addPictures([...e.target.files]); e.target.value = ''; };
  const t = $('text');
  t.addEventListener('dragover', e => { e.preventDefault(); t.classList.add('drop'); });
  t.addEventListener('dragleave', () => t.classList.remove('drop'));
  t.addEventListener('drop', e => {
    const files = [...e.dataTransfer.files]; t.classList.remove('drop');
    if (!files.length) return;
    e.preventDefault();
    const pics = files.filter(f => f.type.startsWith('image/'));
    const texts = files.filter(f => /\.(md|txt|markdown)$/i.test(f.name));
    if (texts.length) loadTextFile(texts[0]);
    if (pics.length) addPictures(pics);
  });
  $('preview').onclick = preview;
  $('publish').onclick = publish;
  api('/api/ping');
  setInterval(() => api('/api/ping'), 30000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) api('/api/ping'); });
  window.addEventListener('pagehide', () => {
    const body = {token: TOKEN, tab: TAB};
    if (dirty) { body.key = key; body.form = form(); }
    navigator.sendBeacon('/api/bye', new Blob([JSON.stringify(body)], {type: 'text/plain'}));
  });
}
init();
</script>
</body>
</html>
'''


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
