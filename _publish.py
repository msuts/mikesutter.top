"""Check the site, then commit and push everything you changed.

    python _publish.py                  commit message written for you,
                                        e.g. "Add Hersheypark trip report (6/14/2025)"
    python _publish.py "My message"     use your own commit message

Steps:
  1. builds the pages (so your local preview is current) and stops if the
     build reports a BROKEN link, an UNLISTED page or a content error
  2. stops if a new or changed page still has WRITE HERE or DESCRIBE HERE
     in it, or has no text at all
  3. shows what it is about to commit, with the message, and asks y/N
  4. on "y": git add -A, git commit, git push

Pushing to main starts the GitHub Actions workflow, which builds the site
and deploys it to mikesutter.top.
"""

import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CONTENT = os.path.join(ROOT, '_content')

sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
import _build  # noqa: E402


class Stop(Exception):
    pass


def git(*args, check=True):
    result = subprocess.run(['git', *args], cwd=ROOT, capture_output=True,
                            text=True, encoding='utf-8')
    if check and result.returncode != 0:
        raise Stop(f'git {" ".join(args)} failed:\n{result.stderr.strip()}')
    return result.stdout


def changed_files():
    """[(kind, path)] for every change git would commit with add -A.
    kind is one of: new, changed, deleted, renamed."""
    out = git('status', '--porcelain=v1', '-z', '--untracked-files=all')
    parts = out.split('\0')
    changes = []
    i = 0
    while i < len(parts) and parts[i]:
        code, path = parts[i][:2], parts[i][3:]
        i += 1
        if 'R' in code:
            changes.append(('renamed', path))
            i += 1  # the old name follows a rename
        elif code == '??' or 'A' in code:
            changes.append(('new', path))
        elif 'D' in code:
            changes.append(('deleted', path))
        else:
            changes.append(('changed', path))
    return changes


def is_article(path):
    """_content/<section>/....txt"""
    return (path.startswith('_content/') and path.endswith('.txt')
            and path.count('/') >= 2)


# ---------------------------------------------------------------- checks

def article_problems(changes):
    problems = []
    for kind, path in changes:
        if not is_article(path) or kind == 'deleted':
            continue
        with open(os.path.join(ROOT, *path.split('/')), encoding='utf-8-sig',
                  errors='replace') as f:
            lines = f.read().splitlines()
        blank = next((i for i, l in enumerate(lines) if not l.strip()), len(lines))
        head, body = lines[:blank], lines[blank + 1:]
        if any(_build.DESCRIBE in l for l in head):
            problems.append(f'{path}: replace {_build.DESCRIBE} in the description line')
        if any(l.strip() == _build.PLACEHOLDER for l in body):
            problems.append(f'{path}: replace {_build.PLACEHOLDER} with the text')
        elif not any(l.strip() for l in body):
            problems.append(f'{path}: no text below the header yet')
    return problems


# ---------------------------------------------------------------- message

def labels():
    """{article source path: label} from the section lists, e.g.
    "Hersheypark trip report (6/14/2025)" or "Why I made this site"."""
    found = {}
    for slug in _build.section_slugs():
        with open(os.path.join(CONTENT, slug + '.txt'), encoding='utf-8-sig') as f:
            for line in f.read().splitlines():
                parts = [p.strip() for p in line.split('|')]
                if len(parts) < 2 or line.startswith('## '):
                    continue
                text = re.sub(r'<[^>]+>', '', parts[0]).strip()
                source = f'_content/{slug}/{parts[1][:-5]}.txt'
                if parts[1].startswith('trips/'):
                    date = f' ({parts[2]})' if len(parts) > 2 and parts[2] else ''
                    text = f'{text} trip report{date}'
                found[source] = text
    return found


def describe(items):
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f'{items[0]} and {items[1]}'
    return f'{len(items)} pages'


def auto_message(changes):
    known = labels()

    def label(path):
        return known.get(path) or os.path.basename(path)[:-4]

    groups = {'new': [], 'changed': [], 'deleted': []}
    for kind, path in changes:
        if is_article(path):
            groups['deleted' if kind == 'deleted' else
                   'new' if kind in ('new', 'renamed') else 'changed'].append(label(path))
    parts = []
    for kind, verb in (('new', 'add'), ('changed', 'update'), ('deleted', 'remove')):
        if groups[kind]:
            parts.append(f'{verb} {describe(groups[kind])}')
    if parts:
        message = '; '.join(parts)
        return message[0].upper() + message[1:]

    paths = [p for _, p in changes]
    if paths == ['_content/index.txt']:
        return 'Update homepage'
    sections = [p for p in paths if p.startswith('_content/') and p != '_content/index.txt']
    if sections and len(sections) == len(paths):
        names = [os.path.basename(p)[:-4] for p in sections]
        return 'Update ' + ' and '.join(names) + (' page' if len(names) == 1 else ' pages')
    if len(paths) <= 3:
        return 'Update ' + ', '.join(os.path.basename(p) for p in paths)
    return f'Update {len(paths)} files'


# ---------------------------------------------------------------- main

def main(argv):
    sys.stdout.reconfigure(line_buffering=True)
    if len(argv) > 1 or (argv and argv[0] in ('-h', '--help')):
        print(__doc__)
        return 0 if argv and argv[0] in ('-h', '--help') else 2
    message = argv[0].strip() if argv else None

    try:
        branch = git('rev-parse', '--abbrev-ref', 'HEAD').strip()
        if branch != 'main':
            raise Stop(f'you are on branch "{branch}"; switch to main first')

        print('Building...')
        status = _build.main([])
        if status != 0:
            raise Stop('the build reported problems (above). Nothing was committed.')

        changes = changed_files()
        if not changes:
            print('Nothing to publish: no changes since the last commit.')
            return 0

        problems = article_problems(changes)
        if problems:
            raise Stop('these pages are not ready. Nothing was committed.\n  '
                       + '\n  '.join(problems))

        message = message or auto_message(changes)
    except Stop as e:
        print(f'\nSTOPPED: {e}', file=sys.stderr)
        return 1

    print('\nAbout to commit and push to main:\n')
    width = max(len(k) for k, _ in changes)
    for kind, path in changes:
        print(f'  {kind:<{width}}  {path}')
    print(f'\nCommit message: {message}\n')
    try:
        answer = input('Commit and push? [y/N] ').strip().lower()
    except EOFError:
        answer = ''
    if answer not in ('y', 'yes'):
        print('Nothing committed.')
        return 1

    try:
        git('add', '-A')
        git('commit', '-q', '-m', message)
        commit = git('log', '-1', '--format=%h').strip()
        print(f'Committed {commit}. Pushing...')
    except Stop as e:
        print(f'\nSTOPPED: {e}', file=sys.stderr)
        return 1

    push = subprocess.run(['git', 'push', 'origin', 'main'], cwd=ROOT)
    if push.returncode != 0:
        print('\nThe commit was made but the push failed. If GitHub has commits you '
              'do not have yet, run "git pull --rebase", then "git push".', file=sys.stderr)
        return 1
    print('\nPushed. GitHub Actions is now building and deploying the site '
          '(about a minute).')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
