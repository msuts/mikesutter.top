"""Shared by the tests: a throwaway copy of the site with its form running.
Nothing here touches the real site folder or GitHub."""

import http.client
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args, cwd, binary=False):
    r = subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=not binary)
    if r.returncode != 0:
        raise AssertionError(f'git {" ".join(args)} failed: {r.stderr}')
    return r.stdout


def remove_tree(path):
    def writable(func, p, _):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onerror=writable)


class FormCopyTest(unittest.TestCase):
    """A throwaway copy of the site (its committed files plus the scripts as
    they are now), with a local bare repo as its "GitHub", and its form
    running. Needs git and the markdown package; skipped without them."""
    @classmethod
    def setUpClass(cls):
        if shutil.which('git') is None:
            raise unittest.SkipTest('git is not installed')
        try:
            import markdown  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('the markdown package is not installed (run New Post.bat once)')

        cls.tmp = tempfile.mkdtemp(prefix='mikesutter-test-')
        cls.site = os.path.join(cls.tmp, 'site')
        cls.remote = os.path.join(cls.tmp, 'remote.git')
        shutil.copytree(ROOT, cls.site, ignore=shutil.ignore_patterns(
            '.git', '_site', '_drafts', '__pycache__'))
        git('init', '-q', '-b', 'main', cwd=cls.site)
        git('config', 'user.name', 'Test', cwd=cls.site)
        git('config', 'user.email', 'test@example.invalid', cwd=cls.site)
        git('add', '-A', cwd=cls.site)
        git('commit', '-q', '-m', 'test copy', cwd=cls.site)
        git('init', '-q', '--bare', '-b', 'main', cls.remote, cwd=cls.tmp)
        git('remote', 'add', 'origin', cls.remote, cwd=cls.site)
        git('push', '-q', 'origin', 'main', cwd=cls.site)

        cls.server = subprocess.Popen([sys.executable, '-u', '_form.py', '--no-browser'],
                                      cwd=cls.site, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True)
        for line in cls.server.stdout:
            if '/_form?t=' in line:
                url = line.strip()
                break
        else:
            raise AssertionError('the form did not start')
        cls.port = int(url.split(':')[2].split('/')[0])
        cls.token = url.split('t=')[1]
        cls.api('/api/ping')

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, 'server', None):
            try:
                cls.api('/api/bye')
            except OSError:
                pass
            try:
                cls.server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                cls.server.kill()
            cls.server.stdout.close()
        if getattr(cls, 'tmp', None):
            remove_tree(cls.tmp)

    @classmethod
    def post(cls, path, body, content_type='application/json'):
        c = http.client.HTTPConnection('127.0.0.1', cls.port, timeout=120)
        c.request('POST', path, body=body, headers={
            'Host': f'127.0.0.1:{cls.port}', 'X-Token': cls.token,
            'Content-Type': content_type})
        r = c.getresponse()
        return json.loads(r.read())

    @classmethod
    def api(cls, path, data=None):
        return cls.post(path, json.dumps(dict({'tab': 'test'}, **(data or {}))).encode())
