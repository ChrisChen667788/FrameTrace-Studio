"""Offline field-tool tests. Synthetic fixtures never certify physical performance."""

import json
import math
import shutil
import subprocess

import pytest
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from frametrace import cg_field as field
from frametrace import cg_field_motion as motion
from tools import cg_field as cli


def asset(root, name, kind, obj):
    path = root / name
    path.write_text(json.dumps(obj))
    return field.Source(name, kind, path, field.digest(path))


def claim(root, name, kind, **facts):
    return asset(root, name, kind, {"observer": "reader", "kind": kind, "facts": facts})


def photo(root, name="camera", kind="field_image", color="#7D9A80"):
    p = root / (name + ".png")
    Image.new("RGB", (260, 140), color).save(p)
    return field.Source(name, kind, p, field.digest(p))


def index(src):
    return {"id": src.id, "kind": src.kind, "file": src.path.name, "sha256": src.sha256}


def test_inventory(tmp_path):
    src = photo(tmp_path)
    entry = index(src)
    assert field.sources(tmp_path, [entry])["camera"] == src
    with pytest.raises(ValueError):
        field.sources(tmp_path, [entry, entry | {"id": "second"}])
    linked = tmp_path / "alias.png"
    linked.symlink_to(src.path)
    with pytest.raises(ValueError):
        field.sources(tmp_path, [entry | {"file": linked.name}])
    with pytest.raises(ValueError):
        field.sources(tmp_path, [entry | {"file": "../path"}])
    with pytest.raises(ValueError):
        field.sources(tmp_path, [entry | {"kind": "render"}])
    src.path.write_bytes(b"changed")
    with pytest.raises(ValueError):
        field.sources(tmp_path, [entry])


def test_pdf_anchor(tmp_path):
    pdf = tmp_path / "proof.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=260, height=220)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F"): font})}
    )
    contents = DecodedStreamObject()
    contents.set_data(b"BT /F 10 Tf 10 50 Td (MODEL ALPHA 200kW MODEL) Tj ET")
    page[NameObject("/Contents")] = contents
    writer.write(pdf)
    doc = field.Source("plate", "design_pdf", pdf, field.digest(pdf))
    res = field.pdf_anchor(doc, 1, "ALPHA 200kW")
    assert res["offset"] == 5 and res["scope"] == "design_only"
    for i, label in [(2, "200kW"), (1, "MODEL"), (1, "300kW")]:
        with pytest.raises(ValueError):
            field.pdf_anchor(doc, i, label)


def test_nominal_is_not_measured(monkeypatch, tmp_path):
    doc = asset(tmp_path, "report", "design_pdf", {})
    monkeypatch.setattr(
        field, "pdf_anchor", lambda src, page, quote: {"page": page, "quote": quote}
    )
    table = {"page": 2, "quote": "球磨机Φ2500mm×3m"}
    process = {"page": 4, "quote": "Φ2.5m×3000mm球磨机装机功率500kW"}
    grading = {"page": 4, "quote": "磨矿产品细度-0.08mm占60%"}
    res = field.mill_spec(doc, table, process, grading)
    assert res["nominal_diameter_mm"] == 2500 and res["nominal_length_mm"] == 3000
    assert res["sieve_um"] == 80 and res["passing_percent"] == 60
    assert res["p80_um"] is res["working_diameter_mm"] is None
    with pytest.raises(ValueError, match="冲突"):
        field.mill_spec(doc, table | {"quote": "球磨机Φ2600mm×3m"}, process, grading)
    with pytest.raises(ValueError):
        field.mill_spec(
            doc, table, process, grading | {"quote": "磨矿产品细度-0.08mm占105%"}
        )


def marker(plane="end", length=100):
    return {"plane": plane, "points": [[2, 50], [2 + length, 50]]}


def observed(root, s, plane="end", length=100):
    data = {
        "line": marker(plane, 200),
        "length_mm": 500,
        "tolerance_mm": 0.5,
        "point_error_px": 1,
        "rectified": True,
    }
    record = claim(root, "r" + s.id, "scale_record", sha256=s.sha256, **data)
    return field.measure(s, marker(length=length), scale=data | {"record": record})


def test_pixels_and_scale_bounds(tmp_path):
    view = photo(tmp_path)
    assert field.measure(view, marker())["interval_mm"] is None
    measured = observed(tmp_path, view)
    assert measured["estimate_mm"] == 250
    lo, hi = measured["interval_mm"]
    assert lo < 250 < hi
    assert lo == pytest.approx(98 * 499.5 / 202)
    with pytest.raises(ValueError):
        observed(tmp_path, view, "other")
    with pytest.raises(ValueError):
        field.measure(view, marker(length=400))
    with pytest.raises(ValueError):
        field.measure(view, marker(length=0))
    with pytest.raises(ValueError, match="量尺"):
        observed(tmp_path, view, length=200)


def test_reconcile_and_mismatch(tmp_path):
    a = observed(tmp_path, photo(tmp_path, "a"))
    b = observed(tmp_path, photo(tmp_path, "b", color="#AA5030"))

    def compare(views, target):
        survey = claim(
            tmp_path,
            "check",
            "survey",
            views=["a", "b"],
            plane="end",
            mm=target,
            uncertainty_mm=2,
        )
        return field.reconcile(views, survey, target, 2)

    assert compare([a, b], 250)["consistent"]
    shifted = observed(tmp_path, photo(tmp_path, "b", color="#AA5030"), length=101)
    reverse = compare([shifted, a], 250)
    assert reverse["views"] == ["a", "b"]
    assert reverse["offsets_mm"] == [0, 2.5]
    assert compare([a, b], 350)["overlap_mm"] is None
    with pytest.raises(ValueError):
        compare([a, a], 250)
    with pytest.raises(ValueError):
        field.reconcile([a, b], claim(tmp_path, "dummy", "survey", value=1), 250, 2)


def test_plate_region_and_independent_transcription(tmp_path):
    p = photo(tmp_path, kind="nameplate")
    area = [15, 10, 60, 80]
    assert field.plate_region(p, area)["equipment"] is None
    obs = {"observer": "first", "equipment": "unit4", "kw": 120, "legible": True}
    second = obs | {"observer": "second"}

    def compare(reading):
        return field.plate_comparison(
            p, {"rated_kw": 115}, region=area, readings=[obs, reading]
        )

    assert compare(second)["delta_kw"] == 5
    for invalid in [
        obs,
        second | {"kw": 115},
        second | {"legible": False},
        second | {"equipment": "unit8"},
    ]:
        with pytest.raises(ValueError):
            compare(invalid)


def test_packet_timing():
    timeline = list(range(60))
    assert motion.timings(timeline, "1/24")[24] == 1
    for invalid in [
        timeline[:12],
        timeline[:6] + timeline[7:],
        timeline[::-1],
        timeline + [59],
    ]:
        with pytest.raises(ValueError):
            motion.timings(invalid, "1/24")
    with pytest.raises(ValueError):
        motion.timings(timeline, "0/24")


@pytest.mark.skipif(
    not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")),
    reason="needs local codec tools",
)
def test_decode_tracking_and_dual_zones(tmp_path):
    path = tmp_path / "demo.mp4"
    # Exercise the real local codec and timestamp boundary with a synthetic target.
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            (
                "color=gray:size=480x270:rate=24:duration=4,drawbox=x=196:y=92:w=80:h=80:color=black:t=fill,"
                "drawbox=x=124:y=117:w=20:h=30:color=red:t=fill:enable='lt(mod(n,6),3)',"
                "drawbox=x=325:y=117:w=20:h=30:color=red:t=fill:enable='lt(mod(n,6),3)'"
            ),
            "-an",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-pix_fmt",
            "yuv420p",
            path,
        ],
        check=True,
        timeout=30,
    )
    src = field.Source("camera", "video_clip", path, field.digest(path))
    tracked = motion.track(src, [155, 52, 317, 214], [[-100, 0], [100, 0]], 48)
    result = motion.cadence(tracked)
    assert abs(result["apparent_hz"] - 4) < 0.08 and result["rpm"] is None
    assert len(tracked["pts"]) == len(tracked["centers"]) == 96
    with pytest.raises(ValueError):
        motion.track(src, [0, 0, 20, 10], [[-3, 0], [3, 0]], 50)


def signals(other=5):
    f = lambda freq: [75 * math.sin(math.tau * i * freq / 30) for i in range(150)]
    return {
        "kind": "video_clip",
        "sha256": "a" * 64,
        "time_base": "1/30",
        "pts": list(range(150)),
        "signals": [f(5), f(other)],
    }


def test_periodicity_quality_gate():
    result = motion.cadence(signals())
    assert result["apparent_hz"] == pytest.approx(5, abs=0.05)
    with pytest.raises(ValueError, match="双侧"):
        motion.cadence(signals(3))
    with pytest.raises(ValueError):
        motion.cadence(signals(0))


def test_rpm_requires_primary_clock_and_meter(tmp_path):
    x = signals()
    h = x["sha256"]
    evidence = {
        "clock": claim(tmp_path, "clock", "time_record", sha256=h, native_speed=True),
        "geometry": claim(
            tmp_path, "count", "feature_count", sha256=h, events_per_revolution=20
        ),
        "meter": claim(
            tmp_path, "meter", "tachometer", sha256=h, same_window=True, measured_rpm=15
        ),
        "events_per_revolution": 20,
        "measured_rpm": 15,
        "tolerance_rpm": 0.5,
        "same_window": True,
        "native_speed": True,
    }
    with pytest.raises(ValueError, match="原始"):
        motion.rpm_check(motion.cadence(x), evidence)
    primary = motion.cadence(x | {"kind": "camera_original"})
    assert motion.rpm_check(primary, evidence)["within_limit"]
    with pytest.raises(ValueError):
        motion.rpm_check(primary, evidence | {"events_per_revolution": 15})
    with pytest.raises(ValueError):
        motion.rpm_check(primary, evidence | {"same_window": False})


def test_cli_replay_and_changed_evidence(tmp_path):
    src = photo(tmp_path)
    manifest = tmp_path / "case.json"
    output = tmp_path / "evidence.json"
    checks = [
        {
            "id": "grain",
            "op": "measure",
            "args": {"source": src.id, "feature": marker(), "scale": None},
        }
    ]
    doc = {
        "schema": cli.SCHEMA,
        "case": "test",
        "sources": [index(src)],
        "checks": checks,
    }
    manifest.write_text(json.dumps(doc))
    h = cli.run(manifest, output)
    assert (
        cli.run(manifest, output, verify=True) == h
        and src.path.name not in output.read_text()
    )
    assert not json.loads(output.read_bytes())["independent_acceptance"]
    with pytest.raises(ValueError):
        cli.run(manifest, output)
    output.write_bytes(b"{}")
    with pytest.raises(ValueError, match="不一致"):
        cli.run(manifest, output, verify=True)
    manifest.write_text(json.dumps(doc | {"checks": checks * 2}))
    with pytest.raises(ValueError):
        cli.evaluate(manifest)
    manifest.write_text('{"checks":[],"checks":[]}')
    with pytest.raises(ValueError):
        cli.evaluate(manifest)
