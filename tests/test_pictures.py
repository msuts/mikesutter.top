"""Pictures must reach the site without metadata (GPS location, camera...).

    python -m unittest discover tests        (from the site folder)

PictureMetadataTest checks _pictures.py on pictures carrying EXIF with GPS
tags, XMP, a comment and data appended after the image.

PublishedPictureTest goes through the whole form on a throwaway copy of the
site: it starts _form.py, uploads a JPEG with GPS tags straight to the
server (the path a picture would take if the browser's re-encoding were
skipped), publishes the page to a throwaway "GitHub" (a local bare repo),
and checks that the published file has no metadata. It needs git and the
markdown package (New Post.bat installs it); without them it is skipped.

The browser's re-encoding (rotation applied, then all metadata dropped) runs
in the browser, so these tests cannot cover it; it was checked by hand.
"""

import base64
import http.client
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
import _pictures  # noqa: E402

# A 16x8 JPEG as Chrome's canvas saves it (it adds an ICC colour profile).
CHROME_JPEG = base64.b64decode(
    '/9j/4AAQSkZJRgABAQAAAQABAAD/4gHYSUNDX1BST0ZJTEUAAQEAAAHIAAAAAAQwAABtbnRyUkdCIFhZ'
    'WiAH4AABAAEAAAAAAABhY3NwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAA9tYAAQAAAADTLQAA'
    'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAlkZXNjAAAA8AAA'
    'ACRyWFlaAAABFAAAABRnWFlaAAABKAAAABRiWFlaAAABPAAAABR3dHB0AAABUAAAABRyVFJDAAABZAAA'
    'AChnVFJDAAABZAAAAChiVFJDAAABZAAAAChjcHJ0AAABjAAAADxtbHVjAAAAAAAAAAEAAAAMZW5VUwAA'
    'AAgAAAAcAHMAUgBHAEJYWVogAAAAAAAAb6IAADj1AAADkFhZWiAAAAAAAABimQAAt4UAABjaWFlaIAAA'
    'AAAAACSgAAAPhAAAts9YWVogAAAAAAAA9tYAAQAAAADTLXBhcmEAAAAAAAQAAAACZmYAAPKnAAANWQAA'
    'E9AAAApbAAAAAAAAAABtbHVjAAAAAAAAAAEAAAAMZW5VUwAAACAAAAAcAEcAbwBvAGcAbABlACAASQBu'
    'AGMALgAgADIAMAAxADb/2wBDAAMCAgMCAgMDAwMEAwMEBQgFBQQEBQoHBwYIDAoMDAsKCwsNDhIQDQ4R'
    'DgsLEBYQERMUFRUVDA8XGBYUGBIUFRT/2wBDAQMEBAUEBQkFBQkUDQsNFBQUFBQUFBQUFBQUFBQUFBQU'
    'FBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBT/wAARCAAIABADASIAAhEBAxEB/8QAFQABAQAA'
    'AAAAAAAAAAAAAAAAAAf/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFAEBAAAAAAAAAAAAAAAAAAAAB//E'
    'ABkRAAIDAQAAAAAAAAAAAAAAAAAHRIPDRf/aAAwDAQACEQMRAD8AnSUgS0x0KtBfbUGzM//Z')

# Byte strings that must never reach the site: each comes from one kind of
# metadata in the test pictures below.
SECRETS = [b'Exif\x00', b'TestCam', b'GPSLatitude', b'40.4467N', b'Shot at the park',
           b'TRAILING', b'ICC_PROFILE']


def exif_with_gps():
    """A little-endian TIFF block: camera make, rotation, and a GPS
    sub-directory with latitude 40 deg 26' 48" N."""
    def entry(tag, typ, count, value):
        return struct.pack('<HHI', tag, typ, count) + value
    gps_ifd = 58
    lat = gps_ifd + 2 + 2 * 12 + 4
    ifd0 = (struct.pack('<H', 3)
            + entry(0x010F, 2, 8, struct.pack('<I', 50))              # Make -> 50
            + entry(0x0112, 3, 1, struct.pack('<HH', 6, 0))           # Orientation 6
            + entry(0x8825, 4, 1, struct.pack('<I', gps_ifd))        # GPSInfo
            + struct.pack('<I', 0))
    gps = (struct.pack('<H', 2)
           + entry(0x0001, 2, 2, b'N\x00\x00\x00')                    # GPSLatitudeRef
           + entry(0x0002, 5, 3, struct.pack('<I', lat))              # GPSLatitude
           + struct.pack('<I', 0))
    tiff = b'II' + struct.pack('<HI', 42, 8) + ifd0 + b'TestCam\x00' + gps
    assert len(b'II') + 6 + len(ifd0) == 50 and len(tiff) == lat
    return tiff + struct.pack('<6I', 40, 1, 26, 1, 4800, 100)


def segment(marker, payload):
    return bytes([0xFF, marker]) + struct.pack('>H', len(payload) + 2) + payload


def jpeg_with_gps():
    base = _pictures.strip(CHROME_JPEG)
    return (base[:2]
            + segment(0xE1, b'Exif\x00\x00' + exif_with_gps())
            + segment(0xE1, b'http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta><rdf:Description '
                            b'exif:GPSLatitude="40.4467N"/></x:xmpmeta>')
            + segment(0xFE, b'Shot at the park')
            + base[2:]
            + b'TRAILING data a phone appended')


def png_with_gps():
    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    pixels = zlib.compress(b'\x00\xff\x00\x00\xff\x00\x00' * 2)
    return (_pictures.PNG_SIGNATURE
            + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 2, 8, 2, 0, 0, 0))
            + chunk(b'eXIf', exif_with_gps())
            + chunk(b'tEXt', b'Comment\x00Shot at the park')
            + chunk(b'iTXt', b'XML:com.adobe.xmp\x00\x00\x00\x00\x00GPSLatitude 40.4467N')
            + chunk(b'IDAT', pixels)
            + chunk(b'IEND', b'')
            + b'TRAILING')


class PictureMetadataTest(unittest.TestCase):
    def assertClean(self, data):
        self.assertEqual(_pictures.metadata(data), [])
        for secret in SECRETS:
            self.assertNotIn(secret, data)

    def test_fixtures_carry_metadata(self):
        self.assertEqual(_pictures.metadata(jpeg_with_gps()),
                         ['EXIF', 'XMP', 'comment', 'data after the end of the image'])
        self.assertEqual(_pictures.metadata(png_with_gps()),
                         ['data after the end of the image', 'eXIf', 'iTXt', 'tEXt'])

    def test_browser_jpeg_has_a_colour_profile(self):
        # Why the server strips even after the browser re-encoded the picture.
        self.assertEqual(_pictures.metadata(CHROME_JPEG), ['ICC profile'])

    def test_strip_jpeg(self):
        out = _pictures.strip(jpeg_with_gps())
        self.assertClean(out)
        # Only the metadata went: the image data is byte-for-byte the same.
        self.assertEqual(out, _pictures.strip(CHROME_JPEG))
        self.assertTrue(out.startswith(b'\xff\xd8') and out.endswith(b'\xff\xd9'))
        self.assertIn(b'\xff\xc0', out)  # the frame header

    def test_strip_png(self):
        out = _pictures.strip(png_with_gps())
        self.assertClean(out)
        chunks = [t for t, _ in _pictures._png_chunks(out)]
        self.assertEqual(chunks, [b'IHDR', b'IDAT', b'IEND'])

    def test_other_formats_refused(self):
        for data in (b'GIF89a\x01\x00\x01\x00', b'RIFF\x00\x00\x00\x00WEBPVP8 ', b'<svg/>'):
            with self.assertRaises(ValueError):
                _pictures.strip(data)

    def test_broken_jpeg_refused(self):
        with self.assertRaises(ValueError):
            _pictures.strip(jpeg_with_gps()[:200])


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


class PublishedPictureTest(unittest.TestCase):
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

    def test_published_picture_has_no_gps(self):
        original = jpeg_with_gps()
        form = {'mode': 'new', 'type': 'trip', 'section': 'parks', 'park': 'Testpark',
                'first': '2025-01-02', 'add_update': True, 'format': 'md',
                'text': 'A test trip.\n'}
        key = self.api('/api/draft/save', {'key': None, 'form': form})['key']
        up = self.post(f'/api/upload?key={key}&name=GPS%20photo.jpg', original, 'image/jpeg')
        self.assertNotIn('error', up)
        self.assertEqual(up['snippet'], '![Gps photo](250102.Testpark/gps-photo.jpg)')

        form['text'] += '\n' + up['snippet'] + '\n'
        self.api('/api/draft/save', {'key': key, 'form': form})
        result = self.api('/api/publish', {'key': key, 'form': form})
        self.assertTrue(result.get('ok'), result.get('error'))

        # The file as published: read from the "GitHub" side, not the folder.
        published = git('--git-dir', self.remote, 'show',
                        'main:_content/parks/trips/250102.Testpark/gps-photo.jpg',
                        cwd=self.tmp, binary=True)
        self.assertEqual(_pictures.metadata(published), [])
        for secret in SECRETS:
            self.assertNotIn(secret, published)
        self.assertEqual(published, _pictures.strip(original))

        # And the build has nothing to warn about.
        build = subprocess.run([sys.executable, '_build.py', '--check'], cwd=self.site,
                               capture_output=True, text=True)
        self.assertNotIn('hidden data', build.stdout)

    def test_other_formats_refused_on_upload(self):
        form = {'mode': 'new', 'type': 'trip', 'section': 'parks', 'park': 'Otherpark',
                'first': '2025-01-03', 'format': 'md', 'text': 'x'}
        key = self.api('/api/draft/save', {'key': None, 'form': form})['key']
        up = self.post(f'/api/upload?key={key}&name=a.jpg', b'GIF89a\x01\x00\x01\x00',
                       'image/jpeg')
        self.assertIn('only JPEG and PNG', up.get('error', ''))


if __name__ == '__main__':
    unittest.main()
