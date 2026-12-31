"""ZIP and receipt checks against independently assembled, synthetic byte fixtures."""

import hashlib
import io
import json
import stat
import zipfile

import pytest

from frametrace import blend_bundle as bundle

ROOT = "studio.blend"
INDEX = "manifest.json"
ESSENTIAL = (
    ROOT,
    "source.blend",
    "model.glb",
    "recipe.json",
    "scene.json",
    "versions.json",
    "scripts/blend_worker.py.txt",
)
SCENE = {"embedded": ["camera-1", "material"], "weak": ["source"]}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def archive(files, method=zipfile.ZIP_STORED, *, comment=b""):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=method) as stream:
        for path, raw in files.items():
            stream.writestr(path, raw)
        stream.comment = comment
    return buffer.getvalue()


@pytest.fixture
def original():
    # The ZIP reader need not load or interpret any of these files.
    files = {name: ("demo-" + name).encode() for name in ESSENTIAL}
    return files | {INDEX: bundle.manifest(files, SCENE)}


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_receipted_bundle_independent_of_entry_order(original, method):
    receipt = digest(original[INDEX])
    reverse = dict(reversed(list(original.items())))
    assert bundle.pack(original) == bundle.pack(reverse)
    payload, audit, index = bundle.read(archive(reverse, method), receipt)
    assert index == original[INDEX]
    assert payload == {name: original[name] for name in ESSENTIAL}
    assert audit["ok"] and not audit["independent_acceptance"]
    assert audit["required"] == sorted(ESSENTIAL)
    assert audit["restored"] == []
    assert len(audit["packed"]) == 2 and len(audit["weak_only"]) == 1
    assert all(item[0] == ROOT for item in audit["packed"])
    assert bundle.members(bundle.pack(original)) == original


@pytest.mark.parametrize("target", ESSENTIAL)
@pytest.mark.parametrize("defect", ["missing", "mismatch"])
def test_each_essential_file_located_and_restored(original, target, defect):
    source = original.copy()
    if defect == "missing":
        del source[target]
    else:
        source[target] = b"wrong"
    receipt = digest(original[INDEX])
    raw = archive(source)
    _, report, _ = bundle.read(raw, receipt)
    assert not report["ok"] and report[defect] == [target]
    assert report["issues"][0]["expected_sha256"] == digest(original[target])
    assert report["restored"] == []
    files, repaired, index = bundle.read(raw, receipt, archive(original))
    assert repaired["ok"] and not repaired["independent_acceptance"]
    assert repaired["restored"] == [
        {"id": target, "source": target, "sha256": digest(original[target])}
    ]
    assert files | {INDEX: index} == original
    assert bundle.members(raw) == source


@pytest.mark.parametrize("font", ["label.ttf", "label.otf"])
def test_optional_sources_become_required_when_supplied(original, font):
    files = {name: original[name] for name in ESSENTIAL}
    files.update({font: b"sample font", "surface.png": b"sample image"})
    index = bundle.manifest(files, SCENE)
    receipt = digest(index)
    raw = archive(files | {INDEX: index})
    assert bundle.read(raw, receipt)[1]["required"] == sorted(files)
    for name in [font, "surface.png"]:
        damaged = {k: v for k, v in files.items() if k != name}
        no_asset = archive(damaged | {INDEX: index})
        assert bundle.read(no_asset, receipt)[1]["missing"] == [name]
        assert bundle.read(no_asset, receipt, raw)[0] == files


@pytest.mark.parametrize("defect", ["missing", "changed", "forged", "empty-receipt"])
def test_archive_cannot_be_its_own_trust_anchor(original, defect):
    receipt = digest(original[INDEX])
    payload = original.copy()
    if defect == "missing":
        del payload[INDEX]
    elif defect == "changed":
        payload[INDEX] += b" "
    elif defect == "forged":
        # A new scene and an internally consistent new index do not match the
        # out-of-band receipt, even when an intact original backup is supplied.
        del payload[INDEX]
        payload[ROOT] = b"replacement"
        payload[INDEX] = bundle.manifest(payload, SCENE)
    else:
        receipt = ""
    with pytest.raises(ValueError):
        bundle.read(archive(payload), receipt, archive(original))


def test_duplicate_manifest_keys_rejected_even_with_receipt(original):
    index = b'{"root":"other.blend",' + original[INDEX][1:]
    with pytest.raises(ValueError):
        bundle.read(archive(original | {INDEX: index}), digest(index))


def test_reject_truncated_but_internally_consistent_graph(original):
    index = json.loads(original[INDEX])
    index["assets"] = [row for row in index["assets"] if row["id"] == ROOT]
    index["assets"][0]["links"] = []
    raw = json.dumps(index).encode()
    with pytest.raises(ValueError):
        bundle.read(archive({ROOT: original[ROOT], INDEX: raw}), digest(raw))


def test_unknown_payload_cannot_become_a_dependency_or_be_silently_stripped(original):
    files = {name: original[name] for name in ESSENTIAL} | {"extra.py": b"unused"}
    with pytest.raises(ValueError):
        bundle.manifest(files, SCENE)
    _, report, _ = bundle.read(
        archive(files | {INDEX: original[INDEX]}), digest(original[INDEX])
    )
    assert not report["ok"] and report["unexpected"] == ["extra.py"]


def test_restore_uses_digest_not_basename_or_first_candidate(original):
    bad = archive(original | {ROOT: b"damaged"})
    receipt = digest(original[INDEX])
    for candidates in (
        {ROOT: b"wrong"},
        {ROOT: original[ROOT], "copy": original[ROOT]},
    ):
        with pytest.raises(ValueError):
            bundle.read(bad, receipt, archive(candidates))
    recovered, audit, _ = bundle.read(
        bad, receipt, archive({"salvage.bin": original[ROOT]})
    )
    assert audit["restored"][0]["source"] == "salvage.bin"
    assert recovered[ROOT] == original[ROOT] and "salvage.bin" not in recovered


@pytest.mark.parametrize(
    "name", ["../x", "/absolute", "cache/", "MODEL.glb", "scripts", "x\\y"]
)
def test_paths_rejected_before_packing_or_reading(original, name):
    extra = original | {name: b"unused"}
    with pytest.raises(ValueError):
        bundle.pack(extra)
    with pytest.raises(ValueError):
        bundle.members(archive(extra))


@pytest.mark.parametrize("mode", [stat.S_IFLNK, stat.S_IFDIR, stat.S_IFIFO])
def test_accept_only_regular_files(mode):
    info = zipfile.ZipInfo("asset")
    info.create_system = 3
    info.external_attr = (mode | 0o644) << 16
    with pytest.raises(ValueError):
        bundle.members(archive({info: b"data"}))


def test_force_zip64_not_accepted_even_for_small_entries():
    buf = io.BytesIO()
    with (
        zipfile.ZipFile(buf, "w") as stream,
        stream.open(ROOT, "w", force_zip64=True) as entry,
    ):
        entry.write(b"sample")
    with pytest.raises(ValueError):
        bundle.members(buf.getvalue())


@pytest.mark.parametrize(
    "defect",
    [
        "truncated",
        "checksum",
        "duplicate",
        "encrypted",
        "compression",
        "comment",
        "trailing",
        "non-zip",
        "too-many",
        "manifest-size",
        "ratio",
    ],
)
def test_invalid_or_oversize_archive_rejected(defect):
    payload = {"a": b"fixture-one", "b": b"fixture-two"}
    raw = archive(payload)
    if defect == "truncated":
        raw = raw[:-8]
    elif defect == "checksum":
        raw = raw.replace(b"fixture-one", b"fixture-old")
    elif defect == "duplicate":
        with pytest.warns(UserWarning, match="Duplicate name"):
            raw = archive({"a": b"x", zipfile.ZipInfo("a"): b"y"})
    elif defect == "encrypted":
        flags = bytearray(raw)
        flags[6] |= 1
        raw = bytes(flags)
    elif defect == "compression":
        raw = archive(payload, zipfile.ZIP_BZIP2)
    elif defect == "comment":
        raw = archive(payload, comment=b"unexpected")
    elif defect == "trailing":
        raw += b"x"
    elif defect == "non-zip":
        raw = b"not a package"
    elif defect == "too-many":
        raw = archive({str(i): b"x" for i in range(129)})
    elif defect == "manifest-size":
        raw = archive({INDEX: b"x" * (256 * 1024 + 1)})
    elif defect == "ratio":
        raw = archive({"a": b"x" * (1024**2 + 1)}, zipfile.ZIP_DEFLATED)
    with pytest.raises(ValueError):
        bundle.members(raw)


def test_archive_size_boundary_includes_directory(monkeypatch):
    payload = {"a": b"x" * 4096}
    raw = bundle.pack(payload)
    monkeypatch.setattr(bundle, "LIMIT", len(raw))
    assert bundle.members(raw) == payload and bundle.pack(payload) == raw
    monkeypatch.setattr(bundle, "LIMIT", len(raw) - 1)
    with pytest.raises(ValueError):
        bundle.members(raw)
    with pytest.raises(ValueError):
        bundle.pack(payload)


@pytest.mark.parametrize("key", ["embedded", "weak"])
def test_export_inventory_limit_round_trips(original, key):
    files = {name: original[name] for name in ESSENTIAL}
    scene = SCENE | {key: [str(i) for i in range(100)]}
    index = bundle.manifest(files, scene)
    assert bundle.read(archive(files | {INDEX: index}), digest(index))[1]["ok"]
    with pytest.raises(ValueError):
        bundle.manifest(files, scene | {key: [*scene[key], "extra"]})


def test_two_font_sources_or_missing_script_block_packaging(original):
    files = {name: original[name] for name in ESSENTIAL}
    with pytest.raises(ValueError):
        bundle.manifest(files | {"label.ttf": b"a", "label.otf": b"b"}, SCENE)
    del files["scripts/blend_worker.py.txt"]
    with pytest.raises(ValueError):
        bundle.manifest(files, SCENE)


@pytest.mark.parametrize("raw", [b"\xff", b"{{{", b"[" * 2048 + b"]" * 2048])
def test_malformed_index_rejected_as_a_data_error(original, raw):
    with pytest.raises(ValueError):
        bundle.read(archive(original | {INDEX: raw}), digest(raw))
