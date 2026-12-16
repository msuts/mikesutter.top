"""Start a new trip report or article, list it on the site, add a dated
Latest Updates line, and open it in your editor. (The form, "New Post.bat",
does the same from a web page.)

Trip report (Roller Coasters page, Trip Reports list):
    python _new.py trip "<Park>" <date> [<last date>] [options]
Article in a section (parks, thoughts, videogames, ...):
    python _new.py <section> "<Title>" [options]

Dates are 2025-06-14 or 6/14/2025.

Trip report options:
    --and              two dates that are not one trip in a row: write
                       "July 14 and 16" instead of "July 14 - 16"
    --slug Name        the file name after the date (default: the park in
                       CamelCase: "Six Flags America" -> SixFlagsAmerica)
Article options (--description works for a trip report too):
    --slug name        the file name (default: from the title, e.g.
                       why-i-made-this-site)
    --list "Heading"   which list on the section page (needed only when the
                       section has more than one list to choose from)
    --description "…"  the meta description (default: a DESCRIBE HERE
                       placeholder, which _publish.py won't let you publish)
    --date <date>      the date shown in the list (default: today)
Both:
    --md               write the page in Markdown (a .md file) instead of
                       the .txt format
    --update "text"    the Latest Updates text (default: "Added a trip report
                       for <park>." or "New <section> article: <title>.",
                       linked to the new page); today's date goes in front,
                       and only the newest 5 lines are kept
    --no-update        don't add a Latest Updates line
    --no-open          don't open the new file in your editor

Example:

    python _new.py trip "Hersheypark" 2025-06-14 2025-06-15

  1. creates _content/parks/trips/250614.Hersheypark.txt containing
         title: Hersheypark Trip Report - June 14 and 15, 2025
         heading: Hersheypark - June 14 and 15, 2025
         description: Trip report for Hersheypark, June 2025.

         WRITE HERE.
  2. adds "Hersheypark | trips/250614.Hersheypark.html | 6/14 and 6/15/2025"
     to "## Trip Reports" in _content/parks.txt, in date order
  3. adds "<b>12/16/2026</b> - Added a trip report for Hersheypark." (linked,
     with today's date) at the top of Latest Updates in _content/index.txt
  4. rebuilds the pages with _build.py, so you can preview them
  5. opens the new file in your default editor for .txt files

The page becomes parks/trips/250614.Hersheypark.html. Replace WRITE HERE
with the report (see the notes at the top of _build.py for the format).

A new section (its page, listed on the homepage):
    python _new.py --new-section "<Name>" <folder> ["<homepage description>"]
                   [--intro "text"]
If the homepage has a plain entry with that name (no link yet), it becomes
the link and keeps its description. Then add articles with
python _new.py <folder> "<Title>".

For other scripts: plan_new(), plan_edit() and plan_section() work out every
file change without writing anything, and apply() writes them.
"""

import argparse
import datetime
import os
import re
import subprocess
import sys
import unicodedata

ROOT = os.path.dirname(os.path.abspath(__file__))
CONTENT = os.path.join(ROOT, '_content')
TRIP_SECTION = 'parks'
TRIP_LIST = 'Trip Reports'
TRIP_FOLDER = 'trips'
KEEP_UPDATES = 5
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
          'August', 'September', 'October', 'November', 'December']

sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
import _build  # noqa: E402


class Refused(Exception):
    pass


# ---------------------------------------------------------------- text

def plain(text):
    text = unicodedata.normalize('NFKD', text)
    return ''.join(c for c in text if not unicodedata.combining(c))


def slugify(text):
    """'Why I Made This Site' -> 'why-i-made-this-site'."""
    text = plain(re.sub(r'<[^>]+>', '', text)).casefold().replace('&', ' and ')
    text = re.sub(r"['’\".]", '', text)
    return re.sub(r'[^a-z0-9]+', '-', text).strip('-')


def camel(text):
    """'Six Flags America' -> 'SixFlagsAmerica', the trip report naming."""
    text = re.sub(r"['’]", '', plain(text)).replace('&', 'And')
    return ''.join(w[:1].upper() + w[1:] for w in re.split(r'[^A-Za-z0-9]+', text))


def parse_date(text):
    if isinstance(text, datetime.date):
        return text
    for fmt in ('%Y-%m-%d', '%m/%d/%Y'):
        try:
            return datetime.datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    raise Refused(f'"{text}" is not a date like 2025-06-14 or 6/14/2025')


def short(d):
    return f'{d.month}/{d.day}/{d.year}'


def long(d, year=True):
    return f'{MONTHS[d.month - 1]} {d.day}' + (f', {d.year}' if year else '')


def trip_dates(first, last, use_and):
    """(heading text, list text) in the style the site already uses:
    June 9, 2023 / 6/9/2023; June 4 and 5, 2023 / 6/4 and 6/5/2023;
    July 19 - 21, 2024 / 7/19 thru 7/21/2024."""
    if last is None or last == first:
        return long(first), short(first)
    if last < first:
        raise Refused('the last date is before the first')
    joined = use_and or (last - first).days == 1
    word, listword = (' and ', ' and ') if joined else (' - ', ' thru ')
    if first.year != last.year:
        return long(first) + word + long(last), short(first) + listword + short(last)
    listed = f'{first.month}/{first.day}{listword}{short(last)}'
    if first.month == last.month:
        return f'{long(first, False)}{word}{last.day}, {last.year}', listed
    return f'{long(first, False)}{word}{long(last)}', listed


def auto_description(body, limit=150):
    """The first sentence of the text, as plain text, for a page that has no
    description: Markdown and HTML marks removed, cut at about `limit`."""
    text = re.sub(r'```.*?```', ' ', body, flags=re.S)
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', text)              # pictures
    text = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', text)           # links
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'^\s{0,3}(#+|>|[-*+]|\d+\.)\s+', ' ', text, flags=re.M)
    text = re.sub(r'[*_`]+', '', text)
    text = ' '.join(text.split())
    if not text:
        return ''
    m = re.match(r'(.+?[.!?])(\s|$)', text)
    sentence = m.group(1) if m else text
    if len(sentence) > limit:
        sentence = sentence[:limit].rsplit(' ', 1)[0].rstrip(',;:') + '…'
    return sentence


# ---------------------------------------------------------------- files

def read_text(path):
    with open(path, encoding='utf-8-sig') as f:
        return f.read()


def read_lines(path):
    return read_text(path).splitlines()


def text_of(lines):
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return '\n'.join(lines) + '\n'


def header_value(lines, key):
    for line in lines:
        if not line.strip():
            break
        k, _, v = line.partition(':')
        if k.strip().lower() == key:
            return v.strip()
    return None


def lists(lines):
    """{heading: (heading index, [entry indexes])} for a section file."""
    found = {}
    current = None
    for i, line in enumerate(lines):
        if line.startswith('## '):
            current = line[3:].strip()
            found[current] = (i, [])
        elif line.strip() and current:
            found[current][1].append(i)
    return found


def entry_parts(line):
    return [p.strip() for p in line.split('|')]


def entry_file(line):
    parts = entry_parts(line)
    return parts[1] if len(parts) > 1 else ''


def trip_date(line):
    """'250614' from 'Park | trips/250614.Park.html | ...', or None."""
    m = re.match(r'(\d{6})\.', os.path.basename(entry_file(line)))
    return m.group(1) if m else None


def add_to_list(lines, heading, new_line):
    """Put new_line in the list, which is newest first: a trip report goes
    above the first older trip report (by the date in its file name), so a
    late write-up of an old trip lands in its place; an article goes on top."""
    found = lists(lines)
    h, entries = found[heading]
    target = entry_file(new_line)
    for i in entries:
        if entry_file(lines[i]) == target:
            raise Refused(f'the {heading} list already has {target}')
    pos = h + 1
    new_date = trip_date(new_line)
    if new_date:
        older = [i for i in entries if (trip_date(lines[i]) or '') < new_date]
        pos = older[0] if older else (entries[-1] + 1 if entries else h + 1)
    lines.insert(pos, new_line)


def add_update(lines, text, today):
    try:
        h = lines.index('## Latest Updates')
    except ValueError:
        raise Refused('_content/index.txt has no "## Latest Updates" section')
    end = h + 1
    while end < len(lines) and not lines[end].startswith('## '):
        end += 1
    items = [l for l in lines[h + 1:end] if l.strip()]
    items = [f'<b>{short(today)}</b> - {text.strip()}'] + items
    lines[h + 1:end] = items[:KEEP_UPDATES] + ['']


def open_in_editor(path):
    try:
        if hasattr(os, 'startfile'):
            os.startfile(path)
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', path])
        else:
            subprocess.Popen(['xdg-open', path])
    except OSError as e:
        print(f'Could not open an editor ({e}); open the file yourself.')


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, '/')


def header_lines(title, heading, description):
    out = [f'title: {title}']
    if heading and heading != title:
        out.append(f'heading: {heading}')
    out.append(f'description: {description}')
    return out


def picture_folder(page):
    """The folder for a page's pictures, relative to the page:
    parks/trips/250614.Hersheypark.html -> '250614.Hersheypark'."""
    return os.path.splitext(os.path.basename(page))[0]


def clean_line(value, what):
    value = (value or '').strip()
    if '\n' in value or '\r' in value:
        raise Refused(f'the {what} must be one line')
    return value


# ---------------------------------------------------------------- plans

class Plan:
    """Every change one new or edited page makes. Nothing is written until
    apply(plan)."""

    def __init__(self):
        self.kind = ''          # 'trip', 'article' or 'edit'
        self.section = ''       # section slug, e.g. parks
        self.source = ''        # absolute path of the page's content file
        self.page = ''          # absolute path of the generated page
        self.list_name = ''     # the section list it is in
        self.entry = ''         # its line in that list
        self.update = ''        # the Latest Updates line added, if any
        self.title = ''
        self.files = {}         # absolute path -> new text
        self.created = []       # paths in files that do not exist yet

    @property
    def message_kind(self):
        return 'changed' if self.kind == 'edit' else 'new'


def section_paths(section):
    path = os.path.join(CONTENT, section + '.txt')
    if not os.path.isfile(path):
        raise Refused(f'no section "{section}": expected trip or one of '
                      + ', '.join(_build.section_slugs()))
    return path


def plan_new(kind, name, dates=(), *, use_and=False, slug=None, list_name=None,
             description=None, date=None, update=None, no_update=False,
             body=None, ext='.txt', title=None, today=None):
    """Work out a new trip report (kind 'trip') or article (kind = a section
    slug). Raises Refused with the reason if it cannot be made."""
    today = today or datetime.date.today()
    trip = kind == 'trip'
    plan = Plan()
    plan.kind = 'trip' if trip else 'article'
    plan.section = section = TRIP_SECTION if trip else kind
    name = clean_line(name, 'park' if trip else 'title')
    if not name or '|' in name:
        raise Refused(f'the {"park" if trip else "title"} must be filled in '
                      'and cannot contain "|"')
    if update and no_update:
        raise Refused('use --update or --no-update, not both')
    if ext not in _build.ARTICLE_EXTS:
        raise Refused(f'the file type must be one of {", ".join(_build.ARTICLE_EXTS)}')
    section_path = section_paths(section)
    section_lines = read_lines(section_path)
    found = lists(section_lines)

    if trip:
        dates = [d for d in dates if d]
        if not 1 <= len(dates) <= 2:
            raise Refused('a trip report needs a first date and, optionally, a last date')
        if list_name or date:
            raise Refused('a trip report gets its list and date from the park and dates')
        first = parse_date(dates[0])
        last = parse_date(dates[1]) if len(dates) > 1 else None
        when, listed = trip_dates(first, last, use_and)
        stem = slug or camel(name)
        if not re.fullmatch(r'[A-Za-z0-9-]+', stem):
            raise Refused(f'the file name should be letters and digits, like {camel(name)}')
        target = f'{TRIP_FOLDER}/{first:%y%m%d}.{stem}.html'
        heading = f'{name} - {when}'
        plan.title = clean_line(title, 'title') or f'{name} Trip Report - {when}'
        description = clean_line(description, 'description') or \
            f'Trip report for {name}, {MONTHS[first.month - 1]} {first.year}.'
        if TRIP_LIST not in found:
            raise Refused(f'_content/{section}.txt has no "## {TRIP_LIST}" list')
        plan.list_name = TRIP_LIST
        plan.entry = f'{name} | {target} | {listed}'
        default_update = f'Added a trip report for {name}.'
        link_text = name
    else:
        if dates:
            raise Refused('only a trip report takes dates; use --date for an article')
        if use_and:
            raise Refused('--and is only for trip reports')
        if list_name:
            if list_name not in found:
                raise Refused(f'_content/{section}.txt has no "## {list_name}" list '
                              f'(it has: {", ".join(found) or "none"})')
            plan.list_name = list_name
        else:
            choices = [h for h in found if not (section == TRIP_SECTION and h == TRIP_LIST)]
            if len(choices) != 1:
                raise Refused(f'_content/{section}.txt has '
                              + (f'lists {", ".join(choices)}: choose one'
                                 if choices else 'no "## " list to put the article in'))
            plan.list_name = choices[0]
        # Put the file in the folder this list already uses (parks: writings/).
        folders = {os.path.dirname(entry_file(section_lines[i]))
                   for i in found[plan.list_name][1]}
        folder = folders.pop() if len(folders) == 1 else ''
        stem = slug or slugify(name)
        if not stem or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', stem):
            raise Refused(f'the file name should look like {slugify(name) or "my-article"}')
        target = f'{folder}/{stem}.html' if folder else f'{stem}.html'
        plan.title = name
        heading = name
        description = clean_line(description, 'description') or _build.DESCRIBE
        plan.entry = f'{name} | {target} | {short(parse_date(date) if date else today)}'
        back = header_value(section_lines, 'short') or header_value(section_lines, 'title')
        default_update = f'New {back} article: {name}.'
        link_text = name

    plan.page = os.path.normpath(os.path.join(ROOT, section, *target.split('/')))
    plan.source = os.path.join(CONTENT, section, *target[:-5].split('/')) + ext
    for other in _build.ARTICLE_EXTS:
        existing = os.path.splitext(plan.source)[0] + other
        if os.path.exists(existing):
            raise Refused(f'{rel(existing)} already exists')
    add_to_list(section_lines, plan.list_name, plan.entry)

    text = '\n'.join(header_lines(plan.title, heading, description)) + '\n\n'
    text += (body.strip('\n') + '\n') if body and body.strip() else _build.PLACEHOLDER + '\n'
    plan.files[plan.source] = text
    plan.created.append(plan.source)
    plan.files[section_path] = text_of(section_lines)

    if not no_update:
        index_path = os.path.join(CONTENT, 'index.txt')
        index_lines = read_lines(index_path)
        link = f'./{rel(plan.page)}'
        line = clean_line(update, 'Latest Updates text') or \
            default_update.replace(f' {link_text}.', f' <a href="{link}">{link_text}</a>.')
        add_update(index_lines, line, today)
        plan.update = index_lines[index_lines.index('## Latest Updates') + 1]
        plan.files[index_path] = text_of(index_lines)
    return plan


SECTION_LIST = 'Articles'
# Folder names a section cannot have: used by other files, or by _new.py
# itself ("trip" is the trip report command).
RESERVED = {'css', 'tests', 'trip', 'trips', 'content', 'drafts', 'site', 'index',
            'cname', 'license', 'readme', 'github'}


def homepage_entries(lines=None):
    """[(line index, name, target, note)] of the homepage's ## Pages list,
    without the "-" spacer lines."""
    lines = read_lines(os.path.join(CONTENT, 'index.txt')) if lines is None else lines
    found = lists(lines).get('Pages', (0, []))[1]
    out = []
    for i in found:
        if lines[i].strip() == '-':
            continue
        parts = entry_parts(lines[i]) + ['', '']
        out.append((i, parts[0], parts[1], parts[2]))
    return out


def plain_entry(name, lines=None):
    """The homepage entry with this name and no link yet, as
    (line index, name, note), or None. Names match ignoring case and spaces."""
    key = ' '.join((name or '').split()).casefold()
    for i, n, target, note in homepage_entries(lines):
        if not target and ' '.join(n.split()).casefold() == key:
            return i, n, note
    return None


def folder_from(name):
    """The folder name the form suggests: the name before any "&"
    ('Music & Vinyl' -> 'music', 'Board Games' -> 'board-games')."""
    return slugify(name.split('&')[0]) or slugify(name)


def plan_section(name, folder, description=None, intro=''):
    """Work out a new section: _content/<folder>.txt with an empty
    "## Articles" list, and its homepage entry. When the homepage already
    has a plain (unlinked) entry with this name, that entry gets the link
    and keeps its text; otherwise a line is added after the last section.
    The page's meta description is the homepage description. `intro` is
    optional: one paragraph per line, none if empty."""
    name = clean_line(name, 'name')
    folder = clean_line(folder, 'folder name')
    description = clean_line(description, 'description')
    if not name or '|' in name:
        raise Refused('the name must be filled in and cannot contain "|"')
    if '|' in description:
        raise Refused('the description cannot contain "|"')
    if not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', folder or ''):
        raise Refused('the folder name must be lowercase letters and digits, with '
                      f'hyphens between words, like {folder_from(name) or "music"}')
    if folder in RESERVED:
        raise Refused(f'"{folder}" is used for something else; choose another folder name')
    if folder in _build.section_slugs() or os.path.exists(os.path.join(CONTENT, folder)):
        raise Refused(f'there is already a section in the folder "{folder}"')
    tracked = os.path.join(ROOT, folder)
    if os.path.exists(tracked) and not os.path.isdir(tracked):
        raise Refused(f'"{folder}" is the name of a file of the site; choose another')

    index_path = os.path.join(CONTENT, 'index.txt')
    index_lines = read_lines(index_path)
    if 'Pages' not in lists(index_lines):
        raise Refused('_content/index.txt has no "## Pages" list')
    entries = homepage_entries(index_lines)
    for _, n, target, _ in entries:
        if target == folder:
            raise Refused(f'the homepage already links "{n}" to the folder "{folder}"')
    existing = plain_entry(name, index_lines)
    if existing:
        i, name, note = existing
        if description and description != note:
            raise Refused('this section links the existing homepage entry, which keeps '
                          f'its description ("{note}"); leave the description as it is')
        description = note
        index_lines[i] = f'{name} | {folder} | {note}' if note else f'{name} | {folder}'
    else:
        for _, n, target, _ in entries:
            if ' '.join(n.split()).casefold() == ' '.join(name.split()).casefold():
                raise Refused(f'the homepage already has an entry called "{n}"')
        if not description:
            raise Refused('the homepage description must be filled in')
        line = f'{name} | {folder} | {description}'
        # After the last section or plain entry: above the "-" spacer and the
        # outside links (MusiChords).
        local = [i for i, _, target, _ in entries if '://' not in target]
        at = (local[-1] + 1) if local else lists(index_lines)['Pages'][0] + 1
        index_lines.insert(at, line)

    intro_lines = [l.strip() for l in (intro or '').splitlines() if l.strip()]
    for l in intro_lines:
        if l.startswith('#'):
            raise Refused('an intro line cannot start with "#"')

    plan = Plan()
    plan.kind = 'section'
    plan.section = folder
    plan.title = name
    plan.list_name = SECTION_LIST
    plan.source = os.path.join(CONTENT, folder + '.txt')
    plan.page = os.path.join(ROOT, folder, f'{folder}_index.html')
    plan.entry = next(l for l in index_lines if entry_parts(l)[:2] == [name, folder])
    text = f'title: {name}\ndescription: {description}\n\n'
    if intro_lines:
        text += '\n'.join(intro_lines) + '\n\n'
    text += f'## {SECTION_LIST}\n'
    plan.files[plan.source] = text
    plan.created.append(plan.source)
    plan.files[index_path] = text_of(index_lines)
    return plan


def find_listing(source):
    """(section slug, section path, line index, list name) of the list line
    that links to this content file's page."""
    page = _build.output_path(os.path.normpath(source))
    for section in _build.section_slugs():
        path = os.path.join(CONTENT, section + '.txt')
        lines = read_lines(path)
        for heading, (_, entries) in lists(lines).items():
            for i in entries:
                target = os.path.normpath(os.path.join(ROOT, section, entry_file(lines[i])))
                if target == page:
                    return section, path, i, heading
    raise Refused(f'no section list links to {rel(page)}')


def plan_edit(source, *, title, heading=None, description, body, update=None,
              today=None):
    """Work out the changes for an edited page: its content file, its list
    line when an article's title changes, and an optional Latest Updates line."""
    today = today or datetime.date.today()
    source = os.path.normpath(source)
    if not (source.startswith(CONTENT + os.sep) and source.endswith(_build.ARTICLE_EXTS)
            and os.path.isfile(source)):
        raise Refused(f'{rel(source)} is not an existing page')
    old_lines = read_lines(source)
    old_title = header_value(old_lines, 'title')
    title = clean_line(title, 'title')
    heading = clean_line(heading, 'heading') or title
    description = clean_line(description, 'description')
    if not title or not description:
        raise Refused('the title and description must be filled in')
    if '|' in title:
        raise Refused('the title cannot contain "|"')

    plan = Plan()
    plan.kind = 'edit'
    plan.source = source
    plan.page = _build.output_path(source)
    plan.title = title
    plan.section, section_path, i, plan.list_name = find_listing(source)
    section_lines = read_lines(section_path)
    plan.entry = section_lines[i]

    text = '\n'.join(header_lines(title, heading, description)) + '\n\n'
    text += body.strip('\n') + '\n'
    plan.files[source] = text

    # An article's list line shows its title: keep them the same.
    parts = entry_parts(plan.entry)
    if title != old_title and parts[0] == old_title:
        parts[0] = title
        section_lines[i] = ' | '.join(parts)
        plan.entry = section_lines[i]
        plan.files[section_path] = text_of(section_lines)

    if update:
        index_path = os.path.join(CONTENT, 'index.txt')
        index_lines = read_lines(index_path)
        add_update(index_lines, clean_line(update, 'Latest Updates text'), today)
        plan.update = index_lines[index_lines.index('## Latest Updates') + 1]
        plan.files[index_path] = text_of(index_lines)
    return plan


def apply(plan):
    for path, text in plan.files.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)


# ---------------------------------------------------------------- main

def main(argv):
    p = argparse.ArgumentParser(
        prog='python _new.py',
        description='Start a new trip report or article and list it on the site.',
        epilog='Example: python _new.py trip "Hersheypark" 2025-06-14 2025-06-15')
    p.add_argument('kind', help='"trip", or a section: parks, thoughts, videogames')
    p.add_argument('name', help='trip: the park; article: the title')
    p.add_argument('dates', nargs='*', help='trip: first and optional last date')
    p.add_argument('--and', dest='use_and', action='store_true',
                   help='trip: "14 and 16" instead of "14 - 16"')
    p.add_argument('--slug', help='file name (see the notes in _new.py)')
    p.add_argument('--list', help='article: which list on the section page')
    p.add_argument('--description', help='article: the meta description')
    p.add_argument('--date', help='article: the date shown in the list')
    p.add_argument('--md', action='store_true', help='write the page in Markdown')
    p.add_argument('--update', metavar='TEXT', help='Latest Updates text')
    p.add_argument('--no-update', action='store_true', help='no Latest Updates line')
    p.add_argument('--no-open', action='store_true', help="don't open the editor")
    p.add_argument('--new-section', action='store_true',
                   help='make a section: _new.py --new-section "Name" folder ["description"]')
    p.add_argument('--intro', help='new section: intro text (optional)')
    args = p.parse_args(argv)

    if args.new_section:
        if len(args.dates) > 1:
            p.error('--new-section takes a name, a folder and a description')
        try:
            plan = plan_section(args.kind, args.name, args.dates[0] if args.dates else None,
                                args.intro or '')
        except Refused as e:
            print(f'ERROR  {e}', file=sys.stderr)
            return 2
        apply(plan)
        print(f'Created  {rel(plan.source)}  (becomes {rel(plan.page)})')
        print(f'Homepage {plan.entry}')
        return _build.main([])

    try:
        plan = plan_new(args.kind, args.name, args.dates, use_and=args.use_and,
                        slug=args.slug, list_name=args.list,
                        description=args.description, date=args.date,
                        update=args.update, no_update=args.no_update,
                        ext='.md' if args.md else '.txt')
    except Refused as e:
        print(f'ERROR  {e}', file=sys.stderr)
        return 2
    apply(plan)

    print(f'Created  {rel(plan.source)}  (becomes {rel(plan.page)})')
    print(f'Listed   {plan.entry}  under "## {plan.list_name}" in _content/{plan.section}.txt')
    if plan.update:
        print('Added to Latest Updates')
    if _build.DESCRIBE in plan.files[plan.source]:
        print(f'Reminder: replace {_build.DESCRIBE} in the description line')

    status = _build.main([])
    if not args.no_open:
        open_in_editor(plan.source)
    return status


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
