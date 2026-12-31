"""Synthetic fiducial plates. No renderer or external materials are used."""

import hashlib
import io
import json
import struct
import zipfile
import zlib
from copy import deepcopy

import pytest
from PIL import Image

from frametrace.geometry_next.datum_pixels import unpack

_VIEWS = ("front", "back", "left", "right", "top", "bottom")
_MARKS = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)]


def _png(image, **kwargs):
    buf = io.BytesIO()
    image.save(buf, format="PNG", **kwargs)
    return buf.getvalue()


def _zip(files, method=zipfile.ZIP_DEFLATED):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=method) as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return stream.getvalue()


def _parts(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def pack(document):
    """Encode six sets of distinct integer pixel centres as black RGB plates."""
    doc = deepcopy(document)
    files = {}
    for name in _VIEWS:
        coords = doc["views"][name].pop("points_px")
        assert len(coords) == 4
        assert all(v >= 0 and int(v) == v for p in coords for v in p)
        centers = [(int(x), int(y)) for x, y in coords]
        assert len(set(centers)) == 4, "Two projected markers coincide"
        radius = min(
            2,
            min(min(p) for p in centers),
            min(
                (max(abs(x - a), abs(y - b)) - 1) // 2
                for x, y in centers
                for a, b in centers
                if (x, y) != (a, b)
            ),
        )
        width = max(1920, max(x for x, _ in centers) + radius + 1)
        height = max(1080, max(y for _, y in centers) + radius + 1)
        assert width <= 4096 and height <= 4096 and width * height <= 8847360
        image = Image.new("RGB", (width, height))
        for color, (x, y) in zip(_MARKS, centers, strict=True):
            image.paste(color, (x - radius, y - radius, x + radius + 1, y + radius + 1))
        files[name + ".png"] = _png(image)
    files["measurements.json"] = json.dumps(doc, ensure_ascii=False).encode()
    return _zip(files)


def _doc():
    # Coordinates differ across all six views so a swapped filename is observable.
    return {
        "revision": "R8",
        "notes": ["模拟标记"],
        "views": {
            name: {
                "origin_mm": [1, 2, 3],
                "px_per_mm": 4,
                "center_px": [960, 540],
                "points_px": [
                    [10 + i * 6, 12],
                    [40, 35 + i],
                    [71 + i, 64],
                    [18, 80 - i],
                ],
            }
            for i, name in enumerate(_VIEWS)
        },
    }


@pytest.fixture(scope="module")
def packet():
    return pack(_doc())


def test_pixel_centers_and_original_plate_digests(packet):
    doc, metadata = unpack(packet)
    assert doc == _doc()
    assert set(metadata) == set(_VIEWS)
    files = _parts(packet)
    for name in _VIEWS:
        assert metadata[name] == {
            "width": 1920,
            "height": 1080,
            "sha256": hashlib.sha256(files[name + ".png"]).hexdigest(),
            "side_px": [5] * 4,
        }


def test_edge_and_even_mark_centres_are_not_rounded(packet):
    files = _parts(packet)
    image = Image.new("RGB", (24, 24))
    for i, color in enumerate(_MARKS):
        image.paste(color, (i * 5, i * 5, i * 5 + 2, i * 5 + 2))
    files["front.png"] = _png(image)
    doc, metadata = unpack(_zip(files, zipfile.ZIP_STORED))
    assert doc["views"]["front"]["points_px"] == [
        [0.5, 0.5],
        [5.5, 5.5],
        [10.5, 10.5],
        [15.5, 15.5],
    ]
    assert metadata["front"]["side_px"] == [2] * 4


def test_intact_shifted_mark_is_reported_at_actual_position(packet):
    files = _parts(packet)
    image = Image.open(io.BytesIO(files["front.png"]))
    image.paste((0, 0, 0), (8, 10, 13, 15))
    image.paste(_MARKS[0], (29, 76, 34, 81))
    files["front.png"] = _png(image)
    changed, meta = unpack(_zip(files))
    assert changed["views"]["front"]["points_px"][0] == [31, 78]
    assert meta["front"]["sha256"] == hashlib.sha256(files["front.png"]).hexdigest()


@pytest.mark.parametrize(
    "defect",
    [
        "missing",
        "split",
        "puncture",
        "rectangle",
        "extra",
        "no-black",
        "other",
        "alpha",
        "palette",
        "trns",
        "apng",
        "width",
        "crc",
        "trailing",
        "oversized_stream",
    ],
)
def test_corrupted_plate_rejected(packet, defect):
    files = _parts(packet)
    image = Image.open(io.BytesIO(files["front.png"]))
    kwargs = {}
    if defect == "missing":
        image.paste((0, 0, 0), (8, 10, 13, 15))
    if defect == "split":
        image.paste(_MARKS[0], (130, 150, 135, 155))
    if defect == "puncture":
        image.putpixel((10, 12), (0, 0, 0))
    if defect == "rectangle":
        image.paste(_MARKS[0], (8, 10, 14, 15))
    if defect == "extra":
        image.putpixel((1, 1), (255, 1, 1))
    if defect == "no-black":
        image = Image.new("RGB", (2, 2))
        image.putdata(_MARKS)
    if defect == "other":
        image.putpixel((10, 12), (0, 0, 255))
    if defect == "alpha":
        image = image.convert("RGBA")
    if defect == "palette":
        image = image.convert("P")
    if defect == "trns":
        kwargs["transparency"] = (0, 0, 0)
    if defect == "apng":
        kwargs.update(save_all=True, append_images=[Image.new("RGB", image.size)])
    if defect == "width":
        image = Image.new("RGB", (4097, 32))
    raw = _png(image, **kwargs)
    if defect == "crc":
        raw = raw[:-1] + bytes([raw[-1] ^ 1])
    if defect == "trailing":
        raw += b"suffix"
    if defect == "oversized_stream":
        head = struct.pack(">II", 4, 4) + raw[24:29]
        raw = raw[:16] + head + struct.pack(">I", zlib.crc32(b"IHDR" + head)) + raw[33:]
    files["front.png"] = raw
    with pytest.raises(ValueError, match="front"):
        unpack(_zip(files))


@pytest.mark.parametrize(
    "defect",
    [
        "path",
        "duplicate",
        "encrypted",
        "missing",
        "bomb",
        "extra",
        "duplicate-fields",
        "bad-json",
        "absent-view",
        "manual-pixels",
        "unrelated",
        "fake",
        "long",
    ],
)
def test_packet_rejected_before_use(packet, defect):
    files = _parts(packet)
    raw = None
    if defect == "path":
        files["../left.png"] = files.pop("left.png")
    if defect == "missing":
        del files["front.png"]
    if defect == "extra":
        files["README"] = b"extra"
    if defect == "bomb":
        files["left.png"] = b"0" * 200000
    if defect == "bad-json":
        files["measurements.json"] = b"{"
    if defect == "duplicate-fields":
        files["measurements.json"] = b'{"views":{},"views":{}}'
    if defect == "manual-pixels":
        files["measurements.json"] = json.dumps(_doc()).encode()
    if defect == "absent-view":
        doc = json.loads(files["measurements.json"])
        del doc["views"]["front"]
        files["measurements.json"] = json.dumps(doc).encode()
    if defect == "encrypted":
        raw = bytearray(packet)
        raw[6] |= 1
        raw = bytes(raw)
    if defect == "duplicate":
        raw = packet.replace(b"left.png", b"back.png")
    if defect == "unrelated":
        raw = b"abcd"
    if defect == "fake":
        raw = packet[:200]
    if defect == "long":
        raw = packet + b"0" * 16 * 1024 * 1024
    with pytest.raises(ValueError):
        unpack(raw or _zip(files))
