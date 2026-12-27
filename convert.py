"""Stitch Insta360 X6 120 MP HDR photos for Google Photos."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes as C
import io
import os
from pathlib import Path
import shlex
import struct
import subprocess
import tempfile

import numpy as np
from PIL import Image

from calibration import alignment, calibration

Image.MAX_IMAGE_PIXELS = 125_000_000
XMP = b'http://ns.adobe.com/xap/1.0/\0'+b'''<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" xmlns:GPano="http://ns.google.com/photos/1.0/panorama/" GPano:ProjectionType="equirectangular" GPano:UsePanoramaViewer="True" GPano:FullPanoWidthPixels="15520" GPano:FullPanoHeightPixels="7760" GPano:CroppedAreaImageWidthPixels="15520" GPano:CroppedAreaImageHeightPixels="7760" GPano:CroppedAreaLeftPixels="0" GPano:CroppedAreaTopPixels="0" GPano:PoseHeadingDegrees="0" GPano:InitialViewHeadingDegrees="0" GPano:InitialViewPitchDegrees="-14" GPano:StitchingSoftware="Calibrated dual fisheye stitch"/></rdf:RDF></x:xmpmeta>'''


def build(directory):
    library = Path(directory) / 'stitch.so'
    compiler = shlex.split(os.environ.get('CXX', 'c++'))
    subprocess.run([*compiler, '-std=c++17', '-O3', '-shared', '-fPIC',
                    Path(__file__).with_name('w360.cpp'), '-o', library], check=True)
    render = C.CDLL(str(library)).render
    render.argtypes = [C.c_void_p, C.c_int] * 2 + [C.c_void_p] * 2 + [C.c_double] * 2
    render.argtypes += [C.c_int, C.c_int]
    render.restype = None
    return render


def header(data):
    """Keep original EXIF, ICC and ISO HDR markers, replacing JPEG tables."""
    p = 2
    while data[p:p+2] in (b'\xff\xe1', b'\xff\xe2'):
        p += 2 + int.from_bytes(data[p+2:p+4], 'big')
    if data[p:p+2] != b'\xff\xdb':
        raise ValueError('Unsupported JPEG header layout')
    return bytearray(data[:p])


def convert(source, target, render):
    data = source.read_bytes()
    lenses, pitch, roll = calibration(data)
    head = header(data)
    mp = head.index(b'MPF\0') + 4
    if (head[mp:mp+4] != b'MM\0*' or
            struct.unpack_from('>I', head, mp+42)[0] != 50):
        raise ValueError('Unexpected MPF directory')
    offset = mp + struct.unpack_from('>I', head, mp+74)[0]
    gain = data[offset:]
    if not gain.startswith(b'\xff\xd8\xff\xe2') or b'21496' not in gain[:64]:
        raise ValueError('Expected an ISO HDR gain map')
    photo = Image.open(io.BytesIO(data))
    hdr = Image.open(io.BytesIO(gain))
    if (photo.getexif().get(272) != 'Insta360 X6' or
            photo.size != (15520, 7760) or hdr.size != (3880, 1940) or
            photo.mode != 'RGB' or hdr.mode != 'RGB'):
        raise ValueError('Expected a 120 MP X6 HDR photo')
    shifts = np.ascontiguousarray(alignment(photo, lenses), dtype=np.float64)

    def encode(image, quality):
        src = np.ascontiguousarray(image)
        out = np.empty_like(src)

        # ctypes releases the GIL during each call. Workers write disjoint rows.
        def stripe(start):
            render(src.ctypes.data, image.width, out.ctypes.data, image.width,
                   lenses.ctypes.data, shifts.ctypes.data, pitch, roll,
                   start, min(start + 32, image.height))

        with ThreadPoolExecutor() as pool:
            list(pool.map(stripe, range(0, image.height, 32)))
        buf = io.BytesIO()
        Image.fromarray(out).save(buf, 'JPEG', quality=quality, subsampling=0, optimize=True)
        jpeg = buf.getvalue()
        if jpeg[2:6] != b'\xff\xe0\x00\x10' or jpeg[20:22] != b'\xff\xdb':
            raise ValueError('Unexpected JPEG encoder headers')
        return jpeg[20:]

    secondary = header(gain) + encode(hdr, 98)
    primary = b'\xff\xe1' + struct.pack('>H', len(XMP)+2) + XMP + encode(photo, 99)
    size = len(head) + len(primary)
    struct.pack_into('>I', head, mp+54, size)
    struct.pack_into('>II', head, mp+70, len(secondary), size-mp)
    # Publish only a completed file, without replacing any existing export.
    with tempfile.NamedTemporaryFile(dir=target.parent) as tmp:
        tmp.writelines((head, primary, secondary))
        tmp.flush()
        os.link(tmp.name, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('photos', nargs='*', type=Path, help='files or directories (default: current directory)')
    parser.add_argument('-o', '--output', type=Path,
                        help='output directory (default: beside each input)')
    args = parser.parse_args()
    files = []
    for path in args.photos or [Path.cwd()]:
        if path.is_dir():
            files.extend(sorted(p for p in path.glob('*.insp', case_sensitive=False)
                                if p.is_file()))
        else:
            files.append(path)
    if not files:
        parser.error('No .insp files found')
    if args.output is not None:
        args.output.mkdir(parents=True, exist_ok=True)
    failed = False
    with tempfile.TemporaryDirectory() as directory:
        render = build(directory)
        for source in files:
            target = (args.output or source.parent) / (source.stem + '-stitched.jpg')
            if target.exists():
                print('Skipping existing', target)
                continue
            try:
                convert(source, target, render)
                print('Wrote', target)
            except (OSError, ValueError, struct.error, Image.DecompressionBombError) as exc:
                print(f'{source}: {exc}')
                failed = True
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
