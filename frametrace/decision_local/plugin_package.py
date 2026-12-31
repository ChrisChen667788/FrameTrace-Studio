"""Two frozen Blender releases. Trust does not come from the supplied manifest."""

import hashlib
import io
import json
import stat
import zipfile
from pathlib import Path

from ..advisor.cli import OrderError, _parse
from ..decision_next import check, plugins
from .files import output

MODULE = "ft_shot_markers"
ENTRY = MODULE + ".py"
ARCHIVE = MODULE + ".zip"
LIMIT = 65536
EPOCH = 1
PINS = {
    1: "07ed1d717658729bda6d94e8003401590dcbb8662d461c722411ed7d127aa8cb",
    2: "ca22788099137f034c6f63e09968f6e2577a4d556222af06a18249e6e5fb638e",
}


def _contract(version):
    return {
        "id": MODULE,
        "version": version,
        "entry": ENTRY,
        "min": 500,
        "max": 599,
        "permissions": ["scene.markers"],
        "epoch": EPOCH,
        "aliases": ["frametrace.shot_markers"],
        "requires": [],
    }


def _release(version):
    code = (Path(__file__).parent / "addons" / ENTRY).read_bytes()
    if version == 1:
        code = code.replace(b'"version": (2, 0, 0)', b'"version": (1, 0, 0)', 1)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, content in (
            ("descriptor.json", json.dumps(_contract(version), sort_keys=True)),
            (ENTRY, code),
        ):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            archive.writestr(info, content)
    return data.getvalue()


def pack(version, destination):
    content = _release(version)
    pin = hashlib.sha256(content).hexdigest()
    check(pin == PINS[version], "本机插件代码与核准版本不符，请复核源码")
    with output(destination) as stage:
        (stage / ARCHIVE).write_bytes(content)
    return {
        "dependency": {"kind": "plugins", "id": MODULE, "requires": [], "sha256": pin},
        "contract": _contract(version),
        "executed_plugins": False,
        "independent_acceptance": False,
    }


def _read(path):
    check(path.is_file() and not path.is_symlink(), "缺少独立插件文件")
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    check(len(raw) <= LIMIT, "插件包超出 64 KiB")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = archive.infolist()
            check(
                [m.orig_filename for m in members] == ["descriptor.json", ENTRY]
                and all(
                    m.compress_type == zipfile.ZIP_STORED
                    and m.file_size <= LIMIT
                    and m.compress_size == m.file_size
                    and not m.flag_bits
                    and stat.S_ISREG(m.external_attr >> 16)
                    for m in members
                ),
                "插件仅允许清单与固定入口两个未压缩普通文件",
            )
            descriptor = _parse(archive.read("descriptor.json"), 4096)
            code = archive.read(ENTRY)
    except (zipfile.BadZipFile, OrderError, NotImplementedError, UnicodeError) as exc:
        raise ValueError("插件 ZIP 或清单无效") from exc
    return hashlib.sha256(raw).hexdigest(), descriptor, code


def inspect_package(root, dependencies, pin):
    """Inspect in memory. No subprocess, import or path extraction here."""
    check(
        len(dependencies) == 1
        and dependencies[0]["kind"] == "plugins"
        and dependencies[0]["id"] == MODULE
        and dependencies[0]["requires"] == [],
        "仅允许单个已核准的独立分镜插件，禁止附加依赖",
    )
    path = root / "plugins" / ARCHIVE
    check(not path.parent.is_symlink(), "插件目录不可为链接")
    actual, descriptor, code = _read(path)
    check(set(descriptor) == set(_contract(1)), "插件契约字段不匹配")
    policy = plugins(
        {
            "plugins": [descriptor],
            "permissions": ["scene.markers"],
            "previous": [],
            "epoch": EPOCH,
            "host": 500,
        }
    )
    check(not policy["issues"], " / ".join(policy["issues"]))
    version = descriptor["version"]
    check(
        type(version) is int and version in PINS and descriptor == _contract(version),
        "分镜插件版本、别名或入口不在核准契约内",
    )
    check(
        actual == pin == PINS[version] == dependencies[0]["sha256"],
        "插件内容、核准摘要、指定摘要及依赖清单必须一致",
    )
    return {"sha256": actual, "contract": descriptor}, code
