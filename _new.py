"""Start a new trip report or article, list it on the site, add a dated
Latest Updates line, and open it in your editor.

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
Article options:
    --slug name        the file name (default: from the title, e.g.
                       why-i-made-this-site)
    --list "Heading"   which list on the section page (needed only when the
                       section has more than one list to choose from)
    --description "…"  the meta description (default: a DESCRIBE HERE
                       placeholder, which _publish.py won't let you publish)
    --date <date>      the date shown in the list (default: today)
Both:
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
     at the top of "## Trip Reports" in _content/parks.txt
  3. adds "<b>12/16/2026</b> - Added a trip report for Hersheypark." (linked,
     with today's date) at the top of Latest Updates in _content/index.txt
  4. rebuilds the pages with _build.py, so you can preview them
  5. opens the new file in your default editor for .txt files

The page becomes parks/trips/250614.Hersheypark.html. Replace WRITE HERE
with the report: blank lines separate paragraphs, and lines starting with
"- " or "1. " make a list (see the notes at the top of _build.py).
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


# ---------------------------------------------------------------- files

def read_lines(path):
    with open(path, encoding='utf-8-sig') as f:
        return f.read().splitlines()


def write_lines(path, lines):
    while lines and not lines[-1].strip():
        lines.pop()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines) + '\n')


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


def entry_file(line):
    parts = [p.strip() for p in line.split('|')]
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


# ---------------------------------------------------------------- plans

def plan_trip(args, section_lines):
    park = args.name
    first = parse_date(args.dates[0])
    last = parse_date(args.dates[1]) if len(args.dates) > 1 else None
    if args.list or args.description or args.date:
        raise Refused('--list, --description and --date are for articles; a trip '
                      'report gets them from the park and dates')
    when, listed = trip_dates(first, last, args.use_and)
    name = args.slug or camel(park)
    if not re.fullmatch(r'[A-Za-z0-9-]+', name):
        raise Refused(f'--slug should be letters and digits, like {camel(park)}')
    target = f'{TRIP_FOLDER}/{first:%y%m%d}.{name}.html'
    header = [f'title: {park} Trip Report - {when}',
              f'heading: {park} - {when}',
              f'description: Trip report for {park}, {MONTHS[first.month - 1]} {first.year}.']
    if TRIP_LIST not in lists(section_lines):
        raise Refused(f'_content/{TRIP_SECTION}.txt has no "## {TRIP_LIST}" list')
    entry = f'{park} | {target} | {listed}'
    return TRIP_LIST, target, header, entry, f'Added a trip report for {park}.'


def plan_article(args, section_lines, section):
    title = args.name
    if len(args.dates) > 0:
        raise Refused('only a trip report takes dates; use --date for an article')
    if args.use_and:
        raise Refused('--and is only for trip reports')
    found = lists(section_lines)
    if args.list:
        if args.list not in found:
            raise Refused(f'_content/{section}.txt has no "## {args.list}" list '
                          f'(it has: {", ".join(found) or "none"})')
        heading = args.list
    else:
        choices = [h for h in found if not (section == TRIP_SECTION and h == TRIP_LIST)]
        if len(choices) != 1:
            raise Refused(f'_content/{section}.txt has '
                          + (f'lists {", ".join(choices)}: choose one with --list'
                             if choices else 'no "## " list to put the article in'))
        heading = choices[0]

    # Put the file in the folder this list already uses (parks: writings/).
    folders = {os.path.dirname(entry_file(section_lines[i])) for i in found[heading][1]}
    folder = folders.pop() if len(folders) == 1 else ''
    name = args.slug or slugify(title)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', name):
        raise Refused(f'--slug should look like {slugify(title)}')
    target = f'{folder}/{name}.html' if folder else f'{name}.html'
    date = parse_date(args.date) if args.date else datetime.date.today()
    header = [f'title: {title}',
              f'description: {args.description or _build.DESCRIBE}']
    entry = f'{title} | {target} | {short(date)}'
    back = header_value(section_lines, 'short') or header_value(section_lines, 'title')
    return heading, target, header, entry, f'New {back} article: {title}.'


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
    p.add_argument('--update', metavar='TEXT', help='Latest Updates text')
    p.add_argument('--no-update', action='store_true', help='no Latest Updates line')
    p.add_argument('--no-open', action='store_true', help="don't open the editor")
    args = p.parse_args(argv)

    trip = args.kind == 'trip'
    section = TRIP_SECTION if trip else args.kind
    args.name = args.name.strip()
    try:
        if not args.name or '|' in args.name:
            raise Refused('the park or title must be non-empty and cannot contain "|"')
        if trip and not 1 <= len(args.dates) <= 2:
            raise Refused('a trip report needs a first date and, optionally, a last date')
        if args.update and args.no_update:
            raise Refused('use --update or --no-update, not both')
        section_path = os.path.join(CONTENT, section + '.txt')
        if not os.path.isfile(section_path):
            raise Refused(f'no section "{section}": expected trip or one of '
                          + ', '.join(_build.section_slugs()))
        section_lines = read_lines(section_path)

        if trip:
            heading, target, header, entry, update = plan_trip(args, section_lines)
        else:
            heading, target, header, entry, update = plan_article(args, section_lines, section)

        source = os.path.join(CONTENT, section, *target[:-5].split('/')) + '.txt'
        page = os.path.join(ROOT, section, *target.split('/'))
        if os.path.exists(source):
            raise Refused(f'{rel(source)} already exists')
        add_to_list(section_lines, heading, entry)

        index_path = os.path.join(CONTENT, 'index.txt')
        index_lines = read_lines(index_path)
        if not args.no_update:
            link = f'./{rel(page)}'
            text = args.update or re.sub(
                r'(article: |report for )(.*)\.$',
                lambda m: f'{m.group(1)}<a href="{link}">{m.group(2)}</a>.', update)
            add_update(index_lines, text, datetime.date.today())

        # Everything checked: now write.
        write_lines(source, header + ['', _build.PLACEHOLDER])
        write_lines(section_path, section_lines)
        if not args.no_update:
            write_lines(index_path, index_lines)
    except Refused as e:
        print(f'ERROR  {e}', file=sys.stderr)
        return 2

    print(f'Created  {rel(source)}  (becomes {rel(page)})')
    print(f'Listed   {entry}  under "## {heading}" in _content/{section}.txt')
    if not args.no_update:
        print('Added to Latest Updates')
    if not trip and not args.description:
        print(f'Reminder: replace {_build.DESCRIBE} in the description line')

    status = _build.main([])
    if not args.no_open:
        open_in_editor(source)
    return status


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
