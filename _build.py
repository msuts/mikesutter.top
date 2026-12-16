"""Build the site's HTML pages from the files in _content/.

    python _build.py              write every page (and copy the pictures),
                                  so you can preview the site by opening
                                  index.html in a browser
    python _build.py --check      report problems only; write nothing
    python _build.py --site DIR   write the pages, then copy the public site
                                  into DIR (what the deploy workflow does)

Every .html file and every section folder (parks/, thoughts/, ...) is
generated and none is committed to git (see .gitignore): GitHub Actions
builds them on every push. Never edit anything in those folders: the next
build overwrites it.

THE PUBLIC SITE
---------------
--site copies exactly these into DIR: index.html, CNAME, LICENSE, the css/
folder, every generated page, and every other file under _content/<section>/
that is not .txt or .md (pictures, parks/styles.css), at the same path
without the "_content/". Nothing else is published: not the scripts,
_content/ itself, _drafts/, README.md or .github/.

CONTENT FORMAT
--------------
Every file starts with "key: value" header lines, then one blank line, then
the body.

_content/index.txt becomes index.html

    title: Mike Sutter's Website - Stuff I Like    browser tab
    heading: Mike Sutter's Website                 the big heading
    description: My website for all of my interests.

    ## Welcome           one paragraph per line
    ## Latest Updates    one list item per line, newest first
    ## Pages             "Link text | target | note", one per line. The
                         target is a section (parks), a full URL, or empty
                         for a page that does not exist yet. A line with
                         just "-" adds a gap.
    ## Links             "Link text | url", one per line

_content/<section>.txt becomes <section>/<section>_index.html

    title: Thoughts                   tab "Mike Sutter's Website - Thoughts"
                                      and the big heading
    heading: ...                      optional, a different big heading
    short: Parks                      optional, for the "Back to Parks Page"
                                      link on its articles (default: title)
    description: ...                  the meta description

    Here you'll find ...              one paragraph per line, before the
    Newest posts are at the top.      first list

    ## Pages                          a list, under this heading
    Why I made this site | why.html | 2/23/2025

  A list line is "Link text | file | date" (the date is optional), with the
  file relative to the section folder. The link is bold unless the link
  text has its own <b>. A list with no lines yet shows "Nothing here yet."
  The intro paragraphs are optional. To start a section, use "New section..."
  in the form (or _new.plan_section): it writes this file and links the
  section from the homepage.

_content/<section>/<path>.txt or .md becomes <section>/<path>.html (an
article or a trip report)

    title: Knoebels Trip Report - June 2, 2023    tab, after "Mike Sutter's
                                                  Website - "
    heading: Knoebels - June 2, 2023              optional, the big heading
                                                  (default: title)
    description: Trip report for Knoebels, June 2023.

  A .md file's text is Markdown (the version in requirements.txt). The title
  is the page's only <h1>, so "# Heading" becomes <h2>, "## " <h3>, and so on.
  Pictures go in a folder named after the page, next to it:
  _content/parks/trips/250614.Hersheypark/photo.jpg is published as
  parks/trips/250614.Hersheypark/photo.jpg, and the page shows it with
  ![Alt text](250614.Hersheypark/photo.jpg).

  A .txt file's text is used as HTML (so <b>, <em>, <a href="..."> work, and
  a bare & is turned into &amp; for you), in blocks separated by blank lines:
    - a block whose lines all start with "- " is a bulleted list
    - a block whose lines all start with "1. ", "2. "... is a numbered list
    - a block that starts with an HTML block tag (<ul>, <div>, <h2>, <img>,
      <blockquote>...) is copied as it is
    - any other block is a paragraph

  The page ends with "Back to <section> Page" and "Home Page" links.

CHECKS
------
Problems that stop the build (exit status 1; --site publishes nothing):
  BROKEN    a link or picture that points to a page or file that does not exist
  UNLISTED  an article that no section list links to
  ERROR     a content file that cannot be read (exit status 2)
Warnings only:
  WARN      a picture over 500 KB, a JPEG or PNG that still has hidden data
            (EXIF location, camera...; see _pictures.py), or a Markdown
            version that differs from requirements.txt
"""

import html
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CONTENT = os.path.join(ROOT, '_content')

SITE_NAME = "Mike Sutter's Website"
SITE_ROOT_FILES = ['index.html', 'CNAME', 'LICENSE']
SITE_DIRS = ['css']
REQUIRED = ['index.html', 'CNAME', 'css/main.css']
ARTICLE_EXTS = ('.txt', '.md')
BIG_PICTURE = 500 * 1024

INDEX_KEYS = {'title', 'heading', 'description'}
INDEX_SECTIONS = ['Welcome', 'Latest Updates', 'Pages', 'Links']
SECTION_KEYS = {'title', 'heading', 'short', 'description'}
ARTICLE_KEYS = {'title', 'heading', 'description'}

# Written into a new article by _new.py; _publish.py won't publish either.
PLACEHOLDER = 'WRITE HERE.'
DESCRIBE = 'DESCRIBE HERE.'
EMPTY_LIST = 'Nothing here yet.'  # shown under a section list with no entries

BLOCK_TAG = re.compile(r'<(ul|ol|li|div|p|h[1-6]|blockquote|table|hr|img|figure|'
                       r'pre|dl|br|iframe|video|audio)\b', re.I)
LIST_UL = re.compile(r'- ')
LIST_OL = re.compile(r'\d+\. ')
BARE_AMP = re.compile(r'&(?!#?[a-zA-Z0-9]+;)')
MARKDOWN_EXTENSIONS = ['fenced_code', 'sane_lists', 'toc']
MARKDOWN_CONFIG = {'toc': {'baselevel': 2}}


class ContentError(Exception):
    pass


# ---------------------------------------------------------------- parsing

def parse(name, text, allowed_keys):
    """Return (header dict, [(line number, line)] of the body)."""
    lines = [line.rstrip() for line in text.lstrip('﻿').splitlines()]
    header = {}
    i = 0
    while i < len(lines) and lines[i].strip():
        key, sep, value = lines[i].partition(':')
        key = key.strip().lower()
        if not sep or key not in allowed_keys:
            raise ContentError(f'{name}:{i + 1}: expected one of '
                               f'{", ".join(sorted(allowed_keys))}: "{lines[i]}"')
        header[key] = value.strip()
        i += 1
    for key in ('title', 'description'):
        if not header.get(key):
            raise ContentError(f'{name}: missing "{key}:" line')
    return header, list(enumerate(lines[i:], start=i + 1))


def sections_of(body):
    """[(heading or None, [(n, stripped line)])], ignoring blank lines."""
    found = []
    current = None
    for n, line in body:
        if line.startswith('## '):
            current = (line[3:].strip(), [])
            found.append(current)
        elif line.strip():
            if current is None:
                current = (None, [])
                found.append(current)
            current[1].append((n, line.strip()))
    return found


def fields(name, n, line, count):
    """Split "a | b | c" into `count` stripped fields (missing ones empty)."""
    parts = [p.strip() for p in line.split('|')]
    if len(parts) < 2 or len(parts) > count or not parts[0]:
        raise ContentError(f'{name}:{n}: expected '
                           + ' | '.join(['Link text', 'target', 'note'][:count])
                           + f': "{line}"')
    return parts + [''] * (count - len(parts))


def blocks(body):
    """Split body lines into [(first line number, [lines])] on blank lines."""
    out = []
    current = None
    for n, line in body:
        if line.strip():
            if current is None:
                current = (n, [])
                out.append(current)
            current[1].append(line)
        else:
            current = None
    return out


def render_text(name, body):
    """The .txt format: text is HTML, blank lines separate blocks."""
    out = []
    for n, lines in blocks(body):
        stripped = [l.strip() for l in lines]
        if BLOCK_TAG.match(stripped[0]):
            out.append('\n'.join(lines))
        elif all(LIST_UL.match(l) for l in stripped):
            out.append('<ul>\n' + ''.join(f'<li>{l[2:].strip()}</li>\n'
                                          for l in stripped) + '</ul>')
        elif all(LIST_OL.match(l) for l in stripped):
            out.append('<ol>\n' + ''.join(f'<li>{l.split(". ", 1)[1].strip()}</li>\n'
                                          for l in stripped) + '</ol>')
        elif any(LIST_UL.match(l) or LIST_OL.match(l) for l in stripped[1:]):
            raise ContentError(f'{name}:{n}: a list starts inside a paragraph; '
                               'put a blank line before the list')
        else:
            out.append('<p>' + '\n'.join(stripped) + '</p>')
    return amp('\n'.join(out) + '\n') if out else ''


_markdown = None


def markdown_module():
    """Import the markdown package only when a .md page needs it, so a site
    of .txt pages still builds with the standard library alone."""
    global _markdown
    if _markdown is None:
        try:
            import markdown
        except ImportError:
            raise ContentError(
                'pages written in Markdown need the markdown package. Run '
                '"New Post.bat" once, or: python -m pip install --user -r requirements.txt')
        _markdown = markdown
    return _markdown


def markdown_version_warning():
    """A WARN line if the installed markdown differs from requirements.txt."""
    if _markdown is None:
        return None
    try:
        with open(os.path.join(ROOT, 'requirements.txt'), encoding='utf-8') as f:
            want = re.search(r'^markdown==(\S+)', f.read(), re.M | re.I)
    except OSError:
        return None
    have = getattr(_markdown, '__version__', '?')
    if want and want.group(1) != have:
        return (f'WARN  markdown {have} is installed but requirements.txt asks for '
                f'{want.group(1)}: the live site may render differently. Run '
                '"New Post.bat" or: python -m pip install --user -r requirements.txt')
    return None


def render_markdown(body):
    markdown = markdown_module()
    text = '\n'.join(line for _, line in body).strip('\n')
    if not text:
        return ''
    return markdown.markdown(text, extensions=MARKDOWN_EXTENSIONS,
                             extension_configs=MARKDOWN_CONFIG) + '\n'


def amp(text):
    return BARE_AMP.sub('&amp;', text)


def attr(value):
    return amp(value).replace('"', '&quot;')


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, '/')


def href_from(page, target):
    """Relative link from output file `page` to output file `target`."""
    link = os.path.relpath(target, os.path.dirname(page)).replace(os.sep, '/')
    return link if link.startswith('../') else './' + link


def output_path(source):
    """_content/parks/trips/x.md -> parks/trips/x.html (absolute paths)."""
    base, ext = os.path.splitext(os.path.relpath(source, CONTENT))
    if ext in ARTICLE_EXTS:
        return os.path.normpath(os.path.join(ROOT, base + '.html'))
    return os.path.normpath(os.path.join(ROOT, base + ext))


def article_sources(slug, overrides=None):
    """Every article source of a section: on disk, plus new ones in overrides."""
    overrides = overrides or {}
    folder = os.path.join(CONTENT, slug)
    found = set()
    for dirpath, dirnames, files in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(('_', '.'))]
        for f in files:
            if f.endswith(ARTICLE_EXTS) and not f.startswith(('_', '.')):
                found.add(os.path.normpath(os.path.join(dirpath, f)))
    for path in overrides:
        if path.startswith(folder + os.sep) and path.endswith(ARTICLE_EXTS):
            found.add(os.path.normpath(path))
    return sorted(p for p in found if overrides.get(p, '') is not None)


def section_assets(slug):
    """{output path: source path} for the non-article files of a section."""
    found = {}
    folder = os.path.join(CONTENT, slug)
    for dirpath, dirnames, files in os.walk(folder):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(('_', '.')))
        for f in sorted(files):
            if not f.endswith(ARTICLE_EXTS) and not f.startswith(('_', '.')):
                src = os.path.join(dirpath, f)
                found[output_path(src)] = src
    return found


# ---------------------------------------------------------------- templates

def head(title, description, page):
    css = href_from(page, os.path.join(ROOT, 'css', 'main.css'))
    if css.startswith('./'):
        css = css[2:]
    return (
        '<!DOCTYPE html>\n'
        '<html lang="en">\n'
        '<head>\n'
        '    <meta charset="UTF-8">\n'
        '    <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        f'    <title>{amp(title)}</title>\n'
        f'    <meta name="description" content="{attr(description)}">\n'
        f'    <link rel="stylesheet" href="{css}">\n'
        '</head>\n'
    )


def footer(links):
    return ('        <div class="back-button">\n'
            + ''.join(f'            <p><a href="{h}">{amp(t)}</a></p>\n' for t, h in links)
            + '        </div>\n')


def page_list(items):
    return ''.join(f'                <li>{amp(item)}</li>\n' for item in items)


def list_item(text, href, note):
    link = f'<a href="{attr(href)}">{text}</a>'
    if '<b>' not in text.lower():
        link = f'<b>{link}</b>'
    return link + (f' - {note}' if note else '')


# ---------------------------------------------------------------- pages

class Site:
    """One build. `overrides` maps an absolute source path to the text to use
    instead of the file (None: as if deleted), so the form can preview and
    check unsaved text; `extra_assets` maps output paths to picture files
    that are not in _content/ yet (the form's drafts)."""

    def __init__(self, overrides=None, extra_assets=None):
        self.overrides = {os.path.normpath(k): v for k, v in (overrides or {}).items()}
        self.pages = {}      # output path -> html
        self.assets = {}     # output path -> source file to copy
        self.extra_assets = {os.path.normpath(k): v for k, v in (extra_assets or {}).items()}
        self.problems = []
        self.warnings = []
        self.links = []      # (source name, line, page path, href)
        self.listed = set()  # output paths that a section list links to
        self.articles = []   # output paths of articles

    def read(self, path):
        path = os.path.normpath(path)
        if path in self.overrides:
            if self.overrides[path] is None:
                raise ContentError(f'{rel(path)} does not exist')
            return self.overrides[path]
        with open(path, encoding='utf-8-sig') as f:
            return f.read()

    def link(self, name, n, page, href):
        self.links.append((name, n, page, href))

    # ------------------------------------------------------------ index

    def index(self, section_slugs):
        path = os.path.join(CONTENT, 'index.txt')
        name = rel(path)
        page = os.path.join(ROOT, 'index.html')
        header, body = parse(name, self.read(path), INDEX_KEYS)
        found = {}
        for heading, items in sections_of(body):
            if heading not in INDEX_SECTIONS:
                raise ContentError(f'{name}: unknown section "## {heading}" '
                                   f'(expected: {", ".join(INDEX_SECTIONS)})')
            found[heading] = items

        welcome = ''.join(f'            <p>{amp(l)}</p>\n' for _, l in found.get('Welcome', []))
        updates = page_list(l for _, l in found.get('Latest Updates', []))
        for n, line in found.get('Latest Updates', []):
            for m in re.finditer(r'<a\s[^>]*href="([^"]*)"', line):
                self.link(name, n, page, html.unescape(m.group(1)))
        pages = []
        for n, line in found.get('Pages', []):
            if line == '-':
                pages.append('                <br>\n')
                continue
            text, target, note = fields(name, n, line, 3)
            if not target or '://' in target:
                href = target
            else:
                if target not in section_slugs:
                    self.problems.append(f'BROKEN  {name}:{n}: no _content/{target}.txt '
                                         f'for "{text}"')
                href = f'./{target}/{target}_index.html'
            pages.append(f'                <li>{amp(list_item(text, href, note))}</li>\n')
        links = []
        for n, line in found.get('Links', []):
            text, url, _ = fields(name, n, line, 2) + ['']
            links.append(f'            <p><a href="{attr(url)}" target="_blank" '
                         f'rel="noopener noreferrer">{amp(text)}</a></p>\n')

        self.pages[page] = (
            head(header['title'], header['description'], page)
            + '<body>\n'
            '    <div id="container" class="index-page">\n'
            f'        <h1>{amp(header.get("heading", header["title"]))}</h1>\n'
            '        <div class="blurb">\n'
            + welcome
            + '        </div>\n'
            '        <div class="latest-updates">\n'
            '            <h2>Latest Updates</h2>\n'
            '            <ul>\n'
            + updates
            + '            </ul>\n'
            '        </div>\n'
            '        <div class="pages-list">\n'
            '            <h2>Pages</h2>\n'
            '            <ul>\n'
            + ''.join(pages)
            + '            </ul>\n'
            '        </div>\n'
            '        <br>\n'
            '        <div class="contact-button">\n'
            + ''.join(links)
            + '        </div>\n'
            '    </div>\n'
            '</body>\n'
            '</html>\n'
        )

    # ------------------------------------------------------------ sections

    def section(self, slug):
        path = os.path.join(CONTENT, slug + '.txt')
        name = rel(path)
        folder = os.path.join(ROOT, slug)
        page = os.path.join(folder, f'{slug}_index.html')
        header, body = parse(name, self.read(path), SECTION_KEYS)
        parts = sections_of(body)

        blurb = ''
        if parts and parts[0][0] is None:
            blurb = ''.join(f'            <p>{amp(l)}</p>\n' for _, l in parts.pop(0)[1])
        lists = []
        for heading, items in parts:
            lis = []
            for n, line in items:
                text, target, date = fields(name, n, line, 3)
                out = os.path.normpath(os.path.join(folder, target))
                self.listed.add(out)
                self.link(name, n, page, target)
                lis.append(list_item(text, target, date))
            items_html = ('            <ul>\n' + page_list(lis) + '            </ul>\n'
                          if lis else f'            <p>{EMPTY_LIST}</p>\n')
            lists.append('        <div class="pages-list">\n'
                         f'            <h2>{amp(heading)}</h2>\n'
                         + items_html
                         + '        </div>\n')

        self.pages[page] = (
            head(f'{SITE_NAME} - {header["title"]}', header['description'], page)
            + '<body>\n'
            '    <div id="container" class="index-page">\n'
            f'        <h1>{amp(header.get("heading", header["title"]))}</h1>\n'
            '        <div class="blurb">\n'
            + blurb
            + '        </div>\n'
            + ''.join(lists)
            + '        <br>\n'
            + footer([('Home Page', '/')])
            + '    </div>\n'
            '</body>\n'
            '</html>\n'
        )
        return header

    # ------------------------------------------------------------ articles

    def article(self, path, slug, section_header):
        name = rel(path)
        page = output_path(path)
        if page in self.pages:
            raise ContentError(f'{name}: another file already makes {rel(page)} '
                               '(a .txt and a .md with the same name?)')
        header, body = parse(name, self.read(path), ARTICLE_KEYS)
        text = render_markdown(body) if path.endswith('.md') else render_text(name, body)
        for m in re.finditer(r'<(a|img)\s[^>]*(?:href|src)="([^"]*)"', text):
            found = html.unescape(m.group(2))
            n = next((n for n, l in body if m.group(2) in l or found in l), 0)
            self.link(name, n, page, found)

        back = section_header.get('short', section_header['title'])
        index = os.path.join(ROOT, slug, f'{slug}_index.html')
        self.pages[page] = (
            head(f'{SITE_NAME} - {header["title"]}', header['description'], page)
            + '<body>\n'
            '    <div id="container">\n'
            f'        <h1>{amp(header.get("heading", header["title"]))}</h1>\n'
            '\n'
            + text
            + '\n'
            + footer([(f'Back to {back} Page', href_from(page, index)),
                      ('Home Page', '/')])
            + '    </div>\n'
            '</body>\n'
            '</html>\n'
        )
        self.articles.append(page)
        return page

    # ------------------------------------------------------------ checks

    def check(self):
        for name, n, page, href in self.links:
            target = href.split('#')[0].split('?')[0]
            if (not target or '://' in target or target.startswith(('/', 'mailto:', 'data:'))):
                continue
            out = os.path.normpath(os.path.join(os.path.dirname(page), target))
            if out not in self.pages and out not in self.assets and not is_static(out):
                where = f'{name}:{n}' if n else name
                self.problems.append(f'BROKEN  {where}: "{href}" does not exist')
        for page in self.articles:
            if page not in self.listed:
                self.problems.append(f'UNLISTED  {rel(page)} is not in any section list')
        import _pictures
        for out, src in sorted(self.assets.items()):
            if os.path.getsize(src) > BIG_PICTURE:
                self.warnings.append(f'WARN  {rel(out)} is {os.path.getsize(src) // 1024} KB '
                                     '(over 500 KB): it will load slowly')
            if os.path.splitext(src)[1].lower() in ('.jpg', '.jpeg', '.png'):
                with open(src, 'rb') as f:
                    found = _pictures.metadata(f.read())
                if found:
                    self.warnings.append(
                        f'WARN  {rel(out)} has hidden data ({", ".join(found)}), which can '
                        'include where and with what it was taken: add pictures with the '
                        'form, which removes it')
        version = markdown_version_warning()
        if version:
            self.warnings.append(version)


def is_static(path):
    """True for a file outside _content/ that --site publishes as it is."""
    if not os.path.isfile(path):
        return False
    name = rel(path)
    return name in SITE_ROOT_FILES or name.split('/')[0] in SITE_DIRS


def section_slugs():
    return sorted(f[:-4] for f in os.listdir(CONTENT)
                  if f.endswith('.txt') and f != 'index.txt')


def build(overrides=None, extra_assets=None):
    """Build every page in memory and check the result; returns the Site,
    with .pages, .assets, .problems and .warnings."""
    site = Site(overrides, extra_assets)
    slugs = section_slugs()
    for slug in slugs:
        header = site.section(slug)
        site.assets.update(section_assets(slug))
        for path in article_sources(slug, site.overrides):
            site.article(path, slug, header)
    site.assets.update(site.extra_assets)
    site.index(slugs)
    site.check()
    return site


# ---------------------------------------------------------------- output

def static_files():
    """Paths (relative to ROOT) of the files outside _content/ that --site
    publishes as they are."""
    found = [f for f in SITE_ROOT_FILES if f != 'index.html'
             and os.path.isfile(os.path.join(ROOT, f))]
    for top in SITE_DIRS:
        for dirpath, dirnames, files in os.walk(os.path.join(ROOT, top)):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(('_', '.')))
            for f in sorted(files):
                if not f.startswith(('_', '.')):
                    found.append(rel(os.path.join(dirpath, f)))
    return found


def assemble_site(out, site):
    out = os.path.abspath(out)
    if os.path.exists(out) and os.listdir(out):
        raise ContentError(f'{out} already exists and is not empty; remove it first')
    copies = [(os.path.join(ROOT, *n.split('/')), n) for n in static_files()]
    copies += [(p, rel(p)) for p in site.pages]
    copies += [(src, rel(o)) for o, src in site.assets.items()]
    for src, name in copies:
        dest = os.path.join(out, *name.split('/'))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(src, dest)

    # Check the result, so a mistake fails the deploy instead of the site.
    errors = []
    for name in REQUIRED + [rel(p) for p in site.pages] + [rel(o) for o in site.assets]:
        if not os.path.isfile(os.path.join(out, *name.split('/'))):
            errors.append(f'{name} is missing from the site')
    for dirpath, dirnames, files in os.walk(out):
        for name in dirnames + files:
            if name.startswith(('_', '.')) or name.endswith(('.py', '.txt', '.md')):
                errors.append(f'{os.path.relpath(os.path.join(dirpath, name), out)} '
                              'should not be published')
    if errors:
        raise ContentError('site check failed:\n  ' + '\n  '.join(errors))
    print(f'Site: {len(copies)} files ({len(site.pages)} pages, '
          f'{len(site.assets)} other files from _content/) in {out}')


def write_pages(site):
    """Write the pages and copy the _content/ files into the working tree (all
    git-ignored), so the site can be previewed by opening index.html."""
    written = 0
    for path, text in site.pages.items():
        old = None
        if os.path.exists(path):
            with open(path, encoding='utf-8', errors='replace') as f:
                old = f.read()
        if old != text:
            written += 1
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)
    for out, src in site.assets.items():
        if src in site.extra_assets.values():
            continue  # a draft picture: not part of the site yet
        if (not os.path.exists(out) or os.path.getsize(out) != os.path.getsize(src)
                or os.path.getmtime(out) < os.path.getmtime(src)):
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copy2(src, out)
    return written


def main(argv):
    check = '--check' in argv
    out = None
    if '--site' in argv:
        i = argv.index('--site')
        if i + 1 >= len(argv):
            print('ERROR  --site needs a folder name', file=sys.stderr)
            return 2
        out = argv[i + 1]
    try:
        site = build()
    except ContentError as e:
        print(f'ERROR  {e}', file=sys.stderr)
        return 2

    for p in site.warnings + site.problems:
        print(p)
    if site.problems:
        print('Build stopped: fix the lines above.', file=sys.stderr)
        if not check:
            write_pages(site)
        return 1
    if check:
        print(f'No problems found in {len(site.pages)} pages.')
        return 0

    written = write_pages(site)
    print(f'Wrote {written} of {len(site.pages)} pages.' if written else
          f'All {len(site.pages)} pages already up to date.')
    if out:
        try:
            assemble_site(out, site)
        except ContentError as e:
            print(f'ERROR  {e}', file=sys.stderr)
            return 3
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
