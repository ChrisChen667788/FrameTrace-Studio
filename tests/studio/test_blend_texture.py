"""Offline receiver regression cases with a test double for the native process."""

import json
from io import BytesIO

import pytest
from PIL import Image, PngImagePlugin

from frametrace import blend_bundle as bundle
from frametrace import blend_takeover as native
from frametrace import blend_texture as surface
from tools.reopen_blend import main

from . import test_blend_takeover

original_files = test_blend_takeover.files


def png(color="red", mode="RGB", text=False, level=6):
    info = PngImagePlugin.PngInfo()
    if text:
        info.add_text("Comment", "private")
    stream = BytesIO()
    Image.new(mode, (32, 32), color).save(
        stream, "PNG", pnginfo=info, compress_level=level
    )
    return stream.getvalue()


@pytest.fixture
def textured(original_files):
    files = original_files
    files[surface.NAME] = png()
    scene = json.loads(files["scene.json"])
    scene["embedded"].append(surface.KEY)
    scene["packed_sha256"][surface.KEY] = bundle.digest(png())
    files["scene.json"] = bundle.encode(scene)
    return files


@pytest.fixture
def calls(monkeypatch, textured):
    steps = []

    def worker(mode, source, **kw):
        steps.append((mode, source))
        scene = json.loads(textured["scene.json"])
        if mode == "retexture":
            assert kw["assets"] == {surface.NAME: png("blue")}
            assert kw["surface_change"] == {
                "old_sha256": bundle.digest(png()),
                "size": [32, 32],
            }
            source = b"modified"
        else:
            assert mode == "inspect" and "assets" not in kw
        if source == b"modified":
            scene["packed_sha256"][surface.KEY] = bundle.digest(png("blue"))
        return source, scene

    monkeypatch.setattr(native, "worker", worker)
    return steps


def delivery(folder, files):
    raw, check, index = native.seal(files)
    native.emit(folder, files, raw, check, index, reopened=True, wrote=True)
    return [str(folder / "handoff.zip"), "--receipt", str(folder / "receipt.json")]


def test_retexture_and_verify_return(tmp_path, textured, calls):
    source = delivery(tmp_path, textured)
    original = (tmp_path / "handoff.zip").read_bytes()
    png_path = tmp_path / "new.png"
    png_path.write_bytes(png("blue"))
    copy = tmp_path / "copy"
    action = [
        "retexture",
        *source,
        "--texture",
        str(png_path),
        "--consent",
        "--out",
        str(copy),
    ]
    assert main(action) == 0
    assert main(action) == 1
    assert calls == [
        ("inspect", textured[bundle.ROOT]),
        ("retexture", textured[bundle.ROOT]),
        ("inspect", b"modified"),
    ]
    assert (tmp_path / "handoff.zip").read_bytes() == original
    receipt = json.loads((copy / "receipt.json").read_bytes())
    assert receipt["source_archive_sha256"] == bundle.digest(original)
    assert receipt["texture_change"]["to_sha256"] == bundle.digest(png("blue"))
    assert receipt["texture_change"]["from_sha256"] == bundle.digest(png())
    assert receipt["texture_change"]["worker_sha256"] == bundle.digest(
        surface.SCRIPT.read_bytes()
    )
    assert not receipt["independent_acceptance"]
    assert receipt["internal_only"] is True
    child = [str(copy / "handoff.zip"), "--receipt", str(copy / "receipt.json")]
    assert main(["reopen", *child, "--out", str(tmp_path / "reopened")]) == 0
    proof = tmp_path / "proof"
    assert (
        main(
            [
                "verify-texture",
                *child,
                "--source",
                source[0],
                "--source-receipt",
                source[2],
                "--out",
                str(proof),
            ]
        )
        == 0
    )
    assert calls[-2:] == [("inspect", textured[bundle.ROOT]), ("inspect", b"modified")]
    report = json.loads((proof / "lineage.json").read_bytes())
    assert report["changed_members"] == ["scene.json", "studio.blend", "surface.png"]
    assert report["manifest_sha256"] == receipt["manifest_sha256"]
    assert not report["independent_acceptance"] and report["internal_only"]
    assert str(tmp_path) not in json.dumps(report)
    assert report["expected_texture_checked"] is False
    frozen = [
        "verify-texture",
        *child,
        "--source",
        source[0],
        "--source-receipt",
        source[2],
        "--expected-texture",
        str(png_path),
    ]
    assert main([*frozen, "--out", str(tmp_path / "checked")]) == 0
    assert (
        json.loads((tmp_path / "checked/lineage.json").read_bytes())[
            "expected_texture_checked"
        ]
        is True
    )
    calls.clear()
    png_path.write_bytes(png("green"))
    assert main([*frozen, "--out", str(tmp_path / "mismatch")]) == 1
    assert not calls and not (tmp_path / "mismatch").exists()


@pytest.mark.parametrize(
    "argument",
    [
        png(),
        png(level=0),
        png("blue", "RGBA"),
        b"",
        b"broken",
        png("green")[:-3],
        png("green", text=True),
        png("blue") + b"unexpected",
    ],
)
def test_bad_image_or_no_pixel_change_blocked(tmp_path, textured, calls, argument):
    raw, _, index = native.seal(textured)
    with pytest.raises(ValueError):
        native.process(
            tmp_path, raw, bundle.digest(index), texture=argument, consent=True
        )
    assert not calls and not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "bad", ["absent", "wrong", "packed missing", "mismatch", "invalid worker"]
)
def test_unsupported_source_blocked_before_execution(tmp_path, textured, calls, bad):
    scene = json.loads(textured["scene.json"])
    if bad == "absent":
        del textured[surface.NAME]
    elif bad == "wrong":
        textured[surface.NAME] = png("green")
    elif bad == "packed missing":
        scene["embedded"].remove(surface.KEY)
    elif bad == "mismatch":
        scene["packed_sha256"][surface.KEY] = "1" * 64
    else:
        textured[bundle.WORKER] = b"older"
    textured["scene.json"] = bundle.encode(scene)
    raw, _, index = native.seal(textured)
    with pytest.raises(ValueError):
        native.process(
            tmp_path, raw, bundle.digest(index), texture=png("blue"), consent=True
        )
    assert not calls and not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"consent": 1},
        {"consent": True, "inspect": True},
        {"consent": True, "label": "other"},
        {"consent": True, "backup": b"raw"},
    ],
)
def test_consent_and_action_are_exclusive(tmp_path, textured, calls, options):
    raw, _, index = native.seal(textured)
    with pytest.raises(ValueError):
        native.process(
            tmp_path, raw, bundle.digest(index), texture=png("blue"), **options
        )
    assert not calls


@pytest.mark.parametrize(
    "field",
    [
        "label",
        "fonts",
        "lamps",
        "meshes",
        "cameras",
        "rail_sha256",
        "packed_sha256",
        "materials",
        "external",
    ],
)
@pytest.mark.parametrize("step", [2, 3])
def test_drift_in_editor_or_clean_reopen_cannot_escape(
    tmp_path, textured, calls, monkeypatch, field, step
):
    worker = native.worker

    def drift(*args, **kwargs):
        data, scene = worker(*args, **kwargs)
        if len(calls) == step:
            scene[field] = "drift"
        return data, scene

    monkeypatch.setattr(native, "worker", drift)
    raw, _, index = native.seal(textured)
    with pytest.raises(ValueError):
        native.process(
            tmp_path, raw, bundle.digest(index), texture=png("blue"), consent=True
        )
    assert len(calls) == step
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "change",
    [
        "parent_manifest_sha256",
        "source_archive_sha256",
        "manifest_sha256",
        "archive_sha256",
        "worker_sha256",
        "internal_use_confirmed",
        "label",
        "scene_label",
        "manufacturing_approved",
        "independent_acceptance",
        "source_hashes",
        "model.glb",
        "file inventory",
        "zip",
    ],
)
def test_mixed_up_parent_or_changed_child_rejected(tmp_path, textured, calls, change):
    raw, check, index = native.seal(textured)
    parent = native.emit(
        tmp_path, textured, raw, check, index, reopened=True, wrote=False
    )
    receipt, _ = native.process(
        tmp_path, raw, parent["manifest_sha256"], texture=png("blue"), consent=True
    )
    child = (tmp_path / "handoff.zip").read_bytes()
    calls.clear()
    if change in receipt:
        receipt[change] = "f" * 64
    elif change == "zip":
        child = bundle.pack({**bundle.members(child), bundle.ROOT: b"corrupt"})
    elif change in receipt["texture_change"]:
        receipt["texture_change"][change] = 1
    else:
        files = bundle.members(child)
        del files[bundle.INDEX]
        if change == "file inventory":
            files["label.ttf"] = b"new"
        elif change == "scene_label":
            scene = json.loads(files["scene.json"])
            files["scene.json"] = bundle.encode({**scene, "label": "drift"})
        else:
            files[change] = b"bad"
        child, _, idx = native.seal(files)
        receipt.update(
            archive_sha256=bundle.digest(child), manifest_sha256=bundle.digest(idx)
        )
    with pytest.raises(ValueError):
        surface.verify_return(tmp_path, raw, parent, child, receipt)
    assert not calls and not (tmp_path / "lineage.json").exists()


@pytest.mark.parametrize(
    "mod",
    ["forged", "symlink", "claim", "duplicate", "source_changed", "texture_symlink"],
)
def test_dubious_files_do_not_reach_blender(tmp_path, textured, calls, mod):
    source = delivery(tmp_path, textured)
    receipt = tmp_path / "receipt.json"
    tex = tmp_path / "new.png"
    tex.write_bytes(png("blue"))
    if mod == "forged":
        receipt.write_text("{}")
    elif mod == "claim":
        receipt.write_bytes(
            bundle.encode({**json.loads(receipt.read_bytes()), "label": "drift"})
        )
    elif mod == "duplicate":
        receipt.write_text('{"reopened":false,' + receipt.read_text()[1:])
    elif mod == "source_changed":
        (tmp_path / "handoff.zip").write_bytes(b"bad")
    else:
        target = tex if mod == "texture_symlink" else receipt
        target.symlink_to(target.rename(tmp_path / "other"))
    dest = tmp_path / "bad"
    assert (
        main(
            [
                "retexture",
                *source,
                "--texture",
                str(tex),
                "--consent",
                "--out",
                str(dest),
            ]
        )
        == 1
    )
    assert not calls and not dest.exists()


@pytest.mark.parametrize(
    "action,extra",
    [
        ("retexture", ["--texture", "x"]),
        ("retexture", ["--consent"]),
        ("edit", ["--label", "FT-002", "--consent"]),
        ("reopen", ["--texture", "x"]),
        ("reopen", ["--expected-texture", "x"]),
        ("verify-texture", ["--source", "a"]),
        ("verify-texture", ["--source-receipt", "b"]),
        ("audit", ["--source", "a", "--source-receipt", "b"]),
    ],
)
def test_cli_requires_all_and_only_action_specific_inputs(action, extra):
    with pytest.raises(SystemExit) as exc:
        main([action, "a.zip", "--receipt", "a.json", "--out", "d", *extra])
    assert exc.value.code == 2
