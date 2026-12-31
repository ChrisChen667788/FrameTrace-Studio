"""Read four flat-colour calibration marks per view, without extracting files."""

import hashlib
import io
import json
import math
import stat
import struct
import zipfile
import zlib

from PIL import Image, ImageChops

VIEWS = ("front", "back", "right", "left", "top", "bottom")
_NAMES = {"measurements.json", *(name + ".png" for name in VIEWS)}
_COLORS = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0))
_MIB = 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"


def _need(test, reason):
    if not test:
        raise ValueError(reason)


def _directory(raw, archive):
    entries = archive.infolist()
    _need(
        len(entries) == 7 and {info.orig_filename for info in entries} == _NAMES,
        "标记包须在根目录仅含 measurements.json 和六张指定 PNG，不可重名",
    )
    for info in entries:
        limit = _MIB // 4 if info.filename == "measurements.json" else 2 * _MIB
        _need(
            stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
            and not info.external_attr & 16
            and not info.flag_bits & 0x41
            and not struct.unpack_from("<H", raw, info.header_offset + 6)[0] & 0x41
            and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
            "标记包仅接受未加密的普通文件，采用存储或 Deflate 格式",
        )
        _need(
            0 < info.file_size <= limit
            and info.file_size <= max(65536, info.compress_size * 200),
            "标记包文件为空、过大或压缩比异常",
        )


def _pairs(items):
    doc = dict(items)
    _need(len(doc) == len(items), "标定 JSON 含重复字段")
    return doc


def _finite(value):
    x = float(value)
    _need(math.isfinite(x), "标定 JSON 需使用有限数值")
    return x


def _document(data):
    doc = json.loads(
        data.decode("utf-8-sig"),
        object_pairs_hook=_pairs,
        parse_constant=_finite,
        parse_float=_finite,
    )
    views = doc.get("views") if type(doc) is dict else None
    _need(type(views) is dict and set(views) == set(VIEWS), "请提供完整的六个正交视图")
    for view in views.values():
        _need(
            type(view) is dict
            and {"center_px", "origin_mm", "px_per_mm"} <= view.keys(),
            "每个视图需要成像中心、世界原点和像素标尺",
        )
        _need(
            "points_px" not in view, "坐标必须从标记图回读，标记包内禁止填写 points_px"
        )
    return doc


def _check_png(data):
    """Bound decompression before decoding, including malformed extra image data."""
    _need(data.startswith(_PNG), "不是 PNG 文件")
    pos = len(_PNG)
    decoder = zlib.decompressobj()
    remaining = 0
    while pos + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 8 + length
        _need(end + 4 <= len(data), "PNG 数据块不完整")
        _need(
            zlib.crc32(data[pos + 4 : end]) == struct.unpack_from(">I", data, end)[0],
            "PNG 校验失败",
        )
        if pos == 8:
            _need(kind == b"IHDR" and length == 13, "PNG 文件头无效")
            w, h, bits, mode, compression, filtering, interlace = struct.unpack_from(
                ">IIBBBBB", data, pos + 8
            )
            _need(
                0 < w <= 4096 and 0 < h <= 4096 and w * h <= 8847360, "标记图尺寸超限"
            )
            _need(
                (bits, mode, compression, filtering, interlace) == (8, 2, 0, 0, 0),
                "请使用非隔行的 8 位 RGB PNG",
            )
            remaining = (1 + 3 * w) * h
        elif kind == b"IDAT":
            # Leave one byte of headroom to detect an oversized stream while
            # preventing unbounded output even if the image header is forged.
            remaining -= len(decoder.decompress(data[pos + 8 : end], remaining + 1))
            _need(remaining >= 0 and not decoder.unused_data, "PNG 实际像素数据过长")
        elif kind == b"IEND":
            _need(
                length == 0 and end + 4 == len(data) and remaining == 0 and decoder.eof,
                "PNG 数据长度不符",
            )
            return
        else:
            _need(
                kind in {b"pHYs", b"gAMA", b"cHRM", b"sRGB", b"tIME", b"bKGD", b"tEXt"},
                "标记图禁止透明、多帧、压缩元数据或非标准图块",
            )
        pos = end + 4
    raise ValueError("PNG 文件不完整")


def _read_marks(data):
    _check_png(data)
    with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
        colors = image.getcolors(maxcolors=5)
        _need(colors is not None, "存在额外颜色，请关闭抗锯齿与后期调色")
        area = {color: count for count, color in colors}
        _need(set(area) == {(0, 0, 0), *_COLORS}, "须使用纯黑背景及红绿蓝黄四种标记")
        red, green, blue = image.split()
        # Each mask is binary because the complete palette was checked above.
        bounds = (
            ImageChops.subtract(red, green).getbbox(),
            ImageChops.subtract(green, red).getbbox(),
            blue.getbbox(),
            ImageChops.darker(red, green).getbbox(),
        )
        points, sides = [], []
        for mark, color, (l, t, r, b) in zip("ABCD", _COLORS, bounds, strict=True):
            _need(
                r - l == b - t and (r - l) ** 2 == area[color],
                f"基准 {mark} 需为单个完整实心正方形",
            )
            points.append([(l + r - 1) / 2, (t + b - 1) / 2])
            sides.append(r - l)
        return points, {
            "width": image.width,
            "height": image.height,
            "sha256": hashlib.sha256(data).hexdigest(),
            "side_px": sides,
        }


def unpack(raw: bytes) -> tuple[dict, dict]:
    """Return a fresh observation document plus per-view dimensions and byte hashes."""
    _need(type(raw) is bytes and 22 <= len(raw) <= 16 * _MIB, "标记包为空或超过 16 MiB")
    # A simple seven-file package needs neither multipart nor ZIP64. Check the
    # directory size first so even fake entry counts cannot allocate huge indexes.
    footer = raw.rfind(b"PK\x05\x06", max(0, len(raw) - 65557))
    _need(
        raw.startswith(b"PK\x03\x04") and 0 <= footer <= len(raw) - 22,
        "标记包不是有效 ZIP",
    )
    disk, other, on_disk, total, size, offset, comment = struct.unpack_from(
        "<4H2IH", raw, footer + 4
    )
    _need(
        disk == other == 0
        and on_disk == total == 7
        and 0 < size <= 65536
        and offset + size == footer
        and footer + 22 + comment == len(raw),
        "标记包须为单卷 ZIP，含且仅含七个文件",
    )
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            _directory(raw, archive)
            doc = _document(archive.read("measurements.json"))
            metadata = {}
            for view in VIEWS:
                try:
                    points, metadata[view] = _read_marks(archive.read(view + ".png"))
                except ValueError as exc:
                    raise ValueError(f"{view} · {exc}") from exc
                doc["views"][view]["points_px"] = points
            return doc, metadata
    except (
        zipfile.BadZipFile,
        RuntimeError,
        OSError,
        struct.error,
        zlib.error,
        UnicodeError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError("标记包损坏或格式不受支持，请重新导出") from exc
