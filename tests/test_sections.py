"""New sections ("New section..." in the form, _new.plan_section).

    python -m unittest discover tests        (from the site folder)

SectionPlanTest works on a tiny made-up site in a temporary folder, so it
does not depend on which sections the real site has. SectionFormTest goes
through the form on a throwaway copy of the real site (see throwaway.py):
it creates sections, publishes an article to one, and checks a failed push
leaves nothing behind.
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
import _build  # noqa: E402
import _new  # noqa: E402
import throwaway  # noqa: E402
from throwaway import git  # noqa: E402

INDEX = """title: Test
description: Test site.

## Latest Updates
<b>1/1/2025</b> - Made the site.

## Pages
Thoughts | thoughts | Things that don't fit anywhere else.
Music & Vinyl | | Songs in the Key of Mike. Sorry.
-
MusiChords | https://www.musichords.org/ | Chords.
"""
THOUGHTS = """title: Thoughts
description: Thoughts.

## Pages
"""


class SectionPlanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        content = os.path.join(root, '_content')
        os.makedirs(os.path.join(root, 'css'))
        os.makedirs(content)
        for name, text in (('index.txt', INDEX), ('thoughts.txt', THOUGHTS)):
            with open(os.path.join(content, name), 'w', encoding='utf-8') as f:
                f.write(text)
        self.content = content
        self.patches = [mock.patch.object(m, k, v) for m in (_new, _build)
                        for k, v in (('ROOT', root), ('CONTENT', content))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def index_after(self, plan):
        return plan.files[os.path.join(self.content, 'index.txt')]

    def test_links_the_plain_homepage_entry(self):
        plan = _new.plan_section('  music &  VINYL ', 'music')
        index = self.index_after(plan)
        self.assertIn('Music & Vinyl | music | Songs in the Key of Mike. Sorry.\n', index)
        self.assertNotIn('Music & Vinyl | |', index)
        self.assertEqual(index.count('Music & Vinyl'), 1)       # linked, not added
        self.assertEqual(plan.files[plan.source],
                         'title: Music & Vinyl\n'
                         'description: Songs in the Key of Mike. Sorry.\n\n'
                         '## Articles\n')
        self.assertEqual(plan.created, [plan.source])
        self.assertEqual(sorted(os.path.basename(p) for p in plan.files),
                         ['index.txt', 'music.txt'])

    def test_linked_entry_keeps_its_description(self):
        with self.assertRaises(_new.Refused):
            _new.plan_section('Music & Vinyl', 'music', 'Another description')
        same = _new.plan_section('Music & Vinyl', 'music', 'Songs in the Key of Mike. Sorry.')
        self.assertIn('Music & Vinyl | music |', self.index_after(same))

    def test_new_entry_goes_after_the_sections(self):
        plan = _new.plan_section('Board Games', 'board-games', 'Meeples.',
                                 intro='First line.\n\n Second line. ')
        index = self.index_after(plan)
        self.assertIn('Music & Vinyl | | Songs in the Key of Mike. Sorry.\n'
                      'Board Games | board-games | Meeples.\n-\nMusiChords', index)
        self.assertEqual(plan.files[plan.source],
                         'title: Board Games\ndescription: Meeples.\n\n'
                         'First line.\nSecond line.\n\n## Articles\n')

    def test_refusals(self):
        for args in (('Thoughts', 'thoughts2', 'x'),     # name already on the homepage
                     ('X', 'thoughts', 'x'),             # folder already a section
                     ('X', 'css', 'x'),                  # reserved
                     ('X', 'trip', 'x'),                 # reserved: _new.py trip
                     ('X', 'Board Games', 'x'),          # not a folder name
                     ('X', '-x', 'x'),
                     ('X', 'x', ''),                     # no description
                     ('X', 'x', 'a | b'),
                     ('A | B', 'x', 'x'),
                     ('X', 'x', 'line\nbreak'),
                     ('X', 'x', 'x', '## Heading')):     # intro line that is a heading
            with self.assertRaises(_new.Refused, msg=repr(args)):
                _new.plan_section(*args)

    def test_folder_suggestion(self):
        self.assertEqual(_new.folder_from('Music & Vinyl'), 'music')
        self.assertEqual(_new.folder_from('Food & Cooking'), 'food')
        self.assertEqual(_new.folder_from('Board Games'), 'board-games')
        self.assertEqual(_new.folder_from('& More'), 'and-more')

    def test_empty_list_says_nothing_here_yet(self):
        _new.apply(_new.plan_section('Music & Vinyl', 'music'))
        site = _build.Site()
        site.section('music')
        page = site.pages[os.path.join(self.tmp.name, 'music', 'music_index.html')]
        self.assertIn('<h2>Articles</h2>\n            <p>Nothing here yet.</p>\n', page)
        self.assertNotIn('<ul>', page)
        self.assertIn('<div class="blurb">\n        </div>', page)   # no intro
        self.assertIn(' - Music &amp; Vinyl</title>', page)


class SectionFormTest(throwaway.FormCopyTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # A plain homepage entry of our own, so the test does not depend on
        # which plain entries the real site still has.
        index = os.path.join(cls.site, '_content', 'index.txt')
        with open(index, encoding='utf-8') as f:
            text = f.read()
        text = text.replace('\n## Pages\n', '\n## Pages\nZz Test Entry | | Kept text.\n', 1)
        with open(index, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        git('commit', '-q', '-am', 'plain entry for the test', cwd=cls.site)
        git('push', '-q', 'origin', 'main', cwd=cls.site)

    def published(self, path):
        return git('--git-dir', self.remote, 'show', f'main:{path}', cwd=self.tmp)

    def test_link_existing_entry_then_publish_an_article(self):
        state = self.api('/api/state')
        self.assertIn({'name': 'Zz Test Entry', 'note': 'Kept text.'}, state['plain_entries'])

        dry = self.api('/api/section', {'name': 'zz test entry', 'folder': 'zz-test',
                                        'description': 'Kept text.', 'dry': True})
        self.assertTrue(dry['linked'])
        r = self.api('/api/section', {'name': 'zz test entry', 'folder': 'zz-test',
                                      'description': 'Kept text.', 'intro': ''})
        self.assertTrue(r.get('ok'), r.get('error'))
        self.assertEqual(r['message'], 'Add Zz Test Entry section')
        self.assertEqual(r['url'], 'https://mikesutter.top/zz-test/zz-test_index.html')
        self.assertEqual(sorted(r['files']), ['_content/index.txt', '_content/zz-test.txt'])
        index = self.published('_content/index.txt')
        self.assertIn('Zz Test Entry | zz-test | Kept text.\n', index)
        self.assertNotIn('Zz Test Entry | |', index)
        with open(os.path.join(self.site, 'zz-test', 'zz-test_index.html'), encoding='utf-8') as f:
            self.assertIn('<p>Nothing here yet.</p>', f.read())

        sections = {s['slug']: s for s in self.api('/api/state')['sections']}
        self.assertEqual(sections['zz-test']['lists'], ['Articles'])

        form = {'mode': 'new', 'type': 'article', 'section': 'zz-test',
                'title': 'First Test Article', 'add_update': True, 'format': 'md',
                'date': '2026-12-01', 'text': 'The first article. Second sentence.\n'}
        key = self.api('/api/draft/save', {'key': None, 'form': form})['key']
        r = self.api('/api/publish', {'key': key, 'form': form})
        self.assertTrue(r.get('ok'), r.get('error'))
        self.assertIn('First Test Article | first-test-article.html | 12/1/2026',
                      self.published('_content/zz-test.txt'))
        updates = self.published('_content/index.txt').split('## Latest Updates\n')[1]
        self.assertTrue(updates.split('\n')[0].endswith(
            ' - New Zz Test Entry article: '
            '<a href="./zz-test/first-test-article.html">First Test Article</a>.'))
        with open(os.path.join(self.site, 'zz-test', 'zz-test_index.html'), encoding='utf-8') as f:
            page = f.read()
        self.assertNotIn('Nothing here yet.', page)
        self.assertIn('<a href="first-test-article.html">First Test Article</a>', page)

    def test_new_entry_and_refusals(self):
        for data, says in (({'name': 'X', 'folder': 'css', 'description': 'd'}, 'used for'),
                           ({'name': 'X', 'folder': 'parks', 'description': 'd'}, 'already'),
                           ({'name': 'X', 'folder': 'Bad Name', 'description': 'd'}, 'lowercase')):
            self.assertIn(says, self.api('/api/section', dict(data, dry=True)).get('error', ''))
        r = self.api('/api/section', {'name': 'New Test Section', 'folder': 'new-test',
                                      'description': 'A new line.', 'intro': 'Hello.'})
        self.assertTrue(r.get('ok'), r.get('error'))
        self.assertFalse(r['linked'])
        self.assertIn('New Test Section | new-test | A new line.\n',
                      self.published('_content/index.txt'))
        self.assertEqual(self.published('_content/new-test.txt'),
                         'title: New Test Section\ndescription: A new line.\n\n'
                         'Hello.\n\n## Articles\n')

    def test_failed_push_leaves_nothing(self):
        hook = os.path.join(self.remote, 'hooks', 'pre-receive')
        with open(hook, 'w', newline='\n') as f:
            f.write('#!/bin/sh\necho "rejected by the test" >&2\nexit 1\n')
        head = git('rev-parse', 'HEAD', cwd=self.site)
        index = os.path.join(self.site, '_content', 'index.txt')
        with open(index, 'rb') as f:
            before = f.read()
        try:
            r = self.api('/api/section', {'name': 'Rejected', 'folder': 'rejected',
                                          'description': 'Never published.'})
        finally:
            os.remove(hook)
        self.assertFalse(r['ok'])
        self.assertIn('Nothing was published', r['error'])
        self.assertEqual(git('rev-parse', 'HEAD', cwd=self.site), head)
        self.assertEqual(git('status', '--porcelain', cwd=self.site), '')
        self.assertFalse(os.path.exists(os.path.join(self.site, '_content', 'rejected.txt')))
        with open(index, 'rb') as f:
            self.assertEqual(f.read(), before)
        self.assertIn('git update-ref -m', ' '.join(r['log']))


if __name__ == '__main__':
    unittest.main()
