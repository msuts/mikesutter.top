"""Build the site's HTML pages from the plain-text files in _content/.

    python _build.py              write every page, so you can preview the
                                  site by opening index.html in a browser
    python _build.py --check      report problems only; write nothing
    python _build.py --site DIR   write the pages, then copy the public site
                                  into DIR (what the deploy workflow does)

Every .html file is generated and none is committed to git (see
.gitignore): GitHub Actions builds them on every push. Never edit an .html
file: the next build overwrites it.

THE PUBLIC SITE
---------------
--site copies exactly these into DIR: index.html, CNAME, LICENSE, the css/
folder, every generated page, and any other file inside a section folder
that is not .html (parks/styles.css, or pictures you add later). Nothing
else is published: not the scripts, _content/, README.md or .github/.

CONTENT FORMAT
--------------
Every file starts with "key: value" header lines, then one blank line, then
the body. Text is used as HTML, so <b>, <em>, <a href="..."> work. A bare &
is turned into &amp; for you, so pasted URLs need no fixing.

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
  text has its own <b>.

_content/<section>/<path>.txt becomes <section>/<path>.html (an article
or a trip report)

    title: Knoebels Trip Report - June 2, 2023    tab, after "Mike Sutter's
                                                  Website - "
    heading: Knoebels - June 2, 2023              optional, the big heading
                                                  (default: title)
    description: Trip report for Knoebels, June 2023.

    Then the text, in blocks separated by blank lines:
      - a block whose lines all start with "- " is a bulleted list
      - a block whose lines all start with "1. ", "2. "... is a numbered list
      - a block that starts with an HTML block tag (<ul>, <div>, <h2>,
        <img>, <blockquote>...) is copied as it is
      - any other block is a paragraph

  The page ends with "Back to <section> Page" and "Home Page" links.

CHECKS
------
Problems that stop the build (exit status 1; --site publishes nothing):
  BROKEN    a link to a page or file that does not exist
  UNLISTED  an article that no section list links to
  ERROR     a content file that cannot be read (exit status 2)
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

INDEX_KEYS = {'title', 'heading', 'description'}
INDEX_SECTIONS = ['Welcome', 'Latest Updates', 'Pages', 'Links']
SECTION_KEYS = {'title', 'heading', 'short', 'description'}
ARTICLE_KEYS = {'title', 'heading', 'description'}

# Written into a new article by _new.py; _publish.py won't publish either.
PLACEHOLDER = 'WRITE HERE.'
DESCRIBE = 'DESCRIBE HERE.'

BLOCK_TAG = re.compile(r'<(ul|ol|li|div|p|h[1-6]|blockquote|table|hr|img|figure|'
                       r'pre|dl|br|iframe|video|audio)\b', re.I)
LIST_UL = re.compile(r'- ')
LIST_OL = re.compile(r'\d+\. ')
BARE_AMP = re.compile(r'&(?!#?[a-zA-Z0-9]+;)')


class ContentError(Exception):
    pass


# ---------------------------------------------------------------- parsing

def read_file(path, allowed_keys):
    """Return (header dict, [(line number, line)] of the body)."""
    name = rel(path)
    with open(path, encoding='utf-8-sig') as f:
        lines = [line.rstrip() for line in f.read().splitlines()]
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
        if key not in header:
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


def render_body(name, body):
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
    def __init__(self):
        self.pages = {}      # output path -> html
        self.problems = []
        self.links = []      # (source name, line, page path, href)
        self.listed = set()  # output paths that a section list links to

    def link(self, name, n, page, href):
        self.links.append((name, n, page, href))

    # ------------------------------------------------------------ index

    def index(self, section_slugs):
        path = os.path.join(CONTENT, 'index.txt')
        name = rel(path)
        page = os.path.join(ROOT, 'index.html')
        header, body = read_file(path, INDEX_KEYS)
        found = {}
        for heading, items in sections_of(body):
            if heading not in INDEX_SECTIONS:
                raise ContentError(f'{name}: unknown section "## {heading}" '
                                   f'(expected: {", ".join(INDEX_SECTIONS)})')
            found[heading] = items

        welcome = ''.join(f'            <p>{amp(l)}</p>\n' for _, l in found.get('Welcome', []))
        updates = page_list(l for _, l in found.get('Latest Updates', []))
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
        header, body = read_file(path, SECTION_KEYS)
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
            lists.append('        <div class="pages-list">\n'
                         f'            <h2>{amp(heading)}</h2>\n'
                         '            <ul>\n'
                         + page_list(lis)
                         + '            </ul>\n'
                         '        </div>\n')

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
        relpath = os.path.relpath(path, os.path.join(CONTENT, slug))[:-4] + '.html'
        page = os.path.normpath(os.path.join(ROOT, slug, relpath))
        header, body = read_file(path, ARTICLE_KEYS)
        text = render_body(name, body)
        for m in re.finditer(r'<a\s[^>]*href="([^"]*)"', text):
            n = next((n for n, l in body if m.group(1) in l), 0)
            self.link(name, n, page, html.unescape(m.group(1)))
        for m in re.finditer(r'<img\s[^>]*src="([^"]*)"', text):
            self.link(name, 0, page, html.unescape(m.group(1)))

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
        return page

    # ------------------------------------------------------------ checks

    def check(self, articles):
        for name, n, page, href in self.links:
            target = href.split('#')[0].split('?')[0]
            if (not target or '://' in target or target.startswith(('/', 'mailto:'))):
                continue
            out = os.path.normpath(os.path.join(os.path.dirname(page), target))
            if out not in self.pages and not is_static(out):
                where = f'{name}:{n}' if n else name
                self.problems.append(f'BROKEN  {where}: "{href}" does not exist')
        for page in articles:
            if page not in self.listed:
                self.problems.append(f'UNLISTED  {rel(page)} is not in any section list')


def is_static(path):
    """True for a file that --site publishes as it is."""
    if not os.path.isfile(path):
        return False
    name = rel(path)
    first = name.split('/')[0]
    if name in SITE_ROOT_FILES or first in SITE_DIRS:
        return True
    return (os.path.isfile(os.path.join(CONTENT, first + '.txt'))
            and not name.endswith('.html')
            and not any(p.startswith(('_', '.')) for p in name.split('/')))


def section_slugs():
    return sorted(f[:-4] for f in os.listdir(CONTENT)
                  if f.endswith('.txt') and f != 'index.txt')


def build():
    """Return ({output path: html}, [problems])."""
    site = Site()
    slugs = section_slugs()
    articles = []
    for slug in slugs:
        header = site.section(slug)
        folder = os.path.join(CONTENT, slug)
        for dirpath, dirnames, files in os.walk(folder):
            dirnames.sort()
            for f in sorted(files):
                if f.endswith('.txt'):
                    articles.append(site.article(os.path.join(dirpath, f), slug, header))
    site.index(slugs)
    site.check(articles)
    return site.pages, site.problems


# ---------------------------------------------------------------- output

def static_files():
    """Paths (relative to ROOT) of the files --site publishes as they are."""
    found = [f for f in SITE_ROOT_FILES if f != 'index.html'
             and os.path.isfile(os.path.join(ROOT, f))]
    tops = SITE_DIRS + section_slugs()
    for top in tops:
        for dirpath, dirnames, files in os.walk(os.path.join(ROOT, top)):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(('_', '.')))
            for f in sorted(files):
                path = os.path.join(dirpath, f)
                if is_static(path):
                    found.append(rel(path))
    return found


def assemble_site(out, pages):
    out = os.path.abspath(out)
    if os.path.exists(out) and os.listdir(out):
        raise ContentError(f'{out} already exists and is not empty; remove it first')
    copied = static_files() + [rel(p) for p in pages]
    for name in copied:
        dest = os.path.join(out, *name.split('/'))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, *name.split('/')), dest)

    # Check the result, so a mistake fails the deploy instead of the site.
    errors = []
    for name in REQUIRED + [rel(p) for p in pages]:
        if not os.path.isfile(os.path.join(out, *name.split('/'))):
            errors.append(f'{name} is missing from the site')
    for dirpath, dirnames, files in os.walk(out):
        for name in dirnames + files:
            if name.startswith(('_', '.')) or name.endswith(('.py', '.txt', '.md')):
                errors.append(f'{os.path.relpath(os.path.join(dirpath, name), out)} '
                              'should not be published')
    if errors:
        raise ContentError('site check failed:\n  ' + '\n  '.join(errors))
    print(f'Site: {len(copied)} files ({len(pages)} pages) in {out}')


def write_pages(pages):
    written = 0
    for path, text in pages.items():
        old = None
        if os.path.exists(path):
            with open(path, encoding='utf-8', errors='replace') as f:
                old = f.read()
        if old != text:
            written += 1
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)
    return written


def main(argv):
    check = '--check' in argv
    site = None
    if '--site' in argv:
        i = argv.index('--site')
        if i + 1 >= len(argv):
            print('ERROR  --site needs a folder name', file=sys.stderr)
            return 2
        site = argv[i + 1]
    try:
        pages, problems = build()
    except ContentError as e:
        print(f'ERROR  {e}', file=sys.stderr)
        return 2

    for p in problems:
        print(p)
    if problems:
        print('Build stopped: fix the lines above.', file=sys.stderr)
        if not check:
            write_pages(pages)
        return 1
    if check:
        print(f'No problems found in {len(pages)} pages.')
        return 0

    written = write_pages(pages)
    print(f'Wrote {written} of {len(pages)} pages.' if written else
          f'All {len(pages)} pages already up to date.')
    if site:
        try:
            assemble_site(site, pages)
        except ContentError as e:
            print(f'ERROR  {e}', file=sys.stderr)
            return 3
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
