"""Check the site, then commit and push everything you changed.

    python _publish.py                  commit message written for you,
                                        e.g. "Add Hersheypark trip report (6/14/2025)"
    python _publish.py "My message"     use your own commit message

Steps:
  1. builds the pages (so your local preview is current) and stops if the
     build reports a BROKEN link, an UNLISTED page or a content error
  2. stops if a new or changed page still has WRITE HERE or DESCRIBE HERE
     in it, or has no text at all
  3. stops if GitHub has commits you don't have yet (an edit made on
     github.com, say): run "git pull --rebase" first
  4. shows what it is about to commit, with the message, and asks y/N
  5. on "y": git add -A, git commit, git push

Pushing to main starts the GitHub Actions workflow, which builds the site
and deploys it to mikesutter.top.

The form ("New Post.bat") publishes with publish_plan() instead, which
commits only the files of the one page it publishes and, if anything fails,
undoes exactly what it did (see publish_plan).
"""

import os
import re
import shlex
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CONTENT = os.path.join(ROOT, '_content')

sys.dont_write_bytecode = True
sys.path.insert(0, ROOT)
import _build  # noqa: E402


class Stop(Exception):
    def __init__(self, message, log=None):
        super().__init__(message)
        self.log = log or []


def git(*args, check=True, log=None):
    if log is not None:
        log.append('git ' + ' '.join(shlex.quote(a) for a in args))
    result = subprocess.run(['git', *args], cwd=ROOT, capture_output=True,
                            text=True, encoding='utf-8', errors='replace')
    if check and result.returncode != 0:
        raise Stop(f'git {" ".join(args)} failed:\n'
                   f'{(result.stderr or result.stdout).strip()}')
    return result.stdout


def rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, '/')


def live_url(path=''):
    try:
        with open(os.path.join(ROOT, 'CNAME'), encoding='utf-8') as f:
            host = f.read().strip()
    except OSError:
        host = 'mikesutter.top'
    return f'https://{host}/{path}'


def changed_files(paths=(), log=None):
    """[(kind, path)] for every change git would commit with add -A (or just
    for `paths`). kind is one of: new, changed, deleted, renamed."""
    out = git('status', '--porcelain=v1', '-z', '--untracked-files=all',
              *(['--', *paths] if paths else []), log=log)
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
    """_content/<section>/....txt or .md"""
    return (path.startswith('_content/') and path.endswith(_build.ARTICLE_EXTS)
            and path.count('/') >= 2)


def remote_ahead(log=None):
    """Stop if GitHub's main has commits this copy does not have."""
    try:
        git('fetch', '-q', 'origin', 'main', log=log)
    except Stop as e:
        raise Stop(f'could not reach GitHub to check for new commits.\n{e}', log)
    ahead = int(git('rev-list', '--count', 'HEAD..origin/main', log=log).strip() or 0)
    if ahead:
        raise Stop(f'GitHub has {ahead} commit(s) you do not have yet (an edit made on '
                   'github.com?). Run "git pull --rebase" in this folder, then try again.',
                   log)


# ---------------------------------------------------------------- checks

def build_problems():
    """Build and write the pages; return the build's problem lines."""
    try:
        site = _build.build()
    except _build.ContentError as e:
        return [f'ERROR  {e}'], [], None
    _build.write_pages(site)
    return site.problems, site.warnings, site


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
                if parts[1].startswith('trips/'):
                    date = f' ({parts[2]})' if len(parts) > 2 and parts[2] else ''
                    text = f'{text} trip report{date}'
                for ext in _build.ARTICLE_EXTS:
                    found[f'_content/{slug}/{parts[1][:-5]}{ext}'] = text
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
        return known.get(path) or os.path.splitext(os.path.basename(path))[0]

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
    sections = [p for p in paths if p.startswith('_content/') and p.count('/') == 1
                and p != '_content/index.txt']
    if sections and len(sections) == len(paths):
        names = [os.path.basename(p)[:-4] for p in sections]
        return 'Update ' + ' and '.join(names) + (' page' if len(names) == 1 else ' pages')
    if len(paths) <= 3:
        return 'Update ' + ', '.join(os.path.basename(p) for p in paths)
    return f'Update {len(paths)} files'


# ---------------------------------------------------------------- the form

class Failed(Exception):
    pass


def publish_plan(plan, pictures=None, message=None):
    """Publish one page from the form: write its files (plan.files, from
    _new.plan_new or plan_edit) and copy its pictures ({destination in
    _content/: source file}), build and check, then commit only those files
    and push.

    Returns {'commit', 'message', 'url', 'warnings', 'log'}. On any problem
    raises Stop, after undoing exactly what this call did:
      - each file it changed gets back its old bytes, each file it created
        is deleted (and any folder it created, if left empty), with plain
        file operations, no git;
      - if it had staged them:    git restore --staged -- <its files>
      - if it had committed and the push did not reach GitHub, the commit is
        taken off main, only if main still points at it:
                                  git update-ref -m <note> refs/heads/main <old> <new>
                                  git restore --staged -- <its files>
    It never runs reset --hard, checkout, clean or stash, and never touches
    a file outside the page's own list. Every git command it ran is in the
    result's 'log' (or the Stop's .log)."""
    pictures = pictures or {}
    log = []
    writes = {os.path.normpath(p): t for p, t in plan.files.items()}
    copies = {os.path.normpath(d): s for d, s in pictures.items()}
    paths = sorted(set(writes) | set(copies))
    rels = [rel(p) for p in paths]
    for p in paths:
        if not p.startswith(CONTENT + os.sep):
            raise Stop(f'{rel(p)} is outside _content/', log)

    # Checks that come before writing anything.
    branch = git('rev-parse', '--abbrev-ref', 'HEAD', log=log).strip()
    if branch != 'main':
        raise Stop(f'you are on branch "{branch}"; switch to main first', log)
    for p in list(plan.created) + list(copies):
        if os.path.exists(p):
            raise Stop(f'{rel(p)} already exists', log)
    dirty = changed_files(rels, log=log)
    if dirty:
        raise Stop('these files have changes that are not committed yet, so publishing '
                   'would commit them too:\n  ' + '\n  '.join(f'{k}  {p}' for k, p in dirty)
                   + '\nCommit them first (python _publish.py) or undo them.', log)
    remote_ahead(log)
    old_head = git('rev-parse', 'HEAD', log=log).strip()

    # Remember everything this publish may change, to undo it exactly.
    before = {}
    for p in paths:
        with open(p, 'rb') if os.path.isfile(p) else _none() as f:
            before[p] = f.read() if f else None
    outputs = [_build.output_path(p) for p in plan.created + list(copies)]
    outputs_before = {o: os.path.exists(o) for o in outputs}
    made_dirs = []
    staged = committed = False
    new_head = None

    def undo():
        if committed:
            head = git('rev-parse', 'HEAD', log=log).strip()
            if head == new_head:
                git('update-ref', '-m', '_form.py: undo a publish that did not reach GitHub',
                    'refs/heads/main', old_head, new_head, log=log)
            else:
                raise Stop(f'could not undo: main moved to {head[:7]} during publishing. '
                           f'Nothing else was changed; the publish commit is {new_head[:7]}.',
                           log)
        if staged:
            git('restore', '--staged', '--', *rels, log=log)
        for p in paths:
            if before[p] is None:
                if os.path.exists(p):
                    os.remove(p)
            else:
                with open(p, 'wb') as f:
                    f.write(before[p])
        for d in sorted(made_dirs, key=len, reverse=True):
            if os.path.isdir(d) and not os.listdir(d):
                os.rmdir(d)
        for o, existed in outputs_before.items():
            if not existed and os.path.isfile(o):
                os.remove(o)

    try:
        try:
            for p in paths:
                d = os.path.dirname(p)
                missing = []
                while not os.path.isdir(d):
                    missing.append(d)
                    d = os.path.dirname(d)
                for d in reversed(missing):
                    os.mkdir(d)
                    made_dirs.append(d)
                if p in writes:
                    with open(p, 'w', encoding='utf-8', newline='\n') as f:
                        f.write(writes[p])
                else:
                    shutil.copyfile(copies[p], p)

            problems, warnings, _ = build_problems()
            if problems:
                raise Failed('the build reported problems:\n  ' + '\n  '.join(problems))
            kinds = [('new' if before[p] is None else 'changed', rel(p)) for p in paths]
            problems = article_problems(kinds)
            if problems:
                raise Failed('the page is not ready:\n  ' + '\n  '.join(problems))
            message = message or auto_message(kinds)

            git('add', '--', *rels, log=log)
            staged = True
            git('commit', '-q', '-m', message, '--', *rels, log=log)
            committed = True
            new_head = git('rev-parse', 'HEAD', log=log).strip()

            log.append('git push origin main')
            push = subprocess.run(['git', 'push', 'origin', 'main'], cwd=ROOT,
                                  capture_output=True, text=True, encoding='utf-8',
                                  errors='replace')
            if push.returncode != 0:
                remote = git('ls-remote', 'origin', 'refs/heads/main', log=log).split()
                if not remote or remote[0] != new_head:
                    raise Failed('the push to GitHub failed:\n'
                                 + (push.stderr or push.stdout).strip())
        except (Failed, Stop) as e:
            undo()
            raise Stop(f'{e}\n\nNothing was published: every file is back as it was.', log)
        except Exception as e:
            undo()
            raise Stop(f'unexpected error: {e!r}\n\nNothing was published: every file '
                       'is back as it was.', log)
    except Stop as e:
        e.log = log
        raise

    page = rel(plan.page)
    return {'commit': new_head[:7], 'message': message, 'url': live_url(page),
            'warnings': warnings, 'log': log}


class _none:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False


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
        remote_ahead()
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
