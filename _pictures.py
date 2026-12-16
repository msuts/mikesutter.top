"""Find and remove metadata (EXIF with GPS location and camera details, XMP,
IPTC, comments, colour profiles) in JPEG and PNG pictures, with the
standard library only.

The form re-encodes every picture in the browser before uploading it, which
already drops all of this; strip() is the server's backstop, so a picture
that skipped that step (an old browser, a direct upload) still cannot carry
its location onto the site. The build uses metadata() to warn about
pictures added to _content/ by hand.

    strip(data)      -> the same picture without metadata (JPEG or PNG);
                        raises ValueError for anything else
    metadata(data)   -> a list of what metadata it has, e.g. ['EXIF', 'XMP']
"""

JPEG_KEEP_APP = {0xE0, 0xEE}  # APP0 (JFIF header), APP14 (Adobe colour transform)
PNG_KEEP = {b'IHDR', b'PLTE', b'IDAT', b'IEND', b'tRNS', b'gAMA', b'cHRM',
            b'sRGB', b'sBIT', b'pHYs', b'bKGD'}
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'


def kind(data):
    if data[:3] == b'\xff\xd8\xff':
        return 'jpeg'
    if data[:8] == PNG_SIGNATURE:
        return 'png'
    return None


def _scan_end(data, i):
    """Index of the marker that ends the entropy-coded data starting at i
    (FF 00 is a stuffed byte and FF D0-D7 are restart markers, not ends)."""
    while True:
        i = data.find(b'\xff', i)
        if i < 0 or i + 1 >= len(data):
            raise ValueError('broken JPEG: no end of image')
        nxt = data[i + 1]
        if nxt == 0x00 or 0xD0 <= nxt <= 0xD7 or nxt == 0xFF:
            i += 1 if nxt == 0xFF else 2
            continue
        return i


def _jpeg_segments(data):
    """Yield (marker, segment bytes including the marker), a scan's header
    and its image data together as one 0xDA segment, ending with the end of
    image marker. Anything after that marker (phones append extra images or
    video there) is not yielded; metadata() reports it."""
    if data[:2] != b'\xff\xd8':
        raise ValueError('not a JPEG')
    yield 0xD8, data[:2]
    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            raise ValueError('broken JPEG')
        start = i
        while i < len(data) and data[i] == 0xFF:
            i += 1
        if i >= len(data):
            raise ValueError('broken JPEG')
        marker = data[i]
        i += 1
        if marker == 0xD9:
            yield marker, data[start:i]
            return
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            yield marker, data[start:i]
            continue
        if i + 2 > len(data):
            raise ValueError('broken JPEG')
        length = int.from_bytes(data[i:i + 2], 'big')
        if length < 2 or i + length > len(data):
            raise ValueError('broken JPEG')
        if marker == 0xDA:
            end = _scan_end(data, i + length)
            yield marker, data[start:end]
            i = end
            continue
        yield marker, data[start:i + length]
        i += length
    raise ValueError('broken JPEG: no end of image')


def _jpeg_length(data):
    return sum(len(seg) for _, seg in _jpeg_segments(data))


def _jpeg_label(marker, seg):
    body = seg[4:]
    if marker == 0xFE:
        return 'comment'
    if marker == 0xE1:
        if body.startswith(b'Exif\x00'):
            return 'EXIF'
        if body.startswith(b'http://ns.adobe.com/xap/'):
            return 'XMP'
        return 'APP1'
    if marker == 0xE2:
        return 'ICC profile' if body.startswith(b'ICC_PROFILE') else 'APP2'
    if marker == 0xED:
        return 'IPTC'
    return f'APP{marker - 0xE0}'


def _png_chunks(data):
    if data[:8] != PNG_SIGNATURE:
        raise ValueError('not a PNG')
    i = 8
    while i < len(data):
        if i + 12 > len(data):
            raise ValueError('broken PNG')
        length = int.from_bytes(data[i:i + 4], 'big')
        ctype = data[i + 4:i + 8]
        end = i + 12 + length
        if end > len(data):
            raise ValueError('broken PNG')
        yield ctype, data[i:end]
        i = end
        if ctype == b'IEND':
            return
    raise ValueError('broken PNG: no IEND')


def metadata(data):
    """What metadata the picture has: [] for none. Pictures other than JPEG
    and PNG are reported as ['unchecked (not JPEG or PNG)']."""
    found = []
    k = kind(data)
    try:
        if k == 'jpeg':
            for marker, seg in _jpeg_segments(data):
                if marker == 0xFE or (0xE0 <= marker <= 0xEF and marker not in JPEG_KEEP_APP):
                    found.append(_jpeg_label(marker, seg))
            if _jpeg_length(data) < len(data):
                found.append('data after the end of the image')
        elif k == 'png':
            total = 8
            for ctype, chunk in _png_chunks(data):
                total += len(chunk)
                if ctype not in PNG_KEEP:
                    found.append(ctype.decode('latin-1'))
            if total < len(data):
                found.append('data after the end of the image')
        else:
            return ['unchecked (not JPEG or PNG)']
    except ValueError as e:
        return [f'unreadable ({e})']
    return sorted(set(found))


def strip(data):
    """The picture without its metadata. JPEG: drops every APPn segment but
    APP0 and APP14, and comments; the image data is copied unchanged. PNG:
    keeps only the chunks needed to draw it (see PNG_KEEP). Both: anything
    after the end of the image is dropped."""
    k = kind(data)
    if k == 'jpeg':
        out = [seg for marker, seg in _jpeg_segments(data)
               if not (marker == 0xFE or (0xE0 <= marker <= 0xEF
                                          and marker not in JPEG_KEEP_APP))]
        return b''.join(out)
    if k == 'png':
        return PNG_SIGNATURE + b''.join(chunk for ctype, chunk in _png_chunks(data)
                                        if ctype in PNG_KEEP)
    raise ValueError('only JPEG and PNG pictures can be uploaded')
